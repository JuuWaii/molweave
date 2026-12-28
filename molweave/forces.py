"""Local, read-only force maps for one explicitly selected single point."""

from typing import Literal

from fastapi import Request, Response
from pydantic import Field
from starlette.concurrency import run_in_threadpool

from . import force_export, force_records
from .assistant._protocol import decode
from .models import Payload
from .storage import Conflict, Missing

ACTIONS = ("/forces/preview", "/forces/download")
MAX_BYTES = 4096
INVALID = "请选择原项目内的气相 GFN2-xTB 或周期 CP2K 成功单点，不传入文件、坐标或力。"
_SCOPE = "atomic-forces"
_BAD = "不能复核此单点的结构、计算条件、输出或完整受力表。请重新打开项目并核对原始文件。"


class Query(Payload):
    updated_at: str = Field(min_length=1, max_length=64)
    plan_id: Literal["xtb-gfn2", "cp2k-pbe", "cp2k-pbe-d3"]
    engine: Literal["xtb", "cp2k"]
    run_id: str = Field(pattern="^[0-9a-f]{12}$")
    system_id: str = Field(pattern="^s[1-8]$")
    input_sha256: str = Field(pattern="^[0-9a-f]{64}$")
    output_sha256: str = Field(pattern="^[0-9a-f]{64}$")


class Download(Query):
    preview_id: str = Field(pattern="^[a-zA-Z0-9_-]{32}$")


def register(app, route, store, jobs, previews):
    def respond(pid, q):
        with jobs.writing(pid) as p:
            try:
                data, digest = force_records.read(store, p, q)
            except (
                KeyError,
                ValueError,
                TypeError,
                IndexError,
                ArithmeticError,
                RecursionError,
                OSError,
                AttributeError,
                StopIteration,
                Missing,
                Conflict,
                RuntimeError,
            ):
                raise Conflict(_BAD) from None
            receipt = {"binding": digest}
            if not isinstance(q, Download):
                key = previews.issue(_SCOPE, p, receipt)["preview_id"]
                return dict(data, preview_id=key, expires_in=previews.TTL)
            previews.verify(_SCOPE, p, receipt, q.preview_id)
        return Response(
            force_export.archive(data),
            media_type="application/zip",
            headers={"Content-Disposition": 'attachment; filename="MolWeave-forces.zip"'},
        )

    async def read(pid, req, model):
        try:
            raw = await req.body()
            if len(raw) > MAX_BYTES:
                raise ValueError
            q = model.model_validate(decode(raw.decode("utf-8")))
        except (ValueError, TypeError, RecursionError, OverflowError):
            raise ValueError(INVALID) from None
        return await run_in_threadpool(respond, pid, q)

    @app.post(route + ACTIONS[0])
    async def preview(pid: str, request: Request):
        return await read(pid, request, Query)

    @app.post(route + ACTIONS[1])
    async def download(pid: str, request: Request):
        return await read(pid, request, Download)
