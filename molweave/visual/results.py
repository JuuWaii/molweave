"""Data-driven plots. Never synthesize missing spectral lines or energy levels."""

from __future__ import annotations

import math

from .canvas import BLUE, GRID, INK, MUTED, ORANGE, TEAL, Canvas
from .output import Output
from .prepare import prepare_structure, system_id
from .views import draw_structure


def valid(value):
    return type(value) in (float, int) and abs(value) <= 1e10 and math.isfinite(value)


def sequence(values):
    return isinstance(values, list) and 0 < len(values) <= 10000 and all(valid(v) for v in values)


def _ticks(lo, hi, n=6):
    raw = (hi - lo) / n
    base = 10 ** math.floor(math.log10(raw))
    step = next(x * base for x in [1, 2, 2.5, 5, 10, 20] if x * base >= raw)
    return [step * k for k in range(math.ceil(lo / step), math.floor(hi / step) + 1)]


def _limits(values, zero=False):
    lo, hi = min(values), max(values)
    if zero:
        lo, hi = min(lo, 0), max(hi, 0)
    margin = max((hi - lo) * 0.09, max(abs(hi), abs(lo)) * 1e-6, 1e-10)
    if lo == hi:
        margin = max(1, abs(lo) * 0.1)
    return lo - margin, hi + margin


def _axis(c, lo, hi):
    def y(v):
        return 435 - 310 * (v - lo) / (hi - lo)

    for value in _ticks(lo, hi):
        c.line((113, y(value)), (914, y(value)), MUTED if value == 0 else GRID)
        c.text(101, y(value), f"{value:.5g}", 14, MUTED, "end")
    c.line((113, 125), (113, 435), MUTED)
    return y


def _sticks(xs, ys, title, xlabel, ylabel, legend, *, reverse=False):
    c = Canvas()
    c.header(title, legend)
    lo, hi = _limits(xs)

    def x(v):
        fraction = (v - lo) / (hi - lo)
        return 113 + 801 * (1 - fraction if reverse else fraction)

    c.text(113, 94, ylabel, 16, MUTED)
    c.text(514, 526, xlabel, 18, INK, "middle")
    c.line((113, 435), (914, 435), MUTED)
    for tick in _ticks(lo, hi, 9):
        c.line((x(tick), 435), (x(tick), 442), MUTED)
        c.text(x(tick), 461, f"{tick:.6g}", 14, MUTED, "middle")
    if ys is not None:
        y = _axis(c, 0, max(ys) * 1.17 if max(ys) > 1e-10 else 1)
        for v, u in zip(xs, ys):
            color = ORANGE if reverse and v < 0 else TEAL
            c.line((x(v), 435), (x(v), y(u)), color, 2.6)
            c.dot(x(v), y(u), 3.5, color)
        # Peak labels are selected, raw tabular output preserves every point.
        placed = []
        for i in sorted(range(len(xs)), key=lambda k: -ys[k]):
            if len(placed) >= 4 or ys[i] <= 0:
                break
            px = x(xs[i])
            if all(abs(px - other) > 100 for other in placed):
                c.text(px, y(ys[i]) - 20, f"{xs[i]:.2f}", 15, INK, "middle")
                placed.append(px)
    else:
        for v in xs:
            c.line((x(v), 175), (x(v), 435), TEAL if v >= 0 else ORANGE, 2.2)
    return c


def _vibrations(out, sid, stem, r, caption):
    modes = r.get("frequencies")
    if not sequence(modes):
        if modes is not None:
            out.warnings.append("振动频率缺失、非有限或超出 10000 项，未绘制。")
        return
    columns = ["mode", "frequency_cm^-1"]
    data = [list(range(1, len(modes) + 1)), modes]
    negatives = sum(v < 0 for v in modes)
    summary = f"共 {len(modes)} 个振动模式，负频率 {negatives} 个，最低值 {min(modes):.2f} cm⁻¹。"
    if negatives:
        summary += "橙色表示负频率（虚频），需核对振型、收敛和计算条件，无法单凭计数鉴定过渡态。"
    for key, short, title, field, axis, unit in (
        ("ir_intensities", "ir", "红外强度", "IR_km_mol^-1", "IR intensity  /  km mol^-1", "km/mol"),
        (
            "raman_activities",
            "raman",
            "拉曼活性",
            "Raman_A^4_amu^-1",
            "Raman activity  /  Å^4 amu^-1",
            "Å⁴/amu",
        ),
    ):
        values = r.get(key)
        if values is None:
            continue
        if not sequence(values) or len(values) != len(modes) or min(values) < 0:
            out.warnings.append(f"{title}与频率未一一匹配或数值异常，未补值。")
            continue
        columns.append(field)
        data.append(values)
        positive = [i for i, v in enumerate(modes) if v > 0]
        analysis = summary
        if positive:
            i = max(positive, key=lambda k: values[k])
            analysis += f"正频模式中最大{title}为 {values[i]:.5g} {unit}，对应第 {i + 1} 模式（{modes[i]:.2f} cm⁻¹）。"
        if short == "raman":
            analysis += "拉曼活性未换算成实验散射强度。"
        c = _sticks(
            modes,
            values,
            "IR transitions" if short == "ir" else "Raman activities",
            "Wavenumber  /  cm^-1",
            axis,
            "CALCULATED   /   " + ("REAL & IMAGINARY" if negatives else "UNSCALED"),
            reverse=True,
        )
        out.figure(
            sid,
            stem + "-" + short,
            title + "棒图",
            caption + "原始模式顺序见表，未展宽、未缩放。",
            analysis,
            c,
        )
    if len(data) == 2:
        c = _sticks(
            modes,
            None,
            "Vibrational modes",
            "Wavenumber  /  cm^-1",
            "Mode positions only",
            "NO INTENSITY DATA",
            reverse=True,
        )
        out.figure(
            sid,
            stem + "-modes",
            "振动模式位置",
            caption + "仅显示频率位置，等长线无强度意义。",
            summary,
            c,
        )
    out.table(sid, stem + "-vibrations", "振动模式原始数据", columns, zip(*data))


def _electronic(out, sid, stem, r, caption):
    states = r.get("excited_states")
    if not states:
        return
    fields = ["state", "energy_ev", "wavelength_nm", "oscillator_strength"]
    if (
        not isinstance(states, list)
        or len(states) > 10000
        or any(
            not isinstance(row, dict)
            or not all(valid(row.get(k)) for k in fields)
            or type(row["state"]) is not int
            or min(row[k] for k in fields[:3]) <= 0
            or row[fields[3]] < 0
            for row in states
        )
    ):
        out.warnings.append("激发态数据不完整或超出范围，未绘制电子跃迁图。")
        return
    rows = [[row[k] for k in fields] for row in states]
    _, nm, f = fields[1:]
    c = _sticks(
        [s[nm] for s in states],
        [s[f] for s in states],
        "Electronic transitions",
        "Wavelength  /  nm",
        "Oscillator strength  /  dimensionless",
        "CALCULATED   /   STICKS",
    )
    top = max(states, key=lambda s: s[f])
    analysis = (
        f"表中 {len(rows)} 个激发态的最大振子强度为 {top[f]:.5g}，"
        f"对应第 {top['state']} 态，能量 {top['energy_ev']:.4f} eV、波长 {top[nm]:.2f} nm。"
        "未加入温度、线形或仪器响应，不能直接给出实验吸收峰。"
    )
    out.table(sid, stem + "-excited", "激发态数据", fields, rows)
    out.figure(sid, stem + "-excited", "电子跃迁棒图", caption + "纵轴为无量纲振子强度。", analysis, c)


def _energies(out, sid, stem, r, caption):
    rows = [
        (label, r[key])
        for key, label in (
            ("interaction_kj_mol", "Uncorrected"),
            ("interaction_cp_kj_mol", "Counterpoise"),
        )
        if valid(r.get(key))
    ]
    if not rows:
        return
    c = Canvas()
    c.header("Interaction energy", "FROZEN GEOMETRY")
    c.text(113, 93, "Energy  /  kJ mol^-1", 16, MUTED)
    c.text(514, 526, "Reference at zero   /   separated fragments", 16, INK, "middle")
    y = _axis(c, *_limits([v for _, v in rows], zero=True))
    c.line((113, y(0)), (914, y(0)), MUTED, 1.6)
    for x, (label, v) in zip([510] if len(rows) == 1 else [340, 685], rows):
        color = TEAL if label == "Counterpoise" else BLUE
        c.line((x, y(0)), (x, y(v)), color, 84)
        c.text(x, y(v) + (15 if v < 0 else -15), f"{v:+.4f}", 17, color, "middle")
        c.text(x, 465, label, 17, INK, "middle")
    analysis = "".join(
        ("计入 CP 校正" if k == "Counterpoise" else "未校正") + f"时为 {v:+.4f} kJ/mol。"
        for k, v in rows
    )
    if valid(r.get("bsse_kj_mol")):
        analysis += f"报告的 BSSE 校正量为 {r['bsse_kj_mol']:+.4f} kJ/mol。"
    analysis += (
        "零点为冻结几何下片段能量之和。负值表示所用模型下相对能量降低，未包含结构弛豫或热力学校正。"
    )
    out.table(sid, stem + "-interaction", "相互作用能数据", ["treatment", "energy_kJ_mol^-1"], rows)
    out.figure(
        sid,
        stem + "-interaction",
        "冻结几何相互作用能",
        caption + "请核对片段划分和基组，结果不能直接解释为结合自由能。",
        analysis,
        c,
    )


def _frontier(out, sid, stem, r, caption):
    values = {
        v.get("label"): v["value"]
        for v in r.get("values", [])
        if isinstance(v, dict)
        and isinstance(v.get("label"), str)
        and valid(v.get("value"))
        and v.get("unit") == "Eh"
    }
    rows = []
    for spin in ("Alpha", "Beta"):
        h, l = values.get(spin + " HOMO"), values.get(spin + " LUMO")
        if h is not None and l is not None:
            rows.append([spin, h, l, l - h])
    if not rows:
        return
    c = Canvas()
    legend = "HOMO   /   LUMO"
    scf = r.get("scf_method")
    if (
        r.get("engine") == "gaussian"
        and isinstance(scf, str)
        and 0 < len(scf) <= 24
        and scf.isascii()
        and scf.isprintable()
    ):
        legend = f"SCF   {scf}    /    " + legend
        caption += f"日志的 SCF Done 标记为 {scf}，图示占据与虚轨道本征值，不能当作相关能。"
    c.header("Frontier orbital energies", legend)
    c.text(113, 93, "Orbital energy  /  Eh", 16, MUTED)
    c.text(514, 526, "Occupied and unoccupied levels by spin channel", 16, INK, "middle")
    y = _axis(c, *_limits([val for row in rows for val in row[1:3]]))
    analysis = []
    for x, (spin, h, l, gap) in zip([510] if len(rows) == 1 else [340, 685], rows):
        c.text(x, 465, spin, 17, INK, "middle")
        for k, level, color, offset in (("HOMO", h, TEAL, 17), ("LUMO", l, ORANGE, -17)):
            c.line((x - 100, y(level)), (x + 100, y(level)), color, 3.5)
            c.text(
                x, y(level) + offset * (1 if l >= h else -1), f"{k}    {level:.5f}", 16, color, "middle"
            )
        analysis.append(f"{spin} 通道 HOMO {h:.5f} Eh，LUMO {l:.5f} Eh，差值 {gap:.5f} Eh。")
    out.table(
        sid, stem + "-levels", "前线轨道能量", ["spin", "HOMO_Eh", "LUMO_Eh", "difference_Eh"], rows
    )
    out.figure(
        sid,
        stem + "-levels",
        "前线轨道能级",
        caption + "仅显示完整配对的能级。",
        "".join(analysis) + "轨道能差不能直接代替光学跃迁能。该图不含轨道空间分布。",
        c,
    )


def _geometry(out, sid, stem, r, original, caption):
    if not r.get("xyz"):
        return False
    if original.get("periodic") or original.get("cell"):
        out.warnings.append("输出 XYZ 缺少可核对的周期信息，未将其视为原周期体系的结构结果。")
        return False
    try:
        s = prepare_structure(
            {"id": sid, "name": original.get("name", sid), "format": "xyz", "text": r["xyz"]}
        )
    except ValueError as exc:
        out.warnings.append(f"输出几何校验失败，未出结构图。{exc}")
        return False
    if out.comparison_method and s.get("cell"):
        out.warnings.append("Gaussian 分子对照不能使用周期输出坐标。")
        return False
    if original and [a["element"] for a in original["atoms"]] != [a["element"] for a in s["atoms"]]:
        out.warnings.append("输出元素顺序或原子数与输入不符，未关联输出几何。")
        return False
    out.add(sid, stem + "-frame.xyz", "日志输出坐标", s["xyz"])
    start = len(out.figures)
    draw_structure(out, s, stem + "-frame", calculated=True)
    for fig in out.figures[start:]:
        fig["caption"] = caption + fig["caption"]
    return True


def _indexed_series(values, title, horizontal, vertical, *, connect):
    """Plot in source order. Index starts at 1 even for a single point."""
    n = len(values)
    c = Canvas()
    c.header(title, "SCF   /   RELATIVE TO LAST" if connect else "FORCE MAGNITUDE")
    c.text(113, 94, vertical, 16, MUTED)
    c.text(514, 526, horizontal, 17, INK, "middle")
    lo, hi = _limits(values, zero=True)
    y = _axis(c, lo if connect else 0, hi)

    def x(i):
        return 514 if n == 1 else 124 + 779 * (i - 1) / (n - 1)

    c.line((113, 435), (914, 435), MUTED)
    ticks = range(1, n + 1) if n <= 14 else sorted({1 + round((n - 1) * j / 8) for j in range(9)})
    for index in ticks:
        c.line((x(index), 435), (x(index), 442), MUTED)
        c.text(x(index), 461, index, 14, MUTED, "middle")
    high = max(range(n), key=values.__getitem__)
    for i, val in enumerate(values, 1):
        p = x(i), y(val)
        if connect and i > 1:
            c.line((x(i - 1), y(values[i - 2])), p, TEAL, 1.9)
        if not connect and n < 120:
            c.line((p[0], 435), p, "#A3BBD1", 2.2)
        c.dot(*p, 4 if n <= 120 else 1.6, TEAL if connect else BLUE)
    if connect:
        c.dot(x(n), y(values[-1]), 5, ORANGE)
        c.text(910, 94, "Final record", 15, ORANGE, "end")
    else:
        c.dot(x(high + 1), y(values[high]), 5, ORANGE)
        c.text(910, 94, f"Maximum   /   #{high + 1}", 15, ORANGE, "end")
    return c


def _periodic(out, sid, stem, r, original, caption):
    diagnostic = r.get("status") == "partial"
    history = r.get("scf_history_eh")
    if history is not None:
        if not sequence(history):
            out.warnings.append("SCF 历史字段为空、异常或超过 10000 项，未作图。")
        else:
            relative = [e - history[-1] for e in history]
            c = _indexed_series(
                relative,
                "SCF only   /   INCOMPLETE OUTPUT" if diagnostic else "SCF energy history",
                "SCF record index",
                "E(i) - E(final)  /  Eh",
                connect=True,
            )
            analysis = (
                f"按输出顺序共 {len(history)} 条 SCF 能量记录，首值 {history[0]:.12g} Eh，"
                f"末值 {history[-1]:.12g} Eh。"
            )
            if len(history) > 1:
                if history[-1] == history[-2]:
                    analysis += "后两条在打印精度内相同，不能据此认定残差为零。"
                else:
                    analysis += f"按打印精度，最后两条之差为 {history[-1] - history[-2]:+.6g} Eh。"
            analysis += "图中以末条能量为零点。收敛应结合日志中的残差和停止条件核对。"
            out.table(
                sid,
                stem + "-scf",
                "SCF 诊断记录（输出不完整）" if diagnostic else "SCF 能量记录",
                ["record", "energy_Eh", "relative_to_last_Eh"],
                zip(range(1, len(history) + 1), history, relative),
            )
            out.figure(
                sid,
                stem + "-scf",
                "记录不完整 · SCF 迭代诊断" if diagnostic else "SCF 能量历程",
                caption + "横轴为能量记录序号，不代表动力学时间。",
                analysis,
                c,
            )
    if diagnostic:
        return
    forces = r.get("force_vectors_au")
    if forces is None:
        return
    if (
        not isinstance(forces, list)
        or not 1 <= len(forces) <= 20000
        or any(
            not isinstance(row, list) or len(row) != 3 or not all(valid(v) for v in row)
            for row in forces
        )
    ):
        out.warnings.append("受力数组不是有效的 N×3 有限数值，未生成原子力图。")
        return
    if (original and len(forces) != len(original["atoms"])) or (
        r.get("atom_count") is not None and len(forces) != r["atom_count"]
    ):
        out.warnings.append("受力数组与原子数不符，无法确认编号，未生成原子力图。")
        return
    norms = [math.hypot(*row) for row in forces]
    peak = max(range(len(norms)), key=norms.__getitem__)
    c = _indexed_series(
        norms, "Atomic forces", "Atom index in output", "|F|  /  Eh bohr^-1", connect=False
    )
    row = ", ".join(f"{v:+.6g}" for v in forces[peak])
    analysis = (
        f"共 {len(norms)} 个原子，输出序号 {peak + 1} 的力模最大（并列取首个），"
        f"|F| = {norms[peak]:.6g} Eh/bohr，笛卡尔分量为 ({row}) Eh/bohr。"
        "不可仅凭力模判断几何优化收敛或晶格稳定性。"
    )
    out.table(
        sid,
        stem + "-forces",
        "原子力及模长",
        ["output_index", "fx_Eh_bohr^-1", "fy_Eh_bohr^-1", "fz_Eh_bohr^-1", "norm_Eh_bohr^-1"],
        ([i, *v, norm] for i, (v, norm) in enumerate(zip(forces, norms), 1)),
    )
    out.figure(
        sid,
        stem + "-forces",
        "各原子受力大小",
        caption + "编号按输出顺序，请核对与输入的原子映射。",
        analysis,
        c,
    )


def _atomic(out, sid, stem, r, original, caption):
    """Plot signed atomic properties, preserving non-consecutive nucleus indices."""
    n = len(original.get("atoms", [])) or r.get("atom_count")
    data = []
    charges = r.get("mulliken_charges_e")
    if charges is not None:
        if sequence(charges) and (not n or n == len(charges)):
            data.append(
                (
                    "mulliken",
                    "Mulliken 原子电荷",
                    "Mulliken charges",
                    "e",
                    list(enumerate(charges, 1)),
                    "电荷布居依赖方法和基组，不能直接用作氧化态。",
                )
            )
        else:
            out.warnings.append("Mulliken 记录与原子数不匹配或超出范围，未绘制。")
    nmr = r.get("nmr")
    if nmr is not None:
        if (
            isinstance(nmr, list)
            and 0 < len(nmr) <= 10000
            and all(
                isinstance(rec, dict)
                and type(rec.get("atom")) is int
                and 1 <= rec["atom"] <= (n or 20000)
                and valid(rec.get("shielding_ppm"))
                and (
                    not original or original["atoms"][rec["atom"] - 1]["element"] == rec.get("element")
                )
                for rec in nmr
            )
            and len({rec["atom"] for rec in nmr}) == len(nmr)
        ):
            data.append(
                (
                    "shielding",
                    "各向同性核屏蔽",
                    "Isotropic nuclear shielding",
                    "ppm",
                    sorted((rec["atom"], rec["shielding_ppm"]) for rec in nmr),
                    "未使用参照物，仅为屏蔽常数，不表示化学位移或实验谱峰。",
                )
            )
        else:
            out.warnings.append("核屏蔽表序号或数值异常，未绘制。")
    for key, label, name, unit, rows, notes in data:
        c = Canvas()
        c.header(name, "ATOMIC PROPERTIES")
        c.text(113, 94, name + "  /  " + unit, 16, MUTED)
        c.text(514, 526, "Atom index in output", 17, INK, "middle")
        c.text(715, 94, "Negative", 15, ORANGE)
        c.text(825, 94, "Nonnegative", 15, BLUE)
        y = _axis(c, *_limits([v for _, v in rows], zero=True))
        low, high = rows[0][0], rows[-1][0]
        c.line((113, 435), (914, 435), MUTED)
        ticks = (
            range(low, high + 1)
            if high - low <= 13
            else sorted({low + round((high - low) * j / 8) for j in range(9)})
        )

        def x(i, low=low, high=high):
            return 514 if low == high else 126 + 772 * (i - low) / (high - low)

        for tick in ticks:
            c.text(x(tick), 460, tick, 14, MUTED, "middle")
        for i, v in rows:
            color = ORANGE if v < 0 else BLUE
            if len(rows) < 120:
                c.line((x(i), y(0)), (x(i), y(v)), color, 2)
            c.dot(x(i), y(v), 4 if len(rows) < 120 else 1.6, color)
        small = min(rows, key=lambda pair: pair[1])
        large = max(rows, key=lambda pair: pair[1])
        analysis = (
            f"共 {len(rows)} 条记录，最小值为 {small[1]:.6g} {unit}（输出原子 {small[0]}），"
            f"最大值为 {large[1]:.6g} {unit}（输出原子 {large[0]}）。" + notes
        )
        out.table(sid, stem + "-" + key, label, ["output_index", key + "_" + unit], rows)
        out.figure(sid, stem + "-" + key, label, caption + "横轴为输出原子序号。", analysis, c)


def _comparison_ready(r, plan, original):
    """Only accept the isolated, validated plotting copy. Stored results remain partial."""
    if (
        r.get("comparison") is not True
        or r.get("association") != "comparison"
        or r.get("engine") != "gaussian"
        or r.get("source") != "import"
        or r.get("status") != "success"
        or r.get("parser_status") != "success"
        or r.get("normal_termination") is not True
        or not r.get("values")
        or not original.get("atoms")
        or r.get("atom_count") != len(original["atoms"])
    ):
        return False
    for key in ("charge", "multiplicity"):
        if type(r.get(key)) is not int or r[key] != original.get(key):
            return False
    for key in ("method", "basis"):
        value = r.get(key)
        if (
            not isinstance(value, str)
            or value != plan.get(key)
            or not value.isascii()
            or not value.isprintable()
            or len(value) > 256
            or value.strip().lower() in {"", "unknown"}
        ):
            return False
    return True


def render_results(project, plan, results, out_dir):
    out = Output(out_dir)
    by_id = {s["id"]: s for s in project.get("structures", [])}
    selected = set(plan.get("system_ids") or [])
    for no, r in enumerate(results, 1):
        sid = system_id(r.get("system_id"))
        if (
            r.get("association") == "mismatch"
            or (selected and sid not in selected)
            or (r.get("plan_id") and r["plan_id"] != plan.get("id"))
        ):
            out.warnings.append(f"{sid} 结果与当前方案关联不符，已跳过绘图。")
            continue
        original = by_id.get(sid, {})
        comparison = r.get("comparison") or r.get("association") == "comparison"
        if comparison and not _comparison_ready(r, plan, original):
            out.warnings.append(f"{sid} 对照记录不完整或关联不符，未绘制对照图。")
            continue
        stem = f"{sid}-r{no}"
        method = "/".join(filter(None, [r.get("method"), r.get("basis")])) or "方法未标明"
        out.comparison_method = method if comparison else None
        caption = f"{sid} · {r.get('engine', '')} {method}。"
        if comparison:
            caption += "请核对同元素原子的映射和日志计算条件。"
        elif r.get("source") == "import":
            caption += "外部导入，需核对体系及方案。"
        if r.get("warnings"):
            caption += "请同时核对结果警告。"
        if r.get("status") != "success":
            out.warnings.append(f"{sid} 第 {no} 项未完整成功，保留原输出，不据此生成结论图。")
            if (
                r.get("status") == "partial"
                and r.get("engine") == "cp2k"
                and r.get("scf_converged") is True
                and r.get("normal_termination") is True
                and sequence(r.get("scf_history_eh"))
                and len(r["scf_history_eh"]) == r.get("scf_steps")
            ):
                _periodic(
                    out,
                    sid,
                    stem + "-diagnostic",
                    r,
                    original,
                    "输出不完整，仅供 SCF 诊断。" + caption,
                )
            continue
        geometry_ok = _geometry(out, sid, stem, r, original, caption)
        if comparison and not geometry_ok:
            continue
        _periodic(out, sid, stem, r, original, caption)
        _atomic(out, sid, stem, r, original, caption)
        for plot in (_vibrations, _electronic, _frontier, _energies):
            plot(out, sid, stem, r, caption)
    return out.result()
