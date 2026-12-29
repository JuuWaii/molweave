"""Transient local RDF review. No project, disk cache, external program or URL."""

import hashlib
import json
import re
import threading
from decimal import Decimal, InvalidOperation

from fastapi import Request
from fastapi.responses import JSONResponse, Response
from starlette.concurrency import run_in_threadpool

from . import __version__
from .ensemble import rdf
from .rdf_export import archive
from .storage import Conflict, encode

KIND = "periodic-rdf"
ACTIONS = tuple("/api/periodic-rdf/" + op for op in ("inspect", "view", "download"))
INSPECT, VIEW, DOWNLOAD = ACTIONS
MAX_BYTES = 2 * rdf.MAX_BYTES + 4096  # includes JSON escaping of tabs, newlines and quotes
INVALID = "请仅提交普通多帧 XYZ（UTF-8，≤8 MiB）与本页参数，不需要路径、项目或密钥。"
_STANDALONE = {"id": KIND, "selected_plan_id": None, "updated_at": __version__}
_OPTIONS = ("box", "center", "neighbor", "radius", "bins", "source_type")
_INPUT = {"editor", "text"}
_VIEW = _INPUT | set(_OPTIONS) | {"confirmed", "source_sha256"}
_DOWNLOAD = _VIEW | {"preview_id", "include_coordinates"}


def _object(pairs):
    data = dict(pairs)
    if len(data) != len(pairs):
        raise ValueError
    return data


def _number(token):
    if len(token) > 48:
        raise ValueError
    value = Decimal(token)
    if not value.is_finite():
        raise ValueError
    return value


def _payload(body, path):
    try:
        # The input has only one small array. Bound attempts to expand many
        # nested objects / millions of scalars before constructing the tree.
        if body.count(b",") > 131072 or body.count(b"{") + body.count(b"[") > 16384:
            raise ValueError
        q = json.loads(
            body.decode("utf-8"),
            object_pairs_hook=_object,
            parse_float=_number,
            parse_int=lambda token: int(token) if len(token) <= 16 else _number(token),
            parse_constant=_number,
        )
        if (
            type(q) is not dict
            or not isinstance(q.get("editor"), str)
            or not re.fullmatch("[a-f0-9]{32}", q["editor"])
        ):
            raise ValueError
        if path == INSPECT and q.keys() == {"editor", "example"} and q["example"] is True:
            return q
        expected = {INSPECT: _INPUT, VIEW: _VIEW, DOWNLOAD: _DOWNLOAD}[path]
        if q.keys() != expected or type(q["text"]) is not str:
            raise ValueError
        return q
    except (ValueError, RecursionError, InvalidOperation, OverflowError):
        raise ValueError(INVALID) from None


def _handle(previews, body, path):
    q = _payload(body, path)
    scope = (KIND, q["editor"])
    if path != DOWNLOAD:
        previews.discard_scope(scope)
    if path == INSPECT and "example" in q:
        return dict(rdf.parse(rdf.EXAMPLE).summary(), text=rdf.EXAMPLE)
    if path != INSPECT and q["confirmed"] is not True:
        raise ValueError("请先确认使用权限、采样来源、Å 单位、帧与恒定三向周期正交盒。")
    if path == DOWNLOAD:
        if q["include_coordinates"] is not True:
            raise ValueError("请确认导出全部坐标、参数与来源摘要。")
        if not isinstance(q["preview_id"], str) or not re.fullmatch(
            "[A-Za-z0-9_-]{32}", q["preview_id"]
        ):
            raise Conflict("请重新计算后核对。")
    try:
        series = rdf.parse(q["text"], keep_snapshot=path == DOWNLOAD)
    except rdf.SizeLimit as exc:
        return JSONResponse({"error": str(exc)}, status_code=413)
    if path == INSPECT:
        return series.summary()
    if q["source_sha256"] != series.source_sha256:
        raise Conflict("XYZ 与核对时不同，请重新读取并确认。")
    view = rdf.analyze(series, **{name: q[name] for name in _OPTIONS})
    # The view includes the exact UTF-8 input hash, normalized arguments, and
    # every result. Retain just the expiring digest, never the body or positions.
    proof = {"editor": q["editor"], "result": hashlib.sha256(encode(view)).hexdigest()}
    if path == VIEW:
        key = previews.issue(KIND, _STANDALONE, proof, scope=scope)["preview_id"]
        return dict(view, preview_id=key, expires_in=previews.TTL)
    previews.verify(KIND, _STANDALONE, proof, q["preview_id"])
    payload = archive(view, series.snapshot)
    previews.verify(KIND, _STANDALONE, proof, q["preview_id"])
    return Response(
        payload,
        media_type="application/zip",
        headers={"Content-Disposition": 'attachment; filename="MolWeave-periodic-rdf.zip"'},
    )


def register(app, previews):
    slot = threading.BoundedSemaphore(1)

    async def respond(req: Request):
        if not slot.acquire(blocking=False):
            raise Conflict("本机正在核对另一份周期轨迹，请稍后重试。")
        try:
            body = bytearray()
            async for chunk in req.stream():
                if len(body) + len(chunk) > MAX_BYTES:
                    raise ValueError(INVALID)
                body.extend(chunk)
            if len(body) != int(req.headers["content-length"]):
                raise ValueError(INVALID)
            return await run_in_threadpool(_handle, previews, body, req.url.path)
        finally:
            slot.release()

    for path in ACTIONS:
        app.post(path)(respond)
