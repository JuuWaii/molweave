"""One local authorization for an ordered series, never an extension of a paired run."""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Annotated, Literal

from fastapi import Request
from pydantic import Field
from starlette.concurrency import run_in_threadpool

from . import compute, conformer_pbe0, media_export, media_records, workflow
from .assistant._protocol import decode
from .compute import _media
from .compute._process import executable
from .geometry_source import fingerprint
from .models import Payload
from .storage import Conflict, Forbidden, timestamp, uid

INVALID = "请检查当前方案、项目版本、批号与有序介质列表，不接受自定义输入或额外字段。"
MAX_BYTES = 2048
_Id = Annotated[str, Field(pattern="^[a-f0-9]{32}$")]


class RequestBase(Payload):
    plan_id: Literal["xtb-alpb"]
    updated_at: str = Field(min_length=1, max_length=64)


class Choice(RequestBase):
    solvents: list[str] = Field(min_length=2, max_length=8)


class Inputs(Choice):
    run_id: _Id
    preview_id: str = Field(pattern="^[a-zA-Z0-9_-]{32}$")


class Run(Inputs):
    consent: bool


class Cancel(Payload):
    plan_id: Literal["xtb-alpb"]
    job_id: _Id


class View(RequestBase):
    run_id: _Id


class Download(View):
    reference: str


_REQUESTS = {
    "preview": Choice,
    "inputs": Inputs,
    "run": Run,
    "cancel": Cancel,
    "view": View,
    "download": Download,
}
ACTIONS = tuple(f"/xtb/media/{key}" for key in _REQUESTS)


@dataclass
class Batch(conformer_pbe0.Batch):
    query: Choice
    position: int = 0


def _current(p, query):
    plan = workflow.same_plan(p, query)
    if not plan["ready"] or p["updated_at"] != query.updated_at:
        raise Conflict("方案未就绪或项目已改变，请重新打开并核对。")


def _proposal(store, p, query, rid):
    _current(p, query)
    series = media_records.prepare(store, p, query.solvents, rid)
    target = None
    if compute.capabilities()["xtb"]["available"]:
        try:
            path = executable("xtb")
            st = path.stat()
            target = [str(path), st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns]
        except (RuntimeError, OSError) as exc:
            raise Conflict("本机 xTB 配置发生变化，请重新预览。") from exc
    fits = series.fits(p)
    view = dict(series.view, ready=bool(target) and fits)
    if not fits:
        view["warnings"] = ["项目剩余配额不足，只能下载输入。请在新项目运行。", *view["warnings"]]
    return series, view, {"binding": fingerprint([view, target, fingerprint(p)])}


def authorize(store, p, request, previews):
    try:
        if not request.consent:
            raise Forbidden("请核对结构、介质顺序和整批预算后单独授权。")
        choice = Choice.model_validate({k: getattr(request, k) for k in Choice.model_fields})
        _, view, proof = _proposal(store, p, choice, request.run_id)
        previews.consume(_media.ENGINE, p, proof, request.preview_id)
        if not view["ready"]:
            raise Conflict("请检查本机 tblite 0.8.0 配置和项目配额后重新预览。")
        if any(e.get("media_run_id") == request.run_id for e in p["events"]):
            raise Conflict("批次已使用，请重新预览。")
        return Batch(choice, proof, id=request.run_id)
    finally:
        previews.discard(request.preview_id)


def _confirmed(store, pid, batch):
    current = store.load(pid)
    series, view, proof = _proposal(store, current, batch.query, batch.id)
    if proof != batch.proof or not view["ready"]:
        raise Conflict("项目、输入或引擎自确认后已改变，本次对照未保存。")
    return series


def run(store, p, batch):
    series = _confirmed(store, p["id"], batch)
    exe = executable("xtb")
    started, deadline = timestamp(), time.monotonic() + _media.SECONDS
    outcomes = []
    for i, job in enumerate(series.jobs.values(), 1):
        if i > 1:
            _confirmed(store, p["id"], batch)
        batch.position = i
        state, data = _media.calculate(exe, job, deadline, batch.stopped)
        if state == "success" and outcomes and data["versions"] != outcomes[0][1]["versions"]:
            state, data = "version", {}
        outcomes.append((state, data))
        if state != "success":
            break
    if batch.finish():
        outcomes[-1] = ("cancelled", {})
    elif time.monotonic() > deadline and outcomes[-1][0] == "success":
        outcomes[-1] = ("timeout", {})
    while len(outcomes) < len(series.jobs):
        outcomes.append(("skipped", {}))
    fresh = _confirmed(store, p["id"], batch)
    return media_records.save(store, p, fresh, started, outcomes)


def register(app, route, store, jobs, previews):
    def handle(pid, query):
        if isinstance(query, Run):
            return jobs.submit(pid, query, previews=previews)
        if isinstance(query, Cancel):
            return jobs.cancel_media(pid, query)
        with jobs.writing(pid) as p:
            _current(p, query)
            if isinstance(query, View):
                (entry,) = media_records.verified(store, p, query.run_id)
                view, files = entry
                if isinstance(query, Download):
                    return media_export.archive(view, files, reference=query.reference)
                return view
            if isinstance(query, Inputs):
                series, view, proof = _proposal(store, p, query, query.run_id)
                previews.verify(_media.ENGINE, p, proof, query.preview_id)
                return media_export.archive(series.view, series.inputs())
            scope = (_media.ENGINE, pid)
            previews.discard_scope(scope)
            _, view, proof = _proposal(store, p, query, uid())
            ticket = previews.issue(_media.ENGINE, p, proof, scope=scope)
            return dict(view, preview_id=ticket["preview_id"], expires_in=previews.TTL)

    def endpoint(model):
        async def action(pid: str, request: Request):
            body = await request.body()
            try:
                if len(body) > MAX_BYTES:
                    raise ValueError
                query = model.model_validate(decode(body.decode()))
            except (ValueError, TypeError, RecursionError, OverflowError):
                raise ValueError(INVALID) from None
            return await run_in_threadpool(handle, pid, query)

        return action

    for action, model in zip(ACTIONS, _REQUESTS.values(), strict=True):
        app.post(route + action)(endpoint(model))
