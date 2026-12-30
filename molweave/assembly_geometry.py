"""Small, explicitly neutral rigid fragments. Coordinates are never inferred or fitted."""

from __future__ import annotations

import hashlib
import math
import re
import unicodedata
from decimal import Decimal, localcontext
from itertools import combinations

import numpy as np

from .chemistry.complexes import OTHER_IONS
from .chemistry.context import MAIN, Z, is_water, position, validate_scope
from .chemistry.distance import check_distance_contacts
from .ensemble._batch import check_header
from .visual.formats import TABLE, read_xyz
from .visual.prepare import _formula

LIMIT = 32 * 1024
MAX_ATOMS = 64
ELEMENTS = MAIN | {"Br", "I"}
TOLERANCE = 1e-9
STATE = "仅限非周期、气相的普通中性闭壳层单重态小分子。请核实片段本身的电荷 0 和多重度 1。"
_LIMITS = (
    "这是一次刚体摆放，未优化、补氢或求能量。距离与示意连线不能证明成键、氢键、配位或构型稳定。",
    "XYZ 不提供键级和电子态。请分别核实两个完整分子的身份、含氢情况和电子态，再另选方案。",
)
_ION = re.compile(
    r"离子|带电|铵根|碳酸根|磷酸根|羧酸根|负电|正电|质子化|盐桥|电解质|"
    r"\b(?:ions?|ionic|ioni[sz]ed|anions?|cations?|cationic|anionic|qtot|zwitterions?|charged|protonated|deprotonated|"
    r"ammonium|hydronium|hydroxide|zwitterionic)\b"
    r"|^(?:sul(?:f|ph)ate|carbonate|nitrate|phosphate)\b"
    r"|[a-z0-9\])](?:[+-][0-9]*)(?=$|[\s,;.)\]])|\[[^\]]*[+-][^\]]*\]",
    re.IGNORECASE,
)
_EXTRA = re.compile(
    r"\b(?:bohrs?|au|a0|atomic\s+units?|nm|pm|nanometers?|fractional|crystal|supercell|cartesian_scaled|"
    r"(?<!non-)periodic|trajectory|frames?|velocities|lattice|pbc|extxyz|cell)\b"
    r"|\b(?:angstroms?|å)\s*/\s*(?:fs|ps|ns|s)\b"
    r"|a\s*\.\s*u\s*\.|原子单位|(?<!非)周期|晶体|分数坐标|轨迹|皮米|纳米|晶格|晶胞",
    re.IGNORECASE,
)
_UNIT_LABEL = re.compile(r"(?i)(?<![a-z])(?:length[_ -]?)?units?(?![a-z])|(?:长度|坐标)?单位")
_ANGSTROM = re.compile(r"""(?i)\s*(?:是|为|[:=])?\s*["']?(?:å|a|angstroms?|埃)(?=$|[\s'"),;；，\]])""")
_STATE_PAIR = re.compile(r"(?:^|[\s(])([+-]?\d{1,3})[\s,]+(\d{1,3})(?=[\s,;)]|$)")
_PRIVATE = re.compile(
    r"(?i)://|(?:[a-z]:)?[/\\][^\s]+[/\\]|api[ _-]?key|token\s*[:=]|password|"
    r"bearer\s+|sk-[a-z0-9]{12,}|口令|密钥|密码|[<>\x00-\x08\x0b-\x1f\x7f-\x9f]"
)


def digest(xyz: str) -> str:
    return hashlib.sha256(xyz.encode("utf-8")).hexdigest()


def _header(header):
    text = unicodedata.normalize("NFKC", header).replace("−", "-").strip()
    if (
        max(len(text), len(header)) > 512
        or _PRIVATE.search(text)
        or any(unicodedata.category(c) == "Cf" for c in text)
    ):
        raise ValueError("请移除 XYZ 注释中的私人内容、控制符或链接，仅留一行简短说明。")
    validate_scope(text)
    if _EXTRA.search(text) or any(
        not _ANGSTROM.match(text, unit.end()) for unit in _UNIT_LABEL.finditer(text)
    ):
        raise ValueError("请确认非周期、单帧、Å 单位的笛卡尔坐标，不支持轨迹或其他长度单位。")
    check_header(None, text, 0)
    if (
        _ION.search(text)
        or re.search(r"(?:^|\s)[+-](?:0*[1-9]\d*)?(?=$|[\s,;.])", text)
        or any((int(q), int(m)) != (0, 1) for q, m in _STATE_PAIR.findall(text))
        or any(re.search(pattern, text, re.IGNORECASE) for pattern, _ in OTHER_IONS)
        or re.search(r"(?i)\b(?:uhf|rohf|uks|roks|diradical|biradical)\b", text)
    ):
        raise ValueError("注释提示带电、开壳层或状态不明。" + STATE)


def _connected(atoms, relative):
    """A conservative distance screen only. Do not assign any chemical bonds."""
    links = [set() for _ in atoms]
    for i, j in combinations(range(len(atoms)), 2):
        a, b = atoms[i], atoms[j]
        r = TABLE.GetRcovalent(a["element"]) + TABLE.GetRcovalent(b["element"])
        d = math.dist(relative[i], relative[j])
        if d < max(0.5, 0.55 * r):
            raise ValueError(f"片内原子 {i + 1} 与 {j + 1} 仅相距 {d:.5g} Å，请核实重叠、单位和编号。")
        if d <= 1.30 * r:
            links[i].add(j)
            links[j].add(i)
    visited = {0}
    queue = [0]
    while queue:
        for j in links[queue.pop()] - visited:
            visited.add(j)
            queue.append(j)
    if len(visited) != len(atoms):
        raise ValueError("按距离粗查存在分离的原子或组分。请只用一个完整的普通小分子，核对单位和缺氢。")


class TooLarge(ValueError):
    """An XYZ exceeded the byte limit independent of its character count."""


def _parse(text, *, combined=False):
    if len(text.encode("utf-8")) > LIMIT:
        raise TooLarge("每份 XYZ 不得超过 32 KiB。")
    clean = text.removeprefix("\ufeff").replace("\r\n", "\n").rstrip("\n")
    rows = clean.split("\n")
    if (
        not 4 <= len(rows) <= MAX_ATOMS + 2
        or not re.fullmatch(r"[0-9]{1,3}", rows[0].strip())
        or int(rows[0]) != len(rows) - 2
        or re.search(r"[\x00-\x08\x0b-\x1f\x7f-\x9f\u2028\u2029]", clean)
        or any(not s.isascii() or len(s) > 256 for s in (rows[0], *rows[2:]))
        or any(len(s.split()) != 4 for s in rows[2:])
    ):
        raise ValueError(
            "每份只接受 2–64 原子的单帧普通 XYZ。首行原子数、次行注释，其后为元素和三列 Å 坐标。"
        )
    _header(rows[1])
    atoms = read_xyz(clean).atoms
    elements = [a["element"] for a in atoms]
    if not set(elements) <= ELEMENTS:
        raise ValueError("仅支持 H、B、C、N、O、F、Si、P、S、Cl、Br、I，不支持金属或特殊中心。")
    if any(abs(x) > 10000 for atom in atoms for x in position(atom)):
        raise ValueError("每个坐标的绝对值须不超过 10000 Å。请先核对单位。")
    electrons = sum(Z[e] for e in elements)
    if electrons % 2 or elements == ["O", "O"]:
        raise ValueError("中性电子数为奇数或不属于本工具的常规闭壳层范围。" + STATE)
    # Near a contact cutoff, subtracting separately rounded large coordinates
    # can change the verdict under a translation of the original XYZ.
    if not combined:
        _connected(atoms, _centered(clean, 0))
    return {
        "sha256": digest(text),
        "formula": _formula(elements),
        "atom_count": len(atoms),
        "electrons": electrons,
        "atoms": [dict(index=i, **a) for i, a in enumerate(atoms, 1)],
    }


def inspect(text, label=""):
    try:
        return _parse(text)
    except TooLarge:
        raise
    except ValueError as exc:
        if label:
            raise ValueError(f"片段 {label} · {exc}") from None
        raise


def _index(fragment, index, label):
    if not 1 <= index <= fragment["atom_count"]:
        raise ValueError(f"请按片段 {label} 的局部编号 1–{fragment['atom_count']} 选择原子。")
    return index - 1


def _centered(text, index):
    # Subtract the *printed* pivot before conversion to binary64. Thus translating
    # B by an exact decimal offset cannot alter its relative coordinates.
    with localcontext() as ctx:
        ctx.prec = 64
        coords = []
        for row in text.splitlines()[2:]:
            if row.strip():
                xyz = [x.lower().replace("d", "e") for x in row.split()[1:]]
                coords.append([Decimal(x) if float(x) else Decimal(0) for x in xyz])
        origin = coords[index]
        return np.array([[float(x - y) for x, y in zip(r, origin, strict=True)] for r in coords])


def _unit(v):
    length = math.hypot(*v)
    if not math.isfinite(length) or length < 1e-12:
        raise ValueError("方向未定义，请取两个不同且不重合的原子。")
    return v / length


def _rotation(axis, sine, cosine):
    """Rodrigues for column vectors, positive by the right-hand rule."""
    x, y, z = axis
    cross = np.array([[0, -z, y], [z, 0, -x], [-y, x, 0]])
    return cosine * np.eye(3) + (1 - cosine) * np.outer(axis, axis) + sine * cross


def _align(source, target):
    cross = np.cross(source, target)
    sine = math.hypot(*cross)
    cosine = float(np.clip(source @ target, -1, 1))
    if sine <= 1e-14:
        if cosine >= 0:
            return np.eye(3)
        # Tie-break x, y, z. The axis must be perpendicular, not -I (reflection).
        basis = np.eye(3)[np.argmin(np.abs(source))]
        return _rotation(_unit(np.cross(source, basis)), 0.0, -1.0)
    orthogonal = cross / sine
    # Remove roundoff parallel to the source for almost antiparallel vectors.
    axis = _unit(orthogonal - source * (source @ orthogonal))
    return _rotation(axis, sine, cosine)


def _orientation(p, a, b, ia, relative):
    if p.direction == "atom":
        if p.from_a is None or p.from_a == p.anchor_a:
            raise ValueError("请选 A 中另一个局部编号，方向由它指向 A 锚。")
        start = _index(a, p.from_a, "A")
        axis = _unit(_centered(p.a.xyz, start)[ia])
    else:
        if p.from_a is not None:
            raise ValueError("使用固定坐标轴时不能同时指定 A 的方向原子。")
        axis = (1 if p.direction[0] == "+" else -1) * np.eye(3)["xyz".index(p.direction[1])]
    rotation = np.eye(3)
    if p.align_b is not None:
        if p.align_b == p.anchor_b:
            raise ValueError("B 锚和对齐方向原子必须使用两个不同的局部编号。")
        direction = _unit(relative[_index(b, p.align_b, "B")])
        rotation = _align(direction, axis)
    angle = math.radians(p.twist)
    rotation = _rotation(axis, math.sin(angle), math.cos(angle)) @ rotation
    det = float(np.linalg.det(rotation))
    if (
        abs(det - 1) > 1e-12
        or np.max(np.abs(rotation.T @ rotation - np.eye(3))) > 1e-12
        or p.align_b is not None
        and np.max(np.abs(rotation @ direction - axis)) > 1e-11
    ):
        raise ValueError("无法稳定构造右手旋转，请核对方向和原子编号。")
    return axis, rotation, det


def _xyz(a, b, original_a, values):
    # Preserve A's coordinate tokens. Only B is rounded for the portable XYZ.
    count = a["atom_count"] + b["atom_count"]
    header = "MolWeave A and B (Angstrom) charge=0 multiplicity=1"
    rows = [str(count), header]
    for atom, row in zip(a["atoms"], original_a.rstrip("\r\n").splitlines()[2:], strict=True):
        numbers = " ".join(row.split()[1:]).replace("D", "E").replace("d", "e")
        rows.append(atom["element"] + " " + numbers)
    for atom, xyz in zip(b["atoms"], values, strict=True):
        rows.append(atom["element"] + " " + " ".join(f"{x:.12f}" for x in xyz))
    return "\n".join(rows) + "\n"


def _internal(before, after):
    return max(
        abs(math.dist(before[i], before[j]) - math.dist(after[i], after[j]))
        for i, j in combinations(range(len(before)), 2)
    )


def _pair(i, j, n, coords):
    return {
        "a": i + 1,
        "b": j + 1,
        "global_a": i + 1,
        "global_b": n + j + 1,
        "distance": math.dist(coords[i], coords[n + j]),
    }


def build(p):
    a, b = inspect(p.a.xyz, "A"), inspect(p.b.xyz, "B")
    ia, ib = _index(a, p.anchor_a, "A"), _index(b, p.anchor_b, "B")
    n, m = a["atom_count"], b["atom_count"]
    before_a, before_b = [[position(r) for r in f["atoms"]] for f in (a, b)]
    relative = _centered(p.b.xyz, ib)
    axis, rotation, det = _orientation(p, a, b, ia, relative)
    target = np.asarray(before_a[ia]) + p.distance * axis
    coords_b = relative @ rotation.T + target
    xyz = _xyz(a, b, p.a.xyz, coords_b)
    frame = read_xyz(xyz)
    coords = [position(r) for r in frame.atoms]
    elements = [r["element"] for r in frame.atoms]
    anchor = _pair(ia, ib, n, coords)
    nearest = min(
        (_pair(i, j, n, coords) for i in range(n) for j in range(m)), key=lambda pair: pair["distance"]
    )
    drift = max(_internal(before_a, coords[:n]), _internal(relative, coords[n:]))
    reverse = (np.array(coords[n:]) - target) @ rotation + before_b[ib]
    if (
        elements != [r["element"] for r in a["atoms"] + b["atoms"]]
        or coords[:n] != before_a
        or drift > TOLERANCE
        or np.max(np.abs(reverse - before_b)) > TOLERANCE
        or abs(anchor["distance"] - p.distance) > TOLERANCE
        or math.dist(coords[n + ib], target) > TOLERANCE
    ):
        raise ValueError("组合坐标回读、锚距或片内距离核对失败。请检查原子顺序和坐标精度。")
    fragments = [list(range(1, n + 1)), list(range(n + 1, n + m + 1))]
    try:
        check_distance_contacts(elements, coords, fragments)
    except ValueError as exc:
        raise ValueError(
            f"{exc} 请增大锚距、调整朝向或绕轴角。A 为 1–{n}，B 局部号为全局号减 {n}。"
        ) from None
    warnings = list(_LIMITS)
    if any(
        math.dist(coords[i], coords[j])
        <= max(1.1, 1.45 * (TABLE.GetRcovalent(elements[i]) + TABLE.GetRcovalent(elements[j])))
        for i in range(n)
        for j in range(n, n + m)
    ):
        warnings.insert(0, "有跨片段近接触，建议增大锚距或转动 B，再检查所有方向，勿直接作为稳定结构。")
    return {
        "a": a,
        "b": b,
        "parameters": p.model_dump(exclude={"a", "b"}),
        "xyz": xyz,
        "xyz_sha256": digest(xyz),
        "fragments": fragments,
        "axis": axis.tolist(),
        "anchor": anchor,
        "nearest": nearest,
        "transform": {
            "rotation": rotation.tolist(),
            "pivot": list(before_b[ib]),
            "target": target.tolist(),
            "determinant": det,
            "max_internal_error": drift,
        },
        "water_pair": is_water(frame.atoms[:n]) and is_water(frame.atoms[n:]),
        "warnings": warnings,
    }
