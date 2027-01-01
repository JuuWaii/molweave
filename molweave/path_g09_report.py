"""Compare like quantities and publish only reconstructed inputs and typed observations."""

from __future__ import annotations

from decimal import Decimal
from html import escape

from . import __version__, path_exchange
from ._report_zip import MIB, Invalid, require
from .compute import _g09_exchange, _g09_path, _g09_print
from .compute._common import EH_KJ
from .path_neb_report import _table
from .review_archive import build_commit, review_zip
from .storage import encode

_LABEL = {"A": "落点 A", "peak": "峰帧", "B": "落点 B"}
_TEST = "合成格式测试，未执行 Gaussian。"
_LIMITS = "只核对原件与标准输出的内部一致性，无法认证来源或实际执行。三份固定几何单点不能证明过渡态、IRC、真实势垒、自由能或速率。"


def compare(frames):
    """Keep G09 printed precision through subtraction. Never subtract unlike total energies."""
    by_role = {f["role"]: f for f in frames}
    xtb = {r: Decimal(str(f["energy_eh"])) for r, f in by_role.items()}
    g09 = {r: Decimal(f["energy_printed_eh"]) for r, f in by_role.items()}
    factor = Decimal(str(EH_KJ))
    warnings = []
    differences = []
    changed = False
    for left, right in (("B", "A"), ("peak", "A"), ("peak", "B")):
        x, g = (factor * (m[left] - m[right]) for m in (xtb, g09))
        changed |= x.compare(0) != g.compare(0)
        near = [name for name, v in (("GFN2-xTB", x), ("Gaussian 09", g)) if abs(v) < 1]
        if near:
            warnings.append(
                f"{'、'.join(near)} 中{_LABEL[left]}与{_LABEL[right]}相差不足 1 kJ/mol，勿据此判定高低。"
            )
        row = {"xtb_kj_mol": float(x), "g09_kj_mol": float(g), "shift_kj_mol": float(g - x)}
        differences.append(dict(left=left, right=right, **row))
        if right == "A":
            by_role[left].update(row)
    by_role["A"].update(xtb_kj_mol=0.0, g09_kj_mol=0.0, shift_kj_mol=0.0)
    conclusion = "至少一对构型的相对高低或并列情况发生变化。" if changed else "两列读数的高低关系相同。"
    if warnings:
        conclusion += "有读数很接近，显示顺序不代表可分辨。"
    conclusion += (
        "请先看 B 相对 A 的变化，再看峰帧相对两侧的变化。两列各以自己的 A 为零，只比较相对量。"
    )
    return {
        "xtb_order": sorted(xtb, key=xtb.get),
        "g09_order": sorted(g09, key=g09.get),
        "order_changed": changed,
        "near_zero_kj_mol": 1,
        "warnings": warnings,
        "differences": differences,
        "interpretation": conclusion,
    }


def review(report, logs):
    # report comes only from end_replay.check, not a browser-provided JSON projection.
    inputs = path_exchange.inputs(report)
    seed = report["descent"]["seed"]
    try:
        parsed, synthetic = _g09_path.read(inputs, logs, seed["electrons"])
    except _g09_print.Invalid as exc:
        raise Invalid(str(exc)) from None
    return projection(report, inputs, parsed, synthetic), inputs, parsed


def projection(report, inputs, parsed, synthetic):
    """Derive the same three rows from a fresh read or verified, sanitized evidence."""
    seed = report["descent"]["seed"]
    frames = []
    for (row, _, _, _), evidence in zip(inputs, parsed, strict=True):
        frames.append(
            dict(
                row,
                g09_eh=evidence["energy_eh"],
                **{
                    k: evidence[k]
                    for k in (
                        "title",
                        "xyz_sha256",
                        "gjf_sha256",
                        "log_index",
                        "log_sha256",
                        "cycles",
                        "conv",
                        "energy_printed_eh",
                        "max_error_angstrom",
                        "archive_energy_eh",
                        "archive_rmsd",
                        "iterations",
                        "title_line",
                        "orientation_line",
                        "scf_line",
                        "archive_line",
                    )
                },
            )
        )
    result = dict(
        sha256=report["sha256"],
        package_version=report["package_version"],
        descent_zip_sha256=report["descent"]["sha256"],
        assignment=report["result"]["assignment"],
        source=path_exchange.source_evidence(report),
        revision=parsed[0]["revision"],
        atoms_count=seed["atoms_count"],
        electrons=seed["electrons"],
        basis_functions=parsed[0]["basis_functions"],
        route=_g09_exchange.ROUTE,
        frames=frames,
        synthetic=synthetic,
        **compare(frames),
    )
    if synthetic:
        result["warnings"].insert(0, _TEST)
        result["interpretation"] = _TEST + result["interpretation"]
    return result


def _html(result, version):
    def order(method):
        return " → ".join(_LABEL[r] for r in result[method + "_order"])

    notes = "".join(f"<p><strong>{escape(s)}</strong></p>" for s in result["warnings"])
    rows, sources = "", ""
    for f in result["frames"]:
        label = _LABEL[f["role"]]
        location = (
            f"路径图像 {f['image']}"
            if f["image"]
            else ("负侧" if f["sign"] < 0 else "正侧") + f"第 {f['step']} 步"
        )
        rows += f"""<tr><th>{label} · {location}</th><td>{f["energy_eh"]}</td>
        <td>{f["energy_printed_eh"]}</td><td>{f["cycles"]}</td><td>{f["conv"]}</td>
        <td>{f["max_error_angstrom"]:.5g}</td></tr>"""
        sources += f"""<h3>{label}</h3><p>输入 <code>{f["title"]}</code>。原日志中题行、坐标表、
        SCF Done、归档分别从第 {f["title_line"]}、{f["orientation_line"]}、{f["scf_line"]}、{f["archive_line"]} 行开始。</p>
        <p>日志 SHA-256 <code>{f["log_sha256"]}</code><br>GJF SHA-256 <code>{f["gjf_sha256"]}</code></p>"""
    diffs = "".join(
        f"""<tr><th>{_LABEL[f["left"]]} − {_LABEL[f["right"]]}</th>
        <td>{f["xtb_kj_mol"]:+.10g}</td><td>{f["g09_kj_mol"]:+.10g}</td><td>{f["shift_kj_mol"]:+.10g}</td></tr>"""
        for f in result["differences"]
    )
    return f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>三点电子能核对 · 机理谱</title><style>
body{{max-width:68rem;margin:3% auto;padding:0 4%;font:1rem/1.65 system-ui;color:#1b3543}}
h1,h2,strong{{color:#065951}}div{{overflow:auto}}table{{border-collapse:collapse;width:100%}}
td,th{{padding:.6em;text-align:right;white-space:nowrap;border-bottom:1px solid #7b929b}}
td{{font-variant-numeric:tabular-nums}}code{{overflow-wrap:anywhere}}h3{{break-after:avoid}}
@media print{{body{{font-size:10pt}}table{{font-size:8pt}}div{{overflow:visible}}}}
</style><h1>三点电子能核对</h1>{notes}
<p>{escape(result["interpretation"])}</p>
<p>从低到高，GFN2-xTB 为 <b>{order("xtb")}</b>，Gaussian 09 为 <b>{order("g09")}</b>。相等时沿用帧序。</p>
<h2>每一行按左侧减右侧 · kJ/mol</h2>
<div><table><thead><tr><th>方向</th><th>GFN2-xTB</th><th>Gaussian 09</th><th>后列差值减前列差值</th></tr></thead>
<tbody>{diffs}</tbody></table></div>
<p>两列均用本列总能相减，再乘 {EH_KJ} kJ/mol 每 Eh。改变方法与基组可能改变读数，不能将差异单独归给某一近似。</p>
<h2>同一组原始几何 · 气相中性单重态</h2><p>Gaussian 09 Rev. {result["revision"]}，
{result["atoms_count"]} 原子，{result["electrons"]} 电子，{result["basis_functions"]} 个基函数。
<code>{result["route"]}</code>。PBE1PBE 对应 PBE0，网格和实现与其它程序可能不同。</p>
<div><table><thead><tr><th>原件位置</th><th>xTB / Eh</th><th>G09 / Eh</th><th>SCF 轮数</th><th>Conv</th>
<th>最大分量偏差 / Å</th></tr></thead><tbody>{rows}</tbody></table></div>
<p>偏差比较 Input orientation 与交接输入，限 0.000000500001 Å。所有坐标保留原顺序。
请核对电荷、自旋与几何是否适合问题。{_LIMITS}</p>
<h2>回到原件</h2><p>机理谱 {version} · 原包 {result["package_version"]} · 负、正侧依次对应 {result["assignment"]}。
末态频率 ZIP 的 SHA-256 <code>{result["sha256"]}</code>。原日志请另行妥善保管。
A、peak、B 各目录含重建的 GJF、XYZ 和筛取的数值证据。详见 frames.json 和 SHA256SUMS。</p>
{sources}<p>分享前检查坐标、能量与摘要的使用权限。请保留随包许可和 software 署名。</p></html>""".encode()


def members(result, inputs, parsed, version):
    # Never publish selection order. The same verified files yield the same archive.
    frames = [{k: v for k, v in f.items() if k != "log_index"} for f in result["frames"]]
    record = dict(
        result,
        frames=frames,
        schema="molweave.path-g09/1",
        version=version,
        eh_to_kj_mol=EH_KJ,
        relative_to="A",
        shift="G09 difference - GFN2-xTB difference",
        limits=_LIMITS,
    )
    files = {
        "report.html": _html(record, version),
        "frames.json": encode(record),
        "frames.csv": _table(
            [
                dict(synthetic=result["synthetic"], **{k: v for k, v in f.items() if k != "iterations"})
                for f in frames
            ]
        ),
        "differences.csv": _table(
            [dict(synthetic=result["synthetic"], **d) for d in result["differences"]]
        ),
    }
    for (row, xyz, _, gjf), data in zip(inputs, parsed, strict=True):
        folder = row["role"] + "/"
        files[folder + "geometry.xyz"] = xyz
        files[folder + "single.gjf"] = gjf
        evidence = {k: v for k, v in data.items() if k != "log_index"}
        files[folder + "evidence.json"] = encode(
            dict(
                evidence,
                synthetic=result["synthetic"],
                source_sha256=result["sha256"],
                role=row["role"],
                iteration_columns=["cycle", "energy_eh", "rms_dp", "max_dp"],
                tight_rms=1e-8,
                tight_max=1e-6,
                tight_energy_eh=1e-6,
                max_cycles=128,
            )
        )
    return files


def archive(result, inputs, parsed):
    files = members(result, inputs, parsed, __version__)
    blob = review_zip(
        files,
        "path-g09",
        commit=build_commit(),
        minima_zip_sha256=result["sha256"],
        descent_zip_sha256=result["descent_zip_sha256"],
        synthetic=result["synthetic"],
    )
    require(len(blob) <= 2 * MIB, "三点核对记录超限。")
    return blob
