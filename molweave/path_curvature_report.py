"""Script-free, self-contained evidence for one checked local path peak."""

from hashlib import sha256
from html import escape

from . import __version__, path_geometry, path_report
from .compute import _path_budget
from .path_neb_report import _table
from .path_neb_runner import encode_job
from .review_archive import build_commit, review_zip
from .storage import encode


def _frequency(v):
    return f"{abs(v):.5f}i" if v < 0 else f"{v:.5f}"


def _illustration(r):
    if not r["sides"]:
        return "<p>本次没有唯一可靠的显著负模，未做两侧能量计算。</p>"
    left, right = r["sides"]
    ys = [left["delta_kj_mol"], 0.0, right["delta_kj_mol"]]
    lo, hi = min(ys), max(ys)
    if hi == lo:
        lo, hi = -1, 1

    def y(v):
        return 163 - (v - lo) / (hi - lo) * 113

    out = [
        '<svg viewBox="0 0 540 218" role="img" aria-label="沿负模的三个单点，能量相对峰顶，单位千焦每摩尔">',
        '<text x="270" y="18">相对中心电子能 / (kJ/mol)</text>',
        f'<path d="M8 {y(0)}h524" stroke="#7f8f99" stroke-dasharray="4,4"/>',
    ]
    for x, v, label in zip((88, 270, 452), ys, ("负向", "中心", "正向"), strict=True):
        out.append(
            f'<circle cx="{x}" cy="{y(v)}" r="6" fill="#03635a"/>'
            f'<text x="{x}" y="{y(v) - 10}">{v:+.7g}</text>'
            f'<text x="{x}" y="199">{label}</text>'
        )
    return "".join(out) + "</svg>"


def _energies(r):
    middle = {
        "sign": 0,
        "energy_eh": r["energy_eh"],
        "delta_kj_mol": 0.0,
        "true_max_ev_angstrom": r["true_max_ev_angstrom"],
    }
    rows = sorted([middle, *r["sides"]], key=lambda row: row["sign"])
    return [
        {
            "sign": a["sign"],
            "signed_amplitude_angstrom": r["config"]["displacement_angstrom"] * a["sign"],
            "energy_eh": a["energy_eh"],
            "delta_kj_mol": a["delta_kj_mol"],
            "true_max_ev_angstrom": a["true_max_ev_angstrom"],
            "outward_slope_eh_angstrom": a.get("outward_slope_eh_angstrom"),
        }
        for a in rows
    ]


def _html(r, hessian, origin):
    c = r["config"]
    masses = " · ".join(
        f"{a['element']}{a['index']} {v}" for a, v in zip(r["atoms"], r["masses_amu"], strict=True)
    )
    issues = "".join(f"<li>{escape(t)}</li>" for t in r["reasons"] + r["limits"])
    rows = []
    for m in r["modes"]:
        note = "通过" if m["stable"] else "需复查"
        rows.append(
            f"<tr><th>{m['index']}</th><td>{_frequency(m['frequency_cm1'])}</td>"
            f"<td>{_frequency(m['coarse_cm1'])}</td><td>{m['overlap']:.8f}</td>"
            f"<td>{m['tangent_overlap']:.6f}</td><td>{m['tangent_angle_deg']:.4f}</td><td>{note}</td></tr>"
        )
    energy_rows = "".join(
        f"<tr><th>{s['signed_amplitude_angstrom']:+.3f}</th><td>{s['energy_eh']}</td>"
        f"<td>{s['delta_kj_mol']:+.9g}</td><td>{s['true_max_ev_angstrom']:.6g}</td></tr>"
        for s in _energies(r)
    )
    a, b = hessian["stencils"]
    return f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">
<title>峰顶曲率复核 · 机理谱</title>
<style>body{{max-width:62rem;margin:auto;padding:1rem;color:#172a37;font:16px/1.62 system-ui;overflow-wrap:anywhere}}
h1{{font-size:1.65rem;color:#034f49}}h2{{font-size:1.17rem;margin-top:1.6em}}div{{overflow:auto}}
table{{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums}}
th,td{{text-align:right;border-bottom:1px solid #bfcdd6;white-space:nowrap;padding:0.32em}}
thead{{background:#e7f3f4}}svg{{width:100%;max-width:36rem;display:block;margin:auto;text-anchor:middle;fill:#172a37}}
@media print{{div{{overflow:visible}}table{{font-size:8pt}}tr,svg{{break-inside:avoid}}}}</style>
<p>机理谱 MolWeave {__version__} · GFN2-xTB / 气相 · tblite {r["versions"]["tblite"]} · 中性单重态</p>
<h1>第 {c["peak_index"]} / {c["images"]} 帧 · {escape(r["verdict"])}</h1>
<p>{escape(origin)}</p>
<p>原 CI-NEB 单一内峰与爬山图像相同。原最大带力 {r["neb_band_max_ev_angstrom"]:.7g} eV/Å。
峰顶最大真实原子力原值 {r["neb_true_max_ev_angstrom"]:.7g}、复算 {r["true_max_ev_angstrom"]:.7g} eV/Å，阈值 {c["force_limit_ev_angstrom"]} eV/Å。原峰电子能 {r["neb_energy_eh"]} Eh。</p>
<ul>{issues}</ul>
<h2>1　有几个独立的下降方向？</h2>
<p>0.005 / 0.010 Å 两步长分别有 {r["negative_counts"][0]} / {r["negative_counts"][1]} 个负模，显著负模各 {r["significant_counts"][0]} / {r["significant_counts"][1]} 个。i 表示虚频，CSV 和 JSON 用负号。按有符号波数升序，单位 cm⁻¹。</p>
<div><table><thead><tr><th>模式</th><th>0.005 Å</th><th>0.010 Å</th><th>两步长重叠</th><th>切向重叠</th><th>夹角 °</th><th>步长检查</th></tr></thead><tbody>{"".join(rows)}</tbody></table></div>
<p>质量加权同序模式取绝对内积。切向重叠是 0.005 Å 笛卡尔振型与 NEB 局部切线的绝对余弦，不加质量权，夹角取 0–90°。方向可整体反转。</p>
<h2>2　沿负模离开中心时，能量是否都下降？</h2>
{_illustration(r)}
<div><table><thead><tr><th>有向幅度 Å</th><th>能量 Eh</th><th>相对中心 kJ/mol</th><th>最大力 eV/Å</th></tr></thead><tbody>{energy_rows}</tbody></table></div>
<p>方向按最大单原子位移长度归一到 1，沿细步长负模取 ±{c["displacement_angstrom"]} Å。正负方向没有指定 A 或 B。能量差先在 Eh 相减再乘 {c["eh_kj_mol"]}。仅在两侧均下降超过 {c["energy_margin_eh"]} Eh 且向外斜率均为负时支持初筛。</p>
<h2>3　复核数值与原件</h2>
<p>共 {r["evaluations"]} 次能量和梯度求值。原子序号与质量（u，{escape(hessian["mass_source"])}）<br>{masses}</p>
<p>先核对未对称化的 H。最大 |H−Hᵀ| 依次为 {a["skew_max_eh_bohr2"]:.6g}、{b["skew_max_eh_bohr2"]:.6g} Eh/bohr²，Frobenius 相对误差为 {a["skew_relative_frobenius"]:.6g}、{b["skew_relative_frobenius"]:.6g}。限值分别为 {hessian["max_skew_eh_bohr2"]} Eh/bohr² 和 {hessian["max_relative_skew"]}。再对称化，质量加权并投影去除三个平移和三个转动。</p>
<p>工具的保守筛查条件为两组各一个低于 −{c["significant_cm1"]:g} cm⁻¹ 的负模，其余均为正。任一步长绝对波数低于 100 cm⁻¹、相邻间隔小于 5 cm⁻¹、变号、两次波数差超过 5 cm⁻¹ 与细步长绝对波数 1% 中较大者、模式重叠低于 {c["min_overlap"]} 或负模切向重叠低于 {c["min_tangent_overlap"]}，均需进一步复查。</p>
<p>请先核查 SHA256SUMS。review.json、hessian.json、modes.csv 与 energies.csv 保留数值，path.xyz 和 peak.xyz 给出坐标（Å）。有两侧求值时 sides.xyz 依次为负向、中心、正向。neb/ 保存原路径求值输入和记录。当前双步长为 job.json、events.jsonl，有两侧时另附 probes.json、probes.jsonl。软件与引用见 software/。</p>
<p>NEB 日志 SHA-256　{c["neb_log_sha256"]}<br>双步长日志 SHA-256　{r["log_sha256"]}</p></html>""".encode()


def archive(seed, parent, neb, raw, job, result, hessian, probe, logs):
    files = {
        "neb/job.json": encode_job(parent),
        "neb/events.jsonl": raw,
        "job.json": encode_job(job),
        "events.jsonl": logs[0],
        "report.html": _html(result, hessian, path_report._SOURCES[seed["kind"]]),
        "peak.xyz": path_geometry.coordinates(result["atoms"]).encode(),
        "path.xyz": "".join(path_geometry.coordinates(f["atoms"]) for f in neb["frames"]).encode(),
        "hessian.json": encode(hessian),
        "modes.csv": _table(
            [{k: v for k, v in m.items() if not isinstance(v, list)} for m in result["modes"]]
        ),
        "energies.csv": _table(_energies(result)),
    }
    if probe:
        left, right = result["sides"]
        files["probes.json"] = encode_job(probe)
        files["probes.jsonl"] = logs[1]
        files["sides.xyz"] = "".join(
            path_geometry.coordinates(a["atoms"]) for a in (left, result, right)
        ).encode()
    for stem, meta in (("neb/", neb), ("", result), ("probe_", result)):
        if stem == "probe_" and not probe:
            continue
        keys = (
            ("probes.json", "probes.jsonl")
            if stem == "probe_"
            else (stem + "job.json", stem + "events.jsonl")
        )
        prefix = "probe_" if stem == "probe_" else ""
        for key, k in zip(keys, ("input_sha256", "log_sha256"), strict=True):
            if sha256(files[key]).hexdigest() != meta[prefix + k]:
                raise ValueError("原始梯度或输入与复核记录不一致。")
    files["review.json"] = encode(
        {
            "schema": "molweave.path-curvature/1",
            "version": __version__,
            "budget": _path_budget.estimate(job["numbers"]),
            "raw_log_bytes": sum(map(len, logs)),
            "neb_log_bytes": len(raw),
            "source": {
                k: seed[k]
                for k in ("kind", "formula", "method", "direction", "atoms", "archive_sha256")
                if k in seed
            },
            "neb": {
                k: neb[k]
                for k in ("steps", "evaluations", "climb_index", "peaks", "peak_index", "frames")
            },
            "coordinate_unit": "angstrom",
            "mode_normalization": "Cartesian, maximum atom norm 1",
            "overlap": "absolute mass-weighted inner product, signed-frequency order",
            "tangent_overlap": "absolute Cartesian cosine, no mass weighting",
            "result": result,
        }
    )
    return review_zip(
        files,
        "path-curvature",
        commit=build_commit(),
        candidate=result["candidate"],
        log_sha256=result["log_sha256"],
        neb_log_sha256=neb["log_sha256"],
    )
