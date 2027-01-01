"""Self-contained CI-NEB evidence and offline summary."""

import csv
import io
from hashlib import sha256
from html import escape

from . import __version__, path_geometry, path_neb_runner, path_report
from .compute import _path_budget
from .review_archive import build_commit, review_zip
from .storage import encode

LABELS = {
    "converged": "达到本次力阈值",
    "step_limit": "达到步数上限，未收敛",
}
METHOD = (
    "固定起点 A 和对齐后的终点 B。相邻图像在当前帧做等权、无反射刚体叠合。"
    "改进切线按相邻能量变化选上坡方向，在极值附近偏向能量较高的一侧。"
    "真实力 F = −∇E。移除整体平移和转动后记为 f，单位切线为 τ。"
    "普通内点带力为 f − (f·τ)τ + k(d₊ − d₋)τ，d 为相邻 3N 维位移长度。"
    "爬山图像用 f − 2(f·τ)τ，无弹簧。"
    "每个力值取逐原子三维向量长度的最大值。两端不定义带力。"
)


def _table(rows):
    buf = io.StringIO(newline="")
    writer = csv.DictWriter(buf, fieldnames=list(rows[0]))
    writer.writeheader()
    writer.writerows(rows)
    return buf.getvalue().encode("utf-8-sig")


def _curve(r):
    ys = [[f["relative_a_kj_mol"] for f in r[stage]] for stage in ("initial", "frames")]
    lo, hi = min(map(min, ys)), max(map(max, ys))
    if hi == lo:
        lo, hi = lo - 1, hi + 1
    n = len(ys[0])

    def y(v):
        return 282 - 216 * ((v - lo) / (hi - lo))

    def x(i):
        return 116 + i * 532 / (n - 1)

    out = [
        '<svg xmlns="http://www.w3.org/2000/svg" role="img" viewBox="0 0 690 340">',
        "<title>相对 A 的能量，初值和末轮，单位 kJ/mol</title>",
        '<text x="16" y="28">相对 A（kJ/mol）</text>',
    ]
    for j in range(5):
        v = lo + (hi - lo) * j / 4
        out.append(
            f'<path stroke="#c4d0dc" d="M108 {y(v)}h560"/>'
            f'<text x="102" y="{y(v) + 5}" text-anchor="end">{v:.5g}</text>'
        )
    out.append(f'<path stroke="#657681" d="M108 {y(0)}h560"/>')
    for i in range(n):
        out.append(f'<text x="{x(i)}" y="306" text-anchor="middle">{i + 1}</text>')
    out.append('<text x="365" y="333" text-anchor="middle">图像编号（含两端）</text>')
    for j, (color, label) in enumerate((("#8b490d", "初值"), ("#03635a", "末轮"))):
        dash = "6,4" if j == 0 else "none"
        legend = 386 + j * 128
        points = " ".join(f"{x(i)},{y(v)}" for i, v in enumerate(ys[j]))
        out.append(
            f'<g stroke="{color}" stroke-width="2.5" fill="none" stroke-dasharray="{dash}">'
            f'<path d="M{legend} 22h36"/><polyline points="{points}"/></g>'
            f'<text x="{legend + 43}" y="28">{label}</text>'
        )
        for i, v in enumerate(ys[j]):
            radius = 6 if j == 0 else 4
            out.append(f'<circle cx="{x(i)}" cy="{y(v)}" r="{radius}" fill="{color}"/>')
    return "".join(out) + "</svg>"


def _html(r, seed):
    cfg = r["config"]
    peak = r["peak_index"]
    headline = "未报告相对势垒候选"
    if r["forward_kj_mol"] is not None:
        headline = (
            f"相对势垒候选 · A → B {r['forward_kj_mol']:+.6f} kJ/mol，"
            f"B → A {r['reverse_kj_mol']:+.6f} kJ/mol"
        )
    rows = []
    for a, b in zip(r["initial"], r["frames"], strict=True):
        idx = b["index"]
        mark = ' class="peak"' if idx == peak else ""
        band = "—" if b["band_max_ev_angstrom"] is None else f"{b['band_max_ev_angstrom']:.6g}"
        phi = "—" if b["dihedral_deg"] is None else f"{b['dihedral_deg']:+.3f}"
        rows.append(
            f"<tr{mark}><th>{idx}</th><td>{a['relative_a_kj_mol']:+.6f}</td>"
            f"<td>{b['relative_a_kj_mol']:+.6f}</td><td>{b['relative_b_kj_mol']:+.6f}</td>"
            f"<td>{b['energy_eh']}</td><td>{b['true_max_ev_angstrom']:.6g}</td>"
            f"<td>{band}</td><td>{phi}</td></tr>"
        )
    notices = "".join(f"<li>{escape(w)}</li>" for w in r["warnings"] + r["limits"])
    label = path_report._SOURCES[seed["kind"]]
    return f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">
<title>气相构象能量路径 · 机理谱</title>
<style>body{{margin:auto;padding:20px;max-width:68rem;color:#172a37;font:16px/1.6 system-ui;overflow-wrap:anywhere}}
h1{{font-size:1.6rem}}h2{{font-size:1.2rem;color:#075750}}svg{{width:100%;max-width:46rem}}
div{{overflow:auto}}table{{width:100%;border-collapse:collapse;font-variant-numeric:tabular-nums}}
th,td{{border-bottom:1px solid #bdc9d4;text-align:right;padding:6px;white-space:nowrap}}
.peak{{font-weight:bold;background:#d9f6ee}}@media print{{div{{overflow:visible}}table{{font-size:8pt}}}}</style>
<h1>气相构象能量路径 · GFN2-xTB</h1>
<p>机理谱 MolWeave {__version__} · {escape(seed["formula"])} · {cfg["images"]} 帧 · {LABELS[r["reason"]]}</p>
<h2>{headline}</h2>
<p>最高内点为第 {peak} 帧。{r["steps"]} 次更新，{r["evaluations"]} 次梯度计算。末轮最大带力 {r["max_force_ev_angstrom"]:.7g} eV/Å。</p>
<ul>{notices}</ul>{_curve(r)}
<p>初值和末轮均相对固定 A。连线仅帮助阅读离散数值。调整后，同号内点的位置通常已变。下表能量差用 kJ/mol，力用 eV/Å，末列为所选四编号的二面角，无选择或无定义时留空。</p>
<div><table><thead><tr><th>帧</th><th>初值−A</th><th>末轮−A</th><th>末轮−B</th><th>末轮 Eh</th><th>真实力</th><th>带力</th><th>角 °</th></tr></thead>
<tbody>{"".join(rows)}</tbody></table></div>
<h2>怎样复核</h2><p>{label} 原子按同号对应，化学连接与等价原子须自行核实。单重态，电荷 0。</p>
<p>{METHOD}</p>
<p>tblite {r["versions"]["tblite"]}，精度参数 {cfg["accuracy"]}，每点最多 {cfg["max_iter"]} 次 SCC。
FIRE 最大单原子位移 {cfg["max_step_angstrom"]} Å，k = {cfg["spring_ev_angstrom2"]} eV/Å²。
两端真实力分别小于 {cfg["endpoint_ev_angstrom"]} eV/Å 才开始。
普通带力低于 {cfg["neb_ev_angstrom"]} eV/Å 后切换。末轮带力和爬山点真实力均须小于 {cfg["ci_ev_angstrom"]} eV/Å。
1 Eh = {r["eh_kj_mol"]} kJ/mol，1 bohr = {cfg["bohr_angstrom"]} Å。</p>
<p>对读 A.xyz、B.xyz、initial.xyz 和 path.xyz（Å）。review.json 含逐原子数值，job.json 与 events.jsonl 保留输入与原始数值输出，steps.csv 记录每步。先用 SHA256SUMS 核对内容。分享前请确认有权提供坐标。</p>
<p>方法出处 · 改进切线 DOI 10.1063/1.1323224，爬山图像 DOI 10.1063/1.1329672。软件署名见包内说明。</p></html>""".encode()


def archive(seed, job, result, trace, raw):
    inputs = path_neb_runner.encode_job(job)
    if (
        result["input_sha256"] != sha256(inputs).hexdigest()
        or result["log_sha256"] != sha256(raw).hexdigest()
    ):
        raise ValueError("记录与当前路径不符，请重新核对。")
    source = {
        k: seed[k]
        for k in (
            "kind",
            "a",
            "b",
            "formula",
            "electrons",
            "alignment",
            "atoms",
            "method",
            "direction",
            "moving",
            "turn_deg",
            "warnings",
            "radii_angstrom",
            "bonds",
        )
    }
    if "archive_sha256" in seed:
        source["archive_sha256"] = seed["archive_sha256"]
    document = {
        "schema": "molweave.path-neb/1",
        "version": __version__,
        "source": source,
        "budget": _path_budget.estimate(job["numbers"]),
        "raw_log_bytes": len(raw),
        "mapping": "same-index-1-based",
        "alignment_rule": "B_aligned = B @ rotation + translation",
        "length_unit": "angstrom",
        "method_note": METHOD,
        "result": result,
    }
    files = {
        "job.json": inputs,
        "events.jsonl": raw,
        "report.html": _html(result, seed),
        "review.json": encode(document),
        "steps.csv": _table(trace),
    }
    for side in "ab":
        files[side.upper() + ".xyz"] = path_geometry.coordinates(seed[side]["atoms"]).encode()
    rows = []
    for key, name in (("initial", "initial.xyz"), ("frames", "path.xyz")):
        files[name] = "".join(path_geometry.coordinates(f["atoms"]) for f in result[key]).encode()
        rows.extend(
            {"stage": key, **{k: v for k, v in frame.items() if not isinstance(v, list)}}
            for frame in result[key]
        )
    files["frames.csv"] = _table(rows)
    return review_zip(
        files,
        "path-neb",
        commit=build_commit(),
        converged=result["converged"],
        input_sha256=result["input_sha256"],
        log_sha256=result["log_sha256"],
    )
