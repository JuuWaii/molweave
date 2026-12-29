"""Juxtapose *portable* evidence by DOI without electing a winning record."""

from __future__ import annotations

import csv
import io
import json
import re
import unicodedata
from html import escape

from ..review_archive import build_commit, review_zip
from . import checklist_export as portable
from .checklist import COVERAGE, SOURCES

NOTES = [
    "每列来自一个项目的当前方案。P 号按选择顺序，行号按当日文献核对清单。只用各自已保存的证据、分区表、筛选和严格勾选。",
    "相同规范 DOI 仅用于并排。题录字段不同时先核出版记录。缺少可用 DOI 的条目逐条独列，不按同名或刊名合并。",
    "未列表示该方案的清单中没有这一条，不代表不支持。部分合格只计已列项目中有的合格、有的不合格。未列不参与判定。",
    "近两年含首尾两天，发表日须完整。SCIE 单查。JCR JIF 按数据年及学科，中科院大类按历史版（最晚 2025 年），不能相互替代。",
    "严格合格只涉及已核步骤，不能推及整个方案。待补项可重叠，篇数不能评价方法优劣。普通书目不作严格证据，校补副本沿用原条目计一次。",
    "本次仅核对文献条件，不验证计算文件或运行状态。正式引用须回对应项目复核并导出。",
    "用户核对的具体方法、定位与备注以及用户分区表出处仅在原项目查看。请按 P 号、题名和 DOI 回到原文核对。",
]
# Bibliographic fields are plain data. The existing export protects file names,
# addresses, credentials and free attestation fields. Also protect pasted local
# handles, coordinate lines and additional secret-like prefixes in old projects.
_PRIVATE = re.compile(
    r"(?i)(?:密钥|口令|密码|passwd|credential|cookie|signature)\s*[:=]|"
    r"(?:^|\s)[a-z]{1,2}(?:\s+[-+]?(?:\d+\.?\d*|\.\d+)(?:[de][-+]?\d+)?){3}(?:\s|$)|"
    r"(?<![a-f0-9])[a-f0-9]{32}(?![a-f0-9])|gh[pousr]_[a-z0-9]{10,}"
)


def _text(value):
    if not isinstance(value, str) or len(value) > 4096:
        raise ValueError
    text = portable._portable(value)
    return "仅原项目可查" if _PRIVATE.search(unicodedata.normalize("NFKC", text)) else text


def json_bytes(data):
    return json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()


# These two generated plan summaries contain system-specific atom counts,
# site numbers and electron counts. Only the scope belongs in a shared review.
_SCOPE = {
    "li-pbe0-svp": "单锂含氧簇，气相整簇 RKS 固定几何单点。不能据此确认片段相互作用。",
    "li-cp-pbe0-svp": "气相 Li⁺ 与其余中性配体整体的固定几何相互作用，反平衡步骤须独立核实。",
}


def column(index, plan, checklist):
    """Mask free fields before joining, even in the local preview."""
    view = portable._shared_view(checklist)
    label = view["plan"]
    label.update(
        title=_text(plan.get("title") or plan["id"]),
        summary=_text(_SCOPE.get(plan["id"], plan.get("summary", ""))),
    )
    for k in ("method", "basis"):
        label[k] = _text(label[k])
    # Those fields repeat in every CSV row. Bound the expanded length too.
    if any(len(label[k]) > 512 for k in ("title", "method", "basis")):
        raise ValueError
    for pos, (original, row) in enumerate(zip(checklist["rows"], view["rows"], strict=True), 1):
        # Keep the exact evidence from *this* checklist. In particular the same
        # DOI and PMCID can support different steps, including different methods.
        row.update(project=index, position=pos, date_status=original["date_status"])
        for key in ("title", "journal", "volume", "issue", "pages", "article_number"):
            row[key] = _text(row[key])
        for ranks in row["rankings"].values():
            for rank in ranks:
                rank["category"] = _text(rank["category"])
        if row["evidence_type"] == "user":
            row.update(
                cited_method="见原项目",
                cited_basis="见原项目",
                locator="见原项目",
                relevance="用户核对原文。请在对应项目核对方法、基组、位置和差异。",
            )
    return view


def _differences(records):
    """Compare displayed values, not judgements. Never infer a common title."""
    fields = {
        "title": "题名",
        "journal": "刊名",
        "date": "日期或精度",
        "volume": "卷",
        "issue": "期",
        "pages": "页码",
        "article_number": "文章号",
        "document_type": "类型",
    }
    if len(records) < 2:
        return []
    issues = []
    for k, name in fields.items():
        values = {r[k] for r in records}
        if len(values) > 1:
            if k == "date" and len({v[:4] for v in values if v}) > 1:
                name = "年份"
            issues.append(name)
    if len({tuple(sorted(r["issns"])) for r in records}) > 1:
        issues.append("ISSN")
    return issues


def matrix(columns):
    """A group is an ordered collection of originating rows, never a new citation."""
    first = columns[0]
    result = {k: first[k] for k in ("software", "as_of", "window_start")}
    projects, groups, seen = [], [], {}
    for i, col in enumerate(columns, 1):
        if col["as_of"] != first["as_of"] or col["window_start"] != first["window_start"]:
            raise ValueError
        projects.append(
            {
                "index": i,
                "plan_id": col["plan"]["id"],
                "plan": col["plan"],
                "saved_filter": col["saved_filter"],
                "summary": col["summary"],
            }
        )
        for r in col["rows"]:
            key = r["doi"]
            if not key or key not in seen:
                group = {"id": len(groups) + 1, "doi": key, "records": []}
                groups.append(group)
                if key:
                    seen[key] = group
            else:
                group = seen[key]
            group["records"].append(r)

    counts = {
        "records": 0,
        "groups": len(groups),
        "shared": 0,
        "all": 0,
        "partial": 0,
        "invalid": 0,
        "conflicts": 0,
        "no_doi": 0,
    }
    for group in groups:
        records = group["records"]
        group["differences"] = _differences(records)
        present = {r["project"] for r in records}
        eligible = {r["project"] for r in records if r["eligible"]["saved"]}
        counts["records"] += len(records)
        counts["shared"] += len(present) > 1
        counts["all"] += len(present) == len(projects)
        counts["partial"] += 0 < len(eligible) < len(present)
        counts["invalid"] += any(r["selected"] and not r["eligible"]["saved"] for r in records)
        counts["conflicts"] += bool(group["differences"])
        counts["no_doi"] += not group["doi"]
    return dict(result, projects=projects, groups=groups, counts=counts, notes=NOTES)


def _missing(group, projects):
    present = {r["project"] for r in group["records"]}
    return "、".join("P" + str(p["index"]) for p in projects if p["index"] not in present)


def _csv(view):
    stream = io.StringIO(newline="")
    writer = csv.writer(stream, quoting=csv.QUOTE_ALL)
    for group in view["groups"]:
        missing = _missing(group, view["projects"])
        for r in group["records"]:
            p = view["projects"][r["project"] - 1]
            fields = portable._csv_row(
                {**view, **p, "notes": ["本项目独立核验，按 DOI 并排。口径详见 index.html。"]}, r
            )
            entry = {
                "组号": group["id"],
                "项目序号": f"P{p['index']}",
                "原清单行": r["position"],
                "方案": p["plan"]["title"],
                "本组未列项目": missing,
                "题录差异提示": "、".join(group["differences"]),
                "方法覆盖": COVERAGE.get(r["coverage"], "仅普通书目" if r["ordinary_only"] else "待核"),
                **fields,
            }
            if stream.tell() == 0:
                writer.writerow(entry.keys())
            writer.writerow(map(portable._cell, entry.values()))
    return stream.getvalue().encode("utf-8-sig")


def download(view):
    """Caller supplies only the anonymized matrix, before adding UI handles."""
    files = {
        "evidence.json": json_bytes(view),
        "evidence.csv": _csv(view),
        "index.html": _html(view),
        "README.txt": (
            "机理谱 · 跨项目文献证据对照\n\n"
            "先解压，用浏览器打开 index.html，可离线查找 DOI 或打印。"
            "按组号、P 号和原清单行在 evidence.csv 查原值。evidence.json 保留所有对照字段、分区明细和缺项。"
            "全包包括本次项目全部清单，未按界面搜索和筛选缩小。\n\n"
            + "\n".join(view["notes"])
            + "\n\n严格引用请回各项目保存勾选后导出。普通书目可另用“跨项目合并书目”。"
            "software/ 仅为软件引用，请保留 LICENSE 和 NOTICE。SHA256SUMS 用于检查文件变动，不能证明资料的真实性。\n"
        ).encode(),
    }
    return review_zip(
        files,
        "evidence-compare",
        commit=build_commit(),
        as_of=view["as_of"],
        projects=len(view["projects"]),
        counts=view["counts"],
    )


_STYLE = """
*{box-sizing:border-box}body{max-width:76rem;margin:auto;padding:1.5rem;color:#1d2d33;
font:1rem/1.55 system-ui,sans-serif;overflow-wrap:anywhere}
h1,h2,p{margin:.36rem 0}h1{font-size:1.65rem}h2{font-size:1.18rem}
h2,thead{color:#134751}header,section,footer{margin:1rem 0}
section{border-top:2px solid #347d82;padding-top:.6rem}table{border-collapse:collapse;width:100%;
table-layout:fixed}th,td{text-align:left;vertical-align:top;padding:.6rem;border:1px solid #bdced2}
thead{background:#e9f2f4}th:first-child{width:23%}b{font-weight:650}
small{color:#40545a;font-size:.9em}li{margin:.2rem 0}
aside{padding:.65rem;background:#f9eedc;color:#783802}
@media screen and (max-width:45rem){body{padding:.7rem}tr,td,th{display:block}th:first-child{width:auto}
thead{display:none}tbody th{background:#e9f2f4}td{border-top:0}}
@media print{@page{margin:15mm}body{padding:0;font-size:9pt;line-height:1.38}
h2,thead,aside,section>p{break-after:avoid}h2{font-size:11pt}
tr,li{break-inside:avoid}th,td{padding:4pt}p,h2{margin:.2em 0}section{margin:.7em 0;padding-top:.4em}}
"""


def _level(plan):
    return escape(" / ".join(v for v in (plan["method"], plan["basis"]) if v) or "表示方式待核")


def _project(project):
    plan = project["plan"]
    counts, saved = project["summary"], project["saved_filter"]
    scheme = "JCR JIF" if saved["scheme"] == "jcr" else "中科院大类"
    return (
        f'<tr><th scope="row">P{project["index"]} · {escape(plan["title"])}<br>{_level(plan)}</th>'
        f"<td>{escape(plan['summary']) or '请查看原方案限制'}<br>"
        f"<b>已保存条件</b>　{scheme} {' / '.join(saved['ranks'])}</td>"
        f"<td>清单 {counts['total']} 条，符合保存条件 {counts['saved']} 条<br>"
        f"已勾选 {counts['selected']} 条，其中失效 {counts['selected_invalid']} 条<br>"
        f"JCR 合格 {counts['jcr']} 条，中科院合格 {counts['cas']} 条</td></tr>"
    )


def _citation(sources, value):
    """Index identical public sources only, never per-project findings."""
    if not value:
        return ""
    return f"[{sources.setdefault(value, len(sources) + 1)}]"


def _rank_values(entries, sources):
    for r in entries:
        fields = [str(r["year"]), r["category"], r["rank"]]
        if r.get("position"):
            fields.append("名次 " + r["position"])
        if r.get("index"):
            fields.append(r["index"])
        if r.get("jif"):
            fields.append("JIF " + r["jif"] + _citation(sources, r.get("jif_source")))
        fields.append("分区达标" if r["rank_match"] else "分区未达标")
        if r["saved_match"]:
            fields.append("命中已存档位")
        yield " · ".join(fields) + _citation(sources, r["source"])


def _record(r, plan, sources):
    ok = r["eligible"]
    status = "不适用" if r["ordinary_only"] else "合格" if ok["saved"] else "不合格"
    choice = "未勾选" if not r["selected"] else "已勾选" if ok["saved"] else "勾选失效"
    origin = "仅普通书目" if r["ordinary_only"] else portable._TYPES[r["evidence_type"]]
    method = " / ".join(filter(None, (r["cited_method"], r["cited_basis"])))
    source = "、".join(SOURCES[s] for s in r["sources"] if SOURCES[s] != origin)
    ranks = []
    for key, label in (("jcr", "JCR JIF Q1/Q2"), ("cas", "中科院大类 1/2 区")):
        verdict = "不参与" if r["ordinary_only"] else "严格合格" if ok[key] else "严格条件未齐"
        detail = " | ".join(_rank_values(r["rankings"][key], sources))
        ranks.append(f"<p><b>{label} · {verdict}</b>　{escape(detail) or '无可用记录'}</p>")
    why = "、".join(i["label"] for i in r["issues"])
    scie = "不参与核验" if r["ordinary_only"] else "已核实" if r["scie"] else "未确认"
    return (
        f'<tr><th scope="row">P{r["project"]} · 原清单第 {r["position"]} 条<br>{_level(plan)}'
        f"<p>保存条件{status} · {choice}</p><small>{origin}　{escape(source)}</small></th>"
        f"<td><b>{escape(r['title']) or '缺题名'}</b>"
        f"<p>{escape(r['journal'])} · {escape(r['date']) or '日期未知'}</p>"
        f"<p>{escape(method) or ('仅普通书目' if r['ordinary_only'] else '文中方法待核')}　{escape(r['locator'])}</p>"
        f"<p>{escape(r['relevance'])}</p></td>"
        f"<td>SCIE {scie}　{escape(r['scie_evidence'])}"
        f"{_citation(sources, r['scie_source'])}{''.join(ranks)}"
        f"<p><b>各项待核</b>　{escape(why) or '未列缺项，仍须核对适用范围'}</p></td></tr>"
    )


def _section(g, projects, sources):
    missing = _missing(g, projects)
    notice = ""
    if g["differences"]:
        notice = (
            "<aside>题录有差异，请分别核对原值和出版版本 · " + "、".join(g["differences"]) + "</aside>"
        )
    if missing:
        notice += f"<p>本组在 {missing} 未列。缺项不能解释为研究结论。</p>"
    rows = "".join(_record(r, projects[r["project"] - 1]["plan"], sources) for r in g["records"])
    return (
        f"<section><h2>第 {g['id']} 组　{escape(g['doi']) or '无有效 DOI · 单独列示'}</h2>{notice}"
        "<table><thead><tr><th>方案与严格勾选</th><th>原题录与文中步骤</th>"
        f"<th>独立判据与缺项</th></tr></thead><tbody>{rows}</tbody></table></section>"
    )


def _html(view):
    projects, counts, software = view["projects"], view["counts"], view["software"]
    sources = {}
    sections = "".join(_section(g, projects, sources) for g in view["groups"])
    appendix = ""
    if sources:
        appendix = (
            "<h2>索引与分区出处</h2><ol>" + "".join(f"<li>{escape(s)}</li>" for s in sources) + "</ol>"
        )
    notes = "".join(f"<li>{escape(s)}</li>" for s in view["notes"])
    header = (
        '<!doctype html><html lang="zh-CN"><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        "<meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'none'; style-src 'unsafe-inline'\">"
        f"<title>跨项目文献证据对照 · 机理谱</title><style>{_STYLE}</style>"
        "<body><header><h1>跨项目文献证据对照</h1>"
        f"<p>核对日 {view['as_of']}　发表窗口 {view['window_start']} 至 {view['as_of']}</p>"
        f"<p>{len(projects)} 个项目　{counts['records']} 条记录　{counts['groups']} 组　"
        f"至少两项列出 {counts['shared']} 组　部分合格 {counts['partial']} 组　"
        f"题录有差异 {counts['conflicts']} 组　勾选失效 {counts['invalid']} 组</p>"
        "<table><thead><tr><th>项目与方案</th><th>适用范围与筛选</th><th>各自清单</th></tr></thead><tbody>"
        + "".join(_project(p) for p in projects)
        + f"</tbody></table><ul>{notes}</ul>"
        "<p>全文按各项目清单首次出现顺序排列。请用查找定位 DOI 或题名，方括号编号见文末出处。按组号和 P 号在 CSV 或 JSON 核对明细。</p>"
        "</header>"
    )
    return (
        header
        + sections
        + appendix
        + "<footer>软件引用与许可　"
        + escape(" · ".join(software.values()))
        + "</footer></body></html>"
    ).encode()
