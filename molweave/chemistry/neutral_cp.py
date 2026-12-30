"""Explicit AB, A and B in a common frame. Never infer a fragment's electronic state."""

from __future__ import annotations

import math
from decimal import Decimal
from itertools import combinations

from .. import schema_versions
from . import li_cp, lithium
from .context import context, position
from .distance import check_distance_contacts

PLAN = "neutral-cp-pbe0-svp"
DIRECTION = "双中性片段气相固定几何相互作用能与反平衡校正"
TIMEOUT = 600
LIMITS = [
    "PBE0/def2-SVP 仅作小体系教学对照。没有弥散函数或显式色散校正，反平衡不能消除泛函误差或证明达到基组极限。",
    "仅比较气相原位电子能，未优化或作热修正。不能据此证明氢键、稳定性、结合自由能、解离能或势垒。",
]
SCOPE = "请提供两种不同分子式的水或饱和无环醇、醚、烷烃，至少一片含氧，仅 H/C/O、显式全氢，合计最多 24 个原子。"


def _monomer(atoms, label):
    """Conservative distance screen for *one* saturated molecule, not bond perception."""
    xyz = [position(a) for a in atoms]
    symbols = [a["element"] for a in atoms]
    graph = [set() for _ in atoms]
    for i, j in combinations(range(len(atoms)), 2):
        pair = tuple(sorted((symbols[i], symbols[j])))
        d = math.dist(xyz[i], xyz[j])
        if d > (lithium._CONTACT[pair][1] or 1.10):
            continue
        lo, hi = li_cp._BANDS.get(pair, (1, 0))
        if not lo <= d <= hi:
            raise ValueError(
                f"片段 {label} 的 {i + 1}、{j + 1} 号间距不适用。请检查碰撞和分子完整性。" + SCOPE
            )
        graph[i].add(j)
        graph[j].add(i)
    for i, (element, adjacent) in enumerate(zip(symbols, graph, strict=True)):
        if len(adjacent) != {"H": 1, "O": 2, "C": 4}[element]:
            raise ValueError(f"请核实片段 {label} 局部 {element}{i + 1} 的邻接、缺氢或分片。" + SCOPE)
        if any(
            not math.cos(math.radians(145)) <= li_cp._angle(i, j, k, xyz) <= math.cos(math.radians(75))
            for j, k in combinations(adjacent, 2)
        ):
            raise ValueError(
                f"请核实片段 {label} 局部 {element}{i + 1} 的几何和氢位置，夹角须在 75–145°。"
            )
    remaining = set(range(1, len(atoms)))
    pending = [0]
    while pending:
        new = graph[pending.pop()] & remaining
        pending.extend(new)
        remaining.difference_update(new)
    if remaining or sum(map(len, graph)) != 2 * (len(atoms) - 1):
        raise ValueError(f"片段 {label} 应为单个完整无环分子。" + SCOPE)


def _check(systems):
    from .. import assembly_geometry as geometry

    if len(systems) != 3 or [s["role"] for s in systems] != ["complex", "fragment", "fragment"]:
        raise ValueError("请从搭建双片段带入复合物 AB 及原位参照 A、B 共三套 XYZ。")
    for s in systems:
        if (
            s["format"] != "xyz"
            or type(s["charge"]) is not int
            or s["charge"] != 0
            or type(s["multiplicity"]) is not int
            or s["multiplicity"] != 1
        ):
            raise ValueError("复合物和两份 XYZ 参照都须分别明确电荷 0、多重度 1，只限中性闭壳层。")
    ab, a, b = systems
    whole = geometry._parse(ab["text"], combined=True)
    atoms = whole["atoms"]
    elements = [a["element"] for a in atoms]
    if len(atoms) > 24 or set(elements) - {"C", "O", "H"} or "O" not in elements:
        raise ValueError(SCOPE)
    x, y = (geometry.inspect(s["text"], label) for s, label in ((a, "A"), (b, "B")))
    n = x["atom_count"]
    groups = [list(range(1, n + 1)), list(range(n + 1, len(atoms) + 1))]
    if (
        ab["fragments"] != groups
        or any(type(i) is not int for g in ab["fragments"] for i in g)
        or a["fragments"] != []
        or b["fragments"] != []
    ):
        raise ValueError("仅复合物按先 A 后 B 连续完整分两组。请重新带入原位参照。")

    def original_numbers(source):
        # Keep the source decimal identity too: distinct input strings can round to the
        # same float, and E/D spellings of the same number should still be usable.
        return [
            [
                Decimal(t) if float(t) else Decimal(0)
                for t in (w.lower().replace("d", "e") for w in line.split()[1:])
            ]
            for line in source["text"].rstrip("\n\r").splitlines()[2:]
        ]

    if [
        dict(r, index=i) for i, r in enumerate(x["atoms"] + y["atoms"], 1)
    ] != atoms or original_numbers(ab) != original_numbers(a) + original_numbers(b):
        raise ValueError("请按 AB 原行序和原位坐标给出 A、B，不重排、平移或另行优化。")
    if x["formula"] == y["formula"]:
        raise ValueError("水二聚体请使用已有水簇路线。此处不接收分子式相同的两片。")
    _monomer(x["atoms"], "A")
    _monomer(y["atoms"], "B")
    coords = [position(r) for r in atoms]
    check_distance_contacts(elements, coords, groups)
    if min(math.dist(i, j) for i in coords[:n] for j in coords[n:]) > 20:
        raise ValueError("两片段最近距离超过 20 Å，请核实单位与相对位置。")
    return [
        {"label": label, "atoms": g, "charge": 0, "multiplicity": 1, "electrons": f["electrons"]}
        for label, g, f in zip("AB", groups, (x, y), strict=True)
    ]


def draft(view):
    """Take references from the placed coordinates, not from B before placement."""
    rows = view["xyz"].splitlines()[2:]

    def source(name, role, text, groups):
        return {
            "name": name,
            "role": role,
            "format": "xyz",
            "text": text,
            "charge": 0,
            "multiplicity": 1,
            "fragments": groups,
        }

    systems = [source("复合物 AB", "complex", view["xyz"], view["fragments"])]
    for label, group in zip("AB", view["fragments"], strict=True):
        header = f"{len(group)}\nMolWeave fragment {label} (Angstrom) charge=0 multiplicity=1\n"
        text = header + "".join(rows[i - 1] + "\n" for i in group)
        systems.append(source(f"片段 {label}", "fragment", text, []))
    _check(systems)
    return {"direction": DIRECTION, "systems": systems}


def plan(project):
    from ..visual import prepare_structure
    from .questions import _outside

    c = context(project)
    if (
        project.get("version") not in schema_versions(89)
        or c.query != DIRECTION
        or c.solvent != ""
        or project.get("solvent") != ""
        or _outside(c.text)
        or c.has(
            r"离子|自由基|带电|开壳|周期性|溶液|\b(?:ions?|radical|periodic|charged)\b", all_text=True
        )
    ):
        raise ValueError("只支持普通非生物双中性片段在气相的固定几何相互作用。请核实目标、名称及环境。")
    groups = _check(project["systems"])
    if c.blockers:
        raise ValueError("请重新核实三份 XYZ。" + c.blockers[0])
    if [s["id"] for s in project["structures"]] != ["s1", "s2", "s3"]:
        raise ValueError("复合物与原位片段结构缺失或顺序不符。")
    for system in c.systems:
        parsed = prepare_structure(system["source_system"])
        actual = system["structure"]
        if (
            any(
                actual[k] != parsed[k]
                for k in (
                    "format",
                    "source",
                    "name",
                    "formula",
                    "id",
                    "atoms",
                    "original",
                    "xyz",
                    "charge",
                    "multiplicity",
                    "role",
                    "fragments",
                    "periodic",
                    "cell",
                    "pbc",
                )
            )
            or any(parsed["pbc"])
            or parsed["cell"]
        ):
            raise ValueError("解析结构与原始非周期 XYZ 不符，请重新建项。")
    p = c.plan(
        PLAN,
        "双中性片段固定几何与反平衡校正",
        DIRECTION,
        f"AB 为 {c.size} 原子、{sum(g['electrons'] for g in groups)} 电子。A 和 B 均为独立中性单重态，使用原位几何完成 5 次气相单点。",
        "PBE0",
        "def2-SVP",
        "高",
        "闭壳层用限制性 Kohn–Sham。PBE0 含 25% 精确交换，def2-SVP 的双 ζ 与极化函数兼顾局部响应与本机成本。有限基组下两片可能互借基函数，用对方的虚中心补足同一基组作对照。",
        LIMITS,
        [
            "按 AB 原始编号检查两片、显式氢和各自的中性单重态。目视核对两份原位参照。",
            "授权后单线程依次计算 AB、A、A 加 B 虚中心、B、B 加 A 虚中心。RKS 网格 3，每点最多 80 轮，阈值 10⁻¹⁰，整批最多 600 秒。",
            "未校正用 AB 减 A、B 自有基组能量和。CP 改减两份全基组片段能量和。校正量为 CP 减未校正值。",
        ],
        ["PBE0", "def2-SVP", "counterpoise correction", "interaction energy"],
        engines=["pyscf"],
        task="pyscf-neutral-cp",
        notes=LIMITS,
    )
    p["cp_fragments"] = groups
    return p
