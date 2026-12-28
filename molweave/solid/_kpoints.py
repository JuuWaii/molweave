"""Three nominal Monkhorst–Pack meshes for one fixed periodic ENERGY_FORCE input."""

from __future__ import annotations

import math
import re

from ._grid_setup import _original
from ._log import _real

TARGETS = {"a": 0.40, "b": 0.32, "c": 0.24}
PAIRS = (("a", "b"), ("b", "c"), ("a", "c"))
K_FIELDS = ("k_mesh", "target_spacing_inv_a", "spacing_inv_a", "nominal_points")
K_FORMAT = "molweave-cp2k-kpoints-v1"
K_TIMEOUT = 900


def _levels(cell):
    import numpy as np

    from molweave.chemistry.periodic import mesh

    matrix = np.asarray(cell, dtype=float)
    if matrix.shape != (3, 3) or not np.isfinite(matrix).all():
        raise ValueError("k 点采样需要完整且有限的三维晶格向量。")
    volume = float(np.dot(matrix[0], np.cross(matrix[1], matrix[2])))
    if not 0 < volume <= 1000:
        raise ValueError("k 点采样要求右手晶格且晶胞体积在 (0, 1000] Å³ 内。")
    norms = np.linalg.norm(2 * math.pi * np.linalg.inv(matrix).T, axis=1)
    levels = {}
    previous = None
    for label, target in TARGETS.items():
        counts = mesh(cell, spacing=target)
        size = math.prod(counts)
        shape = "×".join(map(str, counts))
        if not 1 <= size <= 512:
            raise ValueError(
                f"k 点 {label} 档 {target:.2f} Å⁻¹ 得到 {shape}，名义 {size} 点，超出 512 点上限。"
            )
        if previous and levels[previous]["k_mesh"] == counts:
            raise ValueError(f"k 点 {previous}、{label} 档向上取整后同为 {shape}，无法做三档独立对照。")
        levels[label] = {
            "k_mesh": counts,
            "target_spacing_inv_a": target,
            "spacing_inv_a": [round(float(x) / n, 12) for x, n in zip(norms, counts, strict=True)],
            "nominal_points": size,
        }
        previous = label
    return levels


def recipe(project, plan):
    """Regenerate the baseline, allowing only PROJECT and SCHEME to differ."""
    import numpy as np

    from molweave import __version__
    from molweave.chemistry import propose_plans
    from molweave.chemistry.context import context

    try:
        ctx = context(project)
        if ctx.has(
            r"表面|薄层|单层|薄膜|界面|吸附|二维|石墨烯|金属态|费米面|铁磁|磁序|磁矩|"
            r"surface|monolayer|slab|thin.film|adsorp|adsorb|graphene|\bmetallic\b|fermi.surface|spin.polar",
            all_text=True,
        ):
            raise ValueError("k 点采样仅支持非金属、非磁性的三维体相晶胞。")
        if ctx.legacy:
            current = propose_plans({**project, "version": __version__})
            if not any(p["id"] == plan["id"] and p["ready"] for p in current):
                raise ValueError("旧方案不符合当前 k 点采样条件，请重新检查周期性、金属性和自旋。")
        levels = _levels(project["structures"][0]["cell"])
        original = _original(project, plan)
        name = b"  PROJECT mw_s1_" + (b"d3" if plan["id"] == "cp2k-pbe-d3" else b"pbe")
        if (
            original.count(name + b"\n") != 1
            or original.count(b"    &MGRID\n      CUTOFF 500\n      REL_CUTOFF 60\n    &END MGRID\n")
            != 1
        ):
            raise ValueError("CP2K k 点采样需规范的 500/60 Ry 输入。")

        def block(level):
            counts = " ".join(map(str, level["k_mesh"]))
            return f"    &KPOINTS\n      SCHEME MONKHORST-PACK {counts}\n    &END KPOINTS\n".encode()

        standard = block(levels["b"])
        if original.count(standard) != 1 or original.count(b"SCHEME MONKHORST-PACK ") != 1:
            raise ValueError("规范单点的 k 网格与 0.32 Å⁻¹ 中档不一致。")
        decks = {
            key: original.replace(name + b"\n", name + b"_k_" + key.encode() + b"\n").replace(
                standard, block(level)
            )
            for key, level in levels.items()
        }
        return decks, levels
    except (
        KeyError,
        IndexError,
        AttributeError,
        TypeError,
        ArithmeticError,
        np.linalg.LinAlgError,
    ) as exc:
        raise ValueError("无法从当前晶胞与方案重建三档 k 点输入。") from exc


def kpoint_inputs(project: dict, plan: dict) -> dict[str, bytes]:
    """No engine, stored inputs or writable path required."""
    return recipe(project, plan)[0]


def check_sampling(lines, payload, sample, *, max_points=512):
    """Check the printed grid, including multiplicities of every k ↔ −k pair."""
    from molweave.chemistry.periodic import VALENCE

    coords = payload.partition(b"UNIT angstrom\n")[2].partition(b"&END COORD")[0]
    electrons = sum(VALENCE[row.split()[0].decode()] for row in coords.splitlines() if row.strip())
    vectors = {}
    declared = None
    table = False
    mesh = sample["k_mesh"]
    nominal = sample["nominal_points"]
    if (
        len(mesh) != 3
        or not all(type(n) is int and n > 0 for n in mesh)
        or not 1 <= math.prod(mesh) == nominal <= max_points
    ):
        raise ValueError
    for raw in lines:
        line = " ".join(raw.split())
        if line.startswith("Number of electrons:") and line != f"Number of electrons: {electrons}":
            raise ValueError
        if (
            line.startswith("Number of occupied orbitals:")
            and line != f"Number of occupied orbitals: {electrons // 2}"
        ):
            raise ValueError
        if line.startswith(("BRILLOUIN| List of Kpoints", "List of Kpoints")):
            # The count is the last field. CP2K can print a unit label before it.
            count = line.rsplit(" ", 1)[-1]
            if declared is not None or table or not re.fullmatch(r"[1-9][0-9]{0,3}", count):
                raise ValueError
            declared = int(count)
            if not (nominal + 1) // 2 <= declared <= nominal:
                raise ValueError
            continue
        if not line.startswith("BRILLOUIN| "):
            continue
        if line == "BRILLOUIN| Number Weight X Y Z":
            if table:
                raise ValueError
            table = True
            continue
        if line.startswith("BRILLOUIN| K-Point point group symmetrization ") and not line.endswith(
            " OFF"
        ):
            raise ValueError
        fields = line.split()[1:]
        if not fields[0].isdigit():
            continue
        if not table or len(fields) != 5 or fields[0] != str(len(vectors) + 1):
            raise ValueError
        weight = _real(fields[1])
        xyz = tuple(_real(value) for value in fields[2:])
        multiplicity = round(weight * nominal)
        if multiplicity not in (1, 2) or abs(weight - multiplicity / nominal) > 5.00001e-6:
            raise ValueError
        indices = []
        for x, n in zip(xyz, mesh, strict=True):
            # CP2K's printed fractional reciprocal coordinates have five decimals.
            i = round((x + 0.5) * n - 0.5)
            if not 0 <= i < n or abs(x - ((i + 0.5) / n - 0.5)) > 5.00001e-6:
                raise ValueError
            indices.append(i)
        key = tuple(indices)
        if key in vectors:
            raise ValueError
        vectors[key] = multiplicity
    if declared is not None and len(vectors) != declared:
        raise ValueError
    if not table:
        # Older synthetic streams may omit both the table and its declaration.
        return
    # With point-group reduction off each index has at most one inverse.
    # Every orbit may carry at most its original weight. Their exact integer
    # sum must cover the entire mesh, so no missing orbit can go undetected.
    if sum(vectors.values()) != nominal:
        raise ValueError
    for index, count in vectors.items():
        inverse = tuple(n - 1 - i for n, i in zip(mesh, index, strict=True))
        if index == inverse:
            if count != 1:  # Γ occurs at most once, only on all-odd meshes.
                raise ValueError
        elif count + vectors.get(inverse, 0) != 2:
            raise ValueError
