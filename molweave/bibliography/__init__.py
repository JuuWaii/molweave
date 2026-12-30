"""Offline citation import. No paths, network, macros or trust fields."""

from __future__ import annotations

import codecs
import re
import unicodedata

from . import _csl, _gb_journal, _wos
from ._bibtex import Reader
from ._normalize import normalize
from ._tagged import blocks, detect

__all__ = ["decode_text", "parse", "parse_doi_items", "parse_items", "select_items"]

_MAX_CHARS = 2_000_000
_MAX_RECORDS = 500
_FORMATS = (
    "auto",
    "refworks",
    "noteexpress",
    "ris",
    "endnote",
    "bibtex",
    "csl-json",
    "gb-journal",
    "wos",
)
_SOURCES = ("auto", "cnki", "wanfang", "vip", "import")
_BAD = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\ud800-\udfff\ufffd]")


def _validated(text):
    if not isinstance(text, str) or len(text) > _MAX_CHARS or not text.strip():
        raise ValueError("请提供非空题录文本，最多 200 万字符。")
    text = (
        text.removeprefix("\ufeff").replace("\r\n", "\n").replace("\r", "\n").replace("\n\ufeff", "\n")
    )
    if _BAD.search(text) or any(unicodedata.category(c) == "Cf" for c in text if not c.isascii()):
        raise ValueError("题录包含非法控制字符或解码错误，请核对编码。")
    return text


def decode_text(data: bytes, *, encoding: str = "auto") -> str:
    """Optional strict decoder for local Python callers. The web entry point supplies Unicode."""
    if not isinstance(data, bytes) or not data or len(data) > 4 * _MAX_CHARS:
        raise ValueError("需要非空的题录原始字节，最多 800 万字节。")
    if not isinstance(encoding, str) or encoding.lower() not in (
        "auto",
        "utf-8",
        "utf-8-sig",
        "gb18030",
        "utf-16",
    ):
        raise ValueError("请指定 UTF-8、GB18030、带 BOM 的 UTF-16 或自动识别。")
    enc = encoding.lower()
    if enc == "utf-16" and not data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        raise ValueError("UTF-16 题录必须带 BOM。")
    if enc == "auto":
        if data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
            enc = "utf-16"
        elif data.startswith(codecs.BOM_UTF8):
            enc = "utf-8-sig"
    for codec in ("utf-8", "gb18030") if enc == "auto" else (enc,):
        try:
            value = data.decode(codec)
        except UnicodeError:
            continue
        return _validated(value)
    raise ValueError("题录解码失败，请使用 UTF-8 或 GB18030 纯文本。")


def parse(text: str, *, source: str = "auto", format: str = "auto") -> dict:
    """Parse one local batch and leave all evidence decisions and deduplication to literature."""
    return _parse(text, source, format, detailed=False)


def parse_items(text: str, *, source: str = "auto", format: str = "auto") -> dict:
    """Keep each original position, including skipped items, for a read-only local review."""
    from ._review import review

    return review(_parse(text, source, format, detailed=True))


def select_items(content: dict, indices: list[int]) -> dict:
    """Take a nonempty subset of a freshly parsed batch without reordering its records."""
    from ._review import select

    return select(content, indices, _MAX_RECORDS)


def _parse(text, source, format, *, detailed):
    text = _validated(text)
    if source not in _SOURCES or format not in _FORMATS:
        raise ValueError("不支持的题录来源或格式。")
    # Reserve JSON (including broken arrays) for CSL. A citation number needs
    # same-line text after its closing bracket. NoteExpress {Type}: remains tagged.
    journal = _gb_journal.detect(text)
    if format == "csl-json" or (not journal and re.match(r'^\s*(?:\[|\{\s*["}])', text)):
        if source not in {"auto", "import"} or format not in {"auto", "csl-json"}:
            raise ValueError("CSL-JSON 请使用自动识别或本地导入，不可指定其他平台或文件格式。")
        return _csl.parse(text, _MAX_RECORDS, detailed=detailed)
    if format == "wos" or _wos.detected(text):
        if source not in {"auto", "import"} or format not in {"auto", "wos"}:
            raise ValueError("WoS 纯文本请使用自动识别或本机导入，不可指定其他平台或混入其他格式。")
        batch = _wos.parse(text, _MAX_RECORDS)
        if detailed:
            return batch
        # Keep direct Python use subject to the same local safety checks as the UI.
        from ._review import review

        return review(batch)
    if format == "gb-journal" or journal:
        if source not in {"auto", "import"} or format not in {"auto", "gb-journal"} or not journal:
            raise ValueError("期刊引用文本请选本地导入，使用 [序号] 作者. 题名[J]. 刊名, 年 的写法。")
        return _gb_journal.parse(text, _MAX_RECORDS)
    kind = detect(text) if format == "auto" else format
    return _tagged_items(text, kind, source, detailed=detailed)


def parse_doi_items(text: str, *, format: str = "auto") -> dict:
    """Local DOI comparison is narrower than import. Keep unmerged positions and field conflicts."""
    from ._review import review

    text = _validated(text)
    try:
        kind = detect(text) if format == "auto" else format
    except ValueError:
        raise ValueError("未识别本机题录。请核对文件编码及 RIS、EndNote 标签或 BibTeX 格式。") from None
    if kind not in ("ris", "endnote", "bibtex"):
        raise ValueError(
            "请只用一种 RIS、EndNote 标签或 BibTeX 纯文本题录，其他格式可在导入题录中核对。"
        )
    return review(_tagged_items(text, kind, "auto", detailed=True, locate=True))


def _location_problem(fields):
    # Do not silently take the first of two incompatible scalar tags.
    for key, label in (
        ("volume", "卷"),
        ("issue", "期"),
        ("pages", "页码"),
        ("start", "首页"),
        ("end", "末页"),
        ("article", "文章号"),
    ):
        if len(set(fields.get(key, []))) > 1:
            return f"同条题录中{label}有多个值"
    journals = fields.get("journal", []) + fields.get("container", [])
    if len(set(journals or fields.get("short", []))) > 1:
        return "同条题录中有不同的刊名或载体名"
    if fields.get("author") and fields.get("alt_author") and fields["author"] != fields["alt_author"]:
        return "同条题录中的两组署名不一致"
    if fields.get("end") and not fields.get("start"):
        return "只提供了末页，不能当作首页"
    if fields.get("end") and any(c in fields["start"][0] for c in "-–—－−"):
        return "首页已包含范围，另有末页，请先核对"
    if fields.get("alt_title") and len(set(fields.get("title", []) + fields["alt_title"])) > 1:
        return "同条题录中的题名字段不一致"
    return ""


def _tagged_items(text, kind, source, *, detailed, locate=False):
    items = (
        Reader(text).blocks(locate=locate)
        if kind == "bibtex"
        else blocks(text, kind, detailed=detailed)
    )
    records, entries = [], []
    notices = {}
    total = 0
    for total, (start, end, fields) in enumerate(items, 1):
        if total > _MAX_RECORDS:
            raise ValueError("单次最多导入 500 条题录，请拆分后再试。")
        row, notice = normalize(fields, kind, source, detailed=detailed, locate=locate)
        if locate:
            # No positive eligibility may depend on matching the wording of a warning.
            # normalize() also reports missing authors; that alone is not a conflict.
            problem = _location_problem(fields)
            ambiguous = bool(row and row.pop("_ambiguous")) or bool(problem)
            if problem:
                notice = "，".join(filter(None, (notice, problem)))

        if row:
            records.append(row)
        if notice:
            notices.setdefault((bool(row), notice), []).append(total)
        if detailed:
            entries.append(
                {
                    "number": "",
                    "start_line": start,
                    "end_line": end,
                    "accepted": bool(row),
                    **({"location_problem": ambiguous} if locate else {}),
                    "warnings": [notice] if notice else [],
                }
            )
    if not records and not entries:
        raise ValueError("没有有效题录，请核对导出格式及每条的题名、期刊或其他载体、年份。")
    sources = {r["source"] for r in records}
    warnings = []
    for (retained, notice), numbers in notices.items():
        prefix = "第 " + "、".join(map(str, numbers[:8])) + " 条"
        if len(numbers) > 8:
            prefix += f"等共 {len(numbers)} 条"
        warnings.append(prefix + ("，" if retained else "已跳过，") + notice + "。")
    return {
        "records": records,
        **({"entries": entries} if detailed else {}),
        "warnings": warnings,
        "format": kind,
        "source": next(iter(sources)) if len(sources) == 1 else "import",
        "total": total,
        "skipped": total - len(records),
    }
