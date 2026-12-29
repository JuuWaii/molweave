"""Portable RDF tables, a standalone figure, and an exact comment-free snapshot."""

import csv
import hashlib
import io
from html import escape

from . import __version__, attribution
from .review_archive import build_commit, review_zip
from .storage import encode

_SOURCES = {
    "md": "用户声明的等间隔、等权模拟帧（未验证平衡性）",
    "example": "内置手工教学构型，非平衡、非模拟、非实验",
    "test": "用户提供的教学或测试构型，不作体相推断",
}
_REFERENCES = [
    "https://docs.lammps.org/compute_rdf.html",
    "https://docs.mdanalysis.org/stable/documentation_pages/analysis/rdf.html",
    "https://freud.readthedocs.io/en/stable/modules/density.html#freud.density.RDF",
]
_DUMP_REFERENCES = [
    "https://docs.lammps.org/dump.html",
    "https://docs.lammps.org/dump_modify.html",
    "https://docs.lammps.org/units.html",
]


def _references(view):
    return _REFERENCES + (_DUMP_REFERENCES if "dump" in view else [])


_METHOD = {
    "pbc": [True, True, True],
    "box_axes": ["x", "y", "z"],
    "geometry": "orthorhombic",
    "coordinates": "angstrom",
    "volume": "angstrom^3",
    "g": "dimensionless",
    "n": "neighbors per center",
    "weights": "equal",
    "directions": "A to B, i != j, include intramolecular pairs",
    "edge": "k*radius/bins, 0 <= k <= bins",
    "shell": "[lo,hi)",
    "distance": "minimum image along each axis, integer 1e-12 angstrom ticks",
    "shell_volume": "4*pi*(hi^3-lo^3)/3",
    "effective_b": "n_b - (1 if center == neighbor else 0)",
    "normalization": "count*volume/(frames*n_a*effective_b*shell_volume)",
    "cumulative_mean": "cumulative/(frames*n_a)",
    "blocks": "inclusive, 1-based, same formulas with each block's frame count",
}


def _csv(view):
    out = io.StringIO(newline="")
    writer = csv.writer(out)
    origin = view.get("dump")
    source_columns = (
        ["source_first_frame", "source_last_frame", "first_step", "last_step"] if origin else []
    )
    writer.writerow(
        [
            "segment",
            "first_frame",
            "last_frame",
            "frames",
            "A",
            "B",
            "NA",
            "NB",
            "effective_B",
            "bin",
            "lo_Angstrom",
            "hi_Angstrom",
            "mid_Angstrom",
            "shell_Angstrom3",
            "ordered_pairs",
            "g_AB",
            "cumulative_pairs",
            "N_AB_lt_hi",
            *source_columns,
        ]
    )
    for key, group in zip(("all", "first", "last"), (view, *view["blocks"]), strict=True):
        prefix = [
            key,
            group.get("first", 1),
            group.get("last", view["frames"]),
            group["frames"],
            view["center"],
            view["neighbor"],
            view["n_a"],
            view["n_b"],
            view["effective_b"],
        ]
        source_range = []
        if origin:
            start = origin["first"] + group.get("first", 1) - 1
            stop = start + group["frames"] - 1
            source_range = [start, stop, origin["steps"][start - 1], origin["steps"][stop - 1]]
        for row in group["rows"]:
            writer.writerow(
                [
                    *prefix,
                    *[
                        row[k]
                        for k in (
                            "index",
                            "lo",
                            "hi",
                            "mid",
                            "shell_volume",
                            "count",
                            "g",
                            "cumulative",
                            "n",
                        )
                    ],
                    *source_range,
                ]
            )
    return out.getvalue().encode("utf-8-sig")


def _panel(view, key, top, label):
    # Histogram for shell means, isolated dots for cumulative values at upper edges.
    left, width, height = 144, 906, 203
    base = top + height
    ymax = max(r[key] for r in view["rows"]) or 1
    parts = [f'<text x="{left}" y="{top - 19}" font-size="20" font-weight="bold">{label}</text>']
    for k in range(5):
        y = base - height * k / 4
        parts += [
            f'<path d="M{left},{y} h{width}" stroke="#c8d6dc"/>',
            f'<text text-anchor="end" x="{left - 10}" y="{y + 5}">{ymax * k / 4:.5g}</text>',
        ]
    # Anchor tick marks to actual shell edges, including the outer exclusion.
    divisions = min(6, view["bins"])
    for k in range(divisions + 1):
        edge = round(k * view["bins"] / divisions)
        x = left + width * edge / view["bins"]
        radius = view["rows"][edge - 1]["hi"] if edge else 0
        parts += [
            f'<path d="M{x},{base} v5" stroke="#455768"/>',
            f'<text text-anchor="middle" x="{x}" y="{base + 24}">{radius:.5g}</text>',
        ]
    parts += [
        f'<path d="M{left},{top} v{height} h{width}" fill="none" stroke="#455768"/>',
        f'<text x="590" y="{base + 49}" text-anchor="middle">半径 r / Å</text>',
    ]
    step = width / view["bins"]
    for row in view["rows"]:
        value = row[key]
        y = base - height * value / ymax
        x = left + row["index"] * step
        tip = escape(
            f"第 {row['index']} 壳 [{row['lo']}, {row['hi']}) Å · H = {row['count']} · {key} = {value}"
        )
        if key == "g":
            shape = (
                f'<rect x="{x - step:.6f}" y="{y:.6f}" width="{step:.6f}" '
                f'height="{base - y:.6f}" fill="#087e82" stroke="white" stroke-width="{min(1.5, step * 0.08)}"><title>{tip}</title></rect>'
            )
        else:
            shape = (
                f'<circle cx="{x:.6f}" cy="{y:.6f}" r="{min(4, max(1.2, step * 0.35))}" '
                f'fill="#a04a17"><title>{tip}</title></circle>'
            )
        parts.append(shape)
        if view["bins"] <= 7:
            # Label only sparse figures. The title of each glyph retains full precision.
            px = x - step / 2 if key == "g" else x
            inside = key == "g" and y < base - 32
            py = y + 22 if inside or y < top + 24 else y - 10
            ink = (
                'fill="white"'
                if inside
                else 'fill="#163745" stroke="white" stroke-width="4" paint-order="stroke"'
            )

            extra = f" (H={row['count']})" if key == "g" and view["bins"] <= 4 else ""
            parts.append(
                f'<text x="{px}" y="{py}" {ink} text-anchor="middle">{value:.5g}{extra}</text>'
            )
    return "\n".join(parts)


def _svg(view):
    box = " × ".join(str(x) for x in view["box"])
    scope = f"{view['frames']} 帧"
    if dump := view.get("dump"):
        scope = f"LAMMPS 原帧 {dump['first']}–{dump['last']}（{scope}）"
    title = f"{view['center']} → {view['neighbor']}　周期轨迹径向分布与累计近邻数"
    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="1120" height="870" viewBox="0 0 1120 870" role="img" aria-labelledby="title desc" xml:lang="zh-CN">
<title id="title">{title}</title>
<desc id="desc">所选全部帧。柱高为各半开球壳的 g，圆点为严格小于各壳上沿的每中心平均近邻数。</desc>
<rect width="1120" height="870" fill="white"/>
<g fill="#163745" font-size="16" font-family="system-ui, sans-serif">
<text x="50" y="45" font-size="27" font-weight="bold">{title}</text>
<text x="50" y="80">{scope} · {view["atoms"]} 原子/帧 · {box} Å · 外沿 {view["radius"]} Å · {view["bins"]} 分箱</text>
<text x="50" y="110">{_SOURCES[view["source_type"]]} · 三维最小镜像 · A {view["n_a"]} 个，每个 A 有 {view["effective_b"]} 个可选 B</text>
{_panel(view, "g", 176, "径向分布 g_AB(r)　无量纲 · 每个柱对应 [下沿, 上沿)")}
{_panel(view, "n", 499, "累计 N_AB(&lt;r)　个 / 中心 · 圆点位于各壳上沿")}
<text x="50" y="795">H 为有向对计数，排除自身，含分子内。细小读数请查表。不能据此确定成键或配位壳。</text>
<text x="50" y="832">MolWeave 机理谱 {__version__} · MolWeave contributors　原输入 SHA-256 前 16 位 {view["source_sha256"][:16]} · 详见 shells.csv</text>
</g></svg>
""".encode()


def _conversion(view):
    if "dump" not in view:
        return "该文件含全部原始位置、元素与行序，十进制数值不变，不包回盒内，不含原注释。"
    d = view["dump"]
    kind = " ".join(d["columns"])
    conversion = "原盒下界 + 分数坐标 × 原盒长" if d["scaled"] else "直接取 x、y、z"
    pairs = "、".join(f"{item['type']} → {item['symbol']}" for item in d["mapping"])
    steps = d["steps"]
    return f"""原文件为 LAMMPS dump custom，共 {d["frames"]} 帧，步号 {steps[0]}–{steps[-1]}，间隔 {d["stride"]} 步。
采用原帧 {d["first"]}–{d["last"]}，对应步号 {steps[d["first"] - 1]}–{steps[d["last"] - 1]}。首末均计入。
源列 {kind}，原点 {d["origin"]} Å，用户确认单位 {d["units"]}。类型映射为 {pairs}。
转换采用{conversion}。盒长取 8 位小数，坐标取 12 位小数（Å，最近值、正中取偶），边界处的计数可能变化。
全文件有 {d["rounded_coordinates"]} 个坐标分量发生舍入，盒长{"已" if d["rounded_box"] else "未"}舍入。
trajectory.xyz 仅含所选帧，按 id 从小到大排列，保持原点和越界位置。
核对 dump.json 的逐号对应、实际步号、原始边界及转换规则。表中 first_frame 和 last_frame 从选段的第 1 帧开始。
source_first_frame、source_last_frame 对照原帧，first_step、last_step 是对应的模拟步号。
按转换后的 XYZ 与上述盒长复算。若是教学样例，重读 XYZ 时选择教学或测试来源。
不包含原 dump。复查转换前数值需另行持有同摘要的原文件。"""


def _readme(view, snapshot):
    notes = "\n".join(view["notes"])
    return f"""机理谱 MolWeave {__version__} · 周期轨迹径向分布
{_SOURCES[view["source_type"]]}
{view["frames"]} 帧，每帧 {view["atoms"]} 个原子。中心 A = {view["center"]}，近邻 B = {view["neighbor"]}。
x、y、z 盒边长依次为 {"、".join(map(str, view["box"]))} Å，外沿 R = {view["radius"]} Å，{view["bins"]} 个等宽壳。

复算方法
在「找工具」打开「周期轨迹径向分布」，选择 trajectory.xyz 后按上面参数核对。
{_conversion(view)}
盒长独立给出。请与轨迹一起交接。原输入摘要针对提交的 UTF-8 文本，换行、注释或写法变化都会改变它。
原输入 SHA-256 {view["source_sha256"]}
快照 SHA-256 {snapshot}

逐帧取两种元素的全部有向对 i→j，i≠j。将各坐标对相应盒边长 L 取模，
两点单轴绝对差 d 取 min(d,L−d)，三轴平方求和。坐标以 10⁻¹² Å 整数表示，
将距离平方与 (kR/分箱数)² 精确比较，不用图中舍入值，不加容差。
半径上限不超过最短边一半。第 k 壳含下沿 lo，不含上沿 hi。
球壳 ΔV = 4π(hi³−lo³)/3，盒体积 V，段内 F 帧，每帧 NA、NB 个 A、B。
H 为壳内计数，g = H V / [F NA (NB−δAB) ΔV]，同元素 δAB=1，否则为 0。
该有限尺寸约定下均匀独立分布的 g 期望为 1。N(<hi) = 累计 H / (F NA)。

rdf.svg 显示所选全部帧。shells.csv 的 all、first、last 依次为全体、前半、后半，奇数帧时后半多一帧。
帧号和壳号从 1 开始。rdf.json 含参数、归一公式、各段数值与来源。SHA256SUMS 供逐文件核对。
{notes}
比较外部软件请核对有限粒子数修正、同一原子排除、拓扑排除、周期边界、分箱与帧权重。
方法参考（仅作来源说明，复算无需联网）
{chr(10).join(_references(view))}
软件引用与许可见 software/、LICENSE 和 NOTICE。分享前请确认坐标及衍生数据可对外提供。
""".encode()


def archive(view, xyz, receipt=None):
    digest = hashlib.sha256(xyz).hexdigest()
    data = dict(
        view,
        version=__version__,
        software=attribution.NAME,
        method=_METHOD,
        references=_references(view),
        source_description=_SOURCES[view["source_type"]],
        snapshot_sha256=digest,
    )
    extra = {}
    files = {}
    if "dump" in view:
        d = view["dump"]
        if receipt is None or digest != d["xyz_sha256"]:
            raise ValueError("转换快照与该次预览不一致。")
        origin = dict(
            d,
            **receipt,
            version=__version__,
            format="LAMMPS dump custom",
            source_type=view["source_type"],
            source_sha256=view["source_sha256"],
            selected_steps=d["steps"][d["first"] - 1 : d["last"]],
            coordinate_units="angstrom",
            conversion="lo + scaled*(hi-lo)" if d["scaled"] else "x y z",
            order="increasing atom id; inclusive 1-based frame numbers",
            rounding="decimal half-even after conversion; 8 places for box lengths, 12 for coordinates",
            statistics_scope="rounded_coordinates and outside count the entire source",
            pbc=[True] * 3,
            references=_DUMP_REFERENCES,
        )
        files["dump.json"] = encode(origin)
        extra.update(format="lammps", first=d["first"], last=d["last"])
    return review_zip(
        {
            **files,
            "trajectory.xyz": xyz,
            "rdf.json": encode(data),
            "shells.csv": _csv(view),
            "rdf.svg": _svg(view),
            "README.txt": _readme(view, digest),
        },
        "periodic-rdf",
        commit=build_commit(),
        source_sha256=view["source_sha256"],
        snapshot_sha256=digest,
        source_type=view["source_type"],
        includes_coordinates=True,
        **extra,
    )
