"""Generate shareable tables and a signed chart only from a freshly replayed series."""

from __future__ import annotations

import csv
import io
import math
from html import escape

from fastapi.responses import Response

from . import __version__, chemistry
from .review_archive import build_commit, review_zip
from .storage import encode

STANDARD = (
    "gsolv 采用 1 L 理想气体到 1 L 液体溶液的等体积约定，已含命名溶剂的经验修正。"
    "不另加 1 bar 到 1 mol/L 的标准态换算。"
)
NEXT = (
    "建议先核实电荷、质子化状态和配位壳层，再换一组合理构象重复相同对照。"
    "若差值接近，先检查数值收敛和取向，不据此挑选最佳溶剂。"
)
LIMIT = (
    "只改变模型环境。未加入显式分子，未松弛、采样或作热修正。不能据此判定实验溶剂化自由能、"
    "结合强度或反应机理。"
)
METHOD = "ALPB 方法依据见 DOI 10.1021/acs.jctc.1c00471，不属于本批的近年分区证据。"


def _name(code):
    return "气相" if code == "gas" else chemistry.alpb_solvents()[code]


def _csv(columns, rows):
    table = io.StringIO(newline="")
    writer = csv.writer(table)
    writer.writerow(columns)
    writer.writerows(rows)
    return table.getvalue().encode("utf-8-sig")


def _number(x):
    return "—" if x is None else f"{x:+.6g}" if x else "0"


def _chart(v, ref, differences):
    """One symmetric scale, no minimum-width bar, no user-supplied text or external resources."""
    n = v["point_count"]
    height = 248 + 58 * n
    scale = max(abs(x) for x in differences)
    name = _name(ref)
    svg = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="1060" height="{height}" viewBox="0 0 1060 {height}" role="img">',
        f"<title>多介质固定几何对照 · 相对{name}的模型总能差</title>",
        "<desc>负值向左，正值向右。各点共用线性刻度，次序与输入相同。单位 kJ/mol。</desc>",
        '<rect width="100%" height="100%" fill="#ffffff"/>',
        '<g font-family="system-ui, sans-serif" fill="#163149">',
    ]

    def text(x, y, string, size=15, anchor="start", color="#163149", bold=False):
        svg.append(
            f'<text x="{x}" y="{y}" font-size="{size}" text-anchor="{anchor}" '
            f'font-weight="{650 if bold else 400}" fill="{color}">{escape(string)}</text>'
        )

    text(26, 39, "固定几何 · GFN2-xTB 与 ALPB", 25, bold=True)
    text(
        1034,
        38,
        f"电荷 {v['charge']:+d} e    /    单重态    /    {v['atom_count']} 个原子    /    gsolv",
        16,
        "end",
    )
    text(26, 71, "条形按运行顺序排列。负值向左，正值向右。各点保留同一构型、取向和电子态。")
    text(26, 112, "计算点", bold=True)
    text(348, 112, "总能  /  Eₕ", anchor="end", bold=True)
    text(501, 112, "相对气相", anchor="end", bold=True)
    text(722, 112, f"相对{name}的 ΔE  /  kJ/mol", anchor="middle", bold=True)
    text(1034, 112, "数值  /  kJ/mol", anchor="end", bold=True)
    for i, (point, delta) in enumerate(zip(v["points"], differences, strict=True)):
        y = 150 + i * 58
        code = point["medium"]
        color = "#006e68" if delta < 0 else "#a6430a" if delta > 0 else "#516374"
        if i % 2 == 0:
            svg.append(f'<rect x="14" y="{y - 25}" width="1032" height="54" rx="5" fill="#f1f5f8"/>')
        text(26, y, f"{i + 1:02d}    {_name(code)}", 16, bold=True)
        text(64, y + 18, code, 13, color="#516374")
        text(348, y + 6, f"{point['energy_eh']:.12g}", 16, "end")
        text(501, y + 6, _number(point["delta_kj_mol"]), 16, "end")
        extent = 169 * (delta / scale) if scale else 0
        if extent:
            svg.append(
                f'<rect x="{722 + min(0, extent)}" y="{y - 8}" width="{abs(extent)}" height="19" fill="{color}"/>'
            )
        else:
            svg.append(f'<circle cx="722" cy="{y + 1}" r="4" fill="{color}"/>')
        text(1034, y + 6, "参照 · 0" if code == ref else _number(delta), 16, "end", color, True)
    svg.append(f'<path d="M722 122 V{height - 124}" stroke="#526577" stroke-width="1.4"/>')
    for x, val in ((553, -scale), (722, 0), (891, scale)):
        if val or x == 722:
            text(x, height - 102, _number(val), 13, "middle")
    text(
        26,
        height - 72,
        f"ΔE = E(本点) − E({name})。气相列始终减同批气相。差值单位均为 kJ/mol，零为参考，末位不代表物理精度。",
    )
    text(
        26,
        height - 45,
        "等体积标准态，含经验修正。固定构型模型差值不能判定实验溶剂化自由能、结合强弱或最佳溶剂。",
    )
    text(
        26,
        height - 19,
        f"MolWeave 机理谱 {__version__}    /    tblite 0.8.0    /    批次 {v['run_id']}    /    MolWeave contributors",
        13,
        color="#516374",
    )
    return ("\n".join([*svg, "</g></svg>"]) + "\n").encode()


def _guide(v, ref):
    mode = "仅为预览输入，未运行计算。"
    if ref is not None:
        mode = v["message"]
        if v["complete"]:
            mode += (
                f" 本次查看相对{_name(ref)}的差值。取每点 E 减同批参考点 E，再乘 "
                f"{v['kj_per_mol']!r} kJ/mol/Eh。相对气相列始终使用气相。"
            )
        else:
            mode += " 仅已通过检查的点保留数值供诊断。空白表示未取得可靠数值，不可填零。"
    order = " → ".join(f"{_name(s)} ({s})" for s in v["media"])
    return f"""MolWeave 机理谱 {__version__}  |  多介质对照  |  {v["run_id"]}
{order}
{mode}

复算与核对
1. 先核对 SHA256SUMS。summary.json 列出顺序、输入 SHA-256 与单位。geometry.xyz 为所有点共同的 Å 坐标。
   共 {v["atom_count"]} 个原子，电荷 {v["charge"]:+d} e，多重度 1。XYZ 查看器推测的键需自行核对。
   复查原配对所选介质 {v["project_solvent"]}。这批介质独立选定，不会改写项目溶剂。
2. 每个编号目录中的 job.json 是该点的完整输入。各用独立空目录，不从其他点读取初始密度。
   在可信的 MolWeave 源码中找到 molweave/compute/_alpb_worker.py。仅在主动复算时，
   用已安装 tblite 0.8.0 的独立 Python 在各自 job.json 所在目录运行 Python -I -B -u 加该脚本绝对路径。
   可把标准输出保存为 output.log。请勿运行不明脚本或覆盖原件。
3. GFN2-xTB 的内置参数化价层轨道。按原序将 positions_angstrom 除以 bohr_angstrom，
   设置电荷与 uhf=0，accuracy=0.1，最多 250 轮，电子占据温度 300 K，单线程，整批限 600 秒。
   仅第 1 点为气相。其余每点独立添加 alpb-solvation、指定溶剂代码和 gsolv 后做一次 singlepoint。
4. 核对成功点的 output.log 与 done.json 中的版本、设置、摘要、自洽迭代、总能及电荷守恒。
   梯度单位 Eh/bohr，力是负梯度。部分电荷单位 e。科学结论须独立验证，摘要只能核对文件一致性。
   完整批次的 energies.csv 和 comparison.svg 可按同批原始总能重算。atoms.csv 按输入的 1 起编号列力与部分电荷。
   分享前检查结构、电子态、片段和原始数值，报告导出还会包含原项目资料。

{STANDARD}
{LIMIT}
{chr(10).join(v["warnings"])}
{NEXT}
{METHOD}
https://tblite.readthedocs.io/en/latest/api/python.html
https://github.com/tblite/tblite/blob/v0.8.0/src/tblite/solvation/shift.f90#L53-L58
""".encode()


def _tables(v, ref):
    points = v["points"]
    energy, atoms = [], []
    elements = [line.split()[0] for line in v["xyz"].splitlines()[2:]]
    for i, pt in enumerate(points, 1):
        code = pt["medium"]
        energy.append(
            [
                i,
                code,
                _name(code),
                pt["status"],
                pt["energy_eh"],
                pt["delta_eh"],
                pt["delta_kj_mol"],
                ref,
                pt["reference_delta_eh"],
                pt["reference_delta_kj_mol"],
                pt["max_force_atom"],
                pt["max_force_eh_bohr"],
                pt["scf_steps"],
                pt["message"],
            ]
        )
        if pt["status"] == "success":
            for j, (symbol, force, q) in enumerate(
                zip(elements, pt["force_vectors_au"], pt["atomic_charges_e"], strict=True), 1
            ):
                atoms.append([i, code, j, symbol, *force, math.hypot(*force), q])
    result = {
        "energies.csv": _csv(
            [
                "point",
                "medium",
                "label",
                "status",
                "energy_eh",
                "delta_gas_eh",
                "delta_gas_kj_mol",
                "reference",
                "delta_reference_eh",
                "delta_reference_kj_mol",
                "max_force_atom",
                "max_force_eh_bohr",
                "scf_steps",
                "diagnostic",
            ],
            energy,
        )
    }
    if atoms:
        result["atoms.csv"] = _csv(
            [
                "point",
                "medium",
                "atom",
                "element",
                "fx_eh_bohr",
                "fy_eh_bohr",
                "fz_eh_bohr",
                "norm_eh_bohr",
                "charge_e",
            ],
            atoms,
        )
    return result


def files(v, originals, ref):
    # Never include project name, user-entered direction, paths, source text or ticket.
    info = {k: val for k, val in v.items() if k not in ("system_name", "updated_at", "project_id")}
    info["units"] = {
        "coordinates": "Å",
        "energy": "Eh",
        "force": "Eh/bohr",
        "charge": "e",
        "delta": "kJ/mol",
    }
    info["labels"] = {s: _name(s) for s in v["media"]}
    result = dict(originals)
    if ref is not None:
        complete = v["complete"]
        if ref not in v["media"] or (not complete and ref != "gas"):
            raise ValueError("只能选本批介质或气相。未完成时仅可下载气相视角的诊断。")
        info["reference"] = ref if complete else None
        info["definition"] = "ΔE = E(本点) − E(同批参考点)，气相差值始终减气相。" if complete else None
        zero = v["points"][v["media"].index(ref)]["energy_eh"]
        points = []
        for pt in v["points"]:
            diff = pt["energy_eh"] - zero if complete else None
            points.append(
                dict(
                    pt,
                    reference_delta_eh=diff,
                    reference_delta_kj_mol=diff * v["kj_per_mol"] if complete else None,
                )
            )
        info["points"] = points
        result.update(_tables(info, info["reference"]))
        if complete:
            result["comparison.svg"] = _chart(v, ref, [p["reference_delta_kj_mol"] for p in points])
    result["summary.json"] = encode(info)
    result["README.txt"] = _guide(v, ref)
    return result


def archive(v, originals, *, reference=None):
    data = files(v, originals, reference)
    name = "media-inputs" if reference is None else "media-results"
    payload = review_zip(
        data,
        name,
        commit=build_commit(),
        run_id=v["run_id"],
        plan_id=v["plan_id"],
        media=v["media"],
        reference=reference if v.get("complete") else None,
        geometry_sha256=v["sha256"],
        status=v.get("status", "inputs"),
    )
    return Response(
        payload,
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="MolWeave-{name}.zip"'},
    )


def section(doc, runs):
    for i, v in enumerate(runs, 1):
        root = f"media/{v['run_id']}/"
        doc.line(f"多介质对照 · 第 {i} 批 · {v['started_at']}", "h3")
        doc.line(
            f"批次 {v['run_id']} · GFN2-xTB / ALPB · tblite {v['tblite_version']} · "
            f"{v['atom_count']} 个原子 · 电荷 {v['charge']:+d} e · 单重态 · 输入 XYZ SHA-256 {v['sha256']}"
        )
        doc.line(
            f"运行时 MolWeave {v['producer_version']} · 同一取向 · 单线程，每点独立电子自洽，"
            f"最多 {v['max_iter']} 轮 · accuracy={v['accuracy']} · 电子占据温度 "
            f"{v['electronic_temperature_k']} K · 整批限 {v['timeout']} 秒。"
        )
        doc.line(f"{v['completed']}/{v['point_count']} 点通过。{v['message']}")
        doc.table(
            ["介质", "状态", "总能 / Eh", "相对气相 / kJ/mol", "最大力 / Eh/bohr", "原子号"],
            [
                [
                    _name(pt["medium"]),
                    pt["message"],
                    "—" if pt["energy_eh"] is None else f"{pt['energy_eh']:.12g}",
                    _number(pt["delta_kj_mol"]),
                    "—" if pt["max_force_eh_bohr"] is None else f"{pt['max_force_eh_bohr']:.6g}",
                    pt["max_force_atom"] or "—",
                ]
                for pt in v["points"]
            ],
            readings=True,
        )
        if v["complete"]:
            doc.figure(
                {
                    "path": root + "comparison.svg",
                    "title": "同一几何 · 各模型总能减同批气相",
                    "caption": "负值仅表示该点模型总能较低。用未舍入 Eh 相减后换算为 kJ/mol。",
                    "analysis": STANDARD,
                }
            )
        else:
            doc.line("未完整通过的批次只保留诊断。空项不能当零，已有数值不可组成对照。", "aside")
        doc.items([*v["warnings"], NEXT, METHOD])
        doc.links(
            [
                (root + k, title)
                for k, title in (
                    ("summary.json", "本批原值和来源"),
                    ("geometry.xyz", "共同构型"),
                    ("energies.csv", "逐点表"),
                    ("README.txt", "复算说明"),
                    ("receipt.json", "原件校验"),
                    *([("atoms.csv", "原子力与电荷")] if v["completed"] else []),
                )
            ]
        )
