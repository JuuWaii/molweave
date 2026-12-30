"""Replay two ordered, same-geometry CP sets. No PySCF is needed to reopen them."""

import json
import math
import re

from . import _frontier
from . import _li_basis_worker as worker
from ._common import EH_KJ
from ._li_basis_worker import digest, encode, require


def limits(data):
    return {
        "job.json": 16384,
        "run.txt": 12,
        "geometry.xyz": 8192,
        "done.json": 131072,
        "output.log": 262144,
    }


def execute(data, rid, *, cancelled, deadline, progress=None):
    return _frontier.execute_field(
        data, rid, "pyscf-li-basis", limits(data), cancelled, deadline, progress=progress
    )


def _readings(raw, cp, bsse):
    eh = {"raw_eh": raw, "cp_eh": cp, "bsse_eh": bsse}
    return {**eh, **{k.removesuffix("_eh") + "_kj_mol": v * EH_KJ for k, v in eh.items()}}


def _level(basis, points):
    ab, a, b, ag, bg = (p["energy_eh"] for p in points)
    raw = math.fsum((ab, -a, -b))
    cp = math.fsum((ab, -ag, -bg))
    bsse = math.fsum((a, -ag, b, -bg))
    require(abs(cp - (raw + bsse)) <= 1e-12)
    return dict(basis=basis, points=points, **_readings(raw, cp, bsse))


def _measurements(point, row, versions):
    require(isinstance(row, dict))
    for key in ("grid_points", "energy_eh", "cycles", "trace_ds", "scf_log_sha256", "scf_history_eh"):
        point[key] = row[key]
    require(encode(row) == encode(dict(point, converged=True, versions=versions)))
    require(type(row["trace_ds"]) is float and abs(row["trace_ds"] - row["electrons"]) < 1e-7)
    require(type(row["energy_eh"]) is float and -1e5 < row["energy_eh"] < 0)
    require(
        type(row["scf_history_eh"]) is list
        and all(type(x) is float and abs(x) < 1e5 for x in row["scf_history_eh"])
    )
    return {
        k: v
        for k, v in row.items()
        if k not in {"versions", "input_sha256", "run_id", "shell_sha256", "scf_history_eh"}
    }


def verify(data, rid, files, *, viewer=False):
    """Verify exact jobs, native iteration lines and per-point bindings before any difference."""
    require(re.fullmatch("[0-9a-f]{12}", rid))
    bounds = limits(data)
    require(files.keys() == bounds.keys() and all(0 < len(files[k]) <= n for k, n in bounds.items()))
    expected = worker.job(data["atoms"], data["source_sha256"], data["origin_sha256"])
    require(files["job.json"] == encode(data) == encode(expected))
    versions, points = replay_points(data, rid, files, worker.points(data, rid))
    small, large = (_level(worker.BASES[i], points[i * 5 : i * 5 + 5]) for i in range(2))
    delta = _readings(*(large[k] - small[k] for k in ("raw_eh", "cp_eh", "bsse_eh")))
    return {
        "versions": versions,
        "levels": [small, large],
        "delta": delta,
        "svp_cp_kj_mol": small["cp_kj_mol"],
        "tzvp_cp_kj_mol": large["cp_kj_mol"],
        "delta_cp_kj_mol": delta["cp_kj_mol"],
    }


def replay_points(data, rid, files, expected_points):
    """Check all point identities, native iterations and footers, without assuming a charge."""
    require(files["run.txt"] == rid.encode("ascii"))
    require(files["geometry.xyz"] == worker.base.xyz(data["atoms"]))
    raw = files["done.json"]
    record = json.loads(raw)
    rows = record["points"]
    require(type(rows) is list and len(rows) == data["scf_count"])
    require(raw == encode({"schema": data["schema"], "points": rows}))
    versions = rows[0]["versions"]
    require(
        versions.keys() == {"pyscf", "libxc", "numpy", "scipy"}
        and versions["pyscf"] == data["pyscf_version"]
        and all(re.fullmatch(r"\d{1,4}(?:\.\d{1,4}){1,3}", v) for v in versions.values())
    )
    log = files["output.log"]
    points = []
    for point, row in zip(expected_points, rows, strict=True):
        start = worker.heading(point)
        require(log.startswith(start))
        points.append(_measurements(point, row, versions))
        footer = b"result_sha256=" + digest(encode(row)).encode() + b"\n"
        transcript, match, log = log[len(start) :].partition(footer)
        require(match)
        _frontier._transcript(data, row, encode(row), transcript + footer)
    require(log == b"done_sha256=" + digest(raw).encode() + b"\n")
    return versions, points
