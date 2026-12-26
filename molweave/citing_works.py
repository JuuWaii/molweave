"""One explicitly confirmed OpenAlex citation page, separate from all project libraries."""

from __future__ import annotations

import json
from typing import Literal

from fastapi import Request
from pydantic import Field
from starlette.concurrency import run_in_threadpool

from . import citing_report, literature, retrieval, workflow
from .literature import _openalex, citing
from .models import OpenAlexChoice, PlanChoice, SearchConfirmation
from .storage import Conflict, Forbidden, timestamp

ROUTE = "/literature/citing"
PREVIEW = ROUTE + "/preview"
EXAMPLE = ROUTE + "/example"
RESTORE = ROUTE + "/restore"
ACTIONS = (ROUTE, PREVIEW, EXAMPLE, RESTORE)
MAX_BYTES = 4096
RESTORE_BYTES = 2 * citing_report.FILE_LIMIT
BAD_FILE = citing_report.BAD_FILE
INVALID = (
    "请核对单篇公开 DOI、起止日期、类型、页码和每页数量。"
    "密钥只能在选择使用后于确认时填写，不接受网址参数或额外字段。"
)
_UNAVAILABLE = "无法安全核对 OpenAlex 返回的引用关系。未保存题录，请稍后重新预览。"


class Query(PlanChoice, OpenAlexChoice):
    doi: str = Field(min_length=1, max_length=320)
    date_from: str = Field(pattern=r"^(?:18|19|20)[0-9]{2}-[0-9]{2}-[0-9]{2}$")
    date_to: str = Field(pattern=r"^(?:18|19|20)[0-9]{2}-[0-9]{2}-[0-9]{2}$")
    page: int = Field(ge=1, le=10)
    limit: int = Field(ge=1, le=20)
    work_type: Literal["article", "review", "all"]


class Confirmation(Query, SearchConfirmation):
    preview_id: str = Field(pattern=r"^[a-zA-Z0-9_-]{32}$")


class Restore(PlanChoice):
    text: str = Field(min_length=1, max_length=citing_report.FILE_LIMIT)


def _parse(body: bytes, model, previews):
    data = None
    try:
        if len(body) > (RESTORE_BYTES if model is Restore else MAX_BYTES):
            raise ValueError
        data = json.loads(body.decode("utf-8"), object_pairs_hook=citing_report.unique)
        return model.model_validate(data)
    except (ValueError, TypeError, RecursionError, OverflowError):
        if model is Confirmation and isinstance(data, dict) and isinstance(data.get("preview_id"), str):
            previews.discard(data["preview_id"])
        # Never echo fields, raw data, upstream text or credentials on any failure path.
        raise ValueError(citing_report.BAD_FILE if model is Restore else INVALID) from None


def preview(request: Query):
    args = {k: getattr(request, k) for k in citing_report.CONDITIONS}
    try:
        first = literature.preview_dois([request.doi], source="openalex")["queries"][0]
        args["doi"] = first.pop("doi")
        view = citing.preview_citing(**args)
    except ValueError:
        raise ValueError("请填写单个公开 DOI 或规范 doi.org 链接，并检查日期范围及页码。") from None
    if (
        set(view) != {*citing_report.CONDITIONS, "kind", "sources", "queries", "warnings"}
        or any(view[k] != v for k, v in args.items())
        or view["kind"] != "citing"
        or view["sources"] != ["openalex"]
        or len(view["queries"]) != 2
        or any(q["source"] != "openalex" or q["upstream"] != "openalex" for q in view["queries"])
        or view["queries"][0] != first
        or not view["queries"][1]["url"].startswith("https://api.openalex.org/works?")
    ):
        raise RuntimeError("被引查询的两步目标或条件不一致，请检查本机版本。")
    return retrieval.preview(view, request.use_openalex_key)


def _resolve(view, key):
    when = timestamp()
    try:
        data = citing.fetch_citing(
            **{k: view[k] for k in citing_report.CONDITIONS}, **_openalex.options(key)
        )
        result = citing_report.checked(data, when, expected=view)
        _openalex.check_public(result, key)
        return result
    except citing.CitingUnavailable as exc:
        # Only the adapter's fixed public error and its bounded retry time are presentable.
        message = _UNAVAILABLE if _openalex.reflected(str(exc), key) else str(exc)
        raise RuntimeError(message) from None
    except Exception:  # noqa: BLE001 - no upstream text, headers or validation errors
        raise RuntimeError(_UNAVAILABLE) from None


def register(app, route, store, jobs, previews):
    def respond(pid, query):
        # Supersede just this editor's ticket. The project lock prevents mid-query changes.
        scope = (citing_report.KIND, pid)
        with jobs.writing(pid) as project:
            workflow.same_plan(project, query)
            if not isinstance(query, Confirmation):
                previews.discard_scope(scope)
                if isinstance(query, Restore):
                    return citing_report.restore(query.text)
                if not isinstance(query, Query):
                    return citing_report.example(timestamp())
                ticket = previews.issue(citing_report.KIND, project, preview(query), scope=scope)
                return {**ticket, "expires_in": previews.TTL}

            if not query.consent:
                raise Forbidden("请核对向 OpenAlex 发出的两步请求，确认本次只查询一页。")
            view = preview(query)
            previews.consume(citing_report.KIND, project, view, query.preview_id)
            if query.openalex_api_key is not None and not query.use_openalex_key:
                raise ValueError("匿名被引查询不接收密钥。请重新预览。")
            result = _resolve(view, retrieval.credential(query, view))
            if store.load(pid) != project:
                raise Conflict("项目已变化。请在当前方案中重新预览。")
            return result

    @app.post(route + PREVIEW)
    async def show(pid: str, request: Request):
        query = _parse(await request.body(), Query, previews)
        return await run_in_threadpool(respond, pid, query)

    @app.post(route + ROUTE)
    async def fetch(pid: str, request: Request):
        query = _parse(await request.body(), Confirmation, previews)
        try:
            return await run_in_threadpool(respond, pid, query)
        finally:
            previews.discard(query.preview_id)

    @app.post(route + EXAMPLE)
    async def example(pid: str, request: Request):
        query = _parse(await request.body(), PlanChoice, previews)
        return await run_in_threadpool(respond, pid, query)

    @app.post(route + RESTORE)
    async def reopen(pid: str, request: Request):
        query = _parse(await request.body(), Restore, previews)
        return await run_in_threadpool(respond, pid, query)
