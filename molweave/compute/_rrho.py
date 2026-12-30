"""Ideal-gas RRHO functions in SI, with one explicit conversion at the output boundary."""

from __future__ import annotations

import math

from . import _harmonic as harmonic

# Exact SI definitions. Keep the archive's CODATA 2022 mass and frequency units.
PLANCK = 6.62607015e-34
KB = 1.380649e-23
AVOGADRO = 6.02214076e23
R = KB * AVOGADRO
C2 = PLANCK * harmonic.LIGHT_CM_S / KB
CONSTANTS = {
    "h_j_s": PLANCK,
    "k_j_k": KB,
    "avogadro_mol_inv": AVOGADRO,
    "r_j_mol_k": R,
    "c_cm_s": harmonic.LIGHT_CM_S,
    "hc_over_k_cm_k": C2,
    "u_kg": harmonic.AMU_KG,
    "angstrom_m": 1e-10,
}


def oscillator(t, theta, r):
    """ZPE, U (including ZPE), Cv and S in J/mol or J/(mol K), for a positive mode."""
    x = theta / t
    q = math.exp(-x)
    gap = -math.expm1(-x)
    log_gap = math.log(gap) if x < 1 else math.log1p(-q)
    return (
        r * theta / 2,
        r * theta * (0.5 + q / gap),
        r * x * x * q / gap**2,
        r * (x * q / gap - log_gap),
    )


def _spectrum(modes, count):
    if len(modes) != count:
        raise ValueError("振动数目与末态的刚体自由度不符。")
    rows = []
    for i, mode in enumerate(modes, 1):
        f, g = mode["frequency_cm1"], mode["check_frequency_cm1"]
        if (
            mode["index"] != i
            or any(type(v) not in (int, float) or not math.isfinite(v) for v in (f, g))
            or mode["uncertain"] is not harmonic.uncertain(f, g)
        ):
            raise ValueError("归档的两组波数、次序或待复核标记不一致。")
        issues = []
        if min(f, g) < 0:
            issues.append("虚频（负曲率）")
        if 0 in (f, g):
            issues.append("零频")
        if min(f, g) < 0 < max(f, g):
            issues.append("两步长符号相反")
        if any(0 < v < 100 for v in (f, g)):
            issues.append("低正频 <100 cm⁻¹，熵对波数敏感")
        if abs(f - g) > max(5.0, 0.01 * abs(f)):
            issues.append("步长差超出复核范围")
        if mode["uncertain"] and not issues:
            issues.append("频率待复核")
        rows.append(
            {
                "index": i,
                "frequency_cm1": f,
                "check_frequency_cm1": g,
                "uncertain": mode["uncertain"],
                "issues": issues,
                "zpe_kj_mol": None,
                "s_j_mol_k": None,
                "u_kj_mol": None,
            }
        )
    return rows


def _component(key, label, u, entropy, *, pv=0.0, zpe=0.0, temperature):
    h = u + pv
    return {
        "key": key,
        "label": label,
        "u_kj_mol": u / 1000,
        "h_kj_mol": h / 1000,
        "g_kj_mol": (h - temperature * entropy) / 1000,
        "s_j_mol_k": entropy,
        "zpe_kj_mol": zpe / 1000,
    }


def _components(t, q_trans, q_rot, linear, rows):
    rt = R * t
    rot = 1 if linear else 1.5
    for row in rows:
        theta = C2 * row["frequency_cm1"]
        z, u, _, s = oscillator(t, theta, R)
        row.update(zpe_kj_mol=z / 1000, u_kj_mol=u / 1000, s_j_mol_k=s)
    return [
        _component(
            "translation", "平动", 1.5 * rt, R * (math.log(q_trans) + 2.5), pv=rt, temperature=t
        ),
        _component("rotation", "转动", rot * rt, R * (math.log(q_rot) + rot), temperature=t),
        _component(
            "vibration",
            "振动（含零点能）",
            1000 * math.fsum(m["u_kj_mol"] for m in rows),
            math.fsum(m["s_j_mol_k"] for m in rows),
            zpe=1000 * math.fsum(m["zpe_kj_mol"] for m in rows),
            temperature=t,
        ),
        _component("electronic", "电子（非简并基态）", 0.0, 0.0, temperature=t),
    ]


def calculate(*, coords, masses, linear, modes, temperature_k, pressure_kpa, symmetry_number):
    """Use the same translation/rotation subspace and mass convention as the verified Hessian."""
    t, p, sigma = temperature_k, pressure_kpa, symmetry_number
    if not (
        type(t) in (int, float)
        and 1 <= t <= 5000
        and type(p) in (int, float)
        and 0.001 <= p <= 10_000
        and type(sigma) is int
        and 1 <= sigma <= 120
    ):
        raise ValueError("请核对温度、分压及外部转动对称数。")
    _, projection = harmonic.space(coords, masses)
    if linear is not projection["linear"]:
        raise ValueError("末态惯量与原频率的线性判据不一致。")
    if linear and sigma > 2:
        raise ValueError("线性分子的外部转动对称数只能是 1 或 2，请按两端能否互换核对。")
    # The Gram matrix of the centered, mass-weighted infinitesimal rotations is
    # the inertia tensor. Squaring singular values avoids subtractive cancellation.
    moments = [v * v for v in reversed(projection["rotational_singular_values_sqrt_u_angstrom"])]
    active = [math.fsum(moments[1:]) / 2] if linear else moments
    if not all(math.isfinite(v) and v > 0 for v in active):
        raise ValueError("质心惯量异常，无法核对转动。")
    factor = PLANCK**2 / (8 * math.pi**2 * KB * harmonic.AMU_KG * 1e-20)
    theta = [factor / v for v in active]
    mass = math.fsum(masses)
    q_trans = (2 * math.pi * mass * harmonic.AMU_KG * KB * t / PLANCK**2) ** 1.5 * KB * t / (1000 * p)
    q_rot = (t / theta[0] if linear else math.sqrt(math.pi * math.prod(t / v for v in theta))) / sigma
    if not all(math.isfinite(v) and v > 0 for v in [q_trans, q_rot, *theta]):
        raise ValueError("参数超出可计算的范围，请核对几何和条件。")
    rows = _spectrum(modes, 3 * len(masses) - projection["rigid_modes"])
    warnings = []
    blockers = []
    if any(row["issues"] for row in rows):
        blockers.append(
            "有虚频、零频或待复核模式。请回到双步长结果核对下表所列振型、残余力及几何。未删除、取绝对值或抬高波数。"
        )
    if t <= max(theta) or q_rot <= 1:
        blockers.append(
            "温度或转动配分函数过低，高温刚性转子近似不适用。请核实近线性几何、温度与对称数。"
        )
    elif t < 10 * max(theta):
        warnings.append("温度低于最大转动温度的 10 倍，经典转动近似可能有偏差。")
    if q_trans <= 1:
        blockers.append("平动配分函数过低，请核对温度与气体分压。")
    if t < 100 or t > 1000 or p > 1000:
        warnings.append("条件远离常温或分压较高，请另查理想气体、基态及刚性谐振近似是否适用。")
    components = []
    totals = None
    if not blockers:
        components = _components(t, q_trans, q_rot, linear, rows)
        totals = {
            k: math.fsum(part[k] for part in components)
            for k in ("zpe_kj_mol", "u_kj_mol", "h_kj_mol", "g_kj_mol", "s_j_mol_k")
        }
        if not all(map(math.isfinite, totals.values())):
            raise ValueError("热校正超出数值范围。")
    return {
        "ready": not blockers,
        "blockers": blockers,
        "warnings": warnings,
        "components": components,
        "conditions": {
            "temperature_k": t,
            "pressure_kpa": p,
            "pressure_pa": p * 1000,
            "symmetry_number": sigma,
        },
        "atom_count": len(masses),
        "mass_amu": mass,
        "linear": linear,
        "moments_amu_angstrom2": moments,
        "center_of_mass_angstrom": projection["center_of_mass_angstrom"],
        "linearity_ratio": projection["linearity_ratio"],
        "rotational_temperatures_k": theta,
        "modes": rows,
        "totals": totals,
    }
