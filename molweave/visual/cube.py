"""Optional scalar CUBE slice, preserving atomic units and voxel order."""

from __future__ import annotations

import itertools
import math
import re

import numpy as np

from .canvas import BLUE, INK, MUTED, ORANGE, TEAL, Canvas, mix
from .formats import number
from .output import Output
from .prepare import system_id as validate_id


def _integer(s):
    if not re.fullmatch(r"[+-]?[0-9]{1,7}", s):
        raise ValueError("CUBE 计数字段无效。")
    return int(s)


def read_grid(text, *, volume=False):
    """Parse once in CUBE loop order. The 3-D handoff has stricter axis and sign rules."""

    if not isinstance(text, str) or not 0 < len(text) <= 32_000_000 or text.count("\n") > 600000:
        raise ValueError("CUBE 需要单个标量场，最多 3200 万字符及 60 万行。")
    lines = iter(text.splitlines())

    def row():
        return next(lines, "").split()

    next(lines, None)
    next(lines, None)
    header = row()
    if len(header) not in {4, 5} or (len(header) == 5 and _integer(header[4]) != 1):
        raise ValueError("CUBE 原点行无效或不是单标量场。")
    count = _integer(header[0])
    if volume and count < 0:
        raise ValueError("负原子数含轨道编号段。请先取得正原子数、无编号段的单场 CUBE。")
    if not 1 <= abs(count) <= 20000:
        raise ValueError("CUBE 原子数需在 1 到 20000 之间。")
    origin = [number(t) for t in header[1:4]]
    shape = []
    step = []
    for axis in range(3):
        entry = row()
        if len(entry) != 4:
            raise ValueError("CUBE 缺少完整的网格向量。")
        n = _integer(entry[0])
        delta = [number(t) for t in entry[1:]]
        if (
            n <= 0
            or not 1e-7 <= delta[axis] <= 1e4
            or any(v != 0 for j, v in enumerate(delta) if j != axis)
        ):
            raise ValueError("CUBE 仅支持正计数、以 bohr 为单位且与 x、y、z 正向对齐的网格。")
        shape.append(n)
        step.append(delta[axis])
    size = math.prod(shape)
    if volume:
        if min(shape) < 2 or max(shape) > 512 or size > 2_000_000:
            raise ValueError("三维交接每轴须为 2–512 个样点，总计最多 200 万点。")
    elif size > 2_000_000 or max(shape[:2]) > 240:
        raise ValueError("CUBE 限 200 万个体素，横截面每轴不超过 240 点。")
    atoms = []
    for _ in range(abs(count)):
        entry = row()
        if len(entry) != 5 or not 1 <= _integer(entry[0]) <= 118:
            raise ValueError("CUBE 原子行不完整或含未知中心。")
        atoms.append((_integer(entry[0]), *(number(token) for token in entry[1:])))

    def tokens():
        for line in lines:
            if len(line) > 65536:
                raise ValueError("CUBE 数据行过长。")
            yield from line.split()

    stream = tokens()
    if count < 0:
        if _integer(next(stream, "")) != 1:
            raise ValueError("多轨道 CUBE 请先拆分为单个标量场。")
        _integer(next(stream, ""))
    values = np.fromiter((number(t) for t in itertools.islice(stream, size + 1)), dtype=float)
    if values.size != size:
        raise ValueError("CUBE 体素数与头部声明不符。")
    return origin, step, values.reshape(shape), atoms


def _read(text):
    # The original 2-D reader also accepts single layers and an explicit orbital ID.
    return read_grid(text)[:3]


def render_cube(text, out_dir, *, system_id="s1", quantity, slice_index=None):
    """Draw a single xy grid plane. The caller must identify the physical quantity."""
    if quantity not in ("orbital", "density"):
        raise ValueError("请明确 CUBE 物理量为 orbital（轨道振幅）或 density（总电子密度）。")
    sid = validate_id(system_id)
    origin, step, grid = _read(text)
    if quantity == "density" and grid.min() < 0:
        raise ValueError("所给场含负数，不能按非负总电子密度展示。")
    if slice_index is None:
        slice_index = int(np.abs(grid).max(axis=(0, 1)).argmax()) + 1
    if type(slice_index) is not int or not 1 <= slice_index <= grid.shape[2]:
        raise ValueError("CUBE 层号从 1 开始，且不可超出 z 方向尺寸。")
    plane = grid[:, :, slice_index - 1]
    z = origin[2] + (slice_index - 1) * step[2]
    width, height = np.array(step[:2]) * plane.shape
    if min(width, height) / max(width, height) < 0.04:
        raise ValueError("截面长宽差异过大，请先裁取合适网格。")
    scale = min(540 / width, 312 / height)
    dx, dy = scale * step[0], scale * step[1]
    left, bottom = 375 - scale * width / 2, 277 + scale * height / 2
    top = bottom - scale * height
    peak = float(np.abs(plane).max())
    orbital = quantity == "orbital"
    unit = "bohr^(-3/2)" if orbital else "e bohr^-3"
    title = "Orbital amplitude" if orbital else "Electron density"

    def color(v):
        return mix(
            "#F5F7FA", ORANGE if v < 0 else BLUE if orbital else TEAL, abs(v) / peak if peak else 0
        )

    c = Canvas()
    c.header(title, f"CUBE   /   XY PLANE {slice_index}")
    for i, j in np.ndindex(plane.shape):
        c.rect(left + i * dx, bottom - (j + 1) * dy, dx, dy, color(plane[i, j]))
    c.line((left, bottom), (left + width * scale, bottom), INK)
    c.line((left, bottom), (left, top), INK)
    for n, edge, spacing, axis in ((plane.shape[0], left, dx, 0), (plane.shape[1], bottom, -dy, 1)):
        for k in sorted({0, (n - 1) // 2, n - 1} if n * abs(spacing) > 180 else {0}):
            p = edge + (k + 0.5) * spacing
            label = f"{origin[axis] + k * step[axis]:.5g}"
            if axis == 0:
                c.line((p, bottom), (p, bottom + 6), MUTED)
                c.text(p, bottom + 22, label, 14, MUTED, "middle")
            else:
                c.line((left - 6, p), (left, p), MUTED)
                c.text(left - 10, p, label, 14, MUTED, "end")
    c.text(left, top - 24, "y  /  bohr", 15, MUTED)
    c.text(375, bottom + 42, "x  /  bohr", 15, MUTED, "middle")
    c.text(738, 102, unit, 17)
    for k in range(150):
        v = peak * (1 - (2 if orbital else 1) * k / 149)
        c.rect(740, 130 + k * 2, 25, 2, color(v))
    for p, v in ((130, peak), (430, -peak if orbital else 0)):
        c.text(782, p, f"{v:.6g}", 15)
    if orbital:
        c.text(782, 280, "0", 15)
    c.text(34, 526, f"z = {z:.6g} bohr     /     {plane.shape[0]} x {plane.shape[1]} samples", 16)
    c.text(924, 526, "LINEAR SCALE", 15, TEAL, "end")
    label = "轨道振幅" if orbital else "总电子密度"
    out = Output(out_dir)
    stem = sid + "-cube"
    rows = (
        [i + 1, j + 1, origin[0] + i * step[0], origin[1] + j * step[1], z, float(plane[i, j])]
        for i, j in np.ndindex(plane.shape)
    )
    out.table(sid, stem, label + "截面数据", ["i", "j", "x_bohr", "y_bohr", "z_bohr", unit], rows)
    out.figure(
        sid,
        stem,
        label + "截面",
        "导入单场 CUBE，物理量和单位须由提供者确认。各格为原始样点，色标线性，未插值。",
        f"第 {slice_index} 层，z = {z:.6g} bohr，范围 [{plane.min():.6g}, {plane.max():.6g}] {unit}。"
        + (
            "蓝正橙负，轨道整体相位任意，不能由颜色判定电荷正负。"
            if orbital
            else "仅显示该截面，不代表积分电子数。"
        ),
        c,
    )
    return out.result()
