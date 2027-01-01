"""One bounded metadata request. No redirects, cookies or persistent credentials."""

from __future__ import annotations

import re
import unicodedata
from html import unescape
from http.client import HTTPException, HTTPSConnection
from time import monotonic
from urllib.parse import urlencode, urlsplit

from molweave import __version__
from molweave.literature import _openalex, updates

from ._catalog import catalog, edition_matches, title_matches
from ._dates import date_bounds
from ._query import _CJK, CROSSREF_HOST, DOAJ_HOST, HOST, PATH, _variants, doaj_path

_MAX_BYTES = 2_500_000
_DOI = re.compile(r"10\.[0-9]{4,9}/[a-z0-9._;()/:+-]{1,230}")
# Only bibliographic landing pages, used as text, never as outbound request targets.
_PUBLISHERS = {
    "1000-6818": ("www.whxb.pku.edu.cn", "/CN/"),
    "0567-7351": ("sioc-journal.cn", "/Jwk_hxxb/"),
    "0253-2786": ("sioc-journal.cn", "/Jwk_yjhx/"),
    "0251-0790": ("cjournal.hep.com.cn", "/0251-0790/"),
    "1000-6613": ("hgjz.cip.com.cn", "/"),
    "0253-9837": ("www.cjcatal.com", "/"),
    "1000-3304": ("www.gfzxb.org", "/"),
    "1000-324X": ("www.jim.org.cn", "/"),
    "1005-3093": ("www.cjmr.org", "/"),
    "0412-1961": ("www.ams.org.cn", "/"),
    "1000-3290": ("wulixb.iphy.ac.cn", "/article/"),
    "1001-8417": ("www.chinchemlett.com.cn", "/"),
}


class Records(list):
    def __init__(
        self,
        rows=(),
        *,
        status="ok",
        message="",
        rate_limited=False,
        retry_after_seconds=None,
        retry_at=None,
        unsafe_response=False,
        denied_status=None,
        date_stats=None,
        page_stats=None,
    ):
        super().__init__(rows)
        self.status = status
        self.warnings = [message] if message else []
        self.rate_limited = rate_limited
        self.retry_after_seconds = retry_after_seconds
        self.retry_at = retry_at
        self.unsafe_response = unsafe_response
        self.denied_status = denied_status
        self.date_stats = date_stats
        self.page_stats = page_stats


class _PageMismatch(Exception):
    """The upstream response explicitly identifies a different page."""


def _check_page(metadata, expected):
    # Some older responses have no paging metadata. An explicit contradiction
    # must not be attached to the requested page as bibliographic evidence.
    if not isinstance(metadata, dict):
        raise _PageMismatch
    for field, value in expected.items():
        if field in metadata and (type(metadata[field]) is not int or metadata[field] != value):
            raise _PageMismatch


def _read_json(host, params, *, openalex_api_key=None):
    from molweave.literature.online import article_budget, read_timeout

    target = doaj_path(params) if host == DOAJ_HOST else PATH + "?" + urlencode(params)
    budget = article_budget(host, target)
    deadline = budget.deadline if budget else monotonic() + 10
    socket_limit = budget.socket_limit if budget else 8
    auth = _openalex.headers(host, target, openalex_api_key)

    def remaining_time():
        remaining = deadline - monotonic()
        if remaining <= 0:
            raise TimeoutError
        return min(remaining, socket_limit)

    initial = remaining_time() if budget else 8
    with _openalex.connection(HTTPSConnection(host, timeout=initial), openalex_api_key) as conn:
        conn.request(
            "GET",
            target,
            headers={
                "User-Agent": f"MolWeave/{__version__} (+https://github.com/JuuWaii/molweave)",
                "Accept": "application/json",
                **auth,
            },
        )
        sock = conn.sock
        read_timeout(sock, remaining_time())
        response = conn.getresponse()
        _openalex.check_response(host, response, openalex_api_key)
        if budget and response.status in (401, 403):
            raise _openalex.AccessDenied(response.status)
        if response.status != 200 or response.headers.get_content_type() != "application/json":
            raise ValueError("服务未返回题录")
        body = bytearray()
        while len(body) <= _MAX_BYTES:
            read_timeout(sock, remaining_time())
            block = response.read1(min(65536, _MAX_BYTES + 1 - len(body)))
            if not block:
                remaining_time()
                data = _openalex.decode(body, openalex_api_key)
                if not isinstance(data, dict):
                    raise ValueError("未识别的题录响应")
                return data
            body.extend(block)
        raise ValueError("响应过长")


def _request(params, *, openalex_api_key=None):
    data = _read_json(HOST, params, **_openalex.options(openalex_api_key))
    if not isinstance(data.get("results"), list):
        raise TypeError("未识别的 OpenAlex 题录响应")
    _check_page(data.get("meta", {}), {"page": params.get("page", 1), "per_page": params["per_page"]})
    return data["results"][: params["per_page"]]


def _request_doaj(params):
    data = _read_json(DOAJ_HOST, params)
    if not isinstance(data.get("results"), list):
        raise TypeError("未识别的 DOAJ 文章响应")
    _check_page(data, {"page": params.get("page", 1), "pageSize": params["pageSize"]})
    return data["results"][: params["pageSize"]]


def _request_crossref(params):
    data = _read_json(CROSSREF_HOST, params)
    message = data.get("message")
    if (
        data.get("status") != "ok"
        or not isinstance(message, dict)
        or not isinstance(message.get("items"), list)
    ):
        raise ValueError("未识别的 Crossref 题录响应")
    _check_page(message.get("query", {}), {"start-index": params.get("offset", 0)})
    _check_page(message, {"items-per-page": params["rows"]})
    return message["items"][: params["rows"]]


def _text(value):
    if value is None:
        return ""
    if type(value) not in (str, int) or len(str(value)) > 4096:
        raise ValueError("题录字段异常")
    # Preserve chemical formulas across inline formatting. Never return active markup.
    from ..literature.matching import preserve_exponents

    plain = preserve_exponents(unescape(str(value)))
    plain = re.sub(r"</?(?:sub|sup|i|b|em|strong|italic|bold)>", "", plain, flags=re.IGNORECASE)
    plain = " ".join(plain.split())
    if (
        len(plain) > 600
        or re.search(r"(?i)<[^>]+>|https?://|\S@\S", plain)
        or any(unicodedata.category(c) in {"Cc", "Cs", "Cf"} for c in plain)
    ):
        raise ValueError("题录含异常文本")
    return plain


def _doi(value):
    if value is None or value == "":
        return ""
    if not isinstance(value, str):
        raise TypeError("无效 DOI")
    doi = re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", "", value.strip().lower())
    if not _DOI.fullmatch(doi) or any(part in ("", ".", "..") for part in doi.split("/")):
        raise ValueError("无效 DOI")
    return doi


def _landing(issn, location, work_url, doi):
    raw = location.get("landing_page_url")
    if not isinstance(raw, str) or len(raw) > 600 or issn not in _PUBLISHERS:
        return work_url
    host, prefix = _PUBLISHERS[issn]
    if not raw.startswith("https://" + host + prefix) or not re.fullmatch(r"[A-Za-z0-9.:/()_+-]+", raw):
        return work_url
    path = urlsplit(raw).path
    path_doi = _DOI.search(path.lower())
    if path_doi and doi and path_doi[0] != doi:
        return work_url
    if ".." in path or path.lower().endswith((".pdf", ".zip", ".exe")) or "/pdf/" in path.lower():
        return work_url
    return raw


def _author(row):
    name = _text(row.get("raw_author_name") or (row.get("author") or {}).get("display_name"))
    if not name or _CJK.search(name) or "," in name:
        return name
    # Some publishers use an unambiguous uppercase surname. Never guess Chinese/Western name order.
    words = name.split()
    family = [w for w in words if len(w) >= 2 and w.isupper() and w.isalpha()]
    if len(words) > 1 and len(family) == 1 and family[0] in (words[0], words[-1]):
        words.remove(family[0])
        return family[0] + ", " + " ".join(words)
    return name


def _record(item, selected, query):
    from molweave.literature.journal import journal_code

    kind = {"article": "journal-article", "review": "review"}.get(item.get("type"))
    if not kind or item.get("is_retracted") is not False or item.get("language") not in ("zh", "en"):
        return None
    work_url = item["id"]
    if not re.fullmatch(r"https://openalex\.org/W[0-9]{1,16}", work_url):
        return None
    location = item["primary_location"]
    src = location["source"]
    if (
        src.get("type") != "journal"
        or src.get("is_suspected_hijacked")
        or src.get("country_code") not in (None, "", "CN")
    ):
        return None
    codes = src.get("issn") or []
    if not isinstance(codes, list) or len(codes) > 12:
        return None
    reported = {journal_code(v) for v in codes}
    if src.get("issn_l") not in (None, ""):
        reported.add(journal_code(src["issn_l"]))
    year = item["publication_year"]
    if type(year) is not int or not 1000 <= year <= 2999:
        return None
    known = {selected[v]["issn"] for v in reported.intersection(selected)}
    # OpenAlex has one source for these two consecutive editions. Check its
    # name against the family, then select only the edition valid that year.
    if len(known) > 1 and known != {"1006-9240", "1674-7224"}:
        return None
    if src.get("display_name") and not any(
        title_matches(selected[code], src["display_name"]) for code in known
    ):
        return None
    matches = {code for code in known if edition_matches(code, year)}
    if len(matches) != 1:
        return None
    issn = matches.pop()
    if issn not in query["issns"]:
        return None
    journal = selected[issn]
    journal_codes = [code for code in journal["issns"] if code in reported]
    day = item.get("publication_date")
    # OpenAlex can supply Jan 1 as a placeholder for a year-only record.
    if day is None or day == f"{year}-01-01":
        day = str(year)
    if type(day) is not str or not day.startswith(str(year)):
        return None
    title = _text(item["title"])
    if not title or updates.notice(title):
        return None
    authorships = item.get("authorships") or []
    if not isinstance(authorships, list):
        return None
    authors = [name for a in authorships[:100] if (name := _author(a))]
    bibliographic = item.get("biblio") or {}
    volume = _text(bibliographic.get("volume"))
    issue = _text(bibliographic.get("issue"))
    first, last = (_text(bibliographic.get(k)) for k in ("first_page", "last_page"))
    pages = f"{first}-{last}" if first and last and last != first else first
    doi = _doi(item.get("doi"))
    landing = _landing(issn, location, work_url, doi)
    topics = query["topics"]
    from ..literature.matching import direct_hits

    hits = direct_hits(title, topics)
    equivalents = direct_hits(title, [w for t in topics for w in _variants(t)[1:]])
    # Original bibliographic data only. No abstracts, affiliations, API notices or personal contacts.
    return {
        "title": title,
        "year": year,
        "date": day,
        "journal": journal["name"],
        "issn": journal_codes[0],
        "issns": journal_codes,
        "authors": authors,
        "doi": doi,
        "volume": volume if volume != "0" else "",
        "issue": issue if issue != "0" else "",
        "pages": pages,
        "article_number": "",
        "document_type": kind,
        "source": "cnjournals",
        "upstream": "openalex",
        "source_id": work_url.rsplit("/", 1)[1],
        "source_url": landing,
        "metadata_url": work_url,
        "journal_evidence": journal["evidence_url"],
        "language": item["language"],
        "country": "CN",
        "domestic": True,
        "classifications": [journal["category"]],
        "title_hits": hits,
        "abstract_hits": [],
        "equivalent_hits": equivalents,
        "metadata_incomplete": len(authors) != len(authorships) or len(authors) >= 100,
        "relevance": f"OpenAlex 主刊 ISSN {journal_codes[0]} 与国内期刊目录一致，题录尚未核对原文、方法及分区。",
    }


def _doaj_record(item, selected, query):
    # Use the identical article parser for both DOAJ views. A journal entry is not a paper.
    from molweave.literature.doaj import parse_article
    from molweave.literature.journal import article_issns

    from ..literature.matching import direct_hits

    # A non-empty day without a month is malformed. The common DOAJ reader
    # otherwise stops at the missing component and would reduce this to a year.
    bib = item["bibjson"]
    if bib.get("month") in (None, "") and bib.get("day") not in (None, ""):
        return None
    row = parse_article(item)
    if not row or not row["source_id"]:
        return None
    # Match the queried journal field itself. A matching loose identifier must not
    # override a different publication's journal.issns or a malformed country.
    reported = bib["journal"]
    codes = reported.get("issns")
    if not isinstance(codes, list) or not 1 <= len(codes) <= 12:
        return None
    country = reported.get("country")
    if country is not None and (
        not isinstance(country, str) or country.strip().upper() not in ("CN", "UNKNOWN", "")
    ):
        return None
    reported_codes = article_issns("doaj", item)
    if not reported_codes or set(reported_codes) != set(row["issns"]):
        return None
    matches = {selected[code]["issn"] for code in reported_codes if code in selected}
    if len(matches) != 1:
        return None
    main = matches.pop()
    journal = selected[main]
    if (
        main not in query["issns"]
        or not edition_matches(main, row["year"])
        or not title_matches(journal, row["journal"])
    ):
        return None
    title = _text(row["title"])
    row.update(
        source="cn_doaj",
        upstream="doaj",
        country="CN" if row["country"].upper() == "CN" else "unknown",
        domestic=True,
        issn=next(code for code in row["issns"] if code in journal["issns"]),
        title=title,
        title_hits=direct_hits(title, query["topics"]),
        equivalent_hits=[],
        abstract_hits=[],
        classifications=[journal["category"]],
        journal_evidence=journal["evidence_url"],
        journal_name_zh=journal["name"] if _CJK.search(journal["name"]) else "",
        relevance=f"DOAJ 文章的刊名和刊号匹配国内目录《{journal['name']}》，原文、方法和分区待核实。",
    )
    return row


def retrieve(query, start, end, *, openalex_api_key=None, include_partial_dates=False):
    if type(include_partial_dates) is not bool:
        raise ValueError("是否保留日期不确定的候选须为布尔值。")
    if openalex_api_key is not None:
        if query["source"] != "cnjournals":
            raise ValueError("仅国内 OpenAlex 检索允许使用一次性密钥。")
        _openalex.check_public(query, openalex_api_key)
    if query["source"] == "cn_crossref":
        from ._crossref import parse_item

        provider = "Crossref"
        fetch = _request_crossref
    elif query["source"] == "cn_doaj":
        provider = "DOAJ"
        parse_item, fetch = _doaj_record, _request_doaj
    else:
        provider = "OpenAlex"
        parse_item, fetch = _record, _request
    try:
        items = fetch(query["params"], **_openalex.options(openalex_api_key))
    except TimeoutError:
        return Records(status="timeout", message="国内期刊检索超时，请稍后重新预览。")
    except _PageMismatch:
        return Records(status="error", message=f"{provider} 返回的分页信息与本次预览不符，未采用该页。")
    except _openalex.AccessDenied as exc:
        return Records(status="auth_error", message=str(exc), denied_status=exc.code)
    except _openalex.UnsafeResponse:
        return Records(status="error", message=_openalex.UNSAFE_MESSAGE, unsafe_response=True)
    except _openalex.RateLimited as exc:
        timing, message = _openalex.retry_info(exc.seconds)
        return Records(
            status="error" if provider == "OpenAlex" and openalex_api_key is None else "rate_limited",
            message=f"国内期刊的 {provider} {message}",
            rate_limited=True,
            **timing,
        )
    except (OSError, HTTPException, ValueError, TypeError, RuntimeError, AttributeError, OverflowError):
        return Records(status="error", message="国内期刊元数据暂不可用，未切换来源。")
    flags = (
        updates.collect(items)
        if provider == "Crossref"
        else updates.other_source(items, doaj=provider == "DOAJ")
    )
    rows = _filter_page(items, parse_item, query, start, end, include_partial_dates)
    if _openalex.reflected([rows, flags], openalex_api_key):
        return Records(status="error", message=_openalex.UNSAFE_MESSAGE, unsafe_response=True)
    if flags:
        rows[:] = updates.screen(rows, flags)
        rows.update_flags = flags
        rows.warnings.append(updates.warning(flags))
        rows.status = "partial" if rows else "empty"
    return rows


def _filter_page(items, parse_item, query, start, end, include_partial_dates):
    selected = {code: j for j in catalog() for code in j["issns"]}
    phrase = query.get("title_phrase")
    unmatched = 0
    stats = {"checked": 0, "excluded": 0, "partial": 0}
    unique = {}
    for position, item in enumerate(items, 1):
        try:
            row = parse_item(item, selected, query)
            if not row:
                continue
            first, last = date_bounds(row["date"])
        except (AttributeError, KeyError, TypeError, ValueError, OverflowError, IndexError):
            continue
        # A missing Chinese title phrase is a normal local miss, not a date exclusion.
        if phrase and phrase not in row["title_hits"]:
            unmatched += 1
            continue
        # Count eligible upstream positions before deduplication. The dates in
        # the citation remain the values supplied by the provider.
        stats["checked"] += 1
        published_by = row.pop("_published_by", last)
        partial = first < start or last > end
        if published_by < start or first > end or (partial and not include_partial_dates):
            stats["excluded"] += 1
            continue
        if partial:
            stats["partial"] += 1
            row["relevance"] += " 发表日期不确定，可能落在检索范围内，须核对原文。"
        key = row["doi"] or row["source_id"]
        # An extra boundary candidate must never displace the strict hit for the same work.
        if key in unique:
            if partial or not unique[key][0]:
                continue
            del unique[key]
        row.update(page=query["page"], limit=query["limit"], position=position)
        unique[key] = (partial, row)
    rows = [row for _, row in unique.values()]
    reason = "在范围外" if include_partial_dates else "在范围外或精度不足"
    # Keep two counts, never the discarded records. An empty filtered
    # page need not have been empty at the index.
    evidence = {
        "date_stats": stats,
        "page_stats": {"received": len(items), "title_misses": unmatched},
    }
    if not rows and stats["excluded"]:
        return Records(
            status="empty",
            message=f"本页有 {stats['excluded']} 条发表日期{reason}，未请求下一页。",
            **evidence,
        )
    if not rows and items and not unmatched:
        return Records(status="error", message="本次返回的记录均未通过主刊、日期或题录完整性检查。")
    if not rows:
        return Records(status="empty", **evidence)
    skipped = len(items) - len(rows) - unmatched
    prefer_zh = any(_CJK.search(t) for t in query["topics"])
    if query["topics"]:
        rows.sort(
            key=lambda r: (
                bool(_CJK.search(r["title"])) == prefer_zh,
                len(r["title_hits"]),
                len(r["equivalent_hits"]),
            ),
            reverse=True,
        )
    if skipped:
        note = f"本页已跳过 {skipped} 条记录。"
        if stats["excluded"]:
            note += f"其中 {stats['excluded']} 条发表日期{reason}。"
        return Records(rows, status="partial", message=note, **evidence)
    return Records(rows, **evidence)
