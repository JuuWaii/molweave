"""Paired endpoint frequencies, only from a still-live and replayable descent."""

import time
from dataclasses import dataclass
from typing import ClassVar

from fastapi import Response
from pydantic import Field

from . import path_descent, path_minima_report, path_neb, path_seed
from . import path_minima_runner as runner
from .complete_model import Ticket
from .path_neb_runner import Failed
from .path_seed import _digest
from .storage import Conflict, Forbidden


class Prepare(path_descent.Prepare):
    descent_task_id: str = Field(pattern=r"^[a-zA-Z0-9_-]{32}$")


class Run(Prepare, Ticket):
    confirmed: bool


class Review(Prepare, path_neb.Task):
    pass


class Download(Run, path_neb.Task):
    pass


_MODELS = {
    "prepare": Prepare,
    "start": Run,
    "status": path_neb.Task,
    "cancel": path_neb.Task,
    "review": Review,
    "download": Download,
    "revoke": Ticket,
}
ACTIONS = tuple("/api/path-minima/" + k for k in _MODELS)
MAX_BYTES = path_seed.MAX_BYTES
INVALID = path_neb.INVALID
SCOPE = ("path-minima",)
RUN, SAVE = "path-minima-run", "path-minima-save"
STALE = "两侧松弛、末态频率或上游原件变化、失效或已过期，请回到原路径重新核对。"


@dataclass(frozen=True)
class Source:
    upstream: path_descent.Source
    result: dict
    data: tuple
    plan: tuple
    identity: str
    expires: float


def _source(descents, r):
    upstream = path_descent._source(descents.peaks, r)
    record = descents.get(r.descent_task_id)
    result, data = record.read(upstream)
    src = Source(
        upstream,
        result,
        data,
        runner.build(upstream.parent, result, data[0]),
        _digest((upstream.identity, r.descent_task_id, data[1])),
        min(upstream.expires, record.expires, record.valid_until),
    )
    _check(descents, r, src)
    return src


def _check(descents, r, src):
    path_descent._check(descents.peaks, r, src.upstream)
    record = descents.get(r.descent_task_id)
    with record.lock:
        if (
            record.data is not src.data
            or record.ident != src.upstream.identity
            or record.row["status"] != "succeeded"
            or record.environment != src.upstream.environment
            or time.monotonic() >= min(src.expires, record.expires, record.valid_until)
        ):
            raise Conflict(STALE)


class Record(path_neb.Record):
    phases: ClassVar = {
        "negative": "正在负侧末态重算中心与两档位移梯度。",
        "positive": "正在正侧末态重算中心与两档位移梯度。",
        "audit": "正在复核双侧原件、振动模式和步长稳定性。",
    }

    def __init__(self, src, descents):
        super().__init__(src.identity)
        self.descents = descents
        self.valid_until = src.expires
        self.row.update(
            message="正在核对两侧最后接受步与原路径。",
            progress={"phase": "check", "evaluations": 0, "side_evaluations": 0},
        )

    def calculate(self, r, store, jobs, environment):
        src = _source(self.descents, r)
        exe, current = path_neb._engine()
        if not exe or current != environment or current != src.upstream.environment:
            raise Failed(path_descent.UNAVAILABLE)
        if src.identity != self.ident:
            raise Conflict(STALE)

        def stopped():
            return self.stop.is_set() or time.monotonic() >= self.valid_until

        result, logs = runner.run(src.plan, src.result["versions"], exe, self.progress, stopped)
        if path_neb._engine()[1] != environment:
            raise Failed(path_descent.UNAVAILABLE)
        _check(self.descents, r, src)
        return (logs, _digest(result)), "两侧频率已核对，请分别查看末态曲率及不确定性。"

    def read(self, src):
        with self.lock:
            data = self.data
            if (
                not data
                or self.ident != src.identity
                or self.row["status"] != "succeeded"
                or self.environment != src.upstream.environment
                or time.monotonic() >= min(self.expires, self.valid_until)
            ):
                raise Conflict(STALE)
        logs, seal = data
        try:
            result, proofs = runner.replay(src.plan, src.result["versions"], logs)
        except Failed as exc:
            raise Conflict(STALE) from exc
        if _digest(result) != seal:
            raise Conflict(STALE)
        return result, proofs, data


class Registry(path_neb.Registry):
    def __init__(self, descents):
        super().__init__(descents.store, descents.jobs)
        self.descents = descents


def _respond(registry, previews, action, r):
    if action == "revoke":
        previews.revoke(r.preview_id, scope=SCOPE)
        return {"revoked": True}
    if action in ("status", "cancel"):
        return registry.get(r.task_id).status(action == "cancel")
    if isinstance(r, Run) and not r.confirmed:
        raise Forbidden(
            "请单独确认两侧末态频率的开销与限制。"
            if action == "start"
            else "请确认有权保存两侧结构、频率和完整上游路径原件。"
        )
    src = _source(registry.descents, r)
    if action in ("prepare", "start"):
        exe, env = path_neb._engine()
        ready = bool(exe and env == src.upstream.environment)
        proof = {"identity": src.identity, "config": src.plan[0], "environment": env}
        if action == "prepare":
            ticket = (
                path_descent._ticket(previews, RUN, proof, src.expires, SCOPE)
                if ready
                else {"preview_id": None, "expires_in": 0}
            )
            return dict(
                config=src.plan[0],
                runnable=ready,
                reason="" if ready else path_descent.UNAVAILABLE,
                **ticket,
            )
        previews.consume_all([(RUN, path_seed._LOCAL, proof, r.preview_id)])
        if not ready:
            raise Conflict(path_descent.UNAVAILABLE)
        q = Prepare(**{k: getattr(r, k) for k in Prepare.model_fields})
        return registry.submit(Record(src, registry.descents), q, env)

    record = registry.get(r.task_id)
    result, proofs, data = record.read(src)
    proof = {"identity": src.identity, "task_id": r.task_id, "seal": data[1]}
    if action == "download":
        previews.verify(SAVE, path_seed._LOCAL, proof, r.preview_id)
        blob = path_minima_report.archive(src, result, proofs, data[0])
    _check(registry.descents, r, src)
    if registry.get(r.task_id) is not record or record.data is not data:
        raise Conflict(STALE)
    if action == "review":
        ticket = path_descent._ticket(previews, SAVE, proof, min(src.expires, record.expires), SCOPE)
        return {"result": result, **ticket}
    previews.consume_all([(SAVE, path_seed._LOCAL, proof, r.preview_id)])
    return Response(
        blob,
        media_type="application/zip",
        headers={"Content-Disposition": 'attachment; filename="MolWeave-path-minima.zip"'},
    )


def register(app, descents, previews, error):
    return path_neb.bind(app, Registry(descents), previews, error, _MODELS, ACTIONS, SCOPE, _respond)
