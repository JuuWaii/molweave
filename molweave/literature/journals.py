"""Find possible journal identifiers. This module cannot select a journal or fetch articles."""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from http.client import HTTPException
from time import monotonic
from urllib.parse import urlencode

from molweave.cnjournals import catalog
from molweave.cnjournals._catalog import journal_key

from . import _openalex as access
from . import online
from .journal import journal_code
from .reading import _INSTRUCTION, _OBSCURED
from .trace import _UNSAFE_HINT

_PATH = "/sources"
_ENDPOINT = "https://" + access.HOST + _PATH
_FIELDS = "id,display_name,alternate_titles,abbreviated_title,type,issn,issn_l,host_organization_name,country_code,is_oa"
_LIMIT = 10
_ID = re.compile(r"(?:https://openalex\.org/)?(S[1-9][0-9]{0,17})")
_CODE = re.compile(r"(?:(?:e|p)?issn\s*:?\s*)?([0-9]{4}-?[0-9]{3}[0-9x])", re.IGNORECASE | re.ASCII)
_INVALID = "请只填写一行可公开的期刊名，最多 120 字，不含检索式、网址、路径、联系方式、指令或凭据。"
_UNSAFE = re.compile(
    r"[/\\@<>#%={}\x60|$?*^~]|(?:\.\.)|(?:[a-z0-9-]+\.(?:[a-z]{2,63}|xn--[a-z0-9-]+)(?![a-z.]))|"
    r"\b(?:type|filter|search|sort|title|select|api|issn|access|query|doi|author|journal_id|"
    r"openalex|source|project|notes?|data|login|account|key)\s*:|"
    r"\b(?:localhost|credential|confidential|private|apikey|mailto|doi|orcid|password)\b|"
    r"个人信息|账号|口令|凭据|令牌|地址|保密|私密|私有|私人|未公开|备注|密[匙钥]|身份证|"
    r"(?:项目|课题|体系|结构|姓名|用户|笔记|密码)\s*:|"
    r"[a-z0-9_-]{32,}",
    re.IGNORECASE,
)
_NOTICE = (
    "查刊结果仅供核对刊名和版本。请自行选择一个 ISSN，文章检索须另行确认。不能据此判断分区或收录。"
)


class JournalUnavailable(RuntimeError):
    """Only a fixed safe notice can leave a failed directory lookup."""


def _one_line(value):
    return isinstance(value, str) and all(
        unicodedata.category(c)[0] != "C" and c not in "\u2028\u2029" for c in value
    )


def _plain(value, limit):
    if not isinstance(value, str) or not 1 <= len(value) <= limit or not _one_line(value):
        return ""
    check = unicodedata.normalize("NFKC", value)
    if (
        not any(c.isalpha() for c in check)
        or _UNSAFE.search(check)
        or _UNSAFE_HINT.search(check)
        or _INSTRUCTION.search(re.sub(r"(?i)\(print\)\s*$", "", check))
        or _OBSCURED.search("".join(check.split()))
    ):
        return ""
    return value.strip()


def _query(value, *, local):
    if not _one_line(value):
        raise ValueError(_INVALID)
    text = value.strip()
    if local and not text:
        return "", ""
    if len(text) > 120:
        raise ValueError(_INVALID)
    code = _CODE.fullmatch(text)
    if code:
        if not local:
            raise ValueError("联网查刊请填写刊名。已有 ISSN 可在本机查找，或直接按单刊检索文章。")
        return text, journal_code(code[1])
    if not _plain(text, 120) or re.search(r'"|\s(?:OR|NOT)\s', unicodedata.normalize("NFKC", text)):
        raise ValueError(_INVALID)
    return text, ""


def _key(text):
    if text.startswith("《") and text.endswith("》"):
        text = text[1:-1]
    return journal_key(text)


def _match(name, title, aliases):
    """Prefer exact names, then visible substrings. Never treat rank as an exact match."""
    if not name:
        return 0, ""
    wanted = _key(name)
    best = (2, "")
    for index, value in enumerate([title, *aliases]):
        key = journal_key(value)
        if wanted == key:
            return 0, value if index else ""
        if best[0] == 2 and wanted in key:
            best = (1, value if index else "")
    return best


def _result(source, name, total, received, rows, warnings):
    skipped = received - len(rows)
    if skipped:
        warnings.append(f"跳过 {skipped} 条非期刊、标识或刊名异常、重复或冲突的记录。")
    if not rows:
        warnings.append("没有可显示的期刊，请核对刊名、译名或缩写。")
    if len(rows) > 1:
        warnings.append("可能有重名、近似刊名或不同版本。请核对规范刊名和具体刊号，不要仅凭顺序选择。")
    return {
        "kind": "journals",
        "source": source,
        "name": name,
        "total": total,
        "received": received,
        "skipped": skipped,
        "rows": rows,
        "warnings": [*warnings, _NOTICE],
    }


def local_journals(name: str) -> dict:
    """Empty input browses the unchanged local catalogue. No outside request or ranking lookup."""
    name, code = _query(name, local=True)
    matches = []
    for entry in catalog():
        codes = [journal_code(c) for c in entry["issns"]]
        if code and code not in codes:
            continue
        title = entry["name"]
        aliases = list(
            dict.fromkeys(a for a in [entry["english_name"], *entry["aliases"]] if a and a != title)
        )
        rank, matched = _match("" if code else name, title, aliases)
        if rank == 2:
            continue
        matches.append(
            (
                rank,
                {
                    "id": entry["issn"],
                    "display_name": title,
                    "aliases": aliases,
                    "matched_alias": matched,
                    "issns": codes,
                    "issn_l": "",
                    "publisher": "",
                    "country_code": "",
                    "is_oa": None,
                    "warnings": [entry["detail"]],
                },
            )
        )
    rows = [r for _, r in sorted(matches, key=lambda pair: pair[0])]
    return _result("local", name, len(rows), len(rows), rows, [])


def preview_journals(name: str) -> dict:
    name, _ = _query(name, local=False)
    params = {"filter": "type:journal", "search": name, "per_page": _LIMIT, "select": _FIELDS}
    return {
        "kind": "journals",
        "name": name,
        "sources": ["openalex"],
        "queries": [
            {
                "source": "openalex",
                "upstream": "openalex",
                "endpoint": _ENDPOINT,
                "url": _ENDPOINT + "?" + urlencode(params),
                "params": params,
            }
        ],
        "warnings": [
            "本次仅向 OpenAlex 发送上述公开刊名与固定查刊参数，最多返回 10 条。请检查刊名不含私人信息。",
            _NOTICE,
        ],
    }


def _wait_options(wait_seconds):
    if type(wait_seconds) is not int or wait_seconds not in (10, 30):
        raise ValueError("本次查刊等待时间仅可选 10 或 30 秒。")
    return {"extended_journal": True} if wait_seconds == 30 else {}


def _request_sources(params, *, openalex_api_key=None, wait_seconds=10):
    target = _PATH + "?" + urlencode(params)
    options = _wait_options(wait_seconds)
    return online._read_json(
        access.HOST, target, monotonic() + wait_seconds, **options, **access.options(openalex_api_key)
    )


def _aliases(item, warnings):
    raw = item.get("alternate_titles")
    if raw is None:
        raw = []
    if not isinstance(raw, list) or len(raw) > 64:
        warnings.append("别名列表异常或过长，已省略。")
        raw = []
    values = [*raw]
    if item.get("abbreviated_title") not in (None, ""):
        values.append(item["abbreviated_title"])
    safe = [alias for v in values if (alias := _plain(v, 200))]
    if len(safe) != len(values):
        warnings.append("部分别名不适合显示，已省略。")
    return list(dict.fromkeys(safe))


def _issns(item, warnings):
    listed = item.get("issn")
    codes = []
    if isinstance(listed, list) and len(listed) <= 12:
        for code in listed:
            try:
                codes.append(journal_code(code))
            except ValueError:
                continue
        if len(codes) != len(listed):
            warnings.append("已排除格式或校验位有误的 ISSN。")
    codes = list(dict.fromkeys(codes))
    if not codes:
        warnings.append("未提供可用的 ISSN，不能选用。ISSN-L 不代替具体刊号。")
    elif len(codes) > 1:
        warnings.append("有多个 ISSN，请核对拟检索的版本。")
    try:
        linking = journal_code(item.get("issn_l"))
    except ValueError:
        linking = ""
        warnings.append("ISSN-L 缺失或无效。")
    if linking and codes and linking not in codes:
        warnings.append("ISSN-L 未出现在此刊的 ISSN 列表中，不自动补入。")
    return codes, linking


def _journal(item, name):
    if not isinstance(item, dict) or item.get("type") != "journal" or item.get("is_suspected_hijacked"):
        return None
    identifier = item.get("id")
    if not isinstance(identifier, str) or not (match := _ID.fullmatch(identifier)):
        return None
    title = _plain(item.get("display_name"), 200)
    if not title:
        return None
    warnings = []
    aliases = [a for a in _aliases(item, warnings) if a != title]
    rank, matched = _match(name, title, aliases)
    if rank:
        warnings.append("仅为相似刊名或索引关联结果，请核对是否为目标期刊。")
    if len(aliases) > 12:
        aliases = aliases[:12] if not matched or matched in aliases[:12] else [*aliases[:11], matched]
        warnings.append("别名较多，仅显示部分。")
    codes, linking = _issns(item, warnings)
    publisher = _plain(item.get("host_organization_name"), 200)
    country = item.get("country_code")
    country = country if type(country) is str and re.fullmatch("[A-Z]{2}", country) else ""
    oa = item.get("is_oa")
    return {
        "id": match[1],
        "display_name": title,
        "aliases": aliases,
        "matched_alias": matched,
        "issns": codes,
        "issn_l": linking,
        "publisher": publisher,
        "country_code": country,
        "is_oa": oa if type(oa) is bool else None,
        "warnings": warnings,
    }


def hidden_collision(code):
    """A duplicate source ID was omitted. Its ISSN still conflicts on this page."""
    return f"刊号 {code} 也见于标识重复的记录，请重新核对，不可存入常用。"


def _project(name, response):
    if not isinstance(response, dict) or response.get("error"):
        raise ValueError
    meta = response.get("meta", {})
    online._check_page_echo(meta, "page", 1)
    online._check_page_echo(meta, "per_page", _LIMIT)
    raw = response["results"]
    if not isinstance(raw, list) or len(raw) > _LIMIT:
        raise ValueError
    total = meta.get("count")
    warnings = []
    if type(total) is not int or not len(raw) <= total <= 2**53 - 1:
        total = None
        warnings.append("上游未报告一致的匹配总数。")
    elif total > len(raw):
        warnings.append("仅列出上游首批结果，可改用更完整的刊名后重新预览。")
    candidates = [row for item in raw if (row := _journal(item, name))]
    ids = Counter(r["id"] for r in candidates)
    withheld = {c for r in candidates if ids[r["id"]] > 1 for c in r["issns"]}
    titles = Counter(journal_key(r["display_name"]) for r in candidates)
    codes = Counter(issn for row in candidates for issn in row["issns"])
    rows = []
    for row in candidates:
        # A repeated ID with divergent data cannot be resolved by accepting the first result.
        if ids[row["id"]] > 1:
            continue
        if titles[journal_key(row["display_name"])] > 1 or any(codes[c] > 1 for c in row["issns"]):
            row["warnings"].append("本页有相同刊名或刊号的不同来源标识，请先核对版本。")
        row["warnings"].extend(hidden_collision(c) for c in row["issns"] if c in withheld)
        rows.append(row)
    return _result("openalex", name, total, len(raw), rows, warnings)


def lookup_journals(name: str, *, openalex_api_key: str | None = None, wait_seconds: int = 10) -> dict:
    """Use only after the caller consumes the single approval for this preview."""
    preview = preview_journals(name)
    access.check_public(preview, openalex_api_key)
    query = preview["queries"][0]
    options = access.options(openalex_api_key)
    if _wait_options(wait_seconds):
        options["wait_seconds"] = wait_seconds
    try:
        response = _request_sources(query["params"], **options)
        if access.reflected(response, openalex_api_key):
            raise access.UnsafeResponse
        result = _project(preview["name"], response)
        if access.reflected(result, openalex_api_key):
            raise access.UnsafeResponse
        return result
    except access.RateLimited as exc:
        _, message = access.retry_info(exc.seconds)
    except access.AccessDenied as exc:
        message = f"拒绝访问（{exc.code}）。请检查授权后重新预览，未切换访问方式。"
    except access.UnsafeResponse:
        message = "返回内容未通过安全检查，已拒收。"
    except TimeoutError:
        message = "查刊超时，请重新预览后再试。"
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
        message = "查刊失败或返回格式不符，未重试或切换来源。"
    raise JournalUnavailable("OpenAlex " + message) from None
