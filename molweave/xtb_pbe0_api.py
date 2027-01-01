"""Local paired RKS API. Previews, computation and sharing have separate lifetimes."""

from __future__ import annotations

import threading
from contextlib import ExitStack

from fastapi import Request, Response
from starlette.concurrency import run_in_threadpool

from . import xtb_pair, xtb_pbe0_export, xtb_thermo
from . import xtb_pbe0 as pair
from . import xtb_pbe0_store as records
from .assistant._protocol import decode
from .complete_model import Ticket
from .compute import _rrho_pair
from .sdf_group import fingerprint
from .storage import PBE0_LIMIT, Conflict, Forbidden

MAX_BYTES = 2048
INVALID = "请从当前双构型对照重新预览，核对原件、温压、两份对称数和基组。"
_MODELS = {
    "preview": pair.Preview,
    "run": pair.Run,
    "history": pair.Left,
    "cancel": pair.Cancel,
    "result": pair.Result,
    "download": pair.Download,
    "revoke": Ticket,
}
ACTIONS = tuple("/xtb/frequencies/thermo-pair/pbe0/" + k for k in _MODELS)
EXPORT = "xtb-pbe0-result"


def _read(pid, q, store, jobs, previews):
    if isinstance(q, pair.Run):
        return jobs.submit(pid, q, previews=previews)
    if type(q) is pair.Left:
        active = jobs.pbe0_active(pid, q)
        with ExitStack() as stack:
            p = store.load(pid) if active else stack.enter_context(jobs.writing(pid))
            pair.current(p, q)
            rows = records.history(store, pid, q.run_id)
            if active:
                rows = [r for r in rows if r["batch_id"] != active["xtb_pbe0_run_id"]]
            return {"active": active, "history": rows, "max_runs": PBE0_LIMIT}
    with ExitStack() as stack:
        a = stack.enter_context(jobs.writing(pid))
        if isinstance(q, pair.Preview):
            if pid != q.other.project_id:
                jobs.claim(q.other.project_id)
                stack.callback(jobs.release, q.other.project_id)
            return pair.preview(store, a, q, previews)

        pair.current(a, q)
        row, files = records.load(store, pid, q)
        peer = row["selection"]["other"]["project_id"]
        snapshots = pair._snapshots(store, pid, peer)
        b = a if peer == pid else stack.enter_context(jobs.writing(peer))
        proof = {"batch": q.batch_id, "record": fingerprint(row), "snapshots": snapshots}
        downloading = isinstance(q, pair.Download)
        if downloading:
            previews.verify(EXPORT, a, proof, q.preview_id)
        view, archives = pair.replay(store, a, b, q, row, files)
        if downloading:
            blob = xtb_pbe0_export.archive(view, files)
        pair.recheck(store, a, b, archives, snapshots)
        if records.load(store, pid, q) != (row, files):
            raise Conflict(records.DAMAGED)
        if downloading:
            previews.consume(EXPORT, a, proof, q.preview_id)
            return Response(
                blob,
                media_type="application/zip",
                headers={"Content-Disposition": 'attachment; filename="MolWeave-xtb-pbe0.zip"'},
            )
        ticket = previews.issue(EXPORT, a, proof, scope=(pair.KIND, pid))
        return dict(view, preview_id=ticket["preview_id"], expires_in=previews.TTL)


def register(app, route, store, jobs, previews):
    slots = threading.BoundedSemaphore(2)

    def handle(pid, action, body):
        scope = pair.KIND, pid
        with ExitStack() as stack:
            try:
                args = decode(body.decode())
                if action in ("download", "run") and isinstance(args, dict):
                    if isinstance(args.get("preview_id"), str):
                        stack.callback(previews.discard, args["preview_id"], scope=scope)
                    if action == "run" and isinstance(args.get("pair_id"), str):
                        stack.callback(previews.discard, args["pair_id"], scope=(xtb_pair.KIND, pid))
                q = _MODELS[action].model_validate(args)
            except (ValueError, TypeError, ArithmeticError, RecursionError):
                raise ValueError(INVALID) from None
            if action == "revoke":
                previews.revoke(q.preview_id, scope=scope)
                return {"revoked": True}
            if action == "cancel":
                return jobs.cancel_pbe0(pid, q)
            if isinstance(q, pair.Download) and not q.confirmed:
                raise Forbidden("请确认保存两构型坐标、计算设置、运行标识、输入和输出记录。")
            if not slots.acquire(blocking=False):
                raise Conflict("有其他原件正在核查，请稍后重试。")
            stack.callback(slots.release)
            try:
                return _read(pid, q, store, jobs, previews)
            except (_rrho_pair.Incompatible, xtb_thermo.InvalidConditions):
                raise
            except xtb_pair._BAD:
                raise Conflict(pair.STALE) from None

    def endpoint(action):
        async def post(pid: str, request: Request):
            return await run_in_threadpool(handle, pid, action, await request.body())

        return post

    for action, suffix in zip(_MODELS, ACTIONS, strict=True):
        app.post(route + suffix)(endpoint(action))
