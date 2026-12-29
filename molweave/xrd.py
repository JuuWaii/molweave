"""On-demand local powder patterns. No external computation before explicit save."""

from threading import BoundedSemaphore
from typing import Annotated, Literal

from fastapi import Request, Response
from pydantic import Field
from starlette.concurrency import run_in_threadpool

from . import powder, storage, xrd_export
from . import xrd_records as records
from .assistant._protocol import decode
from .compute import _it92
from .models import Payload
from .storage import Conflict

ACTIONS = ("/xrd/preview", "/xrd/save", "/xrd/result", "/xrd/download")
MAX_BYTES = 2048
INVALID = "请选择原始三维晶胞。波长 0.5–3 Å，2θ 起止角须在 0–165° 内且递增。请勿附加其他数据。"
_SCOPE = "xrd"
_BAD = (
    ValueError,
    TypeError,
    KeyError,
    IndexError,
    AttributeError,
    ArithmeticError,
    OSError,
    RecursionError,
    storage.Missing,
)
RunId = Annotated[str, Field(pattern="^[0-9a-f]{12}$")]
Token = Annotated[str, Field(pattern="^[a-zA-Z0-9_-]{32}$")]
Mode = Literal["geometry", "it92"]


class Context(Payload):
    system_id: str = Field(pattern="^s[1-8]$")
    plan_id: str | None = Field(min_length=1, max_length=128)
    updated_at: str = Field(min_length=1, max_length=64)


class Query(Context):
    wavelength: float = Field(ge=0.5, le=3, allow_inf_nan=False)
    two_theta_min: float = Field(ge=0, lt=165, allow_inf_nan=False)
    two_theta_max: float = Field(gt=0, le=165, allow_inf_nan=False)

    def settings(self):
        return {k: getattr(self, k) for k in records.SETTINGS}


class Save(Query):
    mode: Mode
    consent: bool
    preview_id: Token


class Result(Context):
    run_id: RunId


class Download(Query):
    run_id: RunId | None
    mode: Mode
    preview_id: Token


def _show(p, pattern, previews, target):
    data = pattern.data
    fresh = data["run_id"] is None
    if fresh:
        limitation = records.capacity(p, pattern, "geometry")
        ok, detail = _it92.capability(data["elements"], target)
        if not data["reflection_count"]:
            ok, detail = False, "窗口内没有反射。可保留几何结果或扩大范围。"
        shortage = limitation or records.capacity(p, pattern, "it92")
        if shortage:
            ok, detail = False, shortage
    else:
        limitation = "已保存"
        ok, detail = False, "已重新核对输入和保存的记录。回看不调用外部程序。"
    scope = (_SCOPE, p["id"])
    previews.discard_scope(scope)
    key = previews.issue(_SCOPE, p, pattern.receipt(p, target), scope=scope)["preview_id"]
    return dict(
        **data,
        updated_at=p["updated_at"],
        plan_id=p["selected_plan_id"],
        available=ok,
        can_save=not limitation,
        detail=detail,
        timeout_seconds=_it92.TIMEOUT,
        limitations=powder.LIMITATIONS,
        preview_id=key,
        expires_in=previews.TTL,
    )


def register(app, route, store, jobs, previews):
    slots = BoundedSemaphore(2)

    def dispatch(pid, q, p):
        if isinstance(q, Result):
            return _show(p, records.replay(store, p, q), previews, None)
        if isinstance(q, Download):
            pattern = (
                records.replay(store, p, q) if q.run_id else records.prepare(store, p, q, q.settings())
            )
            data = pattern.data
            if q.mode != data["mode"] or any(data[k] != v for k, v in q.settings().items()):
                raise Conflict("来源记录或参数与显示的结果不同，请重新打开。")
            proof = pattern.receipt(p, None if q.run_id else _it92.target())
            previews.verify(_SCOPE, p, proof, q.preview_id)
            raw = xrd_export.archive(pattern)
            records.unchanged(store, p, q, pattern.origin)
            previews.verify(_SCOPE, p, proof, q.preview_id)
            return Response(
                raw,
                media_type="application/zip",
                headers={"Content-Disposition": 'attachment; filename="MolWeave-xrd.zip"'},
            )
        if isinstance(q, Save):
            try:
                if not q.consent:
                    raise storage.Forbidden("请核对三维完整占位和本次操作，再明确确认保存。")
                pattern = records.prepare(store, p, q, q.settings())
                target = _it92.target()
                previews.consume(_SCOPE, p, pattern.receipt(p, target), q.preview_id)
            finally:
                previews.discard(q.preview_id)
            records.save(store, p, q, pattern, target)
            return {"project": storage.public_project(p), "view": _show(p, pattern, previews, None)}
        return _show(p, records.prepare(store, p, q, q.settings()), previews, _it92.target())

    def respond(pid, q):
        if not slots.acquire(blocking=False):
            raise Conflict("已有粉末衍射请求正在处理，请在完成后再试。")
        try:
            with jobs.writing(pid) as p:
                try:
                    return dispatch(pid, q, p)
                except powder.Unsupported:
                    raise
                except _BAD:
                    raise Conflict(
                        "粉末衍射记录、原始晶胞或本机计算输出未通过核对。请检查原件并重新预览。"
                    ) from None
        finally:
            slots.release()

    def endpoint(model):
        async def action(pid: str, request: Request):
            raw = await request.body()
            try:
                if len(raw) > MAX_BYTES:
                    raise ValueError
                q = model.model_validate(decode(raw.decode("utf-8")))
            except (ValueError, TypeError, RecursionError, OverflowError):
                raise ValueError(INVALID) from None
            return await run_in_threadpool(respond, pid, q)

        return action

    for suffix, model in zip(ACTIONS, (Query, Save, Result, Download), strict=True):
        app.post(route + suffix)(endpoint(model))
