"""Read-only RRHO corrections from one replayed tight xTB frequency record."""

from __future__ import annotations

import json
import re
import threading
from contextlib import ExitStack
from datetime import datetime
from hashlib import sha256

import numpy as np
from fastapi import Request, Response
from pydantic import Field
from starlette.concurrency import run_in_threadpool

from . import (
    __version__,
    compute,
    frequencies,
    geometry_source,
    relaxation,
    workflow,
    xtb_thermo_export,
)
from .assistant._protocol import decode
from .complete_model import Ticket
from .compute import _rrho, _run, _xtb
from .compute._common import MAX_LOG
from .ensemble import _frequency_data
from .models import RelaxStructure
from .storage import Conflict, Forbidden, Missing

KIND = "xtb-thermo"
INVALID = "请选择当前精细松弛后的频率记录，填写温度 1–5000 K、分压 0.001–10000 kPa、外部转动对称数 1–120（整数）。"
STALE = "项目或频率来源已变化，请重开项目并重新核对。"
SOURCE_ERROR = "原始结构、精细松弛、双步长梯度或 Hessian 与记录不符，请检查原件和备份。"
MAX_BYTES = 1024


class InvalidConditions(ValueError):
    """A correctable user choice."""


class Query(RelaxStructure):
    updated_at: str = Field(min_length=1, max_length=64)
    temperature_k: float = Field(ge=1, le=5000, allow_inf_nan=False)
    pressure_kpa: float = Field(ge=0.001, le=10_000, allow_inf_nan=False)
    symmetry_number: int = Field(ge=1, le=120)


class Download(Query, Ticket):
    confirmed: bool


_MODELS = {"preview": Query, "download": Download, "revoke": Ticket}
ACTIONS = tuple("/xtb/frequencies/thermo/" + key for key in _MODELS)


def _files(p, row):
    # Include the provenance chain of a refinement or conformer, but not other jobs.
    runs = {row["run_id"]}
    rid = row["source_run_id"]
    for _ in range(3):  # tight -> optional standard -> optional batch
        if rid is None:
            break
        (parent,) = [r for r in p["results"] if r.get("run_id") == rid]
        runs.add(rid)
        rid = parent.get("source_run_id")
    files = [f for f in p["files"] if f["scope"] in ("structure", "plan") or f.get("run_id") in runs]
    if any(not 0 <= f["size"] <= MAX_LOG for f in files):
        raise Conflict("归档文件超出核对范围，请检查原始输入和日志。")
    # The independent single-point input exists only for the native xTB plan,
    # not the RDKit conformer plan. Regenerate it in memory, including geometry.
    if p["selected_plan_id"] == "xtb-gfn2":
        initial = compute.xtb_input(p, workflow.selected(p))
        for name, expected in (
            ("s1-xtb-job.json", _run._json(initial)),
            ("s1-xtb.xyz", _xtb.xyz(initial).encode()),
        ):
            (entry,) = [f for f in files if f["scope"] == "plan" and f["path"] == "inputs/xtb/" + name]
            if entry["sha256"] != sha256(expected).hexdigest():
                raise Conflict("方案输入与原始体系不符，请检查原项目和备份。")
    return files


def checked_time(text):
    if not re.fullmatch(r"[0-9T:.+-]{19,40}", text) or datetime.fromisoformat(text).tzinfo is None:
        raise Conflict(SOURCE_ERROR)
    return text


def _view(store, p, q, row):
    parent = relaxation._record(p, row["source_run_id"], "xtb-relax")
    if parent.get("precision") != "tight":
        raise Conflict("请先选择成功的精细松弛，再使用该末态的原质量双步长频率记录。")
    record = frequencies.verified_evidence(store, p, q)
    raw = record.result
    source = record.source_sha256
    if not source:
        # Pre-0.61 archives can lack the later joint IR receipt. Still verify both
        # jobs, their original gradients, and all registered artifacts.
        plan = workflow.selected(p)
        evidence = [
            geometry_source._lookup(p, item["run_id"], item["engine"], plan)[1]
            for item in (row, parent)
        ]
        source = geometry_source.fingerprint(evidence)
    data = _frequency_data.check(p, record.task.plan, record.task.view["xyz"], raw)
    job = json.loads(record.job)
    if (
        job["positions_angstrom"] != data.coords.tolist()
        or job["masses_amu"] != raw["masses_amu"]
        or job["medium"] != "gas"
        or job["multiplicity"] != 1
        or row["geometry_sha256"] != parent["relaxed_sha256"]
    ):
        raise Conflict(SOURCE_ERROR)
    prefix = f"results/{parent['run_id']}/xtb-relax/"
    relaxation_hashes = {
        f["path"].removeprefix(prefix): f["sha256"]
        for f in p["files"]
        if f.get("run_id") == parent["run_id"]
    }
    if raw["linear"] and q.symmetry_number > 2:
        raise InvalidConditions("线性分子的外部转动对称数只能是 1 或 2，请核对两端是否等价。")
    view = _rrho.calculate(
        coords=job["positions_angstrom"],
        masses=job["masses_amu"],
        linear=raw["linear"],
        modes=raw["modes"],
        temperature_k=q.temperature_k,
        pressure_kpa=q.pressure_kpa,
        symmetry_number=q.symmetry_number,
    )
    if raw["charge"] or job["fragments"]:
        view["warnings"].append(
            "这是整个带电分子或有限簇的理想气体模型，需另查离子环境、片段运动和解离。"
        )
    view.update(
        version=__version__,
        source={
            "plan_id": q.plan_id,
            "run_id": q.run_id,
            "source_run_id": row["source_run_id"],
            "source_version": record.version,
            "source_sha256": source,
            "recorded_at": checked_time(row["recorded_at"]),
            "records_sha256": row["records_sha256"],
            "source_precision": "tight",
            "relaxation_recorded_at": checked_time(parent["recorded_at"]),
            "start_sha256": parent["start_sha256"],
            "original_sha256": sha256(p["systems"][0]["text"].encode()).hexdigest(),
            "relaxation_input_sha256": relaxation_hashes["output/s1-xtb-relax-job.json"],
            "relaxation_output_sha256": relaxation_hashes["output/s1-xtb-relax.out"],
            "relaxation_max_force_eh_bohr": parent["max_force_eh_bohr"],
            "relaxation_records_sha256": relaxation_hashes["records/relaxation.json"],
            "relaxation_force_threshold_eh_bohr": parent["force_threshold_eh_bohr"],
            "relaxation_energy_eh": parent["final_energy_eh"],
            **{
                k: raw[k]
                for k in (
                    "geometry_sha256",
                    "input_sha256",
                    "output_sha256",
                    "hessian_sha256",
                    "energy_eh",
                    "method",
                    "basis",
                    "system_id",
                    "charge",
                    "multiplicity",
                    "medium",
                    "electronic_temperature_k",
                    "steps_angstrom",
                    "max_force_eh_bohr",
                    "evaluations",
                )
            },
            "tblite_version": job["tblite"],
            "accuracy": job["accuracy"],
            "max_iter": job["max_iter"],
        },
        atoms=[
            {"index": i, "element": e, "mass_amu": m, "xyz_angstrom": x}
            for i, (e, m, x) in enumerate(
                zip(job["elements"], job["masses_amu"], job["positions_angstrom"], strict=True), 1
            )
        ],
        mass_source=job["mass_source"],
        constants=_rrho.CONSTANTS,
    )
    return view


def review(store, p, q):
    """Replay a single archived result for a read-only consumer.

    Hold the project reservation until delivery. Recheck the returned artifact
    set and the project snapshot again after building any derived report.
    """
    if p["updated_at"] != q.updated_at or p["selected_plan_id"] != q.plan_id:
        raise Conflict(STALE)
    row = relaxation._record(p, q.run_id, frequencies.ENGINE)
    files = _files(p, row)
    return _view(store, p, q, row), files


def _handle(pid, q, store, jobs, previews):
    scope = KIND, pid
    with ExitStack() as stack:
        download = isinstance(q, Download)
        if download:
            stack.callback(previews.discard, q.preview_id, scope=scope)
            if not q.confirmed:
                raise Forbidden("请确认报告中包含坐标、质量、运行标识和原件摘要。")
        p = stack.enter_context(jobs.writing(pid))
        if p["id"] != pid or p["updated_at"] != q.updated_at or p["selected_plan_id"] != q.plan_id:
            raise Conflict(STALE)
        proof = {
            "snapshot": geometry_source.fingerprint(p),
            "request": q.model_dump(include=set(Query.model_fields)),
        }
        if download:
            previews.verify(KIND, p, proof, q.preview_id)
        view, files = review(store, p, q)
        if download:
            if not view["ready"]:
                raise Conflict("当前记录仅可诊断，无法导出热化学结果。")
            blob = xtb_thermo_export.archive(view)
        for item in files:
            store.file(p, item)
        if proof["snapshot"] != geometry_source.fingerprint(store.load(pid)):
            raise Conflict(STALE)
        if download:
            previews.consume(KIND, p, proof, q.preview_id)
            return Response(
                blob,
                media_type="application/zip",
                headers={"Content-Disposition": 'attachment; filename="MolWeave-xtb-thermo.zip"'},
            )
        if view["ready"]:
            ticket = previews.issue(KIND, p, proof, scope=scope)
            view.update(preview_id=ticket["preview_id"], expires_in=previews.TTL)
        return view


def register(app, route, store, jobs, previews):
    slots = threading.BoundedSemaphore(2)

    def handle(pid, action, body):
        args = None
        try:
            args = decode(body.decode())
            q = _MODELS[action].model_validate(args)
        except (ValueError, TypeError, ArithmeticError, RecursionError):
            if (
                action == "download"
                and isinstance(args, dict)
                and isinstance(args.get("preview_id"), str)
            ):
                previews.discard(args["preview_id"], scope=(KIND, pid))
            raise ValueError(INVALID) from None
        if action == "revoke":
            previews.revoke(q.preview_id, scope=(KIND, pid))
            return {"revoked": True}
        if not slots.acquire(blocking=False):
            raise Conflict("正在核对其他频率，请稍后再试。")
        try:
            return _handle(pid, q, store, jobs, previews)
        except InvalidConditions:
            raise
        except (
            ValueError,
            LookupError,
            TypeError,
            AttributeError,
            ArithmeticError,
            RecursionError,
            OSError,
            Missing,
            np.linalg.LinAlgError,
        ):
            raise Conflict(SOURCE_ERROR) from None
        finally:
            slots.release()

    def endpoint(action):
        async def post(pid: str, request: Request):
            return await run_in_threadpool(handle, pid, action, await request.body())

        return post

    for action, suffix in zip(_MODELS, ACTIONS, strict=True):
        app.post(route + suffix)(endpoint(action))
