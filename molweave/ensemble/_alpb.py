"""Compare two authenticated GFN2-xTB single points at one fixed geometry."""

from __future__ import annotations

import math
import re
from copy import deepcopy
from hashlib import sha256
from pathlib import Path

from ..visual.formats import xyz_text
from ..visual.output import Output
from ._batch import BASIS, METHOD
from ._common import selected_structure, value
from ._comparison import KJ_MOL_PER_EH, _number, _vectors

STEM = "s1-xtb-alpb-"
MEDIA = ("gas", "alpb")
FIELDS = ("energy_eh", "max_force_eh_bohr", "max_force_atom", "atomic_charges_e", "force_vectors_au")
LIMITS = (
    "同一固定几何的 GFN2-xTB 模型总能对照。未在介质中重新优化，未做振动、热力学或独立片段计算。"
    "不能据此确定实验溶剂化自由能、结合能、溶解度、平衡构型或反应机理。"
)


def _context(project, plan):
    from ..chemistry import alpb_solvents, alpb_xtb_plan

    checked = alpb_xtb_plan(project)
    if (
        not isinstance(plan, dict)
        or plan != checked
        or plan.get("ready") is not True
        or plan.get("id") != "xtb-alpb"
        or plan.get("task") != "xtb-alpb"
        or plan.get("method") != METHOD
        or plan.get("basis") != BASIS
        or plan.get("system_ids") != ["s1"]
        or plan.get("engines") != ["xtb-alpb"]
        or plan.get("solvent_model") != "ALPB"
        or plan.get("convention") != "gsolv"
        or plan.get("solvent") not in alpb_solvents()
        or alpb_solvents()[plan["solvent"]] != plan.get("solvent_zh")
    ):
        raise ValueError("请先核实当前已选的 GFN2-xTB 气相与 ALPB 配对方案及介质。")
    system, st, elements = selected_structure(project, plan, "s1")
    charge = system.get("charge")
    if (
        not 2 <= len(elements) <= 256
        or type(charge) is not int
        or abs(charge) > 6
        or type(st.get("charge")) is not int
        or st["charge"] != charge
        or any(type(s.get("multiplicity")) is not int or s["multiplicity"] != 1 for s in (system, st))
        or st.get("fragments", []) != system.get("fragments", [])
        or st.get("original", system["text"]) != system["text"]
        or st.get("xyz") != xyz_text(st)
    ):
        raise ValueError("配对需同一非周期单重态体系，原始输入与已准备几何、分组和总电荷须一致。")
    shared = {
        "engine": "xtb",
        "system_id": "s1",
        "method": METHOD,
        "basis": BASIS,
        "atom_count": len(elements),
        "charge": charge,
        "multiplicity": 1,
        "xyz": st["xyz"],
        "source_sha256": sha256(system["text"].encode()).hexdigest(),
        "geometry_sha256": sha256(st["xyz"].encode()).hexdigest(),
        "accuracy": 0.1,
        "max_iter": 250,
        "electronic_temperature_k": 300,
        "threads": 1,
        "energy_unit": "Eh",
        "gradient_unit": "Eh/bohr",
        "force_unit": "Eh/bohr",
        "charge_unit": "e",
    }
    shared["xyz_sha256"] = shared["geometry_sha256"]
    return elements, st.get("fragments", []), shared


def _digest(text):
    return isinstance(text, str) and re.fullmatch(r"[0-9a-f]{64}", text) is not None


def _valid_versions(versions):
    return (
        isinstance(versions, dict)
        and versions.get("tblite") == "0.8.0"
        and all(
            isinstance(versions.get(k), str)
            and re.fullmatch(r"[0-9][a-zA-Z0-9.+_-]{0,31}", versions[k])
            for k in ("python", "numpy")
        )
    )


def _check_identity(r, shared, medium, plan):
    expected = dict(shared, medium=medium, job_label="s1-xtb-" + medium)
    if medium == "alpb":
        expected.update(solvent=plan["solvent"], convention=plan["convention"])
    if (
        not isinstance(r, dict)
        or any(type(r.get(k)) is not type(v) or r[k] != v for k, v in expected.items())
        or (medium == "gas" and ("solvent" in r or "convention" in r))
        or not _digest(r.get("input_sha256"))
        or type(r.get("timeout_s")) is not int
        or not 1 <= r["timeout_s"] <= 600
        or r.get("status") not in ("success", "failed")
        or r.get("converged") is not (r["status"] == "success")
    ):
        raise ValueError(f"{medium} 单点与本次几何、总态、介质、单位、数值设置或收敛状态不符。")


def _check_values(r, fragments):
    n = r["atom_count"]
    charges, groups = r.get("atomic_charges_e"), r.get("fragment_charges_e")
    history = r.get("scf_history_eh")
    if (
        not _valid_versions(r.get("versions"))
        or not all(_digest(r.get(k)) for k in ("raw_sha256", "output_sha256"))
        or not _number(r.get("energy_eh"))
        or not isinstance(history, list)
        or not 1 <= len(history) <= r["max_iter"]
        or type(r.get("scf_steps")) is not int
        or r["scf_steps"] != len(history)
        or not all(map(_number, history))
        or abs(history[-1] - r["energy_eh"]) > 1e-8
    ):
        raise ValueError("单点版本、日志摘要、迭代记录或末次总能未通过核对。")
    if (
        not isinstance(charges, list)
        or len(charges) != n
        or not all(map(_number, charges))
        or "atomic_charges" in r
        or abs(math.fsum(charges) - r["charge"]) > 1e-5
        or r.get("fragments") != fragments
        or any(type(i) is not int for g in r["fragments"] for i in g)
        or not isinstance(groups, list)
        or len(groups) != len(fragments)
        or any(
            not _number(q)
            or not math.isclose(q, math.fsum(charges[i - 1] for i in group), abs_tol=1e-12)
            for group, q in zip(fragments, groups, strict=True)
        )
    ):
        raise ValueError("部分电荷与原子序号、输入总电荷或片段汇总不一致。")
    forces, gradients = r.get("force_vectors_au"), r.get("gradient_eh_bohr")
    if (
        not _vectors(forces, n)
        or not _vectors(gradients, n)
        or any(
            f != -g for v, w in zip(forces, gradients, strict=True) for f, g in zip(v, w, strict=True)
        )
    ):
        raise ValueError("请检查逐原子力和梯度，力应为同一坐标系下的负梯度（Eh/bohr）。")
    norms = [math.hypot(*f) for f in forces]
    peak = max(norms)
    rms = math.sqrt(math.fsum(v * v for v in norms) / (3 * n))
    if (
        type(r.get("max_force_atom")) is not int
        or r["max_force_atom"] != norms.index(peak) + 1
        or any(
            not _number(r.get(k)) or not math.isclose(r[k], v, rel_tol=1e-11, abs_tol=1e-14)
            for k, v in (("max_force_eh_bohr", peak), ("rms_gradient_eh_bohr", rms))
        )
    ):
        raise ValueError("最大原子力、序号或梯度分量均方根与矢量不一致。")


def _point(r, elements, fragments):
    if r["status"] == "failed":
        if any(
            r.get(k) is not None
            for k in (
                *FIELDS,
                "gradient_eh_bohr",
                "atomic_charges",
                "fragment_charges_e",
                "rms_gradient_eh_bohr",
                "scf_history_eh",
            )
        ):
            raise ValueError("未成功单点包含不可采用的能量、力或电荷。")
        text = r.get("summary")
        reason = "单点未完成，请查看本项计算日志。"
        if isinstance(text, str):
            for marker, label in (
                ("环境不可用", "本机计算环境不可用。"),
                ("时限", "达到运行时限。"),
                ("跳过", "本项未执行。"),
                ("未执行", "本项未执行。"),
                ("未启动", "本项未执行。"),
                ("超时", "达到运行时限。"),
                ("未收敛", "电子自洽计算未收敛。"),
                ("未通过配对核验", "计算记录未通过核验。"),
                ("进程异常", "本机计算进程异常。"),
            ):
                if marker in text:
                    reason = label
                    break
        return {"status": "failed", "summary": reason, **dict.fromkeys(FIELDS)}
    _check_values(r, fragments)
    site = r["max_force_atom"]
    return {
        "status": "success",
        "summary": f"单点收敛，最大原子力位于 {elements[site - 1]}{site}。",
        **{k: deepcopy(r[k]) for k in FIELDS},
    }


def _summary(row, elements):
    gas, alpb = row["gas"], row["alpb"]
    label = "ALPB " + row["solvent_zh"]
    values = []
    for name, point in zip(("气相", label), (gas, alpb), strict=True):
        if point["status"] == "success":
            i = point["max_force_atom"]
            values.append(value(name + "总能", point["energy_eh"], "Eh"))
            values.append(
                value(
                    f"{name}最大原子力（{elements[i - 1]}{i}）", point["max_force_eh_bohr"], "Eh/bohr"
                )
            )
    row["values"] = values
    if not row["complete"]:
        row["summary"] = f"配对不完整，未计算差值。气相 · {gas['summary']}{label} · {alpb['summary']}"
        return
    delta = alpb["energy_eh"] - gas["energy_eh"]
    converted = delta * KJ_MOL_PER_EH
    row.update(delta_eh=delta, delta_kj_mol=converted)
    values.extend([value("ALPB 减气相", delta, "Eh"), value("ALPB 减气相", converted, "kJ/mol")])
    row["summary"] = (
        f"固定几何 GFN2-xTB，气相总能 {gas['energy_eh']:.7f} Eh，"
        f"{label}（gsolv）总能 {alpb['energy_eh']:.7f} Eh。"
        f"ALPB 减气相为 {delta:+.5g} Eh（{converted:+.4g} kJ/mol）。"
        "该差值仅描述此构型的模型响应。"
    )


def _atom_values(point, i):
    if point["status"] != "success":
        return [None] * 5
    force = point["force_vectors_au"][i]
    return [point["atomic_charges_e"][i], *force, math.hypot(*force)]


def _tables(out, row, elements, records):
    summary = []
    for medium, r in zip(MEDIA, records, strict=True):
        p = row[medium]
        solvent = medium == "alpb"
        summary.append(
            [
                medium,
                row["solvent"] if solvent else None,
                row["convention"] if solvent else None,
                row["method"],
                row["basis"],
                row["charge"],
                1,
                row["atom_count"],
                r["geometry_sha256"],
                r["accuracy"],
                r["max_iter"],
                r["electronic_temperature_k"],
                p["status"],
                p["energy_eh"],
                p["max_force_atom"],
                p["max_force_eh_bohr"],
                row["delta_eh"] if solvent else None,
                row["delta_kj_mol"] if solvent else None,
                r["input_sha256"],
                p["summary"],
            ]
        )
    out.table(
        "s1",
        STEM + "comparison",
        "气相与 ALPB 单点及计算状态",
        [
            "medium",
            "solvent",
            "convention",
            "method",
            "basis",
            "charge",
            "multiplicity",
            "atom_count",
            "geometry_sha256",
            "accuracy",
            "max_iter",
            "electronic_temperature_k",
            "status",
            "energy_eh",
            "max_force_atom",
            "max_force_eh_bohr",
            "delta_eh",
            "delta_kj_mol",
            "input_sha256",
            "summary",
        ],
        summary,
    )
    rows = []
    changes = []
    for i, symbol in enumerate(elements):
        gas, sol = (_atom_values(row[m], i) for m in MEDIA)
        diff = [None] * 5
        if row["complete"]:
            components = [sol[j] - gas[j] for j in range(1, 4)]
            diff = [sol[0] - gas[0], *components, math.hypot(*components)]
            changes.append((symbol + str(i + 1), diff[0], diff[-1]))
        rows.append(
            [
                i + 1,
                symbol,
                row["solvent"],
                row["convention"],
                row["gas"]["status"],
                row["alpb"]["status"],
                *gas,
                *sol,
                *diff,
            ]
        )
    fields = ["charge_e", "force_x_eh_bohr", "force_y_eh_bohr", "force_z_eh_bohr", "force_norm_eh_bohr"]
    out.table(
        "s1",
        STEM + "atoms",
        "逐原子部分电荷与力矢量（差值为 ALPB 减气相）",
        [
            "atom_index",
            "element",
            "solvent",
            "convention",
            "gas_status",
            "alpb_status",
            *(prefix + "_" + key for prefix in MEDIA for key in fields),
            "delta_charge_e",
            "delta_force_x_eh_bohr",
            "delta_force_y_eh_bohr",
            "delta_force_z_eh_bohr",
            "norm_delta_force_eh_bohr",
        ],
        rows,
    )
    return changes


def _figures(out, row, elements, changes):
    from . import _alpb_plots

    out.figure(
        "s1",
        STEM + "comparison",
        f"固定几何单点 · 气相与 ALPB {row['solvent_zh']}",
        f"相同几何、组成、总电荷与单重态。能量差固定为 ALPB 减气相，1 Eh = {KJ_MOL_PER_EH:.8f} kJ/mol。"
        "标尺零点表示两侧总能相同。力取逐原子三维矢量模长的最大值。",
        row["summary"] + LIMITS,
        _alpb_plots.energy(row, elements),
    )
    q = max(changes, key=lambda x: abs(x[1]))
    f = max(changes, key=lambda x: x[2])
    charge_note = (
        f"部分电荷变化绝对值最大者为 {q[0]}（变化 {q[1]:+.5g} e）。"
        if q[1]
        else "两侧逐原子部分电荷相同。"
    )
    force_note = (
        f"力矢量变化最大者为 {f[0]}（变化模长 {f[2]:.5g} Eh/bohr）。"
        if f[2]
        else "两侧逐原子力矢量相同。"
    )
    out.figure(
        "s1",
        STEM + "atoms",
        f"逐原子响应 · ALPB {row['solvent_zh']} 减气相",
        "左图按部分电荷变化绝对值、右图按力矢量变化模长分别列出最多 8 个原子，并列按原子序号。"
        "力为负梯度，先逐分量相减再取模，单位 Eh/bohr。序号沿用输入，从 1 开始，全部原子见 CSV。",
        charge_note
        + force_note
        + "部分电荷依赖模型，不能直接指定氧化态。固定几何受力不能预测实际位移或稳定性。",
        _alpb_plots.atoms(row, changes),
    )


def compare_alpb(project: dict, plan: dict, out_dir: Path, *, results: list[dict]) -> dict:
    """The host verifies job/log/raw file bytes. Validate point correspondence before any output."""
    elements, fragments, shared = _context(project, plan)
    if not isinstance(results, list) or len(results) != 2:
        raise ValueError("配对须按气相、ALPB 顺序提供两项记录，未执行项也需注明失败状态。")
    points = {}
    for medium, r in zip(MEDIA, results, strict=True):
        _check_identity(r, shared, medium, plan)
        points[medium] = _point(r, elements, fragments)
    complete = all(p["status"] == "success" for p in points.values())
    gas, alpb = results
    if gas["timeout_s"] != alpb["timeout_s"]:
        raise ValueError("两项单点的配对总时限不一致。")
    if gas["input_sha256"] == alpb["input_sha256"] or (
        complete
        and (
            gas["versions"] != alpb["versions"]
            or gas["raw_sha256"] == alpb["raw_sha256"]
            or gas["output_sha256"] == alpb["output_sha256"]
        )
    ):
        raise ValueError("两项计算的环境版本不一致，或存在被重复引用的输入、原始数据和日志。")
    row = {
        "engine": "xtb-alpb",
        "system_id": "s1",
        "method": METHOD,
        "basis": BASIS,
        "solvent": plan["solvent"],
        "solvent_zh": plan["solvent_zh"],
        "convention": "gsolv",
        "atom_count": len(elements),
        "charge": shared["charge"],
        "multiplicity": 1,
        "status": "success" if complete else "failed",
        "complete": complete,
        "delta_eh": None,
        "delta_kj_mol": None,
        **points,
    }
    _summary(row, elements)
    out = Output(out_dir)
    if any(out.folder.iterdir()):
        raise ValueError("请为本轮配对提供独立空目录，避免混入旧的比较文件。")
    out.warnings.append(LIMITS)
    if any(
        isinstance(r.get("warnings"), list)
        and any(isinstance(w, str) and "分数占据" in w for w in r["warnings"])
        for r in results
    ):
        out.warnings.append("存在分数占据，请核对电子态与近简并。")
    changes = _tables(out, row, elements, results)
    if complete:
        _figures(out, row, elements, changes)
    else:
        out.warnings.append("配对未完成。只保留可核对的独立结果，不给出差值或配对图。")
    row["warnings"] = list(out.warnings)
    return {**out.result(), "results": [row]}
