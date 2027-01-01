"""Read-only literature queries. Optional one-use OpenAlex auth, no proxies or redirects."""

from __future__ import annotations

import json
import re
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import date
from html import unescape
from http.client import HTTPException, HTTPSConnection
from threading import Lock
from time import monotonic, sleep
from urllib.parse import quote, urlencode

from molweave import __version__

from . import _openalex as access
from . import updates
from ._openalex import RateLimited as _RateLimited
from .byline import crossref_byline, valid_review
from .journal import article_issns, journal_code, openalex_journal_article

# Legacy search never forwards arbitrary terms. Interactive search uses a separate explicit preview.
TOPICS = {
    "hbond": "hydrogen bond",
    "noncovalent": "noncovalent interaction",
    "cp": "counterpoise",
    "adsorption": "adsorption",
    "transition": "transition state",
    "irc": "intrinsic reaction coordinate",
    "ir": "infrared spectroscopy",
    "raman": "Raman spectroscopy",
    "vibration": "vibrational frequencies",
    "uv": "UV-Vis",
    "nmr": "NMR",
    "conformer": "conformational analysis",
    "thermo": "thermochemistry",
    "geometry": "geometry optimization",
    "electronic": "electronic structure",
    "singlepoint": "single point energy",
    "forces": "atomic forces",
    "radical": "radical",
    "spin": "spin state",
    "charge": "charge distribution",
    "metal": "transition metal",
    "coordination": "coordination chemistry",
    "cluster": "molecular cluster",
    "periodic": "periodic DFT",
    "polymer": "polymer",
    "md": "molecular dynamics",
    "qmmm": "QM/MM",
    "shape": "radius of gyration",
    "rmsd": "RMSD",
    "pca": "principal component analysis",
    "solvation": "solvation free energy",
    "alpb": "ALPB",
    "polar": "polarizability",
    "redox": "redox potential",
    "macromolecule": "macromolecule",
    "nbo": "natural bond orbital",
    "qtaim": "QTAIM",
    "nci": "reduced density gradient",
    "sampling": "ETKDGv3",
    "rdf": "radial distribution function",
    "liquid": "liquid structure",
    "glass": "glass transition",
    "mechanics": "mechanical properties",
    "wet": "contact angle",
    "ion": "ion transport",
    "ion_solvation": "ion solvation",
    "lithium": "lithium ion",
    "polyether": "polyether",
    "conductivity": "ionic conductivity",
    "diffusion": "diffusion",
    "aimd": "ab initio molecular dynamics",
    "kinetics": "transition state theory",
    "kie": "kinetic isotope effect",
    "pka": "pKa",
    "fluorescence": "fluorescence",
    "exciton": "exciton",
    "defect": "defect formation energy",
    "defect_states": "defect electronic structure",
    "vacancy": "oxygen vacancy",
    "doping": "doping",
    "zno": "zinc oxide",
    "carriers": "carrier concentration",
    "gcmc": "grand canonical Monte Carlo",
    "reorg": "reorganization energy",
}
METHODS = (
    "PBE",
    "HSE06",
    "PBE0",
    "wB97XD",
    "B3LYP",
    "TD-DFT",
    "HF",
    "MP2",
    "CCSD(T)",
    "SAPT",
    "CASSCF",
    "M06-2X",
    "GFN2-xTB",
    "GIAO",
    "RMSD",
    "SMD",
    "IEFPCM",
    "PBE-D3",
    "TD-B3LYP",
    "TD-wB97XD",
    "ETKDGv3 + MMFF94s",
    "GW/BSE",
    "GCMC",
    "SA-CASSCF/NEVPT2",
)


# Pinned HTTPS destinations. Never use a DOI link or a URL from a provider as a request target.
_ENDPOINTS = {
    "crossref": ("api.crossref.org", "/works"),
    "openalex": ("api.openalex.org", "/works"),
    "europe_pmc": ("www.ebi.ac.uk", "/europepmc/webservices/rest/search"),
    "doaj": ("doaj.org", "/api/search/articles/"),
}
_LABELS = {
    "crossref": "Crossref",
    "europe_pmc": "Europe PMC",
    "openalex": "OpenAlex",
    "cnjournals": "国内期刊（OpenAlex）",
    "cn_crossref": "国内期刊（Crossref）",
    "doaj": "DOAJ",
    "cn_doaj": "国内期刊（DOAJ）",
}
UPSTREAMS = {
    "crossref": "crossref",
    "europe_pmc": "europe_pmc",
    "openalex": "openalex",
    "cnjournals": "openalex",
    "cn_crossref": "crossref",
    "doaj": "doaj",
    "cn_doaj": "doaj",
}
DOMESTIC_SOURCES = ("cnjournals", "cn_crossref", "cn_doaj")
_MAX_RESPONSE = 2_500_000
_CROSSREF_LOCK = Lock()
_next_crossref = 0.0
_DOAJ_LOCK = Lock()
_next_doaj = 0.0


def validate_article_wait(seconds, sources):
    if type(seconds) is not int or seconds not in (10, 30):
        raise ValueError("本次主题查文的本机等待仅可选 10 或 30 秒。")
    if seconds == 30 and (not isinstance(sources, list) or len(sources) != 1):
        raise ValueError("延长等待只适用于单个查文入口，请只选一个来源并重新预览。")


@dataclass(frozen=True)
class _ArticleBudget:
    url: str
    deadline: float
    socket_limit: int


# A budget is scoped to one worker and one exact article URL. Domestic
# Crossref and DOAJ share the quota gates with their international peers.
_article_budget: ContextVar[_ArticleBudget | None] = ContextVar("article_budget", default=None)


def article_budget(host, target):
    budget = _article_budget.get()
    if budget and f"https://{host}{target}" != budget.url:
        raise ValueError("查文请求与已确认的检索入口或条件不一致。")
    return budget


def read_timeout(sock, seconds):
    # HTTPConnection can detach its socket on "Connection: close". Its
    # response may still own a live descriptor until the last byte is read.
    if sock is not None and (not hasattr(sock, "fileno") or sock.fileno() >= 0):
        sock.settimeout(seconds)


class _NotDispatched(TimeoutError):
    """The local quota gate used up this attempt's entire budget."""


@contextmanager
def _article_slot(slot, deadline):
    entered = False
    try:
        with slot(deadline):
            if monotonic() >= deadline:
                raise _NotDispatched
            entered = True
            yield
    except TimeoutError:
        if entered:
            raise
        raise _NotDispatched from None


def _wait_until(earliest, deadline):
    delay = earliest - monotonic()
    if delay > 0:
        sleep(min(delay, max(0, deadline - monotonic())))
    if monotonic() >= deadline:
        raise TimeoutError


@contextmanager
def doaj_slot(deadline):
    """The DOAJ public API permits two requests per second across all routes."""
    global _next_doaj
    if not _DOAJ_LOCK.acquire(timeout=max(0, deadline - monotonic())):
        raise TimeoutError
    try:
        _wait_until(_next_doaj, deadline)
        _next_doaj = monotonic() + 0.51
        yield
    finally:
        _DOAJ_LOCK.release()


@contextmanager
def crossref_slot(deadline, *, single=False):
    """Serialize the public Crossref pool, including the domestic ISSN view."""
    global _next_crossref
    if not _CROSSREF_LOCK.acquire(timeout=max(0, deadline - monotonic())):
        raise TimeoutError
    try:
        _wait_until(_next_crossref, deadline)
        _next_crossref = monotonic() + (0.21 if single else 1.01)
        yield
    finally:
        _CROSSREF_LOCK.release()


def endpoint(source):
    host, path = _ENDPOINTS[source]
    return f"https://{host}{path}"


def parameters(
    source,
    terms,
    start,
    end,
    limit,
    *,
    legacy=False,
    page=1,
    journal_issn=None,
    openalex_journals_only=False,
):
    paged = {"page": page} if page > 1 else {}
    if journal_issn is not None:
        if legacy or source not in ("crossref", "doaj", "openalex"):
            raise ValueError("单刊 ISSN 只适用于通用 Crossref、DOAJ 和 OpenAlex 的显式检索。")
        journal_issn = journal_code(journal_issn)
    if type(openalex_journals_only) is not bool or (
        openalex_journals_only and (legacy or source != "openalex")
    ):
        raise ValueError("仅期刊论文和综述选项只适用于通用 OpenAlex。")
    if source == "doaj":
        from .doaj import expression

        expr = expression(terms, start, end)
        if journal_issn:
            expr = f'bibjson.journal.issns:"{journal_issn}" AND {expr}'
        return {"expression": expr, "pageSize": limit, **paged}
    if source == "crossref":
        filters = f"type:journal-article,from-pub-date:{start},until-pub-date:{end}"
        if journal_issn:
            filters += f",issn:{journal_issn}"
        return {
            **({} if legacy else {"query.title": terms[0]}),
            "query.bibliographic": " ".join(terms),
            "rows": limit,
            **({"offset": (page - 1) * limit} if page > 1 else {}),
            "filter": filters,
            "select": "DOI,type,title,author,container-title,volume,issue,page,article-number,"
            "published-online,published-print,published,ISSN,update-to,updated-by",
        }
    quoted = [f'"{term}"' for term in terms]
    expr = quoted[0]
    if len(quoted) > 1:
        expr += " AND (" + " OR ".join(quoted[1:]) + ")"
    if source == "openalex":
        filters = f"from_publication_date:{start},to_publication_date:{end},is_retracted:false"
        if openalex_journals_only or journal_issn:
            filters += ",primary_location.source.type:journal,type:article|review"
        if journal_issn:
            filters += f",primary_location.source.issn:{journal_issn}"
        return {
            "search": expr,
            "filter": filters,
            "per_page": limit,
            **paged,
            "select": "id,doi,title,language,publication_year,publication_date,type,primary_location,authorships,biblio,is_retracted",
        }
    if source != "europe_pmc" or page != 1:
        raise ValueError("该来源不支持指定页。")
    return {
        "query": f'({expr}) AND FIRST_PDATE:[{start} TO {end}] AND PUB_TYPE:"journal article"',
        "pageSize": limit,
        "format": "json",
        "resultType": "core",
    }


def query_suffix(source, params):
    if source == "doaj":
        args = {k: params[k] for k in ("pageSize", "page") if k in params}
        return quote(params["expression"], safe="") + "?" + urlencode(args)
    return "?" + urlencode(params)


def _json_request(source, params, *, openalex_api_key=None):
    host, path = _ENDPOINTS[source]
    target = path + query_suffix(source, params)
    budget = article_budget(host, target)
    deadline = budget.deadline if budget else monotonic() + 10
    if openalex_api_key is not None:
        if source != "openalex":
            raise ValueError("该来源不支持 OpenAlex 认证。")
        return _read_json(host, target, deadline, openalex_api_key=openalex_api_key)
    if source == "crossref":
        with _article_slot(crossref_slot, deadline):
            return _read_json(host, target, deadline)
    return _read_json(host, target, deadline)


def _invalid_number(_value):
    raise ValueError("题录响应含无效数字。")


def _unique_fields(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("题录响应存在重复字段。")
    return result


def _read_json(host, target, deadline, *, openalex_api_key=None, extended_journal=False):
    # Directory lookups have their own separate opt-in. Neither wait choice
    # becomes part of the public request or a provider-wide default.
    budget = article_budget(host, target)
    directory = (host == access.HOST and target.startswith("/sources?")) or (
        host == "api.crossref.org" and target.startswith(("/journals?", "/journals/"))
    )
    if extended_journal and not directory:
        raise ValueError("延长等待仅适用于单次查刊。")
    socket_limit = budget.socket_limit if budget else (30 if extended_journal else 8)

    def remaining():
        seconds = deadline - monotonic()
        if seconds <= 0:
            raise TimeoutError
        return min(socket_limit, seconds)

    europe_host, europe_path = _ENDPOINTS["europe_pmc"]
    exact_europe = host == europe_host and target.startswith(europe_path + "?query=DOI%3A%22")
    auth = access.headers(host, target, openalex_api_key)
    with access.connection(HTTPSConnection(host, timeout=remaining()), openalex_api_key) as conn:
        conn.request(
            "GET",
            target,
            headers={"User-Agent": f"MolWeave/{__version__}", "Accept": "application/json", **auth},
        )
        sock = conn.sock
        if sock is not None or budget:
            read_timeout(sock, remaining())
        response = conn.getresponse()
        access.check_response(host, response, openalex_api_key)
        if exact_europe and response.status in (401, 403):
            raise EuropeDenied
        if budget and response.status in (401, 403):
            raise access.AccessDenied(response.status)
        if response.status != 200:
            if response.status == 404:
                raise _NotFound
            if response.status in (408, 504):
                raise UpstreamTimeout("服务未返回题录")
            raise ValueError("服务未返回题录")
        buffer = bytearray()
        while len(buffer) <= _MAX_RESPONSE:
            read_timeout(sock, remaining())
            block = response.read1(min(65536, _MAX_RESPONSE + 1 - len(buffer)))
            if not block:
                if directory or budget:
                    remaining()
                if exact_europe:
                    remaining()
                    return json.loads(
                        buffer.decode("utf-8"),
                        object_pairs_hook=_unique_fields,
                        parse_constant=_invalid_number,
                    )
                return access.decode(buffer, openalex_api_key)
            buffer.extend(block)
        raise ValueError("响应超过限制")


class EuropeDenied(ValueError):
    """No further DOI requests to this provider in this batch."""


class UpstreamTimeout(ValueError):
    """A timeout status with no upstream body or query details."""


class _NotFound(ValueError):
    pass


class _PageMismatch(ValueError):
    pass


def _check_page_echo(data, key, expected):
    """Never label a response as the requested page if the service says otherwise."""
    if not isinstance(data, dict) or (
        key in data and (type(data[key]) is not int or data[key] != expected)
    ):
        raise _PageMismatch


def _request(params):
    data = _json_request("crossref", params)
    message = data["message"]
    items = message["items"]
    if data["status"] != "ok" or not isinstance(items, list):
        raise ValueError("未获得有效题录")
    _check_page_echo(message.get("query", {}), "start-index", params.get("offset", 0))
    _check_page_echo(message, "items-per-page", params["rows"])
    return items[: params["rows"]]


def _request_europe_pmc(params):
    data = _json_request("europe_pmc", params)
    items = data["resultList"].get("result", [] if data.get("hitCount") == 0 else None)
    if not isinstance(items, list):
        raise TypeError("未获得有效题录")
    return items[: params["pageSize"]]


def _request_doaj(params):
    response = _json_request("doaj", params)
    _check_page_echo(response, "page", params.get("page", 1))
    _check_page_echo(response, "pageSize", params["pageSize"])
    items = response["results"]
    if not isinstance(items, list):
        raise TypeError("DOAJ 题录响应格式无效")
    return items[: params["pageSize"]]


def doi_key(value):
    if not isinstance(value, str):
        return ""
    value = re.sub(
        r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", "", value.strip(), flags=re.IGNORECASE
    ).lower()
    if any(piece in {"", ".", ".."} for piece in value.split("/")):
        return ""
    return value if re.fullmatch(r"10\.[0-9]{4,9}/[-._;()/:a-z0-9+]{1,230}", value) else ""


def _clean(value):
    if not isinstance(value, str):
        return ""
    value = unescape(value)
    if "<" in value:
        from .matching import preserve_exponents

        value = preserve_exponents(value)
    return " ".join(re.sub(r"<[^>]*>|[\x00-\x08\x0b-\x1f\x7f]", "", value).split())


def _notice(title):
    return re.match(
        r"(?i)^(?:retract(?:ed|ion)\b|withdraw(?:n|al)\b|corrigendum\b|erratum\b|correction\b|撤稿|撤回声明|更正声明|勘误)",
        title,
    )


def _parse(item, *, exact=False):
    doi = doi_key(item.get("DOI"))
    signal = updates.inspect(item)["status"]
    typ = item.get("type")
    kind = {
        "journal-article": "journal-article",
        "proceedings-article": "conference",
        "book": "book",
        "monograph": "book",
        "dissertation": "thesis",
        "book-chapter": "other",
        "other": "other",  # Literal Crossref type, never a fallback for unknown types.
    }.get(typ)
    if (
        not doi
        or not kind
        or (not exact and kind != "journal-article")
        or updates.blocked(signal)
        or item.get("is-retracted")
        or item.get("subtype") in {"retraction", "correction", "withdrawal"}
    ):
        return None
    if not isinstance(item.get("title"), list) or not isinstance(item.get("container-title", []), list):
        return None
    title = _clean(item["title"][0])
    if _notice(title):
        return None
    journal = _clean((item.get("container-title") or [""])[0])
    if kind in {"book", "thesis"}:
        journal = _clean(item.get("publisher")) or journal
    if exact and not journal:
        return None
    byline = crossref_byline(item.get("author"))
    # Use the earliest publication, never the Crossref deposited/indexed dates.
    parts = [
        item[k]["date-parts"][0]
        for k in ("published-online", "published-print", "published")
        if k in item
    ]
    if exact and not parts and "issued" in item:
        parts = [item["issued"]["date-parts"][0]]
    if not title or not parts or any(not p or not 1 <= len(p) <= 3 for p in parts):
        return None
    first = min(parts)
    if not all(type(n) is int for n in first):
        return None
    day = date(*(first + [1] * (3 - len(first))))
    issns = [
        s.upper()
        for s in item.get("ISSN", [])
        if isinstance(s, str) and re.fullmatch("[0-9]{4}-[0-9]{3}[0-9Xx]", s)
    ]
    record = {
        "title": title,
        "journal": journal,
        "language": _clean(item.get("language")),
        "document_type": kind,
        **byline,
        "date": day.isoformat()[: (4, 7, 10)[len(first) - 1]],
        "doi": doi,
        "issns": issns,
        "volume": _clean(item.get("volume")),
        "issue": _clean(item.get("issue")),
        "pages": _clean(item.get("page")),
        "article_number": _clean(item.get("article-number")),
    }
    if signal == "correction":
        record["update_note"] = updates.NOTE
    # Keep truncated results visible, never export a silently shortened citation.
    record["metadata_incomplete"] = "byline_review" in byline or any(
        isinstance(v, str) and len(v) > 600 for v in record.values()
    )
    return {k: v[:600] if isinstance(v, str) else v for k, v in record.items()}


def crossref(topics, method, start, end, warnings):
    terms = [TOPICS[t] for t in topics if t in TOPICS][:3]
    if not terms:
        warnings.append("没有可公开检索的受控主题词，未联网。")
        return []
    terms.extend(s for s in METHODS if s == method)
    params = parameters("crossref", terms, start, end, 15, legacy=True)
    try:
        items = _request(params)
    except (HTTPException, OSError, ValueError, KeyError, TypeError, RecursionError):
        warnings.append("Crossref 未返回可用数据，仅保留本地结果。请检查网络或稍后重试。")
        return []
    result = []
    flags = updates.collect(items)
    if flags:
        warnings.append(updates.warning(flags))
    for item in items:
        try:
            candidate = _parse(item)
        except (AttributeError, KeyError, IndexError, TypeError, ValueError, OverflowError):
            candidate = None
        if candidate:
            result.append(candidate)
    result = updates.screen(result, flags)
    if not result:
        warnings.append("Crossref 本次没有返回可用的期刊题录。")
    return updates.Screened(result, flags)


def _europe_pmc(item, *, publication=None):
    """Map Europe PMC core data without retaining abstracts, affiliations or contact details."""
    pub_types = {t.casefold() for t in item["pubTypeList"]["pubType"]}
    if (
        not pub_types.intersection({"journal article", "research-article", "journal-article"})
        or any(
            re.search("retract|correction|erratum|preprint|withdrawn|expression of concern", t)
            for t in pub_types
        )
        or updates.notice(item.get("title"))
        or item.get("isRetracted") in ("Y", True)
    ):
        return None
    doi = doi_key(item.get("doi"))
    info = item["journalInfo"]
    journal = info["journal"]
    raw = publication
    if raw is None:
        first = date.fromisoformat(item["firstPublicationDate"])
        raw = first.isoformat()
        # PubMed sometimes fills a missing day with the first of the month.
        # Refuse to infer precision from these normalized dates.
        if item.get("electronicPublicationDate") != raw and first.day == 1:
            printed = _clean(info.get("dateOfPublication"))
            if not re.fullmatch(r"\d{4}[- ](?:\d{2}|[A-Za-z]{3,9})[- ]\d{1,2}", printed):
                raw = raw[:4] if printed.isdigit() or not printed else raw[:7]
    author_list = item.get("authorList", {}).get("author", [])
    authors = []
    for person in author_list[:100]:
        family = _clean(person.get("lastName"))
        given = _clean(person.get("firstName")) or _clean(person.get("initials"))
        name = (
            ", ".join(p for p in (family, given) if p)
            if family
            else _clean(person.get("collectiveName")) or _clean(person.get("fullName"))
        )
        if name:
            authors.append(name)
    title = _clean(item.get("title"))
    if not title:
        return None
    issns = list(
        dict.fromkeys(
            s.upper()
            for s in [journal.get("essn"), journal.get("issn")]
            if isinstance(s, str) and re.fullmatch("[0-9]{4}-[0-9]{3}[0-9Xx]", s)
        )
    )
    pmcid = item.get("pmcid", "")
    # Prefer the full journal title. Most Europe PMC journalTitle fields are NLM abbreviations.
    record = {
        "doi": doi,
        "date": raw,
        "title": title,
        "journal": _clean(journal.get("title")),
        "language": _clean(item.get("language")),
        "document_type": "review" if "review" in pub_types else "journal-article",
        "issns": issns,
        "authors": authors,
        "volume": _clean(info.get("volume")),
        "issue": _clean(info.get("issue")),
        "pages": _clean(item.get("pageInfo")),
        "article_number": _clean(item.get("articleNumber")),
    }
    if isinstance(pmcid, str) and re.fullmatch(r"PMC[0-9]{1,12}", pmcid):
        record["pmcid"] = pmcid
    if item.get("source") in ("MED", "PMC") and re.fullmatch(
        r"(?:PMC)?\d{1,12}", str(item.get("id", ""))
    ):
        record["metadata_url"] = (
            "https://europepmc.org/article/" + item["source"] + "/" + str(item["id"])
        )
    else:
        record["metadata_url"] = (
            "https://europepmc.org/search?" + urlencode({"query": "DOI:" + doi}) if doi else ""
        )
    if not doi and not (record["journal"] and authors):
        return None
    record["metadata_incomplete"] = (
        len(authors) != len(author_list)
        or any(len(a) > 600 for a in authors)
        or any(isinstance(v, str) and len(v) > 600 for v in record.values())
    )
    record["authors"] = [a[:600] for a in authors]
    return {k: v[:600] if isinstance(v, str) else v for k, v in record.items()}


def _request_openalex(params, *, openalex_api_key=None):
    response = _json_request("openalex", params, **access.options(openalex_api_key))
    meta = response.get("meta", {})
    _check_page_echo(meta, "page", params.get("page", 1))
    _check_page_echo(meta, "per_page", params["per_page"])
    rows = response["results"]
    if not isinstance(rows, list):
        raise TypeError("题录响应格式无效")
    return rows[: params["per_page"]]


def _openalex_author(authorship):
    # The work's byline may differ from the consolidated author profile.
    name = _clean(authorship.get("raw_author_name")) or _clean(
        (authorship.get("author") or {}).get("display_name")
    )
    if len(name) > 200 or re.search(r"(?i)https?://|@|\bORCID\b", name):
        return ""
    return name


def _openalex(item, *, exact=False):
    from .records import normalize_paper

    title = _clean(item.get("title"))
    if (
        item.get("is_retracted")
        or item.get("type") in {"retraction", "erratum", "correction", "withdrawal"}
        or _notice(title)
        or updates.notice(title)
    ):
        return None
    source = (item.get("primary_location") or {}).get("source") or {}
    if source.get("is_suspected_hijacked"):
        return None
    venue = _clean(source.get("display_name"))
    typ = {
        "article": "journal-article",
        "review": "review",
        "book": "book",
        "dissertation": "thesis",
        "proceedings-article": "conference",
        "book-chapter": "other",
    }.get(item.get("type"))
    if exact and not typ:
        return None
    typ = typ or "other"
    if source.get("type") == "conference":
        typ = "conference"
    elif typ in ("journal-article", "review") and source.get("type") != "journal":
        typ = "other"
    if not venue and typ == "book":
        venue = _clean(source.get("host_organization_name"))
    biblio = item.get("biblio") or {}
    first, last = biblio.get("first_page"), biblio.get("last_page")
    pages = str(first) if first else ""
    if first and last and last != first:
        pages += f"-{last}"
    authors = [_openalex_author(a) for a in (item.get("authorships") or [])[:100]]
    url = _clean(item.get("id"))
    if not re.fullmatch(r"https://openalex\.org/W[0-9]+", url):
        url = ""
    published = _clean(item.get("publication_date"))
    if published.endswith("-01-01"):
        published = published[:4]  # OpenAlex may normalize a year-only date to 1 January.
    paper = normalize_paper(
        {
            "title": title,
            "doi": item.get("doi"),
            "date": published,
            "year": item.get("publication_year") or published[:4],
            "journal": venue,
            "issns": source.get("issn") or [],
            "source_url": url,
            "source_id": url.split("/")[-1],
            "authors": authors,
            "volume": biblio.get("volume"),
            "issue": biblio.get("issue"),
            "pages": pages,
            "language": item.get("language") or "unknown",
            "document_type": typ,
            "metadata_incomplete": not authors
            or len(authors) >= 100
            or not all(authors)
            or bool(item.get("is_authors_truncated")),
        },
        "openalex",
    )
    if any(re.search(r"[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]", name) for name in authors):
        paper["author_note"] = "OpenAlex 署名按来源顺序保留，请对照期刊原文核实姓、名和作者次序。"
    return paper


def _cn_record(item, source, start, end, include_partial_dates):
    from molweave.cnjournals._dates import date_bounds

    from .records import normalize_paper

    # The source date, not the interval or an upstream flag, is the only citation date.
    paper = normalize_paper(item, source)
    if (
        source == "cn_crossref"
        and paper["metadata_incomplete"]
        and valid_review(item.get("byline_review"), paper["authors"])
    ):
        paper["byline_review"] = item["byline_review"]
    published = paper["date"]
    first, last = date_bounds(published)
    partial = first < start or last > end
    if last < start or first > end or (partial and not include_partial_dates):
        return None
    if include_partial_dates:
        paper["date_match"] = {
            "precision": {4: "year", 7: "month", 10: "day"}[len(published)],
            "start": first,
            "end": last,
            "date_from": start,
            "date_to": end,
            "partial": partial,
        }
    return paper


def _date_counts(data, limit):
    # These are adapter-local counts before deduplication, never upstream page totals.
    raw = getattr(data, "date_stats", None)
    if not isinstance(raw, dict):
        return None
    counts = {k: raw.get(k) for k in ("checked", "excluded", "partial")}
    if not all(type(v) is int and 0 <= v <= limit for v in counts.values()):
        return None
    if counts["partial"] + counts["excluded"] > counts["checked"]:
        return None
    return counts


def _fetch(
    query, terms, start, end, requested_limit=15, *, openalex_api_key=None, include_partial_dates=False
):
    source = query["source"]
    budget = _article_budget.get()
    deadline = budget.deadline if budget else monotonic() + 10
    label = _LABELS[source]
    params = query["params"]
    page = query.get("page", 1)
    journal_issn = query.get("journal_issn")
    only_journals = query.get("openalex_journals_only") is True
    check_journal = source == "openalex" and (only_journals or bool(journal_issn))
    rejected_issn = 0
    rejected_journal_type = 0
    date_stats = None
    flags = {}

    def result(status, rows, detail):
        imprecise = sum(len(r["date"]) < 10 for r in rows)
        incomplete = sum(bool(r.get("metadata_incomplete") or not r.get("authors")) for r in rows)
        if imprecise:
            detail += f" 其中 {imprecise} 条只有年或月，不能核准具体发表日或严格引用。"
        if incomplete:
            detail += f" 其中 {incomplete} 条题录不完整，暂不可导出。"
        if status == "ok" and (imprecise or incomplete):
            status = "partial"
        scope = {}
        if date_stats is not None and status in ("ok", "partial", "empty"):
            scope["date_stats"] = date_stats
            page_stats = getattr(data, "page_stats", None)
            if isinstance(page_stats, dict):
                seen, missed = page_stats.get("received"), page_stats.get("title_misses")
                if (
                    type(seen) is int
                    and type(missed) is int
                    and 0 <= missed <= seen <= requested_limit
                    and missed + date_stats["checked"] <= seen
                    and (not missed or query.get("title_phrase"))
                ):
                    scope["page_stats"] = {"received": seen, "title_misses": missed}
            detail += f" 本页去重前核对日期 {date_stats['checked']} 条，按日期筛除 {date_stats['excluded']} 条。"
            if include_partial_dates:
                detail += f" 仅部分重叠、日期不确定的候选 {date_stats['partial']} 条。"
        if journal_issn:
            scope = {"journal_issn": journal_issn, "rejected_issn": rejected_issn}
            detail = f"限定 ISSN {journal_issn}。{detail}"
            if rejected_issn:
                detail += f" 已排除 {rejected_issn} 条刊号缺失、无效、冲突或不匹配的记录。"
        if check_journal:
            scope["rejected_journal_type"] = rejected_journal_type
            if only_journals:
                scope["openalex_journals_only"] = True
            detail += " 仅保留主来源为期刊的论文和综述。"
            if rejected_journal_type:
                detail += f" 已排除 {rejected_journal_type} 条主来源或文献类型不符的记录。"
        return rows, {
            "source": source,
            "upstream": UPSTREAMS[source],
            "page": page,
            "limit": requested_limit,
            **scope,
            **({"_updates": flags} if flags else {}),
            "status": status,
            "count": len(rows),
            "imprecise_dates": imprecise,
            "incomplete_records": incomplete,
            "message": f"{label} 第 {page} 页 · {detail}",
        }

    def limited(rows, seconds):
        timing, message = access.retry_info(seconds)
        rows, info = result("rate_limited", rows, message)
        return rows, {**info, **timing}

    def unsafe():
        rows, info = result("error", [], access.UNSAFE_MESSAGE)
        return rows, {**info, "_stop_upstream": True}

    def denied(code):
        if UPSTREAMS[source] == "openalex":
            return result("auth_error", [], str(access.AccessDenied(code)))
        return result("auth_error", [], "服务拒绝访问（401/403），请先核对访问权限。")

    try:
        if monotonic() >= deadline:
            raise _NotDispatched
        if source == "crossref":
            data = _request(params)
            parse = _parse
            limit = params["rows"]
        elif source == "openalex":
            data = _request_openalex(params, **access.options(openalex_api_key))
            parse = _openalex
            limit = params["per_page"]
        elif source == "doaj":
            from .doaj import parse_article

            with _article_slot(doaj_slot, deadline):
                data = _request_doaj(params)
            parse = parse_article
            limit = params["pageSize"]
        elif source in DOMESTIC_SOURCES:
            from molweave import cnjournals

            limit = requested_limit
            paging = {"page": page} if page > 1 else {}
            if include_partial_dates:
                paging["include_partial_dates"] = True
            if source == "cn_crossref":
                with _article_slot(crossref_slot, deadline):
                    data = cnjournals.search_crossref(list(terms), start, end, limit, **paging)
            elif source == "cn_doaj":
                with _article_slot(doaj_slot, deadline):
                    data = cnjournals.search_doaj(list(terms), start, end, limit, **paging)
            else:
                data = cnjournals.search(
                    list(terms), start, end, limit, **paging, **access.options(openalex_api_key)
                )

            date_stats = _date_counts(data, limit)

            def parse(item):
                return _cn_record(item, source, start, end, include_partial_dates)
        elif source == "europe_pmc":
            data = _request_europe_pmc(params)
            parse = _europe_pmc
            limit = params["pageSize"]
        else:
            raise ValueError("不支持的文献来源")
    except _NotDispatched:
        rows, info = result("skipped", [], "本机排队等待超时，本入口未发送请求。")
        return rows, {**info, "reason": "local_timeout"}
    except TimeoutError:
        return result("timeout", [], "超时，其他来源不受影响。")
    except _RateLimited as exc:
        return limited([], exc.seconds)
    except access.AccessDenied as exc:
        return denied(exc.code)
    except access.UnsafeResponse:
        return unsafe()
    except _PageMismatch:
        return result("error", [], "返回的页码、偏移量或每页数量与请求不一致，已拒收。")
    except (
        HTTPException,
        ImportError,
        RuntimeError,
        OSError,
        ValueError,
        TypeError,
        AttributeError,
        IndexError,
        KeyError,
        RecursionError,
        OverflowError,
    ):
        return result("error", [], "暂不可用或返回格式异常。")
    if not isinstance(data, list):
        return result("error", [], "题录格式异常，未切换来源。")
    from .matching import direct_hits, title_text

    if source == "crossref":
        flags = updates.collect(data[:limit])
    elif source in DOMESTIC_SOURCES:
        flags = getattr(data, "update_flags", {})
    elif source in ("openalex", "europe_pmc", "doaj"):
        flags = updates.other_source(data[:limit], doaj=source == "doaj")
    rows = []
    for position, raw in enumerate(data[:limit], 1):
        try:
            if check_journal and not openalex_journal_article(raw):
                rejected_journal_type += 1
                continue
            if journal_issn:
                actual = article_issns(source, raw)
                if journal_issn not in actual:
                    rejected_issn += 1
                    continue
            record = parse(raw)
            if not record:
                continue
            if journal_issn:
                # Keep all actual ISSNs. The requested code might be the second
                # one, and must not replace the journal's other edition.
                record["issns"] = actual
            published = record["date"]
            if source not in DOMESTIC_SOURCES and not (
                start[: len(published)] <= published <= end[: len(published)]
            ):
                continue
            topics = query.get("topics", terms)
            abstract = ""
            if source == "europe_pmc":
                abstract = _clean(raw.get("abstractText"))
            elif source == "doaj":
                abstract = _clean(raw["bibjson"].get("abstract"))
            record["source"] = source
            # Domestic providers perform their own local filtering and may
            # already know the original upstream position before filtering.
            if source in DOMESTIC_SOURCES:
                position = raw.get("position", position)
            if type(position) is int and 1 <= position <= limit:
                record["position"] = position
            record["title_hits"] = direct_hits(title_text(record), topics)
            if source == "cnjournals":
                from molweave.cnjournals._query import _variants

                equivalents = [word for t in topics for word in _variants(t)[1:]]
                record["equivalent_hits"] = direct_hits(title_text(record), equivalents)
            # Never turn the cut edge of a long abstract into a word boundary.
            checked = bool(abstract) and len(abstract) <= 24_000
            record["abstract_hits"] = (
                [t for t in direct_hits(abstract, topics) if t not in record["title_hits"]]
                if checked
                else []
            )
            if checked:
                record["abstract_checked"] = True
            rows.append(record)
        except (AttributeError, IndexError, KeyError, TypeError, ValueError, OverflowError):
            continue
    status = getattr(data, "status", None)
    if status == "auth_error":
        return denied(getattr(data, "denied_status", None))
    if getattr(data, "unsafe_response", False) or access.reflected([rows, flags], openalex_api_key):
        flags = {}
        return unsafe()
    if status == "timeout":
        return result("timeout", rows, "请求超时，未切换来源。")
    if status == "rate_limited" or getattr(data, "rate_limited", False):
        return limited(rows, getattr(data, "retry_after_seconds", None))
    if status == "empty" and not rows and date_stats and date_stats["excluded"]:
        return result("empty", [], "本页通过题录检查的记录均被日期筛除，未请求下一页。")
    if status == "empty" and not rows and getattr(data, "warnings", []):
        return result("empty", [], "本页无符合日期范围和精度要求的题录，未请求下一页。")
    if status in ("partial", "error") or getattr(data, "warnings", []):
        return result(
            "partial" if rows else "error",
            rows,
            f"部分记录不可用，已保留 {len(rows)} 条。" if rows else "目录请求失败或未返回可用题录。",
        )
    if not data:
        return result("empty", [], "此页未返回题录，可更换页码、关键词或日期后重新预览。")
    skipped = len(data[:limit]) - len(rows) - rejected_issn - rejected_journal_type
    if skipped or rejected_issn or rejected_journal_type:
        detail = f"保留 {len(rows)} 条。"
        if skipped:
            detail = f"保留 {len(rows)} 条，已跳过 {skipped} 条日期不符或格式不支持的记录。"
        return result("partial" if rows else "empty", rows, detail)
    return result("ok", rows, f"返回 {len(rows)} 条题录。")


def retrieve(preview, *, openalex_api_key=None):
    """Run independent services in parallel, sharing quota between views of one service."""
    groups = {}
    seconds = preview.get("wait_seconds", 10)
    validate_article_wait(seconds, preview["queries"])
    for q in preview["queries"]:
        groups.setdefault(UPSTREAMS[q["source"]], []).append(q)
    if openalex_api_key is not None:
        if "openalex" not in groups:
            raise ValueError("本次查询未选择 OpenAlex。")
        access.check_public(preview, openalex_api_key)

    def run(group, key, dispatched):
        stopped = ""
        for i, q in enumerate(group):
            source = q["source"]
            if stopped:
                page = q.get("page", preview.get("page", 1))
                yield (
                    [],
                    {
                        "source": source,
                        "upstream": UPSTREAMS[source],
                        "page": page,
                        "limit": preview["limit"],
                        **(
                            {"openalex_journals_only": True, "rejected_journal_type": 0}
                            if q.get("openalex_journals_only")
                            else {}
                        ),
                        "status": "skipped",
                        "count": 0,
                        "message": f"{_LABELS[source]} 第 {page} 页与前项共享上游，因{stopped}未发送。",
                    },
                )
                continue
            # The first request includes executor scheduling. A second view
            # on this upstream is dispatched only if the first allows it.
            start = monotonic() if i else dispatched
            budget = _ArticleBudget(q["url"], start + seconds, 30 if seconds == 30 else 8)
            token = _article_budget.set(budget)
            try:
                rows, info = _fetch(
                    q,
                    preview["terms"],
                    preview["date_from"],
                    preview["date_to"],
                    preview["limit"],
                    include_partial_dates=source in DOMESTIC_SOURCES
                    and preview.get("include_partial_dates") is True,
                    **access.options(key),
                )
            finally:
                _article_budget.reset(token)
            if info.pop("_stop_upstream", False):
                stopped = "返回内容不安全"
            elif info["status"] == "auth_error":
                stopped = "访问被拒绝"
            elif info["status"] == "rate_limited":
                stopped = "限流"
            yield rows, info

    with ThreadPoolExecutor(max_workers=len(groups)) as pool:
        tasks = [
            pool.submit(
                list, run(group, openalex_api_key if upstream == "openalex" else None, monotonic())
            )
            for upstream, group in groups.items()
        ]
        by_source = {info["source"]: (rows, info) for task in tasks for rows, info in task.result()}
    return updates.screen_pages([by_source[q["source"]] for q in preview["queries"]])
