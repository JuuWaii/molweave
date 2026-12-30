"""Project a Crossref byline into ordered names and bounded, text-free omissions."""

from __future__ import annotations

import re
import unicodedata
from html import unescape

LIMIT = 100
MAX_TOTAL = 10_000
SOURCES = ("crossref", "cn_crossref")
_REASONS = ("name_only", "missing_family", "empty", "invalid", "too_long", "unsafe")
_CJK = re.compile(r"[\u3400-\u9fff]")
_UNSAFE = re.compile(
    r"[<>@\\]|(?:https?|file|ftp|mailto|javascript):|www\.|\bORCID\b|"
    r"\b\d{4}-\d{4}-\d{4}-\d{3}[\dx]\b|\b\d{5,}\b|"
    r"(?:^|\s)(?:%[0-9a-z@]|[a-z0-9]{2}\s+-)\s|"
    r"(?:api[-_ ]?key|access[-_ ]?token|password|authorization|bearer\s|sk-[a-z0-9_-]{12,}|gh[pousr]_[a-z0-9]{10,})|"
    r"(?:^|[\s(:])(?:/|[a-z]:/|~/|\.\.?/)|\.\./|%0[ad]|data:(?:text|image|application)/",
    re.IGNORECASE,
)


def _person(row):
    # A free-form 'name' may contain an entire mailing address. Its only
    # relevant property is presence. Do not keep it even in diagnostics.
    if row is None or row == {} or row == "":
        return "", "empty"
    if not isinstance(row, dict):
        return "", "invalid"
    parts = []
    for field in ("family", "given"):
        value = row.get(field)
        if value is None:
            value = ""
        if not isinstance(value, str):
            return "", "invalid"
        if len(value) > 4096:
            return "", "too_long"
        value = unescape(value)
        if any(unicodedata.category(c) in {"Cc", "Cf", "Cs", "Zl", "Zp"} for c in value):
            return "", "unsafe"
        parts.append(" ".join(value.split()))
    family, given = parts
    if not family:
        if given:
            return "", "missing_family"
        name = row.get("name")
        if name is not None and not isinstance(name, str):
            return "", "invalid"
        return "", "name_only" if name and name.strip() else "empty"
    if len(family) + len(given) > 200:
        return "", "too_long"
    if _UNSAFE.search(unicodedata.normalize("NFKC", family + " " + given)):
        return "", "unsafe"
    if not any(c.isalpha() for c in family):
        return "", "invalid"
    if not given or (_CJK.search(family) and _CJK.search(given)):
        return family + given, ""
    return family + ", " + given, ""


def crossref_byline(rows):
    """Preserve indexes in the deposit. The 100-entry cap is on input, not accepted names."""
    authors, issues = [], []
    if rows is None or rows == []:
        status, total = "missing", 0
    elif not isinstance(rows, list):
        status, total = "invalid", 0
    else:
        total = len(rows)
        if total > MAX_TOTAL:
            raise ValueError("Crossref 署名列表超过核对上限。")
        for position, item in enumerate(rows[:LIMIT], 1):
            name, reason = _person(item)
            if reason:
                issues.append({"position": position, "reason": reason})
            else:
                authors.append(name)
        if len(authors) == total:
            return {"authors": authors}
        status = "partial"
    return {
        "authors": authors,
        "byline_review": {"status": status, "total": total, "kept": len(authors), "issues": issues},
    }


def valid_review(value, authors):
    """Numbers count source positions, never asserted contributors or author identities."""
    if not isinstance(value, dict) or value.keys() != {"status", "total", "kept", "issues"}:
        return False
    total, kept, issues = value["total"], value["kept"], value["issues"]
    if (
        type(total) is not int
        or not 0 <= total <= MAX_TOTAL
        or type(kept) is not int
        or not 0 <= kept <= min(total, LIMIT)
        or not isinstance(authors, list)
        or len(authors) != kept
        or not isinstance(issues, list)
        or kept + len(issues) != min(total, LIMIT)
    ):
        return False
    if not total:
        return value["status"] in ("missing", "invalid")
    if value["status"] != "partial" or kept >= total:
        return False
    previous = 0
    for issue in issues:
        if (
            not isinstance(issue, dict)
            or issue.keys() != {"position", "reason"}
            or issue["reason"] not in _REASONS
            or type(issue["position"]) is not int
            or not previous < issue["position"] <= min(total, LIMIT)
        ):
            return False
        previous = issue["position"]
    return True


def check_reference(ref):
    """Discard damaged optional hints only. No reconstruction or change to export eligibility."""
    if not isinstance(ref, dict):
        return
    hint = ref.get("byline_review")
    matched = False
    rows, sources = ref.get("source_records"), ref.get("sources")
    for row in rows if isinstance(rows, list) else []:
        if not isinstance(row, dict) or "byline_review" not in row:
            continue
        if (
            row.get("source") not in SOURCES
            or not isinstance(sources, list)
            or row["source"] not in sources
            or row.get("mode") not in ("keyword", "doi")
            or row.get("metadata_incomplete") is not True
            or not valid_review(row["byline_review"], row.get("authors"))
        ):
            row.pop("byline_review")
        elif row["byline_review"] == hint and row.get("authors") == ref.get("authors"):
            matched = True
    if "byline_review" in ref and (
        not matched
        or ref.get("metadata_incomplete") is not True
        or not valid_review(hint, ref.get("authors"))
    ):
        ref.pop("byline_review")
