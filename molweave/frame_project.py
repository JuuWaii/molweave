"""Select one original, unaligned frame without copying the parent project or running a solver."""

from __future__ import annotations

import csv
import io
import math
import re
import unicodedata
from hashlib import sha256
from typing import Literal

from fastapi import Request
from pydantic import Field, field_validator, model_validator
from starlette.concurrency import run_in_threadpool

from . import chemistry, frame_origin, sdf_origin, trajectory_source, workflow
from .assistant._protocol import decode
from .ensemble import _batch, _neighbors, _trajectory
from .frame_origin import require
from .models import NewProject, Payload
from .sdf_group import fingerprint
from .storage import Conflict, Forbidden, Missing, public_project
from .visual.formats import read_pdb, read_xyz

ACTIONS = ("/frame/preview", "/frame/project")
MAX_BYTES = 16 * 1024
SCOPE = "original-frame"
INVALID = "请明确选择本项目的构型组帧号或轨迹原帧号，不要附加坐标、批内编号、路径或脚本。"
STALE = "来源、方案或项目已变化，请重新打开项目并核对原帧。"
HASH = "^[a-f0-9]{64}$"
_SPIN_NAMES = {
    word: n
    for n, pair in enumerate(
        zip(
            (
                "singlet",
                "doublet",
                "triplet",
                "quartet",
                "quintet",
                "sextet",
                "septet",
                "octet",
                "nonet",
            ),
            ("单重态", "双重态", "三重态", "四重态", "五重态", "六重态", "七重态", "八重态", "九重态"),
            strict=True,
        ),
        1,
    )
    for word in pair
}


class _Input(ValueError):
    """Fixed, safe diagnostics only, never echo an untrusted file or text token."""


class Locator(Payload):
    source: Literal["trajectory", "sdf"]
    system_id: str = Field(pattern="^s[1-8]$")
    plan_id: str | None = Field(min_length=1, max_length=128)
    updated_at: str = Field(min_length=1, max_length=64)
    source_run_id: str | None = Field(default=None, pattern="^[a-f0-9]{12}$")
    group_sha256: str | None = Field(default=None, pattern=HASH)

    @model_validator(mode="after")
    def only_one_source(self):
        if self.source == "trajectory":
            if not self.plan_id or not self.source_run_id or "group_sha256" in self.model_fields_set:
                raise ValueError
        elif (
            self.system_id != "s1" or not self.group_sha256 or "source_run_id" in self.model_fields_set
        ):
            raise ValueError
        return self


class Query(Locator):
    frame: int = Field(ge=1, le=2000)


class Create(Query):
    preview_id: str = Field(pattern="^[a-zA-Z0-9_-]{32}$")
    xyz_sha256: str = Field(pattern=HASH)
    name: str = Field(min_length=1, max_length=128)
    direction: str = Field(min_length=1, max_length=1200)
    charge: int = Field(ge=-999, le=999)
    multiplicity: int = Field(ge=1, le=999)
    confirmed: bool

    @field_validator("name", "direction")
    @classmethod
    def nonempty(cls, value):
        if not value.strip():
            raise ValueError
        return value.strip()


def _parse(raw, model):
    try:
        if len(raw) > MAX_BYTES:
            raise ValueError
        return model.model_validate(decode(raw.decode("utf-8")))
    except (ValueError, TypeError, RecursionError, OverflowError):
        raise ValueError(INVALID) from None


def _check_header(header, charge, mult):
    """Do not carry or interpret free text. Reject explicit conflicting units or state labels."""
    text = unicodedata.normalize("NFKC", header).replace("−", "-")
    if re.search(
        r"(?i)\b(?:lattice|box|cell|pbc|extxyz|aligned to frame|nearest aligned mean)\b|晶格", text
    ):
        raise _Input("请使用未对齐、无周期边界的原始三维坐标。")
    check_header_state(text, charge, mult)


def check_header_state(text, charge, mult, *, allow_unknown=False):
    """Cross-check explicit XYZ state annotations without using them as defaults."""

    def disagrees(value, expected):
        return not (allow_unknown and expected is None) and value != expected

    # State labels may contradict an input, but a free-form comment cannot supply a
    # missing electronic state. Do not interpret bare letters in paths as assignments.
    for word in re.findall(r"[A-Za-z]+|[单双二三四五六七八九]重态", text):
        stated = _SPIN_NAMES.get(word.lower(), 2 if word == "二重态" else None)
        if stated is not None and disagrees(stated, mult):
            raise _Input("原帧声明的多重度无法与来源核对，请先核实电子态。")
    pair = _batch._PAIR.fullmatch(text.strip())
    if pair and (disagrees(int(pair[1]), charge) or disagrees(int(pair[2]), mult)):
        raise _Input("原帧注释中的电荷与多重度无法与项目核对。")
    for m in _batch._KEY.finditer(text):
        value = _batch._INT.match(text, m.end())
        if not value and m[0].lower() in ("m", "q") and not re.match(r"\s*[:=]", text[m.end() :]):
            continue
        expected = {"q": charge, "m": mult, "spin": 0 if mult == 1 else None}[m.lastgroup]
        if allow_unknown and (charge if m.lastgroup == "q" else mult) is None:
            continue
        if not value or int(value[1]) != expected:
            raise _Input("原帧含冲突或不明确的电荷、自旋信息。请先核实电子态。")


def _statistics(store, p, q, frames):
    """Check raw geometry against the archived per-frame RMSD and Rg, also on early imports."""
    path = f"results/{q.source_run_id}/trajectory/{q.system_id}-trajectory.csv"
    (item,) = [f for f in p["files"] if f["path"] == path]
    table = store.file(p, item).read_bytes().decode("utf-8-sig")
    reader = csv.DictReader(io.StringIO(table), strict=True)
    # _stats aligns in place. The chosen XYZ was captured before this and only that text is returned.
    rmsd, radii, _, _ = _trajectory._stats(frames)
    for row, delta, radius in zip(reader, rmsd, radii, strict=True):
        require(
            math.isclose(float(row["RMSD_to_frame_1_A"]), delta, abs_tol=1e-8, rel_tol=1e-10)
            and math.isclose(float(row["Rg_A"]), radius, abs_tol=1e-8, rel_tol=1e-10)
        )


def _source(store, p, q, system):
    group = p.get("sdf_group")
    if q.source == "sdf":
        if not group or group["group_sha256"] != q.group_sha256:
            raise Conflict(STALE)
        text = sdf_origin.verify(store, p).decode("ascii")
        return text, group["frame_count"], group
    (plan,) = [s for s in p["plans"] if s["id"] == q.plan_id]
    text, receipt, _ = trajectory_source.verified(
        store, p, plan, q.system_id, q.source_run_id, original_frame=True
    )
    (row,) = [s for s in p["results"] if s["run_id"] == q.source_run_id]
    if "sdf_positions" not in row:
        group = None
    # Only a unique event from the current plan may supply a frame.
    latest = next(
        e
        for e in reversed(p["events"])
        if e["action"] == "select" or e.get("run_id") == q.source_run_id
    )
    require(latest.get("run_id") == q.source_run_id and latest["plan_id"] == plan["id"])
    if system["format"] in ("xyz", "pdb"):
        original = system["text"].strip("\r\n")
        if system["format"] == "xyz":
            _check_header(original.splitlines()[1].strip(), system["charge"], system["multiplicity"])
        reader = read_xyz if system["format"] == "xyz" else read_pdb
        st = next(s for s in p["structures"] if s["id"] == q.system_id)
        require(reader(original).atoms == st["atoms"])
    return text, receipt["frame_count"], group


def _sdf(group, index, source_hash, selected_hash):
    if group is None:
        return None
    row = group["frames"][index - 1]
    require(group["xyz_sha256"] == source_hash and row["xyz_sha256"] == selected_hash)
    return {
        "group_frame": index,
        **{k: row[k] for k in ("position", "version", "record_sha256")},
        **{
            k: group[k]
            for k in (
                "record_count",
                "formal_charge",
                "file_sha256",
                "group_sha256",
                "graph_sha256",
                "graph",
            )
        },
    }


def _read_frames(store, p, q, numbers):
    if p["updated_at"] != q.updated_at or p["selected_plan_id"] != q.plan_id:
        raise Conflict(STALE)
    selected = next((e for e in reversed(p["events"]) if e["action"] == "select"), None)
    require((selected["plan_id"] if selected else None) == q.plan_id)
    if q.plan_id is not None:
        require(sum(plan["id"] == q.plan_id for plan in p["plans"]) == 1)
    sid = q.system_id
    require([s["id"] for s in p["systems"]] == [f"s{i + 1}" for i in range(len(p["systems"]))])
    (system,) = [s for s in p["systems"] if s["id"] == sid]
    (st,) = [s for s in p["structures"] if s["id"] == sid]
    for key in ("charge", "multiplicity", "fragments", "role", "format"):
        require(fingerprint(system[key]) == fingerprint(st[key]))
    charge, mult = system["charge"], system["multiplicity"]
    require(
        (charge is None or type(charge) is int and abs(charge) <= 999)
        and (mult is None or type(mult) is int and 1 <= mult <= 999)
    )
    text, count, group = _source(store, p, q, system)
    if any(not 1 <= i <= count for i in numbers):
        raise _Input(f"原始帧号超出范围，请选择第 1 至 {count} 帧。")
    elements = [a["element"] for a in st["atoms"]]

    def header(i, title):
        try:
            _neighbors._header(i, title)
        except ValueError:
            raise _Input(f"第 {i} 帧的单位、边界或坐标来源无法核对。") from None
        if i in numbers:
            _check_header(title, charge, mult)

    selected_xyz, frames = _trajectory.original_frames(text, elements, numbers, header)
    require(len(frames) == count)
    if q.source == "trajectory":
        _statistics(store, p, q, frames)
    source_hash = sha256(text.encode()).hexdigest()
    warnings = [
        "取原始位置和坐标数字，已清除注释。请核实 Å、显式氢、等价原子编号、立体化学与电子态。",
        "独立项目仅保留此帧，不继承原方案、溶剂、其他体系、结果、题录或授权。",
        "新项目 XYZ 连线按距离估计，不能据此判定键级或配位方向。",
        frame_origin.NOTE,
    ]
    if group is not None:
        warnings.append("原 SDF 显式键表随来源快照保存。文件形式电荷不决定实际电荷或自旋。")
    if charge is None or mult is None:
        warnings.append("来源未指定完整电荷或多重度，请核实并手填缺项，不从坐标推断。")
    if system["fragments"]:
        warnings.append("沿用原体系明确分片的原子号，不能由此推断各片段的电荷或多重度。")
    if len(p["systems"]) > 1:
        warnings.append(f"多体系项目只取该轨迹关联的 {sid}，不保留与其他体系的反应或能量关系。")
    role = system["role"]
    if role not in ("primary", "complex", "polymer"):
        role = "primary"
        warnings.append("该体系移入新项目后作为独立主体，不沿用原来的反应角色。")
    origin = {
        "schema": frame_origin.SCHEMA,
        "source": q.source,
        "source_project_id": p["id"],
        "source_version": p["version"],
        "source_run_id": q.source_run_id,
        "plan_id": q.plan_id,
        "system_id": sid,
        "system_count": len(p["systems"]),
        "role": role,
        "frame_count": count,
        "atom_count": len(elements),
        "units": "angstrom",
        "source_sha256": source_hash,
        "charge": charge,
        "multiplicity": mult,
        "fragments": system["fragments"],
        "warnings": warnings,
    }
    views = {}
    for i, xyz in selected_xyz.items():
        digest = sha256(xyz.encode("ascii")).hexdigest()
        snapshot = dict(origin, frame=i, xyz_sha256=digest, sdf=_sdf(group, i, source_hash, digest))
        frame_origin.check_origin(snapshot, xyz, elements)
        views[i] = {"origin": snapshot, "xyz": xyz}
    return origin, group, views


def proposal(store, p, q):
    return read_frames(store, p, q, {q.frame})[2][q.frame]


def read_frames(store, p, q, numbers):
    """Replay the same archived input for one or many explicitly selected positions."""
    try:
        return _read_frames(store, p, q, numbers)
    except _Input:
        raise
    except (
        ValueError,
        Missing,
        OSError,
        KeyError,
        IndexError,
        TypeError,
        AttributeError,
        ArithmeticError,
        RuntimeError,
        csv.Error,
        StopIteration,
        RecursionError,
    ):
        raise Conflict(frame_origin.BROKEN) from None


def _create(store, p, q, view):
    o = view["origin"]
    if any(o[k] is not None and getattr(q, k) != o[k] for k in ("charge", "multiplicity")):
        raise Conflict("来源已指定的电荷与多重度不能变更，请重新预览并核对。")
    new = workflow.prepare(
        NewProject(
            name=q.name,
            direction=q.direction,
            systems=[
                {
                    "name": q.name,
                    "role": o["role"],
                    "format": "xyz",
                    "text": view["xyz"],
                    "charge": q.charge,
                    "multiplicity": q.multiplicity,
                    "fragments": o["fragments"],
                }
            ],
        )
    )
    if not new["structures"]:
        raise ValueError("无法准备该帧，请核对几何、分片、电子数、电荷和多重度。")
    new["frame_origin"] = {**o, "selected_charge": q.charge, "selected_multiplicity": q.multiplicity}
    new["warnings"].append(frame_origin.NOTE)
    new["plans"] = chemistry.project_plans(new)
    with store.staging_project(new["id"]) as staged:
        workflow.save_new(staged, new)
        frame_origin.verify(staged, new)
        current = store.load(p["id"])
        if fingerprint(current) != fingerprint(p) or proposal(store, current, q) != view:
            raise Conflict(STALE)
    return public_project(new)


def register(app, route, store, jobs, previews):
    def respond(pid, q):
        scope = (SCOPE, pid)
        confirmation = isinstance(q, Create)
        # Only the request holding the project lock may retire its preview.
        # A concurrent click that fails to acquire it must not cancel the first.
        with jobs.writing(pid) as p:
            try:
                if not confirmation:
                    previews.discard_scope(scope)
                elif not q.confirmed:
                    raise Forbidden("请核对原帧、电子态与分片后再确认独立建项。")
                view = proposal(store, p, q)
                if not confirmation:
                    return previews.issue(SCOPE, p, dict(view, expires_in=previews.TTL), scope=scope)
                previews.consume(SCOPE, p, dict(view, expires_in=previews.TTL), q.preview_id)
                if q.xyz_sha256 != view["origin"]["xyz_sha256"]:
                    raise Conflict(STALE)
                return _create(store, p, q, view)
            finally:
                if confirmation:
                    previews.discard(q.preview_id)

    @app.post(route + ACTIONS[0])
    async def preview(pid: str, request: Request):
        return await run_in_threadpool(respond, pid, _parse(await request.body(), Query))

    @app.post(route + ACTIONS[1])
    async def create(pid: str, request: Request):
        return await run_in_threadpool(respond, pid, _parse(await request.body(), Create))
