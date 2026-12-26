"""Transient distance counts for one saved, unaligned trajectory. No project writes."""

from __future__ import annotations

import csv
import io
import json
import re
import secrets
import threading
from collections import OrderedDict
from contextlib import contextmanager
from dataclasses import dataclass
from hashlib import sha256
from time import monotonic
from typing import Annotated, Literal
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from fastapi.responses import Response
from pydantic import Field, model_validator

from . import __version__, ensemble, measurements, trajectory_batch, workflow
from .attribution import ATTRIBUTION, notices, software_files
from .models import PlanChoice
from .storage import Conflict, Missing, encode
from .visual.formats import xyz_text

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


def _require(condition):
    if not condition:
        raise Conflict(_INVALID)


def _one(rows, key, value):
    (row,) = [r for r in rows if r.get(key) == value]
    return row


def _integer(row, name):
    value = _one(row["values"], "label", name)["value"]
    _require(type(value) is int)
    return value


def _source(store, p, plan, q):
    """Check the saved record against its own inputs even without measurement selections."""
    sid, rid = q.system_id, q.run_id
    row = _one(p["results"], "run_id", rid)
    event = _one(p["events"], "run_id", rid)
    _require(
        row["source"] == row["engine"] == event["action"] == "trajectory"
        and row["status"] == "success"
        and event["statuses"] == ["success"]
        and row["system_id"] == sid
        and event["plan_id"] == row["plan_id"] == q.plan_id
        and not row.get("comparison")
        and not row.get("association")
        and plan["id"] not in {"xtb-alpb", "li-pbe0-svp", "macro-shape", "macro-ensemble"}
        and sid in plan["system_ids"]
        and re.fullmatch(r"\d{1,4}\.\d{1,4}\.\d{1,4}", p["version"], re.ASCII)
    )
    st = _one(p["structures"], "id", sid)
    system = _one(p["systems"], "id", sid)
    n = _integer(row, "每帧原子数")
    count = _integer(row, "帧数")
    _require(
        n == len(st["atoms"])
        and 2 <= n <= 20_000
        and 2 <= count <= 2000
        and n * count <= 250_000
        and st["format"] == system["format"]
        and st["format"] in ("xyz", "pdb", "smiles")
        and st["role"] == system["role"]
        and st["role"] not in ("macromolecule", "bulk", "surface")
        and not any(s.get("periodic") or s.get("cell") or any(s.get("pbc", [])) for s in (system, st))
    )
    prefix = f"results/{rid}/trajectory/"
    base = f"structures/{sid}/{sid}"
    paths = []

    def artifact(path, scope="result"):
        item = _one(p["files"], "path", path)
        _require(
            item["scope"] == scope
            and item["system_id"] == sid
            and item.get("run_id") == (rid if scope == "result" else None)
            and item["kind"] == path.rsplit(".", 1)[-1]
            and 0 < item["size"] <= 16 * 1024**2
        )
        paths.append(path)
        return item

    def read(item):
        data = store.file(p, item).read_bytes()
        _require(sha256(data).hexdigest() == item["sha256"])
        return data.decode("utf-8")

    structure = artifact(base + ".xyz", "structure")
    _require(read(structure) == st["xyz"] == xyz_text(st))
    if st["format"] != "smiles":
        original = artifact(base + "-original." + st["format"], "structure")
        _require(read(original) == st["original"] == system["text"])
    raw = artifact(prefix + "trajectory.xyz")
    _require(raw["sha256"] == q.trajectory_sha256)
    table = artifact(prefix + sid + "-trajectory.csv")
    _require(table["bundle"] == raw["bundle"])
    rows = csv.DictReader(io.StringIO(read(table).removeprefix("\ufeff")), strict=True)
    _require([r["frame"] for r in rows] == [str(i + 1) for i in range(count)])
    measured = prefix + measurements.table_name(sid)
    if "measurements" in row or "trajectory_sha256" in row:
        _require(row["trajectory_sha256"] == raw["sha256"] and row["frame_count"] == count)
        _require(artifact(measured)["bundle"] == raw["bundle"])
    else:
        _require(not any(f["path"] == measured for f in p["files"]))
    if plan["id"] == "xtb-gfn2" and sid == "s1":
        # Same checks as a hand-off to the batch editor, without issuing a computation ticket.
        text, available, _, _ = trajectory_batch._source(store, p, plan, rid)
        _require(available == count)
        paths.append("inputs/xtb/s1-xtb-job.json")
        if "origin_sha256" in row:
            _require(artifact(prefix + "source.json")["bundle"] == raw["bundle"])
    else:
        text = read(raw)
        if "measurements" in row:
            measurements.replay(store, p, plan, row)
    receipt = {
        "project_version": p["version"],
        "run_id": rid,
        "system_id": sid,
        "trajectory_sha256": raw["sha256"],
        "structure_sha256": structure["sha256"],
        "trajectory_bytes": raw["size"],
        "frame_count": count,
        "atom_count": n,
        "coordinates": "original XYZ",
        "distance_unit": "Å",
        "index_base": 1,
    }
    return text, receipt, tuple(paths)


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
            text, receipt, paths = _source(store, p, plan, q)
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

    def checked(self, store, p, q):
        entry = self.entries.get(q.preview_id)
        if not entry or entry.binding != _binding(p, q):
            raise Conflict(_EXPIRED)
        # Matching metadata alone is insufficient. Check actual bytes and link safety again.
        try:
            for path in entry.paths:
                store.file(p, _one(p["files"], "path", path))
        except (ValueError, Missing, OSError) as exc:
            raise Conflict(_EXPIRED) from exc
        return entry


def register(app, route, store, jobs):
    sessions = Sessions()
    base = route + "/neighbors"

    @app.post(base + "/preview")
    def preview_neighbors(pid: str, request: Query):
        with sessions.reading(jobs, pid) as p:
            return sessions.preview(store, p, request)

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
