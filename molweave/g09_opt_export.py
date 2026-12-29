"""Self-contained, inert, quantitative review of a single Gaussian 09 Opt job."""

import csv
import io
from html import escape

from fastapi import Response

from . import __version__, attribution
from .compute._common import EH_KJ
from .compute._g09_optimization import KEYS
from .review_archive import build_commit, review_zip
from .storage import encode

_LABELS = ("最大力", "RMS 力", "最大位移", "RMS 位移")
_LINES = (
    "orientation_line",
    "first_atom_line",
    "last_atom_line",
    "basis_line",
    "scf_line",
    "step_line",
    "table_line",
)
_FIELDS = ("value", "threshold", "ratio", "flag", "line")
_STATUS = {"converged": "优化完成 · 正常结束", "exhausted": "步数耗尽 · 未收敛 · 仅供诊断"}


def _table(view):
    buf = io.StringIO(newline="")
    writer = csv.writer(buf)
    writer.writerow(
        [
            "step",
            "energy_eh",
            "delta_first_kj_mol",
            "delta_previous_kj_mol",
            *(f"{key}_{part}" for key in KEYS for part in _FIELDS),
            *_LINES,
            "job_status",
            "synthetic",
        ]
    )
    for s in view["steps"]:
        values = []
        for c in s["criteria"]:
            values.extend(
                [f"{c['value']:.6f}", f"{c['threshold']:.6f}", c["ratio"], c["flag"], c["line"]]
            )
        writer.writerow(
            [
                s["index"],
                s["energy_printed"],
                s["delta_first_kj_mol"],
                s["delta_previous_kj_mol"],
                *values,
                *(s[k] for k in _LINES),
                view["status"],
                view["synthetic"],
            ]
        )
    return buf.getvalue().encode("utf-8-sig")


def _origin(v):
    return "虚构教学示例" if v["synthetic"] else "外部日志"


def _figure(v, selected):
    """One linear scale per panel. Lines are guides between printed optimization steps."""
    steps = v["steps"]
    n = len(steps)
    label = _origin(v) + " · " + _STATUS[v["status"]]
    out = [
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1120 956" width="1120" height="956" role="img">',
        f"<title>Gaussian 09 优化诊断 · {label} · 选中步 {selected}</title>",
        "<desc>从上到下为相对首步能量、最大力、均方根力、最大位移与均方根位移的逐步变化。判据为原打印值除以阈值。</desc>",
        '<rect width="1120" height="956" fill="#fff"/>',
        '<g font-family="Arial, Microsoft YaHei, sans-serif" fill="#182c32" font-size="16">',
    ]

    def text(x, y, value, size=16, **kw):
        attrs = " ".join(f'{k}="{v}"' for k, v in kw.items())
        out.append(f'<text x="{x}" y="{y}" font-size="{size}" {attrs}>{escape(str(value))}</text>')

    def x(i):
        return 644 if n == 1 else 236 + 816 * (i - 1) / (n - 1)

    def rule(x1, y1, x2, y2, color, dash=""):
        out.append(
            f'<path d="M{x1:.3f} {y1:.3f} L{x2:.3f} {y2:.3f}" stroke="{color}" stroke-width="1.4" {dash}/>'
        )

    text(34, 40, "Gaussian 09 优化诊断", 26)
    text(415, 40, label, 21, fill="#ab381a" if v["status"] == "exhausted" else "#006657")
    text(
        34,
        75,
        f"{v['revision']}   {v['scf_method']} / {v['basis']}    电荷 {v['charge']}    多重度 {v['multiplicity']}    {v['atom_count']} 个原子",
    )
    text(
        34,
        108,
        f"选中第 {selected} / {n} 步    SCF {steps[selected - 1]['energy_printed']} Eh    ● YES    × NO    虚线为 1 倍阈值    各行纵轴独立",
    )
    for k, name in enumerate(("相对首步能量", *_LABELS)):
        color = "#20609b" if not k else "#06665b"
        top = 142 + 136 * k
        bottom = top + 94
        values = (
            [s["criteria"][k - 1]["ratio"] for s in steps]
            if k
            else [s["delta_first_kj_mol"] for s in steps]
        )
        lo = min(0, min(values))
        hi = max(1 if k else 0, max(values))
        if hi == lo:
            lo, hi = -1, 1

        def y(value, lo=lo, hi=hi, bottom=bottom):
            return bottom - (value - lo) * 94 / (hi - lo)

        text(34, top + 16, name, 18)
        text(34, top + 41, "值 / 阈值" if k else "kJ/mol", 15)
        sel = values[selected - 1]
        detail = steps[selected - 1]["criteria"][k - 1]["flag"] if k else ""
        text(34, top + 72, f"{sel:.5g}  {detail}", 16, fill=color)
        for val in (lo, hi):
            text(224, round(y(val) + 5), f"{val:.3g}", 13, **{"text-anchor": "end"})
            rule(236, y(val), 1052, y(val), "#c9d4d7")
        ref = y(1 if k else 0)
        rule(236, ref, 1052, ref, "#687d86", 'stroke-dasharray="6 5"' if k else "")
        rule(x(selected), top - 7, x(selected), bottom + 7, "#ac7a21")
        points = " ".join(f"{x(i):.3f},{y(z):.3f}" for i, z in enumerate(values, 1))
        if n > 1:
            out.append(f'<polyline points="{points}" stroke="{color}" fill="none" stroke-width="1.8"/>')
        for i, z in enumerate(values, 1):
            cx, cy = x(i), y(z)
            c = steps[i - 1]["criteria"][k - 1] if k else None
            tip = (
                f"{c['value']:.6f} / {c['threshold']:.6f} = {z:.8g} {c['flag']} · 行 {c['line']}"
                if k
                else f"{z:.8g} kJ/mol · 行 {steps[i - 1]['scf_line']}"
            )
            out.append(f"<g><title>第 {i} 步 · {name} · {tip}</title>")
            r = min(4, 270 / n)
            if c and c["flag"] == "NO":
                for sign in (-1, 1):
                    rule(cx - r, cy - sign * r, cx + r, cy + sign * r, "#b34222")
            else:
                out.append(f'<circle cx="{cx:.3f}" cy="{cy:.3f}" r="{r:.2f}" fill="{color}"/>')
            out.append("</g>")
        out.append(
            f'<circle cx="{x(selected):.3f}" cy="{y(sel):.3f}" r="7" stroke="#915914" stroke-width="2" fill="none"/>'
        )
    for i in sorted({round(1 + (n - 1) * k / 8) for k in range(9)}):
        text(round(x(i)), 816, i, 15, **{"text-anchor": "middle"})
    text(34, 816, "优化步号", 16)
    text(
        34,
        850,
        "步号不表示时间。比值按打印值计算，标记取原表。密集处请读 steps.csv。能量下降不保证收敛。",
        16,
    )
    text(34, 881, f"原文件 SHA-256   {v['source_sha256']}", 14)
    text(
        34,
        915,
        f"MolWeave 机理谱 {__version__}   ·   {attribution.AUTHOR}   ·   {attribution.SOURCE}",
        14,
    )
    out.append("</g></svg>")
    return ("\n".join(out) + "\n").encode()


def _notes(v, index):
    step = v["steps"][index - 1]
    return f"""Gaussian 09 优化诊断  |  MolWeave 机理谱 {__version__}
{_origin(v)} · {_STATUS[v["status"]]}。仅对打印内容作一致性检查，未运行 Gaussian。
程序 {v["revision"]}   {v["scf_method"]} / {v["basis"]}   总电荷 {v["charge"]}   多重度 {v["multiplicity"]}
上限 {v["max_steps"]} 步，实际 {v["step_count"]} 步，每步 {v["atom_count"]} 个原子。
原始字节 SHA-256  {v["source_sha256"]}
路由、电荷、优化状态、终止信号依次在原日志第 {v["route_line"]}、{v["charge_line"]}、{v["status_line"]}、{v["termination_line"]} 行。
本包保留全部步骤的分子坐标与计算数值，分享前请核实权限。原日志不附带，请自行留存。

1. 打开 optimization.svg。圈选第 {index} 步，SCF 为 {step["energy_printed"]} Eh。
   在 steps.csv 查同一行。两列 ΔE 分别为本步减首步和本步减前一步，
   1 Eh = {EH_KJ} kJ/mol。首步没有前一步，留空。仅为同一作业的电子能，未经热校正。
2. 查第 {step["table_line"]} 行起的原判据表。max / rms 为最大值与均方根。
   force / displacement 为 Gaussian 打印的力及位移（原子单位，坐标定义依优化器）。
   ratio 是打印值除以该项阈值。不是由标准取向坐标相减求位移。
   近阈值时打印精度可能掩盖差别，请看原 YES / NO。勿按四项自行推定作业结局。
3. 在 VMD 用 File → New Molecule 手动打开 trajectory.xyz，格式选 XYZ。
   第 k 步对应查看器从 0 起的第 k−1 帧。selected.xyz 是同一文件中的第 {index} 步。
   坐标来自 Standard orientation（Å）第 {step["first_atom_line"]}–{step["last_atom_line"]} 行。
   保留打印精度和原子序，未叠合。XYZ 不含键表，软件推断连线请核实。
4. optimization.json 给出原行号、各步结构、四项及原始标记。序号和行号均从 1 起。
   对照原始完整输出与 SHA256SUMS。未收敛先查看哪一项仍大，核对步数限制、几何与模型。
   已完成也请另查同一理论层级的频率，不由本图判断反应势垒、自由能或最低能构型。

{chr(10).join(v["warnings"])}
指标背景 https://cclib.github.io/data_notes.html
程序引用和许可见 software/、LICENSE、NOTICE。原输出的使用权由文件提供者核实。
""".encode()


def download(view, index):
    selected = view["steps"][index - 1]
    record = dict(
        view,
        selected_step=index,
        eh_to_kj_mol=EH_KJ,
        units={
            "energy": "Eh",
            "deltas": "kJ/mol",
            "xyz": "angstrom",
            "criteria": "Gaussian atomic units",
            "ratio": "1",
        },
        differences={
            "delta_first_kj_mol": "(E[i] - E[1]) * eh_to_kj_mol",
            "delta_previous_kj_mol": "(E[i] - E[i-1]) * eh_to_kj_mol",
        },
    )
    files = {
        "optimization.json": encode(record),
        "steps.csv": _table(view),
        "trajectory.xyz": "".join(s["xyz"] for s in view["steps"]).encode("ascii"),
        "selected.xyz": selected["xyz"].encode("ascii"),
        "optimization.svg": _figure(view, index),
        "README.txt": _notes(view, index),
    }
    payload = review_zip(
        files,
        "gaussian09-optimization",
        commit=build_commit(),
        source_sha256=view["source_sha256"],
        selected_step=index,
        status=view["status"],
        example=view["example"],
        synthetic=view["synthetic"],
    )
    return Response(
        payload,
        media_type="application/zip",
        headers={"Content-Disposition": 'attachment; filename="MolWeave-G09-optimization.zip"'},
    )
