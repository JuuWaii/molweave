"""A reproducible plane of the verified signed CUBE, with no interpolation or normalization."""

from __future__ import annotations

import csv
import json
import math

from .visual.canvas import BLUE, GRID, INK, MUTED, ORANGE, TEAL, Canvas, mix

WHITE = "#ffffff"
AXES = "xyz"


def _color(t):
    # Same sign-preserving square-root transfer function as the interactive plane.
    mid, end = ("#64aee6", "#0e3c88") if t < 0 else ("#fdab53", "#ae300c")
    f = min(1.0, math.sqrt(abs(t))) * 2
    return mix(WHITE, mid, f) if f <= 1 else mix(mid, end, f - 1)


def _samples(view):
    i, j = map(AXES.index, view["axes"])
    indices = [view["index"]] * 3
    for indices[j], row in enumerate(view["values"], 1):
        for indices[i], value in enumerate(row, 1):
            xyz = [
                a + (k - 1) * d
                for a, d, k in zip(view["origin_angstrom"], view["step_angstrom"], indices)
            ]
            yield (*indices, *xyz, value)


def _table(path, view):
    with path.open("w", encoding="utf-8", newline="") as handle:
        table = csv.writer(handle)
        table.writerow(
            (
                "slice_axis",
                "slice_index",
                "ix",
                "iy",
                "iz",
                "x_angstrom",
                "y_angstrom",
                "z_angstrom",
                "delta_rho_e_per_bohr3",
                "method",
                "basis",
                "cube_sha256",
            )
        )
        for sample in _samples(view):
            table.writerow(
                (
                    view["axis"],
                    view["index"],
                    *sample,
                    view["method"],
                    view["basis"],
                    view["cube_sha256"],
                )
            )


def _map(view, focus, limit):
    c = Canvas()
    axis = view["axis"].upper()
    u, v = map(AXES.index, view["axes"])
    origin, step, n = view["origin_angstrom"], view["step_angstrom"], view["grid"]
    scale = min(494 / (n * step[u]), 328 / (n * step[v]))
    dx, dy = step[u] * scale, step[v] * scale
    x0, y0 = 330 - (n - 1) * dx / 2, 263 + (n - 1) * dy / 2
    left, bottom = x0 - dx / 2, y0 + dy / 2
    right, top = left + n * dx, bottom - n * dy
    c.header(
        "Electron density difference",
        f"PySCF   /   {view['method']} / {view['basis']}   /   fixed geometry",
    )
    c.text(330, 82, f"{AXES[v].upper()}  (Angstrom)", 14, MUTED, "middle")
    c.text(330, 469, f"{AXES[u].upper()}  (Angstrom)", 14, MUTED, "middle")
    c.line((608, 88), (608, 472))
    for j, row in enumerate(view["values"]):
        for i, value in enumerate(row):
            c.rect(left + i * dx, bottom - (j + 1) * dy, dx, dy, _color(value / limit))
    for a in (left, right):
        c.line((a, top), (a, bottom))
    for b in (top, bottom):
        c.line((left, b), (right, b))
    # Grid cells are centred on the actual samples, ticks show physical distances.
    for k, length in ((u, right - left), (v, bottom - top)):
        count = 4 if length > 280 else 2 if length > 140 else 1
        for t in (
            [0, n // 4, n // 2, 3 * n // 4, n - 1]
            if count == 4
            else [0, n - 1]
            if count == 2
            else [n // 2]
        ):
            label = f"{origin[k] + step[k] * t:.2f}"
            if k == u:
                x = x0 + t * dx
                c.line((x, bottom), (x, bottom + 5), MUTED)
                c.text(x, bottom + 16, label, 12, MUTED, "middle")
            else:
                y = y0 - t * dy
                c.line((left - 5, y), (left, y), MUTED)
                c.text(left - 9, y, label, 12, MUTED, "end")

    # Only highlight the contact used to choose this plane. No inferred bonds.
    for atom in focus:
        xyz = atom["xyz_angstrom"]
        a, b = x0 + (xyz[u] - origin[u]) * scale, y0 - (xyz[v] - origin[v]) * scale
        c.dot(a, b, 4.5, WHITE)
        c.dot(a, b, 3.4, INK)
        if atom["element"] == "O":
            c.dot(a, b, 1.9, WHITE)
    c.text(640, 107, f"{axis} = {view['coordinate_angstrom']:.5f} Angstrom", 19)
    c.text(640, 136, f"Plane {view['index']} / {n}    |    {n} x {n} samples", 15, MUTED)
    c.text(640, 177, "Density change   /   e per bohr^3", 15, TEAL)
    c.text(640, 209, "Decrease  (-)", 14, BLUE)
    c.text(920, 209, "Increase  (+)", 14, ORANGE, "end")
    for i in range(281):
        t = i / 140 - 1
        c.rect(640 + i, 225, 1, 18, _color(t * abs(t)))
    for x in (640, 710, 780, 850, 920):
        c.line((x, 243), (x, 248), MUTED)
    c.text(640, 260, f"-{limit:.3g}", 13, INK)
    c.text(780, 260, "0", 13, INK, "middle")
    c.text(920, 260, f"+{limit:.3g}", 13, INK, "end")
    c.text(640, 287, f"Square root   /   ticks at +/- {limit / 4:.3g}", 13, MUTED)
    c.line((640, 313), (920, 313), GRID)
    cp = "cp_fragments" in view
    c.text(640, 342, "Projected sites   /   open O, filled " + ("Li" if cp else "H"), 15, TEAL)
    c.text(640, 372, "     ".join(f"{a['element']}{a['index']} (F{a['fragment']})" for a in focus), 14)
    c.text(
        640,
        420,
        "Cluster minus Li+ and neutral set"
        if cp
        else f"Cluster minus {view['fragment_count']} water fragments",
        15,
    )
    c.text(640, 447, "All evaluated in the full cluster basis", 14, MUTED)
    c.text(
        34,
        525,
        f"MolWeave {view['software']['version']}   /   MolWeave contributors   /   github.com/JuuWaii/molweave",
        13,
        MUTED,
    )
    c.text(926, 525, "CUBE SHA-256   " + view["cube_sha256"][:12], 13, INK, "end")
    return c


def _vmd(level, cp=False):
    parts = "Li+ and the neutral ligand set" if cp else "neutral waters"
    return f"""# MolWeave contributors | https://github.com/JuuWaii/molweave
# In VMD, source this file from a trusted, fully extracted report.
# Fixed geometry. Cluster minus {parts} in the full cluster basis.
# Density in e/bohr^3. Orange = increase, blue = decrease.
set mw_delta [mol new [file join [file dirname [info script]] .. .. output s1-pyscf-difference.cube] type cube waitfor all]
mol modstyle 0 $mw_delta VDW 0.18 16
mol modcolor 0 $mw_delta Element
foreach value {{{level} -{level}}} color {{3 0}} {{
    mol representation Isosurface $value 0 0 0 1 1
    mol color ColorID $color
    mol material Transparent
    mol addrep $mw_delta
}}
unset mw_delta
"""


def _figure(view, focus, lo, hi, nearby):
    def describe(point):
        return f"({point[3]:.4f}, {point[4]:.4f}, {point[5]:.4f}) Å 处为 {point[6]:+.5g} e/bohr³"

    h, b = focus[-2:]
    cluster = "Li⁺ 与其余中性配体整体" if "cp_fragments" in view else "各中性单重态水片段"
    sites = "、".join(f"{a['element']}{a['index']}" for a in focus)
    return {
        "path": "difference.png",
        "quantity": "difference",
        "system_id": "s1",
        "title": f"固定几何差分电子密度 · {view['method']}/{view['basis']} · {view['axis'].upper()} 第 {view['index']} 层",
        "caption": (
            f"全簇减去同一全簇基组下的{cluster}的密度之和。相对增加用橙色，减少用蓝色，零为白色。"
            f"颜色强度按绝对值平方根显示，正负对称。图中仅标 {sites} 的投影。"
        ),
        "analysis": (
            f"在本层找最接近片段间 {h['element']}{h['index']} 与 O{b['index']} 中点的格点。"
            f"按 X、Y、Z 编号 {nearby[:3]}，在 {describe(nearby)}。"
            f"本层网格最大值在 {describe(hi)}，最小值在 {describe(lo)}。"
            "极值受基组与采样位置影响。截面只呈现所选参考态下局部电子密度的增减，不能证明电子迁移路径、成键、相互作用强度或机理。"
        ),
    }


def _cp_steps(path, result):
    """One line per original SCF, preserving the unrounded Eh and active atom indices."""
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        table = csv.writer(stream)
        table.writerow(
            [
                "step",
                "fragment",
                "basis_on",
                "active_atoms",
                "charge",
                "multiplicity",
                "electrons",
                "basis_functions",
                "grid_points",
                "scf_converged",
                "energy_Eh",
                "Eh_to_kJ_mol",
            ]
        )
        for step, target in zip(result["steps"], ("AB", "A", "A", "B", "B"), strict=True):
            table.writerow(
                [
                    step["label"],
                    target,
                    "AB" if step["ghost_basis"] else target,
                    " ".join(map(str, step["active"])),
                    step["charge"],
                    step["multiplicity"],
                    step["electrons"],
                    step["basis_functions"],
                    step["grid_points"],
                    step["converged"],
                    step["energy_eh"],
                    result["eh_to_kj_mol"],
                ]
            )


def write(out, view, focus, result):
    """Static files use exactly the same plane and row convention as the interactive API."""
    lo = min(_samples(view), key=lambda x: x[-1])
    hi = max(_samples(view), key=lambda x: x[-1])
    midpoint = [(a + b) / 2 for a, b in zip(focus[-2]["xyz_angstrom"], focus[-1]["xyz_angstrom"])]
    nearby = min(_samples(view), key=lambda row: math.dist(row[3:6], midpoint))
    limit = max(-lo[-1], hi[-1]) or max(-view["minimum"]["value"], view["maximum"]["value"])
    level = min(0.001, 0.15 * min(-view["minimum"]["value"], view["maximum"]["value"]))
    c = _map(view, focus, limit)
    (out / "difference.png").write_bytes(c.png())
    (out / "difference.svg").write_bytes(c.svg())
    _table(out / "difference.csv", view)
    cp = "cp_fragments" in view
    (out / "difference.vmd").write_text(_vmd(level, cp), encoding="ascii")
    info = {
        **{k: v for k, v in view.items() if k != "values"},
        "definition": "rho(AB) - rho(Li+) - rho(neutral ligand set), fixed geometry, full cluster basis"
        if cp
        else "rho(system) - sum(rho(ghost_i)), neutral singlet waters at fixed cluster positions, full cluster basis",
        "grid_order": "CUBE X outer, Z fastest. Indices start at 1. CSV u increases first, v increases upwards.",
        "projection_indices": [a["index"] for a in focus],
        ("nearest_plane_sample_to_li_o_midpoint" if cp else "nearest_plane_sample_to_ho_midpoint"): {
            "indices": nearby[:3],
            "xyz_angstrom": nearby[3:6],
            "value": nearby[6],
        },
        "symmetric_sqrt_limit": limit,
        "vmd_levels": [level, -level],
        "density_difference": result["density_difference"],
    }
    if cp:
        _cp_steps(out / "cp-energies.csv", result)
        info["interaction"] = {
            key: result[key]
            for key in ("interaction_kj_mol", "interaction_cp_kj_mol", "bsse_kj_mol", "eh_to_kj_mol")
        }
    (out / "summary.json").write_text(
        json.dumps(info, ensure_ascii=False, allow_nan=False, indent=2) + "\n", encoding="utf-8"
    )
    files = [
        ("difference.png", "差分电子密度 · 推荐截面"),
        ("difference.svg", "差分电子密度 · 矢量图"),
        ("difference.csv", "差分电子密度 · 推荐截面数值"),
        ("difference.vmd", "差分电子密度 · VMD 双等值面脚本"),
        ("summary.json", "差分电子密度 · 网格与图例"),
    ]
    if cp:
        files.append(("cp-energies.csv", "Li⁺ 与中性配体 · 5 个单点和基函数范围"))
    return {
        "files": [
            {"path": path, "system_id": "s1", "kind": path.split(".")[-1], "label": label}
            for path, label in files
        ],
        "figures": [_figure(view, focus, lo, hi, nearby)],
    }
