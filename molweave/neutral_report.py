"""Derived figures contain no user-controlled text or filenames."""

import csv
import io

from .compute._neutral import NAMES, QUANTITIES


def table(row):
    out = io.StringIO(newline="")
    writer = csv.writer(out)
    writer.writerow(
        [
            "项",
            "标识",
            "Eh",
            "kJ/mol",
            "电子数",
            "基函数数",
            "迭代轮数",
            "收敛",
            "网格点数",
            "实原子（1起）",
            "虚中心（1起）",
            "SCF日志 SHA-256",
        ]
    )
    for name, s in zip(NAMES, row["steps"], strict=True):
        writer.writerow(
            [
                name,
                s["label"],
                s["energy_eh"],
                "",
                s["electrons"],
                s["basis_functions"],
                s["cycles"],
                s["converged"],
                s["grid_points"],
                " ".join(map(str, s["active"])),
                " ".join(map(str, s["ghost"])),
                s["scf_log_sha256"],
            ]
        )
    for key, label in QUANTITIES:
        writer.writerow([label, key, row[key + "_eh"], row[key + "_kj_mol"], *([""] * 8)])
    return out.getvalue().encode("utf-8-sig")


def plot(row):
    values = [row[k + "_kj_mol"] for k, _ in QUANTITIES]
    scale = max(map(abs, values)) or 1
    bars = []
    for (key, label), v, y in zip(QUANTITIES, values, (110, 170, 230), strict=True):
        w = 205 * (v / scale)
        color = "#14655c" if w < 0 else "#ab4b13"
        bars.append(
            f'<text x="22" y="{y + 6}">{label}</text>'
            f'<rect x="{435 + min(0, w):.6f}" y="{y - 11}" width="{abs(w):.6f}" height="22" fill="{color}"/>'
            f'<text x="870" text-anchor="end" y="{y + 6}">{v:+.9g}</text>'
        )
    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="900" height="360" viewBox="0 0 900 360">
<title>双中性片段气相固定几何 · 相互作用能与反平衡校正量</title>
<rect width="900" height="360" fill="white"/>
<g fill="#173844" font-family="sans-serif" font-size="18">
<text x="22" y="35" font-size="22">相互作用能与反平衡校正量 · kJ/mol</text>
<text x="225" y="73">−</text><text x="435" y="73" text-anchor="middle">0</text><text x="635" y="73">+</text>
{"".join(bars)}
<path d="M435 82V255" stroke="#173844" stroke-width="2"/>
<text x="22" y="289">气相 RKS PBE0/def2-SVP · 同一构型 · 5 次 SCF · 未作结构优化、显式色散或热修正</text>
<text x="22" y="317">相互作用能为负表示低于对应的原位片段能量和。校正量是两个口径之差，不能当作结合自由能。</text>
<text x="22" y="344" font-size="14">MolWeave 机理谱 · 输入 SHA-256 {row["input_sha256"]}</text>
</g></svg>
""".encode()


def describe(doc, result):
    root = f"results/{result['run_id']}/output/"
    links = [("s1-pyscf-job.json", "本批输入"), ("s1-pyscf-result.json", "核对结果")]
    if result["status"] == "success":
        doc.table(
            ["固定几何", "电子数", "基函数", "SCF 轮数", "总能 / Eh"],
            [
                [name, s["electrons"], s["basis_functions"], s["cycles"], s["energy_eh"]]
                for name, s in zip(NAMES, result["steps"], strict=True)
            ],
        )
        doc.line(
            "在相同几何下，负相互作用能表示 AB 低于相应原位片段能量和。虚中心仅贡献基函数。校正量 = CP − 未校正，保留符号。"
        )
        links.extend(
            [
                ("neutral-cp.svg", "带符号对照图"),
                ("neutral-cp.csv", "五点与能量差"),
                ("s1-pyscf.out", "收敛日志"),
                ("done.json", "逐点回执"),
            ]
        )
    doc.links([(root + k, label) for k, label in links])
