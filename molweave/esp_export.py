"""Share one verified density/potential pair and its grid-edge measurements."""

import csv
import io
import math

from .compute import _esp_worker as worker
from .frontier_export import _zip
from .frontier_records import ESP, describe
from .storage import encode

_GUIDE = """机理谱 · 分子表面静电势
本包包含原子坐标和计算信息，分享前请确认权限。geometry.xyz 为同序 Å 坐标，job.json 固定输入和参数。
PySCF 2.15.0，气相非相对论球谐基，spin=0。RHF/STO-3G 供教学，RKS/PBE0/def2-SVP 采用 3 级积分格点。单线程、内存参数 512 MB、最多 80 轮、conv_tol=1e-10，本机任务限时 300 秒。
电荷、电子数及模型以 job.json 为准。SCF 收敛后用占据数和实系数求 D = C diag(occ) Cᵀ。用 Tr(DS) 核对电子数，S 是同基组重叠矩阵。
将输入除以 bohr_angstrom 得到 bohr。原子包围盒每侧扩 5.5 bohr，每轴含两端共 49 点。原点沿 X 依次试 0、+0.008、−0.008、…、±0.096 bohr，取所有格点的 X 均离各核 X 超过 0.003 bohr 的第一个偏移。两场始终同格。
在每个格点 r 用 GTOval_sph 得到 φ，ρ = φ D φᵀ。V = Σ Zᵢ/|r−Rᵢ| − ∫ρ(r′)/|r−r′| dr′，用三中心库仑积分收缩 D 得到电子项，不把粗网格求和当积分。裸核奇点不采样，不裁切数值。
沿 X、Y、Z 的相邻格边从小下标向大下标，取一端 ρ < 0.001、另一端 ≥ 0.001 的交点。t = (0.001−ρ₀)/(ρ₁−ρ₀)，同一 t 线性内插位置与 V。恰在格点的交点只保留第一次，盒面密度必须低于等值。
方法说明
PySCF cubegen.mep 与 density  https://pyscf.org/_modules/pyscf/tools/cubegen.html
Murray 与 Politzer 的分子表面静电势讨论  https://hrcak.srce.hr/en/38643
VMD 体数据着色与 CUBE 读取  https://www.ks.uiuc.edu/Training/Tutorials/cpmd-vmd.pdf  https://www.ks.uiuc.edu/Research/vmd/plugins/molfile/cubeplugin.html
这些资料说明定义与操作，不代表近期原文核验或期刊分区。
"""
_RESULT = """复核顺序
1. 对照 receipt.json 的运行号与 SHA-256。output.log 保留本轮 SCF 设置、迭代和收敛摘录，末行关联 done.json。摘要可检出文件变动，无法认证外部来源。
2. done.json 的 coefficients 和 fock 均为小端 float64、C 顺序、n×n、base64 编码，n 为 basis_functions。C 的行列分别为 AO 和轨道。密度、电势共用本次 SCF。
3. density.cube 为 ρ（e/bohr³），potential.cube 为 V（Eh/e），CUBE 坐标及步长用 bohr，X 外层、Z 最快。electronic.bin 是相同顺序的小端 float64 电子库仑积分的正值（计算 V 时减去该项）。rinv_checks 记录用 int1e_rinv 另算的扁平格号（0 起）及该项。
4. surface.csv 按 X、Y、Z 格边依序，组内按 i、j、k 字典序。点号从 1 起，格号从 0 起。summary.json 内 points 为 [x,y,z,V]，edges 为 [方向号,i,j,k,t]，方向号 0/1/2 对应 X/Y/Z，minimum_index、maximum_index 从 0 起。并列极值取首点定位。
5. surface.svg 展示从相反方向看的格边交点，点大小仅用于显示。极值标记为穿透投影，前后可能遮挡。若是单锂 +1，另有 surface-wide.svg 采用 ±0.60 Eh/e 复核同号差异。
6. 仅在可信目录完整解压并核读 view.tcl 后，可在 VMD 的 Tk Console 切换到该目录，手动执行 source view.tcl。它会改变 VMD 全局色阶。也可手动将 density.cube 和 potential.cube 依次读入同一分子，选 Isosurface 数据 0、等值 0.001，Volume 数据 1 着色，RWB 范围 −0.05 至 +0.05。检查两个数据集的次序。三角化、插值、光照和色表可能导致外观差别，请用 CSV 复查点值。
"""

# Entirely fixed commands; even paths with Tcl metacharacters remain data.
_VMD = b"""# MolWeave ESP. Run manually after inspecting in a trusted folder.
set mw_dir [file dirname [file normalize [info script]]]
set mw_id [mol new [file join $mw_dir density.cube] type cube waitfor all]
mol addfile [file join $mw_dir potential.cube] type cube waitfor all molid $mw_id
if {[molinfo $mw_id get numvolumedata] != 2} {error "Need density then ESP"}
mol modstyle 0 $mw_id Isosurface 0.001 0 0 0 1 1
mol modcolor 0 $mw_id Volume 1
color scale method RWB
color scale min 0
color scale midpoint 0.5
color scale max 1
mol scaleminmax $mw_id 0 -0.05 0.05
"""


def _color(value, limit):
    weight = min(abs(value) / limit, 1)
    return "#" + "".join(
        f"{round(255 + (x - 255) * weight):02x}"
        for x in ((190, 29, 59) if value < 0 else (29, 87, 199))
    )


def _chart(v, limit):
    """Two depth-sorted orthographic views, both with the same spatial and potential scale."""
    points = v["points"]
    low, high = v["minimum_index"], v["maximum_index"]
    xs, ys, _, _ = zip(*points, strict=True)
    x0, y0 = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
    scale = 338 / max(max(xs) - min(xs), max(ys) - min(ys))
    step = v["grid"]["step_angstrom"]
    # Projected grids can be rectangular. Cover the half-diagonal so the
    # viewer does not mistake the gaps between sample markers for holes.
    radius = max(2, min(12, scale * math.hypot(*step[:2]) / 2 + 0.45))
    out = [
        '<svg xmlns="http://www.w3.org/2000/svg" width="1040" height="664" viewBox="0 0 1040 664" font-family="sans-serif" fill="#17283b" font-size="17">',
        "<title>分子表面静电势 · ρ = 0.001 e/bohr³</title>",
        '<defs><linearGradient id="scale"><stop stop-color="#be1d3b"/><stop offset=".5" stop-color="#fff"/><stop offset="1" stop-color="#1d57c7"/></linearGradient></defs>',
        '<rect width="1040" height="664" fill="#f1f5fa"/>',
        '<text x="30" y="40" font-size="26" font-weight="bold">分子表面静电势　ρ = 0.001 e/bohr³</text>',
        f'<text x="30" y="73">{v["method"]}/{v["basis"]} · 气相 · 电荷 {v["charge"]:+d} · {len(points)} 个格边交点 · 49³</text>',
        f'<text x="1010" y="40" text-anchor="end">MolWeave · {v["run_id"]}</text>',
        '<rect x="632" y="59" width="378" height="13" fill="url(#scale)" stroke="#c0c8d2"/>',
        f'<text x="632" y="96">−{limit:.2f}</text><text x="821" y="96" text-anchor="middle">0 Eh/e</text><text x="1010" y="96" text-anchor="end">+{limit:.2f}</text>',
    ]
    for sign, cx in ((1, 266), (-1, 774)):

        def xy(i, center=cx, direction=sign):
            x, y, _, _ = points[i]
            return center + direction * (x - x0) * scale, 307 - (y - y0) * scale

        out.append(f'<rect x="{cx - 236}" y="112" width="472" height="392" rx="12" fill="#243649"/>')
        for i in sorted(range(len(points)), key=lambda j, direction=sign: direction * points[j][2]):
            x, y = xy(i)
            out.append(
                f'<circle cx="{x:.2f}" cy="{y:.2f}" r="{radius:.2f}" fill="{_color(points[i][3], limit)}"/>'
            )
        for i, label in ((low, "低"), (high, "高")):
            x, y = xy(i)
            out.append(
                f'<circle cx="{x:.2f}" cy="{y:.2f}" r="11" fill="#ffef9b" stroke="#14212d"/><text x="{x:.2f}" y="{y + 5:.2f}" font-size="14" text-anchor="middle">{label}</text>'
            )
        direction = "+Z　+X" if sign == 1 else "−Z　−X"
        out.append(f'<text x="{cx}" y="530" text-anchor="middle">视点 {direction} 向右　+Y 向上</text>')
    for i, label, y in ((low, "采样最低", 567), (high, "采样最高", 596)):
        coords = ", ".join(f"{x:.5f}" for x in points[i][:3])
        out.append(
            f'<text x="30" y="{y}">{label}　#{i + 1}　{points[i][3]:+.7f} Eh/e　({coords}) Å</text>'
        )
    clipped = sum(abs(p[3]) > limit for p in points)
    out.append(
        f'<text x="30" y="637">红负 · 蓝正　{clipped} 点超色阶，仅颜色饱和。极值为投影标记，可能重叠。核对原值请查 surface.csv。</text></svg>'
    )
    return "\n".join(out).encode()


def _readings(v):
    text = [
        f"采样范围 {v['minimum_au']:+.8g} 至 {v['maximum_au']:+.8g} Eh/e，低于色阶 {v['below_scale']} 点，高于色阶 {v['above_scale']} 点。"
    ]
    for key, label in (("minimum_index", "最低"), ("maximum_index", "最高")):
        i = v[key]
        pos = v["points"][i][:3]
        nearest = min(v["atoms"], key=lambda a: math.dist(pos, a["xyz_angstrom"]))
        text.append(
            f"{label}采样点 #{i + 1} 的最近核为 {nearest['element']}{nearest['index']}，距离 {math.dist(pos, nearest['xyz_angstrom']):.4f} Å。最近核仅供定位。"
        )
    return [*text, *v["warnings"], *ESP.limitations]


def files(v, originals):
    out = io.StringIO(newline="")
    writer = csv.writer(out)
    writer.writerow(["point_1", "x_A", "y_A", "z_A", "V_Eh_per_e", "edge", "i_0", "j_0", "k_0", "t"])
    for i, (point, edge) in enumerate(zip(v["points"], v["edges"], strict=True), 1):
        writer.writerow([i, *point, "XYZ"[edge[0]], *edge[1:]])
    return {
        **originals,
        "README.txt": (_GUIDE + _RESULT + "\n".join(_readings(v)) + "\n").encode(),
        "summary.json": encode(v),
        "surface.csv": out.getvalue().encode("utf-8-sig"),
        "view.tcl": _VMD,
        "surface.svg": _chart(v, worker.LIMIT),
        **({"surface-wide.svg": _chart(v, 0.60)} if v["charge"] else {}),
    }


def inputs(data):
    view = describe(data, ESP)
    return _zip(
        "esp-inputs",
        view,
        {
            "geometry.xyz": view["xyz"].encode(),
            "job.json": worker.encode(data),
            "README.txt": (
                "仅含输入，尚未运行。\n" + _GUIDE + "\n".join(ESP.limitations) + "\n"
            ).encode(),
        },
    )


def archive(v, originals):
    return _zip("esp", v, files(v, originals))


def section(doc, runs):
    for v in runs:
        root = f"esp/{v['run_id']}/"
        doc.line(f"分子表面静电势 · {v['run_id']} · {v['created_at']}", "h3")
        doc.line(
            f"{v['method']}/{v['basis']} · 气相 {v['reference']} · 电荷 {v['charge']:+d} · 单重态 · PySCF {v['pyscf_version']} · {v['iterations']} 轮自洽 · 总能量 {v['energy_hartree']:.12g} Eh · Tr(DS) = {v['trace_ds']:.9g}。"
        )
        doc.figure(
            {
                "path": root + "surface.svg",
                "title": "同一自洽密度的表面静电势",
                "caption": "ρ = 0.001 e/bohr³ 格边交点。相反视角投影，前后可能重叠。",
                "analysis": _readings(v)[0],
            }
        )
        doc.items(_readings(v)[1:])
        links = [
            ("surface.csv", "交点与势值"),
            ("density.cube", "电子密度"),
            ("potential.cube", "静电势"),
            ("summary.json", "数值与方法"),
            ("README.txt", "核对方法与 VMD"),
            ("receipt.json", "原件摘要"),
        ]
        if v["charge"]:
            links.append(("surface-wide.svg", "同号细节 · ±0.60 Eh/e"))
        doc.links([(root + k, title) for k, title in links])
