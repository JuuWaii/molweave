"""Read one explicit molecular geometry. No job execution, includes or file lookups."""

import math
import re
from decimal import Decimal
from hashlib import sha256

from ..chemistry.context import ELEMENTS, SOLVENTS, Z, valid_state
from ..visual.formats import number
from ..visual.prepare import _formula
from ._g09_vibrations import _BASIS, _METHODS, _SEMI

MAX_FILE = 256 * 1024
MAX_ATOMS = 512
_EXPLICIT = "请从原作业单独导出一份含电荷、多重度和显式笛卡尔坐标（Å）的输入。"
_CHECKPOINT = "不能读取检查点或沿用旧作业数据。" + _EXPLICIT
_LINK = re.compile(r"%([A-Za-z0-9]+)\s*=\s*(.+)")
_METHOD = re.compile(r"(?:RO|U|R)?(" + "|".join(sorted(_METHODS | {"MP2", "M06", "M06L"})) + ")")
_SOLVENTS = {s.upper() for s in SOLVENTS}
_EXTRA = {
    "NOSYMM",
    "NOSYMMETRY",
    "SYMMETRY",
    "5D",
    "6D",
    "7F",
    "10F",
    "POLAR",
    "NMR",
    "NMR=GIAO",
    "TD=(SINGLETS,NSTATES=10)",
    "POP=FULL",
    "POP=REGULAR",
    "POP=NBO",
    "EMPIRICALDISPERSION=GD3",
    "EMPIRICALDISPERSION=GD3BJ",
    "EMPIRICALDISPERSION=GD2",
}
_OPTS = {
    "OPT": r"TIGHT|VERYTIGHT|LOOSE|CALCFC|CALCALL|CARTESIAN|MAXCYCLES?=[1-9][0-9]{0,4}",
    "FREQ": r"(?:NO)?RAMAN",
    "SCF": r"TIGHT|VERYTIGHT|XQC|QC|DIRECT|MAXCYCLES?=[1-9][0-9]{0,4}",
    "INT": r"(?:GRID=)?(?:ULTRAFINE|SUPERFINE|FINE)(?:GRID)?",
}


def _reject(line, message):
    raise ValueError(f"第 {line} 行附近。{message}")


def _lines(data):
    if not isinstance(data, bytes) or not 0 < len(data) <= MAX_FILE:
        raise ValueError("请选择一份非空、至多 256 KiB 的 .gjf 或 .com 输入文本。")
    try:
        text = data.decode("utf-8-sig").replace("\r\n", "\n")
    except UnicodeDecodeError:
        raise ValueError("只能读取 UTF-8 或 ASCII 文本。请核对编码，勿打开二进制 .com。") from None
    if text.count("\n") > 4096:
        raise ValueError("超过 4096 个换行。请选择仅含一个分子结构的短输入。")
    lines = []
    for i, raw in enumerate(text.split("\n"), 1):
        if len(raw) > 4096 or not raw.replace("\t", " ").isprintable():
            _reject(i, "含二进制、控制符或超长行。请检查 .com 文件类型，使用普通 UTF-8 文本。")
        line = raw.strip(" \t")
        if re.search(r"--\s*LINK\s*1\s*--", line, re.IGNORECASE):
            _reject(i, "不拆分 Link1 多步作业。" + _EXPLICIT)
        if re.search(r"(?:^|\s)@", line):
            _reject(i, "不读取外部引用文件。" + _EXPLICIT)
        lines.append(line)
    return lines


def _route_start(lines):
    i = 0
    seen = set()
    while i < len(lines) and not lines[i]:
        i += 1
    while i < len(lines) and lines[i].startswith("%"):
        match = _LINK.fullmatch(lines[i])
        if not match:
            _reject(i + 1, "Link 0 行不完整。请核对或移除文件头。")
        name, value = match[1].upper(), match[2]
        if name == "OLDCHK":
            _reject(i + 1, _CHECKPOINT)
        if name == "NPROC":
            name = "NPROCSHARED"
        # The checkpoint name is deliberately opaque. Never construct a Path.
        if name in seen or not (
            name == "CHK"
            and not re.search(r"[!@#%]", value)
            or name == "MEM"
            and re.fullmatch(r"[0-9]+(?:\.[0-9]+)?(?:[KMGT]?[BW])?", value, re.IGNORECASE | re.ASCII)
            or name == "NPROCSHARED"
            and re.fullmatch("[1-9][0-9]*", value)
        ):
            _reject(i + 1, "重复或不支持的 Link 0。只跳过普通 %Chk、%Mem 和 %NProcShared。")
        seen.add(name)
        i += 1
    if i >= len(lines) or not lines[i].startswith("#"):
        _reject(i + 1, "缺少 # 开头的 Gaussian 路由段。请选择单作业输入文本。")
    return i


def _options(token):
    m = re.fullmatch(r"(OPT|FREQ|SCF|INT)(?:=([^()]+)|=?\(([^()]+)\))", token)
    if m and all(re.fullmatch(_OPTS[m[1]], opt) for opt in (m[2] or m[3]).split(",")):
        return m[1]
    solvent = re.fullmatch(r"SCRF=\((?:IEFPCM|PCM|SMD),SOLVENT=([A-Z0-9]+)\)", token)
    if solvent and solvent[1] in _SOLVENTS:
        return "SCRF"
    return None


def _kind(token, line):
    if token.startswith(("UNITS", "UNIT=")):
        if token not in {"UNITS=ANG", "UNITS=ANGSTROM"}:
            _reject(line, "仅接受缺省 Å 或 Units=Angstrom。请先核对原始长度单位并在外部转换。")
        return "UNITS"
    if token.startswith(("GEOM", "GUESS", "CHKBASIS", "RESTART")):
        if "CHK" in token or "CHECK" in token or "READ" in token or "RESTART" in token:
            _reject(line, _CHECKPOINT)
        _reject(line, "不接收连接表、特殊几何或初猜设置。" + _EXPLICIT)
    if token in {"SP", "OPT", "FREQ"}:
        return token
    method, sep, basis = token.partition("/")
    if (
        token in _SEMI
        or _METHOD.fullmatch(method)
        and (not sep or _BASIS.fullmatch(basis.replace("DEF2-", "DEF2")))
    ):
        return "METHOD"
    if token in _EXTRA:
        return token.split("=")[0]
    option = _options(token.replace("INTEGRAL=", "INT="))
    if option:
        return option
    _reject(
        line, "路由含不支持的选项或特殊作业。请核对方法与基组，排除片段、约束及外部数据。" + _EXPLICIT
    )


def _route(lines, start):
    i = start
    seen = set()
    while i < len(lines) and lines[i]:
        if i - start >= 16 or not lines[i].isascii():
            _reject(i + 1, "路由限 16 行 ASCII 文本。请在完整关键词之间折行。")
        row = lines[i]
        if i == start:
            row = re.sub(r"^#\s*(?:[PNT](?=\s|$))?", "", row, flags=re.IGNORECASE)
        # Accept ordinary spacing, without gluing two unrelated route cards together.
        row = re.sub(r" ?([=/,]) ?", r"\1", " ".join(row.upper().split()))
        for token in row.split():
            kind = _kind(token, i + 1)
            if kind in seen:
                _reject(i + 1, "路由中有重复设置。请只保留一套明确的单位、层级和任务。")
            seen.add(kind)
        i += 1
    if not seen.intersection({"METHOD", "SP", "OPT", "FREQ", "NMR", "POLAR", "TD"}) or (
        {"SP", "OPT"} <= seen or {"SP", "FREQ"} <= seen
    ):
        _reject(start + 1, "路由任务缺失或冲突。请核对 # 开头的单作业路由及其后的空行。")
    return i, "UNITS" in seen


def _fields(row):
    if not row.isascii():
        return []
    if "," not in row:
        return row.split()
    return [x.strip() for x in row.split(",")]


def _state(lines, start):
    i = start
    synthetic = False
    while i < len(lines) and lines[i]:
        title = lines[i]
        if (
            i - start >= 5
            or title.startswith(("#", "%", "!"))
            or re.fullmatch(r"[+-]?[0-9]+(?:\s+|\s*,\s*)[+-]?[0-9]+", title)
        ):
            _reject(i + 1, "标题段或分段有歧义。请核对路由、标题和分子段之间的空行。")
        synthetic |= "MOLWEAVE SYNTHETIC EXAMPLE" in title.upper()
        i += 1
    if i == start or i + 1 >= len(lines):
        _reject(start + 1, "需要 1–5 行标题，前后各隔一空行，再给总电荷与多重度。")
    i += 1
    fields = _fields(lines[i])
    if (
        len(fields) != 2
        or not re.fullmatch(r"[+-]?[0-9]{1,3}", fields[0])
        or not re.fullmatch(r"\+?[0-9]{1,3}", fields[1])
        or int(fields[1]) < 1
    ):
        _reject(i + 1, "请只给一组总电荷与正整数自旋多重度（如 0 1），不接收分片电子态。")
    return i, int(fields[0]), int(fields[1]), synthetic


def _atom(row, index, line):
    fields = _fields(row)
    if len(fields) != 4:
        _reject(line, "每行需元素或原子序数和 x y z 共四列。请排除 Z 矩阵、冻结标志和附加轴。")
    label = fields[0]
    if re.fullmatch("[1-9][0-9]{0,2}", label) and int(label) < len(ELEMENTS):
        symbol = ELEMENTS[int(label)]
    elif label.capitalize() in Z:
        symbol = label.capitalize()
    else:
        _reject(line, "请使用真实元素符号或原子序数 1–118。无标签、鬼原子、同位素、片段或周期向量。")
    values = [s.replace("D", "E").replace("d", "E") for s in fields[1:]]
    try:
        point = tuple(number(s) for s in values)
    except ValueError:
        _reject(
            line, "请核对笛卡尔坐标、指数和单位。仅接受有限数，每项最多 48 字符，非零数不得下溢为零。"
        )
    if max(map(abs, point)) >= 100000:
        _reject(line, "坐标绝对值须小于 100000 Å。请核对单位或改用靠近原点的坐标。")
    return {
        "index": index,
        "line": line,
        "element": symbol,
        "atomic_number": Z[symbol],
        "x": values[0],
        "y": values[1],
        "z": values[2],
    }, point


def parse(data: bytes):
    lines = _lines(data)
    start = _route_start(lines)
    end, explicit = _route(lines, start)
    state, charge, mult, synthetic = _state(lines, end + 1)
    atoms, points = [], []
    for i in range(state + 1, len(lines)):
        if not lines[i]:
            continue
        if i != state + 1 + len(atoms):
            _reject(i + 1, "分子段之后有附加数据、约束或其他任务。请单独提供一个完整结构。")
        if len(atoms) >= MAX_ATOMS:
            _reject(i + 1, "超过 512 个原子，无法在本工具完整复核。")
        atom, point = _atom(lines[i], len(atoms) + 1, i + 1)
        for j, other in enumerate(points):
            if math.dist(other, point) < 0.35:
                _reject(
                    i + 1,
                    f"与第 {atoms[j]['line']} 行的原子重合或过近（小于 0.35 Å）。请核对单位与原子。",
                )
        atoms.append(atom)
        points.append(point)
    if not atoms:
        _reject(state + 2, "缺少分子坐标。" + _EXPLICIT)
    nuclear = sum(a["atomic_number"] for a in atoms)
    if abs(charge) > nuclear or not valid_state(nuclear - charge, mult):
        _reject(state + 1, "总电荷、多重度与电子数的范围或奇偶性不符。请核对原子是否完整及电子态。")
    digest = sha256(data).hexdigest()
    notice = " SYNTHETIC" if synthetic else ""
    xyz = (
        f"{len(atoms)}\nMolWeave G09 input{notice} Angstrom sha256={digest} "
        f"state-line={state + 1} atom-lines={atoms[0]['line']}-{atoms[-1]['line']}\n"
        + "".join(f"{a['element']} {a['x']} {a['y']} {a['z']}\n" for a in atoms)
    )
    warnings = [
        "只提取原子顺序、Å 坐标、总电荷与多重度。不带入标题、Link 0、检查点、路由、方法、溶剂或旧授权。",
        "电子态只检查范围与奇偶。请人工核对电子态、元素、缺氢及几何。XYZ 没有显式键级，示意连线需复核。",
    ]
    if len(lines) == atoms[-1]["line"]:
        warnings.append("末行后没有换行。输入未列原子总数，请对照原件确认坐标完整，再使用结构。")
    if synthetic:
        warnings.insert(0, "虚构教学示例，仅供练习，未执行计算。")
    return {
        "synthetic": synthetic,
        "source_sha256": digest,
        "source_bytes": len(data),
        "xyz": xyz,
        "xyz_sha256": sha256(xyz.encode("ascii")).hexdigest(),
        "unit": "angstrom",
        "units_explicit": explicit,
        "route_line": start + 1,
        "charge_line": state + 1,
        "first_atom_line": atoms[0]["line"],
        "last_atom_line": atoms[-1]["line"],
        "atoms": atoms,
        "atom_count": len(atoms),
        "formula": _formula(a["element"] for a in atoms),
        "charge": charge,
        "multiplicity": mult,
        "electrons": nuclear - charge,
        "warnings": warnings,
    }


def _decimal(token):
    """Render an already validated coordinate without float rounding or exponent allocation."""
    mantissa, sep, power = token.lower().partition("e")
    if not sep:
        return token
    # A valid zero may have an arbitrarily large *numeric* exponent. Never
    # parse that exponent or create padding for it. Precision lives in the receipt.
    if not any(digit in "123456789" for digit in mantissa):
        return "-0" if mantissa.startswith("-") else "0"
    # At most 48 characters, nonzero as a double and |x| < 1e5. Allow
    # enough places for subnormals plus the mantissa, independent of context.
    if len(token) > 48 or abs(int(power)) > 384:
        raise ValueError("坐标超出安全的十进制展开范围。请核对指数与单位。")
    return format(Decimal(token), "f")


def decimal_xyz(view):
    """Same coordinate frame, source header and order for exponent-intolerant readers."""
    rows = view["xyz"].splitlines()[:2]
    for atom in view["atoms"]:
        rows.append(" ".join([atom["element"], *(_decimal(atom[axis]) for axis in "xyz")]))
    return ("\n".join(rows) + "\n").encode("ascii")
