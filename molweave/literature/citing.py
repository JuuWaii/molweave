"""One OpenAlex DOI resolution and one approved page of incoming citation links."""

from __future__ import annotations

import re
import unicodedata
from collections import defaultdict
from datetime import date
from http.client import HTTPException
from time import monotonic

from . import _openalex as access
from . import doi as identifiers
from . import online, trace

_SOURCE = "openalex"
_SELECT = (
    "id,doi,ids,title,publication_year,publication_date,type,is_retracted,"
    "primary_location,referenced_works_count,referenced_works"
)
_CONDITIONS = ("doi", "date_from", "date_to", "page", "limit", "work_type")
_RESULT = {*_CONDITIONS, "work_id", "total", "provided", "items", "counts", "warnings"}
_FIELDS = ("work_id", "doi", "title", "journal", "date", "work_type")
_ITEM = {*_FIELDS, "index", "status", "reason"}
_ID = re.compile(r"(?:https://openalex\.org/)?(W[1-9][0-9]{0,17})")
_NOTICES = {
    "retraction",
    "retracted",
    "retracted-article",
    "withdrawal",
    "withdrawn",
    "erratum",
    "errata",
    "corrigendum",
    "correction",
    "expression-of-concern",
    "editorial-notice",
    "paratext",
}
_TYPES = _NOTICES | {
    "article",
    "review",
    "book",
    "book-chapter",
    "book-section",
    "book-series",
    "book-set",
    "component",
    "dataset",
    "dissertation",
    "editorial",
    "grant",
    "letter",
    "libguides",
    "monograph",
    "other",
    "peer-review",
    "preprint",
    "proceedings",
    "proceedings-article",
    "reference-entry",
    "reference-book",
    "report",
    "report-series",
    "standard",
    "supplementary-materials",
}
_TITLE_NOTICE = re.compile(
    r"(?i)^(?:(?:publisher|author|editorial|editor(?:'s)?)\s+)?"
    r"(?:expression of concern|notice of (?:retraction|withdrawal)|retraction|retracted|withdrawn|"
    r"withdrawal|correction|errata|addendum|editor's note|editorial notice)\b"
    r"|^(?:撤稿|撤回|撤销|撤文|更正|勘误|关注声明|编辑部声明|编者声明|发表关注声明)"
    r"|\b(?:statement of retraction|expression of concern|has been (?:retracted|withdrawn))\b"
    r"|[(\[【]\s*(?:retracted|withdrawn|已?撤稿|已?撤回|关注声明)\s*[)\]】]"
)
# Fixed public reasons double as a closed vocabulary when reading a downloaded
# report. No arbitrary provider message or instructions are copied to the page.
_VERIFIED = "参考列表明确列出原工作 {parent}，该 DOI 可带入补录。"
_PENDING = {
    "refs": "缺少可核对的参考列表，尚不能确认指向原工作。",
    "short": "参考列表可能被截断、含异常标识或条数不一致，请核对原文。",
    "flag": "撤稿状态不明确，请先核对出版记录。",
    "day": "发表日期缺失或精度不足，请核对发表日。",
    "jan": "1 月 1 日可能是仅知年份时的占位日期，所选范围未覆盖全年。",
    "type": "缺少可核对的作品类型。",
    "metadata": "题名或刊名缺失，或无法安全显示，需要核对题录。",
    "doi": "参考列表列出原工作，但没有可安全补录的 DOI。",
}
_SKIPPED = {
    "id": "工作 ID 缺失或格式无效。",
    "identity": "题录的标识或元数据互相矛盾，已排除。",
    "self": "工作 ID 或 DOI 与原工作相同，已排除原工作自身。",
    "notice": "撤稿、撤回、更正、提醒或来源存在异常，已排除。",
    "range": "发表日期在所选日期范围之外。",
    "date": "发表日期无效或与发表年份不一致。",
    "type": "作品类型与所选条件不符。",
    "absent": "返回的参考列表没有列出原工作 ID，无法确认引用关系。",
    "duplicate": "与本页先前条目的工作 ID 和元数据重复，只计首次。",
    "conflict": "同页相同工作 ID 或 DOI 对应的元数据或引用证据冲突，整组排除。",
}
_BAD = "OpenAlex 引用清单字段或统计不一致，请重新下载原件。"


class CitingUnavailable(RuntimeError):
    """A safe public explanation, never provider-supplied text."""


def _day(value):
    if type(value) is not str or not re.fullmatch(r"[12][0-9]{3}-[0-9]{2}-[0-9]{2}", value):
        return ""
    try:
        return date.fromisoformat(value).isoformat()
    except ValueError:
        return ""


def _whole(value):
    return type(value) is int and 0 <= value < 2**53


def _conditions(doi, date_from, date_to, page, limit, work_type):
    canonical = identifiers._normalize(doi)
    if not canonical:
        raise ValueError("请填写一个公开 DOI 或规范的 doi.org 链接。")
    if not (_day(date_from) and _day(date_to) and "1800-01-01" <= date_from <= date_to <= "2099-12-31"):
        raise ValueError("请按 YYYY-MM-DD 填写 1800–2099 年内的有效起止日期，开始日不晚于结束日。")
    if not (_whole(page) and 1 <= page <= 10 and _whole(limit) and 1 <= limit <= 20):
        raise ValueError("页码为 1–10 的整数，每页 1–20 条。")
    if type(work_type) is not str or work_type not in ("article", "review", "all"):
        raise ValueError("请选择论文、综述或不限类型。")
    return {
        "doi": canonical,
        "date_from": date_from,
        "date_to": date_to,
        "page": page,
        "limit": limit,
        "work_type": work_type,
    }


def _page_params(args, work_id):
    filters = (
        f"cites:{work_id},from_publication_date:{args['date_from']},"
        f"to_publication_date:{args['date_to']}"
    )
    if args["work_type"] != "all":
        filters += ",type:" + args["work_type"]
    return {
        "filter": filters,
        "sort": "publication_date:desc",
        "per_page": args["limit"],
        "page": args["page"],
        "select": _SELECT,
    }


def preview_citing(doi, *, date_from, date_to, page, limit, work_type):
    """Construct both destinations locally, before requesting any credential or consent."""
    args = _conditions(doi, date_from, date_to, page, limit, work_type)
    first = identifiers.preview_dois([args["doi"]], source=_SOURCE)["queries"][0]
    first.pop("doi")
    params = _page_params(args, "W...")
    endpoint = online.endpoint(_SOURCE)
    url = endpoint + online.query_suffix(_SOURCE, params)
    second = {
        "source": _SOURCE,
        "upstream": _SOURCE,
        "endpoint": endpoint,
        "url": url,
        "query": "GET " + url,
        "params": params,
    }
    return {
        "kind": "citing",
        "sources": [_SOURCE],
        **args,
        "queries": [first, second],
        "warnings": [
            "确认后最多请求 OpenAlex 两次。先发送这个公开 DOI 核对原工作，再以返回的工作 ID 替换 W...，仅查询指定页。",
            "按发表日期降序查找引用它的工作，含起止两日。上游索引和参考列表可能不完整，引用关系不能证明采用了方法。",
            "不会自动翻页、改用其他来源或保存题录。转入 DOI 补录后仍需单独预览并确认。",
        ],
    }


def _work_id(raw):
    match = _ID.fullmatch(raw) if type(raw) is str else None
    return match[1] if match else ""


def _notice(title, kind):
    value = unicodedata.normalize("NFKC", title).lstrip(" [【(:-—")
    return kind in _NOTICES or bool(online._notice(value) or _TITLE_NOTICE.search(value))


def _text(value, length):
    # Short scientific titles sometimes contain simple sub/superscript tags.
    # Never decode an arbitrary document or accept markup with attributes.
    if not isinstance(value, str) or len(value) > 1024:
        return ""
    text = trace._hint(re.sub(r"</?(?:sub|sup|i|b|em)>", "", value, flags=re.IGNORECASE), length)
    return text if text and trace._hint(text, length) == text else ""


def _date_conflict(work, row):
    year = work.get("publication_year")
    return bool(
        (work.get("publication_date") is not None and not row["date"])
        or (
            year is not None
            and (
                not _whole(year)
                or not 1000 <= year <= 2999
                or (row["date"] and year != int(row["date"][:4]))
            )
        )
    )


def _metadata(work):
    """Inspect primary and secondary identities before projecting only safe public fields."""
    work_id = _work_id(work.get("id"))
    doi = identifiers._normalize(work.get("doi"))
    ids = work.get("ids", {})
    conflict = not isinstance(ids, dict) or (
        ("openalex" in ids and _work_id(ids["openalex"]) != work_id)
        or ("doi" in ids and identifiers._normalize(ids["doi"]) != doi)
    )
    kind = work.get("type")
    kind = kind if type(kind) is str and kind in _TYPES else ""
    location = work.get("primary_location")
    source = location.get("source") if isinstance(location, dict) else None
    source = source if isinstance(source, dict) else {}
    title = _text(work.get("title"), 1024)
    journal = _text(source.get("display_name"), 1024) if source.get("type") in (None, "journal") else ""
    row = {
        "work_id": work_id,
        "doi": doi,
        "title": _text(title, 180),
        "journal": _text(journal, 120),
        "date": _day(work.get("publication_date")),
        "work_type": kind,
    }
    flagged = (
        work.get("is_retracted") is True
        or work.get("is_paratext") is True
        or bool(source.get("is_suspected_hijacked"))
        or _notice(title, kind)
    )
    return row, conflict, flagged, (title, journal)


def _parent(raw, doi):
    if not isinstance(raw, dict):
        raise CitingUnavailable("OpenAlex 未返回有效的原工作记录，未查询引用列表。")
    row, conflict, flagged, _ = _metadata(raw)
    if not row["work_id"] or row["doi"] != doi or conflict:
        raise CitingUnavailable("OpenAlex 原工作 DOI 或工作 ID 缺失或不一致，未查询引用列表。")
    if (
        flagged
        or raw.get("is_retracted") is not False
        or not row["title"]
        or not row["work_type"]
        or _date_conflict(raw, row)
    ):
        raise CitingUnavailable("原工作可能涉及撤稿、提醒或题录信息不足，未查询引用列表。")
    return row["work_id"]


def _link(work, parent):
    refs = work.get("referenced_works")
    if not isinstance(refs, list) or not refs:
        return _PENDING["refs"]
    count = work.get("referenced_works_count", len(refs))
    if (
        not _whole(count)
        or count != len(refs)
        or len(refs) > 10_000
        or work.get("is_referenced_works_truncated")
        or work.get("referenced_works_truncated")
    ):
        return _PENDING["short"]
    targets = {_work_id(item) for item in refs}
    if "" in targets or len(targets) != len(refs):
        return _PENDING["short"]
    return "" if parent in targets else _SKIPPED["absent"]


def _visible(row, args):
    """Reasons independently recoverable from a short exported record, in priority order."""
    kind, day = row["work_type"], row["date"]
    if not row["work_id"]:
        return _SKIPPED["id"]
    if row["work_id"] == args["work_id"] or row["doi"] == args["doi"]:
        return _SKIPPED["self"]
    if _notice(row["title"], kind):
        return _SKIPPED["notice"]
    if day and not args["date_from"] <= day <= args["date_to"]:
        return _SKIPPED["range"]
    if kind and args["work_type"] not in ("all", kind):
        return _SKIPPED["type"]
    if not day:
        return _PENDING["day"]
    if day.endswith("-01-01") and args["date_to"] < day[:4] + "-12-31":
        return _PENDING["jan"]
    if not kind:
        return _PENDING["type"]
    if not row["title"] or (kind in {"article", "review"} and not row["journal"]):
        return _PENDING["metadata"]
    return ""


def _classify(row, work, args, conflict, flagged):
    visible = _visible(row, args)
    if visible in _SKIPPED.values():
        return visible
    if conflict:
        return _SKIPPED["identity"]
    if flagged:
        return _SKIPPED["notice"]
    if _date_conflict(work, row):
        return _SKIPPED["date"]
    if work.get("is_retracted") is not False:
        return _PENDING["flag"]
    reason = _link(work, args["work_id"])
    if reason or visible:
        return reason or visible
    if not row["doi"]:
        return _PENDING["doi"]
    return _VERIFIED.format(parent=args["work_id"])


def _groups(rows):
    """A shared DOI or Work ID connects rows; titles alone never connect them."""
    groups = defaultdict(list)
    for i, row in enumerate(rows):
        for field in ("work_id", "doi"):
            if row[field]:
                groups[(field, row[field])].append(i)
    return [indices for indices in groups.values() if len(indices) > 1]


def _fingerprint(row):
    return tuple(row[k] for k in _FIELDS)


def _deduplicate(rows, headings):
    # Compare the checked originals before losing distinctions beyond the
    # display limit. Only the short projection survives the live request.
    conflicts, duplicates = set(), set()
    for group in _groups(rows):
        if len({(_fingerprint(rows[i]), headings[i], rows[i]["reason"]) for i in group}) > 1:
            conflicts.update(group)
        else:
            duplicates.update(group[1:])
    for i in duplicates | conflicts:
        rows[i]["reason"] = _SKIPPED["conflict" if i in conflicts else "duplicate"]


def _counts(items):
    return {
        status: sum(r["status"] == status for r in items)
        for status in ("verified", "pending", "skipped")
    }


def _warnings(data):
    total, n, limit = data["total"], data["provided"], data["limit"]
    offset = (data["page"] - 1) * limit
    messages = [
        "OpenAlex 索引只反映参考列表中的链接，不能证明实际使用方法、论文质量、SCIE 收录或期刊分区。",
        "总数按上游筛选条件统计，本页按返回顺序核对。只核对这一页，跨页可能重复或漏项。",
    ]
    if total is None:
        messages.append("上游未给出总数，无法判断余下条数。")
    elif n < min(limit, max(0, total - offset)):
        messages.append("本页实际条数少于上游总数和页码所示的预期，可能只返回了部分结果。")
    if not n:
        messages.append("本页为空，不能据此断言原论文没有被引用。")
    rows = data["items"]
    days = [row["date"] for row in rows if row["date"]]
    if days != sorted(days, reverse=True):
        messages.append("上游返回顺序与请求的日期降序不完全一致，已保留原序。")
    if any(day.endswith("-01-01") for day in days):
        messages.append("1 月 1 日可能是整年占位日期，仅在所选日期覆盖全年时允许带入补录。")
    if any(r["title"].endswith("…") or r["journal"].endswith("…") for r in rows):
        messages.append("部分题名或刊名只显示开头，完整信息请另行核对。")
    return messages


def _check_size(data):
    n, total = data["provided"], data["total"]
    return (
        _whole(n)
        and n <= data["limit"]
        and (
            total is None
            or (_whole(total) and (n == 0 or (data["page"] - 1) * data["limit"] + n <= total))
        )
    )


def _project(args, response):
    if not isinstance(response, dict) or not isinstance(response.get("meta"), dict):
        raise TypeError
    meta, works = response["meta"], response.get("results")
    if not isinstance(works, list):
        raise TypeError
    for field, expected in (("page", args["page"]), ("per_page", args["limit"])):
        if not _whole(meta.get(field)) or meta[field] != expected:
            raise ValueError
    result = {**args, "total": meta.get("count"), "provided": len(works)}
    if not _check_size(result):
        raise ValueError
    items, headings = [], []
    disputed = set()
    for index, work in enumerate(works, 1):
        work = work if isinstance(work, dict) else {}
        row, conflict, flagged, heading = _metadata(work)
        if conflict and isinstance(ids := work.get("ids"), dict):
            # A contradictory secondary ID also calls the otherwise clean
            # row that owns that ID into question, regardless of page order.
            disputed.update((_work_id(ids.get("openalex")), identifiers._normalize(ids.get("doi"))))
        row["reason"] = _classify(row, work, args, conflict, flagged)
        row["index"] = index
        items.append(row)
        headings.append(heading)
    disputed.discard("")
    for row in items:
        if row["reason"] not in _SKIPPED.values() and disputed.intersection(
            (row["work_id"], row["doi"])
        ):
            row["reason"] = _SKIPPED["identity"]
    _deduplicate(items, headings)
    for row in items:
        reason = row["reason"]
        row["status"] = (
            "skipped"
            if reason in _SKIPPED.values()
            else "pending"
            if reason in _PENDING.values()
            else "verified"
        )
    result.update(items=items, counts=_counts(items))
    result["warnings"] = _warnings(result)
    return validate_result(result)


def _valid_reason(row, data):
    reason, status = row["reason"], row["status"]
    known = _visible(row, data)
    if status == "verified":
        return not known and bool(row["doi"]) and reason == _VERIFIED.format(parent=data["work_id"])
    if status == "pending":
        if known in _SKIPPED.values():
            return False
        if reason in (_PENDING["refs"], _PENDING["short"], _PENDING["flag"]):
            return True
        return reason == (known or (_PENDING["doi"] if not row["doi"] else None))
    if status != "skipped" or reason not in _SKIPPED.values():
        return False
    if reason in (_SKIPPED["duplicate"], _SKIPPED["conflict"]):
        return True  # Checked against the other rows below.
    if known in _SKIPPED.values():
        return reason == known
    return reason in {_SKIPPED[k] for k in ("identity", "notice", "date", "absent")}


def _check_duplicates(items):
    repeated = set()
    for group in _groups(items):
        repeated.update(group)
        first = items[group[0]]
        if all(items[i]["reason"] == _SKIPPED["conflict"] for i in group):
            continue
        if first["reason"] in (_SKIPPED["conflict"], _SKIPPED["duplicate"]):
            raise ValueError(_BAD)
        if any(
            items[i]["reason"] != _SKIPPED["duplicate"] or _fingerprint(items[i]) != _fingerprint(first)
            for i in group[1:]
        ):
            raise ValueError(_BAD)
    if any(
        i not in repeated and row["reason"] in (_SKIPPED["duplicate"], _SKIPPED["conflict"])
        for i, row in enumerate(items)
    ):
        raise ValueError(_BAD)


def validate_result(data: dict) -> dict:
    """Check structural consistency only. A saved page cannot authenticate an index link."""
    if type(data) is not dict or set(data) != _RESULT:
        raise ValueError(_BAD)
    args = _conditions(**{k: data[k] for k in _CONDITIONS})
    rows, counts = data["items"], data["counts"]
    if (
        data["doi"] != args["doi"]
        or not data["work_id"]
        or data["work_id"] != _work_id(data["work_id"])
        or not _check_size(data)
        or type(rows) is not list
        or len(rows) != data["provided"]
        or type(counts) is not dict
        or set(counts) != {"verified", "pending", "skipped"}
        or not all(_whole(v) for v in counts.values())
    ):
        raise ValueError(_BAD)
    for pos, row in enumerate(rows, 1):
        if (
            type(row) is not dict
            or set(row) != _ITEM
            or type(row["index"]) is not int
            or row["index"] != pos
            or any(type(row[k]) is not str for k in _ITEM - {"index"})
            or row["doi"] != identifiers._normalize(row["doi"])
            or row["work_id"] != _work_id(row["work_id"])
            or row["date"] != _day(row["date"])
            or (row["work_type"] and row["work_type"] not in _TYPES)
            or row["title"] != _text(row["title"], 180)
            or row["journal"] != _text(row["journal"], 120)
            or not _valid_reason(row, data)
        ):
            raise ValueError(_BAD)
    _check_duplicates(rows)
    if counts != _counts(rows) or data["warnings"] != _warnings(data):
        raise ValueError(_BAD)
    return data


def fetch_citing(doi, *, date_from, date_to, page, limit, work_type, openalex_api_key=None):
    """Called only after the service has consumed this exact preview and consent."""
    view = preview_citing(
        doi, date_from=date_from, date_to=date_to, page=page, limit=limit, work_type=work_type
    )
    args = {k: view[k] for k in _CONDITIONS}
    access.check_public(view, openalex_api_key)
    auth = access.options(openalex_api_key)
    step = "第一步核对原工作"
    try:
        raw = identifiers._request_openalex_doi(args["doi"], monotonic() + 10, **auth)
        if access.reflected(raw, openalex_api_key):
            raise access.UnsafeResponse
        args["work_id"] = _parent(raw, args["doi"])
        step = "第二步查询引用列表"
        params = _page_params(args, args["work_id"])
        access.check_public(params, openalex_api_key)
        response = online._json_request(_SOURCE, params, **auth)
        if access.reflected(response, openalex_api_key):
            raise access.UnsafeResponse
        result = _project(args, response)
        if access.reflected(result, openalex_api_key):
            raise access.UnsafeResponse
        return result
    except CitingUnavailable:
        raise
    except access.RateLimited as exc:
        _, text = access.retry_info(exc.seconds)
        message = step + "时遇到" + text
    except access.AccessDenied as exc:
        message = f"{step}时被拒绝（{exc.code}）。请检查授权后重新预览，未切换访问方式。"
    except access.UnsafeResponse:
        message = "返回内容未通过安全检查，已停止查询。"
    except online._NotFound:
        message = step + "时未找到记录，请核对 DOI 和查询条件。"
    except TimeoutError:
        message = step + "超时，请稍后重新预览并确认。"
    except (
        OSError,
        HTTPException,
        ValueError,
        TypeError,
        RuntimeError,
        OverflowError,
        AttributeError,
        LookupError,
    ):
        message = step + "失败或响应不一致，未重试或切换来源。"
    raise CitingUnavailable("OpenAlex " + message) from None
