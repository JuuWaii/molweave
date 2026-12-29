"""Read one ground-state Gaussian 09 geometry optimization from bounded text.

A step is a complete ordered block, not an entry in independent coordinate,
energy and convergence lists. Never interpolate, align or reconstruct a missing
step. The optional terminal orientation only corroborates the last SCF geometry.
"""

from __future__ import annotations

import re
from collections import defaultdict
from decimal import Decimal
from hashlib import sha256

import numpy as np

from . import _g09_vibrations as standard
from . import _gaussian as g09
from ._common import EH_KJ, ELEMENTS
from ._g09_print import _END, REVISION

MAX_FILE = standard.MAX_FILE
MAX_STEPS = 500
MAX_ATOMS = 200
MAX_POSITIONS = 50_000
KEYS = ("max_force", "rms_force", "max_displacement", "rms_displacement")
_LABELS = ("Maximum Force", "RMS Force", "Maximum Displacement", "RMS Displacement")
_ROUTE = (
    "只读单个常规基态气相 Opt。请排除 Opt Freq、多作业、约束或扫描、过渡态、激发态、片段和溶剂模型。"
)
_HEADER = "请选择一份完整的 Gaussian 09 优化输出。请检查版本、拼接和作业起点。"
_STATUS = "优化完成或步数耗尽的终止依据不完整或冲突。请检查截断、其他错误和多步输出。"
_THEORY = "请核对路由、标准基组与 SCF。仅支持闭壳层单重态 HF 或部分常见 DFT 的单一计算层级。"
_GEOMETRY = "标准取向应为连续编号的完整 Å 坐标（小数 6 位）。请核对原子数、元素、取向、单位及结构范围。"
_STEPS = "优化步缺项、重复或顺序不符。每步需要标准取向、基组、一次 SCF、连续步号和四项判据。"
_STATE = "原子组成、总电荷、单重态或电子数不一致。"
_LIMIT = "最多 500 步，每步 2–200 个原子，总计 50,000 个原子位置。请使用范围内的完整单作业。"
_ARCHIVE = "日志尾部归档截断、重复或与本次优化的版本、方法、电子态、结构或能量不一致。"
_TERMINATION = re.compile(
    r"Error termination via Lnk1e in (?:.{1,512}[/\\])?l9999\.exe at "
    r"[A-Za-z]{3}\s+[A-Za-z]{3}\s+[0-9]{1,2}\s+[0-9]{2}:[0-9]{2}:[0-9]{2}\s+[0-9]{4}\.",
    re.IGNORECASE,
)
_SPECIAL = re.compile(
    r"(?im)^(?:--\s*link1|link1:|z-matrix orientation|harmonic frequencies|frequencies\s+--|"
    r"excited state\s+[0-9]|polarizable continuum model|scrf\s*=|empiricaldispersion\s*=|"
    r"summary of .*scan|scan point|optimization on a surface|transition state|"
    r"the following modredundant|the following frozen|variables to be frozen|"
    r"eump[0-9]|e2\s*=|ccsd\(t\)\s*=|open shell scf:|pseudopotential parameters)|"
    r"\b(?:fragment|iso)\s*=|\b(?:oniom|counterpoise|modredundant|readisotopes|qst[23]|"
    r"frozen\b|constrained optimization|relaxed potential surface scan)\b"
)
# Index every marker, including malformed duplicates. Unrelated Gaussian
# sections never substitute for an optimization criterion or an SCF result.
_MARKS = re.compile(
    r"(?P<start>Entering Gaussian System)|(?P<link>Entering Link 1\s*=)|"
    r"(?P<header>Gaussian [0-9]+:)|(?P<state>Charge\s*=.*Multiplicity)|"
    r"(?P<input>Input\s+orientation)|(?P<std>Standard\s+orientation)|"
    r"(?P<basis>Standard\s+basis)|(?P<scf>SCF\s+Done)|(?P<number>Step\s+number)|"
    r"(?P<diagnostic>RMS\s+Force\s*=)|(?P<table>Item\s+Value)|(?P<criterion>(?:Maximum|RMS)\s+(?:Force|Displacement)\b)|"
    r"(?P<end>Optimization\s+(?:completed|stopped))|(?P<stationary>(?:--\s*)?Stationary point found)|"
    r"(?P<exceeded>(?:--\s*)?Number of steps exceeded)|(?P<normal>Normal\s+termination)|"
    r"(?P<error>Error\s+termination)|(?P<electrons>.*\balpha electrons\b)|"
    r"(?P<forces>Center\s+Atomic\s+Forces)|(?P<archive>1\\1\\|1\|1\|)",
    re.IGNORECASE,
)
_SCF = re.compile(
    r"SCF Done:\s+E\(([A-Za-z0-9-]+)\)\s*=\s*([+-]?[0-9]{1,8}\.[0-9]{4,16})"
    r"\s+A\.U\.\s+after\s+([1-9][0-9]{0,5})\s+cycles?"
)
_CRITERION = re.compile(r"([0-9]{1,5}\.[0-9]{6}) ([0-9]+\.[0-9]{6}) (YES|NO)")
_OPT = re.compile(r"OPT(?:=(?:[A-Z0-9=]+)|=?\([A-Z0-9=,]+\))?")
_EXTRAS = standard._EXTRAS - {"GEOM=CHECK", "GEOM=ALLCHECK", "GUESS=READ"}


class InvalidOptimization(ValueError):
    """Fixed explanations and local row numbers only."""


def _require(ok, reason):
    if not ok:
        raise InvalidOptimization(reason)


def _markers(lines):
    marks = defaultdict(list)
    for i, line in enumerate(lines):
        match = _MARKS.match(line)
        if match:
            marks[match.lastgroup].append(i)
        elif g09._is_route(line):
            marks["route"].append(i)
    return marks


def _inspect(lines, *, allow_link_start=False):
    marks = _markers(lines)
    # Some verbose G09 runs open on the Link 1 executable record. Only
    # the combined reader verifies this alternative outer envelope.
    bare = allow_link_start and not marks["start"] and len(marks["link"]) == 1
    _require(
        (bare or len(marks["start"]) == 1) and len(marks["header"]) == 1 and len(marks["link"]) <= 1,
        _HEADER,
    )
    first = marks["link"][0] if bare else marks["start"][0]
    header = marks["header"][0]
    revision = re.fullmatch(
        rf"Gaussian 09:\s+(?:[A-Za-z0-9_-]+-)?(G09Rev{REVISION})(?:\s+[0-9]{{1,2}}-[A-Za-z]{{3}}-[0-9]{{4}})?",
        lines[header],
    )
    _require(
        revision
        and first < header
        and not any(lines[:first])
        and (
            bare
            or (
                re.fullmatch(r"Entering Gaussian System(?:,\s+Link 0=.+)?", lines[first])
                and all(first < link < header for link in marks["link"])
            )
        ),
        _HEADER,
    )
    text = "\n".join(lines).lower()
    _require(not _SPECIAL.search(text), _ROUTE)
    allowed = {"error termination", "optimization stopped", "number of steps exceeded"}
    _require(
        not any(key in text for key in g09._ERRORS if key not in allowed)
        and not re.search(
            r"\b(?:nonconvergence|not converged|scf failure|did not converge|convergence not achieved)\b",
            text,
        ),
        "日志显示电子迭代失败或其他计算错误。仅可另查明确耗尽优化步数的完整作业。",
    )
    _require(len(marks["route"]) == len(marks["state"]) == 1, _ROUTE)
    pos, charge_line = marks["route"][0], marks["state"][0]
    _require(header < pos < charge_line, _HEADER)
    charge = re.fullmatch(r"Charge =\s*([+-]?[0-9]{1,3})\s+Multiplicity =\s*1", lines[charge_line])
    _require(charge, _STATE)
    return marks, {
        "revision": revision[1],
        "route_line": pos + 1,
        "charge_line": charge_line + 1,
        "charge": int(charge[1]),
        "multiplicity": 1,
    }


def _route(lines, view):
    start = view["route_line"] - 1
    stop = next(
        (
            i
            for i in range(start + 1, min(start + 17, view["charge_line"] - 1))
            if re.fullmatch(r"-{3,}", lines[i])
        ),
        None,
    )
    _require(stop and stop > start and sum(map(len, lines[start:stop])) <= 2048, _ROUTE)
    tokens = re.sub(r"^#[PNT]?\s+", "", " ".join(lines[start:stop]).upper()).split()
    return _options(tokens, view)


def _options(tokens, view):
    opts = [word for word in tokens if _OPT.fullmatch(word)]
    levels = [word for word in tokens if word not in opts and word not in _EXTRAS]
    _require(len(opts) == 1 and len(levels) == 1 and len(tokens) == len(set(tokens)), _ROUTE)
    options = opts[0][3:].removeprefix("=").removeprefix("(").removesuffix(")")
    selected = {}
    for item in options.split(",") if options else ():
        key, _, value = item.partition("=")
        _require(
            key not in selected
            and (
                item in {"TIGHT", "VERYTIGHT", "LOOSE", "CALCFC", "CARTESIAN"}
                or (
                    key in {"MAXCYCLE", "MAXCYCLES", "MAXSTEP"}
                    and re.fullmatch("[1-9][0-9]{0,4}", value)
                )
            ),
            _ROUTE,
        )
        selected[key] = value
    _require(
        len(selected.keys() & {"MAXCYCLE", "MAXCYCLES"}) <= 1
        and len(selected.keys() & {"TIGHT", "VERYTIGHT", "LOOSE"}) <= 1
        and sum(t.startswith("SCF=") for t in tokens) <= 1
        and sum(t.startswith(("INT=", "INTEGRAL=")) for t in tokens) <= 1,
        _ROUTE,
    )
    label, _, basis = levels[0].partition("/")
    method = label.removeprefix("R")
    _require(method in standard._METHODS and standard._BASIS.fullmatch(basis), _THEORY)
    view.update(method=method, scf_method="R" + method)
    return tokens, basis, int(selected.get("MAXCYCLE") or selected.get("MAXCYCLES") or 0)


def _status(lines, marks, view):
    _require(len(marks["end"]) == 1, _STATUS)
    stop = marks["end"][0]
    if lines[stop] == "Optimization completed.":
        _require(
            marks["stationary"] == [stop + 1]
            and lines[stop + 1] == "-- Stationary point found."
            and not marks["exceeded"]
            and not marks["error"]
            and len(marks["normal"]) == 1,
            _STATUS,
        )
        final = marks["normal"][0]
        _require(re.fullmatch(_END, lines[final]) and not any(lines[final + 1 :]), _STATUS)
        status = "converged"
    else:
        _require(
            lines[stop] == "Optimization stopped."
            and not marks["stationary"]
            and marks["exceeded"] == [stop + 1]
            and not marks["normal"]
            and len(marks["error"]) == 2,
            _STATUS,
        )
        count = re.fullmatch(
            r"-- Number of steps exceeded,\s+NStep=\s*([1-9][0-9]{0,4})", lines[stop + 1]
        )
        request, final = marks["error"]
        _require(
            count
            and int(count[1]) == view["max_steps"] == view["step_count"]
            and lines[request] == "Error termination request processed by link 9999."
            and final == request + 1
            and _TERMINATION.fullmatch(lines[final]),
            _STATUS,
        )
        tail = [s for s in lines[final + 1 :] if s]
        _require(
            len(tail) == 2
            and re.fullmatch(
                r"Job cpu time:\s+[0-9]+ days\s+[0-9]+ hours\s+[0-9]+ minutes\s+[0-9]+\.[0-9]+ seconds\.",
                tail[0],
            )
            and re.fullmatch(
                r"File lengths \(MBytes\):(?:\s+[A-Za-z0-9]+=\s*[0-9]+)*\s+Scr=\s*[0-9]+", tail[1]
            ),
            _STATUS,
        )
        status = "exhausted"
    _require(stop + 1 < final, _STATUS)
    view.update(status=status, status_line=stop + 1, termination_line=final + 1)
    return stop, final


def _table(lines, pos):
    _require(
        " ".join(lines[pos].split()) == "Item Value Threshold Converged?",
        f"第 {pos + 1} 行判据表头不完整。",
    )
    result = []
    for n, (key, label) in enumerate(zip(KEYS, _LABELS, strict=True), 1):
        i = pos + n
        line = " ".join(lines[i].split())
        reason = f"第 {i + 1} 行的 {label} 数值、阈值或 YES/NO 标记异常。"
        match = _CRITERION.fullmatch(line.removeprefix(label + " "))
        _require(line.startswith(label + " ") and match, reason)
        value, threshold = map(g09._number, match.group(1, 2))
        _require(0 < threshold <= 1, reason)
        # The comparison is printed at six decimals. Equality is ambiguous.
        # Never manufacture a flag, or a job status, by applying a threshold.
        _require(value == threshold or (value < threshold) == (match[3] == "YES"), reason)
        result.append(
            {
                "key": key,
                "value": value,
                "threshold": threshold,
                "ratio": value / threshold,
                "flag": match[3],
                "line": i + 1,
            }
        )
    for maximum, rms in ((0, 1), (2, 3)):
        _require(
            result[maximum]["value"] >= result[rms]["value"],
            f"第 {pos + 1} 行判据表的 RMS 超过最大值。",
        )
    return result


def _geometry(lines, pos):
    _require(lines[pos] in ("Standard orientation:", "Input orientation:"), _GEOMETRY)
    try:
        atoms, _, distances = standard._structure(lines, pos, limit=MAX_ATOMS)
    except ValueError:
        raise InvalidOptimization(f"第 {pos + 1} 行起，{_GEOMETRY} {_LIMIT}") from None
    return atoms, distances


def _forces(lines, pos, atoms, number):
    reason = f"第 {pos + 1} 行力表的单位、原子或范围不一致。"
    _require(
        " ".join(lines[pos].split()) == "Center Atomic Forces (Hartrees/Bohr)"
        and " ".join(lines[pos + 1].split()) == "Number Number X Y Z"
        and re.fullmatch("-{5,}", lines[pos + 2])
        and pos + 3 + len(atoms) < number
        and lines[pos + 3 + len(atoms)] == lines[pos + 2],
        reason,
    )
    for i, a in enumerate(atoms):
        vals = lines[pos + 3 + i].split()
        _require(len(vals) == 5 and vals[:2] == [str(i + 1), str(ELEMENTS.index(a[0]))], reason)
        for val in vals[2:]:
            g09._number(val)


def _archive(lines, marks, view, route, distances):
    """If printed, compare the packed summary without retaining its text or user fields."""
    if not marks["archive"]:
        return
    _require(len(marks["archive"]) == 1 and view["status"] == "converged", _ARCHIVE)
    start = marks["archive"][0]
    end = next((j for j in range(start, view["termination_line"] - 1) if lines[j].endswith("@")), None)
    _require(
        end is not None and start >= (view["trailing_orientation_line"] or view["status_line"]),
        _ARCHIVE,
    )
    text = "".join(lines[start : end + 1])
    sep = text[1]
    _require(text.count(sep) <= 4096 and text.endswith(sep * 2 + "@"), _ARCHIVE)
    parts = text.split(sep * 2, 4)
    fields = parts[0].split(sep)
    _require(
        len(parts) == 5
        and len(fields) >= 6
        and fields[3] == "FOpt"
        and fields[4].upper() == view["scf_method"]
        and standard._BASIS.fullmatch(fields[5].upper())
        and standard._basis_key(fields[5]) == standard._basis_key(view["basis"].split()[0])
        and "".join(re.sub(r"^#[PNT]?\s+", "", parts[1].upper()).split()) == "".join(route),
        _ARCHIVE,
    )
    geometry = parts[3].split(sep)
    _require(len(geometry) == view["atom_count"] + 1 and geometry[0] == f"{view['charge']},1", _ARCHIVE)
    xyz = []
    for symbol, row in zip(view["elements"], geometry[1:], strict=True):
        cols = row.split(",", 4)
        _require(len(cols) == 4 and cols[0] == symbol, _ARCHIVE)
        xyz.append([g09._number(x) for x in cols[1:]])
    arr = np.asarray(xyz)
    _require(
        np.max(abs(np.linalg.norm(arr[:, None, :] - arr[None, :, :], axis=2) - distances)) <= 4e-6,
        _ARCHIVE,
    )
    meta = parts[4].split(sep)
    versions = [s[8:] for s in meta if s.startswith("Version=")]
    energies = [s[3:] for s in meta if s.startswith("HF=")]
    _require(
        len(versions) == 1
        and versions[0].split("-")[-1] == view["revision"]
        and len(energies) == 1
        and re.fullmatch(r"-?[0-9]{1,8}\.[0-9]{5,14}", energies[0]),
        _ARCHIVE,
    )
    packed = Decimal(energies[0])
    printed = Decimal(view["steps"][-1]["energy_printed"])
    # Half a last printed digit in each independent representation.
    precision = sum(Decimal(1).scaleb(x.as_tuple().exponent) for x in (packed, printed))
    _require(abs(packed - printed) <= precision / 2, _ARCHIVE)


def _input_positions(lines, marks, n):
    for line in lines:
        if re.match(r"(?:NAtoms|NActive|NQM|NTot)\s*=", line):
            for value in re.findall(
                r"\b(?:NAtoms|NActive|NQM|NTot)\s*=\s*(\S*)", line.removesuffix(".")
            ):
                _require(value == str(n), _STATE)
    return [i for i in marks["input"] if i < marks["end"][0]]


def _read(data):
    _require(
        type(data) is bytes and 0 < len(data) <= MAX_FILE,
        "请选择非空、最大 4 MiB 的完整 G09 Opt 文本。",
    )
    lines = standard._input(data)
    marks, view = _inspect(lines)
    return _steps(data, lines, marks, view, *_route(lines, view))


def _steps(data, lines, marks, view, route, basis, requested):
    """Read the indexed Opt section, binding it to the original file bytes."""
    count = len(marks["number"])
    _require(count <= MAX_STEPS, _LIMIT)
    _require(
        count
        and all(len(marks[k]) == count for k in ("basis", "scf", "table"))
        and len(marks["std"]) in (count, count + 1)
        and all(len(marks[k]) in (0, count) for k in ("forces", "electrons", "diagnostic"))
        and marks["criterion"] == [t + j for t in marks["table"] for j in range(1, 5)],
        _STEPS,
    )
    numbers = [
        re.fullmatch(
            r"Step number\s+([1-9][0-9]{0,4}) out of a maximum of\s+([1-9][0-9]{0,4})", lines[i]
        )
        for i in marks["number"]
    ]
    _require(
        all(numbers)
        and len({m[2] for m in numbers}) == 1
        and [int(m[1]) for m in numbers] == list(range(1, count + 1)),
        _STEPS,
    )
    limit = int(numbers[0][2])
    _require(
        count <= limit and (not requested or requested == limit),
        "Step number 的步数上限与路由或实际步数冲突。",
    )
    view.update(step_count=count, max_steps=limit, steps=[], trailing_orientation_line=None)
    stop, final = _status(lines, marks, view)
    orientations = marks["std"]
    first_atoms, _ = _geometry(lines, orientations[0])
    n = len(first_atoms)
    _require(count * n <= MAX_POSITIONS, _LIMIT)
    inputs = _input_positions(lines, marks, n)
    _require(len(inputs) in (0, count) and len(marks["input"]) - len(inputs) <= 1, _STEPS)
    elements = [row[0] for row in first_atoms]
    electrons = sum(ELEMENTS.index(el) for el in elements) - view["charge"]
    _require(electrons >= 2 and electrons % 2 == 0, _STATE)
    view.update(atom_count=n, elements=elements)
    previous = view["charge_line"] - 1
    energies = []
    steps = view["steps"]
    view["synthetic"] = b"MOLWEAVE SYNTHETIC EXAMPLE" in data
    source_label = "SYNTHETIC " if view["synthetic"] else ""
    for i in range(count):
        std, b, scf, step, t = (marks[key][i] for key in ("std", "basis", "scf", "number", "table"))
        _require(previous < std and std + 5 + n < b < scf < step < t and t + 4 < stop, _STEPS)
        atoms, distances = _geometry(lines, std)
        _require([a[0] for a in atoms] == elements, _GEOMETRY)
        if inputs:
            _require(previous < inputs[i] and inputs[i] + 5 + n < std, _STEPS)
            other, d = _geometry(lines, inputs[i])
            _require(
                [a[0] for a in other] == elements and np.max(abs(d - distances)) <= 4e-6,
                f"第 {i + 1} 步 Input 与 Standard orientation 的原子或距离不一致。",
            )
        printed = re.fullmatch(r"Standard basis:\s+(\S+)(?:\s+\(([56]D),\s*(7F|10F)\))?", lines[b])
        _require(
            printed
            and standard._BASIS.fullmatch(printed[1].upper())
            and standard._basis_key(printed[1]) == standard._basis_key(basis)
            and all(f in printed.groups()[1:] for f in route if f in {"5D", "6D", "7F", "10F"}),
            _THEORY,
        )
        title = printed[1] + (f" ({printed[2]}, {printed[3]})" if printed[2] else "")
        _require(view.setdefault("basis", title) == title, _THEORY)
        if marks["electrons"]:
            el = marks["electrons"][i]
            same = re.fullmatch(
                r"([0-9]{1,5}) alpha electrons\s+([0-9]{1,5}) beta electrons", lines[el]
            )
            _require(b < el < scf and same and int(same[1]) == int(same[2]) == electrons // 2, _STATE)
        if marks["forces"]:
            pos = marks["forces"][i]
            _require(scf < pos < step, _STEPS)
            _forces(lines, pos, atoms, step)
        energy = _SCF.fullmatch(lines[scf])
        _require(energy and energy[1].upper() == view["scf_method"], f"第 {scf + 1} 行，{_THEORY}")
        current = Decimal(energy[2])
        criteria = _table(lines, t)
        if marks["diagnostic"]:
            # Optional Berny switching diagnostic, distinct from the four-row table.
            j = marks["diagnostic"][i]
            m = re.fullmatch(r"RMS Force\s*=\s*(\.?[0-9]{1,10}D[+-][0-9]{2})\s+SwitMx=.*", lines[j])
            _require(step < j < t and m, _STEPS)
            value = Decimal(m[1].replace("D", "E"))
            precision = Decimal(1).scaleb(value.as_tuple().exponent)
            _require(
                abs(value - Decimal(str(criteria[1]["value"]))) <= (precision + Decimal("1e-6")) / 2,
                f"第 {j + 1} 行 RMS 力诊断与收敛表不符。",
            )
        if steps:
            _require(
                [c["threshold"] for c in criteria] == [c["threshold"] for c in steps[0]["criteria"]],
                f"第 {i + 1} 步的收敛阈值与首步不一致。",
            )
        coords = "\n".join(f"{s} {x:.6f} {y:.6f} {z:.6f}" for s, x, y, z in atoms)
        steps.append(
            {
                "index": i + 1,
                "orientation_line": std + 1,
                "first_atom_line": std + 6,
                "last_atom_line": std + 5 + n,
                "basis_line": b + 1,
                "scf_line": scf + 1,
                "step_line": step + 1,
                "table_line": t + 1,
                "xyz": f"{n}\n{source_label}G09 Standard orientation (angstrom) step {i + 1}/{count} job={view['status']}\n{coords}\n",
                "energy_printed": energy[2],
                "energy_eh": float(current),
                "delta_first_kj_mol": float(current - energies[0]) * EH_KJ if i else 0.0,
                "delta_previous_kj_mol": float(current - energies[-1]) * EH_KJ if i else None,
                "criteria": criteria,
            }
        )
        previous = t + 4
        energies.append(current)
    # Link 9999 may echo the geometry at the end without a sixth SCF, even
    # on a step-limit failure. It must repeat the last evaluated structure.
    if len(orientations) > count:
        last = orientations[-1]
        _require(stop + 1 < last and last + 5 + n < final, _STEPS)
        echo, _ = _geometry(lines, last)
        _require(echo == atoms, "末尾未带 SCF 的标准取向与最后计算步不同，无法确定交付结构。")
        view["trailing_orientation_line"] = last + 1
    if len(marks["input"]) > len(inputs):
        last_input = marks["input"][-1]
        _require(
            inputs
            and len(orientations) > count
            and stop + 1 < last_input
            and last_input + n + 5 < orientations[-1],
            _STEPS,
        )
        echo, _ = _geometry(lines, last_input)
        _require(echo == other, "末尾 Input orientation 与最后计算步不同。")
    _archive(lines, marks, view, route, distances)
    warnings = [
        "仅核对所选外部文本的内部一致性，不能认证计算来源。请保留原始日志。",
        "每步为当步标准取向，方向可能改变。步号不是时间，XYZ 不含键级。",
        "能量下降不保证几何收敛。判据按程序打印的 YES/NO 读取，比值仅辅助读数。",
    ]
    if view["status"] == "exhausted":
        warnings.insert(
            0, "步数耗尽且程序异常终止，优化未收敛。末步仅用于诊断，请检查剩余偏差和起始结构。"
        )
    else:
        warnings.append("程序报告优化完成。请另外核对同层级频率和虚频，不能据此确认极小值或反应机理。")
    if view["trailing_orientation_line"]:
        warnings.append("末尾同一取向重复打印，未另算电子能，已排除该重复帧。")
    return dict(view, source_sha256=sha256(data).hexdigest(), warnings=warnings)


def parse(data):
    try:
        return _read(data)
    except InvalidOptimization:
        raise
    except standard.InvalidVibration as exc:
        raise InvalidOptimization(str(exc)) from None
    except (IndexError, ValueError, TypeError, ArithmeticError):
        raise InvalidOptimization(
            "优化记录截断、打印数字无效或表格未对齐。请重新核对完整原文件。"
        ) from None
