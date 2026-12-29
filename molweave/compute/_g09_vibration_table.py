"""G09 standard-precision columns and physical checks at the printed precision."""

from __future__ import annotations

import re

import numpy as np


class InvalidVibration(ValueError):
    """Safe to show. Never interpolate input text in these errors."""


_HEADER = (
    "Harmonic frequencies (cm**-1), IR intensities (KM/Mole), Raman scattering",
    "activities (A**4/AMU), depolarization ratios for plane and unpolarized",
    "incident light, reduced masses (AMU), force constants (mDyne/A),",
    "and normal coordinates:",
)
_LABELS = (
    "Frequencies",
    "Red. masses",
    "Frc consts",
    "IR Inten",
    "Raman Activ",
    "Depolar (P)",
    "Depolar (U)",
)
_NUMBER = re.compile(r"-?[0-9]{1,8}\.[0-9]{4}")
_VECTOR = re.compile(r"-?[01]\.[0-9]{2}")
_SYMMETRY = re.compile(
    r"(?:[A-HILMSTX?]|SG|PI|DL|PH|SIGMA|DELTA)[0-9]?(?:G|U)?(?:['\x22]{1,2}|[+-])?",
    re.ASCII | re.IGNORECASE,
)


def _bad(i, reason):
    raise InvalidVibration(f"第 {i + 1} 行附近{reason}，请检查原始标准精度 Freq 输出。")


def _values(lines, i, label, size):
    head, sep, tail = lines[i].partition("--")
    tokens = tail.split()
    if (
        not sep
        or " ".join(head.split()) != label
        or len(tokens) != size
        or not all(_NUMBER.fullmatch(t) for t in tokens)
    ):
        _bad(i, "缺少完整的 " + label + " 列或数值格式不符")
    return list(map(float, tokens))


def _check_mode(mode, masses, xyz):
    """Use rounding intervals, not exact floating equality, for printed columns."""
    i = mode["line"] - 1
    f, mu, k = mode["frequency_cm1"], mode["reduced_mass_u"], mode["force_constant_mdyne_a"]
    if abs(f) > 50000 or not 0 < mu <= 300 or mode["ir_km_mol"] < 0 or (mode["raman_a4_amu"] or 0) < 0:
        _bad(i, "波数、质量、IR 强度或 Raman 活性越界")
    # 1 mDyne/A = 100 N/m. k = sign(f) (2*pi*c*f)^2 * mu. Allow rounding
    # of all three 4-decimal columns and older physical constants.
    coeff = (2 * np.pi * 29979245800) ** 2 * 1.66053906660e-29
    predicted = coeff * abs(f) * f * mu
    rounding = 0.00005 + coeff * ((abs(f) + 0.00005) ** 2 * (mu + 0.00005) - f * f * mu)
    if abs(predicted - k) > rounding + abs(predicted) * 5e-6:
        _bad(i, "波数、约化质量与力常数不自洽")
    v = np.asarray(mode["displacements"])
    lo = np.maximum(np.abs(v) - 0.005, 0) ** 2
    hi = (np.abs(v) + 0.005) ** 2
    if not (
        lo.sum() <= 1 <= hi.sum()
        and (lo.sum(axis=1) @ masses) - 0.00006 <= mu <= (hi.sum(axis=1) @ masses) + 0.00006
    ):
        _bad(i, "位移归一或质量与打印精度不符")
    # Normal displacements must be orthogonal to rigid translations and
    # rotations in this orientation. Each printed component has ±0.005 error.
    if np.max(abs(masses @ v)) > 0.00501 * masses.sum():
        _bad(i, "位移与整体平移不相容")
    torque = masses @ np.cross(xyz, v)
    radius = masses @ abs(xyz)
    if np.any(abs(torque) > 0.00501 * (radius.sum() - radius) + 0.000003 * masses.sum()):
        _bad(i, "位移与标准取向的转动投影不符")


def _orthogonal(modes, masses):
    # Compare printed vectors in the mass metric. Bound the change in each
    # pairwise dot product by independent half-last-place errors.
    v = np.array([m["displacements"] for m in modes]).reshape(len(modes), -1)
    weights = np.repeat(masses, 3)
    delta = 0.005 * (abs(v) @ weights)
    bounds = delta[:, None] + delta[None, :] + 0.005**2 * weights.sum() + 0.00001
    dot = (v * weights) @ v.T
    np.fill_diagonal(dot, 0)
    if np.any(abs(dot) > bounds) or len({tuple(row) for row in v}) != len(v):
        raise InvalidVibration("振动列重复或不符合质量加权正交性，请核对位移表。")


def _block(lines, i, numbers, start, size, has_raman):
    ids = lines[i].split()
    if ids != [str(j) for j in range(start, start + size)]:
        _bad(i, "振型编号缺失、重复或次序不符")
    symmetry = lines[i + 1].split()
    if len(symmetry) != size or not all(_SYMMETRY.fullmatch(s) for s in symmetry):
        _bad(i + 1, "对称性标签或列数异常")
    first = i + 2
    freq, mass, force, ir = [
        _values(lines, first + j, label, size) for j, label in enumerate(_LABELS[:4])
    ]
    i = first + 4
    raman = [None] * size
    if lines[i].startswith("Raman Activ"):
        raman, p, u = [_values(lines, i + j, label, size) for j, label in enumerate(_LABELS[4:])]
        if min(p + u) < 0 or max(p + u) > 1:
            _bad(i, "退偏比异常")
        i += 3
    if has_raman is not None and has_raman != (raman[0] is not None):
        _bad(i, "Raman 列不完整")
    if lines[i].split() != ["Atom", "AN"] + ["X", "Y", "Z"] * size:
        _bad(i, "缺少对应的逐原子 X/Y/Z 位移表头")
    i += 1
    vectors = [[] for _ in ids]
    for j, z in enumerate(numbers):
        fields = lines[i + j].split()
        if (
            fields[:2] != [str(j + 1), str(z)]
            or len(fields) != 2 + 3 * size
            or not all(_VECTOR.fullmatch(t) for t in fields[2:])
        ):
            _bad(i + j, "位移行与标准取向原子序、元素或列数不符")
        for k, vector in enumerate(vectors):
            vector.append(list(map(float, fields[2 + 3 * k : 5 + 3 * k])))
    block = [
        {
            "index": start + k,
            "symmetry": symmetry[k],
            "frequency_cm1": freq[k],
            "ir_km_mol": ir[k],
            "raman_a4_amu": raman[k],
            "reduced_mass_u": mass[k],
            "force_constant_mdyne_a": force[k],
            "displacements": vectors[k],
            "line": first + 1,
            "first_atom_line": i + 1,
            "last_atom_line": i + len(numbers),
        }
        for k in range(size)
    ]
    return block, i + len(numbers)


def read_modes(lines, table, thermo, numbers, xyz, masses, count):
    for j, label in enumerate(_HEADER):
        if " ".join(lines[table + j].split()) != label:
            _bad(table + j, "谐振表头、单位或精度不符")
    i = table + len(_HEADER)
    modes = []
    while len(modes) < count:
        raman = modes[0]["raman_a4_amu"] is not None if modes else None
        block, i = _block(lines, i, numbers, len(modes) + 1, min(3, count - len(modes)), raman)
        for mode in block:
            if modes and mode["frequency_cm1"] < modes[-1]["frequency_cm1"]:
                _bad(mode["line"] - 1, "波数与振型次序不符")
            _check_mode(mode, masses, xyz)
            modes.append(mode)
    if [x for x in lines[i:thermo] if x and not re.fullmatch("-{5,}", x)] or i > thermo:
        _bad(i, "预期振型数与实际不符或有额外位移行")
    if any(
        not table <= j < i and (s.startswith(_LABELS) or re.match(r"Atom\s+AN\s+X\b", s))
        for j, s in enumerate(lines)
    ):
        raise InvalidVibration("在完整振动表以外发现额外频率或位移列。")
    _orthogonal(modes, masses)
    for mode in modes:
        f = mode["frequency_cm1"]
        mode["near_indices"] = [
            m["index"]
            for m in modes
            if m is not mode
            and f > 0
            and m["frequency_cm1"] > 0
            and abs(round(f * 1e4) - round(m["frequency_cm1"] * 1e4)) <= 50_000
        ]
    return modes
