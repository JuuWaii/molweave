"""MolWeave literature and bibliographic evidence."""

from ._openalex import validate_openalex_key
from .checklist import reference_checklist
from .checklist_export import export_checklist
from .csl import export_csl
from .doi import lookup_dois, preview_dois
from .export import export_bibliography, export_candidates, export_endnote
from .rankings import import_rankings
from .records import filter_references, merge_references, reference_key
from .review import review_reference
from .search import (
    apply_rankings,
    normalize_references,
    preview_search,
    reference_view,
    search_literature,
)
from .terms import suggest_terms, term_catalog

__all__ = [
    "apply_rankings",
    "export_bibliography",
    "export_candidates",
    "export_checklist",
    "export_csl",
    "export_endnote",
    "filter_references",
    "import_rankings",
    "lookup_dois",
    "merge_references",
    "normalize_references",
    "preview_dois",
    "preview_search",
    "reference_checklist",
    "reference_key",
    "reference_view",
    "review_reference",
    "search_literature",
    "suggest_terms",
    "term_catalog",
    "validate_openalex_key",
]
