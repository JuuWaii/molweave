"""Read-only, consent-scoped packages for editing a single research plan."""

from __future__ import annotations

import re
import unicodedata
from hashlib import sha256

from fastapi import Request, Response
from pydantic import Field, field_validator
from starlette.concurrency import run_in_threadpool

from . import (
    __version__,
    attribution,
    project_indexes,
    reference_day,
    research_runs,
    research_sources,
    storage,
    workflow,
)
from .assistant._protocol import decode
from .chemistry.questions import _outside, question_inputs
from .curation._fields import plain
from .models import PlanChoice
from .research_ooxml import Section, document
from .review_archive import build_commit, review_zip
from .storage import Conflict, Missing, encode

KIND = "research-doc"
ACTIONS = ("/research-doc/preview", "/research-doc/download")
MAX_BYTES = 2048
INVALID = "请提交当前方案、80 字内的单行标题和三项明确的勾选。请移除路径、链接和凭据，下载时还需有效的预览编号。"
_STALE = "当前项目、选集、日期或记录已变动，请重新打开并预览研究方案。"
_DAMAGED = "无法核对当前方案、记录或原始文件。请检查项目备份，或取消附上相应记录后再预览。"
_PRIVATE = re.compile(
    r"(?i)(?:\b(?:token|secret|passwd|credential|cookie|signature)\s*[:=]|密钥[：:]|"
    r"(?:^|[\s'\"(=:\[])(?:/|\.{1,2}/|~/)(?=\S)|//|[A-Za-z]:[/\\]|"
    r"(?:^|\s)[a-z]{1,2}(?:\s+[-+]?(?:\d+\.?\d*|\.\d+)(?:[de][-+]?\d+)?){3}(?=$|\s))"
)
_ROLES = {
    "primary": "主体系",
    "fragment": "片段",
    "complex": "复合物",
    "reactant": "反应物",
    "product": "产物",
    "ts": "过渡态初猜",
    "reference": "参照",
    "surface": "表面",
    "adsorbate": "吸附质",
    "bulk": "体相",
    "polymer": "聚合物",
}
_INSTRUCTIONS = """中文研究方案 · 交付与核对

先复制 research-plan.docx 再修改。文中的表格、段落与步骤可编辑。保留本包作核对底稿，修改后另存。
index.json 用 UTF-8 保存分组、条号、题录、来源和严格核查口径。文内方括号编号为静态文字，无 EndNote 插件域。
[R1] 对应 references 组第一条严格文献，[B1] 对应 bibliography 组第一条普通书目。两组独立从 1 编号。
各组只有非空时提供 ENW 与 RIS。EndNote 可选 EndNote Import 导入 .enw，或用 Reference Manager (RIS) 导入 .ris。
同组只需导入其中一种格式。对照备注里的编号核对顺序、作者、文章号及日期。两组可能涉及同一论文，合库前请人工查重。
严格文献按导出日复核已保存筛选。分区、原文方法和体系适用性分开判断。普通书目不作为严格证据。
手工核对细节、检索过程和计算原件仍在原项目。如需核实，请另行联系资料提供者，不可从简报推导未列出的结果。
请检查交付标题、体系名、研究方向、方法条件、记录与题录是否适合分享。核对 SHA256SUMS 可发现文件变动，不能鉴定作者身份。
软件引用独立放在 software/。请保留 LICENSE 和 NOTICE，公开使用请注明软件来源。
"""


def _clean(text, limit=6000):
    if not isinstance(text, str) or len(text) > limit:
        raise ValueError
    text = text.strip()
    if _PRIVATE.search(unicodedata.normalize("NFKC", text)) or any(
        unicodedata.category(c) in {"Cn", "Co"} for c in text
    ):
        raise ValueError
    plain(text, limit=limit)
    return text


class Preview(PlanChoice):
    title: str = Field(max_length=80)
    include_results: bool
    include_references: bool
    include_bibliography: bool

    @field_validator("title")
    @classmethod
    def safe_title(cls, value):
        if any(unicodedata.category(c) in ("Cc", "Cf", "Zl", "Zp") for c in value) or _outside(value):
            raise ValueError
        return _clean(value, 80)


class Download(Preview):
    preview_id: str = Field(pattern="^[a-zA-Z0-9_-]{32}$")


def _level(plan):
    method = plan["method"] or "方法待定"
    basis = plan.get("basis")
    return f"{method} / {basis}" if basis else method


def _systems(p):
    rows = [("体系与用途", "结构", "总电荷", "多重度")]
    by_id = {s["id"]: s for s in p["structures"]}
    for number, s in enumerate(p["systems"], 1):
        sid = "s" + str(number)
        if sid != s["id"]:
            raise ValueError
        st = by_id.pop(sid, None)
        shape = "尚无已解析坐标"
        if st:
            shape = f"{len(st['atoms'])} 个原子"
            if st.get("periodic"):
                shape += "，周期晶胞"
            elif s["format"] == "smiles":
                shape += "，生成初猜"
        state = []
        for key in ("charge", "multiplicity"):
            value = s.get(key)
            if value is not None and type(value) is not int:
                raise ValueError
            state.append("待核实" if value is None else str(value))
        rows.append((f"{sid}　{s['name']}（{_ROLES[s['role']]}）", shape, *state))
    if by_id or not 1 <= len(rows) - 1 <= 8:
        raise ValueError
    return rows


def _design(p, plan):
    try:
        question_inputs(p)
    except ValueError:
        raise Conflict("研究方案限普通非生物物化与无害材料。请核对课题和体系范围。") from None
    direction = " ".join(p["direction"].split())
    purpose = Section(
        "研究问题与体系",
        ["研究方向　" + direction, f"本次选择“{plan['title']}”。" + plan["summary"]],
        rows=_systems(p),
        widths=(3700, 2600, 1500, 1560),
    )
    level = _level(plan)
    lines = [f"方法与基组或表示　{level}。预计计算成本为{plan['cost']}。", plan["rationale"]]
    if p.get("solvent"):
        lines.append(f"指定环境　{p['solvent']}。请另核本方案是否实际包含该介质。")
    lines.extend(plan["tradeoffs"])
    options = [other for other in p["plans"] if other["id"] != plan["id"]]
    if options:
        other = next((x for x in options if x.get("ready") and _level(x) != level), options[0])
        state = "需另行核对输入" if other["ready"] else "仅供规划"
        lines.append(
            f"备选路线（{state}）　{other['title']}，{_level(other)}。{other['summary']}"
            "若转用该路线，应先统一比较对象与参照条件。"
        )
    if not plan["ready"]:
        lines.append("当前仅供规划，不能直接执行这套输入。")
    steps = Section("拟开展的工作与判据", steps=plan["steps"])
    # Some plans also list their tradeoffs as warnings. Only omit exact paragraphs.
    limits = dict.fromkeys([*plan.get("blockers", []), *plan.get("warnings", [])])
    cautions = [line for line in limits if line not in lines]
    parts = [purpose, Section("方法选择与取舍", lines), steps]
    if cautions:
        parts.append(Section("适用条件与限制", cautions))
    try:
        for section in parts:
            for line in section.outline()["paragraphs"]:
                _clean(line)
    except ValueError:
        raise Conflict(
            "研究问题、体系名或方案文字中含不宜分享的路径、链接、坐标或特殊字符，请先核对原项目。"
        ) from None
    return parts


def _files(store, p, include):
    for item in p["files"]:
        if include or item["scope"] in ("plan", "structure"):
            store.file(p, item)


def _package(store, p, plan, q, day):
    title = q.title or "研究方案"
    parts = _design(p, plan)
    notes = ["分享前请复核标题、体系名、研究方向及条件。所选记录摘要与题录也会随稿交付。"]
    if not plan["ready"]:
        notes.append("仅供研究规划，请先核对仍缺少的输入或验证条件。")
    files = {}
    citations, index = research_sources.sections(p, plan, q, day, files)
    _files(store, p, q.include_results)
    progress, n = research_runs.section(store, p, plan, q.include_results)
    counts = {
        "systems": len(p["systems"]),
        "results": n,
        "references": len(index["references"]),
        "bibliography": len(index["bibliography"]),
    }
    if q.include_results and not n:
        notes.append("未见当前方案的计算或导入记录，拟开展的步骤不代表已经执行。")
    if not counts["references"]:
        notes.append("本次无严格文献随附，请补核原文方法与分区依据。")
    if counts["bibliography"]:
        notes.append("普通书目单独编号，仅供补读。同一论文可能在两组分别出现。")
    credits = Section(
        "软件与版本",
        [
            f"软件来源　{attribution.NAME} {__version__}　　核对日期　{day.isoformat()}",
            f"{attribution.CREDIT}　{attribution.SOURCE}",
            "下载、使用、修改和分发均须注明来源。非商业免费，商用须事先另获书面许可。",
        ],
        credit=True,
    )
    parts.extend([progress, *citations, credits])
    sections = [part.outline() for part in parts]
    files["index.json"] = encode(
        {"title": title, "plan": plan["title"], "version": __version__, **index}
    )
    if len(files["index.json"]) > 4 * 1024**2 or len(encode(sections)) > 2 * 1024**2:
        raise Conflict("方案内容过长，请精简已保存的题录或分组交付，内容未截断。")
    files["research-plan.docx"] = document(title, parts)
    files["README.txt"] = (
        _INSTRUCTIONS
        + "\n"
        + attribution.NAME
        + " · "
        + attribution.AUTHOR
        + " · "
        + attribution.SOURCE
        + "\n"
        + attribution.TERMS
        + "\n"
    ).encode()
    data = review_zip(files, KIND, commit=build_commit(), as_of=day.isoformat(), counts=counts)
    view = {
        "plan_id": plan["id"],
        "title": title,
        "plan_title": plan["title"],
        "ready": plan["ready"],
        "counts": counts,
        "sections": sections,
        "files": sorted(files),
        "warnings": notes,
    }
    return view, data, sha256(files["SHA256SUMS"]).hexdigest()


def _read(store, pid):
    return project_indexes.read_index(store, pid, project_indexes.MAX_PROJECT)


def _respond(store, previews, pid, q):
    raw = _read(store, pid)
    p = decode(raw.decode("utf-8"))
    if (
        p["id"] != pid
        or type(p["schema_version"]) is not int
        or p["schema_version"] != 1
        or p["version"] not in project_indexes.VERSIONS
        or sum(plan["id"] == q.plan_id for plan in p["plans"]) != 1
    ):
        raise Conflict(_STALE)
    plan = workflow.same_plan(p, q)
    size, count = storage.usage(p)
    if not (0 <= size <= storage.MAX_TOTAL and 0 <= count <= storage.MAX_FILES):
        raise Conflict("项目文件已超过存储预算，请检查原始项目。")
    day = reference_day.current()
    view, data, checksum = _package(store, p, plan, q, day)
    proof = {
        "input": q.model_dump(exclude={"preview_id"}),
        "snapshot": sha256(raw).hexdigest(),
        "checksum": checksum,
    }
    if _read(store, pid) != raw or reference_day.local_day() != day:
        raise Conflict(_STALE)
    if isinstance(q, Download):
        previews.verify(KIND, p, proof, q.preview_id)
        _files(store, p, q.include_results)
        if _read(store, pid) != raw or reference_day.local_day() != day:
            raise Conflict(_STALE)
        previews.verify(KIND, p, proof, q.preview_id)
        return Response(
            data,
            media_type="application/zip",
            headers={"Content-Disposition": 'attachment; filename="MolWeave-research-doc.zip"'},
        )
    scope = (KIND, pid)
    previews.discard_scope(scope)
    receipt = previews.issue(KIND, p, proof, scope=scope)
    return dict(view, preview_id=receipt["preview_id"], expires_in=previews.TTL)


def register(app, route, store, jobs, previews):
    def handle(pid, q):
        jobs.claim(pid)
        try:
            return _respond(store, previews, pid, q)
        except (
            OSError,
            Missing,
            ValueError,
            TypeError,
            ArithmeticError,
            RecursionError,
            RuntimeError,
            KeyError,
            IndexError,
            AttributeError,
            StopIteration,
        ):
            raise Conflict(_DAMAGED) from None
        finally:
            jobs.release(pid)

    def endpoint(model):
        async def respond(pid: str, request: Request):
            body = await request.body()
            try:
                if len(body) > MAX_BYTES:
                    raise ValueError
                query = model.model_validate(decode(body.decode("utf-8")))
            except (ValueError, TypeError, RecursionError, OverflowError):
                raise ValueError(INVALID) from None
            return await run_in_threadpool(handle, pid, query)

        return respond

    for path, model in zip(ACTIONS, (Preview, Download), strict=True):
        app.post(route + path)(endpoint(model))
