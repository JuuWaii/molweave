"""One-use OpenAlex request checks. No environment, client state or retry queue."""

from __future__ import annotations

import json
import re
from contextlib import closing, contextmanager
from datetime import UTC, datetime, timedelta
from email.utils import format_datetime, parsedate_to_datetime
from html import unescape
from math import ceil
from urllib.parse import unquote

HOST = "api.openalex.org"
SOURCES = ("openalex", "cnjournals")
UNSAFE_MESSAGE = "OpenAlex 返回内容未通过安全检查，已拒收。"


def validate_openalex_key(value: str) -> None:
    """Validate the unmodified header value before starting *any* source."""
    if not (
        type(value) is str
        and 8 <= len(value) <= 256
        and re.fullmatch(r"[A-Za-z0-9._~+/-]+={0,2}", value)
    ):
        raise ValueError("OpenAlex 密钥格式无效。请填写 8 至 256 个允许的 ASCII 字符，不含空白或前缀。")


class AccessDenied(ValueError):
    def __init__(self, code):
        self.code = code if type(code) is int and code in (401, 403) else "401/403"
        super().__init__(f"OpenAlex 拒绝访问（{self.code}）。请检查授权后重新预览，未切换访问方式。")


class UnsafeResponse(ValueError):
    pass


def options(key):
    """Keep the anonymous transport's original call signature."""
    return {"openalex_api_key": key} if key is not None else {}


def _contains(text, key):
    # Check decoded JSON keys as well as values. Metadata parsers can decode
    # HTML entities and strip tags, and a URL can percent-encode a token.
    token = key.casefold()
    for _ in range(3):
        if token in text.casefold():
            return True
        decoded = unescape(unquote(text))
        if decoded == text:
            break
        text = decoded
    return token in re.sub(r"<[^<>]*>|[\x00-\x08\x0b-\x1f\x7f]", "", text).casefold()


def check_public(data, key):
    """Reject overlaps, even on sibling URLs, before any request is dispatched."""
    if key is None:
        return
    validate_openalex_key(key)
    if _contains(json.dumps(data, ensure_ascii=False), key):
        raise ValueError("公开检索条件不能包含 OpenAlex 密钥，请检查并重新预览。")


def headers(host, target, key):
    if key is None:
        return {}
    if host != HOST or not target.startswith(("/works?", "/works/doi:10.", "/sources?")):
        raise ValueError("仅允许向固定 OpenAlex 题录接口发送认证信息。")
    check_public(target, key)
    return {"Authorization": "Bearer " + key}


@contextmanager
def connection(client, key):
    """Keep request diagnostics and reflected transport exceptions out of caller logs."""
    try:
        with closing(client):
            if key is not None and hasattr(client, "set_debuglevel"):
                client.set_debuglevel(0)
            yield client
    except Exception as exc:
        if key is not None and _contains(str(exc), key):
            raise UnsafeResponse(UNSAFE_MESSAGE) from None
        raise


def check_response(host, response, key):
    """On errors inspect only the status and a bounded retry hint. Never read error bodies."""
    if host == HOST and response.status in (401, 403):
        raise AccessDenied(response.status)
    if response.status == 429:
        headers = getattr(response, "headers", {})
        # Retry-After is a single hint, not a list. A repeated field is ambiguous
        # and a valid HTTP date itself contains a comma.
        if hasattr(headers, "get_all") and len(headers.get_all("Retry-After", [])) != 1:
            raise RateLimited
        raise RateLimited(headers.get("Retry-After"))
    if key is None or response.status != 200:
        return
    for name, value in getattr(response, "headers", {}).items():
        if _contains(str(name), key) or _contains(str(value), key):
            raise UnsafeResponse(UNSAFE_MESSAGE)


def reflected(data, key):
    # Check both input metadata (including unused fields) and the final projection,
    # where normalization or combining fields may have reconstructed a token.
    return key is not None and _contains(json.dumps(data, ensure_ascii=False), key)


def decode(body, key):
    if key is None:
        return json.loads(body)
    if key.encode("ascii").lower() in body.lower():
        raise UnsafeResponse(UNSAFE_MESSAGE)
    result = json.loads(body)
    if reflected(result, key):
        raise UnsafeResponse(UNSAFE_MESSAGE)
    return result


class RateLimited(ValueError):
    def __init__(self, delay=None):
        super().__init__("上游限流")
        self.seconds = None
        if not isinstance(delay, str):
            return
        if re.fullmatch("[0-9]{1,6}", delay):
            self.seconds = int(delay)
        elif re.fullmatch(r"[A-Za-z]{3}, \d\d [A-Za-z]{3} \d{4} \d\d:\d\d:\d\d GMT", delay):
            try:
                instant = parsedate_to_datetime(delay)
                if format_datetime(instant, usegmt=True) != delay:
                    return
                delta = instant - datetime.now(UTC)
            except (ValueError, TypeError, OverflowError):
                return
            self.seconds = max(0, ceil(delta.total_seconds()))


def retry_info(seconds):
    if type(seconds) is not int or not 0 <= seconds < 1_000_000:
        return {}, "上游限流，请稍后重新预览。未自动重试或切换来源。"
    at = datetime.now(UTC) + timedelta(seconds=seconds)
    if at.microsecond:
        at = (at + timedelta(seconds=1)).replace(microsecond=0)
    return (
        {"retry_after_seconds": seconds, "retry_at": at.isoformat()},
        (
            f"上游限流。请等待约 {(seconds + 59) // 60} 分钟，最早于 {at:%Y-%m-%d %H:%M:%S} UTC "
            "重新预览并确认。未自动重试或切换来源。"
        ),
    )
