"""Corroborate independent Gaussian 09 Opt and Freq jobs, never a concatenated log."""

from __future__ import annotations

import re
from decimal import Decimal

import numpy as np

from . import _g09_alignment as fit
from . import _g09_optimization as optimization
from . import _g09_vibrations as vibrations
from . import _gaussian as g09
from ._common import ELEMENTS

ENERGY_LIMIT = Decimal("0.000001")
_MARKER = re.compile(rb"MOLWEAVE[ \t]+SYNTHETIC[ \t]+EXAMPLE", re.ASCII | re.IGNORECASE)
_FAILED = re.compile(
    r"\b(?:nonconvergence|not converged|scf failure|did not converge|convergence not achieved)\b",
    re.IGNORECASE,
)
_CONFLICT = re.compile(
    r"(?im)^(?:point number\s*:\s*[0-9]+\s+path number|pseudopotential parameters|"
    r"eump[0-9]|e2\s*=|ccsd\(t\)\s*=|open shell scf:|--\s*link1|link1:)"
)
_META = (
    "source_sha256",
    "revision",
    "method",
    "scf_method",
    "basis",
    "charge",
    "multiplicity",
    "atom_count",
    "elements",
    "orientation_line",
    "termination_line",
    "xyz",
)
_LEVEL = re.compile(r"(\S+) \(([56]D), (7F|10F)\)", re.ASCII)
_NUMERICAL = ("SCF=", "INT=")
_ANGULAR = {"5D", "6D", "7F", "10F"}
# Reconstruct only ordinary built-in, all-electron basis choices. More
# spellings may be *read* than can be safely written as a Gaussian keyword.
_OUTPUT_BASES = {
    "STO-3G",
    "3-21G",
    "DEF2SVP",
    "DEF2TZVP",
    "DEF2TZVPP",
    "DEF2QZVP",
    *(
        base + plus + "G" + pol
        for base in ("6-31", "6-311")
        for plus in ("", "+", "++")
        for pol in ("", "(D)", "(D,P)", "(2D,P)", "(2D,2P)", "(2DF,P)", "(3DF,3PD)")
    ),
    *(aug + "CC-PV" + z + "Z" for aug in ("", "AUG-") for z in "DTQ"),
}


class InvalidPair(ValueError):
    """Safe local explanations with no source excerpts."""


def _settings(lines, index):
    # Both parsers have already checked their own route and its position.
    # Export only recognized, canonical tokens. Never copy a route or Link0.
    tokens = []
    for line in lines[index : index + 17]:
        if re.fullmatch(r"-{3,}", line):
            break
        tokens.extend(line.upper().split())
    return _route_settings(tokens)


def _route_settings(tokens):
    fields = []
    for token in tokens:
        if token in vibrations._EXTRAS and token not in _ANGULAR:
            fields.append(token.replace("INTEGRAL=", "INT=").replace("SCF=(TIGHT)", "SCF=TIGHT"))
        elif optimization._OPT.fullmatch(token):
            # An optimization tolerance is useful context for a low mode,
            # never part of the new single Freq route.
            fields.extend(
                "OPT=" + t for t in re.split(r"[=(,)]", token) if t in {"LOOSE", "TIGHT", "VERYTIGHT"}
            )
    if any(sum(t.startswith(k) for t in fields) > 1 for k in (*_NUMERICAL, "GEOM=")):
        raise InvalidPair("存在重复或互相冲突的 SCF、积分网格或几何读取设置。")
    return sorted(fields)


def _basis(source):
    m = _LEVEL.fullmatch(source["basis"])
    if not m or not source["basis"].isascii():
        return None
    name = m[1].upper()
    if not vibrations._BASIS.fullmatch(name):
        return None
    return vibrations._basis_key(name), m[2], m[3]


def _settings_label(s):
    return "、".join(_numeric(s)) or "未明示"


def _numeric(s):
    return [t for t in s["settings"] if t.startswith(_NUMERICAL)]


def _summary(raw, row, lines, route, state, basis, scf):
    if any(_CONFLICT.match(s) for s in lines):
        raise InvalidPair("存在其他作业、特殊计算或理论层级冲突的标记，请核对独立的基态计算。")
    matched = optimization._SCF.fullmatch(lines[scf])
    if not matched or matched[1].upper() != row["scf_method"]:
        raise InvalidPair("无法逐字核对 SCF Done 的方法、能量、单位或迭代记录。")
    info = {k: row[k] for k in _META}
    info.update(
        synthetic=bool(_MARKER.search(raw)),
        route_line=route + 1,
        charge_line=state + 1,
        basis_line=basis + 1,
        scf_line=scf + 1,
        first_atom_line=row["orientation_line"] + 5,
        last_atom_line=row["orientation_line"] + 4 + row["atom_count"],
        energy_printed=matched[2],
        energy_eh=float(matched[2]),
        settings=_settings(lines, route),
    )
    return info


def _repeated_geometry(lines, info):
    """A repeated record must not describe another handedness, atom order or SCF."""
    xyz = fit.positions(info["xyz"])
    before = info["orientation_line"] - 1
    source = next((j for j in range(before - 1, -1, -1) if lines[j] == "Input orientation:"), None)
    if source is not None:
        _, points, _ = vibrations._structure(lines, source, limit=optimization.MAX_ATOMS)
        if not fit.matches(xyz, points):
            raise InvalidPair("同一作业的输入取向与标准取向不能按原序作正旋转叠合。")
    start = next((j for j, s in enumerate(lines) if s.startswith(("1\\1\\", "1|1|"))), None)
    if start is None:
        return
    # The standalone parsers checked the envelope, route, charge and revision.
    end = next(j for j in range(start, len(lines)) if lines[j].endswith("@"))
    sep = lines[start][1]
    fields = "".join(lines[start : end + 1]).split(sep * 2, 4)
    coords = fields[3].split(sep)[1:]
    if len(coords) != info["atom_count"]:
        raise InvalidPair("归档的原子数与标准取向不一致。")
    packed = []
    for el, row in zip(info["elements"], coords, strict=True):
        parts = row.split(",", 4)
        if len(parts) != 4 or parts[0] != el:
            raise InvalidPair("归档中的原子编号、元素或坐标格式无法核对。")
        packed.append([g09._number(c) for c in parts[1:]])
    if np.max(np.abs(packed)) > 1e5 or not fit.matches(xyz, np.asarray(packed)):
        raise InvalidPair("末尾归档与计算的标准取向不一致。")
    energies = [s[3:] for s in fields[4].split(sep) if s.startswith("HF=")]
    if len(energies) != 1 or not re.fullmatch(r"-?[0-9]{1,8}\.[0-9]{5,14}", energies[0]):
        raise InvalidPair("归档中缺少可复核的 SCF 能量或有多份记录。")
    a, b = Decimal(energies[0]), Decimal(info["energy_printed"])
    if abs(a - b) > sum(Decimal(1).scaleb(v.as_tuple().exponent) for v in (a, b)) / 2:
        raise InvalidPair("末尾归档与 SCF Done 能量相互矛盾。")


def _opt(raw):
    original = optimization.parse(raw)
    last = original["steps"][-1]
    lines = vibrations._input(raw)
    source = _summary(
        raw,
        {**original, **last},
        lines,
        original["route_line"] - 1,
        original["charge_line"] - 1,
        last["basis_line"] - 1,
        last["scf_line"] - 1,
    )
    source.update(
        {k: original[k] for k in ("step_count", "max_steps", "status", "status_line")},
        step_line=last["step_line"],
    )
    _repeated_geometry(lines, source)
    return source, original["steps"]


def _freq(raw):
    original = vibrations.parse(raw)
    lines = vibrations._input(raw)
    route = next(i for i, t in enumerate(lines) if g09._is_route(t))
    state = next(i for i, t in enumerate(lines) if re.match(r"Charge =.*Multiplicity", t))
    basis = next(i for i, t in enumerate(lines) if t.startswith("Standard basis:"))
    scf = next(i for i, t in enumerate(lines) if t.startswith("SCF Done:"))
    # A Freq may print a stationary-point check *after* its modes.
    # Apply Opt's special-path exclusions only before that first frequency
    # header. Contradictory electronic/termination records matter anywhere.
    before = lines[: original["frequency_line"] - 1]
    header = next(i for i, s in enumerate(lines) if s.startswith("Gaussian 09:"))
    if any(_FAILED.search(s) for s in lines):
        raise InvalidPair("日志另有不收敛或电子迭代失败的记录，不能仅凭 SCF Done 配对。")
    if (
        optimization._SPECIAL.search("\n".join(before))
        or any(
            re.match(r"(?i)(?:Step\s+number|Optimization\s+(?:stopped|completed))", s) for s in before
        )
        or any(re.match(r"(?i)Entering Link 1\s*=", s) for s in lines[header:])
    ):
        raise InvalidPair("发现优化迭代、其他作业或特殊计算记录。请用单独的常规 Freq 输出。")
    source = _summary(raw, original, lines, route, state, basis, scf)
    source["frequency_line"] = original["frequency_line"]
    _repeated_geometry(lines, source)
    return source, original


def _read(reader, raw, label):
    try:
        return reader(raw)
    except (InvalidPair, optimization.InvalidOptimization, vibrations.InvalidVibration) as exc:
        # The two existing parsers emit fixed diagnostics and line numbers only.
        raise InvalidPair(f"{label} 文件无法核对。{exc}") from None
    except (ValueError, StopIteration, IndexError, ArithmeticError, np.linalg.LinAlgError):
        raise InvalidPair(f"{label} 文件缺项，或无法确认坐标与打印值的一致性。") from None


def _route(opt):
    basis = _basis(opt)
    if opt["synthetic"]:
        return None, "虚构教学示例不能生成计算输入。请提供自己的完整 Opt 输出。"
    if opt["status"] != "converged":
        return None, "优化未收敛。请先核对判据并取得明确完成的优化输出。"
    if opt["atom_count"] > vibrations.MAX_ATOMS:
        return None, "独立频率阅读器最多核对 100 个原子。"
    if not basis:
        return None, "缺少标准基组或打印的 d、f 角动量约定，请回原输入核对。"
    name, d, f = basis
    if (
        name not in _OUTPUT_BASES
        or opt["method"] not in vibrations._METHODS
        or any(ELEMENTS.index(e) > 18 for e in opt["elements"])
    ):
        return None, "只为 H 至 Ar 和支持的内置全电子基组准备输入。请人工核对元素及基组覆盖。"
    # Only known tokens validated by the parsers appear in a newly built job.
    tokens = ["#P", "Freq", f"{opt['method']}/{name}", d, f, *_numeric(opt)]
    route = " ".join(tokens)
    if len(route) > 72:
        route = " ".join(tokens[:5]) + "\n" + " ".join(tokens[5:])
    return route, "只按已打印的层级和末步六位 Å 坐标准备一份独立 Freq。请核对原输入及未打印的默认设置。"


def gjf(view):
    """Only for a fresh internal view, not user-supplied JSON or a route string."""
    opt = view["opt"]
    route, _ = _route(opt)
    if not route or not view["can_prepare"] or view["freq"] is not None:
        raise InvalidPair("当前来源不允许生成独立频率输入。")
    xyz = "\n".join(opt["xyz"].splitlines()[2:])
    return (
        f"{route}\n\nMW Opt SHA256 {opt['source_sha256']}\n\n{opt['charge']} {opt['multiplicity']}\n{xyz}\n\n"
    ).encode("ascii")


def _check(key, label, ok, detail):
    return {"key": key, "label": label, "ok": bool(ok), "detail": detail}


def _summary_modes(original):
    fields = ("index", "frequency_cm1", "ir_km_mol", "line", "first_atom_line", "last_atom_line")
    return {
        **{k: original[k] for k in ("linear", "mode_count", "negative_count", "low_count")},
        "modes": [{k: m[k] for k in fields} for m in original["modes"]],
    }


def _check_geometry(opt, freq, steps, checks, warnings):
    if opt["elements"] != freq["elements"]:
        if opt["atom_count"] != freq["atom_count"]:
            message = (
                f"原子数不同（{opt['atom_count']} 与 {freq['atom_count']}）。请检查是否选了同一体系。"
            )
        else:
            i = next(
                i
                for i, (a, b) in enumerate(zip(opt["elements"], freq["elements"], strict=True))
                if a != b
            )
            message = (
                f"第 {i + 1} 个原子分别为 {opt['elements'][i]} 与 {freq['elements'][i]}，不重排原子。"
            )
        checks.append(_check("order", "原子数和元素顺序", False, message))
        return None
    checks.append(
        _check("order", "原子数和元素顺序", True, "按相同原子序号一一核对，不交换同元素原子。")
    )
    g = fit.compare(opt, freq)
    distances = g["max_pair_delta_a"] <= fit.PAIR_LIMIT
    aligned = (
        g["rmsd_a"] <= fit.RMSD_LIMIT
        and g["max_residual_a"] <= fit.RESIDUAL_LIMIT
        and not g["reflection_risk"]
    )
    pair = g["max_pair"]
    checks.append(
        _check(
            "distances",
            "所有原子对距离",
            distances,
            f"最大差在 {pair[0]}–{pair[1]} 号，{g['max_pair_delta_a']:.7g} Å。"
            + ("请检查其他构型、原子顺序或中间步。" if not distances else "在打印误差范围内。"),
        )
    )
    reason = "只允许平移和正旋转，未缩放、未反射。"
    if not aligned:
        reason = (
            "距离近似相同但正旋转不符。请核对手性镜像和原子编号。"
            if distances
            else "叠合残差超限，请核对是否取到优化末步。"
        )
    mobile = fit.positions(freq["xyz"])
    fits_last = distances and aligned
    if fits_last and g["max_residual_a"] > 1e-10:
        # Within the print envelope, an exact earlier geometry and SCF
        # is stronger conflicting evidence. Don't silently prefer the last.
        energy = Decimal(freq["energy_printed"])
        for s in reversed(steps[:-1]):
            if Decimal(s["energy_printed"]) == energy and fit.matches(
                fit.positions(s["xyz"]), mobile, exact=True
            ):
                aligned = False
                reason = (
                    f"末步虽在舍入范围内，几何与 SCF 却精确对应较早的第 {s['index']} 步。"
                    "无法排除取错步骤，请回查原输入。"
                )
                break
    checks.append(_check("alignment", "末步刚体叠合", aligned, reason))
    if not fits_last:
        # Diagnostic only. A hit here never substitutes for the final step.
        earlier = [s["index"] for s in steps[:-1] if fit.matches(fit.positions(s["xyz"]), mobile)]
        if earlier:
            also = f"等 {len(earlier)} 个较早步" if len(earlier) > 1 else "（较早步）"
            warnings.append(
                f"几何接近优化第 {earlier[-1]} 步{also}，请核对文件。不能替代第 {len(steps)} 步。"
            )
    if g["degenerate"]:
        warnings.append("线性或接近共线，绕轴方向可能不唯一。请结合原编号和距离复核。")
    return g


def _compare(view, freq, original, steps):
    opt = view["opt"]
    checks = view["checks"]
    warnings = view["warnings"]
    compatible = opt["synthetic"] == freq["synthetic"]
    checks.extend(
        [
            _check(
                "source",
                "来源类别",
                compatible,
                "两份文件的教学标记一致。" if compatible else "带虚构标记的样例与未标记文件不能联用。",
            ),
            _check(
                "revision",
                "Gaussian 09 修订号",
                opt["revision"] == freq["revision"],
                f"{opt['revision']} / {freq['revision']}。请用相同修订的结果核对。",
            ),
            _check(
                "state",
                "电荷和单重态",
                opt["charge"] == freq["charge"] and freq["multiplicity"] == 1,
                "要求两份总电荷相同，均为闭壳层单重态。",
            ),
            _check(
                "method",
                "基态方法",
                opt["method"] == freq["method"] and opt["scf_method"] == freq["scf_method"],
                f"{opt['scf_method']} / {freq['scf_method']}。两份记录须使用同一受限方法。",
            ),
            _check(
                "basis",
                "基组和角动量",
                _basis(opt) is not None and _basis(opt) == _basis(freq),
                f"{opt['basis']} / {freq['basis']}。要求两边都明示并一致，包括 d 和 f 约定。",
            ),
            _check(
                "settings",
                "明示数值选项",
                _numeric(opt) == _numeric(freq),
                f"Opt {_settings_label(opt)}，Freq {_settings_label(freq)}。未明示的设置仍需复查。",
            ),
        ]
    )
    if any(s.startswith(("GEOM=", "GUESS=")) for src in (opt, freq) for s in src["settings"]):
        warnings.append(
            "检测到几何或初猜读取选项。请回原输入检查连接或检查点来源，不能仅凭读取选项认定来自同一计算。"
        )
    try:
        view["geometry"] = _check_geometry(opt, freq, steps, checks, warnings)
    except np.linalg.LinAlgError:
        raise InvalidPair("刚体叠合失败。请检查两份完整输出的坐标与原子顺序。") from None
    a, b = (Decimal(s["energy_printed"]) for s in (opt, freq))
    diff = b - a
    view["energy_delta_eh"] = float(diff)
    precision = all(e.as_tuple().exponent <= -6 for e in (a, b))
    checks.append(
        _check(
            "energy",
            "SCF 数值复核",
            precision and abs(diff) <= ENERGY_LIMIT,
            "Freq 减 Opt 末步。仅核对数值，不作物理排序。请留意几何舍入、积分网格和 SCF 设置。"
            if precision
            else "SCF 打印精度不足六位小数，无法按本工具阈值核对。",
        )
    )
    if all(c["ok"] for c in checks):
        view.update(status="matched", can_download=True, vibrations=_summary_modes(original))
        warnings.extend(w for w in original["warnings"] if w.startswith(("有虚频", "低波数")))
        warnings.append("仅表示已核项目在当前精度内相符。不能凭此证明极小值、物种身份或反应机理。")
    else:
        view["status"] = "mismatch"
        warnings.append(
            "请逐项复核未通过的条件。暂不将这份振动表归于优化末步，能量差不可用来比较稳定性。"
        )


def inspect(opt_bytes, freq_bytes=None):
    opt, steps = _read(_opt, opt_bytes, "Opt")
    done = opt["status"] == "converged"
    route, reason = _route(opt)
    warnings = ["仅核对打印结果，无法认证文件来源。请核对原始输入、未明示的数值设置和同元素编号。"]
    if "OPT=LOOSE" in opt["settings"]:
        warnings.append("Opt 明示了宽松阈值。请复核末步残余力及位移，尤其留意低波数振型。")
    view = {
        "status": "opt_only",
        "synthetic": opt["synthetic"],
        "opt": opt,
        "freq": None,
        "can_prepare": False,
        "can_download": False,
        "prepare_reason": reason,
        "route": None,
        "energy_delta_eh": None,
        "energy_tolerance_eh": float(ENERGY_LIMIT),
        "geometry": None,
        "vibrations": None,
        "warnings": warnings,
        "checks": [
            _check(
                "completion",
                "优化终止",
                done,
                "优化完成、报告驻点且正常终止。"
                if done
                else "步数耗尽，优化未收敛。请先检查末步判据。",
            )
        ],
    }
    if freq_bytes is None:
        view.update(can_prepare=bool(route), route=route)
        view["checks"].append(_check("prepare", "独立 Freq 输入", route is not None, reason))
    else:
        freq, original = _read(_freq, freq_bytes, "Freq")
        view.update(freq=freq, synthetic=opt["synthetic"] or freq["synthetic"])
        if route:
            view["prepare_reason"] = "如需另备输入，请只选优化文件并重新核对。"
        _compare(view, freq, original, steps)
    if view["synthetic"]:
        warnings.insert(0, "包含明确标记的虚构教学数据，不得作为真实计算结果。")
    return view
