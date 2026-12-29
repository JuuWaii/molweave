"""One G09 Opt Freq invocation. Never synthesize a job header or rewrite a route."""

from __future__ import annotations

import re
from decimal import Decimal

import numpy as np

from . import _g09_optimization as opt
from . import _g09_pair as pair
from . import _g09_rrho, _g09_thermo_balance, _g09_thermo_table
from . import _g09_vibrations as vib
from . import _gaussian as g09
from ._g09_print import _END


class InvalidCombined(ValueError):
    """Only fixed, local diagnostics and numeric line references may leave this parser."""


_LINK = re.compile(r"Link1:\s+Proceeding to internal job step number\s+2\.")
_BOUNDARY = "需要一份完整的 Gaussian 09 Opt Freq 自动连算日志，且仅有一次内建 Link1 第二步。两份独立作业请用“核对优化与频率”。"
_FINISH = "须有两次 Gaussian 09 正常结束。请检查截断、错误停止或额外拼接。"
_LEVEL = "两段的受限方法、标准基组和角动量约定必须一致，请核对路由与打印值。"
_INHERIT = {"GEOM=ALLCHECK", "GUESS=TCHECK", "SCRF=CHECK", "GENCHK"}
_FREQ_EXTRAS = _INHERIT | (opt._EXTRAS - {"GEOM=CONNECTIVITY"})
_POP = {"MK", "HIRSHFELD", "REGULAR", "FULL"}
_CKPT = re.compile(
    r"(?:Structure from the checkpoint file|Redundant internal coordinates taken from checkpoint file):.*"
)
# Marker visible in some verbose outputs only, between the first end and Link1.
_ENTER = re.compile(r"\(Enter +(?:.{1,1024}[/\\])?l1\.exe\)", re.IGNORECASE)
_SPECIAL = re.compile(
    r"(?i)^(?:point number\s*:.*path number|polarizable continuum|solvent\b|solvation model|"
    r"reaction field|(?:C?PCM|IEFPCM|SMD)\b|excited state\s+\d|IRC\b|"
    r"pseudopotential parameters|open shell scf:|eump[0-9]|e2\s*=|ccsd\(t\)\s*=|"
    r"(?:scrf|empiricaldispersion)\s*=|optimization on a surface|transition state|"
    r"(?:summary of .*scan|scan point|z-matrix orientation))|"
    r"\b(?:oniom|counterpoise|modredundant|readisotopes|qst[23]|hpmodes|anharmonic|"
    r"constrained optimization|relaxed potential surface scan|frozen)\b|\b(?:fragment|iso)\s*="
)


def _require(ok, reason, i=None):
    if not ok:
        prefix = f"第 {i + 1} 行附近，" if i is not None else ""
        raise InvalidCombined(prefix + reason)


def _boundary(lines):
    ends = []
    links = []
    routes = []
    headers = []
    for i, line in enumerate(lines):
        if re.match(r"(?i)^(?:-+\s*)?link\s*1\b", line):
            _require(_LINK.fullmatch(line), _BOUNDARY, i)
            links.append(i)
        elif re.match(r"(?i)normal\s+termination", line):
            _require(re.fullmatch(_END, line), _FINISH, i)
            ends.append(i)
        elif re.match(r"(?i)gaussian\s+\d+:", line):
            headers.append(i)
        elif line.startswith("#") and not line.upper().startswith("# OF "):
            _require(g09._is_route(line), _BOUNDARY, i)
            routes.append(i)
        if _SPECIAL.search(line) or re.search(
            r"(?i)\b(?:solvation model|polarizable continuum|solvent\s*=|electrostatic embedding|"
            r"readisotopes|empiricaldispersion\s*=|(?:SMD|CPCM|IEFPCM|PCM)\b)",
            line,
        ):
            raise InvalidCombined(
                f"第 {i + 1} 行附近有溶剂或特殊计算标记。仅支持普通气相基态、无约束优化与标准谐振。"
            )
    _require(len(links) == len(headers) == 1 and len(routes) == 2, _BOUNDARY)
    _require(len(ends) == 2 and not any(lines[ends[-1] + 1 :]), _FINISH)
    _require(
        sum(bool(re.match(r"(?i)harmonic\s+frequencies", s)) for s in lines) == 1
        and sum(bool(re.match(r"(?i)-+\s*thermochemistry\b", s)) for s in lines) == 1,
        "整份日志只应有一套标准精度振动、位移与质量表。",
    )
    link = links[0]
    start, second = routes
    _require(headers[0] < start < ends[0] < link and second == link + 2 and second < ends[1], _BOUNDARY)
    between = [s for s in lines[ends[0] + 1 : link] if s]
    _require(not between or len(between) == 1 and _ENTER.fullmatch(between[0]), _BOUNDARY, link)
    _require(re.fullmatch("-{3,}", lines[link + 1]), _BOUNDARY, link)
    # When printed, the two packed records are independent corroboration.
    # Do not accept a torn record pair as a file with no archive at all.
    packed = [i for i, s in enumerate(lines) if s.startswith(("1\\1\\", "1|1|"))]
    _require(
        not packed or len(packed) == 2 and packed[0] < ends[0] < link < packed[1],
        "连算的作业归档缺段或重复，请核对两段原件是否完整。",
    )
    text = "\n".join(lines).lower()
    _require(
        not any(k in text for k in g09._ERRORS) and not pair._FAILED.search(text),
        "日志中另有计算错误、未收敛或停止记录。请先核对原作业。",
    )
    return ends[0], link, ends[1]


def _fields(lines, start):
    """Unwrap the 70-column Gaussian echo, including a split inside a basis name."""
    reason = "路由断行、重复或存在无法核对的关键词。请使用标准打印的 Opt Freq。"
    first = re.fullmatch(r"#[PpNnTt]?\s+(.+)", lines[start])
    _require(first and re.fullmatch("-{3,}", lines[start - 1]), reason, start)
    text = first[1]
    for j in range(start + 1, min(start + 17, len(lines))):
        if re.fullmatch("-{3,}", lines[j]):
            _require(text.isascii() and len(text) <= 2048, reason, start)
            fields = text.upper().split()
            _require(len(set(fields)) == len(fields), reason, start)
            return fields
        _require(lines[j] and len(lines[j - 1]) in (69, 70), reason, j)
        text += ("" if len(lines[j - 1]) == 70 else " ") + lines[j]
    raise InvalidCombined(reason)


def _population(word):
    """Permit specific analysis/print options only, no additional model or read-in."""
    if word == "GFINPUT":
        return True
    m = re.fullmatch(r"POP=(?:\(([A-Z,]+)\)|([A-Z]+))", word)
    if not m:
        return False
    names = (m[1] or m[2]).split(",")
    return (
        set(names) <= _POP and len(names) == len(set(names)) and not {"FULL", "REGULAR"} <= set(names)
    )


def _frequency_key(words):
    options = [w for w in words if vib._FREQ.fullmatch(w)]
    _require(len(options) == 1, "两段路由均须明确包含一次常规 Freq，不支持高精度、缩放或特殊频率选项。")
    return options[0].replace("FREQUENCIES", "FREQ").removeprefix("FREQ").strip("=()")


def _first(data, lines):
    marks, info = opt._inspect(lines, allow_link_start=True)
    if not marks["start"]:
        _require(
            re.fullmatch(
                r"Entering Link 1\s*=\s*(?:.{1,1024}[/\\])?l1\.exe\s+PID=\s*[0-9]+\.",
                lines[marks["link"][0]],
                re.IGNORECASE,
            ),
            "缺少可识别的程序起始记录。",
        )
    route = _fields(lines, info["route_line"] - 1)
    freq_key = _frequency_key(route)
    rest = [w for w in route if not vib._FREQ.fullmatch(w) and not _population(w)]
    try:
        _require(sum(w.startswith("POP=") for w in route) <= 1, _LEVEL)
        _, basis, limit = opt._options(rest, info)
    except opt.InvalidOptimization:
        raise InvalidCombined(
            "请核对首段 Opt Freq 路由。仅接受常规受限 HF 或所列 DFT、标准基组及受支持的优化和打印选项。"
        ) from None
    view = opt._steps(data, lines, marks, info, route, basis, limit)
    _require(view["status"] == "converged", _FINISH)
    _require(view["atom_count"] <= vib.MAX_ATOMS, "连算振动核对限 2–100 个原子。")
    _require(pair._basis(view), _LEVEL)
    _require(not any(_CKPT.fullmatch(s) for s in lines), "首段含从检查点读取结构的标志，请核对路由。")
    last = view["steps"][-1]
    pair._repeated_geometry(lines, {**view, **last})
    view.update(
        start_line=(marks["start"] or marks["link"])[0] + 1,
        end_line=len(lines),
        settings=pair._route_settings(route),
    )
    return view, freq_key


def _tail(lines, marks, thermo):
    """A post-Freq Berny check is not another optimized structure."""
    keys = ("number", "table", "end", "stationary", "criterion", "diagnostic")
    if not any(marks[k] for k in keys):
        return None
    reason = "频率段仅允许在振动和热化学之后出现一次完整的驻点复查，不得另有优化步骤。"
    _require(all(len(marks[k]) == 1 for k in keys[:4]), reason)
    number, table, end, found = (marks[k][0] for k in keys[:4])
    _require(
        thermo < number < table
        and table + 4 < end
        and found == end + 1
        and found < (marks["archive"] or marks["normal"])[0]
        and re.fullmatch(r"Step number\s+1 out of a maximum of\s+2", lines[number])
        and marks["criterion"] == [table + i for i in range(1, 5)]
        and not marks["diagnostic"]
        and lines[end] == "Optimization completed."
        and lines[found] == "-- Stationary point found.",
        reason,
        number,
    )
    _require(not marks["forces"] or thermo < marks["forces"][0] < number, reason)
    return {
        "step_line": number + 1,
        "table_line": table + 1,
        "status_line": end + 1,
        "criteria": opt._table(lines, table),
    }


def _second(data, lines, opt_view, freq_key):
    # Line zero is the real Link1 marker. The single program revision was
    # already verified at the beginning of this file, not invented here.
    marks = opt._markers(lines)
    _require(not any(marks[k] for k in ("start", "header", "link", "error", "exceeded")), _BOUNDARY)
    _require(
        marks["route"] == [2]
        and all(len(marks[k]) == 1 for k in ("state", "std", "basis", "scf", "normal"))
        and all(len(marks[k]) <= 1 for k in ("input", "forces", "electrons", "archive")),
        "频率段须有唯一的自动路由、电子态、标准取向、基组和 SCF。请检查多任务或缺项。",
    )
    charge, std, basis, scf, end = (marks[k][0] for k in ("state", "std", "basis", "scf", "normal"))
    fields = _fields(lines, 2)
    inheritance = [i for i, s in enumerate(lines) if _CKPT.fullmatch(s)]
    _require(
        _INHERIT <= set(fields) and len(inheritance) == 1 and 2 < inheritance[0] < charge,
        "须由内建第二步用 Geom=AllCheck、Guess=TCheck、SCRF=Check 和 GenChk 继承，并有检查点结构读取依据。",
        2,
    )
    _require(
        _frequency_key(fields) == freq_key and not any(s.startswith("%") for s in lines), _LEVEL, 2
    )
    _require(not marks["input"] or charge < marks["input"][0] < std, _LEVEL)
    _require(not marks["electrons"] or basis < marks["electrons"][0] < scf, _LEVEL)
    _require(
        not any(re.match(r"(?i)frequencies\s+---", s) for s in lines), "仅支持一套标准精度频率表。"
    )
    _require(lines[charge].split()[-1] == "1", "频率段应为闭壳层单重态。", charge)
    view = vib._frequency(data, lines, 2, opt_view["revision"], end, inherited=(fields, _FREQ_EXTRAS))
    energy = opt._SCF.fullmatch(lines[scf])
    _require(
        energy and energy[1].upper() == view["scf_method"],
        "频率段 SCF Done 的方法、单位或打印数字有误。",
        scf,
    )
    view.update(
        start_line=1,
        end_line=end + 1,
        route_line=3,
        charge_line=charge + 1,
        basis_line=basis + 1,
        scf_line=scf + 1,
        energy_printed=energy[2],
        energy_eh=float(energy[2]),
        synthetic=opt_view["synthetic"],
        settings=pair._route_settings(fields),
        checkpoint_line=inheritance[0] + 1,
    )
    pair._repeated_geometry(lines, view)
    thermo = lines.index("- Thermochemistry -")
    if marks["forces"]:
        atoms, _ = opt._geometry(lines, std)
        pos = marks["forces"][0]
        _require(pos > scf, _LEVEL, pos)
        opt._forces(lines, pos, atoms, (marks["number"] or [end])[0])
    view["stationary_check"] = _tail(lines, marks, thermo)
    return view


def _checks(first, second, warnings):
    last = first["steps"][-1]
    _require(
        first["method"] == second["method"]
        and first["scf_method"] == second["scf_method"]
        and first["basis"] == second["basis"]
        and pair._numeric(first) == pair._numeric(second),
        _LEVEL,
    )
    _require(
        first["charge"] == second["charge"] and second["multiplicity"] == 1,
        "两段的总电荷或单重态不一致。",
    )
    # The same strict geometry test as for independent logs. In particular an
    # exact earlier step and SCF can contradict a marginal last-step match.
    rows = []
    geometry = pair._check_geometry({**first, **last}, second, first["steps"], rows, warnings)
    for row in rows:
        _require(row["ok"], "频率段结构与优化末步不一致。" + row["detail"])
    a, b = (Decimal(v["energy_printed"]) for v in (last, second))
    _require(max(x.as_tuple().exponent for x in (a, b)) <= -6, "末步和频率段 SCF 能量需至少六位小数。")
    tolerance = Decimal("1e-8") + sum(Decimal("0.5").scaleb(x.as_tuple().exponent) for x in (a, b))
    _require(abs(b - a) <= tolerance, "频率 SCF 能量与优化末步不一致。请复查构型、收敛及计算设置。")
    return {
        "rmsd_a": geometry["rmsd_a"],
        "max_residual_a": geometry["max_residual_a"],
        "max_distance_delta_a": geometry["max_pair_delta_a"],
        "energy_delta_eh": float(b - a),
        "energy_tolerance_eh": float(tolerance),
    }


def _summary(lines, freq):
    try:
        v, aux = _g09_thermo_table.read_rows(lines, freq, freq)
        _g09_thermo_balance.audit(v, aux)
        _g09_rrho.reconcile(v, aux)
    except (_g09_thermo_table.InvalidThermo, ArithmeticError, np.linalg.LinAlgError):
        return None
    zpe, gibbs = v["terms"][0]["correction"], v["terms"][3]["total"]
    return {
        "temperature_k": v["temperature"]["value"],
        "pressure_atm": v["pressure"]["value"],
        "zpe_eh": zpe["value"],
        "gibbs_eh": gibbs["value"],
        "temperature_line": v["temperature"]["line"],
        "zpe_line": zpe["line"],
        "gibbs_line": gibbs["line"],
    }


def _absolute(obj, offset):
    """Restore original one-based row numbers, including mode and atom references."""
    for k, v in obj.items():
        if isinstance(v, dict):
            _absolute(v, offset)
        elif isinstance(v, list) and v and isinstance(v[0], dict):
            for row in v:
                _absolute(row, offset)
        elif k == "line" or k.endswith("_line"):
            obj[k] += offset


def parse(data):
    warnings = []
    try:
        lines = vib._input(data)
        stop, link, end = _boundary(lines)
        opt_view, key = _first(data, lines[: stop + 1])
        opt_view["synthetic"] = bool(pair._MARKER.search(data))
        section = lines[link : end + 1]
        try:
            freq = _second(data, section, opt_view, key)
        except (
            InvalidCombined,
            opt.InvalidOptimization,
            vib.InvalidVibration,
            pair.InvalidPair,
        ) as exc:
            error = re.sub(r"第 (\d+) 行", lambda m: f"第 {int(m[1]) + link} 行", str(exc))
            if error == vib._ROUTE_ERROR:
                error = "请检查自动续算的 Freq 选项、结构继承和电子态，不能另接自定义任务。"
            raise InvalidCombined(f"第 {link + 1} 行起的自动频率段无法核对。{error}") from None
        checks = _checks(opt_view, freq, warnings)
        thermo = _summary(section, freq)
        _absolute(freq, link)
        if thermo:
            _absolute(thermo, link)
    except InvalidCombined:
        raise
    except (opt.InvalidOptimization, vib.InvalidVibration, pair.InvalidPair) as exc:
        message = str(exc)
        if message == opt._ROUTE:
            message = "请检查首段 Opt Freq 的设置。仅接受常规无约束的闭壳层基态优化。"
        if message == opt._LIMIT:
            message = "连算最多 500 个优化步，2–100 个原子。请使用范围内的完整输出。"
        raise InvalidCombined(message) from None
    except (
        ValueError,
        ArithmeticError,
        TypeError,
        IndexError,
        KeyError,
        StopIteration,
        np.linalg.LinAlgError,
    ):
        raise InvalidCombined(
            "连算日志截断、数值异常或列未对齐，请选择未经编辑的完整标准输出。"
        ) from None
    warnings += [
        "仅读取这份外部文本中的可见记录，不能认证计算来源。SCRF=Check 本身仅为自动检查标记。",
        "位移沿频率段自己的标准取向。虚频或低频需要复核，不据此判定极小值、物种或反应机理。",
    ]
    if opt_view["synthetic"]:
        # Retain exercise labels on the geometry files even if only the second
        # title or a lower-case marker identifies the supplied file as synthetic.
        for frame in [*opt_view["steps"], freq]:
            frame["xyz"] = frame["xyz"].replace("\nG09 ", "\nSYNTHETIC G09 ", 1)
        warnings.insert(0, "虚构教学示例，数值为自造，未运行 Gaussian。")
    if not thermo:
        warnings.append(
            "热化学信息不足或未通过全正频、未缩放的气相谐振对账。仅展示结构与振动，请查原始记录。"
        )
    else:
        warnings.append(
            "热化学摘要限打印温压下的理想气体、刚性转子及未缩放谐振近似。低频会影响熵，G 已含校正。"
        )
    return {
        "source_sha256": opt_view["source_sha256"],
        "synthetic": opt_view["synthetic"],
        "link_line": link + 1,
        "opt": opt_view,
        "freq": freq,
        "checks": checks,
        "thermo": thermo,
        "warnings": warnings,
    }
