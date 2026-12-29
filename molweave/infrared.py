"""Read-only, local IR review of a single authenticated frequency job."""

from __future__ import annotations

from pathlib import Path

import numpy as np
from fastapi import Request
from pydantic import Field
from starlette.concurrency import run_in_threadpool

from . import __version__, frequencies, geometry_source, infrared_export, workflow
from .assistant._protocol import decode
from .compute import _infrared
from .compute._common import MAX_LOG
from .ensemble import _frequency_data
from .models import RelaxStructure
from .storage import Conflict, Missing

KIND = "xtb-infrared"
CURVE_MODULE = Path(__file__).resolve().parent / "compute" / "ir_compare.mjs"
INVALID = "请从当前项目选择一份已完成的双步长频率记录，不接收坐标、偶极或文件。"
MAX_BYTES = 1024
ACTIONS = ("/xtb/infrared/view", "/xtb/infrared/download", "/xtb/infrared/verify")


class Source(RelaxStructure):
    updated_at: str = Field(min_length=1, max_length=64)


class Download(Source):
    source_sha256: str = Field(pattern="^[a-f0-9]{64}$")
    preview_id: str = Field(pattern="^[a-zA-Z0-9_-]{32}$")


def _warnings(data, charge):
    notes = []
    if any(s["negative_count"] for s in data["stencils"]):
        notes.append("存在虚频，整张谱仅供诊断。先核对负曲率方向、残余力与松弛收敛。")
    if data["normalization_blocked"]:
        notes.append("两步的振动偶极导数整体差异过大或只有一步超过底限。保留原值，两套均不归一。")
    elif not any(s["max_strength_e2_u"] for s in data["stencils"]):
        notes.append("未见超过显示底限的组。可检查对称性与偶极变化，不能据此认定信号严格为零。")
    if charge:
        notes.append(
            "带电体系的总偶极依赖原点。全程固定原点与轴，固定的原点偏移只加同一常数，中心差分消去此项。已投影去除整体平移与转动。"
        )
    notes.extend(
        [
            "每套步长独立排序、分组和归一。同号不保证同一振动。整体相位可翻转，简并子空间内分量与单模强度可变，优先比较组和。",
            "低频、弱信号和近简并分组对数值误差敏感。检查两套波数分布和未归一的组和。不能由此指认实验峰或推断拉曼、热力学和非谐效应。",
        ]
    )
    return notes


def _view(store, p, q):
    workflow.same_plan(p, q)
    if p["updated_at"] != q.updated_at:
        raise Conflict("项目已更新，请重新打开频率记录。")
    try:
        (row,) = [r for r in p["results"] if r.get("run_id") == q.run_id]
        for f in p["files"]:
            if f.get("run_id") in (q.run_id, row["source_run_id"]) and not 0 <= f["size"] <= MAX_LOG:
                raise ValueError
        record = frequencies.verified_evidence(store, p, q)
        raw = record.result
        if raw.get("infrared") is not True or not record.source_sha256:
            raise Conflict("旧频率记录未采集总偶极。请从原收敛松弛另行预览并授权新的频率核验。")
        data = _frequency_data.check(p, record.task.plan, record.task.view["xyz"], raw)
        analysis = _infrared.analyze(record.saved)
        view = {
            **{
                k: raw[k]
                for k in (
                    "geometry_sha256",
                    "input_sha256",
                    "output_sha256",
                    "hessian_sha256",
                    "method",
                    "basis",
                    "atom_count",
                    "masses_amu",
                    "linear",
                    "rigid_modes",
                    "charge",
                    "multiplicity",
                    "evaluations",
                    "max_force_eh_bohr",
                )
            },
            **analysis,
            "xyz": data.xyz,
            "elements": data.elements,
            "mode_count": len(raw["modes"]),
            "version": __version__,
            "source_version": record.version,
            "tblite_version": raw["versions"]["tblite"],
            "run_id": q.run_id,
            "source_run_id": row["source_run_id"],
            "source_sha256": record.source_sha256,
            "source_precision": record.task.view["source_precision"],
            "plan_id": q.plan_id,
            "project_id": p["id"],
            "updated_at": q.updated_at,
            "warnings": _warnings(analysis, raw["charge"]),
        }
        return view, record
    except (
        ArithmeticError,
        AttributeError,
        IndexError,
        KeyError,
        Missing,
        RecursionError,
        TypeError,
        ValueError,
        OSError,
        np.linalg.LinAlgError,
    ) as exc:
        raise Conflict("松弛来源、双步长梯度、质量投影或总偶极记录不完整，不能生成红外棒谱。") from exc


def register(app, route, store, jobs, previews):
    def handle(pid, query, verify_only):
        with jobs.writing(pid) as p:
            view, record = _view(store, p, query)
            proof = {"sha256": geometry_source.fingerprint(view)}
            if isinstance(query, Download):
                if query.source_sha256 != view["source_sha256"]:
                    raise Conflict("红外来源已变化，请重开核对。")
                previews.verify(KIND, p, proof, query.preview_id)
                if verify_only:
                    return {
                        "ok": True,
                        "source_sha256": view["source_sha256"],
                        "preview_id": query.preview_id,
                    }
                return infrared_export.download(view, record)
            scope = (KIND, pid, query.run_id)
            previews.discard_scope(scope)
            ticket = previews.issue(KIND, p, proof, scope=scope)
            return dict(view, preview_id=ticket["preview_id"], expires_in=previews.TTL)

    def endpoint(model, verify_only):
        async def respond(pid: str, request: Request):
            try:
                query = model.model_validate(decode((await request.body()).decode()))
            except (ValueError, TypeError, RecursionError, OverflowError):
                raise ValueError(INVALID) from None
            return await run_in_threadpool(handle, pid, query, verify_only)

        return respond

    for path, model in zip(ACTIONS, (Source, Download, Download), strict=True):
        app.post(route + path)(endpoint(model, path.endswith("/verify")))
