"""Local MSD review. Keep only scoped digests, never a trajectory or a path."""

import re
import threading
from hashlib import sha256

from fastapi import Request
from fastapi.responses import JSONResponse, Response
from starlette.concurrency import run_in_threadpool

from . import __version__, msd_export
from .assistant._protocol import decode
from .ensemble import msd, rdf
from .storage import Conflict, encode

KIND = "lammps-msd"
ACTIONS = tuple("/api/lammps-msd/" + op for op in ("inspect", "view", "download"))
INSPECT, VIEW, DOWNLOAD = ACTIONS
MAX_BYTES = 2 * rdf.MAX_BYTES + 4096
INVALID = (
    "请仅提交一份完整 UTF-8 的 LAMMPS dump（≤8 MiB）或本页教学示例和核对条件，无需路径、项目或密钥。"
)
_STANDALONE = {"id": KIND, "selected_plan_id": None, "updated_at": __version__}
_OPTIONS = ("units", "timestep", "first", "last", "atom_type")
_TICKET = re.compile(r"[a-zA-Z0-9_-]{32}")


def _payload(body, path):
    try:
        # A flat object and a numeric file. No reason for a large JSON tree.
        if body.count(b",") > 32 or body.count(b"{") != 1 or b"[" in body:
            raise ValueError
        q = decode(body.decode("utf-8"))
        if type(q) is not dict or not re.fullmatch(r"[0-9a-f]{32}", q.get("editor", "")):
            raise ValueError
        source = "example" if "example" in q else "text"
        fields = {"editor", source}
        if path != INSPECT:
            fields.update(("inspect_id", "source_sha256", "confirmed", *_OPTIONS))
        if path == DOWNLOAD:
            fields.update(("preview_id", "confirm_export"))
        if fields != q.keys() or not isinstance(q[source], str):
            raise ValueError
        return q, msd.EXAMPLES[q[source]] if source == "example" else q[source]
    except (ValueError, TypeError, KeyError, RecursionError, OverflowError):
        raise ValueError(INVALID) from None


def _ticket(key):
    if not isinstance(key, str) or not _TICKET.fullmatch(key):
        raise Conflict("核对已失效，请重新读取轨迹并确认。")
    return key


def _handle(previews, body, path):
    q, text = _payload(body, path)
    editor = q["editor"]
    scope = (KIND, editor)
    inspection = (*scope, "inspect")
    if path == INSPECT:
        previews.discard_scope(scope)
        previews.discard_scope(inspection)
    source = msd.parse(text)
    receipt = dict(version=__version__, **source.summary())
    origin = {
        "editor": editor,
        "example": q.get("example"),
        "summary": sha256(encode(receipt)).hexdigest(),
    }
    if path == INSPECT:
        token = previews.issue(KIND, _STANDALONE, origin, scope=inspection)
        return dict(receipt, editor=editor, inspect_id=token["preview_id"], expires_in=previews.TTL)
    if q["source_sha256"] != source.source_sha256:
        raise Conflict("轨迹与核对时的字节不一致，请重新读取原文件。")
    inspected = _ticket(q["inspect_id"])
    if path == VIEW:
        previews.verify(KIND, _STANDALONE, origin, inspected)
        previews.discard_scope(scope)
    if q["confirmed"] is not True:
        raise ValueError("请先确认使用权限、单位、每步时长、选段与展开坐标来源。")
    if path == DOWNLOAD:
        key = _ticket(q["preview_id"])
        if q["confirm_export"] is not True:
            raise ValueError("请另行确认导出均方位移、采样条件、原步号与来源摘要。")
    report = dict(version=__version__, **msd.analyze(source, **{k: q[k] for k in _OPTIONS}))
    proof = {"origin": origin, "inspect_id": inspected, "report": sha256(encode(report)).hexdigest()}
    if path == VIEW:
        previews.verify(KIND, _STANDALONE, origin, inspected)
        issued = previews.issue(KIND, _STANDALONE, proof, scope=scope)
        return dict(report, editor=editor, preview_id=issued["preview_id"], expires_in=previews.TTL)
    # A fresh result has its own lifetime and binds the original inspection.
    # Re-inspecting the same editor retires both tickets.
    previews.verify(KIND, _STANDALONE, proof, key)
    payload = msd_export.archive(report)
    previews.verify(KIND, _STANDALONE, proof, key)
    return Response(
        payload,
        media_type="application/zip",
        headers={"Content-Disposition": 'attachment; filename="MolWeave-LAMMPS-MSD.zip"'},
    )


def register(app, previews):
    slot = threading.BoundedSemaphore(1)

    async def respond(req: Request):
        if not slot.acquire(blocking=False):
            raise Conflict("本机正在核对另一份均方位移，请稍后再试。")
        try:
            body = bytearray()
            async for part in req.stream():
                if len(body) + len(part) > MAX_BYTES:
                    return JSONResponse({"error": INVALID}, status_code=413)
                body.extend(part)
            if len(body) != int(req.headers["content-length"]):
                raise ValueError(INVALID)
            return await run_in_threadpool(_handle, previews, body, req.url.path)
        except rdf.SizeLimit as exc:
            return JSONResponse({"error": str(exc)}, status_code=413)
        finally:
            slot.release()

    for path in ACTIONS:
        app.post(path)(respond)
