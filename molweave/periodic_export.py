"""Portable periodic-neighbor evidence, built only from checked geometric fields."""

from __future__ import annotations

import csv
import io
import itertools
import math
from html import escape

from . import __version__, attribution
from .review_archive import build_commit, review_zip
from .storage import encode


def _csv(head, rows):
    stream = io.StringIO(newline="")
    writer = csv.writer(stream)
    writer.writerow(head.split())
    writer.writerows(rows)
    return stream.getvalue().encode("utf-8-sig")


def _xyz(center, rows):
    lines = [
        str(len(rows) + 1),
        "MolWeave relative positions in Angstrom - display only",
        f"{center} 0 0 0",
    ]
    for row in rows:
        lines.append(" ".join([row["element"], *map(str, row["delta"])]))
    return ("\n".join(lines) + "\n").encode("ascii")


def archive(data, st, project_version):
    center = st["atoms"][data["center"] - 1]["element"]
    files = {
        "cell.xyz": st["xyz"].encode("ascii"),
        "neighbors.json": encode(data),
        "images.csv": _csv(
            "id atom element h k l dx dy dz distance",
            (
                [r["id"], r["atom"], r["element"], *r["shift"], *r["delta"], r["distance"]]
                for r in data["images"]
            ),
        ),
        "shells.csv": _csv(
            "cutoff count atom_count self_count shifted_count",
            (
                [s["cutoff"], s["count"], s["atom_count"], s["self_count"], s["shifted_count"]]
                for s in data["shells"]
            ),
        ),
        "README.txt": _guide(data, center),
    }
    for number, shell in enumerate(data["shells"], 1):
        rows = data["images"][: shell["count"]]
        files[f"shell-{number}.xyz"] = _xyz(center, rows)
        files[f"shell-{number}.svg"] = _figure(data, center, shell, rows)
    return review_zip(
        files,
        "periodic-neighbors",
        commit=build_commit(),
        project_version=project_version,
        source=data["source"],
        units={"length": "angstrom", "shift": "lattice translations"},
        numbering="input, one-based",
        pbc=[True] * 3,
        rule="D = r_j - r_i + (h,k,l) @ cell; binary64 norm(D) <= cutoff",
    )


def _guide(data, center):
    source = data["source"]
    return f"""MolWeave 机理谱 {__version__}  |  三维周期近邻
体系 {source["system_id"]} · {source["format"]} · {source["atom_count"]} 个原子
中心 {center}{data["center"]} · 近邻元素 {data["element"] or "全部"} · 半径 {", ".join(map(str, data["cutoffs"]))} Å
原输入文本 SHA-256  {source["source_sha256"]}
清洁结构 SHA-256    {source["structure_sha256"]}

如何复核
1. 先核对 SHA256SUMS。cell.xyz 为完整输入晶胞和原始顺序的笛卡尔坐标（Å），未包回。
   只保留结构。原文件的标题、注释等未打包，文本摘要需对照源项目核查。
2. 从 1 起数原子。A 是 cell.xyz 中 Lattice 按行排列的三个晶格向量。
   对输入中心 i 和筛选后的每个 j，枚举整数 h,k,l（可以为负），只排除 i 本身的零平移。
   D = r_j − r_i + (h,k,l) · A。每个方向可用 |D · A⁻¹[:,方向]| ≤ 半径 × |A⁻¹[:,方向]| 限界。
   使用解析后 binary64 位置和晶格，先精确组合分量再各转 binary64，用 hypot 求长度。
   最终按未格式化距离 ≤ 半径计入，无额外容差。显示相同的距离也可能分居界线两侧。
3. images.csv 和 neighbors.json 按距离、原编号、h、k、l 升序，保留全部等距行。
   id 为镜像行号，atom 为原编号。dx,dy,dz 为 D 的三分量，distance 为长度，均为 Å。
   shells.csv 每档取 images.csv 前 count 行，包含内层。atom_count 为不同原编号数，
   self_count 为中心的非零自身像数，shifted_count 为非零平移总数（含自身像）。
4. shell-N.xyz 的第一个位置是中心，其余按镜像行号排列，原子序号 = id + 1。
   图中晶胞从相对中心的 origin 起画。左图为斜向正投影，图向右轴 (24,−7,0)/25，
   向下轴为 (21/25,72/25,−5)/√34。右图为 XY 投影。图上长度不能代替三维数据。
   局域 XYZ 无周期、键或封端信息，仅供查看。请关闭查看器的自动猜键，勿直接用作计算簇。

{chr(10).join(data["warnings"])}
参考几何约定 https://docs.ase-lib.org/ase/neighborlist.html
本包由 MolWeave 独立生成，无需 ASE。摘要用于核对文件一致性，不能认证来源。
{attribution.CREDIT} · {attribution.SOURCE}
{attribution.TERMS}
""".encode()


_INK = "#163950"
_MUTED = "#465f74"
_GREEN = "#007568"
_ORANGE = "#ad4a18"
_BLUE = "#3849a4"


def _text(x, y, label, size=16, color=_INK, weight=400, anchor="start"):
    return (
        f'<text x="{x}" y="{y}" text-anchor="{anchor}" fill="{color}" '
        f'font-size="{size}" font-weight="{weight}">{escape(str(label))}</text>'
    )


def _mark(x, y, kind, r=6):
    if kind == "self":
        return f'<path d="M{x} {y - r}l{r} {r} {-r} {r} {-r} {-r}Z" fill="{_BLUE}"/>'
    if kind == "shift":
        return f'<rect x="{x - r}" y="{y - r}" width="{2 * r}" height="{2 * r}" rx="1.6" fill="{_ORANGE}"/>'
    if kind == "center":
        return (
            f'<circle cx="{x}" cy="{y}" r="10" fill="white" stroke="{_INK}" stroke-width="3"/>'
            f'<path d="M{x - 6} {y}h12 M{x} {y - 6}v12" stroke="{_INK}" stroke-width="3"/>'
        )
    return f'<circle cx="{x}" cy="{y}" r="{r}" fill="{_GREEN}"/>'


def _kind(data, row):
    if row["atom"] == data["center"]:
        return "self"
    return "shift" if any(row["shift"]) else "base"


def _projection(data, rows, left, full):
    """Two orthographic views, no nearest-image reduction or inferred bonds."""

    def project(x, y, z):
        if not full:
            return x, -y
        # Look down an oblique direction so all three Cartesian axes are visible.
        u = (24 * x - 7 * y) / 25
        v = (7 * x + 24 * y) / 25
        return u, (3 * v - 5 * z) / math.sqrt(34)

    vertices = {}
    if full:
        for key in itertools.product(range(2), repeat=3):
            point = [
                origin + sum(b * v for b, v in zip(key, axis, strict=True))
                for origin, axis in zip(data["origin"], zip(*data["cell"], strict=True), strict=True)
            ]
            vertices[key] = project(*point)
    points = [project(*r["delta"]) for r in rows]
    extent = [(0, 0), *vertices.values(), *points]
    x, y = zip(*extent, strict=True)
    midx, midy = (min(x) + max(x)) / 2, (min(y) + max(y)) / 2
    scale = min(456 / max(max(x) - min(x), 1e-12), 246 / max(max(y) - min(y), 1e-12))

    def xy(point):
        return round(left + 255 + scale * (point[0] - midx), 2), round(
            315 + scale * (point[1] - midy), 2
        )

    out = [
        f'<rect x="{left}" y="130" width="510" height="338" rx="14" fill="#f3f7fa"/>',
        _text(
            left + 20,
            161,
            "晶胞与镜像  ·  斜向正投影" if full else "局域放大  ·  沿 +Z 看向 XY，右 +X、上 +Y",
            17,
            _INK,
            600,
        ),
    ]
    for key, pt in vertices.items():
        for axis, bit in enumerate(key):
            if bit:
                continue
            other = (*key[:axis], 1, *key[axis + 1 :])
            x1, y1 = xy(pt)
            x2, y2 = xy(vertices[other])
            out.append(f'<path d="M{x1} {y1} L{x2} {y2}" stroke="#8da9bd" stroke-width="1.8"/>')
    if not rows and not full:
        out.append(_text(left + 255, 378, "当前半径和元素下无镜像", 18, _MUTED, anchor="middle"))
    for row, pt in reversed(list(zip(rows, points, strict=True))):
        x0, y0 = xy(pt)
        out.append(_mark(x0, y0, _kind(data, row), 5 if len(rows) > 30 else 7))
    out.append(_mark(*xy((0, 0)), "center"))
    if points:
        x0, y0 = xy(points[0])
        out.append(
            f'<circle cx="{x0}" cy="{y0}" r="14" stroke="#152938" stroke-width="2" fill="none" stroke-dasharray="4 3"/>'
        )
    return "".join(out)


def _figure(data, center, shell, rows):
    visible = rows[:96]
    digest = data["source"]["structure_sha256"]
    label = f"{center}{data['center']}  ·  半径 {shell['cutoff']} Å  ·  {data['element'] or '全部元素'}"
    summary = (
        f"{shell['count']} 个镜像来自 {shell['atom_count']} 个不同原编号"
        f"    /    非零平移 {shell['shifted_count']} 个，其中中心自身像 {shell['self_count']} 个"
    )
    out = [
        (
            '<svg xmlns="http://www.w3.org/2000/svg" width="1120" height="962" viewBox="0 0 1120 962" '
            'font-family="system-ui, sans-serif" role="img" aria-labelledby="name desc">'
        ),
        f'<title id="name">周期近邻 · {escape(label)}</title>',
        f'<desc id="desc">{escape(summary)}。展示距离排序前 {len(visible)} 个，完整数据见 images.csv。</desc>',
        '<rect width="1120" height="962" fill="white"/>',
        _text(40, 54, "周期近邻", 32, _INK, 700),
        _text(218, 52, label, 23, _GREEN, 600),
        _text(40, 96, summary, 19, _MUTED),
        _projection(data, visible, 40, True),
        _projection(data, visible, 570, False),
    ]
    for left, kind, desc in (
        (54, "center", "中心"),
        (156, "base", "原位"),
        (260, "shift", "非零平移"),
        (403, "self", "非零自身像"),
    ):
        out.extend((_mark(left, 498, kind), _text(left + 18, 504, desc)))
    count = len(rows)
    notice = (
        f"图示前 {len(visible)} 个，省略 {count - len(visible)} 个"
        if count > len(visible)
        else f"图示 {count} 个"
    )
    out.append(
        _text(
            1080,
            504,
            notice + (" · 虚圈为行 1，投影可能重叠" if rows else ""),
            16,
            _MUTED,
            anchor="end",
        )
    )
    out.append('<rect x="40" y="530" width="1040" height="38" rx="6" fill="#e6eff4"/>')
    # Keep a full column for three signed million-cell translations, even
    # beside sub-angstrom displacements printed in scientific notation.
    columns = (58, 131, 224, 612, 755, 898, 1060)
    for index, title in enumerate(
        ("行", "原编号", "平移 (h, k, l)", "Δx / Å", "Δy / Å", "Δz / Å", "距离 / Å")
    ):
        out.append(_text(columns[index], 555, title, 16, _INK, 600, "start" if index < 3 else "end"))
    for number, row in enumerate(rows[:6]):
        y = 597 + 34 * number
        out.append(_mark(114, y - 5, _kind(data, row), 5))
        vals = (
            row["id"],
            f"{row['element']}{row['atom']}",
            ", ".join(map(str, row["shift"])),
            *(f"{v:.7g}" for v in row["delta"]),
            f"{row['distance']:.9g}",
        )
        for i, value in enumerate(vals):
            out.append(
                _text(
                    columns[i], y, value, 15, _INK, 600 if i == 6 else 400, "start" if i < 3 else "end"
                )
            )
    if not rows:
        out.append(_text(560, 668, "当前档为空。中心原子零平移不计入。", 19, _MUTED, anchor="middle"))
    out.extend(
        (
            _text(
                40,
                810,
                f"表列前 {min(6, count)} 行，完整值见 images.csv 前 {count} 行。平移相对输入位置，图中线框只表示晶胞。",
                16,
                _MUTED,
            ),
            _text(
                40,
                840,
                "三维全周期，可能跨真空。距离按三维位移核对，两图比例独立。仅作几何说明，不能据此判断化学键。",
                16,
                _MUTED,
            ),
            '<path d="M40 862h1040" stroke="#aac1cc"/>',
            _text(40, 890, "cell.xyz · SHA-256  " + digest, 15, _MUTED),
            _text(
                40,
                922,
                f"MolWeave 机理谱 {__version__}   ·   {attribution.CREDIT}   ·   {attribution.SOURCE}",
                16,
                _INK,
                600,
            ),
            "</svg>\n",
        )
    )
    return "".join(out).encode()
