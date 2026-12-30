"""Resume a user's manual screening of exactly one verified set of search pages."""

from __future__ import annotations

from collections import Counter
from hashlib import sha256

from fastapi import Request, Response
from pydantic import Field, model_validator
from starlette.concurrency import run_in_threadpool

from . import project_indexes, screening_export, screening_store, search_summary
from .assistant._protocol import decode
from .screening_store import Decision, Digest, PrivateFile, fingerprint
from .storage import Conflict, check_id

KIND = "screening"
ACTIONS = tuple(f"/literature/screening/{op}" for op in ("open", "save", "clear", "download", "revoke"))
MAX_BYTES = 4096
INVALID = "请核对所选轮次、状态与理由，排除须有理由。撤回、清空或分享个人筛读前请另行确认。"
_CHANGED = "本批检索清单或条目已变化。请重新汇总相同项目、方案与轮次后再打开筛读。"


class Open(search_summary.Selection):
    summary_sha256: Digest


class Action(Open):
    preview_id: search_summary.Ticket
    revision: Digest


class Save(Action, Decision):
    row_number: int = Field(ge=1, le=4200)
    row_key: Digest
    confirm_reset: bool

    @model_validator(mode="after")
    def confirmed(self):
        if self.confirm_reset != (self.status == "unread"):
            raise ValueError
        return self


class Clear(Action):
    confirm_clear: bool


class Download(Action):
    confirm_private: bool


def _entries(keys, choices):
    unread = Decision(status="unread", reason="")
    rows = [
        {"row_number": n, "row_key": key, **choices.get(key, unread).model_dump()}
        for n, key in enumerate(keys, 1)
    ]
    totals = Counter(row["status"] for row in rows)
    return rows, {key: totals[key] for key in screening_export.STATES}


def _edit(q, keys, choices):
    if isinstance(q, Clear):
        if not choices:
            raise Conflict("本批还没有保存的筛读决定。")
        return {}
    if q.row_number > len(keys) or keys[q.row_number - 1] != q.row_key:
        raise Conflict(_CHANGED)
    new = choices.copy()
    if q.status == "unread":
        new.pop(q.row_key, None)
    else:
        new[q.row_key] = Decision(status=q.status, reason=q.reason)
    if new == choices:
        raise Conflict("这一项的筛读决定没有变化，请核对本次选择。")
    return new


def _review(store, private, previews, scope, pid, q):
    if (
        len(set(q.return_ids)) != len(q.return_ids)
        or (isinstance(q, Clear) and not q.confirm_clear)
        or (isinstance(q, Download) and not q.confirm_private)
    ):
        raise ValueError(INVALID)
    key = project_indexes.Project(id=pid, plan_id=q.plan_id, updated_at=q.updated_at)
    project = {"id": pid, "selected_plan_id": key.plan_id, "updated_at": key.updated_at}
    raw = project_indexes.read_index(store, pid, project_indexes.MAX_PROJECT)
    digest = sha256(raw).digest()
    base = q.model_dump(include=set(Open.model_fields))
    binding = {"snapshot": digest.hex(), **base}
    if isinstance(q, Action):
        previews.verify(KIND, project, {**binding, "revision": q.revision}, q.preview_id)
    public, ordered, summary, hashes = search_summary.read_selection(raw, key, q)
    if ordered != q.return_ids or sha256(public).hexdigest() != q.summary_sha256:
        raise Conflict(_CHANGED)
    if not summary["rows"]:
        raise Conflict("所选页没有保留的题录，请改选有返回项的检索轮次。")

    # Publication software version, current bibliography and unrelated later
    # searches can change. Bind persistence to the receipts and their original
    # order, not to a presentation hash or the current position in a filter.
    batch = fingerprint(["molweave.screening.v1", pid, q.plan_id, ordered])
    receipts = fingerprint(hashes)
    keys = []
    for n, row in enumerate(summary["rows"], 1):
        first = row["occurrences"][0]
        origin = [first["history_number"], first["source"], first["position"]]
        # Positions can be absent. The verified original order still distinguishes
        # identical titles at multiple locations without a DOI.
        keys.append(fingerprint([batch, receipts, n, row["identity"], row["doi"], origin]))
    previous = private.read()
    if isinstance(q, Action) and q.revision != previous.sha256:
        raise Conflict(screening_store.STALE)
    saved = previous.batches.get(batch)
    if saved and (saved.receipts != receipts or not saved.decisions.keys() <= set(keys)):
        raise Conflict(_CHANGED)
    choices = saved.decisions if saved else {}

    def recheck():
        private.check_home()
        project_indexes.recheck(store, [key], [digest])

    def consume():
        recheck()
        private.verify(previous)
        previews.consume(KIND, project, {**binding, "revision": previous.sha256}, q.preview_id)

    if isinstance(q, Download):
        if not choices:
            raise Conflict("请先明确保存至少一条筛读决定，再单独下载筛读包。")
        entries, counts = _entries(keys, choices)
        payload = screening_export.download(summary, public, entries, counts)
        consume()
        return Response(
            payload,
            media_type="application/zip",
            headers={"Content-Disposition": 'attachment; filename="MolWeave-Screening.zip"'},
        )
    if isinstance(q, (Save, Clear)):
        choices = _edit(q, keys, choices)
        current = previous.edited(batch, receipts, choices)
        private.replace(current, consume)
    else:
        recheck()
        private.verify(previous)
        current = previous
    entries, counts = _entries(keys, choices)
    ticket = previews.issue(KIND, project, {**binding, "revision": current.sha256}, scope=scope)
    return {
        "project_id": pid,
        **base,
        "revision": current.sha256,
        "preview_id": ticket["preview_id"],
        "expires_in": previews.TTL,
        "counts": counts,
        "entries": entries,
    }


def register(app, route, store, jobs, previews):
    identity = store.root.stat()

    def handle(pid, q):
        check_id(pid)
        scope = (KIND, pid)
        if isinstance(q, search_summary.Revoke):
            previews.revoke(q.preview_id, scope=scope)
            return {"revoked": True}
        with project_indexes.claim(jobs, [pid]):
            try:
                private = PrivateFile(store.root, identity, pid)
                return _review(store, private, previews, scope, pid, q)
            finally:
                if isinstance(q, Action):
                    previews.discard(q.preview_id, scope=scope)

    def endpoint(model):
        async def respond(pid: str, request: Request):
            body = await request.body()
            try:
                if len(body) > MAX_BYTES:
                    raise ValueError
                query = model.model_validate(decode(body.decode("utf-8")))
            except (ValueError, TypeError, RecursionError, OverflowError):
                raise ValueError(INVALID) from None
            return await run_in_threadpool(handle, pid, query)

        return respond

    for path, model in zip(ACTIONS, (Open, Save, Clear, Download, search_summary.Revoke), strict=True):
        app.post(route + path)(endpoint(model))
