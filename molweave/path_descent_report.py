"""Offline evidence from a replayed pair of local relaxations."""

from hashlib import sha256
from html import escape

from . import __version__, path_geometry, path_report
from .assistant._protocol import decode
from .compute._common import EH_KJ
from .path_neb_report import _table
from .path_neb_runner import encode_job
from .review_archive import build_commit, review_zip
from .storage import encode


def _html(r, origin, *, version=__version__):
    cfg = r["config"]
    numbers = "–".join(map(str, cfg["dihedral_atoms"])) or "未指定"
    issues = "".join(f"<li>{escape(t)}</li>" for t in r["reasons"] + r["limits"])
    series = []
    checks = []
    references = []
    outcomes = []

    def angle(x):
        return "—" if x is None else f"{x:+.6f}"

    for ref in r["references"]:
        references.append(f"{ref['endpoint']}　{ref['energy_eh']} Eh（{angle(ref['dihedral_deg'])}°）")
    for side, label in zip(r["sides"], ("负向", "正向"), strict=True):
        frames = side["trajectory"]
        outcomes.append(
            f"<p>{label} · {escape(side['reason'])} 接受 {side['steps']} 步，求值 {side['evaluations']} 次。</p>"
        )
        for i in sorted({0, min(1, len(frames) - 1), len(frames) - 1}):
            f = frames[i]
            series.append(
                f"<tr><th>{label} · {i}</th><td>{f['energy_eh']}</td><td>{f['delta_kj_mol']:+.8f}</td>"
                f"<td>{f['max_force_eh_bohr']:.8g}</td><td>{angle(f['dihedral_deg'])}</td></tr>"
            )
        for comp in side["comparisons"]:
            checks.append(
                f"<tr><th>{label} → {comp['endpoint']}</th><td>{comp['rmsd_angstrom']:.8g}</td>"
                f"<td>{angle(comp['dihedral_difference_deg'])}</td>"
                f"<td>{comp['energy_difference_kj_mol']:+.8g}</td>"
                f"<td>{'范围内' if comp['similar'] else '需复查'}</td></tr>"
            )
    return f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">
<title>两侧松弛与落点核对 · 机理谱</title>
<style>body{{max-width:60rem;margin:auto;padding:1rem;font:16px/1.65 system-ui;color:#182d35;overflow-wrap:anywhere}}
h1{{font-size:1.6rem;color:#084f4a}}h2{{font-size:1.2rem}}div{{overflow:auto}}table{{width:100%;border-collapse:collapse;font-variant-numeric:tabular-nums}}
th,td{{padding:.4em;text-align:right;white-space:nowrap;border-bottom:1px solid #a7bec4}}th{{background:#ecf6f6}}
@media print{{div{{overflow:visible}}table{{font-size:8pt}}tr{{break-inside:avoid}}}}</style>
<p>机理谱 MolWeave {version} · GFN2-xTB / 气相 / 中性单重态 · tblite {r["versions"]["tblite"]}</p>
<h1>{escape(r["verdict"])}</h1>
<p>{escape(origin)} 峰顶为第 {cfg["peak_index"]} / {cfg["images"]} 帧。通过双步长曲率初筛后，从沿负模最大单原子位移 ±{cfg["displacement_angstrom"]} Å 的探针分别释放。</p>
<ul>{issues}</ul>
<h2>从位移到末帧，能量下降了多少？</h2>
<p>中心复算 {r["peak_energy_eh"]} Eh。第 0 步是再次计算的探针。下面列出起点、首个接受步和最后接受步。差值为各步减中心，1 Eh = {EH_KJ} kJ/mol。力取各原子负梯度向量模长的最大值。二面角按 {numbers}，— 表示未选或无定义。</p>
<div><table><thead><tr><th>方向 · 步</th><th>能量 / Eh</th><th>差 / (kJ/mol)</th><th>最大力 / (Eh/bohr)</th><th>二面角 / °</th></tr></thead><tbody>{"".join(series)}</tbody></table></div>
{"".join(outcomes)}
<h2>末帧各自与哪一端相似？</h2>
<p>{"　".join(references)}。用相同编号对齐，差值为末帧减参照，角差折回 [−180°, 180°)。</p>
<div><table><thead><tr><th>末帧 → 参照</th><th>RMSD / Å</th><th>角差 / °</th><th>能差 / (kJ/mol)</th><th>单对筛查</th></tr></thead><tbody>{"".join(checks)}</tbody></table></div>
<p>RMSD ≤ {cfg["rmsd_limit_angstrom"]} Å，指定二面角时还需可定义且绝对差 ≤ {cfg["angle_limit_deg"]}°。只在两侧均走出下降步并收敛、两端和两落点各可区分、几何逐侧唯一对应不同参照且绝对能差均 ≤ {cfg["energy_limit_kj_mol"]} kJ/mol 时提出配对。AB 表示负向像 A，正向像 B，BA 相反。A 与 B 的 RMSD 为 {r["reference_rmsd_angstrom"]:.8g} Å，两落点间为 {r["landing_rmsd_angstrom"]:.8g} Å。</p>
<h2>复查原件</h2>
<p>笛卡尔 L-BFGS，最多保留 {cfg["history_size"]} 对正曲率更新，单原子步长上限 {cfg["max_step_angstrom"]} Å。Armijo 系数 {cfg["armijo"]}，最多折半 {cfg["max_backtracks"]} 次。最大原子力 ≤ {cfg["max_force_eh_bohr"]} Eh/bohr 才算收敛。每侧最多 {cfg["max_steps_per_side"]} 步、{cfg["max_evaluations_per_side"]} 次求值，合计实用 {r["evaluations"]} 次。方法背景见 Liu 与 Nocedal 的有限内存 BFGS 方法和 Armijo 充分下降准则。</p>
<p>先查 SHA256SUMS 与 manifest.json。review.json 含来源、判据、轨迹及配对。neb/、curvature/ 含上游输入、梯度日志及探针。negative/ 与 positive/ 各含 job.json、events.jsonl 和按接受顺序的 trajectory.xyz（Å）。energies.csv 按求值序号保留回退试算，comparisons.csv 列出四种核对。原子从 1 编号。摘要只检查内部一致性，软件许可与引用见 software/。</p></html>""".encode()


def trajectory(side):
    return "".join(path_geometry.coordinates(f["atoms"]) for f in side["trajectory"]).encode()


def tables(result, logs):
    """Use the identical row layout and formatting for export and offline verification."""
    rows = []
    checks = []
    for folder, log, side in zip(("negative", "positive"), logs, result["sides"], strict=True):
        checks.extend(dict(side=folder, **pair) for pair in side["comparisons"])
        for line in log.splitlines():
            row = decode(line.decode())
            if row["event"] in ("step", "reject"):
                rows.append(
                    {
                        "side": folder,
                        "evaluation": row["evaluations"],
                        "event": row["event"],
                        "step": row.get("step"),
                        "energy_eh": row["energy_eh"],
                        "delta_peak_kj_mol": (row["energy_eh"] - result["peak_energy_eh"]) * EH_KJ,
                        "max_force_eh_bohr": row.get("max_force_eh_bohr"),
                    }
                )
    return {"energies.csv": _table(rows), "comparisons.csv": _table(checks)}


def archive(src, result, logs):
    files = {}

    def evidence(folder, job, log, source, stem="", prefix=""):
        body = encode_job(job)
        for data, key in ((body, "input_sha256"), (log, "log_sha256")):
            if sha256(data).hexdigest() != source[prefix + key]:
                raise ValueError("输入或日志与当前松弛结果不符，请重新核对。")
        files[folder + "/" + (stem or "job") + ".json"] = body
        files[folder + "/" + (stem or "events") + ".jsonl"] = log

    evidence("neb", src.parent, src.raw, src.neb)
    evidence("curvature", src.stencil, src.logs[0], src.peak)
    evidence("curvature", src.probe, src.logs[1], src.peak, "probes", "probe_")
    for folder, job, log, side in zip(
        ("negative", "positive"), src.plan[1], logs, result["sides"], strict=True
    ):
        evidence(folder, job, log, side)
        files[f"{folder}/trajectory.xyz"] = trajectory(side)
    seed = src.seed
    source = {
        k: seed[k]
        for k in ("kind", "formula", "method", "direction", "atoms", "archive_sha256", "a", "b")
        if k in seed
    }
    files["review.json"] = encode(
        {
            "schema": "molweave.path-descent/1",
            "version": __version__,
            "source": source,
            "coordinate_unit": "angstrom",
            "peak": src.peak,
            "result": result,
        }
    )
    files.update(tables(result, logs))
    files["report.html"] = _html(result, path_report._SOURCES[seed["kind"]])
    return review_zip(
        files,
        "path-descent",
        commit=build_commit(),
        matched=result["matched"],
        neb_log_sha256=src.neb["log_sha256"],
        curvature_log_sha256=src.peak["log_sha256"],
        descent_log_sha256=[s["log_sha256"] for s in result["sides"]],
    )
