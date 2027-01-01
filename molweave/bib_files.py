"""Local two-file review. No project state, sessions on disk, or outbound calls."""

from __future__ import annotations

import hmac
import io
import json
import re
import time
from hashlib import sha256
from typing import Literal

from pydantic import Field, ValidationError

from . import __version__, bib_return
from .assistant._protocol import decode
from .bibliography import _MAX_CHARS, delivery
from .bibliography._normalize import _pages
from .bibliography.handoff import exercise, html
from .models import Payload
from .storage import Conflict, Forbidden

__all__ = ["exercise", "process"]

_ROUTE = "/api/bibliography/files/"
EXAMPLE = _ROUTE + "example"
CHECK = _ROUTE + "check"
SUMMARY = _ROUTE + "summary"
HTML = _ROUTE + "html"
ACTIONS = (CHECK, SUMMARY, HTML)
MAX_BYTES = 20 * 1024**2
MAX_RESPONSE = 20 * 1024**2
INVALID = (
    "请仅提交两份书目的格式与文本，每份最多 200 万字符，合计请求上限 20 MiB。无需文件名、路径或密钥。"
)
_STALE = "两份书目、方向或格式已变，或本机核对已失效。请重新核对后再下载。"
_TTL = 600
_SIDES = {"baseline": "基准", "received": "副本"}
_STRUCTURAL = re.compile(r'["{}[\],:]')


class Source(Payload):
    format: Literal["auto", "ris", "endnote", "csl-json"]
    text: str = Field(min_length=1, max_length=_MAX_CHARS)


class Check(Payload):
    baseline: Source
    received: Source
    confirmed: bool = False


class Download(Check):
    fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    expires_at: int = Field(gt=0, lt=10**11)


def _parse(body, download):
    # The envelope is three small objects. Bound it before materializing any
    # collections, skipping escaped file strings (including CSL arrays).
    try:
        text = body.decode("utf-8")
        pos = 0
        for _ in range(48):
            token = _STRUCTURAL.search(text, pos)
            if token is None:
                break
            pos = token.end()
            if token[0] == '"':
                _, pos = json.decoder.scanstring(text, pos)
            elif token[0] in "[]":
                raise ValueError
        else:
            raise ValueError
        return (Download if download else Check).model_validate(decode(text))
    except ValidationError as exc:
        for error in exc.errors(include_input=False, include_url=False):
            location = error["loc"]
            if location and location[0] in _SIDES:
                raise ValueError(f"{_SIDES[location[0]]}格式或内容不符。{INVALID}") from None
        raise ValueError(INVALID) from None
    except (ValueError, TypeError, RecursionError, OverflowError):
        raise ValueError(INVALID) from None


def _now():
    return int(time.time())


def _signature(query, secret, expiry):
    # Signed on this process only. Ignored notes and explicit vs auto format
    # are also bound, even when the visible comparison is identical.
    scope = [__version__, expiry]
    for source in (query.baseline, query.received):
        scope.extend((source.format, sha256(source.text.encode()).hexdigest()))
    return hmac.digest(secret, json.dumps(scope).encode(), "sha256").hex()


def _verify(query, secret):
    remaining = query.expires_at - _now()
    if not 0 < remaining <= _TTL or not hmac.compare_digest(
        query.fingerprint, _signature(query, secret, query.expires_at)
    ):
        raise Conflict(_STALE)


def _read(source, side):
    text = source.text
    # Tagged files count all nonempty lines, including ignored fields and
    # continuations. CSL has a separate structural budget in _csl._array.
    try:
        if (
            not text.removeprefix("\ufeff").lstrip().startswith("[")
            and sum(bool(line.strip()) for line in io.StringIO(text, newline=None)) > 40_000
        ):
            raise ValueError("非空行超过 4 万行，请拆分文件。")
        fmt, entries = delivery.read(text, source.format)
        if sum(len(e.fields["authors"]) for e in entries if e.fields) > 20_000:
            raise ValueError("有效署名超过 2 万个，请拆分文件。")
        if fmt == "csl-json":
            for item in entries:
                if item.fields:
                    # Tagged readers already use this exact dash convention.
                    item.fields["pages"] = _pages({"pages": [item.fields["pages"]]})
        return fmt, entries
    except (UnicodeError, OverflowError, RecursionError, TypeError):
        raise ValueError(f"{side}无法完整读取，请检查字符编码和题录格式。") from None
    except ValueError as exc:
        raise ValueError(f"{side} · {exc}") from None


def _order(rows):
    """Only mutual, unambiguous DOI pairs vote on relative order."""
    positions = [
        row["received"][0]["index"]
        for row in rows
        if row["doi"] and len(row["baseline"]) == len(row["received"]) == 1
    ]
    return {"paired": len(positions), "changed": positions != sorted(positions)}


def process(body, action, secret):
    if action not in ACTIONS or len(body) > MAX_BYTES:
        raise ValueError(INVALID)
    download = action != CHECK
    query = _parse(body, download)
    if not query.confirmed:
        raise Forbidden("请先确认有权在本机核对两份书目。")
    if download:
        _verify(query, secret)
    original, left = _read(query.baseline, "基准")
    returned, right = _read(query.received, "副本")
    counts, rows = bib_return.compare(left, right, files=True)
    warnings = []
    if counts["skipped"] or counts["unresolved"] or counts["duplicate"]:
        warnings.append("请先核对跳过、待辨和重复位置。未配对的记录可能影响缺项和额外项判断。")
    if original != returned:
        warnings.append(
            "跨格式时，署名仅按文字和次序核对。姓名拆分、团体身份和各格式的字段对应请另查。"
        )
    warnings.extend(
        (
            "只按明确的 DOI 对应。题录相符仅限能核对的字段，页码连接号按同一写法比较。",
            "未核实原刊、方法采用、SCIE、期刊分区或文献管理器兼容性。",
        )
    )
    result = {
        "baseline_format": original,
        "format": returned,
        "counts": counts,
        "order": _order(rows),
        "warnings": warnings,
    }
    if download:
        summary = {"version": __version__, **result, "rows": bib_return.redacted_rows(rows)}
        output = {"html": html(summary)} if action == HTML else summary
        _verify(query, secret)
        return output
    expiry = _now() + _TTL
    return {
        **result,
        "rows": rows,
        "expires_at": expiry,
        "fingerprint": _signature(query, secret, expiry),
    }
