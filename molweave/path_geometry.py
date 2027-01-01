"""Ordered nonperiodic XYZ endpoints -> a checked seed, never an energy or trajectory."""

from __future__ import annotations

import math
import re
import unicodedata
from itertools import combinations, pairwise

import numpy as np

from . import assembly_geometry as xyz
from . import path_arc
from .compute._g09_alignment import _fit, _rms
from .compute._g09_input import _decimal
from .compute._rrho_pair import _distances
from .compute._torsion import _side
from .ensemble._measurements import _series
from .visual.formats import TABLE

# Project-authored teaching coordinates. The example never confers an archive credential.
EXAMPLE = (
    """5
Formic acid A (Angstrom)
C 0.0627514318162431 0.011717806467945784 -6.65242601311128e-17
O 1.2532190457912984 -0.06159774786688651 1.8048288900206795e-16
O -0.6391202366685433 1.1322547250206816 -2.3351577983551803e-16
H -0.620938998369884 -0.8508164555664625 3.9444961110309586e-16
H -0.0529112425691139 1.9084416719447217 -2.74892460138533e-16
""",
    """5
Formic acid B (Angstrom)
C 0.03598068276082911 0.014049809243147813 2.839546636098053e-16
O 1.2222721472044658 -0.017027886280648 -4.2029539295679596e-16
O -0.6708147923262018 1.1455382699015357 1.7722907491489578e-16
H -0.5909167472001002 -0.9033097567595576 3.227222385320546e-16
H -1.6265212904389938 1.0107495638955226 -3.636105840999608e-16
""",
)
LIMITS = [
    "仅为离散几何初值。图像间隔不代表时间，未优化、未算能量，不能判断连续轨迹、过渡态、势垒或速率。",
    "按原子序号等权叠合。请自行核实同元素映射、桥键键级与构象关系。近邻图不证明化学连接。",
    "以下均为启发式筛查。R 是两原子的 RDKit 共价半径之和，距离 ≤1.20R 记为近邻。",
    "近邻须在 0.70R 至 1.20R 内，与两端键长线性内插值相差超过 8% 提醒，超过 20% 阻止下载。",
    "非邻接距离 ≤1.45R 或 ≤0.65V 提醒，≤1.20R 或 ≤0.50V 阻止下载。V 为 RDKit 范德华半径之和。",
    "相邻图像间还会沿直线检查近接与坍缩，不能排除所有穿越。",
]


def _points(atoms):
    return np.array([[a[k] for k in ("x", "y", "z")] for a in atoms], dtype=float)


def _atoms(elements, points):
    return [
        {"index": n, "element": e, "x": float(x), "y": float(y), "z": float(z)}
        for n, (e, (x, y, z)) in enumerate(zip(elements, points, strict=True), 1)
    ]


def coordinates(atoms):
    """Round-trippable binary64 coordinates with a fixed, non-identifying header."""
    return f"{len(atoms)}\nMolWeave Angstrom\n" + "".join(
        " ".join([a["element"], *(_decimal(repr(a[k])) for k in "xyz")]) + "\n" for a in atoms
    )


def _endpoint(text, side):
    if len(text.encode()) > xyz.LIMIT:
        raise xyz.TooLarge(f"{side} · 每份 XYZ 不得超过 32 KiB。")
    head = text.removeprefix("\ufeff").split("\n", 2)
    if re.fullmatch(r"[0-9]{1,3}", head[0].strip()) and not 4 <= int(head[0]) <= 32:
        raise ValueError(f"{side} · 请使用 4–32 个原子的单帧普通 XYZ。")
    if len(head) >= 2 and re.search(
        r"(?i)\b(?:solvated|aqueous|solvent|solution|smd|pcm|cpcm|cosmo|gbsa|alpb|pdb|fragment[s]?)\b|溶剂|溶液|分片",
        unicodedata.normalize("NFKC", head[1]),
    ):
        raise ValueError(f"{side} · 注释提示其他模型。请确认是单一完整的气相分子。")
    try:
        result = xyz.inspect(text)
    except xyz.TooLarge:
        raise
    except ValueError as exc:
        msg = str(exc).replace("片段", "端点").replace("2–64", "4–32")
        raise ValueError(f"{side} · {msg}") from None
    atoms = result["atoms"]
    if not 4 <= len(atoms) <= 32 or any(a["element"] not in path_arc.MAX_NEIGHBORS for a in atoms):
        raise ValueError(f"{side} · 只支持 4–32 个原子且元素限 H、C、N、O、F。")
    return result


def _pairs(elements):
    radii = [TABLE.GetRcovalent(e) for e in elements]
    for i, j in combinations(range(len(elements)), 2):
        yield i, j, radii[i] + radii[j]


def _bonds(elements, points):
    return [
        [i + 1, j + 1] for i, j, r in _pairs(elements) if math.dist(points[i], points[j]) <= 1.20 * r
    ]


def _handedness(points, neighbors):
    """Signed volumes about four-coordinate centers, in fixed atom order."""
    result = {}
    for center, group in neighbors.items():
        if len(group) == 4:
            v = points[np.array(sorted(group)) - 1] - points[center - 1]
            v /= np.maximum(np.linalg.norm(v, axis=1, keepdims=True), 1e-12)
            result[center] = float(np.linalg.det(v[:3] - v[3]))
    return result


def _graph(elements, bonds):
    neighbors = {i: set() for i in range(1, len(elements) + 1)}
    for i, j in bonds:
        neighbors[i].add(j)
        neighbors[j].add(i)
    return neighbors


def inspect(a_xyz, b_xyz):
    left, right = _endpoint(a_xyz, "A"), _endpoint(b_xyz, "B")
    elements = [x["element"] for x in left["atoms"]]
    if elements != [x["element"] for x in right["atoms"]]:
        raise ValueError("两端须原子数、元素和顺序逐行一致。请在原件中核实编号，本工具不会重排。")
    a, b = (_points(x["atoms"]) for x in (left, right))
    end, rotation, translation, improper = _fit(a, b)
    rmsd = _rms(a - end)
    warnings = ["同编号直接对应。请检查等价原子是否交换、手性与键连是否相同。距离近邻不确认键级。"]
    blockers = []
    bonds = _bonds(elements, a)
    others = _bonds(elements, b)
    neighbors = _graph(elements, bonds)
    if bonds != others:
        wrong = min(set(map(tuple, bonds)) ^ set(map(tuple, others)))
        blockers.append(f"两端近邻不同（如 {wrong[0]}–{wrong[1]}）。请检查键连、单位和同元素编号。")
    if len(_side(neighbors, 1, 0)) != len(elements):
        blockers.append("端点近邻图不连通，请用同一个完整分子。")
    if any(len(neighbors[i]) > path_arc.MAX_NEIGHBORS[e] for i, e in enumerate(elements, 1)):
        blockers.append("近邻数超出普通中性分子范围，请核对原子过近、价态及显式氢。")
    if any(np.linalg.svd(x - x.mean(axis=0), compute_uv=False)[1] < 1e-6 for x in (a, b)):
        blockers.append("端点共线或近乎共线，叠合朝向不唯一，请换用非退化几何。")
    if rmsd <= 1e-6:
        blockers.append("正旋转叠合后两端等价（RMSD ≤ 10⁻⁶ Å），请核实是否重复选取同一构型。")
    elif all(abs(math.dist(a[i], a[j]) - math.dist(b[i], b[j])) < 1e-6 for i, j, _ in _pairs(elements)):
        blockers.append("距离相同但正旋转无法重合，疑似镜像或同元素换序。请核实两端。")
    elif all(
        x[:2] == y[:2] and abs(x[2] - y[2]) <= 1e-6
        for x, y in zip(*[_distances(list(zip(elements, p, strict=True))) for p in (a, b)], strict=True)
    ):
        warnings.append(
            "按元素分组的原子对距离相同，但同编号不重合。请重点检查等价构象、镜像或同元素换序。"
        )
    spectrum = np.linalg.svd((b - b.mean(axis=0)).T @ (a - a.mean(axis=0)), compute_uv=False)
    tol = max(1, spectrum[0]) * 1e-9
    if spectrum[1] < tol or (improper and spectrum[1] - spectrum[2] < tol):
        warnings.append("两端叠合接近退化，正旋转可能不唯一，请逐帧核对坐标系与取向。")
    hands = _handedness(a, neighbors)
    for i, sign in _handedness(b, neighbors).items():
        if min(abs(sign), abs(hands[i])) < 0.1 or sign * hands[i] < 0:
            blockers.append(f"原子 {i} 周围四邻取向反转或退化，请检查镜像与同元素换序。")
    if any(math.dist(x[i], x[j]) < 0.70 * r for x in (a, b) for i, j, r in _pairs(elements)):
        blockers.append("端点含异常短的原子间距（低于共价半径和的 70%），请核对。")
    options = [] if blockers else path_arc.axes(neighbors, elements, a, b)
    if not options and not blockers:
        warnings.append("未找到适合转动的非环桥键。请核对连接、键级或共线问题，仅可试直线。")
    return {
        "formula": left["formula"],
        "electrons": left["electrons"],
        "atoms_count": len(elements),
        **{
            k: {"atoms": x["atoms"], "geometry_sha256": xyz.digest(coordinates(x["atoms"]))}
            for k, x in (("a", left), ("b", right))
        },
        "bonds": [edge for edge in bonds if edge in others],
        "axes": options,
        "alignment": {
            "raw_rmsd": _rms(a - b),
            "aligned_rmsd": rmsd,
            "determinant": float(np.linalg.det(rotation)),
            "rotation": rotation.tolist(),
            "translation": translation.tolist(),
        },
        "warnings": warnings,
        "blockers": blockers,
    }


def _closest(data):
    if data:
        distance, i, j = min(data)
        return {"i": i + 1, "j": j + 1, "distance": distance}
    return None


def _check(points, prev, pairs, t, before, neighbors):
    distances, contacts, risks, warnings = [], [], [], []
    for i, j, r, vdw, expected in pairs:
        distance = math.dist(points[i], points[j])
        distances.append((distance, i, j))
        label = f"{i + 1}–{j + 1}"
        if expected:
            ratio = distance / (expected[0] * (1 - t) + expected[1] * t)
            floor = max(0.70 * r, 0.80 * min(expected))
            if ratio < 0.8 or distance < 0.70 * r:
                risks.append(f"{label} 键长坍缩至 {distance:.4f} Å")
            elif ratio > 1.2 or distance > 1.2 * r:
                risks.append(f"{label} 键长拉伸至 {distance:.4f} Å")
            elif abs(ratio - 1) > 0.08:
                warnings.append(f"{label} 键长偏离超过 8%（{distance:.4f} Å）")
        else:
            contacts.append((distance, i, j))
            floor = max(0.50 * vdw, 1.20 * r)
            if distance <= floor:
                risks.append(f"{label} 非邻接过近（{distance:.4f} Å）")
            elif distance <= max(1.45 * r, 0.65 * vdw):
                warnings.append(f"{label} 非邻接接触（{distance:.4f} Å）")
        if prev is not None:
            # Exact minimum of |u+s*v| on the straight segment between two images.
            u = prev[i] - prev[j]
            v = points[i] - points[j] - u
            s = -float(u @ v) / max(float(v @ v), 1e-20)
            if 0 < s < 1 and np.linalg.norm(u + s * v) < floor:
                risks.append(f"与上一帧之间 {label} 直线过近（{np.linalg.norm(u + s * v):.4f} Å）")
    if np.abs(points).max() > 10000:
        risks.append("对齐后坐标超出 ±10000 Å，请将两端移近原点再核对。")
    for i, volume in _handedness(points, neighbors).items():
        if abs(volume) < 0.1 or volume * before[i] < 0:
            risks.append(f"原子 {i} 的四邻取向反转或退化")
    return _closest(distances), _closest(contacts), risks, warnings


def seed(view, method, images, atoms, direction):
    """Only pass an inspect() result freshly derived from both original XYZs."""
    if view["blockers"]:
        raise ValueError(view["blockers"][0])
    if type(images) is not int or images not in (5, 7, 9) or method not in ("arc", "linear"):
        raise ValueError("请选择直线或单键转动，图像数为含端点的 5、7 或 9。")
    if (
        not isinstance(atoms, list)
        or any(type(n) is not int or not 1 <= n <= view["atoms_count"] for n in atoms)
        or (atoms and (len(atoms) != 4 or len(set(atoms)) != 4))
    ):
        raise ValueError("二面角须按顺序选 4 个不同的有效原子编号。")
    elements = [x["element"] for x in view["a"]["atoms"]]
    a, b = (_points(view[side]["atoms"]) for side in ("a", "b"))
    end = _fit(a, b)[0]
    neighbors = _graph(elements, view["bonds"])
    if atoms and any(j not in neighbors[i] for i, j in pairwise(atoms)):
        raise ValueError("二面角须依次经过三个相连的近邻对，请按原编号重选。")
    times = [n / (images - 1) for n in range(images)]
    if method == "linear":
        if direction is not None:
            raise ValueError("直线插值不接受旋向，请清除旋向再试。")
        moving, turn = [], None
        path = [a, *[(1 - t) * a + t * end for t in times[1:-1]], end]
    else:
        if direction not in ("positive", "negative") or not atoms:
            raise ValueError("请选 4 个连续相邻的编号并明确指定旋向。")
        moving = next((x["moving"] for x in view["axes"] if x["axis"] == atoms[1:3]), None)
        if not moving:
            raise ValueError("转轴须为可分出两侧的候选单键，请避开环、疑似多重键和共线端点。")
        path, turn = path_arc.arc(a, end, atoms, moving, view["bonds"], direction, images)
    angles = _series(np.array(path), atoms) if atoms else [None] * images
    radii = {
        e: {"covalent": TABLE.GetRcovalent(e), "vdw": TABLE.GetRvdw(e)} for e in sorted(set(elements))
    }
    pairs = [
        (
            i,
            j,
            r,
            radii[elements[i]]["vdw"] + radii[elements[j]]["vdw"],
            (math.dist(a[i], a[j]), math.dist(end[i], end[j])) if j + 1 in neighbors[i + 1] else None,
        )
        for i, j, r in _pairs(elements)
    ]
    before = _handedness(a, neighbors)
    frames = []
    prev = None
    for n, (t, p, phi) in enumerate(zip(times, path, angles, strict=True), 1):
        closest, contact, risks, warnings = _check(p, prev, pairs, t, before, neighbors)
        if atoms and phi is None:
            warnings.append("所选四原子在本帧的二面角无定义。")
        frames.append(
            {
                "index": n,
                "t": t,
                "atoms": _atoms(elements, p),
                "dihedral_deg": phi,
                "kl_angstrom": math.dist(p[atoms[2] - 1], p[atoms[3] - 1]) if atoms else None,
                "closest": closest,
                "closest_nonbonded": contact,
                "risks": risks,
                "warnings": warnings,
            }
        )
        prev = p
    return {
        **view,
        "method": method,
        "images": images,
        "atoms": atoms,
        "direction": direction,
        "moving": moving,
        "turn_deg": turn,
        "frames": frames,
        "radii_angstrom": radii,
        "ready": not any(f["risks"] for f in frames),
        "limits": LIMITS,
    }
