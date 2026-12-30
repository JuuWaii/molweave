"""PUG REST confirmations and bounded in-memory results, independent of all projects."""

from __future__ import annotations

import hashlib
import secrets
import threading
from collections import OrderedDict
from dataclasses import dataclass
from http.client import HTTPException
from time import monotonic
from typing import Annotated, Literal

from fastapi import Request, Response
from pydantic import Field
from starlette.concurrency import run_in_threadpool

from . import __version__, storage
from . import pubchem_data as data
from . import pubchem_http as http
from .assistant._protocol import decode
from .consent import Previews
from .literature._openalex import RateLimited
from .models import Payload
from .pubchem_http import fetch as _fetch
from .storage import Conflict, Forbidden

ROOT = "/api/pubchem/"
MAX_REQUEST = 2048
_CID = Annotated[int, Field(ge=1, le=999_999_999)]
_Key = Annotated[str, Field(pattern="^[a-zA-Z0-9_-]{32}$")]
_SHA = Annotated[str, Field(pattern="^[0-9a-f]{64}$")]
_LOCAL = {"id": "pubchem", "selected_plan_id": None, "updated_at": __version__}
_CONFIRM = "请核对实际请求后，单独同意本次访问 PubChem。"
_STALE = http.STALE
_SLOW = "PubChem 响应超时。没有重发请求，请稍后重新预览或改用本机结构。"
_BAD = (
    "无法核实 PubChem 的响应、大小或身份字段。未使用外部错误正文。请稍后重新预览或改用本机 MOL / SDF。"
)
_PAUSE = "PubChem 暂停服务或请求受限。已停止，请稍后重新预览，或改用本机结构。"
_INTERVAL = 0.4


class Query(Payload):
    mode: Literal["name", "cid"]
    query: str = Field(min_length=1, max_length=80, repr=False)


class Lookup(Query):
    preview_id: _Key
    consent: bool


class Selection(Payload):
    lookup_id: _Key
    cid: _CID


class Retrieve(Selection):
    preview_id: _Key
    consent: bool


class Transfer(Payload):
    structure_id: _Key
    cid: _CID
    sdf_sha256: _SHA
    xyz_sha256: _SHA
    confirmed: bool


class Apply(Transfer):
    target: int = Field(ge=1, le=8)


class Discard(Payload):
    id: _Key


_ACTIONS = {
    "preview": Query,
    "lookup": Lookup,
    "structure-preview": Selection,
    "structure": Retrieve,
    "download": Transfer,
    "apply": Apply,
    "discard": Discard,
}
ROUTES = tuple(ROOT + part for part in _ACTIONS)


@dataclass
class Model:
    id: str
    raw: bytes
    identity: dict
    retrieved: str
    view: dict


@dataclass
class Batch:
    origin: str
    expires: float
    expiry: threading.Timer
    rows: list
    pending: str | None = None
    model: Model | None = None


def _selection(req):
    return {"lookup_id": req.lookup_id, "cid": req.cid, "requests": [http.structure_url(req.cid)]}


def _selected_identity(req, batch):
    row = next((row for row in batch.rows if row["cid"] == req.cid), None)
    if row is None or not row["available"]:
        raise Conflict("所选 CID 不在本次可用记录中。请检查身份及缺项。")
    return row


class Session:
    """One active network action per workbench. Local discard never waits on I/O."""

    def __init__(self):
        self.previews = Previews()
        self.batches = OrderedDict()
        self.lock = threading.RLock()
        self.active = None
        self.next = 0
        self.pause = 0
        self.closed = False

    def _get(self, key):
        batch = self.batches.get(key)
        if not batch or batch.expires <= monotonic():
            self.discard(key)
            raise Conflict(_STALE)
        return batch

    def _clear(self, batch):
        if batch.pending:
            self.previews.discard(batch.pending)
            if self.active and batch.pending == self.active[0]:
                self.active[1].set()
        batch.pending = batch.model = None

    def discard(self, key):
        with self.lock:
            self.previews.discard(key)
            if self.active and key == self.active[0]:
                self.active[1].set()
            for token, batch in list(self.batches.items()):
                if key in (token, batch.origin):
                    self._clear(batch)
                    batch.expiry.cancel()
                    del self.batches[token]
                elif key == batch.pending:
                    self._clear(batch)
                elif batch.model and key == batch.model.id:
                    batch.model = None
        return {"discarded": True}

    def close(self):
        with self.lock:
            self.closed = True
            if self.active:
                self.active[1].set()
            for token in list(self.batches):
                self.discard(token)

    def _request(self, url, cancel):
        if monotonic() < self.pause:
            raise http.Busy
        delay = self.next - monotonic()
        if delay > 0:
            cancel.wait(delay)
        cancel.check()
        self.next = monotonic() + _INTERVAL
        try:
            body = _fetch(url, cancel=cancel)
        except RateLimited as exc:
            self.pause = monotonic() + max(10, exc.seconds or 60)
            raise http.Busy from None
        except http.NotFound:
            cancel.check()
            raise
        except (ValueError, TypeError, UnicodeError, OverflowError) as exc:
            raise http.BadReply from exc
        cancel.check()
        return body

    def _lookup(self, req, requests, cancel):
        ids = [int(req.query)] if req.mode == "cid" else []
        actual = [requests[0]]
        missing = False
        if not ids:
            try:
                ids = data.identifiers(self._request(actual[0], cancel))
            except http.NotFound:
                ids = []
            if ids:
                actual.append(http.properties(ids))
        rows = []
        if ids:
            try:
                rows = data.identities(self._request(actual[-1], cancel), ids)
            except http.NotFound:
                if req.mode == "name":
                    raise ValueError(
                        "找到了 CID，但未取得对应属性。请核实单个 CID 后重新预览。"
                    ) from None
                missing = True
        view = {
            "mode": req.mode,
            "query": req.query,
            "requests": actual,
            "rows": rows,
            "warnings": [data.NOT_FOUND] if missing or not ids else [],
        }
        with self.lock:
            cancel.check()
            if len(self.batches) >= 16:
                self.discard(next(iter(self.batches)))
            token = secrets.token_urlsafe(24)
            expiry = threading.Timer(Previews.TTL, self.discard, args=(token,))
            expiry.daemon = True
            self.batches[token] = Batch(req.preview_id, monotonic() + Previews.TTL, expiry, rows)
            expiry.start()
            return dict(view, lookup_id=token, expires_in=Previews.TTL)

    def _retrieve(self, req, row, url, cancel):
        try:
            raw = self._request(url, cancel)
        except http.NotFound:
            raise ValueError(data.NO_MODEL) from None
        retrieved = storage.timestamp()
        result = data.structure(raw, row)
        with self.lock:
            cancel.check()
            batch = self._get(req.lookup_id)
            if batch.pending != req.preview_id:
                raise Conflict(_STALE)
            key = secrets.token_urlsafe(24)
            batch.model = Model(key, raw, row, retrieved, result)
            return dict(result, structure_id=key, expires_in=Previews.TTL)

    def network(self, req):
        kind = "identity" if isinstance(req, Lookup) else "3d"
        cancel = http.Cancellation()
        with self.lock:
            if self.closed:
                raise Conflict(_STALE)
            if not req.consent:
                self.previews.discard(req.preview_id)
                raise Forbidden(_CONFIRM)
            # Consume even an altered selection before looking up the candidate.
            # Unlike discard(), rejecting a duplicate never cancels the first reader.
            try:
                view = data.query(req.mode, req.query) if isinstance(req, Lookup) else _selection(req)
            except ValueError:
                self.previews.discard(req.preview_id)
                raise
            self.previews.consume(kind, _LOCAL, view, req.preview_id)
            if isinstance(req, Retrieve):
                batch = self._get(req.lookup_id)
                if batch.pending != req.preview_id:
                    raise Conflict(_STALE)
                row = _selected_identity(req, batch)
            if self.active:
                raise Conflict("本机已有 PubChem 请求。请等待或取消后再重新预览。")
            self.active = (req.preview_id, cancel)
        try:
            if isinstance(req, Lookup):
                return self._lookup(req, view["requests"], cancel)
            return self._retrieve(req, row, view["requests"][0], cancel)
        finally:
            with self.lock:
                self.active = None
                cancel.check()

    def local(self, req):
        with self.lock:
            if self.closed:
                raise Conflict(_STALE)
            if isinstance(req, Discard):
                return self.discard(req.id)
            if isinstance(req, Query):
                view = data.query(req.mode, req.query)
                return dict(self.previews.issue("identity", _LOCAL, view), expires_in=Previews.TTL)
            if isinstance(req, Selection):
                batch = self._get(req.lookup_id)
                self._clear(batch)
                _selected_identity(req, batch)
                view = _selection(req)
                result = self.previews.issue("3d", _LOCAL, view)
                batch.pending = result["preview_id"]
                return dict(result, expires_in=Previews.TTL)
            if not req.confirmed:
                raise Forbidden("请核对当前 CID、坐标及交付目标后再次确认。")
            for token, batch in self.batches.items():
                model = batch.model
                if model and model.id == req.structure_id:
                    break
            else:
                raise Conflict(_STALE)
            self._get(token)
            view = model.view
            if (
                any(getattr(req, k) != view[k] for k in ("cid", "sdf_sha256", "xyz_sha256"))
                or hashlib.sha256(model.raw).hexdigest() != req.sdf_sha256
                or hashlib.sha256(view["xyz"].encode()).hexdigest() != req.xyz_sha256
            ):
                self._clear(batch)
                raise Conflict(_STALE)
            if isinstance(req, Apply):
                self._clear(batch)
                return {**req.model_dump(exclude={"structure_id", "confirmed"}), "xyz": view["xyz"]}
        # Make the archive from validated immutable in-memory bytes, never browser data.
        raw = data.archive(view, model.identity, model.raw, model.retrieved)
        with self.lock:
            if self._get(token).model is not model:
                raise Conflict(_STALE)
        return Response(
            raw,
            media_type="application/zip",
            headers={"Content-Disposition": 'attachment; filename="MolWeave-pubchem.zip"'},
        )


def register(app, error):
    session = Session()

    async def dispatch(request: Request):
        body = await request.body()
        if len(body) > MAX_REQUEST:
            return error(413, data.INVALID)
        action = request.url.path.removeprefix(ROOT)
        payload = None
        try:
            payload = decode(body.decode("utf-8"))
            req = _ACTIONS[action].model_validate(payload)
        except (ValueError, TypeError, KeyError, RecursionError, OverflowError):
            if action in ("lookup", "structure") and isinstance(payload, dict):
                key = payload.get("preview_id")
                if isinstance(key, str):
                    session.previews.discard(key)
            return error(422, data.INVALID)
        try:
            if isinstance(req, (Lookup, Retrieve)):
                return await run_in_threadpool(session.network, req)
            return await run_in_threadpool(session.local, req)
        except http.Busy:
            return error(429, _PAUSE)
        except TimeoutError:
            return error(504, _SLOW)
        except (OSError, HTTPException, http.BadReply, RecursionError, OverflowError):
            return error(502, _BAD)

    for path in ROUTES:
        app.post(path)(dispatch)
    return session.close
