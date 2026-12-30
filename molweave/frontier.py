"""An explicit authorization for one fixed local PySCF task (a field set or a CP comparison)."""

import time
from dataclasses import dataclass
from typing import Literal

from fastapi import Request
from pydantic import Field
from starlette.concurrency import run_in_threadpool

from . import conformer_pbe0, esp_export, frontier_export, li_basis_export, workflow
from . import frontier_records as records
from .assistant._protocol import decode
from .compute import _process
from .geometry_source import fingerprint
from .models import Payload
from .storage import Conflict, Forbidden

INVALID = "请核对电子结构方案、历史编号和本次授权，不接受其他字段。"
MAX_BYTES = 2048


class Choice(Payload):
    plan_id: Literal["hf-sto3g", "pbe0-svp", "li-pbe0-svp", "li-cp-pbe0-svp"]


class Inputs(Choice):
    preview_id: str = Field(pattern="^[a-zA-Z0-9_-]{32}$")


class Run(Inputs):
    consent: bool


class BasisRun(Run):
    confirm_fragments: bool


class EspRun(Run):
    pass


class Cancel(Choice):
    job_id: str = Field(pattern="^[a-f0-9]{32}$")


class Result(Choice):
    run_id: str = Field(pattern="^[a-f0-9]{12}$")


class Check(Result, Inputs):
    pass


class Download(Check):
    pass


_REQUESTS = {
    "preview": Choice,
    "inputs": Inputs,
    "run": Run,
    "cancel": Cancel,
    "result": Result,
    "check": Check,
    "download": Download,
}
FIELDS = (records.FRONTIER, records.ESP, records.LI_BASIS)
ACTIONS = tuple(f"/{field.key}/{key}" for field in FIELDS for key in _REQUESTS)


@dataclass
class Task(conformer_pbe0.Batch):
    query: Choice
    field: records.Field = records.FRONTIER
    position: int = 0

    def progress(self, position):
        if self.position < position <= 10:
            self.position = position


def _proposal(store, p, query, field):
    workflow.same_plan(p, query)
    data = records.prepare(store, p, field)
    capability = _process.capabilities()["pyscf"]
    target = None
    if capability["available"]:
        try:
            path = _process.executable("pyscf")
            st = path.stat()
            target = [str(path), st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns]
        except (RuntimeError, OSError) as error:
            raise Conflict("PySCF 环境已变更，请重新预览。") from error
    if not records.fits(p, data, field):
        capability = {
            "available": False,
            "detail": "本项目已达 8 次或剩余配额不足，可下载输入或另建项目。",
        }
    view = dict(records.describe(data, field, p), **capability)
    return data, view, {"binding": fingerprint([p, target, view])}


def authorize(store, p, request, previews):
    field = {EspRun: records.ESP, BasisRun: records.LI_BASIS}.get(type(request), records.FRONTIER)
    try:
        if field is records.LI_BASIS and not request.confirm_fragments:
            raise Forbidden("请先核对 Li⁺ 与其余全部中性配体的分片、电子态及固定构型。")
        if not request.consent:
            raise Forbidden(f"请核对气相固定几何与资源预算，单独授权{field.label}。")
        _, view, proof = _proposal(store, p, request, field)
        previews.consume(field.engine, p, proof, request.preview_id)
        if not view["available"]:
            raise Conflict(view["detail"])
        return Task(Choice(plan_id=request.plan_id), proof, field=field)
    finally:
        previews.discard(request.preview_id)


def run(store, p, task):
    field = task.field
    calc = field.calc

    def current():
        data, view, proof = _proposal(store, store.load(p["id"]), task.query, field)
        if not view["available"] or proof != task.proof:
            raise Conflict("项目、输入或引擎已改变，不能保存本次计算结果。")
        return data

    data = current()
    deadline = time.monotonic() + data["timeout_seconds"]
    try:
        extra = {"progress": task.progress} if field is records.LI_BASIS else {}
        files = calc.execute(data, task.id, cancelled=task.stopped, deadline=deadline, **extra)
        result = calc.verify(data, task.id, files)
    except records._BAD as error:
        if field is records.LI_BASIS:
            raise Conflict(
                "两档基组的构型、分片、电子态或 10 次自洽记录不完整。未保存比较，请核对 PySCF 环境和输入后重新预览。"
            ) from error
        raise Conflict(
            "SCF、双场网格或等密度面未通过核验。请核对构型、PySCF 版本和网格边界。"
            if field is records.ESP
            else "SCF、轨道系数或有符号网格未通过核验。请核对输入、PySCF 版本和计算环境。"
        ) from error
    current()
    if task.finish() or time.monotonic() >= deadline:
        raise Conflict(f"{field.label}任务已取消或超时，本轮未保存。")
    return records.save(store, p, data, task.id, files, result, field)


def register(app, route, store, jobs, previews):
    for field in FIELDS:
        _register_field(app, route, store, jobs, previews, field)


def _register_field(app, route, store, jobs, previews, field):
    history = field.key + "-history"
    export = {"esp": esp_export, "frontier": frontier_export, "li_basis": li_basis_export}[field.key]

    def issue(kind, p, proof, view):
        scope = (kind, p["id"])
        previews.discard_scope(scope)
        ticket = previews.issue(kind, p, proof, scope=scope)
        return dict(view, preview_id=ticket["preview_id"], expires_in=previews.TTL)

    def handle(pid, query):
        if isinstance(query, Run):
            return jobs.submit(pid, query, previews=previews)
        if isinstance(query, Cancel):
            return jobs.cancel_frontier(pid, query, field)
        with jobs.writing(pid) as p:
            workflow.same_plan(p, query)
            if isinstance(query, Result):
                proof = {"binding": fingerprint([p, query.run_id])}
                if isinstance(query, Check):
                    previews.verify(history, p, proof, query.preview_id)
                (entry,) = records.verified(
                    store, p, query.run_id, viewer=not isinstance(query, Check), field=field
                )
                view, files = entry
                if isinstance(query, Check):
                    previews.verify(history, p, proof, query.preview_id)
                    if isinstance(query, Download):
                        return export.archive(view, files)
                    return {"valid": True, "run_id": query.run_id}
                return issue(history, p, proof, view)
            data, view, proof = _proposal(store, p, query, field)
            if isinstance(query, Inputs):
                previews.verify(field.engine, p, proof, query.preview_id)
                return export.inputs(data)
            return issue(field.engine, p, proof, view)

    def endpoint(model):
        async def action(pid: str, request: Request):
            body = await request.body()
            try:
                if len(body) > MAX_BYTES:
                    raise ValueError
                query = model.model_validate(decode(body.decode()))
                if (query.plan_id == "li-cp-pbe0-svp") != (field is records.LI_BASIS):
                    raise ValueError
            except (ValueError, TypeError, RecursionError, OverflowError):
                raise ValueError(INVALID) from None
            return await run_in_threadpool(handle, pid, query)

        return action

    for action, model in _REQUESTS.items():
        if model is Run:
            model = {"esp": EspRun, "li_basis": BasisRun}.get(field.key, Run)
        app.post(f"{route}/{field.key}/{action}")(endpoint(model))
