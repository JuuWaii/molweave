"""One literal matcher for local reading, per-provider ranking and return receipts.

Keep these operations separate from the actual request and the identity of a
paper. Only the shadow comparison string is changed; no translation or aliases.
"""

from __future__ import annotations

import re
import unicodedata

from . import online
from .query import _formula
from .terms import _TERMS

METHOD_LABELS = {m.casefold(): m for m in (*online.METHODS, "DFT", "CP2K", "QM/MM", "MMFF94s")}
_FORMULA_SPELLINGS = frozenset(
    word.casefold() for entry in _TERMS.values() for word in entry.aliases if _formula(word)
)
# Never fold a superscript number into a stoichiometric subscript.
_SPELLING = {
    **{value: value - 0xFEE0 for value in range(0xFF01, 0xFF5F)},
    **str.maketrans("₀₁₂₃₄₅₆₇₈₉⁺‐‑‒–—", "0123456789+-----"),
}
_HAN = re.compile(r"[\u3400-\u9fff\uf900-\ufaff\U00020000-\U000323af]")
_HYPHEN = re.compile(r"(?<=[a-zA-Z]{2})-(?=[a-zA-Z]{2})")
_FACE = re.compile(r"(?<=[a-zA-Z0-9\u3400-\u9fff]) ?\( ?([0-9]) ?([0-9]) ?([0-9]) ?\)")
_WORD = re.compile("[a-zA-Z][a-zA-Z0-9]*")
_CO = re.compile(r"(?<![a-zA-Z0-9_])(?:CO|Co|co)(?![a-zA-Z0-9_])")
_CONNECTORS = {"a", "an", "as", "at", "by", "in", "of", "on", "or", "to", "vs", "is", "for", "the"}
_STOP = _CONNECTORS | {"with", "from", "into", "over", "using", "under", "between", "and", "through"}
CO_NOTE = (
    "CO 与 Co 区分大小写。短记号可能有歧义，Co-adsorption 中的前缀不能据此认作钴。"
    "可手动改用 carbon monoxide（一氧化碳）或 cobalt（钴），重新预览后再查。"
)


_SUPERSCRIPT = re.compile(r"<(?:jats:)?sup>([0-9+−-]{1,8})</(?:jats:)?sup>", re.IGNORECASE)
_RAISE = str.maketrans("0123456789+-−", "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁻")


def preserve_exponents(text):
    """Preserve simple numeric superscripts before the metadata reader strips markup."""
    return _SUPERSCRIPT.sub(lambda m: m[1].translate(_RAISE), text)


def mentions_co(terms):
    return any(_CO.search(term.translate(_SPELLING)) for term in terms)


def _spelling(text):
    literal = unicodedata.normalize("NFC", text).translate(_SPELLING)
    text = _FACE.sub(r"(\1\2\3)", " ".join(literal.split()))
    # Keep co- visibly joined. In particular it must not become a free 'Co'.
    text = _HYPHEN.sub(lambda m: "-" if text[m.start() - 2 : m.start()].lower() == "co" else " ", text)
    # A charge sign next to an English label is never a word separator.
    return text.replace("⁻", "-").replace("−", "-")


def _inside(c):
    return (
        c == "_" or (c.isalnum() or unicodedata.category(c).startswith("M")) and not _HAN.fullmatch(c)
    )


def _ambiguous(text):
    return len(text) == 1 or text.isnumeric() or bool(re.fullmatch(r"[A-Za-z]{2}", text))


def _chemical(word):
    # CP2K also parses as C + P2 + K. Preserve historical method spellings.
    if word.casefold() in METHOD_LABELS and not _ambiguous(word):
        return False
    return bool(
        _formula(word)
        or word.casefold() in _FORMULA_SPELLINGS
        or (any(c.isdigit() for c in word) and _formula(word.upper()))
    )


def _fold(text):
    # Preserve offsets when a Unicode case mapping expands into two code points.
    return text.replace("İ", "i").lower()


def _sensitive(word):
    if word.casefold() in _CONNECTORS and not _formula(word):
        return False
    if len(word) <= 2 or _chemical(word):
        return True
    return (word.isupper() and len(word) == 3 and word.casefold() not in METHOD_LABELS) or word in {
        "BSSE",
        "ALPB",
        "SCIE",
    }


def key(term):
    """Keep formula spelling even inside an English sentence or before a facet."""
    word = _spelling(term)
    if _chemical(word) or _ambiguous(word):
        return word
    return _WORD.sub(lambda m: m[0] if _sensitive(m[0]) else _fold(m[0]), word)


def _bounded(text, start, end, chemical):
    if start and _inside(text[start]) and _inside(text[start - 1]):
        return False
    if end == len(text):
        return True
    last, following = text[end - 1], text[end]
    if (_inside(last) or last in "+-)") and _inside(following):
        return False
    if last in "+-" and following in "+-":
        return False
    if not chemical:
        return True
    if following in "+-^" or (following in ".)" and text[end + 1 : end + 2].isdigit()):
        return False
    return not (
        following == "("
        and re.match(r"\((?:[A-Z][A-Za-z0-9]*\)\d|[IVX]+\)|\d*[+-]\))", text[end : end + 32])
    )


def _has(text, folded, needle):
    """Return literal, wrong-case, or absent. Search all occurrences, including overlaps."""
    loose = _fold(needle)
    sensitive = [(m.start(), m.end()) for m in _WORD.finditer(needle) if _sensitive(m[0])]
    chemical = _chemical(needle) or (bool(sensitive) and sensitive[-1][1] == len(needle))
    pos = 0
    doubtful = False
    while (start := folded.find(loose, pos)) != -1:
        pos = start + 1
        if not _bounded(text, start, start + len(needle), chemical):
            continue
        if any(text[start + a : start + b] != needle[a:b] for a, b in sensitive):
            doubtful = True
            continue
        return True, False
    return False, doubtful


def compare(text, terms, *, manual=False):
    """Manual screening flags two-letter cues. Replay can name the literal mark."""
    text = _spelling(text)
    folded = _fold(text)
    hits, doubtful = [], []
    for term in terms:
        needle = _spelling(term)
        if not needle:
            continue
        direct, wrong_case = _has(text, folded, needle)
        short = _ambiguous(needle)
        if direct and not (
            short and (manual or needle.isnumeric() or len(needle) == 1 and not _HAN.fullmatch(needle))
        ):
            hits.append(term)
        elif direct or (wrong_case and not short):
            doubtful.append(term)
    return hits, doubtful


def direct_hits(text, terms):
    return compare(text, terms)[0] if text else []


def title_text(record):
    """A clipped label ending at the field limit might be a prefix of another species."""
    title = record.get("title", "")
    if not isinstance(title, str) or (len(title) == 600 and record.get("metadata_incomplete")):
        return ""
    return title


def partial_hits(title, terms, hits):
    """A partial phrase is a distinct, whole English word, never a formula fragment."""
    fragments = {
        w.lower()
        for t in terms
        if t not in hits and " " in t
        for w in t.split()
        if len(w) >= 4 and w.isascii() and w.isalpha() and w.lower() not in _STOP and not _sensitive(w)
    }
    fragments.difference_update(t.lower() for t in hits)
    return direct_hits(title, sorted(fragments)) if fragments else []
