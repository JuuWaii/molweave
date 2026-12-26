"""Bind optional internal coordinates to a trajectory and check them before export."""

from __future__ import annotations

import csv
import math
from hashlib import sha256

from . import ensemble
from .storage import Conflict, Missing


def bind(info, request, raw):
    """A measurement request must never silently fall back to the old RMSD-only output."""
    rows = info["results"]
    expected = [item.atoms for item in request.measurements]
    if (
        len(rows) != 1
        or rows[0]["system_id"] != request.system_id
        or [m["atoms"] for m in rows[0].get("measurements", [])] != expected
        or not any(f["path"] == table_name(request.system_id) for f in info["files"])
    ):
        raise RuntimeError("指定的原子测量未完整返回，本次统计未保存")
    rows[0]["trajectory_sha256"] = sha256(raw).hexdigest()


def table_name(sid):
    return f"{sid}-trajectory-measurements.csv"


def _require(ok):
    if not ok:
        raise Conflict("原始多帧 XYZ、原子测量记录或逐帧图表不一致，请核对后重新导入")


def _same(value, actual, *, torsion=False):
    if actual is None:
        return value is None
    if type(value) not in (int, float) or not math.isfinite(value):
        return False
    # A project may have been produced with another platform's math library.
    if torsion:
        return abs(value) <= 180 and abs(math.remainder(value - actual, 360)) <= 1e-10
    return math.isclose(value, actual, rel_tol=1e-12, abs_tol=1e-10)


def _check_series(stored, actual):
    for item, check in zip(stored, actual, strict=True):
        for key in ("kind", "unit", "atoms", "elements", "label", "valid_count", "undefined_count"):
            _require(type(item[key]) is type(check[key]) and item[key] == check[key])
        for key in ("minimum", "maximum", "mean"):
            _require(_same(item[key], check[key]))
        for value, expected in zip(item["series"], check["series"], strict=True):
            _require(_same(value, expected, torsion=check["kind"] == "dihedral"))


def _check_table(path, rows, frames):
    with path.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.reader(f, strict=True)
        _require(
            next(reader)
            == ["frame", "measurement", "kind", "atoms", "elements", "value", "unit", "defined"]
        )
        for i in range(frames):
            for j, item in enumerate(rows, 1):
                v = item["series"][i]
                _require(
                    next(reader)
                    == [
                        str(i + 1),
                        str(j),
                        item["kind"],
                        " ".join(map(str, item["atoms"])),
                        " ".join(item["elements"]),
                        "" if v is None else str(v),
                        item["unit"],
                        "0" if v is None else "1",
                    ]
                )
        _require(next(reader, None) is None)


def _replay(store, project, plan, row):
    sid, rid = row["system_id"], row["run_id"]
    _require(
        row["source"] == row["engine"] == "trajectory"
        and row["status"] == "success"
        and row["plan_id"] == plan["id"]
    )
    root = f"results/{rid}/trajectory/"
    files = {
        f["path"]: f
        for f in project["files"]
        if f.get("run_id") == rid and f["scope"] == "result" and f["system_id"] == sid
    }
    source = files[root + "trajectory.xyz"]
    table = files[root + table_name(sid)]
    _require(source["sha256"] == row["trajectory_sha256"] and source["size"] <= 16 * 1024**2)
    rows = row["measurements"]
    _require(isinstance(rows, list) and 1 <= len(rows) <= 6)
    charts = [
        f["path"]
        for f in project["figures"]
        if f.get("run_id") == rid and f["scope"] == "result" and f["system_id"] == sid
    ]
    for suffix in ("", "-2") if len(rows) > 3 else ("",):
        stem = root + table_name(sid).removesuffix(".csv") + suffix
        _require(stem + ".png" in files and stem + ".svg" in files and charts.count(stem + ".png") == 1)
    actual = ensemble.measure_trajectory(
        project,
        plan,
        system_id=sid,
        text=store.file(project, source).read_bytes().decode("utf-8"),
        measurements=[{"atoms": m["atoms"]} for m in rows],
    )
    _require(type(row["frame_count"]) is int and row["frame_count"] == len(actual[0]["series"]))
    _check_series(rows, actual)
    _check_table(store.file(project, table), rows, row["frame_count"])


def verify(store, project, plan):
    """Older trajectory records have neither the optional fields nor a measurement table."""
    try:
        pending = {
            f["run_id"] for f in project["files"] if f["path"].endswith("-trajectory-measurements.csv")
        }
        for row in project["results"]:
            if "measurements" in row or "trajectory_sha256" in row:
                pending.remove(row["run_id"])
                _replay(store, project, plan, row)
        _require(not pending)
    except (
        KeyError,
        TypeError,
        IndexError,
        ValueError,
        StopIteration,
        OverflowError,
        OSError,
        csv.Error,
        Missing,
    ) as exc:
        raise Conflict("无法复核多帧原子测量，请检查原始 XYZ、编号和逐帧表") from exc
