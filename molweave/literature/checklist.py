"""Explain a freshly evaluated reference selection without changing it."""

from __future__ import annotations

import re
from collections import Counter
from datetime import date

from .journal import journal_code
from .online import doi_key
from .rankings import confirms_li_cp
from .records import LABELS, TYPES, ordinary_only
from .search import window_start

RANKS = {"jcr": ("Q1", "Q2"), "cas": ("1", "2")}
SOURCES = {**LABELS, "manual": "人工录入", "reuse": "书目复用"}
COVERAGE = {
    "candidate": "仅供参照，未核实所选方法步骤",
    "method": "仅支持所核对的方法步骤，其他设置另核",
    "method_basis": "所列步骤的方法与基组一致，体系与其他条件另核",
    "analysis": "仅支持所列分析步骤，不能据此确认电子结构方法或基组",
    "sampling": "仅支持构象预筛，不能据此确定热力学布居",
    "user_review": "用户核对原文",
}
# Only describe the cited step. No claim about other calculations in the paper.
NO_BASIS = {
    "GFN2-xTB": "模型内置参数化轨道，无需另选基组，后续步骤另核",
    "TST": "速率理论步骤不另设轨道基组，底层电子结构计算另核",
    "ETKDG": "构象嵌入不适用轨道基组",
    "ETKDGv3 + MMFF94s": "构象嵌入与力场预筛不适用轨道基组",
    "MMFF94": "力场不适用轨道基组",
    "RMSD": "几何统计不适用轨道基组",
    "Rg": "几何统计不适用轨道基组",
    "锂离子 RDF": "分布统计不适用轨道基组",
    "参比电极换算": "参比换算不适用轨道基组",
}
NOTES = (
    "按当前方案和已保存的严格筛选统计。勾选仅指严格文献。人工校补或同一题录的副本沿用原条目计一次，独立普通书目不参与严格核验。",
    "近两年含起止日，发表日期须精确到日。SCIE 单独核查。JCR JIF 按数据年和学科，中科院大类按历史版本（最晚 2025 年），各自取当前生效的表。",
    "同一体系任一学科达到指定档位仍须满足其余条件。两套均可用指同一篇分别合格。每项按篇计数，待补项可重叠，不可相加。",
    "合格只支持已核对的步骤，不能推及整套方案或其他体系。下载包含全部题录，用户核对自由文字和受信表原始出处留在本机。",
)
# Keep codes and texts stable across the local view and both portable formats.
_ISSUES = {
    "ordinary_only": ("common", "仅普通书目", "请从独立检索或导入取得原始题录，再逐项核对。"),
    "non_journal": ("common", "非期刊论文或类型不明", "请核实是否有正式期刊论文或综述版本。"),
    "missing_doi": ("common", "缺有效 DOI", "查找出版社登记的 DOI。无 DOI 可保留为普通书目。"),
    "date_incomplete": ("common", "发表日期不完整", "请从正式来源取得具体发表日，不能补猜月日。"),
    "date_expired": ("common", "已早于两年窗口", "查找窗口内的同方法论文，旧文可作普通书目。"),
    "date_future": ("common", "发表日期晚于核对日", "请核实正式发表日，届时再核对。"),
    "metadata_incomplete": ("common", "题录不完整", "核对所缺的题录字段，重新取得完整原始记录。"),
    "metadata_conflict": ("common", "题录来源冲突", "比对各来源的年份、期刊及 ISSN，核对正式版本。"),
    "metadata_unverified": ("common", "题录尚未核对", "对照出版社题录核实作者、卷页或文章号及日期。"),
    "method_unverified": (
        "common",
        "方案方法步骤待核",
        "核对原文方法、基组或表示方式，注明步骤、差异及原文位置。",
    ),
    "identity_conflict": ("common", "刊名与 ISSN 不符", "先核对期刊全称及 ISSN，再核实收录和分区。"),
    "scie_missing": (
        "common",
        "缺 SCIE 依据",
        "单独核查 SCIE 收录并提供可追溯依据，分区不能代替索引。",
    ),
    "scie_other": ("common", "所列索引非 SCIE", "核实实际收录索引，ESCI 等不能充当 SCIE。"),
    "scie_conflict": ("common", "收录索引冲突", "比对各表的收录索引和依据，冲突解决前不可采用。"),
    "jcr_missing": (
        "jcr",
        "缺 JCR JIF 分区",
        "核对 ISSN、JIF 数据年和学科，必要时导入有出处的 JCR JIF 表。",
    ),
    "jcr_outside": ("jcr", "JCR JIF 未达 Q1/Q2", "核对当前数据年各学科分区，不借用其他年份的高分区。"),
    "cas_missing": (
        "cas",
        "缺中科院大类分区",
        "核对期刊和大类，必要时导入有出处的历史版分区表（最晚 2025 年）。",
    ),
    "cas_outside": ("cas", "中科院大类未达 1/2 区", "核对当前历史版大类分区，不以小类或其他榜单替代。"),
    "saved_rank": ("saved", "不在已保存档位", "如需采用其他合格档位，请调整严格筛选并重新勾选保存。"),
    "plan_gate": (
        "common",
        "单锂簇气相单点未核实",
        "需另核单锂含氧簇气相整簇固定几何 RKS PBE0 / def2-SVP 单点，内置方法参照不能替代。",
    ),
    "li_cp_gate": (
        "common",
        "单锂反平衡未核实",
        "需核实气相 Li⁺ 与中性配体整体的 RKS PBE0 / def2-SVP 反平衡校正。差分电子密度仍须另核。",
    ),
    "strict_gate": ("common", "未通过方案严格核验", "请返回原条目查看方案限定及完整证据，重新核对。"),
}


def issue(code):
    scope, label, action = _ISSUES[code]
    return {"code": code, "scope": scope, "label": label, "action": action}


def _date_info(ref, start, end):
    raw = str(ref.get("date") or ref.get("year") or "")
    precision = {4: "year", 7: "month", 10: "day"}.get(len(raw), "unknown")
    if re.fullmatch(r"[0-9]{4}(?:-[0-9]{2}(?:-[0-9]{2})?)?", raw):
        try:
            date.fromisoformat(raw + {4: "-01-01", 7: "-01", 10: ""}[len(raw)])
        except ValueError:
            precision = "unknown"
    else:
        precision = "unknown"
    if precision == "unknown":
        raw = ""
    # Compare only known components. A whole year may be outside the window
    # even though no exact publication date can be asserted.
    inside = precision == "day" and start <= raw <= end and ref.get("in_window") is True
    label = "日期不完整" if precision != "day" else "窗口内" if inside else "窗口外"
    return {
        "date": raw,
        "date_precision": precision,
        "in_window": inside,
        "date_status": f"发表 {raw or '日期未知'}，{label}（{start} 至 {end}，含两端）",
    }


def _metadata_missing(ref):
    missing = [
        label
        for key, label in (("title", "题名"), ("journal", "刊名或载体"), ("volume", "卷"))
        if not str(ref.get(key) or "").strip()
    ]
    authors = ref.get("authors")
    if not authors or not all(isinstance(a, str) and a.strip() for a in authors):
        missing.append("作者")
    if not any(str(ref.get(k) or "").strip() for k in ("pages", "page", "article_number")):
        missing.append("页码或文章号")
    if ref.get("metadata_incomplete") and not missing:
        missing.append("来源标记缺项、截断或冲突")
    return missing


def _issns(ref):
    """Retain usable identifiers from this citation, never a search filter or table."""
    codes = []
    for raw in (ref.get("issn"), *(ref.get("issns") or [])):
        if raw:
            try:
                code = journal_code(raw)
            except ValueError:
                continue
            if code not in codes:
                codes.append(code)
    return codes


def _rankings(ref, saved):
    groups = {"jcr": [], "cas": []}
    for scheme, group in groups.items():
        for rank in ref.get("rankings", {}).get(scheme, []):
            values = {
                key: str(rank.get(key) or "")
                for key in (
                    "rank",
                    "category",
                    "source",
                    "origin",
                    "position",
                    "jif",
                    "jif_source",
                    "index",
                    "index_source",
                )
            }
            for key in ("year", "release_year"):
                if rank.get(key):
                    values[key] = int(rank[key])
            values["rank_match"] = values["rank"] in RANKS[scheme]
            values["saved_match"] = scheme == saved["scheme"] and values["rank"] in saved["ranks"]
            group.append(values)
    return groups


def _issues(row, ref, saved, start, end):
    ordinary = row["ordinary_only"]
    if ordinary:
        yield "ordinary_only"
    journal = row["document_type"] in ("journal-article", "review")
    if not journal:
        yield "non_journal"
    if not row["doi"]:
        yield "missing_doi"
    raw = row["date"]
    if row["date_precision"] != "day":
        yield "date_incomplete"
    if raw < start[: len(raw)]:
        yield "date_expired"
    if raw > end[: len(raw)]:
        yield "date_future"
    if ref.get("metadata_conflict"):
        yield "metadata_conflict"
    if ref.get("metadata_incomplete") or (not row["metadata_verified"] and row["metadata_missing"]):
        yield "metadata_incomplete"
    if ordinary:
        return  # Not assessed. Importing a ranking cannot promote a curated copy.
    if not row["metadata_verified"]:
        yield "metadata_unverified"
    if not row["method_verified"]:
        yield "method_unverified"
    if ref.get("plan_id") == "li-pbe0-svp" and (
        (ref.get("user_review") or {}).get("li_gas_single_point") is not True
        or "builtin" in row["sources"]
        or row["cited_method"].upper() != "RKS PBE0"
        or row["cited_basis"].lower() != "def2-svp"
    ):
        yield "plan_gate"
    if ref.get("plan_id") == "li-cp-pbe0-svp" and not confirms_li_cp(ref):
        yield "li_cp_gate"
    if not journal:
        return
    if row["scie_evidence"].startswith("刊名与已知 ISSN 不一致"):
        yield "identity_conflict"
    if not row["scie"]:
        indexes = {r["index"] for group in row["rankings"].values() for r in group if r["index"]}
        if len(indexes) > 1:
            yield "scie_conflict"
        elif indexes and indexes != {"SCIE"}:
            yield "scie_other"
        else:
            yield "scie_missing"
    for scheme, group in row["rankings"].items():
        if not group:
            yield scheme + "_missing"
        elif not any(r["rank_match"] for r in group):
            yield scheme + "_outside"
        elif scheme == saved["scheme"] and not any(r["saved_match"] for r in group):
            yield "saved_rank"


def _row(ref, verdict, selected, saved, start, end):
    ordinary = ordinary_only(ref)
    record = {} if ordinary else ref
    review = record.get("user_review") or {}
    sources = [s for s in ref.get("sources", []) if s in SOURCES]
    builtin = "builtin" in sources and not ordinary
    kind = "user" if review else "builtin" if builtin else "unverified"
    relevance = "尚未核对原文方法、基组和适用条件。"
    if ordinary:
        relevance = "仅普通书目，不参与严格核验。"
        sources = ["reuse" if (ref.get("curation") or {}).get("kind") == "reused" else "manual"]
    elif review or builtin:
        relevance = record.get("relevance") or review.get("relevance") or ""
    locator = review.get("locator") if review else record.get("pmcid") if builtin else ""
    coverage = record.get("coverage")
    method = (record.get("cited_method") or review.get("method") or "") if review or builtin else ""
    basis = (record.get("cited_basis") or review.get("basis") or "") if review or builtin else ""
    scie_source = record.get("scie_source") or ""
    scie_evidence = (record.get("scie_evidence") or "").removesuffix(" " + scie_source)
    row = {
        "id": ref["id"],
        **{
            key: str(ref.get(key) or "")
            for key in ("title", "journal", "volume", "issue", "article_number")
        },
        "pages": str(ref.get("pages") or ref.get("page") or ""),
        "doi": doi_key(ref.get("doi")),
        "issns": _issns(ref),
        "document_type": ref["document_type"] if ref.get("document_type") in TYPES else "other",
        **_date_info(ref, start, end),
        "ordinary_only": ordinary,
        "sources": sources,
        "metadata_missing": _metadata_missing(ref),
        "metadata_verified": record.get("metadata_verified") is True,
        "method_verified": record.get("method_verified") is True,
        "evidence_type": kind,
        "coverage": coverage if coverage in COVERAGE else "",
        "cited_method": method,
        "cited_basis": basis or NO_BASIS.get(method, ""),
        "locator": locator or "",
        "relevance": relevance,
        "scie": record.get("scie") is True,
        "scie_source": scie_source,
        "scie_evidence": scie_evidence,
        "rankings": _rankings(record, saved),
        "eligible": {
            scheme: not ordinary and verdict.get(scheme) is True for scheme in (*RANKS, "saved")
        },
        "selected": selected and not ordinary,
    }
    issues = [issue(code) for code in _issues(row, ref, saved, start, end)]
    relevant = ("common", saved["scheme"], "saved")
    if not row["eligible"]["saved"] and not any(i["scope"] in relevant for i in issues):
        issues.append(issue("strict_gate"))
    row["issues"] = issues
    return row


def summarize(rows):
    counts = Counter(i["code"] for row in rows for i in row["issues"])
    selected = sum(r["selected"] for r in rows)
    valid = sum(r["selected"] and r["eligible"]["saved"] for r in rows)
    return {
        "total": len(rows),
        **{s: sum(r["eligible"][s] for r in rows) for s in (*RANKS, "saved")},
        "both": sum(r["eligible"]["jcr"] and r["eligible"]["cas"] for r in rows),
        "selected": selected,
        "selected_valid": valid,
        "selected_invalid": selected - valid,
        "issues": [
            {"code": code, "label": _ISSUES[code][1], "count": count}
            for code, count in counts.most_common()
        ],
    }


def reference_checklist(
    plan: dict,
    refs: list[dict],
    *,
    as_of: str,
    saved_filter: dict,
    selected_ids: list[str],
    eligible: dict[str, dict[str, bool]],
    software: dict,
) -> dict:
    """Describe the server's current plan. Only matching_references decides eligibility."""
    start = window_start(date.fromisoformat(as_of)).isoformat()
    scheme, ranks = saved_filter["scheme"], saved_filter["ranks"]
    if scheme not in RANKS or not ranks or not set(ranks).issubset(RANKS[scheme]):
        raise ValueError("请核对已保存的严格分区体系和档位")
    saved = {"scheme": scheme, "ranks": list(ranks)}
    selected = set(selected_ids)
    rows = []
    for ref in refs:
        if ref.get("plan_id") != plan["id"]:
            raise ValueError("清单只能包含当前方案的题录")
        rid = ref["id"]
        rows.append(_row(ref, eligible.get(rid, {}), rid in selected, saved, start, as_of))
    return {
        "as_of": as_of,
        "window_start": start,
        "plan": {k: plan.get(k) or "" for k in ("id", "method", "basis")},
        "software": {
            k: software.get(k) or ""
            for k in ("name", "version", "copyright", "source", "license", "terms")
        },
        "saved_filter": saved,
        "summary": summarize(rows),
        "notes": list(NOTES),
        "rows": rows,
    }
