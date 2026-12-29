"""Harmonic checks are separate jobs, tied to an exact converged relaxation."""

from __future__ import annotations

import base64
import io
import json
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

from fastapi.responses import Response

from . import (
    __version__,
    batches,
    chemistry,
    compute,
    ensemble,
    geometry_source,
    relaxation,
    schema_versions,
    workflow,
)
from .attribution import ATTRIBUTION, notices
from .compute import _frequencies
from .models import (
    FrequencyMode,
    FrequencyPreview,
    FrequencyRun,
    ModeDisplacement,
    ModeDraft,
    NewProject,
    RelaxStructure,
)
from .storage import Conflict, Forbidden, encode, safe_path, timestamp, uid

ENGINE = "xtb-frequencies"
TIMEOUT = 600
STEPS = [0.005, 0.010]


@dataclass(frozen=True)
class Frequencies:
    request: FrequencyPreview
    view: dict
    plan: dict


def prepare(store, p, request):
    workflow.same_plan(p, request)
    args = FrequencyPreview(plan_id=request.plan_id, source_run_id=request.source_run_id)
    origin = RelaxStructure(plan_id=request.plan_id, run_id=args.source_run_id)
    row = relaxation._record(p, origin.run_id, "xtb-relax")
    plan = chemistry.frequency_xtb_plan(p)
    xyz = relaxation.verified_xyz(store, p, origin)
    system = p["systems"][0]
    n = row["atom_count"]
    view = dict(
        **args.model_dump(),
        system_id=system["id"],
        system_name=system["name"],
        atom_count=n,
        charge=system["charge"],
        multiplicity=system["multiplicity"],
        xyz=xyz,
        sha256=batches._sha(xyz),
        start_sha256=row["start_sha256"],
        source_sha256=row["source_sha256"],
        source_precision=row.get("precision", "standard"),
        source_force_threshold_eh_bohr=row["force_threshold_eh_bohr"],
        method=plan["method"],
        basis=plan["basis"],
        purpose=plan["purpose"],
        assumptions=plan["assumptions"],
        warnings=plan["limitations"],
        steps_angstrom=STEPS,
        max_evaluations=12 * n + 1,
        timeout=TIMEOUT,
        max_force_eh_bohr=row["max_force_eh_bohr"],
        force_threshold_eh_bohr=relaxation.FORCE_THRESHOLD,
        infrared=True,
        ready=compute.capabilities()["xtb"]["available"],
    )
    return Frequencies(args, view, plan)


def authorize(store, p, request, previews):
    if not request.consent:
        raise Forbidden("请先核对松弛末态、电子态和双步长计算预算，再单独授权本次频率核验")
    task = prepare(store, p, request)
    previews.consume(ENGINE, p, task.view, request.preview_id)
    if not task.view["ready"]:
        raise Conflict("本机尚未启用可用的 xTB 环境，请启用后重新预览")
    return task


def run(store, p, task):
    current = store.load(p["id"])
    if current["updated_at"] != p["updated_at"] or prepare(store, current, task.request) != task:
        raise Conflict("排队期间项目或松弛末态发生变化，请重新预览")
    rid = uid()[:12]
    view = task.view
    snapshot = {
        "run_id": rid,
        "started_at": timestamp(),
        "version": __version__,
        "preview": view,
        "plan": task.plan,
    }
    files = [
        ("geometry.xyz", "核验中心 · 指定的松弛末态（Å）", view["xyz"]),
        ("snapshot.json", "松弛来源、谐振假设与双步长预算", snapshot),
    ]
    with store.transaction(p) as bundle:

        def collect(folder, writer):
            return bundle.collect(f"results/{rid}/{ENGINE}/{folder}", "result", writer, run_id=rid)

        collect("input", lambda out: batches._write(out, files))
        data = collect(
            "output",
            lambda out: compute.run_xtb_frequencies(
                p,
                task.plan,
                out,
                xyz=view["xyz"],
                max_evaluations=view["max_evaluations"],
                timeout=view["timeout"],
            ),
        )
        (raw,) = data["results"]
        if raw["status"] == "success" and raw.get("infrared") is not view.get("infrared"):
            raise Conflict("新频率核验缺少同次计算的总偶极记录，未保存结果。")
        collect(
            "records",
            lambda out: batches._write(
                out, [("frequencies.json", "频率核验 · 原始数值与笛卡尔振型", raw)]
            ),
        )
        report = collect(
            "analysis",
            lambda out: ensemble.summarize_frequencies(p, task.plan, out, xyz=view["xyz"], result=raw),
        )
        (result,) = report["results"]
        if raw.get("infrared") is True:
            result["infrared"] = True
        result.update(
            calculation_plan_id=ENGINE,
            source_run_id=view["source_run_id"],
            source_precision=view["source_precision"],
            source_force_threshold_eh_bohr=view["source_force_threshold_eh_bohr"],
            source_max_force_eh_bohr=view["max_force_eh_bohr"],
            force_threshold_eh_bohr=view["force_threshold_eh_bohr"],
            records_sha256=sha256(encode(raw)).hexdigest(),
            hessian_sha256=raw.get("hessian_sha256"),
            timeout=view["timeout"],
        )
        result["warnings"] = list(dict.fromkeys([*result["warnings"], *view["warnings"]]))
        workflow.record_results(p, workflow.selected(p), bundle, [result], rid, ENGINE)
    return result["status"] == "success"


def _matches(row, raw, view):
    """Validate summary fields against the saved full-precision mode table."""
    fields = (
        "status",
        "termination",
        "electronic_converged",
        "energy_eh",
        "max_force_eh_bohr",
        "linear",
        "rigid_modes",
        "masses_amu",
        "evaluations",
        "geometry_sha256",
        "engine",
        "input_sha256",
        "output_sha256",
        "hessian_sha256",
    )
    settings = (
        "system_id",
        "charge",
        "multiplicity",
        "atom_count",
        "steps_angstrom",
        "method",
        "basis",
        "max_evaluations",
        "force_threshold_eh_bohr",
    )
    modes = raw["modes"]
    return (
        all(raw[k] == row[k] for k in fields)
        and all(raw[k] == row[k] == view[k] for k in settings)
        and raw["termination"] == "completed"
        and raw["electronic_converged"] is True
        and raw["evaluations"] == view["max_evaluations"]
        and 0 <= raw["max_force_eh_bohr"] <= relaxation.FORCE_THRESHOLD
        and raw["geometry_sha256"] == view["sha256"]
        and row["source_max_force_eh_bohr"] == view["max_force_eh_bohr"]
        and row["timeout"] == view["timeout"]
        and raw["rigid_modes"] == (5 if raw["linear"] else 6)
        and row["mode_count"] == len(modes) == 3 * view["atom_count"] - raw["rigid_modes"]
        and row["negative_count"] == sum(m["frequency_cm1"] < 0 for m in modes)
        and row["low_count"] == sum(abs(m["frequency_cm1"]) < 100 for m in modes)
        and row["uncertain_count"] == sum(m["uncertain"] for m in modes)
        and row["modes"]
        == [
            {
                k: m[k]
                for k in ("index", "frequency_cm1", "check_frequency_cm1", "delta_cm1", "uncertain")
            }
            for m in modes
        ]
    )


@dataclass(frozen=True)
class Replay:
    task: Frequencies
    result: dict
    version: str | None
    rebuilt: dict
    saved: dict
    job: str
    log: str
    hessian: str
    source_sha256: str | None


def verified(store, p, request):
    record = verified_evidence(store, p, request)
    return record.task, record.result


def verified_evidence(store, p, request):
    """Re-read both jobs. Never use a later relaxation or a mode supplied by the client."""
    workflow.same_plan(p, request)
    rid = request.run_id
    row = relaxation._record(p, rid, ENGINE)

    def read(path):
        return relaxation._read(store, p, rid, f"{ENGINE}/{path}")

    try:
        args = FrequencyPreview(plan_id=request.plan_id, source_run_id=row["source_run_id"])
        task = prepare(store, p, args)
        snap = json.loads(read("input/snapshot.json"))
        view = snap["preview"]
        if snap["version"] not in schema_versions(5):
            raise Conflict("无法确认频率记录的版本，请核对原件。")
        # 0.5 supported only standard relaxation. Never infer the setting from the measured force.
        if snap.get("version") == "0.5.0" and all(
            key not in entry
            for entry in (view, row)
            for key in ("source_precision", "source_force_threshold_eh_bohr")
        ):
            view = {
                **view,
                "source_precision": "standard",
                "source_force_threshold_eh_bohr": relaxation.FORCE_THRESHOLD,
            }
        elif (
            row["source_precision"] != view["source_precision"]
            or row["source_force_threshold_eh_bohr"] != view["source_force_threshold_eh_bohr"]
        ):
            raise Conflict("对应松弛的精度或力阈值与频率记录不一致")
        raw_text = read("records/frequencies.json")
        raw = json.loads(raw_text)
        job = read("output/s1-xtb-frequencies-job.json")
        settings = json.loads(job)
        log = read("output/s1-xtb-frequencies.out")
        hessian = read("output/s1-xtb-frequencies-hessian.json")
        source_sha256 = None
        if snap["version"] in schema_versions(61):
            plan = workflow.selected(p)
            _, digest = geometry_source._lookup(p, rid, ENGINE, plan)
            _, parent = geometry_source._lookup(p, row["source_run_id"], "xtb-relax", plan)
            (event,) = [e for e in p["events"] if e.get("run_id") == rid]
            if event.get("source_digest") != digest or not all(
                obj.get("infrared") is True for obj in (view, row, raw)
            ):
                raise Conflict("频率核验与总偶极来源不一致，请核对原始任务。")
            # The provenance identifier only depends on saved inputs and outputs.
            # Do not tie it to a local BLAS implementation's last digit.
            source_sha256 = geometry_source.fingerprint([digest, parent])
        elif any("infrared" in obj for obj in (view, row, raw)):
            raise Conflict("旧频率记录不能混入总偶极结果。")
        if (
            snap["run_id"] != rid
            or any(
                snap["plan"][k] != task.plan[k]
                for k in ("id", "method", "basis", "system_ids", "engines", "task")
            )
            or any(
                view[k] != task.view[k]
                for k in task.view
                if k not in ("ready", "warnings", "assumptions", "purpose", "infrared")
            )
            or read("input/geometry.xyz") != task.view["xyz"]
            or batches._sha(raw_text) != row["records_sha256"]
            or batches._sha(job) != raw["input_sha256"]
            or batches._sha(log) != raw["output_sha256"]
            or batches._sha(hessian) != raw["hessian_sha256"]
            or settings["geometry_sha256"] != view["sha256"]
            or settings["timeout_s"] != view["timeout"]
            or not _matches(row, raw, view)
        ):
            raise Conflict("核验记录与来源、中心几何或双步长输出不一致，请核对原始任务")
        evidence, saved = _frequencies.replay(
            p, task.plan, xyz=view["xyz"], result=raw, job=job, log=log, hessian=hessian
        )
    except (
        KeyError,
        IndexError,
        TypeError,
        AttributeError,
        ValueError,
        ArithmeticError,
        RecursionError,
    ) as exc:
        raise Conflict("频率记录或对应的松弛来源不完整，不能复用") from exc
    return Replay(task, raw, snap["version"], evidence, saved, job, log, hessian, source_sha256)


def render(store, p, request, *, download=False):
    task, raw = verified(store, p, request)
    index = request.mode_index
    xyz = task.view["xyz"]
    with TemporaryDirectory(prefix="mw-mode-") as work:
        out = Path(work)
        data = ensemble.render_frequency_mode(p, task.plan, out, xyz=xyz, result=raw, mode_index=index)
        files = {f["path"]: safe_path(out, f["path"]).read_bytes() for f in data["files"]}
    fig = data["figures"][0]
    mode = raw["modes"][index - 1]
    details = {
        "mode_index": index,
        "frequency_cm1": mode["frequency_cm1"],
        "check_frequency_cm1": mode["check_frequency_cm1"],
        "delta_cm1": mode["delta_cm1"],
        "uncertain": mode["uncertain"],
        "caption": fig["caption"],
        "analysis": fig["analysis"],
        "warnings": data["warnings"],
    }
    if not download:
        return {
            **details,
            "xyz": xyz,
            "trajectory_xyz": files["mode.xyz"].decode("utf-8"),
            "image_base64": base64.b64encode(files[fig["path"]]).decode("ascii"),
        }
    # Export only the requested mode. Do not copy the project, other runs or literature.
    metadata = {
        **details,
        "attribution": ATTRIBUTION,
        "version": __version__,
        "run_id": request.run_id,
        "source_run_id": task.request.source_run_id,
        "source_precision": task.view["source_precision"],
        "source_force_threshold_eh_bohr": task.view["source_force_threshold_eh_bohr"],
        "max_displacement_angstrom": 0.1,
        **{
            k: raw[k]
            for k in (
                "geometry_sha256",
                "input_sha256",
                "output_sha256",
                "method",
                "basis",
                "charge",
                "multiplicity",
                "max_force_eh_bohr",
                "steps_angstrom",
            )
        },
    }
    files.update(notices())
    files["mode.json"] = encode(metadata)
    files["geometry.xyz"] = xyz.encode()
    files["SHA256SUMS"] = "".join(
        f"{sha256(content).hexdigest()}  {name}\n" for name, content in sorted(files.items())
    ).encode()
    output = io.BytesIO()
    with ZipFile(output, "w", compression=ZIP_DEFLATED) as archive:
        for name, content in files.items():
            archive.writestr(name, content)
    return Response(
        output.getvalue(),
        media_type="application/zip",
        headers={
            "Content-Disposition": f'attachment; filename="MolWeave-{request.run_id}-mode-{index}.zip"'
        },
    )


def displacement(store, p, request):
    task, raw = verified(store, p, request)
    index = request.mode_index
    xyz = ensemble.displace_frequency_mode(
        p, task.plan, xyz=task.view["xyz"], result=raw, mode_index=index, sign=request.sign
    )
    mode = raw["modes"][index - 1]
    return {
        "plan_id": request.plan_id,
        "run_id": request.run_id,
        "mode_index": index,
        "frequency_cm1": mode["frequency_cm1"],
        "uncertain": mode["uncertain"],
        "sign": request.sign,
        "max_displacement_angstrom": 0.1,
        "xyz": xyz,
        "sha256": batches._sha(xyz),
        "geometry_sha256": task.view["sha256"],
        "charge": task.view["charge"],
        "multiplicity": 1,
        "warnings": [
            "最大原子位移为 0.1 Å。振型相位可整体翻转，正负不表示反应方向，振幅不代表温度或时间。",
            "请检查原子间距、连接关系、分片和电子态。新草稿未经松弛，需在独立项目另行选择方案和授权。",
        ],
    }


def draft(store, p, request, previews):
    if not request.confirmed:
        raise Forbidden("请先核对本次位移的模式、方向与新坐标")
    view = displacement(store, p, request)
    previews.consume("mode-draft", p, view, request.preview_id)
    system = p["systems"][0]
    phase = "正向" if request.sign == 1 else "负向"
    name = f"{system['name'][:100]} · 模式 {request.mode_index} {phase}"
    project = NewProject.model_validate(
        {
            "name": name,
            "direction": "气相 GFN2-xTB 局部几何松弛与谐振模式核验",
            "systems": [
                {
                    "name": name,
                    "format": "xyz",
                    "text": view["xyz"],
                    "role": system["role"],
                    "fragments": system["fragments"],
                    "charge": view["charge"],
                    "multiplicity": 1,
                }
            ],
        }
    )
    return {**view, "system_name": name, "project": project.model_dump()}


def register(app, route, store, jobs, previews):
    prefix = route + "/xtb/frequencies"

    @app.post(prefix + "/preview")
    def frequency_preview(pid: str, request: FrequencyPreview):
        p = store.load(pid)
        return previews.issue(ENGINE, p, prepare(store, p, request).view)

    @app.post(prefix + "/run")
    def frequency_run(pid: str, request: FrequencyRun):
        return jobs.submit(pid, request, previews=previews)

    @app.post(prefix + "/mode")
    def frequency_mode(pid: str, request: FrequencyMode):
        return render(store, store.load(pid), request)

    @app.post(prefix + "/download")
    def mode_download(pid: str, request: FrequencyMode):
        return render(store, store.load(pid), request, download=True)

    @app.post(prefix + "/displace/preview")
    def displacement_preview(pid: str, request: ModeDisplacement):
        p = store.load(pid)
        return previews.issue("mode-draft", p, displacement(store, p, request))

    @app.post(prefix + "/displace")
    def displacement_draft(pid: str, request: ModeDraft):
        return draft(store, store.load(pid), request, previews)
