"""Read-only comparison of explicitly chosen single points from one saved question."""

from __future__ import annotations

import re
import threading
from contextlib import ExitStack
from datetime import datetime
from decimal import Decimal, localcontext
from hashlib import sha256

from fastapi import Request
from pydantic import Field, model_validator
from starlette.concurrency import run_in_threadpool
from starlette.responses import Response

from . import complete_model as model
from . import frame_energies as points
from . import schema_versions, sibling_energy_files, sibling_geometry, workflow
from .assistant._protocol import decode
from .chemistry.context import GAS
from .models import Payload
from .sdf_group import fingerprint
from .storage import Conflict, Forbidden, Missing, check_id, safe_path
from .visual.formats import NUMBERS
from .visual.prepare import _formula

KIND = "sibling-energy"
MAX_BYTES = 24 * 1024
INVALID = "请选择同一文字问题下 2–12 个不同的模型，每个指定一次运行，并从中指定一个参照。"
_STALE = "原问题、模型或记录已变化，请重新查找后选择。"
_WRONG = "补结构来源或原问题不一致。请从原文字项目重新查找，并核对项目备份。"
_FILES = "原始输入、日志、结果或几何凭据不全，请在对应项目核对原件。"
_BAD = (
    LookupError,
    TypeError,
    AttributeError,
    ArithmeticError,
    RecursionError,
    OSError,
    ValueError,
    Missing,
)
PLAN = "pbe0-svp"
FACTOR = Decimal("2625.49964")


class Incompatible(ValueError):
    """A valid selection that cannot form a comparable series."""


class Index(Payload):
    updated_at: str = Field(min_length=1, max_length=64)


class Point(Payload):
    project_id: str = Field(pattern=r"^[a-f0-9]{32}$")
    run_id: str = Field(pattern=r"^[a-f0-9]{12}$")
    sha256: str = Field(pattern=r"^[a-f0-9]{64}$")


class Compare(Index):
    selections: list[Point] = Field(min_length=2, max_length=12)
    reference: int = Field(ge=1, le=12)

    @model_validator(mode="after")
    def distinct(self):
        if len({s.project_id for s in self.selections}) != len(self.selections) or self.reference > len(
            self.selections
        ):
            raise ValueError
        return self


class Inspect(Compare):
    """Atom inventory only. Never issue an export ticket for this operation."""


class Preview(Compare):
    metric: sibling_geometry.Metric | None = None

    @model_validator(mode="after")
    def explicit_axis(self):
        if "metric" in self.model_fields_set and self.metric is None:
            raise ValueError
        return self


class Export(Preview, model.Ticket):
    confirmed: bool


_MODELS = {
    "list": Index,
    "atoms": Inspect,
    "preview": Preview,
    "export": Export,
    "revoke": model.Ticket,
}
ACTIONS = tuple(f"/{KIND}/{name}" for name in _MODELS)


def _require(ok, message=_STALE):
    if not ok:
        raise Conflict(message)


def _time(value):
    dt = datetime.fromisoformat(value)
    _require(dt.tzinfo and dt.isoformat(timespec="milliseconds") == value and value.endswith("+00:00"))
    return value


def _source(parent, p):
    model.verify(p)
    origin = p["model_origin"]
    (old,) = parent["systems"]
    (system,) = p["systems"]
    (st,) = p["structures"]
    suffix = " · 教学模型" if origin["source"] == "example" else " · 补充结构"
    _require(
        p["version"] in schema_versions(103)
        and origin["source_project_id"] == parent["id"]
        and origin["system_id"] == old["id"] == system["id"] == st["id"] == "s1"
        and p["direction"] == parent["direction"]
        and p["solvent"] == parent.get("solvent", "")
        and system["name"] == old["name"]
        and system["role"] == old["role"]
        and p["name"] == old["name"][: 128 - len(suffix)] + suffix
        and (
            "model_question_sha256" not in p
            or p["model_question_sha256"] == model.question_binding(parent)
        ),
        _WRONG,
    )
    return system, st


def _plan_reason(p, system, st):
    if system["format"] != "xyz" or st["periodic"] or st["cell"] or any(st["pbc"]):
        return "仅支持非周期 XYZ 分子。"
    if system["charge"] != 0 or system["multiplicity"] != 1:
        return "需要核实中性、单重态的输入。"
    if p["solvent"].strip().casefold() not in GAS or p.get("solvent_model"):
        return "本对照只收气相项目。"
    if not p["selected_plan_id"]:
        return "尚未选择方案。请打开模型核对可用方案。"
    if p["selected_plan_id"] != PLAN:
        return "当前方案不属于气相 PBE0/def2-SVP 单点。"
    plan = workflow.selected(p)
    if not (
        plan["ready"] is True
        and plan["task"] == "pyscf-sp"
        and plan["engines"] == ["pyscf"]
        and plan["system_ids"] == ["s1"]
        and plan["method"] == "PBE0"
        and plan["basis"] == "def2-SVP"
    ):
        return "当前方案的单点设置或就绪状态不符。"
    return ""


def _artifacts(store, p, row, *, rehash=False):
    rid = row["run_id"]
    folder = f"results/{rid}/output/"
    fields = row["cube_fields"]
    _require(fields and set(fields) <= {"density", "homo"}, _FILES)
    names = {"s1-pyscf-job.json", "s1-pyscf.out", "s1-pyscf-result.json"}
    names.update(f"s1-pyscf-{k}.cube" for k in fields)
    files = points._outputs(p, rid)
    _require(len(files) <= len(names) + 1 and sum(f["size"] for f in files) <= 16 * 1024**2, _FILES)
    paths = {f["path"] for f in files}
    _require(
        len(files) == len(paths)
        and paths - {folder + "s1-pyscf-stderr.txt"} == {folder + n for n in names},
        _FILES,
    )
    for f in files:
        _require(
            f["scope"] == "result"
            and f["run_id"] == rid
            and f["system_id"] == "s1"
            and type(f["size"]) is int
            and f["size"] >= 0,
            _FILES,
        )
        if rehash:
            store.file(p, f)
        else:
            path = safe_path(store.project_dir(p["id"]), f"files/{check_id(f['bundle'])}/{f['path']}")
            _require(path.stat().st_size == f["size"], _FILES)


def _run_reason(store, p, row):
    if row["status"] != "success":
        return "运行未成功。"
    if not (
        row["engine"] == row["source"] == "pyscf"
        and row["plan_id"] == PLAN
        and row["system_id"] == "s1"
        and row["method"] == "PBE0"
        and row["basis"] == "def2-SVP"
    ):
        return "来源或计算条件不符。"
    try:
        (event,) = (e for e in p["events"] if e.get("run_id") == row["run_id"])
        last = max(i for i, e in enumerate(p["events"]) if e["action"] == "select")
        if (
            event not in p["events"][last + 1 :]
            or event["action"] != "pyscf"
            or event["plan_id"] != PLAN
            or event["statuses"] != ["success"]
        ):
            return "请使用本次选择方案后的成功单点。"
        bound = p["version"] in schema_versions(105) or "model_point_sha256" in event
        if bound and event.get("model_point_sha256") != points.point_receipt(
            p, workflow.selected(p), row, model.binding(p)
        ):
            return "单点记录与本机运行回执不符。"
        _artifacts(store, p, row)
    except (*_BAD, Conflict):
        return _FILES
    return ""


def _entry(store, parent, p):
    system, st = _source(parent, p)
    pid = check_id(p["id"])
    symbols = [a["element"] for a in st["atoms"]]
    _require(symbols and all(e in NUMBERS for e in symbols))
    formula = _formula(symbols)
    _require(
        re.fullmatch(r"[A-Za-z0-9]{1,256}", formula)
        and formula == st["formula"]
        and (p["selected_plan_id"] is None or re.fullmatch("[a-z0-9-]{1,128}", p["selected_plan_id"]))
        and all(
            x is None or type(x) is int and abs(x) <= 999
            for x in (system["charge"], system["multiplicity"])
        )
    )
    reason = _plan_reason(p, system, st)
    runs = []
    if not reason:
        try:
            model._check_coordinates(store, p)
        except (*_BAD, Conflict):
            reason = "结构原件或 XYZ 摘要不符，请检查项目备份。"
    if not reason:
        revision = fingerprint([model.question_binding(parent), parent["updated_at"], p])
        seen = set()
        for row in p["results"]:
            rid = row["run_id"]
            _require(re.fullmatch("[a-f0-9]{12}", rid) and rid not in seen)
            seen.add(rid)
            runs.append(
                {
                    "run_id": rid,
                    "recorded_at": _time(row["recorded_at"]),
                    "sha256": fingerprint([revision, rid]),
                    "reason": _run_reason(store, p, row),
                }
            )
        if not runs:
            reason = "尚无单点记录。请在模型项目核对输入并自行决定是否运行。"
    return {
        "project_id": pid,
        "created_at": _time(p["created_at"]),
        "updated_at": _time(p["updated_at"]),
        "source": p["model_origin"]["source"],
        "formula": formula,
        "atom_count": len(st["atoms"]),
        "charge": system["charge"],
        "multiplicity": system["multiplicity"],
        "xyz_sha256": sha256(st["xyz"].encode()).hexdigest(),
        "plan_id": p["selected_plan_id"],
        "reason": reason,
        "runs": runs,
    }


def _list(store, parent, anchor):
    projects = []
    warnings = ["清单只核对登记、结构和文件是否齐备。选择后再逐份重读单点原件。"]
    skipped = total = 0
    for p in store.manifests():
        origin = p.get("model_origin")
        if not isinstance(origin, dict) or origin.get("source_project_id") != parent["id"]:
            continue
        total += len(p["results"]) if isinstance(p.get("results"), list) else 0
        if len(projects) + skipped >= 256 or total > 1024:
            raise Incompatible(
                "同一问题最多核对 256 个模型、1024 条记录。请在只含所需项目的本机副本复核。"
            )
        try:
            projects.append(_entry(store, parent, p))
        except (*_BAD, Conflict):
            skipped += 1
    if skipped:
        warnings.append(f"{skipped} 个关联项目的来源、原问题或登记无法核对，未列入。请检查本机备份。")
    projects.sort(key=lambda x: (x["created_at"], x["project_id"]))
    return {
        "parent_id": parent["id"],
        "updated_at": anchor["updated_at"],
        "projects": projects,
        "warnings": warnings,
    }


def _read(store, parent, p, pick, index):
    entry = _entry(store, parent, p)
    _require(not entry["reason"], entry["reason"])
    (run,) = (r for r in entry["runs"] if r["run_id"] == pick.run_id)
    _require(not run["reason"], run["reason"])
    _require(run["sha256"] == pick.sha256)
    (system,) = p["systems"]
    query = model.Query(
        plan_id=parent["selected_plan_id"],
        updated_at=parent["updated_at"],
        system_id="s1",
        source=entry["source"],
        format="xyz",
        charge=0,
        multiplicity=1,
        text="" if entry["source"] == "example" else system["text"],
    )
    # Reparse the archived original, not a mutable table, before rebuilding the SCF job.
    proposal, _ = model.prepare(parent, query)
    keys = ("name", "direction", "solvent", "systems", "structures", "model_origin")
    _require(fingerprint([proposal[k] for k in keys]) == fingerprint([p[k] for k in keys]), _WRONG)
    expected = workflow.find(proposal["plans"], PLAN)
    _require(expected["ready"] is True and expected["id"] == PLAN)
    (row,) = (r for r in p["results"] if r["run_id"] == pick.run_id)
    try:
        settings, result = points.replay_point(store, p, row)
        _require(settings["reference"] == "RKS" and settings["grid_level"] == 3)
    except (*_BAD, Conflict):
        raise Conflict(
            f"第 {index} 项的输入、几何、收敛记录或输出未通过原件复核。请重新查找。"
        ) from None
    atoms = tuple((a["element"], a["x"], a["y"], a["z"]) for a in proposal["structures"][0]["atoms"])
    item = {
        "index": index,
        "project_id": pick.project_id,
        "run_id": pick.run_id,
        "recorded_at": run["recorded_at"],
        "xyz_sha256": entry["xyz_sha256"],
        "input_sha256": row["input_sha256"],
        "output_sha256": row["output_sha256"],
        "result_sha256": result,
        "energy_eh": str(row["energy_eh"]),
    }
    return item, atoms, settings, row


def _relative(rows, reference):
    ref = Decimal(rows[reference - 1]["energy_eh"])
    with localcontext() as ctx:
        ctx.prec = 360
        for item in rows:
            value = (Decimal(item["energy_eh"]) - ref) * FACTOR
            item["relative_kj_mol"] = format(value, "f") if value else "0"


def _compare(store, parent, projects, q):
    rows = []
    checked = []
    models = []
    metric = q.metric if isinstance(q, Preview) else None
    seen = set()
    warnings = [
        "横轴是手选顺序，零点为指定参照。只比较固定几何的气相电子能，不推断速率、过渡态或能垒。",
        "请核实物种、同编号原子和模型来源。相同元素顺序不保证构象等价，小差值还受数值精度影响。",
    ]
    for i, pick in enumerate(q.selections, 1):
        p = projects[pick.project_id]
        item, atoms, settings, row = _read(store, parent, p, pick, i)
        elements = tuple(a[0] for a in atoms)
        if i == 1:
            order, control = elements, settings
            formula = p["structures"][0]["formula"]
        elif elements != order:
            raise Incompatible(f"第 {i} 项的组成或元素顺序不同，请核实原子编号。")
        elif settings != control:
            raise Incompatible(f"第 {i} 项的引擎版本、数值库或单点控制不同，不能合并对照。")
        if atoms in seen or item["xyz_sha256"] in seen or item["input_sha256"] in seen:
            raise Incompatible(f"第 {i} 项与已选模型的坐标或作业输入重复，请只保留一次。")
        seen.update((atoms, item["xyz_sha256"], item["input_sha256"]))
        rows.append(item)
        checked.append((p, row))
        if isinstance(q, Inspect) or metric:
            models.append(
                {
                    **{k: item[k] for k in ("index", "project_id", "run_id", "xyz_sha256")},
                    "original_sha256": p["model_origin"]["structure_sha256"],
                    "coordinates": [list(atom[1:]) for atom in atoms],
                }
            )
    if isinstance(q, Inspect):
        return {"elements": list(order), "models": models}, checked
    if any("model_question_sha256" not in p for p, _ in checked):
        warnings.append(
            "旧模型未记录原问题全文摘要。已按来源编号、体系名、角色、研究方向和溶剂核对，请另查旧备份。"
        )
    if any(p["model_origin"]["source"] == "example" for p, _ in checked):
        warnings.append("所选项含内置教学模型，请核对其是否适合原问题。")
    _relative(rows, q.reference)
    data = {
        "reference": q.reference,
        "method": "PBE0",
        "basis": "def2-SVP",
        "grid_level": 3,
        "charge": 0,
        "multiplicity": 1,
        "formula": formula,
        "atom_count": len(order),
        "versions": control["versions"],
        "factor": float(FACTOR),
        "rows": rows,
        "warnings": warnings,
    }
    if metric:
        if max(metric.atoms) > len(order):
            raise Incompatible(f"请从原件中的 1 至 {len(order)} 号原子选择，编号不能重复。")
        data["geometry"] = sibling_geometry.measure(metric, order, models)
        warnings[0] = (
            "按原始 XYZ 的原子行号从 1 编号。横轴取几何实值，纵轴为相对指定参照的气相电子能。"
            "各点独立，不能据此认定成键、连续路径、实验势垒、速率或自由能。"
        )
        warnings.append(sibling_geometry.DEFINITIONS[metric.kind])
        if any(v["value"] is None for v in data["geometry"]["values"]):
            warnings.append("横坐标未定义的项只在表中保留，不补零。能量仍可作参照。")
    return data, checked


def _respond(store, jobs, previews, pid, q):
    with ExitStack() as stack:
        projects = {pid: stack.enter_context(jobs.writing(pid))}
        anchor = projects[pid]
        # Do not retire a concurrent export if the initial project claim failed.
        if isinstance(q, Export):
            stack.callback(previews.discard, q.preview_id, scope=(KIND, pid))
        _require(anchor["updated_at"] == q.updated_at)
        key = anchor.get("model_origin", {}).get("source_project_id", pid)
        if key != pid:
            projects[key] = stack.enter_context(jobs.writing(key))
        parent = projects[key]
        _require(
            "model_origin" not in parent
            and len(parent["systems"]) == 1
            and parent["systems"][0]["format"] == "description"
            and not parent["structures"],
            "请从单一文字体系的原项目或它直接补出的模型进入。",
        )
        if key != pid:
            _source(parent, anchor)
        if not isinstance(q, Compare):
            return _list(store, parent, anchor)
        for pick in q.selections:
            if pick.project_id not in projects:
                projects[pick.project_id] = stack.enter_context(jobs.writing(pick.project_id))
        proof = {"selections": [s.model_dump() for s in q.selections], "reference": q.reference}
        if isinstance(q, Preview) and q.metric:
            proof["metric"] = q.metric.model_dump()
        if isinstance(q, Export):
            previews.verify(KIND, anchor, proof, q.preview_id)
        data, checked = _compare(store, parent, projects, q)
        if isinstance(q, Export):
            package = sibling_energy_files.archive(data)
        for p, row in checked:
            model._check_coordinates(store, p)
            _artifacts(store, p, row, rehash=True)
        for k, p in projects.items():
            _require(fingerprint(store.load(k)) == fingerprint(p))
        if isinstance(q, Export):
            previews.consume(KIND, anchor, proof, q.preview_id)
            return Response(
                package,
                media_type="application/zip",
                headers={"Content-Disposition": 'attachment; filename="MolWeave-sibling-energy.zip"'},
            )
        if isinstance(q, Inspect):
            return data
        key = previews.issue(KIND, anchor, proof, scope=(KIND, pid))["preview_id"]
        return {**data, "preview_id": key, "expires_in": previews.TTL}


def register(app, route, store, jobs, previews):
    capacity = threading.BoundedSemaphore(2)

    def respond(pid, action, body):
        scope = KIND, pid
        args = None
        try:
            args = decode(body.decode("utf-8"))
            q = _MODELS[action].model_validate(args)
        except (ValueError, TypeError, RecursionError, OverflowError):
            if (
                action == "export"
                and isinstance(args, dict)
                and isinstance(args.get("preview_id"), str)
            ):
                previews.discard(args["preview_id"], scope=scope)
            if isinstance(args, dict) and "metric" in args:
                raise ValueError(
                    "请核对所选模型、参照和几何量。距离选 2 个、夹角选 3 个、有向高度和二面角选 4 个原子，编号从 1 起且不能重复。"
                ) from None
            raise ValueError(INVALID) from None
        if action == "revoke":
            previews.revoke(q.preview_id, scope=scope)
            return {"revoked": True}
        if isinstance(q, Export) and not q.confirmed:
            previews.discard(q.preview_id, scope=scope)
            raise Forbidden("请明确确认下载此次同源单点对照。")
        try:
            return _respond(store, jobs, previews, pid, q)
        except Incompatible:
            raise
        except _BAD:
            if isinstance(q, Export):
                previews.discard(q.preview_id, scope=scope)
            raise Conflict("原项目、模型或单点原件无法核对，请重新查找并检查本机备份。") from None

    def endpoint(action):
        async def post(pid: str, request: Request):
            heavy = action != "revoke"
            if heavy and not capacity.acquire(blocking=False):
                raise Conflict("本机正在复核其它单点，请稍后重试。")
            try:
                return await run_in_threadpool(respond, pid, action, await request.body())
            finally:
                if heavy:
                    capacity.release()

        return post

    for name, suffix in zip(_MODELS, ACTIONS, strict=True):
        app.post(route + suffix)(endpoint(name))
