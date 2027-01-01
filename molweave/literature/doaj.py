"""Parse public DOAJ article metadata. No lookups of journals, authors or full text."""

from __future__ import annotations

import re
from datetime import date

from . import updates
from .online import _clean, _notice, doi_key
from .rankings import _issn
from .records import normalize_paper


def expression(terms, first, last):
    """Phrases only. The DOAJ API disallows wildcard and fuzzy search syntax."""
    if any(re.search(r'["\\*~]', term) for term in terms):
        raise ValueError("DOAJ 仅接受公开检索短语，请去除引号、反斜线、星号或波浪号。")
    first = date.fromisoformat(first) if isinstance(first, str) else first
    last = date.fromisoformat(last) if isinstance(last, str) else last
    years = f"bibjson.year:[{first.year} TO {last.year}]"
    if not terms:
        # The domestic view can be restricted to a selected ISSN only.
        return years
    query = f'bibjson.title:"{terms[0]}"'
    if len(terms) > 1:
        alternatives = [
            f'bibjson.{field}:"{term}"' for term in terms[1:] for field in ("title", "abstract")
        ]
        query += " AND (" + " OR ".join(alternatives) + ")"
    return query + " AND " + years


def _publication_date(bib):
    # created_date and last_updated describe the database entry, not publication.
    year = str(bib.get("year", ""))
    if not re.fullmatch("[12][0-9]{3}", year):
        raise ValueError("缺少发表年份")
    parts = [year]
    for key in ("month", "day"):
        value = bib.get(key)
        if value in (None, ""):
            break
        if not re.fullmatch("[0-9]{1,2}", str(value)):
            raise ValueError("发表日期无效")
        parts.append(str(value).zfill(2))
    return "-".join(parts)


def _identifiers(bib, journal):
    dois, codes = set(), []
    for item in bib.get("identifier") or []:
        typ = _clean(item.get("type")).casefold()
        if typ == "doi":
            doi = doi_key(item.get("id"))
            if not doi:
                raise ValueError("DOAJ 题录 DOI 格式无效")
            dois.add(doi)
        elif typ in {"pissn", "eissn", "issn"}:
            codes.append(item.get("id"))
    if len(dois) > 1:
        raise ValueError("DOAJ 题录含不同 DOI")
    issns = []
    listed = journal.get("issns") or []
    if isinstance(listed, str):
        listed = [listed]
    for value in [*codes, *listed]:
        try:
            code = _issn(_clean(value))
        except ValueError:
            continue
        if code and code != "0000-0000" and code not in issns:
            issns.append(code)
    return next(iter(dois), ""), issns


def _byline(entries):
    authors = []
    for entry in entries[:100]:
        name = _clean(entry.get("name")) if isinstance(entry, dict) else ""
        if name and len(name) <= 200 and not re.search(r"(?i)https?://|@|\bORCID\b", name):
            authors.append(name)
    return authors


def _parse(item):
    bib = item["bibjson"]
    title = _clean(bib.get("title"))
    if _notice(title) or updates.notice(title) or bib.get("is_retracted") or item.get("is_retracted"):
        return None
    source_id = item.get("id", "")
    if source_id and not re.fullmatch("[0-9a-fA-F]{32}", source_id):
        return None
    journal = bib["journal"]
    identifier, issns = _identifiers(bib, journal)
    byline = bib.get("author") or []
    authors = _byline(byline)
    first, last = (bib.get(k) for k in ("start_page", "end_page"))
    if any(v is not None and type(v) not in (str, int) for v in (first, last)):
        return None
    first, last = (str(v).strip() if v is not None else "" for v in (first, last))
    pages = f"{first}-{last}" if first and last and first != last else first
    # Journal languages are separate. Never infer the article's language from
    # a journal, a country's code, a translated title or the query itself.
    language = bib.get("language")
    if isinstance(language, list):
        language = language[0] if len(language) == 1 else None
    return normalize_paper(
        {
            "title": title,
            "authors": authors,
            "journal": _clean(journal.get("title")),
            "date": _publication_date(bib),
            "doi": identifier,
            "issns": issns,
            "country": _clean(journal.get("country")),
            "language": _clean(language) or "unknown",
            "journal_languages": journal.get("language"),
            "volume": journal.get("volume"),
            "issue": journal.get("number"),
            "pages": pages,
            "article_number": bib.get("article_number"),
            "source_id": source_id,
            "metadata_url": "https://doaj.org/article/" + source_id if source_id else "",
            "metadata_incomplete": not authors or len(authors) != len(byline),
        },
        "doaj",
    )


def parse_article(item: dict) -> dict | None:
    """Skip malformed items individually, never copy affiliations, links or e-mail."""
    try:
        return _parse(item)
    except (TypeError, AttributeError, ValueError, KeyError, IndexError, OverflowError):
        return None
