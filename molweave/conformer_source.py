"""Recover one ordered selection of audited MMFF94s representatives, without sampling."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Annotated, Literal

from pydantic import Field, model_validator

from . import compute, geometry_source, workflow
from .ensemble import _conformers, _sample
from .geometry_source import fingerprint
from .models import Payload
from .storage import Conflict

SCOPE = "conformer-pbe0"
INVALID = "请在同一条 RDKit 运行中选择 1–4 个不同代表序号。请勿提交坐标、文件、脚本或其他字段。"
SOURCE = "所选代表缺少可复核的 RDKit 来源或文件已变化。请检查原件，必要时重新授权构象筛查。"
LIMITS = "PBE0 复算仅支持 H、C、N、O、F 组成的中性闭壳有机单分子，需含 C 和 H，最多 24 原子、12 个重原子、80 个电子。"
SECONDS = 300
SETTINGS = {
    "method": "PBE0",
    "basis": "def2-SVP",
    "grid_level": 3,
    "conv_tol": 1e-10,
    "max_cycle": 80,
    "charge": 0,
    "multiplicity": 1,
    "seconds_per_frame": SECONDS,
}
RATIONALE = (
    "用相同气相几何比较两种模型。PBE0 引入 25% 精确交换，适合给力场筛过的构象做独立电子能复算。"
    "def2-SVP 是带极化函数的双 ζ 基组，兼顾方向性响应和计算成本。"
)
REFERENCES = [
    "PBE0 · Adamo 与 Barone (1999) · DOI 10.1063/1.478522",
    "def2 基组 · Weigend 与 Ahlrichs (2005) · DOI 10.1039/B508541A",
    "PySCF 方法文档 https://pyscf.org/user/dft.html 和 https://pyscf.org/user/gto.html",
]
NOTES = [
    "只用该轮保存的含氢代表坐标。固定几何气相 RKS 单点，不优化，不计算振动或热修正。",
    "无额外色散修正，无弥散函数。折叠构象可能受色散、基组和积分网格影响，细小能差和次序需复核。",
    "只在本次选集内分别比较 MMFF94s 势能和 PBE0 电子能。不可跨模型相减，不能证明全局最低、热布居、能垒或自由能。",
    "下列原始方法资料仅供查阅，不计入近年或分区证据。",
]


class Choice(Payload):
    plan_id: Literal["rdkit-conformers"]
    source_run_id: str = Field(pattern="^[a-f0-9]{12}$")
    ranks: list[Annotated[int, Field(ge=1, le=_sample.COUNT)]] = Field(min_length=1, max_length=4)

    @model_validator(mode="after")
    def distinct(self):
        if len(set(self.ranks)) != len(self.ranks):
            raise ValueError(INVALID)
        return self


@dataclass(frozen=True)
class Prepared:
    plan: dict
    source_digest: str
    frames: list[dict]
    view: dict

    def inputs(self):
        data = {}
        for frame in self.view["frames"]:
            base = f"frames/{frame['position']:02}/"
            data[base + "geometry.xyz"] = frame["xyz"].encode()
            data[base + "input.json"] = frame["input_json"].encode()
        return data


def _molecule(p, plan):
    _, mol, elements, _ = _conformers._validate(p, plan)
    valence = {"H": 1, "C": 4, "N": 3, "O": 2, "F": 1}
    heavy = len(elements) - elements.count("H")
    electrons = sum(atom.GetAtomicNum() for atom in mol.GetAtoms())
    if (
        not {"C", "H"}.issubset(elements)
        or len(elements) > 24
        or heavy > 12
        or electrons > 80
        or electrons % 2
        or any(
            atom.GetSymbol() not in valence
            or atom.GetTotalValence() != valence[atom.GetSymbol()]
            or atom.GetNumImplicitHs()
            or atom.GetFormalCharge()
            or atom.GetNumRadicalElectrons()
            or atom.GetIsotope()
            for atom in mol.GetAtoms()
        )
    ):
        raise ValueError(LIMITS)
    return {"atom_count": len(elements), "heavy_atom_count": heavy, "electrons": electrons}


def _recover(store, p, plan, query):
    rid = query.source_run_id
    records = [r for r in p["results"] if r.get("run_id") == rid]
    events = [e for e in p["events"] if e.get("run_id") == rid]
    if len(records) != 1 or len(events) != 1:
        raise Conflict(SOURCE)
    record, event = records[0], events[0]
    version = record["parameters"]["rdkit_version"]
    if not (
        isinstance(version, str)
        and re.fullmatch(r"20[0-9]{2}\.\d{1,2}\.\d{1,3}", version, re.ASCII)
        and event.get("source_digest") == geometry_source.source_digest(p, record)
        and record.get("engine") == "rdkit"
        and type(record.get("representative_count")) is int
        and record["parameters"]["requested"] == _sample.COUNT
        and record["parameters"]["seed"] == _sample.SEED
    ):
        raise Conflict(SOURCE)
    if max(query.ranks) > record["representative_count"]:
        raise ValueError(INVALID)
    originals = [
        geometry_source.recover(store, p, _Rank(plan_id=plan["id"], source_run_id=rid, rank=rank))
        for rank in query.ranks
    ]
    if len({f.geometry["rdkit_id"] for f in originals}) != len(originals) or len(
        {tuple(f.xyz.splitlines()[2:]) for f in originals}
    ) != len(originals):
        raise Conflict(SOURCE)
    return originals, version


@dataclass(frozen=True)
class _Rank:
    plan_id: str
    source_run_id: str
    rank: int
    source: str = "rdkit"


@dataclass(frozen=True)
class Selection:
    plan: dict
    size: dict
    version: str
    originals: list
    frames: list[dict]

    @property
    def source_digest(self):
        return self.originals[0].fingerprint


def representatives(store, p, query: Choice):
    """Bind both exchange and local calculations to exactly the same archived representatives."""
    plan = workflow.same_plan(p, query)
    try:
        size = _molecule(p, plan)
        originals, version = _recover(store, p, plan, query)
    except (TypeError, AttributeError, KeyError, IndexError, ArithmeticError, RuntimeError) as exc:
        raise Conflict(SOURCE) from exc
    frames = []
    for pos, original in enumerate(originals, 1):
        g = original.geometry
        frame = {
            "position": pos,
            "rank": g["rank"],
            "rdkit_id": g["rdkit_id"],
            "source_run_id": g["source_run_id"],
            "xyz": original.xyz,
            "xyz_sha256": g["xyz_sha256"],
        }
        frames.append(frame)
    return Selection(plan, size, version, originals, frames)


def prepare(store, p, query: Choice):
    source = representatives(store, p, query)
    plan, frames = source.plan, source.frames
    previews = []
    for original, frame in zip(source.originals, frames, strict=True):
        body = compute.conformer_pbe0_input(p, plan, frame)
        previews.append(
            dict(frame, mmff_kcal_mol=original.geometry["energy"], input_json=body.decode("utf-8"))
        )
    first = source.originals[0].geometry
    notes = []
    if first["partial"]:
        notes.append("原 RDKit 筛查有未成功样本。本批只用原表中已收敛且通过检查的代表。")
    if len(frames) == 1:
        notes.append("仅一帧，输出绝对值，不计算相对能或排序。")
    view = {
        **query.model_dump(),
        **source.size,
        **SETTINGS,
        "recorded_at": first["recorded_at"],
        "rdkit_version": source.version,
        "representative_count": first["representative_count"],
        "partial": first["partial"],
        "timeout_seconds": len(frames) * SECONDS,
        "frames": previews,
        "rationale": RATIONALE,
        "references": REFERENCES,
        "warnings": notes + NOTES,
    }
    return Prepared(plan, source.source_digest, frames, view)


def proposal(store, p, query):
    prepared = prepare(store, p, query)
    cap = compute.capabilities()["pyscf"]
    target = None
    if cap["available"]:
        try:
            from .compute._process import executable

            exe = executable("pyscf")
            stat = exe.stat()
            target = [str(exe), stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns]
        except (RuntimeError, OSError) as exc:
            raise Conflict("PySCF 解释器配置正在变更，请重新预览。") from exc
    detail = (
        "已指定本地解释器，授权后才验证 PySCF 2.15.0。每帧单线程串行，任一帧失败即停止。"
        if target
        else "未指定可用的本机 PySCF 2.15.0 解释器。仍可核对并下载输入，配置 MOLWEAVE_PYSCF_PYTHON 后请重启。"
    )
    view = dict(prepared.view, available=bool(target), detail=detail)
    binding = fingerprint([prepared.source_digest, view, target, p["updated_at"]])
    return prepared, view, {"binding": binding}
