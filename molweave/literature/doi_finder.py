"""One explicit Crossref bibliographic search. No ranking, identity merge or project writes."""

from __future__ import annotations

import re
import unicodedata
from datetime import date
from urllib.parse import quote

from ..curation._fields import plain
from . import doi, online, updates
from .journal import article_issns, journal_code
from .matching import preserve_exponents
from .query import _private_text, _structures

LIMIT = 5
_SELECT = (
    "DOI,type,title,container-title,ISSN,issued,volume,issue,page,article-number,update-to,updated-by"
)
_TOKEN = re.compile(r"[A-Za-z0-9]+(?:[.-][A-Za-z0-9]+)*")
_PAGE = re.compile(r"([A-Za-z]*[0-9]+)\s*[-–—－−]\s*[A-Za-z]*[0-9]+")
_SUB = re.compile(r"<(?:jats:)?sub>([0-9]{1,8})</(?:jats:)?sub>", re.IGNORECASE)
_LOWER = str.maketrans("0123456789", "₀₁₂₃₄₅₆₇₈₉")


def _title(value, project):
    title = plain(value, required=True, limit=500)
    normalized = unicodedata.normalize("NFKC", title)
    if (
        len(title) < 2
        or not any(c.isalpha() for c in title)
        or re.search(r"[@<>\\`{}|&#=]|\.\.|//|%[0-9a-fA-F]{2}", normalized)
        or _private_text(title, normalized, _structures(project))
        or re.search(
            r"(?i)(?:摘要|正文|备注|笔记|账号|口令|密钥|abstract|notes?|password|token)\s*:", normalized
        )
    ):
        raise ValueError("请仅输入一篇公开题名（2–500 字），不要粘贴网址、结构、备注、正文或凭据。")
    return title


def _part(value, project):
    text = plain(value, required=True, limit=32)
    if (
        not _TOKEN.fullmatch(text)
        or _private_text(text, text, _structures(project))
        or re.search(r"(?i)(?:token|secret|passwd|(?:\.[a-z]{2,})$)", text)
    ):
        raise ValueError("卷、首页或文章号请各填一个简短编号，用半角字母或数字，可含内部点或连字符。")
    return text


def preview(project, ref_id, query):
    """The actual request parameters double as the disclosure. No inferred or hidden terms."""
    params = {"rows": str(LIMIT), "select": _SELECT}
    if query["mode"] == "title":
        params["query.bibliographic"] = _title(query["title"], project)
    else:
        code = journal_code(query["issn"].strip())
        year = query["year"].strip()
        if not re.fullmatch(r"[12][0-9]{3}", year):
            raise ValueError("请按原刊填写四位出版年份。")
        volume = _part(query["volume"], project)
        locator = _part(query["locator"], project)
        if _PAGE.fullmatch(locator) or not any(c.isdigit() for c in locator):
            raise ValueError("请只填首页或带数字的文章号，例如 52–61 填 52。原题录仍保留完整页码。")
        params.update({"query.bibliographic": f"{year} {volume} {locator}", "filter": f"issn:{code}"})
    return {
        "reference_id": ref_id,
        "provider": "Crossref",
        "endpoint": online.endpoint("crossref"),
        "params": params,
    }


def _items(response):
    if (
        not isinstance(response, dict)
        or response.get("status") != "ok"
        or response.get("message-type") != "work-list"
        or not isinstance(message := response.get("message"), dict)
        or not isinstance(items := message.get("items"), list)
        or len(items) > LIMIT
        or type(total := message.get("total-results")) is not int
        or total < len(items)
        or (total > 0 and not items)
    ):
        raise ValueError("无法核对 Crossref 返回清单。")
    online._check_page_echo(message, "items-per-page", LIMIT)
    online._check_page_echo(message.get("query", {}), "start-index", 0)
    return items


def _text(raw, *, limit=128):
    if not isinstance(raw, str) or len(raw) > limit:
        return ""
    try:
        return plain(raw, limit=limit)
    except ValueError:
        return ""


def _printed(values):
    """Use published wording, never compose a title from other fields or strip a formula suffix."""
    if not isinstance(values, list) or not 1 <= len(values) <= 8:
        return ""
    text = []
    for value in values:
        if not isinstance(value, str) or len(value) > 2000:
            return ""
        value = _SUB.sub(lambda m: m[1].translate(_LOWER), preserve_exponents(value))
        if not (value := _text(value, limit=2000)):
            return ""
        text.append(value)
    return _text(" / ".join(text), limit=2000)


def _issued(raw):
    # issued is publication metadata. Neither the deposit nor indexing date is a substitute.
    parts = raw.get("date-parts") if isinstance(raw, dict) else None
    if not isinstance(parts, list) or len(parts) != 1 or not isinstance(parts[0], list):
        return ""
    values = parts[0]
    if (
        not 1 <= len(values) <= 3
        or any(type(v) is not int for v in values)
        or not 1000 <= values[0] <= 2999
    ):
        return ""
    try:
        return date(*(values + [1] * (3 - len(values)))).isoformat()[: 4 + 3 * (len(values) - 1)]
    except (ValueError, OverflowError, TypeError):
        return ""


def _check(label, left, right, note="", *, partial=False):
    if not (left and right):
        status = "missing"
        note = "原条目或返回值缺失、格式不可用，须核对原刊。"
    elif left == right:
        status = "same"
        note = "字段字面相同，不能单独确认身份。"
    elif partial:
        status = "partial"
    else:
        status = "different"
        note = note or "两边不同，请核对原刊。"
    return {"label": label, "original": left, "candidate": right, "status": status, "note": note}


def _checks(source, original, item):
    printed, found = original["date"], item["date"]
    year_match = min(len(printed), len(found)) >= 4 and (
        printed.startswith(found) or found.startswith(printed)
    )
    codes = list(
        dict.fromkeys([*article_issns("crossref", {"ISSN": source.get("issns")}), original["issn"]])
    )
    codes = [code for code in codes if code]
    page = _PAGE.fullmatch(original["pages"])
    starts = bool(page and page[1] == item["pages"])
    return [
        _check(
            "题名", original["title"], item["title"], "请对照中英文原题与大小写，CO 和 Co 不能混同。"
        ),
        _check("刊名", original["journal"], item["journal"], "刊名、译名或缩写有别，核对原刊和 ISSN。"),
        _check(
            "ISSN",
            " / ".join(codes),
            " / ".join(item["issns"]),
            "仅部分刊号相同，核对印刷版和电子版。"
            if set(codes).intersection(item["issns"])
            else "刊号不一致，不能按同刊认定。",
            partial=bool(set(codes).intersection(item["issns"])),
        ),
        _check(
            "出版日期",
            printed,
            found,
            "日期精度不同，不能补齐月日。"
            if year_match
            else "出版年份或日期不一致，请核实卷期和上线时间。",
            partial=year_match,
        ),
        _check("卷", original["volume"], item["volume"]),
        _check("期", original["issue"], item["issue"]),
        _check(
            "页码",
            original["pages"],
            item["pages"],
            "仅首页相同，不覆盖原刊完整页码。" if starts else "页码不一致，请核对范围及是否为文章号。",
            partial=starts,
        ),
        _check("文章号", original["article_number"], item["article_number"]),
    ]


def _project(raw, code, position):
    if not isinstance(raw, dict) or raw.get("type") != "journal-article":
        return "不是可核对的期刊论文。"
    identifier = doi._normalize(raw.get("DOI"))
    if not identifier:
        return "未提供可安全核对的 DOI。"
    listing = raw.get("ISSN")
    codes = article_issns("crossref", raw) if isinstance(listing, list) and len(listing) <= 12 else []
    if code and code not in codes:
        if not listing:
            return "返回条目缺少 ISSN，不能确认来自限定的期刊。"
        if not codes:
            return "返回的 ISSN 列表或校验位异常，无法核对。"
        return f"返回 ISSN {' / '.join(codes)}，未列出限定的 {code}。"
    return {
        "position": position,
        "doi": identifier,
        "url": "https://doi.org/" + quote(identifier, safe="/"),
        "title": _printed(raw.get("title")),
        "journal": _printed(raw.get("container-title")),
        "issns": codes,
        "date": _issued(raw.get("issued")),
        "volume": _text(raw.get("volume"), limit=96),
        "issue": _text(raw.get("issue"), limit=96),
        "pages": _text(raw.get("page")),
        "article_number": _text(raw.get("article-number")),
    }


def results(response, view, source, original, existing):
    """Preserve positions and missing evidence. An eligible DOI is never a verified match."""
    code = view["params"].get("filter", "").removeprefix("issn:")
    rows = _items(response)
    flags = updates.collect(rows)
    items, skipped = [], []
    for pos, raw in enumerate(rows, 1):
        item = _project(raw, code, pos)
        if isinstance(item, str):
            skipped.append({"position": pos, "reason": item})
        elif updates.blocked(flag := flags.get(item["doi"], "none")):
            skipped.append({"position": pos, "reason": updates.rejection(flag)})
        else:
            items.append(item)
    for item in items:
        checks = _checks(source, original, item)
        warnings = [updates.NOTE] if item["doi"] in flags else []
        if item["title"] and any(
            other["title"] == item["title"] and other["doi"] != item["doi"] for other in items
        ):
            warnings.append("同题名对应多个 DOI，请逐一核查原刊。")
        if any(other is not item and other["doi"] == item["doi"] for other in items):
            warnings.append("本次多处返回同一 DOI，请核对各位置的原始字段。")
        if code:
            year, volume, locator = view["params"]["query.bibliographic"].split()
            if item["date"] and item["date"][:4] != year:
                warnings.append("返回年份与本次单刊查询不同，请核对在线与正式出版日期。")
            if item["volume"] and item["volume"] != volume:
                warnings.append("返回卷号与本次单刊查询不同。")
            page = _PAGE.fullmatch(item["pages"])
            if locator not in (page[1] if page else item["pages"], item["article_number"]):
                warnings.append("返回页码或文章号无法与查找用的首页或文章号直接对应。")
        if any(c["status"] == "different" for c in checks):
            warnings.append("有字段不同，请先核对原刊。")
        if item["pages"] and _TOKEN.fullmatch(item["pages"]) and not item["article_number"]:
            warnings.append("返回的单个页值可能仅是首页或文章号，保留原刊完整页码。")
        if not item["title"]:
            warnings.append("缺少可读题名，不能仅凭卷页或排序确认。")
        reason = "本项目已有相同 DOI，请核对现有题录。" if item["doi"] in existing else ""
        item.update(checks=checks, warnings=warnings, can_apply=not reason, blocked_reason=reason)
    notes = [
        "只列 Crossref 前五个位置的可能 DOI。顺序与字段相同都不能确认是同一篇，须回原刊核实。",
        "逐项对照以已保存原条目为准。缺失字段不补猜，结果不证明分区、收录或方法。",
    ]
    if not items:
        notes.insert(0, "没有可列出的 DOI。可手动改用另一语种的公开题名或改查单刊卷页，再次预览。")
    return {**view, "returned": len(rows), "items": items, "skipped": skipped, "notes": notes}
