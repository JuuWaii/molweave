"""Offline CSL-JSON export from a caller's current, already checked selection."""

from __future__ import annotations

import json
import re
from datetime import date
from hashlib import sha256

from .export import _line, _selection
from .journal import journal_code
from .records import LABELS, csl_names, ordinary_only, partial_date_note

_NOTES = {
    "references": "MolWeave 严格文献。仅适用于所核对的方法步骤。",
    "bibliography": "MolWeave 普通书目。不作为严格引用。",
    "candidates": "MolWeave 待核实候选。不作为严格引用，请单独核对。",
}
_TYPES = {
    "journal-article": ("article-journal", "container-title"),
    # A journal literature survey is not a critique of a particular work.
    "review": ("article-journal", "container-title"),
    "conference": ("paper-conference", "container-title"),
    "book": ("book", "publisher"),
    "thesis": ("thesis", "publisher"),
    "other": ("document", "container-title"),
}
_SOURCES = {**LABELS, "manual": "人工录入或校补", "reuse": "书目复用"}


def _issued(row):
    # Legacy records can have a complete year but no month/day. Never use January 1 as a default.
    year = int(_line(row["year"]))
    raw = row.get("date")
    if isinstance(raw, str) and re.fullmatch(r"[0-9]{4}-[0-9]{2}(?:-[0-9]{2})?", raw):
        parts = list(map(int, raw.split("-")))
        if parts[0] == year:
            try:
                date.fromisoformat(raw + "-01" if len(parts) == 2 else raw)
            except ValueError:
                pass
            else:
                return {"date-parts": [parts]}
    return {"date-parts": [[year]]}


def _byline(row):
    if (
        row.get("import_format") == "csl-json"
        and not ordinary_only(row)
        and (names := csl_names(row.get("csl_authors"), row["authors"]))
    ):
        return names
    # A comma or the order of characters alone does not identify a family name.
    return [{"literal": _line(author)} for author in row["authors"]]


def _item(row, key, doi, kind):
    typ, container = _TYPES.get(row.get("document_type", "journal-article"), _TYPES["other"])
    # Use only the canonical DOI or the bibliographic fingerprint. The namespace
    # separates portable citation keys from internal project/reference IDs.
    identity = sha256(("molweave:csl:" + key).encode("utf-8")).hexdigest()[:20]
    item = {
        "id": "mw-" + identity,
        "type": typ,
        "title": _line(row["title"]),
        "author": _byline(row),
        container: _line(row["journal"]),
        "issued": _issued(row),
        "note": _NOTES[kind],
    }
    if row.get("document_type") == "review":
        item["genre"] = "Review article"
    if kind != "references" and not ordinary_only(row) and partial_date_note(row):
        item["note"] += "国内期刊来源含日期不确定的边界记录，请核对发表日。"
    if doi:
        item["DOI"] = doi
    if row.get("language") in ("zh", "en"):
        item["language"] = row["language"]
    for field, value in (
        ("volume", row.get("volume")),
        ("issue", row.get("issue")),
        ("page", row.get("pages") or row.get("page")),
        ("number", row.get("article_number")),
    ):
        if type(value) in (int, str) and (text := _line(str(value))):
            item[field] = text
    for code in (row.get("issn"), *(row.get("issns") or [])):
        if not code:
            continue
        try:
            item["ISSN"] = journal_code(code)
        except ValueError:
            continue
        break
    sources = dict.fromkeys(
        _SOURCES[s] for s in row.get("sources", []) if isinstance(s, str) and s in _SOURCES
    )
    if sources:
        item["source"] = " / ".join(sources)
    return item


def export_csl(references: list[dict], *, kind: str) -> bytes:
    """Return one CSL array, or no bytes when there is nothing eligible to download."""
    if not isinstance(kind, str) or kind not in _NOTES:
        raise ValueError("请选择严格文献、普通书目或待核实候选。")
    rows, _ = _selection(references, candidate=kind == "candidates", general=kind == "bibliography")
    if not rows:
        return b""
    items = [_item(row, key, doi, kind) for key, (row, doi) in rows.items()]
    return (json.dumps(items, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")
