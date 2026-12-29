"""WoS Core Collection Plain Text, a bounded subset of journal records only.

Header and PT/ER/EF are framing. Field values outside the citation allowlist
(including CR and every continuation of CR) never enter a bibliographic row.
"""

from __future__ import annotations

import io
import re
import unicodedata
from collections import defaultdict

from ._normalize import _HAN, _TRUNCATED, _clean, _doi, _issns, normalize
from ._tagged import _NON_CITATION

# Reserve even damaged blocks for this parser. AU, IS and VL can otherwise be
# mistaken for RefWorks. Do not claim valid RIS tags such as "PT  - ...".
_MARKER = re.compile(
    r"^(?:FN[ \t]+(?:Clarivate|Thomson|ISI|Web of Science)\b|VR +1\.0 *$|"
    r"PT +[A-Z] *$|PT\t(?:AU|AF|TI|[A-Z]\t)|EF *$)",
    re.MULTILINE,
)
_HEADER = re.compile(
    r"FN (?:(?:(?:Clarivate(?: Analytics)?|Thomson Reuters) )?Web of Science"
    r"(?: Core Collection)?|Thomson Reuters Web of Knowledge|ISI Export Format)",
    re.IGNORECASE,
)
_TAG = re.compile(r"([A-Z][A-Z0-9])(?: +(.*))?")
_KEEP = frozenset(
    ["TI", "SO", "AU", "AF", "DT", "PY", "DI", "SN", "EI", "LA", "VL", "IS", "BP", "EP", "AR"]
)
# Only presence matters. Do not hold any of these strings in the record.
_FLAGS = frozenset(
    ["EA", "EY", "PD", "CA", "GP", "BA", "BF", "CT", "CY", "CL", "SP", "HO", "MA", "SU", "SI", "PN"]
)
_PRIVATE = re.compile(
    r"^(?:FN|VR|PT|ER|EF|CR|C1|C2|C3|EM|RP|PA|AB|UT|OI|RI|FX|FU|DI|WE|WC|TC|Z9|"
    r"N1|N2|L1|L2|UR|AN|SC|DE|DA|AU|AF|TI|SO|DT|PY|SN|EI|AR|VL|BP|EP)(?:\s|$)"
)
_GROUP = re.compile(
    r"\b(?:collaboration|collaborators|consortium|committee|anonymous|group|team|university|"
    r"institute|laboratories|laboratory|academy|society|association|centre|center)\b"
    r"|大学|研究院|研究所|实验室|委员会|学会|协会|课题组|研究组|协作组|合作组|佚名|匿名",
    re.IGNORECASE,
)
_POSITION = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.+-]{0,63}")
_PAGE = re.compile(r"[A-Za-z]{0,3}[0-9]{1,24}[A-Za-z]?")
_ISSN = re.compile(r"[0-9]{4}-?[0-9]{3}[Xx0-9]")


def detected(text):
    return bool(_MARKER.search(text))


def _blocks(text, limit):
    """Fail the entire batch on ambiguous boundaries, never return a prefix."""
    state = "FN"
    start = count = saved_lines = 0
    fields = defaultdict(list)
    previous = ""
    for line_no, raw in enumerate(io.StringIO(text), 1):
        if "\t" in raw:
            raise ValueError(f"第 {line_no} 行有制表符。请从 Web of Science 导出纯文本 Plain Text。")
        line = raw.rstrip(" \n")
        if not line:
            previous = ""
            continue
        if state == "FN":
            if not _HEADER.fullmatch(" ".join(line.split())):
                raise ValueError(f"第 {line_no} 行缺少可识别的 Web of Science 纯文本 FN 文件头。")
            state = "VR"
        elif state == "VR":
            if not re.fullmatch(r"VR +1\.0", line):
                raise ValueError(f"第 {line_no} 行应为 VR 1.0，请核对导出版本。")
            state = "PT"
        elif state == "EOF":
            raise ValueError(f"第 {line_no} 行在 EF 之后，不能拼接文件或夹带其他格式。")
        elif state == "PT":
            if line == "EF" and count:
                state = "EOF"
                continue
            if not re.fullmatch(r"PT +[A-Z]", line):
                raise ValueError(f"第 {line_no} 行应为 PT 记录起点或末尾 EF，请检查缺项和混合格式。")
            count += 1
            if count > limit:
                raise ValueError(f"单次最多导入 {limit} 条题录，请拆分后再试。")
            start, previous, saved_lines = line_no, "", 0
            fields = defaultdict(list)
            fields["PT"].append(line[-1])
            state = "ER"
        elif line == "ER":
            yield start, line_no, fields
            state = "PT"
        elif line.startswith("   "):
            if not previous:
                raise ValueError(f"第 {line_no} 行续行没有对应字段，请核对缩进。")
            if previous in _KEEP:
                value = line.strip()
                if _PRIVATE.match(value) or _NON_CITATION.match(value):
                    raise ValueError(f"第 {line_no} 行疑似字段错位，不能把它并入上一字段。")
                saved_lines += 1
                fields[previous][-1].append(value)
        else:
            tag = _TAG.fullmatch(line)
            if (
                not tag
                or tag[1] in {"FN", "VR", "PT", "ER", "EF", "TY", "RT"}
                or line[2:].startswith("  - ")
            ):
                raise ValueError(f"第 {line_no} 行标记或缩进异常，请核对 PT、ER 和三空格续行。")
            previous = tag[1]
            if previous in _KEEP:
                saved_lines += 1
                fields[previous].append([(tag[2] or "").strip()])
            elif previous in _FLAGS:
                fields[previous] = True
        if saved_lines > 2048:
            raise ValueError(f"第 {start} 行起题录字段和续行超过 2,048 行，请检查记录分隔。")
    if state != "EOF":
        missing = {"ER": "ER 和 EF", "PT": "EF" if count else "PT", "VR": "VR", "FN": "FN"}
        raise ValueError(f"WoS 纯文本不完整，缺少 {missing[state]}，请重新导出完整文件。")


def _join(parts):
    """Soft wraps in an unspaced Han phrase should not insert new word breaks."""
    words = []
    for part in parts:
        if part:
            if words and not re.fullmatch(rf"[{_HAN}]{{2}}", words[-1][-1] + part[0]):
                words.append(" ")
            words.append(part)
    return _clean("".join(words))


def _name_key(text):
    return "".join(c for c in unicodedata.normalize("NFKD", text.casefold()) if c.isalnum())


def _aligned(au, af):
    # No surname dictionary and no matching across positions. Validate every
    # printed initial when the abbreviated form uses "family, initials".
    if au.casefold() == af.casefold():
        return True
    a, sep, initials = au.partition(",")
    b, _, given = af.partition(",")
    if not sep or not _name_key(a) or _name_key(a) != _name_key(b):
        return False
    firsts = "".join(word[0] for word in re.split(r"[-.\s]+", given) if word)
    short = _name_key(initials)
    return bool(short and short in {_name_key(firsts), _name_key(given)})


def _authors(fields, notes):
    def byline(tag):
        names = [_clean(n) for lines in fields[tag] for n in lines]
        if len(names) > 500 or any(len(n) > 600 for n in names):
            raise ValueError("AU 或 AF 署名数量超过 500 或单名超过 600 字符")
        return names

    au, af = byline("AU"), byline("AF")
    if any(_GROUP.search(n) for n in (*au, *af)):
        raise ValueError("疑含机构、团体或匿名署名，不按个人作者导入")
    if any(re.search(r"[;；、]|\s+and\s+", n, re.IGNORECASE) for n in (*au, *af)):
        raise ValueError("同一署名行可能包含多位作者，无法确定姓名边界")
    if not any(au):
        if af:
            notes.append("未提供 AU，按 AF 打印顺序保留，请核对署名")
        return af, False
    if (
        af
        and all(af)
        and len(af) == len(au)
        and all(_aligned(a, b) for a, b in zip(au, af, strict=True))
    ):
        if len(au) != len({_name_key(n) for n in au}) and au != af:
            notes.append("AU 有重复缩写，保留 AF 原序，请对照原刊核实同姓作者")
        return af, False
    if af:
        notes.append("AF 全名不齐或与 AU 顺序无法逐一核对，仅按 AU 保留，不拼接")
    else:
        notes.append("仅有 AU，按原序保留，姓名可能缩写")
    # A longer full-name list signals that AU itself may be missing authors.
    return au, len(af) > len(au) or any(_TRUNCATED.search(n) for n in af)


def _identifiers(fields, notes):
    ids = {_doi(v) for values in fields["DI"] for v in values}
    if len(ids - {""}) > 1:
        raise ValueError("DI 有多个不同的 DOI，身份冲突")
    if "" in ids:
        notes.append("DOI 格式无效，已忽略")
        ids.clear()
    codes = {}
    for tag, name in (("SN", "print_issn"), ("EI", "electronic_issn")):
        values = [v for lines in fields[tag] for v in lines]
        valid = [v for v in values if _ISSN.fullmatch(v) and v.replace("-", "") != "00000000"]
        errors = set()
        numbers = _issns(valid, errors)
        if len(numbers) > 1:
            raise ValueError(f"{tag} 有不同刊号，无法确定来源期刊")
        if errors or len(valid) != len(values):
            notes.append(f"{tag} 刊号无效，已忽略该项")
            numbers.clear()
        codes[name] = next(iter(numbers), "")
    if codes["print_issn"] and codes["print_issn"] == codes["electronic_issn"]:
        notes.append("SN 与 EI 为同一刊号，仅记一次")
    return list(ids), codes


def _row(fields, notes):
    if fields["PT"] != ["J"]:
        raise ValueError("仅支持 PT J 期刊，不导入书籍、系列或其他出版物")
    if any(k in fields for k in ("CA", "GP", "BA", "BF")):
        raise ValueError("团体、机构或书籍作者未按个人作者导入")
    if any(k in fields for k in ("CT", "CY", "CL", "SP", "HO", "MA")):
        raise ValueError("含会议信息或会议摘要，不按普通期刊论文导入")

    def one(tag):
        values = fields[tag]
        if not values:
            return ""
        if tag not in ("TI", "SO", "DT") and any(len(lines) > 1 for lines in values):
            raise ValueError(f"{tag} 续行不明确")
        unique = {_join(parts) for parts in values}
        if len(unique) != 1:
            raise ValueError(f"{tag} 字段重复且内容冲突")
        return unique.pop()

    dt = [value.strip().casefold() for value in one("DT").split(";")]
    if not dt[0]:
        raise ValueError("缺少成果类型 DT，请选择全记录导出")
    if dt[0] not in ("article", "review") or dt[1:] not in ([], ["early access"]):
        raise ValueError("DT 仅支持 Article 或 Review，不接收会议混合类型、更正等记录")
    early = len(dt) > 1 or "EA" in fields or "EY" in fields
    year = one("PY")
    if not re.fullmatch(r"[12][0-9]{3}", year):
        raise ValueError("缺少有效四位出版年 PY，不从 Early Access、PD 或导出日期推定")
    if early:
        notes.append("含 Early Access，按 PY 记年，卷期页和最终出版时间请核对原刊")
    if "PD" in fields:
        notes.append("只保留 PY 年，不由 PD 推定出版月日")
    names, incomplete = _authors(fields, notes)
    if not all(names) or any(_TRUNCATED.search(n) for n in names):
        incomplete = True
        names = [n for n in names if n and not _TRUNCATED.fullmatch(n)]
    doi, codes = _identifiers(fields, notes)
    if len(names) != len(set(names)):
        notes.append("存在同名或缩写相同的作者，保留打印顺序和人数，请核对原刊")
    raw = {
        "title": [one("TI")],
        "journal": [one("SO")],
        "type": [dt[0]],
        "year": [year],
        "language": [one("LA")],
        "author": names,
        "doi": doi,
        "issn": list(codes.values()),
    }
    for tag, key in (("VL", "volume"), ("IS", "issue"), ("AR", "article")):
        value = one(tag)
        if value and (not _POSITION.fullmatch(value) or not re.search("[0-9]", value)):
            notes.append(f"{tag} 写法不明确，已留空")
        else:
            raw[key] = [value]
    if any(k in fields for k in ("SU", "SI", "PN")):
        notes.append("增刊、专刊或分册标记未并入卷期，请核对原刊")
    start, end = one("BP"), one("EP")
    if (
        (end and not start)
        or any(v and not _PAGE.fullmatch(v) for v in (start, end))
        or (start.isdecimal() and end.isdecimal() and int(end) < int(start))
    ):
        notes.append("BP / EP 页码范围不明确，未采用")
    elif start:
        raw["pages"] = [start if not end or start == end else f"{start}-{end}"]
    row, problem = normalize(raw, "wos", "import", detailed=True)
    if not row:
        raise ValueError(problem)
    if problem:
        notes.append(problem)
    if incomplete:
        row["metadata_incomplete"] = True
        if "authors" not in row["missing_fields"]:
            row["missing_fields"].append("authors")
    if not row["issns"]:
        notes.append("未提供有效的 SN 或 EI 刊号")
    if not row["issue"] or not row["volume"]:
        notes.append("卷或期未提供完整，请核对原刊")
    if not row["pages"] and not row["article_number"]:
        notes.append("缺少页码和文章号")
    row.update(codes)
    return row


def parse(text, limit):
    rows, entries = [], []
    for start, end, fields in _blocks(text, limit):
        notes = []
        try:
            row = _row(fields, notes)
        except ValueError as exc:
            notes = [str(exc)]
            row = None
        if row:
            rows.append(row)
        entries.append(
            {
                "number": "",
                "start_line": start,
                "end_line": end,
                "accepted": bool(row),
                "warnings": notes,
            }
        )
    return {
        "records": rows,
        "entries": entries,
        "format": "wos",
        "source": "import",
        "total": len(entries),
        "skipped": len(entries) - len(rows),
    }
