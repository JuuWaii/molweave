"""Local DOI validation and bounded lookup on one explicitly chosen public service."""

from __future__ import annotations

import re
from contextvars import ContextVar
from datetime import UTC, date, datetime
from http.client import HTTPException
from time import monotonic
from urllib.parse import quote, unquote

from . import _europe_doi, _openalex, online, updates
from .online import EuropeDenied
from .records import LABELS
from .search import References, _reference, apply_rankings

# Accept common citation syntax without interpreting the supplied string as a URL.
# A resolver link contributes only its validated DOI. Never follow the link itself.
_RESOLVER = re.compile(r"^https?://(?:dx\.)?doi\.org/", re.IGNORECASE | re.ASCII)
_UNSAFE = re.compile(
    r"(?:^|/)(?:users?|home|private|documents|desktop|downloads|appdata|tmp|etc|var|volumes|"
    r"root|local|localhost|file:|[a-z]:)(?:/|$)"
    r"|\.(?:pem|key|pfx|xyz|cif|sdf|mol2?|pdb|gjf|txt|log|pdf|exe|zip)$"
    r"|(?:access[_-]?token|api[_-]?key|password|authorization|bearer|sk-[a-z0-9_-]{12,}|gh[pousr]_[a-z0-9]{10,})"
    r"|(?:^|/)(?:https?|ftp|mailto|data|javascript):"
    r"|(?:^|/)(?:[a-z0-9-]+\.)+(?:com|cn|net|org|edu|gov|io|local|test|invalid)(?:/|$)"
)
_MAX_SECONDS = 45.0
dispatch_guard = ContextVar("doi_dispatch_guard", default=None)
_PREFIXES = {"crossref": "/", "openalex": "/doi:"}


def _normalize(value):
    if not isinstance(value, str) or len(value) > 320 or not value.isascii() or not value.isprintable():
        return ""
    value = value.strip()
    if _RESOLVER.match(value):
        value = _RESOLVER.sub("", value, count=1)
        if re.search(r"%(?!2[89bBfF]|3[aAbB])", value):
            return ""
        value = unquote(value)
    elif value.lower().startswith("doi:"):
        value = value[4:].lstrip()
    # Avoid repeated prefixes, embedded URLs, two pasted identifiers or path-like text.
    if not value.startswith("10.") or value != value.strip():
        return ""
    canonical = online.doi_key(value)
    if not canonical or ".." in canonical or _UNSAFE.search(canonical):
        return ""
    suffix = canonical.split("/", 1)[1]
    if not re.search("[a-z0-9]", suffix) or re.search(r"10\.[0-9]{4,9}/", suffix):
        return ""
    return canonical


def _path(doi, source="crossref"):
    if source == "europe_pmc":
        return _europe_doi.target(doi)
    return online._ENDPOINTS[source][1] + _PREFIXES[source] + quote(doi, safe="/")


def preview_dois(dois: list[str], *, source: str = "crossref") -> dict:
    """Return the same canonical preview for a pasted resolver URL and its raw DOI."""
    if not isinstance(source, str) or source not in (*_PREFIXES, "europe_pmc"):
        raise ValueError("每次 DOI 补录请只选择 Crossref、OpenAlex 或 Europe PMC。")
    label, host = LABELS[source], online._ENDPOINTS[source][0]
    if not isinstance(dois, list) or not 1 <= len(dois) <= 8:
        raise ValueError("一次请提供 1 至 8 个公开 DOI，每行一项。")
    normalized = []
    for index, value in enumerate(dois, 1):
        doi = _normalize(value)
        if not doi:
            raise ValueError(
                f"第 {index} 项不是可识别的公开 DOI。请仅填写 DOI 或规范 doi.org 链接，去除附加参数、凭据和文件路径。"
            )
        if doi not in normalized:
            normalized.append(doi)
    queries = []
    for doi in normalized:
        endpoint = "https://" + host + _path(doi, source)
        queries.append(
            {
                "doi": doi,
                "source": source,
                "upstream": source,
                "endpoint": endpoint,
                "url": endpoint,
                "query": "GET " + endpoint,
                "params": {},
            }
        )
    return {
        "kind": "doi",
        "dois": normalized,
        "terms": [],
        "sources": [source],
        "upstreams": [source],
        "queries": queries,
        "warnings": [
            (
                f"只向 {label} 发送所列 DOI，重复项合并。请确认这些标识可以公开。"
                "失败时不自动改搜标题或切换来源。补录仅提供候选题录，不代表已核对原文或分区。"
            )
        ],
    }


def _request_doi(doi, deadline):
    dispatched = False
    try:
        with online.crossref_slot(deadline, single=True):
            # A queued update check can be revoked while it waits its turn.
            if verify := dispatch_guard.get():
                verify()
                if monotonic() >= deadline:
                    raise TimeoutError
            dispatched = True
            return online._read_json(
                online._ENDPOINTS["crossref"][0], _path(doi), min(deadline, monotonic() + 10)
            )
    except TimeoutError:
        if not dispatched and dispatch_guard.get():
            raise online._NotDispatched from None
        raise


def _request_openalex_doi(doi, deadline, *, openalex_api_key=None):
    return online._read_json(
        online._ENDPOINTS["openalex"][0],
        _path(doi, "openalex"),
        min(deadline, monotonic() + 10),
        **_openalex.options(openalex_api_key),
    )


def _request_europe_pmc_doi(doi, deadline):
    return _europe_doi.request(doi, deadline)


def _one(doi, deadline, source, *, flags, openalex_api_key=None):
    try:
        if source == "europe_pmc":
            response = _request_europe_pmc_doi(doi, deadline)
            paper, status, message = _europe_doi.resolve(response, doi)
            if status == "unsupported":
                _, raw = _europe_doi._page(response, doi)
                flags.update(updates.other_source(raw))
            if not paper:
                return None, status, message
        elif source == "openalex":
            item = _request_openalex_doi(doi, deadline, **_openalex.options(openalex_api_key))
            alternate = (item.get("ids") or {}).get("doi")
            if online.doi_key(item.get("doi")) != doi or (
                alternate and online.doi_key(alternate) != doi
            ):
                return None, "mismatch", "返回的 DOI 缺失或不一致，已拒收。"
            flags.update(updates.other_source([item]))
            paper = online._openalex(item, exact=True)
            if _openalex.reflected(paper, openalex_api_key):
                raise _openalex.UnsafeResponse(_openalex.UNSAFE_MESSAGE)
        else:
            response = _request_doi(doi, deadline)
            if response.get("status") != "ok" or response.get("message-type", "work") != "work":
                raise ValueError("无效响应")
            item = response["message"]
            if online.doi_key(item.get("DOI")) != doi:
                return None, "mismatch", "返回的 DOI 缺失或不一致，已拒收。"
            for identifier, status in updates.collect([item], exact=True).items():
                updates.combine(flags, identifier, status)
            if updates.blocked(flags.get(doi, "none")):
                return None, "unsupported", updates.rejection(flags[doi])
            paper = online._parse(item, exact=True)
        if not paper:
            return None, "unsupported", "题录缺少必要的发表信息、属于更新记录或类型不支持。"
        if paper.get("metadata_incomplete") or not paper["authors"]:
            return paper, "partial", "作者或题录字段不完整，保留待核，暂不可导出。"
        if len(paper["date"]) < 10:
            return paper, "ok", "仅年或月精度，可选入普通书目，缺少具体日期不能核准严格引用。"
        if source == "crossref" and item.get("type") == "other":
            return paper, "ok", "类型为“其他”，仅作普通书目候选，不作期刊分区核验。"
        return paper, "ok", "已取得题录，原文方法待核对。"
    except online._NotFound:
        if source == "europe_pmc":
            return None, "error", "精确检索服务未返回有效响应，不能按零命中处理。"
        return None, "not_found", "此来源未收录该 DOI 或未找到记录。"
    except (EuropeDenied, online._RateLimited, _openalex.AccessDenied, _openalex.UnsafeResponse):
        # The whole remaining batch shares this upstream and access mode.
        raise
    except (TimeoutError, online.UpstreamTimeout):
        return None, "timeout", "请求超时。"
    except (
        OSError,
        HTTPException,
        TypeError,
        ValueError,
        AttributeError,
        KeyError,
        IndexError,
        OverflowError,
        RuntimeError,
    ):
        return None, "error", "请求失败或题录格式异常，未切换来源。"


def lookup_dois(
    project: dict,
    plan: dict,
    *,
    dois: list[str],
    source: str = "crossref",
    online: bool = False,
    as_of: date | None = None,
    openalex_api_key: str | None = None,
) -> References:
    """Return just this batch. The workbench consumes the single-use preview before calling."""
    if online is not True:
        raise ValueError("请先预览并单独确认本次 DOI 联网补录。")
    if (
        not isinstance(project, dict)
        or not isinstance(plan, dict)
        or not isinstance(plan.get("id", ""), str)
        or not isinstance(project.get("rankings", {}), dict)
    ):
        raise ValueError("请提供有效的项目和方案。")  # noqa: TRY004 - public API
    preview = preview_dois(dois, source=source)
    if openalex_api_key is not None:
        if source != "openalex":
            raise ValueError("请仅在选用 OpenAlex 补录 DOI 时使用一次性密钥。")
        _openalex.check_public(preview, openalex_api_key)
    label = LABELS[source]
    searched_at = datetime.now(UTC).isoformat(timespec="seconds")
    deadline = monotonic() + _MAX_SECONDS
    rows, providers, warnings = [], [], []
    flags = {}
    stopped = ""
    for index, query in enumerate(preview["queries"], 1):
        doi = query["doi"]
        timing = {}
        if stopped:
            paper, status, text = None, "skipped", f"{stopped}，未发送。"
        elif monotonic() >= deadline:
            paper, status, text = None, "skipped", "本批时间预算已用完，未发送。"
        else:
            try:
                paper, status, text = _one(
                    doi, deadline, source, flags=flags, **_openalex.options(openalex_api_key)
                )
            except _openalex.RateLimited as exc:
                timing, text = _openalex.retry_info(exc.seconds)
                paper, status, stopped = None, "rate_limited", "上游限流"
            except EuropeDenied:
                paper, status, stopped = None, "auth_error", "访问被拒绝"
                text = "Europe PMC 拒绝访问，未发送任何密钥，未重试或切换来源。"
            except _openalex.AccessDenied as exc:
                paper, status, stopped = None, "auth_error", "访问被拒绝"
                text = str(exc)
            except _openalex.UnsafeResponse:
                paper, status, stopped = None, "error", "返回内容不安全"
                text = _openalex.UNSAFE_MESSAGE
        caution = paper.get("author_note", "") if paper else ""
        message = label + " · " + doi + " · " + text + caution
        providers.append(
            {
                "source": source,
                "upstream": source,
                "doi": doi,
                "status": status,
                "count": int(paper is not None),
                "message": message,
                **timing,
            }
        )
        if status != "ok" or caution:
            warnings.append(message)
        if paper is None:
            continue
        ref = _reference(
            {**paper, "source": source, "position": index, "metadata_url": query["endpoint"]},
            None,
            plan,
        )
        ref["source_records"][0].update(mode="doi", searched_at=searched_at)
        ref.update(
            searched_at=searched_at,
            provider_position=index,
            search_terms=[],
            relevance=f"{label} 精确匹配 DOI。{caution}未核对原文方法、基组或与当前方案的关系。",
            article_evidence=f"仅 {label} 题录 · DOI 精确补录 · "
            + query["endpoint"]
            + " · 检索于 "
            + searched_at,
        )
        rows.append(ref)
    # A later notice in the same batch can refer back to an earlier hit.
    for outcome in providers:
        code = outcome["doi"]
        if code not in flags or not outcome["count"]:
            continue
        if updates.blocked(flags[code]):
            outcome.update(
                status="unsupported",
                count=0,
                message=label + " · " + code + " · " + updates.rejection(flags[code]),
            )
        else:
            outcome["message"] += " " + updates.NOTE
        warnings.append(outcome["message"])
    result = apply_rankings(updates.screen(rows, flags), project.get("rankings", {}), as_of=as_of)
    result.update_blocked = any(updates.blocked(flags.get(k, "none")) for k in preview["dois"])
    result.warnings.extend(warnings)
    result.search_info = {
        **preview,
        "searched_at": searched_at,
        "providers": providers,
        "returned": len(result),
        "warnings": result.warnings[:],
    }
    return result
