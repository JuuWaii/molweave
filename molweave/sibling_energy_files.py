"""Portable numeric evidence. Keep local navigation identifiers out of every member."""

from __future__ import annotations

import csv
from decimal import Decimal
from io import StringIO

from . import __version__, sibling_geometry_plot
from .review_archive import review_zip
from .storage import encode

_FIELDS = (
    "index",
    "recorded_at",
    "energy_eh",
    "relative_kj_mol",
    "xyz_sha256",
    "input_sha256",
    "output_sha256",
    "result_sha256",
)


def _plot(view):
    """Discrete observations. The ordinal is not a distance or reaction coordinate."""
    rows = view["rows"]
    values = [Decimal(r["relative_kj_mol"]) for r in rows]
    low, high = min(values), max(values)  # Includes the exact reference zero.

    def y(value):
        if high == low:
            return 255.0
        return 400 - 290 * float((value - low) / (high - low))

    zero = y(Decimal(0))
    ref = view["reference"]
    parts = [
        '<svg xmlns="http://www.w3.org/2000/svg" width="1280" height="584" viewBox="0 0 1280 584" role="img" aria-labelledby="title desc">',
        '<title id="title">同源模型的相对电子能</title>',
        f'<desc id="desc">按选择次序排列的固定几何单点。第 {ref} 项为参照，正值在零线上方。原值见 energies.csv。</desc>',
        '<rect width="1280" height="584" fill="#fff"/>',
        '<g font-family="sans-serif" fill="#153447" font-size="18">',
        '<text x="36" y="39" font-size="26" font-weight="bold">气相固定几何单点 · 相对电子能 ΔE / (kJ/mol)</text>',
        f'<text x="36" y="73">RKS PBE0/def2-SVP · 积分网格 3　　第 {ref} 项为零点　　ΔE = (E − E参照) × {view["factor"]}</text>',
        f'<path d="M68 95 V432 M68 {zero:.3f} H1258" fill="none" stroke="#465967" stroke-width="2"/>',
        f'<text x="45" y="{zero + 6:.3f}">0</text>',
    ]
    for row, value in zip(rows, values, strict=True):
        i = row["index"]
        x = 68 + (i - 0.5) * 1190 / len(rows)
        top = y(value)
        label = f"{value:+.4g}" if value else "0"
        color = "#9b410f" if value > 0 else "#135a84" if value < 0 else "#234639"
        parts.append(
            f'<g transform="translate({x:.3f},0)" text-anchor="middle"><title>第 {i} 项　{row["energy_eh"]} Eh　{row["relative_kj_mol"]} kJ/mol</title>'
        )
        if i == ref:
            parts.append(f'<rect x="-8" y="{top - 8:.3f}" width="16" height="16" fill="#234639"/>')
        else:
            parts.append(
                f'<path d="M0 {zero:.3f} V{top:.3f}" fill="none" stroke="{color}" stroke-width="2"/><circle cy="{top:.3f}" r="6" fill="{color}"/>'
            )
        parts.append(
            f'<text y="{top + 26 if value < 0 else top - 15:.3f}" fill="{color}" font-size="15">{label}</text>'
        )
        parts.append(f'<text y="464">{i}{" 参照" if i == ref else ""}</text></g>')
    parts.extend(
        [
            '<text x="640" y="505" text-anchor="middle" font-size="20">模型序号（手选顺序）</text>',
            '<text x="36" y="553">仅作独立电子能对照。序号不代表反应坐标，点间差值不能认定为能垒。完整精度见 energies.csv。</text>',
            f'<text x="1240" y="553" text-anchor="end">MolWeave {__version__}</text></g></svg>',
        ]
    )
    return "\n".join(parts).encode()


def archive(data):
    # Project each row onto a closed set of validated numbers, UTC stamps and hex digests.
    rows = [{k: r[k] for k in _FIELDS} for r in data["rows"]]
    ref = data["reference"]
    table = StringIO(newline="")
    writer = csv.writer(table)
    geometry = data.get("geometry")
    extra = ("metric", "atoms", "unit", "value", "reason", "original_sha256") if geometry else ()
    writer.writerow((*_FIELDS, "reference_index", *extra))
    if geometry:
        m = geometry["metric"]
        axis = m["kind"], " ".join(map(str, m["atoms"])), geometry["unit"]
        for row, reading in zip(rows, geometry["values"], strict=True):
            writer.writerow(
                [
                    *row.values(),
                    ref,
                    *axis,
                    reading["value"],
                    reading["reason"],
                    reading["original_sha256"],
                ]
            )
    else:
        writer.writerows([*row.values(), ref] for row in rows)
    view = {
        k: data[k]
        for k in (
            "reference",
            "formula",
            "atom_count",
            "charge",
            "multiplicity",
            "method",
            "basis",
            "grid_level",
            "factor",
            "versions",
            "warnings",
        )
    }
    view.update(
        rows=rows,
        version=__version__,
        environment="gas",
        engine="pyscf",
        scf="RKS",
        conv_tol=1e-10,
        max_cycle=80,
        threads=1,
        density_fitting=False,
        extra_dispersion=False,
        formula_relative="(energy_eh - reference_energy_eh) * factor",
        factor_unit="kJ mol^-1 Eh^-1",
    )
    notes = [
        f"MolWeave 机理谱 {__version__} · 同源单点对照",
        f"{view['formula']}，每个模型 {view['atom_count']} 个原子，中性单重态，气相固定几何。",
        f"PySCF {view['versions']['pyscf']}，RKS PBE0/def2-SVP，积分网格 3。无显式色散校正或热修正。",
        f"按手选顺序从 1 编号。第 {ref} 项作参照。ΔE / (kJ/mol) = (本项 Eh − 参照 Eh) × {view['factor']}。",
        "正值表示该项电子能较高。按保存的未截短数值作十进制差，末位不代表误差界。",
        "energies.svg 为点图。energies.csv 与 comparison.json 保留读数和各项摘要。",
        "复查时在原文字项目查找同源单点，按 XYZ 摘要与运行时间（UTC）定位，核对作业 JSON、日志和结果 JSON 的 SHA-256。",
        "请另存原项目。此包不含原坐标、项目编号或日志，不能单独复算或证明来源真实性。",
        *view["warnings"],
    ]
    if geometry:
        view["geometry"] = geometry
        notes.extend(
            [
                f"横轴 {geometry['label']} / {geometry['unit']}。编号按各自原件顺序，坐标以 Å 计，未做叠合。",
                "CSV 的 atoms 按所选方向以空格分隔。value 未定义时留空并给出 reason，JSON 对应 null。",
                "index 始终对应手选顺序。相同位置不挪点，请按序号回查表格。",
                "original_sha256 核对保存的 XYZ 原始输入，xyz_sha256 核对整理后的 XYZ，二者可能不同。",
            ]
        )
    return review_zip(
        {
            "energies.csv": table.getvalue().encode("utf-8-sig"),
            "comparison.json": encode(view),
            "energies.svg": sibling_geometry_plot.plot(view) if geometry else _plot(view),
            "README.txt": ("\n".join(notes) + "\n").encode(),
        },
        "sibling-energy",
    )
