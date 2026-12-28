"""Explain how two fresh sets of checklist verdicts differ. No approval or file access."""

from __future__ import annotations

import re
import unicodedata

from .. import __version__
from ..attribution import ATTRIBUTION
from .checklist_export import _portable
from .online import doi_key
from .rankings import POSITION_SNAPSHOT, TableIndex, _name, journal_key, matches_journal, row_key

SCHEMES = ("jcr", "cas")
SAMPLE_SIZE = 100
_NOTES = [
    "只比较当前方案。表中期刊按 ISSN 计，未填刊号时按规范化刊名计。按同刊最新适用年度取全部学科。没有适用表行时查内置公开依据。",
    "收录索引单独核对。更换一套分区不改另一套表，但 SCIE 依据的变化可能同时影响两套资格。",
    "默认清空严格勾选。选择保留时，只保留原已勾选且前后都符合已保存条件的题录。普通书目与原文核对不变。",
]
_RANK = ("year", "category", "rank", "origin", "jif", "position", "index", "saved_match")
_STATE = ("eligible", "scie", "scie_evidence", "method_verified", "metadata_verified", "in_window")


def check_volume(refs, tables):
    """Bound expansion before projecting many repeated matches into full article records."""
    if len(refs) > 10000:
        raise ValueError("本机对照最多处理 10000 条题录，请分项目核对。")
    remaining, chars = 100000, 8000000
    for rows in tables:
        if not rows:
            continue
        index = TableIndex(rows)
        for ref in refs:
            for rank in index.candidates(ref):
                remaining -= 1
                if remaining < 0:
                    raise ValueError("单刊关联的表行与题录组合过多，请精简年度或分项目核对。")
                if matches_journal(rank, ref):
                    chars -= sum(len(rank.get(k, "")) for k in ("category", "source", "index_source"))
                    if chars < 0:
                        raise ValueError("题录关联的分区文字超出对照容量，请精简表格后再预览。")


def _unused_reason(row, refs):
    matches = [r for r in refs if matches_journal(row, r)]
    if not matches:
        return "没有匹配的题录，请核对刊号和完整刊名。"
    for ref in matches:
        ranks = ref["rankings"][row["scheme"]]
        if any(r["origin"] == "user" and r["year"] > row["year"] for r in ranks):
            return "已有更新的适用数据年，不叠加旧年。"
    if all(r["document_type"] not in ("journal-article", "review") for r in matches):
        return "匹配的题录均未确认为期刊论文或综述。"
    return "未生效，请核对刊号与刊名的一致性及版本日期。"


def table_info(table, scheme, refs, *, samples=False):
    used = set()
    matched = set()
    articles = 0
    for ref in refs:
        active = [r for r in ref["rankings"][scheme] if r["origin"] == "user"]
        if active:
            articles += 1
            matched.add(ref["issn"] or _name(ref["journal"]))
            used.update(row_key(r) for r in active)
    examples = []
    unused = 0
    for i, row in enumerate(table, 1):
        if row_key(row) in used:
            continue
        unused += 1
        if samples and len(examples) < SAMPLE_SIZE:
            examples.append(
                {
                    "number": i,
                    **{k: row[k] for k in ("journal", "issn", "year", "category", "rank")},
                    "reason": _unused_reason(row, refs),
                }
            )
    return {
        "count": len(table),
        "journals": len({journal_key(r) for r in table}),
        "categories": len({_name(r["category"]) for r in table}),
        "years": sorted({r["year"] for r in table}, reverse=True),
        "used": len(table) - unused,
        "unused": unused,
        "matched_journals": len(matched),
        "matched_references": articles,
    }, examples


def _state(row):
    return {
        **{key: row[key] for key in _STATE},
        "rankings": {s: [{k: r[k] for k in _RANK} for r in row["rankings"][s]] for s in SCHEMES},
        "issues": [{k: i[k] for k in ("code", "scope", "label")} for i in row["issues"]],
    }


def _index(row):
    # Record a changed SCIE basis even when both verdicts happen to be False.
    sources = {
        (r["index"], r["index_source"])
        for group in row["rankings"].values()
        for r in group
        if r["index"]
    }
    return row["scie"], row["scie_evidence"], row["scie_source"], sources


def _sources(row):
    return {(s, rank["source"], rank["index_source"]) for s in SCHEMES for rank in row["rankings"][s]}


def _evidence(row):
    # Ignore CSV row order, but keep the link from each subject to its source.
    return {
        (s, *[rank[k] for k in _RANK], rank["source"], rank["index_source"])
        for s in SCHEMES
        for rank in row["rankings"][s]
    }


def _row(old, new):
    before, after = _state(old), _state(new)
    scie_changed = _index(old) != _index(new)
    source_changed = _sources(old) != _sources(new)
    selected = old["selected"]
    return {
        **{k: old[k] for k in ("id", "title", "journal", "doi", "selected")},
        "retainable": selected and before["eligible"]["saved"] and after["eligible"]["saved"],
        "changed": scie_changed
        or before["eligible"] != after["eligible"]
        or _evidence(old) != _evidence(new),
        "scie_changed": scie_changed,
        "source_changed": source_changed,
        "before": before,
        "after": after,
    }


def _summary(rows, book_count):
    counts = {
        flag: sum(r[flag] for r in rows)
        for flag in ("changed", "scie_changed", "selected", "retainable")
    }
    counts.update(
        total=len(rows),
        selected_lost=counts["selected"] - counts["retainable"],
        bibliography=book_count,
    )
    for key in (*SCHEMES, "saved"):
        verdicts = [(r["before"]["eligible"][key], r["after"]["eligible"][key]) for r in rows]
        counts[key] = {
            "before": sum(a for a, b in verdicts),
            "after": sum(b for a, b in verdicts),
            "lost": verdicts.count((True, False)),
            "gained": verdicts.count((False, True)),
        }
    return counts


def contrast(before, after, old, new, query):
    """Join by identity, never by array offset. Ranking can reorder the project."""
    indexed = {row["id"]: row for row in new["rows"]}
    if set(indexed) != {row["id"] for row in old["rows"]}:
        raise ValueError("前后题录范围不一致，请重新核对项目。")
    rows = [_row(row, indexed[row["id"]]) for row in old["rows"]]
    scheme = query.scheme
    prior, _ = table_info(before["rankings"][scheme], scheme, before["literature"])
    proposed, unused = table_info(after["rankings"][scheme], scheme, after["literature"], samples=True)
    summary = _summary(rows, len(before.get("selected_bibliography_ids", [])))
    return {
        "scheme": scheme,
        "action": query.action,
        "plan_id": query.plan_id,
        "updated_at": query.updated_at,
        "as_of": old["as_of"],
        "window_start": old["window_start"],
        "saved_filter": old["saved_filter"],
        "before": prior,
        "after": proposed,
        "summary": summary,
        "rows": rows,
        "unused": unused,
        "notes": list(_NOTES),
    }


def _article(value):
    text = _portable(value)
    normalized = unicodedata.normalize("NFKC", text)
    if re.search(r"(?i)^[=+@−-]|(?:密钥|secret|credential|cookie|signature|passwd)\s*[:=]", normalized):
        return "仅本机显示"
    return text


def _portable_state(state):
    ranks = {}
    for scheme, entries in state["rankings"].items():
        ranks[scheme] = []
        for row in entries:
            if row["origin"] == "public":
                ranks[scheme].append(row)
            else:
                # A local category can itself contain a private label or a formula.
                ranks[scheme].append(
                    {k: row[k] for k in ("origin", "year", "rank", "saved_match", "index")}
                )
    return {**state, "rankings": ranks}


def portable(view):
    """A decision worksheet only. No raw rows, user-table labels, project or reference IDs."""
    return {
        "kind": "ranking-impact",
        "software": {"version": __version__, **ATTRIBUTION},
        "public_snapshot": (
            f"昆明医科大学机构库 · {POSITION_SNAPSHOT} 复核 2026 年 6 月发布版的 2025 年 "
            "Multidisciplinary Sciences JIF 名次，仅涉及 Nature Communications、Scientific Data 和 Scientific Reports。"
        ),
        **{
            k: view[k]
            for k in (
                "as_of",
                "window_start",
                "scheme",
                "action",
                "saved_filter",
                "before",
                "after",
                "summary",
            )
        },
        "notes": [
            *view["notes"],
            "这是保存前的模拟，覆盖当前方案全部待核与已核原题录，不含普通校补副本。按核对日向前两年，含首尾。",
            "用户表的来源标签、学科名、JIF 和未用行留在本机。仅来源变化时，两侧简表可相同。",
        ],
        "rows": [
            {
                "number": i,
                "title": _article(r["title"]),
                "journal": _article(r["journal"]),
                "doi": doi_key(_article(r["doi"])),
                **{
                    k: r[k]
                    for k in ("selected", "retainable", "changed", "scie_changed", "source_changed")
                },
                "before": _portable_state(r["before"]),
                "after": _portable_state(r["after"]),
            }
            for i, r in enumerate(view["rows"], 1)
        ],
    }
