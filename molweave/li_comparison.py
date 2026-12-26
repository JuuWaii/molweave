"""Read-only comparison of explicitly chosen, authenticated trajectory and RKS runs."""

from __future__ import annotations

import io
import json
import re
from contextlib import ExitStack, contextmanager
from hashlib import sha256
from typing import Annotated
from zipfile import ZIP_DEFLATED, ZipFile

from fastapi.responses import Response
from pydantic import Field, model_validator

from . import (
    __version__,
    batches,
    chemistry,
    compute,
    ensemble,
    lithium,
    trajectory_batch,
    visual,
    workflow,
)
from .attribution import ATTRIBUTION, notices, software_files
from .models import NewProject, Payload, PlanChoice
from .storage import Conflict, Forbidden, Missing, encode

_KIND = "li-comparison"
_Run = Annotated[str, Field(pattern=r"^[a-f0-9]{12}$")]
_Project = Annotated[str, Field(pattern=r"^[a-f0-9]{32}$")]
_Source = Annotated[int, Field(ge=1, le=2000)]
_VERSION = re.compile(r"[0-9]{1,4}\.[0-9]{1,4}\.[0-9]{1,4}")
_DIGESTS = ("input_sha256", "output_sha256", "raw_sha256")
_INVALID = "缺少可复核的原件，或项目、电子态、运行记录与保存文件不一致。"


class Batch(PlanChoice):
    run_id: _Run


class Draft(Batch):
    source_index: _Source


class Runs(Batch):
    project_id: _Project


class Pair(Payload):
    source_index: _Source
    project_id: _Project
    run_id: _Run


class Comparison(Batch):
    pairs: list[Pair] = Field(min_length=2, max_length=8)

    @model_validator(mode="after")
    def distinct(self):
        for key in ("source_index", "project_id", "run_id"):
            if len({getattr(p, key) for p in self.pairs}) != len(self.pairs):
                raise ValueError("原始帧号、单点项目和运行记录均须互异")
        return self


class Download(Comparison):
    preview_id: str = Field(min_length=1, max_length=128)
    confirmed: bool = False


def _require(ok, reason=_INVALID):
    if not ok:
        raise Conflict(reason)


@contextmanager
def _checked():
    # Do not interpolate errors, paths or field values from another local project.
    try:
        yield
    except (
        Missing,
        OSError,
        KeyError,
        TypeError,
        IndexError,
        ValueError,
        ArithmeticError,
        AttributeError,
    ) as exc:
        raise Conflict(_INVALID) from exc


def _pick(record, *keys):
    return {key: record[key] for key in keys}


def _one(rows, run_id):
    (row,) = [r for r in rows if r.get("run_id") == run_id]
    return row


def _batch(store, p, request):
    plan = workflow.same_plan(p, request)
    _require(plan["id"] == "xtb-gfn2", "请在原始轨迹所属的 GFN2-xTB 项目中打开对照。")
    _require(_VERSION.fullmatch(p["version"]) and plan["ready"] is True)
    row = _one(p["results"], request.run_id)
    _require(
        row.get("batch_source") == "trajectory"
        and not row.get("association")
        and row["complete"] is True
        and row["status"] == "success"
        and row["frame_count"] == row["success_count"] == len(row["frames"])
        and all(f["status"] == "success" for f in row["frames"]),
        "仅支持从已存原始轨迹选帧且整批成功的 GFN2-xTB 结果，请核对批次运行号。",
    )
    _require(re.fullmatch("[a-f0-9]{12}", row["source_run_id"]))
    origin = _one(p["results"], row["source_run_id"])
    _require(origin["origin_sha256"] == row["origin_sha256"])
    for result in (origin, row):
        event = _one(p["events"], result["run_id"])
        _require(
            event["action"] == result["source"]
            and event["plan_id"] == plan["id"]
            and event["statuses"] == ["success"]
        )
    # A saved 0.10 project has no lithium plan. Recheck eligibility without
    # inserting a plan or reselecting the one that owns the trajectory.
    try:
        chemistry.li_pbe0_plan(p)
    except ValueError as exc:
        raise Conflict(
            "原体系须符合气相单锂含氧簇的固定几何复算条件。请核对组成、分片和电子态。"
        ) from exc
    text = batches.replay(store, p, row)
    # replay regenerated every XYZ and compared the engine jobs, logs, raw
    # results and source mapping byte for byte. Preserve their full float precision.
    width = row["atom_count"] + 2
    lines = text.splitlines(keepends=True)
    _require(len(lines) == width * len(row["frames"]))
    frames, originals = [], {}
    for i, frame in enumerate(row["frames"]):
        block = lines[i * width : (i + 1) * width]
        xyz = "".join(block)
        _require(sha256(xyz.encode()).hexdigest() == frame["frame_sha256"])
        originals[frame["source_index"]] = xyz
        frames.append(
            {
                **_pick(
                    frame,
                    "source_index",
                    "frame_index",
                    "frame_sha256",
                    "energy_eh",
                    "tblite",
                    *_DIGESTS,
                ),
                "atoms": [
                    [symbol, list(map(float, pos))]
                    for symbol, *pos in (line.split() for line in block[2:])
                ],
            }
        )
    return {
        "project_id": p["id"],
        "version": p["version"],
        **_pick(row, "run_id", "source_run_id", "charge", "multiplicity"),
        "frames": frames,
    }, originals


def _draft(batch, originals, index):
    _require(index in originals, "原始帧号不在本批次内，请勿用批内提交号代替。")
    frame = next(f for f in batch["frames"] if f["source_index"] == index)
    xyz = originals[index]
    name = f"单锂含氧簇 · 原始帧 {index} · 批内 {frame['frame_index']}"
    project = NewProject(
        name=name,
        direction="气相固定几何 PBE0/def2-SVP 单点复算",
        systems=[
            {
                "name": name,
                "role": "complex",
                "format": "xyz",
                "text": xyz,
                "charge": 1,
                "multiplicity": 1,
            }
        ],
    ).model_dump()
    system = dict(project["systems"][0], id="s1")
    trial = dict(
        project,
        systems=[system],
        structures=[visual.prepare_structure(system)],
        selected_plan_id=lithium.PLAN,
    )
    try:
        task = json.loads(compute.li_pbe0_input(trial, chemistry.li_pbe0_plan(trial)))
    except ValueError as exc:
        raise Conflict(
            "所选原帧未通过单锂含氧簇检查，请核对 Li–O 接触、配体完整性和原子间距。"
        ) from exc
    _require(task["atoms"] == frame["atoms"] and task["source_sha256"] == frame["frame_sha256"])
    return {
        "project": project,
        "plan_id": lithium.PLAN,
        **_pick(batch, "run_id", "source_run_id"),
        **_pick(frame, "source_index", "frame_index"),
        "xyz": xyz,
        "sha256": frame["frame_sha256"],
        "warnings": [
            "仅带入该原帧的气相固定几何、总电荷 +1 和多重度 1。请独立确认闭壳层假设。",
            "新项目需另选方案、预览和授权。编辑或松弛坐标后可能无法与原帧配对。",
        ],
    }


def _verified(store, p):
    _require(p["selected_plan_id"] == lithium.PLAN, "请选择已采用单锂 PBE0/def2-SVP 方案的独立项目。")
    _require(
        _VERSION.fullmatch(p["version"]) and isinstance(p["name"], str) and 1 <= len(p["name"]) <= 128
    )
    single = lithium.verify_project(store, p)
    runs = [r for r in p["results"] if r["status"] == "success"]
    _require(runs, "所选项目尚无通过原件复核的成功 PBE0 单点。")
    for r in runs:
        _require(isinstance(r["recorded_at"], str) and len(r["recorded_at"]) <= 40)
    return single, runs


def _description(p):
    return {"project_id": p["id"], "name": p["name"], "version": p["version"]}


def _point(store, p, pair):
    single, runs = _verified(store, p)
    selected = [r for r in runs if r["run_id"] == pair.run_id]
    _require(len(selected) == 1, "所选 PBE0 运行不属于该项目或未成功，请重新选择。")
    row = selected[0]
    # verify_project already checked the exact job bytes against both copies,
    # worker settings and raw output. Never read rounded presentation XYZ here.
    job = json.loads(compute.li_pbe0_input(p, single.plan))
    return {
        "project_id": p["id"],
        "version": p["version"],
        "source_index": pair.source_index,
        "pyscf": row["versions"]["pyscf"],
        **_pick(job, "atoms", "charge", "multiplicity"),
        **_pick(row, "run_id", "energy_eh", "geometry_sha256", "source_sha256", *_DIGESTS),
    }, row["versions"]


def _receipt(store, p, rid):
    row = _one(p["results"], rid)
    path = f"results/{rid}/xtb-batch/input/snapshot.json"
    version = json.loads(trajectory_batch._read(store, p, path, rid=rid))["version"]
    _require(_VERSION.fullmatch(version))
    return {
        "batch_version": version,
        **_pick(
            row, "source_sha256", "origin_sha256", "input_sha256", "indices", "source_run_id", "run_id"
        ),
    }


def _archive(comparison, receipt, versions):
    files = ensemble.li_comparison_files(comparison)
    _require(set(files) == {"comparison.csv", "comparison.json", "README.txt"})
    _require(json.loads(files["comparison.json"]) == comparison)
    files.update(notices())
    files.update({f"software/{k}": v for k, v in software_files().items()})
    files["manifest.json"] = encode(
        {
            "kind": _KIND,
            "version": __version__,
            "software": ATTRIBUTION,
            "trajectory": receipt,
            "pbe0_versions": versions,
            "files": sorted([*files, "manifest.json", "SHA256SUMS"]),
        }
    )
    files["SHA256SUMS"] = "".join(
        f"{sha256(data).hexdigest()}  {name}\n" for name, data in sorted(files.items())
    ).encode()
    output = io.BytesIO()
    with ZipFile(output, "w", compression=ZIP_DEFLATED) as archive:
        for name, content in files.items():
            archive.writestr(name, content)
    filename = f"MolWeave-li-{comparison['xtb']['run_id']}.zip"
    return Response(
        output.getvalue(),
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


def _compare(store, jobs, previews, pid, request):
    download = isinstance(request, Download)
    if download and not request.confirmed:
        raise Forbidden("请核对原帧、单点记录和各自的零点，再确认下载本次对照。")
    with ExitStack() as locks, _checked():
        # Non-blocking application locks span the entire read. Never enumerate
        # projects or take a transaction, even when generating the archive.
        p = locks.enter_context(jobs.writing(pid))
        batch, originals = _batch(store, p, request)
        _require(
            all(pair.source_index in originals and pair.project_id != pid for pair in request.pairs),
            "请选择本批次中的原始帧号和独立的单锂 PBE0 项目。",
        )
        points, titles, revisions = [], [], [sha256(encode(p)).hexdigest()]
        libraries = None
        for pair in request.pairs:
            target = locks.enter_context(jobs.writing(pair.project_id))
            point, versions = _point(store, target, pair)
            if libraries is not None:
                _require(versions == libraries, "请选择 PySCF、Libxc、NumPy 和 SciPy 版本一致的记录。")
            libraries = versions
            points.append(point)
            titles.append(
                {**_description(target), "run_id": pair.run_id, "source_index": pair.source_index}
            )
            revisions.append(sha256(encode(target)).hexdigest())
        try:
            comparison = ensemble.compare_li_frames(batch, points)
        except ValueError as exc:
            raise Conflict(str(exc)) from exc
        receipt = _receipt(store, p, request.run_id)
        binding = {
            "receipt": receipt,
            "libraries": libraries,
            "pairs": [pair.model_dump() for pair in request.pairs],
            "revisions": revisions,
            "comparison": comparison,
        }
        if download:
            previews.consume(_KIND, p, binding, request.preview_id)
            return _archive(comparison, receipt, libraries)
        ticket = previews.issue(_KIND, p, binding)
        return {
            **comparison,
            **_pick(batch, "project_id", "run_id", "source_run_id"),
            "projects": titles,
            "preview_id": ticket["preview_id"],
        }


def register(app, route, store, jobs, previews):
    prefix = route + "/xtb/li"

    @app.post(prefix + "/draft")
    def li_frame_draft(pid: str, request: Draft):
        with _checked(), jobs.writing(pid) as p:
            return _draft(*_batch(store, p, request), request.source_index)

    @app.post(prefix + "/runs")
    def li_point_runs(pid: str, request: Runs):
        with _checked(), jobs.writing(pid) as p:
            _require(request.project_id != pid, "请选择独立的单锂 PBE0 项目。")
            _batch(store, p, request)
            with jobs.writing(request.project_id) as target:
                _, runs = _verified(store, target)
                return {
                    **_description(target),
                    "run_id": request.run_id,
                    "runs": [
                        _pick(r, "run_id", "recorded_at", "energy_eh", "source_sha256") for r in runs
                    ],
                    "warnings": [
                        "仅列出已收敛且通过原件复核的单点。请手选运行，预览时再核对所指原帧。"
                    ],
                }

    @app.post(prefix + "/preview")
    def li_compare_preview(pid: str, request: Comparison):
        return _compare(store, jobs, previews, pid, request)

    @app.post(prefix + "/download")
    def li_compare_download(pid: str, request: Download):
        return _compare(store, jobs, previews, pid, request)
