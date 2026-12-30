"""One-use DOI suggestions for a saved, ordinary, DOI-less journal reference."""

from __future__ import annotations

from collections import OrderedDict
from hashlib import sha256
from threading import Lock
from typing import Annotated, Literal

from fastapi import Request
from pydantic import Field
from starlette.concurrency import run_in_threadpool
from starlette.responses import JSONResponse

from . import library
from .assistant._protocol import decode
from .literature import doi, online
from .literature import doi_finder as finder
from .models import Payload, ReviewKey
from .storage import Conflict, Forbidden, encode

KIND = "doi-finder"
ACTIONS = tuple(f"/{KIND}/{action}" for action in ("preview", "search", "apply", "revoke"))
MAX_BYTES = 8192
INVALID = "请只提交当前无 DOI 的题录编号和一组公开条件，核对查询方式、字段、长度和本次许可。"
_EXPIRED = "原题录、查询或许可已变化或失效，请回到当前方案重新预览。"
_Ticket = Annotated[str, Field(pattern=r"^[a-zA-Z0-9_-]{32}$")]


class Title(Payload):
    mode: Literal["title"]
    title: str = Field(min_length=2, max_length=500)


class Index(Payload):
    mode: Literal["index"]
    issn: str = Field(max_length=16)
    year: str = Field(max_length=4)
    volume: str = Field(max_length=32)
    locator: str = Field(max_length=32)


class Preview(ReviewKey):
    updated_at: str = Field(min_length=1, max_length=64)
    query: Title | Index


class Search(Preview):
    preview_id: _Ticket
    consent: bool


class Apply(Preview):
    result_id: _Ticket
    position: int = Field(ge=1, le=finder.LIMIT)
    doi: str = Field(min_length=1, max_length=320)
    reviewed: bool


class Revoke(Payload):
    preview_id: _Ticket


def _parse(body, model, previews, scope):
    raw = None
    try:
        if len(body) > MAX_BYTES:
            raise ValueError
        raw = decode(body.decode("utf-8"))
        return model.model_validate(raw)
    except (ValueError, TypeError, RecursionError, OverflowError):
        if isinstance(raw, dict) and model in (Search, Apply):
            key = raw.get("preview_id" if model is Search else "result_id")
            if isinstance(key, str):
                previews.discard(key, scope=scope)
        raise ValueError(INVALID) from None


def _context(p, request):
    if request.updated_at != p["updated_at"]:
        raise Conflict(_EXPIRED)
    ref, original = library.doi_target(p, request)
    query = request.query.model_dump()
    view = finder.preview(p, ref["id"], query)
    existing = {doi._normalize(row.get("doi")) for row in [*p["literature"], *p.get("curated", [])]}
    # Bind the saved target even for a local change with an unchanged timestamp.
    binding = {
        "request": query,
        "view": view,
        "original": sha256(encode(ref)).hexdigest(),
        "duplicates": sorted(existing),
    }
    return ref, original, view, existing, binding


def _choice(position, identifier):
    return sha256(encode([position, identifier])).digest()


class _Choices:
    """The preview registry owns expiry and revocation. Retain no response or title."""

    def __init__(self, previews):
        self.lock = Lock()
        self.previews = previews
        self.offers = OrderedDict()

    def reset(self, scope):
        with self.lock:
            self.offers.pop(scope, None)
            self.previews.discard_scope(scope)

    def revoke(self, scope, key):
        # The service may have finished a search while the browser still holds
        # only its preview ID. Revoke that result too, but never a newer one.
        with self.lock:
            entry = self.offers.get(scope)
            if entry and key in entry[:2]:
                key = entry[1]
                del self.offers[scope]
            self.previews.revoke(key, scope=scope)

    def offer(self, scope, project, binding, preview_id, rows):
        choices = {_choice(r["position"], r["doi"]) for r in rows if r["can_apply"]}
        with self.lock:
            self.previews.consume(KIND, project, binding, preview_id)
            while len(self.offers) >= self.previews.CAPACITY:
                old_scope, (_, ticket, _) = self.offers.popitem(last=False)
                self.previews.discard(ticket, scope=old_scope)
            ticket = self.previews.issue("doi-choice", project, binding, scope=scope)["preview_id"]
            self.offers[scope] = (preview_id, ticket, choices)
            return ticket

    def take(self, scope, project, binding, request):
        with self.lock:
            entry = self.offers.get(scope)
            if not entry or entry[1] != request.result_id:
                raise Conflict(_EXPIRED)
            _, _, choices = self.offers.pop(scope)
            self.previews.consume("doi-choice", project, binding, request.result_id)
        if not request.reviewed:
            raise Forbidden("请先回到原刊核对，再确认只填入空 DOI。")
        if _choice(request.position, request.doi) not in choices:
            raise Conflict("未找到本次可带入的 DOI 和原位置，或与项目题录重复。请重新预览。")
        return {"reference_id": request.reference_id, "position": request.position, "doi": request.doi}


def _search(view, ref, original, existing):
    try:
        data = online._json_request("crossref", view["params"])
        return finder.results(data, view, ref, original, existing)
    except TimeoutError:
        message = "Crossref 等待超时，请稍后重新预览。"
    except online.access.RateLimited:
        message = "Crossref 暂时限流，请稍后重试。"
    except Exception:  # noqa: BLE001 - never expose remote content, URLs or a connection exception
        message = "无法取得或核对 Crossref 返回的题录，请稍后重试，或按原刊手工校补。"
    return JSONResponse({"error": message}, status_code=502)


def register(app, route, store, jobs, previews):
    offers = _Choices(previews)

    def lookup(pid, request, scope):
        with jobs.searching(pid):
            try:
                with jobs.writing(pid) as project:
                    if not request.consent:
                        raise Forbidden("请单独确认本次只向 Crossref 发送所列公开字段。")
                    ref, original, view, existing, binding = _context(project, request)
                    # searching(pid) reserves dispatch until the final discard below.
                    # The preview stays revocable during the socket wait.
                    previews.verify(KIND, project, binding, request.preview_id)
                result = _search(view, ref, original, existing)
                if isinstance(result, JSONResponse):
                    return result
                with jobs.writing(pid) as current:
                    if current != project:
                        raise Conflict(_EXPIRED)
                    ticket = offers.offer(scope, current, binding, request.preview_id, result["items"])
                    return {**result, "result_id": ticket, "expires_in": previews.TTL}
            finally:
                previews.discard(request.preview_id, scope=scope)

    def respond(pid, request, scope):
        if isinstance(request, Revoke):
            offers.revoke(scope, request.preview_id)
            return {"revoked": True}
        if isinstance(request, Search):
            return lookup(pid, request, scope)
        with jobs.writing(pid) as project:
            if isinstance(request, Apply):
                try:
                    *_, binding = _context(project, request)
                    return offers.take(scope, project, binding, request)
                finally:
                    previews.discard(request.result_id, scope=scope)
            offers.reset(scope)
            _, _, view, _, binding = _context(project, request)
            ticket = previews.issue(KIND, project, binding, scope=scope)["preview_id"]
            return {**view, "preview_id": ticket, "expires_in": previews.TTL}

    def endpoint(model):
        async def post(pid: str, request: Request):
            scope = (KIND, pid)
            query = _parse(await request.body(), model, previews, scope)
            return await run_in_threadpool(respond, pid, query, scope)

        return post

    for suffix, model in zip(ACTIONS, (Preview, Search, Apply, Revoke), strict=True):
        app.post(route + suffix)(endpoint(model))
