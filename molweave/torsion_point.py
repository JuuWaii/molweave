"""Turn one verified rigid-scan point into an independent, unselected XYZ project."""

from __future__ import annotations

import math
import re
from datetime import datetime
from hashlib import sha256
from itertools import pairwise
from typing import Annotated

import numpy as np
from pydantic import Field

from . import batches, chemistry, schema_versions, torsion_records, workflow
from .compute._torsion import _angle
from .conformer_pbe0 import Result
from .ensemble._sample import COUNT
from .geometry_source import fingerprint
from .models import NewProject
from .storage import Conflict, Forbidden, Missing, encode, public_project
from .visual.formats import read_xyz, xyz_text

SCOPE = "torsion-point"
ORIGIN = "structures/scan/point.json"
INVALID = "请重新核对已完整成功的扫描，明确选择 1–12 中的一个点。不能带入坐标、能量或路径。"
BROKEN = "扫描点来源、结构原件或松弛记录不一致，请检查本项目的本地文件和备份。"
DIRECTION = "气相 GFN2-xTB 无约束局部几何松弛与二面角变化"
NOTE = "仅保存建项时核对的扫描点快照，后续不读取原项目。扫描能量只作来源记录。"
TICKET = Annotated[str, Field(pattern="^[a-zA-Z0-9_-]{32}$")]


class Point(Result):
    position: int = Field(ge=1, le=12)


class Preview(Point):
    result_preview_id: TICKET


class Cancel(Point):
    preview_id: TICKET


class Create(Cancel):
    confirmed: bool


REQUESTS = {"point/preview": Preview, "point/create": Create, "point/cancel": Cancel}


def _require(valid):
    if not valid:
        raise Conflict(BROKEN)


def _name(scan, position, angle):
    return f"扭转点 {position:02d} · {angle}° · {scan}"


def _inputs(origin, xyz):
    return NewProject(
        name=_name(origin["scan_run_id"], origin["position"], origin["target_deg"]),
        direction=DIRECTION,
        systems=[
            {
                "name": f"扭转点 {origin['position']:02d}",
                "format": "xyz",
                "text": xyz,
                "charge": 0,
                "multiplicity": 1,
            }
        ],
    )


def _origin(p, scan, files, position):
    if scan["status"] != "success" or not all(f["status"] == "success" for f in scan["frames"]):
        raise Conflict("仅能从 12 点全部成功并通过复核的扭转扫描建项。")
    row = scan["frames"][position - 1]
    root = f"frames/{position:02}/"
    event = next(e for e in reversed(p["events"]) if e.get("torsion_batch_id") == scan["run_id"])
    origin = {
        "schema": "molweave.torsion-point.v1",
        "scan_run_id": scan["run_id"],
        "scan_version": scan["version"],
        "scan_sha256": event["evidence_sha256"],
        "frame_input_sha256": sha256(files[root + "input.json"]).hexdigest(),
        "frame_result_sha256": sha256(files[root + "result.json"]).hexdigest(),
        "graph_sha256": fingerprint(p["structures"][0]["bonds"]),
        "snapshot": NOTE,
    }
    for k in (
        "source_run_id",
        "recorded_at",
        "rank",
        "rdkit_id",
        "rdkit_version",
        "atoms",
        "source_xyz_sha256",
        "atom_count",
        "method",
        "charge",
        "multiplicity",
        "partial",
    ):
        origin[k] = scan[k]
    for k in (
        "position",
        "target_deg",
        "actual_deg",
        "energy_eh",
        "relative_kj_mol",
        "xyz_sha256",
        "xtb_version",
    ):
        origin[k] = row[k]
    _require(row["position"] == position and row["xyz"].encode() == files[root + "geometry.xyz"])
    return origin, row["xyz"]


def _proposal(p, scan, files, pos):
    origin, xyz = _origin(p, scan, files, pos)
    data = _inputs(origin, xyz)
    child = workflow.prepare(data)
    if not child["structures"]:
        raise Conflict("原点坐标无法完整准备，请检查源扫描。")
    # XYZ has no bond orders. Use the certified RDKit graph for the sketch, never a
    # distance-based guess between two atoms brought together by a rigid rotation.
    st = child["structures"][0]
    st["bonds"] = [edge.copy() for edge in p["structures"][0]["bonds"]]
    for notes in (child["warnings"], st["warnings"]):
        notes[:] = [s for s in notes if "连线由距离和共价半径估算" not in s]
    st["warnings"].append("起点示意图沿用原 RDKit 键图，后续几何需另行检查。")
    child["warnings"].append(st["warnings"][-1])
    child["torsion_origin"] = origin
    child["plans"] = chemistry.project_plans(child)
    if not any(plan["ready"] and plan["id"] == "xtb-gfn2" for plan in child["plans"]):
        raise Conflict("该点不符合当前 GFN2-xTB 起点要求，请重新选择。")
    warnings = [
        NOTE,
        "新项目不带入题录、其他结果、备注或授权。请另选 GFN2-xTB、松弛档位并确认执行。",
        "局部松弛允许所有原子移动，不固定二面角。数值频率核验需要另行确认。",
    ]
    if origin["partial"]:
        warnings.append("原 RDKit 筛查有未成功样本。所选代表通过核验，扫描 12 点均已收敛。")
    view = {
        "plan_id": scan["plan_id"],
        "run_id": scan["run_id"],
        "position": pos,
        "name": data.name,
        "direction": data.direction,
        "xyz": xyz,
        "origin": origin,
        "warnings": warnings,
    }
    return child, view


def handle(store, p, query, previews, history):
    scope = (SCOPE, p["id"])
    preview = isinstance(query, Preview)
    if preview:
        previews.discard_scope(scope)
    try:
        if isinstance(query, Create) and not query.confirmed:
            raise Forbidden("请核对所选原帧，明确确认创建独立项目。")
        (entry,) = torsion_records.verified(store, p, query.run_id)
        scan, files = entry
        if preview:
            previews.verify(history, p, scan, query.result_preview_id)
        child, view = _proposal(p, scan, files, query.position)
        if preview:
            return previews.issue(SCOPE, p, dict(view, expires_in=previews.TTL), scope=scope)
        previews.consume(SCOPE, p, dict(view, expires_in=previews.TTL), query.preview_id)
        if not isinstance(query, Create):
            return {"cancelled": True}
        # Never publish a half-written or unverified child. No write to the source.
        with store.staging_project(child["id"]) as staged:
            workflow.save_new(staged, child)
            snapshot(staged, child)
            current = store.load(p["id"])
            if fingerprint(current) != fingerprint(p):
                raise Conflict("原项目已改变，请重新核对扫描。")
            torsion_records.verified(store, current, query.run_id)
        return public_project(child)
    finally:
        if not preview:
            previews.discard(query.preview_id)


def binding(p):
    return fingerprint([p["id"], p["version"], p["systems"], p["structures"], p["torsion_origin"]])


def save_origin(bundle, p):
    origin = p["torsion_origin"]
    bundle.collect(
        "structures/scan",
        "structure",
        lambda out: batches._write(out, [("point.json", "扭转点来源快照", origin)]),
    )
    return binding(p)


def _read(store, p, path):
    (item,) = (f for f in p["files"] if f["path"] == path)
    _require(
        item["scope"] == "structure"
        and item["system_id"] == "s1"
        and item["kind"] == path.rsplit(".", 1)[1]
        and 0 < item["size"] <= 65536
        and item["url"] == f"/api/projects/{p['id']}/files/{item['id']}"
        and "run_id" not in item
    )
    return store.file(p, item).read_bytes()


def _geometry(st, original, origin):
    """Cross-check the actual structure used by the local optimizer against the archived frame."""
    rows = read_xyz(original).atoms
    _require(fingerprint(rows) == fingerprint(st["atoms"]) and st["xyz"] == xyz_text(st))
    coords = np.array([[r[k] for k in "xyz"] for r in rows])
    atoms = origin["atoms"]
    angle = _angle(coords, atoms)
    edges = {tuple(sorted((i, j))): order for i, j, order in st["bonds"]}
    _require(
        angle is not None
        and abs(math.remainder(angle - origin["actual_deg"], 360)) <= 1e-7
        and len(edges) == len(st["bonds"])
        and all(tuple(sorted(pair)) in edges for pair in pairwise(atoms))
        and edges[tuple(atoms[1:3])] == 1
    )


def snapshot(store, p):
    """Check the new project's own receipt. Never look up a parent by path or ID."""
    try:
        origin = p.get("torsion_origin")
        events = [e for e in p["events"] if "torsion_origin_sha256" in e]
        if "torsion_origin" not in p:
            _require(not events and not any(f["path"] == ORIGIN for f in p["files"]))
            return None
        (event,) = events
        (system,) = p["systems"]
        (st,) = p["structures"]
        xyz = system["text"]
        idx = origin["position"]
        atoms = origin["atoms"]
        stamp = datetime.fromisoformat(origin["recorded_at"])
        _require(
            event["action"] == "create"
            and event["torsion_origin_sha256"] == binding(p)
            and origin["schema"] == "molweave.torsion-point.v1"
            and origin["snapshot"] == NOTE
            and origin["scan_version"] in schema_versions(38)
            and origin["scan_run_id"] != origin["source_run_id"]
            and re.fullmatch(r"20[0-9]{2}\.\d{1,2}\.\d{1,3}", origin["rdkit_version"], re.ASCII)
            and type(origin["rank"]) is int
            and 1 <= origin["rank"] <= COUNT
            and type(origin["rdkit_id"]) is int
            and origin["rdkit_id"] >= 0
            and type(origin["partial"]) is bool
            and stamp.tzinfo is not None
            and stamp.isoformat(timespec="milliseconds") == origin["recorded_at"]
            and all(re.fullmatch("[a-f0-9]{12}", origin[k]) for k in ("source_run_id", "scan_run_id"))
            and all(
                re.fullmatch("[a-f0-9]{64}", origin[k])
                for k in (
                    "scan_sha256",
                    "frame_input_sha256",
                    "frame_result_sha256",
                    "graph_sha256",
                    "source_xyz_sha256",
                    "xyz_sha256",
                )
            )
            and origin["method"] == "GFN2-xTB"
            and origin["xtb_version"] == "0.8.0"
            and origin["charge"] == 0
            and origin["multiplicity"] == 1
            and type(idx) is int
            and 1 <= idx <= 12
            and origin["target_deg"] == torsion_records.ANGLES[idx - 1]
            and -180 <= origin["actual_deg"] <= 180
            and abs(math.remainder(origin["actual_deg"] - origin["target_deg"], 360)) <= 1e-7
            and -10000 < origin["energy_eh"] < 0
            and 0 <= origin["relative_kj_mol"] < math.inf
            and origin["atom_count"] == len(st["atoms"]) <= 24
            and len(atoms) == len(set(atoms)) == 4
            and atoms[1] < atoms[2]
            and all(type(i) is int and 1 <= i <= len(st["atoms"]) for i in atoms)
            and all(st["atoms"][i - 1]["element"] in {"C", "N", "O", "F"} for i in atoms)
            and origin["graph_sha256"] == fingerprint(st["bonds"])
            and origin["xyz_sha256"] == sha256(xyz.encode()).hexdigest()
            and not p["solvent"]
            and st["charge"] == 0
            and st["multiplicity"] == 1
            and st["format"] == "xyz"
            and not st["fragments"]
            and not st["cell"]
            and not any(st["pbc"])
            and st["original"] == xyz
            and st["id"] == system["id"] == "s1"
            and fingerprint(system)
            == fingerprint(dict(_inputs(origin, xyz).systems[0].model_dump(), id="s1"))
            and _read(store, p, ORIGIN) == encode(origin)
            and _read(store, p, "structures/s1/s1-original.xyz") == xyz.encode()
            and _read(store, p, "structures/s1/s1.xyz") == st["xyz"].encode()
        )
        _geometry(st, xyz, origin)
        return origin
    except (
        Missing,
        KeyError,
        IndexError,
        AttributeError,
        TypeError,
        ValueError,
        OSError,
        ArithmeticError,
    ) as exc:
        raise Conflict(BROKEN) from exc
