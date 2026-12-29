"""Local import review. No raw source fragments, merge decisions or evidence assertions."""

from __future__ import annotations

import re
import unicodedata
from copy import deepcopy

from ._normalize import _HAN

_INVALID = "题录预览与原条目不一致，请重新预览。"
_SELECTION = "请选择 1 至 500 个可导入的原条目序号，不可重复、越界或选择已跳过项。"
_HAN_PARTS = re.compile(rf"[{_HAN}]{{1,3}}(?:[ ,，]+[{_HAN}]{{1,3}}){{1,3}}")
_SHORT_HAN = re.compile(rf"[{_HAN}]{{1,2}}")
# These are checks on otherwise recognised bibliographic fields. Attachments,
# abstracts, raw access URLs and arbitrary source notes are never read here.
_SENSITIVE = re.compile(
    r"(?:https?|ftp|file|javascript|mailto):\s*(?://|\S)|www\.|</?[a-z!][^>]*>|"
    r"(?:^|[\s\"'(=:])(?:/|~/|\.{1,2}/|[a-z]:\\|\\\\)\S+|"
    r"@[^\s@.]+\.[^\s@.]+|\bbearer\s+\S+|(?:api[ _-]?key|password|token|secret|auth|密钥|口令)\s*[:=]|"
    r"(?:sk-|gh[pousr]_)[a-z0-9_-]{10,}",
    re.IGNORECASE,
)
_FIELDS = ("title", "journal", "volume", "issue", "pages", "article_number", "doi")
_LISTS = ("authors", "keywords", "classifications")


def _safe(record):
    for key in (*_FIELDS, *_LISTS):
        for value in record[key] if key in _LISTS else [record[key]]:
            if _SENSITIVE.search(unicodedata.normalize("NFKC", value)):
                return False
    return True


def _possibly_split(names):
    # A separator in a short Han name or adjacent short fragments is a reason
    # to check the source, never enough evidence to split, concatenate or swap.
    previous = 0
    for name in names:
        if _HAN_PARTS.fullmatch(name):
            return True
        current = len(name) if _SHORT_HAN.fullmatch(name) else 0
        if previous and current and min(previous, current) == 1:
            return True
        previous = current
    return False


def _hints(row):
    if not row["authors"]:
        yield "缺少作者，保留待补"
    elif row["metadata_incomplete"]:
        yield "署名可能省略或不完整，请按原刊核对完整作者名单"
    if _possibly_split(row["authors"]):
        yield "中文姓名可能被拆分，请按原刊核对姓名分隔和顺序，未自动调整"
    if not row["doi"]:
        yield "无 DOI"
    pages = row["pages"]
    if pages.isdecimal() and row["import_format"] != "gb-journal":
        if not row["article_number"]:
            yield "页码字段仅有单个数字，请核对是单页还是文章号，保留原字段"
        elif pages == row["article_number"]:
            yield "页码和文章号为相同数字，请对照原刊核对"
    if row["document_type"] == "other":
        yield "成果类型未明确识别，按其他类型保留"


# Issue descriptions that cannot be reconstructed from retained fields alone.
# Include only fixed parser text, never cross-row notes or locator literals.
_LOCAL_WARNINGS = (
    "AF 全名不齐或与 AU 顺序无法逐一核对，仅按 AU 保留，不拼接",
    "含 Early Access，按 PY 记年，卷期页和最终出版时间请核对原刊",
    "SN 刊号无效，已忽略该项",
    "EI 刊号无效，已忽略该项",
    "BP / EP 页码范围不明确，未采用",
    "日期不完整或无效，未推定月日",
    "年份与日期不一致，保留年份待核",
    "多条日期冲突，保留年份待核",
    "平台标记冲突，来源请人工确认",
    "DOI 格式无效，已忽略",
    "DOI 冲突，按无 DOI 保留",
    "DOI 无效，按无 DOI 保留",
    "ISSN 校验位不符，已忽略",
    "ISSN 未通过校验，已忽略",
    "链接或 DOI 不明确、格式异常或有多项，未采用",
    "卷期写法不明确，未分配卷期",
    "单个数字未标明页码或文章号，未采用",
    "页码或文章号不明确，未采用",
    "原文作者省略，须核对并补全",
    "西文姓名逗号有歧义，作者留空待补",
    "西文署名与题名按句点分隔，请对照原文核对分隔点",
)


def _selected_notes(row, item):
    notes = list(_hints(row))
    for fixed in _LOCAL_WARNINGS:
        if any(fixed in warning for warning in item["warnings"]):
            notes.append(fixed)
    return notes


def _source(records):
    sources = {row["source"] for row in records}
    return next(iter(sources)) if len(sources) == 1 else "import"


def _summary(entries, *, selected=False):
    grouped = {}
    for entry in entries:
        for text in entry["warnings"]:
            # Only the local preview of this one GB item can show the raw locator.
            if text.startswith("请核对原刊，将「"):
                continue
            grouped.setdefault((entry["accepted"], text), []).append(entry["index"])
    warnings = []
    for (accepted, text), indices in grouped.items():
        if selected:
            # A selected subset may be saved. Even its original positions would
            # disclose gaps left by skipped or unselected records.
            warnings.append(f"所选题录中共 {len(indices)} 条，{text}。")
            continue
        prefix = "第 " + "、".join(map(str, indices[:8])) + " 条"
        if len(indices) > 8:
            prefix += f"等共 {len(indices)} 条"
        warnings.append(prefix + ("，" if accepted else "已跳过，") + text + "。")
    return warnings


def review(batch):
    """Enrich the new parse only. Never append review state to article metadata."""
    entries = batch["entries"]
    rows = iter(batch["records"])
    records = []
    for i, entry in enumerate(entries, 1):
        entry["index"] = i
        if not entry["accepted"]:
            continue
        row = next(rows)
        if not _safe(row):
            entry.update(
                accepted=False, warnings=["题录字段疑含链接、路径、联系方式或敏感信息，请检查原文件"]
            )
            continue
        # The platform has already been identified. A local accession, citation
        # key or URL path can carry information unrelated to the publication.
        row.update(source_id="", source_url="")
        records.append(row)
        notes = entry["warnings"]
        for hint in _hints(row):
            if not any(hint in message for message in notes):
                notes.append(hint)
    batch.update(
        records=records,
        source=_source(records),
        skipped=len(entries) - len(records),
        warnings=_summary(entries),
    )
    return batch


def select(content, indices, limit):
    """Rebuild a detached selection. Positions are not citation numbers or line numbers."""
    if (
        type(indices) is not list
        or not 1 <= len(indices) <= limit
        or any(type(i) is not int or not 1 <= i <= limit for i in indices)
        or len(set(indices)) != len(indices)
    ):
        raise ValueError(_SELECTION)
    if not isinstance(content, dict) or not content:
        raise ValueError(_INVALID)
    entries, rows = content.get("entries"), content.get("records")
    if (
        not isinstance(entries, list)
        or not 1 <= len(entries) <= limit
        or type(content.get("total")) is not int
        or content.get("total") != len(entries)
        or not isinstance(rows, list)
        or type(content.get("skipped")) is not int
        or len(entries) - len(rows) != content.get("skipped")
    ):
        raise ValueError(_INVALID)
    selected = set(indices)
    records, items = [], []
    cursor = 0
    for i, item in enumerate(entries, 1):
        if (
            not isinstance(item, dict)
            or type(item.get("index")) is not int
            or item["index"] != i
            or type(item.get("accepted")) is not bool
        ):
            raise ValueError(_INVALID)
        if not item["accepted"]:
            continue
        if cursor >= len(rows):
            raise ValueError(_INVALID)
        row = rows[cursor]
        cursor += 1
        if i in selected:
            records.append(deepcopy(row))
            # Do not copy cross-item/project annotations, duplicate CSL ids or
            # free text from the preview to a project's search history.
            items.append(
                {
                    "index": i,
                    "number": item["number"],
                    "start_line": item["start_line"],
                    "end_line": item["end_line"],
                    "accepted": True,
                    "warnings": _selected_notes(row, item),
                }
            )
    if cursor != len(rows):
        raise ValueError(_INVALID)
    if len(items) != len(indices):
        raise ValueError(_SELECTION)
    return {
        "entries": items,
        "records": records,
        "source": _source(records),
        "format": content["format"],
        "total": len(records),
        "skipped": 0,
        "warnings": _summary(items, selected=True),
    }
