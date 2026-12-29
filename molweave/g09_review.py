"""Bounded, in-memory review of one local Gaussian file or a named exercise."""

import base64
import threading

from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from .assistant._protocol import decode
from .storage import Conflict

MAX_BYTES = 5_600_000


def payload(body, extra, examples, invalid):
    try:
        q = decode(body.decode("utf-8"))
        if type(q) is not dict:
            raise ValueError
        if q.keys() == extra | {"example"}:
            return q, examples[q["example"]]
        if q.keys() == extra | {"content_base64"} and type(q["content_base64"]) is str:
            encoded = q.pop("content_base64")
            data = base64.b64decode(encoded, validate=True)
            if data and base64.b64encode(data).decode("ascii") == encoded:
                return q, data
    except (ValueError, KeyError, TypeError, OverflowError, RecursionError):
        pass
    raise ValueError(invalid)


def register(app, previews, *, kind, actions, invalid, busy, handle, max_bytes=MAX_BYTES):
    slot = threading.BoundedSemaphore(1)

    async def respond(req: Request):
        if not slot.acquire(blocking=False):
            raise Conflict(busy)
        try:
            if req.url.path == actions[0]:
                previews.discard_scope((kind,))
            body = bytearray()
            async for block in req.stream():
                if len(body) + len(block) > max_bytes:
                    return JSONResponse({"error": invalid}, status_code=413)
                body.extend(block)
            if len(body) != int(req.headers["content-length"]):
                raise ValueError(invalid)
            return await run_in_threadpool(handle, previews, body, req.url.path)
        finally:
            slot.release()

    for path in actions:
        app.post(path)(respond)
