"""Local-only screening and independent, one-use consent for title permutations."""

from __future__ import annotations

import secrets
import threading
from collections import OrderedDict
from dataclasses import dataclass, field
from hashlib import sha256
from typing import Annotated

from fastapi import Request
from pydantic import Field, SecretStr
from starlette.concurrency import run_in_threadpool

from . import focus_screen, workflow
from .assistant import reading as suggestions
from .assistant._protocol import decode
from .literature import reading as literature
from .models import Payload, PlanChoice
from .storage import Conflict, Forbidden, encode

FOCUS = "/reading/focus"
ACTIONS = ("/reading", "/reading/preview", "/reading/order", "/reading/cancel", FOCUS)
MAX_BYTES = 16 * 1024
INVALID = "请检查方案、题名词或勾选的 2–6 篇候选。只有排序确认可填写本次密钥。"
_STALE = "题名初筛已过期或项目、方案、来源发生变化。请重新初筛。"
_UNSAFE = "请选择来自当前方案、可核对原始在线出处的不同未核题名。"
_KIND = "reading-order"
_Ticket = Annotated[str, Field(pattern=r"^[a-zA-Z0-9_-]{32}$")]
_Id = Annotated[str, Field(pattern=r"^ref-[a-f0-9]{20}$")]


_Terms = Annotated[list[Annotated[str, Field(min_length=1, max_length=64)]], Field(max_length=8)]


class _Screen(PlanChoice):
    terms: _Terms = Field(default_factory=list)


class _Focus(_Screen):
    terms: _Terms
    also: _Terms
    separate: _Terms
    updated_at: str = Field(min_length=1, max_length=64)
    return_id: str | None = Field(pattern=r"^[a-f0-9]{32}$")


class _Preview(PlanChoice):
    snapshot_id: str = Field(pattern=r"^[a-f0-9]{64}$")
    reference_ids: list[_Id] = Field(min_length=2, max_length=6)


class _Order(_Preview):
    consent: bool
    preview_id: _Ticket
    api_key: SecretStr | None = Field(default=None, exclude=True, repr=False, max_length=4096)


class _Cancel(PlanChoice):
    preview_id: _Ticket


def _parse(body: bytes, model: type[Payload]):
    try:
        if len(body) > MAX_BYTES:
            raise ValueError
        return model.model_validate(decode(body.decode("utf-8")))
    except (TypeError, ValueError, RecursionError, OverflowError):
        # In particular, never include keys or values from a malformed request.
        raise ValueError(INVALID) from None


def _records(project):
    # Match the visible library, not the exportable subset. Superseded originals
    # stay hidden even if a client supplies their former identifiers explicitly.
    def current(row):
        return row.get("plan_id") == project["selected_plan_id"]

    copies = [ref for ref in project.get("curated", []) if current(ref)]
    replaced = {ref["curation"].get("reference_id") for ref in copies}
    return [
        *[r for r in project["literature"] if current(r) and r["id"] not in replaced],
        *[r for r in copies if r["id"] not in replaced],
    ]


def _digest(project, plan, rows):
    return sha256(
        encode(
            (
                project["id"],
                project["updated_at"],
                plan,
                rows,
                sorted(project.get("review_originals", {})),
            )
        )
    ).digest()


def _title(ref):
    raw = ref.get("title")
    return " ".join(raw.split()) if isinstance(raw, str) else ""


def _permitted(project, ref):
    return (
        ref["id"] not in project.get("review_originals", {})
        and "curation" not in ref
        and ref.get("verified") is False
        and suggestions.safe_title(_title(ref))
    )


def _screen(project, plan, rows, query):
    result = literature.screen_titles(plan, rows, query.terms)
    for record, row in zip(rows, result["rows"], strict=True):
        if row["reference_id"] != record["id"]:
            raise Conflict(_STALE)
        if row["ai_eligible"] and not _permitted(project, record):
            row.update(ai_eligible=False, ai_reason="题名或来源需进一步核对，仅供本机阅读。", source="")
    return result


def _items(project, rows, ids):
    available = {ref["id"]: ref for ref in rows}
    if len(ids) != len(set(ids)) or len(available) != len(rows):
        raise ValueError(_UNSAFE)
    items = []
    for number, identifier in enumerate(ids, 1):
        ref = available.get(identifier)
        if not ref or not _permitted(project, ref):
            raise ValueError(_UNSAFE)
        origin = literature.public_title(ref)
        if origin["ai_eligible"] is not True or origin["title"] != _title(ref):
            raise ValueError(_UNSAFE)
        items.append(
            {
                "reference_id": identifier,
                "label": f"L{number}",
                "title": origin["title"],
                "source": origin["source"],
            }
        )
    return items


@dataclass
class _Panel:
    """Only opaque identifiers and a digest. No titles, terms, responses or credentials."""

    binding: bytes
    scope: tuple[str, str, frozenset[str]] | None = None
    snapshot_id: str = field(default_factory=lambda: secrets.token_hex(32))
    ticket: str | None = None


class _Sessions:
    def __init__(self, previews):
        self.previews = previews
        self.lock = threading.Lock()
        self.panels = OrderedDict()

    def open(self, pid, binding, scope=None):
        with self.lock:
            previous = self.panels.pop(pid, None)
            if previous and previous.ticket:
                self.previews.discard(previous.ticket)
            while len(self.panels) >= 256:
                _, old = self.panels.popitem(last=False)
                if old.ticket:
                    self.previews.discard(old.ticket)
            self.panels[pid] = panel = _Panel(binding, scope)
            return panel.snapshot_id

    def current(self, pid, snapshot, binding):
        with self.lock:
            panel = self.panels.get(pid)
            if not panel or panel.snapshot_id != snapshot or panel.binding != binding:
                raise Conflict(_STALE)
            return panel

    def discard(self, pid, ticket, *, cancel):
        with self.lock:
            panel = self.panels.get(pid)
            if panel and panel.ticket == ticket:
                self.previews.discard(ticket)
                if cancel:
                    panel.ticket = None


def register(app, route, store, jobs, previews):
    sessions = _Sessions(previews)

    def respond(pid, query):
        # Claim the local project only while taking and checking a snapshot. A
        # slow external request must not block changing project or cancelling.
        with jobs.writing(pid) as project:
            ordering = isinstance(query, _Order)
            try:
                plan = workflow.same_plan(project, query)
                if isinstance(query, _Cancel):
                    sessions.discard(pid, query.preview_id, cancel=True)
                    return {"cancelled": True}
                rows = _records(project)
                binding = _digest(project, plan, rows)
                if isinstance(query, _Screen):
                    result = _screen(project, plan, rows, query)
                    scope = None
                    if isinstance(query, _Focus):
                        scope = focus_screen.add_focus(project, rows, query, result)
                    return {**result, "snapshot_id": sessions.open(pid, binding, scope)}
                panel = sessions.current(pid, query.snapshot_id, binding)
                if ordering and panel.ticket != query.preview_id:
                    raise Conflict("阅读排序预览已更换或取消，请重新预览。")
                if not ordering and panel.ticket:
                    sessions.discard(pid, panel.ticket, cancel=True)
                if ordering and not query.consent:
                    raise Forbidden("请核对原题名和发送正文，单独授权一次阅读排序。")
                focus_screen.verify_page(project, panel.scope, query.reference_ids)
                items = _items(project, rows, query.reference_ids)
                titles = [item["title"] for item in items]
                view = suggestions.preview(plan["id"], titles)
                # IDs and source labels bind consent locally and never enter the AI client.
                proof = {**view, "items": items}
                if not ordering:
                    issued = previews.issue(_KIND, project, proof)
                    panel.ticket = issued["preview_id"]
                    return issued
                previews.consume(_KIND, project, proof, query.preview_id)
            finally:
                if ordering:
                    # Retire this project’s ticket on changed plans or stale snapshots too.
                    sessions.discard(pid, query.preview_id, cancel=False)

        key = query.api_key.get_secret_value() if query.api_key else None
        answer = suggestions.order(view, plan["id"], titles, api_key=key)
        with jobs.writing(pid) as latest:
            plan = workflow.same_plan(latest, query)
            current = sessions.current(pid, query.snapshot_id, _digest(latest, plan, _records(latest)))
            focus_screen.verify_page(latest, current.scope, query.reference_ids)
            if current.ticket != query.preview_id:
                raise Conflict("已取消或更换阅读排序预览，旧回复已丢弃。")
            return answer

    @app.post(route + ACTIONS[0])
    async def screen(pid: str, request: Request):
        return await run_in_threadpool(respond, pid, _parse(await request.body(), _Screen))

    @app.post(route + ACTIONS[1])
    async def preview(pid: str, request: Request):
        return await run_in_threadpool(respond, pid, _parse(await request.body(), _Preview))

    @app.post(route + ACTIONS[2])
    async def order(pid: str, request: Request):
        return await run_in_threadpool(respond, pid, _parse(await request.body(), _Order))

    @app.post(route + ACTIONS[3])
    async def cancel(pid: str, request: Request):
        return await run_in_threadpool(respond, pid, _parse(await request.body(), _Cancel))

    @app.post(route + FOCUS)
    async def focus(pid: str, request: Request):
        return await run_in_threadpool(respond, pid, _parse(await request.body(), _Focus))
