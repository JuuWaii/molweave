"""Differences of two independently replayed, single-conformer RRHO results.

The public service builds *both* inputs from archives.  This module accepts no
project, index, request payload, coordinate mapping or optional solver.
"""

from __future__ import annotations

import math
from collections import Counter
from decimal import Decimal, localcontext
from itertools import combinations

from ..visual.prepare import _formula
from . import _harmonic

KJ_PER_EH = Decimal("2625.49964")
PROTOCOL = (
    "method",
    "basis",
    "medium",
    "tblite_version",
    "source_precision",
    "relaxation_force_threshold_eh_bohr",
    "accuracy",
    "max_iter",
    "electronic_temperature_k",
    "steps_angstrom",
)
FIELDS = (
    ("model_eh", "归档模型能量", "Eh"),
    ("model", "归档模型能量", "kJ/mol"),
    ("zpe", "零点能 ZPE", "kJ/mol"),
    ("model_zpe", "模型 + ZPE", "kJ/mol"),
    ("u", "内能校正 U", "kJ/mol"),
    ("model_u", "模型 + U 校正", "kJ/mol"),
    ("h", "焓校正 H", "kJ/mol"),
    ("model_h", "模型 + H 校正", "kJ/mol"),
    ("s", "摩尔熵 S", "J/(mol·K)"),
    ("minus_ts", "熵项 −TS", "kJ/mol"),
    ("g", "吉布斯能校正 G", "kJ/mol"),
    ("model_g", "模型 + G 校正", "kJ/mol"),
)
TERMS = {"zpe": "zpe_kj_mol", "u": "u_kj_mol", "h": "h_kj_mol", "s": "s_j_mol_k"}


class Incompatible(ValueError):
    """Actionable choice, as opposed to a damaged source."""


def _composition(v):
    counts = Counter((atom["element"], atom["mass_amu"]) for atom in v["atoms"])
    if sum(counts.values()) != v["atom_count"] or any(
        mass != _harmonic.MASS[symbol] for symbol, mass in counts
    ):
        raise Incompatible("请核对元素和原质量，不能使用同位素重算或不完整的记录。")
    return counts


def _compatible(a, b):
    x, y = a["source"], b["source"]
    if x["run_id"] == y["run_id"]:
        raise Incompatible("请选不同的频率运行，同一记录不能与自身比较。")
    if x["charge"] != y["charge"] or x["multiplicity"] != y["multiplicity"]:
        raise Incompatible("总电荷或自旋多重度不同，请另选同一电子态的记录。")
    if (
        any(x[k] != y[k] for k in PROTOCOL)
        or a["mass_source"] != b["mass_source"]
        or a["constants"] != b["constants"]
        or x["medium"] != "gas"
        or x["multiplicity"] != 1
        or x["source_precision"] != "tight"
    ):
        raise Incompatible("请核对气相方法、tblite 版本、步长、质量来源与精细松弛条件。")
    if _composition(a) != _composition(b):
        raise Incompatible("元素计数或原质量组成不同，请另选相同组成的气相分子。")
    if any(a["conditions"][k] != b["conditions"][k] for k in ("temperature_k", "pressure_kpa")):
        raise Incompatible("两份记录必须使用相同温度和分压。")


def _points(v):
    return sorted((atom["element"], tuple(atom["xyz_angstrom"])) for atom in v["atoms"])


def _distances(points):
    # Unordered, element-labelled distance spectrum only. Coincidence cannot
    # establish a bijection, handedness or even connectivity.
    return sorted((min(i, j), max(i, j), math.dist(x, y)) for (i, x), (j, y) in combinations(points, 2))


def _geometry(a, b, warnings):
    pa, pb = _points(a), _points(b)
    if pa == pb:
        warnings.append("A、B 的元素和坐标点集完全相同（不计行序），请检查是否重复选取同一几何。")
        return True
    if all(
        x[:2] == y[:2] and abs(x[2] - y[2]) <= 1e-8
        for x, y in zip(_distances(pa), _distances(pb), strict=True)
    ):
        warnings.append(
            "两份按元素分组的成对距离在 10⁻⁸ Å 内一致，可能仅改变了取向或存在镜像。请核实是否重复。"
        )
    return False


def _decimal(value):
    if type(value) not in (float, int) or not math.isfinite(value):
        raise ValueError("热校正读数无效。")
    return Decimal(str(value))


def _energies(eh, terms, t):
    model = eh * KJ_PER_EH
    minus_ts = -t * terms["s"] / 1000
    out = {**terms, "model_eh": eh, "model": model, "minus_ts": minus_ts, "g": terms["h"] + minus_ts}
    for key in ("zpe", "u", "h", "g"):
        out["model_" + key] = model + out[key]
    return out


def _values(view, t):
    terms = {k: _decimal(view["totals"][field]) for k, field in TERMS.items()}
    return _energies(_decimal(view["source"]["energy_eh"]), terms, t)


def terms_by_side(a, b):
    """Two Decimal columns and their unrounded B−A before display or energy substitution."""
    # Subtract corresponding terms first. A common ideal-gas pressure term
    # cancels here, even when summing it into S first would lose a small ΔS.
    with localcontext() as ctx:
        ctx.prec = 48
        t = _decimal(a["conditions"]["temperature_k"])
        x, y = _values(a, t), _values(b, t)
        pieces = []
        for left, right in zip(a["components"], b["components"], strict=True):
            if left["key"] != right["key"]:
                raise ValueError("热校正分项不一致。")
            terms = {k: _decimal(right[f]) - _decimal(left[f]) for k, f in TERMS.items()}
            pieces.append(terms)
        totals = {k: sum(part[k] for part in pieces) for k in TERMS}
        delta = _energies(y["model_eh"] - x["model_eh"], totals, t)
        return x, y, delta


def _differences(a, b):
    x, y, delta = terms_by_side(a, b)
    rows = [
        {
            "key": k,
            "label": label,
            "unit": unit,
            "a": float(x[k]),
            "b": float(y[k]),
            "delta": float(delta[k]),
        }
        for k, label, unit in FIELDS
    ]
    if not all(math.isfinite(row[key]) for row in rows for key in ("a", "b", "delta")):
        raise ValueError("热校正差值超出范围。")
    return rows


def compare(a, b):
    """Build a directed B−A assessment from two reviewed views, never from drawn labels."""
    _compatible(a, b)
    warnings = [
        f"{label} · {warning}" for label, v in (("A", a), ("B", b)) for warning in v["warnings"]
    ]
    identical = _geometry(a, b, warnings)
    if a["conditions"]["symmetry_number"] != b["conditions"]["symmetry_number"]:
        warnings.append("两份外部转动对称数不同，会改变转动熵。请分别核实。")
    if a["linear"] != b["linear"]:
        warnings.append("两份几何的线性判别不同，转动和振动自由度不同。请确认可比性。")
    blockers = [f"{label} · {reason}" for label, v in (("A", a), ("B", b)) for reason in v["blockers"]]
    ready = a["ready"] and b["ready"] and not blockers
    return {
        "direction": "B-A",
        "ready": ready,
        "formula": _formula([atom["element"] for atom in a["atoms"]]),
        "identical_geometry": identical,
        "warnings": warnings,
        "blockers": blockers,
        "eh_to_kj_mol": float(KJ_PER_EH),
        "a": a,
        "b": b,
        "rows": _differences(a, b) if ready else [],
    }
