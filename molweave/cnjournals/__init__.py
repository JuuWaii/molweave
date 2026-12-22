"""Local Chinese journal directory and opt-in, ISSN-limited metadata discovery."""

from ._catalog import catalog, portals
from ._query import preview

__all__ = ["catalog", "portals", "preview", "search"]


def search(terms: list[str], date_from: str, date_to: str, limit: int = 15) -> list[dict]:
    """Use only after the caller has confirmed the corresponding preview for this request."""
    from ._online import retrieve

    return retrieve(preview(terms, date_from, date_to, limit), date_from, date_to)
