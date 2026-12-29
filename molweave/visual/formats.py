"""Strict single-frame coordinate readers. Indices in public data start at one."""

from __future__ import annotations

import itertools
import math
import re
from dataclasses import dataclass, field

import numpy as np
from rdkit import Chem

MAX_ATOMS = 20000
TABLE = Chem.GetPeriodicTable()
NUMBERS = {TABLE.GetElementSymbol(i): i for i in range(1, 119)}
NUMBER = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eEdD][+-]?[0-9]+)?")


def number(token: str) -> float:
    if len(token) > 48 or not NUMBER.fullmatch(token):
        raise ValueError("数值格式错误，请使用十进制或科学记数法。")
    value = float(token.lower().replace("d", "e"))
    if value == 0 and re.search("[1-9]", token.lower().replace("d", "e").partition("e")[0]):
        raise ValueError("输入数值小于可表示范围。")
    if not math.isfinite(value) or abs(value) > 1e8:
        raise ValueError("输入数值非有限或超出支持范围。")
    return value


def element(token):
    symbol = token.capitalize()
    if symbol not in NUMBERS:
        raise ValueError("元素符号无效，不支持虚原子、伪原子或同位素别名。")
    return symbol


def atom(symbol, xyz):
    if len(xyz) != 3 or not all(math.isfinite(x) and abs(x) <= 1e5 for x in xyz):
        raise ValueError("每个原子需提供三个有限坐标，绝对值不超过 100000 Å。")
    return {"element": element(symbol), "x": float(xyz[0]), "y": float(xyz[1]), "z": float(xyz[2])}


def count(s):
    if not re.fullmatch(r"[0-9]{1,6}", s) or not 1 <= int(s) <= MAX_ATOMS:
        raise ValueError(f"单体系原子数须为 1 至 {MAX_ATOMS}。")
    return int(s)


def check_cell(cell):
    if len(cell) != 3 or any(len(row) != 3 for row in cell):
        raise ValueError("晶胞应提供三行三列晶格向量。")
    array = np.array(cell, dtype=float)
    if (
        array.shape != (3, 3)
        or not np.isfinite(array).all()
        or abs(array).max() > 1e5
        or abs(np.linalg.det(array)) < 1e-5
        or np.linalg.cond(array) > 1e5
    ):
        raise ValueError("晶胞必须由三个有限、线性无关的晶格向量定义，且尺度合理。")
    return array.tolist()


@dataclass
class Frame:
    atoms: list = field(default_factory=list)
    cell: list = field(default_factory=list)
    pbc: list = field(default_factory=lambda: [False] * 3)
    warnings: list = field(default_factory=list)
    bonds: list = field(default_factory=list)
    extra: dict = field(default_factory=dict)


def _field(header, key):
    keys = re.findall(rf"(?i)(?<!\w){key}\s*=", header)
    if not keys:
        return None
    match = re.search(
        rf"""(?ix)(?<!\w){key}\s*=\s*(?:"([^"]+)"|'([^']+)'|([^\s"']+))(?=\s|$)""", header
    )
    if len(keys) != 1 or not match:
        raise ValueError(f"扩展 XYZ 的 {key} 字段缺失内容或重复。")
    return next(v for v in match.groups() if v is not None)


def read_xyz(text, extended=False):
    lines = text.splitlines()
    if len(lines) < 3:
        raise ValueError("XYZ 需首行原子数、第二行注释（允许空行），之后每行一个原子。")
    n = count(lines[0].strip())
    if len(lines) != n + 2:
        raise ValueError("XYZ 原子数与实际行数不一致，请只输入一帧。")
    frame = Frame()
    header = lines[1]
    if len(header) > 4096 or re.search(
        r"(?i)\b(bohr|a\.u\.|fractional|nano(?:met(?:er|re))s?|nm|pm)(?!\w)", header
    ):
        raise ValueError("请使用 Å 单位笛卡尔坐标并缩短 XYZ 注释。")
    lattice, pbc, props = (_field(header, k) for k in ("Lattice", "pbc", "Properties"))
    if props and props != "species:S:1:pos:R:3":
        raise ValueError("扩展 XYZ 仅支持 Properties=species:S:1:pos:R:3 四列坐标。")
    if lattice:
        data = [number(x) for x in lattice.split()]
        if len(data) != 9:
            raise ValueError("扩展 XYZ 的 Lattice 需要九个分量，依次为 a、b、c 向量。")
        frame.cell = check_cell(np.array(data).reshape(3, 3))
        frame.pbc = [True] * 3
    elif extended:
        raise ValueError("周期扩展 XYZ 需要 Lattice 晶胞向量。")
    if pbc:
        flags = pbc.upper().split()
        if len(flags) != 3 or not set(flags) <= {"T", "F", "TRUE", "FALSE"}:
            raise ValueError('pbc 需要三个逻辑值，例如 pbc="T T F"。')
        frame.pbc = [flag.startswith("T") for flag in flags]
        if any(frame.pbc) and not lattice:
            raise ValueError("指定周期边界需同时提供 Lattice。")
    for i, line in enumerate(lines[2:], 1):
        parts = line.split()
        if len(parts) != 4:
            raise ValueError(f"第 {i} 个原子应为元素符号和 x、y、z 四列。")
        frame.atoms.append(atom(parts[0], [number(x) for x in parts[1:]]))
    return frame


def read_poscar(text):
    lines = text.splitlines()
    if len(lines) < 9:
        raise ValueError("POSCAR 不完整，请提供含元素名称的 VASP 5+ 格式。")
    scale = [number(s) for s in lines[1].split()]
    raw = check_cell([[number(x) for x in row.split()] for row in lines[2:5]])
    if len(scale) == 1 and scale[0] < 0:
        scale = [(abs(scale[0] / np.linalg.det(raw))) ** (1 / 3)]
    if len(scale) not in (1, 3) or min(scale) <= 0:
        raise ValueError("POSCAR 比例需为正数、单个负目标体积或三个正比例。")
    cell = check_cell(np.array(raw) * scale)
    symbols = [element(s) for s in lines[5].split()]
    counts = [count(s) for s in lines[6].split()]
    if not symbols or len(symbols) != len(counts) or sum(counts) > MAX_ATOMS:
        raise ValueError("POSCAR 元素与数量行不匹配或超出规模限制。")
    selective = lines[7].lower().strip().startswith("s")
    start = 8 + int(selective)
    mode = lines[start - 1].strip().lower()[:1]
    if mode not in ("c", "k", "d") or len(lines) != start + sum(counts):
        raise ValueError("POSCAR 需要 Direct 或 Cartesian 及完整坐标，不接受附加速度或轨迹。")
    frame = Frame(cell=cell, pbc=[True] * 3)
    flags = []
    for symbol, n in zip(symbols, counts):
        for _ in range(n):
            cols = lines[start + len(frame.atoms)].split()
            if len(cols) != (6 if selective else 3):
                raise ValueError("POSCAR 坐标列数有误，选择动力学时需带 T/F 三列。")
            coords = np.array([number(v) for v in cols[:3]])
            frame.atoms.append(atom(symbol, coords @ cell if mode == "d" else coords * scale))
            if selective:
                mask = [x.upper() for x in cols[3:]]
                if not set(mask) <= {"T", "F"}:
                    raise ValueError("选择动力学标志只能为 T 或 F。")
                flags.append(mask)
    if flags:
        frame.extra["selective_dynamics"] = flags
        frame.warnings.append("选择动力学标志保存在原 POSCAR，XYZ 预览不含约束。")
    return frame


def _cryst1(line):
    a, b, c, alpha, beta, gamma = [
        number(line[i:j].strip())
        for i, j in ((6, 15), (15, 24), (24, 33), (33, 40), (40, 47), (47, 54))
    ]
    if (a, b, c, alpha, beta, gamma) == (1, 1, 1, 90, 90, 90):
        return []
    return cell_vectors(a, b, c, alpha, beta, gamma)


def _cell_rows(a, b, c, ca, cb, cg, sg):
    cy = (ca - cb * cg) / sg
    return [
        [a, 0, 0],
        [b * cg, b * sg, 0],
        [c * cb, c * cy, c * math.sqrt(max(0, 1 - cb * cb - cy * cy))],
    ]


def _libm_values(v):
    return [x for x in (v, math.nextafter(v, -math.inf), math.nextafter(v, math.inf)) if -1 <= x <= 1]


def cell_vectors(a, b, c, alpha, beta, gamma, *, archived_cell=None):
    if min(a, b, c) <= 0 or not all(0 < v < 180 for v in (alpha, beta, gamma)):
        raise ValueError("晶胞长度或夹角无效。")
    angles = tuple(map(math.radians, (alpha, beta, gamma)))
    ca, cb, cg = map(math.cos, angles)
    sg = math.sin(angles[2])
    cell = check_cell(_cell_rows(a, b, c, ca, cb, cg, sg))
    if archived_cell is None or cell == archived_cell:
        return cell

    # libm can round e.g. cos(radians(120)) differently on Darwin and Linux.
    # Replay only adjacent binary64 sin/cos results, sharing repeated angles.
    # All nine components must match ONE reconstruction, never a per-axis epsilon.
    cosines = dict(zip(angles, (ca, cb, cg), strict=True))
    options = [_libm_values(v) for v in cosines.values()]
    for *values, sine in itertools.product(*options, _libm_values(sg)):
        by_angle = dict(zip(cosines, values, strict=True))
        rows = _cell_rows(a, b, c, *(by_angle[v] for v in angles), sine)
        if rows == archived_cell:
            return check_cell(rows)
    raise ValueError("存档晶胞无法从原 CIF 的长度和夹角重建。")


def read_pdb(text):
    frame = Frame()
    serials = {}
    edges = set()
    model = end = cryst = guessed = False
    for line in text.splitlines():
        record = line[:6].strip()
        if record == "CRYST1":
            if cryst:
                raise ValueError("PDB 只允许一个 CRYST1 记录。")
            cryst = True
            frame.cell = _cryst1(line)
            if frame.cell:
                frame.pbc = [True] * 3
                if line[55:66].replace(" ", "").upper() != "P1":
                    frame.extra["asymmetric_unit"] = True
                    frame.warnings.append("CRYST1 非明确 P1，仅预览所给原子。请先核对并展开完整晶胞。")
                frame.warnings.append("按 CRYST1 绘制晶胞，未应用空间群、晶体对称或生物装配变换。")
            else:
                frame.warnings.append("边长均 1 Å 且正交的 CRYST1 按占位值处理，未启用周期。")
        elif record == "MODEL":
            if model or frame.atoms:
                raise ValueError("请从 PDB 中选取单一 MODEL 再导入。")
            model = True
        elif record in {"ENDMDL", "END"}:
            end = True
        elif record in ("ATOM", "HETATM"):
            if end or len(line) < 54 or len(frame.atoms) >= MAX_ATOMS:
                raise ValueError(f"PDB 须为单帧定宽记录，最多 {MAX_ATOMS} 个原子。")
            if line[16] != " ":
                raise ValueError("PDB 含替代位置，请明确选择构象并清除 altLoc 列。")
            serial = line[6:11].strip()
            if not serial.isascii() or not serial.isdigit() or int(serial) in serials:
                raise ValueError("PDB 原子序号无效或重复。")
            symbol = line[76:78].strip()
            if not symbol:
                name = line[12:16]
                if name[0] != " " and not name[0].isdigit():
                    raise ValueError("PDB 缺元素列且原子名存在歧义，请补齐第 77–78 列。")
                symbol = name[1]
                guessed = True
            item = atom(symbol, [number(line[i : i + 8].strip()) for i in (30, 38, 46)])
            item.update(
                serial=int(serial),
                atom_name=line[12:16].strip(),
                residue=line[17:20].strip(),
                chain=line[21].strip(),
                residue_id=line[22:27].strip(),
            )
            frame.atoms.append(item)
            serials[int(serial)] = len(frame.atoms)
        elif record == "CONECT":
            ids = [line[i : i + 5].strip() for i in range(6, 31, 5) if line[i : i + 5].strip()]
            if len(ids) < 2 or not all(s.isascii() and s.isdigit() for s in ids):
                raise ValueError("PDB CONECT 定宽序号有误。")
            edges.update(tuple(sorted((int(ids[0]), int(s)))) for s in ids[1:])
            if len(edges) > 12 * MAX_ATOMS:
                raise ValueError("PDB 连接表过大。")
    if not frame.atoms:
        raise ValueError("PDB 缺少 ATOM 或 HETATM 记录。")
    if guessed:
        frame.warnings.append("部分元素依据定宽原子名推断，请核对元素列。")
    for i, j in sorted(edges):
        if i == j or i not in serials or j not in serials:
            raise ValueError("PDB CONECT 指向未知原子或自身。")
        frame.bonds.append([serials[i], serials[j], 1.0])
    frame.warnings.append(
        "PDB 仅作静态坐标预览，序号按行重排并保留原 serial。未补氢、推断质子化或验证净电荷。"
    )
    return frame


def xyz_text(structure):
    header = "MolWeave Angstrom"
    if structure.get("cell"):
        lattice = " ".join(str(v) for row in structure["cell"] for v in row)
        flags = " ".join("T" if v else "F" for v in structure["pbc"])
        header = f'Lattice="{lattice}" Properties=species:S:1:pos:R:3 pbc="{flags}"'
    coords = [f"{a['element']} {a['x']} {a['y']} {a['z']}" for a in structure["atoms"]]
    return "\n".join([str(len(coords)), header, *coords]) + "\n"


def read_cif(text, *, archived_cell=None):
    """Restricted single-block P1 CIF. Never treat an asymmetric unit as a cell."""
    import shlex

    tags, sites, columns = {}, [], []
    started = loop = False
    for line in text.splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if line.startswith(";") or len(line) > 4096:
            raise ValueError("CIF 不支持分号多行字段或超长行，请先转为完整晶胞 POSCAR。")
        try:
            values = shlex.split(line, comments=True)
        except ValueError as exc:
            raise ValueError("CIF 引号不完整。") from exc
        if not values:
            continue
        key = values[0].lower()
        if key.startswith("data_"):
            if started:
                raise ValueError("CIF 仅支持单数据块。")
            started = True
        elif key == "loop_":
            loop = True
            columns = []
        elif key.startswith("_"):
            if key in tags or key in columns:
                raise ValueError("CIF 字段重复。")
            if len(values) == 2:
                tags[key] = values[1]
                loop = False
            elif loop and len(values) == 1 and len(columns) < 128:
                columns.append(key)
            else:
                raise ValueError("CIF 单值字段需与值同行，循环表头每行一项。")
        elif loop and columns and len(values) == len(columns):
            row = dict(zip(columns, values))
            for name in ("_space_group_symop_operation_xyz", "_symmetry_equiv_pos_as_xyz"):
                if name in row and row[name].replace(" ", "").lower() != "x,y,z":
                    raise ValueError("CIF 非 P1 操作需先通过晶体软件展开为完整晶胞。")
            if "_atom_site_fract_x" in row:
                if len(sites) >= MAX_ATOMS:
                    raise ValueError("CIF 原子数超限。")
                sites.append(row)
        else:
            raise ValueError("CIF 仅支持单行完整记录的 P1 晶胞。")
    groups = [
        tags[k].replace(" ", "").lower()
        for k in (
            "_space_group_name_h-m_alt",
            "_symmetry_space_group_name_h-m",
            "_space_group_it_number",
            "_symmetry_int_tables_number",
            "_space_group_name_hall",
        )
        if k in tags
    ]
    if not started or not sites or not groups or not set(groups) <= {"1", "p1"}:
        raise ValueError("CIF 需显式声明 P1 并提供完整分数坐标。其他空间群请先展开后导入 POSCAR。")
    if any(
        tags.get(k, "x,y,z").replace(" ", "").lower() != "x,y,z"
        for k in ("_space_group_symop_operation_xyz", "_symmetry_equiv_pos_as_xyz")
    ):
        raise ValueError("CIF 对称操作必须为恒等变换。")

    def value(s):
        return number(re.sub(r"\([0-9]+\)$", "", s))

    try:
        cell = cell_vectors(
            *(value(tags[f"_cell_length_{v}"]) for v in "abc"),
            *(value(tags[f"_cell_angle_{v}"]) for v in ("alpha", "beta", "gamma")),
            archived_cell=archived_cell,
        )
        frame = Frame(cell=cell, pbc=[True] * 3)
        for row in sites:
            if value(row.get("_atom_site_occupancy", "1")) != 1:
                raise ValueError("不支持部分占位，请先提供有序模型。")
            symbol = row.get("_atom_site_type_symbol") or re.sub("[0-9]+$", "", row["_atom_site_label"])
            xyz = np.array([value(row[f"_atom_site_fract_{v}"]) for v in "xyz"]) @ cell
            frame.atoms.append(atom(symbol, xyz))
    except KeyError as exc:
        raise ValueError("CIF 缺完整晶胞参数、元素或分数坐标。") from exc
    frame.warnings.append("CIF 仅取 P1 完整晶胞坐标和参数中心值，未传播标准不确定度。")
    return frame
