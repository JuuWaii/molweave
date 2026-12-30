"""Export the reviewed pair, with an identical scale and screen axes for both panels."""

from fastapi.responses import Response

from . import __version__, storage
from ._report_zip import require
from .li_basis_export import _csv
from .li_basis_review import PLANES, draw_sites, legend, projection_scale
from .review_archive import build_commit, review_zip

_LABELS = {
    "same_file": "重复原件",
    "same_coordinates": "同一坐标",
    "same_distances": "同号间距一致",
    "different": "同号间距有变化",
}


def _energy_table(pair, a, b):
    fields = ("reading", "cp_eh", "raw_eh", "bsse_eh", "cp_kj_mol", "raw_kj_mol", "bsse_kj_mol")
    rows = []
    for letter, side in (("A", a), ("B", b)):
        rows.extend(
            dict(level, reading=f"{letter}_{level['basis']}") for level in side["result"]["levels"]
        )
    for key, name in (
        ("svp", "B_minus_A_SVP"),
        ("tzvp", "B_minus_A_TZVP"),
        ("a_delta", "A_TZVP_minus_SVP"),
        ("b_delta", "B_TZVP_minus_SVP"),
        ("contrast", "B_minus_A_TZVP_minus_B_minus_A_SVP"),
    ):
        rows.append(dict(pair[key], reading=name))
    return _csv(fields, rows)


def _signed(v):
    return f"{v:+.6g}" if v else "0"


def _svg(pair, a, b, selected, plane):
    li, oxygen = pair["lithium"], selected["oxygen"]
    scale = min(projection_scale(v["atoms"], plane) for v in (a, b))
    status = _LABELS[pair["geometry_status"]]
    parts = [
        '<svg xmlns="http://www.w3.org/2000/svg" width="1400" height="974" viewBox="0 0 1400 974" role="img" aria-labelledby="title desc">',
        f'<title id="title">单锂换基组对照 · Li{li} 与 O{oxygen} · {status}</title>',
        f'<desc id="desc">两侧同向等比例投影，三维距离 B 减 A 为 {selected["delta_angstrom"]} Å。虚线只标测距。</desc>',
        '<rect width="1400" height="974" fill="white"/><g font-family="sans-serif" fill="#172e43">',
        f'<text x="42" y="50" font-size="30" font-weight="bold">Li{li} 与 O{oxygen}　·　{status}</text>',
        f'<text x="1356" y="49" text-anchor="end" font-size="22">{plane.upper()} 投影　+{plane[0].upper()} →　+{plane[1].upper()} ↑　同尺度，分别居中，未叠合</text>',
    ]
    for offset, label, side in ((0, "A", a), (700, "B", b)):
        distance = selected[label.lower() + "_angstrom"]
        parts.extend(
            [
                f'<g transform="translate({offset} 6)">',
                '<rect x="30" y="74" width="640" height="486" rx="14" fill="#f2f6fa"/>',
                f'<text x="52" y="111" font-size="22" font-weight="bold">{label}　Li–O 三维距离　{distance:.8f} Å</text>',
                '<g transform="translate(0 -3)">',
                *draw_sites(side["atoms"], plane, li, oxygen, scale),
                "</g></g>",
            ]
        )
    parts.append(
        f'<text x="42" y="602" font-size="21">三维距离 B − A　{_signed(selected["delta_angstrom"])} Å　·　原子序从 1 起。虚线只标测距，图中重叠不代表空间重合。</text>'
    )
    parts.extend(legend(a["atoms"], 980, 595))
    parts.append('<rect x="30" y="623" width="1340" height="187" fill="#f0f7f6" rx="12"/>')
    for x, text in ((50, "整簇 CP / kJ·mol⁻¹"), (624, "A"), (944, "B"), (1340, "B − A")):
        anchor = "start" if x == 50 else "end"
        parts.append(
            f'<text x="{x}" y="656" text-anchor="{anchor}" font-size="21" font-weight="bold">{text}</text>'
        )
    for i, (tag, line, a_val, b_val) in enumerate(
        (
            ("PBE0 / def2-SVP", "svp", a["result"]["levels"][0], b["result"]["levels"][0]),
            ("PBE0 / def2-TZVP", "tzvp", a["result"]["levels"][1], b["result"]["levels"][1]),
            ("TZVP − SVP", "contrast", pair["a_delta"], pair["b_delta"]),
        )
    ):
        y = 696 + 42 * i
        parts.append(f'<text x="50" y="{y}" font-size="22">{tag}</text>')
        for x, row in ((624, a_val), (944, b_val), (1340, pair[line])):
            fill = "#075c9e" if x == 1340 else "#172e43"
            parts.append(
                f'<text x="{x}" y="{y}" text-anchor="end" font-size="22" fill="{fill}">{_signed(row["cp_kj_mol"])}</text>'
            )
    parts.extend(
        [
            '<text x="42" y="845" font-size="19">右下角为 (B − A)TZVP − (B − A)SVP。固定构型气相相互作用能不判定构型稳定性，不能归给单个氧。</text>',
            '<text x="42" y="875" font-size="17">对照以人工确认同编号为前提。标注值经舍入，差值按原始 Eh 计算。核对记录不证明实际执行，详见 pair.json。</text>',
            f'<text x="42" y="908" font-size="16">A　SHA-256　{a["sha256"]}</text>',
            f'<text x="42" y="938" font-size="16">B　SHA-256　{b["sha256"]}</text>',
            f'<text x="1356" y="938" text-anchor="end" font-size="16">MolWeave {__version__} · MolWeave contributors</text>',
            "</g></svg>",
        ]
    )
    return "\n".join(parts).encode()


def _guide(pair, a, b, selected, plane):
    sources = []
    for name, packet in (("A", a), ("B", b)):
        checked = "另填整包摘要一致" if packet["compared"] else "未另填整包摘要"
        sources.append(
            f"{name}　打包 {packet['package_version']}　计算 {packet['result']['producer_version']}　{checked}\nSHA-256　{packet['sha256']}"
        )
    return f"""机理谱 {__version__} · 两份单锂换基组结果对照
含 A、B 两簇的完整计算几何。用户已确认同一配体、编号对应并允许导出。分享前请再核对权限。
{chr(10).join(sources)}
保留两个原包以复查原始回执和日志。此包未附原件，SHA256SUMS 只覆盖本次交付。

读图
pair.svg 以 {plane.upper()} 作同向等比例投影，分别居中。Li{pair["lithium"]} 到 O{selected["oxygen"]} 的三维距离 B−A 为 {selected["delta_angstrom"]} Å。
distances.csv 以原子一基编号逐个列出所有氧。A/geometry.xyz、B/geometry.xyz 维持各自原序和 Å 坐标。
同号全体原子对距离最大绝对变化 {pair["max_pair_distance_change_angstrom"]} Å。1×10⁻¹⁰ Å 只用来提示距离一致，不用于认定同一物种。

读数
A、B 表示两份结果。各自 points.csv 内的 A 指 Li⁺ 片段，B 指其余中性配体，AB 为整簇。
每档 raw = E(AB) − E(A) − E(B)，CP = E(AB) − E(A_ghost_B) − E(B_ghost_A)，BSSE 校正量 = CP − raw。
comparison.csv 前四行为两份结果各两档的相互作用能，后五行依次是 SVP 与 TZVP 各自 B−A、A 与 B 各自 TZVP−SVP、(B−A)TZVP − (B−A)SVP。
每个差值按原始 SCF 的 Eh 带符号求和，再乘 {a["result"]["eh_to_kj_mol"]} 转为 kJ/mol。不要相减图中已舍入的数值。
pair.json 保留两侧来源及成员摘要、共同设置、原始读数、编号与投影、单位和确认范围。RKS PBE0，def2-SVP 与 def2-TZVP，网格级别 3。
同级网格实际点数可随几何而变。两侧均无额外弥散函数和色散修正。
{chr(10).join(pair["warnings"])}
方法依据 https://doi.org/10.1039/B508541A 和 https://doi.org/10.1080/00268977000101561
""".encode()


def archive(pair, a, b, fa, fb, oxygen, plane):
    rows = [
        dict(row, lithium=pair["lithium"], selected=row["oxygen"] == oxygen)
        for row in pair["distances"]
    ]
    selected = next((item for item in rows if item["selected"]), None)
    require(plane in PLANES and selected, "请选择已对照的两份结果中同编号的氧和共同投影。")
    report = dict(
        pair,
        a=a,
        b=b,
        selection=dict(selected, projection=plane),
        units={"geometry": "angstrom", "energy": "Eh", "interaction": "kJ/mol"},
        coordinate_export_confirmed=True,
    )
    contents = {
        "pair.svg": _svg(pair, a, b, selected, plane),
        "pair.json": storage.encode(report),
        "distances.csv": _csv(
            ("lithium", "oxygen", "selected", "a_angstrom", "b_angstrom", "delta_angstrom"), rows
        ),
        "comparison.csv": _energy_table(pair, a, b),
        "README.txt": _guide(pair, a, b, selected, plane),
    }
    for key, files in (("A", fa), ("B", fb)):
        for name in ("geometry.xyz", "points.csv"):
            contents[f"{key}/{name}"] = files[name]
    body = review_zip(
        contents, "li-basis-pair", commit=build_commit(), a_sha256=a["sha256"], b_sha256=b["sha256"]
    )
    return Response(
        body,
        media_type="application/zip",
        headers={"Content-Disposition": 'attachment; filename="MolWeave-li-basis-pair.zip"'},
    )
