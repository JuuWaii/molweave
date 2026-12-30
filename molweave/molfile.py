"""Bounded local CTAB → XYZ preview. Only a checked graph reaches RDKit.

Never read paths, interpret properties or send original records to native readers.
XYZ uses the input coordinate tokens, not an RDKit serialization. Run in an
isolated, time-limited worker as graph sanitization is a native operation.
"""

from __future__ import annotations

import hashlib
import math
import re
from collections import Counter
from dataclasses import dataclass

from rdkit import Chem, rdBase

MAX_BYTES = 4 * 1024 * 1024
MAX_RECORDS = 100
MAX_ATOMS = 512
MAX_BONDS = 1024
MAX_LINES = 65536
METHOD = "molweave-ctab-xyz-v1"

_SEPARATOR = re.compile(rb"(?m)^\$\$\$\$(?:\r?\n|\Z)")
_ELEMENTS = {Chem.GetPeriodicTable().GetElementSymbol(i): i for i in range(1, 119)}
_ORDERS = {
    1: Chem.BondType.SINGLE,
    2: Chem.BondType.DOUBLE,
    3: Chem.BondType.TRIPLE,
    4: Chem.BondType.AROMATIC,
    9: Chem.BondType.DATIVE,  # V3000 only, donor first
}
_NUMBER = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]{1,3})?")
_TRUNCATED = "结构表截断或计数与实际行数不符，请核对原子、键和结束标记。"
_UNSUPPORTED = "不支持查询、原子映射、别名、聚合物组或其他扩展结构标记。"
_HYDROGEN = "检测到隐含氢或氢计数标记，请提供所有氢均有独立三维坐标的结构。"
_SPECIAL = "不支持同位素或自由基记录，请核对元素和电子态。"
_CHARGE = "原子形式电荷标记、编号或取值有误，请检查重复与冲突。"
_STEREO = "立体标记不明确或与键型不符，请提供明确三维坐标。"
_COORDINATES = "坐标缺失、非有限、格式无效或绝对值超过 100000 Å。"


class _Invalid(Exception):
    """Only fixed, user-facing diagnostics can leave the record parser."""


@dataclass
class _Atom:
    symbol: str
    tokens: tuple[str, str, str]
    xyz: tuple[float, float, float]
    charge: int
    valence: int  # 0 = default, -1 = explicitly zero
    stereo: int  # CTAB parity, retained for exact indexed comparisons


@dataclass
class _Bond:
    start: int
    end: int
    order: int
    wedge: int  # 0 absent, 1 up, -1 down, pointed end is start


def _split(data, kind):
    if type(kind) is not str or kind not in ("mol", "sdf"):
        raise ValueError("文件格式应选 mol 或 sdf。")
    if type(data) is not bytes or not data or len(data) > MAX_BYTES:
        raise ValueError("请提供非空的 MOL 或 SDF 文件，最多 4 MiB。")
    if data.count(b"\n") + (not data.endswith(b"\n")) > MAX_LINES:
        raise ValueError(f"文件超过 {MAX_LINES} 行，请分批导入。")
    records = []
    offset = 0
    for match in _SEPARATOR.finditer(data):
        if kind == "mol":
            raise ValueError("MOL 只能有一条结构，包含 $$$$ 分隔行的文件请选择 SDF。")
        records.append((data[offset : match.start()], True))
        offset = match.end()
        if len(records) > MAX_RECORDS:
            break
    if kind == "mol":
        records.append((data, True))
    elif data[offset:].strip(b" \t\r\n"):
        records.append((data[offset:], False))
    if not records:
        raise ValueError("文件中没有可预览的结构记录。")
    if len(records) > MAX_RECORDS:
        raise ValueError(f"每次最多预览 {MAX_RECORDS} 条记录，请分批导入。")
    info = {
        "kind": kind,
        "file_sha256": hashlib.sha256(data).hexdigest(),
        "file_bytes": len(data),
        "record_count": len(records),
        "method": METHOD,
        "rdkit_version": rdBase.rdkitVersion,
    }
    return info, records


def _structure(raw, kind):
    lines = raw.replace(b"\r\n", b"\n").split(b"\n")
    if len(lines) < 5:
        raise _Invalid(_TRUNCATED)
    # Ignore the title, comment and all SD data values. Only the program line
    # can carry the dimensional code (columns 21–22).
    program = lines[1].upper()
    if len(program) > 1024 or b"\r" in program:
        raise _Invalid("文件头异常，请核对三维标识。")
    dim = program[20:22].strip()
    if dim == b"2D" or re.search(rb"(?<![A-Z])2D(?![A-Z])", program):
        raise _Invalid("标有 2D 的结构不能直接用作三维坐标，请提供已核实的 3D 文件。")
    if dim not in (b"", b"3D"):
        raise _Invalid("文件头维度标识异常，请核对第 2 行的 3D 标记。")

    end = next((i for i in range(3, len(lines)) if lines[i].rstrip(b" ") == b"M  END"), None)
    if end is None:
        raise _Invalid("缺少 M  END，结构可能已截断。")
    if end == 3:
        raise _Invalid(_TRUNCATED)
    if end - 3 > 2 * MAX_ATOMS + MAX_BONDS + 16:
        raise _Invalid("结构表过长，请拆分或移除扩展结构标记。")
    block = []
    for line in lines[3:end]:
        if len(line) > 1024:
            raise _Invalid("结构行超过 1024 字节，请移除扩展标记。")
        if not line.strip(b" ") or not re.fullmatch(rb"[ -~]+", line):
            raise _Invalid("结构表含空行、非标准字符或控制符，请检查格式。")
        block.append(line.decode("ascii").rstrip(" "))

    # Refuse fused structures after a missing delimiter. Do not decode names,
    # values, extension data or apparent paths. Field values may be binary.
    in_field = False
    for line in lines[end + 1 :]:
        if not line.strip(b" \t"):
            in_field = False
        elif kind == "mol":
            raise _Invalid("MOL 的 M  END 后还有内容，请仅提供一条完整结构。")
        elif line.startswith(b">"):
            in_field = True
        elif not in_field or line.rstrip(b" ") == b"M  END":
            raise _Invalid("SDF 属性区或记录分隔异常，请检查缺失的 $$$$ 分隔行。")
    return block, dim == b"3D"


def _index(token):
    if not re.fullmatch(r"[0-9]{1,4}", token):
        raise _Invalid("计数、编号或整数列格式错误，请核对结构表。")
    return int(token)


def _columns(line, start, widths):
    values = []
    for width in widths:
        token = line[start : start + width].strip()
        values.append(_index(token) if token else 0)
        start += width
    if line[start:]:
        raise _Invalid(_UNSUPPORTED)
    return values


def _limits(n, m):
    if not 1 <= n <= MAX_ATOMS or m > MAX_BONDS:
        raise _Invalid(f"每条结构须有 1–{MAX_ATOMS} 个原子，最多 {MAX_BONDS} 条键。")
    if m > n * (n - 1) // 2:
        raise _Invalid("键数超过可用原子对数，请检查重复键和编号。")


def _charge(token):
    if not re.fullmatch(r"[+-]?[0-9]{1,2}", token) or abs(int(token)) > 15:
        raise _Invalid(_CHARGE)
    return int(token)


def _atom(symbol, tokens, charge, valence, parity):
    if symbol not in _ELEMENTS:
        raise _Invalid("元素符号无效，不支持同位素别名、虚原子或查询原子。")
    if parity not in (0, 1, 2):
        raise _Invalid(_STEREO)
    if not -1 <= valence <= 14:
        raise _Invalid("不支持该原子价态标记。")
    coords = []
    for token in tokens:
        if len(token) > 48 or not _NUMBER.fullmatch(token):
            raise _Invalid(_COORDINATES)
        value = float(token)
        if (value == 0 and re.search("[1-9]", token.lower().split("e")[0])) or abs(value) > 1e5:
            raise _Invalid(_COORDINATES)
        coords.append(value)
    return _Atom(symbol, tuple(tokens), tuple(coords), charge, valence, parity)


def _v2000(lines, n, m):
    _limits(n, m)
    if len(lines) < n + m:
        raise _Invalid(_TRUNCATED)
    atoms, bonds = [], []
    for line in lines[:n]:
        if len(line) < 32 or line[30] != " ":
            raise _Invalid(_COORDINATES)
        tokens = [line[i : i + 10].strip() for i in (0, 10, 20)]
        if line[34:36].strip() not in ("", "0", "00"):
            raise _Invalid(_SPECIAL)
        code, parity, hcount, care, val, *extra = _columns(line, 36, [3] * 11)
        if code == 4:
            raise _Invalid(_SPECIAL)
        if code > 7:
            raise _Invalid(_CHARGE)
        if hcount:
            raise _Invalid(_HYDROGEN)
        if care or any(extra):
            raise _Invalid(_UNSUPPORTED)
        charge = 4 - code if code else 0
        atoms.append(_atom(line[31:34].strip(), tokens, charge, -1 if val == 15 else val, parity))

    for line in lines[n : n + m]:
        a, b, order, stereo, *extra = _columns(line, 0, [3] * 7)
        if any(extra) or order == 9:
            raise _Invalid(_UNSUPPORTED)
        if stereo not in (0, 1, 6) or (stereo and order != 1):
            raise _Invalid(_STEREO)
        bonds.append(_Bond(a, b, order, -1 if stereo == 6 else stereo))

    charges = {}
    for line in lines[n + m :]:
        if line.startswith(("M  ISO", "M  RAD")):
            raise _Invalid(_SPECIAL)
        if not line.startswith("M  CHG "):
            if line.lstrip()[0] in "+-.0123456789":  # undeclared atom or bond row
                raise _Invalid(_TRUNCATED)
            raise _Invalid(_UNSUPPORTED)
        fields = line.split()[2:]
        if not fields or not 1 <= _index(fields[0]) <= 8 or len(fields) != 2 * int(fields[0]) + 1:
            raise _Invalid(_CHARGE)
        for i in range(1, len(fields), 2):
            index = _index(fields[i])
            if not 1 <= index <= n or index in charges:
                raise _Invalid(_CHARGE)
            charges[index] = _charge(fields[i + 1])
    # The presence of M  CHG replaces *all* inline charges. Never silently
    # discard a conflicting or omitted nonzero charge from an atom line.
    if charges:
        for i, atom in enumerate(atoms, 1):
            if atom.charge and atom.charge != charges.get(i):
                raise _Invalid(_CHARGE)
            atom.charge = charges.get(i, 0)
    return atoms, bonds


def _options(fields, allowed):
    options = {}
    for field in fields:
        key, _, value = field.partition("=")
        if key in ("MASS", "RAD"):
            raise _Invalid(_SPECIAL)
        if key == "HCOUNT":
            raise _Invalid(_HYDROGEN)
        if key not in allowed or key in options:
            raise _Invalid(_UNSUPPORTED)
        if key == "CHG":
            options[key] = _charge(value)
        elif key == "VAL" and value == "-1":
            options[key] = -1
        else:
            options[key] = _index(value)
    return options


def _v3000(lines):
    stream = iter(lines)

    def take():
        line = next(stream, "")
        if not line.startswith("M  V30 ") or not line[7:] or line.endswith("-"):
            raise _Invalid("V3000 结构表截断或含不支持的续行和扩展字段。")
        return line[7:].split()

    def expect(*tokens):
        if take() != list(tokens):
            raise _Invalid("V3000 区段、计数或结束标记有误，仅支持普通原子和键表。")

    expect("BEGIN", "CTAB")
    counts = take()
    if (
        len(counts) != 6
        or counts[0] != "COUNTS"
        or counts[3:] not in (["0", "0", "0"], ["0", "0", "1"])
    ):
        raise _Invalid("V3000 计数行错误或含不支持的结构组、查询或约束。")
    n, m = map(_index, counts[1:3])
    _limits(n, m)
    atoms, bonds = [], []
    expect("BEGIN", "ATOM")
    for i in range(1, n + 1):
        fields = take()
        if len(fields) < 6 or _index(fields[0]) != i:
            raise _Invalid("V3000 原子表不完整或原子编号未从 1 依次排列。")
        if fields[5] != "0":
            raise _Invalid(_UNSUPPORTED)
        opts = _options(fields[6:], {"CHG", "VAL", "CFG"})
        atoms.append(
            _atom(fields[1], fields[2:5], opts.get("CHG", 0), opts.get("VAL", 0), opts.get("CFG", 0))
        )
    expect("END", "ATOM")
    section = take()
    if m or section == ["BEGIN", "BOND"]:
        if section != ["BEGIN", "BOND"]:
            raise _Invalid(_TRUNCATED)
        for i in range(1, m + 1):
            fields = take()
            if len(fields) < 4 or _index(fields[0]) != i:
                raise _Invalid("V3000 键表不完整或键编号未从 1 依次排列。")
            order, a, b = map(_index, fields[1:4])
            cfg = _options(fields[4:], {"CFG"}).get("CFG", 0)
            if cfg not in (0, 1, 3) or (cfg and order != 1):
                raise _Invalid(_STEREO)
            bonds.append(_Bond(a, b, order, -1 if cfg == 3 else cfg))
        expect("END", "BOND")
        section = take()
    if section != ["END", "CTAB"] or next(stream, None) is not None:
        raise _Invalid("V3000 缺少结束标记或含不支持的扩展结构组。")
    return atoms, bonds


def _parse(block):
    counts = block[0]
    if len(counts) != 39 or counts[33:] not in (" V2000", " V3000"):
        raise _Invalid("计数行或版本错误，仅支持标准 V2000 和 V3000。")
    n, m = _index(counts[:3].strip()), _index(counts[3:6].strip())
    lists, obsolete, chiral, *other, end = _columns(counts[:33], 6, [3] * 9)
    if lists or obsolete or chiral > 1 or any(other) or end not in (0, 999):
        raise _Invalid(_UNSUPPORTED)
    if counts.endswith("V2000"):
        atoms, bonds = _v2000(block[1:], n, m)
    else:
        if n or m:
            raise _Invalid("V3000 外层计数须为零，原子和键数应在 COUNTS 行给出。")
        atoms, bonds = _v3000(block[1:])
    return counts[34:], atoms, bonds


def _geometry(atoms, bonds, marked):
    warnings = []
    zs = [a.xyz[2] for a in atoms]
    flat = max(zs) - min(zs) <= 1e-5
    stereo = any(a.stereo for a in atoms) or any(b.wedge for b in bonds)
    if flat and (not marked or stereo):
        raise _Invalid("z 坐标无明显差异，且缺少 3D 标识或含楔形键等立体标记，无法排除二维绘图。")
    if flat:
        warnings.append("文件标为 3D，但 z 坐标无明显差异，请确认是实际平面几何而非二维绘图。")
    elif not marked:
        warnings.append("文件未标 3D，仅见 z 坐标有差异，请核对空间几何和单位。")
    if stereo:
        warnings.append("XYZ 仅保留坐标，立体标记不随文件转移，请复核立体化学。")
    if any(b.order == 9 for b in bonds):
        warnings.append("按显式配位键统计片段，XYZ 不保留配位方向，请核对成键、氧化态和自旋。")
    for i, atom in enumerate(atoms):
        if any(math.dist(atom.xyz, other.xyz) < 0.35 for other in atoms[:i]):
            raise _Invalid("原子重叠或间距小于 0.35 Å，请核对单位和坐标。")
    return warnings


def _match_identity(mol, atoms, identity):
    """Compare curated connectivity and defined stereocentres in the isolated reader.

    None of these temporary graph operations is used to generate the XYZ.
    The registered SMILES may leave centres unspecified in a particular model.
    """
    message = "结构与身份字段的连接、形式电荷、立体信息或 InChIKey 无法相互核对。"
    params = Chem.SmilesParserParams()
    params.allowCXSMILES = False
    params.parseName = False
    model = Chem.Conformer(len(atoms))
    model.Set3D(True)
    for i, atom in enumerate(atoms):
        model.SetAtomPosition(i, atom.xyz)
    mol.AddConformer(model)
    Chem.AssignStereochemistryFrom3D(mol)
    graph = Chem.RemoveHs(mol)
    connectivity = Chem.MolToSmiles(graph, isomericSmiles=False)
    full = Chem.MolFromSmiles(identity["smiles"], params)
    plain = Chem.MolFromSmiles(identity["connectivity_smiles"], params)
    if (
        full is None
        or plain is None
        or any(atom.GetIsotope() or atom.GetAtomMapNum() for atom in full.GetAtoms())
        or any(Chem.MolToSmiles(m, isomericSmiles=False) != connectivity for m in (full, plain))
        or not graph.HasSubstructMatch(full, useChirality=True)
        or Chem.MolToInchiKey(full) != identity["inchikey"]
    ):
        raise _Invalid(message)


def _fragments(atoms, bonds, identity=None):
    """Sanitize only the bounded typed graph. No aliases or valence overrides.

    Retain every input H as a graph vertex. Ask RDKit for implicit hydrogens
    independently of CTAB VAL, so VAL cannot conceal an incomplete formula.
    """
    seen = set()
    for b in bonds:
        if not 1 <= b.start <= len(atoms) or not 1 <= b.end <= len(atoms) or b.start == b.end:
            raise _Invalid("键的原子编号越界或指向同一原子。")
        pair = tuple(sorted((b.start, b.end)))
        if pair in seen:
            raise _Invalid("同一原子对出现重复键。")
        seen.add(pair)
        if b.order not in _ORDERS:
            raise _Invalid("不支持该键型或查询键，请提供确定的键表。")
    if any(a.charge > _ELEMENTS[a.symbol] for a in atoms):
        raise _Invalid(_CHARGE)
    with rdBase.BlockLogs():
        try:
            mol = Chem.RWMol()
            for source in atoms:
                atom = Chem.Atom(_ELEMENTS[source.symbol])
                atom.SetFormalCharge(source.charge)
                mol.AddAtom(atom)
            for b in bonds:
                mol.AddBond(b.start - 1, b.end - 1, _ORDERS[b.order])
            Chem.SanitizeMol(mol)
            for src, atom in zip(atoms, mol.GetAtoms(), strict=True):
                if atom.GetNumImplicitHs() or atom.GetNumExplicitHs():
                    raise _Invalid(_HYDROGEN)
                if atom.GetNumRadicalElectrons():
                    raise _Invalid(_SPECIAL)
                if atom.GetFormalCharge() != src.charge:
                    raise _Invalid(_CHARGE)
                if src.valence and atom.GetTotalValence() != max(0, src.valence):
                    raise _Invalid("指定价态与显式键表不符，请核实氢和电荷。")
            for b in bonds:
                bond = mol.GetBondBetweenAtoms(b.start - 1, b.end - 1)
                if bond.GetBondType() != _ORDERS[b.order] and not (
                    bond.GetIsAromatic() and b.order in (1, 2)
                ):
                    raise _Invalid("键型与价态校验不一致，请检查芳香性或配位键。")
            if identity is not None:
                _match_identity(mol, atoms, identity)
            return len(Chem.GetMolFrags(mol))
        except (ValueError, RuntimeError, TypeError, OverflowError):
            raise _Invalid("键表、价态或芳香性校验失败，请核实形式电荷和显式氢。") from None


def _xyz(atoms):
    return f"{len(atoms)}\nMolWeave XYZ (Angstrom)\n" + "".join(
        " ".join((a.symbol, *a.tokens)) + "\n" for a in atoms
    )


def _convert(raw, kind, complete, position, identity=None):
    row = {"position": position, "valid": False, "record_sha256": hashlib.sha256(raw).hexdigest()}
    try:
        if not complete:
            raise _Invalid("SDF 末条缺少独占一行的 $$$$，记录可能已截断。")
        block, marked = _structure(raw, kind)
        version, atoms, bonds = _parse(block)
        warnings = _geometry(atoms, bonds, marked)
        fragments = _fragments(atoms, bonds, identity)
    except _Invalid as exc:
        return {**row, "error": str(exc)}, None

    counts = Counter(a.symbol for a in atoms)
    order = sorted(counts)
    if "C" in counts:
        order = [s for s in ("C", "H") if s in counts] + sorted(counts.keys() - {"C", "H"})
    formula = "".join(s + (str(counts[s]) if counts[s] > 1 else "") for s in order)
    xyz = _xyz(atoms)
    warnings.append("形式电荷按原子标记求和，未标按 0，仅供参考。请核实氢、总电荷和自旋多重度。")
    warnings.append("XYZ 不携带键级、立体标记、标签或属性。请保留原文件，核对 Å 单位与几何。")
    row.update(
        valid=True,
        version=version,
        atom_count=len(atoms),
        bond_count=len(bonds),
        fragment_count=fragments,
        hydrogen_count=counts["H"],
        formula=formula,
        formal_charge=sum(a.charge for a in atoms),
        xyz_sha256=hashlib.sha256(xyz.encode("ascii")).hexdigest(),
        warnings=warnings,
    )
    return row, xyz


def preview_molfile(data: bytes, kind: str) -> dict:
    """Return metadata, never coordinates, for all records in original order."""
    info, records = _split(data, kind)
    rows = [_convert(raw, kind, complete, i)[0] for i, (raw, complete) in enumerate(records, 1)]
    return {**info, "valid_count": sum(row["valid"] for row in rows), "records": rows}


def select_molfile(data: bytes, kind: str, position: int, *, identity=None) -> dict:
    """Revalidate one explicit one-based record, including preceding failures in indexing."""
    info, records = _split(data, kind)
    if type(position) is not int or not 1 <= position <= len(records):
        raise ValueError("请明确选择文件内从 1 开始的记录序号。")
    raw, complete = records[position - 1]
    row, xyz = _convert(raw, kind, complete, position, identity)
    if not row["valid"]:
        raise ValueError(row["error"])
    return {**info, "record": row, "xyz": xyz}
