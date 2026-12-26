"""Opt-in explanations. The server binds consent to a fresh, recomputed preview."""

from __future__ import annotations

from . import _transport
from ._protocol import decode, encode, instruction, messages, parse_response
from ._results import (
    ALPB,
    FREQUENCIES,
    alpb_payload,
    distance_payload,
    frequency_payload,
    relaxation_payload,
    released,
    summarize,
    trajectory_payload,
)
from ._transport import capabilities, configuration, credential

__all__ = ["advise", "capabilities", "preview"]


def preview(
    project: dict, plan: dict, *, include_system: bool = False, run_id: str | None = None
) -> dict:
    """Build the exact messages offline. Never preview secrets, headers or project files."""
    target, key = configuration()
    summary = None if run_id is None else summarize(project, plan, run_id)
    content, evidence_ids, warnings = messages(project, plan, include_system, summary=summary)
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
    if summary is not None:
        # Workflow binds the local run selector to the ticket outside the model client.
        data.update(mode="result", result_summary=summary)
        if any(
            isinstance(identifier, str) and len(identifier) >= 8 and identifier in content[1]["content"]
            for identifier in (project.get("id"), run_id)
        ):
            raise ValueError("请移除体系名称或方向中的内部标识后重试。")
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
        mode = view.get("mode", "plan")
        result = mode == "result"
        required = {"result_summary" if result else "plan", "evidence"}
        if (
            mode not in ("plan", "result")
            or ("result_summary" in view) != result
            or (result and not isinstance(view["result_summary"], dict))
            or (result and encode(view["result_summary"]) != encode(data["result_summary"]))
            or (
                result
                and (data["result_summary"].get("geometry") == "relaxed")
                != (data["result_summary"]["engine"] == "xtb-relax")
            )
            or role != instruction("system" in data, summary=view.get("result_summary"))
            or user["role"] != "user"
            or set(data) - {"system"} != required
            or [r["id"] for r in data["evidence"]] != view["evidence_ids"]
            or set(user) != {"role", "content"}
        ):
            raise ValueError
        if result:
            summary = view["result_summary"]
            # Restricted tasks permit only the exact canonical summary and empty evidence.
            allowed = None
            if summary["engine"] == ALPB or "convention" in summary or "solvent" in summary:
                allowed = alpb_payload(summary["solvent"], summary["delta_kj_mol"])
            elif summary.get("batch_source") == "distance" or "lowest_at_boundary" in summary:
                allowed = distance_payload(summary)
            elif summary.get("batch_source") == "trajectory":
                allowed = trajectory_payload(summary)
            elif summary["engine"] == FREQUENCIES:
                allowed = frequency_payload(
                    summary["max_force_eh_bohr"],
                    summary,
                    source_precision=summary.get("source_precision", "standard"),
                    from_distance=released(summary),
                )
            elif summary["engine"] == "xtb-relax":
                allowed = relaxation_payload(summary, from_distance=released(summary))
            if allowed is not None and user["content"] != encode(
                {"result_summary": allowed, "evidence": []}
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
    return parse_response(
        raw, preview["evidence_ids"], (key, preset), summary=preview.get("result_summary")
    )
