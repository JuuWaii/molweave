"""Review a domestic journal query and replace only its topic slots. No fetch or ticket."""

from __future__ import annotations

from pydantic import Field, model_validator

from . import cnjournals, retrieval, search_returns, term_helper, workflow
from .assistant._protocol import decode
from .cnjournals._dates import date_bounds
from .literature.online import DOMESTIC_SOURCES
from .models import PlanChoice, RestoreSearch, SearchPreview, SearchTerms
from .storage import Conflict

ROUTE = "/literature/journal-retry"
MAX_REQUEST = 24 * 1024
INVALID = "请从当前方案的一次国内单刊查询进入，只填写原有主题栏，不要附带凭据或链接。"
_SCOPE = "同刊换词需要单一国内索引、一本目录期刊和至少一个主题。其他查询请回到普通检索。"
_STALE = "原条件或本页清单无法核对，请刷新项目后重选记录，或手动填写并预览。"
_LIMIT = 12
_ERRORS = {
    "skipped": "该入口未发送请求",
    "timeout": "该入口超时，未取得完整响应",
    "auth_error": "该入口未获访问许可",
    "rate_limited": "该入口受限流影响",
    "error": "该入口请求失败或没有可用的题录数据",
}
_CONDITIONS = {
    "date_from": "起始日期",
    "date_to": "截止日期",
    "include_partial_dates": "日期不确定的候选",
    "limit": "每页上限",
    "page": "检索页码",
}


class Retry(PlanChoice):
    updated_at: str = Field(min_length=1, max_length=64)
    index: int = Field(ge=0)
    return_id: str = Field(pattern=r"^[a-f0-9]{32}$")
    topics: SearchTerms | None = None
    apply: bool = False

    @model_validator(mode="after")
    def edited(self):
        if self.topics is None and (self.apply or "topics" in self.model_fields_set):
            raise ValueError(INVALID)
        return self


def parse(body):
    try:
        return Retry.model_validate(decode(body.decode("utf-8")))
    except (TypeError, ValueError, RecursionError, OverflowError):
        raise ValueError(INVALID) from None


def _count(value, maximum):
    if type(value) is not int or not 0 <= value <= maximum:
        raise Conflict(_STALE)
    return value


def _page(row, query, items):
    """Counts before date filtering, before deduplication and after retention are distinct."""
    count = _count(row["count"], query["limit"])
    status = row["status"]
    if status in ("ok", "partial") and not count:
        raise Conflict(_STALE)
    stats = row.get("date_stats")
    page = row.get("page_stats")
    phrases = []
    if stats is not None:
        checked = _count(stats["checked"], query["limit"])
        excluded = _count(stats["excluded"], checked)
        partial = _count(stats["partial"], checked - excluded)
        if (
            count > checked - excluded
            or sum(i["partial_date"] for i in items) > partial
            or set(stats) != {"checked", "excluded", "partial"}
            or status in _ERRORS
        ):
            raise Conflict(_STALE)
        if excluded:
            phrases.append(f"日期核对 {checked} 条，筛除 {excluded} 条")
        if partial:
            phrases.append(f"去重前 {partial} 条仅部分落在日期范围内")
    if page is not None:
        received = _count(page["received"], query["limit"])
        missed = _count(page["title_misses"], received)
        if (
            stats is None
            or missed + stats["checked"] > received
            or (missed and not query.get("title_phrase"))
            or any((i["position"] or 0) > received for i in items)
        ):
            raise Conflict(_STALE)
        if not received:
            phrases.append("上游本页为空")
        elif missed:
            phrases.append(f"上游本页 {received} 条，其中 {missed} 条题名未命中首个中文主题")
    elif status == "empty" and not phrases:
        phrases.append("原记录未区分上游空页与本机筛除")
    if status in _ERRORS:
        start = _ERRORS[status] + "，不能当作零命中"
    elif status == "empty":
        start = "本页未保留题录"
    else:
        start = ("部分可用，" if status == "partial" else "") + f"本页保留 {count} 条"
    missing = []
    for field, label, hint in (
        ("imprecise_dates", "日期精度", "只有年或月"),
        ("incomplete_records", "题录缺项", "题录不完整"),
    ):
        if field not in row:
            if count:
                missing.append(label)
            continue
        n = _count(row[field], count)
        if field == "imprecise_dates" and n != sum(len(i["date"]) < 10 for i in items):
            raise Conflict(_STALE)
        # Return snapshots may additionally mark a suppressed title/journal
        # incomplete. Only compare the adapter count exactly when both survived.
        if field == "incomplete_records":
            incomplete = sum(i["metadata_incomplete"] for i in items)
            suppressed = sum(not i["title"] or not i["journal"] for i in items)
            if not incomplete - suppressed <= n <= incomplete:
                raise Conflict(_STALE)
        if n:
            if status == "ok":
                raise Conflict(_STALE)
            phrases.append(f"{n} 条{hint}")
    if missing:
        phrases.append("原记录未注明" + "、".join(missing))
    return {
        "status": status,
        "count": count,
        "imprecise_dates": row.get("imprecise_dates"),
        "incomplete_records": row.get("incomplete_records"),
        "date_stats": stats,
        "summary": "。".join([start, *phrases]) + "。",
    }


def _review(project, plan, index):
    hit, items = search_returns.verified(project, index)
    if len(hit["sources"]) != 1 or hit["sources"][0] not in DOMESTIC_SOURCES:
        raise ValueError(_SCOPE)
    # Receipt-bearing domestic searches explicitly record this local switch.
    # Neither the ISSN filter nor the remote URL can reconstruct it.
    if type(hit.get("include_partial_dates")) is not bool:
        raise Conflict("原记录缺少日期不确定候选设置，请在普通检索中明确选择后重新预览。")
    if type(hit["return_occurrences"]) is not int or type(hit["return_count"]) is not int:
        raise Conflict(_STALE)
    source = hit["sources"][0]
    form = retrieval.restore(
        project,
        plan,
        RestoreSearch(index=index, updated_at=project["updated_at"], plan_id=plan["id"], source=source),
    )["options"]
    query = hit["queries"][0]
    topics = query["topics"]
    # Use only the slot partition that was actually sent, verified against today's catalog.
    if len(query["issns"]) != 1 or not topics:
        raise ValueError(_SCOPE)
    labels = [cnjournals.match_journal(term) for term in form["terms"] if term not in topics]
    if not labels or any(not j or j["issn"] != query["issns"][0] for j in labels):
        raise Conflict(_STALE)
    if [t for t in form["terms"] if t in topics] != topics:
        raise Conflict(_STALE)
    form["include_partial_dates"] = hit["include_partial_dates"]
    positions = set()
    for item in items:
        position = item["position"]
        if position is not None:
            if type(position) is not int or position in positions:
                raise Conflict(_STALE)
            positions.add(position)
        first, last = date_bounds(item["date"])
        partial = first < form["date_from"] or last > form["date_to"]
        if (
            first > form["date_to"]
            or last < form["date_from"]
            or item["partial_date"] is not partial
            or type(item["metadata_incomplete"]) is not bool
        ):
            raise Conflict(_STALE)
    return (
        {key: labels[0][key] for key in ("name", "english_name", "issn")},
        form,
        {
            "index": index,
            "return_id": hit["return_id"],
            "source": source,
            "upstream": query["upstream"],
            "topics": topics,
            "outcome": _page(hit["providers"][0], query, items),
        },
    )


def _previous(project, plan, options, query):
    matches = []
    damaged = 0
    history = project["search_history"]
    for i in range(len(history) - 1, -1, -1):
        hit = history[i]
        # Cheap prefilter only. Rebuild every candidate before it can count as a prior request.
        requests = hit.get("queries")
        if (
            hit.get("plan_id") != plan["id"]
            or not hit.get("return_id")
            or not isinstance(requests, list)
            or len(requests) != 1
            or not isinstance(requests[0], dict)
            or requests[0].get("issns") != query["issns"]
            or requests[0].get("topics") != query["topics"]
        ):
            continue
        try:
            _, old, summary = _review(project, plan, i)
        except (Conflict, ValueError, KeyError, TypeError, AttributeError, IndexError, OverflowError):
            damaged += 1
            continue
        differences = [label for key, label in _CONDITIONS.items() if old[key] != options[key]]
        if summary["source"] != query["source"]:
            differences.insert(0, "检索索引")
        if not differences and requests[0] != query:
            differences.append("实际请求参数")
        matches.append(
            {
                **summary,
                **{key: old[key] for key in _CONDITIONS},
                "same": not differences,
                "differences": differences,
            }
        )
    matches.sort(key=lambda item: not item["same"])
    return matches[:_LIMIT], max(0, len(matches) - _LIMIT), damaged


def review(project, request):
    plan = workflow.same_plan(project, request)
    if request.updated_at != project["updated_at"]:
        raise Conflict("项目已变更，请刷新并重新选择检索记录。")
    if search_returns.index_by_id(project).get(request.return_id) != request.index:
        raise Conflict(_STALE)
    try:
        journal, original, current = _review(project, plan, request.index)
    except (KeyError, TypeError, AttributeError, IndexError, OverflowError):
        raise Conflict(_STALE) from None
    status = current["outcome"]["status"]
    if status in _ERRORS:
        raise ValueError(_ERRORS[status] + "，不能当作零命中。请回到普通检索，重新预览并确认。")
    terms = current["topics"]
    view = {
        "project_id": project["id"],
        "updated_at": project["updated_at"],
        "plan_id": plan["id"],
        **current,
        "journal": journal,
        "original": original,
        "rows": term_helper.checked_terms(terms, words_only=True)["rows"],
        "warnings": ["仅核对本页保留的记录。缺题录不代表没有相关论文，命中也不证明分区或方法。"],
        "options": None,
        "previous": [],
        "omitted": 0,
    }
    if "wait_seconds" not in project["search_history"][request.index]:
        view["warnings"].append("原记录没有本机等待时长，本次预览按默认 10 秒。")
    if request.topics is None:
        return view
    if request.topics == terms or len(request.topics) != len(terms):
        raise ValueError("请修改至少一个主题，保持原主题数和顺序。")
    replacements = dict(zip(terms, request.topics, strict=True))
    options = {
        **original,
        "page": 1,
        "terms": [replacements.get(t, t) for t in original["terms"]],
    }
    # Use the normal validator and provider builders, without issuing a consent ticket.
    proposed = workflow.search_preview(project, SearchPreview(plan_id=plan["id"], **options))
    query = proposed["queries"][0]
    if (
        proposed["terms"] != options["terms"]
        or query["topics"] != request.topics
        or query["issns"] != [journal["issn"]]
    ):
        raise ValueError("请逐行填写不同的主题。不要填入期刊或刊号，原刊已保留。")
    previous, omitted, damaged = _previous(project, plan, options, query)
    view.update(options=options, previous=previous, omitted=omitted)
    if damaged:
        view["warnings"].append(f"另有 {damaged} 条相关历史无法核对，未计入。")
    return view
