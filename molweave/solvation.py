"""One fixed geometry, two independent electronic solutions, one explicit authorization."""

from __future__ import annotations

import json
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from . import __version__, batches, chemistry, compute, ensemble, workflow
from .distance import KJ_PER_MOL
from .models import AlpbPreview
from .storage import Conflict, Forbidden, Missing, safe_path, timestamp, uid

ENGINE = "xtb-alpb"
MEDIA = ("gas", "alpb")
ORIENTATION = (
    "隐式溶剂模型可能对分子的整体取向有小幅数值依赖。"
    "两次计算保留同一输入取向，不应把不同取向间的微小差异或末位变化解释为物理效应。"
)
INVALID = "配对的原始体系、坐标、介质设置或单点记录不一致，请检查来源。"


@dataclass(frozen=True)
class Pair:
    view: dict
    plan: dict


def _require(ok):
    if not ok:
        raise Conflict(INVALID)


def _same(left, right):
    # Do not equate true with 1, or accept NaN as a measurement.
    return json.dumps(left, allow_nan=False, sort_keys=True) == json.dumps(
        right, allow_nan=False, sort_keys=True
    )


def _digest(text):
    return sha256(text.encode("utf-8")).hexdigest()


def _read(store, p, path, scope, rid=None):
    files = [
        f for f in p["files"] if f["scope"] == scope and f["path"] == path and f.get("run_id") == rid
    ]
    _require(len(files) == 1 and files[0].get("system_id") == "s1")
    return store.file(p, files[0]).read_bytes().decode("utf-8")


def _pair(store, p, plan):
    (system,) = p["systems"]
    (structure,) = p["structures"]
    xyz = structure["xyz"]
    _require(xyz == _read(store, p, "structures/s1/s1.xyz", "structure"))
    if system["format"] != "smiles":
        _require(
            system["text"]
            == structure["original"]
            == _read(store, p, f"structures/s1/s1-original.{system['format']}", "structure")
        )
    # Rebuild only the two input files. No engine probe, calculation, orientation
    # change or second conformer generation is involved in checking their bytes.
    inputs, jobs = {}, {}
    with TemporaryDirectory(dir=store.project_dir(p["id"])) as folder:
        compute.write_alpb_inputs(p, plan, Path(folder))
        for medium in MEDIA:
            name = f"s1-xtb-{medium}-job.json"
            job = _read(store, p, f"inputs/{ENGINE}/{name}", "plan")
            _require(job.encode() == (Path(folder) / name).read_bytes())
            inputs[medium] = _digest(job)
            jobs[medium] = json.loads(job)
    settings = jobs["gas"]
    _require(
        _same(
            jobs["alpb"],
            {**settings, "medium": "alpb", "solvent": plan["solvent"], "convention": "gsolv"},
        )
    )
    view = {
        "plan_id": ENGINE,
        "system_id": "s1",
        "system_name": system["name"],
        "atom_count": len(structure["atoms"]),
        "charge": system["charge"],
        "multiplicity": system["multiplicity"],
        **{
            k: plan[k]
            for k in (
                "solvent",
                "solvent_zh",
                "convention",
                "method",
                "basis",
                "purpose",
                "assumptions",
            )
        },
        **{k: settings[k] for k in ("accuracy", "max_iter", "electronic_temperature_k", "point_count")},
        "timeout": settings["timeout_s"],
        "media": list(MEDIA),
        "warnings": [ORIENTATION, *plan["limitations"]],
        "xyz": xyz,
        "sha256": _digest(xyz),
        "source_sha256": _digest(system["text"]),
        "input_sha256": inputs,
        "ready": compute.capabilities()["xtb"]["available"],
    }
    return Pair(view, plan)


def prepare(store, p, request):
    saved = workflow.same_plan(p, request)
    if saved["id"] != ENGINE or not saved["ready"]:
        raise Conflict("请选择已就绪的 GFN2-xTB 气相与 ALPB 配对单点方案")
    if request.solvent != saved.get("solvent") or request.solvent not in chemistry.alpb_solvents():
        raise Conflict("介质与方案不一致。更换溶剂请先重新生成方案。")
    try:
        plan = chemistry.alpb_xtb_plan(p)
        _require(_same(plan, saved))
        return _pair(store, p, plan)
    except (Missing, KeyError, TypeError, OSError, ValueError, IndexError) as exc:
        raise Conflict(INVALID) from exc


def authorize(store, p, request, previews):
    if not request.consent:
        raise Forbidden("请单独确认本次介质、电子态和两次单点的共同预算")
    pair = prepare(store, p, request)
    previews.consume(ENGINE, p, pair.view, request.preview_id)
    if not pair.view["ready"]:
        raise Conflict("请先启用本机 xTB 环境，再重新预览配对")
    return pair


def _check_points(p, pair, points, read):
    """Match both inputs to the authorized preview before comparing any results."""
    _require(isinstance(points, list) and len(points) == len(MEDIA))
    jobs, logs, raw_outputs = [], [], []
    for medium, point in zip(MEDIA, points, strict=True):
        stem = f"output/s1-xtb-{medium}"
        job = read(stem + "-job.json")
        _require(
            _digest(job) == pair.view["input_sha256"][medium] == point["input_sha256"]
            and point["source_sha256"] == pair.view["source_sha256"]
            and point["geometry_sha256"] == pair.view["sha256"]
            and point["medium"] == medium
            and point["status"] in {"success", "failed"}
            and point["converged"] is (point["status"] == "success")
            and _same(point, json.loads(read(stem + "-result.json")))
        )
        if point["status"] == "success":
            jobs.append(job)
            logs.append(read(stem + ".out"))
            raw_outputs.append(read(stem + "-raw.json"))
            _require(
                _digest(logs[-1]) == point["output_sha256"]
                and _digest(raw_outputs[-1]) == point["raw_sha256"]
            )
        elif point.get("output_sha256"):
            _require(_digest(read(stem + ".out")) == point["output_sha256"])
    if len(jobs) == 2:
        compute.verify_xtb_alpb(
            p, pair.plan, results=points, jobs=jobs, logs=logs, raw_outputs=raw_outputs
        )


def _check_comparison(pair, row, points):
    view = pair.view
    _require(
        row["engine"] == ENGINE
        and row["system_id"] == "s1"
        and all(
            _same(row[k], view[k])
            for k in (
                "solvent",
                "solvent_zh",
                "convention",
                "atom_count",
                "charge",
                "multiplicity",
                "method",
                "basis",
            )
        )
    )
    for medium, point in zip(MEDIA, points, strict=True):
        side = row[medium]
        _require(side["status"] == point["status"])
        for key in (
            "energy_eh",
            "max_force_eh_bohr",
            "max_force_atom",
            "atomic_charges_e",
            "force_vectors_au",
        ):
            if point["status"] == "success":
                _require(_same(side[key], point[key]))
            else:
                _require(side.get(key) is None and point.get(key) is None)
    complete = all(point["status"] == "success" for point in points)
    _require(row["complete"] is complete and row["status"] == ("success" if complete else "failed"))
    delta = points[1]["energy_eh"] - points[0]["energy_eh"] if complete else None
    _require(
        _same(row["delta_eh"], delta)
        and _same(row["delta_kj_mol"], delta * KJ_PER_MOL if complete else None)
    )


def _artifacts(p, rid, complete):
    prefix = f"results/{rid}/{ENGINE}/comparison/"
    files = [
        item
        for item in p["files"]
        if item["path"].startswith(prefix)
        and item.get("run_id") == rid
        and item.get("scope") == "result"
    ]
    expected = {
        f"{prefix}s1-xtb-alpb-{name}.{ext}"
        for name in ("atoms", "comparison")
        for ext in (("csv", "svg", "png") if complete else ("csv",))
    }
    _require(len(files) == len(expected) and {item["path"] for item in files} == expected)
    return files


def _checksums(files):
    return {f["path"].rsplit("/", 1)[-1]: f["sha256"] for f in files}


def verified(store, p, row):
    """Reopen without using a current engine or accepting a different project as provenance."""
    try:
        rid = row["run_id"]
        _require(
            row["source"] == row["plan_id"] == ENGINE
            and sum(r.get("run_id") == rid for r in p["results"]) == 1
        )
        pair = prepare(store, p, AlpbPreview(plan_id=ENGINE, solvent=row["solvent"]))
        prefix = f"results/{rid}/{ENGINE}/"

        def read(path):
            return _read(store, p, prefix + path, "result", rid)

        snapshot = json.loads(read("input/snapshot.json"))
        # A completed record remains reproducible after disabling the engine.
        _require(
            snapshot["run_id"] == rid
            and snapshot["project_id"] == p["id"]
            and _same(snapshot["plan"], pair.plan)
            and all(_same(snapshot[k], v) for k, v in {**pair.view, "ready": True}.items())
            and read("input/geometry.xyz") == pair.view["xyz"]
            and row["geometry_sha256"] == pair.view["sha256"]
            and row["source_sha256"] == pair.view["source_sha256"]
            and ORIENTATION in row["warnings"]
            and _same(json.loads(read("records/comparison.json")), row)
        )
        points = json.loads(read("records/points.json"))
        _check_points(p, pair, points, read)
        _check_comparison(pair, row, points)
        files = _artifacts(p, rid, row["complete"])
        _require(_checksums(files) == row["comparison_sha256"])
        for item in files:
            store.file(p, item)
    except (Missing, KeyError, TypeError, OSError, ValueError, IndexError) as exc:
        raise Conflict(INVALID) from exc


def run(store, p, pair):
    view = pair.view
    current = store.load(p["id"])
    request = AlpbPreview(plan_id=ENGINE, solvent=view["solvent"])
    if current["updated_at"] != p["updated_at"] or prepare(store, current, request) != pair:
        raise Conflict("排队期间项目或运行条件发生变化，请重新预览")
    rid = uid()[:12]
    prefix = f"results/{rid}/{ENGINE}"
    snapshot = {
        **view,
        "run_id": rid,
        "project_id": p["id"],
        "plan": pair.plan,
        "started_at": timestamp(),
        "version": __version__,
    }
    with store.transaction(p) as bundle:

        def collect(folder, writer):
            return bundle.collect(f"{prefix}/{folder}", "result", writer, run_id=rid)

        def read(path):
            return safe_path(bundle.root, f"{prefix}/{path}").read_bytes().decode("utf-8")

        inputs = [
            ("snapshot.json", "气相与 ALPB 的共同输入、介质和预算", snapshot),
            ("geometry.xyz", "两侧共用的固定几何", view["xyz"]),
        ]
        collect("input", lambda out: batches._write(out, inputs))
        data = collect(
            "output", lambda out: compute.run_xtb_alpb(p, pair.plan, out, timeout=view["timeout"])
        )
        points = data["results"]
        _check_points(p, pair, points, read)
        comparison = collect(
            "comparison", lambda out: ensemble.compare_alpb(p, pair.plan, out, results=points)
        )
        (row,) = comparison["results"]
        _check_comparison(pair, row, points)
        row.update(
            comparison_sha256=_checksums(_artifacts(p, rid, row["complete"])),
            geometry_sha256=view["sha256"],
            source_sha256=view["source_sha256"],
            warnings=list(dict.fromkeys([ORIENTATION, *data.get("warnings", []), *row["warnings"]])),
        )
        workflow.record_results(p, pair.plan, bundle, [row], rid, ENGINE)
        records = [
            ("points.json", "气相与 ALPB 单点记录", points),
            ("comparison.json", "配对比较与诊断", row),
        ]
        collect("records", lambda out: batches._write(out, records))
    return row["complete"]
