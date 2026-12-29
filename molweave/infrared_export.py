"""Portable evidence for a verified infrared view. No project text or executable content."""

import csv
import io
import json
import math

from fastapi.responses import Response

from . import __version__, attribution
from .review_archive import build_commit, review_zip
from .storage import encode


def _csv(fields, rows):
    out = io.StringIO(newline="")
    writer = csv.writer(out)
    writer.writerow(fields.split())
    writer.writerows(rows)
    return out.getvalue().encode("utf-8-sig")


def _tables(view, log):
    modes, groups, jacobian = [], [], []
    for s in view["stencils"]:
        h = s["step_angstrom"]
        for m in s["modes"]:
            modes.append(
                [
                    h,
                    m["index"],
                    m["frequency_cm1"],
                    m["group_index"],
                    *m["derivative_e_sqrt_u"],
                    m["strength_e2_u"],
                ]
            )
        for g in s["groups"]:
            groups.append(
                [
                    h,
                    g["index"],
                    " ".join(map(str, g["mode_indices"])),
                    g["min_cm1"],
                    g["max_cm1"],
                    g["frequency_cm1"],
                    g["strength_e2_u"],
                    g["relative"],
                    int(g["low"]),
                ]
            )
        for i, values in enumerate(s["cartesian_derivatives_e"]):
            atom, axis = divmod(i, 3)
            jacobian.append([h, atom + 1, view["elements"][atom], "xyz"[axis], *values])
    points = []
    for event in map(json.loads, log.splitlines()):
        if event["event"] == "evaluate":
            index = event["coordinate"]
            atom, axis = (None, "center") if index < 0 else (index // 3 + 1, "xyz"[index % 3])
            offset = event["offset_angstrom"]
        if event["event"] == "gradient":
            points.append(
                [
                    event["evaluation"],
                    atom,
                    axis,
                    offset,
                    *event["dipole_e_bohr"],
                    event["point_sha256"],
                ]
            )
    return {
        "groups.csv": _csv(
            "step_angstrom group modes min_cm1 max_cm1 mean_cm1 sum_e2_u relative_100 low", groups
        ),
        "modes.csv": _csv(
            "step_angstrom mode frequency_cm1 group dmu_x_e_sqrt_u dmu_y_e_sqrt_u dmu_z_e_sqrt_u strength_e2_u",
            modes,
        ),
        "cartesian.csv": _csv("step_angstrom atom element axis dmu_x_e dmu_y_e dmu_z_e", jacobian),
        "dipoles.csv": _csv(
            "evaluation atom axis offset_angstrom mu_x_e_bohr mu_y_e_bohr mu_z_e_bohr point_sha256",
            points,
        ),
    }


def _figure(v):
    """Two sets, one descending axis. Suppressed groups have no height."""
    spectra = v["stencils"]
    high = max((g["max_cm1"] for s in spectra for g in s["groups"]), default=0.0)
    limit = max(500, math.ceil(high / 500) * 500)
    tags = [
        f"""<svg xmlns="http://www.w3.org/2000/svg" width="1160" height="866" viewBox="0 0 1160 866" role="img">
<title>气相 GFN2-xTB 双步长谐振红外相对棒谱</title>
<desc>横轴为递减的正波数。两套步长按组和分别归一。空圈仅标位置，精确值见 groups.csv。</desc>
<rect width="1160" height="866" fill="#ffffff"/>
<g fill="#193444" font-family="system-ui, sans-serif" font-size="17">
<text x="48" y="54" font-size="30" font-weight="bold">谐振红外棒谱 · 气相 GFN2-xTB</text>
<text x="48" y="91">频率记录 {v["run_id"]}　·　{v["atom_count"]} 原子　·　电荷 {v["charge"]:+d}　·　tblite {v["tblite_version"]}　·　{"线性" if v["linear"] else "非线性"}，去除 {v["rigid_modes"]} 个刚体自由度</text>"""
    ]
    for i, (s, color) in enumerate(zip(spectra, ("#005c87", "#a14516"), strict=True)):
        bottom = 348 + 302 * i
        top = s["max_strength_e2_u"]
        ref = f"100 对应 {top:.6g} e²/u" if top is not None else "无可归一信号，查原值"
        info = f"{s['step_angstrom']:.3f} Å　·　{ref}　·　{len(s['groups'])} 组　·　虚频 {s['negative_count']}　·　低频 {s['low_count']}"
        tags.append(f'<text x="48" y="{bottom - 204}" fill="{color}" font-weight="bold">{info}</text>')
        for value in (100, 75, 50, 25, 0):
            y = bottom - 1.74 * value
            tags.append(
                f'<path d="M100 {y}h1000" stroke="{"#627787" if value == 0 else "#dae3e7"}"/><text x="85" y="{y + 6}" text-anchor="end">{value}</text>'
            )
        for j in range(9):
            x = 100 + j * 125
            tags.append(
                f'<text x="{x}" y="{bottom + 31}" text-anchor="middle">{limit * (1 - j / 8):g}</text>'
            )
        for g in s["groups"]:
            x = 1100 - 1000 * g["frequency_cm1"] / limit
            title = f"组 {g['index']} · {g['frequency_cm1']:.6g} cm⁻¹ · {g['strength_e2_u']:.6g} e²/u"
            if g["relative"] is None:
                tags.append(
                    f'<circle cx="{x:.6f}" cy="{bottom}" r="4" stroke="#627787" fill="white"><title>{title}</title></circle>'
                )
            else:
                tags.append(
                    f'<path d="M{x:.6f} {bottom}v{-1.74 * g["relative"]:.10g}" stroke="{color}" stroke-width="3"><title>{title}</title></path>'
                )
    caution = "存在虚频，仅供诊断。" if any(s["negative_count"] for s in spectra) else ""
    tags.append(f"""<text x="600" y="726" text-anchor="middle">峰组平均波数 / cm⁻¹　·　纵轴为各步长的相对棒高（无单位）</text>
<text x="48" y="767">正波数按组内跨度 ≤ 5 cm⁻¹ 合并，空圈只标未归一的位置。弱棒或近邻可能重叠，请核对 groups.csv。</text>
<text x="48" y="800">{caution}两步独立分组，不按序号配对。电偶极近似，不代表实验认峰。低频按 |波数| &lt; 100 cm⁻¹ 计。</text>
<text x="48" y="839" fill="#455c6c" font-size="15">MolWeave 机理谱 {__version__}　·　MolWeave contributors　·　{attribution.SOURCE}</text></g></svg>""")
    return "\n".join(tags).encode()


def _notes(view):
    return f"""谐振红外相对棒谱 · 复核笔记

MolWeave {view["version"]} 导出，原任务版本 {view["source_version"]}，tblite {view["tblite_version"]}。
频率记录 {view["run_id"]}，来自 {view["source_precision"]} 松弛 {view["source_run_id"]}。
{view["atom_count"]} 原子，气相 GFN2-xTB，总电荷 {view["charge"]:+d}，单重态。
中心最大原子力 {view["max_force_eh_bohr"]:.8g} Eh/bohr。共 {view["evaluations"]} 次电子求值。
分享前请确认可交付该结构及逐点原始计算信息。用 SHA256SUMS 核对随附文件，校验值不能独立证明计算者身份。

先看 infrared.svg，再按步长和组号查 groups.csv。横轴从高波数到低波数，不画谱带宽度。
查 modes.csv 中的组员与三分量。x、y、z 表示沿该振动时整个分子偶极在固定坐标轴上的变化。
导数正负依赖振型相位。各组的平方和可比较，不能用某个分量的正负判断峰方向。
同一振动子空间中正交转动不改变组和。5 cm⁻¹ 只是分组约定，不保证整个子空间都落在一组。

从原件复核
1. geometry.xyz 为松弛末态。job.json 记原子顺序、电子态、CIAAW 2024 简表质量（u）及设置。
   gradients.jsonl 中每个 evaluate 后的 gradient 来自同一次 singlepoint。坐标按 Å，
   梯度按 Eh/bohr，dipole_e_bohr 为 tblite Result.get("dipole") 总偶极，单位 e·bohr。
   先中心，再依次为 0.005、0.010 Å。每套按原子逐个 x、y、z，先正再负。
   dipoles.csv 用一基原子号列示，中心无位移编号。hessian.json 同时保留原始总偶极数组。
2. 每套步长 h 由 Å 除 0.529177210544 换为 bohr。取 D[i,a]=(μ_a(+h_i)−μ_a(−h_i))/(2h)，
   i 为原子笛卡尔分量，a 为分子偶极分量。结果单位 e，见 cartesian.csv。
   另用梯度差求 Hessian，检查并对称化。质量加权后投影去平移及绕质心的整体转动。
   质心与刚体子空间见 hessian.json 的 projection。线性 3N−5，非线性 3N−6。
3. 从各自 stencils 取 mass_normalized_cartesian_modes。每行 C 对应一个振型，C M Cᵀ=I，
   M 为各质量按 xyz 重复的对角阵。dμ/dQ=C D，单位 e/√u。每行三个分量平方和 S 以 e²/u 计。
   infrared.json 的 displacements 只用于动画，最大原子位移缩为 1，不能代入公式。
4. 仅正波数从小到大，以组内首个为起点纳入跨度 ≤ 5 cm⁻¹ 的模式。横坐标取算术平均，
   组和取 ΣS。低频按绝对波数 <100 cm⁻¹ 标记。非正频率仅保留数学导数，无峰组。
   每套各自以最大组和为 100。组和 ≤ 1e−8 e²/u 不归一，此为显示保护，非仪器检出限。
   用同一主振动基分别投影两套 D。若差的 Frobenius 范数超过较小范数的一半，或仅一步
   有超过底限的组，两套均不归一。空值不能读成 0。完整原值和步长检查见 infrared.json。

{chr(10).join(view["warnings"])}
局部谐振、电偶极近似。这里没有计算 km/mol 或实验线形。不能由此证明反应路径、速率或过渡态。
技术出处
https://tblite.readthedocs.io/en/latest/_modules/tblite/interface.html
https://ethz.ch/content/dam/ethz/special-interest/chab/imps/reiher-dam/documents/Publications_PDF/144_Reiher_Chimia_2009_63_270.pdf#page=3
软件引用与许可见 software/、LICENSE 和 NOTICE。
""".encode()


def download(view, record):
    summary = {k: v for k, v in view.items() if k not in ("project_id", "updated_at")}
    files = {
        "infrared.json": encode(summary),
        "geometry.xyz": view["xyz"].encode(),
        "job.json": record.job.encode(),
        "gradients.jsonl": record.log.encode(),
        "hessian.json": record.hessian.encode(),
        "infrared.svg": _figure(view),
        "README.txt": _notes(view),
        **_tables(view, record.log),
    }
    return Response(
        review_zip(files, "xtb-infrared", commit=build_commit(), source_sha256=view["source_sha256"]),
        media_type="application/zip",
        headers={"Content-Disposition": 'attachment; filename="MolWeave-infrared.zip"'},
    )
