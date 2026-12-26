"""Consent, bounded serial execution and read-only replay of selected RDKit representatives."""

from __future__ import annotations

import math
import threading
import time
from dataclasses import dataclass, field
from typing import Annotated, Literal

from fastapi import Request
from pydantic import Field
from starlette.concurrency import run_in_threadpool

from . import compute, conformer_records, conformer_report, workflow
from .assistant._protocol import decode
from .conformer_source import INVALID, SCOPE, SECONDS, Choice, proposal
from .geometry_source import fingerprint
from .models import Payload
from .storage import Conflict, Forbidden, timestamp, uid

MAX_BYTES = 2048
_Ticket = Annotated[str, Field(pattern="^[a-zA-Z0-9_-]{32}$")]
_HISTORY = SCOPE + "-history"


class Inputs(Choice):
    preview_id: _Ticket


class Run(Inputs):
    consent: bool


class Cancel(Payload):
    plan_id: Literal["rdkit-conformers"]
    job_id: str = Field(pattern="^[a-f0-9]{32}$")


class Result(Payload):
    plan_id: Literal["rdkit-conformers"]
    run_id: str = Field(pattern="^[a-f0-9]{12}$")


class Download(Result):
    preview_id: _Ticket


_REQUESTS = {
    "preview": Choice,
    "inputs": Inputs,
    "run": Run,
    "cancel": Cancel,
    "result": Result,
    "download": Download,
}
ACTIONS = tuple(f"/{SCOPE}/{action}" for action in _REQUESTS)


@dataclass
class Batch:
    query: Choice
    proof: dict
    id: str = field(default_factory=lambda: uid()[:12])
    _lock: threading.Lock = field(default_factory=threading.Lock)
    _stop: threading.Event = field(default_factory=threading.Event)
    _finished: bool = False

    def cancel(self):
        with self._lock:
            if self._finished or self.stopped():
                return False
            self._stop.set()
            return True

    def stopped(self):
        return self._stop.is_set()

    def finish(self):
        with self._lock:
            self._finished = True
            return self.stopped()


def _choice(request):
    return Choice(plan_id=request.plan_id, source_run_id=request.source_run_id, ranks=request.ranks)


def authorize(store, p, request, previews):
    try:
        if not request.consent:
            raise Forbidden("请核对所选代表、方法与预算，并单独授权这批复算。")
        query = _choice(request)
        _, view, proof = proposal(store, p, query)
        previews.consume(SCOPE, p, proof, request.preview_id)
        if not view["available"]:
            raise Conflict(view["detail"])
        conformer_records.verified(store, p)
        return Batch(query, proof)
    finally:
        previews.discard(request.preview_id)


def _confirmed(store, p, batch):
    current = store.load(p["id"])
    if fingerprint(current) != fingerprint(p):
        raise Conflict("项目自确认后已改变，未保存本批次。")
    prepared, view, proof = proposal(store, current, batch.query)
    if proof != batch.proof or not view["available"]:
        raise Conflict("代表来源或引擎配置自确认后已改变。请重新预览。")
    return prepared


def _calculate(p, prepared, i, batch, deadline):
    left = math.ceil(deadline - time.monotonic())
    if batch.stopped():
        return "cancelled", {}
    if left < 1:
        return "timeout", {}
    try:
        output = compute.run_conformer_pbe0(
            p, prepared.plan, prepared.frames[i], timeout=min(SECONDS, left), cancelled=batch.stopped
        )
        if batch.stopped():
            return "cancelled", {}
        if time.monotonic() > deadline:
            return "timeout", {}
        conformer_records.point(p, prepared, i, output)
        return "success", output
    except RuntimeError as exc:
        # Never forward subprocess messages, which can contain paths or arbitrary text.
        if "未收敛" in str(exc):
            return "convergence", {}
        if "超时" in str(exc) or "时限" in str(exc):
            return "timeout", {}
        if "PySCF 2.15.0" in str(exc) or "未安装 PySCF" in str(exc):
            return "version", {}
        return "runtime", {}
    except (Conflict, ValueError, KeyError, TypeError, IndexError, ArithmeticError, OSError):
        return "invalid", {}


def run(store, p, batch):
    prepared = _confirmed(store, p, batch)
    if any(
        item.get("conformer_batch_id") == batch.id or item.get("run_id") == batch.id
        for item in p["events"]
    ):
        raise Conflict("批次编号冲突，请重新预览。")
    deadline = time.monotonic() + prepared.view["timeout_seconds"]
    outcomes = []
    for i in range(len(prepared.frames)):
        if i:
            _confirmed(store, p, batch)
        state = _calculate(p, prepared, i, batch, deadline)
        outcomes.append(state)
        if state[0] != "success":
            break
    if batch.finish():
        # Cancellation wins a race with the last in-flight frame until finalization.
        outcomes[-1] = ("cancelled", {})
    while len(outcomes) < len(prepared.frames):
        outcomes.append(("skipped", {}))
    fresh = _confirmed(store, p, batch)
    return conformer_records.save(store, p, fresh, batch.id, timestamp(), outcomes)


def _parse(model, body):
    try:
        if len(body) > MAX_BYTES:
            raise ValueError
        return model.model_validate(decode(body.decode()))
    except (ValueError, TypeError, RecursionError, OverflowError):
        raise ValueError(INVALID) from None


def register(app, route, store, jobs, previews):
    def handle(pid, query):
        if isinstance(query, Run):
            return jobs.submit(pid, query, previews=previews)
        if isinstance(query, Cancel):
            return jobs.cancel_conformer(pid, query)
        with jobs.writing(pid) as p:
            workflow.same_plan(p, query)
            if isinstance(query, Result):
                (entry,) = conformer_records.verified(store, p, query.run_id)
                result, files = entry
                if isinstance(query, Download):
                    previews.verify(_HISTORY, p, result, query.preview_id)
                    return conformer_report.archive(result, files, completed=True)
                return previews.issue(_HISTORY, p, result)
            prepared, view, proof = proposal(store, p, _choice(query))
            if isinstance(query, Inputs):
                previews.verify(SCOPE, p, proof, query.preview_id)
                return conformer_report.archive(
                    view, conformer_records.inputs(p, prepared), completed=False
                )
            scope = (SCOPE, pid)
            previews.discard_scope(scope)
            ticket = previews.issue(SCOPE, p, proof, scope=scope)
            return dict(view, preview_id=ticket["preview_id"], expires_in=previews.TTL)

    def endpoint(model):
        async def action(pid: str, request: Request):
            query = _parse(model, await request.body())
            return await run_in_threadpool(handle, pid, query)

        return action

    for action, model in zip(ACTIONS, _REQUESTS.values(), strict=True):
        app.post(route + action)(endpoint(model))
