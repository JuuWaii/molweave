"""Bind an OpenAlex access choice to one preview, without putting credentials in it."""

from urllib.parse import urlsplit

from .literature import _openalex
from .storage import Conflict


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
