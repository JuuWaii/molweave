"""Map a selection to the original, unaligned trajectory and keep it verifiable offline."""

from __future__ import annotations

import csv
import io
import json
import math
from hashlib import sha256

from . import compute, measurements
from .storage import Conflict, Missing, encode

_INVALID = (Missing, OSError, KeyError, TypeError, IndexError, ValueError, ArithmeticError, csv.Error)


def _require(ok):
    if not ok:
        raise Conflict("轨迹来源、体系电子态或所选帧与保存记录不一致，请检查原始项目")


def _canonical(data):
    return json.dumps(data, ensure_ascii=False, sort_keys=True, allow_nan=False).encode()


def _read(store, p, path, *, rid=None, scope="result", optional=False):
    files = [f for f in p["files"] if f["path"] == path]
    if not files and optional:
        return None
    _require(len(files) == 1)
    item = files[0]
    _require(
        item.get("run_id") == rid
        and item["scope"] == scope
        and item["system_id"] == "s1"
        and item["size"] <= 16 * 1024**2
    )
    data = store.file(p, item).read_bytes()
    _require(sha256(data).hexdigest() == item["sha256"])
    return data.decode("utf-8")


def _origin(p, rid, raw, result):
    s = p["systems"][0]
    return {
        **{k: result[k] for k in _SDF if k in result},
        "project_id": p["id"],
        "run_id": rid,
        "plan_id": p["selected_plan_id"],
        "system_id": s["id"],
        "charge": s["charge"],
        "multiplicity": s["multiplicity"],
        "structure_sha256": sha256(p["structures"][0]["xyz"].encode()).hexdigest(),
        "source_sha256": sha256(raw).hexdigest(),
        "statistics_sha256": sha256(_canonical(result["values"])).hexdigest(),
        "measurements_sha256": sha256(_canonical(result.get("measurements", []))).hexdigest(),
    }


def stamp(p, rid, raw, info, out):
    """Keep even unmeasured imports bound to their electronic state. Never rewrite old projects."""
    (row,) = info["results"]
    data = encode(_origin(p, rid, raw, row))
    (out / "source.json").write_bytes(data)
    row["origin_sha256"] = sha256(data).hexdigest()
    info["files"].append(
        {"path": "source.json", "kind": "json", "system_id": "s1", "label": "原始轨迹与体系核对记录"}
    )


def _legacy_value(row, name):
    (v,) = [x["value"] for x in row["values"] if x["label"] == name]
    _require(type(v) is int)
    return v


def verify_prepared(store, p, plan):
    prepared = _read(store, p, "inputs/xtb/s1-xtb-job.json", scope="plan")
    _require(_canonical(json.loads(prepared)) == _canonical(compute.xtb_input(p, plan)))


def verify_receipt(store, p, rid, row, text):
    root = f"results/{rid}/trajectory/"
    origin = _origin(p, rid, text.encode(), row)
    saved = _read(store, p, root + "source.json", rid=rid, optional=True)
    if saved is not None or "origin_sha256" in row:
        _require(saved is not None and sha256(saved.encode()).hexdigest() == row["origin_sha256"])
        _require(_canonical(json.loads(saved)) == _canonical(origin))
    else:
        # v0.9 and earlier recorded the input job and original file hash but no separate receipt.
        _require(tuple(map(int, p["version"].split("."))) < (0, 10))
    return sha256(encode(origin)).hexdigest()


def _source(store, p, plan, rid):
    (row,) = [r for r in p["results"] if r["run_id"] == rid]
    _require(
        row["engine"] == row["source"] == "trajectory"
        and row["status"] == "success"
        and row["plan_id"] == p["selected_plan_id"] == plan["id"] == "xtb-gfn2"
        and row["system_id"] == "s1"
        and not row.get("comparison")
    )
    st, system = p["structures"][0], p["systems"][0]
    verify_prepared(store, p, plan)
    original = _read(store, p, "structures/s1/s1-original." + system["format"], scope="structure")
    _require(
        original == st["original"] == system["text"]
        and st["xyz"] == _read(store, p, "structures/s1/s1.xyz", scope="structure")
        and _legacy_value(row, "每帧原子数") == len(st["atoms"])
    )
    root = f"results/{rid}/trajectory/"
    text = _read(store, p, root + "trajectory.xyz", rid=rid)
    count = _legacy_value(row, "帧数")
    _require(2 <= count <= 2000)
    stats = _read(store, p, root + "s1-trajectory.csv", rid=rid)
    rows = csv.DictReader(io.StringIO(stats.removeprefix("\ufeff")), strict=True)
    _require([x["frame"] for x in rows] == [str(i + 1) for i in range(count)])
    if "measurements" in row or "trajectory_sha256" in row:
        measurements.replay(store, p, plan, row)
        _require(row["frame_count"] == count)
    else:
        _require(not any(f["path"] == root + measurements.table_name("s1") for f in p["files"]))
    return text, count, row, verify_receipt(store, p, rid, row, text)


def source(store, p, plan, request):
    try:
        text, count, row, receipt = _source(store, p, plan, request.source_run_id)
    except _INVALID as exc:
        raise Conflict("缺少当前项目可核对的原始轨迹、统计记录或计算输入，请重新导入") from exc
    if max(request.indices) > count:
        raise ValueError(f"请从本次轨迹的 1–{count} 帧中选择")
    selected = [
        {
            **{k: m[k] for k in ("kind", "atoms", "elements", "label", "unit")},
            "series": [m["series"][i - 1] for i in request.indices],
        }
        for m in row.get("measurements", [])
    ]
    origin = {"origin_sha256": receipt, "selected_measurements": selected}
    if "sdf_positions" in row:
        origin.update(
            sdf_group_sha256=row["sdf_group_sha256"],
            sdf_positions=[row["sdf_positions"][i - 1] for i in request.indices],
        )
    return text, count, origin


def request(view):
    from .models import BatchPreview

    return BatchPreview(
        plan_id="xtb-gfn2",
        source="trajectory",
        source_run_id=view["source_run_id"],
        indices=view["indices"],
    )


_SDF = ("sdf_group_sha256", "sdf_positions")
_ORIGIN_KEYS = ("available_count", "source_sha256", "origin_sha256", "selected_measurements")


def _check(batch, row, results):
    from .distance import check_ranking

    view = batch.view
    n = len(batch.frames)
    _require(
        row["batch_source"] == "trajectory"
        and row["calculation_plan_id"] == batch.plan["id"] == "xtb-gfn2"
        and row["input_sha256"] == view["sha256"]
        and all(
            (k in row) == (k in view) and _canonical(row.get(k)) == _canonical(view.get(k))
            for k in _SDF
        )
        and all(
            _canonical(row[k]) == _canonical(view[k])
            for k in (
                *_ORIGIN_KEYS,
                "indices",
                "source_run_id",
                "frame_count",
                "charge",
                "multiplicity",
                "atom_count",
                "method",
                "basis",
            )
        )
        and "scan" not in row
        and n == len(row["frames"]) == len(results) == row["frame_count"]
        and row["status"] in ("success", "failed")
    )
    energies = []
    for i, (xyz, original, rec, f) in enumerate(
        zip(batch.frames, view["indices"], results, row["frames"], strict=True), 1
    ):
        _require(
            type(f["source_index"]) is type(f["frame_index"]) is int
            and f["source_index"] == original
            and f["frame_index"] == rec["frame_index"] == i
            and f["frame_sha256"] == rec["frame_sha256"] == sha256(xyz.encode()).hexdigest()
            and f["status"] == rec["status"]
            and "distance_angstrom" not in f
            and all(
                f.get(k) == rec.get(k)
                for k in ("input_sha256", "output_sha256", "raw_sha256", "job_label")
            )
        )
        if f["status"] == "success":
            _require(
                rec["converged"] is True
                and rec["energy_eh"] == f["energy_eh"]
                and rec["max_force_atom"] == f["max_force_atom"]
                and rec["versions"]["tblite"] == f["tblite"]
                and math.isclose(
                    rec["max_force_eh_bohr"], f["max_force_eh_bohr"], rel_tol=1e-11, abs_tol=1e-14
                )
                and math.isclose(
                    rec["rms_gradient_eh_bohr"],
                    f["force_component_rms_eh_bohr"],
                    rel_tol=1e-11,
                    abs_tol=1e-14,
                )
            )
            energies.append(rec["energy_eh"])
        else:
            _require(f["status"] == "failed" and f["energy_eh"] is f["max_force_eh_bohr"] is None)
    _require(row["complete"] is (len(energies) == n))
    check_ranking(row, energies, n, _require)


def _table(row):
    buf = io.StringIO(newline="")
    table = csv.writer(buf)
    series = row["selected_measurements"]
    headers = []
    for j, m in enumerate(series, 1):
        unit = "A" if m["kind"] == "distance" else "deg"
        label = m["label"].replace("–", "-")
        headers.append(f"m{j}_{m['kind']}_{label}_{unit}")
    table.writerow(
        [
            "batch_run_id",
            "source_run_id",
            "frame_index",
            "source_index",
            *(["sdf_record"] if "sdf_positions" in row else []),
            "status",
            "energy_eh",
            "relative_kj_mol",
            "max_force_eh_bohr",
            *headers,
        ]
    )
    for i, f in enumerate(row["frames"]):
        table.writerow(
            [
                row["run_id"],
                row["source_run_id"],
                f["frame_index"],
                f["source_index"],
                *([row["sdf_positions"][i]] if "sdf_positions" in row else []),
                f["status"],
                f["energy_eh"],
                f["relative_kj_mol"],
                f["max_force_eh_bohr"],
                *(m["series"][i] for m in series),
            ]
        )
    return buf.getvalue()


def record(batch, row, results):
    row.update({key: batch.view[key] for key in _ORIGIN_KEYS})
    row.update({key: batch.view[key] for key in _SDF if key in batch.view})
    _check(batch, row, results)
    return [
        ("trajectory.json", "原始帧、几何测量与计算对应记录", row),
        ("trajectory-comparison.csv", "原帧几何与固定单点对照", _table(row)),
    ]


def replay(store, p, row):
    """Trace a completed or failed batch back through its preview to the original run."""
    from .batches import prepare

    rid = row["run_id"]

    def read(path, *, optional=False):
        return _read(store, p, f"results/{rid}/xtb-batch/{path}", rid=rid, optional=optional)

    try:
        _require(
            row["engine"] == row["source"] == "xtb-batch"
            and row["batch_source"] == "trajectory"
            and row["plan_id"] == p["selected_plan_id"] == "xtb-gfn2"
            and row["system_id"] == "s1"
            and not row.get("comparison")
            and [r for r in p["results"] if r["run_id"] == rid] == [row]
            and _canonical(row) == _canonical(json.loads(read("records/trajectory.json")))
        )
        snapshot = json.loads(read("input/snapshot.json"))
        saved = snapshot["preview"]
        batch = prepare(store, p, request(row))
        text = read("input/frames.xyz")
        _require(
            snapshot["run_id"] == rid
            and saved["ready"] is True
            and text == "".join(batch.frames)
            and read("records/trajectory-comparison.csv") == _table(row)
            and all(
                _canonical(saved[k]) == _canonical(v)
                for k, v in batch.view.items()
                if k not in {"ready", "warnings", "purpose", "assumptions"}
            )
            and set(saved) == set(batch.view)
            and all(
                snapshot["plan"][k] == batch.plan[k]
                for k in ("id", "task", "system_ids", "engines", "method", "basis", "solvent_model")
            )
        )
        results = json.loads(read("records/frames.json"))
        _check(batch, row, results)
        compute.verify_xtb_frames(
            p,
            batch.plan,
            frames=batch.frames,
            results=results,
            read=lambda path, **kw: read("output/" + path, **kw),
        )
        return text
    except _INVALID as exc:
        raise Conflict("原始轨迹、批次映射、逐帧文件或比较数据不一致，无法复核") from exc
