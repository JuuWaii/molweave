"""Eligibility and scope of the optional, fixed-geometry GFN2-xTB calculation."""

import math
import re

from .context import Context, Z, position

# A conservative application subset. These are chemical valence counts for a
# sanity check, not the number of shells or parameters used inside tblite.
VALENCE = {
    e: v
    for v, elements in enumerate(
        ("H Li Na K", "Be Mg Ca", "B Al Ga", "C Si Ge", "N P As", "O S Se", "F Cl Br I"), 1
    )
    for e in elements.split()
}
XTB = r"x[- ]?tb\b|半经验|紧束缚|semi[- ]?empirical|tight[- ]?binding"
POLYETHER = r"聚醚|醚氧|聚氧化乙烯|聚环氧乙烷|聚乙二醇|甘醇二甲醚|\b(?:PEO|PEG)\b|polyether|glyme|ether oxygen|polyethylene (?:oxide|glycol)"
LITHIUM = r"锂|lithium|\bLi(?:\b|\+)"
ALKALI = {"Li", "Na", "K", "Mg", "Ca"}
PHONONS = r"声子|晶格振动|振动态密度|phonon|lattice vibration|vibrational density of states|\bvdos\b"
BULK_MODEL = r"体相|薄膜|熔体|玻璃态|无限长|无限链|凝聚相|bulk|thin.film|polymer melt|infinite.chain|condensed.phase"
ISOTOPE = (
    r"同位素|氘代|氘化|重水|氚代|自定义质量|isotop|deuterat|custom mass|"
    r"\b(?:D2O|D₂O|13C|15N|18O|2H|3H|6Li|7Li)\b|¹³C|¹⁵N|¹⁸O|²H|³H|⁶Li|⁷Li"
)


def _smiles_issue(s):
    # A spin-paired count by itself cannot identify e.g. a SMILES diradical.
    from rdkit import Chem, rdBase

    text = s["source_system"].get("text", "").strip()
    if "." in text:
        return "xTB 不从断开的 SMILES 推断相对几何，请改用已核对的完整簇 XYZ。"
    if not text or not text.isascii() or len(text) > 4096:
        return "缺少可复核的 SMILES，请提供确认后的坐标。"
    with rdBase.BlockLogs():
        mol = Chem.MolFromSmiles(text)
    if mol is None or any(a.GetNumRadicalElectrons() for a in mol.GetAtoms()):
        return "SMILES 无法确认为闭壳层分子，请核对自由基和成键。"
    elements = [a.GetSymbol() for a in Chem.AddHs(mol).GetAtoms()]
    if Chem.GetFormalCharge(mol) != s["charge"] or elements != [a["element"] for a in s["atoms"]]:
        return "SMILES 的形式电荷、元素或补氢顺序与解析结构不符，请重新准备。"
    return ""


def xtb_issues(c: Context, *, alpb=False):
    """Fail closed before an input is exported, regardless of executable availability."""
    if len(c.systems) != 1:
        return ["xTB 每次只接受一个独立分子或已组装的完整簇。不同参照请分开建项。"]
    s = c.systems[0]
    atoms, st = s["atoms"], s["structure"]
    blocks = []
    if c.has(r"\b(?:sp[- ]?gfn|gfn[- ]?[01](?!\d))") and not c.has(r"\bgfn[- ]?2"):
        blocks.append("当前仅提供标准 GFN2-xTB，请明确所需版本，不以其他参数集代替。")
    if not c.pre_v04 and c.has(r"\bgfn[- ]?ff\b") and not c.has(r"\bgfn[- ]?2"):
        blocks.append("当前未接入 GFN-FF 力场，不能用 GFN2-xTB 总能代替。")
    if (
        s["periodic"]
        or s["cell"]
        or any(st.get("pbc", []))
        or s["format"] not in {"smiles", "xyz", "pdb"}
        or s["role"] in {"bulk", "surface", "macromolecule"}
    ):
        blocks.append("xTB 模板仅支持非周期分子或有限簇，需提供完整 XYZ、PDB 或单组分 SMILES。")
    if s["role"] == "ts" or c.has(r"过渡态|鞍点|反应路径|transition.state|\b(?:ts|irc|neb)\b"):
        blocks.append("固定几何 xTB 不定位或验证过渡态。请另作鞍点优化、频率和路径核查。")
    if not alpb and (
        c.solvent != "" or c.has(r"隐式溶剂|连续介质|\b(?:alpb|gbsa|pcm|smd)\b|implicit solvent")
    ):
        blocks.append("当前 xTB 未启用隐式溶剂。仅可计算气相或显式构建的有限溶剂簇。")
    elif (
        not alpb
        and not c.pre_v04
        and c.has(
            r"水相(?!互)|溶液相|溶液体系|隐式介质|隐式水|\bcosmo\b|\bin water\b|solution.phase|solvent.phase"
        )
    ):
        blocks.append("所述溶液环境未在气相模型中实现。请另行定义有限显式簇及其边界，或选用溶剂模型。")
    if s["multiplicity"] != 1 or c.has(
        r"自由基|开壳层|双重态|三重态|高自旋|自旋态|自旋交叉|激发态|多参考|近简并|"
        r"radical|open.shell|doublet|triplet|high.spin|spin (?:state|crossover)|excited.state|multireference",
        all_text=True,
    ):
        blocks.append("本 xTB 模板只处理闭壳层基态单重态，不能比较自旋分裂或激发能。")
    if len(atoms) == 2 and c.elements == {"O"} and s["charge"] == 0:
        blocks.append("中性 O₂ 基态是三重态，不能用闭壳层单重态初筛。")
    if not 2 <= len(atoms) <= 256:
        blocks.append("xTB 本地单点预算为 2–256 原子。过大模型需核验截断边界或采用分区方法。")
    if unknown := c.elements - VALENCE.keys():
        blocks.append(
            "xTB 本地模板未覆盖元素 " + "、".join(sorted(unknown)) + "，请另选经验证的电子态与方法。"
        )
    q = s["charge"]
    if q is None or abs(q) > 6:
        blocks.append("xTB 需明确 −6 至 +6 之间的整数总电荷。")
    elif atoms and not unknown:
        # GFN2-xTB 0.8.0 tblite worker: 1s for H, sp or spd otherwise.
        electrons = sum(VALENCE[a["element"]] for a in atoms) - q
        orbitals = sum(
            1 if z == 1 else 4 if z <= 11 or z == 19 else 9 for z in (Z[a["element"]] for a in atoms)
        )
        if electrons % 2 or not 0 < electrons <= 2 * orbitals:
            blocks.append("价电子数与 GFN2-xTB 闭壳层轨道容量不相容，请核对总电荷。")
    if len(s["fragments"]) > 128:
        blocks.append("每个 xTB 模型至多划分 128 个片段。")
    if st and (type(st.get("charge")) is not int or type(st.get("multiplicity")) is not int):
        blocks.append("解析结构缺少有效电荷或多重度，需重新准备。")
    if c.has(POLYETHER, all_text=True) and not {"C", "O"} <= c.elements:
        blocks.append("聚醚或醚氧配位模型需要完整含碳、氧的配体与经过核对的端基。")
    if not atoms or len(atoms) > 256:
        return blocks
    if s["format"] == "smiles" and (issue := _smiles_issue(s)):
        blocks.append(issue)
    text = s["source_system"].get("text", "")
    if s["format"] in {"xyz", "pdb"} and (not text.strip() or st.get("original", text) != text):
        blocks.append("原始结构已变更，请重新解析坐标并复核。")
    # xyz is the canonical unrounded snapshot supplied by visual.prepare_structure.
    if st.get("xyz") is not None:
        rows = [f"{a['element']} {a['x']} {a['y']} {a['z']}" for a in atoms]
        if not isinstance(st["xyz"], str) or st["xyz"].splitlines()[2:] != rows:
            blocks.append("解析原子列表与已保存的 XYZ 不一致，请重新准备结构。")
    if any(math.dist(position(a), position(b)) < 0.5 for i, a in enumerate(atoms) for b in atoms[:i]):
        blocks.append("xTB 发现原子间距小于 0.50 Å，请核实单位和重叠原子。")
    return blocks


def xtb_plan(c: Context, target, keywords, *, steps=(), notes=(), blocks=()):
    s = c.systems[0]
    advice = list(notes)
    if s["fragments"]:
        advice.append("分组只用于标识和电荷汇总。未拆分片段、计算相互作用能或进行反平衡校正。")
    if c.anion:
        advice.append("阴离子可能出现电子离域或非束缚态，需另用含弥散函数的基组核对电子脱附。")
    if len(c.systems) == 1 and s["atoms"] and s["charge"] is not None and s["multiplicity"]:
        advice.append(
            f"当前有限模型共 {len(s['atoms'])} 个原子，总电荷 {s['charge']:+d}，多重度 {s['multiplicity']}。请核实补氢、反离子和边界。"
        )
    return c.plan(
        "xtb-gfn2",
        "GFN2-xTB · 固定几何能量与原子力",
        target,
        "在原始坐标上检查整体总能、原子力和部分电荷，筛选值得精算的构型。",
        "GFN2-xTB",
        "内置参数化原子轨道",
        "低",
        "参数化紧束缚使用紧凑的价层轨道，降低大体系单点成本。多极静电项描述相互作用的方向性，内置自洽 D4 色散，无需再加 D3 或指定 Gaussian 基组。",
        [
            "参数化模型对离子极化、电荷转移、强配位和近简并能差可能偏差较大。部分电荷依赖模型，不能直接指认氧化态。",
            "只有固定几何单点，未进行结构优化、频率或动力学。单个总能不能给出结合能、溶剂化自由能或反应速率。",
        ],
        [
            "确认气相或显式有限簇的组成与几何。配置本地 xTB 环境并授权后检查自洽收敛，核对部分电荷之和与总电荷。",
            "tblite 的 accuracy 为 0.1，最多 250 轮。300 K 是轨道占据的电子温度，不能代替热力学采样。出现分数占据时需核查近简并与自旋。",
            "记录总能（Eh）与梯度（Eh/Bohr），原子力 F = −∇E。检查最大原子力及对应位置，力小也不能证明是极小值。",
            *steps,
            "只在同组成、电荷、电子态、介质和计算设置下比较构型相对能。用同一批几何核对高一级方法的排序和能差，不跨方法相减绝对总能。",
        ],
        ["GFN2-xTB", "semiempirical tight binding", *keywords],
        engines=["xtb"],
        task="xtb-sp",
        blocks=[*xtb_issues(c), *blocks],
        notes=advice,
    )


def frequency_issues(c: Context):
    """Current finite-displacement model limits, independent of historical plans."""
    from molweave.compute import XTB_MASSES_AMU

    issues = harmonic_model_issues(c)
    if not 2 <= c.size <= 32:
        issues.append("双步长谐振频率核验仅支持 2–32 原子，不能套用单点或松弛的规模上限。")
    if c.elements - VALENCE.keys() or c.elements - XTB_MASSES_AMU.keys():
        issues.append("此元素超出 GFN2-xTB 的本地标准原子量表，请核实元素与质量来源。")
    return issues


def harmonic_model_issues(c: Context):
    """Scope common to ordinary unlabeled, finite-molecule harmonic models."""
    issues = []
    if c.has(PHONONS + "|" + BULK_MODEL, all_text=True):
        issues.append(
            "有限分子的谐振模式不能代替体相或周期声子。请另定义有限模型或采用适合目标相态的方法。"
        )
    if c.has(r"非谐|泛频|组合带|anharmonic|overtone|combination.band|vpt2"):
        issues.append("当前仅处理局部谐振，非谐修正及泛频需要另选方法并检验共振。")
    if c.has(ISOTOPE, all_text=True) or any(_labelled_system(s) for s in c.systems):
        issues.append("仅采用天然元素标准原子量，不处理同位素标记或自定义质量。")
    return issues


def _labelled_system(s):
    """Do not silently reinterpret an isotope-labelled source as natural abundance."""
    for row in (s["source_system"], s["structure"], *s["atoms"]):
        if any(key in row for key in ("isotope", "isotopes", "mass", "masses", "masses_amu")):
            return True
    text = s["source_system"].get("text", "")
    if s["format"] == "smiles":
        return bool(re.search(r"\[\d+[A-Za-z]", text))
    if s["format"] == "xyz":
        rows = text.strip("\r\n").splitlines()
        return len(rows) > 1 and bool(re.search(ISOTOPE, rows[1], re.ASCII | re.IGNORECASE))
    return False
