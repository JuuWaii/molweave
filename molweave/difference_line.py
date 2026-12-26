"""Read-only report derivatives of an already verified, full-basis difference field."""

from __future__ import annotations

import csv
from io import StringIO
from itertools import pairwise

from .storage import encode
from .visual.canvas import BLUE, GRID, INK, MUTED, ORANGE, TEAL, Canvas


def _label(atom):
    return f"{atom['element']}{atom['index']}"


def _ends(view):
    return tuple(view["atoms"][view[k] - 1] for k in ("a", "b"))


def _csv(view):
    buf = StringIO(newline="")
    table = csv.writer(buf)
    a, b = _ends(view)
    table.writerow(
        (
            "index",
            "distance_angstrom",
            "x_angstrom",
            "y_angstrom",
            "z_angstrom",
            "delta_rho_e_per_bohr3",
            "nearest_ix",
            "nearest_iy",
            "nearest_iz",
            "nearest_x_angstrom",
            "nearest_y_angstrom",
            "nearest_z_angstrom",
            "nearest_delta_rho_e_per_bohr3",
            "offset_angstrom",
            "atom_a",
            "fragment_a",
            "atom_b",
            "fragment_b",
            "method",
            "basis",
            "run_id",
            "input_sha256",
            "cube_sha256",
            "ab_angstrom",
            "plan_id",
            "reference",
            "sampling",
            "nearest_source",
            "molweave_version",
        )
    )
    for p in view["points"]:
        n = p["nearest"]
        table.writerow(
            (
                p["index"],
                p["distance_angstrom"],
                *p["xyz_angstrom"],
                p["value"],
                *n["indices"],
                *n["xyz_angstrom"],
                n["value"],
                n["offset_angstrom"],
                _label(a),
                a["fragment"],
                _label(b),
                b["fragment"],
                view["method"],
                view["basis"],
                view["run_id"],
                view["input_sha256"],
                view["cube_sha256"],
                view["distance_angstrom"],
                view["plan_id"],
                "Li_plus_and_all_other_atoms_neutral_full_basis"
                if "cp_fragments" in view
                else "neutral_waters_full_basis",
                "direct_ao",
                "cube_65x65x65",
                view["software"]["version"],
            )
        )
    return buf.getvalue().encode("utf-8")


def _panel(c, x0, title, points):
    width, zero, height = 353, 252, 105
    c.text(x0, 100, title, 17)
    c.text(x0 + width, 100, "e/bohr^3", 14, MUTED, "end")
    first, last = points[0]["distance_angstrom"], points[-1]["distance_angstrom"]
    peak = max(abs(p["value"]) for p in points)
    for i in range(5):
        x = x0 + width * i / 4
        c.line((x, zero - height), (x, zero + height), GRID, 1, dash=i == 2)
        c.text(x, 379, f"{first + (last - first) * i / 4:.3f}", 13, MUTED, "middle")
    for i in (-1, 0, 1):
        y = zero - height * i
        color = {1: ORANGE, 0: MUTED, -1: BLUE}[i]
        c.line((x0, y), (x0 + width, y), GRID if i else MUTED)
        if not i or peak:
            c.text(x0 - 9, y, f"{i * peak:+.2e}" if i else "0", 13, color, "end")
    c.text(x0 + width / 2, 406, "Distance from A (Angstrom)", 14, MUTED, "middle")

    def point(i, value):
        return x0 + width * i / (len(points) - 1), zero - height * (value / peak if peak else 0)

    # Straight segments join consecutive direct samples. Only the stroke is split at zero.
    for i, (a, b) in enumerate(pairwise(points)):
        u, v = a["value"], b["value"]
        left, right = point(i, u), point(i + 1, v)
        if u < 0 < v or v < 0 < u:
            cross = point(i + u / (u - v), 0)
            c.line(left, cross, ORANGE if u > 0 else BLUE, 2.2)
            c.line(cross, right, ORANGE if v > 0 else BLUE, 2.2)
        else:
            c.line(left, right, ORANGE if max(u, v) > 0 else BLUE if min(u, v) < 0 else INK, 2.2)
    mid = len(points) // 2
    c.dot(*point(mid, points[mid]["value"]), 4, TEAL)


def _figure(view):
    c = Canvas()
    a, b = _ends(view)
    c.header(
        f"Density difference    A = {_label(a)}    B = {_label(b)}",
        f"{view['method']} / {view['basis']}     |     {view['distance_angstrom']:.6f} Angstrom",
    )
    _panel(c, 104, "A to B    /    201 samples", view["points"])
    _panel(c, 561, "Middle 50%    /    own scale", view["points"][50:151])
    p = view["points"][100]
    n = p["nearest"]
    c.dot(39, 450, 4, TEAL)
    c.text(53, 450, f"Midpoint    {p['value']:+.6e} e/bohr^3", 16, TEAL)
    c.text(
        926,
        450,
        f"Nearest CUBE    {n['value']:+.6e} e/bohr^3    |    offset {n['offset_angstrom']:.6f} Angstrom",
        15,
        MUTED,
        "end",
    )
    c.text(34, 476, "Direct AO samples in the full cluster basis", 14, MUTED)
    c.text(680, 476, "+ local increase", 14, ORANGE)
    c.text(926, 476, "- local decrease", 14, BLUE, "end")
    c.text(
        34,
        526,
        f"MolWeave {view['software']['version']}   /   MolWeave contributors   /   github.com/JuuWaii/molweave",
        13,
        INK,
    )
    c.text(
        926,
        526,
        f"Run {view['run_id']}   /   CUBE sha256 {view['cube_sha256'][:16]}...",
        14,
        MUTED,
        "end",
    )
    return c


def _root(view):
    return f"derived/{view['run_id']}/density-line/line"


def files(view, result):
    base = _root(view)
    c = _figure(view)
    data = {
        **view,
        "kind": "derived-density-line",
        "selection": "nearest Li to O" if "cp_fragments" in view else "nearest interfragment H to O",
        "sampling": "Direct AO values in the full cluster basis. Indices start at 1. Nearest CUBE node per axis, half steps round up.",
        "evidence_sha256": result["density_difference"]["evidence_sha256"],
        "output_sha256": result["output_sha256"],
    }
    return {
        base + ".csv": _csv(view),
        base + ".json": encode(data),
        base + ".png": c.png(),
        base + ".svg": c.svg(),
    }


def describe(doc, view):
    a, b = _ends(view)
    base = _root(view)
    pair = f"{_label(a)} → {_label(b)}"
    rule = "Li 到最近的 O" if "cp_fragments" in view else "距离最短的跨水分片 H 到 O"
    doc.line(f"原子间差分密度曲线 · {pair}", "h4")
    doc.line(
        f"导出时从记录 {view['run_id']} 复核并派生。选取{rule}，等距时按起点、终点编号升序。"
        f"图中 A、B 是原子端点，分别属片段 {a['fragment']}、{b['fragment']}。横轴从 A 起算，单位 Å。"
        "在全簇基组下用原子轨道和 ΔD 直接求值，含两端共 201 点。连线只帮助阅读。"
    )
    doc.figure(
        {
            "path": base + ".png",
            "title": f"{pair} · {view['distance_angstrom']:.6f} Å · {view['method']} / {view['basis']}",
            "caption": "左图为全程，右图为中间 50%，各自使用线性对称纵轴。橙色为正、蓝色为负，圆点为中点。",
            "analysis": "最近格点逐轴就近取整，正好半格取较大编号。空间偏移会引起读数差异，尤其在原子核附近。"
            "峰谷仅描述相对片段参考态的局部电子密度增减，不能推出键级、原子电子得失或能垒。",
        }
    )
    doc.table(
        ["位置", "距起点 / Å", "直接 Δρ / (e/bohr³)", "最近 CUBE 格点 Δρ / (e/bohr³)", "偏移 / Å"],
        [
            [
                name,
                f"{p['distance_angstrom']:.7g}",
                f"{p['value']:+.8g}",
                f"{p['nearest']['value']:+.8g}",
                f"{p['nearest']['offset_angstrom']:.6g}",
            ]
            for name, p in zip(("起点", "中点", "终点"), view["points"][::100])
        ],
    )
    doc.links(
        [
            (base + "." + ext, label)
            for ext, label in (
                ("csv", "201 点坐标与最近格点 CSV"),
                ("json", "算法、来源与数据 JSON"),
                ("svg", "曲线矢量图 SVG"),
                ("png", "高清曲线 PNG"),
            )
        ]
    )
