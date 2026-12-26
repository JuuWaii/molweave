"""Separate scales for internal coordinates. Never interpolate an undefined or wrapped angle."""

from __future__ import annotations

import math

from ..visual.canvas import BLUE, GRID, INK, MUTED, ORANGE, TEAL, Canvas

LEFT, RIGHT = 122, 896
LABELS = {"distance": "Distance", "angle": "Angle", "dihedral": "Signed dihedral"}


def _limits(row):
    if row["kind"] == "dihedral":
        return -180.0, 180.0
    lo, hi = row["minimum"], row["maximum"]
    angle = row["kind"] == "angle"
    # Avoid visually amplifying roundoff around constant values.
    span = max(1.16 * (hi - lo), 1.0 if angle else max(0.01, 1e-5 * hi))
    step = 10 ** (math.floor(math.log10(span)) - 1)
    center = (lo + hi) / 2
    low = max(0.0, math.floor((center - span / 2) / step) * step)
    high = math.ceil((center + span / 2) / step) * step
    return low, min(180.0, high) if angle else high


def _panel(c, row, index, top, bottom, x):
    kind, series = row["kind"], row["series"]
    color = (TEAL, BLUE, INK)[index % 3]
    title = f"{index + 1}    {LABELS[kind]}    /    {row['label']}    /    {row['unit']}"
    c.text(38, top - 26, title, 16, color)
    stat = f"{row['valid_count']} / {len(series)} defined"
    if row["mean"] is not None:
        stat = f"Mean  {row['mean']:.6g} {row['unit']}     ·     " + stat
    c.text(920, top - 26, stat, 14, MUTED, "end")
    for i, value in enumerate(series):
        if value is None:
            c.line((x(i), bottom + 5), (x(i), bottom + 11), ORANGE, 2)
    if not row["valid_count"]:
        c.text(510, (top + bottom) / 2, "Undefined in every frame", 16, MUTED, "middle")
        return

    low, high = _limits(row)

    def y(value):
        return bottom - (value - low) / (high - low) * (bottom - top)

    for tick in (low, (low + high) / 2, high):
        c.line((LEFT, y(tick)), (RIGHT, y(tick)), GRID)
        c.text(LEFT - 13, y(tick), f"{tick:.8g}", 13, MUTED, "end")
    c.line((LEFT, top), (LEFT, bottom), MUTED)
    previous = None
    radius = max(0.35, min(3.6, (RIGHT - LEFT) * 0.35 / (len(series) - 1)))
    for i, value in enumerate(series):
        if value is not None:
            p = x(i), y(value)
            if previous is not None and (kind != "dihedral" or abs(value - previous) <= 180):
                c.line((x(i - 1), y(previous)), p, color, 1.8)
            c.dot(*p, radius, color)
        previous = value


def plot(rows, start):
    c = Canvas()
    n = len(rows[0]["series"])
    c.header("Internal coordinates", f"{n} FRAMES   /   INPUT ORDER")

    def x(i):
        return LEFT + i * (RIGHT - LEFT) / (n - 1)

    height = 384 / len(rows)
    for i, row in enumerate(rows):
        _panel(c, row, start + i, 119 + i * height, 63 + (i + 1) * height, x)
    ticks = range(n) if n <= 16 else (round(i * (n - 1) / 8) for i in range(9))
    for i in ticks:
        c.text(x(i), 475, i + 1, 14, MUTED, "middle")
    c.text(36, 526, "Frame number    /    separate vertical scales", 16, INK)
    signed = any(r["kind"] == "dihedral" for r in rows)
    if signed:
        c.text(516, 526, "Dihedral wrap    /    ±180°", 15, MUTED)
    if any(r["undefined_count"] for r in rows):
        c.line((818, 521), (818, 531), ORANGE, 3)
        c.text(833, 526, "Undefined", 15, MUTED)
    elif not signed:
        c.text(920, 526, "Equal frame weights", 15, MUTED, "end")
    return c
