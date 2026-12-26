"""Portable checklist. Project-local evidence, paths and identifiers stay local."""

from __future__ import annotations

import csv
import io
import json
import re
import unicodedata
from datetime import date
from functools import lru_cache

from .. import __version__
from ..attribution import ATTRIBUTION
from .checklist import COVERAGE, NO_BASIS, NOTES, RANKS, SOURCES, issue, summarize
from .online import TOPICS, doi_key
from .rankings import JOURNALS, _builtin
from .records import TYPES
from .search import _catalog, window_start

_LOCAL = "仅本机显示"
_USER_TABLE = "用户受信表（原始出处仅本机显示）"
_TYPES = {"builtin": "内置对照", "user": "用户核对原文", "unverified": "待核实"}
_PRECISIONS = {"day": "日", "month": "月", "year": "年", "unknown": "未知"}
_PRIVATE = re.compile(
    r"(?i)(?::/|//|www\.|\\|(?:^|[\s'\"(=:\[])(?:/|\.{1,2}/|~/)(?=\S)|"
    r"/(?:users|home|private|tmp|var|mnt|volumes|etc)/|mailto:|"
    r"\b[\w.+-]+@[\w.-]+\.[a-z]+|(?:api[ _-]?key|token|password|authorization|secret)\s*[:=]|"
    r"\bbearer\s+|\bsk-[\w-]{10,})"
)
# Exact public annotations only. Never copy a stored relevance or attestation
# string into a file. Free-text matches from searches can contain query terms.
_LIMITS = {
    "未核实单锂含氧簇的气相 RKS 步骤",
    "部分覆盖，仅支持复合物固定几何单点的方法与基组，不覆盖反平衡步骤",
    "仅支持过渡态或 IRC 分析，未核实 QST2 搜索步骤",
    "部分覆盖，仅支持对应几何量，原子选择、权重与对齐方式需另核",
    "部分覆盖，仅支持同一几何下的真空与 ALPB 能量对照",
    "部分覆盖，仅支持文中明确使用的紧束缚步骤，计算引擎和适用体系另核",
    "部分覆盖，仅支持周期缺陷电子态计算，材料、赝势、半芯态及浓度须另核",
}


def _clean(value):
    text = " ".join(str(value or "").split())
    return "".join(c for c in text if unicodedata.category(c) not in {"Cc", "Cf", "Cs"}).strip()


def _portable(value):
    text = _clean(value)
    return _LOCAL if _PRIVATE.search(unicodedata.normalize("NFKC", text)) else text


@lru_cache(maxsize=1)
def _public_steps():
    steps = {}
    for paper in _catalog():
        for step in paper["support"]:
            method = step["method"] + (" / ALPB" if step.get("model") == "ALPB" else "")
            basis = step["basis"] or NO_BASIS.get(method, "")
            key = (paper["doi"], paper["pmcid"], method, basis)
            steps.setdefault(key, []).append(step["description"])
    return steps


def _method(row):
    kind = row["evidence_type"]
    fields = {"cited_method": "", "cited_basis": "", "locator": ""}
    if kind == "user":
        return {
            **dict.fromkeys(fields, _LOCAL),
            "relevance": "用户核对原文，实际方法、基组、定位与差异仅本机显示。",
        }
    if kind != "builtin":
        label = (
            "仅普通书目，不参与严格核验。"
            if row["ordinary_only"]
            else "尚未核对原文方法、基组和适用条件。"
        )
        return {**fields, "relevance": label}

    key = (row["doi"], row["locator"], row["cited_method"], row["cited_basis"])
    descriptions = _public_steps().get(key, [])
    if not descriptions:
        return {**fields, "relevance": "请在本机查看原有方法证据。"}
    note = row["relevance"]
    parts = [COVERAGE.get(row["coverage"], "仅供核对所列步骤")]
    for sentence in note.partition("。文中采用 ")[0].split("。"):
        if sentence in _LIMITS:
            parts.append(sentence)
        elif sentence.startswith("本条未核实 "):
            topics = sentence.removeprefix("本条未核实 ").split("、")
            if topics and all(t in TOPICS.values() for t in topics):
                parts.append("本条未核实 " + "、".join(topics))
    description = next((s for s in descriptions if note.endswith(s)), "")
    return {**{k: row[k] for k in fields}, "relevance": "。".join(parts) + "。" + description}


def _rank(rank, scheme, public):
    origin = rank["origin"]
    result = {
        "rank": rank["rank"],
        "year": rank["year"],
        "category": _portable(rank["category"]),
        "origin": origin,
        "source": {"user": _USER_TABLE, "public": "公开核验"}.get(origin, ""),
        "rank_match": rank["rank_match"],
        "saved_match": rank["saved_match"],
    }
    if origin == "public":
        # Only bundled public sources can provide links, positions or release years.
        key = (scheme, rank["year"], rank["rank"], rank["category"], rank["source"])
        known = public.get(key, {})
        for name in ("source", "jif", "position", "release_year", "jif_source"):
            if known.get(name) and known[name] == rank.get(name):
                result[name] = known[name]
    elif origin == "user":
        if rank["index"] in ("SCIE", "ESCI", "SSCI", "AHCI"):
            result.update(index=rank["index"], index_source=_USER_TABLE)
        if scheme == "jcr" and re.fullmatch(r"[0-9]{1,4}(?:\.[0-9]{1,3})?", rank["jif"]):
            result["jif"] = rank["jif"]
    return result


def _share(row, public):
    groups = {s: [_rank(r, s, public) for r in row["rankings"][s]] for s in RANKS}
    indexes = sorted({r["index"] for group in groups.values() for r in group if r.get("index")})
    scie_source = ""
    if row["scie"]:
        if indexes:
            scie_source = _USER_TABLE
        elif any(row["scie_source"] == j["scie_source"] for j in JOURNALS.values()):
            scie_source = row["scie_source"]
    return {
        **{
            k: _portable(row[k])
            for k in ("title", "journal", "volume", "issue", "pages", "article_number")
        },
        "doi": doi_key(_portable(row["doi"])),
        "issns": list(row["issns"]),
        "sources": [s for s in row["sources"] if s in SOURCES],
        "document_type": row["document_type"] if row["document_type"] in TYPES else "other",
        "date": row["date"],
        "date_precision": row["date_precision"],
        "in_window": row["in_window"],
        "ordinary_only": row["ordinary_only"],
        "metadata_missing": list(row["metadata_missing"]),
        "metadata_verified": row["metadata_verified"],
        "method_verified": row["method_verified"],
        "coverage": row["coverage"] if row["coverage"] in COVERAGE else "",
        "evidence_type": row["evidence_type"],
        **_method(row),
        "scie": row["scie"],
        "scie_source": scie_source,
        "scie_evidence": " / ".join(indexes) if indexes else "公开核验" if scie_source else "",
        "rankings": groups,
        "eligible": {s: row["eligible"][s] for s in (*RANKS, "saved")},
        "selected": row["selected"],
        "issues": [issue(i["code"]) for i in row["issues"]],
    }


def _shared_view(checklist):
    day = date.fromisoformat(checklist["as_of"])
    public = {
        (s, r["year"], r["rank"], r["category"], r["source"]): r
        for s in RANKS
        for issn in JOURNALS
        for r in _builtin(issn, s, day)
    }
    rows = [_share(row, public) for row in checklist["rows"]]
    saved = checklist["saved_filter"]
    return {
        "as_of": day.isoformat(),
        "window_start": window_start(day).isoformat(),
        "software": {"version": __version__, **ATTRIBUTION},
        "plan": {k: _portable(checklist["plan"][k]) for k in ("id", "method", "basis")},
        "saved_filter": {"scheme": saved["scheme"], "ranks": list(saved["ranks"])},
        "summary": summarize(rows),
        "notes": list(NOTES),
        "rows": rows,
    }


def _cell(value):
    if isinstance(value, bool):
        return "是" if value else "否"
    if isinstance(value, int):
        return str(value)
    text = _clean(value)
    if unicodedata.normalize("NFKC", text).lstrip().startswith(("=", "+", "-", "@", "−")):
        return "'" + text
    return text


def _group(rows):
    details = []
    for rank in rows:
        fields = [str(rank["year"]), rank["category"], rank["rank"]]
        for key, label in (
            ("position", "名次"),
            ("release_year", "发布年"),
            ("jif", "JIF"),
            ("index", "索引"),
            ("source", "出处"),
            ("jif_source", "JIF 来源"),
        ):
            if rank.get(key):
                fields.append(f"{label} {rank[key]}")
        fields.append("分区达标" if rank["rank_match"] else "分区未达标")
        if rank["saved_match"]:
            fields.append("命中已存档位")
        details.append(" · ".join(fields))
    return " | ".join(details)


def _csv_row(view, row):
    saved, software, plan = view["saved_filter"], view["software"], view["plan"]
    ok, selected, issues = row["eligible"], row["selected"], row["issues"]
    return {
        "题名": row["title"],
        "DOI": row["doi"],
        "刊名或载体": row["journal"],
        "ISSN": " / ".join(row["issns"]),
        "卷": row["volume"],
        "期": row["issue"],
        "页码": row["pages"],
        "文章号": row["article_number"],
        "类型": row["document_type"],
        "题录来源": " / ".join(SOURCES[s] for s in row["sources"]),
        "发表日期": row["date"],
        "日期精度": _PRECISIONS[row["date_precision"]],
        "符合严格日期窗": row["in_window"],
        "仅普通书目": row["ordinary_only"],
        "题录已核对": row["metadata_verified"],
        "题录缺项": "、".join(row["metadata_missing"]),
        "证据类型": "仅普通书目" if row["ordinary_only"] else _TYPES[row["evidence_type"]],
        "方案编号": plan["id"],
        "方案方法": plan["method"],
        "方案基组或表示": plan["basis"],
        "方案步骤已核对": row["method_verified"],
        "文中方法": row["cited_method"],
        "文中基组或表示": row["cited_basis"],
        "原文定位": row["locator"],
        "覆盖与限制": row["relevance"],
        "SCIE 已核实": row["scie"],
        "索引核对": row["scie_evidence"],
        "SCIE 依据": row["scie_source"],
        "JCR JIF 各学科": _group(row["rankings"]["jcr"]),
        "中科院大类": _group(row["rankings"]["cas"]),
        "JCR JIF Q1/Q2 严格合格": ok["jcr"],
        "中科院大类 1/2 区严格合格": ok["cas"],
        "两套均合格": ok["jcr"] and ok["cas"],
        "已保存严格筛选": ("JCR JIF " if saved["scheme"] == "jcr" else "中科院大类 ")
        + "/".join(saved["ranks"]),
        "符合已保存筛选": ok["saved"],
        "严格已勾选": selected,
        "勾选状态": ("已勾选且合格" if ok["saved"] else "已勾选但失效") if selected else "未勾选",
        "待补项": " | ".join(i["label"] for i in issues),
        "下一步": " | ".join(i["action"] for i in issues),
        "核对日": view["as_of"],
        "窗口起日": view["window_start"],
        "口径": " ".join(view["notes"]),
        "软件署名": " · ".join(software.values()),
    }


def export_checklist(checklist: dict, *, format: str) -> bytes:
    """Export one immutable full-plan view. No per-user IDs or review text."""
    if format not in ("csv", "json"):
        raise ValueError("仅支持 CSV 或 JSON 清单")
    if not checklist["rows"]:
        return b""
    view = _shared_view(checklist)
    if format == "json":
        return (json.dumps(view, ensure_ascii=False, allow_nan=False, indent=2) + "\n").encode("utf-8")
    stream = io.StringIO(newline="")
    writer = csv.writer(stream, quoting=csv.QUOTE_ALL)
    for index, row in enumerate(view["rows"]):
        record = _csv_row(view, row)
        if not index:
            writer.writerow(record.keys())
        writer.writerow(map(_cell, record.values()))
    return stream.getvalue().encode("utf-8-sig")
