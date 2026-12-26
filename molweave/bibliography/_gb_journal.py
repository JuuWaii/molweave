"""Bounded reader for common Chinese journal references, not a GB/T validator."""

from __future__ import annotations

import io
import re

from ._normalize import _HAN, normalize
from ._tagged import _FIELDS, _PATTERNS, _marker, label, table_separator

_LIMIT = 16_384
_NUMBER = re.compile(r"^[\[［【]\s*([0-9０-９]{1,6})\s*[\]］】]")
_KIND = re.compile(
    r"[\[［【]\s*([A-Za-zＡ-Ｚａ-ｚ]{1,2})(?:\s*[/／]\s*([A-Za-zＡ-Ｚａ-ｚ]{2}))?\s*[\]］】]"
)
# Fold only structural punctuation, digits and full-width Latin letters.
# Never run NFKC over scientific titles (e.g. H₂O and Fe³⁺).
_FOLD = str.maketrans(
    {**{n: n - 0xFEE0 for n in range(0xFF01, 0xFF5F)}, ord("。"): ".", ord("　"): " "}
)
_TYPES = {"J", "M", "C", "D", "N", "R", "S", "P", "A", "Z", "DB", "CP", "EB", "DS"}
_YEAR = re.compile(r",\s*([12][0-9]{3})(?=$|[\s,.:;(\[])")
_DOT = re.compile(r"[.。．]\s*")
_OMITTED = re.compile(r"(?:等人?|(?<![a-z])et\s+al\.?|\.{2,3}|…{1,2})$", re.IGNORECASE)
_UNSAFE = re.compile(
    r"[<>{}@\\]|(?:https?|ftp|file|data|javascript|mailto)\s*:|//|www\.|\]\("
    r"|(?:^|\s)(?:/|~/|\./|\.\./)\S|(?:api[ _-]?key|password|token|secret|auth)\s*[:=]"
    r"|\bbearer\s+\S|(?:sk-|gh[pousr]_)[a-z0-9_-]{10,}",
    re.IGNORECASE,
)
_LINK = re.compile(r"(?:doi\s*:|https?://|ftp://|www\.|10\.[0-9]{4,9}/)", re.IGNORECASE)
_DELIM = re.compile("[,，;；、]")
_INITIALS = re.compile(r"(?:[A-Z]\.\s*){0,4}[A-Z]")


def detect(text):
    """Do not reinterpret JSON, existing tagged formats or export tables."""
    line = text.lstrip().partition("\n")[0].rstrip()
    if match := _NUMBER.match(line):
        rest = line[match.end() :].lstrip()
        return bool(rest and rest[0] not in '"{}[],:\\')
    if not line or line[0] in '[{"@%' or _marker(line) or not any(_markers(line)):
        return False
    if table_separator(line):
        return False
    for kind, fields in _FIELDS.items():
        if (match := _PATTERNS[kind].match(line)) and match[1] in fields:
            return False
    field = re.match(r"^([^:：\t]{1,64})[:：\t]", line)
    return not (field and label(field[1]))


def _markers(text):
    for match in _KIND.finditer(text):
        typ, medium = (s.translate(_FOLD).upper() for s in match.groups(""))
        if typ in _TYPES:
            yield match, typ == "J" and medium in {"", "OL"}


def _continued(previous, line, marked, dated, has_separator):
    """A fresh marker or byline starts a new entry, even without a number."""
    if any(_markers(line)):
        if marked or dated:
            return False
        head = _KIND.split(line, 1)[0]
        # Only join a wrapped title when there is an earlier author boundary.
        # A new byline or a year on a preceding unmarked entry is a hard break.
        if previous.endswith((",", "，", "、", ";", "；")):
            return not _author_end(previous)
        if not has_separator:
            return False
        if dot := _author_end(head):
            prefix = head[: dot.start()]
            return bool(
                not _DELIM.search(prefix)
                and re.search(rf"[{_HAN}]", prefix)
                and re.search("[A-Za-z]", prefix)
            )
        return True
    if not marked or not dated:
        return True
    # After the journal and year, accept only locators / DOI continuations.
    start = line.translate(_FOLD)
    return bool(
        re.match(r"^[,;.:0-9([\-–—]|^e\d|^文章号", start, re.IGNORECASE)
        or _LINK.match(start)
        or (
            _LINK.search(previous)
            and not previous.endswith((".", "。", "．"))
            and not _author_end(line)
        )
    )


def _blocks(text):
    parts = []
    number = ""
    start = last = 0
    size = 0
    marked = dated = has_separator = False
    for i, raw in enumerate(io.StringIO(text), 1):
        line = raw.strip()
        index = _NUMBER.match(line)
        if line and (
            _marker(line) or re.search(r'"\s*:', line) or line.startswith(("{", '"', "[{", '["', "[["))
        ):
            raise ValueError(f"第 {i} 行疑似 JSON 或其他题录格式，请分开导入。")
        if parts and (
            not line
            or index
            or not number
            or size > _LIMIT
            or len(line) > _LIMIT
            or len(parts) >= 32
            or not _continued(parts[-1], line, marked, dated, has_separator)
        ):
            yield number, start, last, parts
            parts = []
            size = 0
            marked = dated = has_separator = False
        if not line:
            continue
        if not parts:
            start = i
            number = index[1].translate(_FOLD) if index else ""
            if index:
                line = line[index.end() :].lstrip()
        last = i
        size += len(line) + 1
        marked = marked or len(line) > _LIMIT or any(_markers(line))
        dated = dated or (len(line) <= _LIMIT and bool(_YEAR.search(line.translate(_FOLD))))
        has_separator = has_separator or bool(_DOT.search(line))
        parts.append(line)
    if parts:
        yield number, start, last, parts


def _join(parts):
    result = []
    for line in parts:
        if result and not re.fullmatch(rf"[{_HAN}]{{2}}", result[-1][-1:] + line[:1]):
            result.append(" ")
        result.append(line)
    return "".join(result)


def _author_end(head):
    # Only inspect bounded windows around each potential separator. Repeated
    # initials or thousands of decimal points must not trigger quadratic work.
    for dot in _DOT.finditer(head):
        if (
            dot.start()
            and head[dot.start() - 1].isdigit()
            and head[dot.end() : dot.end() + 1].isdigit()
        ):
            continue
        right = head[dot.end() : dot.end() + 12]
        if not right or _DELIM.match(right) or _DOT.match(right):
            continue
        if re.match(r"(?:et\s+al|等人?)\s*[.。．]", right, re.IGNORECASE):
            continue
        # Do not split J. Doe, SMITH J. P., or J.P. at the first initial.
        left = head[max(0, dot.start() - 128) : dot.start()]
        if right[0].isupper():
            names = _DELIM.split(left)
            if _INITIALS.fullmatch(names[-1].strip()) and (len(names) == 1 or " " in names[-2].strip()):
                continue
        if re.search(r"\b[A-Z]$", left) and re.match(r"[A-Z]\.[ ,;]", right):
            continue
        return dot
    return None


def _byline(head, notes):
    dot = _author_end(head)
    if not dot:
        if _OMITTED.search(head) or _DELIM.search(head) or head.endswith((".", "。", "．")):
            raise ValueError("作者与题名分隔不清")
        return [], head, False
    raw = head[: dot.start()].strip()
    title = head[dot.end() :].strip()
    omitted = _OMITTED.search(raw)
    if omitted:
        raw = raw[: omitted.start()].rstrip(" ,，;；、")
        notes.append("原文作者省略，须核对并补全")
    # Keep original name order. A Western comma can mean family, given.
    names = []
    for group in re.split("[;；、]", raw) if raw else []:
        tokens = [s.strip() for s in re.split("[,，]", group)]
        if len(tokens) > 1 and not all(re.fullmatch(rf"[{_HAN}· ]+", s) or " " in s for s in tokens):
            if len(tokens) % 2 or not all(
                re.fullmatch(r"(?:[A-Z]\.?[ -]?){1,5}", s) for s in tokens[1::2]
            ):
                notes.append("西文姓名逗号有歧义，作者留空待补")
                return [], title, True
            tokens = [f"{a}, {b}" for a, b in zip(tokens[::2], tokens[1::2], strict=True)]
        names.extend(tokens)
    if any(
        not name
        or len(name) > 120
        or _OMITTED.search(name)
        or not re.fullmatch(r"[^\W\d_](?:[^\W\d_]|[.,'’· -])*", name)
        for name in names
    ):
        raise ValueError("作者与题名边界不明确，请核对姓名及分隔点")
    if (
        len(names) == 1
        and not omitted
        and re.search("[A-Za-z]", raw)
        and not re.search(r"\b[A-Z]{1,3}\b", raw)
    ):
        # Two sentences with no byline can look like "Surname Name. Title".
        # Keep the whole heading when even the apparent name is uncertain.
        if any(word[0].islower() for word in raw.split()):
            notes.append("西文署名与题名分隔点不明确，暂将整段保留为待核题名，作者留空")
            return [], head, True
        notes.append("西文署名与题名按句点分隔，请对照原文核对分隔点")
    return names, title, bool(omitted)


def _doi(tail, notes):
    marker = _LINK.search(tail)
    if not marker:
        return tail, ""
    # Reuse precisely the local allowlist used by explicit DOI previews.
    from ..literature.doi import _normalize

    raw = re.sub(r"^doi\s*:\s*", "", tail[marker.start() :], count=1, flags=re.IGNORECASE)
    raw = raw.removesuffix(".").strip()
    # A DOI-looking substring inside a URL query, file or unknown annotation
    # must not become a transferable identifier.
    prefix = tail[: marker.start()]
    doi = (
        ""
        if (
            (prefix and prefix[-1] not in " .,;")
            or _UNSAFE.search(prefix)
            or re.search(r"[?=#]", prefix)
            or raw.lower().startswith("doi:")
        )
        else _normalize(raw)
    )
    if not doi or doi.endswith((".", ":", ";", "-")) or doi.count("(") != doi.count(")"):
        notes.append("链接或 DOI 不明确、格式异常或有多项，未采用")
        doi = ""
    return prefix.rstrip(" .,;"), doi


def _location(tail, fields, notes):
    tail = tail.strip().removesuffix(".").strip()
    if re.search(r"\[\d{4}-\d{2}-\d{2}\]$", tail):
        tail = tail[: tail.rfind("[")].rstrip(" .")
        notes.append("未采用在线访问日期")
    volume, _, loc = tail.partition(":")
    volume = volume.strip()
    if volume:
        match = re.fullmatch(r"(?:,\s*(?:([0-9]{1,6})\s*)?)?\(\s*([0-9]{1,5})\s*\)", volume)
        if match:
            fields["volume"] = [match[1] or ""]
            fields["issue"] = [match[2]]
        else:
            notes.append("卷期写法不明确，未分配卷期")
    else:
        notes.append("未列卷期")
    loc = loc.strip()
    if re.fullmatch(r"[A-Za-z]?[0-9]{1,9}\s*(?:--|[-–—])\s*[A-Za-z]?[0-9]{1,9}", loc):
        fields["pages"] = [loc]
    elif match := re.fullmatch(r"(?:p\.|页码)\s*([0-9]{1,9})", loc, re.IGNORECASE):
        fields["pages"] = [match[1]]
    elif match := re.fullmatch(
        r"(?:文章号|文号|article(?:\s+(?:no\.?|number))?)\s*:?\s*([a-z]{0,4}[0-9]{1,18})",
        loc,
        re.IGNORECASE | re.ASCII,
    ):
        fields["article"] = [match[1]]
    elif re.fullmatch(r"[eE][0-9]{2,12}", loc):
        fields["article"] = [loc]
    elif re.fullmatch(r"[0-9]{1,9}", loc):
        # Only this bounded literal can be shown in the local correction hint.
        # Do not turn it into a field or carry it into the persisted summary.
        notes.append("单个数字未标明页码或文章号，未采用")
        return loc
    elif loc:
        notes.append("页码或文章号不明确，未采用")
    else:
        notes.append("未列页码或文章号")
    return None


def _record(parts, notes):
    if sum(map(len, parts)) > _LIMIT:
        raise ValueError("单条超过 16,384 字符，请检查换行")
    text = " ".join(_join(parts).split())
    markers = list(_markers(text))
    if len(markers) != 1 or not markers[0][1]:
        raise ValueError("仅接收一条明确标注 [J] 或 [J/OL] 的期刊论文")
    tag = markers[0][0]
    head = text[: tag.start()].strip()
    rest = text[tag.end() :].strip().lstrip(".。．").lstrip()
    folded = rest.translate(_FOLD)
    year = _YEAR.search(folded)
    if not year:
        raise ValueError("缺少刊名后的逗号及有效四位年份")
    journal = rest[: year.start()].strip()
    if not head or not journal or not any(c.isalpha() for c in journal):
        raise ValueError("缺少题名或刊名")
    if _UNSAFE.search(head.translate(_FOLD)) or _UNSAFE.search(folded[: year.start()]):
        raise ValueError("作者、题名或刊名含链接、标记或敏感文本")
    names, title, incomplete = _byline(head, notes)
    tail, doi = _doi(folded[year.end() :].strip(), notes)
    if _YEAR.search(tail):
        raise ValueError("同一条目有多个疑似出版年，请核对分隔符")
    fields = {"title": [title], "journal": [journal], "year": [year[1]], "author": names}
    if doi:
        fields["doi"] = [doi]
    bare = _location(tail, fields, notes)
    row, message = normalize(fields, "gb-journal", "import")
    if not row:
        raise ValueError(message)
    if message:
        notes.append(message)
    if incomplete:
        row["metadata_incomplete"] = True
        if "authors" not in row["missing_fields"]:
            row["missing_fields"].append("authors")
    return row, bare


def parse(text, limit):
    records, entries, summary = [], [], {}
    for number, start, end, parts in _blocks(text):
        if len(entries) >= limit:
            raise ValueError("单次最多导入 500 条题录（含跳过项），请拆分后再试。")
        notes = []
        try:
            row, bare = _record(parts, notes)
        except ValueError as exc:
            row = bare = None
            notes = [str(exc)]
        if row:
            records.append(row)
        entries.append(
            {
                "number": number,
                "start_line": start,
                "end_line": end,
                "accepted": bool(row),
                "warnings": [
                    *notes,
                    f"请核对原刊，将「: {bare}」按实际含义改为「: 文章号 {bare}」或「: 页码 {bare}」，再预览",
                ]
                if bare
                else notes,
            }
        )
        for note in notes:
            summary.setdefault((bool(row), note), []).append(
                f"[{number}]" if number else f"第 {start} 行"
            )
    warnings = []
    for (accepted, note), labels in summary.items():
        prefix = "、".join(labels[:5]) + (f" 等 {len(labels)} 条" if len(labels) > 5 else "")
        warnings.append(prefix + ("，" if accepted else " 已跳过，") + note + "。")
    return {
        "records": records,
        "entries": entries,
        "warnings": warnings,
        "format": "gb-journal",
        "source": "import",
        "total": len(entries),
        "skipped": len(entries) - len(records),
    }
