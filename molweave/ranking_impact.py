"""Preview, inspect and explicitly approve a project-local journal table change."""

from __future__ import annotations

from contextlib import suppress
from hashlib import sha256
from typing import Literal

from fastapi import Request, Response
from fastapi.responses import JSONResponse
from pydantic import Field
from starlette.concurrency import run_in_threadpool

from . import checklist, lithium, project_indexes, reference_day, storage, workflow
from .assistant._protocol import decode
from .literature import rank_changes
from .models import PlanChoice, Scheme
from .storage import Conflict, Forbidden

KIND = "ranking-impact"
ACTIONS = ("/rankings/preview", "/rankings/download", "/rankings/apply")
MAX_BYTES = 24 * 1024**2
INVALID = "请核对当前方案、项目版本、分区体系和完整的 CSV 文本。下载或保存须使用本次预览。"
_STALE = "项目、方案、分区表、选择或日期已变动，请刷新项目并重新预览。"
_DAMAGED = "无法核对原项目中的分区或题录，请检查项目备份后重试。"


class Preview(PlanChoice):
    updated_at: str = Field(min_length=1, max_length=64)
    scheme: Scheme
    action: Literal["replace", "clear"]
    text: str = Field(max_length=8_000_000)


class Download(Preview):
    preview_id: str = Field(pattern=r"^[a-zA-Z0-9_-]{32}$")


class Apply(Download):
    trusted: bool
    keep_selected: bool


def _revision(store, pid, project=None):
    raw = storage.safe_path(store.project_dir(pid), "project.json").read_bytes()
    if project is not None:
        # Bind the exact revision loaded under the project claim, even on an
        # older installation whose manifest has different JSON whitespace.
        canonical = storage.encode(project)
        if raw != canonical:
            try:
                if storage.encode(decode(raw.decode("utf-8"))) != canonical:
                    raise Conflict(_STALE)
            except ValueError:
                raise Conflict(_DAMAGED) from None
    return sha256(raw).hexdigest()


def _simulate(p, q, day):
    if q.action == "clear" and q.text != "":
        raise ValueError("清空分区表时不能夹带 CSV。")
    if q.action == "replace" and not q.text.strip():
        raise ValueError("替换必须提供非空的分区表。若要清空，请单独预览清空操作。")
    table = workflow.table_rows(q)
    rank_changes.check_volume(p["literature"], p["rankings"].values())
    rank_changes.check_volume(p["literature"], (table,))
    before = workflow.reference_state(p, as_of=day)
    updated = workflow.with_table(p, q.scheme, table, as_of=day)
    # with_table reclassifies all stored records. Compare only the saved plan's rows.
    after = {
        **updated,
        "literature": [r for r in updated["literature"] if r.get("plan_id") == q.plan_id],
    }
    old = checklist.evaluated(before, day, include_ordinary=False)
    new = checklist.evaluated(after, day, include_ordinary=False)
    return updated, rank_changes.contrast(before, after, old, new, q)


def _respond(store, previews, p, q):
    workflow.same_plan(p, q)
    if (
        type(p["schema_version"]) is not int
        or p["schema_version"] != 1
        or p["version"] not in project_indexes.VERSIONS
        or sum(plan["id"] == q.plan_id for plan in p["plans"]) != 1
    ):
        raise Conflict(_DAMAGED)
    if p["updated_at"] != q.updated_at:
        raise Conflict(_STALE)
    if isinstance(q, Apply) and not q.trusted:
        raise Forbidden("请明确确认本次操作及分区表的授权来源。")
    scope = (KIND, p["id"])
    if not isinstance(q, Download):
        # A replacement attempt retires the old editor, even if the new CSV is invalid.
        previews.discard_scope(scope)
    lithium.verify_project(store, p)
    day = reference_day.current()
    snapshot = _revision(store, p["id"], p)
    updated, view = _simulate(p, q, day)
    proof = {
        "manifest": snapshot,
        "input": sha256(q.text.encode()).hexdigest(),
        "impact": sha256(storage.encode(view)).hexdigest(),
    }

    def current():
        if _revision(store, p["id"]) != snapshot or reference_day.local_day() != day:
            raise Conflict(_STALE)

    if not isinstance(q, Download):
        current()
        ticket = previews.issue(KIND, p, proof, scope=scope)
        return {**view, "preview_id": ticket["preview_id"], "expires_in": previews.TTL}

    # Verify before consuming. An unrelated editor's ticket must remain usable.
    previews.verify(KIND, p, proof, q.preview_id)
    if not isinstance(q, Apply):
        data = storage.encode(rank_changes.portable(view))
        current()
        previews.verify(KIND, p, proof, q.preview_id)
        return Response(
            data,
            media_type="application/json",
            headers={"Content-Disposition": 'attachment; filename="MolWeave-ranking-impact.json"'},
        )

    if q.keep_selected:
        keep = {r["id"] for r in view["rows"] if r["retainable"]}
        updated["selected_literature_ids"] = [
            rid for rid in p["selected_literature_ids"] if rid in keep
        ]
        workflow.matching_references(updated)
    workflow.event(
        updated,
        "rankings",
        scheme=q.scheme,
        count=len(updated["rankings"][q.scheme]),
        retained=len(updated["selected_literature_ids"]),
    )
    result = storage.public_project(updated)
    # Fail before the atomic replace if a damaged field cannot be returned to the editor.
    JSONResponse(result)
    current()
    previews.consume(KIND, p, proof, q.preview_id)
    store.save(updated)
    result["updated_at"] = updated["updated_at"]
    return JSONResponse(result)


def register(app, route, store, jobs, previews):
    def handle(pid, q):
        try:
            with jobs.writing(pid) as p:
                try:
                    return _respond(store, previews, p, q)
                finally:
                    # A concurrent submission that failed to claim the project owns no ticket.
                    if isinstance(q, Apply):
                        with suppress(Conflict):
                            previews.revoke(q.preview_id, scope=(KIND, pid))
        except (
            OSError,
            ArithmeticError,
            RecursionError,
            KeyError,
            IndexError,
            TypeError,
            AttributeError,
        ):
            raise Conflict(_DAMAGED) from None

    def endpoint(model):
        async def respond(pid: str, request: Request):
            body = await request.body()
            try:
                if len(body) > MAX_BYTES:
                    raise ValueError
                q = model.model_validate(decode(body.decode("utf-8")))
            except (ValueError, TypeError, RecursionError, OverflowError):
                raise ValueError(INVALID) from None
            return await run_in_threadpool(handle, pid, q)

        return respond

    for path, model in zip(ACTIONS, (Preview, Download, Apply), strict=True):
        app.post(route + path)(endpoint(model))
