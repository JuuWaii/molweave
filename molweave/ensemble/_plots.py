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
