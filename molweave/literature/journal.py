"""Exact single-journal searches. Conditions and returned identifiers stay separate."""

from .rankings import _issn


def journal_code(value):
    """Accept one ASCII ISSN, optionally compact, with a real check digit."""
    if not isinstance(value, str) or not value:
        raise ValueError("请填写单个 ISSN，例如 2041-1723。")
    code = _issn(value)
    if code == "0000-0000":
        raise ValueError("ISSN 不能为全零。")
    return code


def journal_filter(value, sources):
    if value is None:
        return {}
    code = journal_code(value)
    if not sources or any(source not in ("crossref", "doaj") for source in sources):
        raise ValueError("指定 ISSN 仅支持通用 Crossref 和 DOAJ。请重选来源后重新预览，或清除 ISSN。")
    return {"journal_issn": code}


def article_issns(source, raw):
    """Read article-level metadata only. Never substitute the query or a directory alias."""
    try:
        if source == "crossref":
            listed = raw.get("ISSN")
            if not isinstance(listed, list):
                return []
            return list(dict.fromkeys(journal_code(code) for code in listed))
        if source != "doaj":
            return []
        bib = raw["bibjson"]
        journal = bib["journal"].get("issns", [])
        if isinstance(journal, str):
            journal = [journal]
        identifiers = bib.get("identifier", [])
        if not isinstance(journal, list) or not isinstance(identifiers, list):
            return []
        listed = [journal_code(code) for code in journal]
        typed = [
            journal_code(item["id"])
            for item in identifiers
            if item.get("type", "").casefold() in {"issn", "pissn", "eissn"}
        ]
        # The by-format identifiers may be a subset of the journal's print and
        # electronic numbers. Conflicting lists are unsafe for an exact search.
        if listed and not set(typed).issubset(listed):
            return []
        return list(dict.fromkeys([*typed, *listed]))
    except (AttributeError, KeyError, TypeError, ValueError):
        return []
