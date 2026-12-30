"""Compare a single saved citation with literal file records. No merging or retrieval."""

from __future__ import annotations

import re
import unicodedata
from collections import Counter, defaultdict
from hashlib import sha256
from urllib.parse import quote

from .. import bibliography
from ..cnjournals._catalog import catalog, edition_matches
from ..curation._fields import plain
from . import doi
from .doi_finder import _check, _checks
from .journal import journal_code

_FIELDS = ("title", "journal", "date", "volume", "issue", "pages", "article_number", "authors", "issns")
_HAN = re.compile(r"[\u3400-\u9fff\uf900-\ufaff\U00020000-\U000323af]")
# Treat explicit labels in a Chinese title as literals, not interchangeable words.
_WIDTH = str.maketrans({n: n - 0xFEE0 for n in range(0xFF01, 0xFF5F)})
_MARK = re.compile(r"[a-zA-Z0-9α-ωΑ-Ω₀-₉⁰¹²³⁴⁵⁶⁷⁸⁹Ⅰ-ⅿ]+(?:\([a-zA-Z0-9Ⅰ-ⅿ]+\))?[+⁺⁻−-]?")
_PAGES = re.compile(r"([A-Za-z]*[0-9]+)(?:\s*(?:--|[-–—－−])\s*([A-Za-z]*[0-9]+))?")
_CODE = re.compile(r"[A-Za-z0-9]+(?:[.-][A-Za-z0-9]+)*")
_NOTES = [
    "按本机文本中的原序号列出，跳过项也计数。只和这条已保存题录对照，不导入或改写书目。",
    "请核对原刊作者、题名、卷期页和 DOI。字段吻合不能证明真实性、收录、分区或方法采用。",
]


def _bilingual(left, right):
    """One Han title and one Latin title. This does not establish translation equivalence."""
    if _HAN.search(right):
        left, right = right, left
    return (
        len(_HAN.findall(left)) >= 2
        and not _HAN.search(right)
        and bool(re.search("[a-zA-Z]{3}", right))
    )


def _titles(left, right):
    if not left:
        return False, "原题录缺可核对的题名。"
    if unicodedata.normalize("NFC", left) == unicodedata.normalize("NFC", right):
        return False, ""
    if not _bilingual(left, right):
        return False, "题名不一致，请核对大小写、化学式、配位标记和编号（CO 与 Co 不同）。"
    zh, en = (left, right) if _HAN.search(left) else (right, left)
    labels = Counter(_MARK.findall(zh.translate(_WIDTH)))
    # Require each explicit marker with its own boundaries and multiplicity. Do not fold
    # oxidation states, subscripts or charges, even though the titles use different scripts.
    english = Counter(_MARK.findall(en.translate(_WIDTH)))
    if any(english[m] != count for m, count in labels.items()):
        return False, "两种文字的化学式、字母标记或编号不能逐一对上，不能按译名认定。"
    return True, ""


def _codes(ref, original):
    source = ref.get("issns") or []
    if not isinstance(source, list) or len(source) > 12:
        raise ValueError("原题录刊号异常，请按原刊手动校补。")
    codes = [*source, original["issn"]]
    return list(dict.fromkeys(journal_code(v) for v in codes if v))


def _journal(lookup, original, codes, item, check):
    left, right = original["journal"], item["journal"]
    if not left:
        return "原条目缺少可核对的刊名。"
    shared = set(codes).intersection(item["issns"])
    if codes and item["issns"] and not shared:
        return "ISSN 不一致，请核查纸本、电子版及是否为同一期刊。"
    a, b = (lookup.get(s.casefold()) for s in (left, right))
    for entry in (a, b):
        if entry and (
            not edition_matches(entry["issn"], int(item["date"][:4]))
            or any(ids and set(ids).isdisjoint(entry["issns"]) for ids in (codes, item["issns"]))
        ):
            return "本机目录中的刊名与刊号或出版年份不符，请核对版本。"
    if left.casefold() == right.casefold():
        return ""
    if a and a is b:
        check.update(status="partial", note="中英文刊名见同一本机期刊目录条目，仍须核对当年的刊名。")
    elif shared and _bilingual(left, right):
        check.update(status="partial", note="刊名文字不同，仅刊号有交集，请按原刊核实。")
    else:
        return "刊名有别，缺少可独立核对的同刊依据。"
    return ""


def _pages(raw):
    m = _PAGES.fullmatch(raw)
    if not m:
        return None
    if m[2] and m[1].isdigit() and m[2].isdigit() and int(m[2]) < int(m[1]):
        return None
    return m.groups()


def _locations(left, right, checks):
    problems = []
    if checks[3]["status"] not in ("same", "partial"):
        problems.append("出版年份或日期不符。")
    if not (_CODE.fullmatch(left["volume"]) and left["volume"] == right["volume"]):
        problems.append("卷号缺失、格式不明或不一致。")
    if checks[5]["status"] == "different":
        problems.append("期号不同。")
    page = False
    if left["pages"] and right["pages"]:
        a, b = _pages(left["pages"]), _pages(right["pages"])
        if not a or not b or a[0] != b[0] or a[1] and b[1] and a[1] != b[1]:
            problems.append("首页或页码范围不一致，不能只取一个相同数字。")
        else:
            page = True
            if checks[6]["status"] != "same":
                checks[6].update(status="partial", note="仅首页一致或连接符不同，保留原条目的页码。")
    if checks[7]["status"] == "different":
        problems.append("文章号不同。")
    article = left["article_number"]
    if (
        not page
        and checks[6]["status"] == "missing"
        and not (
            article == right["article_number"]
            and _CODE.fullmatch(article)
            and re.search("[0-9]", article)
        )
    ):
        problems.append("缺少共同首页或文章号，不能把页码与文章号自动互换。")
    return problems


def _distinct_scripts(a, b):
    # Names may have initials or very short romanizations. They provide no identity evidence.
    if _HAN.search(b):
        a, b = b, a
    return bool(_HAN.search(a) and not _HAN.search(b) and re.search("[a-zA-Z]", b))


def _authors(names):
    printed = " / ".join(names)
    if len(printed.encode("utf-16-le")) > 8192:
        raise ValueError("署名超出本机对照范围，请按原刊手动校补。")
    return printed


def _safe_row(row):
    if len(row["authors"]) > 100:
        return "作者超过 100 人，请按原刊手工核对。"
    if row["document_type"] not in ("journal-article", "review"):
        return "未明确为受支持的期刊论文。"
    if not doi._normalize(row["doi"]):
        return "无可安全核对的 DOI。"
    try:
        for key in ("title", "journal", "volume", "issue", "pages", "article_number"):
            plain(row[key], required=key in ("title", "journal"))
        for code in row["issns"]:
            journal_code(code)
        for name in row["authors"]:
            plain(name, required=True)
        _authors(row["authors"])
    except ValueError:
        return "题录、刊号或署名含不支持的内容或超限，请按原刊逐项核对。"
    return ""


def _compare(item, original, codes, lookup, problems):
    checks = _checks({"issns": codes}, original, item)
    authors = _check(
        "作者",
        _authors(original["authors"]),
        _authors(item["authors"]),
        "请按原刊核对姓名、顺序、译写与完整性。",
    )
    checks.extend([authors, _check("DOI", "", item["doi"])])
    checks[-1]["note"] = "原条目 DOI 为空，文件只提供候选，须核回原刊。"
    translation, conflict = _titles(original["title"], item["title"])
    if conflict:
        problems.append(conflict)
    if translation:
        checks[0]["note"] = (
            "题名文字不同，程序不翻译也不认定等价。请另行核对原刊的两种题名，确认它们指向同一篇。"
        )
    if error := _journal(lookup, original, codes, item, checks[1]):
        problems.append(error)
    problems.extend(_locations(original, item, checks))
    a, b = original["authors"], item["authors"]
    if a and b and a != b:
        # Identity must not depend on the separator used to render the byline.
        if authors["status"] == "same":
            authors.update(status="different", note="署名分隔方式不同，请按原刊核对作者人数与次序。")
        if len(a) != len(b) or any(
            x != y and not _distinct_scripts(x, y) for x, y in zip(a, b, strict=True)
        ):
            problems.append("作者名单或顺序有差异，请按原刊手工核实。")
        else:
            item["warnings"].append("中外文署名写法不同，程序未认定同一作者，请逐人核对。")
    item.update(checks=checks, requires_translation=translation)


def _inconsistent(rows):
    """Conservative across duplicate identifiers. Missing fields are not conflicting values."""
    for key in ("title", "journal", "volume", "issue", "article_number"):
        if len({r[key] for r in rows if r[key]}) > 1:
            return True
    longest = max((r["date"] for r in rows), key=len)
    pages = [_pages(r["pages"]) for r in rows if r["pages"]]
    codes = [set(r["issns"]) for r in rows if r["issns"]]
    return bool(
        any(not longest.startswith(r["date"]) for r in rows)
        or len({tuple(r["authors"]) for r in rows if r["authors"]}) > 1
        or codes
        and not set.intersection(*codes)
        or None in pages
        or len({p[0] for p in pages}) > 1
        or len({p[1] for p in pages if p[1]}) > 1
    )


def results(text, fmt, ref, original, existing):
    if original["document_type"] not in ("journal-article", "review"):
        raise ValueError("本机对照只支持已保存的期刊条目，请核对原类型。")
    batch = bibliography.parse_doi_items(text, format=fmt)
    codes = _codes(ref, original)
    lookup = {s.casefold(): j for j in catalog() for s in (j["name"], j["english_name"])}
    items, skipped = [], []
    by_doi, by_title, issues = defaultdict(list), defaultdict(set), defaultdict(list)
    rows = iter(batch["records"])
    for entry in batch["entries"]:
        position = entry["index"]
        where = {"position": position, "start_line": entry["start_line"], "end_line": entry["end_line"]}
        warnings = entry["warnings"].copy()
        if not entry["accepted"]:
            skipped.append({**where, "reason": "。".join(warnings) or "题录字段不全。"})
            continue
        row = next(rows)
        if reason := _safe_row(row):
            skipped.append({**where, "reason": "。".join([reason, *warnings])})
            continue
        identifier = doi._normalize(row["doi"])
        item = {
            **where,
            **{k: row[k] for k in _FIELDS},
            "doi": identifier,
            "url": "https://doi.org/" + quote(identifier, safe="/"),
            "warnings": warnings,
        }
        problems = issues[position]
        if entry["location_problem"]:
            problems.append("原文件中的字段有冲突或无法完整定位，请核对警告。")
        _compare(item, original, codes, lookup, problems)
        items.append(item)
        by_doi[identifier].append(item)
        by_title[item["title"]].add(identifier)
    inconsistent = {
        k
        for k, rows in by_doi.items()
        if len(rows) > 1 and (_inconsistent(rows) or any(issues[r["position"]] for r in rows))
    }
    competing = {r["doi"] for r in items if not issues[r["position"]]}
    for item in items:
        identifier = item["doi"]
        problems = issues[item["position"]]
        if len(by_title[item["title"]]) > 1:
            item["warnings"].append("同题名有多个 DOI，请分开核对刊年、卷期和位置。")
        if len(by_doi[identifier]) > 1:
            item["warnings"].append(f"本批同一 DOI 出现 {len(by_doi[identifier])} 次，按原位置保留。")
        if identifier in inconsistent:
            problems.append("同一 DOI 的多条记录字段冲突。")
        if identifier in existing:
            problems.append("本项目已有相同 DOI，请核对已有题录。")
        if len(competing) > 1 and identifier in competing:
            problems.append("同一定位仍有多个可能 DOI，不能代选，请回原刊手动校补。")
        item.update(
            can_apply=not problems,
            blocked_reason="".join(problems),
            requires_translation=item["requires_translation"] and not problems,
        )
    notes = list(_NOTES)
    if not any(row["can_apply"] for row in items):
        notes.insert(0, "本次没有可带入的 DOI。可核对原刊后手动校补，或重新选择文件。")
    return {
        "reference_id": ref["id"],
        "provider": "local",
        "format": batch["format"],
        "source_sha256": sha256(text.encode()).hexdigest(),
        "returned": batch["total"],
        "items": items,
        "skipped": skipped,
        "notes": notes,
    }
