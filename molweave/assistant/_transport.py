"""A single configured destination, no discovery, retries, proxies or redirects."""

from __future__ import annotations

import http.client
import ipaddress
import os
import queue
import re
import socket
import ssl
import threading
import time
from collections import deque
from contextlib import suppress
from dataclasses import dataclass
from urllib.parse import urlsplit

_MAX_BYTES = 128 * 1024
_MAX_PER_MINUTE = 6
_slots = threading.BoundedSemaphore(2)
_lock = threading.Lock()
_recent = deque()
_TIMEOUT = "AI 服务超时。请稍后重新预览并授权。"
_UNREACHABLE = "无法连接 AI 服务，请检查后端配置、网络和 TLS 证书。"
_CONFIG = "AI 地址或模型格式不安全。请使用 HTTPS 或本机回环 HTTP，地址不得包含凭据、查询或片段。"
_SECRET = re.compile(
    r"(?i)(?:^|[/_.-])(?:sk-[a-z0-9_-]{6,}|api[_-]?key|bearer|access[_-]?token)(?:$|[/_.-])"
)


@dataclass(frozen=True)
class Target:
    endpoint: str
    model: str
    local: bool
    provider: str = "custom"

    def options(self):
        options = {"stream": False, "max_tokens": 2048}
        if urlsplit(self.endpoint).hostname == "api.deepseek.com":
            options.update(thinking={"type": "disabled"}, response_format={"type": "json_object"})
        return options


def credential(key):
    if key is None or key == "":
        return ""
    if not isinstance(key, str) or not re.fullmatch(r"[a-zA-Z0-9._~+/:=-]{1,4096}", key):
        raise ValueError("请检查 AI 密钥格式，只填写密钥本身。")
    return key


def configuration():
    """Read only the three administrator settings. The credential is never part of Target."""
    raw = os.environ.get("MOLWEAVE_AI_BASE_URL", "")
    model = os.environ.get("MOLWEAVE_AI_MODEL", "")
    if not any(
        k in os.environ for k in ("MOLWEAVE_AI_BASE_URL", "MOLWEAVE_AI_MODEL", "MOLWEAVE_AI_API_KEY")
    ):
        return Target(
            "https://api.deepseek.com/v1/chat/completions", "deepseek-flash", False, "deepseek"
        ), ""
    if not raw or not model:
        raise ValueError("AI 自定义配置不完整。请同时配置 MOLWEAVE_AI_BASE_URL 和 MOLWEAVE_AI_MODEL。")
    key = credential(os.environ.get("MOLWEAVE_AI_API_KEY"))
    if (
        len(raw) > 512
        or not re.fullmatch(r"[a-zA-Z0-9.:/_~\[\]-]+", raw)
        or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9./_:+-]{0,127}", model)
        or _SECRET.search(raw)
        or _SECRET.search(model)
        or (key and key in raw + " " + model)
    ):
        raise ValueError(_CONFIG)
    try:
        url = urlsplit(raw)
        host = url.hostname
        port = url.port
    except ValueError:
        raise ValueError(_CONFIG) from None
    if not host or url.scheme not in ("http", "https") or port == 0:
        raise ValueError(_CONFIG)
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        if len(host) > 253 or any(
            not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", part) for part in host.split(".")
        ):
            raise ValueError(_CONFIG) from None
        local = host == "localhost"
        authority = host
    else:
        local = address.is_loopback
        authority = f"[{host}]" if address.version == 6 else host
    suffix = f":{port}" if port is not None else ""
    if url.netloc.lower() != authority + suffix or (url.scheme == "http" and not local):
        raise ValueError(_CONFIG)
    if host == "localhost" and url.scheme == "http":
        # Avoid resolving a name before sending a plaintext HTTP request.
        authority = "127.0.0.1"
    path = url.path.rstrip("/")
    if not re.fullmatch(r"(?:/[a-zA-Z0-9._~-]+)*", path) or {".", ".."}.intersection(path.split("/")):
        raise ValueError(_CONFIG)
    if not path.endswith("/chat/completions"):
        path += "/chat/completions"
    endpoint = f"{url.scheme}://{authority}{suffix}{path}"
    return Target(endpoint, model, local), key


def capabilities():
    try:
        target, key = configuration()
    except ValueError as exc:
        return {
            "available": False,
            "provider": "custom",
            "detail": str(exc),
            "endpoint": "",
            "model": "",
            "local": False,
            "has_key": False,
        }
    if target.provider == "deepseek":
        detail = "可选 DeepSeek 官方接口。仅在本次输入专用密钥并授权后连接。"
    elif target.local:
        detail = "本机回环接口，仍须逐次确认发送内容。"
    elif key:
        detail = "HTTPS 接口已配置。仅在逐次授权后连接。"
    else:
        detail = "HTTPS 接口已配置。每次请求需提供密钥并授权。"
    return {
        "available": True,
        "provider": target.provider,
        "detail": detail,
        "endpoint": target.endpoint,
        "model": target.model,
        "local": target.local,
        "has_key": bool(key),
    }


def _read(response):
    if response.status in (401, 403):
        return "AI 服务拒绝授权，请检查密钥和模型访问权限。"
    if response.status == 429:
        return "AI 服务请求过多或额度不足，请稍后再试。"
    if 300 <= response.status < 400:
        return "AI 服务返回重定向，已阻止跳转。请配置最终接口地址。"
    if response.status != 200:
        return f"AI 服务返回 HTTP {response.status}，请核对接口和模型设置。"
    if response.headers.get("Content-Encoding", "identity").lower() != "identity":
        return "AI 服务返回了不支持的编码。"
    if response.getheader("Content-Type") and response.headers.get_content_type() != "application/json":
        return "AI 服务没有返回 JSON，请核对接口地址。"
    size = response.getheader("Content-Length")
    if size is not None and (
        not re.fullmatch("[0-9]{1,10}", size) or int(size) > _MAX_BYTES or response.chunked
    ):
        return "AI 服务返回长度无效或超过 128 KiB。"
    payload = response.read(_MAX_BYTES + 1)
    if len(payload) > _MAX_BYTES or (size is not None and len(payload) != int(size)):
        return "AI 回复不完整或超过 128 KiB，请重新预览后再试。"
    return payload


def _acquire():
    with _lock:
        now = time.monotonic()
        while _recent and now - _recent[0] >= 60:
            _recent.popleft()
        if len(_recent) >= _MAX_PER_MINUTE or not _slots.acquire(blocking=False):
            raise RuntimeError("本机 AI 请求过于频繁。最多同时 2 次、每分钟 6 次，请稍后再试。")
        _recent.append(now)


def send(target, payload, key, timeout):
    """Bound the whole exchange, including slow DNS and trickled headers or bodies."""
    if type(timeout) is not int or not 1 <= timeout <= 120:
        raise ValueError("AI 超时须为 1 到 120 秒的整数。")
    if not target.local and not key:
        raise ValueError("远程 AI 服务需要管理员配置或本次输入密钥。")
    if len(payload) > 48 * 1024:
        raise ValueError("AI 预览内容过长，未发送。")
    url = urlsplit(target.endpoint)
    deadline = time.monotonic() + timeout
    done = queue.Queue(maxsize=1)
    cancelled = threading.Event()
    active = []

    def exchange():
        conn = None
        try:
            if url.scheme == "https":
                context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
                context.load_default_certs()
                conn = http.client.HTTPSConnection(
                    url.hostname, url.port, timeout=timeout, context=context
                )
            else:
                conn = http.client.HTTPConnection(url.hostname, url.port, timeout=timeout)
            conn.connect()
            active.append(conn.sock)
            if cancelled.is_set() or time.monotonic() >= deadline:
                return _TIMEOUT
            headers = {
                "Content-Type": "application/json",
                "Accept": "application/json",
                "Connection": "close",
            }
            if key:
                headers["Authorization"] = "Bearer " + key
            conn.request("POST", url.path, payload, headers=headers)
            with conn.getresponse() as response:
                return _read(response)
        except TimeoutError:
            return _TIMEOUT
        except (OSError, http.client.HTTPException, ValueError, OverflowError):
            return _UNREACHABLE
        finally:
            if conn is not None:
                conn.close()

    def run():
        result = _UNREACHABLE
        try:
            result = exchange()
        except Exception:  # noqa: BLE001
            # Avoid thread tracebacks containing headers or untrusted service data.
            result = _UNREACHABLE
        finally:
            _slots.release()
            done.put(result)

    _acquire()
    try:
        threading.Thread(target=run, daemon=True, name="molweave-ai").start()
    except RuntimeError:
        _slots.release()
        raise RuntimeError("暂时无法启动 AI 请求，请稍后再试。") from None
    try:
        result = done.get(timeout=max(0, deadline - time.monotonic()))
    except queue.Empty:
        cancelled.set()
        if active:
            with suppress(OSError):
                active[0].shutdown(socket.SHUT_RDWR)
        raise RuntimeError(_TIMEOUT) from None
    if isinstance(result, bytes):
        return result
    raise RuntimeError(result)
