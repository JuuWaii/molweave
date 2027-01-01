"""An offline two-level energy report generated only after fresh replay."""

from html import escape

from . import xtb_pair_export as pair
from . import xtb_thermo_export as report
from .review_archive import build_commit, review_zip
from .storage import encode

NOTES = (
    "两个单点均在各自 GFN2-xTB 精细松弛末态上计算。PBE0 只替换能量，未重新优化或计算频率。未用显式色散、密度拟合或溶剂修正。",
    "Δ 取 B−A。改变幅度取 ΔE(PBE0) − ΔE(xTB)，不比较两种方法的绝对能量。",
    "只看零点效应用 ΔE(PBE0) + ΔZPE(xTB)。组合近似取 ΔE(PBE0) + ΔG校正(xTB)，其中已含一次 ZPE。两式分别读。",
    "RKS 收敛不能保证电子解唯一，单点也不保证结构在 PBE0 下为极小值。不得据此认定实验势垒、真实布居或稳定次序。",
    "A、B 各有 job.json（程序生成的实际输入）、result.json（数值记录）、output.log（设置与 SCF 行的受限摘录）。另需两个原项目方能复核原始 xTB 文件。",
    *pair.NOTES,
)


def _html(v):
    settings = v["settings"]
    a, b = v["a"], v["b"]
    t = a["conditions"]
    delta = {r["key"]: r["delta"] for r in v["rows"]}
    chart = report.signed_chart(
        [
            ("ΔE (xTB)", delta["xtb"]),
            ("ΔE (PBE0)", delta["pbe0"]),
            ("ΔE + ΔZPE", delta["pbe0_zpe"]),
            ("ΔE + ΔG 校正", delta["pbe0_g"]),
        ],
        "同向能量差，后两行分别将 xTB 的校正加到 PBE0 能差，单位千焦每摩尔",
    )
    table = report.table(
        "能量与组合近似",
        ["量", "单位", "A", "B", "B−A"],
        (
            (
                r["label"],
                r["unit"],
                "—" if r["a"] is None else str(r["a"]),
                "—" if r["b"] is None else str(r["b"]),
                f"{r['delta']:+.12g}",
            )
            for r in v["rows"]
        ),
    )
    diagnostics = report.table(
        "单点核对",
        ["侧", "SCF 轮数", "实际网格点", "Tr(DS)", "输入 SHA-256", "输出 SHA-256"],
        (
            (
                p["side"],
                p["cycles"],
                p["grid_points"],
                str(p["trace_ds"]),
                p["input_sha256"],
                p["output_sha256"],
            )
            for p in v["points"]
        ),
    )
    notes = "".join(f"<p>{escape(x)}</p>" for x in (*NOTES, *pair.FORMULAS, *report.REFERENCES))
    warnings = "".join(f"<p><strong>{escape(x)}</strong></p>" for x in v["warnings"])
    return f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none';style-src 'unsafe-inline'">
<title>机理谱 · PBE0 两点复核</title><style>{report.STYLES}</style>
<h1>气相两点复核 · B−A</h1>
<p>机理谱 {v["version"]} · 批次 {v["batch_id"]} · {v["recorded_at"]}</p>
<p>{escape(v["formula"])} · 中性单重态 · {v["electrons"]} 电子 · {v["basis_functions"]} 个球基函数</p>
<h2>ΔE = {delta["pbe0"]:+.12g} kJ/mol</h2>
<p>RKS PBE0/{settings["basis"]} // GFN2-xTB。相对原模型的差值改变 {delta["shift"]:+.12g} kJ/mol。</p>
<p>气相 RRHO · {t["temperature_k"]} K · {t["pressure_kpa"]} kPa · σ(A) = {t["symmetry_number"]} · σ(B) = {b["conditions"]["symmetry_number"]}</p>
{warnings}<p>图示单位 kJ/mol，左负右正。{NOTES[2]}</p>{chart}{table}
<p>精确读数见 comparison.csv 与 comparison.json。换算前先相减，勿用屏幕圆整值反算。</p>
<h2>两次 SCF 均已收敛</h2><p>PySCF {settings["pyscf_version"]} · grid level 3 · conv_tol 10⁻¹⁰ · 最多 80 轮 · 单线程</p>
{diagnostics}{pair._identity("A", a)}{pair._identity("B", b)}
<h2>核对方法和限制</h2>{notes}</html>""".encode()


def archive(view, files):
    return review_zip(
        {
            "report.html": _html(view),
            "comparison.json": encode(
                dict(view, notes=NOTES, formulas=pair.FORMULAS, references=report.REFERENCES)
            ),
            "comparison.csv": pair._csv(view, view["rows"]),
            **{key.replace("-", "/", 1): raw for key, raw in files.items()},
        },
        "xtb-pbe0",
        commit=build_commit(),
        sources={tag: view[tag]["source"]["source_sha256"] for tag in ("a", "b")},
    )
