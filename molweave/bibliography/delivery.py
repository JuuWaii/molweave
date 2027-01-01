"""Read one returned library without merging, importing or inferring identities from links."""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass

from . import _MAX_RECORDS, _csl, _location_problem, _validated
from ._normalize import _ISSN, _YEAR, _clean, _doi, normalize
from ._review import _safe
from ._tagged import blocks, detect

FIELDS = (
    "title",
    "authors",
    "journal",
    "date",
    "volume",
    "issue",
    "pages",
    "article_number",
    "doi",
    "issn",
)
_ALLOWED = ("ris", "endnote", "csl-json")
_FORMAT = "请提供单一 RIS、EndNote Tagged（ENW）或 CSL-JSON 题录文件，并核对所选格式。"
_SENSITIVE = "题录字段疑含标记、链接、路径、联系方式或敏感内容，未显示该条。"


@dataclass
class Entry:
    index: int
    start: int
    end: int
    fields: dict | None
    issues: tuple[str, ...]
    doc: str = ""
    structured: list | None = None

    @property
    def doi(self):
        return self.fields["doi"] if self.fields else ""

    def public(self, *, baseline=False):
        return {
            "index": self.index,
            "start_line": None if baseline else self.start,
            "end_line": None if baseline else self.end,
            "fields": self.fields,
        }


def _serial_problem(values, record):
    # The import parser keeps the valid subset. Do not report success when an
    # additional invalid identifier was dropped, even if the first one matches.
    for value in values:
        normalized = unicodedata.normalize("NFKC", value).upper()
        rest = _ISSN.sub("", normalized)
        if not _ISSN.search(normalized) or rest.strip(" ,;，；/") or not record["issns"]:
            return True
    return "0000-0000" in record["issns"]


def _entry(i, start, end, record, issues):
    if not _safe(record) or any(
        _csl._MARKUP.search(value)
        for value in (
            record["title"],
            record["journal"],
            *record["authors"],
            record["pages"],
            record["article_number"],
            record["volume"],
            record["issue"],
        )
    ):
        return Entry(i, start, end, None, (_SENSITIVE,))
    if record["metadata_incomplete"]:
        issues.append("作者缺失、过长或疑似截断，请按原刊核对完整名单。")
    fields = {key: record[key] for key in FIELDS}
    fields["issn"] = "; ".join(record["issns"])
    doc = record["document_type"]
    return Entry(
        i,
        start,
        end,
        fields,
        tuple(issues),
        "journal-article" if doc == "review" else doc,
        record.get("csl_authors"),
    )


def _tagged(i, start, end, raw, kind):
    if "_dirty" in raw:
        return Entry(
            i,
            start,
            end,
            None,
            (f"第 {raw['_dirty'][0]} 行有游离内容或无法识别的标签，请核对原文件。",),
        )
    if kind == "ris" and "_closed" not in raw:
        return Entry(i, start, end, None, ("该条 RIS 缺少结束标记 ER，请检查文件是否截断。",))
    if not raw.get("type"):
        return Entry(i, start, end, None, ("缺少题录类型，请检查 TY 或 %0。",))
    record, notice = normalize(raw, kind, "auto", detailed=True, locate=True, by_tag=True)
    if not record:
        return Entry(i, start, end, None, (notice,))
    if record["document_type"] == "other" and raw["type"][0].casefold() not in ("gen", "generic"):
        return Entry(i, start, end, None, ("不支持此题录类型，请核对 TY 或 %0。",))
    if problem := _location_problem(raw):
        return Entry(i, start, end, None, (problem + "，请逐项核对原文件。",))

    issues = []
    # A URL can contradict but cannot replace an explicit DOI field. Treat
    # repetitions within a record separately from repeated records in a file.
    identifiers = {_doi(v) for v in raw.get("doi", ())}
    if len(identifiers) != 1 or not record["doi"] or record["doi"] not in identifiers:
        if identifiers:
            issues.append("DOI 无效、字段冲突或与链接不符，不能配对。")
        record["doi"] = ""
    if record.pop("_ambiguous"):
        issues.append("日期、标识或署名未能完整核定。" + notice)
    if any(
        not _YEAR.match(unicodedata.normalize("NFKC", v))
        for k in ("date", "year")
        for v in raw.get(k, ())
    ):
        issues.append("存在无法核对的日期字段，未补齐缺失日期。")
    if _serial_problem(raw.get("issn", ()), record):
        issues.append("有 ISSN 无效或写法不明确，未据此认定相符。")
    byline = raw.get("author") or raw.get("alt_author", ())
    if any(not _clean(name) for name in byline):
        issues.append("署名中有空值或占位文字，请对照原刊。")
    return _entry(i, start, end, record, issues)


def _json_entries(text):
    items, spans = _csl._array(text, _MAX_RECORDS)
    for i, (obj, (start, end)) in enumerate(zip(items, spans, strict=True), 1):
        notices = set()
        try:
            record = _csl._record(obj, notices)
        except ValueError as exc:
            # Only parser-owned fixed diagnostics, never JSON member names or values.
            yield Entry(i, start, end, None, (str(exc),))
            continue
        issues = []
        if obj.get("DOI") and not record["doi"]:
            issues.append("DOI 无效，不能配对。")
        if any("ISSN" in n for n in notices) or _serial_problem(
            [obj["ISSN"]] if obj.get("ISSN") else [], record
        ):
            issues.append("有 ISSN 无效或写法不明确，请对照原刊。")
        if any(
            key in obj
            for key in ("article-number", "article_number", "page-first", "pages", "doi", "issn")
        ):
            issues.append("含非约定的定位字段，请核对 CSL 的 number、page、DOI 与 ISSN。")
        yield _entry(i, start, end, record, issues)


def read(text, format="auto"):
    text = _validated(text)
    if text.lstrip().startswith("["):
        kind = "csl-json"
    else:
        try:
            kind = detect(text)
        except ValueError:
            raise ValueError(_FORMAT) from None
    if kind not in _ALLOWED or format not in ("auto", kind):
        raise ValueError(_FORMAT)
    if kind == "csl-json":
        return kind, list(_json_entries(text))
    entries = []
    for i, (start, end, raw) in enumerate(blocks(text, kind, detailed=True, delivery=True), 1):
        if i > _MAX_RECORDS:
            raise ValueError("单次最多核对 500 条，含跳过项，请缩小范围。")
        entries.append(_tagged(i, start, end, raw, kind))
    if not entries:
        raise ValueError(_FORMAT)
    return kind, entries
