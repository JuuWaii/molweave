"""Orthographic projections, explicit scale and one-based atom/measurement correspondence."""

from __future__ import annotations

import itertools
import math

import numpy as np

from .canvas import BLUE, INK, MUTED, ORANGE, TEAL, Canvas
from .geometry import coordinates, measure_geometry
from .output import Output
from .prepare import system_id

COLORS = {
    "H": "#D9E3EC",
    "O": "#CA3A34",
    "C": "#354655",
    "N": "#3264BE",
    "S": "#E3B32F",
    "F": "#56C38F",
    "Cl": "#279C5B",
    "Br": "#9C422C",
    "I": "#72509D",
    "P": "#E5862E",
    "Si": "#48808D",
    "B": "#CA7591",
    "Fe": "#AC5824",
    "Ni": "#36878B",
    "Cu": "#AC6639",
    "Zn": "#6777AD",
    "Mg": "#6A9450",
    "Na": "#8265C1",
}
PALETTE = ["#5E69A6", "#CC665A", "#327E80", "#964D86", "#AA7236", "#3A8265", "#516A8B", "#935454"]


def cell_edges(s):
    if not s.get("cell"):
        return []
    rows = np.asarray(s["cell"])
    edges = []
    for bits in itertools.product((0, 1), repeat=3):
        origin = np.array(bits) @ rows
        for axis, bit in enumerate(bits):
            if bit == 0:
                edges.append((origin, origin + rows[axis], axis if not any(bits) else -1))
    return edges


def _rotation(x, y, z):
    a, b, c = np.radians([x, y, z])
    sa, sb, sc = np.sin([a, b, c])
    ca, cb, cc = np.cos([a, b, c])
    return np.array(
        [
            [cb * cc, sa * sb * cc - ca * sc, ca * sb * cc + sa * sc],
            [cb * sc, sa * sb * sc + ca * cc, ca * sb * sc - sa * cc],
            [-sb, sa * cb, ca * cb],
        ]
    )


def _cameras(points, cell):
    if len(points) > 70:
        return [_rotation(24, -33, 4), _rotation(-38, 40, -10)]
    _, v = np.linalg.eigh(np.cov(points.T)) if len(points) > 1 else (None, np.eye(3))
    base = np.array([v[:, 2], v[:, 1], v[:, 0]])
    for row in base[:2]:
        if row[np.argmax(abs(row))] < 0:
            row *= -1
    base[2] = np.cross(base[0], base[1])
    if cell:
        base = np.eye(3)
        bounds = np.vstack([points, np.array(list(itertools.product((0, 1), repeat=3))) @ cell])
    else:
        bounds = points
    # Pick well separated lines of sight, favouring visible atom separation.
    i, j = np.triu_indices(len(points), 1)

    def score(cam):
        xy = points @ cam[:2].T
        extent = np.ptp(bounds @ cam[:2].T, axis=0)
        scale = min(740 / max(1, extent[0]), 315 / max(1, extent[1]))
        dist = np.linalg.norm(xy[i] - xy[j], axis=1) * scale
        return (
            (
                np.minimum(dist, 85).mean()
                + np.percentile(dist, 6)
                + dist.min()
                + 0.07 * scale * np.ptp(xy[:, 0])
            )
            if len(dist)
            else 0
        )

    choices = [
        _rotation(a, b, 0) @ base for a in (0, 25, -25, 50, -50, 80) for b in (0, 23, -23, 42, -42)
    ]
    if cell:
        choices = [
            _rotation(a, b, 3) for a in (18, 29, 39, 54, -22, -46) for b in (16, 31, 49, -19, -36, -58)
        ]
    first = max(choices, key=score)

    def distinct(cam):
        # Disfavor symmetric views with identical projections (especially planar inputs).
        xy = (points - points.mean(axis=0)) @ (cam[:2] - first[:2]).T
        return score(cam) + 200 * np.linalg.norm(xy) / max(
            1, np.linalg.norm(points - points.mean(axis=0))
        )

    second = max([cam for cam in choices if abs(cam[2] @ first[2]) < 0.67], key=distinct)
    return first, second


def _scale_bar(canvas, scale):
    target = 135 / scale
    power = 10 ** math.floor(math.log10(target))
    value = max(v * power for v in (1, 2, 5) if v * power <= target + 1e-10)
    start = 919 - value * scale
    canvas.line((start, 526), (919, 526), INK, 2.5)
    for x in (start, 919):
        canvas.line((x, 520), (x, 532), INK, 2)
    canvas.text(start - 12, 526, f"{value:g} Å", 16, INK, "end")


def _draw(s, measure, points, cam, idx, source):
    canvas = Canvas()
    symbols = [a["element"] for a in s["atoms"]]
    legend = sorted(set(symbols))
    n = len(points)
    colors = {e: COLORS.get(e, PALETTE[i % len(PALETTE)]) for i, e in enumerate(legend)}
    edges = cell_edges(s)
    all_points = np.vstack([points, *[v for edge in edges for v in edge[:2]]])
    view = all_points @ cam.T
    span = np.ptp(view, axis=0)
    mid = (view.min(axis=0) + view.max(axis=0)) / 2
    scale = min(745 / max(1, span[0]), 318 / max(1, span[1]), 190)
    pos = (view - mid) * [scale, -scale, scale] + [480, 280, 0]
    if edges:
        for k, (_, _, axis) in enumerate(edges):
            p, q = pos[n + k * 2, :2], pos[n + k * 2 + 1, :2]
            canvas.line(
                p, q, [ORANGE, TEAL, BLUE][axis] if axis >= 0 else "#9BADB8", 2.1 if axis >= 0 else 1.3
            )
    if n <= 400:
        rmax = min(42, max(3, scale * (0.40 if edges else 0.265)))
        if n > 1:
            i, j = np.triu_indices(n, 1)
            distances = np.linalg.norm(pos[i, :2] - pos[j, :2], axis=1)
            rmax = min(rmax, max(6, np.percentile(distances, min(10, 42 / n)) * 0.5))
    else:
        rmax = max(1.8, min(9, scale * 0.30))
    radii = [rmax * (0.72 if e == "H" else 1.0) for e in symbols]
    for k, (_, h, a, ha, *_) in enumerate(measure["hbond_candidates"]):
        p, q = pos[h - 1, :2], pos[a - 1, :2]
        canvas.line(p, q, TEAL, 2.8, True)
        if k == 0 and np.linalg.norm(p - q) > 190 and n <= 12:
            x, y = (p + q) / 2
            if (
                min(np.linalg.norm(pos[:n, :2] - [x, y - 24], axis=1)) > 90
                and y > 118
                and abs(p[1] - q[1]) < 0.3 * np.linalg.norm(p - q)
            ):
                canvas.text(x, y - 24, f"{ha:.3f} Å", 17, TEAL, "middle")
    width = min(14, max(0.9, rmax * 0.42))
    # Draw sticks behind the spheres to keep atom indices legible in both views.
    if n <= 5000:
        for i, j, _ in s["bonds"]:
            p, q = pos[i - 1, :2], pos[j - 1, :2]
            canvas.line(p, q, "#8396A4", width)
            if width > 3:
                canvas.line(p, q, "#B1C1CB", width * 0.65)
    indexed = True
    for i in np.argsort(pos[:n, 2], kind="stable"):
        p = pos[i, :2]
        e = symbols[i]
        r = radii[i]
        canvas.dot(*p, r, colors[e], r >= 5)
        tag = f"{e}{i + 1}"
        size = round(min(20, r * 1.27 / (0.61 * len(tag))))
        if n <= 60 and size < 11 and r >= 10:
            tag = str(i + 1)
            size = round(min(16, r * 1.32 / (0.61 * len(tag))))
        if n <= 60 and size >= 11:
            color = INK if e in {"S", "F", "H", "P"} else "#FFFFFF"
            canvas.text(*p, tag, size, color, "middle")
        else:
            indexed = False
    formula = s["formula"] if len(s["formula"]) < 22 else s["id"].upper()
    canvas.header(
        f"{formula}   /   {n} atom{'s' if n != 1 else ''}", f"{source}    /    VIEW {'AB'[idx]}"
    )
    x = 42
    for el in legend[:7]:
        canvas.dot(x, 526, 7, colors[el])
        canvas.text(x + 14, 526, el, 16)
        x += 60
    if len(legend) > 7:
        canvas.text(x, 526, f"+{len(legend) - 7}", 15, MUTED)
        x += 60
    if edges:
        for label, color in zip("abc", (ORANGE, TEAL, BLUE)):
            canvas.line((x, 526), (x + 22, 526), color, 2.5)
            canvas.text(x + 28, 526, label, 16)
            x += 56
    elif measure["hbond_candidates"]:
        canvas.line((x, 526), (x + 36, 526), TEAL, 2.8, True)
        canvas.text(x + 45, 526, "H-bond candidate", 15, TEAL)
    _scale_bar(canvas, scale)
    return canvas, indexed


def describe(s, m):
    def tag(i):
        return s["atoms"][i - 1]["element"] + str(i)

    comments = []
    if s.get("cell"):
        cell = np.array(s["cell"])
        lengths = "、".join(f"{np.linalg.norm(row):.3f}" for row in cell)
        flags = " ".join("T" if b else "F" for b in s["pbc"])
        comments.append(
            f"晶胞 a、b、c 长度依次为 {lengths} Å，体积 {abs(np.linalg.det(cell)):.3f} Å³，周期标志 {flags}。仅表示所给原子，不含跨胞连接。"
        )
    if m["hbond_candidates"]:
        d, h, a, ha, da, theta = m["hbond_candidates"][0]
        comments.append(
            f"共 {len(m['hbond_candidates'])} 组几何候选，最近为 {tag(d)}–{tag(h)}···{tag(a)}，H···A {ha:.4f} Å，D···A {da:.4f} Å，∠DHA {theta:.2f}°。仅依据几何筛选（D/A 为 N、O 或 F，H···A ≤ 2.5 Å，D···A ≤ 3.5 Å，∠DHA ≥ 120°），未验证受体化学或相互作用能。"
        )
    if m["distances"]:
        i, j, r = min(m["distances"], key=lambda item: item[2])
        n = len(s["atoms"])
        scope = "最近原子对" if len(m["distances"]) == n * (n - 1) // 2 else "所列连接中最短的一对"
        comments.append(f"{scope}为 {tag(i)}–{tag(j)}，间距 {r:.4f} Å。")
    if m["angles"]:
        i, j, k, a = m["angles"][0]
        comments.append(f"∠{tag(i)}–{tag(j)}–{tag(k)} 为 {a:.2f}°。")
    if not comments:
        comments.append(f"共 {len(s['atoms'])} 个原子，未列出可测连接。")
    return "".join(comments)


def draw_structure(out, s, stem, calculated=False):
    sid = system_id(s["id"])
    m = measure_geometry(s)
    out.warnings.extend(m["warnings"])
    if m["distances"]:
        out.table(
            sid,
            stem + "-distances",
            "原子间距离" if len(s["atoms"]) <= 80 else "连接距离",
            ["i", "j", "distance_A"],
            m["distances"],
        )
    if m["angles"]:
        out.table(sid, stem + "-angles", "连接夹角", ["i", "j", "k", "angle_ijk_deg"], m["angles"])
    if m["hbond_candidates"]:
        out.table(
            sid,
            stem + "-contacts",
            "氢键几何候选",
            ["D", "H", "A", "HA_A", "DA_A", "DHA_deg"],
            m["hbond_candidates"],
        )
    analysis = describe(s, m)
    if calculated:
        source = "OUTPUT COORDINATES"
        label = "计算输出坐标，未据此认定优化收敛或驻点类型"
    elif s.get("format") == "smiles":
        source = "INITIAL GUESS"
        label = "手工水二聚体初猜" if s["source"] == "water_dimer_guess" else s["source"] + " 初猜"
        label += "，未经量化优化"
    else:
        source = "INPUT CELL" if s.get("cell") else "INPUT GEOMETRY"
        label = "输入晶胞" if s.get("cell") else "输入坐标"
        label += "，未验证优化状态"
    points = np.array(coordinates(s))
    cams = _cameras(points, s.get("cell"))
    for i, cam in enumerate(cams[:1] if len(points) == 1 and not s.get("cell") else cams):
        canvas, indexed = _draw(s, m, points, cam, i, source)
        title = f"{s['name']} · {'输出' if calculated else '结构'}视图 {'AB'[i]}"
        caption = label + "。正交投影，球径示意，标尺仅用于投影平面。"
        if not indexed:
            caption += "未全标原子序号，请按 XYZ 行序或坐标表定位。"
        if len(points) > 5000:
            caption += "为便于查看，超过 5000 个原子时仅绘制全部原子位置和已有晶胞，不绘制连接。"
        elif s.get("format") != "smiles":
            caption += "连线按几何近邻或输入连接绘制，不代表实测键级。"
        out.figure(
            sid, stem + ("-b" if i else ""), title, caption, analysis, canvas, rotation=cam.tolist()
        )


def render_structure(structure, out_dir):
    from .vmd import view_script

    s = structure
    sid = system_id(s["id"])
    out = Output(out_dir)
    out.add(sid, sid + ".xyz", "晶胞扩展 XYZ" if s.get("cell") else "三维坐标", s["xyz"])
    if s.get("sdf"):
        out.add(sid, sid + ".sdf", "含键级的初猜构象", s["sdf"])
    if s.get("original"):
        fmt = s["format"]
        out.add(sid, sid + "-original." + fmt, "输入原件 · " + fmt.upper(), s["original"])
    rows = (
        [i, a["element"], a["x"], a["y"], a["z"], a.get("serial", "")]
        for i, a in enumerate(s["atoms"], 1)
    )
    out.table(
        sid,
        sid + "-atoms",
        "原子序号与坐标",
        ["index", "element", "x_A", "y_A", "z_A", "pdb_serial"],
        rows,
    )
    out.add(sid, sid + "-view.tcl", "VMD 视图脚本", view_script(s))
    draw_structure(out, s, sid)
    return out.result()
