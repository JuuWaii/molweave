"""Read-only vector figure and numerical evidence for matched local grids."""

from decimal import Decimal, localcontext
from html import escape

from .review_archive import build_commit, review_zip
from .site_energy import ENERGY_PRECISION
from .site_energy_export import _csv
from .storage import encode


def _number(value):
    """Keep the sign even when the rounded marks on the chart are indistinguishable."""
    if not value:
        return "0"
    if -3 <= value.adjusted() < 6:
        return f"{value:+.7f}".rstrip("0").rstrip(".")
    return f"{value:+.5E}"


def _svg(data):
    """Symmetric, zero-centred scale. Mark the actual endpoint, never inflate a small bar."""
    factor = Decimal(data["kj_mol_per_eh"])
    values = [
        {k: Decimal(r[k]["exact_eh"]) * factor for k in ("pbe", "d3", "delta", "vs_base")}
        for r in data["rows"]
    ]
    bound = max(abs(v["delta"]) for v in values)
    parts = [
        '<svg xmlns="http://www.w3.org/2000/svg" width="1200" height="600" viewBox="0 0 1200 600" role="img" aria-labelledby="title desc">',
        '<title id="title">四档网格下加入 D3 后整胞 B−A 的变化</title>',
        '<desc id="desc">各档使用相同两份几何。水平线段起自零，圆点表示该档有符号变化。数值单位为每摩尔整胞的千焦。</desc>',
        '<rect width="1200" height="600" fill="#fff"/>',
        '<g font-family="Arial, PingFang SC, Microsoft YaHei, sans-serif" fill="#172f41">',
    ]

    def text(x, y, content, size=18, anchor="start", weight=400, color="#172f41"):
        parts.append(
            f'<text x="{x}" y="{y}" text-anchor="{anchor}" font-size="{size}" font-weight="{weight}" '
            f'fill="{color}">{escape(str(content))}</text>'
        )

    text(36, 49, "加入 D3 后，整胞 B−A 改变了多少？", 30, weight=700)
    text(1164, 47, "CP2K 2025.1   /   固定晶胞与几何", 18, "end")
    text(36, 89, "Δ = E(B) − E(A)　　δ = Δ(PBE-D3) − Δ(PBE)　　正值表示加入 D3 后 Δ 增大", 20)
    text(1164, 88, "能量差   kJ/mol（整胞）", 18, "end", 700)
    parts.append('<rect x="32" y="115" width="1136" height="49" fill="#e9f0f5"/>')
    for x, label in ((505, "Δ (PBE)"), (661, "Δ (PBE-D3)"), (822, "δ"), (992, "δ − δa")):
        text(x, 146, label, 18, "middle", 700)
    text(50, 146, "档位", 17, weight=700)
    text(107, 146, "CUTOFF / REL_CUTOFF  (Ry)", 16, weight=700)
    # Table above, common scale below. Labels remain available for monochrome prints.
    text(1145, 146, "方向", 17, "end", 700)
    for i, (row, row_values) in enumerate(zip(data["rows"], values, strict=True)):
        y = 193 + i * 41
        text(55, y, row["key"], 20, weight=700)
        text(109, y, f"{row['cutoff_ry']} / {row['rel_cutoff_ry']}", 19)
        delta = row_values["delta"]
        color = "#096c69" if delta > 0 else "#a43d12" if delta < 0 else "#485c6a"
        for x, key in ((505, "pbe"), (661, "d3"), (822, "delta"), (992, "vs_base")):
            text(
                x,
                y,
                _number(row_values[key]),
                18,
                "middle",
                700 if key == "delta" else 400,
                color if key == "delta" else "#172f41",
            )
        text(1145, y, "增大" if delta > 0 else "减小" if delta < 0 else "不变", 17, "end", 700, color)
        parts.append(f'<path d="M32 {y + 12}h1136" stroke="#d9e4ec"/>')
        cy = 388 + i * 31
        cx = 624 + (435 * delta / bound if bound else 0)
        parts.extend(
            [
                f'<path d="M189 {cy}h870" stroke="#e3eaf0" stroke-width="2"/>',
                f'<line x1="624" y1="{cy}" x2="{cx:.6f}" y2="{cy}" stroke="{color}" stroke-width="6"/>',
                f'<circle cx="{cx:.6f}" cy="{cy}" r="5.5" fill="{color}"/>',
            ]
        )
        text(128, cy + 6, row["key"], 18, "middle", 700)
    text(36, 362, "δ", 20, weight=700)
    if bound:
        text(189, 362, _number(-bound), 16, "middle")
        text(1059, 362, _number(bound), 16, "middle")
    text(624, 362, "0", 16, "middle")
    parts.append('<path d="M624 371v126" stroke="#344e60" stroke-width="1.2"/>')
    text(
        36,
        530,
        "同档比较，每档 2 种方法 × 2 个构型。图表数值有舍入，极小变化请查 δ − δa 列和 levels.csv 中的原精度 Eh。",
        17,
    )
    text(36, 558, "不代表单独的 D3 项、吸附自由能、位点稳定性或网格收敛。", 17)
    text(
        36,
        584,
        f"机理谱 MolWeave {data['version']}    ·    比较回执 SHA-256   {data['receipt_sha256']}",
        14,
        color="#486076",
    )
    return "".join([*parts, "</g></svg>"]).encode()


def _points(data):
    for name, method in data["methods"].items():
        for p in method["points"]:
            lines = p["evidence_lines"]
            yield [
                "PBE" if name == "pbe" else "PBE-D3",
                method["run_id"],
                method["site_grid_run_id"],
                p["key"],
                p["cutoff_ry"],
                p["rel_cutoff_ry"],
                p["role"],
                p["system_id"],
                p["folder"],
                p["energy_printed"],
                p["scf_steps"],
                p["max_force"],
                " ".join(map(str, p["max_atoms"])),
                lines["energy"],
                lines["scf"],
                lines["forces"],
                p["input_sha256"],
                p["output_sha256"],
                p["forces_sha256"],
            ]


def archive(data):
    settings = data["settings"]
    mesh = " × ".join(map(str, settings["k_mesh"]))
    guide = (
        f"""两种方法的整胞 B−A 随网格怎样变化 · 机理谱 {data["version"]}
比较回执 SHA-256  {data["receipt_sha256"]}

先看 comparison.svg 和 levels.csv。每档在各自方法内按原日志 FORCE_EVAL 的十进制 Eh 计算 Δ = E(B) − E(A)，
再算 δ = Δ(PBE-D3) − Δ(PBE)。δ − δa 表示相对同一基准档 a 的变化。1 Eh = {data["kj_mol_per_eh"]} kJ/mol。
changes.csv 按终点 δ 减起点 δ。a→b 和 c→d 只提高 CUTOFF，a→c 和 b→d 只提高 REL_CUTOFF，a→d 同时提高两项。
CP2K {settings["cp2k_version"]}，周期 ENERGY_FORCE，{settings["basis"]}，Monkhorst-Pack 网格 {mesh}。
各档的 CUTOFF 与 REL_CUTOFF 单位均为 Ry。EPS_SCF = 1e−7。完整共同控制见 comparison.json 的 settings。
已核对每个角色的元素、输入坐标和晶胞，核对 k 点、数值控制以及本机程序、基组和赝势数据摘要。未证明两构型具有相同基底。

原项目按 points.csv 中原运行、批次号、A/B 体系和目录定位。input.inp 为该点输入，run.out 为日志，行号从 1 起。
以 comparison.json 的 energy_printed、exact_eh 为准。表格软件可能对十进制数舍入，勿相减截图或已取舍的 kJ/mol。
每批保留原项目版本、源登记、安装、八点原件与复核摘要。比较回执按去掉 receipt_sha256 顶层字段的内容重算
（UTF-8 JSON，键排序，无额外空白，非 ASCII 字符不转义）。包内文件请按 SHA256SUMS 复核。
另存原项目及本机批次。此包不含结构、日志、项目名称、项目路径或计算输入。

"""
        + "\n".join(data["warnings"])
        + "\n"
    )
    with localcontext() as ctx:
        ctx.prec = ENERGY_PRECISION
        factor = Decimal(data["kj_mol_per_eh"])

        def units(value):
            return value["exact_eh"], str(Decimal(value["exact_eh"]) * factor)

        files = {
            "README.txt": guide.encode(),
            "comparison.json": encode(data),
            "comparison.svg": _svg(data),
            "levels.csv": _csv(
                "grid CUTOFF_Ry REL_CUTOFF_Ry PBE_B_minus_A_Eh PBE_B_minus_A_kJ_mol D3_B_minus_A_Eh D3_B_minus_A_kJ_mol delta_Eh delta_kJ_mol delta_minus_a_Eh delta_minus_a_kJ_mol",
                (
                    [
                        r["key"],
                        r["cutoff_ry"],
                        r["rel_cutoff_ry"],
                        *units(r["pbe"]),
                        *units(r["d3"]),
                        *units(r["delta"]),
                        *units(r["vs_base"]),
                    ]
                    for r in data["rows"]
                ),
            ),
            "changes.csv": _csv(
                "from_grid to_grid change_Eh change_kJ_mol control",
                ([r["from"], r["to"], *units(r["change"]), r["label"]] for r in data["changes"]),
            ),
            "points.csv": _csv(
                "method run_id site_grid_run_id grid CUTOFF_Ry REL_CUTOFF_Ry role system_id folder energy_Eh SCF_steps max_force_Eh_bohr max_atoms_1based energy_line SCF_line forces_line input_sha256 output_sha256 forces_sha256",
                _points(data),
            ),
        }
    return review_zip(
        files, "site-grid-compare", receipt_sha256=data["receipt_sha256"], commit=build_commit()
    )
