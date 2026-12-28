"""One composition-specific illustration and a self-contained, offline isotope comparison."""

import base64
import csv
import io
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi.responses import Response

from . import __version__
from .attribution import ATTRIBUTION, AUTHOR, NAME, SOURCE
from .ensemble import _frequencies
from .review_archive import build_commit, review_zip
from .storage import encode, safe_path


def _csv(fields, rows):
    stream = io.StringIO(newline="")
    writer = csv.writer(stream)
    writer.writerow(fields.split())
    writer.writerows(rows)
    return stream.getvalue().encode("utf-8-sig")


def _tables(data, groups):
    masses = {}
    modes = []
    vectors = []
    for label, group in groups.items():
        masses[label] = {c["atom"]: c["isotope"] for c in group.view["substitutions"]}
        for m in group.view["modes"]:
            modes.append(
                [
                    label,
                    m["index"],
                    m["frequency_cm1"],
                    m["check_frequency_cm1"],
                    m["delta_cm1"],
                    int(m["uncertain"]),
                    " ".join(map(str, m["nearby"])),
                ]
            )
            for i, (element, vector) in enumerate(
                zip(data.elements, m["displacements"], strict=True), 1
            ):
                vectors.append([label, m["index"], i, element, *vector])
    atoms = []
    for i, (symbol, pos) in enumerate(zip(data.elements, data.coords, strict=True), 1):
        atoms.append(
            [
                i,
                symbol,
                *pos,
                data.row["masses_amu"][i - 1],
                masses["a"].get(i, "CIAAW"),
                groups["a"].view["masses_amu"][i - 1],
                masses["b"].get(i, "CIAAW"),
                groups["b"].view["masses_amu"][i - 1],
            ]
        )
    return {
        "masses.csv": _csv(
            "atom element x_angstrom y_angstrom z_angstrom baseline_u isotope_a a_u isotope_b b_u",
            atoms,
        ),
        "modes.csv": _csv(
            "group index frequency_cm1 check_frequency_cm1 delta_cm1 uncertain nearby_indices", modes
        ),
        "vectors.csv": _csv("group index atom element direction_x direction_y direction_z", vectors),
    }


def _force_constants(source, groups):
    # Export only numeric evidence. Do not pass through comments, extra fields or the job logs.
    rebuilt = source.rebuilt
    result = {k: rebuilt[k] for k in ("units", "coordinate_order", "center_gradient_eh_bohr")}
    result["stencils"] = [
        {
            k: s[k]
            for k in (
                "step_angstrom",
                "raw_hessian_eh_bohr2",
                "symmetric_hessian_eh_bohr2",
                "skew_max_eh_bohr2",
                "skew_relative_frobenius",
            )
        }
        for s in rebuilt["stencils"]
    ]
    result["groups"] = {
        key: {
            "projection": {k: group.proof["projection"][k] for k in rebuilt["projection"]},
            "stencils": [
                {
                    k: s[k]
                    for k in (
                        "step_angstrom",
                        "eigenvalues_eh_bohr2_u",
                        "frequencies_cm1",
                        "reduced_masses_amu",
                        "mass_normalized_cartesian_modes",
                    )
                }
                for s in group.proof["stencils"]
            ],
        }
        for key, group in groups.items()
    }
    return result


def _composition(group):
    # Codes come exclusively from the allowlist. Counts refer to specified atoms only.
    counts = Counter(c["isotope"] for c in group.view["substitutions"])
    return " · ".join(f"{code} × {n}" for code, n in counts.items()) or "全部采用标准原子量"


def _distribution(groups, side, index):
    """Keep all modes on a signed linear scale. Extra rows separate coincident symbols."""
    values = [m["frequency_cm1"] for g in groups.values() for m in g.view["modes"]]
    left, right = min(0, *values), max(0, *values)
    span = max(right - left, 1.0)

    def x_at(f):
        return 104 + (f - left) / span * 952

    timeline = []
    labels = []
    y = 134
    for key, group in groups.items():
        ends = []
        for m in group.view["modes"]:
            f = m["frequency_cm1"]
            x = x_at(f)
            lane = next((i for i, t in enumerate(ends) if x - t >= 23), len(ends))
            if lane == len(ends):
                ends.append(x)
            else:
                ends[lane] = x
            focus = side == key and m["index"] == index
            color = "#a83b39" if f < 0 else "#066578"
            py = y + lane * 23
            title = f"{key.upper()} {m['index']} · {f:.10g} cm⁻¹"
            timeline.append(
                f'<g><title>{title}</title><circle cx="{x:.5f}" cy="{py}" r="8" stroke="{color}" stroke-width="2" fill="{"#fff" if m["uncertain"] else color}"/>'
            )
            if focus:
                timeline.append(
                    f'<circle cx="{x:.5f}" cy="{py}" r="11" stroke="#14172a" stroke-width="2" fill="none"/>'
                )
            timeline.append(
                f'<text x="{x:.5f}" y="{py + 3}" font-size="9" fill="{color if m["uncertain"] else "#fff"}">{m["index"]}</text></g>'
            )
        labels.append(f'<text x="51" y="{y + 5}" font-weight="bold">{key.upper()}</text>')
        y += 23 * len(ends) + 27
    bottom = y - 23
    guides = []
    for i in range(9):
        f = left + i * span / 8
        x = x_at(f)
        guides.append(
            f'<path d="M{x:g} 110 V{bottom}" stroke="#d8e0e6"/><text x="{x:g}" y="{bottom + 25}">{f:.5g}</text>'
        )
    m = groups[side].view["modes"][index - 1]
    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="1120" height="{bottom + 125}" viewBox="0 0 1120 {bottom + 125}">
<title>同位素组成 A、B 的谐振波数分布（无强度）</title>
<rect width="100%" height="100%" fill="#ffffff"/>
<g font-family="sans-serif" fill="#17374b" text-anchor="middle" font-size="15">
<text x="560" y="34" font-size="20" font-weight="bold">GFN2-xTB　两组独立排序的谐振波数 / cm⁻¹　·　主步长 0.005 Å</text>
<text x="560" y="63" font-size="14">A　{_composition(groups["a"])}</text>
<text x="560" y="86" font-size="14">B　{_composition(groups["b"])}</text>
{"".join(guides)}<path d="M{x_at(0):g} 110 V{bottom}" stroke="#65798b" stroke-dasharray="4 3"/>
{"".join(labels)}{"".join(timeline)}
<text x="560" y="{bottom + 56}">红色负值为虚频　·　空心需复核　·　外圈选中 {side.upper()} {index}（{m["frequency_cm1"]:.6g} cm⁻¹）</text>
<text x="560" y="{bottom + 83}">圆内为组内编号，不跨组配对。纵向错开放置以显示重合模式，不表示光谱强度。替换见 masses.csv。</text>
<text x="560" y="{bottom + 109}" font-size="13">{NAME} {__version__}　·　{AUTHOR}　·　{SOURCE}</text>
</g></svg>""".encode()


def _notes(view, selection):
    return f"""MolWeave 机理谱 {__version__}　同位素谐振重算
{ATTRIBUTION["copyright"]}　{ATTRIBUTION["source"]}
{ATTRIBUTION["terms"]}
原频率任务 {view["run_id"]}（MolWeave {view["source_version"]}）　松弛来源 {view["source_run_id"]}
GFN2-xTB 气相固定几何，tblite {view["tblite_version"]}。本次只重算质量加权与投影，未调用电子结构引擎。
原子按 geometry.xyz 的顺序从 1 编号。masses.csv 中 A、B 均从 baseline 独立替换。质量单位 u，坐标 Å。
CIAAW 2024 简表值表示标准原子量，H-1 是指定的氕，H-2 是氘。未指定的原子保持原值。
当前插图为 {selection["side"].upper()} 组第 {selection["mode_index"]} 模。先看 spectrum.svg 分布，再在 modes.csv 查本组主波数、对照波数和两者绝对差（cm⁻¹）。
nearby_indices 列列出同组主波数相差不超过 5 cm⁻¹ 的其他编号。接近不证明简并。简并子空间内可旋转，单个向量方向不唯一。
{_frequencies.CHECK}
{_frequencies.REVIEW}
不要用 A、B 相同序号、最近波数或固定质量比强配振型。请比较相邻模式的位移分布，检查残余力与步长敏感性。
{_frequencies.LIMITS}
{_frequencies.MOTION}
vectors.csv 为主步长的笛卡尔方向，各模最大原子向量长度归一到 1，正负相位任意。mode.csv 给出所选模式的分量。
可在可信空目录核对 mode.vmd 后手动用 VMD 打开 mode.xyz。VMD 帧 0、10、20 对应负向、中心和正向。

复核计算
先核对 SHA256SUMS。summary.json 的 geometry_sha256 对应 geometry.xyz，input_sha256、output_sha256、hessian_sha256 对应原项目中的任务、梯度输出与原力常数文件。请另备份完整项目。
hessian.json 是由已核梯度重建的两套笛卡尔矩阵和分组数值，非原文件副本。按每个原子的 x、y、z 展开。两套位移步长分别为 0.005、0.010 Å。
对每套对称化矩阵 H（Eh/bohr²），按本组质量算质心，以 √m 加权三个平移和绕质心转动向量，取正交补 Q。线性去 5 个、非线性去 6 个刚体模。
质量对角阵 M 每个原子重复三次。B=M^(-1/2)Q，求对称化的 BᵀHB 本征值 λ 和单位本征向量 v。
有符号波数为 sign(λ)√|λ| 乘 units.frequency_factor_cm1。质量归一化笛卡尔振型 Bv 见 groups 下各步长 mass_normalized_cartesian_modes。
负值表示负曲率。此模型不含非谐修正、实验峰强或同位素效应速率，不能由此确认机理。
同位素质量见 NIST Atomic Weights and Isotopic Compositions（将 H 替换为 C、N、O、Li）
https://physics.nist.gov/cgi-bin/Compositions/stand_alone.pl?ele=H
方法背景见 ORCA 手册 Isotope Shifts，仅供方法说明，未调用 ORCA。
https://www.faccts.de/docs/orca/6.1/manual/contents/spectroscopyproperties/vibrations.html
""".encode()


def detail(source, groups, query, *, download):
    side, index = query.side, query.mode_index
    group = groups[side]
    view = source.view
    with TemporaryDirectory(prefix="mw-mass-") as work:
        out = Path(work)
        result = _frequencies.render_verified_mode(group.data, out, index, side=side.upper())
        assets = {f["path"]: safe_path(out, f["path"]).read_bytes() for f in result["files"]}
    fig = result["figures"][0]
    mode = group.view["modes"][index - 1]
    selection = {
        "side": side,
        "mode_index": index,
        **{k: mode[k] for k in ("frequency_cm1", "check_frequency_cm1", "delta_cm1", "uncertain")},
        "caption": fig["caption"],
        "analysis": fig["analysis"],
        "warnings": result["warnings"],
    }
    if not download:
        return {
            **selection,
            "preview_id": query.preview_id,
            **{k: view[k] for k in ("run_id", "source_sha256", "geometry_sha256", "xyz")},
            "image_base64": base64.b64encode(assets[fig["path"]]).decode("ascii"),
            "trajectory_xyz": assets["mode.xyz"].decode(),
        }
    summary = {
        **{k: v for k, v in view.items() if k not in {"project_id", "updated_at", "xyz"}},
        **{key: g.view for key, g in groups.items()},
        "selection": selection,
        "software": ATTRIBUTION,
        "commit": build_commit(),
        "medium": "gas",
        "mass_unit": "u",
        "frequency_unit": "cm⁻¹",
        "max_displacement_angstrom": 0.1,
    }
    all_groups = {"baseline": source.baseline, **groups}
    files = {
        "summary.json": encode(summary),
        "geometry.xyz": view["xyz"].encode(),
        "hessian.json": encode(_force_constants(source, all_groups)),
        **_tables(source.baseline.data, all_groups),
        "spectrum.svg": _distribution(groups, side, index),
        "mode.png": assets[fig["path"]],
        "mode.csv": assets["s1-mode.csv"],
        "mode.xyz": assets["mode.xyz"],
        "mode.vmd": assets["mode.vmd"],
        "README.txt": _notes(view, selection),
    }
    payload = review_zip(files, "xtb-isotopes", source_sha256=view["source_sha256"])
    return Response(
        payload,
        media_type="application/zip",
        headers={"Content-Disposition": 'attachment; filename="MolWeave-isotopes.zip"'},
    )
