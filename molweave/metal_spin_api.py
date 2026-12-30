"""Small, same-origin requests. Rebuild a worksheet before each one-use export."""

from __future__ import annotations

import threading
from contextlib import ExitStack

from fastapi import Request
from pydantic import Field
from starlette.concurrency import run_in_threadpool
from starlette.responses import Response

from . import complete_model, metal_spin, metal_spin_files
from .assistant._protocol import decode
from .models import Payload
from .sdf_group import fingerprint
from .storage import Conflict, Forbidden, Missing

KIND = "metal-spin"
MAX_BYTES = 24 * 1024
INVALID = "请核对当前项目、中心、2–8 个供体、形式氧化数、配体假设及两种总多重度，编号和价态请填整数。"
STALE = "原项目、规划选择或几何已变化，请重新打开并核对原件。"


class Inspect(Payload):
    updated_at: str = Field(min_length=1, max_length=64)
    plan_id: str | None = Field(min_length=1, max_length=128)


class Preview(Inspect, metal_spin.Selection):
    source_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class Export(Preview, complete_model.Ticket):
    confirmed: bool


_MODELS = {"inspect": Inspect, "preview": Preview, "export": Export, "revoke": complete_model.Ticket}
ACTIONS = tuple(f"/{KIND}/{name}" for name in _MODELS)


def _respond(pid, q, store, jobs, previews):
    scope = KIND, pid
    with ExitStack() as stack:
        p = stack.enter_context(jobs.writing(pid))
        if isinstance(q, Export):
            stack.callback(previews.discard, q.preview_id, scope=scope)
            if not q.confirmed:
                raise Forbidden("请先明确确认下载包含坐标的配位与自旋准备单。")
        if p["id"] != pid or p["updated_at"] != q.updated_at or p["selected_plan_id"] != q.plan_id:
            raise Conflict(STALE)
        snapshot = fingerprint(p)
        if isinstance(q, Preview):
            choice = metal_spin.Selection.model_validate(
                q.model_dump(include=set(metal_spin.Selection.model_fields))
            )
            proof = {
                "snapshot": snapshot,
                "selection": choice.model_dump(),
                "source_sha256": q.source_sha256,
            }
            if isinstance(q, Export):
                previews.verify(KIND, p, proof, q.preview_id)
        structure = metal_spin.inspect(store, p)
        if isinstance(q, Preview):
            if q.source_sha256 != structure["source_sha256"]:
                raise Conflict(STALE)
            data = metal_spin.prepare(structure, choice)
            if isinstance(q, Export):
                blob = metal_spin_files.archive(data, p["systems"][0]["text"])
        # Catch both a changed manifest and a changed file at the final boundary.
        metal_spin.verify_files(store, p)
        if snapshot != fingerprint(store.load(pid)):
            raise Conflict(STALE)
        if isinstance(q, Export):
            previews.consume(KIND, p, proof, q.preview_id)
            return Response(
                blob,
                media_type="application/zip",
                headers={"Content-Disposition": 'attachment; filename="MolWeave-metal-spin.zip"'},
            )
        if isinstance(q, Preview):
            key = previews.issue(KIND, p, proof, scope=scope)["preview_id"]
            return {**data, "preview_id": key, "expires_in": previews.TTL}
        return structure


def register(app, route, store, jobs, previews):
    capacity = threading.BoundedSemaphore(2)

    def respond(pid, action, body):
        scope = KIND, pid
        args = None
        try:
            args = decode(body.decode("utf-8"))
            q = _MODELS[action].model_validate(args)
        except (ValueError, TypeError, RecursionError, OverflowError):
            if (
                action == "export"
                and isinstance(args, dict)
                and isinstance(args.get("preview_id"), str)
            ):
                previews.discard(args["preview_id"], scope=scope)
            raise ValueError(INVALID) from None
        if action == "revoke":
            previews.revoke(q.preview_id, scope=scope)
            return {"revoked": True}
        try:
            return _respond(pid, q, store, jobs, previews)
        except metal_spin.Invalid:
            raise
        except (
            LookupError,
            OSError,
            AttributeError,
            TypeError,
            ArithmeticError,
            RecursionError,
            ValueError,
            Missing,
        ):
            raise Conflict(metal_spin.SOURCE_ERROR) from None

    def endpoint(action):
        async def post(pid: str, request: Request):
            heavy = action != "revoke"
            if heavy and not capacity.acquire(blocking=False):
                raise Conflict("正在核对其他配位模型，请稍后再试。")
            try:
                return await run_in_threadpool(respond, pid, action, await request.body())
            finally:
                if heavy:
                    capacity.release()

        return post

    for action, suffix in zip(_MODELS, ACTIONS, strict=True):
        app.post(route + suffix)(endpoint(action))
