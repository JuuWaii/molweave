"""Verify the signed frequencies and the Cartesian mode basis before any export."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass

import numpy as np

from ._batch import _PLAN, frame_text, validate_positions
from ._common import selected_structure
from ._comparison import _number, _vectors
from ._relaxation import _digest, _identity, _integer, _positions

ENGINE = "xtb-frequencies"
# The central gradient is checked independently of the parent relaxation's stopping rule.
FORCE_LIMIT = 0.0005
STEPS = [0.005, 0.010]
AMPLITUDE = 0.1
FAILURES = {
    "electronic_failure": "电子计算未完成",
    "force_limit": "中心几何受力未通过阈值",
    "timeout": "达到运行时限",
    "failed": "计算或数值核查失败",
}
FIELDS = (
    "engine",
    "system_id",
    "method",
    "basis",
    "charge",
    "multiplicity",
    "atom_count",
    "status",
    "termination",
    "electronic_converged",
    "geometry_sha256",
    "evaluations",
    "max_evaluations",
    "steps_angstrom",
    "energy_eh",
    "max_force_eh_bohr",
    "linear",
    "rigid_modes",
    "masses_amu",
    "input_sha256",
    "output_sha256",
)


def _rigid_basis(coords, masses):
    """Return normalized translations and rotations in mass-weighted coordinates."""
    root = np.sqrt(masses)[:, None]
    eye = np.eye(3)
    translations = (root * eye[:, None, :]).reshape(3, -1)
    centered = coords - np.average(coords, weights=masses, axis=0)
    rotations = (root * np.cross(eye[:, None, :], centered)).reshape(3, -1)
    try:
        _, s, v = np.linalg.svd(rotations, full_matrices=False)
    except np.linalg.LinAlgError as exc:
        raise ValueError("振型刚体分量分解未收敛。") from exc
    if not s[0] or 1e-7 < s[-1] / s[0] < 1e-3:
        raise ValueError("近线性几何的刚体自由度无法可靠确定。")
    rank = 2 if s[-1] / s[0] <= 1e-7 else 3
    return np.vstack([translations / np.sqrt(masses.sum()), v[:rank]])


def _mode_rows(modes, n, rigid, masses):
    if not isinstance(modes, list) or len(modes) != 3 * n - len(rigid):
        raise ValueError("振型数量与投影后的振动自由度不符。")
    rows, vectors = [], []
    prev, other = -math.inf, -math.inf
    for i, m in enumerate(modes, 1):
        if not isinstance(m, dict) or not _integer(m.get("index"), i, i):
            raise ValueError("振型须按从 1 开始的原始连续编号排列。")
        f, g, delta = (m.get(k) for k in ("frequency_cm1", "check_frequency_cm1", "delta_cm1"))
        if (
            not all(_number(v) for v in (f, g, delta))
            or f < prev
            or g < other
            or delta < 0
            or not math.isclose(delta, abs(f - g), abs_tol=1e-9, rel_tol=1e-10)
            or not _vectors(m.get("displacements"), n)
        ):
            raise ValueError(f"模式 {i} 的主频、对照、步长差或笛卡尔分量不一致。")
        uncertain = min(abs(f), abs(g)) < 100 or f * g <= 0 or abs(f - g) > max(5.0, 0.01 * abs(f))
        if m.get("uncertain") is not uncertain:
            raise ValueError(f"模式 {i} 的低频或数值敏感性提示与记录不符。")
        rows.append(
            {
                k: m[k]
                for k in ("index", "frequency_cm1", "check_frequency_cm1", "delta_cm1", "uncertain")
            }
        )
        vectors.append(m["displacements"])
        prev, other = f, g

    directions = np.array(vectors, dtype=float)
    peak = np.linalg.norm(directions, axis=2).max(axis=1)
    if not np.allclose(peak, 1, atol=1e-10, rtol=0):
        raise ValueError("每个笛卡尔振型的最大原子矢量模长应为 1。")
    if np.max(abs(np.average(directions, axis=1, weights=masses))) > 1e-10:
        raise ValueError("振型会造成质心平移，请复核坐标顺序与质量。")
    weighted = (directions * np.sqrt(masses)[None, :, None]).reshape(len(rows), -1)
    weighted /= np.linalg.norm(weighted, axis=1, keepdims=True)
    if (
        np.max(abs(weighted @ rigid.T)) > 1e-8
        or np.max(abs(weighted @ weighted.T - np.eye(len(rows)))) > 1e-7
    ):
        raise ValueError("振型含刚体平移、转动或不满足质量加权正交条件。")
    return rows, directions


@dataclass
class Verified:
    row: dict
    elements: list[str]
    coords: np.ndarray
    directions: np.ndarray | None
    xyz: str

    def select(self, index):
        if self.directions is None or not _integer(index, 1, len(self.row["modes"])):
            raise ValueError("请从核验成功的完整结果中选择从 1 开始的振型编号。")
        return self.row["modes"][index - 1], self.directions[index - 1]

    def frame(self, direction, fraction):
        if not fraction:
            return self.xyz
        shifted = self.coords + (AMPLITUDE * fraction) * direction
        validate_positions(shifted, 1)
        return frame_text(self.elements, shifted, self.row["charge"])

    def with_masses(self, masses, modes):
        """Check every Cartesian mode in a derived mass metric before plotting it."""
        m = np.asarray(masses, dtype=float)
        rigid = _rigid_basis(self.coords, m)
        if len(rigid) != self.row["rigid_modes"]:
            raise ValueError("更换质量后线性判别不稳定，无法比较。")
        rows, vectors = _mode_rows(modes, len(m), rigid, m)
        row = dict(self.row, masses_amu=masses, modes=rows)
        return Verified(row, self.elements, self.coords, vectors, self.xyz)


def _provenance(project, plan, xyz, r):
    from ..chemistry import frequency_xtb_plan

    expected = frequency_xtb_plan(project)
    for p in (plan, expected):
        if (
            not isinstance(p, dict)
            or p.get("ready") is not True
            or any(p.get(k) != v for k, v in dict(_PLAN, id=ENGINE, task=ENGINE).items())
        ):
            raise ValueError("请使用核准的 GFN2-xTB 气相谐振频率子方案。")
    s, st, elements = selected_structure(
        project, {"id": project["selected_plan_id"], "system_ids": ["s1"]}, "s1"
    )
    n = len(elements)
    charge = s["charge"]
    if (
        not 2 <= n <= 32
        or not _integer(charge, -6, 6)
        or not _integer(st.get("charge"), charge, charge)
        or not _integer(st.get("multiplicity"), 1, 1)
        or not _identity(r, ENGINE, n, charge)
    ):
        raise ValueError("频率核验仅接受同一电子态、2–32 原子的非周期气相单重态体系。")
    coords = _positions(xyz, elements, charge, 0)
    if (
        r.get("geometry_sha256") != _digest(xyz)
        or r.get("steps_angstrom") != STEPS
        or not _integer(r.get("max_evaluations"), 12 * n + 1, 12 * n + 1)
        or not _integer(r.get("evaluations"), 0, 12 * n + 1)
        or r.get("medium", "gas") != "gas"
        or r.get("electronic_temperature_k", 300) != 300
        or r.get("force_threshold_eh_bohr", FORCE_LIMIT) != FORCE_LIMIT
    ):
        raise ValueError("频率计算的来源几何、介质、两组步长或评估预算不一致。")
    return elements, coords


def check(project, plan, xyz, result):
    from ..compute import XTB_MASSES_AMU

    elements, coords = _provenance(project, plan, xyz, result)
    n = len(elements)
    success = result.get("status") == "success"
    warnings = result.get("warnings")
    term = result.get("termination")
    if (
        result.get("status") not in ("success", "failed")
        or not isinstance(term, str)
        or (term != "completed" if success else term not in FAILURES)
        or not isinstance(warnings, list)
        or not all(isinstance(w, str) for w in warnings)
    ):
        raise ValueError("频率终止状态或诊断记录不符。")
    row = {k: result.get(k) for k in FIELDS}
    row.update(steps_angstrom=STEPS.copy(), warnings=warnings.copy(), modes=[])
    for k in ("input_sha256", "output_sha256"):
        if (success or row[k] is not None) and (
            not isinstance(row[k], str) or not re.fullmatch("[a-f0-9]{64}", row[k])
        ):
            raise ValueError("频率输入或输出缺少有效的文件摘要。")
    force = row["max_force_eh_bohr"]
    if (
        (force is not None and (not _number(force) or force < 0))
        or (row["energy_eh"] is not None and not _number(row["energy_eh"]))
        or (row["electronic_converged"] is not None and type(row["electronic_converged"]) is not bool)
    ):
        raise ValueError("频率核验的能量、最大原子力或电子状态异常。")
    masses = row["masses_amu"]
    if success or masses is not None:
        if (
            not isinstance(masses, list)
            or len(masses) != n
            or not all(_number(v) and v > 0 for v in masses)
            or masses != [XTB_MASSES_AMU.get(el) for el in elements]
        ):
            raise ValueError("元素对应的质量数组不完整。")
        row["masses_amu"] = masses.copy()
    if not success:
        if result.get("modes") != []:
            raise ValueError("频率计算失败，不能导出未完成的振型集合。")
        row.update(linear=None, rigid_modes=None)
        return Verified(row, elements, coords, None, xyz)
    if (
        row["electronic_converged"] is not True
        or row["evaluations"] != 12 * n + 1
        or row["energy_eh"] is None
        or force is None
        or force > FORCE_LIMIT
    ):
        raise ValueError("频率核验缺少完整评估、中心能量或满足阈值的最大原子力。")
    mass_array = np.asarray(masses, dtype=float)
    rigid = _rigid_basis(coords, mass_array)
    if row["linear"] is not (len(rigid) == 5) or not _integer(
        row["rigid_modes"], len(rigid), len(rigid)
    ):
        raise ValueError("线性标志或平移转动自由度与实际几何不一致。")
    row["modes"], directions = _mode_rows(result.get("modes"), n, rigid, mass_array)
    return Verified(row, elements, coords, directions, xyz)
