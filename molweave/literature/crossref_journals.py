"""Opt-in, single-source Crossref journal discovery, separate from article searches."""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from http.client import HTTPException
from time import monotonic
from urllib.parse import urlencode

from molweave.cnjournals import catalog
from molweave.cnjournals._catalog import journal_key, match_journal, title_matches

from . import journals, online
from ._openalex import RateLimited, retry_info
from .journal import journal_code
from .journals import JournalUnavailable

__all__ = [
    "JournalUnavailable",
    "local_suggestion",
    "lookup_crossref_journals",
    "preview_crossref_journals",
]

_HOST = "api.crossref.org"
_BASE = "https://" + _HOST
_PATH = "/journals"
_LIMIT = 8
_MEDIA = ("print", "electronic")
_INVALID = "请只填一个公开刊名（最多 120 字）或一个校验位正确的 ISSN。"
_MISMATCH = "Crossref 未返回刊名有效且明确列出所查 ISSN 的期刊，未采用其他刊号。"


class _IdentifierMismatch(ValueError):
    """A direct response did not establish the requested identifier."""


def _input(name):
    if not isinstance(name, str) or len(name) > 120:
        raise ValueError(_INVALID)
    text, code = journals._query(name, local=True)
    if not text:
        raise ValueError(_INVALID)
    # A damaged ISSN, pasted list or identifier with an invalid check digit
    # must not turn into a broader keyword search.
    if not code:
        check = unicodedata.normalize("NFKC", text)
        if (
            re.search(r"(?<![a-z])[ep]?issn(?![a-z])", check, re.IGNORECASE | re.ASCII)
            or sum(c.isdecimal() for c in check) >= 5
            or re.fullmatch(r"[0-9Xx\s\-‐‑–—]+", check)
            or re.fullmatch(r"[0-9]{4}[\s\-‐‑–—]?[a-zA-Z0-9]{3,4}", check)
        ):
            raise ValueError(_INVALID)
    return text, code


def _local(entry):
    return {
        "name": entry["name"],
        "english_name": entry["english_name"],
        "issns": entry["issns"][:],
    }


def _suggest(text, code):
    entry = match_journal(code or text)
    return _local(entry) if entry else None


def local_suggestion(name: str) -> dict | None:
    """A complete local name, alias or ISSN match only. Never sent to Crossref."""
    return _suggest(*_input(name))


def _target(text, code):
    path = _PATH + "/" + code if code else _PATH
    params = {} if code else {"query": text, "rows": _LIMIT}
    target = path if code else path + "?" + urlencode(params)
    return path, params, target


def preview_crossref_journals(name: str) -> dict:
    """Build the one public GET and a separately labelled local spelling hint."""
    text, code = _input(name)
    path, params, target = _target(text, code)
    return {
        "kind": "journals",
        "name": text,
        "sources": ["crossref"],
        "queries": [
            {
                "source": "crossref",
                "upstream": "crossref",
                "endpoint": _BASE + path,
                "params": params,
                "url": _BASE + target,
            }
        ],
        "local_suggestion": _suggest(text, code),
        "warnings": [
            "仅向 Crossref 发送规范化的单个 ISSN，核对该刊号对应的期刊。"
            if code
            else "仅向 Crossref 发送此公开刊名和固定条数，最多返回 8 条。请勿填写个人信息。",
            "本机目录备选不会随请求发送。换用英文名或刊号须另行预览确认。",
            journals._NOTICE,
        ],
    }


def _identifiers(item, notes):
    """Only an explicit ISSN array authorizes a code. Type metadata can label it, never add it."""
    raw = item.get("ISSN")
    codes = {}
    if isinstance(raw, list) and len(raw) <= 12:
        for value in raw:
            try:
                code = journal_code(value)
            except ValueError:
                notes.append("已排除格式或校验位异常的 ISSN。")
                continue
            codes.setdefault(code, set())
    if not codes:
        notes.append("未提供可用的 ISSN 列表，无法带入。ISSN-L 或版本说明不代替具体刊号。")
        return {}
    types = item.get("issn-type")
    if types is not None:
        if not isinstance(types, list) or len(types) > 24:
            notes.append("版本列表异常，未采用版本标记。")
        else:
            for entry in types:
                try:
                    code = journal_code(entry.get("value") if isinstance(entry, dict) else None)
                except ValueError:
                    notes.append("部分版本说明缺少有效刊号，已忽略。")
                    continue
                if code not in codes:
                    notes.append("版本说明与 ISSN 列表不一致，未补入列表外的刊号。")
                elif entry.get("type") in _MEDIA:
                    codes[code].add(entry["type"])
                else:
                    notes.append("部分版本类型不明，未标为印刷版或网络版。")
    return codes


def _candidate(item, position):
    if not isinstance(item, dict) or item.get("type", "journal") != "journal":
        return None
    title = journals._plain(item.get("title"), 200)
    if not title:
        return None
    publisher = journals._plain(item.get("publisher"), 200)
    notes = [] if publisher else ["出版社缺失或无法安全显示，请核对原刊。"]
    return {
        "id": f"CR-{position}",  # local position, not a Crossref journal ID
        "display_name": title,
        "publisher": publisher,
        "issn_types": _identifiers(item, notes),
        "warnings": notes,
    }


def _distinct(items):
    """Collapse duplicates, but withhold a code shared by different journal descriptions."""
    rows, seen = [], {}
    for i, item in enumerate(items, 1):
        row = _candidate(item, i)
        if not row:
            continue
        media = row["issn_types"]
        identity = (row["display_name"], row["publisher"], frozenset(media))
        if media and identity in seen:
            prior = seen[identity]
            for code, values in media.items():
                prior["issn_types"][code].update(values)
            prior["warnings"].extend(row["warnings"])
            prior["warnings"].append("相同刊名、出版社和刊号列表的重复项已合并。")
        else:
            rows.append(row)
            seen[identity] = row

    titles = Counter(journal_key(row["display_name"]) for row in rows)
    counts = Counter(code for row in rows for code in row["issn_types"])
    for row in rows:
        notes = row["warnings"]
        if titles[journal_key(row["display_name"])] > 1:
            notes.append("同页有同名或写法相近的期刊，请逐项核对出版社和版本。")
        media = row["issn_types"]
        conflicts = [code for code in media if counts[code] > 1]
        if conflicts:
            notes.append("不同期刊记录共用刊号 " + "、".join(conflicts) + "，这些刊号暂不可带入。")
            for code in conflicts:
                del media[code]
        if len(media) > 1:
            notes.append("有多个 ISSN，请核对拟检索的版本。")
        if any(not values for values in media.values()):
            notes.append("部分刊号未明确标注印刷版或网络版，请核对原刊。")
        if any(len(values) > 1 for values in media.values()):
            notes.append("同一刊号标有印刷版和网络版，已保留两种标记。")
        row["issns"] = list(media)
        row["issn_types"] = {k: [m for m in _MEDIA if m in v] for k, v in media.items()}
    return rows


def _compare(row, directory):
    """Keep title evidence distinct from identifier evidence and the original input."""
    matches = []
    for entry in directory:
        shared = [c for c in entry["issns"] if c in row["issns"]]
        title = title_matches(entry, row["display_name"])
        if title or shared:
            matches.append({**_local(entry), "title_match": title, "shared_issns": shared})
    notes = row["warnings"]
    if len(matches) > 1:
        notes.append("刊名或刊号指向本机目录中的多个期刊，请核对是否混入其他期刊。")
    if any(m["title_match"] and not m["shared_issns"] for m in matches):
        notes.append("名称匹配本机目录，但无共同有效刊号，请核对版本。")
    if any(not m["title_match"] for m in matches):
        notes.append("刊号匹配本机目录，但刊名未匹配该刊的本机名称或别名，请核对原刊。")
    return matches


def _project(text, code, response):
    expected = "journal" if code else "journal-list"
    if (
        not isinstance(response, dict)
        or response.get("status") != "ok"
        or response.get("message-type") != expected
        or not isinstance(response.get("message"), dict)
        or response.get("error")
    ):
        raise ValueError
    message = response["message"]
    warnings = []
    if code:
        if "items" in message:
            raise ValueError
        items, total = [message], 1
    else:
        items = message["items"]
        if not isinstance(items, list) or len(items) > _LIMIT:
            raise ValueError
        query = message.get("query", {})
        online._check_page_echo(query, "start-index", 0)
        online._check_page_echo(message, "items-per-page", _LIMIT)
        if query.get("search-terms") not in (None, text):
            raise ValueError
        total = message.get("total-results")
        if type(total) is not int or not len(items) <= total <= 2**53 - 1:
            total = None
            warnings.append("上游未提供一致的匹配总数。")
        elif total > len(items):
            warnings.append("仅列出首批结果，可用更完整的刊名或准确 ISSN 另行查询。")

    rows = _distinct(items)
    if code and (not rows or code not in rows[0]["issns"]):
        raise _IdentifierMismatch
    suggestion = _suggest(text, code)
    directory = catalog()
    for row in rows:
        if code:
            match = "issn"
        elif journals._key(text) == journal_key(row["display_name"]):
            match = "title"
        else:
            match = "related"
        row.update(
            match=match,
            aliases=[],
            matched_alias="",
            issn_l="",
            country_code="",
            is_oa=None,
            catalog_matches=_compare(row, directory),
        )
        if match == "related":
            row["warnings"].append("返回刊名与输入不完全一致，请核对原刊及版本。")
        if suggestion and not set(suggestion["issns"]).intersection(row["issns"]):
            row["warnings"].append("与输入在本机目录中对应的期刊无共同有效刊号，请勿按相似刊名认领。")
        row["warnings"] = list(dict.fromkeys(row["warnings"]))
    if not rows:
        warnings.append("本次未找到可显示的记录，不能据此认定期刊不存在。可改用英文全称或单个 ISSN。")
    elif not code and all(row["match"] == "related" for row in rows):
        warnings.append("本批没有完全匹配输入的刊名。请核对译名、版本或换用准确 ISSN。")
    result = journals._result("crossref", text, total, len(items), rows, warnings)
    return {**result, "local_suggestion": suggestion}


def lookup_crossref_journals(name: str, *, wait_seconds: int = 10) -> dict:
    """Call only after the service consumes the corresponding Crossref-only preview."""
    text, code = _input(name)
    _, _, target = _target(text, code)
    options = journals._wait_options(wait_seconds)
    deadline = monotonic() + wait_seconds
    try:
        with online.crossref_slot(deadline, single=bool(code)):
            response = online._read_json(_HOST, target, deadline, **options)
        return _project(text, code, response)
    except _IdentifierMismatch:
        raise JournalUnavailable(_MISMATCH) from None
    except RateLimited as exc:
        _, detail = retry_info(exc.seconds)
    except online._NotFound:
        detail = "未找到对应的期刊记录，不能据此认定期刊不存在。可在本机核对后重新预览。"
    except TimeoutError:
        detail = "查刊超时，未重试或切换来源。请核对本机目录或稍后重新预览。"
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
        detail = "查刊失败或返回格式不符，未重试或切换来源。可改查本机目录。"
    raise JournalUnavailable("Crossref " + detail) from None
