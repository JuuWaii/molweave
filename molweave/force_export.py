"""Standalone force evidence. The output never embeds original comments or log text."""

import csv
import io
import math
from hashlib import sha256
from html import escape

from . import __version__, attribution
from .review_archive import build_commit, review_zip
from .storage import encode


def _xyz(data):
    lines = [str(len(data["atoms"]))]
    pbc = "T T T" if data["periodic"] else "F F F"
    lattice = " ".join(str(v) for axis in data["cell"] for v in axis)
    prefix = f'Lattice="{lattice}" ' if lattice else ""
    lines.append(prefix + f'Properties=species:S:1:pos:R:3 pbc="{pbc}"')
    lines.extend(a["element"] + " " + " ".join(map(str, a["xyz"])) for a in data["atoms"])
    return ("\n".join(lines) + "\n").encode("ascii")


def archive(data):
    table = io.StringIO(newline="")
    writer = csv.writer(table)
    writer.writerow(["index", "element", "x", "y", "z", "fx", "fy", "fz", "norm"])
    for atom in data["atoms"]:
        writer.writerow([atom["index"], atom["element"], *atom["xyz"], *atom["force"], atom["norm"]])
    xyz = _xyz(data)
    files = {
        "forces.json": encode(data),
        "forces.csv": table.getvalue().encode("utf-8-sig"),
        "structure.xyz": xyz,
        "forces.svg": _svg(data),
        "view-forces.tcl": _VIEW,
        "README.txt": _guide(data),
    }
    return review_zip(
        files,
        "atomic-forces",
        commit=build_commit(),
        source=data["source"],
        geometry_sha256=sha256(xyz).hexdigest(),
    )


def _guide(data):
    s = data["source"]
    method = f"{s['method']} / {s['basis']}"
    engine = "CP2K" if data["periodic"] else "tblite"
    evidence = (
        "周期晶胞  ·  从输入 &CELL 和 &COORD 复取 Å 数值，按同序读取 ENERGY_FORCE 输出中的原子力。"
        "程序打印精度有限，合力按逐行分量重算，末位可能与日志单独打印的和不同。"
        if data["periodic"]
        else "气相分子  ·  取作业 JSON 中 positions_angstrom。力的每个分量均为原始电子能梯度相应分量的负值，未去掉合力。"
    )
    return f"""MolWeave 机理谱 {__version__}  |  固定几何单点受力
{method}  ·  {engine} {s["version"]}  ·  {s["system_id"]}  ·  {s["run_id"]}
原子数 {len(data["atoms"])}，电荷 {s["charge"]}，多重度 {s["multiplicity"]}。单点能量 {data["energy_eh"]} Eh。
{evidence}

复核
1. 先校对 SHA256SUMS。用 manifest.json 的 source 核对方案、体系、运行号和原件 SHA-256。
   structure_sha256 是原项目的规范 XYZ 摘要。geometry_sha256 是本包 structure.xyz 的摘要。
   另列计算输入、标准输出、结果 JSON 的摘要，xTB 另有原始数值 JSON 的 raw_sha256。
   摘要可核对一致性，不能证明执行身份或输入本身正确。独立复放仍需原项目，包内不含程序日志。
2. 查看 structure.xyz 和 forces.csv。编号从 1 开始，与该次计算输入一一对应。坐标单位 Å。
   周期晶胞按行给出三条晶格矢量，坐标不回卷。XYZ 只给位置，查看器猜测的键需另核。
3. 核对 forces.json。F = −∇E。逐行模为 sqrt(Fx² + Fy² + Fz²)，所有力均为 Eh/bohr。
   max_atoms 列出与最大力模数值相等的全部编号。net_force 是力向量逐轴求和，net_norm 为其模。
   合力接近零仍可能有很大的局域受力。原始数字位数不代表物理精度。
4. forces.svg 为固定视角的正投影，完整包含所有原子，不套用工作台筛选。箭头从原子位置指向
   受力方向，图中长度只表示投影分量。各图箭头同一比例，位置另用 Å 比例，重叠请查其余视角。
   模 < 1e-8 Eh/bohr 或投影短于 3 图形单位时省略箭头。显示门槛不参与统计或收敛判断。
   斜视右轴为 (1,−1,0)/√2，上轴为 (1,1,−2)/√6。三幅正交图的水平向右，竖直向上。

可选 VMD 显示
在独立文件夹解压本包并核对校验值，先审阅 view-forces.tcl。只在已安装的 VMD 新会话中
自行通过 Tk Console 的 Source 菜单加载可信脚本。固定脚本仅读同目录 forces.csv，绘制原子
位置和力。蓝球表示位置，橙箭头长度单位为图中 Å，1.2 Å 对应 max(最大力模, 1e-5) Eh/bohr。
模小于 1e-8 或图中长度小于 0.01 Å 时省略箭头。只画一个输入单元，不猜键，不扩胞。
不需要 VMD 时直接打开 forces.svg。工作台不会执行这个脚本。

{chr(10).join(data["warnings"])}
本包披露该次结构坐标、晶胞（如有）、受力、能量和计算信息，分享前请核对权限。
{attribution.CREDIT}
{attribution.SOURCE}
{attribution.TERMS}
""".encode()


# Identical across all projects. No Tcl source is generated from a name, path,
# symbol or number. The only input is a bounded table, validated before drawing.
_VIEW = rb"""# MolWeave | Manual, graphics-only VMD view. Inspect and verify SHA256SUMS first.
# Coordinates: angstrom. Forces: Eh/bohr. No bonds, trajectory or cell copies.
apply {{folder} {
    set path [file normalize [file join $folder forces.csv]]
    if {[file type $path] ne "file" || [file size $path] > 262144} {error "Invalid forces.csv"}
    set ch [open $path rb]
    set data [read $ch 262145]
    close $ch
    if {[string length $data] > 262144} {error "Oversized force table"}
    set lines [split [string trimright $data "\r\n"] "\n"]
    if {[string trimright [lindex $lines 0] "\r"] ne "\xef\xbb\xbfindex,element,x,y,z,fx,fy,fz,norm"
        || [llength $lines] < 2 || [llength $lines] > 513} {error "Invalid force table"}
    set rows {}
    set reference 1e-5
    foreach line [lrange $lines 1 end] {
        set row [split [string trimright $line "\r"] ","]
        if {[llength $row] != 9 || [lindex $row 0] ne [expr {[llength $rows]+1}]
            || ![regexp {^[A-Z][a-z]?$} [lindex $row 1]]} {error "Invalid atom row"}
        foreach x [lrange $row 2 end] {
            if {![regexp {^-?(0|[1-9][0-9]*)(\.[0-9]+)?([Ee][+-]?[0-9]+)?$} $x]
                || [string length $x] > 32 || abs(double($x)) > 2e10} {error "Invalid number"}
        }
        lassign $row index element x y z fx fy fz norm
        set n [expr {sqrt($fx*$fx+$fy*$fy+$fz*$fz)}]
        if {abs($n-$norm) > 1e-12*max(1.0,$n) || $norm < 0} {error "Invalid force norm"}
        set reference [expr {max($reference,$norm)}]
        lappend rows $row
    }
    set id [mol new]
    mol rename $id "MolWeave single point | Eh/bohr"
    set scale [expr {1.2/$reference}]
    foreach row $rows {
        lassign $row index element x y z fx fy fz norm
        set pos [list $x $y $z]
        graphics $id color blue
        graphics $id sphere $pos radius 0.075 resolution 16
        set length [expr {$scale*$norm}]
        if {$norm < 1e-8 || $length < 0.01} {continue}
        set delta [vecscale $scale [list $fx $fy $fz]]
        set neck [vecadd $pos [vecscale 0.70 $delta]]
        set radius [expr {min(0.025,0.06*$length)}]
        graphics $id color orange
        graphics $id cylinder $pos $neck radius $radius resolution 16
        graphics $id cone $neck [vecadd $pos $delta] radius [expr {2.4*$radius}] resolution 16
    }
    display resetview
}} [file dirname [info script]]
"""


# Screen right and screen up. Both position and force use the same orthogonal projection.
_X, _Y, _Z = (1, 0, 0), (0, 1, 0), (0, 0, 1)
_U = tuple(x / math.sqrt(2) for x in (1, -1, 0))
_V = tuple(x / math.sqrt(6) for x in (1, 1, -2))
_VIEWS = (("XY", _X, _Y), ("XZ", _X, _Z), ("YZ", _Y, _Z), ("斜视", _U, _V))
_INK = "#173448"
_MUTE = "#405e72"
_HI = "#b54516"
_TEAL = "#006d70"


def _label(x, y, text, size=16, color=_INK, bold=False, anchor="start"):
    return (
        f'<text x="{x}" y="{y}" fill="{color}" font-size="{size}" '
        f'font-weight="{700 if bold else 400}" text-anchor="{anchor}">{escape(text)}</text>'
    )


def _project(vector, right, up):
    return tuple(math.fsum(a * b for a, b in zip(vector, axis, strict=True)) for axis in (right, up))


def _arrow(index, x, y, dx, dy, color):
    length = math.hypot(dx, dy)
    size = min(8, length * 0.52)
    tx, ty = x + dx, y + dy
    vx, vy = dx * size / length, dy * size / length
    return (
        f'<g data-arrow="{index}">'
        f'<line x1="{x:.6f}" y1="{y:.6f}" x2="{tx - vx * 0.85:.6f}" y2="{ty - vy * 0.85:.6f}" '
        f'stroke="{color}" stroke-width="2.2"/>'
        f'<polygon fill="{color}" points="{tx:.6f},{ty:.6f} '
        f'{tx - vx - vy * 0.5:.6f},{ty - vy + vx * 0.5:.6f} {tx - vx + vy * 0.5:.6f},{ty - vy - vx * 0.5:.6f}"/></g>'
    )


def _panel(atoms, peak, reference, view, ox, oy):
    name, right, up = view
    positions = [_project(a["xyz"], right, up) for a in atoms]
    limits = [(min(t), max(t)) for t in zip(*positions, strict=True)]
    factor = min(room / max(hi - lo, 1e-9) for room, (lo, hi) in zip((414, 184), limits, strict=True))
    (xc, yc) = ((lo + hi) / 2 for lo, hi in limits)
    dots, arrows = [], []
    featured = None
    for a, (h, v) in zip(atoms, positions, strict=True):
        i = a["index"]
        x, y = 286 + (h - xc) * factor, 189 - (v - yc) * factor
        u, w = _project(a["force"], right, up)
        dx, dy = 54 * u / reference, -54 * w / reference
        top = i == peak
        color = _HI if top else _TEAL
        title = f"{a['element']}{i} · |F| {a['norm']:.7g} Eh/bohr"
        dots.append(
            f'<circle data-atom="{i}" cx="{x:.6f}" cy="{y:.6f}" r="4" fill="{color}" stroke="white"><title>{title}</title></circle>'
        )
        if top:
            featured = (x, y, a["element"] + str(i))
        if a["norm"] >= 1e-8 and math.hypot(dx, dy) >= 3:
            arrows.append(_arrow(i, x, y, dx, dy, color))
    axes = (
        f"→ {name[0]}    ↑ {name[1]}"
        if len(name) == 2 and name.isascii()
        else "→ [1 −1 0]    ↑ [1 1 −2]"
    )
    x, y, symbol = featured
    out = [
        f'<g transform="translate({ox} {oy})">',
        '<rect width="572" height="347" rx="12" fill="#f5f8fa" stroke="#c8d7df"/>',
        _label(19, 28, name, 19, _INK, True),
        _label(82, 28, axes, 15, _MUTE),
        _label(550, 28, f"显示 {len(arrows)} / {len(atoms)} 个箭头", 15, _MUTE, anchor="end"),
        *dots,
        *arrows,
        f'<circle cx="{x:.4f}" cy="{y:.4f}" r="9" fill="none" stroke="{_HI}" stroke-width="2"/>',
        f'<g stroke="#f5f8fa" stroke-width="4" paint-order="stroke">{_label(round(x) + 12, round(y) - 10, symbol, 15, _HI, True)}</g>',
        "</g>",
    ]
    return "".join(out)


def _svg(data):
    s = data["source"]
    atoms = data["atoms"]
    reference = max(1e-5, data["max_force"])
    peak = data["max_atoms"][0]
    medium = "周期晶胞" if data["periodic"] else "气相"
    version = ("CP2K" if data["periodic"] else "tblite") + " " + s["version"]
    out = [
        (
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1220 1170" width="1220" height="1170" '
            'font-family="system-ui, sans-serif" role="img" aria-labelledby="title desc">'
        ),
        '<title id="title">单点受力方向与分量</title>',
        '<desc id="desc">位置和原子力沿同一组轴正投影。CSV 和 JSON 提供完整逐原子数据。</desc>',
        '<rect width="1220" height="1170" fill="white"/>',
        _label(32, 42, "单点受力方向", 28, _INK, True),
        _label(242, 41, f"{medium}   /   {s['method']}   /   {s['basis']}   /   {version}", 18, _MUTE),
        _label(1188, 41, f"{s['system_id']}  ·  {s['run_id']}", 16, _MUTE, anchor="end"),
        _label(
            32,
            79,
            f"最大 |F|  {data['max_force']:.6g} Eh/bohr   ·   共 {len(data['max_atoms'])} 个原子取此值，圈出首个",
            17,
            _HI,
            True,
        ),
        _arrow(0, 837, 72, 54, 0, _TEAL),
        _label(904, 78, f"{reference:.6g} Eh/bohr", 17, _TEAL, True),
    ]
    for i, view in enumerate(_VIEWS):
        out.append(_panel(atoms, peak, reference, view, 32 + (i % 2) * 584, 103 + (i // 2) * 359))
    cols = (35, 321, 573, 822, 1176)
    out.extend(
        [
            _label(34, 839, "按三维力模列出前四项  ·  Eh/bohr", 18, _INK, True),
            _label(1178, 839, f"合力模  {data['net_norm']:.6g} Eh/bohr", 17, _MUTE, anchor="end"),
            '<rect x="32" y="852" width="1156" height="29" fill="#e7eef2"/>',
        ]
    )
    ordered = sorted(atoms, key=lambda a: -a["norm"])[:4]
    rows = [
        [a["element"] + str(a["index"]), *[f"{f:.8g}" for f in (*a["force"], a["norm"])]]
        for a in ordered
    ]
    for j, row in enumerate([["原子", "Fx", "Fy", "Fz", "|F|"], *rows]):
        for i, txt in enumerate(row):
            out.append(
                _label(cols[i], 873 + j * 28, txt, 16, _INK, j == 0 or i == 0, "end" if i else "start")
            )
    out.extend(
        [
            _label(
                32,
                1023,
                "位置按各视角独立适配，箭头共用线性比例，仅代表受力投影。视线平行或点位重叠时请对照其他方向。",
                16,
                _MUTE,
            ),
            _label(
                32,
                1052,
                "力模小于 1e−8 Eh/bohr 或投影短于 3 图形单位时不画箭头。全部数值见 forces.csv。单点力不能预测轨迹或证明几何收敛。",
                16,
                _MUTE,
            ),
            '<path d="M32 1073h1156" stroke="#a4bdcb"/>',
            _label(32, 1103, "计算输出 SHA-256    " + s["output_sha256"], 15, _MUTE),
            _label(
                32,
                1142,
                f"MolWeave 机理谱 {__version__}    ·    {attribution.CREDIT}    ·    {attribution.SOURCE}",
                16,
                _INK,
                True,
            ),
            "</svg>\n",
        ]
    )
    return "".join(out).encode()
