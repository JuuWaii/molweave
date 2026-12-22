"""Local Chinese journal directory and opt-in, ISSN-limited metadata discovery."""

from ._catalog import catalog, portals
from ._query import preview, preview_crossref

__all__ = ["catalog", "portals", "preview", "preview_crossref", "search", "search_crossref"]


def search(terms: list[str], date_from: str, date_to: str, limit: int = 15) -> list[dict]:
    """Use only after the caller has confirmed the corresponding preview for this request."""
    from ._online import retrieve

    return retrieve(preview(terms, date_from, date_to, limit), date_from, date_to)


def search_crossref(terms: list[str], date_from: str, date_to: str, limit: int = 15) -> list[dict]:
    """Run the explicitly selected Crossref query after the caller checks its one-use consent."""
    from ._online import retrieve

    return retrieve(preview_crossref(terms, date_from, date_to, limit), date_from, date_to)
