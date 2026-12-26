"""Exchange bounded, explicitly selected files locally. No executable or filesystem API."""

from __future__ import annotations

import base64
import binascii
from typing import Annotated

from fastapi import Request
from pydantic import Field
from starlette.concurrency import run_in_threadpool

from . import gaussian_records as records
from . import gaussian_report as report
from . import workflow
from .assistant._protocol import decode
from .conformer_pbe0 import Download, Inputs, Result
from .conformer_source import Choice
from .geometry_source import fingerprint
from .storage import Forbidden, public_project

MAX_BYTES = 2048
UPLOAD_LIMIT = 12 * 1024**2
MAX_LOG = 2 * 1024**2
INVALID = "请选择同一轮的 1–4 个代表，并按原顺序预览。每帧一份完整的 Gaussian 09 输出，单份最多 2 MiB。"
CHECK = records.SCOPE + "-check"
HISTORY = records.SCOPE + "-history"


class Check(Inputs):
    logs: list[Annotated[str, Field(min_length=4, max_length=4 * ((MAX_LOG + 2) // 3))]] = Field(
        min_length=1, max_length=4
    )

    def raw(self):
        if len(self.logs) != len(self.ranks):
            raise ValueError("日志数量与选择的代表数量不符。请每帧提供一份，文件顺序不限。")
        values = []
        for index, text in enumerate(self.logs, 1):
            try:
                data = base64.b64decode(text, validate=True)
                if not 1 <= len(data) <= MAX_LOG or base64.b64encode(data).decode() != text:
                    raise ValueError
            except (ValueError, binascii.Error):
                raise ValueError(f"第 {index} 份文件为空、损坏或超过 2 MiB，请重新选择。") from None
            if data in values:
                raise ValueError(f"第 {index} 份日志与前面的文件重复，请逐帧选择。")
            values.append(data)
        return values


class Save(Check):
    check_id: str = Field(pattern="^[a-zA-Z0-9_-]{32}$")
    consent: bool


_REQUESTS = {
    "preview": Choice,
    "inputs": Inputs,
    "check": Check,
    "save": Save,
    "result": Result,
    "download": Download,
}
ACTIONS = tuple(f"/{records.SCOPE}/{action}" for action in _REQUESTS)
UPLOADS = (f"/{records.SCOPE}/check", f"/{records.SCOPE}/save")


def _parse(model, body):
    try:
        if not 1 <= len(body) <= (UPLOAD_LIMIT if issubclass(model, Check) else MAX_BYTES):
            raise ValueError
        # Untrusted logs are base64. Bound JSON structure before decoding large bodies.
        if (
            body.count(b"{") > 1
            or body.count(b"[") > 2
            or body.count(b",") > 16
            or body.count(b'"') > 40
        ):
            raise ValueError
        return model.model_validate(decode(body.decode()))
    except (ValueError, TypeError, RecursionError, OverflowError):
        raise ValueError(INVALID) from None


def _history(store, project, previews, query):
    (item,) = records.verified(store, project, query.run_id)
    view, files = item
    if isinstance(query, Download):
        previews.verify(HISTORY, project, view, query.preview_id)
        return report.archive(view, files, reviewed=True)
    return {**previews.issue(HISTORY, project, view), "expires_in": previews.TTL}


def _upload(store, project, previews, query, package, binding):
    saving = isinstance(query, Save)
    previews.verify(records.SCOPE, project, binding, query.preview_id)
    if saving and not query.consent:
        raise Forbidden("请先核对来源、文件对应关系和外部结果，再明确同意保存。")
    if not saving:
        # Replacing a check, even with malformed logs, retires the last save permission.
        previews.discard_scope((CHECK, project["id"]))
    reviewed = records.review(project, package, query.raw())
    proof = {
        "input_ticket": query.preview_id,
        "review": fingerprint([reviewed.view, reviewed.evidence]),
    }
    if not saving:
        ticket = previews.issue(CHECK, project, proof, scope=(CHECK, project["id"]))
        return dict(
            reviewed.view,
            check_id=ticket["preview_id"],
            preview_id=query.preview_id,
            expires_in=previews.TTL,
        )
    previews.consume(CHECK, project, proof, query.check_id)
    previews.discard(query.preview_id)
    records.save(store, project, package, reviewed)
    return public_project(project)


def register(app, route, store, jobs, previews):
    def handle(pid, model, body):
        with jobs.writing(pid) as project:
            query = _parse(model, body)
            try:
                return dispatch(pid, project, model, query)
            finally:
                # A handled save attempt, including a damaged or stale source, is never reusable.
                if isinstance(query, Save):
                    previews.discard(query.check_id)

    def dispatch(pid, project, model, query):
        workflow.same_plan(project, query)
        if isinstance(query, Result):
            return _history(store, project, previews, query)
        choice = Choice(plan_id=query.plan_id, source_run_id=query.source_run_id, ranks=query.ranks)
        if model is Choice:
            for kind in (CHECK, records.SCOPE):
                previews.discard_scope((kind, pid))
        package = records.prepare(store, project, choice)
        proof = {"inputs": fingerprint(package.view)}
        if isinstance(query, Check):
            return _upload(store, project, previews, query, package, proof)
        if isinstance(query, Inputs):
            previews.verify(records.SCOPE, project, proof, query.preview_id)
            return report.archive(package.view, package.files, reviewed=False)
        ticket = previews.issue(records.SCOPE, project, proof, scope=(records.SCOPE, pid))
        return dict(package.view, preview_id=ticket["preview_id"], expires_in=previews.TTL)

    def endpoint(model):
        async def action(pid: str, request: Request):
            return await run_in_threadpool(handle, pid, model, await request.body())

        return action

    for path, model in zip(ACTIONS, _REQUESTS.values(), strict=True):
        app.post(route + path)(endpoint(model))
