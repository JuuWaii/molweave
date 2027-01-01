"""Short-lived read-only reviews of a minima ZIP plus a bounded set of files."""

from __future__ import annotations

import re
from dataclasses import dataclass

from fastapi import Response
from starlette.responses import JSONResponse

from . import end_replay, path_neb, path_seed, report_check
from ._report_zip import digest
from .complete_model import Ticket
from .storage import Conflict, encode

_SIZES = "x-molweave-sizes"
_KEY = "x-molweave-preview"
_SHA = "x-molweave-sha256"
_CONFIRM = "x-molweave-check"
_EXPORT = "x-molweave-export"


@dataclass(frozen=True)
class Delivery:
    scope: tuple[str]
    kind: str
    count: tuple[int, ...]
    cap: int
    item: str
    invalid: str
    filename: str

    @property
    def maximum(self):
        return end_replay.MAX_UPLOAD + max(self.count) * self.cap

    def sizes(self, h):
        values = h.getlist(_SIZES)
        if len(values) != 1:
            return ()
        parts = values[0].split(",", max(self.count) + 1)
        if len(parts) - 1 not in self.count or not all(
            re.fullmatch(r"[1-9][0-9]{0,9}", s) for s in parts
        ):
            return ()
        return tuple(map(int, parts))

    def discard_size(self, h):
        sizes = self.sizes(h)
        if not sizes or sizes[0] > end_replay.MAX_UPLOAD or max(sizes[1:]) > self.cap:
            return 0
        return sum(sizes)

    def headers(self, req, error):
        h = req.headers
        if h.getlist("content-type") != ["application/octet-stream"]:
            return error(415, self.invalid)
        saving = req.url.path.endswith("/download")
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
            or not self.sizes(h)
            or saving
            and (h[_EXPORT] != "confirm" or not re.fullmatch("[a-zA-Z0-9_-]{32}", h[_KEY]))
        ):
            return error(422, self.invalid)
        return None

    def check_size(self, req, length, error):
        original, *extras = self.sizes(req.headers)
        if length > self.maximum or original > end_replay.MAX_UPLOAD:
            return error(413, f"末态频率 ZIP 限 48 MiB，每份{self.item}限 2 MiB。")
        for index, size in enumerate(extras, 1):
            if size > self.cap:
                return error(413, f"第 {index} 份{self.item}超过 2 MiB。")
        if original + sum(extras) != length:
            return error(422, "文件字节数与总长度不符，请重新选择。")
        return None

    def _review(self, source, h, previews, renderer):
        original, *sizes = self.sizes(h)
        source.seek(original)
        parts = tuple(source.read(size) for size in sizes)
        source.truncate(original)
        source.seek(0)
        report = end_replay.check(source, h[_SHA])
        result, *evidence = renderer.review(report, parts)
        # Bind order and all original file bytes, not just displayed quantities.
        proof = {"review": digest(encode(result)), "parts": [digest(p) for p in parts]}
        if _KEY not in h:
            issued = previews.issue(self.kind, path_seed._LOCAL, proof, scope=self.scope)
            return JSONResponse(
                {"result": result, "preview_id": issued["preview_id"], "expires_in": previews.TTL}
            )
        grant = (self.kind, path_seed._LOCAL, proof, h[_KEY])
        previews.verify_all([grant])
        blob = renderer.archive(result, *evidence)
        previews.consume_all([grant])
        return Response(
            blob,
            media_type="application/zip",
            headers={
                "Content-Disposition": f'attachment; filename="{self.filename}"',
                "X-MolWeave-Source-SHA256": result["sha256"],
                "X-MolWeave-Zip-SHA256": digest(blob),
            },
        )

    def register(self, app, previews, error, busy, routes, renderer, seconds):
        def receive(source, h):
            try:
                return self._review(source, h, previews, renderer)
            except Conflict:
                raise report_check.Mismatch("文件、选择次序或许可已变，请重新核对原件。") from None
            finally:
                if _KEY in h:
                    previews.discard(h[_KEY], scope=self.scope)

        def revoke(_, registry, action, q):
            registry.revoke(q.preview_id, scope=self.scope)
            return {"revoked": True}

        for route in routes:
            report_check.register_reader(
                app, error, route, receive, self.invalid, busy=busy, upload_seconds=seconds
            )
        actions = (f"/api/{self.scope[0]}/revoke",)
        path_neb.bind(
            app,
            None,
            previews,
            error,
            {"revoke": Ticket},
            actions,
            self.scope,
            revoke,
            invalid=self.invalid,
        )
