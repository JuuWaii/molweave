"""A self-contained, noninteractive plot of the replay, drawn solely from typed data."""

import math
from html import escape

import numpy as np

from .path_geometry import _points

_INK = "#132d40"
_MUTED = "#435d71"
_BAND = "#116b63"
_COLORS = ("#2854a2", "#ac441e")
_SIDES = ("负侧", "正侧")
_FILL = {"C": "#314964", "O": "#b13645", "N": "#355fc7", "H": "#ffffff", "F": "#117452"}


class _Plot:
    def __init__(self, title, verdict):
        self.rows = [
            '<svg xmlns="http://www.w3.org/2000/svg" width="1440" height="990" viewBox="0 0 1440 990" role="img">',
            f"<title>{escape(title)}</title><desc>{escape(verdict)}。离散路径与两条独立松弛轨迹，零点为峰顶复算电子能。</desc>",
            '<rect width="1440" height="990" fill="#fff"/>',
            '<g font-family="Arial, PingFang SC, Microsoft YaHei, Noto Sans CJK SC, sans-serif">',
        ]

    def text(self, x, y, s, size=18, color=_MUTED, anchor="start", bold=False):
        self.rows.append(
            f'<text x="{x:g}" y="{y:g}" fill="{color}" font-size="{size}" '
            f'font-weight="{650 if bold else 400}" text-anchor="{anchor}">{escape(str(s))}</text>'
        )

    def line(self, x, y, x2, y2, color="#cbd6df", width=1, dash=""):
        self.rows.append(
            f'<line x1="{x:.3f}" y1="{y:.3f}" x2="{x2:.3f}" y2="{y2:.3f}" stroke="{color}" '
            f'stroke-width="{width}" stroke-dasharray="{dash or "none"}"/>'
        )

    def dot(self, x, y, r, color, stroke):
        self.rows.append(
            f'<circle cx="{x:.3f}" cy="{y:.3f}" r="{r:g}" fill="{color}" stroke="{stroke}" stroke-width="1.5"/>'
        )

    def path(self, points, color, dashed=False):
        if len(points) > 1:
            xy = " ".join(f"{x:.3f},{y:.3f}" for x, y in points)
            self.rows.append(
                f'<polyline points="{xy}" fill="none" stroke="{color}" stroke-width="3" '
                f'stroke-linejoin="round" stroke-dasharray="{"8 5" if dashed else "none"}"/>'
            )
        for i, (x, y) in enumerate(points):
            end = i in (0, len(points) - 1)
            if not end and len(points) > 65:
                continue
            r = 6 if end else (4 if len(points) <= 20 else 2.5)
            self.dot(x, y, r, "white" if dashed else color, color)


def _scale(values):
    lo, hi = min(0.0, min(values)), max(0.0, max(values))
    step = 10 ** math.floor(math.log10(max(hi - lo, 1e-8) / 4))
    unit = next(f * step for f in (1, 2, 2.5, 5, 10) if (hi - lo) / 4 <= f * step)
    low, high = math.floor(lo / unit), math.ceil(hi / unit)
    if low == high:
        low -= 1
    return [i * unit for i in range(low, high + 1)]


def _chart(g, neb, result):
    energies = [(x["energy_eh"] - result["peak_energy_eh"]) * neb["eh_kj_mol"] for x in neb["frames"]]
    traces = [[p["delta_kj_mol"] for p in side["trajectory"]] for side in result["sides"]]
    scale = _scale(energies + traces[0] + traces[1])

    def y(e):
        return 477 - 248 * (e - scale[0]) / (scale[-1] - scale[0])

    g.text(48, 162, "相对峰顶的电子能   ΔE / (kJ/mol)", 21, _INK, bold=True)
    g.text(440, 162, "CI-NEB 末轮", 19, _BAND, bold=True)
    g.text(794, 162, "独立松弛", 19, _INK, bold=True)
    for i, color in enumerate(_COLORS):
        x = 1010 + 184 * i
        g.line(x, 155, x + 48, 155, color, 3, "8 5" if i else "")
        g.dot(x + 24, 155, 5, "white" if i else color, color)
        g.text(x + 58, 162, _SIDES[i], 19, color, bold=True)
    for tick in scale:
        line = y(tick)
        for x, right in ((135, 632), (792, 1386)):
            g.line(x, line, right, line, "#698194" if tick == 0 else "#dbe3e9", 1.5 if not tick else 1)
            g.text(x - 14, line + 6, f"{tick:g}", 16, _MUTED, "end")
    points = []
    for i, e in enumerate(energies):
        x = 135 + 497 * i / (len(energies) - 1)
        points.append((x, y(e)))
        label = "A" if i == 0 else "B" if i == len(energies) - 1 else str(i + 1)
        g.text(x, 505, label, 17, _INK, "middle")
    g.path(points, _BAND)
    px, py = points[neb["peak_index"] - 1]
    g.dot(px, py, 8, _BAND, "white")
    g.text(px, py - 15, "内峰", 16, _BAND, "middle", True)
    g.text(383, 541, "路径图像编号（含 A、B）", 19, _INK, "middle")
    count = max(map(len, traces)) - 1
    for tick in sorted({round(count * i / 5) for i in range(6)}):
        g.text(792 + 594 * tick / max(count, 1), 505, tick, 17, _INK, "middle")
    for i, trace in enumerate(traces):
        g.path(
            [(792 + 594 * j / max(count, 1), y(e)) for j, e in enumerate(trace)], _COLORS[i], bool(i)
        )
    g.text(1089, 541, "接受步（0 为位移探针）", 19, _INK, "middle")


def _project(atoms):
    """One equal-scale orthographic view chosen for legibility across all three frames."""
    xyz = np.stack([_points(row) for row in atoms])
    i, j = np.triu_indices(xyz.shape[1], 1)
    best = -1
    for k in range(64):
        # Sample view directions on a hemisphere, never reflect a structure.
        z = (k + 0.5) / 64
        a = math.pi * (3 - math.sqrt(5)) * k
        c, s = math.cos(a), math.sin(a)
        basis = np.array([[-s, c, 0], [-c * z, -s * z, math.sqrt(1 - z * z)]])
        uv = xyz @ basis.T
        uv -= (uv.max(axis=1, keepdims=True) + uv.min(axis=1, keepdims=True)) / 2
        uv *= min(175 / np.abs(uv[:, :, 0]).max(), 78 / np.abs(uv[:, :, 1]).max())
        separation = np.linalg.norm(uv[:, i] - uv[:, j], axis=2).min()
        if separation > best:
            best = separation
            view = uv
    return view, max(5, min(17, 0.46 * best))


def _structures(g, seed, peak, result):
    sides = result["sides"]
    left, right = [s["trajectory"][-1] for s in sides]
    atoms = [left["atoms"], peak["atoms"], right["atoms"]]
    frames, radius = _project(atoms)
    for frame, (cx, color) in enumerate(
        zip((250, 720, 1190), (_COLORS[0], _BAND, _COLORS[1]), strict=True)
    ):
        if frame == 1:
            label = f"峰顶复算   ·   图像 {peak['config']['peak_index']}"
            caption = f"零点   {peak['energy_eh']:.10g} Eh"
        else:
            side = sides[frame // 2]
            last = side["trajectory"][-1]
            status = "收敛" if side["converged"] else "未收敛"
            label = f"{_SIDES[frame // 2]}末帧   ·   {last['step']} 步   ·   {status}"
            caption = f"ΔE   {last['delta_kj_mol']:+.7g} kJ/mol"
        g.text(cx, 607, label, 21, color, "middle", True)
        g.text(cx, 847, caption, 21, _INK, "middle", True)
        coords = [(cx + x, 724 - y) for x, y in frames[frame]]
        for a, b in seed["bonds"]:
            g.line(*coords[a - 1], *coords[b - 1], "#93a7b7", 3)
        for (x, y), atom in zip(coords, atoms[frame], strict=True):
            e = atom["element"]
            g.dot(x, y, radius, _FILL[e], _INK if e == "H" else "white")
            size = min(15, max(8, int(radius * 1.2)))
            g.text(x, y + size * 0.34, e, size, _INK if e == "H" else "white", "middle", True)


def render(data):
    seed, neb, peak, r = (data[k] for k in ("seed", "neb", "peak", "result"))
    title = f"{seed['formula']}    构象路径与两侧松弛"
    g = _Plot(title, r["verdict"])
    g.text(48, 61, title, 34, _INK, bold=True)
    g.text(1392, 59, "GFN2-xTB   /   气相   /   中性单重态", 20, _BAND, "end", True)
    g.text(48, 104, r["verdict"], 23, _INK, bold=True)
    g.text(1392, 102, "同序叠合筛查   ·   正负方向取决于振型符号", 17, _MUTED, "end")
    g.line(48, 125, 1392, 125)
    _chart(g, neb, r)
    g.line(48, 564, 1392, 564)
    _structures(g, seed, peak, r)
    g.line(48, 872, 1392, 872)
    g.text(
        48,
        903,
        "图像与接受步只表示离散次序。结构为同方向、同尺度正交投影，连线仅示意原始近邻。两侧独立松弛，未做 IRC 或末态频率复核。",
        17,
        _INK,
    )
    g.text(
        48,
        933,
        "零点为峰顶复算电子能，不含零点能或热修正。仅重放包内记录，未重算电子结构，不能确认来源真伪、构象连接、机理或自由能。",
        17,
        _INK,
    )
    g.text(
        48,
        969,
        f"机理谱 MolWeave {data['version']}  ·  原包 {data['package_version']}  ·  MolWeave contributors",
        15,
    )
    g.text(1392, 969, f"ZIP SHA-256   {data['sha256']}", 15, _MUTED, "end")
    return "".join(g.rows) + "</g></svg>"
