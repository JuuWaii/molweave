"""Read-only public literature queries. No client credentials, proxies or redirect following."""

from __future__ import annotations

import json
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from html import unescape
from http.client import HTTPException, HTTPSConnection
from time import monotonic
from urllib.parse import urlencode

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
    "cluster": "molecular cluster",
    "periodic": "periodic DFT",
    "polymer": "polymer",
    "md": "molecular dynamics",
    "qmmm": "QM/MM",
    "shape": "radius of gyration",
    "rmsd": "RMSD",
    "pca": "principal component analysis",
    "solvation": "solvation free energy",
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
}
_LABELS = {
    "crossref": "Crossref",
    "europe_pmc": "Europe PMC",
    "openalex": "OpenAlex",
    "cnjournals": "国内期刊",
}
_MAX_RESPONSE = 2_500_000


def endpoint(source):
    host, path = _ENDPOINTS[source]
    return f"https://{host}{path}"


def parameters(source, terms, start, end, limit, *, legacy=False):
    if source == "crossref":
        return {
            **({} if legacy else {"query.title": terms[0]}),
            "query.bibliographic": " ".join(terms),
            "rows": limit,
            "filter": f"type:journal-article,from-pub-date:{start},until-pub-date:{end}",
            "select": "DOI,type,title,author,container-title,volume,issue,page,article-number,"
            "published-online,published-print,published,ISSN,update-to",
        }
    quoted = [f'"{term}"' for term in terms]
    expr = quoted[0]
    if len(quoted) > 1:
        expr += " AND (" + " OR ".join(quoted[1:]) + ")"
    if source == "openalex":
        return {
            "search": expr,
            "filter": f"from_publication_date:{start},to_publication_date:{end},is_retracted:false",
            "per_page": limit,
            "select": "id,doi,title,language,publication_year,publication_date,type,primary_location,authorships,biblio,is_retracted",
        }
    return {
        "query": f'({expr}) AND FIRST_PDATE:[{start} TO {end}] AND PUB_TYPE:"journal article"',
        "pageSize": limit,
        "format": "json",
        "resultType": "core",
    }


def _json_request(source, params):
    host, path = _ENDPOINTS[source]
    deadline = monotonic() + 10
    conn = HTTPSConnection(host, timeout=8)
    try:
        conn.request(
            "GET",
            path + "?" + urlencode(params),
            headers={"User-Agent": "MolWeave/0.2", "Accept": "application/json"},
        )
        response = conn.getresponse()
        if response.status != 200:
            if response.status == 429:
                raise _RateLimited
            raise ValueError("服务未返回题录")
        buffer = bytearray()
        while len(buffer) <= _MAX_RESPONSE:
            remaining = deadline - monotonic()
            if remaining <= 0:
                raise TimeoutError
            if conn.sock:
                conn.sock.settimeout(min(8, remaining))
            block = response.read1(min(65536, _MAX_RESPONSE + 1 - len(buffer)))
            if not block:
                return json.loads(buffer)
            buffer.extend(block)
        raise ValueError("响应超过限制")
    finally:
        conn.close()


class _RateLimited(ValueError):
    pass


def _request(params):
    data = _json_request("crossref", params)
    items = data["message"]["items"]
    if data["status"] != "ok" or not isinstance(items, list):
        raise ValueError("未获得有效题录")
    return items[: params["rows"]]


def _request_europe_pmc(params):
    data = _json_request("europe_pmc", params)
    items = data["resultList"].get("result", [] if data.get("hitCount") == 0 else None)
    if not isinstance(items, list):
        raise TypeError("未获得有效题录")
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
    return " ".join(re.sub(r"<[^>]*>|[\x00-\x08\x0b-\x1f\x7f]", "", unescape(value)).split())


def _parse(item):
    doi = doi_key(item.get("DOI"))
    if not doi or item.get("type") != "journal-article" or item.get("update-to"):
        return None
    if not isinstance(item.get("title"), list) or not isinstance(item.get("container-title", []), list):
        return None
    title = _clean(item["title"][0])
    journal = _clean(item.get("container-title", [""])[0])
    authors = []
    for person in item.get("author", [])[:100]:
        parts = [_clean(person.get(k)) for k in ("family", "given")]
        author = ", ".join(x for x in parts if x) or _clean(person.get("name"))
        if author:
            authors.append(author)
    # Use the earliest publication, never the Crossref deposited/indexed dates.
    parts = [
        item[k]["date-parts"][0]
        for k in ("published-online", "published-print", "published")
        if k in item
    ]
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
        "authors": authors,
        "date": day.isoformat()[: (4, 7, 10)[len(first) - 1]],
        "doi": doi,
        "issns": issns,
        "volume": _clean(item.get("volume")),
        "issue": _clean(item.get("issue")),
        "pages": _clean(item.get("page")),
        "article_number": _clean(item.get("article-number")),
    }
    # Keep truncated results visible, never export a silently shortened citation.
    record["metadata_incomplete"] = (
        len(authors) != len(item.get("author", []))
        or any(len(a) > 600 for a in authors)
        or any(isinstance(v, str) and len(v) > 600 for v in record.values())
    )
    record["authors"] = [a[:600] for a in authors]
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
    for item in items:
        try:
            candidate = _parse(item)
        except (AttributeError, KeyError, IndexError, TypeError, ValueError, OverflowError):
            candidate = None
        if candidate:
            result.append(candidate)
    if not result:
        warnings.append("Crossref 本次没有返回可用的期刊题录。")
    return result


def _europe_pmc(item):
    """Map Europe PMC core data without retaining abstracts, affiliations or contact details."""
    pub_types = {t.casefold() for t in item["pubTypeList"]["pubType"]}
    if (
        not pub_types.intersection({"journal article", "research-article", "journal-article"})
        or any(re.search("retract|correction|erratum|preprint|withdrawn", t) for t in pub_types)
        or item.get("isRetracted") in ("Y", True)
    ):
        return None
    doi = doi_key(item.get("doi"))
    info = item["journalInfo"]
    journal = info["journal"]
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
        record["metadata_url"] = "https://europepmc.org/article/" + item["source"] + "/" + item["id"]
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


def _request_openalex(params):
    rows = _json_request("openalex", params)["results"]
    if not isinstance(rows, list):
        raise TypeError("题录响应格式无效")
    return rows[: params["per_page"]]


def _openalex(item):
    from .records import normalize_paper

    if item.get("is_retracted") or item.get("type") in {"retraction", "erratum", "correction"}:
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
    }.get(item.get("type"), "other")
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
    authors = [
        _clean((a.get("author") or {}).get("display_name") or a.get("raw_author_name"))
        for a in item.get("authorships", [])
    ]
    url = _clean(item.get("id"))
    if not re.fullmatch(r"https://openalex\.org/W[0-9]+", url):
        url = ""
    published = _clean(item.get("publication_date"))
    if published.endswith("-01-01"):
        published = published[:4]  # OpenAlex may normalize a year-only date to 1 January.
    return normalize_paper(
        {
            "title": _clean(item.get("title")),
            "doi": item.get("doi"),
            "date": published,
            "year": published[:4] or item.get("publication_year"),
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
            "metadata_incomplete": len(authors) >= 100 or not all(authors),
        },
        "openalex",
    )


def _cn_record(item):
    from .records import normalize_paper

    return normalize_paper(item, "cnjournals")


def _fetch(query, terms, start, end, requested_limit=15):
    source = query["source"]
    label = _LABELS[source]
    params = query["params"]

    def result(status, rows, detail):
        return rows, {
            "source": source,
            "status": status,
            "count": len(rows),
            "message": label + " " + detail,
        }

    try:
        if source == "crossref":
            data = _request(params)
            parse = _parse
            limit = params["rows"]
        elif source == "openalex":
            data = _request_openalex(params)
            parse = _openalex
            limit = params["per_page"]
        elif source == "cnjournals":
            from molweave import cnjournals

            limit = requested_limit
            data = cnjournals.search(list(terms), start, end, limit)
            parse = _cn_record
        else:
            data = _request_europe_pmc(params)
            parse = _europe_pmc
            limit = params["pageSize"]
    except TimeoutError:
        return result("timeout", [], "超时，其他来源不受影响。")
    except _RateLimited:
        return result("error", [], "请求受到限流，请稍后再试。")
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
    rows = []
    for raw in data[:limit]:
        try:
            record = parse(raw)
            if not record:
                continue
            published = record["date"]
            if not start[: len(published)] <= published <= end[: len(published)]:
                continue
            title = record["title"].casefold()
            abstract = (
                _clean(raw.get("abstractText"))[:24_000].casefold() if source == "europe_pmc" else ""
            )
            record["source"] = source
            record["title_hits"] = [t for t in terms if t.casefold() in title]
            record["abstract_hits"] = [
                t for t in terms if t.casefold() in abstract and t.casefold() not in title
            ]
            rows.append(record)
        except (AttributeError, IndexError, KeyError, TypeError, ValueError, OverflowError):
            continue
    if getattr(data, "status", None) == "timeout":
        return result("timeout", rows, "超时，其他来源不受影响。")
    if getattr(data, "warnings", []):
        return result(
            "partial" if rows else "error",
            rows,
            "部分目录不可用，已保留可用题录。" if rows else "目录请求失败或未返回可用题录。",
        )
    if not data:
        return result("empty", [], "未找到题录，可修改关键词或日期后重新预览。")
    if len(rows) < len(data[:limit]):
        return result(
            "partial" if rows else "empty",
            rows,
            f"保留 {len(rows)} 条，已跳过 {len(data[:limit]) - len(rows)} 条日期不符或格式不支持的记录。",
        )
    return result("ok", rows, f"返回 {len(rows)} 条可用题录。")


def retrieve(preview):
    """At most one request per selected provider, in deterministic preview order."""
    with ThreadPoolExecutor(max_workers=len(preview["queries"])) as pool:
        tasks = [
            pool.submit(
                _fetch, q, preview["terms"], preview["date_from"], preview["date_to"], preview["limit"]
            )
            for q in preview["queries"]
        ]
        return [task.result() for task in tasks]
