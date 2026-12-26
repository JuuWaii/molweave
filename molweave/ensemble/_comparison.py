"""Match Calc's per-frame records to prepared inputs and compare only a validated complete batch."""

from __future__ import annotations

import math
import re
from hashlib import sha256
from itertools import pairwise
from pathlib import Path

from ..visual import prepare_structure
from ..visual.output import Output
from ..visual.views import draw_structure
from . import _batch, _distance, _plots, _trajectory
from ._batch import BASIS, METHOD
from ._common import value

# CODATA 2022 Hartree (J) and exact Avogadro constant (mol^-1).
KJ_MOL_PER_EH = 4.3597447222060e-18 * 6.02214076e23 / 1000
CLOSE_KJ_MOL = 1.0  # A prompt for follow-up, not a method error bound.
STEM = "s1-xtb-batch"


def _inputs(project, plan, frames, indices, source, scan):
    if not isinstance(plan, dict) or not isinstance(frames, list):
        raise ValueError("请提供本轮核准的子方案和独立 XYZ 列表。")  # noqa: TRY004 - workbench input contract
    system, elements = _batch.context(project, source, plan)
    n = len(frames)
    _batch.validate_mapping(source, indices, n, len(elements))
    if source == "distance":
        prepared = _distance.generate(project, system, elements, scan)
        if frames != prepared["frames"]:
            raise ValueError("本批坐标、帧数或顺序与原始两片段距离序列不一致。")
        return system, elements, prepared
    if scan is not None:
        raise ValueError("仅片段间距离序列可以附带距离参数。")
    for i, frame in enumerate(frames, 1):
        if not isinstance(frame, str) or not 1 <= len(frame) <= 131072:
            raise ValueError(f"第 {i} 帧需要完整的独立 XYZ 文本。")
        pos, _ = _trajectory._read(frame, elements, limit=1, minimum=1)
        _batch.validate_positions(pos[0], i)
        if frame != _batch.frame_text(elements, pos[0], system["charge"]):
            raise ValueError(f"第 {i} 帧未经本批次规范化，请重新预览。")
    return system, elements, None


def _number(v):
    # Same sanity limits as the single-point worker.
    return type(v) in (float, int) and -1e8 < v < 1e8


def _vectors(v, n):
    return (
        isinstance(v, list)
        and len(v) == n
        and all(isinstance(x, list) and len(x) == 3 and all(map(_number, x)) for x in v)
    )


def _reason(record):
    # Calc provides controlled error descriptions. Never reproduce log bodies or paths.
    s = record.get("summary")
    if isinstance(s, str) and re.fullmatch(r"[\w .，。；、（）()×：+-]{1,180}", s):
        return "未通过计算检查，" + s
    return "单点未成功，请核查本帧的独立计算记录。"


def _verify(row, r, frame, elements, charge):
    """Return the reason on failure. Populate numerical data only at the end."""
    if "job_label" in r:
        if r["job_label"] != f"s1-xtb-f{row['frame_index']:02d}":
            return "原始单点文件名与批次序号不一致。"
        row["job_label"] = r["job_label"]
    for name in ("input_sha256", "output_sha256", "raw_sha256"):
        if name in r:
            if not isinstance(r[name], str) or not re.fullmatch("[0-9a-f]{64}", r[name]):
                return "单点文件校验值格式异常。"
            row[name] = r[name]
    if r.get("status") != "success":
        return _reason(r)
    if (
        r.get("engine") != "xtb"
        or r.get("method") != METHOD
        or r.get("system_id") != "s1"
        or r.get("basis") != BASIS
        or r.get("medium") != "gas"
        or r.get("electronic_temperature_k") != 300
        or r.get("converged") is not True
        or any(
            type(r.get(k)) is not int or r[k] != v
            for k, v in (("charge", charge), ("multiplicity", 1), ("atom_count", len(elements)))
        )
    ):
        return "计算方法、体系、电子态、介质、电子温度或收敛标记不符。"
    if (
        r.get("xyz") != frame
        or r.get("frame_sha256") != row["frame_sha256"]
        or r.get("xyz_sha256") != row["frame_sha256"]
    ):
        return "计算记录与本帧的坐标或校验值不一致。"
    versions = r.get("versions")
    if (
        not isinstance(versions, dict)
        or not isinstance(versions.get("tblite"), str)
        or not re.fullmatch(r"[0-9][a-zA-Z0-9.+_-]{0,31}", versions["tblite"])
    ):
        return "未取得有效的 tblite 版本号。"
    forces, gradients = r.get("force_vectors_au"), r.get("gradient_eh_bohr")
    if (
        not _number(r.get("energy_eh"))
        or not _vectors(forces, len(elements))
        or not _vectors(gradients, len(elements))
    ):
        return "总能、力或梯度缺失、非有限或维度不符。"
    if any(
        f != -g
        for vec, grad in zip(forces, gradients, strict=True)
        for f, g in zip(vec, grad, strict=True)
    ):
        return "力与梯度的负值不一致。"
    norms = [math.hypot(*v) for v in forces]
    peak = norms.index(max(norms))
    rms = math.sqrt(math.fsum(v * v for v in norms) / (3 * len(elements)))
    if (
        type(r.get("max_force_atom")) is not int
        or r["max_force_atom"] != peak + 1
        or any(
            not _number(r.get(k)) or not math.isclose(r[k], v, rel_tol=1e-11, abs_tol=1e-14)
            for k, v in (("max_force_eh_bohr", norms[peak]), ("rms_gradient_eh_bohr", rms))
        )
    ):
        return "力诊断与逐原子矢量不一致。"
    site = elements[peak] + str(peak + 1)
    row.update(
        status="success",
        energy_eh=r["energy_eh"],
        max_force_eh_bohr=norms[peak],
        max_force_atom=peak + 1,
        force_site=site,
        force_component_rms_eh_bohr=rms,
        tblite=versions["tblite"],
        summary=f"单点收敛，最大原子力位于 {site}。",
    )
    return None


def _audit(frames, results, indices, elements, charge, warnings, source):
    records = {}
    n = len(frames)
    unexpected = not isinstance(results, list)
    fractional = []
    for r in results if isinstance(results, list) else ():
        i = r.get("frame_index") if isinstance(r, dict) else None
        if type(i) is not int or not 1 <= i <= n:
            unexpected = True
        else:
            records[i] = None if i in records else r
    if unexpected:
        warnings.append("存在无法关联输入帧的计算记录，不能进行整批能量比较。")
    rows = []
    for i, (frame, original) in enumerate(zip(frames, indices, strict=True), 1):
        row = {
            "frame_index": i,
            "source_index": original,
            "status": "failed",
            "energy_eh": None,
            "relative_kj_mol": None,
            "max_force_eh_bohr": None,
            "frame_sha256": sha256(frame.encode()).hexdigest(),
        }
        rows.append(row)
        if i not in records:
            row["summary"] = "缺少该帧的单点结果。"
        elif records[i] is None:
            row["summary"] = "同一帧有重复计算记录，无法唯一对应。"
        else:
            record = records[i]
            if source == "trajectory" and (
                record.get("batch_source", source) != source
                or type(record.get("source_index", original)) is not int
                or record.get("source_index", original) != original
                or "distance_angstrom" in record
                or "scan" in record
            ):
                row["summary"] = "单点记录与原始轨迹帧的来源或编号不符。"
                continue
            issue = _verify(row, record, frame, elements, charge)
            if issue:
                row["summary"] = issue
            elif isinstance(record.get("warnings"), list) and any(
                isinstance(w, str) and "分数占据" in w for w in record["warnings"]
            ):
                fractional.append(i)
    if fractional:
        warnings.append(
            "第 " + "、".join(map(str, fractional)) + " 帧存在分数占据，建议核对近简并与自旋。"
        )
    if len({row["tblite"] for row in rows if row["status"] == "success"}) > 1:
        unexpected = True
        warnings.append("各帧 tblite 版本不一致，不合并比较。")
    return rows, not unexpected and all(r["status"] == "success" for r in rows)


def _comparison(rows, warnings):
    ordered = sorted(rows, key=lambda r: r["energy_eh"])
    minimum = ordered[0]
    energies = [r["energy_eh"] for r in ordered]
    for row in rows:
        row["relative_kj_mol"] = (row["energy_eh"] - energies[0]) * KJ_MOL_PER_EH
        row["energy_rank"] = energies.index(row["energy_eh"]) + 1
        row["closest_gap_kj_mol"] = (
            min(abs(row["energy_eh"] - other["energy_eh"]) for other in rows if row is not other)
            * KJ_MOL_PER_EH
        )
        row["close_pair_le_1_kj_mol"] = int(row["closest_gap_kj_mol"] <= CLOSE_KJ_MOL)
    closest = min(pairwise(ordered), key=lambda ab: ab[1]["energy_eh"] - ab[0]["energy_eh"])
    gap = (closest[1]["energy_eh"] - closest[0]["energy_eh"]) * KJ_MOL_PER_EH
    if gap <= CLOSE_KJ_MOL:
        i, j = [r["frame_index"] for r in closest]
        warnings.append(
            f"第 {i} 与第 {j} 帧能量最接近，差 {gap:.4g} kJ/mol。"
            "≤1 kJ/mol 仅作近简并复核提示，不能据此量化误差或断定优劣。"
        )
    if energies[0] == energies[1]:
        warnings.append("存在相同的本批最低总能，按输入顺序导出首个并列帧。")
    return minimum, ordered[-1]["relative_kj_mol"], gap


def _table(out, rows, source, charge, scan):
    keys = [
        "frame_index",
        "source_index",
        "status",
        "energy_eh",
        "relative_kj_mol",
        "energy_rank",
        "closest_gap_kj_mol",
        "close_pair_le_1_kj_mol",
        "max_force_eh_bohr",
        "max_force_atom",
        "force_site",
        "force_component_rms_eh_bohr",
        "tblite",
        "frame_sha256",
        "job_label",
        "input_sha256",
        "output_sha256",
        "raw_sha256",
        "summary",
    ]
    columns, anchors = [], []
    if scan is not None:
        columns = ["anchor_a", "anchor_b"]
        anchors = [scan["anchor_a"], scan["anchor_b"]]
        keys.insert(2, "distance_angstrom")
    out.table(
        "s1",
        STEM,
        "逐帧 GFN2-xTB 单点与原子力诊断",
        ["source", "method", "charge", "multiplicity", *columns, *keys],
        ([source, METHOD, charge, 1, *anchors, *(r.get(k) for k in keys)] for r in rows),
    )


def _origin(source, row):
    if source == "distance":
        return f"实测锚距 {row['distance_angstrom']:.5f} Å"
    if source == "trajectory":
        return f"原始轨迹帧 {row['source_index']}"
    origin = "原 RDKit 代表" if source == "rdkit" else "原 XYZ 帧"
    return f"{origin} {row['source_index']}"


def _figures(out, system, frames, rows, source, minimum, summary, scan):
    i = minimum["frame_index"]
    label = f"本批第 {i} 帧，{_origin(source, minimum)}"
    title = "固定几何相对能与最大原子力"
    reading = "请核实近邻接触、构型与分片，再用同级计算优化并复核相对能。"
    axis = "按批次输入顺序，横轴不代表时间或反应路径。"
    if scan is not None:
        title = "片段间距离序列 · 相对能与最大原子力"
        axis = (
            f"横轴为原子 {scan['anchor_a']} 与 {scan['anchor_b']} 的实测距离（Å）。"
            "片段 1 固定，片段 2 沿原锚轴平移，片内几何不变。虚线只连接相邻采样点。"
        )
        reading = "最大原子力是全体系逐原子矢量模长的最大值，不能当作沿锚轴的片段合力。"
    caption = (
        axis + "相对能以本批最低 GFN2-xTB 总能为零，"
        f"1 Eh = {KJ_MOL_PER_EH:.8f} kJ/mol。下图为各帧原子力矢量模长的最大值，单位 Eh/bohr。"
        "原子序号从 1 开始，并列时标注首个原子。橙色标出整批最大值。"
    )
    if source == "rdkit":
        caption += "R 对应本次选取的原始代表序号，未引用力场势能。"
    elif source == "trajectory":
        caption += "每个刻度先列批内序号，T 后列原始轨迹帧号。仅比较所选帧，未对齐、插值或优化。"
    if any(row["close_pair_le_1_kj_mol"] for row in rows):
        caption += "本批存在相差不超过 1 kJ/mol 的几何，表中顺序仅按数值排列，需复核方法和几何敏感性。"
    out.figure(
        "s1",
        STEM,
        title,
        caption,
        summary + reading,
        _plots.distance(rows, scan) if scan is not None else _plots.batch(rows, source),
    )
    frame = frames[i - 1]
    stem = STEM + "-lowest"
    out.add("s1", stem + ".xyz", f"本批最低单点能输入坐标（{label}）", frame)
    snapshot = prepare_structure(
        {**system, "format": "xyz", "text": frame, "name": f"GFN2-xTB 最低单点能 · 本批第 {i} 帧"}
    )
    first = len(out.figures)
    draw_structure(out, snapshot, stem)
    for fig in out.figures[first:]:
        fig["caption"] = label + "，本批最低单点能的固定输入几何，未做结构优化。" + fig["caption"]
        fig["analysis"] = (
            f"该帧总能 {minimum['energy_eh']:.10f} Eh，原子 {minimum['force_site']} "
            f"的受力最大，为 {minimum['max_force_eh_bohr']:.5g} Eh/bohr。" + fig["analysis"]
        )


def compare_xtb(
    project: dict,
    plan: dict,
    out_dir: Path,
    *,
    frames: list[str],
    results: list[dict],
    indices: list[int],
    source: str,
    scan: dict | None = None,
) -> dict:
    """Create one summary and its artifacts. Retain input order even when the energies reorder."""
    system, elements, prepared = _inputs(project, plan, frames, indices, source, scan)
    out = Output(out_dir)
    if any(out.folder.iterdir()):
        raise ValueError("请为本批比较提供独立空目录，避免混入其他批次的图表或最低帧。")
    charge = system["charge"]
    rows, complete = _audit(frames, results, indices, elements, charge, out.warnings, source)
    extra = {}
    if prepared is not None:
        extra = _distance.metadata(system, scan, prepared)
        out.warnings.extend(prepared["warnings"])
        for row, distance in zip(rows, extra["distances_angstrom"], strict=True):
            row["distance_angstrom"] = distance
    count = len(rows)
    successes = sum(r["status"] == "success" for r in rows)
    values = [value("批次帧数", count, "帧"), value("成功且可核对", successes, "帧")]
    lowest = spread = None
    if complete:
        minimum, spread, gap = _comparison(rows, out.warnings)
        lowest = minimum["frame_index"]
        peak = max(rows, key=lambda r: r["max_force_eh_bohr"])
        summary = (
            f"{count} 帧 GFN2-xTB 固定几何单点均收敛。第 {lowest} 帧（{_origin(source, minimum)}）"
            f"为本批最低，跨度 {spread:.5g} kJ/mol，最小帧间能差 {gap:.4g} kJ/mol。"
            f"整批最大原子力为 {peak['max_force_eh_bohr']:.5g} Eh/bohr"
            f"（第 {peak['frame_index']} 帧 {peak['force_site']}）。"
        )
        values.extend(
            [
                value("本批最低帧序号", lowest, "帧"),
                value("本批最低总能", minimum["energy_eh"], "Eh"),
                value("总能跨度", spread, "kJ/mol"),
                value("最小两帧能差", gap, "kJ/mol"),
                value("整批最大原子力", peak["max_force_eh_bohr"], "Eh/bohr"),
            ]
        )
        if prepared is not None:
            summary += "最低值仅限所采各点，不能据此确定平衡距离、势垒或结合能。"
            if lowest in (1, count) and all(r is minimum or r["relative_kj_mol"] > 0 for r in rows):
                summary += "最低采样点在区间端点，区间外趋势未知。"
            values.append(value("最低采样帧实测锚距", minimum["distance_angstrom"], "Å"))
        _figures(out, system, frames, rows, source, minimum, summary, scan)
    else:
        summary = f"本批 {count} 帧，{successes} 帧有可核对的成功记录。批次不完整，仅保留逐帧原始数值与状态，不给出排名或相对能。"
        out.warnings.append(summary)
        for row in rows:
            if row["status"] == "failed":
                label = f"第 {row['frame_index']} 帧"
                if source == "trajectory":
                    label = f"批内{label}（{_origin(source, row)}）"
                out.warnings.append(f"{label}，{row['summary']}")
    _table(out, rows, source, charge, scan)
    out.warnings.append(
        "仅比较本批同组成、同电子态和同设置的气相输入几何。未做优化、频率、热力学或溶剂修正。受力小也不能证明极小值，单点能差不能推断自由能、布居或速率。"
    )
    if source == "rdkit":
        out.warnings.append(
            "沿用原代表几何和序号，力场势能不参与本批单点比较。有限采样无法保证找到全局最低构象。"
        )
    elif source == "trajectory":
        out.warnings.append(
            "frame_index 为批内序号，source_index 为原始轨迹帧号。"
            "本批只包含选中的固定几何，不能推断整段轨迹的最低能、结合自由能或动力学过程。"
        )
    result = {
        "engine": "xtb-batch",
        "system_id": "s1",
        "method": METHOD,
        "basis": BASIS,
        "status": "success" if complete else "failed",
        "summary": summary,
        "values": values,
        "warnings": list(dict.fromkeys(out.warnings)),
        "frame_count": count,
        "success_count": successes,
        "atom_count": len(elements),
        "charge": charge,
        "multiplicity": 1,
        "complete": complete,
        "lowest_frame": lowest,
        "spread_kj_mol": spread,
        "frames": rows,
        **extra,
    }
    return {**out.result(), "results": [result]}
