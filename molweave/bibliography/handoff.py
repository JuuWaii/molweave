"""Original training data and an inert, printable index of differences."""

import json
from html import escape

from ..literature.csl import _item
from ..literature.export import _record

_FORMATS = {"endnote": "EndNote Tagged (ENW)", "ris": "RIS", "csl-json": "CSL-JSON"}
_LABELS = {
    "matched": "可比字段相符",
    "changed": "字段变化",
    "missing": "副本缺少",
    "extra": "副本多出",
    "duplicate": "重复 DOI",
    "unresolved": "待辨",
    "skipped": "跳过",
}
_FIELDS = {
    "title": "题名",
    "authors": "署名",
    "journal": "刊名或载体",
    "date": "日期",
    "volume": "卷",
    "issue": "期",
    "pages": "页码",
    "article_number": "文章号",
    "doi": "DOI",
    "issn": "ISSN",
}


def _formats(rows):
    # Do not deduplicate. Repeated identifiers are part of the exercise.
    ris, enw, csl = [], [], []
    for i, row in enumerate(rows, 1):
        doi = row["doi"]
        r, e = _record(row, doi, general=True)
        ris.extend(line for line in r.splitlines(True) if not line.startswith("UR  -"))
        enw.extend(line for line in e.splitlines(True) if not line.startswith("%U "))
        item = _item(row, str(i), doi, "bibliography")
        item["note"] = "虚构练习，含模拟标识，勿用于引用。"
        csl.append(item)
    return {
        "ris": "".join(ris),
        "endnote": "".join(enw),
        "csl-json": json.dumps(csl, ensure_ascii=False, indent=2),
    }


def exercise():
    """The same two fictional libraries in all three supported representations."""
    originals = [
        {
            "title": "【虚构练习】" + title,
            "journal": "虚构材料读图练习",
            "year": 2012,
            "date": "2012-02-29",
            "volume": "7",
            "issue": "2",
            "authors": ["示例甲", "虚构光谱组", "Example, B."],
            "issn": "1234-5679",
            "doi": f"10.5555/mw-fictional-{i}",
            "article_number": "000502" if i == 1 else "",
            "pages": "" if i == 1 else f"{100 + i * 10}-{108 + i * 10}",
        }
        for i, title in enumerate(
            ("晶格振动谱", "玻璃折射率", "薄膜厚度", "氩气散射", "晶面间距", "介电响应", "硅片表面"), 1
        )
    ]
    a, b, c, _, e, f, g = originals
    edited = [
        c,
        {
            **a,
            "authors": [a["authors"][2], a["authors"][0]],
            "pages": "502",
            "article_number": "",
            "date": "",
        },
        {**b, "pages": "120-8"},
        e,
        {**e, "title": "【虚构练习】晶面间距的读法"},
        f,
        {**g, "doi": ""},
    ]
    return {"baseline": _formats(originals[:5]), "received": _formats(edited)}


def _indices(values):
    return "、".join(str(i) for i in values) or "—"


def _row(item):
    status = item["status"]
    details = "、".join(_FIELDS[k] for k in item["changes"])
    if status == "duplicate":
        details = "逐条对照，未自动分配" + (" · " + details if details else "")
    if status in ("unresolved", "skipped"):
        details = "请核查标识和必填字段"
    return (
        f"<tr><td>{_indices(item['baseline'])}</td><td>{_indices(item['received'])}</td>"
        f'<th scope="row">{_LABELS[status]}</th><td>{details or "—"}</td></tr>'
    )


def html(summary):
    """Only a redacted summary crosses this boundary. No file text, identifiers or hashes."""
    counts, order = summary["counts"], summary["order"]
    total = " · ".join(f"{label} {counts[key]}" for key, label in _LABELS.items())
    sequence = "相对次序有变化" if order["changed"] else "相对次序未变"
    if order["paired"] < 2:
        sequence = "不足两对，无法判断次序"
    body = "\n".join(_row(item) for item in summary["rows"])
    notes = "".join(f"<li>{escape(note)}</li>" for note in summary["warnings"])
    return f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>两份书目差异清单 · 机理谱</title>
<style>
body{{color:#192f3e;background:white;font:1rem/1.65 system-ui,sans-serif;margin:auto;max-width:56rem;padding:4%}}
header{{border-top:.35rem solid #13635e}}small,footer{{color:#395461}}h1{{font-size:1.65rem;margin:.25em 0}}
strong{{color:#105851}}p{{margin:.6em 0}}table{{border-collapse:collapse;width:100%;table-layout:fixed}}
th,td{{border-bottom:1px solid #9cb5b6;text-align:left;vertical-align:top;padding:.45em;overflow-wrap:anywhere}}
thead{{background:#e4f4ef}}tbody th{{font-weight:600}}ul{{padding-left:1.3em}}footer{{border-top:1px solid;margin-top:1em}}
thead th:nth-child(-n+2){{width:17%}}thead th:nth-child(3){{width:25%}}
@media screen and (max-width:30rem){{th,td{{padding:.5em .2em}}}}
@media print{{body{{font-size:10pt;padding:0}}tr{{break-inside:avoid}}thead{{display:table-header-group}}}}
</style></head><body>
<header><small>机理谱 MolWeave · {escape(summary["version"])} · 离线脱敏记录</small>
<h1>两份书目差异清单</h1>
<strong>基准 {_FORMATS[summary["baseline_format"]]} · {counts["baseline"]} 条
 → 副本 {_FORMATS[summary["format"]]} · {counts["received"]} 条</strong></header>
<p>{total}。按组计数，同一 DOI 的多条记录归在一组。</p>
<p>两侧唯一配对 {order["paired"]} 组，{sequence}。仅比较这些组的先后，增删造成的整体移位不算换序。</p>
<p>按两份文件各自的原始序号定位，跳过项也占序号。横线表示无对应位置或未列差异。</p>
<table><thead><tr><th scope="col">基准</th><th scope="col">副本</th><th scope="col">对照状态</th>
<th scope="col">变化或处理</th></tr></thead><tbody>{body}</tbody></table>
<ul>{notes}</ul><footer>本清单只含位置与差异类别。请用获授权的原件逐项核对，再决定是否更正。</footer>
</body></html>"""
