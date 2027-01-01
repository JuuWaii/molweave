"""Bind an OpenAlex access choice to one preview, without putting credentials in it."""

import json
from urllib.parse import urlencode, urlsplit

from . import literature
from .literature import _openalex
from .literature.online import DOMESTIC_SOURCES
from .models import SearchOptions
from .storage import Conflict

_REQUIRED = ("terms", "sources", "date_from", "date_to", "limit", "page")
_FILTERS = ("journal_issn", "include_partial_dates", "openalex_journals_only")
TOPIC_FIELDS = (*_REQUIRED, *_FILTERS, "wait_seconds")
_CANNOT_RESTORE = "无法按原条件核对这一来源的请求。请对照历史手工填写并重新预览。"


def _same(left, right):
    # Keep booleans, numbers and strings distinct. Never execute a saved URL.
    return json.dumps(left, sort_keys=True, allow_nan=False) == json.dumps(
        right, sort_keys=True, allow_nan=False
    )


def check_outcome(hit, query):
    """Older histories may lack status rows. Never ignore contradictory request echoes."""
    outcomes = hit.get("providers", [])
    if not isinstance(outcomes, list):
        raise Conflict(_CANNOT_RESTORE)
    selected = [row for row in outcomes if row.get("source") == query["source"]]
    if not outcomes:
        return
    if len(selected) != 1:
        raise Conflict(_CANNOT_RESTORE)
    row = selected[0]
    for field in ("upstream", "page", "limit", "journal_issn", "openalex_journals_only"):
        if field in row and not _same(row[field], query.get(field)):
            raise Conflict(_CANNOT_RESTORE)
    if row.get("date_stats", {}).get("partial") and (
        query["source"] not in DOMESTIC_SOURCES or not hit.get("include_partial_dates")
    ):
        raise Conflict(_CANNOT_RESTORE)


def _matches(saved, current):
    if _same(saved, current):
        return True
    # Rebuild the entire historical query dialect locally, including the URL
    # and domestic preview text. A new request always gets both directions.
    previous = []
    for q in current:
        if q["source"] in ("crossref", "cn_crossref"):
            selected = q["params"]["select"]
            if not selected.endswith(",update-to,updated-by"):
                return False
            legacy = selected.removesuffix(",updated-by")
            params = {**q["params"], "select": legacy}
            label = q["query"]
            if q["source"] == "cn_crossref":
                label = label.replace("select=" + selected, "select=" + legacy, 1)
            q = dict(q, params=params, query=label, url=q["endpoint"] + "?" + urlencode(params))
        previous.append(q)
    return _same(saved, previous)


def replay_topic(project, plan, hit, *, as_of=None):
    """Rebuild public request parameters locally, without executing a stored URL."""
    if any(hit.get(k) is None for k in _REQUIRED):
        raise Conflict(_CANNOT_RESTORE)
    original = SearchOptions.model_validate({k: hit[k] for k in TOPIC_FIELDS if k in hit})
    kwargs = original.options()
    if as_of is not None:
        kwargs["as_of"] = as_of
    previous = literature.preview_search(project, plan, **kwargs)
    # Reject missing, swapped or non-reproducible parameters, e.g. a changed
    # domestic ISSN directory. Do not rebuild a relative date range.
    if not _matches(hit["queries"], previous["queries"]) or not _same(hit["terms"], previous["terms"]):
        raise Conflict(_CANNOT_RESTORE)
    return original, previous


def restore(project, plan, request):
    """Project a single original query into an editable, anonymous, default-wait form."""
    if request.updated_at != project["updated_at"]:
        raise Conflict("项目已变更，请刷新并重新选择检索记录。")
    source = request.source
    try:
        hit = project["search_history"][request.index]
        if hit["kind"] != "online" or hit["plan_id"] != plan["id"] or source not in hit["sources"]:
            raise Conflict(_CANNOT_RESTORE)
        original, previous = replay_topic(project, plan, hit)
        position = hit["sources"].index(source)
        original_query = hit["queries"][position]
        check_outcome(hit, original_query)
        options = {k: hit[k] for k in _REQUIRED}
        options["sources"] = [source]
        removed = []
        warnings = []
        if original.journal_issn is not None:
            options["journal_issn"] = previous["journal_issn"]
        if original.include_partial_dates:
            if source in DOMESTIC_SOURCES:
                options["include_partial_dates"] = True
            else:
                removed.append("include_partial_dates")
                warnings.append("已去掉只适用于国内专查的日期不确定选项。本入口沿用原日期规则。")
        if original.openalex_journals_only:
            if source == "openalex":
                options["openalex_journals_only"] = True
            else:
                removed.append("openalex_journals_only")
                warnings.append("已去掉只适用于通用 OpenAlex 的期刊论文和综述选项。")
        single = literature.preview_search(project, plan, **options)
        if not _matches([original_query], single["queries"]) or not _same(
            single["terms"], hit["terms"]
        ):
            raise Conflict(_CANNOT_RESTORE)
    except (ValueError, IndexError, KeyError, TypeError, AttributeError, OverflowError):
        raise Conflict(_CANNOT_RESTORE) from None
    return {
        **request.model_dump(),
        "options": options,
        "removed_options": removed,
        "warnings": warnings,
    }


def preview(view, use_key):
    sources = [s for s in view["sources"] if s in _openalex.SOURCES]
    if use_key and not sources:
        raise ValueError("未选择 OpenAlex 来源，不能使用 OpenAlex 密钥。")
    queries = [q for q in view["queries"] if q["upstream"] == "openalex"]
    if list(dict.fromkeys(q["source"] for q in queries)) != sources:
        raise Conflict("无法确认 OpenAlex 请求的来源，请重新预览。")
    for query in queries:
        for target in (query["url"], query["endpoint"]):
            url = urlsplit(target)
            if url.scheme != "https" or url.netloc != _openalex.HOST:
                raise Conflict("OpenAlex 请求目标与固定服务不符，已停止。")
    warnings = list(view.get("warnings", []))
    if use_key:
        warnings.append(
            "确认时填写自己的 OpenAlex 密钥。仅本次向 api.openalex.org 发送，"
            "同一批次的多条查询可能各自占用额度。工作台不保存密钥，失败时不会改用匿名请求。"
        )
    elif sources:
        warnings.append("本次匿名访问 OpenAlex。同一网络出口可能共享额度，限流后请按提示重新预览。")
    return {**view, "warnings": warnings, "openalex_sources": sources, "use_openalex_key": use_key}


def credential(request, view):
    """Check all destinations and public fields before starting even the first sibling lookup."""
    value = request.openalex_api_key
    if (
        value is not None
        and "europe_pmc" in view.get("sources", ())
        and ("doi" in view or "dois" in view)
    ):
        raise ValueError("Europe PMC 精确 DOI 检索不接受密钥。")
    if not request.use_openalex_key:
        if value:
            raise ValueError("匿名检索不接受密钥。请先选择本次使用 OpenAlex 密钥并重新预览。")
        return None
    if not view.get("openalex_sources") or not value:
        raise ValueError("请确认所选 OpenAlex 来源并填写本次密钥，或改为匿名访问后重新预览。")
    key = value.get_secret_value()
    _openalex.check_public(view, key)
    return key


def fetch(operation, project, plan, key, **options):
    """Never pass a key to the independent Crossref leg of a comparison."""
    if key is None:
        return operation(project, plan, online=True, **options)
    targets = options.get("sources", [options.get("source")])
    if any(source in _openalex.SOURCES for source in targets):
        options["openalex_api_key"] = key
    try:
        rows = operation(project, plan, online=True, **options)
        # Inspect the complete projection before merging, writing history or caching a comparison.
        _openalex.check_public(
            (rows, getattr(rows, "warnings", []), getattr(rows, "search_info", {})), key
        )
    # Never surface adapter exception text containing request or response fragments.
    except Exception:  # noqa: BLE001
        raise RuntimeError("题录请求未安全完成，未保存本批结果。请重新预览并确认。") from None
    return rows


def check_journal_scope(request, view):
    """A journal filter must reach every intended query, never a sibling search or /sources."""
    code = request.journal_issn
    only = request.openalex_journals_only
    if (
        code is None
        and not only
        and "journal_issn" not in view
        and "openalex_journals_only" not in view
    ):
        return
    from .literature import online
    from .literature.journal import journal_code

    issn = journal_code(code) if code is not None else None
    message = "期刊限定与原选项或请求目标不一致，请重新选择来源并预览。"
    if (
        view.get("journal_issn") != issn
        or view.get("openalex_journals_only", False) is not only
        or not request.sources
        or view["sources"] != request.sources
        or [q["source"] for q in view["queries"]] != request.sources
        or (only and "openalex" not in request.sources)
    ):
        raise Conflict(message)
    for q in view["queries"]:
        source = q["source"]
        restricted = only and source == "openalex"
        if q.get("journal_issn") != issn or q.get("openalex_journals_only", False) is not restricted:
            raise Conflict(message)
        if not (issn or restricted):
            continue
        if source not in ("openalex", "crossref", "doaj") or q["upstream"] != source:
            raise Conflict(message)
        args = online.parameters(
            source,
            view["terms"],
            view["date_from"],
            view["date_to"],
            view["limit"],
            page=view["page"],
            journal_issn=issn,
            openalex_journals_only=restricted,
        )
        endpoint = online.endpoint(source)
        if (
            q.get("params") != args
            or q.get("endpoint") != endpoint
            or q.get("url") != endpoint + online.query_suffix(source, args)
        ):
            raise Conflict(message)
