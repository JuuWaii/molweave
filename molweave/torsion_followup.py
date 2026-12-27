"""Measure the same four atoms on an authenticated unconstrained relaxation."""

from __future__ import annotations

import math
from itertools import pairwise

import numpy as np

from . import compute, relaxation, torsion_point
from .compute._torsion import _angle
from .ensemble._comparison import KJ_MOL_PER_EH
from .geometry_source import fingerprint, source_digest
from .models import RelaxStructure
from .storage import Conflict, encode
from .visual.formats import read_xyz

CHANGE = "xtb-relax/torsion/change.json"
LIMIT = "无约束松弛不固定二面角。力收敛不能确认极小值、旋转势垒、热布居或反应机理。"


def _require(ok):
    if not ok:
        raise Conflict(torsion_point.BROKEN)


def wrapped(degrees):
    """Signed endpoint difference, with the exactly half-turn tie at −180°."""
    value = math.remainder(degrees, 360.0)
    if value == 0:
        return 0.0
    return -180.0 if value == 180.0 else value


def _coordinates(xyz, p):
    rows = read_xyz(xyz).atoms
    _require([r["element"] for r in rows] == [a["element"] for a in p["structures"][0]["atoms"]])
    points = np.array([[a[k] for k in "xyz"] for a in rows])
    _require(np.isfinite(points).all())
    return points


def attach(store, p, view, relaxed):
    """A separate XYZ batch in this project is not a continuation of the selected point."""
    origin = torsion_point.snapshot(store, p)
    if not origin or view["source"] == "batch":
        return
    if relaxed is not None:
        if "torsion_change" not in relaxed:
            return
        note = "本轮起点是上一次标准松弛收敛点，将按精细参数重新评估。"
    else:
        _require(np.array_equal(_coordinates(view["xyz"], p), _coordinates(p["systems"][0]["text"], p)))
        note = "使用所选扫描点的原始坐标，重新计算本轮起点能量。"
    view["torsion_origin_sha256"] = torsion_point.binding(p)
    atoms = "–".join(map(str, origin["atoms"]))
    view["warnings"].append(
        f"来源快照 · 扫描 {origin['scan_run_id']} 的第 {origin['position']} 点，{atoms}。{note}"
        "全部原子可动，二面角仅用于观察。本次不计算频率。"
    )


def _angles(first, last, atoms):
    warnings = []
    start, end = (_angle(points, atoms) for points in (first, last))
    start = None if start is None else wrapped(start)
    end = None if end is None else wrapped(end)
    delta = None
    if start is None or end is None:
        warnings.append("轴端邻臂接近共线或重合，相关二面角及角变化不可可靠定义。")
    else:
        delta = wrapped(end - start)
        if delta == -180:
            warnings.append("两端相差半圈，两个方向等长，按约定记为 −180°。")
    for a, b in pairwise(atoms):
        old, new = (math.dist(coords[a - 1], coords[b - 1]) for coords in (first, last))
        if old == 0 or abs(new - old) > old * 0.2:
            warnings.append(
                f"原子 {a}–{b} 间距变化较大，请核查几何与连接，四编号不保证仍为同一键序列。"
            )
    return start, end, delta, warnings


def _measure(p, row, view, raw):
    origin = p["torsion_origin"]
    _require(
        view["torsion_origin_sha256"] == torsion_point.binding(p)
        and view["source"] in {"structure", "relaxed"}
        and raw["status"] == "success"
        and raw["medium"] == "gas"
        and raw["versions"]["tblite"] == origin["xtb_version"]
        and raw["charge"] == 0
        and raw["multiplicity"] == 1
        and raw["method"] == origin["method"]
    )
    first, last = raw["trajectory"][0], raw["trajectory"][-1]
    atoms = origin["atoms"]
    a, b, delta, warnings = _angles(_coordinates(first["xyz"], p), _coordinates(last["xyz"], p), atoms)
    if view["source"] == "structure":
        _require(a is not None and abs(wrapped(a - origin["actual_deg"])) <= 1e-7)
    e1, e2 = first["energy_eh"], last["energy_eh"]
    diff = (e2 - e1) * KJ_MOL_PER_EH
    _require(math.isfinite(diff) and diff == row["delta_kj_mol"])
    return {
        "scan_run_id": origin["scan_run_id"],
        "position": origin["position"],
        "atoms": atoms,
        "start_deg": a,
        "end_deg": b,
        "delta_deg": delta,
        "start_energy_eh": e1,
        "end_energy_eh": e2,
        "delta_kj_mol": diff,
        "kj_mol_per_eh": KJ_MOL_PER_EH,
        "method": raw["method"],
        "medium": raw["medium"],
        "accuracy": raw["accuracy"],
        "force_threshold_eh_bohr": raw["force_threshold_eh_bohr"],
        "precision": view["precision"],
        "xtb_version": raw["versions"]["tblite"],
        "start_sha256": raw["start_sha256"],
        "relaxed_sha256": row["relaxed_sha256"],
        "source": view["source"],
        "source_run_id": view["source_run_id"],
        "origin_sha256": view["torsion_origin_sha256"],
        "warnings": warnings,
    }


def record(p, row, view, raw, plan, folder):
    # Check the archived worker output before associating any angle or energy with it.
    if "torsion_origin_sha256" not in view:
        return
    compute.verify_xtb_relaxation(
        p,
        plan,
        xyz=view["xyz"],
        result=raw,
        job=(folder / "s1-xtb-relax-job.json").read_bytes().decode(),
        log=(folder / "s1-xtb-relax.out").read_bytes().decode(),
    )
    row["torsion_change"] = _measure(p, row, view, raw)


def verify_change(store, p, row, view, raw):
    if "torsion_origin_sha256" not in view:
        _require("torsion_change" not in row)
        return
    change = _measure(p, row, view, raw)
    (event,) = (e for e in p["events"] if e.get("run_id") == row["run_id"])
    _require(
        event["source_digest"] == source_digest(p, row)
        and fingerprint(change) == fingerprint(row["torsion_change"])
        and relaxation._read(store, p, row["run_id"], CHANGE).encode() == encode(change)
    )


def verify_project(store, p, *, replay=True):
    """Verify all attachments on read. Report export also replays each successful job."""
    try:
        origin = torsion_point.snapshot(store, p)
        changes = [r for r in p["results"] if "torsion_change" in r]
        ids = [r["run_id"] for r in changes]
        artifacts = [f for f in p["files"] if f["path"].endswith("/" + CHANGE)]
        _require(
            len(ids) == len(set(ids)) == len(artifacts)
            and set(ids) == {f["run_id"] for f in artifacts}
            and all(
                r["engine"] == r["source"] == "xtb-relax" and r["status"] == "success" for r in changes
            )
        )
        if not origin:
            _require(not changes)
            return
        events = []
        for e in p["events"]:
            if e.get("action") == "select":
                events.clear()
            elif e.get("action") == "xtb-relax":
                events.append(e)
        rows = [r for r in p["results"] if "xtb-relax" in (r.get("engine"), r.get("source"))]
        _require(len(events) == len(rows))
        for event, row in zip(events, rows, strict=True):
            _require(
                event["run_id"] == row["run_id"]
                and event["statuses"] == [row["status"]]
                and row["engine"] == row["source"] == "xtb-relax"
                and event["source_digest"] == source_digest(p, row)
            )
            if replay and row["status"] == "success":
                relaxation.verified_xyz(
                    store, p, RelaxStructure(plan_id=row["plan_id"], run_id=row["run_id"])
                )
    except (KeyError, IndexError, AttributeError, TypeError, ValueError, ArithmeticError) as exc:
        raise Conflict(torsion_point.BROKEN) from exc
