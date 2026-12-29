"""Transient local RDF review. No project, disk cache, external program or URL."""

import hashlib
import json
import math
import re
import threading
import time
from collections import OrderedDict
from decimal import Decimal, InvalidOperation

from fastapi import Request
from fastapi.responses import JSONResponse, Response
from starlette.concurrency import run_in_threadpool

from . import __version__
from .ensemble import lammps_dump, rdf, rdf_neighbors
from .rdf_export import archive
from .rdf_neighbor_export import neighbor_archive
from .storage import Conflict, encode

KIND = "periodic-rdf"
ACTIONS = tuple("/api/periodic-rdf/" + op for op in ("inspect", "view", "download"))
INSPECT, VIEW, DOWNLOAD = ACTIONS
MAX_BYTES = 2 * rdf.MAX_BYTES + 4096  # includes JSON escaping of tabs, newlines and quotes
INVALID = (
    "请仅提交普通多帧 XYZ 或 LAMMPS dump custom（UTF-8，≤8 MiB）与本页参数，不需要路径、项目或密钥。"
)
_STANDALONE = {"id": KIND, "selected_plan_id": None, "updated_at": __version__}
_OPTIONS = ("box", "center", "neighbor", "radius", "bins", "source_type")
_DUMP = ("units", "first", "last", "mapping")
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
        # Only small arrays are needed. Bound attempts to expand many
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
        expected = {INSPECT: _INPUT, VIEW: _VIEW, DOWNLOAD: _DOWNLOAD}[path]
        if path == INSPECT and q.get("example") is True:
            expected = {"editor", "example"}
        if q.get("format") == "lammps":
            expected = expected | {"format"}
            if path != INSPECT:
                expected.update(_DUMP)
        if path in (VIEW, DOWNLOAD) and "detail" in q:
            expected = expected | {"preview_id", "detail"}
            fields = {"frame", "shell", "center_row"}
            detail = q["detail"]
            if path == DOWNLOAD:
                expected.add("detail_id")
            elif type(detail) is dict and "center_row" not in detail:
                fields.remove("center_row")
            if (
                type(detail) is not dict
                or detail.keys() != fields
                or any(type(v) is not int for v in detail.values())
            ):
                raise ValueError
        if q.keys() != expected or ("text" in expected and type(q["text"]) is not str):
            raise ValueError
        return q
    except (ValueError, RecursionError, InvalidOperation, OverflowError):
        raise ValueError(INVALID) from None


def _digest(value):
    return hashlib.sha256(encode(value)).hexdigest()


def _proof(q, index, receipt):
    # Caller has validated the exact decimals, symbols and (for dump) selection.
    # Both the result digest and prefix sums are sealed with this precise input.
    sides, radius = rdf.parameters(q["box"], q["radius"], q["bins"])
    proof = {k: q[k] for k in ("editor", "source_sha256", "source_type", "center", "neighbor", "bins")}
    proof.update(box=sides, radius=radius, index=index)
    if receipt is not None:
        proof.update(conversion=_digest(receipt), **{name: q[name] for name in _DUMP})
    return proof


def _zip(payload, name):
    return Response(
        payload,
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="MolWeave-{name}.zip"'},
    )


def _index(view):
    return _digest(view), tuple(row["cumulative"] for row in view["rows"])


def _full(source, options, origin):
    if origin:
        return source.analyze(**options, **origin)
    return rdf.analyze(source, **options), source.snapshot


def _neighbors(previews, q, source, options, origin, entry):
    # Browsing reads just one center against B per frame. Only a confirmed
    # download additionally recomputes the entire original RDF.
    expires, index = entry
    dump = source if origin else None
    series = dump.select(box=q["box"], **origin) if dump else source
    selection = rdf.selection(series, **options)
    receipt = dump.receipt() if dump else None
    key = q["preview_id"]
    proof = _proof(q, index, receipt)
    previews.verify(KIND, _STANDALONE, proof, key)
    scope = (KIND, q["editor"], "neighbors")
    if "detail_id" not in q:
        previews.discard_scope(scope)
    detail = rdf_neighbors.resolve(
        series, selection, index[1], first=q.get("first", 1), dump=dump, **q["detail"]
    )
    claim = {"parent": key, "result": _digest(detail)}
    kind = "rdf-neighbors"
    if "detail_id" not in q:
        previews.verify(KIND, _STANDALONE, proof, key)
        child = previews.issue(kind, _STANDALONE, claim, scope=scope)["preview_id"]
        remaining = max(1, math.ceil(expires - time.monotonic()))
        return dict(detail, preview_id=key, detail_id=child, expires_in=min(remaining, previews.TTL))
    previews.verify(kind, _STANDALONE, claim, q["detail_id"])
    view, _ = _full(source, options, origin)
    proof = _proof(q, _index(view), receipt)
    previews.verify(KIND, _STANDALONE, proof, key)
    payload = neighbor_archive(view, detail, receipt)
    previews.verify(KIND, _STANDALONE, proof, key)
    previews.verify(kind, _STANDALONE, claim, q["detail_id"])
    return _zip(payload, kind)


def _handle(previews, indexes, body, path):
    q = _payload(body, path)
    scope = (KIND, q["editor"])
    child_scope = (*scope, "neighbors")
    requested = "detail" in q
    # Access is serialized by the per-service semaphore. Keep only the
    # published integer cumulative counts (at most 500) and a SHA per editor.
    # No tickets, structures, input, positions or atom identities are cached.
    now = time.monotonic()
    for editor in [k for k, (expires, _) in indexes.items() if expires <= now]:
        del indexes[editor]
    if path != DOWNLOAD and not requested:
        previews.discard_scope(scope)
        previews.discard_scope(child_scope)
        indexes.pop(q["editor"], None)
    dump = "format" in q
    parser = lammps_dump if dump else rdf
    if path == INSPECT and "example" in q:
        return dict(parser.parse(parser.EXAMPLE).summary(), text=parser.EXAMPLE)
    if path != INSPECT and q["confirmed"] is not True:
        raise ValueError("请先确认使用权限、采样来源、Å 单位、帧与恒定三向周期正交盒。")
    if path == DOWNLOAD and q["include_coordinates"] is not True:
        if requested:
            raise ValueError("请另行确认导出本帧局部坐标、各目标位移、逐帧计数和来源摘要。")
        raise ValueError("请确认导出全部坐标、参数与来源摘要。")
    for field in ("preview_id", "detail_id"):
        if field in q and (
            type(q[field]) is not str or not re.fullmatch("[A-Za-z0-9_-]{32}", q[field])
        ):
            raise Conflict("请重新计算后核对。")
    if requested and q["editor"] not in indexes:
        raise Conflict("原径向分布预览已失效，请重新计算后核对。")
    try:
        if dump:
            source = lammps_dump.parse(q["text"])
        else:
            source = rdf.parse(q["text"], keep_snapshot=path == DOWNLOAD and not requested)
        if path == INSPECT:
            return source.summary()
        if q["source_sha256"] != source.source_sha256:
            raise Conflict("轨迹与核对时不同，请重新读取并确认。")
        options = {name: q[name] for name in _OPTIONS}
        origin = {name: q[name] for name in _DUMP} if dump else {}
        if requested:
            return _neighbors(previews, q, source, options, origin, indexes[q["editor"]])
        view, xyz = _full(source, options, origin)
    except rdf.SizeLimit as exc:
        return JSONResponse({"error": str(exc)}, status_code=413)
    index = _index(view)
    receipt = source.receipt() if dump else None
    proof = _proof(q, index, receipt)
    if path == VIEW:
        key = previews.issue(KIND, _STANDALONE, proof, scope=scope)["preview_id"]
        while len(indexes) >= previews.CAPACITY:
            indexes.popitem(last=False)
        indexes[q["editor"]] = (time.monotonic() + previews.TTL, index)
        return dict(view, preview_id=key, expires_in=previews.TTL)
    previews.verify(KIND, _STANDALONE, proof, q["preview_id"])
    payload = archive(view, xyz, receipt)
    previews.verify(KIND, _STANDALONE, proof, q["preview_id"])
    return _zip(payload, KIND)


def register(app, previews):
    slot = threading.BoundedSemaphore(1)
    indexes = OrderedDict()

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
            return await run_in_threadpool(_handle, previews, indexes, body, req.url.path)
        finally:
            slot.release()

    for path in ACTIONS:
        app.post(path)(respond)
