"""Reconstruct a saved fragment translation before trusting any derived result."""

from __future__ import annotations

import json
import math
from hashlib import sha256

from . import compute
from .models import BatchPreview
from .storage import Conflict, Missing

KJ_PER_MOL = 4.3597447222060e-18 * 6.02214076e23 / 1000


def _require(valid):
    if not valid:
        raise Conflict("距离序列与原始结构、分组、帧顺序或实算记录不一致，请检查来源")


def _read(store, project, path, rid=None):
    scope = "result" if rid is not None else "structure"
    entries = [
        f
        for f in project["files"]
        if f["scope"] == scope and f["path"] == path and f.get("run_id") == rid
    ]
    _require(len(entries) == 1)
    try:
        return store.file(project, entries[0]).read_bytes().decode("utf-8")
    except (OSError, Missing, UnicodeError) as exc:
        raise Conflict("缺少两片段起点或计算文件，请核对原始项目") from exc


def check_structure(store, project):
    source = project["systems"][0]
    geometry = project["structures"][0]
    _require(
        source["format"] == "xyz"
        and source["fragments"] == geometry["fragments"]
        and source["text"]
        == geometry["original"]
        == _read(store, project, "structures/s1/s1-original.xyz")
        and geometry["xyz"] == _read(store, project, "structures/s1/s1.xyz")
    )


def check_table(batch, row, results):
    """The horizontal axis must be the measured distance, even for failed electronic steps."""
    view = batch.view
    scan = view["scan"]
    count = scan["count"]
    _require(
        row["batch_source"] == "distance"
        and row["source_run_id"] is None
        and row["input_sha256"] == view["sha256"]
        and row["calculation_plan_id"] == batch.plan["id"]
        and all(
            row[k] == view[k]
            for k in (
                "scan",
                "frame_count",
                "atom_count",
                "source_sha256",
                "initial_distance_angstrom",
                "distances_angstrom",
                "indices",
                "charge",
                "multiplicity",
                "method",
                "basis",
            )
        )
        and row["indices"] == list(range(1, count + 1))
        and len(results)
        == len(row["frames"])
        == len(batch.frames)
        == len(view["distances_angstrom"])
        == row["frame_count"]
        == count
    )
    energies = []
    for i, (xyz, raw, frame, d) in enumerate(
        zip(batch.frames, results, row["frames"], view["distances_angstrom"], strict=True), 1
    ):
        actual = scan["start_angstrom"] + (i - 1) * (scan["stop_angstrom"] - scan["start_angstrom"]) / (
            count - 1
        )
        _require(
            math.isclose(d, actual, rel_tol=0, abs_tol=1e-9)
            and d == frame["distance_angstrom"]
            and frame["frame_index"] == frame["source_index"] == raw["frame_index"] == i
            and frame["frame_sha256"] == sha256(xyz.encode("utf-8")).hexdigest()
        )
        if frame["status"] == "success":
            _require(
                raw["converged"] is True
                and raw["status"] == "success"
                and raw["versions"]["tblite"] == frame["tblite"]
                and raw["max_force_atom"] == frame["max_force_atom"]
                and math.isclose(
                    raw["rms_gradient_eh_bohr"],
                    frame["force_component_rms_eh_bohr"],
                    rel_tol=1e-11,
                    abs_tol=1e-14,
                )
                and all(
                    raw[k] == frame[k]
                    for k in (
                        "job_label",
                        "input_sha256",
                        "raw_sha256",
                        "output_sha256",
                        "frame_sha256",
                    )
                )
                and math.isfinite(raw["energy_eh"])
                and frame["energy_eh"] == raw["energy_eh"]
                and frame["max_force_eh_bohr"] == raw["max_force_eh_bohr"]
            )
            energies.append(frame["energy_eh"])
        else:
            _require(frame["status"] == "failed" and frame.get("energy_eh") is None)
    check_ranking(row, energies, count, _require)


def check_ranking(row, energies, count, require):
    """Check the energy comparisons of one ordered set, including ties and failures."""
    require(row["success_count"] == len(energies) and row["complete"] is (row["status"] == "success"))
    if not row["complete"]:
        require(
            row["lowest_frame"] is row["spread_kj_mol"] is None
            and all(
                r.get("relative_kj_mol") is None and r.get("energy_rank") is None for r in row["frames"]
            )
        )
        return
    require(len(energies) == count)
    low = min(energies)
    require(
        row["lowest_frame"] == energies.index(low) + 1
        and math.isclose(
            row["spread_kj_mol"], (max(energies) - low) * KJ_PER_MOL, rel_tol=1e-10, abs_tol=1e-10
        )
    )
    ordered = sorted(energies)
    for i, (energy, r) in enumerate(zip(energies, row["frames"], strict=True)):
        gap = min(abs(energy - e) for j, e in enumerate(energies) if i != j) * KJ_PER_MOL
        require(
            r["energy_rank"] == ordered.index(energy) + 1
            and math.isclose(r["closest_gap_kj_mol"], gap, rel_tol=1e-10, abs_tol=1e-10)
            and r["close_pair_le_1_kj_mol"] == int(gap <= 1.0)
            and math.isclose(
                r["relative_kj_mol"], (energy - low) * KJ_PER_MOL, rel_tol=1e-10, abs_tol=1e-10
            )
        )


def replay(store, project, row):
    """Identify the source by its saved preview, not just a mutable result label."""
    from .batches import prepare

    rid = row["run_id"]

    def read(name):
        return _read(store, project, f"results/{rid}/xtb-batch/{name}", rid)

    try:
        snapshot = json.loads(read("input/snapshot.json"))
        saved = snapshot["preview"]
        _require(saved["source"] == row["batch_source"] and snapshot["run_id"] == rid)
        if saved["source"] != "distance":
            _require("scan" not in row and "scan" not in saved)
            return None
        # Preserve types and the original labels and diagnostics as well as the
        # numerical checks below. The project ledger can be edited independently.
        saved_result = json.loads(read("records/distance.json"))
        _require(
            json.dumps(saved_result, sort_keys=True, allow_nan=False)
            == json.dumps(row, sort_keys=True, allow_nan=False)
        )
        _require(
            row["source"] == row["engine"] == "xtb-batch"
            and row["plan_id"] == project["selected_plan_id"] == "xtb-gfn2"
            and row["system_id"] == "s1"
            and not row.get("comparison")
            and [r for r in project["results"] if r.get("run_id") == rid] == [row]
        )
        args = BatchPreview(plan_id=row["plan_id"], source="distance", scan=row["scan"])
        batch = prepare(store, project, args)
        text = read("input/frames.xyz")
        _require(
            read("input/original.xyz") == batch.original
            and text == "".join(batch.frames)
            and all(
                saved[k] == v
                for k, v in batch.view.items()
                if k not in {"ready", "warnings", "purpose", "assumptions"}
            )
            and all(
                snapshot["plan"][k] == batch.plan[k]
                for k in ("id", "task", "batch_source", "system_ids", "method", "basis", "engines")
            )
        )
        results = json.loads(read("records/frames.json"))
        check_table(batch, row, results)
        if row["complete"]:
            jobs, logs, raw_outputs = [], [], []
            for i, (xyz, result) in enumerate(zip(batch.frames, results, strict=True), 1):
                stem = f"output/s1-xtb-f{i:02d}"
                _require(
                    read(stem + ".xyz") == xyz and json.loads(read(stem + "-result.json")) == result
                )
                jobs.append(read(stem + "-job.json"))
                logs.append(read(stem + ".out"))
                raw_outputs.append(read(stem + "-raw.json"))
            compute.verify_xtb_distance(
                project,
                batch.plan,
                frames=batch.frames,
                scan=row["scan"],
                results=results,
                jobs=jobs,
                logs=logs,
                raw_outputs=raw_outputs,
            )
        return text
    except (KeyError, IndexError, TypeError, AttributeError, ValueError, ArithmeticError) as exc:
        raise Conflict("片段距离序列的起点、参数或单点记录无法核实，请检查原项目") from exc
