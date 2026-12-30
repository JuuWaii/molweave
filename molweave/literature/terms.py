"""Match complete public search terms locally. Never read a project or build a query."""

from __future__ import annotations

import re
from dataclasses import dataclass

from molweave.cnjournals import match_journal

from ._terms_data import GROUPS, PAIRS, RELATED
from .query import _validate_terms

_VERSION = "1"
_WARNINGS = (
    "本机词表仅供选择检索表达，不能作为专业译名或文献证据，不保证命中。",
    "相关扩展会改变检索范围。请逐项核对，修改后重新预览并确认查询。",
)
_ISSN = re.compile(r"(?:[ep]?ISSN\s*:?\s*)?[0-9]{4}[-‐‑–— ]?[0-9]{3}[0-9x]", re.IGNORECASE)
_HAN = re.compile(r"[\u3400-\u9fff]")
# Keep formula case and charges. Do not use broad NFKC on arbitrary input:
# e.g., an exponent is not necessarily the subscript of a molecular formula.
_SPELLING = str.maketrans("₀₁₂₃₄₅₆₇₈₉⁺‐‑–", "0123456789+---")


@dataclass(frozen=True, slots=True)
class _Term:
    zh: str
    en: str
    group: str
    aliases: tuple[str, ...]

    @property
    def id(self):
        slug = re.sub("[^a-z0-9]+", "-", self.en.lower()).strip("-")
        return slug if slug[0].isalpha() else "term-" + slug


_TERMS = {
    en: _Term(zh, en, group, tuple(aliases))
    for group, entries in GROUPS.items()
    for zh, en, *aliases in entries
}
_PAIRS = frozenset(PAIRS) | {(b, a) for a, b in PAIRS}


def _index():
    exact, words = {}, {}
    for entry in _TERMS.values():
        for label in (entry.zh, entry.en, *entry.aliases):
            text = label.translate(_SPELLING)
            exact[text] = entry
            # Fold real English words only. Formula aliases like CO2, NaCl, Li+
            # are looked up solely by their exact spelling, never by casefold.
            if text.isascii() and re.search("[a-z]{3}", text):
                words[text.lower()] = entry
    return exact, words


_EXACT, _WORDS = _index()


def term_catalog() -> dict:
    """Return a fresh public list for local browsing, without any submitted text."""
    return {
        "version": _VERSION,
        "entries": [
            {
                "id": term.id,
                "zh": term.zh,
                "en": term.en,
                "group": term.group,
                "aliases": list(term.aliases),
            }
            for term in _TERMS.values()
        ],
        "warnings": list(_WARNINGS),
    }


def _lookup(text, *, words_only=False):
    # A journal retry replaces an existing slot. Do not offer to reinterpret
    # a formula, symbol or short abbreviation there, even inside a word pair.
    if words_only and not _HAN.search(text):
        return _WORDS.get(text.lower()) if text.isascii() else None
    return _EXACT.get(text) or (_WORDS.get(text.lower()) if text.isascii() else None)


def _match(text, words_only):
    """Prefer a full entry, otherwise require a unique, approved two-term split."""
    if entry := _lookup(text, words_only=words_only):
        return (entry,)
    matches = []
    for boundary in re.finditer(" ", text):
        left, right = text[: boundary.start()], text[boundary.end() :]
        first = _lookup(left, words_only=words_only)
        second = _lookup(right, words_only=words_only)
        if (
            first
            and second
            and (first.en, second.en) in _PAIRS
            and bool(_HAN.search(left)) == bool(_HAN.search(right))
        ):
            matches.append((first, second))
    return matches[0] if len(matches) == 1 else ()


def _option(entries, language, kind):
    return {
        "text": " ".join(getattr(entry, language) for entry in entries),
        "kind": kind,
        "ids": [entry.id for entry in entries],
    }


def _row(index, term, words_only):
    text = " ".join(term.split()).translate(_SPELLING)
    row = {"index": index, "reason": "", "suggestions": []}
    if match_journal(text) or _ISSN.fullmatch(text) or text.startswith("《"):
        row["reason"] = "期刊名或刊号条件，请保留原词。"
    elif entries := _match(text, words_only):
        target = "en" if _HAN.search(text) else "zh"
        row["suggestions"].append(_option(entries, target, "equivalent"))
        if len(entries) == 1:
            for related in RELATED.get(entries[0].en, ()):
                row["suggestions"].append(_option((_TERMS[related],), target, "related"))
    elif re.fullmatch(r"[A-Za-z][A-Za-z0-9()+./_-]{0,9}", text):
        row["reason"] = "短词、缩写或化学式未能准确匹配，请核对大小写或改用全称。"
    else:
        row["reason"] = "未匹配完整词条或已收录的词对。保留原词，可分行核对。"
    return row


def suggest_terms(terms: list[str], *, words_only=False) -> dict:
    """Return only catalog-backed options, in positions of the original public lines."""
    # Validate the entire batch first. Deliberately discard query normalization:
    # duplicate lines and case-sensitive symbols must keep their original indices.
    _validate_terms(terms, {}, ["cn_crossref"])
    return {
        "version": _VERSION,
        "rows": [_row(index, term, words_only) for index, term in enumerate(terms)],
        "warnings": list(_WARNINGS),
    }
