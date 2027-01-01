"""Normalize citations independently of strict scientific and ranking evidence."""

from __future__ import annotations

import json
import re
import unicodedata
from copy import deepcopy
from datetime import date
from hashlib import sha256
from urllib.parse import unquote, urlsplit

from .. import reference_day
from . import updates
from .byline import SOURCES as BYLINE_SOURCES
from .byline import valid_review
from .online import UPSTREAMS, doi_key

LABELS = {
    "builtin": "内置文献",
    "crossref": "Crossref",
    "europe_pmc": "Europe PMC",
    "openalex": "OpenAlex",
    "cnjournals": "国内期刊（OpenAlex）",
    "cn_crossref": "国内期刊（Crossref）",
    "doaj": "DOAJ",
    "cn_doaj": "国内期刊（DOAJ）",
    "cnki": "知网",
    "wanfang": "万方",
    "vip": "维普",
    "import": "本地导入",
}
TYPES = {"journal-article", "review", "thesis", "conference", "book", "other"}
IMPORT_SOURCES = {"cnki", "wanfang", "vip", "import"}
_FIELDS = (
    "plan_id",
    "doi",
    "title",
    "journal",
    "authors",
    "date",
    "volume",
    "issue",
    "pages",
    "article_number",
    "issns",
    "document_type",
    "metadata_incomplete",
)
_DISPLAY_FIELDS = {
    "title": "题名",
    "authors": "作者",
    "journal": "载体",
    "date": "日期",
    "doi": "DOI",
    "volume": "卷",
    "issue": "期",
    "pages": "页码",
    "article_number": "文号",
    "issn": "ISSN",
    "document_type": "类型",
    "language": "语种",
    "keywords": "关键词",
    "classifications": "分类",
}


def ordinary_only(ref):
    """Separate curated general records even if verification flags are stale."""
    return "curation" in ref or str(ref.get("id", "")).startswith("bib-")


def partial_date_note(ref):
    """Describe only the affected source records, never the DOI as a whole."""
    hits = dict.fromkeys(
        f"{LABELS[row['source']]} {row['date']}"
        for row in ref.get("source_records", [])
        if (row.get("date_match") or {}).get("partial") is True
    )
    return "、".join(hits) + " 与检索范围仅部分重叠，发表日期不确定" if hits else ""


def csl_names(names, authors):
    """Keep explicit CSL name parts only if they still describe the entire displayed byline."""
    if not isinstance(names, list) or not isinstance(authors, list) or len(names) != len(authors):
        return []
    result = []
    for name, author in zip(names, authors, strict=True):
        if not isinstance(name, dict) or name.keys() not in (
            {"literal"},
            {"family"},
            {"family", "given"},
        ):
            return []
        if any(not isinstance(v, str) or not v or " ".join(v.split()) != v for v in name.values()):
            return []
        display = name.get("literal") or name["family"] + (
            ", " + name["given"] if "given" in name else ""
        )
        if display != author:
            return []
        result.append(name.copy())
    return result


def source_snapshot(ref):
    """Copy normalized public fields only. Never backfill a prior version's missing fields."""
    snapshot = {
        k: deepcopy(ref.get(k, [] if k in {"authors", "keywords", "classifications"} else ""))
        for k in _DISPLAY_FIELDS
    }
    snapshot.update(
        year=int(ref["date"][:4]),
        issns=ref["issns"][:],
        metadata_incomplete=bool(ref.get("metadata_incomplete") or not ref.get("authors")),
        author_note=ref.get("author_note", ""),
    )
    if (
        ref.get("metadata_incomplete") is True
        and any(ref.get("sources") == [provider] for provider in BYLINE_SOURCES)
        and valid_review(ref.get("byline_review"), ref.get("authors"))
    ):
        snapshot["byline_review"] = deepcopy(ref["byline_review"])
    if "journal_languages" in ref:
        snapshot["journal_languages"] = ref["journal_languages"][:]
    if ref.get("import_format") == "wos":
        for field in ("print_issn", "electronic_issn"):
            snapshot[field] = ref.get(field, "")
    if ref.get("csl_authors"):
        snapshot["csl_authors"] = deepcopy(ref["csl_authors"])
    return snapshot


def source_fingerprint(source):
    """Locate the same DOI-less keyword snapshot, never resolve an identity across searches."""
    fields = (
        "source",
        "source_id",
        "mode",
        "date",
        "title",
        "journal",
        "authors",
        "issns",
        "volume",
        "issue",
        "pages",
        "article_number",
        "document_type",
        "metadata_incomplete",
    )
    values = [source.get(key) for key in fields]
    return sha256(json.dumps(values, ensure_ascii=False).encode()).hexdigest()


def _return_text(text):
    # Do not duplicate addresses, apparent credentials or hidden controls in the replay file.
    if (
        not isinstance(text, str)
        or len(text) > 600
        or re.search(
            r"(?i)(?:https?|file)://|\b(?:authorization|api[_-]?key|access_token)\s*[:=]|\bbearer\s+\S+",
            text,
        )
        or any(unicodedata.category(c) in {"Cc", "Cf", "Cs", "Zl", "Zp"} for c in text)
    ):
        return ""
    return text


def return_snapshot(ref, conflicts, *, abstract_checked=False):
    """Record one retained occurrence before grouping by DOI or joining the local catalog."""
    source = ref["source_records"][0]
    doi = source["doi"]
    title, journal = _return_text(source["title"]), _return_text(source["journal"])
    return {
        "source": source["source"],
        "position": source["position"] or None,
        "doi": doi,
        "title": title,
        "journal": journal,
        "date": source["date"],
        "partial_date": bool(source.get("date_match", {}).get("partial")),
        "metadata_incomplete": bool(source["metadata_incomplete"] or not title or not journal),
        "metadata_conflict": doi in conflicts,
        **({"abstract_hits": source["abstract_hits"]} if abstract_checked else {}),
        **({} if doi else {"source_sha256": source_fingerprint(source)}),
    }


def _differences(records):
    # Explicitly empty arrays/strings differ from populated ones. Unknown legacy
    # fields were never captured and must not look like an empty byline.
    result = []
    for key in _DISPLAY_FIELDS:
        values = [record[key] for record in records if key in record]
        if any(v != values[0] for v in values[1:]):
            result.append(key)
    return result


def difference_note(ref):
    fields = "、".join(_DISPLAY_FIELDS[k] for k in ref["metadata_differences"])
    return f"来源记录的{fields}有差异，请对照原文核实。"


def _text(v, limit=600):
    if not isinstance(v, (str, int)) or isinstance(v, bool):
        return ""
    value = " ".join(str(v).split())
    if any(unicodedata.category(c) in {"Cc", "Cs", "Cf"} for c in value):
        raise ValueError("题录含控制字符")
    if len(value) > limit:
        raise ValueError("题录字段超长")
    return value


def _texts(values, limit=100):
    if not isinstance(values, list) or len(values) > limit:
        raise ValueError("题录列表格式无效或数量超限")
    return [t for value in values if (t := _text(value))]


def _url(value):
    """Preserve only plain public HTTPS citations as inert text. Never request URLs."""
    raw = _text(value, 2048)
    if not raw:
        return ""
    try:
        parsed = urlsplit(raw)
        if (
            parsed.scheme == "https"
            and parsed.username is None
            and parsed.port in (None, 443)
            and re.fullmatch(r"(?:[a-z0-9-]+\.)+[a-z]{2,63}", parsed.hostname or "")
            and not re.search(
                r'(?i)[\x00-\x20<>"\\]|(?:token|api[_-]?key|password|signature|session|auth)=',
                unquote(raw),
            )
        ):
            return raw
    except ValueError:
        pass
    return ""


def _norm(value):
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", str(value)).casefold()).strip(".。")


def _citation_key(ref):
    parts = [
        ref.get("title", ""),
        next(iter(ref.get("authors") or []), ""),
        ref.get("journal", ""),
        ref.get("year") or str(ref.get("date", ""))[:4],
    ]
    if not all(parts):
        parts.extend(
            [ref.get("source_id") or ref.get("id", ""), ref.get("volume", ""), ref.get("pages", "")]
        )
    return "citation:" + sha256("\x1f".join(map(_norm, parts)).encode()).hexdigest()


def reference_key(ref):
    """A DOI or, only when absent, a deterministic bibliographic fingerprint."""
    return doi_key(ref.get("doi")) or _citation_key(ref)


def domestic_directory():
    """Load the locally packaged ISSN directory once per batch. No network I/O."""
    from molweave.cnjournals import catalog

    return {code: entry for entry in catalog() for code in (entry["issn"], *entry.get("issns", []))}


def journal_origin(ref, directory):
    """Never infer the country of a journal from the script, authors or import platform."""
    ref["domestic_evidence"] = ""
    if ref["document_type"] not in {"journal-article", "review"}:
        ref["domestic"] = None
        return
    raw = [ref, *ref.get("source_records", [])]
    codes = {str(code).upper() for row in raw for code in [row.get("issn", ""), *row.get("issns", [])]}
    matches = sorted({directory[code]["issn"] for code in codes.intersection(directory)})
    countries = {
        str(r.get("country", "")).upper()
        for r in raw
        if re.fullmatch("[A-Za-z]{2}", str(r.get("country", "")))
    }
    flags = {row["domestic"] for row in raw if type(row.get("domestic")) is bool}
    flags.update(country == "CN" for country in countries)
    conflict = (
        ref.get("domestic_conflict", False) or len(flags) > 1 or len(countries) > 1 or len(matches) > 1
    )
    if matches:
        from molweave.cnjournals._catalog import edition_matches, title_matches

        entry = directory[matches[0]]
        if (
            any(row.get("journal") and not title_matches(entry, row["journal"]) for row in raw)
            or any(
                row.get("date") and not edition_matches(entry["issn"], int(row["date"][:4]))
                for row in raw
            )
            or False in flags
        ):
            conflict = True
        ref["domestic_evidence"] = (
            f"国内期刊目录 · {entry['name']} · ISSN {entry['issn']} · {entry['evidence_url']}"
        )
        if not conflict:
            ref.update(country="CN", domestic=True)
    elif ref["domestic"] is not None:
        ref["domestic_evidence"] = "国别来自题录明示字段，未在本地国内期刊目录独立核实"
    if conflict:
        ref.update(domestic_conflict=True, domestic=None, country="unknown")
        ref["domestic_evidence"] = (
            "刊名、ISSN、出版年份或国别存在冲突，国内归属待核实。" + ref["domestic_evidence"]
        )


def classify_fields(ref):
    if not ref.get("sources"):
        ref["sources"] = [
            "builtin"
            if ref.get("pmcid") and ref.get("metadata_verified") and not ref.get("user_review")
            else "crossref"
        ]
    ref.setdefault("source_records", [])
    ref["metadata_differences"] = _differences(ref["source_records"])
    ref["upstreams"] = list(dict.fromkeys(UPSTREAMS[s] for s in ref["sources"] if s in UPSTREAMS))
    for row in ref["source_records"]:
        if row.get("source") in UPSTREAMS:
            row["upstream"] = UPSTREAMS[row["source"]]
    ref.setdefault("searched_at", "")
    ref.setdefault("search_terms", [])
    ref.setdefault("matched_terms", [])
    ref.setdefault("keywords", [])
    ref.setdefault("classifications", [])
    ref.setdefault("import_format", "")
    ref.setdefault("missing_fields", [])
    language = str(
        ref.get("language") or ("en" if "builtin" in ref["sources"] else "unknown")
    ).casefold()
    ref["language"] = {
        "zh": "zh",
        "zho": "zh",
        "chi": "zh",
        "chinese": "zh",
        "zh-cn": "zh",
        "zh-tw": "zh",
        "中文": "zh",
        "en": "en",
        "eng": "en",
        "english": "en",
        "英文": "en",
        "unknown": "unknown",
        "und": "unknown",
    }.get(language, "other")
    country = str(ref.get("country", "")).upper()
    ref["country"] = country if re.fullmatch("[A-Z]{2}", country) else "unknown"
    if ref["country"] != "unknown":
        ref["domestic"] = ref["country"] == "CN"
    elif type(ref.get("domestic")) is not bool:
        ref["domestic"] = None
    ref.setdefault("document_type", "journal-article")
    if ref["document_type"] not in TYPES:
        ref["document_type"] = "other"
    ref["doi"] = doi_key(ref.get("doi"))
    ref["url"] = "https://doi.org/" + ref["doi"] if ref["doi"] else ""


def normalize_paper(item, source):
    if not isinstance(item, dict):
        raise TypeError("题录必须为对象")
    title, journal = _text(item.get("title")), _text(item.get("journal"))
    year = _text(item.get("year") or str(item.get("date", ""))[:4])
    if not title or not journal or not re.fullmatch("[12][0-9]{3}", year):
        raise ValueError("题录须有题名、载体名和年份")
    day = _text(item.get("date") or year)
    if not re.fullmatch(r"\d{4}(?:-\d{2}(?:-\d{2})?)?", day) or not day.startswith(year):
        raise ValueError("日期与年份不符")
    date.fromisoformat(day + "-01-01"[max(0, len(day) - 4) :])
    doi = doi_key(item.get("doi"))
    issns = []
    for value in [item.get("issn", ""), *_texts(item.get("issns") or [], 12)]:
        value = _text(value).replace("-", "").upper()
        if re.fullmatch(r"[0-9]{7}[0-9X]", value):
            issns.append(value[:4] + "-" + value[4:])
    csl = source in IMPORT_SOURCES and _text(item.get("import_format")) == "csl-json"
    if csl:
        source = "import"
    elif source in IMPORT_SOURCES and item.get("source") in IMPORT_SOURCES:
        source = item["source"]
    url = "" if csl else _url(item.get("source_url") or item.get("metadata_url"))
    record = {
        "source": source,
        "issns": list(dict.fromkeys(issns)),
        "doi": doi,
        "date": day,
        "year": int(year),
        "title": title,
        "journal": journal,
        "authors": _texts(item.get("authors") or [], 500),
        "language": _text(item.get("language", "unknown")),
        "country": _text(item.get("country", "unknown")),
        "domestic": item.get("domestic") if type(item.get("domestic")) is bool else None,
        "document_type": _text(item.get("document_type") or "journal-article"),
        "metadata_url": (_url(item.get("metadata_url")) if source in UPSTREAMS else "")
        or url
        or ("https://doi.org/" + doi if doi else ""),
        "source_url": url,
        "metadata_incomplete": bool(item.get("metadata_incomplete")),
    }
    if source in {"doaj", "cn_doaj"}:
        codes = item.get("journal_languages")
        if isinstance(codes, str):
            codes = [codes]
        record["journal_languages"] = list(
            dict.fromkeys(
                code.lower()
                for code in (codes if isinstance(codes, list) else [])[:32]
                if isinstance(code, str) and re.fullmatch("[a-zA-Z]{2,3}", code)
            )
        )
    for key in ("volume", "issue", "article_number", "pages", "import_format"):
        record[key] = _text(item.get(key))
    if source == "import" and record["import_format"] == "wos":
        for field in ("print_issn", "electronic_issn"):
            code = item.get(field)
            record[field] = code if code in record["issns"] else ""
    record["source_id"] = "" if csl else _text(item.get("source_id"))
    if csl:
        record.update(country="unknown", domestic=None)
        if names := csl_names(item.get("csl_authors"), record["authors"]):
            record["csl_authors"] = names
    # Incoming metadata cannot assert that the user's query matched.
    for key in ("keywords", "classifications", "missing_fields"):
        record[key] = _texts(item.get(key) or [])
    return record


def _quality(ref):
    return (
        not ref.get("metadata_incomplete"),
        len(ref.get("date", "")) == 10,
        bool(ref.get("authors") and ref.get("journal")),
        bool(ref.get("volume")),
        bool(ref.get("pages") or ref.get("article_number")),
        "crossref" in ref.get("sources", []),
    )


def _issn_conflict(old, new):
    left, right = set(old.get("issns", [])), set(new.get("issns", []))
    if not left or not right or left & right:
        return False
    # Two providers may supply only the print and electronic ISSN respectively.
    # Accept this only when the directory confirms the same journal and edition.
    from molweave.cnjournals._catalog import edition_matches, title_matches

    directory = domestic_directory()
    codes = left | right
    if not codes.issubset(directory) or len({directory[c]["issn"] for c in codes}) != 1:
        return True
    entry = directory[next(iter(codes))]
    return any(
        not title_matches(entry, r["journal"]) or not edition_matches(entry["issn"], int(r["date"][:4]))
        for r in (old, new)
    )


def _merge_pair(old, new):
    def builtin(r):
        # v0.1 stored the PMC ID and verification flags before source arrays existed.
        return (
            "builtin" in r.get("sources", [])
            or (not r.get("sources") and r.get("pmcid") and r.get("metadata_verified"))
        ) and not r.get("user_review")

    if builtin(old) and old.get("method_verified"):
        winner = old
    elif builtin(new) and new.get("method_verified"):
        winner = new
    elif old.get("user_review") or old.get("doi") and not new.get("doi"):
        winner = old
    elif new.get("user_review") or new.get("doi") and not old.get("doi"):
        winner = new
    elif builtin(old) or builtin(new):
        winner = old if builtin(old) else new
    elif old.get("doi") and new.get("doi"):
        # A more complete hit is an alternative for human comparison only.
        winner = old
    else:
        winner = max([new, old], key=_quality)
    result = deepcopy(winner)
    if (
        old.get("doi")
        and old.get("doi") == new.get("doi")
        and updates.NOTE in (old.get("update_note"), new.get("update_note"))
    ):
        result["update_note"] = updates.NOTE
    if (
        winner is old
        and old.get("user_review")
        and new.get("doi")
        and any(old.get(k) != new.get(k) for k in _FIELDS)
    ):
        # The prior attestation cannot apply to a changed record. Restore the
        # original, unchecked candidate instead of adopting incoming metadata.
        result.pop("user_review")
        result.pop("full_text_url", None)
        original_match = result.pop("original_match", None)
        if original_match:
            result.update(original_match)
        else:
            result.update(
                coverage="candidate",
                cited_method="",
                cited_basis="",
                article_evidence="仅题录，来源记录有变动。",
                relevance="请重新核对题录和原文。",
            )
        result.update(
            method_verified=False,
            metadata_verified=False,
            verified=False,
            eligible={"jcr": False, "cas": False},
            evidence=result["article_evidence"],
            candidate_exportable=False,
        )
    result["sources"] = list(
        dict.fromkeys(
            [*old.get("sources", ["builtin"] if builtin(old) else []), *new.get("sources", [])]
        )
    )
    result["upstreams"] = list(dict.fromkeys(UPSTREAMS[s] for s in result["sources"] if s in UPSTREAMS))
    if (
        not result.get("method_verified")
        and "builtin" not in result["sources"]
        and (
            old.get("metadata_conflict")
            or new.get("metadata_conflict")
            or _issn_conflict(old, new)
            or str(old.get("date", ""))[:4] != str(new.get("date", ""))[:4]
        )
    ):
        result.update(
            metadata_conflict=True,
            metadata_incomplete=True,
            candidate_exportable=False,
            bibliography_exportable=False,
        )
    # A repeated search keeps the original bibliography. Do not attach a new
    # query to stale scores, or transfer a hit across conflicting titles.
    if (
        new.get("search_terms")
        and "partial_title_hits" in new
        and not (builtin(result) or result.get("user_review"))
    ):
        if result["title"] == new["title"]:
            for field in (
                "matched_terms",
                "partial_title_hits",
                "match_score",
                "relevance",
                "provider_position",
            ):
                if field in new:
                    result[field] = deepcopy(new[field])
                else:
                    result.pop(field, None)
        else:
            result.update(
                matched_terms=[],
                partial_title_hits=[],
                match_score=0,
                relevance="保留的题名与新检索题名不同，未转用新命中。请在本次返回按来源和位置核对。",
            )
            result.pop("provider_position", None)
    for key in ("searched_at", "search_terms", "search_systems", "search_mechanisms"):
        if new.get(key):
            result[key] = deepcopy(new[key])
    if old.get("doi") and new.get("doi"):
        return result
    for key in ("country", "language", "domestic"):
        if result.get(key) in (None, "", "unknown"):
            result[key] = next(
                (r[key] for r in (new, old) if r.get(key) not in (None, "", "unknown")), result.get(key)
            )
    for key in ("keywords", "classifications"):
        result[key] = list(dict.fromkeys(old.get(key, []) + new.get(key, [])))
    return result


def _merge_group(group):
    """Accumulate snapshots once. Winner selection depends on fields, never the growing trail."""
    result = deepcopy(group[0])
    if len(group) == 1:
        return result
    records = result.pop("source_records", [])

    def record_id(row):
        match = row.get("date_match") or {}
        return (
            row["source"],
            row.get("mode", "keyword"),
            row.get("page"),
            row.get("limit"),
            row.get("journal_issn"),
            row.get("openalex_journals_only"),
            match.get("date_from"),
            match.get("date_to"),
            row.get("metadata_url"),
            row.get("source_id"),
            row.get("import_format"),
            row.get("print_issn"),
            row.get("electronic_issn"),
            row.get("country"),
            row.get("domestic"),
            row.get("metadata_incomplete"),
            # Distinct omission positions describe distinct source snapshots,
            # not a change to the DOI, search-return digest or citation fields.
            json.dumps(row["byline_review"], sort_keys=True) if "byline_review" in row else "",
            # Already grouped by DOI. An otherwise identical copy from the
            # same upstream work ID can also arrive without a DOI.
            *(
                tuple(row[k]) if isinstance(row.get(k), list) else row.get(k)
                for k in _DISPLAY_FIELDS
                if k != "doi"
            ),
            tuple(row.get("issns", [])),
            tuple(row.get("journal_languages", [])),
            tuple(
                tuple(sorted(name.items()))
                for name in csl_names(row.get("csl_authors"), row.get("authors"))
            ),
        )

    known = {record_id(row) for row in records}
    for ref in group[1:]:
        result = _merge_pair(result, ref)
        result.pop("source_records", None)
        for row in ref.get("source_records", []):
            key = record_id(row)
            if key not in known:
                records.append(deepcopy(row))
                known.add(key)
    result["source_records"] = records
    result["metadata_differences"] = _differences(records)
    return result


def merge_keys(refs):
    """Resolve DOI-less aliases in this exact group, shared by preview and merge."""
    aliases = {}
    for ref in refs:
        if ordinary_only(ref):
            raise ValueError("普通书目副本须单独保存，不能合并到待核题录或严格引用。")
        if ref.get("doi") and ref.get("authors"):
            aliases.setdefault((_citation_key(ref), ref.get("plan_id")), set()).add(reference_key(ref))
    for ref in refs:
        key = reference_key(ref)
        if not ref.get("doi") and ref.get("authors"):
            matches = aliases.get((key, ref.get("plan_id")), set())
            if len(matches) == 1:
                key = next(iter(matches))
        yield ref.get("plan_id"), key


def merge_references(refs):
    """Deduplicate a batch without coalescing distinct DOIs that share a title."""
    refs = list(refs)
    groups = {}
    for key, ref in zip(merge_keys(refs), refs, strict=True):
        groups.setdefault(key, []).append(ref)
    return [_merge_group(group) for group in groups.values()]


def filter_references(
    references,
    *,
    date_from=None,
    date_to=None,
    scheme=None,
    ranks=None,
    language=None,
    domestic=None,
    document_type=None,
    sources=None,
    journal=None,
    strict=False,
    as_of=None,
):
    """Local flexible view. It does not modify any item's scientific approval."""
    if scheme == "all":
        scheme = None
    if scheme not in (None, "jcr", "cas") or (ranks and not scheme):
        raise ValueError("分区请指定 jcr 或 cas")
    first = str(date_from or date.min)
    last = str(date_to or date.max)
    if date.fromisoformat(first) > date.fromisoformat(last):
        raise ValueError("日期范围无效")
    if strict:
        now = as_of or reference_day.current()
        start = reference_day.window_start(now)
    selected = []
    for r in references:
        day = r.get("date") or ""
        if not day and (date_from or date_to):
            continue
        if not first[: len(day)] <= day <= last[: len(day)]:
            continue
        if strict and (
            ordinary_only(r)
            or not r.get("verified")
            or (scheme and not r["eligible"][scheme])
            or len(day) != 10
            or not start <= date.fromisoformat(day) <= now
        ):
            continue
        if ranks:
            values = {v["rank"] for v in r["rankings"][scheme]} or {"unknown"}
            if strict:
                values &= {"Q1", "Q2"} if scheme == "jcr" else {"1", "2"}
            if values.isdisjoint(ranks):
                continue
        if sources and set(sources).isdisjoint(r.get("sources", [])):
            continue
        if journal and _norm(journal) not in _norm(r["journal"]):
            continue
        if language and language != "all" and language != r.get("language"):
            continue
        if domestic not in (None, "all") and (None if domestic == "unknown" else domestic) is not r.get(
            "domestic"
        ):
            continue
        if document_type and document_type != "all" and document_type != r.get("document_type"):
            continue
        selected.append(deepcopy(r))
    return selected
