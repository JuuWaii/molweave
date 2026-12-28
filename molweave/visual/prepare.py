"""Build a validated, plain-JSON Structure without invoking simulation software."""

from __future__ import annotations

import math
import re
from collections import Counter

from rdkit import Chem, rdBase

from .formats import NUMBERS, Frame, atom, read_cif, read_pdb, read_poscar, read_xyz, xyz_text
from .geometry import infer_bonds


def system_id(value):
    if not isinstance(value, str) or not re.fullmatch("s[1-9][0-9]{0,3}", value):
        raise ValueError("体系标识应为 s1、s2 等正整数编号。")
    return value


def _dimer():
    # Donor OH points along +x. Acceptor hydrogens point away in the xz plane.
    r = 0.9572
    theta = math.radians(104.52)
    x = 2.9 + r * math.cos(theta / 2)
    z = r * math.sin(theta / 2)
    return Frame(
        atoms=[
            atom("O", (0, 0, 0)),
            atom("H", (r, 0, 0)),
            atom("H", (r * math.cos(theta), r * math.sin(theta), 0)),
            atom("O", (2.9, 0, 0)),
            atom("H", (x, 0, z)),
            atom("H", (x, 0, -z)),
        ],
        bonds=[[1, 2, 1.0], [1, 3, 1.0], [4, 5, 1.0], [4, 6, 1.0]],
        warnings=[
            "O.O 采用两组 OHH 排列的手工初猜，O···O 为 2.9 Å。未经电子结构优化，不能据此判定结合。"
        ],
        extra={"source": "water_dimer_guess", "formal_charge": 0},
    )


def _smiles_graph(text, charge):
    if not text.isascii() or len(text) > 4096 or re.search(r"\s|\||\*|~|>|<|\$", text):
        raise ValueError("请仅输入单行普通 SMILES，不支持标题、通配符、反应、配位箭头和扩展字段。")
    params = Chem.SmilesParserParams()
    params.parseName = False
    params.allowCXSMILES = False
    with rdBase.BlockLogs():
        mol = Chem.MolFromSmiles(text, params)
    if mol is None or not mol.GetNumAtoms():
        raise ValueError("SMILES 语法、价态或芳香性校验失败。")
    if any(a.GetIsotope() or a.GetAtomMapNum() for a in mol.GetAtoms()):
        raise ValueError("当前 XYZ 输出无法保留同位素及原子映射标记，请改用普通 SMILES。")
    formal = Chem.GetFormalCharge(mol)
    if charge is not None and charge != formal:
        raise ValueError(f"输入电荷与 SMILES 形式电荷 {formal} 不符，请核对质子化状态。")
    if len(Chem.GetMolFrags(mol)) > 1:
        if Chem.MolToSmiles(mol) == "O.O":
            return None, formal
        raise ValueError("多片段 SMILES 缺少相对位置，除 O.O 手工初猜外，请提供 XYZ 或 PDB。")
    if mol.GetNumAtoms() > 160:
        raise ValueError("SMILES 生成初猜限 160 个含氢原子，较大体系请用 XYZ 或 PDB。")
    mol = Chem.AddHs(mol)
    if mol.GetNumAtoms() > 160:
        raise ValueError("加氢后超过 160 个原子，请改用 XYZ 或 PDB。")
    if any(a.GetAtomicNum() not in (1, 5, 6, 7, 8, 9, 14, 15, 16, 17, 35, 53) for a in mol.GetAtoms()):
        raise ValueError("含金属或未覆盖元素，自动嵌入缺少可靠几何约束，请使用已核对的三维坐标。")
    return mol, formal


def _smiles_bonds(mol):
    return [
        [b.GetBeginAtomIdx() + 1, b.GetEndAtomIdx() + 1, b.GetBondTypeAsDouble()]
        for b in mol.GetBonds()
    ]


def check_smiles_graph(system, st):
    """Check stored atom numbering and connectivity without embedding or optimizing again."""
    mol, charge = _smiles_graph(system["text"].strip(), system["charge"])
    if mol is None:
        dimer = _dimer()
        ok = st["atoms"] == dimer.atoms and st["bonds"] == dimer.bonds
    else:
        edges = sorted([min(i, j), max(i, j), n] for i, j, n in _smiles_bonds(mol))
        ok = (
            bool(st.get("sdf"))
            and [a["element"] for a in st["atoms"]] == [a.GetSymbol() for a in mol.GetAtoms()]
            and edges == st["bonds"]
        )
    if not ok or st["formal_charge"] != charge:
        raise ValueError("原 SMILES 与已存结构的原子顺序、形式电荷或键表不符。")


def _smiles(text, charge):
    from rdkit.Chem import rdDistGeom, rdForceFieldHelpers

    mol, formal = _smiles_graph(text, charge)
    if mol is None:
        return _dimer()
    opts = rdDistGeom.ETKDGv3()
    opts.randomSeed = 1729
    opts.numThreads = 1
    opts.maxIterations = 40
    if rdDistGeom.EmbedMolecule(mol, opts) != 0:
        raise ValueError("ETKDGv3 未生成可用构象，请提供核实过的坐标。")
    warnings = []
    source = "ETKDGv3"
    if rdForceFieldHelpers.UFFHasAllMoleculeParams(mol):
        code = rdForceFieldHelpers.UFFOptimizeMolecule(mol, maxIters=300)
        source += "+UFF"
        if code:
            warnings.append("UFF 松弛未收敛，请检查近接触及初猜。")
    warnings.append(
        f"RDKit {rdBase.rdkitVersion} {source} 加氢单构象初猜（种子 1729），未经量化优化或构象筛选。请核对立体化学与质子化。"
    )
    pos = mol.GetConformer().GetPositions()
    return Frame(
        atoms=[atom(a.GetSymbol(), pos[a.GetIdx()]) for a in mol.GetAtoms()],
        bonds=_smiles_bonds(mol),
        warnings=warnings,
        extra={"source": source, "formal_charge": formal, "sdf": Chem.MolToMolBlock(mol) + "$$$$\n"},
    )


def _fragments(groups, n):
    if (
        not isinstance(groups, list)
        or len(groups) > 128
        or any(not isinstance(g, list) or not g for g in groups)
    ):
        raise ValueError("片段须为不超过 128 组的非空原子序号列表。")
    if groups:
        indices = [i for g in groups for i in g]
        if (
            len(indices) != n
            or any(type(i) is not int for i in indices)
            or set(indices) != set(range(1, n + 1))
        ):
            raise ValueError("片段需按最终结构从 1 开始编号，完整覆盖全部原子且不得重复。")
    return [g[:] for g in groups]


def _formula(elements):
    counts = Counter(elements)
    order = sorted(counts)
    if "C" in counts:
        order = [s for s in ("C", "H") if s in counts] + [s for s in order if s not in ("C", "H")]
    return "".join(k + (str(counts[k]) if counts[k] > 1 else "") for k in order)


def prepare_structure(system: dict) -> dict:
    if not isinstance(system, dict):
        raise ValueError("体系参数需为对象。")  # noqa: TRY004 - contract.md
    sid = system_id(system.get("id"))
    name, role = system.get("name", sid), system.get("role", "primary")
    if not all(isinstance(s, str) and s.strip() and len(s) <= 128 for s in (name, role)):
        raise ValueError("体系名称或角色无效。")
    text, fmt = system.get("text"), system.get("format")
    if (
        not isinstance(text, str)
        or not text.strip()
        or len(text) > 4_000_000
        or re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", text)
    ):
        raise ValueError("结构文本为空、含控制字符或超过 400 万字符。")
    text = text.strip("\r\n")
    q, m = system.get("charge"), system.get("multiplicity")
    if q is not None and (type(q) is not int or abs(q) > 999):
        raise ValueError("电荷须为 -999 至 999 的整数或未知。")
    if m is not None and (type(m) is not int or not 1 <= m <= 999):
        raise ValueError("自旋多重度须为 1 到 999 的整数或未知。")
    readers = {"xyz": read_xyz, "pdb": read_pdb, "poscar": read_poscar, "cif": read_cif}
    if fmt == "smiles":
        try:
            frame = _smiles(text.strip(), q)
        except (RuntimeError, OverflowError) as exc:
            raise ValueError("三维初猜生成失败，请检查 SMILES 或提供明确坐标。") from exc
    elif isinstance(fmt, str) and fmt in readers:
        frame = readers[fmt](text)
    else:
        raise ValueError("结构须为 XYZ、SMILES、PDB、P1 CIF 或 POSCAR。")
    symbols = [a["element"] for a in frame.atoms]
    if m is None or q is None:
        frame.warnings.append("电荷或多重度未知，未推定取值。仅供规划和几何检查。")
    if q is not None:
        ne = sum(NUMBERS[e] for e in symbols) - q
        if ne < 0 or (m is not None and (m > ne + 1 or (ne + 1 - m) % 2)):
            raise ValueError("电子数与电荷或自旋多重度不相容，请检查元素、补氢与自旋。")
    # The shared planning flag authorizes a 3-D PERIODIC XYZ template only.
    if any(frame.pbc) and not all(frame.pbc):
        frame.warnings.append("部分周期边界保存在 pbc 中，可预览和导出。当前三维周期模板不适用。")
    s = {
        "id": sid,
        "name": name,
        "role": role,
        "charge": q,
        "multiplicity": m,
        "format": fmt,
        "source": fmt,
        "fragments": _fragments(system.get("fragments", []), len(symbols)),
        "formula": _formula(symbols),
        "atoms": frame.atoms,
        "bonds": frame.bonds,
        "cell": frame.cell,
        "pbc": frame.pbc,
        "periodic": all(frame.pbc) and not frame.extra.get("asymmetric_unit", False),
        "warnings": frame.warnings,
    }
    s.update(frame.extra)
    if fmt in ("poscar", "cif", "pdb"):
        s["original"] = system["text"]
    infer_bonds(s, explicit=fmt == "smiles")
    s["xyz"] = xyz_text(s)
    if fmt == "xyz":
        s["original"] = system["text"]
        s["warnings"].append("导出 XYZ 以 Å 规范化元素、数值与注释，另存原文。坐标未平移、旋转或优化。")
    return s
