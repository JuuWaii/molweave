"""Local Chinese journal directory and opt-in, ISSN-limited metadata discovery."""

from ._catalog import catalog, match_journal, portals
from ._query import preview, preview_crossref, preview_doaj

__all__ = [
    "catalog",
    "match_journal",
    "portals",
    "preview",
    "preview_crossref",
    "preview_doaj",
    "search",
    "search_crossref",
    "search_doaj",
]


def search(
    terms: list[str],
    date_from: str,
    date_to: str,
    limit: int = 15,
    *,
    page: int = 1,
    openalex_api_key: str | None = None,
    include_partial_dates: bool = False,
) -> list[dict]:
    """Use only after the caller has confirmed the corresponding preview for this request."""
    from ._online import retrieve

    query = preview(terms, date_from, date_to, limit, page=page)
    return retrieve(
        query,
        date_from,
        date_to,
        openalex_api_key=openalex_api_key,
        include_partial_dates=include_partial_dates,
    )


def search_crossref(
    terms: list[str],
    date_from: str,
    date_to: str,
    limit: int = 15,
    *,
    page: int = 1,
    include_partial_dates: bool = False,
) -> list[dict]:
    """Run the explicitly selected Crossref query after the caller checks its one-use consent."""
    from ._online import retrieve

    query = preview_crossref(terms, date_from, date_to, limit, page=page)
    return retrieve(query, date_from, date_to, include_partial_dates=include_partial_dates)


def search_doaj(
    terms: list[str],
    date_from: str,
    date_to: str,
    limit: int = 15,
    *,
    page: int = 1,
    include_partial_dates: bool = False,
) -> list[dict]:
    """One domestic DOAJ article search, only after the caller checks the approved preview."""
    from ._online import retrieve

    query = preview_doaj(terms, date_from, date_to, limit, page=page)
    return retrieve(query, date_from, date_to, include_partial_dates=include_partial_dates)
