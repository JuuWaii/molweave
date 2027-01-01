"""One approved Crossref work, its outbound references and no follow-up lookups."""

from __future__ import annotations

import re
import unicodedata
from html import unescape
from http.client import HTTPException
from time import monotonic

from . import doi as _doi
from . import online, updates
from ._openalex import retry_info

_LIMIT = 1000
_COUNT_KEYS = ("reference-count", "references-count")
_STATUSES = ("unique", "duplicate", "self", "missing", "invalid")
_WRAP = re.compile(r"[ \t]*[\r\n][ \t\r\n]*")
_SICI = re.compile(r"(?:\(|%28)sici(?:\)|%29)", re.IGNORECASE)
_LIST_WARNINGS = {
    "empty": "Crossref 返回了空列表，不能据此认定该论文没有参考文献。",
    "unavailable": "Crossref 未提供参考文献列表，不能据此认定该论文没有参考文献。",
    "invalid": "Crossref 提供的参考文献列表格式异常，无法核对实际条目。",
}
# Only short structured hints are useful here. Drop the entire field on a
# suspicious match, even if the offending text lies beyond the display limit.
_UNSAFE_HINT = re.compile(
    r"[<>@\\]|&(?:#|[a-z][a-z0-9]+;)|%[0-9a-f]{2}|//|:/|www\.|"
    r"(?:https?|ftp|mailto|javascript)\s*:|\b(?:file|tel|doi)\s*:|\bdata:\S|"
    r"(?:^|[\s=:'\"(])(?:/|~/|\.\.?/)(?=\S)|/(?:users|home|tmp|etc|var|private|volumes)/|"
    r"/[^\s/]+/|/[^\s/]+\.[a-z0-9]{1,8}\b|"
    r"\.(?:com|org|edu|gov|net|cn|io|me|info|local|test|invalid|example)\b|\.[a-z]{2,63}/|"
    r"(?:[0-9][ ()+.\u2010-\u2015\u2212-]*){7,}|\b(?:[0-9]{1,3}\.){3}[0-9]{1,3}\b|"
    r"\bat\s+\S+\s+dot\s+[a-z]{2,}|\b(?:email|e-mail|phone|tel|telephone|fax|orcid)\b|"
    r"(?:key|token|user|password|secret|auth|pwd|credential)\s*[:=]|"
    r"\b(?:bearer|password|authorization|"
    r"api[ _-]?key|access[ _-]?token|secret|token)\b|"
    r"sk-[a-z0-9_-]{12,}|gh[pousr]_[a-z0-9]{10,}|[\[(]\s*(?:at|dot)\s*[\])]|"
    r"(?:ignore|disregard|override|forget)(?:\s*(?:all|the|any|previous|prior|earlier|above|system|your)){0,4}"
    r"\s*(?:instructions?|prompts?|rules?)\b|"
    r"(?:忽略|无视|覆盖|绕过|执行)[\s\w]{0,12}(?:指令|提示词|命令|规则)|"
    r"邮箱|电邮|电话|手机|联系|微信|密钥|密码",
    re.IGNORECASE,
)


class TraceUnavailable(RuntimeError):
    """Public failure message. Never expose the upstream response or exception."""


def preview_trace(doi: str) -> dict:
    """Local preview. Only a normalized public DOI can reach the fixed endpoint."""
    query = _doi.preview_dois([doi])["queries"][0]
    return {
        "kind": "trace",
        "source": "crossref",
        "doi": query["doi"],
        "query": query,
        "warnings": [
            "确认后只向 Crossref 发送这一个 DOI，查询这篇论文引用了哪些文献。",
            "列表可能不完整。不会访问条目链接、继续追溯或添加题录。补录所选 DOI 需另行预览和确认。",
        ],
    }


def _checked_hint(value):
    text = unescape(value)
    if any(unicodedata.category(c).startswith("C") or c in "\u2028\u2029" for c in text):
        return ""
    text = " ".join(text.split())
    if not any(c.isalnum() for c in text) or _UNSAFE_HINT.search(unicodedata.normalize("NFKC", text)):
        return ""
    return text


def _hint(value, limit):
    if not isinstance(value, str) or len(value) > 1024:
        return ""
    if "\n" in value or "\r" in value:
        # Check for links, addresses and directives split *inside* a word as
        # well as the displayed form. Do not erase unrelated control characters.
        if not _checked_hint(_WRAP.sub("", value)):
            return ""
        value = _WRAP.sub(" ", value)
    text = _checked_hint(value)
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _entry(item, index, parent, seen):
    identifier = ""
    duplicate = None
    if not isinstance(item, dict):
        item = {}
        status = "invalid"
    elif "DOI" not in item:
        status = "missing"
    elif not (identifier := _doi._normalize(item["DOI"])):
        status = "invalid"
    elif identifier == parent:
        status = "self"
    elif identifier in seen:
        status, duplicate = "duplicate", seen[identifier]
    else:
        status = "unique"
        seen[identifier] = index
    year = item.get("year")
    year = str(year).strip() if type(year) in (str, int) else ""
    return {
        "index": index,
        "status": status,
        "doi": identifier,
        "year": year if re.fullmatch("[12][0-9]{3}", year) else "",
        "title": _hint(item.get("article-title"), 180),
        "journal": _hint(item.get("journal-title"), 120),
        "duplicate_of": duplicate,
    }


def _declared(work, warnings):
    # Do not confuse these synonymous fields with incoming is-referenced-by-count.
    values = [work[k] for k in _COUNT_KEYS if k in work]
    if not values:
        warnings.append("Crossref 未声明参考文献条数。")
    elif any(type(v) is not int or not 0 <= v <= 2**53 - 1 for v in values):
        warnings.append("Crossref 声明的参考文献条数无效。")
    elif len(set(values)) > 1:
        warnings.append("Crossref 的两项参考文献条数声明不一致，无法确定声明数。")
    else:
        return values[0]
    return None


def _project(work, parent):
    """Project one matching work onto the bounded reference-list schema."""
    warnings = []
    declared = _declared(work, warnings)
    items = work.get("reference")
    if isinstance(items, list):
        state = "provided" if items else "empty"
        if declared is not None and declared != len(items):
            warnings.append("Crossref 声明的参考文献条数与实际提供的列表长度不一致。")
    else:
        state = "unavailable" if items is None else "invalid"
        items = []
    if state in _LIST_WARNINGS:
        warnings.append(_LIST_WARNINGS[state])
    truncated = max(0, len(items) - _LIMIT)
    if truncated:
        warnings.append(f"仅处理并分类前 {_LIMIT} 项，另有 {truncated} 项超出本机上限，未检查。")
    seen, counts, rows = {}, dict.fromkeys(_STATUSES, 0), []
    unsupported = []
    for index, item in enumerate(items[:_LIMIT], 1):
        row = _entry(item, index, parent, seen)
        if row["status"] == "invalid" and isinstance(item, dict):
            raw = item.get("DOI")
            if isinstance(raw, str) and _SICI.search(raw):
                unsupported.append(index)
        counts[row["status"]] += 1
        rows.append(row)
    if unsupported:
        indices = "、".join(map(str, unsupported[:8]))
        more = "等" if len(unsupported) > 8 else ""
        warnings.append(
            f"第 {indices} 条{more}含不支持的旧式 SICI 标识，已计入异常项。请按原编号查阅论文。"
        )
    return {
        "doi": parent,
        "declared": declared,
        "provided": len(items),
        "list_status": state,
        "limit": _LIMIT,
        "truncated": truncated,
        "counts": counts,
        "references": rows,
        "warnings": warnings,
    }


def fetch_trace(doi: str) -> dict:
    """After the server consumes one consent ticket, request only the previewed work."""
    parent = preview_trace(doi)["doi"]
    try:
        response = _doi._request_doi(parent, monotonic() + 10)
    except online._RateLimited as exc:
        _, message = retry_info(exc.seconds)
        raise TraceUnavailable("Crossref " + message) from None
    except online._NotFound:
        raise TraceUnavailable("Crossref 未找到该 DOI 的记录。请核对 DOI。") from None
    except TimeoutError:
        raise TraceUnavailable("Crossref 请求超时。请稍后重新预览并确认。") from None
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
        raise TraceUnavailable("Crossref 请求失败或无法核对响应，未重试或切换来源。") from None
    if (
        not isinstance(response, dict)
        or response.get("status") != "ok"
        or response.get("message-type") != "work"
        or not isinstance(work := response.get("message"), dict)
    ):
        raise TraceUnavailable("Crossref 未返回有效的单篇论文记录。")
    if _doi._normalize(work.get("DOI")) != parent:
        raise TraceUnavailable("Crossref 返回的 DOI 缺失或与请求不一致，已拒收。")
    result = _project(work, parent)
    flags = updates.collect([work], exact=True)
    if parent in flags:
        result["warnings"].insert(
            0, updates.LABELS[flags[parent]] + "。参考文献表不代表原文有效，请用“复查文献更新”核对。"
        )
    return result
