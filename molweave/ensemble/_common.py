"""Coordinates use row vectors in Å. All fits preserve handedness."""

from __future__ import annotations

import re

import numpy as np
from rdkit import Chem

SYMBOLS = {Chem.GetPeriodicTable().GetElementSymbol(i) for i in range(1, 119)}
MAX_ATOMS = 20_000


def selected_structure(project, plan, sid):
    if not isinstance(sid, str) or not re.fullmatch(r"s[1-8]", sid):
        raise ValueError("请指定有效体系编号。")
    if (
        not isinstance(project, dict)
        or not isinstance(plan, dict)
        or not plan.get("id")
        or project.get("selected_plan_id") != plan["id"]
        or sid not in plan.get("system_ids", [])
    ):
        raise ValueError("请先选择与该体系匹配的方案，并确认选择未变更。")
    systems = [s for s in project.get("systems", []) if s.get("id") == sid]
    structures = [s for s in project.get("structures", []) if s.get("id") == sid]
    if len(systems) != 1 or len(structures) != 1:
        raise ValueError("找不到唯一匹配的已准备三维结构。")
    system, st = systems[0], structures[0]
    if (
        system.get("format") not in ("smiles", "xyz", "pdb")
        or st.get("format", system["format"]) != system["format"]
        or plan["id"] in ("macro-shape", "macro-ensemble")
        or any(
            s.get("periodic")
            or s.get("cell")
            or any(s.get("pbc", []))
            or s.get("role") in ("macromolecule", "bulk", "surface")
            for s in (system, st)
        )
    ):
        raise ValueError("仅支持普通分子和非周期聚合物、材料结构，请先展开周期边界。")
    atoms = st.get("atoms")
    if (
        not isinstance(atoms, list)
        or not 1 <= len(atoms) <= MAX_ATOMS
        or any(
            not isinstance(a, dict)
            or not isinstance(a.get("element"), str)
            or a["element"] not in SYMBOLS
            or any(type(a.get(k)) not in (int, float) or not abs(a[k]) <= 1e5 for k in "xyz")
            for a in atoms
        )
    ):
        raise ValueError("体系需有完整、有限的坐标及有效元素，最多 2 万个原子。")
    return system, st, [a["element"] for a in atoms]


def fit(moving, reference, selection=slice(None)):
    """Equal-weight Kabsch fit with a proper rotation, applied to every atom."""
    mobile, target = moving[selection], reference[selection]
    center, origin = mobile.mean(axis=0), target.mean(axis=0)
    try:
        u, _, vt = np.linalg.svd((mobile - center).T @ (target - origin))
    except np.linalg.LinAlgError as exc:
        raise ValueError("刚体对齐未收敛，请核对坐标和原子顺序。") from exc
    if np.linalg.det(u @ vt) < 0:
        u[:, -1] *= -1
    aligned = (moving - center) @ (u @ vt) + origin
    return aligned, float(np.sqrt(((aligned[selection] - target) ** 2).sum() / len(target)))


def xyz(elements, coords, title):
    rows = [str(len(elements)), title]
    rows.extend(
        f"{e} {x:.10f} {y:.10f} {z:.10f}" for e, (x, y, z) in zip(elements, coords, strict=True)
    )
    return "\n".join(rows) + "\n"


def vmd(filename, elements, frames, bonds=None):
    """Only internally generated basenames and validated symbols enter Tcl."""
    commands = [
        "# In a fresh VMD session, source this script next to the XYZ file.",
        "# VMD index and frame numbers start at 0. Add 1 for MolWeave tables.",
        f"set xyz [file join [file dirname [info script]] {filename}]",
        "set mw [mol new $xyz type xyz waitfor all autobonds off]",
        f'if {{[molinfo $mw get numframes] != {frames}}} {{error "XYZ frame count mismatch"}}',
        "set sel [atomselect $mw all]",
        f'if {{[$sel num] != {len(elements)}}} {{error "XYZ atom count mismatch"}}',
        "$sel set element {" + " ".join(elements) + "}",
    ]
    if bonds is not None:
        neighbors = [[] for _ in elements]
        for i, j, _ in bonds:
            neighbors[i - 1].append(str(j - 1))
            neighbors[j - 1].append(str(i - 1))
        commands.append("$sel setbonds {" + " ".join("{" + " ".join(v) + "}" for v in neighbors) + "}")
        style = "CPK 0.30 0.12 20 16"
    else:
        style = "VDW 0.35 12"
    commands.extend(
        [
            "$sel delete",
            "mol modcolor 0 $mw Element",
            f"mol modstyle 0 $mw {style}",
            "molinfo $mw set frame 0",
            "display resetview",
        ]
    )
    return "\n".join(commands) + "\n"


def value(label, number, unit):
    return {"label": label, "value": number, "unit": unit}
