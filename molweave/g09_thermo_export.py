"""Verified, coordinate-free Gaussian thermal ledger, no embedded log or user fields."""

from __future__ import annotations

import csv
import io
import math
from html import escape

from fastapi import Response

from .review_archive import build_commit, review_zip
from .storage import encode

SOURCES = {
    "gaussian": "https://gaussian.com/wp-content/uploads/dl/thermo.pdf",
    "rrho": "https://pyscf.org/_modules/pyscf/hessian/thermo.html",
}


def _csv(v, header, rows):
    out = io.StringIO(newline="")
    w = csv.writer(out)
    w.writerow([*header, "source_kind", "source_sha256"])
    kind = "synthetic" if v["synthetic"] else "external"
    for row in rows:
        w.writerow([*row, kind, v["source_sha256"]])
    return out.getvalue().encode("utf-8-sig")


def _tables(v):
    return {
        "terms.csv": _csv(
            v,
            (
                "key",
                "label",
                "scf_eh",
                "scf_line",
                "correction_eh",
                "correction_line",
                "correction_kj_mol",
                "total_eh",
                "total_line",
            ),
            (
                (
                    x["key"],
                    x["label"],
                    v["scf"]["printed"],
                    v["scf"]["line"],
                    x["correction"]["printed"],
                    x["correction"]["line"],
                    x["correction_kj_mol"],
                    x["total"]["printed"],
                    x["total"]["line"],
                )
                for x in v["terms"]
            ),
        ),
        "components.csv": _csv(
            v,
            ("key", "label", "energy_kcal_mol", "cv_cal_mol_k", "entropy_cal_mol_k", "line"),
            (
                (
                    x["key"],
                    x["label"],
                    x["energy"]["printed"],
                    x["cv"]["printed"],
                    x["entropy"]["printed"],
                    x["line"],
                )
                for x in v["components"]
            ),
        ),
        "checks.csv": _csv(
            v,
            (
                "scope",
                "key",
                "label",
                "unit",
                "left",
                "right",
                "left_minus_right",
                "tolerance",
                "ok",
                "lines",
            ),
            (
                (
                    group,
                    x["key"],
                    x["label"],
                    x["unit"],
                    x["left"],
                    x["right"],
                    x["delta"],
                    x["tolerance"],
                    x["ok"],
                    " ".join(map(str, x["lines"])),
                )
                for group in ("checks", "supplemental")
                for x in v[group]
            ),
        ),
        "modes.csv": _csv(
            v,
            ("index", "frequency_cm1", "line", "low", "zpe_kj_mol", "entropy_j_mol_k"),
            (
                (
                    x["index"],
                    x["frequency_printed"],
                    x["line"],
                    x["low"],
                    x["zpe_kj_mol"],
                    x["entropy_j_mol_k"],
                )
                for x in v["modes"]
            ),
        ),
    }


def _name(v):
    return "虚构教学示例" if v["synthetic"] else "外部输出"


def _figure(v):
    out = [
        '<svg xmlns="http://www.w3.org/2000/svg" width="1200" height="900" viewBox="0 0 1200 900" role="img">',
        f"<title>Gaussian 09 热化学核对 · {_name(v)}</title>",
        "<desc>上表为同一份 SCF 的四条独立校正和打印总量。下图按原振型编号列出未缩放谐振熵估计。</desc>",
        '<rect width="1200" height="900" fill="white"/><g font-family="Arial, Microsoft YaHei, sans-serif" fill="#122f36">',
    ]

    def text(x, y, label, size=17, anchor="start", bold=False):
        weight = "bold" if bold else "normal"
        out.append(
            f'<text x="{x:.4f}" y="{y:.4f}" font-size="{size}" font-weight="{weight}" text-anchor="{anchor}">{escape(str(label))}</text>'
        )

    def rule(y):
        out.append(f'<path d="M44 {y}H1156" stroke="#b6cece"/>')

    text(44, 51, "Gaussian 09  热化学核对", 30, bold=True)
    text(1156, 51, f"{_name(v)}  ·  {v['revision']}  ·  机理谱 {v['version']}", 19, "end")
    text(
        44,
        90,
        f"{v['scf_method']} / {v['basis']}     电荷 {v['charge']}     多重度 {v['multiplicity']}     {v['atom_count']} 原子     转动对称数 {v['symmetry']['value']:g}",
        19,
    )
    text(
        44,
        124,
        f"{v['temperature']['printed']} K     {v['pressure']['printed']} atm      SCF  {v['scf']['printed']} Eh   （第 {v['scf']['line']} 行）",
        19,
    )
    rule(145)
    text(44, 175, "读数")
    text(397, 175, "打印校正 / Eh", 17, "end")
    text(620, 175, "相对 SCF 的校正 / kJ·mol⁻¹", 17, "middle")
    text(1156, 175, "打印总量 / Eh（原行）", 17, "end")
    values = [s["correction_kj_mol"] for s in v["terms"]]
    lo, hi = min(0, *values), max(0, *values)

    def px(x):
        return 439 + 310 * (x - lo) / (hi - lo)

    zero = px(0)
    out.append(f'<path d="M{zero:.4f} 201V397" stroke="#16383c" stroke-width="1.5"/>')
    text(zero, 197, "0", 14, "middle")
    for j, (item, value) in enumerate(zip(v["terms"], values, strict=True)):
        y = 227 + j * 48
        text(44, y, item["label"], 19, bold=j == 3)
        text(397, y, item["correction"]["printed"], 17, "end")
        end = px(value)
        color = "#07675f" if value >= 0 else "#b44718"
        out.append(
            f'<rect x="{min(zero, end):.4f}" y="{y - 17}" width="{abs(end - zero):.4f}" height="19" fill="{color}"><title>{value:.9g} kJ/mol</title></rect>'
        )
        text(875, y, f"{value:+.6g}", 16, "end")
        text(1156, y, f"{item['total']['printed']}  ({item['total']['line']})", 17, "end", j == 3)
    rule(405)
    text(
        44,
        438,
        "各行只加一次。E 已含 ZPE；H − E = RT，H − G = T × 总熵。两侧打印值按各自末位独立舍入。",
        18,
    )
    text(
        44,
        471,
        f"RT = {v['rt_kj_mol']:.7g} kJ/mol      TS = {v['ts_kj_mol']:.7g} kJ/mol      总熵 S = {v['components'][0]['entropy']['printed']} cal/(mol·K)",
    )
    modes = v["modes"]
    n = len(modes)
    peak = max(x["entropy_j_mol_k"] for x in modes)
    ymax = max(peak, 1e-3)
    text(44, 531, "逐振型谐振熵估计 / J·mol⁻¹·K⁻¹", 21, bold=True)
    text(1156, 531, f"{n} 个振型   ·   橙色为低于 100 cm⁻¹ 的 {v['low_count']} 个正频", 17, "end")

    def xaxis(i):
        return 130 + 994 * (i - 0.5) / n

    for i in range(3):
        y = 725 - 75 * i
        out.append(f'<path d="M130 {y}H1124" stroke="#a5b7bf"/>')
        text(116, y + 5, f"{ymax * i / 2:.5g}", 15, "end")
    for m in modes:
        x = xaxis(m["index"])
        y = 725 - 150 * m["entropy_j_mol_k"] / ymax
        color = "#b44718" if m["low"] else "#1e5c88"
        # A microscopic bar can be much shorter than one pixel. Keep
        # heights quantitative and make the full plot column readable.
        out.append(
            f'<path d="M{x:.4f} 725V{y:.5f}" stroke="{color}" stroke-width="{min(16, 690 / n):.2g}"/>'
            f'<rect x="{x - 497 / n:.4f}" y="575" width="{994 / n:.4f}" height="150" fill="transparent">'
            f"<title>振型 {m['index']} · {m['frequency_printed']} cm⁻¹ · {m['entropy_j_mol_k']:.8g} J/(mol·K)</title></rect>"
        )
    for j in sorted({1 + round((n - 1) * k / 10) for k in range(11)}):
        text(xaxis(j), 748, j, 14, "middle")
    text(44, 748, "振型号", 15)
    text(
        44,
        789,
        "微小贡献可能不足一个像素。按编号查 modes.csv，低频请再看位移与柔性。图中高度只表示熵。",
    )
    text(
        44,
        822,
        "理想气体、刚性转子与未缩放谐振子近似。只检查本次输出的内部一致性，不据此推断稳定性或反应。",
    )
    text(44, 866, "来源 SHA-256    " + v["source_sha256"], 16)
    out.append("</g></svg>")
    return "\n".join(out).encode()


def _notes(v):
    t, p = v["temperature"]["printed"], v["pressure"]["printed"]
    c = v["constants"]
    low = math.fsum(m["entropy_j_mol_k"] for m in v["modes"] if m["low"])
    return f"""机理谱 {v["version"]} · Gaussian 09 热化学核对 · {_name(v)}

按来源 SHA-256 自行保存和比对原件。行号和振型编号从 1 起。
{v["source_sha256"]}
本包包含计算信息、热量、全部振动波数和原行号，不附坐标、位移、任务名、路径或日志。
分享前请核对许可。只读核查，未运行 Gaussian，文件未认证。

1. 这份打印结果怎样读
{v["revision"]}，{v["scf_method"]} / {v["basis"]}，{t} K，{p} atm。
SCF 电子能 {v["scf"]["printed"]} Eh（第 {v["scf"]["line"]} 行）。
G 校正 {v["terms"][3]["correction"]["printed"]} Eh，含校正的打印 G 总量 {v["terms"][3]["total"]["printed"]} Eh（第 {v["terms"][3]["total"]["line"]} 行）。
terms.csv 的四个校正分别加到同一个 SCF 上得到对应总量。ZPE 是零点能；
内能 E 的热校正已经含 ZPE，不能叠加。理想气体 H = E + RT，G = H − TS。
这里 S 取 components.csv 的总计行。该表能量单位是 kcal/mol，Cv 是定容热容，
Cv 和熵都是 cal/(mol·K)。从 cal 换到 kJ 需乘 4.184 再除 1000。
每个打印数保留原精度，未用复算数覆盖。热化学图的校正共同以 SCF 为零点。

2. 核对方式
thermochemistry.json 记录读数、常数和依据。checks.csv 每行残差为左减右，
按各自单位与容许值比较。十进制打印按末位一半传播，和差的界相加；
乘积另计交叉项。四个总量与 SCF、四个分项之和均用原精度，不加经验余量。
1 Eh 对应 {c["eh_kj_mol"]} kJ/mol，R = {c["r_j_mol_k"]} J/(mol·K)。
对旧常数，涉及 Eh、R 或 hc/k 的换算或独立计算按每个常数保守留 3 ppm。
这只用于文本一致性核查，具体容差见 checks.csv，不能代替物理不确定度。
辅助行还核对平动、转动、打印的重复数值（如有）等。转动对称数沿用原表，
没有独立确定点群。转动惯量核对须用原文质量和标准取向，不随包提供坐标。

3. 低波数复查
modes.csv 用原文未缩放正波数 ν̃（cm⁻¹），令 θ = (hc/k) ν̃，x = θ/T。
每摩尔 ZPE = Rθ/2；振动熵 = R[x/(exp(x)−1) − ln(1−exp(−x))]。
ZPE 列用 kJ/mol。熵列用 J/(mol·K)，与原表的 cal 单位分开。
低于 100 cm⁻¹ 的 {v["low_count"]} 个振型合计估计 {low:.7g} J/(mol·K)。
该阈值只帮助查找，未删除低频、拟合或替换热量。回到振动页按原编号检查。

{chr(10).join(v["warnings"])}

方法说明与公式参考
{chr(10).join(SOURCES.values())}
软件引用与许可见 software/、LICENSE、NOTICE。完整性见 manifest.json 与 SHA256SUMS。
""".encode()


def download(v):
    files = _tables(v)
    files.update(
        {
            "thermochemistry.json": encode(
                {
                    **v,
                    "sources": SOURCES,
                    "units": {
                        "scf": "Eh",
                        "temperature": "K",
                        "pressure": "atm",
                        "symmetry": "1",
                        "correction": "Eh",
                        "total": "Eh",
                        "component_energy": "kcal/mol",
                        "component_cv": "cal/(mol·K)",
                        "component_entropy": "cal/(mol·K)",
                        "frequency": "cm^-1",
                        "mode_zpe": "kJ/mol",
                        "mode_entropy": "J/(mol·K)",
                    },
                }
            ),
            "thermochemistry.svg": _figure(v),
            "README.txt": _notes(v),
        }
    )
    return Response(
        review_zip(
            files,
            "gaussian09-thermochemistry",
            commit=build_commit(),
            source_sha256=v["source_sha256"],
            synthetic=v["synthetic"],
            example=v["example"],
        ),
        media_type="application/zip",
        headers={"Content-Disposition": 'attachment; filename="MolWeave-G09-thermochemistry.zip"'},
    )
