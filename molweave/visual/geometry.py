"""Bounded spatial search and geometry measurements in the supplied frame."""

from __future__ import annotations

import itertools
import math
from collections import defaultdict

import numpy as np

from .formats import NUMBERS, TABLE


def coordinates(s):
    return [(a["x"], a["y"], a["z"]) for a in s["atoms"]]


def _points(s, indices):
    if any(type(i) is not int or i < 1 or i > len(s["atoms"]) for i in indices) or len(
        set(indices)
    ) != len(indices):
        raise ValueError("请提供从 1 起算、互异且在范围内的原子序号。")
    return [tuple(s["atoms"][i - 1][k] for k in "xyz") for i in indices]


def distance(structure, i, j):
    return math.dist(*_points(structure, (i, j)))


def _angle(a, b, c):
    ab, bc = math.dist(a, b), math.dist(b, c)
    if min(ab, bc) < 1e-10:
        raise ValueError("重合原子之间无法定义角度。")
    cosine = sum((x - y) * (z - y) for x, y, z in zip(a, b, c)) / (ab * bc)
    return math.degrees(math.acos(max(-1, min(1, cosine))))


def angle(structure, i, j, k):
    return _angle(*_points(structure, (i, j, k)))


OFFSETS = tuple(itertools.product((-1, 0, 1), repeat=3))


def neighbors(points, width):
    tiles = defaultdict(list)
    checks = 0
    for j, (x, y, z) in enumerate(points):
        key = a, b, c = math.floor(x / width), math.floor(y / width), math.floor(z / width)
        for u, v, w in OFFSETS:
            bucket = tiles.get((a + u, b + v, c + w), ())
            checks += len(bucket)
            if checks > 4000000:
                raise ValueError("局部原子密度过高，超出近邻校验规模，请检查坐标单位或拆分帧。")
            for i in bucket:
                d = math.dist(points[i], points[j])
                if d <= width:
                    yield i, j, d
        tiles[key].append(j)


def infer_bonds(s, explicit):
    xyz = coordinates(s)
    elements = [a["element"] for a in s["atoms"]]
    radii = [TABLE.GetRcovalent(NUMBERS[symbol]) for symbol in elements]
    graph = {tuple(sorted((i, j))): order for i, j, order in s["bonds"]}
    if len(graph) > 12 * len(xyz):
        raise ValueError("原始连接记录过密，请检查拓扑。")
    close = False
    for i, j, d in neighbors(xyz, max(0.8, min(3.1, 2.32 * max(radii)))):
        if d < 0.35:
            raise ValueError(f"原子 {i + 1}、{j + 1} 间距小于 0.35 Å，请检查重合与单位。")
        if d < 0.55 * (radii[i] + radii[j]):
            close = True
        if not explicit and d <= max(0.8, 1.16 * (radii[i] + radii[j])):
            graph.setdefault((i + 1, j + 1), 1.0)
            if len(graph) > 12 * len(xyz):
                raise ValueError("候选连接过密，请核实单位或改用文字规划。")
    if close:
        s["warnings"].append("有原子间距低于共价半径和的 55%，请检查单位及近接触。")
    if any(s["pbc"]):
        # Equivalence modulo lattice translations. Do not turn boundary images into atoms.
        frac = np.array(xyz) @ np.linalg.inv(s["cell"])
        keys = set()
        for row in np.rint(frac * 1e7).astype(np.int64):
            key = tuple(int(v % 10000000 if repeat else v) for v, repeat in zip(row, s["pbc"]))
            if key in keys:
                raise ValueError("发现周期平移等价的重合原子，请核对晶胞边界是否重复计数。")
            keys.add(key)
        s["warnings"].append(
            "保留原始晶胞和全部提交坐标。仅绘制本帧内连接与直线距离，未搜索跨胞近邻或周期最短距离。"
        )
    if not explicit:
        s["warnings"].append(
            "连线由距离和共价半径估算，键级占位为 1。配位数、键级和成键性质需另行验证。"
        )
    s["bonds"] = [[i, j, v] for (i, j), v in sorted(graph.items())]


def measure_geometry(s):
    """Selected distances, angles and contacts. Public indices are one-based."""
    xyz = coordinates(s)
    symbols = [a["element"] for a in s["atoms"]]
    links = [set() for _ in xyz]
    for i, j, _ in s["bonds"]:
        links[i - 1].add(j - 1)
        links[j - 1].add(i - 1)
    pairs = (
        itertools.combinations(range(len(xyz)), 2)
        if len(xyz) <= 80
        else ((i - 1, j - 1) for i, j, _ in s["bonds"])
    )
    lengths = [[i + 1, j + 1, math.dist(xyz[i], xyz[j])] for i, j in pairs]
    angles, contacts = [], []
    warnings = []
    if len(xyz) <= 400:
        for j, bonded in enumerate(links):
            for i, k in itertools.combinations(sorted(bonded), 2):
                angles.append([i + 1, j + 1, k + 1, _angle(xyz[i], xyz[j], xyz[k])])
                if len(angles) >= 5000:
                    break
            if len(angles) >= 5000:
                warnings.append("角度表达到 5000 项上限，仅输出前 5000 项。")
                break
    else:
        warnings.append("超过 400 个原子，跳过角度穷举及氢键几何筛查。")
    if len(xyz) <= 400 and not any(s.get("pbc", [s.get("periodic")])):
        polar = {"O", "N", "F"}
        for h, el in enumerate(symbols):
            if el != "H" or len(links[h]) != 1:
                continue
            d = next(iter(links[h]))
            if symbols[d] not in polar:
                continue
            for a, other in enumerate(symbols):
                if a == d or other not in polar or a in links[d] or a in links[h]:
                    continue
                ha, da = math.dist(xyz[h], xyz[a]), math.dist(xyz[d], xyz[a])
                if ha <= 2.5 and da <= 3.5:
                    theta = _angle(xyz[d], xyz[h], xyz[a])
                    if theta >= 120:
                        contacts.append([d + 1, h + 1, a + 1, ha, da, theta])
    contacts.sort(key=lambda row: row[3])
    return {"distances": lengths, "angles": angles, "hbond_candidates": contacts, "warnings": warnings}
