"""A coordinate-bearing handoff rebuilt from the verified Li⁺ basis result only."""

from fastapi.responses import Response

from . import __version__, storage
from ._report_zip import require
from .li_basis_export import _csv
from .review_archive import build_commit, review_zip

PLANES = ("xy", "xz", "yz")

# Only exact bytes of the reconstructed geometry (hex) and verified integers enter Tcl.
_VMD = """# MolWeave - inspect in a trusted folder, then source view.tcl in an empty VMD session.
apply {{} {
    if {[llength [molinfo list]]} {error "Use a new, empty VMD session"}
    set xyz [file normalize [file join [file dirname [info script]] geometry.xyz]]
    if {![file isfile $xyz] || [file type $xyz] ne "file"} {error "Missing geometry.xyz"}
    set ch [open $xyz rb]
    binary scan [read $ch @LIMIT@] H* bytes
    close $ch
    if {![info exists bytes] || $bytes ne "@HEX@"} {error "Geometry mismatch"}
    set m [mol new $xyz type xyz waitfor all autobonds off]
    if {[molinfo $m get numatoms] != @N@} {error "Atom count mismatch"}
    mol modselect 0 $m all
    mol modstyle 0 $m VDW 0.20 20
    mol modcolor 0 $m ColorID 2
    set rep 0
    foreach {idx color} {@LI@ 0 @O@ 1} {
        incr rep
        mol addrep $m
        mol modselect $rep $m "index $idx"
        mol modstyle $rep $m VDW 0.33 24
        mol modcolor $rep $m ColorID $color
    }
    mol rename $m {MolWeave Li and O - highlighted sites only}
    puts "Li index @LI@ / O index @O@ : [measure bond {@LI@ @O@} molid $m] Angstrom"
}}
"""


def _vmd(xyz, n, li, oxygen):
    return (
        _VMD.replace("@LIMIT@", str(len(xyz) + 1))
        .replace("@HEX@", xyz.hex())
        .replace("@N@", str(n))
        .replace("@LI@", str(li - 1))
        .replace("@O@", str(oxygen - 1))
    ).encode("ascii")


def _rows(value, selected):
    atoms = value["atoms"]
    li = value["lithium"]
    for pair in value["distances"]:
        oxygen = pair["oxygen"]
        row = {
            "lithium": li,
            "oxygen": oxygen,
            "li_vmd_index": li - 1,
            "o_vmd_index": oxygen - 1,
            "selected": oxygen == selected,
            "distance_angstrom": pair["distance_angstrom"],
        }
        for key, index in (("li", li), ("o", oxygen)):
            for axis in "xyz":
                row[f"{key}_{axis}_angstrom"] = atoms[index - 1][axis]
        yield row


_COLORS = {"Li": "#075c9e", "O": "#ad3826", "H": "#e6edf4", "C": "#465768"}


def projection_scale(atoms, plane):
    return min(
        limit / max(max(p[k] for p in atoms) - min(p[k] for p in atoms), 1)
        for k, limit in zip(plane, (516, 416), strict=True)
    )


def legend(atoms, x, y):
    for element, color in _COLORS.items():
        count = sum(p["element"] == element for p in atoms)
        if count:
            yield f'<circle cx="{x}" cy="{y}" r="8" fill="{color}" stroke="#5c7286"/>'
            yield f'<text x="{x + 15}" y="{y + 6}" font-size="16">{element} × {count}</text>'
            x += 98


def draw_sites(atoms, plane, li, oxygen, scale):
    """Orthographic projection, centered without changing the supplied scale or orientation."""
    a, b = plane
    blue, red = _COLORS["Li"], _COLORS["O"]
    x0, x1 = min(p[a] for p in atoms), max(p[a] for p in atoms)
    y0, y1 = min(p[b] for p in atoms), max(p[b] for p in atoms)
    xy = {
        p["index"]: (348 + scale * (p[a] - (x0 + x1) * 0.5), 344 - scale * (p[b] - (y0 + y1) * 0.5))
        for p in atoms
    }
    x, y = xy[li]
    u, v = xy[oxygen]
    parts = [
        f'<line x1="{x:.4f}" y1="{y:.4f}" x2="{u:.4f}" y2="{v:.4f}" stroke="#37506c" stroke-width="2" stroke-dasharray="7 5"/>',
    ]
    for p in atoms:
        i = p["index"]
        px, py = xy[i]
        e = p["element"]
        color = _COLORS[e]
        parts.append(
            f'<circle cx="{px:.4f}" cy="{py:.4f}" r="8" fill="{color}" stroke="#5c7286"><title>{e}{i}</title></circle>'
        )
    for i, radius, colour, left in ((li, 18, blue, x <= u), (oxygen, 12, red, x > u)):
        px, py = xy[i]
        # Labels point away from one another even when the projected sites coincide.
        align, dx = ("end", -23) if left else ("start", 23)
        label = atoms[i - 1]["element"] + str(i)
        parts.extend(
            [
                f'<circle cx="{px:.4f}" cy="{py:.4f}" r="{radius}" fill="none" stroke="{colour}" stroke-width="3"/>',
                f'<text x="{px + dx:.3f}" y="{py + 6:.3f}" font-size="17" font-weight="bold" text-anchor="{align}" fill="{colour}" stroke="white" stroke-width="4" paint-order="stroke">{label}</text>',
            ]
        )
    return parts


def _projection(value, pair, plane):
    """Orthographic Å scale. Selected sites are painted last with different ring radii."""
    a, b = plane
    atoms = value["atoms"]
    li, oxygen = pair["lithium"], pair["oxygen"]
    distance = pair["distance_angstrom"]
    blue, red = _COLORS["Li"], _COLORS["O"]
    parts = [
        '<svg xmlns="http://www.w3.org/2000/svg" width="1120" height="702" viewBox="0 0 1120 702" role="img" aria-labelledby="title desc">',
        f'<title id="title">Li{li} 到 O{oxygen} · {plane.upper()} 正交投影</title>',
        f'<desc id="desc">三维距离 {distance} Å。蓝色外圈为锂，红色内圈为氧。虚线仅标测距，不表示成键。</desc>',
        '<rect width="1120" height="702" fill="white"/><g font-family="sans-serif" fill="#172e43">',
        f'<text x="38" y="48" font-size="27" font-weight="bold">单锂换基组复核　·　Li{li} 与 O{oxygen}</text>',
        f'<text x="38" y="81" font-size="17">{plane.upper()} 正交投影　横向 +{a.upper()} →　纵向 +{b.upper()} ↑　标记按原子行号（从 1 起）</text>',
        '<rect x="30" y="100" width="640" height="492" rx="14" fill="#f2f6fa"/>',
    ]
    parts.extend(legend(atoms, 705, 44))
    parts.extend(draw_sites(atoms, plane, li, oxygen, projection_scale(atoms, plane)))
    parts.extend(
        [
            '<text x="703" y="130" font-size="18">三维直线距离</text>',
            f'<text x="703" y="172" font-size="31" font-weight="bold">{distance:.8f} Å</text>',
            '<text x="703" y="213" font-size="16">原始坐标（X, Y, Z）/ Å</text>',
        ]
    )
    for i, top, colour in ((li, 247, blue), (oxygen, 306, red)):
        p = atoms[i - 1]
        coord = "  ".join(f"{p[k]:.6f}" for k in "xyz")
        parts.append(
            f'<text x="703" y="{top}" font-size="17" fill="{colour}">{p["element"]}{i}　·　VMD index {i - 1}</text>'
        )
        parts.append(
            f'<text x="703" y="{top + 23}" font-size="14" font-family="monospace" xml:space="preserve">{coord}</text>'
        )
    parts.append('<text x="703" y="388" font-size="17">整簇反平衡相互作用能 / kJ·mol⁻¹</text>')
    for top, key, label in (
        (425, "svp", "PBE0 / def2-SVP"),
        (459, "tzvp", "PBE0 / def2-TZVP"),
        (493, "delta", "TZVP − SVP"),
    ):
        energy = value["result"][key + "_cp_kj_mol"]
        parts.append(
            f'<text x="703" y="{top}" font-size="17">{label}</text><text x="1080" y="{top}" text-anchor="end" font-size="17">{energy:+.5f}</text>'
        )
    parts.extend(
        [
            '<text x="703" y="547" font-size="16">气相固定构型，能量属于整个配体与 Li⁺。</text>',
            '<text x="703" y="578" font-size="16">投影可重叠，虚线仅作测距，不能判定成键。</text>',
            f'<text x="36" y="626" font-size="15">原包 SHA-256　{value["sha256"]}</text>',
            f'<text x="36" y="657" font-size="15">MolWeave 机理谱 {__version__} · MolWeave contributors · github.com/JuuWaii/molweave</text>',
            '<text x="36" y="683" font-size="14">包内记录核对，未重跑 SCF。图中数值经舍入，原值见 review.json 和 distances.csv。</text>',
            "</g></svg>",
        ]
    )
    return "\n".join(parts).encode()


def _guide(value, pair, plane):
    return f"""机理谱 {__version__} · 单锂换基组复核
本包含固定构型的全部原子坐标。收件人另行确认导出后生成，转交前请确认分享权限。请另存原始结果 ZIP。
原包版本 {value["package_version"]}，计算记录版本 {value["result"]["producer_version"]}。
原包 SHA-256　{value["sha256"]}
独立摘要　{"与核对者另填的值一致，仍须确认摘要来源。" if value["compared"] else "未提供，未做独立比对。"}
review.json 内 hashes 对应原包各成员，SHA256SUMS 对应本次导出。原项目 XYZ 文本与项目环境未随原包提供，无法凭包内自述认证。

读图与交接
projection.svg 为 {plane.upper()} 正交投影。选中 Li{pair["lithium"]} 和 O{pair["oxygen"]}，三维距离 {pair["distance_angstrom"]} Å。
geometry.xyz 保留原计算坐标和行序。distances.csv 为 Li 到全部 O 的三维欧氏距离，按原精度升序，同距按氧原号。
界面及 XYZ 原子号从 1 起，VMD index 从 0 起。选中 Li index {pair["li_vmd_index"]}，O index {pair["o_vmd_index"]}。
如需在 VMD 查看，先核验来源、检查脚本并解压到可信空目录。新开空的 VMD，在 Tk Console 切到该目录，手动输入 source view.tcl。
脚本只载入同目录的 geometry.xyz，关闭自动猜键，突出两点并测距。VMD 读入或显示的精度可能不同，核对原数值请用 CSV。
VMD 原子选择 https://www.ks.uiuc.edu/Research/vmd/current/ug/node90.html

数值依据
气相固定几何 RKS PBE0，积分网格 3。points.csv 为两档基组各五点。A 为 Li⁺，B 为其余中性配体。ghost 保留对方基函数。
各档 raw = E(AB) − E(A) − E(B)，CP = E(AB) − E(A_ghost_B) − E(B_ghost_A)，BSSE 校正量 = CP − raw。
comparison.csv 按未舍入 Eh 分别重算后换算，末行各量取 TZVP 减 SVP。负相互作用能表示相对本档冻结片段降低。
{chr(10).join(value["warnings"] + list(value["result"]["limitations"]))}
方法依据 https://doi.org/10.1039/B508541A 和 https://doi.org/10.1080/00268977000101561
""".encode()


def archive(value, files, oxygen, plane):
    require(
        plane in PLANES and any(p["oxygen"] == oxygen for p in value["distances"]),
        "所选编号须为这份原包中的氧原子，请重新核对。",
    )
    rows = list(_rows(value, oxygen))
    selected = next(row for row in rows if row["selected"])
    xyz = files["geometry.xyz"]
    report = dict(
        value,
        selection=dict(selected, projection=plane),
        units={"geometry": "angstrom", "energy": "Eh", "interaction": "kJ/mol"},
        coordinate_export_confirmed=True,
    )
    body = review_zip(
        {
            "geometry.xyz": xyz,
            "distances.csv": _csv(tuple(rows[0]), rows),
            "comparison.csv": files["comparison.csv"],
            "points.csv": files["points.csv"],
            "projection.svg": _projection(value, selected, plane),
            "review.json": storage.encode(report),
            "view.tcl": _vmd(xyz, len(value["atoms"]), value["lithium"], oxygen),
            "README.txt": _guide(value, selected, plane),
        },
        "li-basis-review",
        commit=build_commit(),
        source_zip_sha256=value["sha256"],
        geometry_sha256=value["hashes"]["geometry.xyz"],
    )
    return Response(
        body,
        media_type="application/zip",
        headers={"Content-Disposition": 'attachment; filename="MolWeave-li-basis-review.zip"'},
    )
