"""Offline B−A report. Inputs are the two allow-listed replay views, not project manifests."""

from __future__ import annotations

import csv
import io
from html import escape

from . import xtb_thermo_export as report
from .review_archive import build_commit, review_zip
from .storage import encode

NOTES = (
    "A 为当前记录，B 为对照。所有差值均为 B−A。模型基准取频率中心的 GFN2-xTB 输出，不能混用松弛途中或其他层级的读数。",
    "元素、原质量组成和电荷一致只是比较前提。请核实成键、构型、自旋和片段是否可比。编号分别属于各自原件，未自动匹配原子。",
    "同一分压对每摩尔同组成理想气体的平动熵影响相同，在差量中抵消。两构型可因惯量、对称数、波数不同而有不同的转动和振动熵。",
    "模型加校正仅为该构型的气相近似。不能据此判定同一物种、稳定性、势垒、平衡丰度或实验结果。",
    *report.NOTES,
)
FORMULAS = (
    "1 Eh = 2625.49964 kJ/mol（沿用机理谱单点对照换算）。先按归档数值计算 B−A，再换算。分项相减后合计，避免大数抵消。",
    "Δ(模型+G) = Δ模型 + ΔH校正 − TΔS/1000。能量为 kJ/mol，熵为 J/(mol·K)。ZPE 已计入各热校正，只看零点能影响时另读模型+ZPE。",
    *report.FORMULAS,
)


def _csv(view, rows):
    extra = {
        "temperature_k": view["a"]["conditions"]["temperature_k"],
        "pressure_kpa": view["a"]["conditions"]["pressure_kpa"],
    }
    for tag in ("a", "b"):
        extra[f"sigma_{tag}"] = view[tag]["conditions"]["symmetry_number"]
        extra[f"source_sha256_{tag}"] = view[tag]["source"]["source_sha256"]
    stream = io.StringIO(newline="")
    writer = csv.DictWriter(stream, fieldnames=[*rows[0], *extra])
    writer.writeheader()
    writer.writerows({**row, **extra} for row in rows)
    return stream.getvalue().encode("utf-8-sig")


def _identity(label, side):
    src = side["source"]
    coordinates = report.table(
        f"{label} 的末态原子与质量",
        ["原编号", "元素", "质量 / u", "x / Å", "y / Å", "z / Å"],
        ((a["index"], a["element"], a["mass_amu"], *a["xyz_angstrom"]) for a in side["atoms"]),
    )
    return f"""<h3>{label} · {"线性" if side["linear"] else "非线性"} · {len(side["modes"])} 个振型 · σ = {side["conditions"]["symmetry_number"]}</h3>
<p>精细松弛 {src["source_run_id"]} · {src["relaxation_recorded_at"]}<br>
频率 {src["run_id"]} · {src["recorded_at"]} · 机理谱 {src["source_version"]}<br>
末态 SHA-256　{src["geometry_sha256"]}<br>联合摘要　{src["source_sha256"]}</p>{coordinates}"""


def _html(v):
    a, b = v["a"], v["b"]
    src = a["source"]
    conditions = a["conditions"]
    delta = {r["key"]: r["delta"] for r in v["rows"]}
    warnings = "".join(f"<p><strong>{escape(w)}</strong></p>" for w in v["warnings"])
    bars = report.signed_chart(
        [
            ("Δ模型", delta["model"]),
            ("ΔH 校正", delta["h"]),
            ("−TΔS", delta["minus_ts"]),
            ("Δ(模型 + G)", delta["model_g"]),
        ],
        "前三项相加得到模型加吉布斯能校正的差值，单位千焦每摩尔",
    )
    readings = report.table(
        "两份原值与有向差",
        ["量", "单位", "A", "B", "B−A"],
        ((r["label"], r["unit"], r["a"], r["b"], f"{r['delta']:+.10g}") for r in v["rows"]),
    )
    details = "".join(f"<p>{escape(line)}</p>" for line in (*NOTES, *FORMULAS, *report.REFERENCES))
    return f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none';style-src 'unsafe-inline'">
<title>机理谱 · 两份气相热化学对照</title><style>{report.STYLES}</style>
<h1>气相热化学 · B−A</h1>
<p>机理谱 {v["version"]} · {escape(v["formula"])} · 总电荷 {src["charge"]:+d} · 单重态 · GFN2-xTB · tblite {escape(src["tblite_version"])}</p>
<p>{conditions["temperature_k"]} K · 分压 {conditions["pressure_kpa"]} kPa · σ(A) = {conditions["symmetry_number"]} · σ(B) = {b["conditions"]["symmetry_number"]}</p>
{warnings}<h2>模型加吉布斯能校正的差值　{delta["model_g"]:+.10g} kJ/mol</h2>
<p>下图单位为 kJ/mol。向左为负，向右为正。上面三项相加得到末项。焓校正已含一次零点能，不能再加。</p>
{bars}<p>{NOTES[2]}</p><p>{NOTES[3]}</p>
<h2>原值与差值</h2>{readings}
<p>各列显示至多 10 位有效数字。请用 comparison.csv 或 comparison.json 的未按显示位数舍入的读数复算，勿用屏幕读数相减。</p>
<h2>核实结构与来源</h2><p>{NOTES[1]}</p>{_identity("A", a)}{_identity("B", b)}
<h2>假设与算法</h2>{details}</html>""".encode()


def archive(view):
    if not view["ready"] or "preview_id" in view:
        raise ValueError("请重新核对两份热化学结果。")
    modes = [
        {
            "side": label.upper(),
            **{
                k: row[k]
                for k in (
                    "index",
                    "frequency_cm1",
                    "check_frequency_cm1",
                    "zpe_kj_mol",
                    "u_kj_mol",
                    "s_j_mol_k",
                )
            },
        }
        for label in ("a", "b")
        for row in view[label]["modes"]
    ]
    files = {
        "comparison.json": encode(
            dict(view, notes=NOTES, formulas=FORMULAS, references=report.REFERENCES)
        ),
        "comparison.csv": _csv(view, view["rows"]),
        "modes.csv": _csv(view, modes),
        "report.html": _html(view),
    }
    return review_zip(
        files,
        "xtb-rrho-pair",
        commit=build_commit(),
        sources={tag: view[tag]["source"]["source_sha256"] for tag in ("a", "b")},
    )
