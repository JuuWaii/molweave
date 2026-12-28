"""Offline geometry statistics for user-associated, unwrapped XYZ frames."""

from __future__ import annotations

import io
import re
from pathlib import Path

import numpy as np

from ..visual.output import Output
from . import _measurements, _plots
from ._common import fit, selected_structure, value, vmd, xyz

MAX_BYTES = 16 * 1024**2
MAX_FRAMES = 2_000
MAX_POSITIONS = 250_000
CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\u2028\u2029]")
NUMBER = re.compile(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:e[+-]?\d+)?")
UNSUPPORTED = re.compile(
    r"(?i)\b(?:lattice|pbc|cell|box|properties)\s*="
    r"|\b(?:pbc|(?<!non-)periodic|wrapped|scaled|fractional|bohrs?|a\.u\.|nanomet(?:re|er)s?|nm|pm)(?!\w)"
    r"|分数坐标|纳米|皮米|玻尔|晶胞"
)


def _coordinate(token):
    token = token.lower().replace("d", "e")
    if len(token) > 48 or not NUMBER.fullmatch(token):
        raise ValueError("请使用有限的十进制或科学记数法坐标。")
    v = float(token)
    if abs(v) > 1e5 or (v == 0 and re.search("[1-9]", token.partition("e")[0])):
        raise ValueError("坐标超出有效范围，绝对值须不大于 100000 Å。")
    return v


def _read(text, elements, *, limit=None, check_header=None, minimum=2, on_atom=None):
    if not isinstance(text, str) or len(text) > MAX_BYTES or len(text.encode("utf-8")) > MAX_BYTES:
        raise ValueError("请使用不超过 16 MiB 的 UTF-8 多帧 XYZ。")
    if CONTROL.search(text):
        raise ValueError("XYZ 包含控制字符或不支持的换行符。")
    if max(text.count("\n"), text.count("\r")) > MAX_POSITIONS + 3 * MAX_FRAMES:
        raise ValueError("XYZ 行数过多。上限 2000 帧、累计 25 万行原子坐标，请移除多余空行或分段。")
    direct = not text.startswith("\ufeff") and "\r" not in text.replace("\r\n", "")
    stream = io.StringIO(text.removeprefix("\ufeff"), newline=None)
    frames = []
    for line in stream:
        if not line.strip():
            direct = False
            continue
        i = len(frames) + 1
        if limit is not None and i > limit:
            raise ValueError(f"本次最多读取 {limit} 帧，请核对或拆分 XYZ。")
        if i > MAX_FRAMES or i * len(elements) > MAX_POSITIONS:
            raise ValueError("上限 2000 帧、累计 25 万行原子坐标，请先分段或抽帧。")
        if (
            not line.isascii()
            or not re.fullmatch(r"[0-9]{1,6}", line.strip())
            or int(line) != len(elements)
        ):
            raise ValueError(f"第 {i} 帧原子数必须与所选体系的 {len(elements)} 个原子一致。")
        header = stream.readline(4098)
        if len(header) > 4097 or UNSUPPORTED.search(header):
            raise ValueError(f"第 {i} 帧请用已展开周期边界、以 Å 为单位的普通四列 XYZ。")
        if check_header is not None:
            check_header(i, header.strip())
        direct &= len(header) <= 240 and len(line) < 32 and header.isascii()
        positions = []
        for j, element in enumerate(elements, 1):
            row = stream.readline(257)
            fields = row.split()
            if len(fields) != 4 or len(row) > 256 or not row.isascii():
                raise ValueError(f"第 {i} 帧原子 {j} 须含元素和三列 Å 坐标。")
            if fields[0].capitalize() != element:
                raise ValueError(f"第 {i} 帧原子 {j} 应为 {element}，请核对元素和顺序。")
            direct &= re.search(r"[0-9.][dD][+-]?[0-9]", row) is None
            try:
                positions.append(tuple(_coordinate(token) for token in fields[1:]))
            except ValueError as exc:
                raise ValueError(f"第 {i} 帧原子 {j} 坐标无效。{exc}") from exc
            if on_atom is not None:
                on_atom(i, element, fields[1:])
        if len(set(positions)) != len(elements):
            raise ValueError(f"第 {i} 帧存在完全重合的原子，请检查单位及坐标。")
        frames.append(np.array(positions))
    if len(frames) < minimum:
        if minimum == 1:
            raise ValueError("请提供一帧完整 XYZ。")
        raise ValueError("请提供至少两帧，每帧包含原子数、注释行和坐标。")
    return np.stack(frames), direct


def original_frames(text, elements, numbers, check_header=None):
    """Read and validate the complete source once, retaining only selected decimal tokens."""
    lines = {i: [str(len(elements)), "MolWeave XYZ (Angstrom)"] for i in numbers}

    def capture(i, element, tokens):
        if i in lines:
            lines[i].append(" ".join((element, *tokens)))

    frames, _ = _read(text, elements, check_header=check_header, on_atom=capture)
    if any(not 1 <= i <= len(frames) for i in lines):
        raise ValueError("原始帧号超出范围。")
    return {i: "\n".join(seq) + "\n" for i, seq in lines.items()}, frames


def original_frame(text, elements, number, check_header=None):
    xyz, frames = original_frames(text, elements, {number}, check_header)
    return xyz[number], frames


def _stats(frames):
    rmsd = [0.0]
    for i in range(1, len(frames)):
        frames[i], deviation = fit(frames[i], frames[0])
        # Suppress machine noise from rigid transformations below exported XYZ precision.
        rmsd.append(0.0 if deviation < 1e-10 else deviation)
    centered = frames - frames.mean(axis=1, keepdims=True)
    rg = np.sqrt((centered**2).sum(axis=2).mean(axis=1))
    if np.ptp(rg) < 1e-10:
        rg.fill(rg[0])
    fluctuation = ((frames - frames.mean(axis=0)) ** 2).sum(axis=2)
    rmsf = np.sqrt(fluctuation.mean(axis=0))
    rmsf[rmsf < 1e-10] = 0.0
    center = int(np.argmin(fluctuation.mean(axis=1))) if any(rmsd) else 0
    return rmsd, rg.tolist(), rmsf.tolist(), center


def _read_measured(project, plan, sid, text, measurements):
    _, _, elements = selected_structure(project, plan, sid)
    if len(elements) < 2:
        raise ValueError("刚体对齐后的内部形状比较至少需要两个原子。")
    groups = _measurements.selections(measurements, len(elements))
    frames, direct = _read(text, elements)
    # Internal coordinates are defined on input coordinates. _stats aligns frames in place.
    return elements, frames, direct, _measurements.measure(frames, groups, elements)


def measure_trajectory(
    project: dict, plan: dict, *, system_id: str, text: str, measurements: list[dict]
) -> list[dict]:
    """Recheck measurement rows against the source XYZ without fitting or writing artifacts."""
    return _read_measured(project, plan, system_id, text, measurements)[3]


def analyze_trajectory(
    project: dict,
    plan: dict,
    out_dir: Path,
    *,
    system_id: str = "s1",
    text: str,
    measurements: list[dict] | None = None,
) -> dict:
    """Analyze all atoms and all frames with uniform weights. Lead stores the source separately."""
    sid = system_id
    out = Output(out_dir)
    elements, frames, direct, measured = _read_measured(
        project, plan, sid, text, [] if measurements is None else measurements
    )
    rmsd, rg, rmsf, center = _stats(frames)
    n = len(frames)
    mean_rmsd, mean_rg = sum(rmsd) / n, sum(rg) / n
    peak = rmsd.index(max(rmsd)) + 1
    stem = f"{sid}-trajectory"
    out.table(
        sid,
        stem,
        "每帧对齐偏差与回转半径",
        ["frame", "RMSD_to_frame_1_A", "Rg_A", "nearest_to_mean"],
        ((i + 1, rmsd[i], rg[i], int(i == center)) for i in range(n)),
    )
    out.table(
        sid,
        stem + "-rmsf",
        "对齐后各原子的均方根波动",
        ["atom", "element", "RMSF_A"],
        ((i, e, f) for i, (e, f) in enumerate(zip(elements, rmsf), 1)),
    )
    aligned = stem + "-aligned.xyz"
    out.add(
        sid,
        aligned,
        "首帧对齐的完整几何序列",
        "".join(
            xyz(elements, frame, f"Frame {i} aligned to frame 1 (angstrom)")
            for i, frame in enumerate(frames, 1)
        ),
    )
    out.add(
        sid,
        stem + "-representative.xyz",
        "最接近平均构型的实有帧",
        xyz(elements, frames[center], f"Frame {center + 1} nearest aligned mean (angstrom)"),
    )
    out.add(
        sid,
        stem + "-view.tcl",
        "VMD 原始帧浏览" if direct else "VMD 对齐帧浏览",
        vmd("trajectory.xyz" if direct else aligned, elements, n),
    )
    caption = (
        f"导入 {n} 帧，每帧 {len(elements)} 个原子。全原子等权 Kabsch 对齐至首帧，仅平移和旋转。"
        "回转半径 Rg 按几何中心等权计算。橙点标出首次最大值，横轴为输入帧号。"
    )
    change = (
        f"第 {peak} 帧相对首帧的 RMSD 最大（{max(rmsd):.5g} Å），含首帧的均值为 {mean_rmsd:.5g} Å。"
        if any(rmsd)
        else "各帧对齐后的 RMSD 均小于 10⁻¹⁰ Å，未分辨出内部形状变化。"
    )
    summary = change + (
        f"Rg 范围 {min(rg):.4f}–{max(rg):.4f} Å，平均 {mean_rg:.4f} Å。"
        f"第 {center + 1} 帧最接近对齐后的平均构型。"
    )
    analysis = (
        summary + "Rg 描述这一组原子的空间分散程度，片段相对位移也会改变它。"
        "逐原子 RMSF 以各原子对齐后的平均位置为基准。几何变化无法单独证明动力学平衡或反应机制。"
    )
    out.figure(sid, stem, "构型偏差与回转半径", caption, analysis, _plots.trajectory(rmsd, rg))
    out.warnings.extend(
        [
            "仅核对各帧原子数和元素顺序，无法识别同元素原子互换。须自行核对编号并预先展开周期边界。",
            "所有帧等权，未剔除平衡段或检验采样独立性。未读取时间间隔，不能推断速率、自由能或平衡布居。",
        ]
    )
    if not direct:
        out.warnings.append("原文含特殊格式，VMD 脚本改用规范化的对齐坐标，原始帧另存。")
    if any(np.linalg.matrix_rank(f - f.mean(axis=0), tol=1e-8) < 2 for f in frames):
        out.warnings.append("存在共线结构，绕轴旋转不唯一，对齐后的逐原子波动需谨慎解释。")
    if measured:
        _measurements.export(out, sid, stem, measured)
    result = {
        "engine": "trajectory",
        "system_id": sid,
        "status": "success",
        "method": "多帧 XYZ · 等权 Kabsch 首帧对齐、RMSD、Rg 与 RMSF",
        "basis": "导入的非周期坐标，无轨道基组",
        "summary": summary,
        "values": [
            value("帧数", n, "帧"),
            value("每帧原子数", len(elements), "个"),
            value("平均 RMSD（含首帧）", mean_rmsd, "Å"),
            value("最大 RMSD", max(rmsd), "Å"),
            value("平均回转半径 Rg", mean_rg, "Å"),
            value("最小 Rg", min(rg), "Å"),
            value("最大 Rg", max(rg), "Å"),
            value("最大逐原子 RMSF", max(rmsf), "Å"),
            value("代表帧序号", center + 1, "帧"),
        ],
        "warnings": out.warnings.copy(),
    }
    if measured:
        result.update(frame_count=n, measurements=measured)
    return {**out.result(), "results": [result]}
