"""One outbound DOI, one explicit confirmation. Keep the reference list out of project data."""

from __future__ import annotations

import json
from typing import Annotated, Literal

from fastapi import Request
from pydantic import Field
from starlette.concurrency import run_in_threadpool

from . import __version__, literature, workflow
from .attribution import AUTHOR, LICENSE, NAME, SOURCE
from .literature import trace
from .models import Payload, PlanChoice
from .storage import Conflict, Forbidden, timestamp

ACTIONS = ("/literature/trace/preview", "/literature/trace")
MAX_BYTES = 4096
INVALID = "请只填写一个可公开的 DOI 或规范 doi.org 链接。追溯不接收密钥、文件或其他检索条件。"
_UNAVAILABLE = "无法安全核对 Crossref 返回的参考文献。没有保存题录，请稍后重新预览。"
_KIND = "reference-trace"


class Parent(PlanChoice):
    doi: str = Field(min_length=1, max_length=320)


class Confirmation(Parent):
    preview_id: str = Field(pattern=r"^[a-zA-Z0-9_-]{32}$")
    consent: bool


def _parse(body, model):
    def unique(fields):
        obj = dict(fields)
        if len(obj) != len(fields):
            raise ValueError
        return obj

    try:
        if len(body) > MAX_BYTES:
            raise ValueError
        return model.model_validate(json.loads(body.decode("utf-8"), object_pairs_hook=unique))
    except (ValueError, TypeError, RecursionError, OverflowError) as exc:
        # Neither malformed fields nor pasted data may appear in the error.
        raise ValueError(INVALID) from exc


_Note = Annotated[str, Field(min_length=1, max_length=500)]
_Count = Annotated[int, Field(ge=0, le=1000)]
_STATUSES = ("unique", "duplicate", "self", "missing", "invalid")


class _Reference(Payload):
    index: int
    status: Literal["unique", "duplicate", "self", "missing", "invalid"]
    doi: str = Field(max_length=256)
    year: str = Field(pattern=r"^(?:[0-9]{4})?$")
    title: str = Field(max_length=180)
    journal: str = Field(max_length=120)
    duplicate_of: int | None


class _List(Payload):
    doi: str
    declared: int | None = Field(ge=0, le=2**53 - 1)
    provided: int = Field(ge=0)
    list_status: Literal["provided", "empty", "unavailable", "invalid"]
    limit: Literal[1000]
    truncated: int = Field(ge=0)
    counts: dict[str, _Count]
    references: list[_Reference] = Field(max_length=1000)
    warnings: list[_Note] = Field(max_length=16)


def _checked(data, parent):
    """Only known, numbered fields may reach the browser or the stand-alone JSON file."""
    result = _List.model_validate(data)
    if (
        result.doi != parent
        or (result.list_status == "provided") != bool(result.provided)
        or result.truncated != max(0, result.provided - result.limit)
        or result.provided != len(result.references) + result.truncated
    ):
        raise ValueError
    counts = dict.fromkeys(_STATUSES, 0)
    first = {}
    for index, row in enumerate(result.references, 1):
        duplicate = None
        if row.doi:
            # Every transferable identifier must survive the actual DOI lookup preview unchanged.
            if literature.preview_dois([row.doi])["dois"] != [row.doi]:
                raise ValueError
            if row.doi == parent:
                status = "self"
            elif row.doi in first:
                status, duplicate = "duplicate", first[row.doi]
            else:
                status = "unique"
                first[row.doi] = index
            if row.status != status:
                raise ValueError
        elif row.status not in ("missing", "invalid"):
            raise ValueError
        if row.index != index or row.duplicate_of != duplicate:
            raise ValueError
        counts[row.status] += 1
    if result.counts != counts:
        raise ValueError
    return result.model_dump()


def preview(doi):
    try:
        query = literature.preview_dois([doi])["queries"][0]
        view = trace.preview_trace(doi)
    except ValueError as exc:
        raise ValueError(INVALID) from exc
    if (
        view["kind"] != "trace"
        or view["source"] != "crossref"
        or view["doi"] != query["doi"]
        or view["query"] != query
        or set(view) != {"kind", "source", "doi", "query", "warnings"}
    ):
        raise RuntimeError("追溯目标和 DOI 不一致，请检查本机版本。")
    return view


def _resolve(parent):
    when = timestamp()
    try:
        data = _checked(trace.fetch_trace(parent), parent)
    except trace.TraceUnavailable as exc:
        # The adapter supplies fixed messages and an optional bounded wait time.
        raise RuntimeError(str(exc)) from None
    except Exception:  # noqa: BLE001 - never forward arbitrary provider error text
        raise RuntimeError(_UNAVAILABLE) from None
    return {
        "kind": _KIND,
        "schema_version": 1,
        "source": "crossref",
        "queried_at": when,
        "software": {
            "name": NAME,
            "authors": AUTHOR,
            "version": __version__,
            "url": SOURCE,
            "license": LICENSE,
        },
        **data,
    }


def register(app, route, store, jobs, previews):
    def respond(pid, request):
        # Reuse the per-project lock for consistency, with no transaction, events or saved history.
        with jobs.writing(pid) as project:
            workflow.same_plan(project, request)
            if isinstance(request, Confirmation) and not request.consent:
                raise Forbidden("请先核对这一个公开 DOI，再确认向 Crossref 追溯一次。")
            view = preview(request.doi)
            if not isinstance(request, Confirmation):
                return previews.issue(_KIND, project, view)
            previews.consume(_KIND, project, view, request.preview_id)
            report = _resolve(view["doi"])
            if store.load(pid) != project:
                raise Conflict("项目已变化。请在当前方案中重新预览。")
            return report

    @app.post(route + ACTIONS[0])
    async def show(pid: str, request: Request):
        query = _parse(await request.body(), Parent)
        return await run_in_threadpool(respond, pid, query)

    @app.post(route + ACTIONS[1])
    async def fetch(pid: str, request: Request):
        query = _parse(await request.body(), Confirmation)
        return await run_in_threadpool(respond, pid, query)
