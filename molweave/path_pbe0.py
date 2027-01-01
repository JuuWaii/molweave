"""Short-lived local capabilities for three fixed points. No project or upload cache."""

from __future__ import annotations

import secrets
import threading
import time

from fastapi import Response
from pydantic import Field
from starlette.responses import JSONResponse

from . import end_replay, metal_pair, path_neb, path_pbe0_report, path_seed, report_check
from . import path_pbe0_runner as runner
from ._report_zip import digest
from .complete_model import Ticket
from .storage import Conflict, Forbidden, encode

PREPARE = "/api/path-pbe0/prepare"
MAX_BYTES = 1024
INVALID = "请用本次核对的末态频率原包与三点预览，不接受外部路径、数值和命令。"
STALE = "本次三点预览或任务已失效，请从同一原包重新预览。"
UNAVAILABLE = "本机未配置独立的 PySCF 2.15.0 Python。仍可查看图和导出 Gaussian 09 / VMD 文件。"
SCOPE = ("path-pbe0",)
RUN, SAVE = "path-pbe0-run", "path-pbe0-save"
TTL = 1800
CAPACITY = 8


class Query(path_neb.Task):
    sha256: str = Field(pattern=r"^[a-f0-9]{64}$")


class Consent(Query, Ticket):
    confirmed: bool


_MODELS = {
    "start": Consent,
    "status": Query,
    "cancel": Query,
    "review": Query,
    "download": Consent,
    "forget": Query,
}
ACTIONS = tuple("/api/path-pbe0/" + k for k in _MODELS)


def headers(req, error):
    allowed = {"x-molweave-token", "x-molweave-sha256", "x-molweave-check", "x-molweave-prepare"}
    if req.headers.getlist("x-molweave-prepare") != ["confirm"] or not req.headers.getlist(
        "x-molweave-sha256"
    ):
        return error(422, "请先核对末态频率原包，明确预览本机三点，并附上同一原包的 SHA-256。")
    if any(h.startswith("x-molweave-") and h not in allowed for h in req.headers):
        return error(422, INVALID)
    return report_check.headers(req, error)


class Task:
    def __init__(self, plan, engine):
        self.query = {"task_id": secrets.token_urlsafe(24), "sha256": plan.view["sha256"]}
        self.plan = plan
        self.identity = plan.digest()
        self.engine = engine
        self.stop = threading.Event()
        self.expires = 0
        self.timer = None
        self.ticket = None
        self.state = "prepared"
        self.progress = {"phase": "check", "completed": 0}
        self.message = "正在核对本次三点输入与引擎。"
        self.evidence = None
        self.seal = None

    def proof(self):
        return dict(self.query, inputs=self.identity, environment=self.engine[1], seal=self.seal)

    def status(self):
        return dict(self.query, status=self.state, message=self.message, progress=self.progress)


class Registry:
    """Serialize grants, cancellation and publication. Only the shared worker runs SCF."""

    def __init__(self, jobs, previews):
        self.jobs = jobs
        self.previews = previews
        self.lock = threading.RLock()
        self.tasks = {}
        self.closed = False

    def _forget(self, t):
        t.stop.set()
        if t.timer:
            t.timer.cancel()
            t.timer = None
        self.previews.discard(t.ticket, scope=SCOPE)
        self.tasks.pop(t.query["task_id"], None)

    def close(self):
        with self.lock:
            self.closed = True
            for t in list(self.tasks.values()):
                self._forget(t)

    def _expire_after(self, t, seconds):
        if t.timer:
            t.timer.cancel()
        t.expires = time.monotonic() + seconds

        def expire():
            with self.lock:
                if t.timer is threading.current_thread():
                    self._forget(t)

        t.timer = threading.Timer(seconds, expire)
        t.timer.daemon = True
        t.timer.start()

    def _ticket(self, t, kind):
        self.previews.discard(t.ticket, scope=SCOPE)
        remaining = self.previews.TTL
        if kind == SAVE:
            remaining = min(remaining, int(t.expires - time.monotonic()))
        if remaining <= 0:
            raise Conflict(STALE)
        t.ticket = self.previews.issue(kind, path_seed._LOCAL, t.proof(), scope=SCOPE)["preview_id"]
        return dict(t.query, preview_id=t.ticket, expires_in=remaining)

    def prepare(self, source, headers):
        plan, reason = runner.plan(end_replay.check(source, headers["x-molweave-sha256"]))
        engine = metal_pair.installation() if not reason else None
        if not engine:
            return JSONResponse(
                dict(
                    plan.view,
                    runnable=False,
                    reason=reason or UNAVAILABLE,
                    task_id=None,
                    preview_id=None,
                    expires_in=0,
                )
            )
        with self.lock:
            if self.closed or len(self.tasks) >= CAPACITY:
                return JSONResponse({"error": "请关闭暂不用的三点预览，稍后重试。"}, 409)
            t = Task(plan, engine)
            self.tasks[t.query["task_id"]] = t
            self._expire_after(t, self.previews.TTL)
            return JSONResponse(dict(plan.view, runnable=True, reason="", **self._ticket(t, RUN)))

    def _execute(self, t, deadline):
        def phase(name, done):
            with self.lock:
                if t.stop.is_set():
                    raise runner.Failed(runner.REASONS["cancelled"])
                t.progress = {"phase": name, "completed": done}
                title = {"A": "落点 A", "peak": "峰帧", "B": "落点 B"}
                t.message = "正在逐帧核对三份记录。" if name == "audit" else f"正在计算{title[name]}。"

        try:
            evidence = runner.run(t.plan, t.engine, deadline, t.stop.is_set, phase)
            result = runner.audit(t.plan, evidence)
            if t.plan.digest() != t.identity:
                raise runner.Failed(runner.REASONS["invalid"])
            seal = digest(encode(result))
            failure = ""
        except runner.Failed as exc:
            failure = str(exc)
        except (
            ValueError,
            TypeError,
            KeyError,
            AttributeError,
            IndexError,
            ArithmeticError,
            RuntimeError,
            OSError,
            MemoryError,
        ):
            # Worker output, OS error details and working paths stay private.
            failure = runner.REASONS["invalid"]
        with self.lock:
            if self.tasks.get(t.query["task_id"]) is not t:
                return
            if t.stop.is_set():
                t.state, t.message = "canceled", runner.REASONS["cancelled"]
            elif failure or time.monotonic() >= deadline:
                t.state, t.message = "failed", failure or runner.REASONS["timeout"]
            else:
                t.evidence, t.seal = evidence, seal
                t.state, t.message = "succeeded", "三帧均收敛并已核对。可查看各自以 A 为零的相对能量。"
            self._expire_after(t, TTL)

    def start(self, t, q):
        if t.state != "prepared":
            raise Conflict(STALE)
        self.previews.consume_all([(RUN, path_seed._LOCAL, t.proof(), q.preview_id)])
        if t.plan.digest() != t.identity or metal_pair.installation() != t.engine:
            self._forget(t)
            raise Conflict(STALE)
        deadline = time.monotonic() + runner.TOTAL_SECONDS
        t.state = "running"
        t.timer.cancel()
        t.timer = None
        t.expires = float("inf")
        try:
            self.jobs.submit_path(t.stop, lambda: self._execute(t, deadline))
        except (Conflict, RuntimeError):
            self._forget(t)
            raise Conflict("本机仍有任务或正在关闭，请稍后重新预览三点。") from None
        return t.status()

    def read(self, t, q, action):
        if t.state != "succeeded":
            raise Conflict("需要同一次全部三帧计算和核对成功。")
        try:
            result = runner.audit(t.plan, t.evidence)
            valid = t.plan.digest() == t.identity and digest(encode(result)) == t.seal
        except (
            ValueError,
            TypeError,
            KeyError,
            ArithmeticError,
            IndexError,
            AttributeError,
            RecursionError,
        ):
            valid = False
        if not valid:
            self._forget(t)
            raise Conflict(STALE)
        if action == "review":
            return dict(result=result, **self._ticket(t, SAVE))
        self.previews.verify(SAVE, path_seed._LOCAL, t.proof(), q.preview_id)
        blob = path_pbe0_report.archive(t.plan, t.evidence, result)
        if t.expires <= time.monotonic():
            raise Conflict(STALE)
        self.previews.consume_all([(SAVE, path_seed._LOCAL, t.proof(), q.preview_id)])
        return Response(
            blob,
            media_type="application/zip",
            headers={
                "Content-Disposition": 'attachment; filename="MW-path-PBE0.zip"',
                "X-MolWeave-Source-SHA256": q.sha256,
                "X-MolWeave-Zip-SHA256": digest(blob),
            },
        )


def _respond(registry, previews, action, q):
    if isinstance(q, Consent) and not q.confirmed:
        raise Forbidden("请单独确认本次三点计算或结果下载。")
    with registry.lock:
        t = registry.tasks.get(q.task_id)
        if not t or t.query["sha256"] != q.sha256 or t.expires <= time.monotonic():
            raise Conflict(STALE)
        if action == "forget":
            registry._forget(t)
            return {"forgotten": True}
        if action == "start":
            return registry.start(t, q)
        if t.state == "prepared":
            if action == "cancel":
                # An abort can overtake the start POST. Retire the unspent
                # grant under the same lock before acknowledging cancellation.
                registry._forget(t)
                t.state, t.message = "canceled", "已撤销本次授权，未启动三点计算。"
                return t.status()
            raise Conflict(STALE)
        if action in ("review", "download"):
            return registry.read(t, q, action)
        if action == "cancel":
            if t.state not in ("running", "canceling"):
                raise Conflict("任务已结束，请检查当前状态。")
            t.stop.set()
            t.state, t.message = "canceling", "正在停止，未采纳数值。"
        return t.status()


def register(app, jobs, previews, error, busy):
    registry = Registry(jobs, previews)
    report_check.register_reader(app, error, PREPARE, registry.prepare, INVALID, busy=busy)
    return path_neb.bind(
        app, registry, previews, error, _MODELS, ACTIONS, SCOPE, _respond, invalid=INVALID
    )
