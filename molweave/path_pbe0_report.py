"""Deterministic offline copy of the independently verified three-point calculation."""

from html import escape

from . import __version__
from ._report_zip import MIB, require
from .compute._common import EH_KJ
from .path_neb_report import _table
from .path_pbe0_runner import ROLES
from .review_archive import build_commit, review_zip
from .storage import encode


def _html(result, version):
    cfg = result["config"]
    versions = result["versions"]

    def order(key):
        return " → ".join(result[key]).replace("peak", "峰帧")

    rows = ""
    for f in result["frames"]:
        label = {"A": "落点 A", "peak": "离散峰帧", "B": "落点 B"}[f["role"]]
        loc = (
            f"路径第 {f['image']} 帧"
            if f["image"]
            else ("负侧" if f["sign"] < 0 else "正侧") + f"第 {f['step']} 步"
        )
        rows += f"""<tr><th>{label}<br>{loc}</th><td>{f["energy_eh"]}</td><td>{f["pbe0_eh"]}</td>
        <td>{f["xtb_kj_mol"]:+.8f}</td><td>{f["pbe0_kj_mol"]:+.8f}</td>
        <td>{f["shift_kj_mol"]:+.8f}</td><td>{f["cycles"]} / {f["grid_points"]} / {f["trace_ds"]:.9f}</td></tr>"""
    warnings = "".join(f"<p><strong>{escape(w)}</strong></p>" for w in result["warnings"])
    return f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none';style-src 'unsafe-inline'">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>三点相对电子能 · MolWeave 机理谱</title>
<style>body{{font:1rem/1.65 system-ui;margin:3vw auto;padding:0 4%;max-width:76rem;color:#16304a}}
div{{overflow:auto}}table{{border-collapse:collapse;font-variant-numeric:tabular-nums}}
td,th{{padding:.6em;text-align:right;border-bottom:1px solid #889aaa}}td{{white-space:nowrap}}
h1,h2,strong{{color:#005b61}}code{{overflow-wrap:anywhere}}
@media print{{table{{font-size:8pt}}td,th{{padding:.3em}}div{{overflow:visible}}}}</style>
<h1>三点相对电子能</h1>
<p>按读数由低到高，GFN2-xTB 为 <b>{order("xtb_order")}</b>，PBE0 为 <b>{order("pbe0_order")}</b>。
相同读数沿用帧顺序。两种方法分别以自己的落点 A 为零。</p>{warnings}
<div><table><thead><tr><th>原件位置</th><th>xTB<br>Eh</th><th>PBE0<br>Eh</th>
<th>xTB 相对值<br>kJ/mol</th><th>PBE0 相对值<br>kJ/mol</th><th>相对值变化<br>kJ/mol</th>
<th>PBE0 已收敛<br>轮数 / 网格点 / Tr(DS)</th></tr></thead><tbody>{rows}</tbody></table></div>
<p>每一相对值 =（该帧 − 同方法 A）× {EH_KJ} kJ/mol 每 Eh。变化 = PBE0 相对值 − xTB 相对值。
不要跨方法直接相减绝对能量。1 kJ/mol 仅为接近提示线，不代表精度或误差条。未舍入数值见 frames.json 与 frames.csv。</p>
<h2>同一批固定坐标</h2>
<p>原包指派 {result["assignment"]} 按负侧、正侧读。落点取各自最后接受步，峰帧取通过曲率核查的离散内点。
{cfg["atoms_count"]} 原子，{cfg["electrons"]} 电子，气相中性单重态，原顺序 Å 坐标，无对称性。
RKS PBE0 / 6-31G(d,p)，5D 球谐，{cfg["basis_functions"]} 个基函数，网格 3，
SCF 能量容差 10⁻¹⁰ Eh，上限 80 轮，单线程，无密度拟合、显式色散或溶剂修正。
方法和基组对应三点 Gaussian 09 输入，积分网格、收敛设置与实现不同。</p>
<p>PySCF {versions["pyscf"]}，libxc {versions["libxc"]}，NumPy {versions["numpy"]}，SciPy {versions["scipy"]}。
A、peak、B 目录依次提供原坐标、输入、结果和受控日志。output.log 含设置、原生 SCF 数值行与结果摘要，省去环境路径。
闭壳层和原子对应仍须人工核实。收敛不保证最低电子解。未做 PBE0 优化或频率计算，
不能据此确认过渡态、IRC、真实势垒、自由能或速率。</p>
<h2>回查来源</h2><p>末态频率原包 {result["package_version"]} 的 SHA-256<br><code>{result["sha256"]}</code></p>
<p>内层两侧松弛 ZIP 的 SHA-256<br><code>{result["descent_zip_sha256"]}</code></p>
<p>须另存对应的原包。重放只检查原包自洽性，不能验证来源真伪。文件摘要见 SHA256SUMS。
MolWeave 机理谱 {version} · MolWeave contributors · 许可与署名见 LICENSE、NOTICE 和 software/。</p></html>
""".encode()


def members(plan, evidence, result, version):
    """Regenerate the complete scientific payload of this version of the report."""
    rows = [{k: v for k, v in f.items() if k != "scf_history_eh"} for f in result["frames"]]
    files = {
        "frames.json": encode(
            dict(
                result,
                schema="molweave.path-pbe0/1",
                version=version,
                eh_to_kj_mol=EH_KJ,
                relative_to="A",
                shift="PBE0 relative - GFN2-xTB relative",
            )
        ),
        "frames.csv": _table(rows),
        "report.html": _html(result, version),
    }
    for role, payload, xyz, receipt in zip(ROLES, plan.inputs, plan.geometries, evidence, strict=True):
        files[f"{role}/geometry.xyz"] = xyz
        files[f"{role}/job.json"] = payload
        for name in ("result.json", "output.log"):
            files[f"{role}/{name}"] = receipt[name]
    return files


def archive(plan, evidence, result):
    files = members(plan, evidence, result, __version__)
    blob = review_zip(
        files,
        "path-pbe0",
        commit=build_commit(),
        minima_zip_sha256=result["sha256"],
        descent_zip_sha256=result["descent_zip_sha256"],
    )
    require(len(blob) <= 2 * MIB, "超过三点结果包大小限制。")
    return blob
