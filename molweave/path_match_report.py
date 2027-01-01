"""Same-source three-point comparison. Absolute energies never cross methods."""

from __future__ import annotations

from decimal import Decimal
from html import escape
from itertools import pairwise

from . import __version__, path_exchange, path_match_audit
from ._report_zip import MIB, digest, require
from .compute._common import EH_KJ
from .path_neb_report import _table
from .review_archive import build_commit, review_zip
from .storage import encode

_NAMES = {"xtb": "GFN2-xTB", "pyscf": "PySCF", "g09": "Gaussian 09"}
_ROLE = {"A": "A", "peak": "峰帧", "B": "B"}
_PAIRS = (("B", "A"), ("peak", "A"), ("peak", "B"))
_TEST = "含合成格式测试，未执行 Gaussian。请勿将这些读数用于研究。"


def _loc(f):
    if f["role"] == "peak":
        return f"路径图像 {f['image']}"
    return ("负侧" if f["sign"] < 0 else "正侧") + f"第 {f['step']} 步"


def _frames(inputs, verified):
    rows = []
    for frame, xyz, _title, _gjf in inputs:
        i = frame["frame"]
        eh, cycles, evidence = {"xtb": str(frame["energy_eh"])}, {}, {}
        for key, (_, measured) in verified.items():
            f = measured[i]
            require(f["role"] == frame["role"] and f["xyz_sha256"] == digest(xyz))
            eh[key] = str(f["pbe0_eh"]) if key == "pyscf" else f["energy_printed_eh"]
            cycles[key] = f["cycles"]
            evidence[key] = f["output_sha256" if key == "pyscf" else "log_sha256"]
        rows.append(dict(frame, xyz_sha256=digest(xyz), eh=eh, cycles=cycles, evidence_sha256=evidence))
    return rows


def compare(frames):
    """Three signed gaps per column, using unrounded values even for changes of gaps."""
    methods = list(frames[0]["eh"])
    numbers = {f["role"]: {k: Decimal(v) for k, v in f["eh"].items()} for f in frames}
    factor = Decimal(str(EH_KJ))
    orders = {k: sorted(numbers, key=lambda role: numbers[role][k]) for k in methods}
    for f in frames:
        v = numbers[f["role"]]
        f["relative"] = {k: float((v[k] - numbers["A"][k]) * factor) for k in methods}
    differences, warnings = [], []
    changed = False
    for left, right in _PAIRS:
        gaps = {k: (numbers[left][k] - numbers[right][k]) * factor for k in methods}
        shifts = {k: float(gaps[k] - gaps["xtb"]) for k in methods[1:]}
        delta = float(gaps["g09"] - gaps["pyscf"]) if len(methods) == 3 else None
        differences.append(
            {
                "left": left,
                "right": right,
                "values": {k: float(v) for k, v in gaps.items()},
                "shifts": shifts,
                "g09_minus_pyscf": delta,
            }
        )
        close = [_NAMES[k] for k, v in gaps.items() if abs(v) < 1]
        pair = f"{_ROLE[left]}−{_ROLE[right]}"
        if close:
            warnings.append(f"{pair} 在{'、'.join(close)} 中相差不足 1 kJ/mol，请勿据此断言高低。")
        if len({v.compare(0) for v in gaps.values()}) > 1:
            changed = True
            warnings.append(f"{pair} 的符号或并列关系有变化，请检查电子态、收敛和积分设置。")
    text = "至少一对构型的相对高低或并列关系发生变化。" if changed else "各列的相对高低关系一致。"
    if any(abs(v) < 1 for d in differences for v in d["values"].values()):
        text += "有接近的读数，1 kJ/mol 只作读图提醒。"
    text += "B−A 为正表示在该列下 B 的电子能更高。峰帧是路径上的离散构型。"
    if len(methods) == 3:
        text += "两程序之差为 Gaussian 09 的同向差值减去 PySCF 的同向差值。"
    return {
        "orders": orders,
        "order_changed": changed,
        "warnings": warnings,
        "interpretation": text,
        "near_zero_kj_mol": 1,
        "differences": differences,
    }


def review(report, blobs):
    inputs = path_exchange.inputs(report)
    verified = path_match_audit.verify(report, inputs, blobs)
    reports = [info for info, _ in verified.values()]
    synthetic = any(r["synthetic"] for r in reports)
    frames = _frames(inputs, verified)
    summary = compare(frames)
    if synthetic:
        notice = (
            _TEST
            if any(r["method"] == "g09" and r["synthetic"] for r in reports)
            else "含 PySCF 合成格式测试，未执行 PySCF。请勿将这些读数用于研究。"
        )
        summary["warnings"].insert(0, notice)
        summary["interpretation"] = notice + summary["interpretation"]
    limits = [
        "只检查包内记录与同一原件是否一致。未重算电子结构，无签名不能认证来源或真实执行。",
        "各列都以自己的 A 为零。气相固定几何电子能不能证明过渡态、IRC、势垒、速率或热力学结论。",
    ]
    if "pyscf" in verified:
        limits.append("PySCF 复核了三份输入、受控输出、网格、电子数和收敛轨迹。请另核实电子解。")
    if "g09" in verified:
        limits.append(
            "Gaussian 09 仅核对净化证据，包内没有原日志。需确认原打印时，请重新核对三份日志。"
        )
    if len(reports) == 2:
        limits.append(
            "虽都标注 PBE0 / 6-31G(d,p) 5D，PySCF 网格 3 与 Gaussian 09 UltraFine、收敛准则和程序实现不能视为等价。"
        )
    seed = report["descent"]["seed"]
    result = dict(
        sha256=report["sha256"],
        package_version=report["package_version"],
        descent_zip_sha256=report["descent"]["sha256"],
        assignment=report["result"]["assignment"],
        atoms_count=seed["atoms_count"],
        electrons=seed["electrons"],
        reports=reports,
        synthetic=synthetic,
        frames=frames,
        limits=limits,
        **summary,
    )
    return result, path_exchange.source_evidence(report)


def archive(result, source):
    reports = [{k: v for k, v in r.items() if k != "index"} for r in result["reports"]]
    record = dict(
        result,
        reports=reports,
        source=source,
        version=__version__,
        schema="molweave.path-match/1",
        eh_to_kj_mol=EH_KJ,
        relative_to="A",
        coordinate_unit="angstrom",
        differences_unit="kJ/mol",
        shifts="method gap - GFN2-xTB gap",
    )
    frames, gaps = [], []
    for f in record["frames"]:
        for key, value in f["eh"].items():
            frames.append(
                {
                    "synthetic": result["synthetic"],
                    "frame": f["frame"],
                    "role": f["role"],
                    "position": _loc(f),
                    "method": key,
                    "energy_eh": value,
                    "relative_to_A_kj_mol": f["relative"][key],
                    "cycles": f["cycles"].get(key),
                    "xyz_sha256": f["xyz_sha256"],
                    "output_sha256": f["evidence_sha256"].get(key),
                }
            )
    for d in record["differences"]:
        gaps.append(
            dict(
                synthetic=result["synthetic"],
                left=d["left"],
                right=d["right"],
                **{k + "_kj_mol": v for k, v in d["values"].items()},
                **{k + "_minus_xtb_kj_mol": v for k, v in d["shifts"].items()},
                g09_minus_pyscf_kj_mol=d["g09_minus_pyscf"],
            )
        )
    svg = figure(record)
    files = {
        "comparison.svg": svg.encode(),
        "comparison.json": encode(record),
        "frames.csv": _table(frames),
        "differences.csv": _table(gaps),
        "report.html": _html(record, svg),
    }
    blob = review_zip(
        files,
        "path-match",
        commit=build_commit(),
        minima_zip_sha256=result["sha256"],
        result_sha256=[r["sha256"] for r in reports],
        synthetic=result["synthetic"],
    )
    require(len(blob) <= 2 * MIB, "核对结果过大，无法安全生成。")
    return blob


def _fmt(value):
    if value == 0:
        return "0"
    if abs(value) < 0.001 or abs(value) >= 10000:
        return f"{value:+.3e}"
    return f"{value:+.4f}"


def figure(record):
    """One linear, zero-inclusive scale for all methods. No implied path between samples."""
    colors = {"xtb": "#0b726a", "pyscf": "#374ab2", "g09": "#a63d15"}
    methods = list(record["orders"])
    gaps = record["differences"]
    values = [v for d in gaps for v in d["values"].values()]
    lo, hi = min(0, *values), max(0, *values)
    if lo == hi:
        lo, hi = -1, 1

    def x(v):
        return 110 + 146 * ((v - lo) / (hi - lo))

    top, spacing = 108, 38 + 30 * len(methods)
    bottom = top + spacing * len(gaps)
    height = bottom + 104
    label = (
        "含合成格式测试 · 请勿用于研究"
        if record["synthetic"]
        else "气相 · 固定几何 · 各列独立以 A 为零"
    )
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="380" height="{height}" style="max-width:min(100%,31rem);height:auto" viewBox="0 0 380 {height}" role="img" aria-labelledby="title description">',
        '<title id="title">三点电子能差 · kJ/mol</title>',
        f'<desc id="description">{label}。横向线性轴，虚线表示零。每组按左侧减右侧，不连成轨迹。</desc>',
        f'<rect width="380" height="{height}" fill="#ffffff"/>',
        '<g font-family="sans-serif" fill="#102f42" font-size="14">',
        '<text x="16" y="30" font-size="20" font-weight="bold">三点电子能差 · kJ/mol</text>',
        f'<text x="16" y="55" fill="#904119">{label}</text>',
        '<text x="16" y="82">左减右</text>',
        '<text x="364" y="82" text-anchor="end">读数</text>',
        '<path d="M110 90 H256 M110 86 v8 M256 86 v8" stroke="#586c7a"/>',
        f'<text x="110" y="82" font-size="12">{_fmt(lo)}</text>',
        f'<text x="256" y="82" text-anchor="end" font-size="12">{_fmt(hi)}</text>',
    ]
    zero = x(0)
    for i, d in enumerate(gaps):
        start = top + i * spacing
        title = _ROLE[d["left"]] + " − " + _ROLE[d["right"]]
        parts.append(f'<text x="16" y="{start + 13}" font-size="16" font-weight="bold">{title}</text>')
        parts.append(
            f'<path d="M{zero:.6f} {start + 20} v{len(methods) * 30}" stroke="#526174" stroke-dasharray="4 3"/>'
        )
        for j, key in enumerate(methods):
            value = d["values"][key]
            point, y = x(value), start + 35 + j * 30
            parts.append(
                f'<g fill="{colors[key]}"><text x="16" y="{y + 5}">{_NAMES[key]}</text>'
                f'<line x1="{zero:.6f}" x2="{point:.6f}" y1="{y}" y2="{y}" stroke="{colors[key]}" stroke-width="3"/>'
                f'<circle cx="{point:.6f}" cy="{y}" r="4"><title>{title} · {_NAMES[key]} · {value} kJ/mol</title></circle>'
                f'<text x="364" y="{y + 5}" text-anchor="end">{_fmt(value)}</text></g>'
            )
        parts.append(f'<path d="M16 {start + spacing - 9} H364" stroke="#d6e2e3"/>')
    parts.extend(
        [
            f'<text x="16" y="{bottom + 13}" font-size="13">虚线为零 · 同一比例 · 峰帧为离散图像</text>',
            f'<text x="16" y="{bottom + 36}" font-size="13">PBE0 / 6-31G(d,p) · 5D · 程序设置可能不同</text>',
            f'<text x="16" y="{bottom + 59}" font-size="13">只核对记录一致性，不据此判断势垒或速率。</text>',
            f'<text x="16" y="{bottom + 83}" font-size="12">MolWeave {__version__} · 原包 SHA-256 {record["sha256"][:16]}…</text>',
            "</g></svg>",
        ]
    )
    return "".join(parts)


def _html(record, svg):
    methods = record["orders"]
    totals_eh = {f["role"]: f["eh"] for f in record["frames"]}
    rankings = []
    for key, order in methods.items():
        text = _ROLE[order[0]]
        for a, b in pairwise(order):
            tied = Decimal(totals_eh[a][key]) == Decimal(totals_eh[b][key])
            text += (" = " if tied else " → ") + _ROLE[b]
        rankings.append(f"<p>{_NAMES[key]}　{text}</p>")
    summary = "".join(rankings)
    notes = "".join(f"<li>{escape(t)}</li>" for t in record["warnings"] + record["limits"])
    labels = "".join(f"<th>{_NAMES[k]}</th>" for k in methods)
    totals = []
    for f in record["frames"]:
        cells = "".join(f"<td>{escape(f['eh'][k])}</td>" for k in methods)
        totals.append(f"<tr><th>{f['frame']} · {_ROLE[f['role']]} {_loc(f)}</th>{cells}</tr>")
    pair = len(methods) == 3
    gap_rows = []
    for d in record["differences"]:
        values = "".join(f"<td>{_fmt(d['values'][k])}</td>" for k in methods)
        extra = f"<td>{_fmt(d['g09_minus_pyscf'])}</td>" if pair else ""
        gap_rows.append(f"<tr><th>{_ROLE[d['left']]}−{_ROLE[d['right']]}</th>{values}{extra}</tr>")
    sources = "".join(
        f"<dt>{escape(info['engine'])} · 机理谱 {info['version']}</dt><dd>{info['sha256']}</dd>"
        for info in record["reports"]
    )
    return f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none';style-src 'unsafe-inline'">
<title>重看三点结果 · MolWeave</title>
<style>body{{margin:auto;padding:4%;max-width:64rem;font:1rem/1.65 system-ui,sans-serif;color:#173349}}
h1,h2{{color:#095951}}svg{{display:block;width:100%;height:auto;max-width:31rem;margin:auto}}
div{{overflow:auto}}table{{width:100%;border-collapse:collapse;font-variant-numeric:tabular-nums}}
th,td{{padding:.5rem;text-align:right;white-space:nowrap;border-bottom:1px solid #bed0d8}}
dd{{margin:0 0 1em;overflow-wrap:anywhere}}li{{margin-bottom:.6em}}
@media print{{div{{overflow:visible}}table{{font-size:8pt}}svg{{max-height:65vh}}}}</style>
<h1>同一条路径，三个构型</h1><p>{escape(record["interpretation"])}</p>
<h2>各列电子能由低到高</h2>{summary}<p>并列沿用原帧次序。每列独立以落点 A 为零。</p>
{svg}<h2>按左减右 · kJ/mol</h2>
<div><table><tr><th>构型</th>{labels}{"<th>G09 差 − PySCF 差</th>" if pair else ""}</tr>
{"".join(gap_rows)}</table></div>
<h2>原始电子能 · Eh</h2><div><table><tr><th>帧号与位置</th>{labels}</tr>{"".join(totals)}</table></div>
<p>末态指派 {record["assignment"]} 按负侧、正侧读。气相中性单重态，{record["atoms_count"]} 原子、{record["electrons"]} 个电子。
每列同向能差乘 {EH_KJ} kJ/mol 每 Eh。不可跨列相减绝对总能。表内差值为显示精度，
复算请用 comparison.json 的 eh 字符串及 frames.csv。各程序相对 xTB 的同向差变化见 differences.csv。</p>
<h2>如何复核</h2><ul>{notes}</ul>
<h2>原件 SHA-256</h2><dl><dt>末态频率 · 机理谱 {record["package_version"]}</dt><dd>{record["sha256"]}</dd>
<dt>两侧松弛</dt><dd>{record["descent_zip_sha256"]}</dd>{sources}</dl>
<p>原件与日志请另存。机理谱 MolWeave {__version__} · MolWeave contributors · 许可及引用见 LICENSE、NOTICE 和 software/。</p></html>""".encode()
