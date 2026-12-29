"""A single, text-only G09 frequency report. Never interpret archive commands or input paths."""

from __future__ import annotations

import re
from hashlib import sha256

import numpy as np
from rdkit.Chem import GetPeriodicTable

from . import _gaussian as g09
from ._common import ELEMENTS
from ._g09_print import _END, REVISION
from ._g09_vibration_table import InvalidVibration, read_modes

MAX_FILE = 4 * 1024 * 1024
MAX_ATOMS = 100
_LIMIT = "请选择 4 MiB 以内、单个完整的 Gaussian 09 标准精度 Freq 日志。"
_ROUTE_ERROR = "需独立的常规 Freq 作业。请将 Opt 与 Freq 分开输出，不使用多步、片段、同位素或特殊选项。"
_STEP_ERROR = "只支持单个正常结束的 Gaussian 09 作业。请检查截断、拼接、异常终止和重复步骤。"
_ORIENT_ERROR = "需一份完整的 Standard orientation（Å），请检查原子序号、元素、坐标和取向。"
_MASS_ERROR = "请核对热化学段的原子顺序和默认质量。暂不支持同位素替换或缺少质量表的输出。"
_THEORY_ERROR = "无法核对路由、SCF 方法和标准基组。仅支持已识别的常规 HF、部分 DFT 和半经验方法。"
_SEMI = {"AM1", "PM3", "PM6"}
_METHODS = {"HF", "B3LYP", "BLYP", "PBEPBE", "PBE1PBE", "CAM-B3LYP", "M062X", "WB97XD", "B3PW91"}
_BASIS = re.compile(
    r"STO-3G|(?:3-21|6-31|6-311)\+{0,2}G(?:\*{1,2}|\((?:[123]?D[F]?)(?:,[123]?P[D]?)?\))?"
    r"|(?:AUG-)?CC-PV[DTQ]Z|DEF2(?:SVP|TZVP|TZVPP|QZVP)"
)
_FREQ = re.compile(r"FREQ(?:UENCIES)?(?:=?\((?:NO)?RAMAN\)|=(?:NO)?RAMAN)?")
_EXTRAS = {
    "GEOM=CHECK",
    "GEOM=ALLCHECK",
    "GEOM=CONNECTIVITY",
    "GUESS=READ",
    "SCF=TIGHT",
    "SCF=XQC",
    "SCF=QC",
    "SCF=(TIGHT)",
    "INT=ULTRAFINE",
    "INTEGRAL=ULTRAFINE",
    "INT=FINE",
    "INT=SUPERFINE",
    "5D",
    "6D",
    "7F",
    "10F",
}


def _only(lines, prefix, error):
    indices = [i for i, line in enumerate(lines) if line.startswith(prefix)]
    if len(indices) != 1:
        raise InvalidVibration(error)
    return indices[0]


def _input(data):
    if not isinstance(data, bytes) or not 0 < len(data) <= MAX_FILE:
        raise InvalidVibration(_LIMIT)
    if re.search(rb"[\x00-\x08\x0b\x0e-\x1f\x7f]", data) or data.count(b"\n") > 100_000:
        raise InvalidVibration("日志含二进制、控制符或过多行。请选择原始文本输出。")
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise InvalidVibration("请选择 UTF-8 或 ASCII 的 Gaussian 输出文本。") from None
    if re.search(r"\r(?!\n)|[\x80-\x9f\u2028\u2029]", text):
        raise InvalidVibration("请保留原始日志的 LF 或 CRLF 换行。")
    lines = [line.strip() for line in text.split("\n")]
    if max(map(len, lines)) > 8192:
        raise InvalidVibration("日志单行过长。请选择未改动的标准精度输出。")
    return lines


def _envelope(lines):
    if not any(line.startswith("Harmonic frequencies") for line in lines):
        raise InvalidVibration("未找到谐振频率和位移表。普通单点可走原 Gaussian 汇总入口。")
    first = _only(lines, "Entering Gaussian System", _STEP_ERROR)
    header = _only(lines, "Gaussian 09:", _STEP_ERROR)
    final = _only(lines, "Normal termination", _STEP_ERROR)
    version = re.fullmatch(
        rf"Gaussian 09:\s+(?:[A-Za-z0-9_-]+-)?(G09Rev{REVISION})(?:\s+[0-9]{{1,2}}-[A-Za-z]{{3}}-[0-9]{{4}})?",
        lines[header],
    )
    if (
        not version
        or not first < header < final
        or any(lines[:first])
        or any(lines[final + 1 :])
        or not re.fullmatch(_END, lines[final])
        or sum(s.startswith("Entering Link 1 =") for s in lines) > 1
        or any(
            s.lower().startswith(
                ("--link1--", "link1:", "optimization stopped", "z-matrix orientation:")
            )
            for s in lines
        )
    ):
        raise InvalidVibration(_STEP_ERROR)
    lower = "\n".join(lines).lower()
    if "hpmodes" in lower or re.search(r"(?m)^frequencies\s+---", lower):
        raise InvalidVibration("暂不支持 HPModes 高精度或双表输出。请使用单套标准精度 Freq 输出。")
    for marker in (
        r"gaussian\s+\d+:",
        r"normal\s+termination",
        r"standard\s+orientation:",
        r"standard\s+basis:",
        r"scf\s+done:",
        r"harmonic\s+frequencies",
    ):
        if len(re.findall("^" + marker, lower, re.MULTILINE)) != 1:
            raise InvalidVibration(_STEP_ERROR)
    if any(x in lower for x in g09._ERRORS) or re.search(
        r"\boniom\b|\biso\s*=|\bfragment\s*=|\breadisotopes\b|\bcounterpoise\b|"
        r"(?m:^polarizable continuum model|^excited state\s+\d|^scrf\s*=|^empiricaldispersion\s*=)",
        lower,
    ):
        raise InvalidVibration(_ROUTE_ERROR)
    return header, version[1], final


def _basis_key(label):
    label = label.upper()
    if not _BASIS.fullmatch(label):
        raise InvalidVibration(_THEORY_ERROR)
    return label.replace("**", "(D,P)").replace("*", "(D)")


def _theory(lines, header, charge, orientation, table):
    routes = [i for i, s in enumerate(lines) if g09._is_route(s)]
    if len(routes) != 1 or not header < routes[0] < charge:
        raise InvalidVibration(_ROUTE_ERROR)
    pos = routes[0]
    # Wrapped keywords are ambiguous. Accept continuations at token boundaries only.
    route = []
    for s in lines[pos + 1 : pos + 17]:
        if re.fullmatch("-{3,}", s):
            break
        route.append(s)
    else:
        raise InvalidVibration(_ROUTE_ERROR)
    fields = " ".join([re.sub(r"^#[PNT]?\s+", "", lines[pos].upper()), *route]).upper().split()
    return _level(lines, orientation, table, fields, _EXTRAS)


def _level(lines, orientation, table, fields, allowed):
    options = [word for word in fields if _FREQ.fullmatch(word)]
    if len(options) != 1 or len(set(fields)) != len(fields):
        raise InvalidVibration(_ROUTE_ERROR)
    levels = [word for word in fields if word not in options and word not in allowed]
    if len(levels) != 1:
        raise InvalidVibration(_ROUTE_ERROR)
    label, _, basis = levels[0].partition("/")
    method = label[1:] if label.startswith(("R", "U")) else label
    b = _only(lines, "Standard basis:", _THEORY_ERROR)
    scf = _only(lines, "SCF Done:", _THEORY_ERROR)
    e = g09._SCF.match(lines[scf])
    printed = re.fullmatch(r"Standard basis:\s+(\S+)(?:\s+\(([56]D),\s*(7F|10F)\))?", lines[b])
    if not orientation < b < scf < table or not printed or not e:
        raise InvalidVibration(_THEORY_ERROR)
    g09._number(e[2])
    if e[1].upper() not in ({"R" + method, "U" + method} if method == label else {label}):
        raise InvalidVibration(_THEORY_ERROR)
    if method in _SEMI:
        if basis or printed[1].upper() not in {"VSTO-6G", "STO-6G"}:
            raise InvalidVibration(_THEORY_ERROR)
    elif method not in _METHODS or _basis_key(basis) != _basis_key(printed[1]):
        raise InvalidVibration(_THEORY_ERROR)
    if any(s in {"5D", "6D", "7F", "10F"} and s not in printed.groups()[1:] for s in fields):
        raise InvalidVibration(_THEORY_ERROR)
    printed_label = printed[1] + (f" ({printed[2]}, {printed[3]})" if printed[2] else "")
    raman = "RAMAN" in options[0] and "NORAMAN" not in options[0]
    return method, printed_label, e[1].upper(), raman, "NORAMAN" in options[0], "".join(fields)


def _structure(lines, start, *, limit=MAX_ATOMS):
    header = [" ".join(line.split()) for line in lines[start + 1 : start + 5]]
    if (
        len(header) != 4
        or not re.fullmatch("-{5,}", header[0])
        or header[3] != header[0]
        or header[1] != "Center Atomic Atomic Coordinates (Angstroms)"
        or header[2] != "Number Number Type X Y Z"
    ):
        raise InvalidVibration(_ORIENT_ERROR)
    count = 0
    for line in lines[start + 5 : start + 6 + limit]:
        if line == header[0]:
            break
        if not re.fullmatch(
            r"[1-9][0-9]{0,2}\s+[1-9][0-9]{0,2}\s+0(?:\s+-?[0-9]{1,4}\.[0-9]{6}){3}", line
        ):
            raise InvalidVibration(_ORIENT_ERROR)
        count += 1
    else:
        raise InvalidVibration(f"仅支持 2–{limit} 个显式原子。请检查取向表是否完整。")
    if not 2 <= count <= limit:
        raise InvalidVibration(f"仅支持 2–{limit} 个显式原子。")
    atoms = g09._geometry(lines, start)
    if len(atoms) != count:
        raise InvalidVibration(_ORIENT_ERROR)
    xyz = np.array([row[1:] for row in atoms])
    delta = xyz[:, None, :] - xyz[None, :, :]
    distances = np.linalg.norm(delta, axis=2)
    if np.min(distances + np.eye(count)) < 0.1 or distances.max() > 500:
        raise InvalidVibration("原子位置重合或范围异常。")
    return atoms, xyz, distances


def _geometry(lines, charge, std):
    atoms, xyz, distances = _structure(lines, std)
    n = len(atoms)
    if any(s.startswith("Input orientation:") for s in lines):
        i = _only(lines, "Input orientation:", _ORIENT_ERROR)
        other, _, d = _structure(lines, i)
        if not (
            lines[i] == "Input orientation:"
            and charge < i < std
            and [a[0] for a in other] == [a[0] for a in atoms]
            and np.max(abs(d - distances)) <= 4e-6
        ):
            raise InvalidVibration("Input 与 Standard orientation 的原子顺序或距离不一致。")
    # Different links can repeat NAtoms. Each reported count must agree,
    # including any additional declarations on the same line.
    for text in lines:
        if re.match(r"(?:NAtoms|NActive|NQM|NTot)\s*=", text):
            # Some links end the sentence with "NTot= 20.".
            record = text.removesuffix(".")
            for value in re.findall(r"\b(?:NAtoms|NActive|NQM|NTot)\s*=\s*(\S*)", record):
                if value != str(n):
                    raise InvalidVibration("NAtoms 或参与振动的原子数与取向表不符。")
    # Reject borderline linearity rather than guessing a mode count from the table.
    axis = xyz[np.argmax(distances[0])] - xyz[0]
    width = np.max(np.linalg.norm(np.cross(xyz - xyz[0], axis), axis=1)) / np.linalg.norm(axis)
    if 3e-6 < width < 1e-3:
        raise InvalidVibration("结构接近共线，无法按打印精度可靠决定振动自由度数。")
    return [ELEMENTS.index(a[0]) for a in atoms], xyz, g09._modes(atoms)


def _masses(lines, thermo, numbers):
    rows = [(i, s) for i, s in enumerate(lines) if s.startswith("Atom ") and "has atomic number" in s]
    if len(rows) != len(numbers) or rows[0][0] <= thermo:
        raise InvalidVibration(_MASS_ERROR)
    masses = []
    pt = GetPeriodicTable()
    for j, ((i, row), z) in enumerate(zip(rows, numbers, strict=True)):
        match = re.fullmatch(
            rf"Atom\s+{j + 1} has atomic number\s+{z} and mass\s+([0-9]{{1,3}}\.[0-9]{{5}})", row
        )
        if (
            i != rows[0][0] + j
            or not match
            or abs(float(match[1]) - pt.GetMostCommonIsotopeMass(z)) > 0.0005
        ):
            raise InvalidVibration(_MASS_ERROR)
        masses.append(float(match[1]))
    weights = [line[7:].split() for line in lines if line.startswith("AtmWgt=")]
    if weights:
        listed = [g09._number(x) for group in weights for x in group]
        if (
            not all(weights)
            or len(listed) != len(numbers)
            or not np.allclose(listed, masses, atol=0.00001, rtol=0)
        ):
            raise InvalidVibration(_MASS_ERROR)
    if any(line.startswith("Molecular mass:") for line in lines):
        i = _only(lines, "Molecular mass:", _MASS_ERROR)
        total = re.fullmatch(r"Molecular mass:\s+([0-9]+\.[0-9]{5}) amu\.", lines[i])
        if (
            not total
            or i <= rows[-1][0]
            or abs(g09._number(total[1]) - sum(masses)) > 0.0000051 * (1 + len(masses))
        ):
            raise InvalidVibration(_MASS_ERROR)
    return np.array(masses)


def _archive(lines, thermo, route, view):
    """Optional packed job: cross-check repeated identifiers, never emit its text."""
    starts = [i for i, s in enumerate(lines) if s.startswith(("1\\1\\", "1|1|"))]
    if not starts:
        return
    error = "末尾作业归档重复、截断或与频率表的来源不一致。"
    if len(starts) != 1 or starts[0] <= thermo:
        raise InvalidVibration(error)
    start = starts[0]
    end = next((j for j in range(start, len(lines)) if lines[j].endswith("@")), None)
    if end is None:
        raise InvalidVibration(error)
    text = "".join(lines[start : end + 1])
    sep = text[1]
    # The long force/Hessian fields are comma-separated. Cap the number of
    # archive fields before splitting a user-provided packed record.
    if text.count(sep) > 4096:
        raise InvalidVibration(error)
    parts = text.split(sep * 2, 4)
    fields = parts[0].split(sep)
    if len(parts) != 5 or len(fields) < 6 or not text.endswith(sep * 2 + "@"):
        raise InvalidVibration(error)
    packed_route = "".join(re.sub(r"^#[PNT]?\s+", "", parts[1].upper()).split())
    if (
        fields[3] != "Freq"
        or fields[4].upper() != view["scf_method"]
        or packed_route != route
        or parts[3].split(sep, 1)[0] != f"{view['charge']},{view['multiplicity']}"
    ):
        raise InvalidVibration(error)
    if view["method"] not in _SEMI and _basis_key(fields[5]) != _basis_key(view["basis"].split()[0]):
        raise InvalidVibration(error)
    meta = parts[4].split(sep)
    versions = [s[8:] for s in meta if s.startswith("Version=")]
    negatives = [s[6:] for s in meta if s.startswith("NImag=")]
    if (
        len(versions) != 1
        or versions[0].split("-")[-1] != view["revision"]
        or negatives != [str(view["negative_count"])]
    ):
        raise InvalidVibration(error)


def _read(data):
    lines = _input(data)
    return _frequency(data, lines, *_envelope(lines))


def _frequency(data, lines, header, rev, end, *, inherited=None):
    """Read the actual Freq lines under a previously checked job envelope."""
    # An electrostatic moment summary may also print "Charge = ... electrons".
    declarations = [
        i for i, line in enumerate(lines) if re.match(r"(?i)charge[ \t]*=.*multiplicity", line)
    ]
    if len(declarations) != 1:
        raise InvalidVibration(_ROUTE_ERROR)
    charge_line = declarations[0]
    state = re.fullmatch(
        r"Charge =\s*([+-]?[0-9]{1,3})\s+Multiplicity =\s*([1-9][0-9]?)", lines[charge_line]
    )
    std = _only(lines, "Standard orientation:", _ORIENT_ERROR)
    table = _only(lines, "Harmonic frequencies", "需恰好一套谐振频率表，不支持多步或重复输出。")
    thermo = _only(lines, "- Thermochemistry -", _MASS_ERROR)
    if (
        not state
        or lines[std] != "Standard orientation:"
        or not header < charge_line < std < table < thermo < end
    ):
        raise InvalidVibration(_STEP_ERROR)
    # Link 103 can print "Optimization completed" AFTER a standalone
    # frequency analysis. It is neither an Opt route nor evidence of an optimization.
    if any(t.lower().startswith("optimization completed") for t in lines[:table]):
        raise InvalidVibration(_ROUTE_ERROR)
    charge, multiplicity = map(int, state.groups())
    level = (
        _theory(lines, header, charge_line, std, table)
        if inherited is None
        else _level(lines, std, table, *inherited)
    )
    method, basis, scf, need_raman, no_raman, route = level
    numbers, xyz, count = _geometry(lines, charge_line, std)
    electrons = sum(numbers) - charge
    if (
        electrons < max(1, multiplicity - 1)
        or (electrons - multiplicity) % 2 != 1
        or (scf.startswith("R") and multiplicity != 1)
    ):
        raise InvalidVibration("原子、电荷、多重度与 SCF 标识不一致。")
    for s in lines:
        if "alpha electrons" in s:
            m = re.fullmatch(r"([0-9]+) alpha electrons\s+([0-9]+) beta electrons", s)
            if (
                not m
                or int(m[1]) - int(m[2]) != multiplicity - 1
                or (method not in _SEMI and int(m[1]) + int(m[2]) != electrons)
            ):
                raise InvalidVibration("打印电子数与原子、电荷或多重度不符。")
    masses = _masses(lines, thermo, numbers)
    modes = read_modes(lines, table, thermo, numbers, xyz, masses, count)
    has_raman = modes[0]["raman_a4_amu"] is not None
    if (need_raman and not has_raman) or (no_raman and has_raman):
        raise InvalidVibration("Freq 路由与 Raman 活性列不一致。")
    elements = [ELEMENTS[z] for z in numbers]
    warnings = ["仅核对所交文本的内部一致性，不能认证程序或结构来源。请核对同层级驻点和原始输入。"]
    if method in _SEMI:
        warnings.append("半经验方法的打印基组是程序内部表示，不能当作另选的从头算基组。")
    if any(m["frequency_cm1"] < 0 for m in modes):
        warnings.append("有虚频。请复核负曲率方向与收敛条件，不据此指认过渡态。")
    if any(abs(m["frequency_cm1"]) < 100 for m in modes):
        warnings.append("低波数 |ν| < 100 cm⁻¹ 对数值与几何敏感，宜核对残余力与投影。")
    if not any(m["ir_km_mol"] > 0 and m["frequency_cm1"] > 0 for m in modes):
        warnings.append("正波数的 IR 均未显示正值。打印零可能来自舍入，请勿放大或补峰。")
    if any(m["near_indices"] for m in modes):
        warnings.append("5 cm⁻¹ 内的正频邻峰仅作定位提示。简并子空间内振型可混合。")
    if has_raman:
        warnings.append("Raman 活性不等于给定激光波长与温度下的散射强度。")
    geometry = "\n".join(
        f"{s} {x:.6f} {y:.6f} {z:.6f}" for s, (x, y, z) in zip(elements, xyz, strict=True)
    )
    view = {
        "source_sha256": sha256(data).hexdigest(),
        "revision": rev,
        "method": method,
        "basis": basis,
        "scf_method": scf,
        "charge": charge,
        "multiplicity": multiplicity,
        "atom_count": len(elements),
        "elements": elements,
        "xyz": f"{len(elements)}\nG09 Standard orientation (angstrom)\n{geometry}\n",
        "linear": count == 3 * len(elements) - 5,
        "orientation_line": std + 1,
        "frequency_line": table + 1,
        "termination_line": end + 1,
        "mode_count": count,
        "negative_count": sum(m["frequency_cm1"] < 0 for m in modes),
        "low_count": sum(abs(m["frequency_cm1"]) < 100 for m in modes),
        "has_raman": has_raman,
        "modes": modes,
        "warnings": warnings,
    }
    _archive(lines, thermo, route, view)
    return view


def parse(data):
    try:
        return _read(data)
    except InvalidVibration:
        raise
    except (ArithmeticError, IndexError, TypeError, ValueError):
        raise InvalidVibration("记录截断或数值无效，请核对原始标准精度 Freq 输出。") from None
