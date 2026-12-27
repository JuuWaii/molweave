"""Ephemeral ISSN discovery. Project data bind the approval but never enter the request."""

from __future__ import annotations

import re
from typing import Annotated, Literal
from unicodedata import category
from urllib.parse import urlencode

from fastapi import Request
from pydantic import Field, field_validator
from starlette.concurrency import run_in_threadpool

from . import cnjournals, retrieval, workflow
from .assistant._protocol import decode
from .journal_favorites import Add, Favorites, ListFavorites, Remove
from .literature import _openalex, crossref_journals, journals
from .literature.journal import journal_code
from .models import OpenAlexChoice, Payload, PlanChoice, SearchConfirmation
from .storage import Conflict, Forbidden

KIND = "journals"
CROSSREF = "crossref-journals"
LOCAL, PREVIEW, LOOKUP, CROSSREF_PREVIEW, CROSSREF_LOOKUP, CANCEL, LIST, SAVE, REMOVE = ACTIONS = (
    "/journals/local",
    "/journals/preview",
    "/journals/lookup",
    "/journals/crossref/preview",
    "/journals/crossref/lookup",
    "/journals/cancel",
    "/journals/favorites/list",
    "/journals/favorites/add",
    "/journals/favorites/remove",
)
MAX_BYTES = 4096
INVALID = "请只填写公开刊名（最多 120 字）或单个有效 ISSN，不要粘贴链接、课题、联系方式或密钥。"
_UNAVAILABLE = "无法安全核对 OpenAlex 返回的期刊。请改查本机目录或稍后重新预览。"
_CROSSREF_ENDPOINT = "https://api.crossref.org/journals"
_CROSSREF_ERROR = "无法安全核对 Crossref 返回的期刊。请改查本机目录或稍后重新预览。"
_ENDPOINT = "https://api.openalex.org/sources"
_FIELDS = (
    "id,display_name,alternate_titles,abbreviated_title,type,issn,issn_l,"
    "host_organization_name,country_code,is_oa"
)


class Name(PlanChoice):
    name: str = Field(max_length=120)
    with_favorites: bool = False

    @field_validator("name")
    @classmethod
    def plain(cls, value):
        if any(category(c)[0] == "C" or c in "\u2028\u2029" for c in value):
            raise ValueError
        return value.strip()


class DirectoryQuery(Name):
    wait_seconds: int = 10

    @field_validator("wait_seconds")
    @classmethod
    def wait(cls, value):
        journals._wait_options(value)
        return value

    def describe(self, view):
        if not self.with_favorites and self.wait_seconds == 10:
            return view
        return {**view, "with_favorites": self.with_favorites, "wait_seconds": self.wait_seconds}


class Query(DirectoryQuery, OpenAlexChoice):
    pass


_Ticket = Annotated[str, Field(pattern=r"^[a-zA-Z0-9_-]{32}$")]


class Confirm(Query, SearchConfirmation):
    preview_id: _Ticket


class CrossrefQuery(DirectoryQuery):
    """Separate from OpenAlexChoice. No credential fields, even empty or false."""


class CrossrefConfirm(CrossrefQuery):
    preview_id: _Ticket
    consent: bool


class Cancel(PlanChoice):
    preview_id: _Ticket


_CONFIRMATIONS = (Confirm, CrossrefConfirm)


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


class _Catalog(Payload):
    name: _Text
    english_name: _Text
    issns: list[str] = Field(min_length=1, max_length=12)


class _Match(_Catalog):
    title_match: bool
    shared_issns: list[str] = Field(max_length=12)


class _CrossrefJournal(Journal):
    id: str = Field(pattern="^CR-[1-8]$")
    match: Literal["title", "related", "issn"]
    issn_types: dict[str, list[Literal["print", "electronic"]]]
    catalog_matches: list[_Match] = Field(max_length=64)


class _CrossrefResult(Result):
    source: Literal["crossref"]
    local_suggestion: _Catalog | None
    rows: list[_CrossrefJournal] = Field(max_length=8)


def _check_crossref(result):
    """Only explicit, unambiguous ISSNs from this response may reach the article form."""
    name = result.name
    _, code = journals._query(name, local=True)
    suggestion = result.local_suggestion.model_dump() if result.local_suggestion else None
    if (
        suggestion != crossref_journals.local_suggestion(name)
        or result.received > 8
        or (
            code
            and (
                len(result.rows) != 1
                or result.total != 1
                or result.received != 1
                or code not in result.rows[0].issns
            )
        )
    ):
        raise ValueError
    used = set()
    position = 0
    directory = cnjournals.catalog()
    for row in result.rows:
        match = (
            "issn"
            if code
            else "title"
            if journals._key(name) == journals.journal_key(row.display_name)
            else "related"
        )
        ordinal = int(row.id[3:])
        facts = {"display_name": row.display_name, "issns": row.issns, "warnings": []}
        if (
            not position < ordinal <= result.received
            or row.match != match
            or row.aliases
            or row.matched_alias
            or row.issn_l
            or row.country_code
            or row.is_oa is not None
            or journals._plain(row.display_name, 200) != row.display_name
            or journals._plain(row.publisher, 200) != row.publisher
            or used.intersection(row.issns)
            or list(row.issn_types) != row.issns
            or any(
                v not in ([], ["print"], ["electronic"], ["print", "electronic"])
                for v in row.issn_types.values()
            )
            or [m.model_dump() for m in row.catalog_matches]
            != crossref_journals._compare(facts, directory)
        ):
            raise ValueError
        position = ordinal
        used.update(row.issns)


def _checked(raw, name, source):
    model = _CrossrefResult if source == "crossref" else Result
    result = model.model_validate(raw)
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
            or (source == "openalex" and not re.fullmatch("S[1-9][0-9]{0,17}", j.id))
            or (j.matched_alias and j.matched_alias not in j.aliases)
            or len(set(j.issns)) != len(j.issns)
            or any(journal_code(code) != code for code in j.issns)
            or (j.issn_l and journal_code(j.issn_l) != j.issn_l)
        ):
            raise ValueError
    if source == "crossref":
        _check_crossref(result)
    return result.model_dump()


def _parse(body, model, previews):
    raw = None
    try:
        if len(body) > MAX_BYTES:
            raise ValueError
        raw = decode(body.decode("utf-8"))
        return model.model_validate(raw)
    except (ValueError, TypeError, RecursionError, OverflowError):
        if model in (ListFavorites, Add, Remove):
            raise ValueError("请刷新常用期刊，并仅选择本次查刊结果或列表中的具体刊号。") from None
        if model in _CONFIRMATIONS and isinstance(raw, dict) and isinstance(raw.get("preview_id"), str):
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
    return query.describe(retrieval.preview(view, query.use_openalex_key))


def _crossref_preview(query):
    # Check the entire one-request display before it can be signed or consumed.
    text = query.name
    try:
        view = crossref_journals.preview_crossref_journals(text)
        _, code = journals._query(text, local=True)
        suggestion = crossref_journals.local_suggestion(text)
    except ValueError:
        raise ValueError(
            "请核对一个公开刊名或单个 ISSN。刊号应有 8 位，末位可为 X，需通过校验位检查。"
        ) from None
    endpoint = _CROSSREF_ENDPOINT + ("/" + code if code else "")
    params = {} if code else {"query": text, "rows": 8}
    expected = {
        "source": "crossref",
        "upstream": "crossref",
        "endpoint": endpoint,
        "params": params,
        "url": endpoint if code else endpoint + "?" + urlencode(params),
    }
    if (
        not isinstance(view, dict)
        or set(view) != {"kind", "name", "sources", "queries", "local_suggestion", "warnings"}
        or view["kind"] != KIND
        or view["name"] != text
        or view["sources"] != ["crossref"]
        or view["queries"] != [expected]
        or view["local_suggestion"] != suggestion
    ):
        raise Conflict("Crossref 查刊条件或目的地不符，请重新预览。")
    return query.describe(view)


def _crossref_lookup(name, options):
    try:
        return _checked(crossref_journals.lookup_crossref_journals(name, **options), name, "crossref")
    except journals.JournalUnavailable as exc:
        raise RuntimeError(str(exc)) from None
    except Exception:  # noqa: BLE001 - never reflect the remote body or validation details
        raise RuntimeError(_CROSSREF_ERROR) from None


def _lookup(name, key, options):
    try:
        raw = journals.lookup_journals(name, **_openalex.options(key), **options)
        result = _checked(raw, name, "openalex")
        _openalex.check_public(result, key)
        return result
    except journals.JournalUnavailable as exc:
        message = _UNAVAILABLE if _openalex.reflected(str(exc), key) else str(exc)
        raise RuntimeError(message) from None
    except Exception:  # noqa: BLE001 - suppress upstream and validation details
        raise RuntimeError(_UNAVAILABLE) from None


def _local(query):
    try:
        items = journals.local_journals(query.name)
    except ValueError:
        if re.fullmatch(r"(?:[ep]?issn[ :]*)?[0-9X -]+", query.name, re.IGNORECASE | re.ASCII):
            raise ValueError("请核对单个 ISSN 的 8 位字符和校验位，末位可以是 X。") from None
        raise ValueError(INVALID) from None
    try:
        return _checked(items, query.name, "local")
    except ValueError:
        raise RuntimeError("本机目录核对失败，请检查安装文件。") from None


def _approve(project, query, previews):
    crossref = isinstance(query, CrossrefConfirm)
    if not query.consent:
        source = "Crossref" if crossref else "OpenAlex"
        raise Forbidden(f"请先核对查刊条件并确认仅本次查询 {source} 期刊目录。")
    view = _crossref_preview(query) if crossref else preview(query)
    previews.consume(CROSSREF if crossref else KIND, project, view, query.preview_id)
    if crossref:
        return None
    if query.openalex_api_key is not None and not query.use_openalex_key:
        raise ValueError("匿名查刊不接收密钥，请重新预览。")
    return retrieval.credential(query, view)


def register(app, route, store, jobs, previews):
    favorites = Favorites(store.root)

    def publish(project, query, result):
        return favorites.offer(project, result) if query.with_favorites else result

    def respond(pid, query):
        scope = (KIND, pid)
        if isinstance(query, Cancel):
            # Revoke only an unused ticket. A submitted request cannot be recalled.
            workflow.same_plan(store.load(pid), query)
            previews.revoke(query.preview_id, scope=scope)
            return {"cancelled": True}
        if type(query) is ListFavorites:
            project = store.load(pid)
            workflow.same_plan(project, query)
            return favorites.handle(project, query)
        with jobs.writing(pid) as project:
            if isinstance(query, ListFavorites):
                workflow.same_plan(project, query)
                return favorites.handle(project, query)
            if not isinstance(query, _CONFIRMATIONS):
                workflow.same_plan(project, query)
                previews.discard_scope(scope)
                favorites.invalidate(pid)
                if not isinstance(query, DirectoryQuery):
                    return publish(project, query, _local(query))
                crossref = isinstance(query, CrossrefQuery)
                view = _crossref_preview(query) if crossref else preview(query)
                ticket = previews.issue(CROSSREF if crossref else KIND, project, view, scope=scope)
                return {**ticket, "expires_in": previews.TTL}

            # A double-click that did not claim the project cannot retire the ticket.
            try:
                workflow.same_plan(project, query)
                key = _approve(project, query, previews)
            finally:
                previews.discard(query.preview_id)
            # Only a private digest of this in-flight lookup remains. A newer
            # preview or local search supersedes it without blocking on the socket.
            pending = previews.issue("journal-result", project, {}, scope=scope)["preview_id"]

        try:
            options = {"wait_seconds": 30} if query.wait_seconds == 30 else {}
            result = (
                _crossref_lookup(query.name, options)
                if isinstance(query, CrossrefConfirm)
                else _lookup(query.name, key, options)
            )
            with jobs.writing(pid) as current:
                if current != project:
                    raise Conflict("项目已变化，请回到当前方案重新查刊。")
                previews.consume("journal-result", current, {}, pending)
                return publish(current, query, result)
        finally:
            previews.discard(pending)

    def endpoint(model):
        async def post(pid: str, request: Request):
            data = _parse(await request.body(), model, previews)
            return await run_in_threadpool(respond, pid, data)

        return post

    for suffix, model in zip(
        ACTIONS,
        (Name, Query, Confirm, CrossrefQuery, CrossrefConfirm, Cancel, ListFavorites, Add, Remove),
        strict=True,
    ):
        app.post(route + suffix)(endpoint(model))
