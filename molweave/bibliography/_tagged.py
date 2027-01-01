"""Line-oriented tagged records and delimited CNKI custom-field exports."""

from __future__ import annotations

import csv
import io
import re
from collections import defaultdict

# Semantic keys distinguish full journal names, alternatives and non-journal containers.
_FIELDS = {
    "refworks": {
        "RT": "type",
        "A1": "author",
        "AU": "author",
        "T1": "title",
        "JF": "journal",
        "JO": "short",
        "T2": "container",
        "YR": "year",
        "FD": "date",
        "VO": "volume",
        "VL": "volume",
        "IS": "issue",
        "OP": "other_pages",
        "SP": "start",
        "EP": "end",
        "SN": "issn",
        "DO": "doi",
        "LK": "url",
        "UL": "url",
        "K1": "keyword",
        "CL": "class",
        "DS": "database",
        "DB": "database",
        "SF": "database",
        "LA": "language",
        "AN": "id",
        "ID": "id",
        "PB": "publisher",
    },
    "ris": {
        "TY": "type",
        "AU": "author",
        "A1": "alt_author",
        "TI": "title",
        "T1": "alt_title",
        "JF": "journal",
        "JO": "short",
        "JA": "short",
        "T2": "container",
        "J2": "short",
        "PY": "year",
        "Y1": "date",
        "DA": "date",
        "VL": "volume",
        "IS": "issue",
        "SP": "start",
        "EP": "end",
        "C7": "article",
        "SN": "issn",
        "DO": "doi",
        "UR": "url",
        "KW": "keyword",
        "DB": "database",
        "DP": "database",
        "LA": "language",
        "AN": "id",
        "ID": "id",
        "PB": "publisher",
    },
    "endnote": {
        "0": "type",
        "A": "author",
        "T": "title",
        "J": "journal",
        "B": "container",
        "D": "year",
        "8": "date",
        "V": "volume",
        "N": "issue",
        "P": "pages",
        "]": "article",
        "@": "issn",
        "R": "doi",
        "U": "url",
        "K": "keyword",
        "W": "database",
        "~": "database",
        "G": "language",
        "M": "id",
        "I": "publisher",
    },
}
_NAMES = {
    "type": "Reference Type|Type|题录类型|文献类型|类型|文献类别|来源库|SrcDatabase",
    "author": "Author|Authors|Author(s)|作者|著者|作者姓名|责任者|主要责任者",
    "title": "Title|标题|题名|篇名|文题|中文题名|论文题目|文章题名",
    "journal": "Journal|Journal Title|Periodical|刊名|期刊名|期刊名称|期刊|来源期刊|期刊全称",
    "container": "Source|Source Title|Book Title|Conference Name|会议名称|论文集名称|文献来源|来源|出处|会议录名称",
    "short": "Journal Abbreviation|Abbreviated Journal|刊名缩写",
    "publisher": "Publisher|University|Institution|School|出版单位|出版社|学位授予单位|学位单位|授予单位",
    "year": "Year|Publication Year|年|年份|年度|出版年|发表年|出版年份|发表年份|学位年度",
    "date": "PubTime|Date|Publication Date|Publish Date|发表时间|发表日期|出版日期|出版时间|日期|出版年月",
    "volume": "Volume|Vol|卷|卷号",
    "issue": "Number|Issue|No|期|期次|期号",
    "pages": "Page|Pages|页|页码|起止页码|起止页|页码范围",
    "start": "Start Page|First Page|起始页|起页",
    "end": "End Page|Last Page|终止页|止页",
    "article": "Article Number|EID|文章号|文献号",
    "issn": "ISSN|EISSN|ISBN/ISSN|ISSN/ISBN|国际标准刊号|国际标准连续出版物号|国际刊号",
    "doi": "DOI|Digital Object Identifier|数字对象标识符",
    "url": "URL|Link|网址|链接|原文链接|文献链接|网络地址",
    "keyword": "Keyword|Keywords|关键词|关键字|主题词",
    "class": "CLC|Classification|Category|Subject|中图分类号|中图分类|分类号|学科|学科分类|专业分类",
    "database": "Database|Database Provider|Database Name|Source Database|Data Source|数据库|数据库名|数据库名称|数据来源|数据提供商|来源数据库|来源平台",
    "language": "Language|Langid|语种|语言|文献语种",
    "country": "Country|Country of Publication|出版国|国别|出版国家",
    "id": "Accession Number|Record Number|ID|数据库编号|入藏号|记录号|唯一标识符",
}
_NAMES_BY_KEY = {
    word.replace(" ", "").casefold(): key for key, words in _NAMES.items() for word in words.split("|")
}


def label(name):
    """Accept both Chinese labels and bilingual forms such as Source-文献来源."""
    for part in re.split("[-－—]", name):
        key = _NAMES_BY_KEY.get("".join(part.split()).casefold())
        if key:
            return key
    return None


_PATTERNS = {
    "ris": re.compile(r"^([A-Z][A-Z0-9])\s*-\s*(.*)$"),
    "refworks": re.compile(r"^([A-Z][A-Z0-9])(?:\s+|(?=[\u3400-\u9fff\U00020000-\U000323af])|$)(.*)$"),
    "endnote": re.compile(r"^%([^\s])\s*(.*)$"),
    "noteexpress": re.compile(r"^\{([^{}]{1,64})\}\s*[:：]?\s*(.*)$"),
}
_PLAIN = re.compile(r"^([^:：\t{}]{1,64})\s*[:：\t]\s*(.*)$")
_BIB = re.compile(r"^@[A-Za-z]+\s*[{(]")
_START = {"RT": "refworks", "TY": "ris", "%0": "endnote"}
_MAX_FIELD = 16_384
_NON_CITATION = re.compile(
    r"^(?:notes?|abstract|attachments?|file|path|备注|附注|摘要|附件|路径|文件)\s*[:：]",
    re.IGNORECASE,
)
_PRIVATE_LABEL = re.compile(
    r"^(?:address(?:es)?|affiliations?|author address|e-?mail|postal|contact|private|"
    r"api[ _-]?key|password|token|secret|单位|机构|联系方式|电子邮件|邮箱|地址|作者地址|密钥)\s*[:：]",
    re.IGNORECASE,
)
_CITATION = re.compile(
    r"^[\[［【]\s*[0-9０-９]{1,6}\s*[\]］】].*?[\[［【]\s*[JMCＪＭＣ](?:[/／](?:OL|ＯＬ))?\s*[\]］】]",
    re.IGNORECASE,
)


def _marker(line):
    kind = _START.get(line[:2])
    if kind and _PATTERNS[kind].match(line):
        return kind
    if _BIB.match(line):
        return "bibtex"
    if (match := _PATTERNS["noteexpress"].match(line)) and label(match[1]) == "type":
        return "noteexpress"
    return None


def table_separator(line):
    for delimiter in ("\t", ","):
        if 2 <= line.count(delimiter) < 128:
            cells = line.split(delimiter)
            if 3 <= len(cells) <= 128:
                keys = {label(cell.strip(' "\ufeff')) for cell in cells}
                if "title" in keys and keys.intersection({"year", "date"}):
                    return delimiter
    return None


def detect(text):
    for raw in io.StringIO(text):
        line = raw.strip()
        if not line:
            continue
        if kind := _marker(line):
            return kind
        if table_separator(line):
            return "noteexpress"
        if (match := _PATTERNS["noteexpress"].match(line)) and label(match[1]):
            return "noteexpress"
        match = _PLAIN.match(line)
        if match and label(match[1]):
            return "noteexpress"
        for kind, fields in _FIELDS.items():
            if (match := _PATTERNS[kind].match(line)) and match[1] in fields:
                return kind
    raise ValueError("未识别题录格式，请使用 RefWorks、NoteExpress、RIS、EndNote 标签或 BibTeX 文本。")


def _table(stream, delimiter, offset):
    try:
        reader = csv.reader(stream, delimiter=delimiter, strict=True)
        headers = next(row for row in reader if row)
        labels = [label(h) for h in headers]
        last = reader.line_num + offset
        for row in reader:
            start, last = last + 1, reader.line_num + offset
            if not row:
                continue
            if len(row) != len(headers):
                raise ValueError("题录表格列数不一致，请检查引号及分隔符。")
            record = defaultdict(list)
            for key, cell in zip(labels, row, strict=True):
                if key and len(cell) > _MAX_FIELD:
                    raise ValueError("题录字段过长，请缩短或移除非必要字段。")
                if key and cell.strip():
                    record[key].append(cell)
            # csv.reader.line_num includes physical newlines in quoted cells.
            yield start, last, record
    except csv.Error as exc:
        raise ValueError("题录表格语法有误或单元格过长，请重新导出纯文本。") from exc


def blocks(text, kind, *, detailed=False, delivery=False):
    """Yield a physical line range and fields before any semantic validation."""
    trimmed = text.lstrip()
    offset = text.count("\n", 0, len(text) - len(trimmed))
    stream = io.StringIO(trimmed)
    if kind in ("noteexpress", "refworks"):
        separator = table_separator(stream.readline())
        stream.seek(0)
        if separator:
            yield from _table(stream, separator, offset)
            return
    fields = defaultdict(list)
    previous = None
    blank = False
    first = None
    count = 0
    start = last = 0
    for line_no, raw in enumerate(stream, offset + 1):
        line = raw.strip()
        if not line:
            blank = True
            previous = None
            continue
        if (marker := _marker(line)) and marker != kind:
            raise ValueError("题录标记与选定格式不一致，请将不同格式分别导入。")
        if detailed and (line.startswith(("[{", '{"')) or line == "[" or _CITATION.match(line)):
            raise ValueError("疑似混入 JSON 或期刊引用文本，请将不同格式分别导入。")
        match = _PATTERNS[kind].match(line)
        if match:
            code, value = match.groups()
            key = label(code) if kind == "noteexpress" else _FIELDS[kind].get(code)
        elif kind in ("noteexpress", "refworks") and (match := _PLAIN.match(line)):
            code, value = match.groups()
            key = label(code)
        else:
            # Untagged note/attachment labels occasionally follow a title with
            # indentation. Never join their contents to the public field.
            if detailed and (_NON_CITATION.match(line) or (delivery and _PRIVATE_LABEL.match(line))):
                previous = None
                if start:
                    last = line_no
                continue
            if delivery and (not raw[0].isspace() or not start):
                # A stray line must not disappear between records or enter the
                # preceding public title. Retain only the first bad line number.
                start = start or line_no
                fields.setdefault("_dirty", [str(line_no)])
                previous = None
                last = line_no
            elif previous and raw[0].isspace():
                if len(fields[previous][-1]) + len(line) >= _MAX_FIELD:
                    raise ValueError("题录续行过长，请检查换行及字段格式。")
                fields[previous][-1] += " " + line
                last = line_no
            continue
        if kind == "ris" and code == "ER":
            if delivery:
                if value or not start:
                    fields.setdefault("_dirty", [str(line_no)])
                    start = start or line_no
                fields["_closed"] = ["yes"]
            if fields or (detailed and start):
                yield start, line_no, fields
            fields = defaultdict(list)
            previous = None
            first = None
            blank = False
            count = 0
            start = 0
            continue
        has_title = "title" in fields or "alt_title" in fields
        has_date = "year" in fields or "date" in fields
        # Some custom exports omit a type tag and put the author before the title.
        new_block = blank and key == first and (detailed or (has_title and has_date))
        new_type = key == "type" and (
            "type" in fields or (has_title and (marker or blank)) or (detailed and marker)
        )
        new_title = key == "title" and "title" in fields and (blank or has_date)
        # For checking a delivery require explicit record boundaries. Never
        # split conflicting titles into two apparently independent citations.
        separate = key == "type" if delivery else new_block or new_type or new_title
        if (fields or (detailed and start)) and separate:
            yield start, last, fields
            fields = defaultdict(list)
            first = None
            count = 0
            start = 0
        blank = False
        previous = None
        if delivery and not start and key != "type":
            fields.setdefault("_dirty", [str(line_no)])
        if key or start or delivery:
            start = start or line_no
            last = line_no
        if key and value.strip():
            first = first or key
            count += 1
            if count > 2048 or len(value) > _MAX_FIELD:
                raise ValueError("单条题录字段过多或过长，请检查分隔符或字段内容。")
            fields[key].append(value.strip())
            previous = key
    if fields or (detailed and start):
        yield start, last, fields
