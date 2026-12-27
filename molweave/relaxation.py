"""Bounded gas-phase relaxation, with one optional refinement of a verified standard endpoint."""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from hashlib import sha256

from . import __version__, batches, chemistry, compute, ensemble, workflow
from .models import BatchPreview, NewProject, RelaxPreview, RelaxStructure
from .storage import Conflict, Forbidden, Missing, encode, timestamp, uid

TIMEOUT = 600
FORCE_THRESHOLD = 0.0005


@dataclass(frozen=True)
class Settings:
    accuracy: float
    force_threshold: float
    atoms: int
    steps: int


PROFILES = {
    "standard": Settings(0.1, FORCE_THRESHOLD, 96, 120),
    "tight": Settings(0.0001, 0.00001, 32, 240),
}


@dataclass(frozen=True)
class Relaxation:
    request: RelaxPreview
    view: dict
    plan: dict


def _record(p, rid, engine):
    matches = [r for r in p["results"] if r.get("run_id") == rid]
    if len(matches) != 1:
        raise Conflict("找不到本项目的唯一来源记录")
    row = matches[0]
    if not (
        row.get("engine") == row.get("source") == engine
        and row.get("calculation_plan_id") == ("xtb-gfn2" if engine == "xtb-batch" else engine)
        and row.get("status") == "success"
        and row.get("plan_id") == p["selected_plan_id"]
        and row.get("system_id") == "s1"
        and not row.get("comparison")
    ):
        raise Conflict("请使用当前方案下已成功保存的本机结果")
    return row


def _read(store, p, rid, path):
    items = [
        f
        for f in p["files"]
        if f.get("scope") == "result"
        and f.get("run_id") == rid
        and f.get("path") == f"results/{rid}/{path}"
    ]
    return _text(store, p, items)


def _text(store, p, items):
    if len(items) != 1:
        raise Conflict("起点或计算文件缺失，请重新检查原始任务")
    item = items[0]
    try:
        data = store.file(p, item).read_bytes()
        if sha256(data).hexdigest() != item["sha256"]:
            raise Conflict("记录文件与原校验值不符")
        return data.decode("utf-8")
    except (OSError, Missing, UnicodeError) as exc:
        raise Conflict("原始计算文件无法核实，请检查原项目") from exc


def _batch_input(store, p, rid):
    """Recreate the exact inspected batch, including the original representative order."""
    row = _record(p, rid, "xtb-batch")
    if not row.get("complete") or row.get("calculation_plan_id") != "xtb-gfn2":
        raise Conflict("局部松弛只能接收完整成功的 GFN2-xTB 批次")
    source = row["batch_source"]
    if source in ("distance", "trajectory"):
        return row, batches.replay(store, p, row)
    original = None
    if source == "xyz":
        original = _read(store, p, rid, "xtb-batch/input/original.xyz")
    args = BatchPreview(
        plan_id=row["plan_id"],
        source=source,
        source_run_id=row.get("source_run_id"),
        indices=row["indices"] if source == "rdkit" else None,
        text=original,
    )
    batch = batches.prepare(store, p, args)
    text = _read(store, p, rid, "xtb-batch/input/frames.xyz")
    snapshot = json.loads(_read(store, p, rid, "xtb-batch/input/snapshot.json"))
    data = json.loads(_read(store, p, rid, "xtb-batch/records/frames.json"))
    keys = (
        "source",
        "source_run_id",
        "indices",
        "frame_count",
        "charge",
        "multiplicity",
        "sha256",
        "source_sha256",
    )
    if (
        snapshot["run_id"] != rid
        or any(snapshot["preview"][k] != batch.view[k] for k in keys)
        or text != "".join(batch.frames)
        or row["input_sha256"] != batch.view["sha256"]
        or not len(data) == len(row["frames"]) == len(batch.frames)
    ):
        raise Conflict("批次与原始输入或计算快照不一致")
    for raw, frame in zip(data, row["frames"], strict=True):
        if raw.get("converged") is not True or any(
            raw[k] != frame[k]
            for k in ("frame_index", "frame_sha256", "energy_eh", "max_force_eh_bohr", "status")
        ):
            raise Conflict("批次各帧与原始计算不一致")
    return row, text


def prepare(store, p, request):
    from . import torsion_followup

    parent = workflow.same_plan(p, request)
    if request.source == "structure" and parent["id"] != "xtb-gfn2":
        raise Conflict("从项目初始几何松弛需先选择 GFN2-xTB 方案")
    profile = PROFILES[request.precision]
    plan = chemistry.relax_xtb_plan(p, precision=request.precision)
    if (
        plan.get("precision", "standard") != request.precision
        or plan.get("accuracy", PROFILES["standard"].accuracy) != profile.accuracy
    ):
        raise Conflict("松弛方案的精度设置与请求不一致")
    system = p["systems"][0]
    batch = text = relaxed = None
    if request.source == "batch":
        try:
            batch, text = _batch_input(store, p, request.source_run_id)
        except (KeyError, TypeError, IndexError, json.JSONDecodeError) as exc:
            raise Conflict("批次来源记录不完整，请重新核对") from exc
    elif request.source == "relaxed":
        origin = RelaxStructure(plan_id=request.plan_id, run_id=request.source_run_id)
        text = verified_xyz(store, p, origin, standard_only=True)
        relaxed = _record(p, origin.run_id, "xtb-relax")
    start = ensemble.prepare_relaxation(
        p,
        source=request.source,
        batch=batch,
        text=text,
        frame_index=request.frame_index,
        relaxed=relaxed,
    )
    xyz = start["xyz"]
    digest = batches._sha(xyz)
    if not 2 <= start["atom_count"] <= profile.atoms:
        raise Conflict(f"当前松弛档位仅接受 2–{profile.atoms} 个原子")
    if batch and digest != batch["frames"][request.frame_index - 1]["frame_sha256"]:
        raise Conflict("起始结构与批次帧摘要不一致")
    if relaxed and (xyz != text or digest != relaxed["relaxed_sha256"]):
        raise Conflict("精修起点与所选标准松弛末态不一致")
    args = RelaxPreview.model_validate(request.model_dump(include=set(RelaxPreview.model_fields)))
    view = dict(
        **args.model_dump(),
        system_id=system["id"],
        system_name=system["name"],
        charge=system["charge"],
        multiplicity=system["multiplicity"],
        source_index=start["source_index"],
        atom_count=start["atom_count"],
        xyz=xyz,
        sha256=digest,
        source_sha256=batches._sha(text if text is not None else system["text"]),
        method=plan["method"],
        basis=plan["basis"],
        purpose=plan["purpose"],
        assumptions=plan["assumptions"],
        warnings=start["warnings"],
        max_evaluations=2 * request.max_steps + 1,
        timeout=TIMEOUT,
        accuracy=profile.accuracy,
        force_threshold_eh_bohr=profile.force_threshold,
        ready=compute.capabilities()["xtb"]["available"],
    )
    torsion_followup.attach(store, p, view, relaxed)
    return Relaxation(args, view, plan)


def authorize(store, p, request, previews):
    if not request.consent:
        raise Forbidden("请先核对几何、电子态和计算预算，再单独授权本次松弛")
    task = prepare(store, p, request)
    previews.consume("xtb-relax", p, task.view, request.preview_id)
    if not task.view["ready"]:
        raise Conflict("尚未配置可用的 xTB 环境，请启用后重新预览")
    return task


def run(store, p, task):
    from . import torsion_followup

    current = store.load(p["id"])
    view = task.view
    if current["updated_at"] != p["updated_at"] or prepare(store, current, task.request) != task:
        raise Conflict("排队期间项目或起点发生变化，请重新预览")
    rid = uid()[:12]
    prefix = f"results/{rid}/xtb-relax"
    snapshot = {
        "run_id": rid,
        "started_at": timestamp(),
        "version": __version__,
        "preview": view,
        "plan": task.plan,
    }
    files = [
        ("start.xyz", "松弛初始几何 · Å", view["xyz"]),
        ("snapshot.json", "松弛起点来源、预算与物理假设", snapshot),
    ]
    with store.transaction(p) as bundle:

        def collect(folder, writer):
            return bundle.collect(f"{prefix}/{folder}", "result", writer, run_id=rid)

        collect("input", lambda out: batches._write(out, files))
        data = collect(
            "output",
            lambda out: compute.run_xtb_relaxation(
                p,
                task.plan,
                out,
                xyz=view["xyz"],
                precision=view["precision"],
                max_steps=view["max_steps"],
                max_evaluations=view["max_evaluations"],
                timeout=view["timeout"],
            ),
        )
        if "torsion_origin_sha256" in view:
            # The engine may have been working for several minutes. Re-read the
            # actual starting frame and any previous endpoint before publishing.
            latest = store.load(p["id"])
            if encode(latest) != encode(current) or prepare(store, latest, task.request) != task:
                raise Conflict("运行期间松弛起点或项目已变更，未保存本轮结果。")
        (raw,) = data["results"]
        collect(
            "records",
            lambda out: batches._write(
                out, [("relaxation.json", "松弛轨迹、完整逐步力向量与终止状态", raw)]
            ),
        )
        report = collect(
            "analysis",
            lambda out: ensemble.summarize_relaxation(p, task.plan, out, xyz=view["xyz"], result=raw),
        )
        (result,) = report["results"]
        _check_settings(raw, result, view)
        result.update(
            calculation_plan_id=task.plan["id"],
            start_source=view["source"],
            source_run_id=view["source_run_id"],
            frame_index=view["frame_index"],
            source_index=view["source_index"],
            start_sha256=view["sha256"],
            source_sha256=view["source_sha256"],
            timeout=view["timeout"],
        )
        if result["status"] == "success":
            _verify_convergence(raw, result, view)
            last = raw["trajectory"][-1]["xyz"]
            item = next(f for f in p["files"] if f["path"] == f"{prefix}/analysis/relaxed.xyz")
            if item["sha256"] != batches._sha(last):
                raise Conflict("松弛后几何与收敛点不符，未保存可复用结构")
            result["relaxed_sha256"] = item["sha256"]
            torsion_followup.record(p, result, view, raw, task.plan, bundle.root / prefix / "output")
            if "torsion_change" in result:
                collect(
                    "torsion",
                    lambda out: batches._write(
                        out,
                        [("change.json", "本轮松弛前后 · 二面角与电子能", result["torsion_change"])],
                    ),
                )
        result["warnings"] = list(dict.fromkeys([*view["warnings"], *result.get("warnings", [])]))
        p["warnings"].extend(view["warnings"])
        workflow.record_results(p, workflow.selected(p), bundle, [result], rid, "xtb-relax")
    return result["status"] == "success"


def _check_settings(raw, row, view, *, legacy=False):
    """Bind the precision label to the numeric settings, including unsuccessful jobs."""
    precision = view["precision"]
    profile = PROFILES[precision]
    if (
        any(
            type(item[k]) is not int
            for item in (view, raw, row)
            for k in ("atom_count", "max_steps", "max_evaluations")
        )
        or not 2 <= view["atom_count"] <= profile.atoms
        or not 1 <= view["max_steps"] <= profile.steps
        or view["max_evaluations"] != 2 * view["max_steps"] + 1
        or view["accuracy"] != profile.accuracy
        or view["force_threshold_eh_bohr"] != profile.force_threshold
        or any(
            record[k] != view[k]
            for record in (raw, row)
            for k in ("atom_count", "max_steps", "max_evaluations", "force_threshold_eh_bohr")
        )
        or (
            not legacy
            and any(record[k] != view[k] for record in (raw, row) for k in ("precision", "accuracy"))
        )
    ):
        raise Conflict("松弛档位、电子精度、力阈值或预算与输入不符")


def _verify_convergence(raw, row, view):
    """Check the accepted trajectory, never a rejected line-search trial."""
    points = raw["trajectory"]
    shared = ("charge", "multiplicity", "method", "basis")
    threshold = view["force_threshold_eh_bohr"]
    if (
        not points
        or points[0]["xyz"] != view["xyz"]
        or raw["start_sha256"] != view["sha256"]
        or not len(points) == len(row["history"]) == row["steps"] + 1 == raw["steps"] + 1
        or not row["steps"] <= view["max_steps"]
        or not len(points) <= row["evaluations"] == raw["evaluations"] <= view["max_evaluations"]
        or any(not raw[k] == row[k] == view[k] for k in shared)
        or any(
            r["status"] != "success"
            or r["termination"] != "converged"
            or r.get("stop_reason", "converged") != "converged"
            or r["electronic_converged"] is not True
            or r["geometry_converged"] is not True
            for r in (row, raw)
        )
        or not 0 <= row["max_force_eh_bohr"] <= threshold
        or row["initial_energy_eh"] != points[0]["energy_eh"]
        or row["final_energy_eh"] != points[-1]["energy_eh"]
        or row["max_force_eh_bohr"] != points[-1]["max_force_eh_bohr"]
        or row["initial_max_force_eh_bohr"] != points[0]["max_force_eh_bohr"]
        or not math.isclose(
            row["delta_kj_mol"],
            (points[-1]["energy_eh"] - points[0]["energy_eh"]) * 2625.49964,
            rel_tol=1e-8,
            abs_tol=1e-8,
        )
    ):
        raise Conflict("电子或几何收敛与计算记录不一致，不能复用")
    for i, (step, entry) in enumerate(zip(points, row["history"], strict=True)):
        forces = step["force_vectors_au"]
        if (
            step["step"] != i
            or not math.isfinite(step["energy_eh"])
            or (i > 0 and step["energy_eh"] >= points[i - 1]["energy_eh"])
            or (i < row["steps"] and step["max_force_eh_bohr"] <= threshold)
            or any(step[k] != entry[k] for k in ("step", "energy_eh", "max_force_eh_bohr"))
            or len(forces) != view["atom_count"]
            or any(len(f) != 3 or not all(map(math.isfinite, f)) for f in forces)
            or not math.isclose(
                max(math.hypot(*f) for f in forces),
                step["max_force_eh_bohr"],
                rel_tol=1e-8,
                abs_tol=1e-12,
            )
        ):
            raise Conflict("松弛能量、力或轨迹有缺失或不一致")


def verified_xyz(store, p, request, *, standard_only=False):
    """Re-read actual artifacts for downstream geometry and each local AI preview."""
    from . import torsion_followup

    workflow.same_plan(p, request)
    rid = request.run_id
    row = _record(p, rid, "xtb-relax")
    if standard_only and (
        row.get("precision", "standard") != "standard"
        or row.get("start_source") not in ("structure", "batch")
    ):
        raise Conflict("从已有末态精修只接受一次成功的标准松弛，请重新选择来源")
    try:
        snapshot = json.loads(_read(store, p, rid, "xtb-relax/input/snapshot.json"))
        start = _read(store, p, rid, "xtb-relax/input/start.xyz")
        raw = json.loads(_read(store, p, rid, "xtb-relax/records/relaxation.json"))
        job = _read(store, p, rid, "xtb-relax/output/s1-xtb-relax-job.json")
        log = _read(store, p, rid, "xtb-relax/output/s1-xtb-relax.out")
        xyz = _read(store, p, rid, "xtb-relax/analysis/relaxed.xyz")
        view = snapshot["preview"]
        # A pre-0.6 snapshot has no version and no precision fields anywhere.
        legacy = "version" not in snapshot and all(
            "precision" not in item and "accuracy" not in item for item in (view, raw, row)
        )
        if not legacy and not snapshot.get("version"):
            raise Conflict("松弛快照缺少与精度设置对应的版本")
        if legacy:
            view = {**view, "precision": "standard", "accuracy": PROFILES["standard"].accuracy}
        args = RelaxPreview.model_validate({k: view[k] for k in RelaxPreview.model_fields})
        # Inspect the saved source *before* following it, even if project.json was edited.
        if standard_only and (args.source == "relaxed" or args.precision != "standard"):
            raise Conflict("精修不允许嵌套来源，请核对标准松弛起点")
        _check_settings(raw, row, view, legacy=legacy)
        task = prepare(store, p, args)
        actual = task.view
        structure = p["structures"][0]
        system = p["systems"][0]
        inputs = {"s1.xyz": structure["xyz"]}
        if system["format"] in {"xyz", "pdb", "cif", "poscar"}:
            inputs["s1-original." + system["format"]] = system["text"]
            if structure["original"] != system["text"]:
                raise Conflict("原始体系与已准备的结构不一致")
        for name, expected in inputs.items():
            items = [
                f
                for f in p["files"]
                if f.get("scope") == "structure" and f.get("path") == "structures/s1/" + name
            ]
            if _text(store, p, items) != expected:
                raise Conflict("原始结构与归档文件不一致")
        _verify_convergence(raw, row, view)
        settings = json.loads(job)
        if (
            snapshot["run_id"] != rid
            or snapshot["plan"].get("precision", "standard") != view["precision"]
            or snapshot["plan"].get("accuracy", PROFILES["standard"].accuracy) != view["accuracy"]
            or settings.get("precision", "standard") != view["precision"]
            or settings["accuracy"] != view["accuracy"]
            or settings["optimizer"]["max_force_eh_bohr"] != view["force_threshold_eh_bohr"]
            or any(
                snapshot["plan"][k] != task.plan[k]
                for k in ("id", "method", "basis", "system_ids", "engines", "task")
            )
            or batches._sha(job) != raw["input_sha256"]
            or batches._sha(log) != raw["output_sha256"]
            or settings["start_sha256"] != row["start_sha256"]
            or settings["timeout_s"] != view["timeout"]
            or row["timeout"] != view["timeout"]
            or any(
                view[k] != actual[k]
                for k in actual
                if k not in ("ready", "warnings", "purpose", "assumptions")
            )
            or row["start_source"] != view["source"]
            or any(
                row[k] != view[k]
                for k in ("source_run_id", "source_index", "frame_index", "source_sha256")
            )
            or row["start_sha256"] != view["sha256"]
            or start != view["xyz"]
            or xyz != raw["trajectory"][-1]["xyz"]
            or batches._sha(xyz) != row["relaxed_sha256"]
        ):
            raise Conflict("结构与来源快照不一致，请重新核对")
        compute.verify_xtb_relaxation(p, task.plan, xyz=start, result=raw, job=job, log=log)
        if view.get("torsion_origin_sha256") != actual.get("torsion_origin_sha256"):
            raise Conflict("松弛起点与扭转点快照不一致。")
        torsion_followup.verify_change(store, p, row, actual, raw)
    except (KeyError, IndexError, TypeError, AttributeError, ValueError, ArithmeticError) as exc:
        raise Conflict("松弛记录不完整，不能复用") from exc
    return xyz


def draft(store, p, request):
    xyz = verified_xyz(store, p, request)
    system = p["systems"][0]
    name = system["name"][:110] + " · 松弛后"
    project = NewProject.model_validate(
        {
            "name": name,
            "direction": "气相分子电子结构与偶极矩",
            "systems": [
                {
                    "name": name,
                    "role": system["role"],
                    "format": "xyz",
                    "text": xyz,
                    "charge": system["charge"],
                    "multiplicity": 1,
                    "fragments": system["fragments"],
                }
            ],
        }
    )
    return {
        "xyz": xyz,
        "sha256": batches._sha(xyz),
        "charge": system["charge"],
        "multiplicity": 1,
        "system_name": name,
        "project": project.model_dump(),
        "warnings": [
            "这是独立的新建草稿。请核对连接关系、分片、电子态和研究方向，另选适合的后续方法。",
            "仅达到气相局部力阈值。尚未以振动分析确认极小值，不代表全局最低点。",
        ],
    }
