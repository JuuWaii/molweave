"""Local saddle diagnostics from two independently projected Cartesian Hessians."""

import math

import numpy as np

from . import _harmonic, _neb, _path_budget
from ._common import EH_KJ
from ._freq_worker import PROBE, STEPS

SIGNIFICANT = 100.0
MIN_OVERLAP = 0.95
MIN_TANGENT = 0.50
MIN_SEPARATION = 5.0
ENERGY_MARGIN = 1e-8  # Eh. A numerical guard, not an uncertainty estimate.
CENTER_ENERGY = 1e-9
CENTER_GRADIENT = 1e-8


def config(neb):
    c = neb["config"]
    return {
        **{
            k: c[k]
            for k in (
                "method",
                "engine",
                "medium",
                "charge",
                "multiplicity",
                "images",
                "atoms_count",
                "accuracy",
                "electronic_temperature_k",
                "threads",
                "max_iter",
                "bohr_angstrom",
                "ev_per_eh",
            )
        },
        "peak_index": neb["peak_index"],
        "neb_input_sha256": neb["input_sha256"],
        "neb_log_sha256": neb["log_sha256"],
        "steps_angstrom": list(STEPS),
        "displacement_angstrom": PROBE,
        "max_evaluations": 12 * c["atoms_count"] + 3,
        "timeout_s": _path_budget.PEAK_TIMEOUT,
        "force_limit_ev_angstrom": _neb.CLIMB,
        "center_energy_tolerance_eh": CENTER_ENERGY,
        "center_gradient_tolerance_eh_bohr": CENTER_GRADIENT,
        "significant_cm1": SIGNIFICANT,
        "min_overlap": MIN_OVERLAP,
        "min_tangent_overlap": MIN_TANGENT,
        "min_separation_cm1": MIN_SEPARATION,
        "energy_margin_eh": ENERGY_MARGIN,
        "eh_kj_mol": EH_KJ,
    }


def select(neb):
    """Require a resolved, isolated maximum of the re-audited final band."""
    if not neb["converged"] or neb["reason"] != "converged":
        raise ValueError("原路径未收敛，请先调整初值或帧数，重新运行能量路径。")
    i = neb["peak_index"]
    frames = neb["frames"]
    if len(neb["peaks"]) > 1:
        raise ValueError("路径有多个内峰。请分段准备路径并分别核实，不能只取最高一峰。")
    if (
        neb["peaks"] != [i]
        or i != neb["climb_index"]
        or not 1 < i < len(frames)
        or neb["forward_kj_mol"] is None
        or neb["reverse_kj_mol"] is None
        or neb["max_force_ev_angstrom"] >= _neb.CLIMB
    ):
        raise ValueError("需要收敛且高于两端的单一内峰，峰号必须与爬山图像一致。")
    peak = frames[i - 1]
    energies = np.array([f["energy_eh"] for f in frames])
    # Do not accept a flat shoulder that strict local maximum counting could miss.
    if not (
        np.all(np.diff(energies[:i]) > 1e-10)
        and np.all(np.diff(energies[i - 1 :]) < -1e-10)
        and peak["true_max_ev_angstrom"] < _neb.CLIMB
        and peak["band_max_ev_angstrom"] < _neb.CLIMB
    ):
        raise ValueError("能量剖面存在平台、回折或峰顶残余力过大，请加密图像或检查原路径。")
    return peak


def max_force(gradient):
    return _neb.maximum(np.asarray(gradient) * (_neb.EV_PER_EH / _neb.BOHR))


def center_check(peak, energy, gradient):
    if not (
        abs(energy - peak["energy_eh"]) <= CENTER_ENERGY
        and np.allclose(gradient, peak["gradient_eh_bohr"], rtol=0, atol=CENTER_GRADIENT)
        and max_force(gradient) < _neb.CLIMB
    ):
        raise ValueError("峰顶复算能量、梯度与原路径不符或真实力过大，请检查环境并重新计算能量路径。")


def _cos(a, b):
    denominator = np.linalg.norm(a) * np.linalg.norm(b)
    if not math.isfinite(denominator) or denominator <= 1e-12:
        raise ValueError("切线或振型方向退化，不能核对峰顶。")
    return min(1.0, abs(float(np.vdot(a, b))) / float(denominator))


def analyze(job, gradients):
    """Return display-normalized vectors. Compare phases in the mass-weighted metric."""
    _, proof = _harmonic.analyze(job, gradients)
    fine, coarse = proof["stencils"]
    a, b = (np.array(st["mass_normalized_cartesian_modes"]) for st in (fine, coarse))
    weights = np.sqrt(job["masses_amu"])[:, None]
    tangent = np.array(job["tangent"])
    spectra = np.array([st["frequencies_cm1"] for st in (fine, coarse)])
    negative = (spectra < 0).sum(axis=1).tolist()
    significant = (spectra < -SIGNIFICANT).sum(axis=1).tolist()
    modes, reasons = [], []
    if negative != [1, 1] or significant != [1, 1]:
        reasons.append(
            f"两步长各有 {negative[0]}、{negative[1]} 个负模，其中显著的各有 "
            f"{significant[0]}、{significant[1]} 个。需两边均恰有一个负模且达到显著阈值。"
        )
    for j, (f, g) in enumerate(spectra.T):
        # Sorted signed order, never match modes by a guessed atom permutation.
        overlap = _cos(weights * a[j], weights * b[j])
        parallel = _cos(a[j], tangent)
        problems = []
        if min(abs(f), abs(g)) < SIGNIFICANT:
            problems.append("低频或近零，含小虚频时符号也可能不稳")
        if f * g <= 0:
            problems.append("符号不一致或零频")
        if abs(f - g) > max(5.0, 0.01 * abs(f)):
            problems.append("步长引起的波数差过大")
        if any(
            np.min(spectra[:, k + 1] - spectra[:, k]) < MIN_SEPARATION
            for k in (j - 1, j)
            if 0 <= k < len(a) - 1
        ):
            problems.append("相邻模式近简并，单个方向可能混合")
        if overlap < MIN_OVERLAP:
            problems.append("两步长方向重叠不足")
        if problems:
            reasons.append(f"模式 {j + 1}：" + "、".join(problems) + "。")
        modes.append(
            {
                "index": j + 1,
                "frequency_cm1": float(f),
                "coarse_cm1": float(g),
                "overlap": overlap,
                "tangent_overlap": parallel,
                "tangent_angle_deg": math.degrees(math.acos(parallel)),
                "stable": not problems,
                "vector": (a[j] / _neb.maximum(a[j])).tolist(),
                "coarse_vector": (b[j] / _neb.maximum(b[j])).tolist(),
            }
        )
    # Other ambiguous modes can block classification without obscuring a reliable negative mode.
    probe = negative == significant == [1, 1] and modes[0]["stable"]
    if probe and modes[0]["tangent_overlap"] < MIN_TANGENT:
        reasons.append("负模与路径切向的方向重叠偏低，请检查原子对应和峰顶附近的路径。")
    if not probe:
        reasons.append("没有唯一可复核的显著负模，未执行两侧位移。")
    return {
        "modes": modes,
        "negative_counts": negative,
        "significant_counts": significant,
        "mode_index": 1 if probe else None,
        "asymmetry": [
            st["skew_max_eh_bohr2"] / float(np.max(np.abs(st["raw_hessian_eh_bohr2"])))
            for st in (fine, coarse)
        ],
        "reasons": reasons,
    }, proof


def judge(analysis, energy, sides):
    """Require real downhill energies and outward downhill slopes for the sampled signs."""
    reasons = list(analysis["reasons"])
    if analysis["mode_index"] is not None:
        if [s["sign"] for s in sides] != [-1, 1]:
            raise ValueError("负模两侧位移记录不完整。")
        for side in sides:
            sign = "负向" if side["sign"] < 0 else "正向"
            if not side["energy_eh"] - energy < -ENERGY_MARGIN:
                reasons.append(f"{sign}位移的能量未可靠降低，请检查峰顶精度或振型。")
            if not side["outward_slope_eh_angstrom"] < 0:
                reasons.append(f"{sign}位移处沿向外方向的能量斜率未保持下降。")
    elif sides:
        raise ValueError("不应有两侧位移结果。")
    return {
        "candidate": not reasons,
        "verdict": "一阶鞍点候选" if not reasons else "证据不足，暂不列为一阶鞍点候选",
        "reasons": reasons,
    }
