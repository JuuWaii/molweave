"""Static, paired vector and 300-dpi plots using the workbench canvas."""

from __future__ import annotations

import itertools
import math

from ..visual.canvas import BLUE, GRID, MUTED, ORANGE, TEAL, Canvas

LEFT, RIGHT = 116, 906


def _axis(canvas, values, top, bottom, *, zero):
    lo, hi = min(values), max(values)
    span = max(hi - lo, 0.004, 0.001 * hi)
    low = 0 if zero else max(0, lo - 0.18 * span)
    high = hi + 0.18 * span
    if high - low < 0.001:
        high = low + 0.001
    raw = (high - low) / (6 if zero else 4)
    base = 10 ** math.floor(math.log10(raw))
    step = next(scale * base for scale in (1, 2, 2.5, 5, 10) if scale * base >= raw)

    def y(v):
        return bottom - (v - low) / (high - low) * (bottom - top)

    for i in range(math.ceil(low / step), math.floor(high / step) + 1):
        tick = step * i
        canvas.line((LEFT, y(tick)), (RIGHT, y(tick)), GRID if tick else MUTED)
        canvas.text(LEFT - 12, y(tick), f"{tick:.6g}", 14, MUTED, "end")
    canvas.line((LEFT, top), (LEFT, bottom), MUTED)
    canvas.line((LEFT, bottom), (RIGHT, bottom), MUTED)
    return y


def _dihedral(c, x, angle):
    """Signed torsion, viewed down the central bond with the near arm pointing up."""
    a = math.radians(angle)
    c.line((x, 407), (x + 31 * math.sin(a), 407 - 31 * math.cos(a)), ORANGE, 3.5)
    c.dot(x, 407, 12, MUTED)
    c.dot(x, 407, 10.5, "#ffffff")
    c.line((x, 407), (x, 376), TEAL, 3.5)
    c.dot(x, 407, 4.5, TEAL)


def energies(deltas, torsion=None, angles=None):
    c = Canvas()
    n = len(deltas)
    c.header("Conformer potential energies", "ETKDGv3   /   MMFF94s")
    c.text(LEFT, 94, "Relative energy   /   kcal/mol", 16, MUTED)
    c.text(RIGHT, 94, f"{n} representative" + ("s" if n != 1 else ""), 16, MUTED, "end")
    show = torsion and n <= 5 and angles and all(a is not None for a in angles)
    y = _axis(c, deltas, 129, 350 if show else 431, zero=True)
    for rank, delta in enumerate(deltas, 1):
        x = LEFT + (rank - 0.5) * (RIGHT - LEFT) / n
        color = TEAL if rank == 1 else BLUE
        c.line((x, y(0)), (x, y(delta)), color, 2)
        c.dot(x, y(delta), 5, color)
        if show:
            angle = angles[rank - 1]
            _dihedral(c, x, angle)
            c.text(x, 465, f"{rank}   /   {angle:+.1f}°", 15, MUTED, "middle")
        else:
            c.text(x, 458, rank, 15, MUTED, "middle")
        if n <= 8 or rank in (1, n):
            c.text(x, y(delta) - 20, f"{delta:.4g}", 16, color, "middle")
    if show:
        c.text(48, 525, f"Representative rank   /   dihedral {torsion}", 17)
        for x, label, color in ((667, "Near arm", TEAL), (808, "Far arm", ORANGE)):
            c.line((x, 525), (x + 22, 525), color, 3.5)
            c.text(x + 31, 525, label, 15, MUTED)
    else:
        c.text(480, 525, "Representative rank   /   lowest sampled energy = 0", 17, align="middle")
    return c


def trajectory(rmsd, rg):
    c = Canvas()
    n = len(rg)
    c.header("Structural variation", f"{n} FRAMES   /   EQUAL ATOM WEIGHTS")

    def x(i):
        return LEFT + i * (RIGHT - LEFT) / (n - 1)

    for label, values, top, color in (
        ("RMSD to frame 1   /   Å", rmsd, 122, TEAL),
        ("Radius of gyration   /   Å", rg, 318, BLUE),
    ):
        c.text(LEFT, top - 28, label, 16, color)
        c.text(RIGHT, top - 28, f"Mean   {sum(values) / n:.5g} Å", 15, MUTED, "end")
        y = _axis(c, values, top, top + 124, zero=False)
        points = [(x(i), y(v)) for i, v in enumerate(values)]
        for p, q in itertools.pairwise(points):
            c.line(p, q, color, 2)
        if n <= 80:
            for p in points:
                c.dot(*p, 3.8, color)
        c.dot(*points[values.index(max(values))], 4.5, ORANGE)
    for i in sorted({round(i * (n - 1) / 8) for i in range(9)}):
        c.line((x(i), 442), (x(i), 448), MUTED)
        c.text(x(i), 464, i + 1, 14, MUTED, "middle")
    c.text(LEFT, 525, "Frame number   /   input order", 17)
    c.dot(752, 525, 4.5, ORANGE)
    c.text(770, 525, "First maximum", 16, MUTED)
    return c


def batch(rows, source):
    """Two independent scales. Discrete, input-ordered frames do not imply a pathway."""
    c = Canvas()
    order = "SELECTION ORDER" if source == "trajectory" else "INPUT ORDER"
    c.header("GFN2-xTB   /   Fixed-geometry single points", "GAS PHASE    ·    " + order)
    n = len(rows)
    step = (RIGHT - LEFT) / n
    for key, label, top, accent in (
        ("relative_kj_mol", "Relative energy   /   kJ/mol", 130, TEAL),
        ("max_force_eh_bohr", "Maximum atomic force   /   Eh/bohr", 317, ORANGE),
    ):
        values = [r[key] for r in rows]
        peak = max(values)
        bottom = top + 100
        c.text(39, top - 38, label, 17, accent)
        note = (
            "Reference: batch minimum"
            if key == "relative_kj_mol"
            else "Vector norm   /   atom labels below"
        )
        c.text(RIGHT, top - 38, note, 15, MUTED, "end")
        for j in range(3 if peak else 1):
            y = bottom - 50 * j
            c.line((LEFT, y), (RIGHT, y), GRID if j else MUTED)
            c.text(LEFT - 10, y, f"{peak * (j / 2):.4g}", 14, MUTED, "end")
        for i, v in enumerate(values):
            x = LEFT + (i + 0.5) * step
            y = bottom - 100 * (v / peak if peak else 0)
            selected = v == (0 if key == "relative_kj_mol" else peak)
            color = accent if selected else BLUE
            c.line((x, bottom), (x, y), color, 3)
            c.dot(x, y, 5, color)
            c.text(x, y - 16, f"{v:.4g}", 15, color, "middle")
            if key == "max_force_eh_bohr":
                c.text(x, bottom + 20, rows[i]["force_site"], 14, MUTED, "middle")
    c.text(39, 470, "Frame", 15)
    for i, row in enumerate(rows):
        x = LEFT + (i + 0.5) * step
        code = str(row["frame_index"])
        if source == "rdkit":
            code += "  /  R" + str(row["source_index"])
        elif source == "trajectory":
            code += " / T" + str(row["source_index"])
        c.text(x, 470, code, 15 if source == "trajectory" else 16, align="middle")
    footer = "R = original RDKit representative" if source == "rdkit" else "Frame = original XYZ index"
    if source == "trajectory":
        footer = "Batch index / T = original trajectory frame"
    c.text(36, 526, footer, 16, MUTED)
    c.text(RIGHT, 526, "No relaxation or thermal corrections", 16, MUTED, "end")
    return c


def distance(rows, scan):
    """Place discrete single points by measured anchor distance on a shared numeric axis."""
    c = Canvas()
    c.header("GFN2-xTB   /   Rigid distance scan", "GAS PHASE    ·    FIXED GEOMETRIES")
    distances = [r["distance_angstrom"] for r in rows]
    span = distances[-1] - distances[0]
    left, right = 145, 897
    xs = [left + (right - left) * (d - distances[0]) / span for d in distances]
    for key, name, top, color, note in (
        ("relative_kj_mol", "Relative energy   /   kJ/mol", 139, TEAL, "Lowest sampled energy = 0"),
        (
            "max_force_eh_bohr",
            "Maximum atomic force   /   Eh/bohr",
            311,
            ORANGE,
            "Peak vector norm   /   atom labels below",
        ),
    ):
        values = [r[key] for r in rows]
        maximum = max(values)
        marked = 0 if key == "relative_kj_mol" else maximum
        bottom = top + 88
        c.text(35, top - 46, name, 17, color)
        c.text(925, top - 46, note, 15, MUTED, "end")
        for tick in range(3 if maximum else 1):
            y = bottom - 44 * tick
            c.line((left - 15, y), (right + 15, y), GRID if tick else MUTED)
            c.text(left - 32, y, f"{maximum * tick / 2:.4g}", 14, MUTED, "end")
        points = [
            (x, bottom - (v / maximum * 88 if maximum else 0)) for x, v in zip(xs, values, strict=True)
        ]
        for a, b in itertools.pairwise(points):
            c.line(a, b, BLUE, 1.6, True)
        for i, (x, y) in enumerate(points):
            v = values[i]
            ink = color if v == marked else BLUE
            c.dot(x, y, 5.5, ink)
            if v == marked:
                c.dot(x, y, 2.4, "#FFFFFF")
            # Keep a steep guide segment from crossing the label on its lower neighbor.
            label = f"{v:.4g}"
            width = 9 * len(label) + 5
            c.rect(x - width / 2, y - 26, width, 18, "#FFFFFF")
            c.text(x, y - 17, label, 14, ink, "middle")
    c.text(35, 421, "Atom", 14, MUTED)
    c.text(35, 461, "d   /   Å", 16)
    for x, r in zip(xs, rows, strict=True):
        c.text(x, 421, r["force_site"], 14, MUTED, "middle")
        c.text(x, 461, f"{r['distance_angstrom']:.4f}", 15, align="middle")
    c.text(
        35, 526, f"Measured distance   /   atoms {scan['anchor_a']} and {scan['anchor_b']}", 16, MUTED
    )
    c.text(925, 526, "Discrete samples   /   no fitted minimum", 16, MUTED, "end")
    return c
