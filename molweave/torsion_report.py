"""Offline, labelled tables and plots from the checked points of one rigid scan."""

from __future__ import annotations

import csv
import io
import math
from html import escape

from . import conformer_report
from .attribution import ATTRIBUTION
from .storage import encode

LABELS = {
    "representative.xyz": "原始 RDKit 代表",
    "source.json": "扭转轴、原始图和代表来源",
    "geometry.xyz": "扫描点 XYZ",
    "input.json": "GFN2-xTB 固定几何单点输入",
    "output.log": "单点求解日志",
    "result.json": "扫描计算记录",
    "scan.xyz": "12 帧刚性几何",
    "scan.csv": "目标角、实测角与单点记录",
    "scan.svg": "刚性扭转扫描曲线",
}
COLUMNS = (
    "position",
    "target_deg",
    "actual_deg",
    "xyz_sha256",
    "status",
    "reason",
    "energy_eh",
    "relative_kj_mol",
    "xtb_version",
)
ZERO = "按本批 12 个未舍入总电子能的最低值归零，1 Eh = 2625.49964 kJ/mol。最低值完全相同则一并列出。"


def _atom_labels(info):
    elements = [line.split()[0] for line in info["source_xyz"].splitlines()[2:]]
    return [f"{elements[i - 1]}{i}" for i in info["atoms"]]


def _description(info):
    a, b, c, d = _atom_labels(info)
    return f"{a}–{b}–{c}–{d} · 沿 {b} → {c} 转动 {c} 侧 · 初始角 {info['initial_deg']:z.5f}°"


def _csv(info, *, complete):
    buf = io.StringIO(newline="")
    keys = ("source_run_id", "rank", "rdkit_id", "A", "B", "C", "D")
    writer = csv.writer(buf)
    writer.writerow([*keys, *(COLUMNS if complete else COLUMNS[:4])])
    origin = [info[k] for k in keys[:3]] + info["atoms"]
    for row in info["frames"]:
        writer.writerow([*origin, *(row[k] for k in (COLUMNS if complete else COLUMNS[:4]))])
    return buf.getvalue().encode("utf-8-sig")


def _plot(info):
    """Plot the sampled angles only, with a nonzero scale even for a perfectly flat set."""
    rows = info["frames"]
    peak = max(1.0, max(row["relative_kj_mol"] for row in rows))
    unit = 10 ** math.floor(math.log10(peak))
    top = math.ceil(peak / unit * 2) * unit / 2
    svg = [
        '<svg xmlns="http://www.w3.org/2000/svg" width="1100" height="640" viewBox="0 0 1100 640" role="img">',
        "<title>GFN2-xTB 气相刚性扫描 · 目标二面角与相对电子能</title>",
        '<rect width="1100" height="640" fill="white"/>',
        '<g font-family="system-ui, sans-serif" fill="#17333a">',
    ]

    def text(x, y, label, size=16, anchor="start", bold=False):
        svg.append(
            f'<text x="{x}" y="{y}" text-anchor="{anchor}" font-size="{size}" '
            f'font-weight="{650 if bold else 400}">{escape(str(label))}</text>'
        )

    text(42, 45, "刚性扭转扫描   /   气相 GFN2-xTB", 26, bold=True)
    text(42, 80, f"代表 #{info['rank']} · RDKit ID {info['rdkit_id']}    /    {_description(info)}", 18)
    text(42, 125, "相对电子能 (kJ/mol)", 17, bold=True)
    text(1046, 125, "双圈标记本批最低采样点", 15, "end")
    for j in range(5):
        y = 438 - 72 * j
        svg.append(f'<path d="M112 {y} H1014" stroke="#cadbd8" fill="none"/>')
        text(94, y + 5, f"{top * j / 4:.6g}", 15, "end")
    coords = [(112 + 82 * i, 438 - 288 * r["relative_kj_mol"] / top) for i, r in enumerate(rows)]
    pts = " ".join(f"{x},{y:.5f}" for x, y in coords)
    svg.append(f'<polyline points="{pts}" fill="none" stroke="#087568" stroke-width="3"/>')
    for row, (x, y) in zip(rows, coords, strict=True):
        color = "#087568"
        if row["position"] in info["minimum_positions"]:
            color = "#a74920"
            svg.append(
                f'<circle cx="{x}" cy="{y:.5f}" r="10" fill="white" stroke="{color}" stroke-width="2"/>'
            )
        svg.append(f'<circle cx="{x}" cy="{y:.5f}" r="5" fill="{color}"/>')
        text(x, 475, f"{row['target_deg']}°", 15, "middle")
    text(563, 505, "目标二面角  /  °", 16, "middle", True)
    text(42, 539, "同一代表 · 12 次独立单点 · 纵轴显示范围至少 1 kJ/mol，细小差异请查 scan.csv。")
    text(42, 566, "连线只引导读数。未松弛，不能据此判定势垒、平衡构象或自由能。−180° 与 +180° 等价。")
    text(
        42,
        598,
        f"MolWeave 机理谱 · MolWeave contributors    /    RDKit {info['source_run_id']}    /    扫描 {info['run_id']}",
        14,
    )
    text(42, 621, ATTRIBUTION["source"], 13)
    return ("\n".join(svg) + "\n</g></svg>\n").encode()


def derived(info):
    data = {"result.json": encode(info), "scan.csv": _csv(info, complete=True)}
    if info["status"] == "success":
        data["scan.svg"] = _plot(info)
    return data


def _notes(info):
    return [
        _description(info),
        "B 侧原子编号（固定） " + ", ".join(map(str, info["fixed_atoms"])),
        "C 侧原子编号（含不动的轴原子 C） " + ", ".join(map(str, info["rotating_atoms"])),
        "气相中性单重态 · GFN2-xTB · tblite 0.8.0 · 逐点最多 60 秒，整批计算最多 300 秒。",
        info["rationale"],
    ]


def archive(info, files, *, completed):
    name = "results" if completed else "inputs"
    label = info["run_id"] if completed else info["source_run_id"]
    lines = [
        "MolWeave 机理谱 · 有符号二面角刚性扫描",
        f"RDKit {info['rdkit_version']} · 来源运行 {info['source_run_id']} · 代表 #{info['rank']} · RDKit ID {info['rdkit_id']}",
        *_notes(info),
        "原子从 1 编号。沿 B→C，BA、CD 在垂直平面的投影按右手规则给出有符号角，单位 °。",
        "representative.xyz 为原代表。scan.xyz 为目标角 −180° 至 +150° 间隔 30° 的 12 帧，长度单位 Å。",
        "source.json 含来源摘要、键图和原子分组。frames/01/ 等目录含逐点 geometry.xyz 和 input.json。",
        "input.json 是本软件的受控单点参数，不能直接当作脚本。scan.csv 按位置列出目标角与实测角。",
    ]
    if completed:
        lines += [
            f"扫描 {info['run_id']} · {info['recorded_at']} · {info['summary']}",
            "每个通过核验的点有 result.json 和 output.log。总电子能单位 Eh，缺失值留空。",
        ]
        if info["status"] == "success":
            lines += [
                ZERO,
                "scan.svg 和 scan.csv 使用同一组相对能。相近能量请复核原始数值和更高层级计算。",
            ]
    else:
        files = {**files, "scan.csv": _csv(info, complete=False)}
        lines.append("仅供核对输入，未授权执行，包内没有计算结果。")
    lines += [*info["warnings"], *info["references"], "SHA256SUMS 可检出文件变化，不能证明外部真实性。"]
    return conformer_report.package(
        dict(info, ranks=[info["rank"]]),
        files,
        kind=f"torsion-{name}",
        label=f"torsion-{label}-{name}",
        description=("\n".join(lines) + "\n").encode(),
        metadata={k: info[k] for k in ("atoms", "rank", "rdkit_id", "method", "source_xyz_sha256")},
    )


def section(doc, scans):
    for info in scans:
        base = f"torsion/{info['run_id']}/"
        doc.line(f"刚性扭转扫描 · GFN2-xTB · {info['run_id']}", "h3")
        doc.line(
            f"原运行 {info['source_run_id']} · RDKit {info['rdkit_version']} · 代表 #{info['rank']} · "
            f"RDKit ID {info['rdkit_id']}。扫描时间 {info['recorded_at']}。"
        )
        doc.items(_notes(info))
        doc.line(info["summary"], "aside")
        doc.table(
            ["序号", "目标 (°)", "实测 (°)", "状态", "总能 (Eh)", "相对能 (kJ/mol)"],
            [
                [
                    r["position"],
                    r["target_deg"],
                    f"{r['actual_deg']:z.8f}",
                    r["message"],
                    *["—" if r[k] is None else repr(r[k]) for k in ("energy_eh", "relative_kj_mol")],
                ]
                for r in info["frames"]
            ],
        )
        if info["status"] == "success":
            doc.figure({"title": "目标二面角与相对电子能", "path": base + "scan.svg", "caption": ZERO})
        doc.items(info["warnings"])
        doc.links(
            [
                (base + n, LABELS[n])
                for n in ("representative.xyz", "source.json", "scan.xyz", "result.json", "scan.csv")
            ]
        )
        doc.items(info["references"])
