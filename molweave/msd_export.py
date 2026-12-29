"""Offline, numeric-only LAMMPS MSD review. Never include the source trajectory."""

import csv
import io

from . import attribution
from .review_archive import build_commit, review_zip
from .storage import encode

_REFERENCES = [
    "LAMMPS · dump (unwrapped coordinates & image flags) https://docs.lammps.org/dump.html",
    "LAMMPS · units https://docs.lammps.org/units.html",
    "LAMMPS · compute msd (com no, average no) https://docs.lammps.org/compute_msd.html",
    "MDAnalysis · Windowed mean squared displacement https://docs.mdanalysis.org/stable/documentation_pages/analysis/msd.html",
]
_KEYS = ("window", "single")
_AXES = ("x", "y", "z", "total")
_FORMULAS = {
    "xu": "xu",
    "xsu": "xlo + xsu × Lx",
    "x+image": "x + ix × Lx",
    "xs+image": "xlo + (xs + ix) × Lx",
}
_LIMITS = [
    "按原子 ID 对齐，原子与时间原点均等权。保留整体平移，不扣质心，不做最小镜像。",
    "窗口重叠，样本对不独立。长滞后原点少，最后一项仅剩一个原点。",
    "须自行核对镜像、步长和轨迹连续性，确认没有重置或溢出。短时、弹道或受限运动不能直接说明扩散。本报告不拟合扩散系数。",
]


def _csv(view):
    stream = io.StringIO(newline="")
    writer = csv.writer(stream)
    head = ("lag", "delta_steps", "time_ps", "frame", "step", "origins", "pairs")
    writer.writerow([*head, *(f"{key}_{axis}_a2" for key in _KEYS for axis in _AXES)])
    for row in view["rows"]:
        writer.writerow([*(row[k] for k in head), *(row[k][axis] for k in _KEYS for axis in _AXES)])
    return stream.getvalue().encode("utf-8-sig")


def _scope(v):
    label = "全部类型" if v["atom_type"] is None else f"type {v['atom_type']}"
    start, end = v["first"], v["last"]
    return (
        f"{label} · {v['selected_atoms']} 个原子 · 原帧 {start}–{end} · "
        f"原步 {v['steps'][start - 1]}–{v['steps'][end - 1]} · 帧距 {v['frame_ps']:.7g} ps"
    )


def _svg(v):
    rows = v["rows"]
    source = "手工轨迹 · 教学" if v["example"] else "LAMMPS dump"
    end = rows[-1]["time_ps"]
    parts = [
        '<svg xmlns="http://www.w3.org/2000/svg" width="1280" height="1000" viewBox="0 0 1280 1000" role="img" aria-labelledby="title desc">',
        f'<title id="title">均方位移 · {source}</title>',
        '<desc id="desc">各图横轴为滞后时间 ps，纵轴均方位移 Å²。实线为窗口平均，虚线为所选首帧起算。各面板纵轴范围独立。</desc>',
        '<rect width="1280" height="1000" fill="#ffffff"/>',
        '<g font-family="system-ui,sans-serif" fill="#172e42" font-size="17">',
        f'<text x="52" y="52" font-size="30" font-weight="bold">均方位移 MSD · {source}</text>',
        f'<text x="52" y="91">{_scope(v)}</text>',
        '<path d="M55 129h55" stroke="#006893" stroke-width="4"/><text x="122" y="135">窗口平均 · 所有可用时间原点</text>',
        '<path d="M424 129h55" stroke="#be4721" stroke-width="4" stroke-dasharray="10 5"/><text x="492" y="135">首帧起算 · 单原点</text>',
        '<text x="790" y="135">各面板纵轴独立 · 连线仅辅助阅读</text>',
    ]
    for i, (axis, label) in enumerate(
        (("total", "总量"), ("x", "X 分量"), ("y", "Y 分量"), ("z", "Z 分量"))
    ):
        left = 138 + (i % 2) * 610
        top = 205 + (i // 2) * 354
        width, height = 465, 220
        ymax = max(row[key][axis] for row in rows for key in _KEYS)
        scale = ymax if ymax else 1.0
        note = " · 全为零" if not ymax else ""
        parts.append(
            f'<text x="{left}" y="{top - 20}" font-size="21" font-weight="bold">{label} · Å²{note}</text>'
        )
        for j in range(5 if ymax else 1):
            y = top + height * (1 - j / 4)
            parts.extend(
                [
                    f'<path d="M{left} {y}h{width}" stroke="#d3dee4"/>',
                    f'<text x="{left - 10}" y="{y + 5}" text-anchor="end" font-size="15">{scale * j / 4:.4g}</text>',
                ]
            )
        # Labels correspond to sampled lags even for a two-frame selection.
        last = len(rows) - 1
        intervals = min(4, last)
        for j in range(intervals + 1):
            time_ps = rows[round(j * last / intervals)]["time_ps"]
            x = left + width * time_ps / end
            parts.extend(
                [
                    f'<path d="M{x:.3f} {top}v{height}" stroke="#d3dee4"/>',
                    f'<text x="{x:.3f}" y="{top + height + 27}" text-anchor="middle" font-size="15">{time_ps:.4g}</text>',
                ]
            )
        parts.append(
            f'<text x="{left + width / 2}" y="{top + height + 58}" text-anchor="middle">滞后时间 / ps</text>'
        )
        for key, color, dash in (("window", "#006893", "none"), ("single", "#be4721", "10 5")):
            points = [
                (left + width * r["time_ps"] / end, top + height * (1 - r[key][axis] / scale))
                for r in rows
            ]
            pts = " ".join(f"{x:.3f},{y:.3f}" for x, y in points)
            parts.append(
                f'<polyline points="{pts}" fill="none" stroke="{color}" stroke-width="3" stroke-dasharray="{dash}" stroke-linejoin="round"/>'
            )
            if len(points) <= 32:
                radius = 5 if key == "window" else 3
                parts.extend(
                    f'<circle cx="{x:.3f}" cy="{y:.3f}" r="{radius}" fill="{color}"/>'
                    for x, y in points
                )
    parts.extend(
        [
            '<text x="52" y="898">按 ID 对齐，保留整体漂移。长滞后的窗口少，重叠窗口不独立。两线重合时可查 msd.csv。</text>',
            '<text x="52" y="934">未拟合扩散系数。短轨迹、弹道区或受限运动不能直接判定扩散。</text>',
            f'<text x="52" y="974" font-size="15">MolWeave 机理谱 {v["version"]} · SHA-256 {v["source_sha256"]}</text></g></svg>',
        ]
    )
    return "".join(parts).encode()


def archive(view):
    unit = "fs" if view["units"] == "real" else "ps"
    method = {
        "x_unwrapped_angstrom": _FORMULAS[view["coordinates"]],
        "rounding": "unwrapped decimal to 1e-12 angstrom, ties to even; integer displacement then float64 square and mean",
        "time": "time_ps = lag × stride × timestep_ps",
        "window": "mean over all F-lag origins and M atoms of (r_i(t+lag)-r_i(t))^2",
        "single": "origin = first selected frame; M particles, equal weights",
        "total": "x + y + z",
        "com_removed": False,
        "pbc": [True] * 3,
    }
    source = (
        "手工构造的跨盒教学轨迹，非模拟或实验" if view["example"] else "用户选定的 LAMMPS dump custom"
    )
    commit = build_commit()
    # Keep dimensions but omit absolute box origins as well as all positions.
    data = {k: v for k, v in view.items() if k != "origin"}
    data.update(
        software=attribution.NAME,
        build_commit=commit,
        source=source,
        quantities={"timestep": unit, "time_ps": "ps", "box": "Å", "msd": "Å²"},
        method=method,
        limitations=_LIMITS,
        references=_REFERENCES,
    )
    readme = f"""机理谱 {view["version"]} · LAMMPS 均方位移核对
{source}
原始 UTF-8 字节 SHA-256 {view["source_sha256"]}
{_scope(view)}
{view["units"]}，积分步 {view["timestep"]} {unit}，每 {view["stride"]} 步采一帧。
三向周期固定正交盒。各轴依次计算展开坐标，X 方向为 {method["x_unwrapped_angstrom"]}，Lx 取原文件上下界之差。
先按原打印十进制取值，展开后以 10⁻¹² Å 为单位舍入（中点取偶）。整数作差，转 Å 后以双精度平方、平均。
不能恢复 dump 打印时丢失的精度。类型号不代表元素。未写入原文、路径、原子 ID 或坐标，请另行保管原轨迹。

读表
原帧号从 1 起，含首尾。F={view["selected_frames"]} 帧，M={view["selected_atoms"]} 颗原子。
lag 从 0 到 F−1，delta_steps 为相隔的积分步数，time_ps 为相隔时间（ps）。
window 对每个 t=0…F−1−lag 及每个选中原子 i 取 [x_i(t+lag)−x_i(t)]² 的平均值。
origins = F−lag，pairs = M × origins，均指窗口平均这一行。顶层 pairs 仅合计非零滞后。
single 仅取所选首帧作原点，每行 1 个原点、M 对。frame 和 step 是单原点终点的原帧和原步号。
对照 LAMMPS compute msd 请在同组、同一首帧建立参照，使用 com no average no。average yes 并非窗口平均。
X、Y、Z 分量及其总和单位为 Å²。msd.svg 各面板纵轴独立，曲线重合时用 msd.csv 或 msd.json 查数。

{chr(10).join(_LIMITS)}
{chr(10).join(view["notes"])}

方法参考（复查无需联网）
{chr(10).join(_REFERENCES)}
SHA256SUMS 逐文件核对。软件引用及许可见 software/、LICENSE、NOTICE。
"""
    return review_zip(
        {
            "msd.json": encode(data),
            "msd.csv": _csv(view),
            "msd.svg": _svg(view),
            "README.txt": readme.encode(),
        },
        "lammps-msd",
        source_sha256=view["source_sha256"],
        example=view["example"],
        build_commit=commit,
        coordinates_included=False,
    )
