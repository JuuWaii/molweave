"""Orthographic coordination diagram. Dotted guides only mark explicit choices."""

from __future__ import annotations

from html import escape
from itertools import combinations

import numpy as np

from . import __version__
from .chemistry.context import position


def _project(atoms, marked):
    """Choose a camera, not a geometry, to separate selected labels in projection."""
    xyz = np.array([position(row) for row in atoms])
    xyz -= xyz[marked[0] - 1]
    labels = np.array(marked) - 1
    left, right = np.array(list(combinations(labels, 2))).T
    background = np.setdiff1d(np.arange(len(atoms)), labels)
    best = None
    # Include the body diagonal, then sample the hemisphere for asymmetric models.
    directions = [(1, 1, 1), (1, 0, 0), (0, 1, 0), (0, 0, 1)]
    for z in (0.12, 0.35, 0.65, 0.86):
        r = (1 - z * z) ** 0.5
        for t in np.arange(12) * np.pi / 6:
            directions.append((r * np.cos(t), r * np.sin(t), z))
    for direction in directions:
        front = direction / np.linalg.norm(direction)
        horizontal = np.cross((0, 0, 1) if abs(front[2]) < 0.95 else (0, 1, 0), front)
        horizontal /= np.linalg.norm(horizontal)
        vertical = np.cross(front, horizontal)
        xy = xyz @ np.column_stack((horizontal, -vertical))
        lo, hi = xy.min(axis=0), xy.max(axis=0)
        scale = 1 / max((hi[0] - lo[0]) / 600, (hi[1] - lo[1]) / 422, 1e-10)
        xy = (xy - (lo + hi) / 2) * scale + (370, 394)
        dist = np.linalg.norm(xy[left] - xy[right], axis=1)
        # Prefer legible numbered atoms, then avoid hiding the remaining ones.
        gaps = np.linalg.norm(xy[labels, None] - xy[background], axis=2)
        score = (min(dist.min(), 64), -np.count_nonzero(gaps < 34), dist.min())
        if best is None or score > best:
            best = score
            result = xy
    return result


def plot(data):
    s = data["structure"]
    center = s["metal_index"]
    donors = data["selection"]["donors"]
    atoms = s["atoms"]
    selected = [center, *donors]
    xy = _project(atoms, selected)

    def label(i):
        return atoms[i - 1]["element"] + str(i)

    out = [
        '<svg xmlns="http://www.w3.org/2000/svg" width="1240" height="850" viewBox="0 0 1240 850" role="img" aria-labelledby="title info">',
        f'<title id="title">单中心配位与垂直自旋准备单 · {label(center)}</title>',
        '<desc id="info">按原子行号标记用户选定的中心与供体。全部距离来自原始三维坐标。未计算能量。</desc>',
        '<rect width="1240" height="850" fill="white"/>',
        '<rect width="1240" height="100" fill="#eaf6f4"/>',
        '<g fill="#163549" font-family="Arial, PingFang SC, Microsoft YaHei, Noto Sans CJK SC, sans-serif">',
    ]

    def text(x, y, value, size=17, weight=400, color="#163549", anchor="start"):
        out.append(
            f'<text x="{x:.3f}" y="{y:.3f}" font-size="{size}" font-weight="{weight}" fill="{color}" text-anchor="{anchor}">{escape(str(value))}</text>'
        )

    text(40, 43, "单中心配位与垂直自旋准备单", 28, 700)
    text(40, 78, "气相固定几何  ·  Coordination and vertical spin preparation  ·  未计算能量")
    text(1198, 42, f"MolWeave 机理谱 {__version__}", 19, 700, "#126a62", "end")
    text(
        1198,
        77,
        ("原创教学坐标" if s["example"] else "本机 XYZ")
        + f"   /   原件 SHA-256 前 16 位 {s['source_sha256'][:16]}",
        16,
        anchor="end",
    )
    text(40, 140, f"正交投影  ·  {len(atoms)} 个原子", 19, 700)
    text(697, 140, "橙色为中心，青色为所选供体", 16, anchor="end")
    out.append('<rect x="36" y="157" width="672" height="475" rx="12" fill="#f4f8fa"/>')
    x0, y0 = xy[center - 1]
    for i in donors:
        x, y = xy[i - 1]
        out.append(
            f'<path d="M{x0:.5f} {y0:.5f}L{x:.5f} {y:.5f}" stroke="#51717c" stroke-width="2" stroke-dasharray="5 6"/>'
        )
    # Unselected atoms remain in the background. No connectivity is inferred.
    for i in [n for n in range(1, len(atoms) + 1) if n not in selected] + donors + [center]:
        x, y = xy[i - 1]
        marked = i in selected
        color = "#99431a" if i == center else "#086a66" if marked else "#90a8b7"
        radius = 23 if marked else 6 if atoms[i - 1]["element"] == "H" else 9
        out.append(
            f'<g data-atom="{i}"><title>{label(i)}</title><circle cx="{x:.5f}" cy="{y:.5f}" r="{radius}" fill="{color}" stroke="white" stroke-width="2"/>'
        )
        if marked:
            text(x, y + 5, label(i), 13 if len(label(i)) > 4 else 15, 700, "#ffffff", "middle")
        out.append("</g>")
    text(750, 140, f"{label(center)} 到供体的三维距离 / Å", 19, 700)
    text(1198, 140, f"已选 {len(donors)} 个", 16, anchor="end")
    for i, row in enumerate(data["distances"]):
        y = 185 + 34 * i
        if not i % 2:
            out.append(f'<rect x="743" y="{y - 23}" width="464" height="33" fill="#f0f6f7"/>')
        text(761, y, label(row["index"]), 17, 700)
        text(1188, y, row["distance"], 17, anchor="end")
    text(750, 469, f"总电荷 {s['charge']:+d}    /    总电子数 {s['electrons']}", 18, 700)
    text(
        750,
        502,
        f"中心形式氧化数 {data['selection']['oxidation']:+d}    /    配体合计 {data['ligand_charge']:+d}",
    )
    d = data["d_electrons"]
    text(
        750,
        536,
        f"假设配体闭壳层，简化局部计数 d{d}" if d is not None else "未假设配体闭壳层，不列局部 d 计数",
    )
    text(750, 576, "近邻和角度不判定成键或构型。", 16)
    text(750, 605, "虚线仅标记所选距离，投影可能重叠。", 16)
    out.append('<rect x="36" y="651" width="1170" height="34" fill="#e4f0f2"/>')
    for i, name in enumerate(("候选总多重度 M", "总自旋 S", "Nα", "Nβ", "目标 S(S+1)")):
        x = [54, 344, 583, 790, 987][i]
        text(x, 675, name, 17, 700)
        for j, state in enumerate(data["states"]):
            v = state[("multiplicity", "spin", "n_alpha", "n_beta", "s2")[i]]
            text(x, 711 + 32 * j, f"{v:g}", 18)
    text(
        40,
        793,
        "按原始 XYZ 顺序从 1 编号。距离与夹角见 donors.csv、angles.csv。电子按 Mₛ = S 分配，目标值不代表实算的 ⟨S²⟩。",
        16,
    )
    text(40, 822, "仅供检查模型和候选态。未优化几何，未判定基态、稳定性、能隙或自由能。", 16)
    out.append("</g></svg>")
    return "\n".join(out).encode()
