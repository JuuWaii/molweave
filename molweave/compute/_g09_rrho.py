"""Independent ideal-gas / rigid-rotor / unscaled harmonic sanity checks.

Read masses and wavenumbers from a validated single G09 Freq. Rebuilding
a high-temperature rotor here does not infer the molecular point group.
"""

from __future__ import annotations

import math
from decimal import Decimal

import numpy as np

from ._g09_alignment import positions
from ._g09_thermo_balance import CAL, EH, LEGACY, Amount, R, compare, printed
from ._g09_thermo_table import require

_PLANCK = 6.62607015e-34
_KB = 1.380649e-23
_U = 1.66053906660e-27
_C2 = _PLANCK * 29979245800 / _KB  # K cm
_PPM = float(LEGACY)
_R = float(R)
CONSTANTS = {
    "eh_kj_mol": float(EH),
    "kcal_kj_mol": float(CAL),
    "r_j_mol_k": _R,
    "hc_over_k_cm_k": _C2,
    "boltzmann_j_k": _KB,
    "h_j_s": _PLANCK,
    "u_kg": _U,
    "atm_pa": 101325,
    "legacy_relative_allowance": _PPM,
}


def _interval(x):
    a = printed(x)
    return float(a.value), float(a.value - a.error), float(a.value + a.error)


def _estimate(x, error, lines):
    require(
        math.isfinite(x) and math.isfinite(error) and error >= 0,
        "热量估计超出数值范围，请核对温度与频率。",
    )
    # An arithmetic guard for double precision, not a second display tolerance.
    return Amount(Decimal(str(x)), Decimal(str(error + 1e-11 * max(1, abs(x)))), tuple(lines))


def _envelope(x, lo, hi, lines):
    return _estimate(x, max(abs(x - lo), abs(x - hi)), lines)


def _oscillator(t, theta, r):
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


def _mode(mode, temp):
    t, tmin, tmax = _interval(temp)
    value = mode["frequency_cm1"]
    theta = value * _C2
    low = (value - 0.00005) * _C2 * (1 - _PPM)
    high = (value + 0.00005) * _C2 * (1 + _PPM)
    line = mode["line"]
    nominal = _oscillator(t, theta, _R)
    # E and ZPE increase with wavenumber. Thermal S and Cv decrease.
    lo = _oscillator(tmin, low, _R * (1 - _PPM))[:2] + _oscillator(tmin, high, _R * (1 - _PPM))[2:]
    hi = _oscillator(tmax, high, _R * (1 + _PPM))[:2] + _oscillator(tmax, low, _R * (1 + _PPM))[2:]
    mode.update(zpe_kj_mol=nominal[0] / 1000, entropy_j_mol_k=nominal[3])
    quantities = [
        _envelope(v, l, h, (line,) if i == 0 else (line, temp["line"]))
        for i, (v, l, h) in enumerate(zip(nominal, lo, hi, strict=True))
    ]
    return _envelope(theta, low, high, (line,)), quantities


def _vibration(view, aux):
    total = [Amount(Decimal(0)) for _ in range(4)]
    extra = view["supplemental"]
    for i, m in enumerate(view["modes"]):
        theta, vals = _mode(m, view["temperature"])
        total = [x + y for x, y in zip(total, vals, strict=True)]
        if aux["vib"]:
            compare(
                extra,
                f"theta_{i + 1}",
                f"振型 {i + 1} 温度 = hcν̃/k",
                "K",
                printed(aux["vib"][i]),
                theta,
            )
        if i < len(aux["partial"]):
            _component(extra, f"mode_{i + 1}", f"振型 {i + 1}", aux["partial"][i], *vals[1:])
    compare(
        view["checks"],
        "harmonic_zpe",
        "零点校正 = 全部振型 ZPE 之和",
        "kJ/mol",
        printed(view["terms"][0]["correction"]).by(EH, legacy=True),
        total[0].by(Decimal("0.001")),
        hint="请检查是否缩放了频率、混用其他步骤或修改了波数。",
    )
    _component(view["checks"], "vib", "振动", view["components"][4], *total[1:])
    if aux["zpe"]:
        compare(
            extra, "harmonic_joule", "打印零点能 = 振型复算", "J/mol", printed(aux["zpe"][0]), total[0]
        )
    return total[1:]


def _component(out, key, name, row, e, cv, s):
    for k, l, estimate in (("energy", "热内能", e), ("cv", "Cv", cv), ("entropy", "熵", s)):
        unit = "kcal/mol" if k == "energy" else "cal/(mol·K)"
        factor = Decimal(1) / (CAL * (1000 if k == "energy" else 1))
        compare(
            out,
            key + "_" + k,
            f"{name}{l} = RRHO 复算",
            unit,
            printed(row[k]),
            estimate.by(factor),
            hint="请检查温压、对称数、频率和统计模型是否属于同一份常规气相输出。",
        )


def _translation(view, mass):
    t = printed(view["temperature"])
    p = printed(view["pressure"])
    mi = sum((printed(v) for v in mass), Amount(Decimal(0)))
    m = float(mi.value)

    def entropy(temperature, pressure, total):
        q = (
            (2 * math.pi * total * _U * _KB * temperature / _PLANCK**2) ** 1.5
            * _KB
            * temperature
            / (pressure * 101325)
        )
        return _R * (math.log(q) + 2.5)

    value = entropy(float(t.value), float(p.value), m)
    # The partition function grows with mass and T and falls with pressure.
    lo = entropy(float(t.value - t.error), float(p.value + p.error), float(mi.value - mi.error))
    hi = entropy(float(t.value + t.error), float(p.value - p.error), float(mi.value + mi.error))
    bound = max(hi - value, value - lo) + (abs(value) + 4 * _R) * _PPM
    return _estimate(value, bound, t.lines + mi.lines)


def _rotation(view, aux):
    # Principal moments in u Å². Distances are never exported.
    m = np.asarray([row["value"] for row in aux["mass"]])
    x = positions(aux["xyz"])
    x -= np.average(x, axis=0, weights=m)
    scatter = (x * m[:, None]).T @ x
    moments = np.linalg.eigvalsh(np.trace(scatter) * np.eye(3) - scatter)
    linear = view["linear"]
    if linear:
        moments = moments[-1:]
    require(min(moments) > 0, "转动惯量退化，不能独立核对转动项。")
    temps = _PLANCK**2 / (8 * math.pi**2 * _KB * _U * 1e-20 * moments)
    # For any rotation axis sqrt(I) is a mass-weighted centered norm.
    # Its change from rounding each Cartesian component at six decimals
    # is bounded by the norm of the coordinate errors before centering.
    eps = math.sqrt(3 * m.sum()) * 0.5e-6 / np.sqrt(moments)
    dm = 5e-6 / min(m)
    require(max(eps) < 1e-3, "几何太接近共线，打印精度不足以核对转动热力学。")
    lower = temps * (1 - _PPM) / ((1 + dm) * (1 + eps) ** 2)
    upper = temps * (1 + _PPM) / ((1 - dm) * (1 - eps) ** 2)
    if aux["rot"]:
        for j, r in enumerate(aux["rot"]):
            predicted = _envelope(temps[j], lower[j], upper[j], (view["orientation_line"],))
            compare(
                view["supplemental"],
                f"rot_temp_{j + 1}",
                f"转动温度 {j + 1} = 惯量复算",
                "K",
                printed(r),
                predicted,
            )
    sigma = view["symmetry"]["value"]

    def entropy(t, temperatures):
        if linear:
            return _R * (1 + math.log(t / (temperatures[0] * sigma)))
        return _R * (1.5 + math.log(math.sqrt(math.pi * t**3 / math.prod(temperatures)) / sigma))

    t, tmin, tmax = _interval(view["temperature"])
    value = entropy(t, temps)
    bound = max(entropy(tmax, lower) - value, value - entropy(tmin, upper)) + abs(value) * _PPM
    return _estimate(
        value, bound, (view["temperature"]["line"], view["symmetry"]["line"], view["orientation_line"])
    )


def reconcile(view, aux):
    view.update(constants=CONSTANTS)
    temp = printed(view["temperature"])
    totals = _vibration(view, aux)
    for key, name, row, factor, entropy in (
        ("trans", "平动", view["components"][2], Decimal("1.5"), _translation(view, aux["mass"])),
        (
            "rot",
            "转动",
            view["components"][3],
            Decimal(1 if view["linear"] else "1.5"),
            _rotation(view, aux),
        ),
    ):
        cv = Amount(factor * R, factor * R * LEGACY, (view["temperature"]["line"],))
        parts = (temp * cv, cv, entropy)
        _component(view["supplemental"], key, name, row, *parts)
        totals = [x + y for x, y in zip(totals, parts, strict=True)]
    # Independent from adding already rounded kcal and cal columns. Closed
    # shell singlets contribute neither electronic thermal energy nor entropy.
    _component(view["supplemental"], "rrho", "总计", view["components"][0], *totals)
