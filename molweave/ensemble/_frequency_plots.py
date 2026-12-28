"""Signed normal-mode diagrams. Heights are wavenumbers, never oscillator strengths."""

from __future__ import annotations

import numpy as np

from ..visual.canvas import BLUE, GRID, INK, MUTED, ORANGE, TEAL, Canvas
from ..visual.views import COLORS, _cameras, _rotation
from ._relax_plots import _guides

VIOLET = "#694A9D"


def number(v):
    """Keep a tiny nonzero sign visible even when fixed decimal rounding would give zero."""
    if v == 0:
        return "0"
    return f"{v:.4g}" if abs(v) < 0.1 or abs(v) >= 1e4 else f"{v:.2f}"


def _color(f):
    return ORANGE if f < 0 else TEAL if f < 100 else BLUE


def _mark(c, x, y, f, uncertain, r=4):
    if uncertain:
        c.dot(x, y, r + 2.8, VIOLET)
        c.dot(x, y, r + 1.3, "#FFFFFF")
    if f < 0:
        c.rect(x - r, y - r, 2 * r, 2 * r, ORANGE)
    else:
        c.dot(x, y, r, _color(f))


def _priority(modes):
    # Show the most negative and the modes closest to the sign boundary even in a dense band.
    closest = sorted(modes, key=lambda m: abs(m["frequency_cm1"]))
    chosen = {modes[0]["index"]: modes[0]}
    for m in closest:
        chosen[m["index"]] = m
        if len(chosen) == 6:
            break
    return sorted(chosen.values(), key=lambda m: m["index"])


def overview(row):
    modes = row["modes"]
    c = Canvas()
    c.header(
        "GFN2-xTB    /    Harmonic modes",
        f"{len(modes)} modes     /     {row['negative_count']} imaginary     /     {row['low_count']} low",
    )
    c.text(35, 97, "Signed wavenumber    /    cm^-1", 17, INK)
    c.text(590, 97, "Step    0.005 Å", 15, MUTED, "end")
    c.line((615, 87), (615, 473), GRID)
    lo = min(0.0, modes[0]["frequency_cm1"])
    hi = max(0.0, modes[-1]["frequency_cm1"])
    if hi == lo:
        lo, hi = -1.0, 1.0

    def y(v):
        return 408 - 277 * (v - lo) / (hi - lo)

    def x(i):
        return 98 + 486 * (i - 1) / (len(modes) - 1) if len(modes) > 1 else 341

    for k in range(5):
        v = lo + k * (hi - lo) / 4
        if abs(y(v) - y(0)) < 23:
            continue
        c.line((98, y(v)), (584, y(v)), GRID)
        c.text(86, y(v), f"{v:.4g}", 14, MUTED, "end")
    c.line((98, y(0)), (584, y(0)), MUTED, 1.6)
    c.text(86, y(0), "0", 14, INK, "end")
    for i in sorted({1 + round(k * (len(modes) - 1) / 7) for k in range(8)}):
        c.text(x(i), 434, i, 14, MUTED, "middle")
    for m in modes:
        f = m["frequency_cm1"]
        _mark(c, x(m["index"]), y(f), f, m["uncertain"], min(4.3, 185 / len(modes)))
    c.text(341, 469, "Mode index", 16, MUTED, "middle")
    c.text(638, 97, "Lowest and near zero", 17, INK)
    for x0, label, anchor in ((638, "Mode", "start"), (797, "cm^-1", "end"), (924, "|Delta|", "end")):
        c.text(x0, 132, label, 14, MUTED, anchor)
    for i, m in enumerate(_priority(modes)):
        yt = 171 + i * 40
        f = m["frequency_cm1"]
        c.line((638, yt - 20), (924, yt - 20), GRID)
        _mark(c, 645, yt, f, m["uncertain"])
        c.text(663, yt, m["index"], 15, INK)
        c.text(797, yt, number(f), 16, _color(f), "end")
        c.text(924, yt, number(m["delta_cm1"]), 15, MUTED, "end")
    c.text(638, 427, "|Delta| in cm^-1", 14, MUTED)
    c.text(638, 455, "Check step    0.010 Å", 14, MUTED)
    for x0, f, label in (
        (41, -1, "Negative = imaginary"),
        (249, 2, "Low, nonnegative"),
        (440, 101, "Other positive"),
    ):
        _mark(c, x0, 527, f, False)
        c.text(x0 + 14, 527, label, 15, INK)
    _mark(c, 601, 527, 101, True)
    c.text(616, 527, "Ring = review", 15, VIOLET)
    c.text(924, 527, "Low  |f| < 100 cm^-1", 14, TEAL, "end")
    return c


def _projection(xyz, vectors, dominant):
    # All arrows and atoms use the same rotation. Favor a view with visible motion of the leading atom.
    i, j = np.triu_indices(len(xyz), 1)

    def candidate(cam):
        coords = xyz @ cam.T
        span = np.ptp(coords, axis=0)
        scale = min(392 / max(1, span[0]), 206 / max(1, span[1]), 130)
        center = (coords.min(axis=0) + coords.max(axis=0)) / 2
        view = (coords - center) * [scale, -scale, scale] + [293, 295, 0]
        arrows = (vectors @ cam.T)[:, :2] * [57, -57]
        distances = np.linalg.norm(view[i, :2] - view[j, :2], axis=1)
        score = (
            np.linalg.norm(arrows[dominant])
            + min(distances.min(), 36)
            + np.mean(np.minimum(distances, 65))
        )
        return score, view, arrows, scale

    options = (
        candidate(_rotation(x, y, 0) @ cam)
        for cam in _cameras(xyz, [])
        for x in (-32, 0, 32, 65)
        for y in (-38, 0, 38)
    )
    return max(options, key=lambda t: t[0])[1:]


def _arrow(c, base, v):
    tip = base + v
    length = np.linalg.norm(v)
    if length < 4:
        return
    u = v / length
    left = np.array([-u[1], u[0]])
    size = min(7, length * 0.42)
    for color, width in (("#FFFFFF", 4.6), (TEAL, 2.35)):
        c.line(base, tip, color, width)
        for s in (-1, 1):
            c.line(tip, tip + size * (s * 0.54 * left - u), color, width)


def mode_plot(elements, coords, mode, vectors, amplitude, *, side=None):
    c = Canvas()
    f = mode["frequency_cm1"]
    prefix = f"Mass {side}    /    " if side else ""
    c.header(f"GFN2-xTB    /    {prefix}Mode {mode['index']}", "")
    tag = "imaginary" if f < 0 else "zero" if f == 0 else "positive"
    c.text(924, 35, f"{number(f)} cm^-1    /    {tag}", 18, _color(f), "end")
    c.text(35, 96, "Projected arrows    /    + phase", 16, INK)
    c.text(551, 96, "Arbitrary sign", 15, MUTED, "end")
    c.line((568, 88), (568, 475), GRID)
    order = np.argsort(-np.linalg.norm(vectors, axis=1), kind="stable")
    top = int(order[0])
    view, arrows, scale = _projection(coords, vectors, top)
    radius = min(18, max(4, scale * 0.24))
    for a, b in _guides(coords, elements, None):
        c.line(view[a, :2], view[b, :2], "#A6B8C4", max(1.5, radius * 0.35))
    for i in np.argsort(view[:, 2], kind="stable"):
        x, y = view[i, :2]
        if i == top:
            c.dot(x, y, radius + 4, VIOLET)
            c.dot(x, y, radius + 2, "#FFFFFF")
        r = radius * (0.69 if elements[i] == "H" and i != top else 1)
        c.dot(x, y, r, COLORS.get(elements[i], "#835AAB"), shade=True)
    for i in reversed(order):
        _arrow(c, view[i, :2], arrows[i])
    c.text(590, 96, "Largest shifts    /    + phase    /    Å", 16, INK)
    c.text(590, 128, "Input Cartesian axes", 14, MUTED)
    cols = [748, 835, 924]
    c.text(590, 161, "Atom", 14, MUTED)
    for x, axis in zip(cols, "XYZ", strict=True):
        c.text(x, 161, axis, 14, MUTED, "end")
    for slot, i in enumerate(order[:5]):
        y = 197 + slot * 36
        c.line((590, y - 18), (924, y - 18))
        c.dot(596, y, 5, VIOLET if i == top else COLORS.get(elements[i], "#835AAB"))
        c.text(610, y, elements[i] + str(i + 1), 15, INK)
        for x, val in zip(cols, vectors[i] * amplitude, strict=True):
            c.text(x, y, f"{val:+.4f}" if abs(val) >= 0.00005 else "0.0000", 14, INK, "end")
    c.text(590, 387, f"Check    {number(mode['check_frequency_cm1'])} cm^-1", 15, MUTED)
    c.text(590, 417, f"|Delta|    {number(mode['delta_cm1'])} cm^-1", 15, MUTED)
    c.text(
        590,
        455,
        "Review required" if mode["uncertain"] else "Two step sizes compared",
        16,
        VIOLET if mode["uncertain"] else MUTED,
    )
    _arrow(c, np.array([37.0, 527.0]), np.array([57.0, 0.0]))
    c.text(108, 527, f"{amplitude:.2f} Å    /    Arrows scaled separately", 15, TEAL)
    c.text(924, 527, "Opposite sign reverses every arrow", 15, INK, "end")
    return c
