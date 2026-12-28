"""Read-only mass variants of one verified pair of gas-phase force-constant matrices."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

import numpy as np
from fastapi import Request
from pydantic import Field
from starlette.concurrency import run_in_threadpool

from . import __version__, frequencies, geometry_source, isotope_export, schema_versions, workflow
from .assistant._protocol import decode
from .compute import _harmonic
from .compute._common import MAX_LOG
from .ensemble import _frequency_data
from .models import Payload, RelaxStructure
from .storage import Conflict, Missing

# Atomic masses (u), NIST Atomic Weights and Isotopic Compositions by element.
# The original CIAAW masses stay in the job and may be different even for H-1.
MASSES = {
    "H": {"H-1": 1.00782503223, "H-2": 2.01410177812},
    "C": {"C-12": 12.0, "C-13": 13.00335483507},
    "N": {"N-14": 14.00307400443, "N-15": 15.00010889888},
    "O": {"O-16": 15.99491461957, "O-17": 16.99913175650, "O-18": 17.99915961286},
    "Li": {"Li-6": 6.0151228874, "Li-7": 7.0160034366},
}
KIND = "xtb-isotopes"
INVALID = "请核对方案、频率运行号和原子序号，只能选择表内同位素，不接受自填质量、文件或其他字段。"
MAX_BYTES = 8192
WARNINGS = [
    "原质量为 CIAAW 2024 简表标准原子量。A、B 都从原质量独立替换，未列出的原子不变。",
    "固定气相几何和电子近似，各组各自去平移、转动并排序。相同编号或相邻波数不保证是同一振动。",
    "负值表示虚频。低频、步长敏感或近简并的模式应连同残余力、位移方向和邻近模式一起复核。",
    "仅比较谐振波数，未计算强度、实验谱、非谐效应、反应速率或机理。",
]


class Source(RelaxStructure):
    updated_at: str = Field(min_length=1, max_length=64)


class Change(Payload):
    atom: int = Field(ge=1, le=32)
    isotope: str = Field(min_length=3, max_length=5)


class Comparison(Source):
    source_sha256: str = Field(pattern="^[a-f0-9]{64}$")
    a: list[Change] = Field(max_length=32)
    b: list[Change] = Field(min_length=1, max_length=32)


class Detail(Comparison):
    preview_id: str = Field(pattern="^[a-zA-Z0-9_-]{32}$")
    side: Literal["a", "b"]
    mode_index: int = Field(ge=1, le=91)


_REQUESTS = {"source": Source, "compare": Comparison, "mode": Detail, "download": Detail}
ACTIONS = tuple(f"/xtb/isotopes/{key}" for key in _REQUESTS)


@dataclass(frozen=True)
class Group:
    view: dict
    data: _frequency_data.Verified
    proof: dict


@dataclass(frozen=True)
class SourceData:
    view: dict
    baseline: Group
    rebuilt: dict


def _group(data, proof, changes):
    modes = []
    for row, direction in zip(data.row["modes"], data.directions, strict=True):
        nearby = [
            m["index"]
            for m in data.row["modes"]
            if m["index"] != row["index"] and abs(m["frequency_cm1"] - row["frequency_cm1"]) <= 5
        ]
        modes.append(dict(row, displacements=direction.tolist(), nearby=nearby))
    view = {
        "substitutions": [change.model_dump() for change in changes],
        "masses_amu": data.row["masses_amu"],
        "center_of_mass_angstrom": proof["projection"]["center_of_mass_angstrom"],
        "modes": modes,
        "negative_count": sum(m["frequency_cm1"] < 0 for m in modes),
        "low_count": sum(abs(m["frequency_cm1"]) < 100 for m in modes),
        "uncertain_count": sum(m["uncertain"] for m in modes),
    }
    return Group(view, data, proof)


def _source(store, p, query):
    """Re-read both runs, validate the archive, then use only the reconstructed Hessians."""
    plan = workflow.same_plan(p, query)
    if p["updated_at"] != query.updated_at:
        raise Conflict("项目已更新，请重新打开频率结果。")
    try:
        row, digest = geometry_source._lookup(p, query.run_id, frequencies.ENGINE, plan)
        origin = row["source_run_id"]
        _, parent = geometry_source._lookup(p, origin, "xtb-relax", plan)
        for f in p["files"]:
            if f.get("run_id") in (query.run_id, origin) and not 0 <= f["size"] <= MAX_LOG:
                raise ValueError
        record = frequencies.verified_evidence(store, p, query)
        task, raw, version = record.task, record.result, record.version
        if version not in schema_versions(5):
            raise ValueError
        if version in schema_versions(53):
            (event,) = [e for e in p["events"] if e.get("run_id") == query.run_id]
            if event.get("source_digest") != digest:
                raise ValueError
        data = _frequency_data.check(p, task.plan, task.view["xyz"], raw)
        if not any(el in MASSES for el in data.elements):
            raise Conflict("当前支持 H、C、N、O 和 Li 的同位素。此结构没有可替换原子。")
        baseline = _group(data, record.saved, [])
        view = {
            **{
                key: raw[key]
                for key in (
                    "system_id",
                    "charge",
                    "multiplicity",
                    "atom_count",
                    "method",
                    "basis",
                    "steps_angstrom",
                    "max_force_eh_bohr",
                    "force_threshold_eh_bohr",
                    "electronic_temperature_k",
                    "evaluations",
                    "linear",
                    "rigid_modes",
                    "masses_amu",
                    "geometry_sha256",
                    "hessian_sha256",
                    "input_sha256",
                    "output_sha256",
                )
            },
            "plan_id": plan["id"],
            "run_id": query.run_id,
            "updated_at": query.updated_at,
            "project_id": p["id"],
            "version": __version__,
            "source_version": version,
            "source_run_id": origin,
            "source_precision": task.view["source_precision"],
            "tblite_version": raw["versions"]["tblite"],
            "xyz": data.xyz,
            "elements": data.elements,
            "mode_count": len(raw["modes"]),
            "baseline": baseline.view,
            "warnings": WARNINGS,
            "isotopes": {
                el: [{"isotope": k, "mass_amu": v} for k, v in choices.items()]
                for el, choices in MASSES.items()
            },
        }
        view["source_sha256"] = geometry_source.fingerprint([digest, parent, view])
        return SourceData(view, baseline, record.rebuilt)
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
        raise Conflict("原松弛、双步长梯度、力常数或振型未通过复核，请核对完整的本机项目。") from exc


def _variant(source, changes):
    if not changes:
        # Keep the actual saved orientation in degenerate spaces, even on another platform.
        return source.baseline
    data = source.baseline.data
    masses = data.row["masses_amu"].copy()
    last = 0
    for change in changes:
        if not last < change.atom <= len(masses):
            raise ValueError("替换编号须在本体系内按升序排列，每组每个原子只能指定一次。")
        last = change.atom
        element = data.elements[last - 1]
        if change.isotope not in MASSES.get(element, {}):
            raise ValueError(f"第 {last} 号原子是 {element}，请为它选择对应的表内同位素。")
        masses[last - 1] = MASSES[element][change.isotope]
    hessians = [s["raw_hessian_eh_bohr2"] for s in source.rebuilt["stencils"]]
    try:
        modes, proof = _harmonic.solve(data.coords, masses, hessians, "CIAAW 2024 + NIST")
        if proof["projection"]["rigid_modes"] != data.row["rigid_modes"]:
            raise ValueError
        return _group(data.with_masses(masses, modes), proof, changes)
    except (ArithmeticError, ValueError, np.linalg.LinAlgError) as exc:
        raise Conflict("替换后线性判别、质量投影或两套振型未通过数值复核，不能比较。") from exc


def register(app, route, store, jobs, previews):
    def handle(pid, action, query):
        with jobs.writing(pid) as p:
            source = _source(store, p, query)
            if action == "source":
                return source.view
            if query.source_sha256 != source.view["source_sha256"]:
                raise Conflict("该选择与当前频率原件不符，请重新打开。")
            if query.a == query.b:
                raise ValueError("A、B 质量组成相同，请至少改变一处。")
            groups = {"a": _variant(source, query.a), "b": _variant(source, query.b)}
            view = {**source.view, **{key: g.view for key, g in groups.items()}}
            proof = {"sha256": geometry_source.fingerprint(view)}
            if action == "compare":
                scope = (KIND, pid, query.run_id)
                previews.discard_scope(scope)
                ticket = previews.issue(KIND, p, proof, scope=scope)
                return dict(view, preview_id=ticket["preview_id"], expires_in=previews.TTL)
            previews.verify(KIND, p, proof, query.preview_id)
            if query.mode_index > view["mode_count"]:
                raise ValueError("请按本组实际模式数选择振型。")
            return isotope_export.detail(source, groups, query, download=action == "download")

    def endpoint(action, model):
        async def respond(pid: str, request: Request):
            body = await request.body()
            try:
                if len(body) > MAX_BYTES:
                    raise ValueError
                query = model.model_validate(decode(body.decode()))
            except (ValueError, TypeError, RecursionError, OverflowError):
                raise ValueError(INVALID) from None
            return await run_in_threadpool(handle, pid, action, query)

        return respond

    for path, (action, model) in zip(ACTIONS, _REQUESTS.items(), strict=True):
        app.post(route + path)(endpoint(action, model))
