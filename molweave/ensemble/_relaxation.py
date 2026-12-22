"""Recover an archived geometry and report accepted GFN2-xTB optimization points."""

from __future__ import annotations

import csv
import io
import math
from hashlib import sha256
from pathlib import Path

import numpy as np

from ..visual.output import Output
from . import _batch, _sample, _trajectory
from ._batch import BASIS, METHOD
from ._common import fit, selected_structure, value, vmd
from ._comparison import KJ_MOL_PER_EH, _number, _vectors

FORCE_LIMIT = 0.0005
TERMINATIONS = {
    "converged": "电子与几何均收敛",
    "step_limit": "已达移动步数上限",
    "evaluation_limit": "已达评估次数上限",
    "electronic_failure": "电子结构评估失败",
    "timeout": "达到运行时限",
    "failed": "计算未能完成",
}
FAILURE_DETAILS = {
    "geometry": "试探结构未通过几何检查",
    "no_descent": "回溯后未找到可接受的下降步",
    "invalid_output": "原始输出不完整或未通过一致性检查",
    "execution": "独立计算未能完成",
    "scc": "电子自洽迭代未收敛",
    "electronic": "电子计算或电荷与占据检查失败",
}
_PLAN = {**_batch._PLAN, "id": "xtb-relax", "task": "xtb-relax"}
_FILES = {"initial.xyz", "trajectory.csv", "trajectory.xyz", "last.xyz", "relaxed.xyz"}


def _integer(v, low, high):
    return type(v) is int and low <= v <= high


def _context(project, plan=None):
    from ..chemistry import relax_xtb_plan

    checked = relax_xtb_plan(project)
    for candidate in (checked,) if plan is None else (checked, plan):
        if (
            not isinstance(candidate, dict)
            or candidate.get("ready") is not True
            or any(candidate.get(k) != v for k, v in _PLAN.items())
        ):
            raise ValueError("需要通过体系检查的 GFN2-xTB 气相几何松弛子方案。")
    parent = project["selected_plan_id"]
    system, st, elements = selected_structure(project, {"id": parent, "system_ids": ["s1"]}, "s1")
    charge = system.get("charge")
    if (
        parent not in ("xtb-gfn2", "rdkit-conformers")
        or not 2 <= len(elements) <= 96
        or not _integer(charge, -6, 6)
        or any(
            not _integer(item.get("charge"), charge, charge)
            or not _integer(item.get("multiplicity"), 1, 1)
            for item in (system, st)
        )
    ):
        raise ValueError("仅支持 2–96 个原子、电荷明确一致的非周期单重态体系。")
    if system["format"] == "xyz":
        _batch.check_header(None, system["text"].strip("\r\n").splitlines()[1], charge)
    return st, elements, charge


def _identity(record, engine, n, charge):
    return (
        isinstance(record, dict)
        and record.get("engine") == engine
        and record.get("system_id") == "s1"
        and record.get("method") == METHOD
        and record.get("basis") == BASIS
        and _integer(record.get("atom_count"), n, n)
        and _integer(record.get("charge"), charge, charge)
        and _integer(record.get("multiplicity"), 1, 1)
    )


def _digest(text):
    return sha256(text.encode("utf-8")).hexdigest()


def _recover(project, batch, text, index, elements, charge):
    origin = "rdkit" if project["selected_plan_id"] == "rdkit-conformers" else "xyz"
    if (
        not _identity(batch, "xtb-batch", len(elements), charge)
        or batch.get("source") != "xtb-batch"
        or batch.get("status") != "success"
        or batch.get("complete") is not True
        or batch.get("batch_source") != origin
        or batch.get("plan_id") != project["selected_plan_id"]
        or batch.get("calculation_plan_id") != "xtb-gfn2"
    ):
        raise ValueError("只能从本方案同一电子态、完整成功的 GFN2-xTB 批次取帧。")
    n = batch.get("frame_count")
    rows = batch.get("frames")
    indices = batch.get("indices")
    if (
        not _integer(n, 2, 8)
        or not _integer(batch.get("success_count"), n, n)
        or not _integer(index, 1, n)
        or not isinstance(rows, list)
        or len(rows) != n
    ):
        raise ValueError("请核对成功批次的实际帧数和从 1 开始的帧号。")
    _batch.validate_indices(indices, _sample.COUNT if origin == "rdkit" else n, len(elements))
    if len(indices) != n or (origin == "xyz" and indices != list(range(1, n + 1))):
        raise ValueError("批次序号与原来源不一致。")
    if (
        not isinstance(text, str)
        or not 1 <= len(text) <= _batch.MAX_TEXT
        or not text.isascii()
        or batch.get("input_sha256") != _digest(text)
    ):
        raise ValueError("批次输入与该轮记录的校验值不一致。")
    points, _ = _trajectory._read(text, elements, limit=n)
    frames = [_batch.frame_text(elements, pos, charge) for pos in points]
    if len(frames) != n or "".join(frames) != text:
        raise ValueError("批次坐标、标题或帧数不符合已归档的规范输入。")
    for i, (row, frame, pos, original) in enumerate(zip(rows, frames, points, indices, strict=True), 1):
        _batch.validate_positions(pos, i)
        if (
            not isinstance(row, dict)
            or row.get("status") != "success"
            or not _integer(row.get("frame_index"), i, i)
            or not _integer(row.get("source_index"), original, original)
            or row.get("frame_sha256") != _digest(frame)
            or not _number(row.get("energy_eh"))
            or not _number(row.get("max_force_eh_bohr"))
            or row["max_force_eh_bohr"] < 0
        ):
            raise ValueError(f"批次第 {i} 帧的身份、顺序、计算状态或校验值异常。")
    energies = [r["energy_eh"] for r in rows]
    lowest = batch.get("lowest_frame")
    base = min(energies)
    if (
        not _integer(lowest, 1, n)
        or energies[lowest - 1] != base
        or not _number(batch.get("spread_kj_mol"))
        or not math.isclose(
            batch["spread_kj_mol"], (max(energies) - base) * KJ_MOL_PER_EH, abs_tol=1e-8
        )
        or any(
            not _number(r.get("relative_kj_mol"))
            or r["relative_kj_mol"] < 0
            or not math.isclose(
                r["relative_kj_mol"], (r["energy_eh"] - base) * KJ_MOL_PER_EH, abs_tol=1e-8
            )
            for r in rows
        )
    ):
        raise ValueError("批次相对能、最低帧与原始总能不一致，请重新核查来源。")
    return frames[index - 1], indices[index - 1]


def prepare_relaxation(
    project: dict,
    *,
    source: str,
    batch: dict | None = None,
    text: str | None = None,
    frame_index: int | None = None,
) -> dict:
    """No paths or uploads. The host binds a successful batch to its authenticated project file."""
    st, elements, charge = _context(project)
    if source == "structure":
        if project["selected_plan_id"] != "xtb-gfn2" or any(
            x is not None for x in (batch, text, frame_index)
        ):
            raise ValueError("原结构起点仅限已选 GFN2-xTB 方案，不能另传坐标、批次或帧号。")
        points = np.array([[a[k] for k in "xyz"] for a in st["atoms"]])
        _batch.validate_positions(points, 1)
        xyz = _batch.frame_text(elements, points, charge)
        original = None
        warnings = ["从当前方案的已准备原结构开始，不使用历史计算的末次坐标。"]
    elif source == "batch":
        xyz, original = _recover(project, batch, text, frame_index, elements, charge)
        label = "RDKit 代表" if batch["batch_source"] == "rdkit" else "XYZ 帧"
        warnings = [
            f"起点为所选批次第 {frame_index} 帧，对应原{label} {original}。仅复用几何，重新评估起点能量与力。"
        ]
    else:
        raise ValueError("请使用已准备的原结构或完整成功批次中的指定帧。")
    return {"xyz": xyz, "atom_count": len(elements), "source_index": original, "warnings": warnings}


def _positions(text, elements, charge, step):
    if not isinstance(text, str) or not text.isascii() or not 1 <= len(text) <= 131072:
        raise ValueError(f"第 {step} 步缺少规范单帧坐标。")
    pos, _ = _trajectory._read(text, elements, minimum=1, limit=1)
    _batch.validate_positions(pos[0], step)
    if _batch.frame_text(elements, pos[0], charge) != text:
        raise ValueError(f"第 {step} 步坐标精度、注释或电子态与规范输入不符。")
    return pos[0]


def _raw_record(result, n, charge):
    if (
        not _identity(result, "xtb-relax", n, charge)
        or result.get("medium", "gas") != "gas"
        or result.get("electronic_temperature_k", 300) != 300
    ):
        raise ValueError("松弛结果的方法、原子数或电子态与原体系不匹配。")
    budget = result.get("max_steps")
    if (
        result.get("optimizer") != "L-BFGS"
        or result.get("force_threshold_eh_bohr") != FORCE_LIMIT
        or not _integer(budget, 1, 120)
        or not _integer(result.get("max_evaluations"), 2 * budget + 1, 2 * budget + 1)
        or not _integer(result.get("steps"), 0, budget)
        or not _integer(result.get("evaluations"), 0, result["max_evaluations"])
    ):
        raise ValueError("松弛算法、力阈值、已接受步或评估预算不一致。")
    status = result.get("status")
    term = result.get("termination")
    frames = result.get("trajectory")
    if (
        status not in ("success", "failed")
        or not isinstance(term, str)
        or term not in TERMINATIONS
        or type(result.get("geometry_converged")) is not bool
        or type(result.get("electronic_converged")) is not bool
        or (status == "success") != (term == "converged")
        or (status == "success") != result["geometry_converged"]
        or not isinstance(frames, list)
        or len(frames) > budget + 1
        or max(0, len(frames) - 1) != result["steps"]
        or result["evaluations"] < len(frames)
        or (status == "success" and (not result["electronic_converged"] or not frames))
        or (term == "electronic_failure" and result["electronic_converged"])
        or (term == "step_limit" and result["steps"] != budget)
        or (term == "evaluation_limit" and result["evaluations"] != result["max_evaluations"])
    ):
        raise ValueError("松弛终止原因、接受步数或收敛状态不自洽。")
    warnings = result.get("warnings")
    if (
        not isinstance(warnings, list)
        or not all(isinstance(w, str) for w in warnings)
        or not isinstance(result.get("summary"), str)
    ):
        raise ValueError("缺少松弛诊断说明。")
    keys = (
        "engine",
        "system_id",
        "method",
        "basis",
        "atom_count",
        "charge",
        "multiplicity",
        "status",
        "geometry_converged",
        "electronic_converged",
        "termination",
        "optimizer",
        "force_threshold_eh_bohr",
        "max_steps",
        "max_evaluations",
        "evaluations",
        "steps",
    )
    row = {k: result[k] for k in keys}
    reason = result.get("stop_reason")
    if isinstance(reason, str) and (
        reason == term or (status == "failed" and reason in FAILURE_DETAILS)
    ):
        row["stop_reason"] = reason
    return row, frames


def _validated_trace(xyz, result, elements, charge):
    start = _positions(xyz, elements, charge, 0)
    row, frames = _raw_record(result, len(elements), charge)
    if "start_sha256" in result and result["start_sha256"] != _digest(xyz):
        raise ValueError("松弛记录的起点校验值不符。")
    points = []
    aligned = []
    for i, entry in enumerate(frames):
        if (
            not isinstance(entry, dict)
            or not _integer(entry.get("step"), i, i)
            or not _number(entry.get("energy_eh"))
            or not _number(entry.get("max_force_eh_bohr"))
            or entry["max_force_eh_bohr"] < 0
            or not _vectors(entry.get("force_vectors_au"), len(elements))
        ):
            raise ValueError(f"第 {i} 步编号、总能、原子力或矢量维度无效。")
        if i == 0 and entry.get("xyz") != xyz:
            raise ValueError("实际初始坐标与授权的起点字节不一致。")
        if i and (
            points[-1]["max_force_eh_bohr"] <= FORCE_LIMIT
            or entry["energy_eh"] >= points[-1]["energy_eh"]
        ):
            raise ValueError("轨迹含收敛后追加的点或未经下降检查的试探点。")
        pos = _positions(entry.get("xyz"), elements, charge, i) if i else start
        norms = [math.hypot(*v) for v in entry["force_vectors_au"]]
        peak = max(norms)
        if not math.isclose(peak, entry["max_force_eh_bohr"], rel_tol=1e-11, abs_tol=1e-14) or (
            peak <= FORCE_LIMIT
        ) != (entry["max_force_eh_bohr"] <= FORCE_LIMIT):
            raise ValueError(f"第 {i} 步最大原子力与逐原子矢量不一致。")
        if i > 0:
            geom, rmsd = fit(pos, start)
        else:
            geom, rmsd = start, 0.0
        aligned.append(geom)
        points.append(
            {
                "step": i,
                "energy_eh": entry["energy_eh"],
                "delta_kj_mol": (entry["energy_eh"] - frames[0]["energy_eh"]) * KJ_MOL_PER_EH,
                "max_force_eh_bohr": entry["max_force_eh_bohr"],
                "max_force_atom": norms.index(peak) + 1,
                "rms_force_component_eh_bohr": math.sqrt(
                    math.fsum(x * x for x in norms) / (3 * len(norms))
                ),
                "rmsd_to_start_angstrom": rmsd if rmsd >= 1e-10 else 0.0,
                "xyz_sha256": _digest(entry["xyz"]),
            }
        )
    if row["geometry_converged"] and points[-1]["max_force_eh_bohr"] > FORCE_LIMIT:
        raise ValueError("末点最大原子力超过规定阈值，不能作为已收敛结构。")
    return row, points, aligned


def _track_distance(points, aligned, elements):
    """Illustrate one local distance, selected once from the endpoints, never a bond assignment."""
    start, last = aligned[0], aligned[-1]
    a, b = np.triu_indices(len(elements), k=1)
    distance = np.linalg.norm(start[a] - start[b], axis=1)
    changes = abs(np.linalg.norm(last[a] - last[b], axis=1) - distance)
    heavy = np.array(elements) != "H"
    ion = np.isin(elements, ["Li", "Na", "K", "Mg", "Ca"])
    near = distance <= 3.5
    non_h = near & heavy[a] & heavy[b]
    for mask in (non_h & (ion[a] | ion[b]), non_h, near, distance == min(distance)):
        if np.any(mask):
            eligible = np.flatnonzero(mask)
            break
    if np.max(changes[eligible]) < 1e-10:
        pair = eligible[np.argmin(distance[eligible])]
    else:
        pair = eligible[np.argmax(changes[eligible])]
    i, j = int(a[pair]), int(b[pair])
    initial_distance = math.dist(start[i], start[j])
    for item, pos in zip(points, aligned, strict=True):
        d = math.dist(pos[i], pos[j])
        change = d - initial_distance
        item.update(
            pair_i=i + 1,
            pair_j=j + 1,
            distance_angstrom=d,
            distance_change_angstrom=change if abs(change) >= 1e-10 else 0.0,
        )
    return i, j


def _write(out, name, label, text):
    # These archive basenames are fixed by the follow-up structure API, without an s1 prefix.
    if name not in _FILES:
        raise ValueError("松弛产物名称无效。")
    try:
        with (out.folder / name).open("xb") as f:
            f.write(text.encode("utf-8"))
    except FileExistsError as exc:
        raise ValueError("松弛文件已存在，需使用独立空目录。") from exc
    out.files.append({"path": name, "kind": name.rsplit(".", 1)[1], "label": label, "system_id": "s1"})


def _table(out, row, points):
    stream = io.StringIO(newline="")
    keys = (
        "step",
        "energy_eh",
        "delta_kj_mol",
        "max_force_eh_bohr",
        "max_force_atom",
        "rms_force_component_eh_bohr",
        "rmsd_to_start_angstrom",
        "pair_i",
        "pair_j",
        "distance_angstrom",
        "distance_change_angstrom",
        "xyz_sha256",
    )
    writer = csv.writer(stream)
    writer.writerow(["run_status", "termination", "force_threshold_eh_bohr", *keys])
    for point in points:
        writer.writerow([row["status"], row["termination"], FORCE_LIMIT, *(point[k] for k in keys)])
    _write(
        out,
        "trajectory.csv",
        "已接受点、力与结构变化（含步 0）" if points else "未取得有效点 · 仅表头",
        stream.getvalue(),
    )


def _summary(row, points, elements):
    first = points[0] if points else {}
    last = points[-1] if points else {}
    row.update(
        initial_energy_eh=first.get("energy_eh"),
        final_energy_eh=last.get("energy_eh"),
        delta_kj_mol=last.get("delta_kj_mol"),
        initial_max_force_eh_bohr=first.get("max_force_eh_bohr"),
        max_force_eh_bohr=last.get("max_force_eh_bohr"),
        history=[{k: r[k] for k in ("step", "energy_eh", "max_force_eh_bohr")} for r in points],
        values=[
            value("已接受移动数", row["steps"], "步"),
            value("实际评估次数", row["evaluations"], "次"),
        ],
    )
    state = FAILURE_DETAILS.get(row.get("stop_reason"), TERMINATIONS[row["termination"]])
    if not points:
        row["summary"] = f"{state}。未取得有效初始点，只有输入坐标，无可报告的能量、力或末次结构。"
        return
    label = "收敛点" if row["geometry_converged"] else "末次可用点（未收敛）"
    count = f"已接受 {row['steps']} 步移动" if row["steps"] else "仅有起点，未接受几何移动"
    peak = last["max_force_atom"]
    row["summary"] = (
        f"{state}，{count}。{label}总能 {last['energy_eh']:.10f} Eh，"
        f"相对起点 {last['delta_kj_mol']:+.5g} kJ/mol。"
        f"最大原子力 {last['max_force_eh_bohr']:.5g} Eh/bohr（{elements[peak - 1]}{peak}），"
        f"对齐 RMSD 为 {last['rmsd_to_start_angstrom']:.5g} Å。"
    )
    row["values"].extend(
        [
            value("起点总能", first["energy_eh"], "Eh"),
            value(label + "总能", last["energy_eh"], "Eh"),
            value(label + "减起点", last["delta_kj_mol"], "kJ/mol"),
            value("起点最大原子力", first["max_force_eh_bohr"], "Eh/bohr"),
            value(label + "最大原子力", last["max_force_eh_bohr"], "Eh/bohr"),
            value("最大原子力收敛阈值", FORCE_LIMIT, "Eh/bohr"),
            value(label + "对起点 RMSD", last["rmsd_to_start_angstrom"], "Å"),
        ]
    )


def _illustrate(out, row, points, aligned, elements, pair):
    from . import _relax_plots

    finished = row["geometry_converged"]
    label = "收敛点" if finished else "末次可用点（未收敛）"
    state = TERMINATIONS[row["termination"]]
    first, last = points[0], points[-1]
    a, b = pair
    tags = f"{elements[a]}{a + 1}–{elements[b]}{b + 1}"
    note = (
        "步 0 为实际起点，后续只列已接受的移动，不含回溯试探。横轴不代表物理时间。"
        f"相对总能以起点为零，1 Eh = {KJ_MOL_PER_EH:.8f} kJ/mol。"
        f"下图为最大逐原子力矢量模长，虚线为 {FORCE_LIMIT} Eh/bohr。"
    )
    out.figure(
        "s1",
        "s1-relaxation",
        f"松弛总能与最大原子力 · {state}",
        note,
        row["summary"] + "力阈值只检验局部几何收敛，不能替代频率与驻点类型核查。",
        _relax_plots.trace(points, finished, FORCE_LIMIT),
    )
    caption = (
        "按原子序号全原子等权 Kabsch 平移、旋转对齐至步 0，排除镜像。正交投影采用相同标尺，不放大位移。"
        "灰线沿用起点近邻，虚线标出的距离仅作几何示踪，不能据此认定成键。"
    )
    analysis = (
        f"{tags} 从 {first['distance_angstrom']:.5f} Å 变为 {last['distance_angstrom']:.5f} Å，"
        f"改变 {last['distance_change_angstrom']:+.4g} Å。{label}的 RMSD 为 {last['rmsd_to_start_angstrom']:.5g} Å。"
    )
    if len(points) == 1:
        analysis = f"只有起点，{tags} 间距 {first['distance_angstrom']:.5f} Å，未观察到可比较的移动。"
    analysis += (
        "优先在起点 3.5 Å 内含 Li、Na、K、Mg 或 Ca 的非氢对中选首尾距离变化最大者，"
        "依次回退至邻近非氢对、任意近邻或最近对。"
    )
    out.figure(
        "s1",
        "s1-relaxation-geometry",
        f"首尾几何对照 · {state}" if len(points) > 1 else f"起点几何 · {state}",
        caption,
        analysis,
        _relax_plots.geometry(points, aligned, elements, pair, finished),
    )
    row["values"].extend(
        [
            value(f"起点 {tags} 距离", first["distance_angstrom"], "Å"),
            value(f"{label} {tags} 距离", last["distance_angstrom"], "Å"),
        ]
    )


def summarize_relaxation(project: dict, plan: dict, out_dir: Path, *, xyz: str, result: dict) -> dict:
    """Archive unmodified accepted geometries, keeping rejected trials out of all plots."""
    if not isinstance(plan, dict) or not plan:
        raise ValueError("缺少已核准的松弛方案。")
    _, elements, charge = _context(project, plan)
    row, points, aligned = _validated_trace(xyz, result, elements, charge)
    out = Output(out_dir)
    if any(out.folder.iterdir()):
        raise ValueError("请为本轮松弛分析提供独立空目录。")
    out.warnings.extend(result["warnings"])
    _summary(row, points, elements)
    _write(out, "initial.xyz", "授权起点 · 未经本次松弛", xyz)
    if points:
        frames = result["trajectory"]
        _write(out, "trajectory.xyz", "实际起点与已接受的几何序列", "".join(p["xyz"] for p in frames))
        if len(points) > 1:
            out.add(
                "s1",
                "s1-relaxation.tcl",
                "VMD 手动查看已接受几何序列",
                vmd("trajectory.xyz", elements, len(points)),
            )
        if row["geometry_converged"]:
            _write(out, "relaxed.xyz", "通过最大原子力阈值的局部松弛结构", frames[-1]["xyz"])
        else:
            _write(out, "last.xyz", "末次可用坐标 · 未收敛", frames[-1]["xyz"])
        pair = _track_distance(points, aligned, elements)
        _illustrate(out, row, points, aligned, elements, pair)
    _table(out, row, points)
    if not row["geometry_converged"]:
        out.warnings.append("松弛未收敛。只保留实际计算记录，不可把末次可用数据作为收敛态。")
    out.warnings.append(
        "本次为气相有限体系的 GFN2-xTB 局部松弛，未计算 Hessian、频率或热力学校正。无法据此确认极小值、全局稳定性或自由能。"
    )
    row["warnings"] = list(dict.fromkeys(out.warnings))
    out.add(
        "s1",
        "s1-relaxation-status.txt",
        "松弛终止与单位说明",
        "\n".join(
            [
                "GFN2-xTB / L-BFGS",
                row["summary"],
                f"终止码 {row['termination']}，已接受移动 {row['steps']}/{row['max_steps']} 步，评估 {row['evaluations']}/{row['max_evaluations']} 次。",
                f"坐标与距离 Å，能量 Eh，能差为该步减起点（kJ/mol），力 Eh/bohr，最大原子力阈值 {FORCE_LIMIT}。",
                "步 0 为起点，原子从 1 编号。XYZ 保留原坐标，RMSD 采用全原子等权刚体对齐，排除镜像。",
                "表中最大力取每个原子三维力矢量模长的最大值，分量均方根按全部 3N 个力分量计算。",
                *row["warnings"],
                "",
            ]
        ),
    )
    return {**out.result(), "results": [row]}
