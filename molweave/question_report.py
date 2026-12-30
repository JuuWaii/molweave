"""A self-contained research brief, built only from the local question preview."""

import io
from hashlib import sha256
from html import escape
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from . import __version__
from .attribution import ATTRIBUTION, notices, software_files
from .storage import encode

_PLAN = (
    "id",
    "title",
    "direction",
    "summary",
    "method",
    "basis",
    "cost",
    "rationale",
    "tradeoffs",
    "steps",
    "warnings",
    "keywords",
    "system_ids",
    "ready",
    "engines",
    "blockers",
    "task",
    "solvent_model",
    "continuum",
    "solvent",
    "solvent_zh",
    "convention",
    "purpose",
    "assumptions",
    "limitations",
    "recipe_version",
)
_ROW = ("id", "direction", "related", "public_terms", "notes", "next_step")
_SYSTEM = ("id", "format", "role", "charge", "multiplicity", "atom_count", "periodic", "fragment_count")
_ROLES = {
    "primary": "主体",
    "complex": "复合物",
    "fragment": "片段",
    "reactant": "反应物",
    "product": "产物",
    "ts": "过渡态初猜",
    "reference": "参照",
    "surface": "表面",
    "adsorbate": "吸附物",
    "bulk": "体相",
    "polymer": "聚合物",
}
_ENGINES = {
    "cp2k": "CP2K",
    "pyscf": "PySCF",
    "gaussian": "Gaussian",
    "rdkit": "RDKit",
    "xtb": "GFN2-xTB",
    "xtb-alpb": "GFN2-xTB / ALPB",
}
_STYLE = """
*{box-sizing:border-box}body{margin:auto;padding:2em 5%;max-width:1040px;color:#17343b;
font:16px/1.68 system-ui,sans-serif;overflow-wrap:anywhere}header{border-bottom:3px solid #146761}
h1,h2,h3{line-height:1.35;margin:.5em 0;break-after:avoid}h1{font-size:2em}h2{font-size:1.4em}
p{margin:.4em 0}ul,ol{margin:.3em 0 .8em;padding-left:1.4em}li{break-inside:avoid}
header b,section h2,article b{color:#11665e}article{border-top:1px solid #baced0;padding:.9em 0}
aside{padding:.8em 1em;background:#edf6f6;border-left:4px solid #146761;margin:.9em 0}
aside p,article p{break-inside:avoid}section{border-top:3px solid #146761;margin:1.5em 0}
small,footer{color:#466169}footer{margin-top:2em;border-top:1px solid #baced0;padding-top:.7em}
@media print{@page{margin:16mm}body{font-size:10pt;padding:0}section{break-before:page}
aside{break-inside:avoid}h1,h2,h3,small{break-after:avoid}footer{break-inside:avoid}}
"""


def _advice(item):
    return {
        "plan_id": item["plan_id"],
        "guide_id": item["guide_id"],
        "groups": [
            {k: group[k] for k in ("kind", "label", "terms", "reason")} for group in item["groups"]
        ],
        "focuses": [
            {k: focus[k] for k in ("id", "label", "terms", "reason")} for focus in item["focuses"]
        ],
        "notes": item["notes"],
    }


def _proposal(plan):
    proposal = {k: plan[k] for k in _PLAN if k in plan}
    if study := plan.get("surface_study"):
        proposal["surface_study"] = {
            **{k: study[k] for k in ("reason", "substrate", "comparison", "limit", "follow_up")},
            "references": [{k: row[k] for k in ("label", "detail")} for row in study["references"]],
        }
    return proposal


def document(view):
    # Never serialize a whole project or future plan extras such as local files or coordinates.
    return {
        "kind": "MolWeave-research-plan",
        "version": __version__,
        "software": ATTRIBUTION,
        "systems": [{k: s[k] for k in _SYSTEM} for s in view["systems"]],
        "warnings": [
            *view["warnings"],
            "本简报只列研究问题和规划建议。各方案的检索重点供分别试用，未检索或核实论文。",
            "部分方案列出原子编号、接触距离或晶胞体积等结构特征。分享前请检查题文与方案。",
            "继续时在工作台选择一个问题，新建独立项目。准备输入、确认计算和筛选文献分别进行。",
        ],
        "rows": [
            {
                **{k: row[k] for k in _ROW},
                "plans": [_proposal(p) for p in row["plans"]],
                "search_guides": [_advice(item) for item in row["search_guides"]],
            }
            for row in view["rows"]
        ],
    }


def _list(values, ordered=False):
    tag = "ol" if ordered else "ul"
    return f"<{tag}>" + "".join(f"<li>{escape(v)}</li>" for v in values) + f"</{tag}>"


def _system(s):
    count = f"{s['atom_count']} 个原子" if s["atom_count"] else "缺可用三维结构"
    charge = s["charge"] if s["charge"] is not None else "待确认"
    spin = s["multiplicity"] if s["multiplicity"] is not None else "待确认"
    fmt = "文字描述" if s["format"] == "description" else s["format"].upper()
    return " · ".join(
        (
            s["id"],
            _ROLES.get(s["role"], s["role"]),
            fmt,
            count,
            "周期" if s["periodic"] else "未标周期",
            f"电荷 {charge}",
            f"多重度 {spin}",
            f"输入分片 {s['fragment_count']} 组",
        )
    )


def _status(plan):
    if not plan["ready"]:
        return "仅规划" if plan["task"] == "manual" else "暂不可准备"
    return "可准备 · " + " / ".join(_ENGINES.get(k, k) for k in plan["engines"])


def _plan(plan, index, guide):
    tag = f"备选 {index}" if index else "当前首选"
    label = f"{plan['method']} · {plan['basis']} · 成本{plan['cost']}"
    blocks = [
        f"<article><small>{tag}　{escape(plan['id'])}　{escape(_status(plan))}</small>",
        f"<h3>{escape(plan['title'])}</h3><p><b>{escape(label)}</b></p>",
        f"<p>{escape(plan['summary'])}</p><p><strong>选择理由</strong>　{escape(plan['rationale'])}</p>",
    ]
    blocked = plan["blockers"]
    if blocked:
        blocks.append("<strong>缺项与限制</strong>" + _list(blocked))
    limits = dict.fromkeys(
        v
        for k in ("tradeoffs", "limitations", "assumptions", "warnings")
        for v in plan.get(k, [])
        if v not in blocked
    )
    if limits:
        blocks.append("<strong>适用条件与取舍</strong>" + _list(limits))
    if plan["steps"]:
        blocks.append("<strong>拟开展的步骤</strong>" + _list(plan["steps"], ordered=True))
    if plan["id"] != guide["plan_id"]:
        raise ValueError("检索建议与方案不一致，请重新预览。")
    blocks.append("<p><b>本方案的检索建议 · 尚未查询</b></p>")
    for items, label in ((guide["groups"], "分组与用词依据"), (guide["focuses"], "选一个重点试查")):
        if items:
            blocks.append(f"<strong>{label}</strong><ul>")
            blocks.extend(
                f"<li><b>{escape(item['label'])}</b>　{escape(' · '.join(item['terms']))}"
                f"<br><small>{escape(item['reason'])}</small></li>"
                for item in items
            )
            blocks.append("</ul>")
    blocks.append(_list(guide["notes"]))
    blocks.append("</article>")
    return "".join(blocks)


def _html(record):
    rows = record["rows"]
    blocks = [
        '<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">',
        (
            '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; '
            "style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'\">"
        ),
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        f"<title>研究路线简报 · 机理谱</title><style>{_STYLE}</style></head><body>",
        f"<header><b>MolWeave 机理谱　{escape(record['version'])}</b><h1>研究路线简报</h1></header>",
        f"<h2>同一组输入 · {len(rows)} 个问题</h2>",
        _list(_system(s) for s in record["systems"]),
    ]
    for row in rows:
        first = row["plans"][0]
        method = f"{first['method']} · {first['basis']} · {_status(first)}"
        related = "、".join(row["related"]).upper()
        note = f"<small>　与 {escape(related)} 同一首选，需分别核对</small>" if related else ""
        blocks.append(
            f"<aside><strong>{escape(row['id'].upper())}　{escape(row['direction'])}</strong>{note}"
            f"<p>{escape(method)} · 成本{escape(first['cost'])}</p><p>{escape(row['next_step'])}</p></aside>"
        )
    blocks.append(_list(record["warnings"]))
    for row in rows:
        blocks.append(f"<section><h2>{escape(row['id'].upper())}　{escape(row['direction'])}</h2>")
        if row["notes"]:
            blocks.append(_list(row["notes"]))
        blocks.append(f"<aside><b>下一步</b>　{escape(row['next_step'])}</aside>")
        pairs = zip(row["plans"], row["search_guides"], strict=True)
        blocks.extend(_plan(plan, i, guide) for i, (plan, guide) in enumerate(pairs))
        blocks.append("</section>")
    software = record["software"]
    blocks.append(
        "<footer>"
        + "<br>".join(escape(software[k]) for k in ("name", "copyright", "source", "terms", "license"))
        + "</footer></body></html>"
    )
    return "".join(blocks).encode("utf-8")


def archive(view):
    record = document(view)
    files = {
        "plan.json": encode(record).replace(b"<", b"\\u003c").replace(b">", b"\\u003e"),
        "index.html": _html(record),
        **notices(),
        **{f"software/{k}": data for k, data in software_files().items()},
    }
    files["SHA256SUMS"] = "".join(
        f"{sha256(data).hexdigest()}  {name}\n" for name, data in sorted(files.items())
    ).encode()
    output = io.BytesIO()
    with ZipFile(output, "w") as archive_file:
        for name, data in sorted(files.items()):
            archive_file.writestr(ZipInfo(name), data, compress_type=ZIP_DEFLATED)
    return output.getvalue()
