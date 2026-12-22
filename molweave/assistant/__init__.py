"""Opt-in plan explanations. The server binds consent to a fresh, recomputed preview."""

from __future__ import annotations

from . import _transport
from ._protocol import decode, encode, instruction, messages, parse_response
from ._transport import capabilities, configuration, credential

__all__ = ["advise", "capabilities", "preview"]


def preview(project: dict, plan: dict, *, include_system: bool = False) -> dict:
    """Build the exact messages offline. Never preview secrets, headers or project files."""
    target, key = configuration()
    content, evidence_ids, warnings = messages(project, plan, include_system)
    options = target.options()
    if not target.local:
        warnings.append("请求会发往所示第三方，可能产生费用并由服务商留存。")
    if not key and not target.local:
        warnings.append("尚未配置服务密钥，请在本次确认时输入。")
    data = {
        "endpoint": target.endpoint,
        "provider": target.provider,
        "model": target.model,
        "local": target.local,
        "messages": content,
        "options": options,
        "evidence_ids": evidence_ids,
        "warnings": warnings,
    }
    raw = encode(data)
    if key and key in raw:
        raise ValueError("AI 预览可能含敏感信息，未生成。")
    if len(raw.encode("utf-8")) > 48 * 1024:
        raise ValueError("AI 预览过长，未生成。")
    return data


def _body(view, target):
    # Browser messages are never accepted. Also reject changes to a server preview.
    try:
        if (
            view["endpoint"] != target.endpoint
            or view["provider"] != target.provider
            or view["model"] != target.model
            or view["local"] is not target.local
            or view["options"] != target.options()
        ):
            raise ValueError
        role, user = view["messages"]
        data = decode(user["content"])
        if (
            role != instruction("system" in data)
            or user["role"] != "user"
            or set(data) - {"plan", "evidence", "system"}
            or [r["id"] for r in data["evidence"]] != view["evidence_ids"]
            or set(user) != {"role", "content"}
        ):
            raise ValueError
        return encode(dict(model=target.model, messages=[role, user], **target.options()))
    except (ValueError, TypeError, KeyError, RecursionError, OverflowError):
        raise ValueError("AI 配置或预览已变化，请重新预览并确认。") from None


def advise(preview: dict, *, api_key: str | None = None, timeout: int = 45) -> dict:
    """Only call after the server has authorized this specific preview for one request."""
    target, preset = configuration()
    key = credential(api_key) or preset
    payload = _body(preview, target)
    if any(secret and secret in payload for secret in (key, preset)):
        raise ValueError("AI 消息可能含敏感信息，未发送。")
    raw = _transport.send(target, payload.encode("utf-8"), key, timeout)
    return parse_response(raw, preview["evidence_ids"], (key, preset))
