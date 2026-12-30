"""Normalize validated structures without changing user coordinates or guessing states."""

from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass

# Physical order is essential for electron counting and d/f-block selection.
ELEMENTS = (  # noqa: SIM905
    "_ H He Li Be B C N O F Ne Na Mg Al Si P S Cl Ar K Ca Sc Ti V Cr Mn Fe Co Ni Cu Zn "
    "Ga Ge As Se Br Kr Rb Sr Y Zr Nb Mo Tc Ru Rh Pd Ag Cd In Sn Sb Te I Xe Cs Ba La Ce "
    "Pr Nd Pm Sm Eu Gd Tb Dy Ho Er Tm Yb Lu Hf Ta W Re Os Ir Pt Au Hg Tl Pb Bi Po At Rn "
    "Fr Ra Ac Th Pa U Np Pu Am Cm Bk Cf Es Fm Md No Lr Rf Db Sg Bh Hs Mt Ds Rg Cn Nh Fl "
    "Mc Lv Ts Og"
).split()
Z = {e: i for i, e in enumerate(ELEMENTS) if i}
MAIN = {"H", "B", "C", "N", "O", "F", "Si", "P", "S", "Cl"}
METALS = set(ELEMENTS[21:31] + ELEMENTS[39:49] + ELEMENTS[57:81] + ELEMENTS[89:113])
SOLVENTS = {
    "Water": ("水", "水溶液", "h2o"),
    "Methanol": ("甲醇", "meoh"),
    "Ethanol": ("乙醇", "etoh"),
    "Acetonitrile": ("乙腈", "mecn", "ch3cn"),
    "TetraHydroFuran": ("四氢呋喃", "thf"),
    "DiMethylSulfoxide": ("二甲基亚砜", "dmso"),
    "DiChloroMethane": ("二氯甲烷", "dcm", "ch2cl2"),
    "Chloroform": ("三氯甲烷", "氯仿", "chcl3"),
    "Benzene": ("苯",),
    "Toluene": ("甲苯",),
    "Acetone": ("丙酮",),
}
GAS = {"", "气相", "真空", "无", "无溶剂", "gas", "vacuum", "gas phase", "none"}


def position(atom):
    return tuple(atom[axis] for axis in "xyz")


def valid_scalar(n):
    return type(n) in (int, float) and -1e5 < n < 1e5


def check_atoms(atoms):
    if not isinstance(atoms, list) or any(
        not isinstance(a, dict)
        or not isinstance(a.get("element"), str)
        or a["element"] not in Z
        or not all(valid_scalar(a.get(k)) for k in "xyz")
        for a in atoms
    ):
        raise ValueError("原子须为有效元素符号及有限的 Å 坐标")


def valid_state(electrons, mult):
    return electrons > 0 and 1 <= mult <= electrons + 1 and (electrons - mult + 1) % 2 == 0


def is_water(atoms):
    if Counter(a["element"] for a in atoms) != Counter(H=2, O=1):
        return False
    oxygen = next(position(a) for a in atoms if a["element"] == "O")
    return all(0.75 < math.dist(oxygen, position(a)) < 1.2 for a in atoms if a["element"] == "H")


def members(system, group):
    return [system["atoms"][i - 1] for i in group]


def groups_ok(system):
    groups = system["fragments"]
    return (
        isinstance(groups, list)
        and len(groups) >= 2
        and all(isinstance(g, list) and g and all(type(i) is int for i in g) for g in groups)
        and sorted(i for g in groups for i in g) == list(range(1, len(system["atoms"]) + 1))
    )


@dataclass
class Context:
    systems: list[dict]
    query: str
    text: str
    solvent: str | None
    elements: set[str]
    blockers: list[str]
    notes: list[str]
    legacy: bool = False
    pre_v04: bool = False
    pre_v05: bool = False
    pre_v07: bool = False
    pre_v08: bool = False
    solvent_input: str = ""
    grid_experiment: bool = False
    volume_experiment: bool = False
    glyme_single_point: bool = False
    surface_labels: tuple[str, ...] = ()
    extended_surface_terms: bool = False

    def has(self, pattern, *, all_text=False):
        return (
            re.search(pattern, self.text if all_text else self.query, re.IGNORECASE | re.ASCII)
            is not None
        )

    @property
    def roles(self):
        return {s["role"] for s in self.systems}

    @property
    def size(self):
        return max(len(s["atoms"]) for s in self.systems)

    @property
    def unrestricted(self):
        return any((s["multiplicity"] or 1) > 1 for s in self.systems)

    @property
    def anion(self):
        return any((s["charge"] or 0) < 0 for s in self.systems)

    def plan(
        self,
        id,
        title,
        direction,
        summary,
        method,
        basis,
        cost,
        rationale,
        tradeoffs,
        steps,
        keywords,
        *,
        engines=(),
        blocks=(),
        notes=(),
        task="manual",
    ):
        """Keep blocked plans selectable while refusing to issue executable inputs."""
        blocked = list(dict.fromkeys([*self.blockers, *blocks]))
        ready = bool(engines) and not blocked
        return {
            **({} if self.legacy else {"recipe_version": 2}),
            "id": id,
            "title": title,
            "direction": direction,
            "summary": summary,
            "method": method,
            "basis": basis,
            "cost": cost,
            "rationale": rationale,
            "tradeoffs": list(tradeoffs),
            "steps": list(steps),
            "warnings": list(dict.fromkeys([*blocked, *self.notes, *notes])),
            "keywords": list(dict.fromkeys(keywords)),
            "system_ids": [s["id"] for s in self.systems],
            "ready": ready,
            "engines": list(engines) if ready else [],
            "blockers": blocked,
            "task": task,
            "solvent_model": self.solvent if task != "manual" else None,
        }


def validate_scope(text: str) -> None:
    if re.search(
        r"生物武器|生化武器|化学武器|毒剂合成|爆炸物合成|炸药制备|病原体|病毒增殖|增强毒力|"
        r"提高感染性|毒素改造|毒素设计|bioweapon|chemical weapon|pathogen|toxin engineering|"
        r"increase virulence|explosive synthesis|nerve agent",
        text,
        re.IGNORECASE,
    ):
        raise ValueError("超出常规物化研究范围，不提供危险化学或高风险生物工作流")


def context(project: dict) -> Context:
    if not isinstance(project, dict) or not isinstance(project.get("direction"), str):
        raise ValueError("需填写研究方向")  # noqa: TRY004 - shared contract
    query = project["direction"].strip()
    raw = project.get("systems")
    structures = project.get("structures", [])
    if not query or not isinstance(raw, list) or not 1 <= len(raw) <= 8:
        raise ValueError("需给出机理方向及 1–8 个体系")
    if not isinstance(structures, list) or any(not isinstance(s, dict) for s in structures):
        raise ValueError("结构列表格式错误")
    if any(not isinstance(s.get("id"), str) for s in structures):
        raise ValueError("每份结构均需提供字符串编号")
    by_id = {s.get("id"): s for s in structures}
    if len(by_id) != len(structures):
        raise ValueError("结构编号重复")
    names = [query, project.get("name") or ""]
    systems, blocks, notes = [], [], []
    elements = set()
    for i, source in enumerate(raw, 1):
        if not isinstance(source, dict):
            raise ValueError("体系格式错误")  # noqa: TRY004 - shared contract
        sid = source.get("id", f"s{i}")
        if sid != f"s{i}":
            raise ValueError("体系编号须按 s1 至 s8 顺序排列")
        st = by_id.pop(sid, {})
        fmt = source.get("format", "description")
        if not isinstance(source.get("text", ""), str) or not isinstance(
            source.get("role", "primary"), str
        ):
            raise ValueError("体系内容和角色须为文本")  # noqa: TRY004 - shared contract
        if fmt not in ("xyz", "pdb", "smiles", "description", "cif", "poscar"):
            raise ValueError("未支持该结构格式")
        names.append(source.get("name", ""))
        if fmt == "description":
            names.append(source.get("text", "")[:5000])
        atoms = st.get("atoms", [])
        check_atoms(atoms)
        elements.update(a["element"] for a in atoms)
        for key in ("charge", "multiplicity", "fragments", "role"):
            if key in st and key in source and st[key] != source[key]:
                blocks.append(f"{sid} 的体系与解析结构中 {key} 不一致，请重新确认")
        q, m = (source.get(k, st.get(k)) for k in ("charge", "multiplicity"))
        if not atoms or fmt == "description":
            blocks.append(f"{sid} 缺少可用三维几何，请补充坐标或完整结构文件")
        if type(q) is not int or type(m) is not int or m < 1:
            blocks.append(f"{sid} 需明确整数总电荷和正整数自旋多重度，不自动补为中性单重态")
            q = q if type(q) is int else None
            m = m if type(m) is int else None
        elif atoms and not valid_state(sum(Z[a["element"]] for a in atoms) - q, m):
            blocks.append(f"{sid} 电子数和自旋多重度的范围或奇偶性不相容")
        if len(atoms) <= 120 and any(
            math.dist(position(a), position(b)) < 0.35 for j, a in enumerate(atoms) for b in atoms[:j]
        ):
            blocks.append(f"{sid} 原子间距小于 0.35 Å，请检查重叠与单位")
        if fmt == "smiles":
            notes.append(
                "SMILES 三维结构仅为初猜，请检查立体化学、质子化和构象，重新确认片段相对位置。"
            )
        if fmt == "pdb":
            notes.append("PDB 应检查缺氢、缺失残基、替代位点和占据率。")
        system = {
            "source_system": source,
            "structure": st,
            "id": sid,
            "atoms": atoms,
            "charge": q,
            "multiplicity": m,
            "format": fmt,
            "role": source.get("role", st.get("role", "primary")),
            "cell": st.get("cell"),
            "periodic": st.get("periodic") is True,
            "fragments": source.get("fragments", st.get("fragments", [])),
        }
        if st and (st.get("format", fmt) != fmt or (any(st.get("pbc", [])) and not system["periodic"])):
            blocks.append(f"{sid} 结构格式或周期边界标记不一致，请重新解析")
        if not isinstance(system["fragments"], list):
            raise ValueError("片段须为分组列表")  # noqa: TRY004 - shared contract
        if system["fragments"] and atoms and not groups_ok(system):
            blocks.append(f"{sid} 需至少两个片段，原子从 1 起算且每个原子恰好归属一个片段")
        if (
            fmt == "smiles"
            and "." in source.get("text", "")
            and st.get("source") != "water_dimer_guess"
        ):
            blocks.append(f"{sid} 含断开的 SMILES 组分，需先构建并检查复合物相对几何，提交 XYZ")
        systems.append(system)
    if by_id:
        raise ValueError("存在未关联体系的结构")
    if not all(isinstance(name, str) for name in names):
        raise ValueError("体系描述应为文本")
    text = " ".join(names)
    validate_scope(text)
    value = project.get("solvent") or ""
    if not isinstance(value, str):
        raise ValueError("溶剂须为名称")  # noqa: TRY004 - shared contract
    key = value.strip().casefold()
    version = str(project.get("version", "")).split(".")[:2]
    # Saved 0.1 plans are compared field for field by the input writers. Keep
    # their original recipes, even if a new planner would rank options differently.
    saved = project.get("plans")
    legacy = (
        str(project.get("version", "0.1")).split(".")[:2] == ["0", "1"]
        and isinstance(saved, list)
        and bool(saved)
        and all(isinstance(p, dict) and "recipe_version" not in p for p in saved)
    )
    # Input writers recheck the original, versioned proposals field by field.
    # Keep the route of archived v0.2/0.3 proposals, including overlapping
    # property and composition keywords. New child tasks have their own checks.
    pre_v04 = legacy or version in (["0", "2"], ["0", "3"])
    pre_v05 = pre_v04 or version == ["0", "4"]
    pre_v07 = pre_v05 or version in (["0", "1"], ["0", "5"], ["0", "6"])
    pre_v08 = pre_v07 or version == ["0", "7"]
    if (
        not pre_v08
        and key == "dimethyl sulfoxide"
        and re.search(r"\b(?:alpb|x-?tb)\b", query, re.ASCII | re.IGNORECASE)
    ):
        key = "dimethylsulfoxide"
    solvent = (
        ""
        if key in GAS
        else next(
            (name for name, aliases in SOLVENTS.items() if key == name.casefold() or key in aliases),
            None,
        )
    )
    if solvent is None:
        blocks.append("溶剂未列入已核对名称，不能代换为气相。请提供单一已支持的溶剂或另建显式模型")
    if not solvent and re.search(
        "水溶液|水相中|溶液中|溶剂中|aqueous|in solution", query, re.IGNORECASE
    ):
        blocks.append("方向指定了溶液环境，请在溶剂栏明确介质，不能直接作为气相单点。")
    release = (
        tuple(map(int, version)) if len(version) == 2 and all(v.isdecimal() for v in version) else ()
    )
    return Context(
        systems,
        query,
        text,
        solvent,
        elements,
        blocks,
        notes,
        legacy,
        pre_v04,
        pre_v05,
        pre_v07,
        pre_v08,
        value,
        release >= (0, 19),
        release >= (0, 36),
        release >= (0, 88),
        tuple(names) if not legacy and ("version" not in project or release >= (0, 91)) else (),
        "version" not in project or release >= (0, 93),
    )
