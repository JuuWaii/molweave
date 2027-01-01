"""One authorized, process-local energy path. Never persist inputs in a project."""

from __future__ import annotations

import secrets
import threading
import time
from contextlib import ExitStack
from hashlib import sha256
from typing import ClassVar

import numpy as np
from fastapi import Request, Response
from pydantic import Field
from starlette.concurrency import run_in_threadpool

from . import path_neb_report, path_seed
from . import path_neb_runner as runner
from .assembly_geometry import TooLarge
from .assistant._protocol import decode
from .complete_model import Ticket
from .compute import _process
from .models import Payload
from .path_seed import _digest
from .storage import Conflict, Forbidden


class Prepare(Payload):
    input: path_seed.Preview


class Run(Prepare, Ticket):
    confirmed: bool


class Task(Payload):
    task_id: str = Field(pattern=r"^[a-zA-Z0-9_-]{32}$")


class Review(Prepare, Task):
    pass


class Download(Run, Task):
    pass


_MODELS = {
    "prepare": Prepare,
    "start": Run,
    "status": Task,
    "cancel": Task,
    "review": Review,
    "download": Download,
    "revoke": Ticket,
}
ACTIONS = tuple("/api/path-neb/" + k for k in _MODELS)
MAX_BYTES = path_seed.MAX_BYTES
INVALID = "请用当前路径的两份原件和已核对选项，不接受能量、命令或外部路径。"
STALE = "这次路径已更改、过期或不可用。请回到当前端点重新准备。"
UNAVAILABLE = "本机没有配置独立的 tblite 0.8.0 Python。可继续核对或下载几何路径。"
SCOPE = ("path-neb",)
RUN, SAVE = "path-neb-run", "path-neb-save"
TTL = 1800
CAPACITY = 4


def _engine():
    try:
        exe = _process.executable("xtb")
        stat = exe.stat()
        return exe, _digest([str(exe), stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns])
    except (RuntimeError, OSError):
        return None, None


def _plan(q, store, jobs):
    with path_seed.checked(q, store, jobs) as seed:
        job = runner.build(seed)
    return seed, job, _digest((q.model_dump(), seed, job))


class Record:
    phases: ClassVar = {
        "neb": "正在优化普通弹性带。",
        "ci": "正在优化爬山图像与其他内点。",
        "audit": "核对各步的原子坐标、梯度和带力。",
    }

    def __init__(self, ident):
        self.ident = ident
        self.environment = None
        self.valid_until = float("inf")
        self.lock = threading.Lock()
        self.stop = threading.Event()
        self.expires = float("inf")
        self.row = {
            "task_id": secrets.token_urlsafe(24),
            "status": "running",
            "message": "核对两端的气相 GFN2-xTB 最大原子力。",
            "progress": {
                "phase": "endpoints",
                "step": 0,
                "evaluations": 0,
                "max_force_ev_angstrom": None,
            },
        }
        self.data = None
        self.timer = None

    def forget(self):
        with self.lock:
            self.data = None
            if self.timer:
                self.timer.cancel()
                self.timer = None

    def progress(self, changes):
        with self.lock:
            if self.stop.is_set():
                return
            self.row["progress"] = {**self.row["progress"], **changes}
            self.row["message"] = self.phases[changes["phase"]]

    def status(self, cancel=False):
        with self.lock:
            if cancel:
                if self.row["status"] != "running":
                    raise Conflict("该路径计算已结束或正在取消。")
                self.stop.set()
                self.row.update(status="canceling", message="正在停止计算并清理临时文件。")
            return self.row.copy()

    def execute(self, q, store, jobs, environment):
        data = None
        message = "计算未能完成，请检查本机 tblite 0.8.0 环境和端点后重试。"
        try:
            data, message = self.calculate(q, store, jobs, environment)
        except runner.Failed as exc:
            message = str(exc)
        except (ValueError, Conflict, Forbidden):
            message = STALE
        except (RuntimeError, OSError, ArithmeticError, TypeError, KeyError, IndexError):
            message = "独立进程或数值校验异常。请检查本地环境后重新准备。"
        finally:
            with self.lock:
                if self.stop.is_set():
                    self.row.update(status="canceled", message="已停止，未采纳本次结果。")
                elif data is None:
                    self.row.update(status="failed", message=message)
                else:
                    self.data = data
                    self.row.update(status="succeeded", message=message)
                lifetime = min(TTL, max(0, self.valid_until - time.monotonic()))
                self.expires = time.monotonic() + lifetime
                if self.data:
                    # Release coordinates even if the browser never sends another request.
                    self.timer = threading.Timer(lifetime, self.forget)
                    self.timer.daemon = True
                    self.timer.start()

    def calculate(self, q, store, jobs, environment):
        seed, job, ident = _plan(q, store, jobs)
        exe, current = _engine()
        if environment != current or not exe:
            raise runner.Failed("本机计算环境已变，请重新准备。")
        if ident != self.ident:
            raise Conflict(STALE)
        result, trace, raw = runner.run(job, seed, exe, self.progress, self.stop.is_set)
        if isinstance(q.source, path_seed.Archived) and _plan(q, store, jobs)[2] != self.ident:
            raise Conflict(STALE)
        message = (
            "计算已收敛，可核对最高内点。"
            if result["converged"]
            else "达到步数上限，可检查末轮记录，未给出势垒。"
        )
        self.progress(
            {
                "phase": "audit",
                "step": result["steps"],
                "evaluations": result["evaluations"],
                "max_force_ev_angstrom": result["max_force_ev_angstrom"],
            }
        )
        return (result, trace, raw, _digest((result, trace))), message

    def evidence(self, ident, job):
        with self.lock:
            data = self.data
        if (
            not data
            or self.ident != ident
            or self.row["status"] != "succeeded"
            or self.expires <= time.monotonic()
        ):
            raise Conflict(STALE)
        result, trace, raw, seal = data
        if (
            _digest((result, trace)) != seal
            or result["log_sha256"] != sha256(raw).hexdigest()
            or result["input_sha256"] != sha256(runner.encode_job(job)).hexdigest()
        ):
            raise Conflict(STALE)
        return data


class Registry:
    """Only a digest, a random capability and bounded verified scientific data survive a run."""

    def __init__(self, store, jobs):
        self.lock = threading.Lock()
        self.store, self.jobs = store, jobs
        self.items = {}

    def _expire(self):
        now = time.monotonic()
        for key in [k for k, r in self.items.items() if r.expires <= now]:
            self.items.pop(key).forget()

    def close(self):
        with self.lock:
            for record in self.items.values():
                record.forget()
            self.items.clear()

    def start(self, q, ident, environment):
        return self.submit(Record(ident), q, environment)

    def submit(self, record, q, environment):
        record.environment = environment
        with self.lock:
            self._expire()
            self.jobs.submit_path(
                record.stop, lambda: record.execute(q, self.store, self.jobs, environment)
            )
            if len(self.items) >= CAPACITY:
                self.items.pop(next(iter(self.items))).forget()
            self.items[record.row["task_id"]] = record
        return record.status()

    def get(self, key):
        with self.lock:
            self._expire()
            if key not in self.items:
                raise Conflict(STALE)
            return self.items[key]


def _ticket(previews, kind, proof):
    ticket = previews.issue(kind, path_seed._LOCAL, proof, scope=SCOPE)
    return {"preview_id": ticket["preview_id"], "expires_in": previews.TTL}


def _respond(registry, previews, action, r):
    if action == "revoke":
        previews.revoke(r.preview_id, scope=SCOPE)
        return {"revoked": True}
    if action in ("status", "cancel"):
        return registry.get(r.task_id).status(action == "cancel")
    if isinstance(r, Run) and not r.confirmed:
        raise Forbidden(
            "请单独确认本机计算开销与方法限制。"
            if action == "start"
            else "请确认保存含原子坐标、能量和逐步梯度的报告。"
        )
    seed, job, ident = _plan(r.input, registry.store, registry.jobs)
    if action in ("prepare", "start"):
        exe, environment = _engine()
        proof = {"identity": ident, "environment": environment}
        if action == "prepare":
            ticket = _ticket(previews, RUN, proof) if exe else {"preview_id": None, "expires_in": 0}
            return {
                "runnable": bool(exe),
                "reason": "" if exe else UNAVAILABLE,
                "config": job["config"],
                "budget": runner.budget(seed, bool(exe), checked=True),
                **ticket,
            }
        previews.consume_all([(RUN, path_seed._LOCAL, proof, r.preview_id)])
        if not exe:
            raise Conflict(UNAVAILABLE)
        return registry.start(r.input, ident, environment)
    record = registry.get(r.task_id)
    result, trace, raw, seal = record.evidence(ident, job)
    proof = {"task_id": r.task_id, "identity": ident, "seal": seal}
    if action == "review":
        return {"result": result, **_ticket(previews, SAVE, proof)}
    previews.verify(SAVE, path_seed._LOCAL, proof, r.preview_id)
    blob = path_neb_report.archive(seed, job, result, trace, raw)
    if (
        isinstance(r.input.source, path_seed.Archived)
        and _plan(r.input, registry.store, registry.jobs)[2] != ident
    ):
        raise Conflict(STALE)
    if registry.get(r.task_id) is not record:
        raise Conflict(STALE)
    previews.consume_all([(SAVE, path_seed._LOCAL, proof, r.preview_id)])
    return Response(
        blob,
        media_type="application/zip",
        headers={"Content-Disposition": 'attachment; filename="MolWeave-path-neb.zip"'},
    )


def register(app, store, jobs, previews, error):
    return bind(app, Registry(store, jobs), previews, error, _MODELS, ACTIONS, SCOPE, _respond)


def bind(app, registry, previews, error, models, urls, scope, respond, *, invalid=INVALID):
    """Same limits, disjoint models, records and single-use scopes for each path stage."""
    slots = threading.BoundedSemaphore(2)

    def handle(action, body):
        args = None
        with ExitStack() as stack:
            try:
                args = decode(body.decode())
                if (
                    action in ("start", "download")
                    and isinstance(args, dict)
                    and isinstance(args.get("preview_id"), str)
                ):
                    stack.callback(previews.discard, args["preview_id"], scope=scope)
                request = models[action].model_validate(args)
            except (ValueError, TypeError, ArithmeticError, RecursionError):
                raise ValueError(invalid) from None
            if isinstance(request, Prepare):
                if not slots.acquire(blocking=False):
                    raise Conflict("正在核对其他路径，请稍后重试。")
                stack.callback(slots.release)
            try:
                return respond(registry, previews, action, request)
            except TooLarge as exc:
                return error(413, str(exc))
            except (np.linalg.LinAlgError, ArithmeticError):
                raise ValueError("路径几何无法可靠对齐，请检查坐标、量纲和编号。") from None

    def endpoint(action):
        async def post(request: Request):
            return await run_in_threadpool(handle, action, await request.body())

        return post

    for action, url in zip(models, urls, strict=True):
        app.post(url)(endpoint(action))
    return registry
