"""A directed RRHO comparison. Only the two explicit runs are replayed."""

from __future__ import annotations

import threading
from contextlib import ExitStack
from hashlib import sha256

import numpy as np
from fastapi import Request, Response
from pydantic import Field
from starlette.concurrency import run_in_threadpool

from . import __version__, frequencies, project_indexes, relaxation, xtb_pair_export, xtb_pair_index
from . import xtb_thermo as single
from .assistant._protocol import decode
from .complete_model import Ticket
from .compute import _rrho_pair
from .models import RelaxStructure
from .storage import Conflict, Forbidden, Missing

KIND = "xtb-thermo-pair"
INVALID = "请指定两份精细松弛后的频率、同一温度和分压，并分别填写外部转动对称数。"
STALE = "所选项目或频率已变化。请重开 A、刷新对照列表并重新核对。"
MAX_BYTES = 1536
_BAD = (
    ValueError,
    TypeError,
    LookupError,
    AttributeError,
    ArithmeticError,
    RecursionError,
    OSError,
    Missing,
    np.linalg.LinAlgError,
)


class Listing(RelaxStructure):
    updated_at: str = Field(min_length=1, max_length=64)
    offset: int = Field(default=0, ge=0, le=xtb_pair_index.MAX_RECORDS)
    keyword: str = Field(default="", max_length=80)


class Peer(RelaxStructure):
    project_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    updated_at: str = Field(min_length=1, max_length=64)
    symmetry_number: int = Field(ge=1, le=120)
    geometry_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class Pair(single.Query):
    other: Peer


class Download(Pair, Ticket):
    confirmed: bool


_MODELS = {"list": Listing, "preview": Pair, "download": Download, "revoke": Ticket}
ACTIONS = tuple("/xtb/frequencies/thermo-pair/" + key for key in _MODELS)


def _side(store, p, query, label):
    try:
        return single.review(store, p, query)
    except single.InvalidConditions as exc:
        raise single.InvalidConditions(f"{label} · {exc}") from None
    except (*_BAD, Conflict):
        raise Conflict(f"{label} · {single.SOURCE_ERROR}") from None


def review(store, a, b, q):
    """Given reserved projects, return reviewed views and their two artifact sets."""
    if q.run_id == q.other.run_id:
        raise _rrho_pair.Incompatible("A 与 B 须选两次不同的频率记录。")
    if b["updated_at"] != q.other.updated_at or b["selected_plan_id"] != q.other.plan_id:
        raise Conflict(STALE)
    qa = single.Query(**q.model_dump(include=set(single.Query.model_fields)))
    qb = single.Query(
        run_id=q.other.run_id,
        plan_id=q.other.plan_id,
        updated_at=q.other.updated_at,
        temperature_k=q.temperature_k,
        pressure_kpa=q.pressure_kpa,
        symmetry_number=q.other.symmetry_number,
    )
    left, first = _side(store, a, qa, "A")
    right, second = _side(store, b, qb, "B")
    if right["source"]["geometry_sha256"] != q.other.geometry_sha256:
        raise Conflict(STALE)
    comparison = _rrho_pair.compare(left, right)
    comparison["version"] = __version__
    return comparison, (first, second)


def _snapshot(store, key):
    return sha256(project_indexes.read_index(store, key, project_indexes.MAX_PROJECT)).hexdigest()


def _check_files(store, p, files, label):
    try:
        for item in files:
            store.file(p, item)
    except (*_BAD, Conflict):
        raise Conflict(f"{label} · {single.SOURCE_ERROR}") from None


def _respond(pid, q, store, jobs, previews):
    ids = {pid} if isinstance(q, Listing) else {pid, q.other.project_id}
    # Stable order and one reservation for two records from the same project.
    with ExitStack() as stack:
        snapshots = {key: _snapshot(store, key) for key in sorted(ids)}
        projects = {k: stack.enter_context(jobs.writing(k)) for k in snapshots}
        a = projects[pid]
        if a["updated_at"] != q.updated_at or a["selected_plan_id"] != q.plan_id:
            raise Conflict(STALE)
        if isinstance(q, Listing):
            row = relaxation._record(a, q.run_id, frequencies.ENGINE)
            if row.get("source_precision") != "tight":
                raise Conflict("请先打开精细松弛后核验的完整频率。")
            result = xtb_pair_index.page(store, a, q, row)
            if snapshots[pid] != _snapshot(store, pid):
                raise Conflict(STALE)
            return result

        b = projects[q.other.project_id]
        proof = {"snapshots": snapshots, "selection": q.model_dump(include=set(Pair.model_fields))}
        downloading = isinstance(q, Download)
        if downloading:
            previews.verify(KIND, a, proof, q.preview_id)
        view, (first, second) = review(store, a, b, q)
        if downloading:
            if not view["ready"]:
                raise Conflict("该组合只能查看诊断，请重新核对两份原件。")
            blob = xtb_pair_export.archive(view)
        _check_files(store, a, first, "A")
        _check_files(store, b, second, "B")
        if any(digest != _snapshot(store, key) for key, digest in snapshots.items()):
            raise Conflict(STALE)
        if downloading:
            previews.consume(KIND, a, proof, q.preview_id)
            return Response(
                blob,
                media_type="application/zip",
                headers={"Content-Disposition": 'attachment; filename="MolWeave-xtb-thermo-pair.zip"'},
            )
        if view["ready"]:
            ticket = previews.issue(KIND, a, proof, scope=(KIND, pid))
            view.update(preview_id=ticket["preview_id"], expires_in=previews.TTL)
        return view


def register(app, route, store, jobs, previews):
    # Admit a simultaneous reverse comparison but bound the memory of replay.
    # Revocation never queues behind it, including while a ZIP is assembled.
    slots = threading.BoundedSemaphore(2)
    replay = threading.Lock()

    def handle(pid, action, body):
        args = None
        scope = KIND, pid
        try:
            args = decode(body.decode())
            q = _MODELS[action].model_validate(args)
        except (ValueError, TypeError, ArithmeticError, RecursionError):
            if (
                action == "download"
                and isinstance(args, dict)
                and isinstance(args.get("preview_id"), str)
            ):
                previews.discard(args["preview_id"], scope=scope)
            raise ValueError(INVALID) from None
        if action == "revoke":
            previews.revoke(q.preview_id, scope=scope)
            return {"revoked": True}
        with ExitStack() as stack:
            if isinstance(q, Download):
                stack.callback(previews.discard, q.preview_id, scope=scope)
                if not q.confirmed:
                    raise Forbidden(
                        "请确认两份构型可比，并同意保存两份末态坐标、质量、频率和运行信息。"
                    )
            if not slots.acquire(blocking=False):
                raise Conflict("正在复核其他记录，请稍后再试。")
            stack.callback(slots.release)
            try:
                with replay:
                    return _respond(pid, q, store, jobs, previews)
            except (_rrho_pair.Incompatible, single.InvalidConditions):
                raise
            except _BAD:
                raise Conflict(STALE) from None

    def endpoint(action):
        async def post(pid: str, request: Request):
            return await run_in_threadpool(handle, pid, action, await request.body())

        return post

    for action, suffix in zip(_MODELS, ACTIONS, strict=True):
        app.post(route + suffix)(endpoint(action))
