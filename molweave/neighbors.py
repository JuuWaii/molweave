"""Transient distance counts for one saved, unaligned trajectory. No project writes."""

from __future__ import annotations

import csv
import io
import json
import math
import secrets
import threading
from collections import OrderedDict
from contextlib import contextmanager
from dataclasses import dataclass
from hashlib import sha256
from time import monotonic
from typing import Annotated, Literal
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from fastapi import Request
from fastapi.responses import Response
from pydantic import Field, model_validator
from starlette.concurrency import run_in_threadpool

from . import __version__, ensemble, trajectory_source, workflow
from .attribution import ATTRIBUTION, notices, software_files
from .models import Payload, PlanChoice
from .storage import Conflict, Missing, encode

_INVALID = "无法核对当前体系、运行或原始多帧 XYZ。请重新打开项目并检查轨迹来源。"
_EXPIRED = "近邻统计已过期，或参数、轨迹及项目已改变。请重新统计。"
_BAD = (
    ValueError,
    KeyError,
    TypeError,
    IndexError,
    AttributeError,
    OSError,
    ArithmeticError,
    csv.Error,
)
_RADIUS = Annotated[float, Field(gt=0, le=1_000_000, allow_inf_nan=False)]
_PUBLIC = (
    "center",
    "center_element",
    "element",
    "cutoffs",
    "atom_count",
    "candidate_count",
    "frame_count",
    "frames",
    "summaries",
    "warnings",
)
_FILES = {"frames.csv", "atoms.csv", "histogram.csv", "members.csv", "neighbors.json", "README.txt"}


class Query(PlanChoice):
    run_id: str = Field(pattern=r"^[0-9a-f]{12}$")
    system_id: str = Field(pattern=r"^s[1-8]$")
    trajectory_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    center: int = Field(ge=1, le=20_000)
    element: str = Field(pattern=r"^[A-Z][a-z]?$")
    cutoffs: list[_RADIUS] = Field(min_length=1, max_length=3)

    @model_validator(mode="after")
    def increasing(self):
        if any(b <= a for a, b in zip(self.cutoffs, self.cutoffs[1:])):
            raise ValueError("截断距离须由小到大排列且不重复")
        return self


class Handle(Query):
    preview_id: str = Field(pattern=r"^[a-zA-Z0-9_-]{32}$")


class Page(Handle):
    section: Literal["atoms", "frame"]
    offset: int = Field(ge=0, lt=20_000)
    frame: int | None = Field(default=None, ge=1, le=2000)

    @model_validator(mode="after")
    def selected_frame(self):
        if (self.section == "frame") != (self.frame is not None) or (
            self.section == "atoms" and "frame" in self.model_fields_set
        ):
            raise ValueError("仅逐帧明细需要指定原始帧号")
        return self


class Structure(Handle):
    frame: int = Field(ge=1, le=2000)
    cutoff_index: int = Field(ge=1, le=3)
    focus_atom: int | None = Field(default=None, ge=1, le=20_000)


def _structure_request(body):
    # Two conflicting frame or focus fields must not silently pick the last one.
    def unique(pairs):
        result = dict(pairs)
        if len(result) != len(pairs):
            raise ValueError
        return result

    try:
        if len(body) > 4096:
            raise ValueError
        return Structure.model_validate(json.loads(body.decode("utf-8"), object_pairs_hook=unique))
    except (ValueError, TypeError, RecursionError, OverflowError) as exc:
        raise ValueError("请核对近邻预览、原始帧号、截断序号及可选的候选原子编号。") from exc


_Point = Annotated[
    list[Annotated[float, Field(ge=-100_000, le=100_000, allow_inf_nan=False)]],
    Field(min_length=3, max_length=3),
]
_Distance = Annotated[float, Field(ge=0, allow_inf_nan=False)]
_Count = Annotated[int, Field(ge=0, lt=20_000)]


class _Atom(Payload):
    atom: int
    xyz: _Point
    distance: _Distance
    previous_distance: _Distance | None
    status: Literal["initial", "entered", "retained", "left", "outside"]


class _Drawing(Payload):
    """Only this frame's plotted points and aggregate counts may cross the API boundary."""

    frame: int
    previous_frame: int | None
    cutoff_index: int
    cutoff: _RADIUS
    focus_atom: int | None
    center_element: str
    center_xyz: _Point
    candidate_count: _Count
    count: _Count
    previous_count: _Count | None
    entered: _Count | None
    left: _Count | None
    retained: _Count | None
    limit: int
    omitted: _Count
    atoms: list[_Atom] = Field(min_length=1, max_length=48)
    warnings: list[Annotated[str, Field(max_length=320)]] = Field(min_length=1, max_length=12)


def _require(condition):
    if not condition:
        raise Conflict(_INVALID)


def _one(rows, key, value):
    (row,) = [r for r in rows if r.get(key) == value]
    return row


def _archive(stats, receipt):
    files = ensemble.neighbor_files(stats)
    _require(set(files) == _FILES and sum(map(len, files.values())) <= 32 * 1024**2)
    record = json.loads(files["neighbors.json"])
    _require(all(record[k] == stats[k] for k in _PUBLIC))
    files["source.json"] = encode(receipt)
    files.update(notices())
    files.update({f"software/{k}": v for k, v in software_files().items()})
    files["manifest.json"] = encode(
        {
            "kind": "neighbors",
            "version": __version__,
            "software": ATTRIBUTION,
            "trajectory": receipt,
            "selection": {k: stats[k] for k in ("center", "center_element", "element", "cutoffs")},
            "files": sorted([*files, "manifest.json", "SHA256SUMS"]),
        }
    )
    files["SHA256SUMS"] = "".join(
        f"{sha256(data).hexdigest()}  {name}\n" for name, data in sorted(files.items())
    ).encode()
    output = io.BytesIO()
    with ZipFile(output, "w") as archive:
        for name, data in sorted(files.items()):
            archive.writestr(ZipInfo(name), data, compress_type=ZIP_DEFLATED)
    return Response(
        output.getvalue(),
        media_type="application/zip",
        headers={"Content-Disposition": 'attachment; filename="neighbors.zip"'},
    )


def _binding(p, q):
    args = q.model_dump(include=set(Query.model_fields))
    return sha256(encode([p, args])).digest()


def _check_drawing(view, q, stats, atoms):
    k = q.cutoff_index - 1
    current = stats["frames"][q.frame - 1]
    _require(
        view.frame == q.frame
        and view.previous_frame == (q.frame - 1 or None)
        and view.cutoff_index == q.cutoff_index
        and view.cutoff == q.cutoffs[k]
        and view.focus_atom == q.focus_atom
        and view.center_element == stats["center_element"]
        and view.candidate_count == stats["candidate_count"]
        and view.count == current["counts"][k]
        and view.limit == 48
        and len(view.atoms) == min(view.candidate_count, view.limit)
        and view.omitted == view.candidate_count - len(view.atoms)
    )
    if q.frame == 1:
        _require(view.entered is view.left is view.retained is view.previous_count is None)
        totals = {"initial": view.count, "outside": view.candidate_count - view.count}
    else:
        _require(
            view.previous_count == stats["frames"][q.frame - 2]["counts"][k]
            and view.entered + view.retained == view.count
            and view.left + view.retained == view.previous_count
            and view.left + view.count <= view.candidate_count
            and bool(view.entered or view.left) == current["changed"][k]
        )
        totals = {
            "entered": view.entered,
            "retained": view.retained,
            "left": view.left,
            "outside": view.candidate_count - view.count - view.left,
        }
    ordered = [(a.distance, a.atom) for a in view.atoms]
    ids = {a.atom for a in view.atoms}
    _require(
        len(ids) == len(ordered)
        and (q.focus_atom is None or q.focus_atom in ids)
        and ordered == sorted(ordered)
        and ordered[0] == (current["nearest_distance"], current["nearest_atom"])
    )
    for a in view.atoms:
        # For a truncated view each drawn class must remain a subset of its full population.
        totals[a.status] -= 1
        _require(
            totals[a.status] >= 0
            and 1 <= a.atom <= len(atoms)
            and a.atom != q.center
            and atoms[a.atom - 1]["element"] == q.element
            and math.dist(view.center_xyz, a.xyz) == a.distance
            and (a.previous_distance is None) == (q.frame == 1)
            and (a.status in {"initial", "entered", "retained"}) == (a.distance <= view.cutoff)
            and (a.status in {"retained", "left"})
            == (a.previous_distance is not None and a.previous_distance <= view.cutoff)
        )


@dataclass(frozen=True)
class _Entry:
    expires: float
    binding: bytes
    paths: tuple[str, ...]
    stats: dict
    receipt: dict


class Sessions:
    """Only derived numbers and small source receipts, never a project or the XYZ text."""

    capacity = 4
    ttl = 600

    def __init__(self):
        self.lock = threading.Lock()
        self.entries = OrderedDict()

    @contextmanager
    def reading(self, jobs, pid):
        # Serialize heavy analyses. Two page requests for the same run can arrive together.
        with self.lock:
            now = monotonic()
            while self.entries and next(iter(self.entries.values())).expires <= now:
                self.entries.popitem(last=False)
            try:
                with jobs.writing(pid) as p:
                    yield p
            except (
                Missing,
                OSError,
                KeyError,
                TypeError,
                IndexError,
                AttributeError,
                ArithmeticError,
                csv.Error,
                StopIteration,
            ) as exc:
                raise Conflict(_INVALID) from exc

    def preview(self, store, p, q):
        plan = workflow.same_plan(p, q)
        try:
            text, receipt, paths = trajectory_source.verified(
                store, p, plan, q.system_id, q.run_id, digest=q.trajectory_sha256
            )
            binding = _binding(p, q)
        except _BAD as exc:
            raise Conflict(_INVALID) from exc
        stats = ensemble.neighbor_statistics(
            p,
            plan,
            system_id=q.system_id,
            text=text,
            center=q.center,
            element=q.element,
            cutoffs=q.cutoffs,
        )
        _require(
            stats["frame_count"] == receipt["frame_count"] == len(stats["frames"])
            and stats["atom_count"] == receipt["atom_count"]
            and stats["center"] == q.center
            and stats["element"] == q.element
            and stats["cutoffs"] == q.cutoffs
            and len(stats["summaries"]) == len(q.cutoffs)
        )
        public = {key: stats[key] for key in _PUBLIC}
        key = secrets.token_urlsafe(24)
        while len(self.entries) >= self.capacity:
            self.entries.popitem(last=False)
        self.entries[key] = _Entry(monotonic() + self.ttl, binding, paths, stats, receipt)
        return {**q.model_dump(), **public, "preview_id": key}

    def bound(self, p, q):
        entry = self.entries.get(q.preview_id)
        if not entry or entry.expires <= monotonic() or entry.binding != _binding(p, q):
            raise Conflict(_EXPIRED)
        return entry

    def checked(self, store, p, q):
        entry = self.bound(p, q)
        # Matching metadata alone is insufficient. Check actual bytes and link safety again.
        try:
            for path in entry.paths:
                store.file(p, _one(p["files"], "path", path))
        except (ValueError, Missing, OSError) as exc:
            raise Conflict(_EXPIRED) from exc
        return entry

    def structure(self, store, p, q):
        entry = self.bound(p, q)
        stats = entry.stats
        atoms = _one(p["structures"], "id", q.system_id)["atoms"]
        if q.frame > stats["frame_count"] or q.cutoff_index > len(q.cutoffs):
            raise ValueError("请从本次统计中选择原始帧和截断距离。")
        focus = q.focus_atom
        if focus is not None and (
            focus > len(atoms) or focus == q.center or atoms[focus - 1]["element"] != q.element
        ):
            raise ValueError("请选择本次近邻元素的原子编号，中心自身除外。")
        # The handle stores no coordinates. Resolve the one verified original, never an aligned XYZ.
        path = f"results/{q.run_id}/trajectory/trajectory.xyz"
        _require(path in entry.paths)
        try:
            item = _one(p["files"], "path", path)
            with store.file(p, item).open("rb") as f:
                raw = f.read(entry.receipt["trajectory_bytes"] + 1)
            _require(sha256(raw).hexdigest() == q.trajectory_sha256)
            drawing = ensemble.neighbor_structure(
                p,
                workflow.same_plan(p, q),
                system_id=q.system_id,
                text=raw.decode("utf-8"),
                stats=stats,
                frame=q.frame,
                cutoff_index=q.cutoff_index,
                focus_atom=focus,
            )
            view = _Drawing.model_validate(drawing)
            _check_drawing(view, q, stats, atoms)
            # Do not release stale points if the source or its manifest changed during parsing.
            self.checked(store, store.load(p["id"]), q)
        except _BAD as exc:
            raise Conflict(_INVALID) from exc
        return {**q.model_dump(), **view.model_dump()}


def register(app, route, store, jobs):
    sessions = Sessions()
    base = route + "/neighbors"

    @app.post(base + "/preview")
    def preview_neighbors(pid: str, request: Query):
        with sessions.reading(jobs, pid) as p:
            return sessions.preview(store, p, request)

    def structure(pid, query):
        with sessions.reading(jobs, pid) as p:
            return sessions.structure(store, p, query)

    @app.post(base + "/structure")
    async def view_neighbors(pid: str, request: Request):
        query = _structure_request(await request.body())
        return await run_in_threadpool(structure, pid, query)

    @app.post(base + "/page")
    def page_neighbors(pid: str, request: Page):
        with sessions.reading(jobs, pid) as p:
            entry = sessions.checked(store, p, request)
            page = ensemble.neighbor_page(
                entry.stats, section=request.section, frame=request.frame, offset=request.offset
            )
            return {**page, "run_id": request.run_id, "preview_id": request.preview_id}

    @app.post(base + "/download")
    def download_neighbors(pid: str, request: Handle):
        with sessions.reading(jobs, pid) as p:
            entry = sessions.checked(store, p, request)
            return _archive(entry.stats, entry.receipt)
