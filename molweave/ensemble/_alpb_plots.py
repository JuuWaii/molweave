"""Signed model energy difference and separate atom-wise charge and force responses."""

from __future__ import annotations

import math

from ..visual.canvas import BLUE, GRID, INK, MUTED, ORANGE, TEAL, Canvas


def _extent(peak):
    if peak == 0:
        return 1.0
    scale = 10.0 ** math.floor(math.log10(peak))
    if scale == 0:
        return peak
    return next(step * scale for step in (1, 2, 5, 10, 20) if step * scale >= peak)


def _heading(row, title):
    c = Canvas()
    c.header(title, f"ALPB   /   {row['solvent'].upper()}   /   gsolv")
    return c


def energy(row, elements):
    c = _heading(row, "GFN2-xTB   /   Fixed geometry")
    c.text(36, 99, "Total energy difference    /    ALPB minus gas", 18, INK)
    delta = row["delta_kj_mol"]
    accent = BLUE if delta < 0 else ORANGE if delta > 0 else MUTED
    c.text(480, 156, f"{delta:+.4g} kJ/mol", 32, accent, "middle")
    bound = _extent(abs(delta))
    center, half, y = 480, 354, 210
    c.line((center - half, y), (center + half, y), GRID, 3)
    for pos in (-1, 0, 1):
        x = center + pos * half
        c.line((x, y - 8), (x, y + 8), MUTED)
        c.text(x, y + 29, f"{pos * bound:.4g}", 15, MUTED, "middle")
    x = center + half * (delta / bound)
    c.line((center, y), (x, y), accent, 4)
    c.dot(x, y, 7, accent)
    c.dot(x, y, 3, "#FFFFFF")
    c.line((35, 279), (925, 279), GRID)
    for x, name in (
        (46, "Model"),
        (467, "Total energy   /   Eh"),
        (774, "Max |F|   /   Eh/bohr"),
        (905, "Atom"),
    ):
        c.text(x, 316, name, 16, MUTED, "start" if x == 46 else "end")
    for i, medium in enumerate(("gas", "alpb")):
        point = row[medium]
        atom = point["max_force_atom"]
        y = 372 + 61 * i
        c.text(46, y, "Gas" if not i else "ALPB", 19, INK)
        c.text(467, y, f"{point['energy_eh']:.8f}", 19, INK, "end")
        c.text(774, y, f"{point['max_force_eh_bohr']:.5g}", 19, INK, "end")
        c.text(905, y, f"{elements[atom - 1]}{atom}", 18, TEAL, "end")
    c.text(
        36,
        526,
        f"Same coordinates   /   {len(elements)} atoms   /   charge {row['charge']:+d}   /   singlet",
        15,
        MUTED,
    )
    c.text(925, 526, "Single-point model energies", 15, MUTED, "end")
    return c


def atoms(row, changes):
    c = _heading(row, "Atomic response   /   ALPB minus gas")
    c.line((480, 87), (480, 477), GRID)
    for column, title, sub, left, width in (
        (1, "Partial charge   /   e", "Signed change", 34, 417),
        (2, "Force   /   Eh/bohr", "Norm of the vector difference", 509, 417),
    ):
        signed = column == 1
        c.text(left, 105, title, 19, INK)
        c.text(left, 136, sub, 15, MUTED)
        items = sorted(changes, key=lambda r: abs(r[column]), reverse=True)[:8]
        peak = max(abs(r[column]) for r in items)
        x0 = left + 65
        end = left + width - 98
        base = (x0 + end) / 2 if signed else x0
        if signed and peak:
            c.text(x0, 171, f"{-peak:.3g}", 13, MUTED, "middle")
        c.text(base, 171, "0", 13, MUTED, "middle")
        if peak:
            c.text(end, 171, f"{peak:.3g}", 13, MUTED, "middle")
        step = 270 / len(items)
        c.line((base, 191), (base, 461), MUTED)
        for i, r in enumerate(items):
            y = 191 + (i + 0.5) * step
            v = r[column]
            x = base + (end - base) * (v / peak if peak else 0)
            accent = (BLUE if v < 0 else ORANGE) if signed else TEAL
            c.text(left, y, r[0], 15, INK)
            c.line((x0, y), (end, y), GRID)
            c.line((base, y), (x, y), accent, 3)
            c.dot(x, y, 4.5, accent)
            c.text(left + width, y, f"{v:+.4g}" if signed else f"{v:.4g}", 14, INK, "end")
    c.text(
        35,
        526,
        f"Top {min(8, len(changes))} of {len(changes)} atoms   /   separate rankings by magnitude",
        15,
        MUTED,
    )
    c.text(925, 526, "Full atom list in CSV", 15, MUTED, "end")
    return c
