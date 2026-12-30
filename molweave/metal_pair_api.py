"""Same-origin vertical spin workflow, separate from preparation and generic job inputs."""

from __future__ import annotations

import threading
from contextlib import nullcontext

from fastapi import Request
from starlette.concurrency import run_in_threadpool

from . import complete_model, metal_compare, metal_spin
from . import metal_pair as pair
from . import metal_pair_store as records
from . import metal_spin_api as sheet
from .assistant._protocol import decode
from .storage import Conflict, Missing

MAX_BYTES = sheet.MAX_BYTES
INVALID = pair.BAD
_MODELS = {
    "run-preview": pair.Preview,
    "run": pair.Run,
    "run-revoke": complete_model.Ticket,
    "history": sheet.Inspect,
    "result": pair.Result,
    "cancel": pair.Cancel,
    **metal_compare.MODELS,
}
ACTIONS = tuple(f"/metal-spin/{k}" for k in _MODELS)


def _respond(pid, action, q, store, jobs, previews):
    if action in metal_compare.MODELS:
        return metal_compare.respond(pid, action, q, store, jobs, previews)
    if action == "run-revoke":
        previews.revoke(q.preview_id, scope=(pair.KIND, pid))
        return {"revoked": True}
    if action == "run":
        try:
            return jobs.submit(pid, q, previews=previews)
        finally:
            previews.discard(q.preview_id, scope=(pair.KIND, pid))
    if action == "cancel":
        return jobs.cancel_metal(pid, q)
    active = jobs.metal_active(pid) if action == "history" else None
    with nullcontext(store.load(pid)) if active else jobs.writing(pid) as p:
        pair.current(p, q)
        if action == "run-preview":
            return pair.preview(store, p, q, previews)
        if action == "result":
            return pair.result(store, p, q)
        metal_spin.inspect(store, p)
        history, _ = records.history(store, p)
        return {"active": active, "history": history, "max_runs": records.METAL_LIMIT}


def register(app, route, store, jobs, previews):
    capacity = threading.BoundedSemaphore(2)

    def respond(pid, action, body):
        args = None
        try:
            args = decode(body.decode("utf-8"))
            q = _MODELS[action].model_validate(args)
        except (TypeError, ValueError, RecursionError, OverflowError):
            if (
                action in ("run", "compare-export")
                and isinstance(args, dict)
                and isinstance(args.get("preview_id"), str)
            ):
                kind = pair.KIND if action == "run" else metal_compare.KIND
                previews.discard(args["preview_id"], scope=(kind, pid))
            if action in metal_compare.MODELS:
                raise ValueError(
                    "请选择本项目一份成功记录，或各选一份 PBE 和 PBE0。请重新复核后确认。"
                ) from None
            raise ValueError(pair.BAD) from None
        try:
            return _respond(pid, action, q, store, jobs, previews)
        except metal_spin.Invalid:
            raise
        except (
            OSError,
            LookupError,
            TypeError,
            ValueError,
            AttributeError,
            ArithmeticError,
            RecursionError,
            Missing,
        ):
            raise Conflict(records.DAMAGED) from None

    def endpoint(action):
        async def post(pid: str, request: Request):
            heavy = action not in ("cancel", "run-revoke", "compare-revoke")
            if heavy and not capacity.acquire(blocking=False):
                raise Conflict("正在核对其他两态记录，请稍后重试。")
            try:
                return await run_in_threadpool(respond, pid, action, await request.body())
            finally:
                if heavy:
                    capacity.release()

        return post

    for action, suffix in zip(_MODELS, ACTIONS, strict=True):
        app.post(route + suffix)(endpoint(action))
