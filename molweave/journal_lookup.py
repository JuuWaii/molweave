"""Ephemeral ISSN discovery. Project data bind the approval but never enter the request."""

from __future__ import annotations

import re
from typing import Annotated, Literal
from unicodedata import category
from urllib.parse import urlencode

from fastapi import Request
from pydantic import Field, field_validator
from starlette.concurrency import run_in_threadpool

from . import retrieval, workflow
from .assistant._protocol import decode
from .literature import _openalex, journals
from .literature.journal import journal_code
from .models import OpenAlexChoice, Payload, PlanChoice, SearchConfirmation
from .storage import Conflict, Forbidden

KIND = "journals"
LOCAL, PREVIEW, LOOKUP = ACTIONS = ("/journals/local", "/journals/preview", "/journals/lookup")
MAX_BYTES = 4096
INVALID = "请只填写公开刊名（最多 120 字）或在本机按 ISSN 查找，不要粘贴链接、课题、联系方式或密钥。"
_UNAVAILABLE = "无法安全核对 OpenAlex 返回的期刊。请改查本机目录或稍后重新预览。"
_ENDPOINT = "https://api.openalex.org/sources"
_FIELDS = (
    "id,display_name,alternate_titles,abbreviated_title,type,issn,issn_l,"
    "host_organization_name,country_code,is_oa"
)


class Name(PlanChoice):
    name: str = Field(max_length=120)

    @field_validator("name")
    @classmethod
    def plain(cls, value):
        if any(category(c)[0] == "C" or c in "\u2028\u2029" for c in value):
            raise ValueError
        return value.strip()


class Query(Name, OpenAlexChoice):
    pass


class Confirm(Query, SearchConfirmation):
    preview_id: str = Field(pattern=r"^[a-zA-Z0-9_-]{32}$")


_Text = Annotated[str, Field(min_length=1, max_length=200)]
_Notes = Annotated[list[_Text], Field(max_length=32)]


class Journal(Payload):
    id: str
    display_name: _Text
    aliases: list[_Text] = Field(max_length=12)
    matched_alias: str
    issns: list[str] = Field(max_length=12)
    issn_l: str
    publisher: str = Field(max_length=200)
    country_code: str = Field(pattern="^([A-Z]{2})?$")
    is_oa: bool | None
    warnings: _Notes


class Result(Payload):
    kind: Literal["journals"]
    source: Literal["openalex", "local"]
    name: str
    total: int | None = Field(ge=0, le=2**53 - 1)
    received: int = Field(ge=0, le=64)
    skipped: int = Field(ge=0, le=64)
    rows: list[Journal] = Field(max_length=64)
    warnings: _Notes


def _checked(raw, name, source):
    result = Result.model_validate(raw)
    local = source == "local"
    if (
        result.source != source
        or result.name != name
        or result.received > (64 if local else 10)
        or result.received != len(result.rows) + result.skipped
        or (result.total is not None and result.total < result.received)
        or len({j.id for j in result.rows}) != len(result.rows)
    ):
        raise ValueError
    for j in result.rows:
        if (
            (local and (j.id not in j.issns or j.issn_l))
            or (not local and not re.fullmatch("S[1-9][0-9]{0,17}", j.id))
            or (j.matched_alias and j.matched_alias not in j.aliases)
            or len(set(j.issns)) != len(j.issns)
            or any(journal_code(code) != code for code in j.issns)
            or (j.issn_l and journal_code(j.issn_l) != j.issn_l)
        ):
            raise ValueError
    return result.model_dump()


def _parse(body, model, previews):
    raw = None
    try:
        if len(body) > MAX_BYTES:
            raise ValueError
        raw = decode(body.decode("utf-8"))
        return model.model_validate(raw)
    except (ValueError, TypeError, RecursionError, OverflowError):
        if model is Confirm and isinstance(raw, dict) and isinstance(raw.get("preview_id"), str):
            previews.discard(raw["preview_id"])
        raise ValueError(INVALID) from None


def preview(query):
    if not query.name:
        raise ValueError(INVALID)
    try:
        view = journals.preview_journals(query.name)
    except ValueError:
        raise ValueError(INVALID) from None
    params = {"filter": "type:journal", "search": query.name, "per_page": 10, "select": _FIELDS}
    request = {
        "source": "openalex",
        "upstream": "openalex",
        "endpoint": _ENDPOINT,
        "url": _ENDPOINT + "?" + urlencode(params),
        "params": params,
    }
    if (
        set(view) != {"kind", "name", "sources", "queries", "warnings"}
        or view["kind"] != KIND
        or view["name"] != query.name
        or view["sources"] != ["openalex"]
        or view["queries"] != [request]
    ):
        raise Conflict("查刊条件或请求目的地不符，请重新预览。")
    return retrieval.preview(view, query.use_openalex_key)


def _lookup(name, key):
    try:
        raw = journals.lookup_journals(name, **_openalex.options(key))
        result = _checked(raw, name, "openalex")
        _openalex.check_public(result, key)
        return result
    except journals.JournalUnavailable as exc:
        message = _UNAVAILABLE if _openalex.reflected(str(exc), key) else str(exc)
        raise RuntimeError(message) from None
    except Exception:  # noqa: BLE001 - suppress upstream and validation details
        raise RuntimeError(_UNAVAILABLE) from None


def register(app, route, store, jobs, previews):
    def respond(pid, query):
        # Only the request that holds this project lock may retire the ticket.
        # A concurrent double-click must not invalidate the first confirmation.
        with jobs.writing(pid) as project:
            try:
                return dispatch(pid, project, query)
            finally:
                if isinstance(query, Confirm):
                    previews.discard(query.preview_id)

    def dispatch(pid, project, query):
        workflow.same_plan(project, query)
        scope = (KIND, pid)
        if not isinstance(query, Confirm):
            previews.discard_scope(scope)
            if not isinstance(query, Query):
                try:
                    items = journals.local_journals(query.name)
                except ValueError:
                    if re.fullmatch(
                        r"(?:[ep]?issn[ :]*)?[0-9X -]+", query.name, re.IGNORECASE | re.ASCII
                    ):
                        raise ValueError(
                            "请核对单个 ISSN 的 8 位字符和校验位，末位可以是 X。"
                        ) from None
                    raise ValueError(INVALID) from None
                try:
                    return _checked(items, query.name, "local")
                except ValueError:
                    raise RuntimeError("本机目录核对失败，请检查安装文件。") from None
            ticket = previews.issue(KIND, project, preview(query), scope=scope)
            return {**ticket, "expires_in": previews.TTL}

        if not query.consent:
            raise Forbidden("请先核对刊名并确认仅本次查询 OpenAlex 期刊目录。")
        view = preview(query)
        previews.consume(KIND, project, view, query.preview_id)
        if query.openalex_api_key is not None and not query.use_openalex_key:
            raise ValueError("匿名查刊不接收密钥，请重新预览。")
        result = _lookup(query.name, retrieval.credential(query, view))
        if store.load(pid) != project:
            raise Conflict("项目已变化，请回到当前方案重新查刊。")
        return result

    def endpoint(model):
        async def post(pid: str, request: Request):
            data = _parse(await request.body(), model, previews)
            return await run_in_threadpool(respond, pid, data)

        return post

    for suffix, model in ((LOCAL, Name), (PREVIEW, Query), (LOOKUP, Confirm)):
        app.post(route + suffix)(endpoint(model))
