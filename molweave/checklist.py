"""Read-only, project-bound view of the *saved* strict literature choices."""

from __future__ import annotations

import json
import secrets
import threading
from collections import OrderedDict
from datetime import date
from hashlib import sha256
from time import monotonic
from typing import Literal

from fastapi import Request, Response
from pydantic import Field
from starlette.concurrency import run_in_threadpool

from . import __version__, literature, lithium, reference_day, workflow
from .attribution import ATTRIBUTION
from .literature.search import window_start
from .models import RANKS, PlanChoice, References
from .storage import Conflict, Missing

ACTIONS = ("/references/checklist", "/references/checklist/download")
MAX_BYTES = 4096
INVALID = "请只提交当前方案编号，下载时还需清单编号和 CSV 或 JSON 格式。"
_EXPIRED = "清单已过期，或项目、方案、文献、选择或日期已改变。请重新打开文献核对清单。"
_BAD_DATA = "无法核对当前方案的题录或已保存选择。请核对分区表、题录和勾选后重试。"


class Download(PlanChoice):
    snapshot_id: str = Field(pattern=r"^[a-zA-Z0-9_-]{32}$")
    format: Literal["csv", "json"]


def _parse(body, model):
    def unique(pairs):
        obj = dict(pairs)
        if len(obj) != len(pairs):
            raise ValueError
        return obj

    try:
        if len(body) > MAX_BYTES:
            raise ValueError
        return model.model_validate(json.loads(body.decode("utf-8"), object_pairs_hook=unique))
    except (ValueError, TypeError, OverflowError, RecursionError) as exc:
        raise ValueError(INVALID) from exc


def _ordinary(p, current, today):
    """Keep independent manual/reused citations. Corrections never replace the strict original."""
    ids = {r["id"] for r in current}
    seen = {literature.reference_key(r) for r in current}
    copies = p.get("curated", [])
    replaced = {r["curation"].get("reference_id") for r in copies}
    # Do not count the first correction of a candidate as a second independent work.
    ids.update(r["id"] for r in copies if r["curation"].get("reference_id") in ids)
    for ref in copies:
        if ref.get("plan_id") != p["selected_plan_id"] or ref["id"] in replaced:
            continue
        key = literature.reference_key(ref)
        if ref["curation"].get("reference_id") in ids or key in seen:
            continue
        seen.add(key)
        raw = ref.get("date", "")
        day = date.fromisoformat(raw) if len(raw) == 10 else None
        inside = day is not None and window_start(today) <= day <= today
        label = "日期不完整" if day is None else "窗口内" if inside else "窗口外"
        yield {
            **ref,
            "in_window": inside,
            "date_status": f"发表 {raw}，{label}",
            "metadata_verified": False,
            "method_verified": False,
            "scie": False,
            "verified": False,
            "rankings": {"jcr": [], "cas": []},
            "eligible": {"jcr": False, "cas": False},
        }


def _matches(p, ref, filters):
    # Run the actual export gate, including any plan-specific requirements. A one-row
    # view avoids a full literature scan per ID and the 300-selection limit per query.
    choice = References(ids=[ref["id"]], **filters)
    try:
        return bool(workflow.matching_references({**p, "literature": [ref]}, choice))
    except ValueError:
        return False


def build(project, today):
    return evaluated(workflow.reference_state(project, as_of=today), today)


def evaluated(p, today, *, include_ordinary=True):
    """Evaluate a freshly classified set against all three actual export gates."""
    plan = workflow.selected(p)
    saved = References(ids=p["selected_literature_ids"], **p["reference_filter"])
    filters = saved.model_dump(exclude={"ids"})
    refs = p["literature"]
    allowed = {}
    for r in refs:
        grades = {
            scheme: _matches(p, r, {"scheme": scheme, "ranks": ranks})
            for scheme, ranks in RANKS.items()
        }
        grades["saved"] = (
            grades[saved.scheme]
            if set(saved.ranks) == set(RANKS[saved.scheme])
            else _matches(p, r, filters)
        )
        allowed[r["id"]] = grades
    if not set(saved.ids) <= allowed.keys():
        raise Conflict(_BAD_DATA)
    ordinary = list(_ordinary(p, refs, today)) if include_ordinary else []
    for r in ordinary:
        allowed[r["id"]] = {"jcr": False, "cas": False, "saved": False}
    rows = [*refs, *ordinary]
    if len(allowed) != len(rows):
        raise Conflict(_BAD_DATA)
    return literature.reference_checklist(
        plan,
        rows,
        as_of=today.isoformat(),
        saved_filter=filters,
        selected_ids=saved.ids,
        eligible=allowed,
        software={"version": __version__, **ATTRIBUTION},
    )


class Snapshots:
    """Allow CSV and JSON from the same view. Never cache project data or rendered rows."""

    TTL = 600
    CAPACITY = 128

    def __init__(self):
        self._entries = OrderedDict()
        self._lock = threading.Lock()

    @staticmethod
    def signature(p, view):
        data = (p["id"], p["updated_at"], p["selected_plan_id"], view)
        return sha256(
            json.dumps(data, ensure_ascii=False, allow_nan=False, sort_keys=True).encode()
        ).digest()

    def issue(self, digest):
        key = secrets.token_urlsafe(24)
        with self._lock:
            while len(self._entries) >= self.CAPACITY:
                self._entries.popitem(last=False)
            self._entries[key] = (monotonic() + self.TTL, digest)
        return key

    def verify(self, key, digest=None):
        with self._lock:
            item = self._entries.get(key)
        if not item or item[0] <= monotonic() or (digest is not None and item[1] != digest):
            raise Conflict(_EXPIRED)


def register(app, route, store, jobs):
    snapshots = Snapshots()

    def respond(pid, request):
        download = isinstance(request, Download)
        if download:
            snapshots.verify(request.snapshot_id)
        # Use the project's existing exclusive lock, without saving any project data.
        with jobs.writing(pid) as p:
            workflow.same_plan(p, request)
            lithium.verify_project(store, p)
            today = reference_day.current()
            try:
                view = build(p, today)
                digest = snapshots.signature(p, view)
                if download:
                    snapshots.verify(request.snapshot_id, digest)
                    if not view["rows"]:
                        raise Missing("当前方案没有可下载的题录。")
                    data = literature.export_checklist(view, format=request.format)
                    if not data:
                        raise Conflict(_BAD_DATA)
                if reference_day.local_day() != today or store.load(pid) != p:
                    raise Conflict(_EXPIRED)
            except (
                ValueError,
                KeyError,
                TypeError,
                IndexError,
                AttributeError,
                ArithmeticError,
            ) as exc:
                raise Conflict(_BAD_DATA) from exc
            if not download:
                return {**view, "snapshot_id": snapshots.issue(digest)}
            snapshots.verify(request.snapshot_id, digest)
            return Response(
                data,
                media_type="text/csv" if request.format == "csv" else "application/json",
                headers={
                    "Content-Disposition": f'attachment; filename="MolWeave-checklist.{request.format}"'
                },
            )

    @app.post(route + ACTIONS[0])
    async def show(pid: str, request: Request):
        query = _parse(await request.body(), PlanChoice)
        return await run_in_threadpool(respond, pid, query)

    @app.post(route + ACTIONS[1])
    async def download(pid: str, request: Request):
        query = _parse(await request.body(), Download)
        return await run_in_threadpool(respond, pid, query)
