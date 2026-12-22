"""Paired PNG/SVG figures for accepted steps only. All geometry uses one shared projection."""

from __future__ import annotations

import math
from itertools import pairwise

import numpy as np

from ..visual.canvas import BLUE, GRID, INK, MUTED, ORANGE, TEAL, Canvas
from ..visual.geometry import infer_bonds
from ..visual.views import COLORS, _cameras, _rotation


def _header(title, finished, level):
    c = Canvas()
    c.header(title, "")
    c.text(691, 35, f"{level.name.upper()}   /   {level.threshold} Eh/bohr", 15, MUTED, "end")
    color = TEAL if finished else ORANGE
    c.rect(712, 18, 214, 34, color)
    c.text(819, 35, "CONVERGED" if finished else "NOT CONVERGED", 15, "#FFFFFF", "middle")
    return c


def log_force(rows, force_limit):
    values = [r["max_force_eh_bohr"] for r in rows]
    return len(values) > 1 and min(values) > 0 and max(values) > 20 * min(min(values), force_limit)


def _step_labels(last):
    spacing = next(tick for tick in (1, 2, 5, 10, 15, 20, 25, 30, 40) if last <= tick * 7)
    return [*range(0, last - spacing // 2, spacing), last]


def _panel(c, rows, top, key, name, color, level=None, *, log_scale=False):
    force_limit = level.force_limit if level else None
    left, right = 119, 912
    bottom = top + 113
    data = [r[key] for r in rows]
    if log_scale:
        name += "    (log10 scale)"
        high = math.ceil(math.log10(max(max(data), force_limit)))
        low = math.floor(math.log10(min(min(data), force_limit)))
        ticks = sorted({round(low + (high - low) * i / 4) for i in range(5)})
    else:
        high = max(max(data), force_limit or 0.0)
        low = min(min(data), 0.0)
        ticks = sorted({low, (low + high) / 2, high})
    c.text(35, top - 29, name, 17, color)
    label = "Last" if len(rows) > 1 else "Start"
    if force_limit is not None:
        # On a large force scale, the threshold and last marker can overlap.
        relation = "within limit" if data[-1] <= force_limit else "above limit"
        label = f"{label}   {level.format_force(data[-1])}   /   {relation}"
    else:
        label = f"{label}   {data[-1]:.5g}"
    c.text(right, top - 29, label, 16, INK, "end")

    def ordinate(v):
        if high == low:
            return (top + bottom) / 2
        return bottom - (v - low) / (high - low) * (bottom - top)

    def y(v):
        return ordinate(math.log10(v) if log_scale else v)

    for tick in ticks:
        pos = ordinate(tick)
        c.line((left, pos), (right, pos), MUTED if not log_scale and tick == 0 else GRID)
        c.text(left - 13, pos, f"1e{tick}" if log_scale else f"{tick:.4g}", 14, MUTED, "end")
    if force_limit is not None:
        c.line((left, y(force_limit)), (right, y(force_limit)), ORANGE, 1.8, True)
    n = len(rows)
    xs = [left + (right - left) * i / (n - 1) for i in range(n)] if n > 1 else [(left + right) / 2]
    points = [(x, y(v)) for x, v in zip(xs, data, strict=True)]
    for a, b in pairwise(points):
        c.line(a, b, color, 1.8 if n > 100 else 2.6)
    if n <= 35:
        for x, v in points:
            c.dot(x, v, 3.1, color)
    c.dot(*points[0], 4.5, color)
    c.dot(*points[-1], 6, color)
    c.dot(*points[-1], 2.8, "#FFFFFF")
    if force_limit is not None:
        for i in _step_labels(n - 1):
            c.line((xs[i], bottom), (xs[i], bottom + 5), MUTED)
            c.text(xs[i], bottom + 23, rows[i]["step"], 14, MUTED, "middle")


def trace(rows, finished, level, log_scale):
    c = _header("GFN2-xTB    /    Local relaxation", finished, level)
    _panel(c, rows, 122, "delta_kj_mol", "Energy relative to the start    /    kJ/mol", BLUE)
    _panel(
        c,
        rows,
        298,
        "max_force_eh_bohr",
        "Maximum atomic force    /    Eh/bohr",
        TEAL,
        level,
        log_scale=log_scale,
    )
    c.text(
        511,
        471,
        "Accepted step    /    0 = start" if len(rows) > 1 else "Initial evaluation only",
        16,
        INK,
        "middle",
    )
    c.text(35, 527, f"L-BFGS    /    Gas phase    /    accuracy {level.accuracy:g}", 16, MUTED)
    c.line((553, 527), (601, 527), ORANGE, 2, True)
    c.text(613, 527, f"Force limit    {level.threshold} Eh/bohr", 16, ORANGE)
    return c


def _guides(start, elements, pair):
    atoms = [
        {"element": el, "x": float(x), "y": float(y), "z": float(z)}
        for el, (x, y, z) in zip(elements, start, strict=True)
    ]
    s = {"atoms": atoms, "bonds": [], "warnings": [], "pbc": [False] * 3}
    try:
        infer_bonds(s, False)
    except ValueError:
        return []
    return [(a - 1, b - 1) for a, b, _ in s["bonds"] if (a - 1, b - 1) != pair]


def _structure(c, positions, symbols, xy, pair, guides, radius):
    projected = positions[:, :2] + xy
    for a, b in guides:
        c.line(projected[a], projected[b], "#97ABB8", max(1.2, 0.37 * radius))
    a, b = pair
    c.line(projected[a], projected[b], ORANGE, 2.8, True)
    for k in np.argsort(positions[:, 2], kind="stable"):
        x, y = projected[k]
        if k in pair:
            c.dot(x, y, radius + 4, ORANGE)
            c.dot(x, y, radius + 2, "#FFFFFF")
        r = radius * (0.65 if symbols[k] == "H" and k not in pair else 1)
        c.dot(x, y, r, COLORS.get(symbols[k], "#835AAB"), shade=True)
    if radius >= 12:
        for k in pair:
            x, y = projected[k]
            label = str(k + 1)
            if radius * 2 >= len(label) * 9:
                c.text(x, y, label, 13, INK if symbols[k] in ("H", "P", "S") else "#FFFFFF", "middle")


def _bar(c, scale):
    target = 110 / scale
    decade = 10 ** math.floor(math.log10(target))
    width = max(a * decade for a in (1, 2, 5) if a * decade <= target)
    left, right = 914 - width * scale, 914
    c.line((left, 526), (right, 526), INK, 2)
    for x in (left, right):
        c.line((x, 520), (x, 532), INK, 2)
    c.text(left - 12, 526, f"{width:g} Å", 15, INK, "end")


def _project(endpoints, elements, pair):
    """Choose a shared view that separates the two marked atoms and their neighbors at both ends."""
    i, j = np.triu_indices(endpoints.shape[1], k=1)
    ring = np.isin(np.arange(len(elements)), pair) * 4
    marked = ring[i] + ring[j] > 0
    sizes = np.where(np.asarray(elements) == "H", 0.65, 1.0)
    sizes[list(pair)] = 1.0
    a, b = pair
    panels = 780 if len(endpoints) == 1 else 362

    def candidate(camera):
        views = endpoints @ camera.T
        span = np.ptp(views.reshape(-1, 3), axis=0)
        scale = min(panels / max(1.0, span[0]), 248 / max(1.0, span[1]), 130)
        xy = views[:, :, :2] * scale
        separation = np.linalg.norm(xy[:, i] - xy[:, j], axis=2)
        line = np.linalg.norm(xy[:, a] - xy[:, b], axis=1)
        radius = min(21, max(3.2, scale * 0.255))
        clearance = separation - radius * (sizes[i] + sizes[j]) - ring[i] - ring[j]
        score = (
            min(72, line.min())
            + min(16, clearance[:, marked].min())
            + min(10, clearance.min())
            + np.minimum(clearance, 0).sum()
        )
        return score, views, scale, radius

    candidates = (
        candidate(_rotation(x, y, 0) @ base)
        for base in _cameras(endpoints[0], [])
        for x in (0, 24, -24, 48, -48)
        for y in (0, 30, -30, 60, -60)
    )
    _, views, scale, radius = max(candidates, key=lambda item: item[0])
    flat = views.reshape(-1, 3)
    center = (flat.min(axis=0) + flat.max(axis=0)) / 2
    return (views - center) * [scale, -scale, scale], scale, radius


def geometry(rows, aligned, elements, pair, finished, level):
    """Start and endpoint share a scale and orientation. Atom numbering always follows the input."""
    single = len(rows) == 1
    c = _header(
        "Input geometry" if single else "Aligned geometries    /    Shared scale", finished, level
    )
    a, b = pair
    tag = f"{elements[a]}{a + 1}  /  {elements[b]}{b + 1}"
    endpoint_ids = [0] if single else [0, -1]
    views, scale, radius = _project(np.stack([aligned[k] for k in endpoint_ids]), elements, pair)
    guides = _guides(aligned[0], elements, pair)
    if not single:
        c.line((480, 86), (480, 473), GRID, 1.3)
    for k, view in zip(endpoint_ids, views, strict=True):
        middle = 480 if single else 250 if k == 0 else 710
        title = (
            "Start    /    0"
            if k == 0
            else ("Relaxed" if finished else "Last accepted") + f"    /    {rows[k]['step']}"
        )
        c.text(middle, 100, title, 18, INK, "middle")
        _structure(c, view, elements, (middle, 267), pair, guides, radius)
        c.text(middle, 451, f"{tag}      {rows[k]['distance_angstrom']:.4f} Å", 17, ORANGE, "middle")
    if single:
        c.text(35, 526, "Start only    /    No geometry update", 16, MUTED)
    else:
        c.text(35, 526, f"All-atom RMSD    {rows[-1]['rmsd_to_start_angstrom']:.4g} Å", 16, TEAL)
        c.text(365, 526, f"Distance change    {rows[-1]['distance_change_angstrom']:+.4g} Å", 16, MUTED)
    _bar(c, scale)
    return c
