"""One quoted DOI on Europe PMC. Verify the whole page before choosing a journal record."""

from __future__ import annotations

import re
from datetime import date
from threading import Lock
from time import monotonic
from urllib.parse import urlencode

from . import online
from .journal import journal_code

SOURCE = "europe_pmc"
IDENTITY = re.compile(r"(?:MED:[1-9][0-9]{0,11}|PMC:PMC[1-9][0-9]{0,11})")
_LIMIT = 4
_LOCK = Lock()
_next_request = 0.0


def target(doi):
    params = {"query": f'DOI:"{doi}"', "format": "json", "pageSize": _LIMIT, "resultType": "core"}
    return online._ENDPOINTS[SOURCE][1] + "?" + urlencode(params)


def request(doi, deadline):
    """Space exact lookups locally. No credentials, cursor, expansion or follow-up call."""
    global _next_request
    if not _LOCK.acquire(timeout=max(0, deadline - monotonic())):
        raise TimeoutError
    try:
        online._wait_until(_next_request, deadline)
        _next_request = monotonic() + 0.25
        return online._read_json(
            online._ENDPOINTS[SOURCE][0], target(doi), min(deadline, monotonic() + 10)
        )
    finally:
        _LOCK.release()


def _page(data, doi):
    count = data["hitCount"]
    echo = data.get("request", {})
    if (
        type(count) is not int
        or count < 0
        or "error" in data
        or not isinstance(echo, dict)
        or any(echo[k] != f'DOI:"{doi}"' for k in ("queryString", "query") if k in echo)
        or echo.get("resultType", "core") != "core"
        or str(echo.get("pageSize", _LIMIT)) != str(_LIMIT)
        or echo.get("synonym", False) is not False
        or echo.get("cursorMark", "*") != "*"
        or "page" in echo
        and str(echo["page"]) != "1"
    ):
        raise ValueError
    items = data["resultList"].get("result", [] if count == 0 else None)
    if not isinstance(items, list) or len(items) != min(count, _LIMIT):
        raise ValueError
    return count, items


def _identity(item):
    source = item["source"]
    identifier = str(item["id"])
    identity = source + ":" + identifier
    if not IDENTITY.fullmatch(identity):
        raise ValueError
    pmid = str(item.get("pmid", identifier if source == "MED" else ""))
    pmcid = item.get("pmcid", identifier if source == "PMC" else "")
    if (
        source == "MED"
        and pmid != identifier
        or source == "PMC"
        and pmcid != identifier
        or pmid
        and not re.fullmatch("[1-9][0-9]{0,11}", pmid)
        or pmcid
        and not re.fullmatch("PMC[1-9][0-9]{0,11}", pmcid)
    ):
        raise ValueError
    return identity, pmid, pmcid


def _publication(item):
    """Retain only the available precision. A normalized first of month can be a placeholder."""
    value = item.get("firstPublicationDate") or str(item.get("pubYear", ""))
    if not re.fullmatch(r"[12][0-9]{3}(?:-[0-9]{2}(?:-[0-9]{2})?)?", value):
        raise ValueError
    first = date.fromisoformat(value + {4: "-01-01", 7: "-01", 10: ""}[len(value)])
    if len(value) < 10 or first.day != 1 or item.get("electronicPublicationDate") == value:
        return value
    printed = online._clean(item["journalInfo"].get("dateOfPublication"))
    match = re.fullmatch(r"([0-9]{4})[ -]([0-9]{2}|[A-Za-z]{3,9})(?:[ -]([0-9]{1,2}))?", printed)
    if not match or match[1] != value[:4]:
        return value[:4] if first.month == 1 or not printed or printed.isdigit() else value[:7]
    month = match[2][:3].lower()
    if month not in (
        value[5:7],
        ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"][
            first.month - 1
        ],
    ):
        return value[:4] if first.month == 1 else value[:7]
    return value if match[3] in ("01", "1") else value[:7]


def _project(item):
    # Share topic retrieval's journal/type, retraction, byline and publication-field mapping.
    from .stored import _list, _text

    identity, pmid, pmcid = _identity(item)
    types = item["pubTypeList"]["pubType"]
    authors = item.get("authorList", {}).get("author", [])
    if not isinstance(types, list) or not isinstance(authors, list) or len(types) > 100:
        raise ValueError
    if item.get("isRetracted", "N") not in ("N", False) or any(
        re.search(
            "retract|erratum|correction|withdrawn|preprint|expression of concern", key, re.IGNORECASE
        )
        for key in types
    ):
        return None
    # Do not run markup cleanup on arbitrarily large strings. Use only citation fields
    # here; core responses can also contain a long abstract or institutional addresses.
    info = item["journalInfo"]
    journal = info["journal"]
    inputs = [item.get(key) for key in ("title", "pageInfo", "articleNumber", "language")]
    inputs.extend(
        (journal.get("title"), info.get("volume"), info.get("issue"), info.get("dateOfPublication"))
    )
    inputs.extend(
        person.get(key)
        for person in authors[:100]
        for key in ("firstName", "lastName", "initials", "collectiveName", "fullName")
    )
    if any(v is not None and (not isinstance(v, str) or len(v) > 4096) for v in inputs):
        raise ValueError
    mapped = online._europe_pmc(item, publication=_publication(item))
    if not mapped or not mapped["journal"] or online._notice(mapped["title"]):
        return None
    # No synopsis, full text, addresses, provider links or extra authorship properties.
    mapped.pop("metadata_url", None)
    mapped.pop("pmcid", None)
    mapped["source_id"] = identity
    mapped["authors"] = _list(mapped["authors"], 100, 260)
    for key in ("title", "journal", "language", "volume", "issue", "pages", "article_number"):
        mapped[key] = _text(
            mapped[key],
            600 if key in ("title", "journal") else 128,
            locator=key in ("pages", "article_number", "volume", "issue"),
        )
    mapped["issns"] = [journal_code(code) for code in mapped["issns"]]
    return mapped, pmid, pmcid


def resolve(data, doi):
    count, items = _page(data, doi)
    if count == 0:
        return None, "not_found", "本次精确查询返回 0 条，不能据此否定该 DOI。"
    ambiguous = None, "ambiguous", "同 DOI 返回多条记录，身份或字段无法唯一核对，未采用。"
    if count > 2:
        return ambiguous
    records = {}
    for item in items:
        raw = item.get("doi")
        if not isinstance(raw, str) or not raw.isascii() or raw.lower() != doi:
            return None, "mismatch", "返回的 DOI 缺失或不一致，整组未采用。"
        result = _project(item)
        if not result:
            return None, "unsupported", "并非支持的期刊记录、属于更正撤回或缺少必要题录。"
        if item["source"] in records:
            return ambiguous
        records[item["source"]] = result
    if len(records) == 2:
        # Only prefer MED for an explicitly linked PMC mirror with the same public fields.
        med, pmid, pmcid = records["MED"]
        pmc, other_pmid, other_pmcid = records["PMC"]
        if (
            not (pmid == other_pmid or pmcid == other_pmcid)
            or other_pmid
            and pmid != other_pmid
            or pmcid
            and pmcid != other_pmcid
            or med["metadata_incomplete"]
            or any(med[k] != pmc[k] for k in med if k != "source_id")
        ):
            return ambiguous
    return (records.get("MED") or records["PMC"])[0], "ok", ""
