"""Read a bounded, local CSL-JSON array into plain, untrusted citation fields."""

from __future__ import annotations

import json
import math
import re
import unicodedata
from datetime import date

from ._normalize import _TRUNCATED, _clean, _doi, _issns, _language

_TYPES = {
    "article-journal": "journal-article",
    "paper-conference": "conference",
    "book": "book",
    "thesis": "thesis",
    "document": "other",
}
_FIELDS = {
    "id",
    "type",
    "title",
    "author",
    "issued",
    "volume",
    "issue",
    "page",
    "number",
    "DOI",
    "ISSN",
    "language",
}
_UNSAFE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\ud800-\udfff\ufffd]")
# Keep scientific expressions such as p < 0.05, but no markup or active links.
_MARKUP = re.compile(
    r"</?[a-z!][^>]*>|(?:https?|ftp|file|javascript|data|mailto):(?://|\S)|\]\(", re.IGNORECASE
)


def _pairs(pairs):
    data = dict(pairs)
    if len(data) != len(pairs):
        raise ValueError("CSL-JSON 含重复字段名，请检查每条题录及作者和日期对象。")
    return data


def _number(token):
    if len(token) <= 32:
        if re.fullmatch(r"-?[0-9]+", token):
            return int(token)
        if math.isfinite(number := float(token)):
            return number
    raise ValueError("CSL-JSON 含超长或非有限数值。")


def _array(text, limit):
    """Bound nesting and aggregate parser allocations before json.loads, including ignored fields."""
    if not text.lstrip().startswith("["):
        raise ValueError("CSL-JSON 须为顶层数组 [ … ]，请勿使用单个对象或整份项目 JSON。")
    depth = parts = count = 0
    spans = []
    line = 1
    start = 0
    quoted = escaped = False
    for char in text:
        if char == "\n":
            line += 1
        if escaped:
            escaped = False
        elif quoted and char == "\\":
            escaped = True
        elif char == '"':
            quoted = not quoted
        elif not quoted and char in "[]{},":
            parts += 1
            if char in "[{":
                if depth == 1 and char == "{":
                    start = line
                depth += 1
            elif char in "]}":
                depth -= 1
                if depth == 1 and char == "}":
                    spans.append((start, line))
            elif depth == 1:
                count += 1
            if depth > 12 or parts > 160_000:
                raise ValueError("CSL-JSON 嵌套过深或结构过大，请仅保留公开题录字段。")
            if count >= limit:
                raise ValueError("单次最多导入 500 条题录，请拆分后再试。")
    try:
        rows = json.loads(
            text,
            object_pairs_hook=_pairs,
            parse_constant=_number,
            parse_float=_number,
            parse_int=_number,
        )
    except (json.JSONDecodeError, RecursionError) as exc:
        raise ValueError("CSL-JSON 语法有误，请检查引号、逗号、转义和数组边界。") from exc
    if (
        not rows
        or len(rows) > limit
        or len(rows) != len(spans)
        or not all(isinstance(obj, dict) for obj in rows)
    ):
        raise ValueError("CSL-JSON 需为含 1–500 个题录对象的数组。")
    return rows, spans


def _plain(value, *, numeric=False):
    if numeric and type(value) is int:
        return str(value)
    if value is None:
        return ""
    if not isinstance(value, str) or len(value) > 600:
        raise ValueError("字段类型错误或超过 600 字符")
    if _UNSAFE.search(value) or any(unicodedata.category(c) == "Cf" for c in value if not c.isascii()):
        raise ValueError("题录文字含控制字符或解码错误")
    if _MARKUP.search(value):
        raise ValueError("题录字段含链接、标记或富文本，请转为纯文本")
    return _clean(value)


def _issued(obj):
    if not isinstance(obj, dict):
        return ""
    parts = obj.get("date-parts")
    if (
        not isinstance(parts, list)
        or len(parts) != 1
        or not isinstance(parts[0], list)
        or not 1 <= len(parts[0]) <= 3
        or any(obj.get(k) for k in ("season", "circa", "literal", "raw"))
    ):
        return ""
    fields = parts[0]
    if not all(
        type(v) in {str, int} and re.fullmatch(r"[12][0-9]{3}" if i == 0 else r"[0-9]{1,2}", str(v))
        for i, v in enumerate(fields)
    ):
        return ""
    try:
        day = date(*map(int, fields + [1] * (3 - len(fields))))
    except ValueError:
        return ""
    return day.isoformat()[: 3 * len(fields) + 1]


def _authors(authors, notices):
    if not authors:
        notices.add("缺少作者，保留待补")
        return [], []
    if not isinstance(authors, list) or len(authors) > 500:
        raise ValueError("author 需要最多 500 项的姓名数组")
    names, structured = [], []
    for author in authors:
        if not isinstance(author, dict) or not author:
            raise ValueError("author 中的姓名须使用 family 或 literal 对象")
        literal, family, given = (_plain(author.get(k)) for k in ("literal", "family", "given"))
        if (
            any(author.get(k) for k in ("non-dropping-particle", "dropping-particle", "suffix"))
            or (literal and (family or given))
            or not (literal or family)
        ):
            notices.add("姓名存在歧义或含不支持的词缀，整组作者留空待补，可改用 literal 整名")
            return [], []
        if set(author) - {"family", "given", "literal"}:
            notices.add("未保留姓名的额外属性")
        display = literal or (family + ", " + given if given else family)
        if len(display) > 600 or _TRUNCATED.search(display):
            notices.add("作者过长或疑似截断，整组作者留空待补")
            return [], []
        names.append(display)
        if literal:
            structured.append({"literal": literal})
        else:
            structured.append({"family": family, **({"given": given} if given else {})})
    return names, structured


def _record(obj, notices):
    ref_type = obj.get("type")
    if not isinstance(ref_type, str) or ref_type not in _TYPES:
        raise ValueError("缺少 type 或文献类型不在支持范围内")
    identifier = obj.get("id")
    if type(identifier) is not int and not (
        isinstance(identifier, str)
        and identifier.strip()
        and len(identifier) <= 600
        and not _UNSAFE.search(identifier)
    ):
        raise ValueError("需要非空的字符串或整数 id")
    container = "publisher" if ref_type in {"book", "thesis"} else "container-title"
    title = _plain(obj.get("title"))
    journal = _plain(obj.get(container))
    if not title or not journal:
        raise ValueError(f"缺少 title 或 {container}")
    issued = _issued(obj.get("issued"))
    if not issued:
        raise ValueError("issued.date-parts 需为单组有效年月日，可仅含年或年月，不接受时段或推测日期")
    review = ref_type == "article-journal" and obj.get("genre") == "Review article"
    allowed = _FIELDS | {container}
    if review:
        allowed.add("genre")
    if set(obj) - allowed or set(obj["issued"]) != {"date-parts"}:
        notices.add("只采用支持的题录字段，忽略备注、链接及其他附加信息")
    names, structured = _authors(obj.get("author"), notices)
    raw_doi = obj.get("DOI")
    doi = _doi(raw_doi) if isinstance(raw_doi, str) and len(raw_doi) <= 600 else ""
    if not doi:
        notices.add("DOI 无效，按无 DOI 保留" if raw_doi else "无 DOI")
    raw_issn = _plain(obj.get("ISSN"))
    issns = _issns([raw_issn], notices)
    if len(issns) > 12:
        raise ValueError("每条题录最多 12 个 ISSN")
    if raw_issn and not issns:
        notices.add("ISSN 未通过校验，已忽略")
    language = _language(_plain(obj.get("language")))
    if language == "other":
        notices.add("仅区分中文、英文及其他语种，未保留原语言代码")
    result = {
        "source": "import",
        "source_id": "",
        "source_url": "",
        "import_format": "csl-json",
        "title": title,
        "journal": journal,
        "authors": names,
        "csl_authors": structured,
        "metadata_incomplete": not names,
        "year": int(issued[:4]),
        "date": issued,
        "doi": doi,
        "issns": issns,
        "issn": issns[0] if issns else "",
        "volume": _plain(obj.get("volume"), numeric=True),
        "issue": _plain(obj.get("issue"), numeric=True),
        "pages": _plain(obj.get("page"), numeric=True),
        "article_number": _plain(obj.get("number"), numeric=True),
        "keywords": [],
        "classifications": [],
        "document_type": "review" if review else _TYPES[ref_type],
        "language": language,
        "country": "unknown",
        "domestic": None,
    }
    missing = [k for k in ("authors", "doi", "issn", "volume", "issue") if not result[k]]
    if not result["pages"] and not result["article_number"]:
        missing.append("pages")
    if len(issued) < 10:
        missing.append("date")
    result["missing_fields"] = missing
    return result


def parse(text, limit, *, detailed=False):
    rows, spans = _array(text, limit)
    records, warnings, seen, entries = [], {}, set(), []
    for i, (obj, (start, end)) in enumerate(zip(rows, spans, strict=True), 1):
        notices = set()
        try:
            record = _record(obj, notices)
        except ValueError as exc:
            warnings.setdefault("已跳过，" + str(exc), []).append(i)
            record = None
            notices = {str(exc)}
        else:
            identifier = str(obj["id"]).strip()
            if identifier in seen:
                notices.add("id 重复，按 DOI 或题录内容去重")
            seen.add(identifier)
            records.append(record)
            for notice in sorted(notices):
                warnings.setdefault(notice, []).append(i)
        if detailed:
            entries.append(
                {
                    "number": "",
                    "start_line": start,
                    "end_line": end,
                    "accepted": bool(record),
                    "warnings": sorted(notices),
                }
            )
    messages = []
    for notice, numbers in warnings.items():
        prefix = "第 " + "、".join(map(str, numbers[:8])) + " 条"
        if len(numbers) > 8:
            prefix += f"等共 {len(numbers)} 条"
        messages.append(prefix + "，" + notice + "。")
    if not records and not detailed:
        raise ValueError("没有可导入的 CSL-JSON 题录。" + "".join(messages[:3]))
    return {
        "records": records,
        **({"entries": entries} if detailed else {}),
        "warnings": messages,
        "format": "csl-json",
        "source": "import",
        "total": len(rows),
        "skipped": len(rows) - len(records),
    }
