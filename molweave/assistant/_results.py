"""Project-local result admission and reconstruction. Never serialize a result wholesale."""

from __future__ import annotations

import hashlib
import math
import re
from typing import NamedTuple

from .. import chemistry, ensemble
from ..compute import XTB_MASSES_AMU
from ..compute._common import EH_KJ, ELEMENTS

ALPB = "xtb-alpb"
_LEVELS = {
    "xtb-gfn2": ("GFN2-xTB", "内置参数化原子轨道"),
    "hf-sto3g": ("HF", "STO-3G"),
    "pbe0-svp": ("PBE0", "def2-SVP"),
    "rdkit-conformers": ("ETKDGv3 + MMFF94s", "分子力场，无轨道基组"),
}
_INVALID = "结果字段缺失、数值无效或与当前方案、体系不一致，无法生成可信的解读摘要。"
_FIXED = "气相固定几何单点，未进行几何优化、频率或热力学校正。不能据此认定平衡结构或自由能。"
_XTB = "GFN2-xTB 半经验初筛。力为能量梯度的负值，单个总能不足以求结合能。"
_RD = "RDKit 仅提供候选构象。所列能量与力来自 GFN2-xTB 复算，不能与原力场势能混排。"
_ALPB_LIMITS = (
    "两项单点的构型、总电荷和自旋多重度相同。差值方向为 ALPB 单点总能减气相单点总能，保留正负号。",
    "采用 gsolv 约定，介质效应已计入 ALPB 总能。未在介质中优化构型或进行振动分析。",
    "两次计算保持同一取向。模型可能存在取向依赖，不应把末位差异解释为物理效应。",
    "此模型差值不能直接给出实验溶剂化自由能、溶解度、结合能或反应机理。",
)
_DISTANCE_LIMITS = (
    "气相刚性距离采样，沿固定方向平移，保持各自的内部几何与相对取向。各点独立计算，未松弛。",
    "相对电子能以本批最低采样能为零。跨度是最高与最低采样能之差。端点标记包括并列。",
    "所列力为全批最大原子力模长，沿采样方向的分力须另算。未提供逐点曲线，不能推断能量趋势。",
    "有限离散点不能确定平衡距离、极小值、过渡态、势垒或反应机理。未计算结合能、自由能或速率。",
)
_RELEASED = "起始构型选自刚性距离采样。进入松弛时已解除刚性条件，不能据此认定原采样路径的平衡距离。"


class _Limits(NamedTuple):
    accuracy: float
    force: float
    atoms: int
    steps: int


_PROFILES = {
    "standard": _Limits(0.1, 0.0005, 96, 120),
    "tight": _Limits(0.0001, 0.00001, 32, 240),
}
_CENTER_FORCE = 0.0005  # Independent of the source relaxation.
FREQUENCIES = "xtb-frequencies"
_FREQ_LIMITS = (
    "气相谐振近似。用解析梯度的中心差分估计 Hessian，质量加权后投影平移、转动。",
    "主频率小于零计为负曲率，绝对值小于 100 cm⁻¹ 计为低频，二者可重叠。小虚频须复核。",
    "两种步长仅按排序位置对照，简并或换序时可能对应不同模式。敏感标记不是统计置信区间。",
    "残余力达标和负曲率计数都不能确证极小值、过渡态或反应路径。本摘要不包含热力学量、速率或光谱强度。",
)
_RELAX_LIMITS = (
    "实验性气相局部松弛。SCC 只检查电子自洽，几何判据另检查最大原子力向量的模长。",
    "本次未算振动频率，尚未验证局部极小值。可在同一理论水平下复核振动模式及虚频。",
    "起止总能差仅描述这次松弛，不能由此推断自由能、稳定性、全局最低点或反应路径。",
)


class _Ineligible(ValueError):
    """Safe for the client. Never expose malformed project values in exceptions."""


def _check(condition):
    if not condition:
        raise _Ineligible(_INVALID)


def _number(x, *, minimum=-1e8):
    _check(type(x) in (int, float) and minimum <= x < 1e8 and math.isfinite(x))
    return x


def _integer(x, low, high):
    _check(type(x) is int and low <= x <= high)
    return x


def _matches(x, expected):
    _check(math.isclose(_number(x), expected, rel_tol=1e-9, abs_tol=1e-8))
    return x


def _one(project, run_id):
    rows = [r for r in project["results"] if r.get("run_id") == run_id]
    if not isinstance(run_id, str) or not run_id.strip() or len(rows) != 1:
        raise _Ineligible("请在当前项目中明确选择一次仅含一条完整结果的计算。")
    row = rows[0]
    _check(
        row.get("plan_id") == project["selected_plan_id"]
        and row.get("source") == row.get("engine")
        and not row.get("comparison")
        and not row.get("association")
        and row.get("system_id") == "s1"
    )
    return row


def _xtb(row, out):
    n = out["atom_count"]
    _check(row["converged"] is True and row["medium"] == "gas")
    _check(_number(row["electronic_temperature_k"]) == 300)
    forces = row["force_vectors_au"]
    gradients = row["gradient_eh_bohr"]
    _check(all(isinstance(v, list) and len(v) == n for v in (forces, gradients)))
    norms = []
    for vector, gradient in zip(forces, gradients, strict=True):
        _check(all(isinstance(v, list) and len(v) == 3 for v in (vector, gradient)))
        _check(all(_number(f) == -_number(g) for f, g in zip(vector, gradient, strict=True)))
        norms.append(math.hypot(*vector))
    if "scf_history_eh" in row:
        history = row["scf_history_eh"]
        _check(isinstance(history, list) and len(history) > 0)
        _integer(row["scf_steps"], len(history), len(history))
        _check(abs(_number(history[-1]) - _number(row["energy_eh"])) <= 1e-8)
    peak = _integer(row["max_force_atom"], 1, n)
    _check(norms[peak - 1] == max(norms))
    force = _matches(_number(row["max_force_eh_bohr"], minimum=0), max(norms))
    rms = math.sqrt(math.fsum(v * v for v in norms) / (3 * n))
    _matches(_number(row["rms_gradient_eh_bohr"], minimum=0), rms)
    out.update(
        converged=True,
        energy_eh=_number(row["energy_eh"]),
        electronic_temperature_k=300,
        max_force_atom=peak,
        max_force_eh_bohr=force,
        rms_gradient_eh_bohr=row["rms_gradient_eh_bohr"],
    )
    out["units"].update(
        max_force_eh_bohr="Eh/bohr", rms_gradient_eh_bohr="Eh/bohr", electronic_temperature_k="K"
    )
    out["limitations"].extend([_XTB, "电子温度只用于电子占据处理，不能当作体系温度或热力学采样。"])


def _representatives(project, run_id, out):
    parent = _one(project, run_id)
    _check(parent["engine"] == "rdkit" and parent["status"] in ("success", "partial"))
    if parent["status"] == "partial":
        out["limitations"].append("原 RDKit 采样仅部分完成，复算限于实际保留并选中的代表。")
    count = parent.get("representative_count")
    if count is None:
        # 0.2 records use this fixed label. No label or value-list text is transmitted.
        (count,) = (v["value"] for v in parent["values"] if v.get("label") == "代表构象数")
    return _integer(count, 2, 24)


def _batch(project, row, out):
    n = _integer(row["frame_count"], 2, 8)
    frames = row["frames"]
    _check(
        row["complete"] is True
        and _integer(row["success_count"], n, n) == n
        and isinstance(frames, list)
        and len(frames) == n
        and n * out["atom_count"] <= 1024
        and row["calculation_plan_id"] == "xtb-gfn2"
    )
    rdkit = project["selected_plan_id"] == "rdkit-conformers"
    source = row["batch_source"]
    _check(source == "rdkit" if rdkit else source in ("distance", "xyz", "trajectory"))
    distance = source == "distance"
    trajectory = source == "trajectory"
    _check(trajectory == ("selected_measurements" in row))
    if not distance:
        # Never admit a relabelled scan to the more permissive XYZ message format.
        _check(
            not any(k in row for k in ("scan", "initial_distance_angstrom", "distances_angstrom"))
            and all("distance_angstrom" not in f for f in frames)
        )
    if rdkit:
        limit = _representatives(project, row["source_run_id"], out)
        out["limitations"].append(_RD)
    elif trajectory:
        parent = _one(project, row["source_run_id"])
        _check(parent["engine"] == "trajectory" and parent["status"] == "success")
        limit = _integer(row["available_count"], n, 2000)
        (count,) = [v["value"] for v in parent["values"] if v["label"] == "帧数"]
        _integer(count, limit, limit)
        _check(len(row["indices"]) == n and limit * out["atom_count"] <= 250000)
    else:
        _check(not row.get("source_run_id"))
        limit = n
    rows = []
    seen = set()
    for i, frame in enumerate(frames, 1):
        _check(frame["status"] == "success")
        _integer(frame["frame_index"], i, i)
        original = _integer(frame["source_index"], 1, limit)
        _check(original not in seen and (rdkit or trajectory or original == i))
        if trajectory:
            _integer(row["indices"][i - 1], original, original)
        seen.add(original)
        rows.append(
            {
                "frame_index": i,
                "source_index": original,
                "status": "success",
                "energy_eh": _number(frame["energy_eh"]),
                "relative_kj_mol": _number(frame["relative_kj_mol"], minimum=0),
                "max_force_eh_bohr": _number(frame["max_force_eh_bohr"], minimum=0),
            }
        )
    low = _integer(row["lowest_frame"], 1, n)
    minimum = min(f["energy_eh"] for f in rows)
    _check(rows[low - 1]["energy_eh"] == minimum)
    for frame in rows:
        expected = (frame["energy_eh"] - minimum) * EH_KJ
        _check(math.isclose(frame["relative_kj_mol"], expected, rel_tol=1e-7, abs_tol=1e-6))
    spread = _number(row["spread_kj_mol"], minimum=0)
    _matches(spread, max(f["relative_kj_mol"] for f in rows))
    if distance:
        return _distance(project, row)
    if trajectory:
        return trajectory_payload(
            {
                "frame_count": n,
                "spread_kj_mol": spread,
                "max_force_eh_bohr": max(f["max_force_eh_bohr"] for f in rows),
            }
        )
    out.update(
        batch_source=source,
        frame_count=n,
        success_count=n,
        complete=True,
        lowest_frame=low,
        spread_kj_mol=spread,
        frames=rows,
    )
    out["units"].update(max_force_eh_bohr="Eh/bohr", relative_kj_mol="kJ/mol", spread_kj_mol="kJ/mol")
    out["limitations"].extend(
        [
            _XTB,
            "仅比较同组成、同电荷及同电子态的本批次输入。最低帧不代表全局最低点，相对能不能给出热力学布居。",
            "接近或并列时须复核排序，帧序号与来源序号均从 1 起算。",
        ]
    )
    return out


def trajectory_payload(data):
    """Keep raw frames, provenance, atom measurements and individual energies local."""
    return {
        "engine": "xtb-batch",
        "batch_source": "trajectory",
        "method": _LEVELS["xtb-gfn2"][0],
        "basis": _LEVELS["xtb-gfn2"][1],
        "medium": "gas",
        "geometry": "fixed",
        "status": "success",
        "complete": True,
        "frame_count": _integer(data["frame_count"], 2, 8),
        "spread_kj_mol": _number(data["spread_kj_mol"], minimum=0),
        "max_force_eh_bohr": _number(data["max_force_eh_bohr"], minimum=0),
        "units": {"spread_kj_mol": "kJ/mol", "max_force_eh_bohr": "Eh/bohr"},
        "limitations": [
            "仅比较所选原始帧在相同组成与电子态下的气相固定几何单点。",
            "最大原子力按各原子的力矢量模长取全批最大值。",
            "不含优化或热力学校正，不能推断时间演化、结合自由能、布居或反应机理。",
        ],
    }


def _distance(project, row):
    """Rebuild the rigid inputs locally. Only the service can replay the raw solver files."""
    n = _integer(row["frame_count"], 3, 8)
    _check(row["source_run_id"] is None and project["selected_plan_id"] == "xtb-gfn2")
    plan = chemistry.distance_xtb_plan(project)
    _check(
        plan["ready"] is True
        and plan["batch_source"] == "distance"
        and plan["id"] == row["calculation_plan_id"]
        and (plan["method"], plan["basis"]) == _LEVELS["xtb-gfn2"]
        and plan["system_ids"] == ["s1"]
    )
    info = ensemble.prepare_distance_frames(project, scan=row["scan"])
    indices = row["indices"]
    distances = row["distances_angstrom"]
    _check(
        n == info["frame_count"] == info["available_count"]
        and row["atom_count"] == info["atom_count"]
        and isinstance(indices, list)
        and all(type(i) is int for i in indices)
        and indices == info["indices"] == list(range(1, n + 1))
        and isinstance(distances, list)
        and len(distances) == n
        and _number(row["initial_distance_angstrom"]) == info["initial_distance_angstrom"]
    )
    paths = ["input/snapshot.json", "input/frames.xyz", "input/original.xyz", "records/frames.json"]
    for i in indices:
        paths.extend(
            f"output/s1-xtb-f{i:02d}{suffix}"
            for suffix in (".xyz", "-job.json", ".out", "-raw.json", "-result.json")
        )
    files = _artifacts(project, row, paths)
    _check(
        row["source_sha256"]
        == files["input/original.xyz"]
        == hashlib.sha256(project["systems"][0]["text"].encode()).hexdigest()
        and row["input_sha256"]
        == files["input/frames.xyz"]
        == hashlib.sha256("".join(info["frames"]).encode()).hexdigest()
    )
    frames = row["frames"]
    energies = [f["energy_eh"] for f in frames]
    minimum = min(energies)
    spread = (max(energies) - minimum) * EH_KJ
    _check(row["lowest_frame"] == energies.index(minimum) + 1 and row["spread_kj_mol"] == spread)
    for i, f, xyz, measured, distance in zip(
        indices, frames, info["frames"], info["distances_angstrom"], distances, strict=True
    ):
        label = f"s1-xtb-f{i:02d}"
        stem = "output/" + label
        rank = 1 + sum(e < f["energy_eh"] for e in energies)
        gap = min(abs(e - f["energy_eh"]) for j, e in enumerate(energies, 1) if j != i) * EH_KJ
        _integer(f["energy_rank"], rank, rank)
        _integer(f["max_force_atom"], 1, row["atom_count"])
        _integer(f["close_pair_le_1_kj_mol"], 0, 1)
        _check(
            _number(f["distance_angstrom"]) == _number(distance) == measured
            and f["relative_kj_mol"] == (f["energy_eh"] - minimum) * EH_KJ
            and _number(f["closest_gap_kj_mol"]) == gap
            and f["close_pair_le_1_kj_mol"] == int(gap <= 1.0)
            and _number(f["force_component_rms_eh_bohr"], minimum=0) <= f["max_force_eh_bohr"]
            and f["job_label"] == label
            and f["frame_sha256"] == files[stem + ".xyz"] == hashlib.sha256(xyz.encode()).hexdigest()
            and f["input_sha256"] == files[stem + "-job.json"]
            and f["output_sha256"] == files[stem + ".out"]
            and f["raw_sha256"] == files[stem + "-raw.json"]
        )
    return distance_payload(
        {
            "frame_count": n,
            "spread_kj_mol": spread,
            "max_force_eh_bohr": max(f["max_force_eh_bohr"] for f in frames),
            "lowest_at_boundary": minimum in (energies[0], energies[-1]),
        }
    )


def distance_payload(data):
    """Rebuild a fixed aggregate, excluding even the list of sampled distances."""
    _check(type(data["lowest_at_boundary"]) is bool)
    spread = _number(data["spread_kj_mol"], minimum=0)
    _check(spread > 0 or data["lowest_at_boundary"])
    return {
        "engine": "xtb-batch",
        "batch_source": "distance",
        "method": _LEVELS["xtb-gfn2"][0],
        "basis": _LEVELS["xtb-gfn2"][1],
        "medium": "gas",
        "geometry": "fixed",
        "status": "success",
        "complete": True,
        "frame_count": _integer(data["frame_count"], 3, 8),
        "spread_kj_mol": spread,
        "max_force_eh_bohr": _number(data["max_force_eh_bohr"], minimum=0),
        "lowest_at_boundary": data["lowest_at_boundary"],
        "units": {"spread_kj_mol": "kJ/mol", "max_force_eh_bohr": "Eh/bohr"},
        "limitations": list(_DISTANCE_LIMITS),
    }


def _pyscf(row, structure, out):
    groups = structure.get("fragments", [])
    steps = row["steps"]
    _check(isinstance(steps, list) and len(steps) == 1 + 2 * len(groups))
    _check(all(s["converged"] is True for s in steps))
    system = steps[0]
    energy = _matches(row["energy_eh"], _number(system["energy_eh"]))
    hf = out["method"] == "HF"
    mult = out["multiplicity"]
    reference = ("R" if mult == 1 else "U") + ("HF" if hf else "KS")
    electrons = sum(ELEMENTS.index(a["element"]) for a in structure["atoms"]) - out["charge"]
    _check(
        system["label"] == "system"
        and system["ghost_basis"] is False
        and system["reference"] == reference
        and system["electrons"] == electrons
        and electrons >= mult - 1
        and (electrons - mult + 1) % 2 == 0
    )
    out.update(converged=True, energy_eh=energy, reference=reference)
    if hf:
        _check(out["atom_count"] <= 12 and out["charge"] == 0 and mult == 1)
        out["limitations"].append("HF/STO-3G 仅作教学对照，最小基组和缺失电子相关会限制精度。")
    else:
        _check(row["xc"] == "PBE0" and row["grid_level"] == 3 and out["charge"] >= 0)
        out["limitations"].append("PBE0 未加色散校正，def2-SVP 无弥散函数，需复核基组和网格收敛。")
    if mult != 1:
        out["s2"] = _number(system["s2"], minimum=0)
        out["units"]["s2"] = "ℏ²"
        out["limitations"].append("非限制参考态，应对照目标自旋检查自旋污染。")
    if "homo_eh" in system or "lumo_eh" in system:
        h, l = _number(system["homo_eh"]), _number(system["lumo_eh"])
        _check(mult == 1 and h <= l)
        out.update(homo_eh=h, lumo_eh=l)
        out["units"].update(homo_eh="Eh", lumo_eh="Eh")
        out["limitations"].append("轨道能级之差不能直接视为光学激发能。")
    cp_keys = ("interaction_kj_mol", "interaction_cp_kj_mol", "bsse_kj_mol")
    if not groups:
        _check(not any(k in row for k in cp_keys))
        out["limitations"].append("未做片段能量差，整体总能不能给出相互作用能。")
        return
    _check(2 <= len(groups) <= 8 and out["charge"] == 0 and mult == 1)
    for i, indices in enumerate(groups, 1):
        for ghost in (False, True):
            step = steps[2 * i - 1 + int(ghost)]
            expected_label = ("ghost_" if ghost else "fragment_") + str(i)
            _check(
                step["label"] == expected_label
                and step["ghost_basis"] is ghost
                and step["active"] == indices
            )
    plain = math.fsum(_number(s["energy_eh"]) for s in steps[1::2])
    ghost_total = math.fsum(_number(s["energy_eh"]) for s in steps[2::2])
    _matches(row["eh_to_kj_mol"], EH_KJ)
    for key, delta in zip(
        cp_keys, (energy - plain, energy - ghost_total, plain - ghost_total), strict=True
    ):
        out[key] = _matches(row[key], delta * EH_KJ)
        out["units"][key] = "kJ/mol"
    out["limitations"].append(
        "反平衡校正只估计基组重叠误差。冻结几何相互作用能不包含形变、热校正和溶剂贡献。"
    )


def _artifacts(project, row, paths):
    """Check project manifest linkage. Only the service has access to the actual files."""
    rid = row["run_id"]
    _check(re.fullmatch(r"[0-9a-f]{12}", rid))
    prefix = f"results/{rid}/{row['engine']}/"
    bundles = set()
    digests = {}
    for path in paths:
        (item,) = [f for f in project["files"] if f.get("path") == prefix + path]
        _check(
            item["scope"] == "result"
            and item["run_id"] == rid
            and re.fullmatch(r"[0-9a-f]{32}", item["bundle"])
            and re.fullmatch(r"[0-9a-f]{64}", item["sha256"])
        )
        bundles.add(item["bundle"])
        digests[path] = item["sha256"]
    _check(len(bundles) == 1)
    return digests


def released(summary):
    """Only the fixed caution survives the transition from a batch to a relaxed geometry."""
    return _RELEASED in summary["limitations"]


def _relax_origin(project, plan, row):
    digests = _artifacts(
        project,
        row,
        ("input/start.xyz", "input/snapshot.json", "records/relaxation.json", "analysis/relaxed.xyz"),
    )
    _check(row["start_sha256"] == digests["input/start.xyz"])
    _check(row["relaxed_sha256"] == digests["analysis/relaxed.xyz"])
    _check(re.fullmatch(r"[0-9a-f]{64}", row["source_sha256"]))
    if row["start_source"] == "structure":
        _check(
            plan["id"] == "xtb-gfn2"
            and row["source_sha256"]
            == hashlib.sha256(project["systems"][0]["text"].encode("utf-8")).hexdigest()
            and all(row.get(k) is None for k in ("source_run_id", "frame_index", "source_index"))
        )
        return False
    parent = row["source_run_id"]
    _check(parent != row["run_id"] and re.fullmatch(r"[0-9a-f]{12}", parent))
    origin = _one(project, parent)
    if row["start_source"] == "relaxed":
        # Check the parent's type and origin before descending. Only one continuation is legal.
        _check(
            row["precision"] == "tight"
            and row["frame_index"] is None
            and row["source_index"] is None
            and origin["engine"] == "xtb-relax"
            and origin["start_source"] in ("structure", "batch")
            and origin.get("precision", "standard") == "standard"
            and origin["relaxed_sha256"] == row["source_sha256"] == row["start_sha256"]
        )
        return released(_summary(project, plan, parent))
    _check(row["start_source"] == "batch")
    _check(origin["engine"] == "xtb-batch")
    (frames,) = [
        f for f in project["files"] if f.get("path") == f"results/{parent}/xtb-batch/input/frames.xyz"
    ]
    _check(
        frames["run_id"] == parent
        and frames["scope"] == "result"
        and frames["sha256"] == row["source_sha256"] == origin["input_sha256"]
    )
    batch = _summary(project, plan, parent)
    index = _integer(row["frame_index"], 1, batch["frame_count"]) - 1
    # The validated distance summary deliberately contains no per-frame data.
    frame = origin["frames"][index]
    _check(frame["frame_sha256"] == row["start_sha256"])
    _integer(row["source_index"], frame["source_index"], frame["source_index"])
    # Keep the existing batch discrepancy check. Independent SCC evaluations
    # of the same serialized frame need not be bit-identical.
    for key in ("energy_eh", "max_force_eh_bohr"):
        _check(abs(_number(row["initial_" + key]) - frame[key]) <= 1e-6)
    return batch["batch_source"] == "distance"


def _profile(row):
    # The 0.4 and 0.5 records predate both fields. Do not infer precision from residual force.
    _check(("precision" in row) == ("accuracy" in row))
    precision = row.get("precision", "standard")
    _check(precision in _PROFILES)
    limits = _PROFILES[precision]
    if "accuracy" in row:
        _check(_number(row["accuracy"]) == limits.accuracy)
    _check(_number(row["force_threshold_eh_bohr"]) == limits.force)
    return precision, limits


def _relax(project, plan, row):
    precision, limits = _profile(row)
    child = chemistry.relax_xtb_plan(project, precision=precision)
    _check(
        row["calculation_plan_id"] == child["id"] == "xtb-relax"
        and child["ready"] is True
        and child.get("precision", "standard") == precision
        and child.get("accuracy", _PROFILES["standard"].accuracy) == limits.accuracy
        and (child["method"], child["basis"]) == _LEVELS["xtb-gfn2"]
        and child["system_ids"] == ["s1"]
        and row["atom_count"] <= limits.atoms
        and row["termination"] == "converged"
        and row["electronic_converged"] is True
        and row["geometry_converged"] is True
        and row["optimizer"] == "L-BFGS"
    )
    _integer(row["timeout"], 600, 600)
    budget = _integer(row["max_steps"], 1, limits.steps)
    limit = 2 * budget + 1
    _integer(row["max_evaluations"], limit, limit)
    steps = _integer(row["steps"], 0, budget)
    _integer(row["evaluations"], steps + 1, limit if steps else 1)
    history = row["history"]
    _check(isinstance(history, list) and len(history) == steps + 1)
    for i, point in enumerate(history):
        _integer(point["step"], i, i)
        energy = _number(point["energy_eh"])
        force = _number(point["max_force_eh_bohr"], minimum=0)
        # Match the internal L-BFGS acceptance and first-stop rules.
        _check(not i or energy < history[i - 1]["energy_eh"])
        _check(i == steps or force > limits.force)
    _check(
        row["initial_energy_eh"] == history[0]["energy_eh"]
        and row["final_energy_eh"] == history[-1]["energy_eh"]
        and row["initial_max_force_eh_bohr"] == history[0]["max_force_eh_bohr"]
        and row["max_force_eh_bohr"] == history[-1]["max_force_eh_bohr"]
    )
    return relaxation_payload(row, from_distance=_relax_origin(project, plan, row))


def relaxation_payload(row, *, from_distance=False):
    """Reconstruct the entire wire object from checked scalars, including on send."""
    precision, limits = _profile(row)
    steps = _integer(row["steps"], 0, limits.steps)
    initial = _number(row["initial_energy_eh"])
    final = _number(row["final_energy_eh"])
    start_force = _number(row["initial_max_force_eh_bohr"], minimum=0)
    end_force = _number(row["max_force_eh_bohr"], minimum=0)
    _check(end_force <= limits.force)
    if steps:
        _check(initial > final and start_force > limits.force)
    else:
        _check(initial == final and start_force == end_force)
    method, basis = _LEVELS["xtb-gfn2"]
    out = {
        "engine": "xtb-relax",
        "status": "success",
        "method": method,
        "basis": basis,
        "medium": "gas",
        "geometry": "relaxed",
        "atom_count": _integer(row["atom_count"], 2, limits.atoms),
        "charge": _integer(row["charge"], -6, 6),
        "multiplicity": 1,
        "units": {
            "charge": "e",
            "initial_energy_eh": "Eh",
            "final_energy_eh": "Eh",
            "delta_kj_mol": "kJ/mol",
            "initial_max_force_eh_bohr": "Eh/bohr",
            "max_force_eh_bohr": "Eh/bohr",
            "force_threshold_eh_bohr": "Eh/bohr",
        },
        "limitations": list(_RELAX_LIMITS),
        "electronic_converged": True,
        "geometry_converged": True,
        "minimum_verified": False,
        "steps": steps,
        "evaluations": _integer(row["evaluations"], steps + 1, 2 * limits.steps + 1 if steps else 1),
        "initial_energy_eh": initial,
        "final_energy_eh": final,
        "delta_kj_mol": _matches(row["delta_kj_mol"], (final - initial) * EH_KJ),
        "initial_max_force_eh_bohr": start_force,
        "max_force_eh_bohr": end_force,
        "force_threshold_eh_bohr": limits.force,
    }
    if precision == "tight":
        out.update(precision="tight", accuracy=limits.accuracy)
        out["limitations"].append(
            "精细松弛收紧电子自洽和最大原子力阈值。accuracy 为数值设置，不能由小梯度确认极小值或反应机理。"
        )
    if from_distance:
        out["limitations"].append(_RELEASED)
    return out


def _frequency_counts(row, n):
    """Recount both sorted lists locally. Even a diatomic must never send its only frequency."""
    _check(type(row["linear"]) is bool and (n > 2 or row["linear"]))
    rigid = 5 if row["linear"] else 6
    _integer(row["rigid_modes"], rigid, rigid)
    size = 3 * n - rigid
    modes = row["modes"]
    _check(isinstance(modes, list) and len(modes) == size)
    low = negative = uncertain = small_negative = 0
    previous = check_previous = -math.inf
    for i, mode in enumerate(modes, 1):
        _integer(mode["index"], i, i)
        main = _number(mode["frequency_cm1"])
        control = _number(mode["check_frequency_cm1"])
        _check(main >= previous and control >= check_previous)
        previous, check_previous = main, control
        delta = abs(main - control)
        _check(_number(mode["delta_cm1"], minimum=0) == delta)
        # Mirrors the engine flags, not a confidence interval or a physical mode assignment.
        sensitive = (
            min(abs(main), abs(control)) < 100
            or main * control <= 0
            or delta > max(5.0, 0.01 * abs(main))
        )
        _check(mode["uncertain"] is sensitive)
        negative += main < 0
        low += abs(main) < 100
        small_negative += -100 < main < 0
        uncertain += sensitive
    counts = {
        "mode_count": size,
        "negative_count": negative,
        "low_count": low,
        "uncertain_count": uncertain,
    }
    for key, expected in counts.items():
        _integer(row[key], expected, expected)
    return {**counts, "low_negative_count": small_negative}


def _frequencies(project, plan, row, n):
    child = chemistry.frequency_xtb_plan(project)
    _check(
        row["calculation_plan_id"] == child["id"] == FREQUENCIES
        and child["ready"] is True
        and n <= 32
        and row["termination"] == "completed"
        and row["electronic_converged"] is True
        and row["steps_angstrom"] == [0.005, 0.01]
        and _number(row["force_threshold_eh_bohr"]) == _CENTER_FORCE
    )
    _integer(row["timeout"], 600, 600)
    budget = 12 * n + 1
    for key in ("evaluations", "max_evaluations"):
        _integer(row[key], budget, budget)
    force = _number(row["max_force_eh_bohr"], minimum=0)
    _check(force <= _CENTER_FORCE)
    _number(row["energy_eh"])
    masses = row["masses_amu"]
    _check(isinstance(masses, list) and len(masses) == n)
    for atom, mass in zip(project["structures"][0]["atoms"], masses, strict=True):
        _check(_number(mass) == XTB_MASSES_AMU[atom["element"]])
    parent = _one(project, row["source_run_id"])
    _check(parent["engine"] == "xtb-relax")
    source = _summary(project, plan, parent["run_id"])
    _check(_number(row["source_max_force_eh_bohr"]) == source["max_force_eh_bohr"])
    precision = source.get("precision", "standard")
    if "source_precision" in row or "source_force_threshold_eh_bohr" in row:
        _check(
            row["source_precision"] == precision
            and _number(row["source_force_threshold_eh_bohr"]) == source["force_threshold_eh_bohr"]
        )
    else:
        _check("precision" not in parent)  # Legacy 0.5 frequency and relaxation.
    files = _artifacts(
        project,
        row,
        (
            "input/geometry.xyz",
            "input/snapshot.json",
            "output/s1-xtb-frequencies-job.json",
            "output/s1-xtb-frequencies.out",
            "output/s1-xtb-frequencies-hessian.json",
            "records/frequencies.json",
            "analysis/modes.csv",
        ),
    )
    _check(
        parent["relaxed_sha256"] == row["geometry_sha256"] == files["input/geometry.xyz"]
        and row["input_sha256"] == files["output/s1-xtb-frequencies-job.json"]
        and row["output_sha256"] == files["output/s1-xtb-frequencies.out"]
        and row["hessian_sha256"] == files["output/s1-xtb-frequencies-hessian.json"]
        and row["records_sha256"] == files["records/frequencies.json"]
    )
    return frequency_payload(
        force, _frequency_counts(row, n), source_precision=precision, from_distance=released(source)
    )


def frequency_payload(force, counts, *, source_precision="standard", from_distance=False):
    """Only aggregate counts, the residual force and the checked parent profile vary."""
    _check(source_precision in _PROFILES and _number(force, minimum=0) <= _CENTER_FORCE)
    size = _integer(counts["mode_count"], 1, 91)
    negative = _integer(counts["negative_count"], 0, size)
    low = _integer(counts["low_count"], 0, size)
    common = _integer(counts["low_negative_count"], max(0, low + negative - size), min(negative, low))
    uncertain = _integer(counts["uncertain_count"], low, size)
    out = {
        "engine": FREQUENCIES,
        "method": "GFN2-xTB",
        "basis": _LEVELS["xtb-gfn2"][1],
        "status": "success",
        "electronic_converged": True,
        "max_force_eh_bohr": force,
        "force_threshold_eh_bohr": _CENTER_FORCE,
        "primary_step_angstrom": 0.005,
        "check_step_angstrom": 0.01,
        "units": {
            "max_force_eh_bohr": "Eh/bohr",
            "force_threshold_eh_bohr": "Eh/bohr",
            "primary_step_angstrom": "Å",
            "check_step_angstrom": "Å",
        },
        "limitations": list(_FREQ_LIMITS),
        "mode_count": size,
        "negative_count": negative,
        "low_count": low,
        "low_negative_count": common,
        "uncertain_count": uncertain,
    }
    if source_precision == "tight":
        out.update(source_precision="tight", source_force_threshold_eh_bohr=_PROFILES["tight"].force)
        out["units"]["source_force_threshold_eh_bohr"] = "Eh/bohr"
        out["limitations"].append(
            "精细松弛的力阈值只适用于来源末态。频率中心独立复查受力，正波数不能单独确认极小值或反应机理。"
        )
    if from_distance:
        out["limitations"].append(_RELEASED)
    return out


def _alpb_point(point, medium, n, charge):
    """Recheck the local comparison table. The host also replays the two raw calculations."""
    _check(
        point["status"] == "success"
        and point.get("medium", medium) == medium
        and point.get("converged", True) is True
        and "atomic_charges" not in point
    )
    charges = point["atomic_charges_e"]
    forces = point["force_vectors_au"]
    _check(
        isinstance(charges, list)
        and isinstance(forces, list)
        and len(charges) == len(forces) == n
        and abs(math.fsum(map(_number, charges)) - charge) <= 1e-5
    )
    norms = []
    for force in forces:
        _check(isinstance(force, list) and len(force) == 3)
        norms.append(math.hypot(*map(_number, force)))
    peak = max(norms)
    _check(
        _integer(point["max_force_atom"], 1, n) == norms.index(peak) + 1
        and math.isclose(
            _number(point["max_force_eh_bohr"], minimum=0), peak, rel_tol=1e-11, abs_tol=1e-14
        )
    )
    return _number(point["energy_eh"])


def _alpb(project, plan, row):
    canonical = chemistry.alpb_xtb_plan(project)
    solvent = canonical["solvent"]
    _check(
        plan == canonical
        and row["complete"] is True
        and row.get("calculation_plan_id", ALPB) == ALPB
        and "medium" not in row
        and row["solvent"] == solvent
        and plan["solvent_zh"] == row["solvent_zh"] == chemistry.alpb_solvents()[solvent]
        and plan["convention"] == row["convention"] == "gsolv"
        and "solvent" not in row["gas"]
        and "convention" not in row["gas"]
        and row["alpb"].get("solvent", solvent) == solvent
        and row["alpb"].get("convention", "gsolv") == "gsolv"
    )
    paths = [
        "input/snapshot.json",
        "input/geometry.xyz",
        "records/points.json",
        "records/comparison.json",
    ]
    for medium in ("gas", "alpb"):
        paths.extend(
            f"output/s1-xtb-{medium}{suffix}"
            for suffix in ("-job.json", ".out", "-raw.json", "-result.json")
        )
    files = _artifacts(project, row, paths)
    _check(
        files["input/geometry.xyz"]
        == row["geometry_sha256"]
        == hashlib.sha256(project["structures"][0]["xyz"].encode()).hexdigest()
        and row["source_sha256"] == hashlib.sha256(project["systems"][0]["text"].encode()).hexdigest()
    )
    gas = _alpb_point(row["gas"], "gas", row["atom_count"], row["charge"])
    solution = _alpb_point(row["alpb"], "alpb", row["atom_count"], row["charge"])
    delta = solution - gas
    _check(_number(row["delta_eh"]) == delta and _number(row["delta_kj_mol"]) == delta * EH_KJ)
    return alpb_payload(solvent, delta * EH_KJ)


def alpb_payload(solvent, delta):
    """The signed difference is the only measurement permitted on the wire."""
    _check(isinstance(solvent, str) and solvent in chemistry.alpb_solvents())
    return {
        "engine": ALPB,
        "method": _LEVELS["xtb-gfn2"][0],
        "basis": _LEVELS["xtb-gfn2"][1],
        "status": "success",
        "complete": True,
        "geometry": "fixed",
        "solvent": solvent,
        "convention": "gsolv",
        "delta_kj_mol": _number(delta),
        "units": {"delta_kj_mol": "kJ/mol"},
        "limitations": list(_ALPB_LIMITS),
    }


def _summary(project, plan, run_id):
    row = _one(project, run_id)
    engine = row["engine"]
    if engine not in ("xtb", "xtb-batch", "xtb-relax", FREQUENCIES, ALPB, "pyscf"):
        raise _Ineligible("仅支持本机 xTB 单点、完整批次、ALPB 配对、达标松弛、谐振频率和 PySCF 单点。")
    if row.get("status") != "success":
        raise _Ineligible("仅支持完整成功的计算，不能解读失败、未收敛或部分完成的任务。")
    pid = project["selected_plan_id"]
    _check(
        plan["id"] == pid
        and plan["ready"] is True
        and (plan["method"], plan["basis"]) == _LEVELS["xtb-gfn2" if engine == ALPB else pid]
        and plan["system_ids"] == ["s1"]
        and row.get("converged", True) is True
    )
    xtb = engine != "pyscf"
    if engine != ALPB:
        _check(row.get("medium", "gas") == "gas" and not plan.get("solvent_model"))
    if engine == ALPB:
        _check(pid == ALPB)
    elif xtb:
        _check(
            pid == "xtb-gfn2"
            or (engine in ("xtb-batch", "xtb-relax", FREQUENCIES) and pid == "rdkit-conformers")
        )
    else:
        _check(pid in ("hf-sto3g", "pbe0-svp"))
    method, basis = _LEVELS["xtb-gfn2" if xtb else pid]
    _check((row["method"], row["basis"]) == (method, basis))
    (structure,) = project["structures"]
    (source,) = project["systems"]
    _check(
        structure["id"] == source["id"] == "s1"
        and not structure.get("cell")
        and not structure.get("periodic")
        and not any(structure.get("pbc", []))
        and isinstance(structure["atoms"], list)
        and structure.get("fragments", []) == source.get("fragments", [])
    )
    n = _integer(len(structure["atoms"]), 2 if xtb else 1, 256 if xtb else 24)
    q = _integer(source["charge"], -6 if xtb else -100, 6 if xtb else 100)
    m = _integer(source["multiplicity"], 1, 1 if xtb else 100)
    for key, expected in (("charge", q), ("multiplicity", m)):
        _integer(structure[key], expected, expected)
        if xtb or key in row:
            _integer(row[key], expected, expected)
    if xtb or "atom_count" in row:
        _integer(row["atom_count"], n, n)
    if engine == ALPB:
        return _alpb(project, plan, row)
    if engine == FREQUENCIES:
        return _frequencies(project, plan, row, n)
    if engine == "xtb-relax":
        return _relax(project, plan, row)
    out = {
        "engine": engine,
        "status": "success",
        "method": method,
        "basis": basis,
        "medium": "gas",
        "geometry": "fixed",
        "atom_count": n,
        "charge": q,
        "multiplicity": m,
        "units": {"energy_eh": "Eh", "charge": "e"},
        "limitations": [_FIXED],
    }
    if engine == "xtb":
        _xtb(row, out)
    elif engine == "xtb-batch":
        return _batch(project, row, out)
    else:
        _pyscf(row, structure, out)
    return out


def summarize(project, plan, run_id):
    try:
        return _summary(project, plan, run_id)
    except _Ineligible:
        raise
    except (KeyError, ValueError, TypeError, IndexError, AttributeError, ArithmeticError):
        raise ValueError(_INVALID) from None


def readout(summary):
    """Write numbers from the validated record locally, never from generated text."""
    name = summary["method"]
    if summary["engine"] == ALPB:
        solvent = chemistry.alpb_solvents()[summary["solvent"]]
        return (
            f"本机记录 · {name} 固定几何配对单点。{solvent}（ALPB，gsolv）减气相的模型能差为 "
            f"{summary['delta_kj_mol']:+.4g} kJ/mol。不能直接据此报告实验溶剂化自由能。"
        )
    if summary["engine"] == FREQUENCIES:
        origin = ""
        if summary.get("source_precision") == "tight":
            origin = (
                f"精细松弛的力阈值为 {summary['source_force_threshold_eh_bohr']:.6g} Eh/bohr，"
                f"频率中心独立复查阈值为 {summary['force_threshold_eh_bohr']:.6g} Eh/bohr。"
            )
        return (
            f"本机记录 · {name} 数值谐振分析，中心最大原子力 {summary['max_force_eh_bohr']:.6g} Eh/bohr。"
            f"{origin}"
            f"共 {summary['mode_count']} 个振动模式，主步长负曲率 {summary['negative_count']} 个，"
            f"低频 {summary['low_count']} 个，两者重叠 {summary['low_negative_count']} 个。"
            f"低频或数值敏感标记 {summary['uncertain_count']} 个。"
            "这些计数只能辅助复核局部曲率，不能判定极小值或过渡态。"
        )
    if summary["engine"] == "xtb-relax":
        level = "精细" if summary.get("precision") == "tight" else "局部"
        return (
            f"本机记录 · {name} {level}松弛，接受 {summary['steps']} 步。"
            f"电子自洽（SCC）通过。末点最大原子力 {summary['max_force_eh_bohr']:.6g} Eh/bohr "
            f"≤ {summary['force_threshold_eh_bohr']:.6g} Eh/bohr，几何判据达标。"
            f"起止总能 {summary['initial_energy_eh']:.12g} → {summary['final_energy_eh']:.12g} Eh，"
            f"末点减起点 {summary['delta_kj_mol']:.6g} kJ/mol。尚未验证极小值。"
        )
    if summary["engine"] == "xtb-batch":
        if summary["batch_source"] == "trajectory":
            return (
                f"本机记录 · {name}，所选 {summary['frame_count']} 个原始帧的固定几何单点。"
                f"电子能跨度 {summary['spread_kj_mol']:.6g} kJ/mol，"
                f"全批最大原子力 {summary['max_force_eh_bohr']:.6g} Eh/bohr。"
            )
        if summary["batch_source"] == "distance":
            boundary = "出现在采样区间端点" if summary["lowest_at_boundary"] else "出现在区间内部"
            return (
                f"本机记录 · {name} 刚性距离采样，共 {summary['frame_count']} 个固定几何单点。"
                f"批内相对电子能跨度 {summary['spread_kj_mol']:.6g} kJ/mol，"
                f"全批最大原子力 {summary['max_force_eh_bohr']:.6g} Eh/bohr。"
                f"最低采样能{boundary}。这些离散点不能确定平衡距离或反应机理。"
            )
        low = summary["lowest_frame"]
        frame = summary["frames"][low - 1]
        return (
            f"本机记录 · {name}，共 {summary['frame_count']} 帧。"
            f"本批最低记录为第 {low} 帧（来源序号 {frame['source_index']}），"
            f"总能 {frame['energy_eh']:.12g} Eh，批内跨度 {summary['spread_kj_mol']:.6g} kJ/mol。"
        )
    if summary["engine"] == "pyscf":
        name += "/" + summary["basis"]
    text = f"本机记录 · {name} 固定几何总能 {summary['energy_eh']:.12g} Eh。"
    if "max_force_eh_bohr" in summary:
        text += (
            f"最大力在第 {summary['max_force_atom']} 个原子，"
            f"模长 {summary['max_force_eh_bohr']:.6g} Eh/bohr。"
        )
    if "interaction_cp_kj_mol" in summary:
        text += (
            f"冻结几何相互作用能在反平衡校正前为 {summary['interaction_kj_mol']:.6g} kJ/mol，"
            f"校正后为 {summary['interaction_cp_kj_mol']:.6g} kJ/mol。"
        )
    return text
