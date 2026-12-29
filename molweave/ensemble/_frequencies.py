"""Frequency overview, one on-demand normal mode and paired, explicitly signed XYZ seeds."""

from __future__ import annotations

import csv
import io
from pathlib import Path

import numpy as np

from ..visual.output import Output
from . import _frequency_plots as plots
from ._common import value, vmd
from ._frequency_data import AMPLITUDE, FAILURES, check
from ._relaxation import _digest

FILES = {"modes.csv", "mode-vectors.csv", "mode.xyz", "mode.vmd"}
PHASE = "沿记录的笛卡尔振型取正方向，整体相位任意。负波数表示虚频，不改变正负位移的定义。"
LIMITS = "气相 GFN2-xTB 局部谐振分析，波数和振型箭头不表示光谱强度。仅凭频率不能确定极小值、过渡态或反应路径。"
CHECK = (
    "两步长各按有符号波数升序对照。简并或换序时，同一序号未必对应同一物理振型。绝对差只反映步长敏感性。"
)
REVIEW = "任一步长的绝对波数小于 100 cm⁻¹、两组异号或含零、或绝对差超过 max(5 cm⁻¹, 1% × |主频|) 时标记复核。"
MOTION = "两端最大原子位移各为 0.10 Å，幅度仅供示意。多帧坐标不含时间、能量或动力学信息。"


def _output(path):
    out = Output(path)
    if any(out.folder.iterdir()):
        raise ValueError("频率分析需要独立空目录，以免混入旧结果。")
    return out


def _save(out, name, label, text):
    # The workbench expects these four unsuffixed archive basenames.
    if name not in FILES:
        raise ValueError("未知振型文件名。")
    try:
        with (out.folder / name).open("xb") as f:
            f.write(text.encode("utf-8"))
    except FileExistsError as exc:
        raise ValueError("振型文件已存在，请使用独立空目录。") from exc
    out.files.append({"path": name, "kind": name.split(".")[-1], "system_id": "s1", "label": label})


def _table(out, name, label, fields, rows):
    buf = io.StringIO(newline="")
    writer = csv.writer(buf)
    writer.writerow(fields)
    writer.writerows(rows)
    _save(out, name, label, buf.getvalue())


def _tables(out, data):
    row = data.row
    _table(
        out,
        "modes.csv",
        "谐振波数、步长对照与复核标记",
        [
            "index",
            "frequency_cm1",
            "check_frequency_cm1",
            "delta_cm1",
            "negative",
            "low_abs_lt_100",
            "uncertain",
            "step_angstrom",
            "check_step_angstrom",
        ],
        (
            [
                m["index"],
                m["frequency_cm1"],
                m["check_frequency_cm1"],
                m["delta_cm1"],
                int(m["frequency_cm1"] < 0),
                int(abs(m["frequency_cm1"]) < 100),
                int(m["uncertain"]),
                *row["steps_angstrom"],
            ]
            for m in row["modes"]
        ),
    )
    _table(
        out,
        "mode-vectors.csv",
        "全部振型 · 原子质量、原坐标与正相位方向",
        [
            "index",
            "frequency_cm1",
            "atom",
            "element",
            "mass_amu",
            "x_angstrom",
            "y_angstrom",
            "z_angstrom",
            "direction_x",
            "direction_y",
            "direction_z",
        ],
        (
            [m["index"], m["frequency_cm1"], i + 1, el, row["masses_amu"][i], *data.coords[i], *v[i]]
            for m, v in zip(row["modes"], data.directions, strict=True)
            for i, el in enumerate(data.elements)
        ),
    )


def _overview(out, data):
    row = data.row
    modes = row["modes"]
    negative = sum(m["frequency_cm1"] < 0 for m in modes)
    low = sum(abs(m["frequency_cm1"]) < 100 for m in modes)
    overlap = sum(-100 < m["frequency_cm1"] < 0 for m in modes)
    uncertain = sum(m["uncertain"] for m in modes)
    minimum = plots.number(modes[0]["frequency_cm1"])
    row.update(mode_count=len(modes), negative_count=negative, low_count=low, uncertain_count=uncertain)
    row["summary"] = (
        f"投影去除 {row['rigid_modes']} 个刚体自由度后有 {len(modes)} 个模式。"
        f"主步长最低波数 {minimum} cm⁻¹，负频 {negative} 个，低频（绝对波数小于 100 cm⁻¹）{low} 个，两类重叠 {overlap} 个。"
        f"双步长核查提示复核 {uncertain} 个模式。"
    )
    row["values"].extend(
        [
            value("中心总能", row["energy_eh"], "Eh"),
            value("中心最大原子力", row["max_force_eh_bohr"], "Eh/bohr"),
            value("振动模式", len(modes), "个"),
            value("最低波数", modes[0]["frequency_cm1"], "cm⁻¹"),
            value("负频", negative, "个"),
            value("低频（绝对值小于 100 cm⁻¹）", low, "个"),
            value("待复核", uncertain, "个"),
        ]
    )
    largest = max(modes, key=lambda m: m["delta_cm1"])
    out.warnings.append(REVIEW)
    if not any("简并" in w for w in out.warnings):
        out.warnings.append(CHECK)
    if not any("强度" in w for w in out.warnings):
        out.warnings.append(LIMITS)
    if negative:
        out.warnings.append(
            "发现负曲率方向，请核对振型、残余力及步长敏感性，必要时沿两侧微扰后独立重优化。"
        )
    out.figure(
        "s1",
        "s1-frequencies",
        "谐振波数与低频复核",
        "横轴为模式号，纵轴为主步长 0.005 Å 下的有符号波数（cm⁻¹）。橙方块表示虚频，青点为非负低频，紫环提示复核。"
        "右表列出最低波数及最接近零的其他模式，|Delta| 为与 0.010 Å 对照的绝对差。",
        row["summary"]
        + f"第 {largest['index']} 模式的步长绝对差最大，为 {plots.number(largest['delta_cm1'])} cm⁻¹。"
        + CHECK,
        plots.overview(row),
    )
    _tables(out, data)


def summarize_frequencies(project: dict, plan: dict, out_dir: Path, *, xyz: str, result: dict) -> dict:
    """Publish no spectrum when the two full calculations have not both passed validation."""
    data = check(project, plan, xyz, result)
    row = data.row
    out = _output(out_dir)
    out.warnings.extend(row["warnings"])
    row["values"] = [value("实际评估次数", row["evaluations"], "次")]
    notes = []
    if data.directions is None:
        row.update(mode_count=None, negative_count=None, low_count=None, uncertain_count=None)
        row["summary"] = FAILURES[row["termination"]] + "，未取得可供判读的完整频率与振型。"
        out.warnings.append(row["summary"])
    else:
        _overview(out, data)
        notes = [
            "主步长 0.005 Å，对照步长 0.010 Å，波数与绝对差单位均为 cm⁻¹。低频和负频计数可以重叠。",
            "模式与原子从 1 编号。mode-vectors.csv 按输入坐标轴列出质量（u）、参考坐标（Å）和无量纲笛卡尔振型，每个模式的最大原子方向模长为 1。",
            PHASE,
        ]
    row["warnings"] = list(dict.fromkeys(out.warnings))
    out.add(
        "s1",
        "s1-frequencies-status.txt",
        "振动频率核验与单位说明",
        "\n".join(
            [
                row["summary"],
                f"终止码 {row['termination']}，评估 {row['evaluations']}/{row['max_evaluations']} 次。",
                f"中心几何 SHA-256 {row['geometry_sha256']}",
                *notes,
                *row["warnings"],
                "",
            ]
        ),
    )
    return {**out.result(), "results": [row]}


def displace_frequency_mode(
    project: dict, plan: dict, *, xyz: str, result: dict, mode_index: int, sign: int
) -> str:
    """Use the original Cartesian phase, including for negative frequencies."""
    if type(sign) is not int or sign not in (-1, 1):
        raise ValueError("振型位移方向只能是整数 +1 或 -1。")
    data = check(project, plan, xyz, result)
    _, direction = data.select(mode_index)
    return data.frame(direction, sign)


def render_frequency_mode(
    project: dict, plan: dict, out_dir: Path, *, xyz: str, result: dict, mode_index: int
) -> dict:
    """Write one local mode package using precisely the same endpoints as the draft API."""
    data = check(project, plan, xyz, result)
    return render_verified_mode(data, out_dir, mode_index)


def render_verified_mode(data, out_dir, mode_index, *, side=None):
    """The original verified job and validated mass variants share the same frame convention."""
    xyz = data.xyz
    m, direction = data.select(mode_index)
    frames = [data.frame(direction, k / 10) for k in range(-10, 11)]
    out = _output(out_dir)
    f = plots.number(m["frequency_cm1"])
    label = "虚频" if m["frequency_cm1"] < 0 else "零频" if m["frequency_cm1"] == 0 else "正频"
    title = f"模式 {mode_index} · {label} {f} cm⁻¹"
    if side:
        title = f"质量组 {side} · {title}"
    top = int(np.argmax(np.linalg.norm(direction, axis=1)))
    caption = (
        f"{title}。青色箭头为正相位位移的正交投影，单独缩放。紫圈为最大位移原子 {data.elements[top]}{top + 1}。"
        "表中为输入坐标轴上的正位移分量（Å）。" + PHASE
    )
    analysis = (
        f"0.010 Å 对照值 {plots.number(m['check_frequency_cm1'])} cm⁻¹，绝对差 {plots.number(m['delta_cm1'])} cm⁻¹。"
        "灰线仅为参考结构近邻。近乎垂直于画面的分量可能不可见，完整分量见 CSV。" + MOTION
    )
    out.warnings.extend([PHASE, MOTION, CHECK, LIMITS])
    if m["uncertain"]:
        out.warnings.append("该模为低频、含零或对数值步长敏感，需复核。")
    out.figure(
        "s1",
        "s1-mode",
        title,
        caption,
        analysis,
        plots.mode_plot(data.elements, data.coords, m, direction, AMPLITUDE, side=side),
    )
    _save(out, "mode.xyz", "振型微扰 · 负向经中心到正向", "".join(frames))
    script = (
        "# Normal-mode illustration, not physical time. Negative / reference / positive: 0 / 10 / 20.\n"
        + vmd("mode.xyz", data.elements, len(frames))
        + "animate style rock\nmolinfo $mw set frame 10\n"
    )
    _save(out, "mode.vmd", "VMD 离线振型浏览脚本", script)
    out.table(
        "s1",
        "s1-mode",
        "原子质量与正负端点的笛卡尔位移",
        [
            "index",
            "frequency_cm1",
            "atom",
            "element",
            "mass_amu",
            "x_angstrom",
            "y_angstrom",
            "z_angstrom",
            "direction_x",
            "direction_y",
            "direction_z",
            "minus_dx_angstrom",
            "minus_dy_angstrom",
            "minus_dz_angstrom",
            "plus_dx_angstrom",
            "plus_dy_angstrom",
            "plus_dz_angstrom",
        ],
        (
            [
                mode_index,
                m["frequency_cm1"],
                i + 1,
                el,
                data.row["masses_amu"][i],
                *data.coords[i],
                *direction[i],
                *(-AMPLITUDE * direction[i]),
                *(AMPLITUDE * direction[i]),
            ]
            for i, el in enumerate(data.elements)
        ),
    )
    out.add(
        "s1",
        "s1-mode-info.txt",
        "振型方向、单位与 VMD 说明",
        "\n".join(
            [
                caption,
                analysis,
                "在独立 VMD 会话中从解压目录手动 source mode.vmd，按播放往返查看。仅显示原子，不推断键。",
                "VMD 帧 0、10、20 分别为负位移、中心和正位移。模式和原子从 1 编号，VMD index 从 0 编号。",
                "质量单位 u。direction 为最大原子模长归一到 1 的无量纲笛卡尔方向。端点坐标 = 中心坐标 ± 0.10 Å × direction。",
                f"负端 SHA-256 {_digest(frames[0])}",
                f"中心 SHA-256 {_digest(xyz)}",
                f"正端 SHA-256 {_digest(frames[-1])}",
                *out.warnings,
                "",
            ]
        ),
    )
    return out.result()
