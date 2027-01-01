"""Turn bibliographic fields into inert, unverified metadata, never scientific evidence."""

from __future__ import annotations

import re
import unicodedata
from datetime import date
from urllib.parse import urlsplit

from ..citation_tags import LIBRARY_TAGS

_DOMAINS = {
    "cnki": ("cnki.net", "cnki.com.cn"),
    "wanfang": ("wanfangdata.com.cn",),
    "vip": ("cqvip.com", "cqvip.com.cn"),
}
_DATABASES = {
    "cnki": re.compile(
        r"^(?:CNKI\b|中国知网|中国学术期刊网络出版总库|知网|中国知识基础设施工程)", re.IGNORECASE
    ),
    "wanfang": re.compile(r"^(?:(?:北京)?万方|Wanfang\b|WanfangData\b)", re.IGNORECASE),
    "vip": re.compile(r"^(?:维普|重庆维普|VIP\b|CQVIP\b|中文科技期刊数据库)", re.IGNORECASE),
}
_TYPES = {
    "journal-article": (
        "journal article",
        "journal",
        "article",
        "jour",
        "jfull",
        "期刊",
        "期刊论文",
        "期刊文章",
        "期刊文献",
        "学术期刊",
        "期刊杂志",
        "期刊文献(j)",
        "中国学术期刊网络出版总库",
        "中国学术期刊（网络版）",
    ),
    "review": ("review", "review article", "综述", "文献综述", "综述文章"),
    "conference": (
        "conference",
        "conference paper",
        "conference proceedings",
        "proceedings",
        "inproceedings",
        "cpaper",
        "conf",
        "会议",
        "会议论文",
        "中国会议",
        "国际会议",
        "国内会议",
    ),
    "thesis": (
        "dissertation/thesis",
        "dissertation",
        "thesis",
        "phdthesis",
        "mastersthesis",
        "thes",
        "学位论文",
        "博士",
        "硕士",
        "博士论文",
        "硕士论文",
        "博士学位论文",
        "硕士学位论文",
    ),
    "book": (
        "book",
        "book chapter",
        "book section",
        "chap",
        "inbook",
        "incollection",
        "专著",
        "图书",
        "书籍",
    ),
}
_YEAR = re.compile(r"^([12][0-9]{3})(?=$|[-./年\s])")
_DATE = re.compile(
    r"([12][0-9]{3})[-./年]([0-9]{1,2})(?:[-./月]([0-9]{1,2})日?)?[月/]*(?:[ T]\d{1,2}:\d\d(?::\d\d)?Z?)?"
)
_DOI = re.compile(r"10\.[0-9]{4,9}/[-._;()/:a-z0-9+]{1,230}")
_ISSN = re.compile(r"(?<![0-9])([0-9]{4})[- ]?([0-9]{3}[0-9X])(?![0-9])")
_HAN = r"\u3400-\u9fff\U00020000-\U000323af"
_EMPTY = {"", "无", "暂无", "不详", "未知", "未提供", "n/a", "unknown", "null", "-"}
_TRUNCATED = re.compile(r"(?:等(?:人)?|\bet\s+al\.?|\.{3}|…)$", re.IGNORECASE)
_HOST = re.compile(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}")


def _clean(value):
    v = " ".join(value.split())
    return "" if v.lower() in _EMPTY else v


def _first(fields, *keys):
    return next((item for key in keys for item in fields.get(key, []) if item), "")


def _names(values):
    authors = []
    for field in values:
        # A comma in a Western "family, given" name is not an author separator.
        for name in re.split(r"[;；、]|\s+and\s+", field, flags=re.IGNORECASE):
            name = name.strip(" ,，")
            if re.fullmatch(rf"[{_HAN},， ·]+", name):
                authors.extend(s.strip() for s in re.split("[,，]", name) if s.strip())
            elif name:
                authors.append(name)
    return authors


def _list(values):
    return list(dict.fromkeys(s.strip() for v in values for s in re.split("[;；、]", v) if s.strip()))


def _published(fields, notices):
    stamps = []
    years = set()
    for key in ("year", "date"):
        for raw in fields.get(key, []):
            raw = unicodedata.normalize("NFKC", raw).strip()
            match = _YEAR.match(raw)
            if not match:
                continue
            year = match[1]
            if key == "year":
                years.add(year)
            stamps.append(year)
            if raw.rstrip("年/") == year:
                continue
            parts = _DATE.fullmatch(raw)
            if parts:
                try:
                    value = date(int(year), int(parts[2]), int(parts[3] or "1"))
                except ValueError:
                    pass
                else:
                    stamps.append(value.isoformat()[: 10 if parts[3] else 7])
                    continue
            notices.add("日期不完整或无效，未推定月日")
    if not stamps or len(years) > 1 or (not years and len({s[:4] for s in stamps}) > 1):
        return ""
    year = next(iter(years), stamps[0][:4])
    if any(stamp[:4] != year for stamp in stamps):
        notices.add("年份与日期不一致，保留年份待核")
        return year
    best = max(stamps, key=len)
    if not all(best.startswith(s) for s in stamps):
        notices.add("多条日期冲突，保留年份待核")
        return year
    return best


def _doi(raw):
    value = (
        re.sub(r"^(?:doi\s*[:：]\s*|https?://(?:dx\.)?doi\.org/)", "", raw, flags=re.IGNORECASE)
        .strip()
        .lower()
    )
    if _DOI.fullmatch(value) and all(x not in ("", ".", "..") for x in value.split("/")):
        return value
    return ""


def _provenance(fields, source, notices):
    providers = {
        name
        for name, pattern in _DATABASES.items()
        for v in fields.get("database", [])
        if pattern.match(v)
    }
    urls = []
    identifiers = {_doi(v) for v in fields.get("doi", [])}
    for raw in fields.get("url", []):
        # Inspect syntax only. Never follow an address, export credentials or keep query strings.
        try:
            parsed = urlsplit(raw)
            host = parsed.hostname
            if (
                not host
                or not _HOST.fullmatch(host)
                or host != parsed.netloc.lower()
                or parsed.scheme not in ("http", "https")
                or parsed.username is not None
                or parsed.port is not None
                or len(raw) > 2048
                or re.search(r'[\s<>"\\]', raw)
            ):
                continue
        except ValueError:
            continue
        if host in ("doi.org", "dx.doi.org"):
            identifiers.add(_doi(parsed.path.lstrip("/")))
        for name, domains in _DOMAINS.items():
            if any(host == d or host.endswith("." + d) for d in domains):
                providers.add(name)
                if (
                    parsed.scheme == "https"
                    and not parsed.query
                    and not parsed.fragment
                    and re.fullmatch(r"[A-Za-z0-9_.\-/]*", parsed.path)
                ):
                    urls.append(raw)
    if source == "auto":
        source = next(iter(providers)) if len(providers) == 1 else "import"
    if providers and providers != {source}:
        notices.add("平台标记冲突，来源请人工确认")
    if "" in identifiers:
        notices.add("DOI 格式无效，已忽略")
        identifiers.remove("")
    if len(identifiers) > 1:
        notices.add("DOI 冲突，按无 DOI 保留")
        identifiers.clear()
    return source, urls[0] if urls and providers == {source} else "", next(iter(identifiers), "")


def _issns(values, notices):
    numbers = []
    for raw in values:
        for m in _ISSN.finditer(unicodedata.normalize("NFKC", raw).upper()):
            digits = m[1] + m[2]
            if (
                sum(
                    w * (10 if c == "X" else int(c))
                    for w, c in zip(range(8, 0, -1), digits, strict=True)
                )
                % 11
                == 0
            ):
                numbers.append(m[1] + "-" + m[2])
            else:
                notices.add("ISSN 校验位不符，已忽略")
    return list(dict.fromkeys(numbers))


def _pages(fields):
    def normalized(*keys):
        return re.sub(r"\s*(?:--|[-–—－])\s*", "-", _first(fields, *keys))

    if pages := normalized("pages"):
        return pages
    start = normalized("start")
    rest = normalized("end", "other_pages")
    if not start or rest.startswith(start + "-"):
        return rest
    if not rest or start == rest or "-" in start:
        return start
    return start + "-" + rest


def _language(raw):
    code = raw.casefold().rstrip(";；").strip()
    if code in (
        "zh",
        "zho",
        "chi",
        "chinese",
        "zh-cn",
        "zh-tw",
        "中文",
        "汉语",
        "简体中文",
        "繁体中文",
        "汉文",
    ):
        return "zh"
    if code in ("en", "eng", "english", "en-us", "en-gb", "英文", "英语"):
        return "en"
    return "other" if code and code != "und" else "unknown"


def _country(raw):
    value = raw.upper()
    if value in ("中国", "中国大陆", "中国内地", "中华人民共和国", "CHINA", "CHN", "CN"):
        return "CN"
    if value == "UK":
        return "GB"
    if value in {"XX", "ZZ", "EU", "UN"}:
        return "unknown"
    return value if re.fullmatch("[A-Z]{2}", value) else "unknown"


def normalize(raw, kind, source, *, detailed=False, locate=False, by_tag=False):
    notices = set()
    fields = {k: [v for item in items if (v := _clean(item))] for k, items in raw.items()}
    title = _first(fields, "title", "alt_title")
    raw_type = _first(fields, "type").casefold()
    doc = next((name for name, aliases in _TYPES.items() if raw_type in aliases), "other")
    journal = _first(fields, "journal", "container", "short")
    if not journal and doc in ("thesis", "conference", "book"):
        journal = _first(fields, "publisher")
    if not raw_type and fields.get("journal"):
        doc = "journal-article"
    published = _published(fields, notices)
    if not title or not journal or not published:
        if detailed:
            problems = []
            if not title:
                problems.append("缺少题名")
            if not journal:
                problems.append("缺少期刊或其他载体名")
            if not published:
                problems.append("缺少有效年份或年份冲突")
            return None, "，".join(problems)
        return None, "缺少题名、载体名、有效年份，或年份冲突"
    if len(set(fields.get("title", []))) > 1 or len(set(fields.get("journal", []))) > 1:
        return None, "同一条记录的题名或刊名冲突"
    byline = fields.get("author") or fields.get("alt_author", [])
    # Both lists use one intact name per AU / %A field, as does WoS.
    # The list label describes the file, never a topic or an approval.
    terms = fields.get("keyword", [])
    labelled = kind in {"ris", "endnote"} and not LIBRARY_TAGS.isdisjoint(terms)
    if labelled:
        terms = [term for term in terms if term not in LIBRARY_TAGS]
    authors = list(byline) if by_tag or kind == "wos" or labelled else _names(byline)
    truncated = bool(authors and _TRUNCATED.search(authors[-1]))
    if truncated:
        notices.add("作者列表疑似截断，待核对完整姓名")
        if _TRUNCATED.fullmatch(authors[-1]):
            authors.pop()
    source, url, doi = _provenance(fields, source, notices)
    issns = _issns(fields.get("issn", []), notices)
    country = _country(_first(fields, "country"))
    source_id = _first(fields, "id")
    if not re.fullmatch(r"[\w.:-]{1,150}", source_id):
        source_id = ""
    record = {
        "source": source,
        "source_url": url,
        "source_id": source_id,
        "import_format": kind,
        "title": title,
        "journal": journal,
        "authors": authors,
        "metadata_incomplete": truncated or not authors,
        "date": published,
        "year": int(published[:4]),
        "doi": doi,
        "issns": issns,
        "issn": issns[0] if issns else "",
        "volume": _first(fields, "volume"),
        "issue": _first(fields, "issue"),
        "pages": _pages(fields),
        "article_number": _first(fields, "article"),
        "keywords": _list(terms),
        "classifications": _list(fields.get("class", [])),
        "language": _language(_first(fields, "language")),
        "country": country,
        "domestic": None if country == "unknown" else country == "CN",
        "document_type": doc,
    }
    if (
        len(authors) > 500
        or len(issns) > 12
        or any(len(record[k]) > 100 for k in ("keywords", "classifications"))
    ):
        return None, "作者、分类或标识数量超限"
    if any(
        len(t) > 600
        for k, v in record.items()
        if k != "source_url"
        for t in (v if isinstance(v, list) else [v])
        if isinstance(t, str)
    ):
        return None, "题录字段超过 600 字符"
    if locate:
        # Captured before diagnostic display hints. Malformed identifiers, truncated
        # names and inconsistent dates may be reviewable but cannot grant a choice.
        if any(
            not _ISSN.search(unicodedata.normalize("NFKC", v).upper()) for v in fields.get("issn", [])
        ):
            notices.add("刊号无法核对")
        record["_ambiguous"] = bool(notices)
    missing = [key for key in ("authors", "doi", "issn", "volume", "issue") if not record[key]]
    if truncated and authors:
        missing.append("authors")
    if not record["pages"] and not record["article_number"]:
        missing.append("pages")
    if len(published) < 10:
        missing.append("date")
    if not authors:
        notices.add("缺少作者，保留待补")
    if not doi:
        notices.add("无 DOI")
    record["missing_fields"] = missing
    return record, "，".join(sorted(notices))
