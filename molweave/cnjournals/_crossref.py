"""Crossref journal metadata with an independent local check of both ISSN and container name."""

import re
from calendar import monthrange
from datetime import date
from urllib.parse import quote

from ._catalog import edition_matches
from ._online import _doi, _text
from ._query import _CJK, _key

_NOTICE = re.compile(
    r"^(?:retract(?:ed|ion)|withdraw(?:n|al)|corrigendum|erratum|correction|expression of concern)\b"
    r"|^(?:撤稿|撤回声明|更正声明|勘误)",
    re.IGNORECASE,
)


def _published(item, start, end):
    # Match the general Crossref provider's earliest publication rule. Never substitute an
    # indexing date, invent a day, or include a partial year/month straddling a date boundary.
    dates = []
    for field in ("published", "published-online", "published-print"):
        if field not in item:
            continue
        parts = item[field]["date-parts"]
        if not isinstance(parts, list) or len(parts) != 1 or not isinstance(parts[0], list):
            return None
        values = parts[0]
        if not 1 <= len(values) <= 3 or not all(type(n) is int for n in values):
            return None
        dates.append((date(*(values + [1] * (3 - len(values)))), len(values)))
    if not dates:
        return None
    first, precision = min(dates)
    last = first
    if precision == 1:
        last = date(first.year, 12, 31)
    elif precision == 2:
        last = first.replace(day=monthrange(first.year, first.month)[1])
    if not start <= first.isoformat() <= last.isoformat() <= end:
        return None
    return first.isoformat()[: (4, 7, 10)[precision - 1]]


def _journal_key(value):
    # Crossref uses both “Acta Physico Chimica Sinica” and “Acta Physico-Chimica Sinica”.
    return re.sub(r"[\s.\-‐‑–—]+", "", _key(value).replace("&", "and"))


def _journal(item, catalog, allowed, year):
    codes = item.get("ISSN")
    names = item.get("container-title")
    if not isinstance(codes, list) or not 1 <= len(codes) <= 12:
        return None
    if not isinstance(names, list) or not 1 <= len(names) <= 8:
        return None
    if any(not isinstance(v, str) or not re.fullmatch("[0-9]{4}-[0-9]{3}[0-9Xx]", v) for v in codes):
        return None
    known = catalog.keys() & {v.upper() for v in codes}
    if len(known) != 1:
        return None
    issn = known.pop()
    if issn not in allowed or not edition_matches(issn, year):
        return None
    journal = catalog[issn]
    expected = {_journal_key(journal[k]) for k in ("name", "english_name")}
    if any(not isinstance(v, str) or _journal_key(_text(v)) not in expected for v in names):
        return None
    return journal


def _author(row):
    # Some deposits put full institutional postal addresses in extra name-only author objects.
    # Keep only structured names, and signal incompleteness if we drop any author.
    family, given = (_text(row.get(k)) for k in ("family", "given"))
    if not family or len(family) + len(given) > 200:
        return ""
    if _CJK.search(family) and (not given or _CJK.search(given)):
        return family + given
    return family + ", " + given if given else family


def parse_item(item, catalog, query, start, end):
    if (
        item.get("type") != "journal-article"
        or item.get("update-to")
        or item.get("is-retracted")
        or item.get("subtype") in ("retraction", "correction", "withdrawal")
    ):
        return None
    doi = _doi(item.get("DOI"))
    day = _published(item, start, end)
    if not doi or not day:
        return None
    year = int(day[:4])
    journal = _journal(item, catalog, query["issns"], year)
    titles = item.get("title")
    if not journal or not isinstance(titles, list) or not titles or not isinstance(titles[0], str):
        return None
    title = _text(titles[0])
    if not title or _NOTICE.match(title):
        return None
    byline = item.get("author") or []
    if not isinstance(byline, list):
        return None
    authors = [name for person in byline[:100] if (name := _author(person))]
    issn = journal["issn"]
    title_key = _key(title)
    return {
        "title": title,
        "year": year,
        "date": day,
        # Keep the reported journal title for RIS/EndNote, including English publication names.
        "journal": _text(item["container-title"][0]),
        "issn": issn,
        "issns": [issn],
        "authors": authors,
        "doi": doi,
        "volume": _text(item.get("volume")),
        "issue": _text(item.get("issue")),
        "pages": _text(item.get("page")),
        "article_number": _text(item.get("article-number")),
        "document_type": "journal-article",
        "source": "cn_crossref",
        "upstream": "crossref",
        "source_id": doi,
        "source_url": "https://doi.org/" + doi,
        "metadata_url": "https://api.crossref.org/works/" + quote(doi, safe="/"),
        "journal_evidence": journal["evidence_url"],
        "language": "unknown",
        "country": "CN",
        "domestic": True,
        "classifications": [journal["category"]],
        "title_hits": [t for t in query["topics"] if _key(t) in title_key],
        "abstract_hits": [],
        "equivalent_hits": [],
        "metadata_incomplete": not authors or len(authors) != len(byline),
        "relevance": f"Crossref 刊名与 ISSN {issn} 一致。全文语种、撤稿状态、方法和分区待核实。",
    }
