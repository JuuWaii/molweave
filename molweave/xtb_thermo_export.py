"""A compact offline review of corrections, without user comments or runnable content."""

from __future__ import annotations

import csv
import io
from html import escape

from .review_archive import build_commit, review_zip
from .storage import encode

NOTES = (
    "气相、固定末态、单一构型、理想气体和高温刚性转子，谐振波数未缩放。对称数由使用者核定，表示能使分子重合的外部正旋转数。",
    "U、H、G 为相对于模型能量的校正，均已含一次零点能。S 为此温度和分压下的模型摩尔熵。H−U=RT，G=H−TS，使用相同能量单位。",
    "频率中心的 GFN2-xTB 能量是归档模型输出。tblite 的 300 K 电子占据展宽独立于这里的气体温度。没有严格零温从头算能量或实验标准生成量。",
    "主步长 0.005 Å 的波数参与计算，0.010 Å 仅复核。两组各自有符号升序，同序未必是同一振型。任一档虚频、零频、低于 100 cm⁻¹ 的正频或步长差大于 max(5 cm⁻¹, 1% 主波数) 均停止。",
    "仅作筛查，没有按 xtb 命令行做低频修正，不能等同 Gaussian 输出。不能推断溶液自由能、基态、反应速率、稳定性或丰度。未处理非谐、受阻内转、构象混合或电子激发。",
    "此报告含坐标和运行标识，请按授权范围分享。请保留原项目以复核原始梯度、Hessian 和松弛。清单用于核对文件完整性，不能证明来源真实性。",
)
FORMULAS = (
    "R=Nₐk。单分子质量 m 用 kg，分压 p 用 Pa，温度 T 用 K。qₜ=(2πmkT/h²)^(3/2) kT/p，Sₜ=R(ln qₜ+5/2)，Uₜ=3RT/2，pV=RT 计入平动焓。",
    "以质量加权质心为原点。主惯量 I 用 kg·m²，θ=h²/(8π²kI)。线性取两横轴平均惯量，qᵣ=T/(σθ)，a=1。非线性 qᵣ=√(πT³/(θ₁θ₂θ₃))/σ，a=3/2。Uᵣ=aRT，Sᵣ=R(ln qᵣ+a)。",
    "转动矩阵最小/最大奇异值比 ≤10⁻⁷ 视为线性（3N−5），≥10⁻³ 为非线性（3N−6）。中间范围停止。T≤最大转动温度或平动、转动配分函数任一 ≤1 时不报总值。",
    "各振型 x=hcν̃/(kT)，ν̃ 用 cm⁻¹，c 用 cm/s。ZPE=RTx/2，U=ZPE+RTx/(exp(x)−1)，S=R[x/(exp(x)−1)−ln(1−exp(−x))]。闭壳层非简并电子基态的热校正及熵均为零。",
)
REFERENCES = (
    "SI 定义常数 h、k、Nₐ、c，质量换算 CODATA 2022，原质量采用 CIAAW 2024 简表。1 atm=101.325 kPa，1 bar=100 kPa。",
    "RRHO 公式可对照 PySCF hessian.thermo  https://pyscf.org/_modules/pyscf/hessian/thermo.html",
    "电子温度参数见 tblite Python API  https://tblite.readthedocs.io/en/latest/api/python.html",
)


def _csv(columns, rows, view):
    stream = io.StringIO(newline="")
    conditions = {**view["conditions"], "source_sha256": view["source"]["source_sha256"]}
    writer = csv.DictWriter(stream, fieldnames=[*columns, *conditions], extrasaction="ignore")
    writer.writeheader()
    writer.writerows({**row, **conditions} for row in rows)
    return stream.getvalue().encode("utf-8-sig")


def table(title, headers, rows):
    def fmt(cell):
        return f"{cell:.10g}" if type(cell) is float else escape(str(cell))

    def cells(row):
        return "".join(
            f'<td><span aria-hidden="true">{escape(h)}</span>{fmt(c)}</td>'
            for h, c in zip(headers, row, strict=True)
        )

    head = "".join(f'<th scope="col">{escape(h)}</th>' for h in headers)
    body = "".join(f"<tr>{cells(row)}</tr>" for row in rows)
    return (
        f'<div role="region" tabindex="0" aria-label="{escape(title)}">'
        f"<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>"
    )


def _balance(view):
    """Show the three signed terms on one scale. Text and component table retain small values."""
    total = view["totals"]
    ts = view["conditions"]["temperature_k"] * total["s_j_mol_k"] / 1000
    rows = [("焓校正 H", total["h_kj_mol"]), ("熵项 −TS", -ts), ("吉布斯能校正 G", total["g_kj_mol"])]
    return signed_chart(rows, "焓校正加负熵项得到吉布斯能校正，单位千焦每摩尔")


def signed_chart(rows, description):
    extent = max(abs(value) for _, value in rows)
    bottom = len(rows) * 95 + 25
    bars = []
    for i, (label, value) in enumerate(rows):
        y = 36 + i * 95
        length = 346 * (abs(value) / extent) if extent else 0.0
        x = 364 - length if value < 0 else 364
        color = "#08635d" if value >= 0 else "#984326"
        bars.append(
            f'<text x="12" y="{y}">{escape(label)}</text>'
            f'<rect x="{x:.6f}" y="{y + 12}" width="{length:.6f}" height="25" fill="{color}"/>'
            f'<path d="M364 {y + 6}v37" stroke="currentColor" stroke-width="2"/>'
            f'<text x="710" y="{y}" text-anchor="end">{value:+.8g}</text>'
        )
    return (
        f'<svg viewBox="0 0 728 {bottom}" role="img" aria-label="{escape(description)}">'
        '<g fill="currentColor" font-size="34">'
        + "".join(bars)
        + f'<text x="364" y="{bottom - 6}" text-anchor="middle">0</text></g></svg>'
    )


STYLES = """body{font:16px/1.55 system-ui,sans-serif;margin:2em auto;padding:0 1em;max-width:66em;overflow-wrap:anywhere}
svg{display:block;max-width:29em;width:100%;margin:auto;break-inside:avoid}
div{overflow:auto}div:focus-visible{outline:2px solid currentColor}table{border-collapse:collapse;width:100%;text-align:right;white-space:nowrap}
td,th{padding:.45em .65em;border-bottom:1px solid #aac;font-variant-numeric:tabular-nums}
td:first-child,th:first-child{text-align:left}h1,h2,strong{color:#08635d}td span{display:none}
@media screen and (max-width:58em){
thead{position:absolute;clip-path:inset(50%);width:1px;height:1px;overflow:hidden}
table,tbody,tr{display:block}tr{border-bottom:1px solid #aac;padding:.55em 0}
td{display:flex;justify-content:space-between;gap:.4em;white-space:normal;border:0;padding:.15em 0}
td span{display:block;text-align:left}td:first-child{font-weight:bold}
}
@media screen and (max-width:48em){h1{font-size:1.35em}h2{font-size:1.15em}}
@media screen and (prefers-color-scheme:dark){
body{background:#14232b;color:#edf5f3}h1,h2,strong{color:#74e1ce}
rect[fill="#08635d"]{fill:#74e1ce}rect[fill="#984326"]{fill:#ffa984}}
@media print{body{font-size:10pt}div{overflow:visible}td,th{padding:.2em}}
"""


def _html(view, parts, keys):
    source, q = view["source"], view["conditions"]
    components = table(
        "校正与熵的分项",
        ["来源", "ZPE", "U", "H", "G", "S"],
        ([part[k] for k in keys] for part in parts),
    )
    modes = table(
        "各振型的波数、零点能与熵",
        ["序号", "主 / cm⁻¹", "对照 / cm⁻¹", "ZPE / kJ·mol⁻¹", "S / J·mol⁻¹·K⁻¹"],
        (
            (m["index"], m["frequency_cm1"], m["check_frequency_cm1"], m["zpe_kj_mol"], m["s_j_mol_k"])
            for m in view["modes"]
        ),
    )
    details = "".join(f"<p>{escape(line)}</p>" for line in (*NOTES, *FORMULAS, *REFERENCES))
    warnings = "".join(f"<p><strong>{escape(line)}</strong></p>" for line in view["warnings"])
    return f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none';style-src 'unsafe-inline'">
<title>机理谱 · 气相热校正</title><style>
{STYLES}</style><h1>气相热校正 · GFN2-xTB</h1>
<p>机理谱 {view["version"]} · 原质量 · {"线性" if view["linear"] else "非线性"} · {view["atom_count"]} 原子 · {view["mass_amu"]:.8g} u</p>
<h2>{q["temperature_k"]} K · {q["pressure_kpa"]} kPa · σ = {q["symmetry_number"]}</h2>
{warnings}<p>能量校正用 kJ/mol，熵 S 用 J/(mol·K)。末行合计已含一次 ZPE。未加归档模型能量 {source["energy_eh"]} Eh。</p>
<h2>焓校正与熵项如何相加 · kJ/mol</h2>
{_balance(view)}
<p>零线左侧为负。用 T × S ÷ 1000 得到 kJ/mol 的 TS。G 校正为负只说明本次 TS 大于 H 校正。</p>
<h2>分项与合计</h2><p>ZPE、U、H、G 用 kJ/mol，S 用 J/(mol·K)。</p>
{components}<h2>逐振型核对</h2>{modes}
<h2>来源与复算</h2>
<p>精细松弛 {source["source_run_id"]} · 频率 {source["run_id"]} · {source["recorded_at"]}（原版本 {source["source_version"]}）</p>
<p>末态 SHA-256　{source["geometry_sha256"]}<br>原件联合摘要　{source["source_sha256"]}</p>
<p>质心主惯量（u·Å²）　{"、".join(f"{i:.10g}" for i in view["moments_amu_angstrom2"])}<br>
转动温度（K）　{"、".join(f"{v:.10g}" for v in view["rotational_temperatures_k"])}</p>
<p>表格保留至多 10 位有效数字。请用 thermo.json 的数值、原子顺序、坐标、质量、惯量、常数和来源摘要复算。</p>{details}</html>""".encode()


def archive(view):
    if not view["ready"] or "preview_id" in view:
        raise ValueError("请重新核对热化学结果。")
    parts = [*view["components"], {"label": "合计", **view["totals"]}]
    keys = ["label", "zpe_kj_mol", "u_kj_mol", "h_kj_mol", "g_kj_mol", "s_j_mol_k"]
    files = {
        "thermo.json": encode(dict(view, notes=NOTES, formulas=FORMULAS, references=REFERENCES)),
        "components.csv": _csv(keys, parts, view),
        "modes.csv": _csv(
            ["index", "frequency_cm1", "check_frequency_cm1", "zpe_kj_mol", "u_kj_mol", "s_j_mol_k"],
            view["modes"],
            view,
        ),
        "report.html": _html(view, parts, keys),
    }
    return review_zip(
        files, "xtb-rrho", commit=build_commit(), source_sha256=view["source"]["source_sha256"]
    )
