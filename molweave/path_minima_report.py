"""Read-only endpoint frequency archive. Bundle the already verified parent chain once."""

from hashlib import sha256
from html import escape

from . import __version__, path_descent_report, path_geometry
from .path_neb_report import _table
from .path_neb_runner import encode_job
from .review_archive import build_commit, review_zip
from .storage import encode


def _section(label, side):
    rows = []
    for m in side["modes"]:
        left, right = m["group"]
        group = f"{left}–{right}" if left != right else str(left)
        notes = "，".join(m["reasons"]) or ("显著负曲率" if m["status"] == "negative" else "可靠正曲率")
        rows.append(
            f"<tr><td>{m['index']}</td><td>{m['frequency_cm1']:.6f}</td>"
            f"<td>{m['coarse_cm1']:.6f}</td><td>{m['delta_cm1']:.6f}</td>"
            f"<td>{group}</td><td>{m['overlap']:.6f}</td><td>{escape(notes)}</td></tr>"
        )
    ref = side["reference"]
    match = f"与 {ref} 相似" if ref else "与 A、B 的对应未确定"
    return f"""<section><h2>{label} · 末步 {side["step"]} · {match}</h2>
<p><strong>{escape(side["verdict"])}</strong> 移除 {side["rigid_modes"]} 个刚体方向后有 {len(rows)} 个振动模式。
两档负频数为 {side["negative_counts"][0]} / {side["negative_counts"][1]}，软模数为 {side["soft_counts"][0]} / {side["soft_counts"][1]}。</p>
<p>松弛末态 {side["source_energy_eh"]} Eh，中心重算 {side["energy_eh"]} Eh。
最大原子残余力 {side["max_force_eh_bohr"]:.8g} Eh/bohr，梯度最大分量偏差 {side["gradient_difference_eh_bohr"]:.8g} Eh/bohr。</p>
<table><caption>{label}波数与步长差（cm⁻¹）</caption><thead><tr><th>序号</th><th>0.005 Å</th><th>0.010 Å</th><th>绝对差</th><th>分组</th><th>重合</th><th>解读</th></tr></thead>
<tbody>{"".join(rows)}</tbody></table></section>"""


def _html(result, *, version=__version__):
    cfg = result["config"]
    parts = "".join(
        _section(label, s) for label, s in zip(("负侧", "正侧"), result["sides"], strict=True)
    )
    limits = "".join(f"<li>{escape(text)}</li>" for text in result["limits"])
    return f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>两侧末态频率核对 · 机理谱</title><style>
body{{font:16px/1.65 system-ui,sans-serif;max-width:64rem;margin:auto;padding:1rem;color:#163448}}
section{{overflow:auto}}table{{border-collapse:collapse;font-variant-numeric:tabular-nums;width:100%}}
td,th{{border-bottom:1px solid #abc;text-align:right;padding:.35rem}}td:last-child{{text-align:left}}
caption,h2,strong{{color:#075b63}}@media print{{section{{overflow:visible}}tr{{break-inside:avoid}}table{{font-size:9pt}}}}
</style><h1>两侧末态频率核对</h1>
<p>MolWeave 机理谱 {version} · 气相 GFN2-xTB · tblite 0.8.0 · {cfg["atoms_count"]} 原子 · 共 {result["evaluations"]} 次能量与梯度</p>
<p><strong>{escape(result["verdict"])}</strong></p><ul>{limits}</ul>
<h2>怎样读表</h2><p>两个落点分别重算。中心与最后接受步的能量偏差须 ≤ {cfg["center_energy_tolerance_eh"]} Eh，梯度最大分量偏差须 ≤ {cfg["center_gradient_tolerance_eh_bohr"]} Eh/bohr，
最大原子残余力须 ≤ {cfg["max_force_eh_bohr"]} Eh/bohr。以两档中心差分构造 Hessian，按自然质量加权并投影去除平移与转动。</p>
<p>任一档绝对波数小于 {cfg["soft_cm1"]:g} cm⁻¹ 时保留为软模，避免把微小曲率误判为确定的符号。
两档频率区间重叠或相隔不足 {cfg["min_separation_cm1"]:g} cm⁻¹ 的相邻模按组核对。
要求同组同号，各序号的绝对差不超过 5 cm⁻¹ 与细档绝对波数 1% 中的较大值，质量加权振型交叉重合矩阵的最小奇异值 ≥ {cfg["min_overlap"]}。
单模取绝对重合，多模不按单列追认对应。表内数值为显示精度，判断使用原值。</p>
{parts}<h2>复核文件</h2><p>先查 SHA256SUMS 与 manifest.json。source/path-descent.zip 由同批原件重新打包，含原路径、曲率与松弛证据，不含源项目目录。可用「核对两侧落点」单独重放。
negative/ 与 positive/ 各有末态 end.xyz（Å）、job.json、逐点 events.jsonl 和双步长 hessian.json。
review.json 保留判据及显示振型（最大单原子位移归一到 1），summary.csv、modes.csv 便于查表。摘要只核查内容一致性。署名和引用见 software/。</p></html>""".encode()


def archive(src, result, proofs, logs):
    nested = path_descent_report.archive(src.upstream, src.result, src.data[0])
    digest = sha256(nested).hexdigest()
    files = {
        "source/path-descent.zip": nested,
        "report.html": _html(result),
        "review.json": encode(
            {"schema": "molweave.path-minima/1", "result": result, "descent_zip_sha256": digest}
        ),
    }
    for name, side, job, proof, log in zip(
        ("negative", "positive"), result["sides"], src.plan[1], proofs, logs, strict=True
    ):
        raw = encode_job(job)
        if (
            sha256(raw).hexdigest() != side["input_sha256"]
            or sha256(log).hexdigest() != side["log_sha256"]
        ):
            raise ValueError("末态频率原件不匹配，请重新核对。")
        files[f"{name}/end.xyz"] = path_geometry.coordinates(side["atoms"]).encode()
        files[f"{name}/job.json"] = raw
        files[f"{name}/events.jsonl"] = log
        files[f"{name}/hessian.json"] = encode(proof)
    files.update(tables(result))
    if len(nested) > 32 * 1024**2 or sum(map(len, files.values())) > 64 * 1024**2:
        raise ValueError("末态频率报告超过体积限制，可单独保存原两侧松弛报告。")
    return review_zip(
        files,
        "path-minima",
        commit=build_commit(),
        descent_zip_sha256=digest,
        both_positive=result["both_positive"],
        log_sha256=[s["log_sha256"] for s in result["sides"]],
    )


def tables(result):
    summary, modes = [], []
    for name, side in zip(("negative", "positive"), result["sides"], strict=True):
        summary.append(
            dict(
                side=name,
                **{
                    k: side[k]
                    for k in (
                        "step",
                        "reference",
                        "status",
                        "energy_eh",
                        "source_energy_eh",
                        "max_force_eh_bohr",
                        "gradient_difference_eh_bohr",
                        "rigid_modes",
                        "evaluations",
                        "input_sha256",
                        "log_sha256",
                    )
                },
                fine_lowest_cm1=side["lowest_cm1"][0],
                coarse_lowest_cm1=side["lowest_cm1"][1],
            )
        )
        for mode in side["modes"]:
            modes.append(
                {
                    "side": name,
                    "index": mode["index"],
                    "fine_cm1": mode["frequency_cm1"],
                    "coarse_cm1": mode["coarse_cm1"],
                    "delta_cm1": mode["delta_cm1"],
                    "group_first": mode["group"][0],
                    "group_last": mode["group"][1],
                    "overlap": mode["overlap"],
                    "stable": mode["stable"],
                    "status": mode["status"],
                    "issues": "，".join(mode["reasons"]),
                }
            )
    return {"summary.csv": _table(summary), "modes.csv": _table(modes)}
