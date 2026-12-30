"""Coordinate-free review of one fixed-cell comparison, never a CP2K input."""

import csv
import io
from html import escape

from . import __version__
from .review_archive import build_commit, review_zip
from .storage import encode


def _csv(fields, rows):
    text = io.StringIO(newline="")
    writer = csv.writer(text)
    writer.writerow(fields.split())
    writer.writerows(rows)
    return text.getvalue().encode("utf-8-sig")


def _differences(data):
    yield "B − A", data["delta"]
    if f := data["frozen"]:
        yield "B′ − A′", f["guest_delta"]
        yield "A − S − A′", f["a"]
        yield "B − S − B′", f["b"]
        yield "(B − S − B′) − (A − S − A′)", f["delta"]


def _map(data):
    # Reference row i -> original whole-cell row. No names or coordinates.
    for side in ("a", "b"):
        pair = data["substrate"][side]
        for i, index in enumerate(pair["substrate_indices"], 1):
            yield side.upper(), index, "S", i
        for i, index in enumerate(pair["guest_indices"], 1):
            if data["frozen"]:
                yield side.upper(), index, "G" + side.upper(), i
            else:
                yield side.upper(), index, "remainder", ""


def _svg(data, version):
    a, b = data["records"][:2]
    rows = [("整胞 B − A", data["delta"])]
    if f := data["frozen"]:
        rows += [("客体 B′ − A′", f["guest_delta"]), ("扣除参照后 B − A", f["delta"])]
    bound = max(abs(row["kj_mol"]) for _, row in rows)
    height = 228 + 60 * len(rows)
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="1040" height="{height}" viewBox="0 0 1040 {height}" role="img">',
        "<title>固定晶胞的电子能差 · B 减 A</title>",
        "<desc>蓝色向左为负，橙色向右为正。横轴按最大绝对差对称，短于一像素的差仍列数值。</desc>",
        '<rect width="100%" height="100%" fill="#fff"/>',
        '<g font-family="sans-serif" fill="#172b3e" font-size="18">',
        '<text x="30" y="39" font-size="25" font-weight="bold">固定晶胞的电子能差 · B − A</text>',
        f'<text x="30" y="73">A = {a["system_id"]}　 B = {b["system_id"]}　 CP2K {escape(data["version"])} · {escape(data["method"])}　 运行 {data["run_id"]}</text>',
        '<text x="30" y="110" font-size="16">kJ/mol（每摩尔计算胞）</text>',
        '<text x="250" y="110">← 负</text><text x="490" y="110" text-anchor="middle">0</text><text x="730" y="110" text-anchor="end">正 →</text>',
        f'<path stroke="#526375" d="M490 120 V{height - 91}"/>',
    ]
    for i, (name, row) in enumerate(rows):
        value = row["kj_mol"]
        width = abs(value) / bound * 240 if bound else 0
        x, color = (490 - width, "#126690") if value < 0 else (490, "#a14511")
        y = 150 + 60 * i
        parts.extend(
            [
                f'<text x="30" y="{y + 6}">{name}</text>',
                f'<rect x="{x}" y="{y - 12}" width="{width}" height="24" fill="{color}"/>',
                f'<text x="758" y="{y + 6}" font-family="monospace">{value:+.12g}</text>',
            ]
        )
    note = "同盒冻结参照，不按分子数折算。" if data["frozen"] else "未扣除客体能量。"
    parts.extend(
        [
            f'<text x="30" y="{height - 62}" font-size="16">{note}微小差异须核对收敛与打印精度，不能据此判断稳定性或自由能。</text>',
            f'<text x="30" y="{height - 29}" font-size="15">MolWeave 机理谱 {version}　·　来源与完整数值见 site-energy.json 和已核对的本机原件。</text>',
            "</g></svg>",
        ]
    )
    return "\n".join(parts).encode()


def _guide(data, version):
    roles = "、".join(f"{r['role']}={r['system_id']}" for r in data["records"])
    detail = ""
    if data["substrate"]:
        detail = """
在 mapping.csv 中，S 的各行依元素和 CP2K 输入的原位坐标（Å，12 位小数）映射到 A 和 B，
允许行序改变，不做平移、周期回卷或最近邻猜配。编号从 1 开始。remainder 表示未提供客体参照的余项。
"""
    if data["frozen"]:
        detail += """
GA 为 A′，GB 为 B′。两侧各自与 S 不交且并集恰为完整体系。各项都是整个计算胞的单点电子能。
冻结差分别为 E(A) − E(S) − E(A′) 和 E(B) − E(S) − E(B′)。
后者减前者也等于 [E(B) − E(A)] − [E(B′) − E(A′)]。S 抵消，不可省略客体差。
同盒周期客体包括其自身相互作用，不能代替独立孤立分子的能量。
"""
    warnings = "\n".join(data["warnings"])
    return f"""机理谱 MolWeave {version} · 固定晶胞位点对照
项目版本 {data["project_version"]}，运行号 {data["run_id"]}，{roles}
CP2K {data["version"]} · {data["method"]} · {data["basis"]} · ENERGY_FORCE
三维周期 XYZ，RKS，GPW，Monkhorst-Pack {data["k_mesh"]}，网格 {data["cutoff_ry"]}/{data["rel_cutoff_ry"]} Ry。
按行读取晶格向量（Å）。同次计算，按每个完整计算胞计。整胞差 = E(B) − E(A)。
1 Eh = {data["ev_per_eh"]} eV = {data["kj_mol_per_eh"]} kJ/mol（每摩尔同样的计算胞）。

先校对 SHA256SUMS。systems.csv 给出体系、原子数、收敛步数和最大力模及全部对应编号（1 基）。
用 site-energy.json 中的摘要、运行号和体系号回到原项目，核查输入 .inp、输出 .out 和结果 JSON。
source_sha256 对应项目保存的原结构文本（UTF-8），structure_sha256 对应生成的 XYZ。
controls 列出周期、取样和 SCF 设置。确认收敛、正常结束、原子顺序与力表完整后才给出对照。
日志行号从 1 起。仅取 ENERGY| Total FORCE_EVAL 行的打印电子能，保留十进制精度后再相减。
differences.csv 与图中的单位见表头。表格软件可能舍入，复算请读 JSON 中的 energy_printed 和 exact_eh 字符串。
{detail}
{warnings}
数值相符只能说明所核对的本地记录自洽，不能认证来源、材料或位点身份。本包不含原始坐标和计算文件。
请保留原始项目，在结果图谱按相同顺序选择并复核。另行收敛基组、板层厚度、真空、覆盖度和采样。
""".encode()


def files(data, version):
    files = {
        "site-energy.json": encode(data),
        "systems.csv": _csv(
            "role system_id atoms charge multiplicity scf_steps energy_Eh max_force_Eh_bohr max_atom_indices_1based energy_line forces_line input_sha256 output_sha256 result_sha256",
            (
                [
                    r["role"],
                    r["system_id"],
                    r["atom_count"],
                    r["charge"],
                    r["multiplicity"],
                    r["scf_steps"],
                    r["energy_printed"],
                    r["max_force"],
                    " ".join(map(str, r["max_atoms"])),
                    r["evidence_lines"]["energy"],
                    r["evidence_lines"]["forces"],
                    r["input_sha256"],
                    r["output_sha256"],
                    r["result_sha256"],
                ]
                for r in data["records"]
            ),
        ),
        "differences.csv": _csv(
            "expression per_cell_Eh per_cell_eV kJ_per_mol_of_cells",
            (
                [label, value["exact_eh"], value["ev"], value["kj_mol"]]
                for label, value in _differences(data)
            ),
        ),
        "comparison.svg": _svg(data, version),
        "README.txt": _guide(data, version),
    }
    if data["substrate"]:
        files["mapping.csv"] = _csv(
            "side original_index_1based reference reference_index_1based", _map(data)
        )
    return files


def archive(data):
    return review_zip(
        files(data, __version__),
        "site-energy",
        commit=build_commit(),
        plan_id=data["plan_id"],
        run_id=data["run_id"],
    )
