"""Prepare and cross-check the public data of one seven-point CP2K volume scan."""

from __future__ import annotations

import math
import re
from decimal import Decimal
from itertools import product

import numpy as np

from .chemistry.context import position
from .chemistry.periodic import check_cell, cp2k_text, mesh
from .storage import Conflict

RATIOS = dict(zip("abcdefg", range(94, 107, 2), strict=True))
TIMEOUT = 300 * len(RATIOS)
LIMIT = 80 * 1024**2
_BULK_ONLY = re.compile(
    r"层状|层间|单层|双层|多层|真空|簇|纳米片|孤立分子|纳米线|一维|二维|低维|纳米管|"
    r"金属态|磁序|铁磁|磁矩|metallic|fermi.surface|spin.polar|表面|薄层|薄膜|吸附|界面|孤立原子|气相|非周期|石墨烯|"
    r"vacuum|slab|surface|interface|adsorp|adsorb|monolayer|bilayer|layered|multilayer|"
    r"thin.film|graphene|nano(?:sheet|wire|tube)|clusters?|isolated|non.?periodic|"
    r"\b(?:0d|1d|2d|gas.phase|layers?|sheet|film)\b",
    re.ASCII | re.IGNORECASE,
)
WARNINGS = (
    "请核实三维体相、中性、非磁性且整数占据。含真空、层、表面、孤立簇和金属不适用。",
    "94%–106% 表示体积比。保持形状与分数坐标，晶格各轴和坐标同乘体积比的立方根，不松弛原子。",
    "七个独立单点串行执行，每点最多 300 秒，合计最多 2100 秒。失败或取消后停止，不给整批相对能、最低点或拟合。",
    "采用原晶胞的整数 k 网格，实际倒空间间距随体积变化。500/60 Ry、基组和赝势保持不变，仍需单独检查数值收敛。",
    "最低采样点只在本批内比较。曲率估计受窗口、温度与未松弛内坐标影响，不代表实验体积模量、热力学稳定性或相变。",
)


def _empty_layer(system):
    # Fractional phase modulo one is a periodic coordinate along a plane normal,
    # including for skew cells. Skip equivalent opposite signs and (0,0,0).
    inv = np.linalg.inv(system["cell"])
    frac = np.array([position(a) for a in system["atoms"]]) @ inv
    for normal in product((-1, 0, 1), repeat=3):
        if normal <= (0, 0, 0):
            continue
        phases = np.sort(np.remainder(frac @ normal, 1))
        gaps = np.diff(phases, append=phases[0] + 1)
        if max(gaps) / np.linalg.norm(inv @ normal) >= 6.0:
            return True
    return False


def _scaled(system, factor):
    return {
        **system,
        "cell": [[x * factor for x in row] for row in system["cell"]],
        "atoms": [{**a, **{axis: a[axis] * factor for axis in "xyz"}} for a in system["atoms"]],
    }


def prepare(ctx, d3, original):
    """Rebuild decks independently. Only scale geometry and label non-reference points."""
    system = ctx.systems[0]
    raw = system["source_system"]["text"]
    title = (
        raw.partition("\n")[0]
        if system["format"] == "poscar"
        else next(
            (
                line.strip()[5:].replace("_", " ")
                for line in raw.splitlines()
                if line.strip().lower().startswith("data_")
            ),
            "",
        )
    )
    if _BULK_ONLY.search(ctx.text) or _BULK_ONLY.search(title):
        raise Conflict("体积扫描只适用三维体相。请核对体系名称、方向与晶胞，排除层、真空和孤立簇。")
    cell = system["cell"]
    reference = round(float(np.dot(cell[0], np.cross(cell[1], cell[2]))), 12)
    sizes = mesh(cell)
    count = math.prod(sizes)
    if not 1 <= count <= 512:
        raise Conflict(f"参考晶胞的整数 k 网格需要 {count} 点，超出 512 名义点上限。")
    points, decks = [], {}
    scheme = b"      SCHEME MONKHORST-PACK "
    fixed = scheme + " ".join(map(str, sizes)).encode("ascii")
    for label, percent in RATIOS.items():
        ratio = percent / 100
        factor = ratio ** (1 / 3)
        size = round(reference * ratio, 12)
        if not 0 < size <= 1000:
            raise Conflict(f"体积 {percent}% 对应 {size:.10g} Å³，七点均须大于零且不超过 1000 Å³。")
        state = _scaled(system, factor)
        errors = check_cell(state)
        if errors:
            raise Conflict(f"体积 {percent}% 的晶胞不适用。{errors[0]}")
        if _empty_layer(state):
            raise Conflict(
                f"体积 {percent}% 的低指数晶面法向出现至少 6 Å 的原子投影空隙。"
                "为避免把真空层当作体相压缩，暂不支持。多孔晶体请另行核实。"
            )
        norms = np.linalg.norm(2 * math.pi * np.linalg.inv(state["cell"]).T, axis=1)
        points.append(
            {
                "id": label,
                "cutoff_ry": 500,
                "rel_cutoff_ry": 60,
                "volume_percent": percent,
                "scale": factor,
                "volume_a3": size,
                "k_mesh": sizes,
                "spacing_inv_a": [round(float(x) / n, 12) for x, n in zip(norms, sizes, strict=True)],
                "nominal_points": count,
            }
        )
        if percent == 100:
            decks[label] = original
            continue
        raw = cp2k_text(state, d3).encode("ascii")
        raw, named = re.subn(rb"(?m)^  PROJECT mw_s1_(pbe|d3)$", rb"\g<0>_v_" + label.encode(), raw)
        raw, locked = re.subn(rb"(?m)^      SCHEME MONKHORST-PACK \d+ \d+ \d+$", fixed, raw)
        if named != 1 or locked != 1:
            raise Conflict("无法固定七点的作业名和原始 k 网格。")
        decks[label] = raw
    return reference, points, decks


def _check(condition):
    if not condition:
        raise Conflict("七点体积、能量、原子力或拟合口径不符。请重新核对原始输入与日志。")


def _number(x):
    return type(x) in (float, int) and math.isfinite(x)


def _fit(info, rows):
    _check(isinstance(info, dict) and type(info["valid"]) is bool and isinstance(info["reason"], str))
    volume, modulus, rms = info["volume0_a3"], info["bulk_modulus_gpa"], info["rms_mev_per_atom"]
    _check(rms is None or (_number(rms) and rms >= 0))
    if not info["valid"]:
        _check(volume is None and modulus is None and info["reason"].strip())
        return
    _check(_number(volume) and rows[0]["volume_a3"] < volume < rows[-1]["volume_a3"])
    _check(_number(modulus) and modulus > 0 and rms is not None)
    values = [Decimal(r["energy_eh_printed"]) for r in rows]
    _check(values.count(min(values)) == 1 and min(values) < min(values[0], values[-1]))


def validate(source, summary, report, files):
    """Check joins, units, minimum and availability before exposing even a replayed result."""
    _check(report["format"] == "molweave-cp2k-volume-v1")
    _check(report["timeout_s"] == TIMEOUT and report["point_timeout_s"] == 300)
    for key in ("plan_id", "method", "basis", "atom_count", "elements", "charge", "multiplicity"):
        _check(source[key] == report[key])
    rows = summary["points"]
    ok = summary["status"] == "success"
    _check(summary["status"] in ("success", "failed", "cancelled"))
    _check(len(rows) == 7 and ("volume.svg" in files) == ok)
    for row, point, raw in zip(rows, source["points"], report["points"], strict=True):
        _check(all(row[k] == v for k, v in point.items()))
        _check(all(row[k] == raw[k] for k in row))
        if row["status"] != "success":
            _check(not ok)
            continue
        _check(_number(row["energy_eh"]) and row["energy_eh"] == float(row["energy_eh_printed"]))
        forces = raw["force_vectors_eh_per_bohr"]
        _check(len(forces) == source["atom_count"])
        norms = [math.hypot(*f) * 27.211386245981 / 0.529177210544 for f in forces]
        atom = row["max_force_atom"]
        _check(type(atom) is int and 1 <= atom <= len(norms) and _number(row["max_force_ev_a"]))
        for val in (max(norms), norms[atom - 1]):
            _check(math.isclose(row["max_force_ev_a"], val, rel_tol=1e-12, abs_tol=1e-15))
    if not ok:
        _check(summary["minimum_ids"] == [] and summary["fit"] is summary["central_fit"] is None)
        _check(all(r["relative_mev_per_atom"] is None for r in rows))
        return
    values = [Decimal(r["energy_eh_printed"]) for r in rows]
    low = min(values)
    _check(summary["minimum_ids"] == [r["id"] for r, e in zip(rows, values, strict=True) if e == low])
    for row, energy in zip(rows, values, strict=True):
        delta = float((energy - low) * Decimal("27211.386245981") / source["atom_count"])
        _check(math.isclose(row["relative_mev_per_atom"], delta, rel_tol=1e-12, abs_tol=1e-13))
    _fit(summary["fit"], rows)
    _fit(summary["central_fit"], rows[1:-1])
    _check(summary["fit"]["valid"] or not summary["central_fit"]["valid"])
