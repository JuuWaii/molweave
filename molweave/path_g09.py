"""Read-only local G09 return. Four bounded raw parts, no multipart or upload cache."""

from __future__ import annotations

import re

from fastapi import Response
from starlette.responses import JSONResponse

from . import end_replay, path_g09_report, path_neb, path_seed, report_check
from ._report_zip import digest
from .complete_model import Ticket
from .compute._g09_path import MAX_LOG
from .storage import Conflict, encode

PREVIEW = "/api/path-g09/preview"
DOWNLOAD = "/api/path-g09/download"
UPLOADS = (PREVIEW, DOWNLOAD)
ACTIONS = ("/api/path-g09/revoke",)
MAX_BYTES = 1024
MAX_UPLOAD = end_replay.MAX_UPLOAD + 3 * MAX_LOG
UPLOAD_SECONDS = 30
SCOPE = ("path-g09",)
_KIND = "path-g09-return"
INVALID = "请仅提交同一份末态频率原包和三份完整标准输出，并单独确认本次本机核对。"
_LIMIT = "末态频率 ZIP 限 48 MiB，三份日志各限 2 MiB。"
_SIZES = "x-molweave-sizes"
_KEY = "x-molweave-preview"
_SHA = "x-molweave-sha256"
_CONFIRM = "x-molweave-check"
_EXPORT = "x-molweave-export"


def _sizes(h):
    values = h.getlist(_SIZES)
    if len(values) != 1 or not re.fullmatch(r"[1-9][0-9]{0,9}(?:,[1-9][0-9]{0,9}){3}", values[0]):
        return ()
    return tuple(map(int, values[0].split(",")))


def discard_size(h):
    """Even for an early rejection each part must have a known, allowed size."""
    sizes = _sizes(h)
    if not sizes or sizes[0] > end_replay.MAX_UPLOAD or max(sizes[1:]) > MAX_LOG:
        return 0
    return sum(sizes)


def headers(req, error):
    h = req.headers
    if h.getlist("content-type") != ["application/octet-stream"]:
        return error(415, "请通过三点日志核对入口提交原包与三份日志。")
    saving = req.url.path == DOWNLOAD
    allowed = {"x-molweave-token", _CONFIRM, _SHA, _SIZES}
    if saving:
        allowed.update((_KEY, _EXPORT))
    if (
        req.scope["query_string"]
        or any(k in h for k in ("authorization", "x-api-key", "content-disposition", "expect"))
        or any(k.startswith("x-molweave-") and k not in allowed for k in h)
        or any(len(h.getlist(k)) != 1 for k in allowed)
        or h[_CONFIRM] != "confirm"
        or not re.fullmatch("[a-f0-9]{64}", h[_SHA])
        or not _sizes(h)
        or saving
        and (h[_EXPORT] != "confirm" or not re.fullmatch("[a-zA-Z0-9_-]{32}", h[_KEY]))
    ):
        return error(422, INVALID)
    return None


def check_size(req, length, error):
    original, *logs = _sizes(req.headers)
    if length > MAX_UPLOAD or original > end_replay.MAX_UPLOAD:
        return error(413, _LIMIT)
    for index, size in enumerate(logs, 1):
        if size > MAX_LOG:
            return error(413, f"第 {index} 份日志超过 2 MiB。")
    if original + sum(logs) != length:
        return error(422, "四份文件的字节数与总长度不符，请重新选择。")
    return None


def _review(source, h, previews):
    original, *sizes = _sizes(h)
    source.seek(original)
    logs = tuple(source.read(size) for size in sizes)
    source.truncate(original)
    source.seek(0)
    report = end_replay.check(source, h[_SHA])
    result, inputs, parsed = path_g09_report.review(report, logs)
    # Bind order as seen and all raw SHA-256 values, including private lines
    # not in the archive. The ticket store only retains a digest.
    proof = {"review": digest(encode(result))}
    if _KEY not in h:
        issued = previews.issue(_KIND, path_seed._LOCAL, proof, scope=SCOPE)
        return JSONResponse(
            {"result": result, "preview_id": issued["preview_id"], "expires_in": previews.TTL}
        )
    grant = (_KIND, path_seed._LOCAL, proof, h[_KEY])
    previews.verify_all([grant])
    blob = path_g09_report.archive(result, inputs, parsed)
    previews.consume_all([grant])
    return Response(
        blob,
        media_type="application/zip",
        headers={
            "Content-Disposition": 'attachment; filename="MW-path-G09.zip"',
            "X-MolWeave-Source-SHA256": result["sha256"],
            "X-MolWeave-Zip-SHA256": digest(blob),
        },
    )


def register(app, previews, error, busy):
    def receive(source, h):
        try:
            return _review(source, h, previews)
        except Conflict:
            raise report_check.Mismatch("文件、选择次序或许可已变，请重新核对三份日志。") from None
        finally:
            if _KEY in h:
                previews.discard(h[_KEY], scope=SCOPE)

    def revoke(_, registry, action, q):
        registry.revoke(q.preview_id, scope=SCOPE)
        return {"revoked": True}

    for route in UPLOADS:
        report_check.register_reader(
            app, error, route, receive, INVALID, busy=busy, upload_seconds=UPLOAD_SECONDS
        )
    path_neb.bind(
        app, None, previews, error, {"revoke": Ticket}, ACTIONS, SCOPE, revoke, invalid=INVALID
    )
