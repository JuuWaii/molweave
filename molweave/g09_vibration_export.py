"""Review-only G09 data. No uploaded bytes, project references or generated commands."""

from __future__ import annotations

import csv
import io
import math
from html import escape

from fastapi import Response

from . import __version__, attribution
from .review_archive import build_commit, review_zip
from .storage import encode

FRAMES = 24
AMPLITUDE = 0.35


def _csv(header, rows):
    buf = io.StringIO(newline="")
    writer = csv.writer(buf)
    writer.writerow(header.split())
    writer.writerows(rows)
    return buf.getvalue().encode("utf-8-sig")


def _tables(view):
    rows = []
    vectors = []
    for m in view["modes"]:
        rows.append(
            [
                m[k]
                for k in (
                    "index",
                    "symmetry",
                    "frequency_cm1",
                    "ir_km_mol",
                    "raman_a4_amu",
                    "reduced_mass_u",
                    "force_constant_mdyne_a",
                    "line",
                    "first_atom_line",
                    "last_atom_line",
                )
            ]
            + [" ".join(map(str, m["near_indices"]))]
        )
        for j, (s, v) in enumerate(zip(view["elements"], m["displacements"], strict=True)):
            vectors.append([m["index"], j + 1, s, *v, m["first_atom_line"] + j])
    return {
        "modes.csv": _csv(
            "mode symmetry frequency_cm1 ir_km_mol raman_a4_amu reduced_mass_u "
            "force_constant_mdyne_a frequency_line first_atom_line last_atom_line nearby_modes",
            rows,
        ),
        "displacements.csv": _csv("mode atom element dx dy dz displacement_line", vectors),
    }


def _trajectory(view, selected):
    vectors = selected["displacements"]
    peak = max(math.hypot(*v) for v in vectors)
    atoms = [r.split() for r in view["xyz"].splitlines()[2:]]
    lines = []
    for k in range(FRAMES):
        scale = AMPLITUDE * math.sin(math.tau * k / FRAMES) / peak
        label = "SYNTHETIC" if view["example"] else "external"
        lines.extend(
            [
                str(len(atoms)),
                f"{label} G09 mode {selected['index']} frame {k + 1}/{FRAMES} illustrative only, angstrom",
            ]
        )
        for row, v in zip(atoms, vectors, strict=True):
            values = [float(p) + scale * w for p, w in zip(row[1:], v, strict=True)]
            lines.append(row[0] + " " + " ".join(f"{x:.9f}" for x in values))
    return ("\n".join(lines) + "\n").encode("ascii")


def _figure(v, m):
    """Plot positive wavenumbers on native linear scales. No broadening or normalization."""
    plots = [("ir_km_mol", "IR 强度 · km/mol", "#086863")]
    if v["has_raman"]:
        plots.append(("raman_a4_amu", "Raman 活性 · Å⁴/u", "#5c498c"))
    modes = [x for x in v["modes"] if x["frequency_cm1"] > 0]
    high = math.ceil(max((x["frequency_cm1"] for x in modes), default=100) / 100) * 100
    height = 245 + len(plots) * 258
    label = "合成示例 · 无实际计算" if v["example"] else "外部文件 · 仅核对打印值"
    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="1100" height="{height}" viewBox="0 0 1100 {height}">',
        '<title>Gaussian 09 · 谐振模式与打印强度</title><rect width="100%" height="100%" fill="white"/>',
        '<g fill="#162d43" font-family="system-ui, sans-serif" font-size="16">',
    ]

    def text(x, y, value, size=16, anchor="start"):
        out.append(
            f'<text x="{x}" y="{y}" font-size="{size}" text-anchor="{anchor}">{escape(str(value))}</text>'
        )

    text(36, 42, "Gaussian 09   /   振动核对", 26)
    text(1060, 40, label, 18, "end")
    text(
        36,
        77,
        f"{v['revision']}   ·   {v['scf_method']}   ·   {v['basis']}   ·   {v['atom_count']} 个原子   ·   {v['mode_count']} 个振型   ·   虚频 {v['negative_count']}",
    )
    line = f"所选 #{m['index']}     {m['frequency_cm1']:.4f} cm⁻¹      IR {m['ir_km_mol']:.4f} km/mol"
    if v["has_raman"]:
        line += f"      Raman {m['raman_a4_amu']:.4f} Å⁴/u"
    text(36, 111, line, 18)

    def pos(mode):
        return 1050 - 932 * mode["frequency_cm1"] / high

    for n, (key, title, color) in enumerate(plots):
        y = 150 + n * 258
        top = max((x[key] for x in modes), default=0)
        text(36, y, title, 17)
        text(1050, y, "波数 / cm⁻¹", 15, "end")
        y += 24
        for j in range(5):
            y0 = y + 40 * j
            out.append(f'<path d="M118 {y0} H1050" stroke="#d9e1e7"/>')
            if top or j == 4:
                text(105, y0 + 5, f"{top * (4 - j) / 4:.5g}", 14, "end")
        for j in range(9):
            text(118 + j * 116.5, y + 185, f"{high * (8 - j) / 8:g}", 14, "middle")
        if m["frequency_cm1"] > 0:
            out.append(
                f'<path d="M{pos(m):.4f} {y - 7} v176" stroke="#c24b09" stroke-width="5" opacity=".4" stroke-dasharray="5 3"/>'
            )
        if top == 0:
            text(580, y + 78, "无正波数的非零打印值", 17, "middle")
        for a in modes:
            x = pos(a)
            note = f"#{a['index']}  {a['frequency_cm1']:.4f} cm⁻¹  {a[key]:.4f}"
            if a[key] == 0:
                out.append(
                    f'<circle cx="{x:.4f}" cy="{y + 160}" r="3" stroke="{color}" fill="white"><title>{note}</title></circle>'
                )
            else:
                rise = 160 * a[key] / top
                out.append(
                    f'<path d="M{x:.4f} {y + 160} v-{rise:.7f}" stroke="{color}" stroke-width="2"><title>{note}</title></path>'
                )
    text(
        36,
        height - 75,
        "仅画正波数。橙色虚线定位选中的正频，空圈为打印零。邻峰可重叠，按 modes.csv 逐号查值。",
    )
    text(
        36,
        height - 48,
        "IR 与 Raman 各用原单位。活性不能直接当作散射强度。请先核对驻点、虚频及计算条件。",
    )
    text(
        36,
        height - 19,
        f"MolWeave 机理谱 {__version__}   ·   {attribution.AUTHOR}   ·   {attribution.SOURCE}    /    SHA-256 {v['source_sha256'][:16]}…",
        14,
    )
    return ("\n".join(out) + "\n</g></svg>\n").encode()


def _notes(v, m):
    return f"""Gaussian 09 振动核对  /  MolWeave 机理谱 {__version__}
{"合成教学格式。数值为自造，未运行 Gaussian。" if v["example"] else "用户提供的外部输出。仅核对文本，不代表 MolWeave 执行或认证了该计算。"}
原始字节 SHA-256  {v["source_sha256"]}
{v["revision"]}   SCF {v["scf_method"]}   程序打印基组 {v["basis"]}
总电荷 {v["charge"]}   多重度 {v["multiplicity"]}   {v["atom_count"]} 原子   {"线性" if v["linear"] else "非线性"}
标准取向第 {v["orientation_line"]} 行，谐振表头第 {v["frequency_line"]} 行，正常终止第 {v["termination_line"]} 行。
含几何、位移及本次复核信息，分享前请检查权限。原日志请自行留存。

1. 打开 spectrum.svg 查正波数，在 modes.csv 按序号读全部 {v["mode_count"]} 项。
   频率 cm⁻¹，负号提示虚频。IR 为 km/mol，Raman 活性 Å⁴/u（空栏表示未提供）。
   约化质量 u，力常数 mDyne/Å。打印四位小数，零值可能受舍入影响。
   同号对应同一份文件，不能用序号跨作业认峰。邻近按正波数差 ≤ 5 cm⁻¹ 提示，不合并。
2. 选中 #{m["index"]}，{m["frequency_cm1"]:.4f} cm⁻¹。原日志波数行 {m["line"]}，
   位移行 {m["first_atom_line"]}–{m["last_atom_line"]}。行与原子编号从 1 起。
   standard.xyz 用 Standard orientation 的 Å 坐标。displacements.csv 保留全部模式
   原打印的归一化笛卡尔位移分量（两位小数），不要把它们当作绝对振幅或力。
3. VMD 里可手动用 File → New Molecule 加载 mode.xyz，选择 XYZ 格式并播放。
   帧 k=0…{FRAMES - 1}，r(k)=r₀ + {AMPLITUDE} Å × sin(2πk/{FRAMES}) × v / maxᵢ‖vᵢ‖。
   仅作方向示意，正负相位任意。XYZ 没有键级，查看器推断的连线需核对。
   帧号不表示时间。虚频时仅示意位移方向。不能推断实验谱、轨迹或反应机理。

{chr(10).join(v["warnings"])}

核对依据
https://gaussian.com/wp-content/uploads/dl/vib.pdf
https://gohom.win/ManualHom/Gaussian/g09ur/k_freq.htm
软件引用与许可见 software/、LICENSE 与 NOTICE。数值见 vibrations.json，校验见 SHA256SUMS。
""".encode()


def download(view, index):
    mode = view["modes"][index - 1]
    animation = {"mode_index": index, "frames": FRAMES, "max_displacement_angstrom": AMPLITUDE}
    files = {
        **_tables(view),
        "standard.xyz": view["xyz"].encode("ascii"),
        "mode.xyz": _trajectory(view, mode),
        "vibrations.json": encode(dict(view, **animation)),
        "spectrum.svg": _figure(view, mode),
        "README.txt": _notes(view, mode),
    }
    payload = review_zip(
        files,
        "gaussian09-vibrations",
        commit=build_commit(),
        source_sha256=view["source_sha256"],
        example=view["example"],
        **animation,
    )
    return Response(
        payload,
        media_type="application/zip",
        headers={"Content-Disposition": 'attachment; filename="MolWeave-G09-vibrations.zip"'},
    )
