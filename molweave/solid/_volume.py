"""Hydrostatic strain at fixed fractional positions and fixed Monkhorst–Pack integers."""

from __future__ import annotations

import math
import re
from itertools import product

from ._grid_setup import _original

PERCENT = dict(zip("abcdefg", range(94, 107, 2), strict=True))
V_FORMAT = "molweave-cp2k-volume-v1"
V_TIMEOUT = 2100
V_FIELDS = ("volume_percent", "scale", "volume_a3", "k_mesh", "spacing_inv_a", "nominal_points")
_NONBULK = re.compile(
    r"真空|簇|薄层|单层|双层|多层|层状|层间|表面|薄膜|纳米[片线管]|界面|吸附|孤立分子|孤立原子|"
    r"低维|二维|一维|石墨烯|气相|非周期|金属态|费米面|铁磁|磁序|磁矩|vacuum|cluster|surface|"
    r"interface|monolayer|bilayer|multilayer|slab|thin.film|isolated|non.?periodic|nano(?:sheet|wire|tube)|"
    r"adsorp|adsorb|graphene|\b(?:metallic|[012]d|layered|layers?|gas.phase|sheet|film)\b|fermi.surface|spin.polar",
    re.IGNORECASE | re.ASCII,
)


def _check_bulk(project, plan):
    from molweave import __version__
    from molweave.chemistry import propose_plans
    from molweave.chemistry.context import context

    ctx = context(project)
    source = project["systems"][0]
    title = source["text"].splitlines()[0] if source["format"] == "poscar" else ""
    if _NONBULK.search(ctx.text) or _NONBULK.search(title):
        raise ValueError("体积扫描仅支持三维非金属、非磁性体相晶胞，不能缩放团簇、层、表面或真空。")
    if ctx.legacy:
        current = propose_plans({**project, "version": __version__})
        if not any(p["id"] == plan["id"] and p["ready"] for p in current):
            raise ValueError("旧方案不符合当前体相条件，请重新检查周期性、金属性和自旋。")


def _check_gaps(cell, atoms):
    """Conservative vacuum screen on 13 reciprocal normals, including wrapped gaps."""
    import numpy as np

    from molweave.chemistry.context import position

    inverse = np.linalg.inv(cell)
    fractional = np.asarray([position(a) for a in atoms]) @ inverse
    for hkl in product((-1, 0, 1), repeat=3):
        if hkl <= (0, 0, 0):
            continue
        ordered = np.sort((fractional @ hkl) % 1)
        gap = max(np.diff(ordered, append=ordered[0] + 1))
        if gap / np.linalg.norm(inverse @ hkl) >= 6:
            raise ValueError(f"沿 {hkl} 晶面法向有至少 6 Å 的空隙，疑似真空层，请核对体相模型。")


def _scaled(structure, scale):
    from molweave.chemistry.context import check_atoms, position
    from molweave.chemistry.periodic import check_cell

    cell = [[v * scale for v in row] for row in structure["cell"]]
    atoms = [{**a, **{axis: a[axis] * scale for axis in "xyz"}} for a in structure["atoms"]]
    check_atoms(atoms)
    errors = check_cell({**structure, "cell": cell, "atoms": atoms})
    if errors:
        raise ValueError(errors[0])
    if any(math.dist(position(a), position(b)) < 0.35 for i, a in enumerate(atoms) for b in atoms[:i]):
        raise ValueError("原子间距小于 0.35 Å。")
    _check_gaps(cell, atoms)
    return cell, atoms


def _deck(original, label, cell, atoms):
    """Only replace the three CELL vectors and COORD atom rows, never the k mesh."""
    from molweave.chemistry.context import position

    def row(key, xyz):
        return f"      {key} " + " ".join(f"{value:.12f}" for value in xyz)

    lines = original.decode("ascii").splitlines()
    start = lines.index("      PERIODIC XYZ") + 1
    xyz = lines.index("      UNIT angstrom") + 1
    if lines[start + 3] != "    &END CELL" or lines[xyz + len(atoms)] != "    &END COORD":
        raise ValueError("无法定位规范晶胞和原子坐标。")
    lines[start : start + 3] = [row(key, v) for key, v in zip("ABC", cell, strict=True)]
    lines[xyz : xyz + len(atoms)] = [row(a["element"], position(a)) for a in atoms]
    if label != "d":
        lines[1] += "_v_" + label
    raw = ("\n".join(lines) + "\n").encode("ascii")
    if label == "d" and raw != original:
        raise ValueError("100% 参考点与规范单点不一致。")
    return raw


def volume_recipe(project, plan):
    import numpy as np

    from molweave.chemistry.periodic import mesh

    try:
        original = _original(project, plan)
        structure = project["structures"][0]
        _check_bulk(project, plan)
        cell = structure["cell"]
        vref = round(float(np.dot(cell[0], np.cross(cell[1], cell[2]))), 12)
        kmesh = mesh(cell, 0.32)
        scheme = "      SCHEME MONKHORST-PACK " + " ".join(map(str, kmesh))
        name = b"  PROJECT mw_s1_" + (b"d3" if plan["id"] == "cp2k-pbe-d3" else b"pbe")
        if (
            original.splitlines()[1] != name
            or original.splitlines().count(scheme.encode()) != 1
            or original.count(b"      CUTOFF 500\n      REL_CUTOFF 60\n") != 1
            or not 1 <= math.prod(kmesh) <= 512
        ):
            raise ValueError("体积扫描需要规范的周期单点和不超过 512 点的参考 k 网格。")
        decks, points = {}, {}
        for label, pct in PERCENT.items():
            ratio = pct / 100.0
            scale = ratio ** (1.0 / 3.0)
            volume = round(vref * ratio, 12)
            if not 0 < volume <= 1000:
                raise ValueError(f"{pct}% 体积超出允许范围 (0, 1000] Å³。七点扫描未执行。")
            try:
                scaled, atoms = _scaled(structure, scale)
            except ValueError as exc:
                raise ValueError(f"{pct}% 体积点无法使用。{exc}") from exc
            reciprocal = 2 * math.pi * np.linalg.inv(scaled).T
            norms = np.linalg.norm(reciprocal, axis=1)
            decks[label] = _deck(original, label, scaled, atoms)
            points[label] = {
                "volume_percent": pct,
                "scale": scale,
                "volume_a3": volume,
                "k_mesh": kmesh.copy(),
                "spacing_inv_a": [round(float(x) / n, 12) for x, n in zip(norms, kmesh, strict=True)],
                "nominal_points": math.prod(kmesh),
            }
        return decks, points
    except (
        KeyError,
        IndexError,
        TypeError,
        AttributeError,
        ArithmeticError,
        np.linalg.LinAlgError,
    ) as exc:
        raise ValueError("无法从当前晶胞和方案重建七点体积输入。") from exc


def volume_inputs(project: dict, plan: dict) -> dict[str, bytes]:
    """Build a complete, validated series before any program can start."""
    return volume_recipe(project, plan)[0]
