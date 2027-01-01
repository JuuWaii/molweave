"""A separate, revocable pair of local relaxations tied to both live parent records."""

import time
from dataclasses import dataclass
from typing import ClassVar

from fastapi import Response
from pydantic import Field

from . import path_curvature, path_descent_report, path_neb, path_seed
from . import path_descent_runner as runner
from .complete_model import Ticket
from .path_neb_runner import Failed
from .path_seed import _digest
from .storage import Conflict, Forbidden


class Prepare(path_curvature.Prepare):
    curvature_task_id: str = Field(pattern=r"^[a-zA-Z0-9_-]{32}$")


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
ACTIONS = tuple("/api/path-descent/" + k for k in _MODELS)
MAX_BYTES = path_seed.MAX_BYTES
INVALID = path_neb.INVALID
SCOPE = ("path-descent",)
RUN, SAVE = "path-descent-run", "path-descent-save"
STALE = "能量路径、峰顶或两侧松弛原件变化、失效或已过期，请回到原路径重新核对。"
UNAVAILABLE = "本机未配置原路径使用的 tblite 0.8.0 环境。仍可查看和下载有效期内的原结果。"


@dataclass(frozen=True)
class Source:
    seed: dict
    parent: dict
    neb: dict
    raw: bytes
    stencil: dict
    peak: dict
    probe: dict
    logs: tuple
    plan: tuple
    identity: str
    expires: float
    environment: str


def _source(peaks, r):
    origin, seed, parent, neb, raw, key = path_curvature._source(peaks.paths, r, replay=True)
    record = peaks.get(r.curvature_task_id)
    stencil = path_curvature.runner.build(parent, neb)
    peak, _, probe, logs, seal = record.read(key, stencil, neb)
    if record.environment != origin.environment:
        raise Conflict(STALE)
    plan = runner.build(parent, neb, peak, seed)
    src = Source(
        seed,
        parent,
        neb,
        raw,
        stencil,
        peak,
        probe,
        logs,
        plan,
        _digest((key, r.curvature_task_id, seal)),
        min(origin.expires, record.expires, record.valid_until),
        origin.environment,
    )
    _check(peaks, r, src)
    return src


def _check(peaks, r, src):
    """Check the current seed (including archived endpoints), seals and immutable logs."""
    origin, _, _, _, _, key = path_curvature._source(peaks.paths, r)
    peak = peaks.get(r.curvature_task_id)
    with peak.lock:
        if not peak.data or peak.ident != key or peak.row["status"] != "succeeded":
            raise Conflict(STALE)
        logs, seal = peak.data
        if (
            logs != src.logs
            or _digest((key, r.curvature_task_id, seal)) != src.identity
            or src.environment != origin.environment
            or src.environment != peak.environment
            or time.monotonic() >= min(src.expires, origin.expires, peak.expires, peak.valid_until)
        ):
            raise Conflict(STALE)


class Record(path_neb.Record):
    phases: ClassVar = {
        "negative": "正在从负向探针独立松弛。",
        "positive": "正在从正向探针独立松弛。",
        "audit": "正在复核两侧轨迹与 A、B 的两种配对。",
    }

    def __init__(self, src, peaks):
        super().__init__(src.identity)
        self.peaks = peaks
        self.valid_until = src.expires
        self.row.update(
            message="正在重核原路径与两侧探针。",
            progress={"phase": "check", "evaluations": 0, "step": 0, "max_force_eh_bohr": None},
        )

    def calculate(self, r, store, jobs, environment):
        src = _source(self.peaks, r)
        exe, current = path_neb._engine()
        if not exe or current != environment or current != src.environment:
            raise Failed(UNAVAILABLE)
        if src.identity != self.ident:
            raise Conflict(STALE)

        def stopped():
            return self.stop.is_set() or time.monotonic() >= self.valid_until

        result, logs = runner.run(src.plan, src.neb, src.peak, exe, self.progress, stopped)
        if path_neb._engine()[1] != environment:
            raise Failed(UNAVAILABLE)
        _check(self.peaks, r, src)
        return (logs, _digest(result)), "两侧记录已复核，请查看收敛情况和落点比较。"

    def read(self, src):
        with self.lock:
            data = self.data
            if (
                not data
                or self.ident != src.identity
                or self.row["status"] != "succeeded"
                or time.monotonic() >= min(self.expires, self.valid_until)
            ):
                raise Conflict(STALE)
        logs, seal = data
        try:
            result = runner.replay(src.plan, src.neb, src.peak, logs)
        except Failed as exc:
            raise Conflict(STALE) from exc
        if _digest(result) != seal:
            raise Conflict(STALE)
        return result, data


class Registry(path_neb.Registry):
    def __init__(self, peaks):
        super().__init__(peaks.store, peaks.jobs)
        self.peaks = peaks


def _ticket(previews, kind, proof, expires, scope=SCOPE):
    seconds = min(previews.TTL, int(expires - time.monotonic()))
    if seconds < 1:
        raise Conflict(STALE)
    ticket = previews.issue(kind, path_seed._LOCAL, proof, scope=scope)
    return {"preview_id": ticket["preview_id"], "expires_in": seconds}


def _respond(registry, previews, action, r):
    if action == "revoke":
        previews.revoke(r.preview_id, scope=SCOPE)
        return {"revoked": True}
    if action in ("status", "cancel"):
        return registry.get(r.task_id).status(action == "cancel")
    if isinstance(r, Run) and not r.confirmed:
        raise Forbidden(
            "请单独确认两侧松弛开销与限制。"
            if action == "start"
            else "请确认有权保存含坐标、能量、梯度和完整日志的报告。"
        )
    peaks = registry.peaks
    src = _source(peaks, r)
    if action in ("prepare", "start"):
        exe, env = path_neb._engine()
        ready = bool(exe and env == src.environment)
        proof = {"identity": src.identity, "config": src.plan[0], "environment": env}
        if action == "prepare":
            ticket = (
                _ticket(previews, RUN, proof, src.expires)
                if ready
                else {"preview_id": None, "expires_in": 0}
            )
            return dict(
                config=src.plan[0], runnable=ready, reason="" if ready else UNAVAILABLE, **ticket
            )
        previews.consume_all([(RUN, path_seed._LOCAL, proof, r.preview_id)])
        if not ready:
            raise Conflict(UNAVAILABLE)
        q = Prepare(input=r.input, neb_task_id=r.neb_task_id, curvature_task_id=r.curvature_task_id)
        return registry.submit(Record(src, peaks), q, env)

    record = registry.get(r.task_id)
    result, data = record.read(src)
    proof = {"identity": src.identity, "task_id": r.task_id, "seal": data[1]}
    if action == "download":
        previews.verify(SAVE, path_seed._LOCAL, proof, r.preview_id)
        blob = path_descent_report.archive(src, result, data[0])
    _check(peaks, r, src)
    if registry.get(r.task_id) is not record or record.data is not data:
        raise Conflict(STALE)
    if action == "review":
        ticket = _ticket(previews, SAVE, proof, min(src.expires, record.expires))
        return {"result": result, **ticket}
    previews.consume_all([(SAVE, path_seed._LOCAL, proof, r.preview_id)])
    return Response(
        blob,
        media_type="application/zip",
        headers={"Content-Disposition": 'attachment; filename="MolWeave-path-descent.zip"'},
    )


def register(app, peaks, previews, error):
    return path_neb.bind(app, Registry(peaks), previews, error, _MODELS, ACTIONS, SCOPE, _respond)
