"""Replay a saved raw trajectory for local analysis, without narrowing to xTB-ready systems."""

from __future__ import annotations

import csv
import io
import re
from hashlib import sha256

from . import chemistry, measurements, schema_versions, sdf_origin, trajectory_batch
from .sdf_group import fingerprint
from .storage import Conflict
from .visual.formats import xyz_text

_INVALID = "无法核对当前体系、运行或原始多帧 XYZ。请重新打开项目并检查轨迹来源。"


def binding(p, row):
    """Seal the immutable input, trajectory result and file index when a new import is saved."""
    sid = row["system_id"]
    files = [
        [f["path"], f["scope"], f["system_id"], f["sha256"]]
        for f in p["files"]
        if f.get("run_id") == row["run_id"] or (f["scope"] == "structure" and f["system_id"] == sid)
    ]
    return fingerprint(
        [
            p["id"],
            p["version"],
            _one(p["plans"], "id", p["selected_plan_id"]),
            _one(p["systems"], "id", sid),
            _one(p["structures"], "id", sid),
            row,
            files,
        ]
    )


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


def verified(store, p, plan, sid, rid, *, digest=None, original_frame=False):
    """Check the saved record against its own inputs even without measurement selections."""
    sdf_origin.verify(store, p)
    row = _one(p["results"], "run_id", rid)
    event = _one(p["events"], "run_id", rid)
    _require(
        row["source"] == row["engine"] == event["action"] == "trajectory"
        and row["status"] == "success"
        and event["statuses"] == ["success"]
        and row["system_id"] == sid
        and event["plan_id"] == row["plan_id"] == plan["id"] == p["selected_plan_id"]
        and not row.get("comparison")
        and not row.get("association")
        and plan["id"]
        not in {"xtb-alpb", "li-pbe0-svp", "li-cp-pbe0-svp", "macro-shape", "macro-ensemble"}
        and sid in plan["system_ids"]
        and re.fullmatch(r"\d{1,4}\.\d{1,4}\.\d{1,4}", p["version"], re.ASCII)
    )
    if "trajectory_binding" in event or p["version"] in schema_versions(44):
        _require(event.get("trajectory_binding") == binding(p, row))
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
    elif original_frame:
        # A SMILES parent stores the generated starting geometry, never an original XYZ.
        from .visual.prepare import check_smiles_graph

        check_smiles_graph(system, st)
        if st.get("sdf"):
            _require(read(artifact(base + ".sdf", "structure")) == st["sdf"])
    raw = artifact(prefix + "trajectory.xyz")
    if digest is not None:
        _require(raw["sha256"] == digest)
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
    xtb = plan["id"] == "xtb-gfn2" and sid == "s1"
    if xtb and not original_frame:
        # Keep the original batch input requirements for all existing consumers.
        text, available, _, _ = trajectory_batch._source(store, p, plan, rid)
        _require(available == count)
        paths.append("inputs/xtb/s1-xtb-job.json")
    else:
        text = read(raw)
        if "measurements" in row:
            measurements.replay(store, p, plan, row)
        if xtb:
            # Geometry-only imports are valid even when a plan never qualified to write
            # an xTB input. A missing file by itself must never trigger this path.
            if plan["ready"] is False:
                _require(
                    plan["blockers"]
                    and not chemistry.xtb_ready(p)
                    and not any(
                        f["scope"] == "plan" or f["path"].startswith("inputs/") for f in p["files"]
                    )
                )
            else:
                _require(plan["ready"] is True)
                trajectory_batch.verify_prepared(store, p, plan)
                paths.append("inputs/xtb/s1-xtb-job.json")
            trajectory_batch.verify_receipt(store, p, rid, row, text)
    if xtb and "origin_sha256" in row:
        _require(artifact(prefix + "source.json")["bundle"] == raw["bundle"])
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
