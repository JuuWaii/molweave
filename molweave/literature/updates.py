"""Bounded Crossref update evidence. Keep original and notice directions separate."""

from __future__ import annotations

import re
import unicodedata
from datetime import date
from html import unescape

NOTE = "Crossref 标有更正或勘误，请对照原文和通知确认影响范围。"
LABELS = {
    "retraction": "有撤稿或撤回信号",
    "concern": "有关切声明信号",
    "correction": "原文有更正或勘误",
    "notice": "更新通知或疑似通知标记",
    "conflict": "更新证据冲突",
    "unknown": "更新信息不完整或类型未识别",
    "none": "本次未见更新标记",
    "missing": "未查到这条 DOI",
    "mismatch": "返回的 DOI 不符",
    "unavailable": "本次未能核对",
}
_ADVICE = {
    "retraction": "请暂停引用并到原刊核对撤稿或撤回范围。",
    "concern": "请暂停采用相关结论，检查编辑部声明和后续处置。",
    "correction": "更正不等于撤稿。对照原文和勘误，检查数据或结论是否受影响。",
    "notice": "请先核对文献类型和通知所指原文。不要把通知当作被更新的论文。",
    "conflict": "请分别查原文与通知，确认关联方向、版本和先后次序。",
    "unknown": "暂不采信，请查原刊的更新记录与文献类型。",
    "none": "索引可能延迟或缺漏，引用前仍须核对原刊。",
    "missing": "请核对 DOI 和原刊。未收录不能说明文献有效。",
    "mismatch": "已拒用不相符的数据。请核对原文 DOI。",
    "unavailable": "没有得出结论。可查原刊，或稍后另行预览再试。",
}
_TYPES = {
    "retraction": "retraction",
    "retracted": "retraction",
    "retract": "retraction",
    "partial-retraction": "retraction",
    "retraction-notice": "retraction",
    "retracted-publication": "retraction",
    "retraction-of-publication": "retraction",
    "published-erratum": "correction",
    "withdrawal": "withdrawal",
    "withdraw": "withdrawal",
    "withdrawn": "withdrawal",
    "expression-of-concern": "concern",
    "editorial-expression-of-concern": "concern",
    "concern": "concern",
    "correction": "correction",
    "corrigendum": "correction",
    "erratum": "correction",
}
_EVENT = {
    "retraction": "撤稿",
    "withdrawal": "撤回",
    "concern": "关切声明",
    "correction": "更正或勘误",
    "other": "类型待核",
}
_NOTICE = re.compile(
    r"^(?:(?:editor(?:ial|['’]s)?\s+)?(?:notice\s+of\s+|partial\s+)?"
    r"(?:retract(?:ed|ion)|withdraw(?:n|al)|expression\s+of\s+concern|corrigendum|erratum|correction)\b"
    r"|(?:(?:编辑部|編輯部|作者|出版社)\s*)?(?:已?撤稿|已?撤回|撤文|撤銷聲明|撤销声明|关切声明|關切聲明|关注声明|關注聲明|更正声明|更正聲明|更正\s*(?=:|$|《)|勘误|勘誤)"
    r"|(?:关于|關於).{1,480}(?:撤稿|撤回|关切|關切|更正|勘误|勘誤)(?:通知|声明|聲明|公告)$"
    r"|(?:author|publisher)\s+correction\b)"
    r"|[\[(【]\s*(?:retracted|withdrawn|retraction|expression of concern|已撤稿|撤稿|已撤回|撤回|关切声明)\s*[\])】]\s*$",
    re.IGNORECASE,
)


def notice(title):
    """Additional title guard for new retrieval only. Do not reinterpret stored records."""
    if not isinstance(title, str):
        return False
    value = unicodedata.normalize("NFKC", unescape(title[:4096]))
    value = re.sub(r"<[^<>]*>|[\u200b-\u200f\ufeff]", "", value)
    return bool(_NOTICE.search(" ".join(value.split()).lstrip('[(【「“" ')))


def _kind(text):
    if not isinstance(text, str) or len(text) > 96:
        return "other"
    return _TYPES.get(re.sub(r"[\s_]+", "-", text.strip().casefold()), "other")


def _date(raw):
    try:
        parts = raw["date-parts"]
        if not isinstance(parts, list) or len(parts) != 1:
            return ""
        cells = parts[0]
        if (
            not isinstance(cells, list)
            or not 1 <= len(cells) <= 3
            or any(type(i) is not int for i in cells)
        ):
            return ""
        return date(*(cells + [1] * (3 - len(cells)))).isoformat()[: (4, 7, 10)[len(cells) - 1]]
    except (ValueError, TypeError, KeyError, OverflowError):
        return ""


def summary(status, events=(), notes=()):
    return {
        "status": status,
        "label": LABELS[status],
        "advice": _ADVICE[status],
        "events": list(events),
        "notes": list(dict.fromkeys(notes)),
    }


def _marked(item):
    title = item.get("title", [])
    if isinstance(title, str):
        title = [title]
    return isinstance(title, list) and any(notice(t) for t in title[:12])


def inspect(item):
    """Project only safe identifiers, enumerations, and dates. Never follow associations."""
    from .doi import _normalize

    identifier = _normalize(item.get("DOI"))
    events, kinds, notes = {}, set(), []
    conflict = malformed = False
    for direction in ("updated-by", "update-to"):
        entries = item.get(direction, [])
        if not isinstance(entries, list) or len(entries) > 32:
            malformed = True
            notes.append(f"{direction} 格式异常或超过 32 条，未用该组判定。")
            continue
        for raw in entries:
            if not isinstance(raw, dict):
                malformed = True
                notes.append(f"{direction} 有无法识别的关联项。")
                continue
            kind = _kind(raw.get("type"))
            label = _kind(raw.get("label"))
            if label != "other" and label != kind:
                conflict = True
                notes.append("类型与通告标签不一致。")
            if kind == "other":
                malformed = True
                notes.append("通告类型缺失或不在支持范围。")
            related = _normalize(raw.get("DOI"))
            if not related:
                malformed = True
                notes.append("关联 DOI 缺失或不可安全展示。")
            elif related == identifier:
                conflict = True
                notes.append("关联 DOI 与本条相同，方向须核对。")
            source = raw.get("source")
            if source not in ("publisher", "retraction-watch"):
                source = "unknown"
                notes.append("部分证据未注明可识别的来源。")
            day = _date(raw.get("updated"))
            if not day:
                notes.append("部分证据缺少可用的更新日期。")
            # Absent identifiers are not proof that two events refer to one notice.
            key = (direction, kind, related or len(events))
            event = events.setdefault(
                key,
                {
                    "direction": direction,
                    "kind": kind,
                    "label": _EVENT[kind],
                    "doi": related,
                    "evidence": [],
                },
            )
            event["evidence"].append({"source": source, "date": day})
            if related and any(d == direction and r == related and k != kind for d, k, r in events):
                conflict = True
                notes.append("同一关联 DOI 的通告类型不一致。")
            if direction == "updated-by":
                kinds.add(kind)
    directions = {d for d, _, _ in events}
    if len(directions) > 1:
        conflict = True
        notes.append("本条同时出现在两个更新方向，须核实原件与通知。")
    flag = item.get("is-retracted", False)
    if type(flag) is not bool:
        malformed = True
        notes.append("撤稿标志格式异常。")
    elif flag:
        kinds.add("retraction")
        notes.append("上游标有已撤稿。")
    elif "is-retracted" in item and kinds & {"retraction", "withdrawal"}:
        conflict = True
        notes.append("撤稿标志与通知冲突。")
    marked = _marked(item)
    if marked:
        notes.append("题名带有疑似更新标记，须核对原刊文献类型。")
    tagged = any(_kind(item.get(k)) != "other" for k in ("type", "subtype"))
    if tagged:
        notes.append("题录类型标有更新。")
    if conflict:
        status = "conflict"
    elif kinds & {"retraction", "withdrawal"}:
        status = "retraction"
    elif "concern" in kinds:
        status = "concern"
    elif malformed:
        status = "unknown"
    elif "update-to" in directions or tagged or marked:
        status = "notice"
    elif "correction" in kinds:
        status = "correction"
    else:
        status = "none"
    return summary(status, events.values(), notes)


def blocked(status):
    return status not in ("none", "correction")


def rejection(status):
    return f"{LABELS[status]}，本次不作为论文候选。请用“复查文献更新”核对原刊与通知。"


def combine(found, identifier, status):
    if not identifier or status == "none":
        return
    prior = found.get(identifier)
    if prior and prior != status:
        if not blocked(prior):
            found[identifier] = status
        elif blocked(status):
            found[identifier] = "conflict"
    else:
        found[identifier] = status


def collect(items, *, exact=False):
    """Per retrieval only. Never suppress by title or carry over to future queries."""
    from .doi import _normalize

    found = {}
    for item in items:
        if not isinstance(item, dict):
            continue
        key = _normalize(item.get("DOI"))
        if not key:
            continue
        view = inspect(item)
        # A non-article erratum row with no link or other signal is
        # skipped by its own type. It cannot identify an affected paper.
        if not (
            not exact
            and view["status"] == "notice"
            and _kind(item.get("type")) == "correction"
            and not view["events"]
            and not item.get("subtype")
            and not _marked(item)
        ):
            combine(found, key, view["status"])
        # A notice about another DOI cannot label the notice itself as a retracted paper.
        for event in view["events"]:
            if not event["doi"] or event["doi"] == key:
                continue
            if event["direction"] == "updated-by":
                # Another index may return the notice as a plain journal article.
                combine(found, event["doi"], "notice")
            else:
                flag = {"withdrawal": "retraction", "other": "unknown"}.get(
                    event["kind"], event["kind"]
                )
                combine(found, event["doi"], "conflict" if view["status"] == "conflict" else flag)
    return found


def warning(found):
    if not found:
        return ""
    parts = []
    for k, v in list(found.items())[:5]:
        if len(k) > 60:
            k = k[:58] + "…"
        parts.append(f"{k}（{LABELS[v]}）")
    remaining = f"等 {len(found)} 个 DOI" if len(found) > 5 else ""
    return (
        "文献更新提示："
        + "、".join(parts)
        + remaining
        + "。撤稿、关切、通知和不明项未作为新论文引入。更正须查原刊，可用“复查文献更新”。"
    )


class Screened(list):
    """Current retrieval only. Do not persist a blacklist or reinterpret old citations."""

    def __init__(self, rows, flags):
        super().__init__(rows)
        self.flags = flags


def screen(rows, flags):
    kept = []
    for row in rows:
        flag = flags.get(row.get("doi"), "none")
        if not blocked(flag):
            if flag == "correction":
                row["update_note"] = NOTE
            kept.append(row)
    return kept


def screen_pages(pages):
    # Aggregate by exact DOI before source precedence or intra-page deduplication
    # can hide a risk. Preserve actual positions, counts and failure states.
    all_flags = {}
    flags_by_page = []
    for _, info in pages:
        flags = info.pop("_updates", {})
        flags_by_page.append(flags)
        for key, status in flags.items():
            combine(all_flags, key, status)
    final = []
    for (rows, info), local in zip(pages, flags_by_page, strict=True):
        affected = {
            doi: all_flags[doi]
            for doi in dict.fromkeys([*local, *(r.get("doi") for r in rows)])
            if doi in all_flags
        }
        if affected:
            before = len(rows)
            rows = screen(rows, affected)
            if info["status"] in ("ok", "partial", "empty"):
                info["status"] = "partial" if rows else "empty"
                info["count"] = len(rows)
                info["imprecise_dates"] = sum(len(r["date"]) < 10 for r in rows)
                info["incomplete_records"] = sum(
                    bool(r.get("metadata_incomplete") or not r.get("authors")) for r in rows
                )
                if before != len(rows):
                    info["message"] += (
                        f" 同一轮更新核对另排除 {before - len(rows)} 条，最终保留 {len(rows)} 条。"
                    )
                elif not rows and local:
                    info["message"] = (
                        f"第 {info['page']} 页未保留可用题录。请同时核对文献更新与筛选条件。"
                    )
            info["message"] += " " + warning(affected)
        final.append((rows, info))
    return Screened(final, all_flags)


def other_source(records, *, doaj=False):
    """Only explicit retraction/notice signals, not a missing index flag."""
    from .doi import _normalize

    flags = {}
    for row in records:
        if not isinstance(row, dict):
            continue
        if doaj:
            from .doaj import _identifiers

            bib = row.get("bibjson")
            if not isinstance(bib, dict):
                continue
            retracted = row.get("is_retracted") is True or bib.get("is_retracted") is True
            if not retracted and not notice(bib.get("title")):
                continue
            try:
                key, _ = _identifiers(bib, {})
            except (ValueError, TypeError, AttributeError):
                continue
            combine(flags, _normalize(key), "retraction" if retracted else "notice")
            continue
        key = _normalize(row.get("doi"))
        types = row.get("pubTypeList")
        pubs = types.get("pubType") if isinstance(types, dict) else []
        categories = {_kind(t) for t in pubs} if isinstance(pubs, list) else set()
        if row.get("is_retracted") is True or row.get("isRetracted") in ("Y", True):
            combine(flags, key, "retraction")
        elif notice(row.get("title")) or _kind(row.get("type")) != "other" or categories - {"other"}:
            combine(flags, key, "notice")
    return flags
