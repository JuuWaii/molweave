"""One local continuation of a still-live, server-owned CI-NEB calculation."""

import time
from typing import ClassVar

from fastapi import Response
from pydantic import Field

from . import path_curvature_report, path_neb, path_seed
from . import path_curvature_runner as runner
from .complete_model import Ticket
from .path_neb_runner import Failed
from .path_seed import _digest
from .storage import Conflict, Forbidden


class Prepare(path_neb.Prepare):
    neb_task_id: str = Field(pattern=r"^[a-zA-Z0-9_-]{32}$")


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
ACTIONS = tuple("/api/path-curvature/" + k for k in _MODELS)
MAX_BYTES = path_seed.MAX_BYTES
INVALID = path_neb.INVALID
SCOPE = ("path-curvature",)
RUN, SAVE = "path-curvature-run", "path-curvature-save"
STALE = "能量路径或曲率原件已变化、过期或不可用。请返回重新核对能量路径。"
UNAVAILABLE = "本机未配置原路径所用的 tblite 0.8.0 环境，仍可返回保存原 NEB 报告。"


def _source(paths, r, *, replay=False):
    record = paths.get(r.neb_task_id)
    seed, job, ident = path_neb._plan(r.input, paths.store, paths.jobs)
    result, _, raw, seal = record.evidence(ident, job)
    if replay:
        try:
            # Independent of the stored summary, replay every accepted FIRE step,
            # including stationary endpoints, climbing forces and final geometry.
            actual = path_neb.runner.replay(job, seed, raw, record.stop.is_set)
            if _digest(actual) != seal:
                raise Conflict(STALE)
        except Failed as exc:
            raise Conflict(STALE) from exc
    key = _digest((r.neb_task_id, ident, seal))
    return record, seed, job, result, raw, key


def _check(paths, r, expected):
    if _source(paths, r)[-1] != expected:
        raise Conflict(STALE)


class Record(path_neb.Record):
    phases: ClassVar = {
        "fine": "正在核对 0.005 Å 双向位移梯度。",
        "coarse": "正在核对 0.010 Å 双向位移梯度。",
        "sides": "正在沿负模两侧分别复算能量和梯度。",
        "audit": "正在重核梯度、模式重叠和位移结果。",
    }

    def __init__(self, ident, paths, expires):
        super().__init__(ident)
        self.paths = paths
        self.valid_until = expires
        self.row.update(
            message="正在复核原路径与峰顶真实力。", progress={"phase": "center", "evaluations": 0}
        )

    def calculate(self, r, store, jobs, environment):
        origin, _, job, neb, _, key = _source(self.paths, r, replay=True)
        exe, current = path_neb._engine()
        if not exe or current != environment or current != origin.environment:
            raise Failed(UNAVAILABLE)
        if key != self.ident:
            raise Conflict(STALE)

        def stopped():
            return self.stop.is_set() or time.monotonic() >= self.valid_until

        result, logs = runner.run(runner.build(job, neb), neb, exe, self.progress, stopped)
        if path_neb._engine()[1] != environment:
            raise Failed(UNAVAILABLE)
        _check(self.paths, r, key)
        return (logs, _digest(result)), "已完成峰顶曲率复算，请查看逐项判断。"

    def read(self, key, job, neb):
        with self.lock:
            data = self.data
            if (
                not data
                or key != self.ident
                or self.row["status"] != "succeeded"
                or time.monotonic() >= min(self.expires, self.valid_until)
            ):
                raise Conflict(STALE)
        logs, seal = data
        try:
            result, proof, probe = runner.replay(job, neb, logs)
        except Failed as exc:
            raise Conflict(STALE) from exc
        if _digest(result) != seal:
            raise Conflict(STALE)
        return result, proof, probe, logs, seal


class Registry(path_neb.Registry):
    def __init__(self, paths):
        super().__init__(paths.store, paths.jobs)
        self.paths = paths


def _ticket(previews, kind, proof, expires):
    remaining = min(previews.TTL, int(expires - time.monotonic()))
    if remaining < 1:
        raise Conflict(STALE)
    ticket = previews.issue(kind, path_seed._LOCAL, proof, scope=SCOPE)
    return {"preview_id": ticket["preview_id"], "expires_in": remaining}


def _respond(registry, previews, action, r):
    if action == "revoke":
        previews.revoke(r.preview_id, scope=SCOPE)
        return {"revoked": True}
    if action in ("status", "cancel"):
        return registry.get(r.task_id).status(action == "cancel")
    if isinstance(r, Run) and not r.confirmed:
        raise Forbidden(
            "请单独确认本次峰顶计算开销。"
            if action == "start"
            else "请确认有权保存含坐标、振型和原始梯度的报告。"
        )
    paths = registry.paths
    origin, seed, parent, neb, raw, key = _source(
        paths, r, replay=action in ("prepare", "review", "download")
    )
    job = runner.build(parent, neb)
    if action in ("prepare", "start"):
        exe, env = path_neb._engine()
        ready = bool(exe and env == origin.environment)
        proof = {"identity": key, "config": job["config"], "environment": env}
        if action == "prepare":
            # FIRE replay may have outlived the original task or its archived endpoints.
            _check(paths, r, key)
            permit = (
                _ticket(previews, RUN, proof, origin.expires)
                if ready
                else {"preview_id": None, "expires_in": 0}
            )
            return {
                "config": job["config"],
                "runnable": ready,
                "reason": "" if ready else UNAVAILABLE,
                **permit,
            }
        previews.consume_all([(RUN, path_seed._LOCAL, proof, r.preview_id)])
        if not ready:
            raise Conflict(UNAVAILABLE)
        record = Record(key, paths, origin.expires)
        # Drop the start grant and retain no user input beyond the running call.
        return registry.submit(record, Prepare(input=r.input, neb_task_id=r.neb_task_id), env)

    record = registry.get(r.task_id)
    result, hessian, probe, logs, seal = record.read(key, job, neb)
    proof = {"identity": key, "task_id": r.task_id, "seal": seal}
    if action == "review":
        _check(paths, r, key)
        if registry.get(r.task_id) is not record:
            raise Conflict(STALE)
        return {"result": result, **_ticket(previews, SAVE, proof, min(origin.expires, record.expires))}
    previews.verify(SAVE, path_seed._LOCAL, proof, r.preview_id)
    blob = path_curvature_report.archive(seed, parent, neb, raw, job, result, hessian, probe, logs)
    _check(paths, r, key)
    if registry.get(r.task_id) is not record:
        raise Conflict(STALE)
    previews.consume_all([(SAVE, path_seed._LOCAL, proof, r.preview_id)])
    return Response(
        blob,
        media_type="application/zip",
        headers={"Content-Disposition": 'attachment; filename="MolWeave-path-curvature.zip"'},
    )


def register(app, paths, previews, error):
    return path_neb.bind(app, Registry(paths), previews, error, _MODELS, ACTIONS, SCOPE, _respond)
