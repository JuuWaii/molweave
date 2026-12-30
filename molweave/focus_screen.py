"""Read one immutable return page or the current library, without merging or excluding rows."""

from __future__ import annotations

from . import search_returns
from .cnjournals._dates import date_bounds
from .literature import matching, reading
from .literature.records import _return_text
from .storage import Conflict

STALE = "检索清单、项目或方案已变化，请重开当前项目并重新初筛。"
_FIELDS = ("source", "position", "doi", "journal", "date", "metadata_incomplete", "metadata_conflict")


def _reason(groups, second):
    needed = ["first", "also"] if second else ["first"]
    missing = [key for key in needed if not groups[key]["hits"]]
    side = groups["separate"]["hits"]
    if missing:
        names = "、".join("首组" if key == "first" else "第二组" for key in missing)
        message = f"{names}没有明确命中。"
    else:
        message = "两组各有题名命中。" if second else "首组有题名命中。"
    if side:
        message += "同时出现干扰词，请核对语境。" if not missing else "含干扰词，单列供复查。"
        status = "separate" if missing else "conflict"
    elif any(groups[k]["doubtful"] for k in [*missing, "separate"]):
        status = "review"
    else:
        status = "missed" if missing else "matched"
    if any(group["doubtful"] for group in groups.values()):
        message += "短词或大小写存疑的字样不计作命中。"
    return status, message


def assess(record, groups):
    """Apply the optional second requirement and the side list to this exact title only."""
    title = matching.title_text(record)
    usable = reading.valid_title(title)
    evidence = matching.title_groups(title if usable else "", groups)
    if not usable:
        status, reason = "review", "题名缺失、可能截短或格式异常，请核对原件。"
    elif not groups["first"]:
        status, reason = "review", "首组没有可用方案词，请填写至少一项。"
    else:
        status, reason = _reason(evidence, bool(groups["also"]))
    raw = record.get("title")
    return {
        "title": raw if isinstance(raw, str) else "",
        "status": status,
        "reason": reason,
        **evidence,
    }


def _page(project, key):
    index = search_returns.index_by_id(project)
    if key not in index:
        raise Conflict(STALE)
    hit, items = search_returns.verified(project, index[key])
    if hit["return_id"] != key:
        raise Conflict(STALE)
    return hit, items, project["search_returns"][key]["sha256"]


def verify_page(project, scope, ids):
    """Bind optional AI reading to the exact, still available page and eligible titles."""
    if scope is None:
        return
    key, digest, allowed = scope
    _, _, current = _page(project, key)
    if current != digest:
        raise Conflict(STALE)
    if not set(ids) <= allowed:
        raise ValueError("只能选择本轮能逐字对应到一般文库的可核对原题名。")


def _position(item, current, available, groups):
    # A page predates any current edits. Check only stored fields, without
    # applying today's date filters, merging positions or requerying a source.
    date_bounds(item["date"])
    if (
        any(_return_text(item[k]) != item[k] for k in ("title", "journal"))
        or any(type(item[k]) is not bool for k in ("metadata_incomplete", "metadata_conflict"))
        or (item["position"] is not None and type(item["position"]) is not int)
        or any(_return_text(t) != t for t in (item.get("abstract_hits") or ()))
    ):
        raise Conflict(STALE)
    link = search_returns.link(item, *current)
    identifier = link["bibliography_id"]
    if identifier not in available:
        identifier = None
    where = {field: item[field] for field in _FIELDS}
    where.update(curated=link["curated"], abstract_hits=item.get("abstract_hits"))
    return {
        "bibliography_id": identifier,
        "occurrence": where,
        **assess(item, groups),
    }


def _positions(project, records, key, groups):
    history, entries, digest = _page(project, key)
    current = search_returns.current_links(project)
    available = {record["id"]: record for record in records}
    rows = [_position(item, current, available, groups) for item in entries]
    # This is only a scope restriction. The normal independent public-title
    # checks still apply to each selected record at AI preview and confirmation.
    allowed = frozenset(
        row["bibliography_id"]
        for row in rows
        if row["bibliography_id"]
        and row["title"]
        and row["title"] == available[row["bibliography_id"]].get("title")
        and not row["occurrence"]["curated"]
        and not row["occurrence"]["metadata_conflict"]
    )
    return history, rows, (key, digest, allowed)


def add_focus(project, records, query, screen):
    if project["updated_at"] != query.updated_at:
        raise Conflict(STALE)
    also = reading.title_terms(query.also)
    separate = reading.title_terms(query.separate)
    groups = {"first": screen["terms"], "also": also, "separate": separate}
    warnings = screen["warnings"]
    if matching.mentions_co([*also, *separate]) and matching.CO_NOTE not in warnings:
        warnings.append(matching.CO_NOTE)
    if len(also) < len(query.also) or len(separate) < len(query.separate):
        warnings.append("附加组内等价的重复词仅保留首次写法。")
    if {matching.key(t) for t in also}.intersection(matching.key(t) for t in screen["terms"]):
        warnings.append("两组有相同写法，一个片段即可同时命中。请核实是否要分成两个不同概念。")
    if query.return_id is None:
        scope = None
        rows = [
            {"bibliography_id": rec["id"], "occurrence": None, **assess(rec, groups)} for rec in records
        ]
    else:
        try:
            history, rows, scope = _positions(project, records, query.return_id, groups)
        except (KeyError, TypeError, ValueError, AttributeError, IndexError, RecursionError):
            raise Conflict(STALE) from None
        warnings.append("按本轮保存的位置计数。同一 DOI 可出现多次，校补后的文库题名可能不同。")
        if any(provider["status"] not in {"ok", "empty"} for provider in history["providers"]):
            warnings.append(
                "本轮有来源未完整返回。请核对各来源状态，超时、失败或未请求不能当作零命中。"
            )
        if not rows:
            warnings.append("本轮没有保留的题名位置。可换轮次或查看一般文库。")
    screen["focus"] = {
        "updated_at": project["updated_at"],
        "return_id": query.return_id,
        "also": also,
        "separate": separate,
        "rows": rows,
    }
    return scope
