"""Public artifacts assembled only from fixed inputs or replayed frontier runs."""

import csv
import io
import math

from fastapi.responses import Response

from .compute import _frontier_worker as worker
from .frontier_records import LIMITATIONS, describe
from .review_archive import build_commit, review_zip
from .storage import encode

_GUIDE = """机理谱 · 前线轨道对照
job.json 是本次求解器输入，geometry.xyz 是同序坐标（Å）。source_sha256 对应原输入文本，geometry_sha256 对应此 XYZ。不要分享敏感结构。
按原子顺序建立 PySCF 2.15.0 非相对论气相分子，球谐基函数，自旋参数 spin=0。用 job.json 的电荷、基组及 RHF 或 RKS/PBE0，PBE0 用 3 级积分格点。
单线程，PySCF 内存参数 512 MB，80 轮，conv_tol=1e-10，限时 300 秒。每个方向 49 个点，含边界，原子包围盒每侧再扩 4 bohr。
"""
_RESULT = """本包来自同一次已收敛的 SCF。levels.csv 按 1 起轨道号列全部能级，空文件名表示未采样该轨道。能差为最低空轨道能减最高占据轨道能。
done.json 含轨道能、占据数、基函数壳层和矩阵。coefficients（行是 AO，列是轨道）和 fock 均为 n×n、小端 float64、C 顺序的 base64，n 见 job.json 的 basis_functions。
在同一坐标系用 GTOval_sph 按 CUBE 头的 bohr 原点和步长求值，沿 X 外、Y 中、Z 最快，乘对应系数列，可逐点核对。无需第二次 SCF。CUBE 均是有符号振幅，单位 bohr⁻³ᐟ²。
output.log 是 PySCF 关键设置、迭代和收敛行摘录，末行是结果摘要。receipt.json 绑定运行号与原件 SHA-256。校验能检出不一致，不能鉴定外部文件的来源。
frontier.svg 是同一 XY 层的 HOMO、LUMO 振幅，选取两条轨道各层振幅平方和乘积最大的层。与工作台自选截面可不同。两图以该层共同的最大绝对值为色阶上限，按振幅绝对值开平方着色。正橙负蓝，白色为零。正负可整体互换。圆圈投影可能重叠，密集位置省略编号，原子序见 geometry.xyz。
在可信目录完整解压后检查 view.vmd。可在 VMD 的 Tk Console 切到本目录，手动执行 source view.vmd。脚本依次载入两个独立分子，只先显示 HOMO，切换显示 LUMO 前先隐藏 HOMO。
也可直接打开各 CUBE，选 Isosurface，对同条轨道成对查看 +0.04 与 −0.04（正红负蓝）。若看不到，检查 min/max 并对照调低两个等值面的绝对值。切勿自动执行来历不明的脚本。
"""

_VMD = b"""# MolWeave: run manually in a trusted extracted folder. No interpolation.
foreach mw_file {homo.cube lumo.cube} {
    set mw_id [mol new $mw_file type cube waitfor all]
    mol modstyle 0 $mw_id CPK 0.5 0.12 16 12
    foreach mw_iso {0.04 -0.04} mw_color {1 0} {
        mol representation Isosurface $mw_iso 0 0 0 1 1
        mol color ColorID $mw_color
        mol selection all
        mol material Transparent
        mol addrep $mw_id
    }
}
mol off $mw_id
display resetview
"""


def _color(value, peak):
    """Same two ramps as the workbench with a shared, symmetric scale."""
    middle, end = ((100, 174, 230), (14, 60, 136)) if value < 0 else ((253, 171, 83), (174, 48, 12))
    t = 2 * math.sqrt(abs(value) / peak)
    left, right, f = ((255, 255, 255), middle, t) if t < 1 else (middle, end, t - 1)
    return "".join(f"{int(x + (y - x) * f + 0.5):02x}" for x, y in zip(left, right, strict=True))


def _markers(atoms, x0, y0, left, top, scale, dx, dy, z, dz):
    points = []
    for atom in atoms:
        x, y, az = atom["xyz_angstrom"]
        px = left + (x - x0 + dx * 0.5) * scale
        py = top + (y0 + (worker.SIZE - 0.5) * dy - y) * scale
        points.append((px, py, az - z, f"{atom['element']}{atom['index']}"))
    for x, y, offset, name in sorted(points, key=lambda t: -abs(t[2])):
        dash = ' stroke-dasharray="3 2"' if abs(offset) > dz * 0.5 else ""
        yield (
            f'<circle cx="{x}" cy="{y}" r="4" fill="none" stroke="#172a38" stroke-width="1.25"{dash}>'
            f"<title>{name} · ΔZ = {offset:+.6f} Å</title></circle>"
        )
        if all(name == other or math.hypot(x - u, y - v) >= 40 for u, v, _, other in points):
            yield (
                f'<text x="{x}" y="{y - 8}" font-size="12" stroke="white" stroke-width="2.5" '
                f'paint-order="stroke">{name}</text>'
            )


def _chart(v, originals):
    import numpy as np

    n = worker.SIZE
    a, b = [
        np.fromstring(originals[name].split(b"\n", v["atom_count"] + 6)[-1], sep=" ").reshape(n, n, n)
        for name in ("homo.cube", "lumo.cube")
    ]
    k = int(np.argmax(np.sum(a * a, axis=(0, 1)) * np.sum(b * b, axis=(0, 1))))
    peak = max(float(np.max(abs(field[:, :, k]))) for field in (a, b))
    grid = v["grid"]
    dx, dy, dz = grid["step_angstrom"]
    x0, y0, z0 = grid["origin_angstrom"]
    scale = 365 / (n * max(dx, dy))
    z = z0 + k * dz
    parts = [
        '<svg xmlns="http://www.w3.org/2000/svg" width="900" height="578" viewBox="0 0 900 578" font-family="sans-serif" fill="#152f40" text-anchor="middle">',
        '<rect width="900" height="578" fill="#f5f8fa"/>',
        f'<text x="450" y="32" font-size="20">{v["reference"]} · {v["method"]}/{v["basis"]}　Z = {z:.6f} Å　层 {k + 1}/49　间隔 {v["gap_ev"]:.5f} eV</text>',
    ]
    for label, field, cx in (("HOMO", a, 230), ("LUMO", b, 670)):
        index = v[label.lower()]
        energy = v["levels"][index - 1]["energy_eh"]
        left = cx - n * dx * scale / 2
        top = 263 - n * dy * scale / 2
        parts.append(f'<text x="{cx}" y="63" font-size="17">{label} #{index}　{energy:.8f} Eh</text>')
        parts.append(
            f'<g transform="translate({left} {top}) scale({dx * scale} {dy * scale})" shape-rendering="crispEdges">'
        )
        bins = {}
        for i, row in enumerate(field[:, :, k]):
            for j, value in enumerate(row):
                color = _color(float(value), peak)
                bins.setdefault(color, []).append(f"M{i} {n - 1 - j}h1v1h-1z")
        for color, paths in sorted(bins.items()):
            parts.append(f'<path fill="#{color}" d="{"".join(paths)}"/>')
        parts.append("</g>")
        parts.extend(_markers(v["atoms"], x0, y0, left, top, scale, dx, dy, z, dz))
        parts.append(
            f'<text x="{cx}" y="472" font-size="13">X → {x0:.3f} … {x0 + (n - 1) * dx:.3f} Å　Y ↑ {y0:.3f} … {y0 + (n - 1) * dy:.3f} Å</text>'
        )
    parts += [
        f'<text x="450" y="503">振幅 bohr⁻³ᐟ²　<tspan fill="#0e3c88">蓝 −{peak:.5g}</tspan>　白 0　<tspan fill="#ae300c">橙 +{peak:.5g}</tspan>　圆圈为原子投影，虚圈距截面超过半层</text>',
        '<text x="450" y="531">共用平方根色阶。正负代表相位，可整体翻转。轨道能差不能直接当作吸收能或实验带隙。</text>',
        f'<text x="450" y="558" font-size="13">MolWeave 机理谱 {v["producer_version"]} · MolWeave contributors · github.com/JuuWaii/molweave · {v["run_id"]}</text></svg>',
    ]
    return "\n".join(parts).encode()


def files(v, originals):
    csv_out = io.StringIO(newline="")
    table = csv.writer(csv_out)
    table.writerow(
        (
            "index",
            "label",
            "occupation",
            "energy_Eh",
            "energy_eV",
            "cube",
            "min_bohr^(-3/2)",
            "max_bohr^(-3/2)",
            "sha256",
        )
    )
    fields = {r["index"]: r for r in v["orbitals"]}
    labels = {i: name for i, _, name in worker.indices(v)}
    for row in v["levels"]:
        i = row["index"]
        meta = fields.get(i, {})
        table.writerow(
            (
                i,
                meta.get("label", ""),
                row["occupation"],
                row["energy_eh"],
                row["energy_ev"],
                labels.get(i, ""),
                meta.get("min", ""),
                meta.get("max", ""),
                meta.get("cube_sha256", ""),
            )
        )
    return {
        **originals,
        "README.txt": (_GUIDE + _RESULT + "\n".join([*LIMITATIONS, *v["warnings"]]) + "\n").encode(),
        "levels.csv": csv_out.getvalue().encode("utf-8-sig"),
        "summary.json": encode(v),
        "view.vmd": _VMD,
        "frontier.svg": _chart(v, originals),
    }


def _zip(name, v, contents):
    body = review_zip(
        contents,
        name,
        commit=build_commit(),
        plan_id=v["plan_id"],
        run_id=v.get("run_id"),
        geometry_sha256=v["geometry_sha256"],
        input_sha256=v["input_sha256"],
    )
    return Response(
        body,
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="MolWeave-{name}.zip"'},
    )


def inputs(data):
    view = describe(data)
    return _zip(
        "frontier-inputs",
        view,
        {
            "geometry.xyz": view["xyz"].encode(),
            "job.json": worker.encode(data),
            "README.txt": (_GUIDE + "仅含输入，尚未运行。\n" + "\n".join(LIMITATIONS) + "\n").encode(),
        },
    )


def archive(v, originals):
    return _zip("frontier", v, files(v, originals))


def section(doc, runs):
    for v in runs:
        root = f"frontier/{v['run_id']}/"
        doc.line(f"前线轨道对照 · {v['run_id']} · {v['created_at']}", "h3")
        doc.line(
            f"{v['method']}/{v['basis']} · 气相 {v['reference']}，电荷 {v['charge']:+d}，单重态。PySCF {v['pyscf_version']} · {v['cycles']} 轮自洽 · 总能量 {v['total_energy_eh']:.12g} Eh。"
        )
        doc.table(
            ["轨道", "编号", "占据数", "能量 / Eh", "能量 / eV"],
            [
                [
                    o["label"],
                    o["index"],
                    o["occupation"],
                    f"{o['energy_eh']:.9g}",
                    f"{o['energy_ev']:.9g}",
                ]
                for o in v["orbitals"]
            ],
            readings=True,
        )
        doc.figure(
            {
                "path": root + "frontier.svg",
                "title": "同一 SCF 的 HOMO 和 LUMO",
                "caption": "共用 XY 层和色阶，蓝负橙正，白色为零。",
                "analysis": f"LUMO 减 HOMO 为 {v['gap_eh']:.8g} Eh（{v['gap_ev']:.8g} eV）。请核对基组与盒面截断。",
            }
        )
        doc.items([*v["warnings"], *LIMITATIONS])
        doc.links(
            [
                (root + k, title)
                for k, title in (
                    ("levels.csv", "全部能级"),
                    ("homo.cube", "HOMO"),
                    ("lumo.cube", "LUMO"),
                    ("geometry.xyz", "共同构型"),
                    ("README.txt", "复核与 VMD 说明"),
                    ("receipt.json", "原件摘要"),
                )
            ]
        )
