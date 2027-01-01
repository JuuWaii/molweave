"""Compare same-DOI snapshots already on disk. No lookup, merging or verification."""

from __future__ import annotations

import re
import unicodedata
from datetime import datetime
from urllib.parse import quote, urlencode

from molweave.cnjournals._dates import date_bounds

from . import doi as identifiers
from . import online
from .journal import journal_code
from .records import IMPORT_SOURCES, TYPES, _issn_conflict, ordinary_only
from .trace import _UNSAFE_HINT

_FIELDS = (
    "title",
    "authors",
    "journal",
    "date",
    "doi",
    "volume",
    "issue",
    "pages",
    "article_number",
    "issn",
    "document_type",
    "language",
    "keywords",
    "classifications",
)
_LIMITS = {
    "title": 2000,
    "journal": 600,
    "volume": 96,
    "issue": 96,
    "pages": 128,
    "article_number": 128,
}
_LISTS = {"authors": (200, 260), "keywords": (100, 240), "classifications": (100, 240)}
_MAX = 32
_PRECISION = {4: "year", 7: "month", 10: "day"}
_TAG = re.compile(
    r"(?:^|\s)(?:TY|ER|TI|T[12]|AU|A[12]|PY|JF|JO|VL|IS|SN|SP|EP|N[12]|KW|DO|UR)\s+-(?:\s|$)"
    r"|(?:^|\s)%[0-9a-z@\]](?:\s|$)|\.\./|(?:api[-_ ]?key|access[-_ ]?token|password|authorization)"
    r"|(?:^|[\s(:])(?:/\w|[a-z]:/|\.\.?/|~/)|/(?:appdata|desktop|documents|downloads)/",
    re.IGNORECASE,
)
_TRUNCATED = re.compile(
    r"等(?:人)?$|(?:^|[\s,，、])(?:et\s*al\.?|其余略|unknown|未知|佚名待核|未提供|不详)$|…|\.{3}",
    re.IGNORECASE,
)
_PLACEHOLDER = re.compile(r"unknown|n/a|none|null|未知|未提供|不详|待补|缺失", re.IGNORECASE)
_UNSAFE = "部分字段含不安全文本、格式异常或超限，已整项隐藏，请手动核对。"


def _text(value, limit, *, locator=False):
    if locator and type(value) is int and 0 <= value < 2**53:
        value = str(value)
    if (
        not isinstance(value, str)
        or len(value) > limit
        or any(unicodedata.category(c) in {"Cc", "Cf", "Cs", "Zp", "Zl"} for c in value)
    ):
        raise ValueError
    text = " ".join(value.split())
    check = unicodedata.normalize("NFKC", text)
    # A long numeric article ID or a page range can look like a phone number.
    # Only plain bibliographic locators are exempt from the contact check.
    numeric = locator and re.fullmatch(r"[a-zA-Z]{0,5}\d{1,18}(?:[-–—][a-zA-Z]{0,5}\d{1,18})?", check)
    if _TAG.search(check) or (not numeric and _UNSAFE_HINT.search(check)):
        raise ValueError
    return text


def _list(values, count, length):
    if not isinstance(values, list) or len(values) > count:
        raise ValueError
    texts = [_text(v, length) for v in values]
    if any(not any(c.isalnum() for c in s) for s in texts):
        raise ValueError
    return texts


def _codes(row):
    supplied = row.get("issns", [])
    if not isinstance(supplied, list) or len(supplied) > 12:
        raise ValueError
    codes = [journal_code(x) for x in supplied]
    code = row.get("issn", "")
    if code == "":
        return codes
    code = journal_code(code)
    if codes and code not in codes:
        raise ValueError
    return [code, *(c for c in codes if c != code)]


def _publication(row, problems):
    raw, year = row.get("date"), row.get("year")
    if type(year) is int and 1000 <= year <= 2999:
        year = str(year)
    if raw in ("", None):
        raw = year
    try:
        date_bounds(raw)
    except ValueError:
        problems.append("未提供有效的发表年份或日期。")
        return ""
    if year not in (None, "", raw[:4]):
        problems.append("来源内部的年份与发表日期不一致。")
    return raw


def _project(row, doi):
    """Project each snapshot independently. A failed list check hides the entire list."""
    fields, problems = {}, []
    # Snapshot "page" is the search results page, never the article's pagination.
    for key, limit in _LIMITS.items():
        raw = row.get(key, "")
        try:
            fields[key] = _text(raw, limit, locator=key not in ("title", "journal"))
        except ValueError:
            fields[key] = ""
            problems.append(_UNSAFE)
    for key, (count, length) in _LISTS.items():
        try:
            fields[key] = _list(row.get(key, []), count, length)
        except ValueError:
            fields[key] = []
            problems.append(_UNSAFE)
    try:
        fields["issn"] = next(iter(_codes(row)), "")
    except ValueError:
        fields["issn"] = ""
        problems.append("ISSN 格式、校验位或同一版本的刊号列表有冲突，未采用。")
    kind = row.get("document_type", "")
    fields["document_type"] = kind if type(kind) is str and kind in TYPES else ""
    if not fields["document_type"]:
        problems.append("缺少可识别的文献类型。")
    lang = row.get("language", "unknown")
    if lang not in ("zh", "en", "other", "unknown", ""):
        lang = "unknown"
        problems.append("语种标记不符合已保存的题录格式。")
    fields.update(doi=doi, date=_publication(row, problems), language=lang or "unknown")
    for key, label in (("title", "题名"), ("journal", "刊名或载体")):
        if not any(c.isalnum() for c in fields[key]) or _PLACEHOLDER.fullmatch(fields[key]):
            problems.append(f"缺少有效{label}。")
        elif fields[key].endswith(("…", "...")):
            problems.append(f"{label}可能被截断。")
    if not fields["authors"]:
        problems.append("未提供可用的完整署名。")
    elif any(
        _TRUNCATED.search(name) or _PLACEHOLDER.fullmatch(name)
        for name in (unicodedata.normalize("NFKC", s) for s in fields["authors"])
    ):
        problems.append("署名含省略标记或占位文字，须核对完整名单。")
    return {key: fields[key] for key in _FIELDS}, problems


def _searched(value):
    if type(value) is not str or not re.fullmatch(
        r"[12][0-9]{3}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?(?:Z|\+00:00)",
        value,
    ):
        return ""
    try:
        datetime.fromisoformat(value)
    except ValueError:
        return ""
    return value


def matches_location(row, source, mode, doi):
    """Reconstruct the expected public identifier locally. Never return or open the stored URL."""
    source_id, url = row.get("source_id", ""), row.get("metadata_url")
    max_url = 1024 if source == "europe_pmc" and mode == "doi" else 512
    if type(source_id) is not str or type(url) is not str or len(url) > max_url:
        return False
    if mode == "doi":
        if source == "europe_pmc":
            from ._europe_doi import IDENTITY

            return (
                bool(IDENTITY.fullmatch(source_id))
                and url == identifiers.preview_dois([doi], source=source)["queries"][0]["endpoint"]
            )
        if source not in ("crossref", "openalex"):
            return False
        if url != online.endpoint(source) + ("/doi:" if source == "openalex" else "/") + quote(
            doi, safe="/"
        ):
            return False
    elif mode != "keyword":
        return False
    if source in ("crossref", "cn_crossref"):
        if source_id != (doi if source == "cn_crossref" else ""):
            return False
        return url in {online.endpoint("crossref") + "/" + s for s in (doi, quote(doi, safe="/"))}
    if source in ("openalex", "cnjournals"):
        return bool(
            re.fullmatch(r"W[1-9][0-9]{0,19}", source_id)
            and (mode == "doi" or url == "https://openalex.org/" + source_id)
        )
    if source in ("doaj", "cn_doaj"):
        return bool(
            re.fullmatch(r"[a-fA-F0-9]{32}", source_id)
            and url == "https://doaj.org/article/" + source_id
        )
    if source == "europe_pmc":
        return not source_id and bool(
            re.fullmatch(r"https://europepmc\.org/article/(?:MED|PMC)/(?:PMC)?[0-9]{1,12}", url)
            or url == "https://europepmc.org/search?" + urlencode({"query": "DOI:" + doi})
        )
    return False


def _date_match(row, day):
    """Check existing precision evidence, never promote its bounds to publication dates."""
    if "date_match" not in row:
        return True
    data = row["date_match"]
    if not isinstance(data, dict) or row["source"] not in online.DOMESTIC_SOURCES:
        return False
    start, end = data.get("date_from"), data.get("date_to")
    try:
        low, high = date_bounds(day)
        date_bounds(start)
        date_bounds(end)
    except ValueError:
        return False
    return (
        len(start) == len(end) == 10
        and start <= end
        and low <= end
        and high >= start
        and data.get("start") == low
        and data.get("end") == high
        and data.get("precision") == _PRECISION[len(day)]
        and data.get("partial") is (low < start or high > end)
    )


def _origin(row, reference, fields, mode, searched):
    source = row["source"]
    upstream = online.UPSTREAMS.get(source)
    if not upstream:
        return "本地导入题录仅供对照，请依据原文手动校补。"
    upstreams = reference.get("upstreams", [upstream])
    if (
        source not in reference.get("sources", [])
        or not isinstance(upstreams, list)
        or upstream not in upstreams
        or row.get("upstream") != upstream
        or row.get("import_format") not in (None, "")
        or not mode
        or not searched
        or not matches_location(row, source, mode, fields["doi"])
    ):
        return "来源、检索时间或标识依据缺失或不一致，仅供对照。"
    if mode == "doi":
        if any(k in row for k in ("page", "limit", "journal_issn", "openalex_journals_only")):
            return "按 DOI 补录的来源与已存检索条件不一致。"
        limit = 8
    else:
        page, limit = row.get("page", 1), row.get("limit", 50)
        if (
            type(page) is not int
            or not 1 <= page <= 10
            or type(limit) is not int
            or not 1 <= limit <= 50
            or source == "europe_pmc"
            and page != 1
        ):
            return "来源的检索页或数量记录不一致。"
    if "position" in row and (type(row["position"]) is not int or not 1 <= row["position"] <= limit):
        return "来源中的题录序号与当次检索数量不一致。"
    if source in online.DOMESTIC_SOURCES:
        from molweave.cnjournals._catalog import edition_matches, title_matches

        from .records import domestic_directory

        entry = domestic_directory().get(fields["issn"])
        if (
            not entry
            or row.get("domestic") is not True
            or row.get("country") not in (("CN", "unknown") if source == "cn_doaj" else ("CN",))
            or not fields["date"]
            or not edition_matches(entry["issn"], int(fields["date"][:4]))
            or not title_matches(entry, fields["journal"])
        ):
            return "国内入口的刊号、刊名、年份或出版地无法与本机目录对应。"
    if "openalex_journals_only" in row and (
        source != "openalex" or row["openalex_journals_only"] is not True
    ):
        return "来源与 OpenAlex 期刊检索选项不一致。"
    if (
        source == "openalex"
        and ("journal_issn" in row or "openalex_journals_only" in row)
        and row.get("document_type") not in ("journal-article", "review")
    ):
        return "OpenAlex 期刊条件与文献类型不一致。"
    if "journal_issn" in row and (
        source not in ("crossref", "doaj", "openalex")
        or not isinstance(row.get("issns"), list)
        or row["journal_issn"] not in row["issns"]
    ):
        return "来源原检索所限刊号与题录刊号不一致。"
    return ""


def _conflict(reference, original, row, fields):
    if reference.get("metadata_conflict"):
        return True
    if not fields["date"] or not original["date"]:
        return False
    if fields["date"][:4] != original["date"][:4]:
        return True
    if not original["issn"] or not fields["issn"]:
        return False
    # Same rules as DOI deduplication, including catalogue-confirmed print/electronic pairs.
    return _issn_conflict({**original, "issns": _codes(reference)}, {**fields, "issns": _codes(row)})


def _option(index, row, reference, original):
    source = row["source"]
    mode = row.get("mode")
    if mode not in ("keyword", "doi", "import"):
        mode = ""
    searched = _searched(row.get("searched_at"))
    fields, problems = _project(row, original["doi"])
    if reason := _origin(row, reference, fields, mode, searched):
        problems.append(reason)
    if row.get("metadata_incomplete") is not False:
        problems.append("本版本已标记为不完整或未留下完整性记录。")
    if any(
        row.get(k)
        for k in (
            "truncated",
            "is_truncated",
            "missing_fields",
            "is_authors_truncated",
            "authors_truncated",
            "is_retracted",
            "metadata_conflict",
        )
    ) or online._notice(fields["title"]):
        problems.append("来源标为截断、撤回、更正或字段冲突。")
    alex = source in ("openalex", "cnjournals")
    if alex and len(fields["authors"]) >= 100:
        problems.append("OpenAlex 署名达到截取上限，请另行核对完整名单。")
    if _conflict(reference, original, row, fields):
        problems.append("原题录和来源之间有年份或刊号冲突，请先回到原文核对。")
    notes = []
    day = fields["date"]
    if len(day) == 4:
        notes.append("仅有年份，未补月日。" + ("OpenAlex 的 1 月 1 日可能是年占位。" if alex else ""))
    elif len(day) == 7:
        notes.append("仅有年月，未补具体日期。")
    elif day.endswith("-01-01"):
        note = "1 月 1 日可能是年占位，请核对真实发表日期。"
        (problems if alex else notes).append(note)
    if alex and fields["authors"]:
        notes.append("OpenAlex 署名按来源顺序保留，请核对姓名写法及顺序。")
    if not _date_match(row, day):
        problems.append("检索时保留的日期范围与本版本发表日期不符。")
    elif (row.get("date_match") or {}).get("partial"):
        notes.append("发表日期与当次检索范围仅部分重叠，具体日期需另核。")
    if isinstance(row.get("issns"), list) and len(row["issns"]) > 1:
        notes.append("来源含多个刊号，草稿仅保留本版本的一个 ISSN。")
    if reference.get("domestic_conflict"):
        notes.append("原题录的国内归属存在分歧，须另行核对。")
    return {
        "index": index,
        "source": source,
        "mode": mode,
        "searched_at": searched,
        "fields": fields,
        "differences": [k for k in _FIELDS if fields[k] != original[k]],
        "date_precision": _PRECISION.get(len(day), "unknown"),
        "usable": not problems,
        "warnings": list(dict.fromkeys([*problems, *notes])),
    }


def stored_sources(reference: dict) -> dict:
    """Return untrusted, read-only alternatives to one original, unverified DOI candidate."""
    if (
        not isinstance(reference, dict)
        or ordinary_only(reference)
        or any(
            reference.get(k) for k in ("verified", "method_verified", "metadata_verified", "builtin")
        )
        or reference.get("source") == "builtin"
        or (isinstance(reference.get("eligible"), dict) and any(reference["eligible"].values()))
        or (reference.get("user_review") is not None and reference.get("user_review") is not False)
        or not isinstance(reference.get("sources", []), list)
        or "builtin" in reference.get("sources", [])
    ):
        raise ValueError("仅可查看未核实原始题录的已存来源。")
    ref_id = reference.get("id")
    doi = identifiers._normalize(reference.get("doi"))
    if (
        not doi
        or not isinstance(ref_id, str)
        or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.+-]{0,127}", ref_id)
    ):
        raise ValueError("请先选择有有效 DOI 的原始候选。")
    rows = reference.get("source_records", [])
    if not isinstance(rows, list) or any(
        isinstance(row, dict) and row.get("source") == "builtin" for row in rows
    ):
        raise ValueError("题录来源无效或含内置证据，不能校补。")
    original, issues = _project(reference, doi)
    warnings = []
    if _UNSAFE in issues:
        warnings.append("原题录部分字段无法安全展示，未用于比较。")
    if reference.get("metadata_incomplete") or issues:
        warnings.append("原题录不完整，请对照原文核实。")
    if len(rows) > _MAX:
        warnings.append(f"共 {len(rows)} 个来源版本，本次只检查原序前 {_MAX} 个。")
    options = []
    for index, row in enumerate(rows[:_MAX], 1):
        if (
            not isinstance(row, dict)
            or type(row.get("source")) is not str
            or (row["source"] not in online.UPSTREAMS and row["source"] not in IMPORT_SOURCES)
            or identifiers._normalize(row.get("doi")) != doi
        ):
            continue
        options.append(_option(index, row, reference, original))
    if len(options) < min(len(rows), _MAX):
        warnings.append("已略过缺少同一 DOI、标识不符或来源不明的版本。")
    if not options:
        warnings.append("没有可对照的同 DOI 来源，可手动校补或另行授权在线核对。")
    elif not any(option["usable"] for option in options):
        warnings.append("没有可整体带入的来源，可参照差异手动校补。")
    return {
        "reference_id": ref_id,
        "doi": doi,
        "original": original,
        "options": options,
        "warnings": warnings,
    }
