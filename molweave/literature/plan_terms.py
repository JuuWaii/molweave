"""Local, single-plan reading suggestions. No remote calls, evidence lookup or free text transfer."""

from __future__ import annotations

import json
import re
from hashlib import sha256

from ..chemistry.context import groups_ok, is_water, members
from ..chemistry.surface import PUBLIC_ZH, public_topics
from ..chemistry.tight_binding import PHONONS
from ._terms_data import GROUPS
from .query import _validate_terms

# Values, including aliases, are literals. No token from an arbitrary method,
# keyword, question, user-supplied name or chemical formula becomes a search term.
_METHODS = {
    "HF": ("Hartree-Fock",),
    "MP2": ("MP2",),
    "B3LYP": ("B3LYP",),
    "wB97XD": ("ωB97X-D",),
    "PBE1PBE": ("PBE0",),
    "PBE0": ("PBE0",),
    "PBE": ("PBE",),
    "PBE-D3": ("PBE-D3",),
    "HSE06": ("HSE06",),
    "GFN2-xTB": ("GFN2-xTB",),
    "ETKDGv3 + MMFF94s": ("ETKDGv3", "MMFF94s"),
    "Quantum ESPRESSO · PBE": ("Quantum ESPRESSO", "PBE"),
    "Quantum ESPRESSO · PBE + D3": ("Quantum ESPRESSO", "PBE-D3"),
    "GW / BSE": ("GW", "Bethe-Salpeter equation"),
    "缺陷热力学与费米–狄拉克统计": ("defect thermodynamics", "Fermi-Dirac statistics"),
    "SA-CASSCF / NEVPT2": ("SA-CASSCF", "NEVPT2"),
    "PBE 与 PBE0 + D3(BJ)": ("PBE", "PBE0", "D3(BJ)"),
    "等权 Kabsch 对齐与 RMSD": ("Kabsch", "RMSD"),
    "几何统计": ("radius of gyration",),
    "全原子 MD": ("all-atom molecular dynamics",),
    "MD": ("molecular dynamics",),
    "显式极化力场 MD / 短程从头算 MD 对照": ("polarizable force field", "molecular dynamics"),
    "粗粒化 MD": ("coarse-grained molecular dynamics",),
    "静电嵌入 QM/MM": ("QM/MM", "electrostatic embedding"),
    "GCMC": ("grand canonical Monte Carlo",),
}
_BASES = {
    key: (key,)
    for key in ("6-31G(d,p)", "6-31++G(d,p)", "6-311++G(d,p)", "def2-SVP", "STO-3G", "aug-cc-pVDZ")
}
_BASES.update(
    {
        "DZVP-MOLOPT-SR-GTH / GTH-PBE": ("DZVP-MOLOPT-SR-GTH", "GTH-PBE"),
        "平面波 / PBE PAW 或范数守恒 UPF": ("plane wave",),
        "平面波 / 含所需半芯态的 PAW 数据集": ("plane wave", "PAW"),
        "GPW / MOLOPT 极化轨道 + 匹配 GTH-PBE": ("MOLOPT", "GTH-PBE"),
        "平面波与匹配的赝势": ("plane wave",),
        "QM 区 ωB97X-D / 6-31++G(d,p)，环境为经典力场": ("ωB97X-D", "6-31++G(d,p)"),
        "def2-TZVP / 重元素匹配 def2-ECP": ("def2-TZVP",),
    }
)
# The question may prioritise one supported observable, but never supplies
# words. Limit matches to this route's own keywords and explicit capabilities.
_GOALS = {
    "counterpoise correction": r"反平衡|基组重叠|counter[- ]?poise|\b(?:cp|bsse)\b",
    "electron density difference": r"差分密度|差分电子密度|密度差|density difference|difference density",
    "interaction energy": r"相互作用能|结合能|interaction energ|binding energ",
    "hydrogen bond": r"氢键|hydrogen bond|h[- ]bond",
    "noncovalent interaction": r"非共价|non[- ]?covalent",
    "adsorption": r"吸附|adsorption",
    "Raman spectroscopy": r"拉曼|raman",
    "infrared spectroscopy": r"红外|infrared|\bir\b|ftir",
    "vibrational frequencies": r"频率|振动|vibrat|frequenc",
    "charge distribution": r"电荷分布|原子电荷|布居|charge distribution|atomic charges",
    "dipole moment": r"偶极|dipole",
    "electronic structure": r"电子性质|电子结构|electronic structure",
    "geometry optimization": r"几何优化|结构优化|geometry optimi",
    "conformational analysis": r"构象|构型|conform",
    "thermochemistry": r"热化学|热力学|thermochem",
    "coordination chemistry": r"配位|coordination",
    "ion solvation": r"溶剂化|solvation",
    "implicit solvation": r"隐式|implicit",
    "single point energy": r"单点|single[- ]point",
    "atomic forces": r"原子力|受力|atomic forces?",
    "k-point sampling": r"k\s*点|布里渊|k[ -]?points?|brillouin",
    "grid convergence": r"网格|截断能|cutoff|grid convergence",
    "bulk modulus": r"体积模量|bulk modulus",
    "phonons": PHONONS,
    "band structure": r"能带|电子带隙|band structure|band gap",
    "density of states": r"电子态密度|electronic density of states|\b(?:p?dos)\b",
    "periodic DFT": r"周期|晶胞|晶格|periodic",
    "transition state": r"过渡态|transition state|\bts\b",
    "reaction barrier": r"势垒|能垒|barrier",
    "intrinsic reaction coordinate": r"反应坐标|\birc\b|reaction coordinate",
    "radial distribution function": r"径向分布|radial distribution|\brdf\b",
    "diffusion": r"扩散|diffusion",
    "fluorescence": r"荧光|fluorescence",
    "excited state": r"激发态|excited state",
    "QTAIM": r"\bqtaim\b|分子中的原子",
    "natural bond orbital": r"\bnbo\b|自然键轨道|natural bond orbital",
    "UV-Vis": r"紫外|\buv(?:[ -]?vis)?\b",
    "pKa": r"\bpka\b|酸解离",
    "electron transfer": r"电子转移|electron transfer",
    "redox potential": r"氧化还原|还原电位|氧化电位|redox",
    "chemical shift": r"化学位移|chemical shift",
    "spin state": r"自旋态|spin state",
    "ionic conductivity": r"离子电导|ionic conductivity",
}
# These are also exact keyword matches, not expansions based on title similarity.
_MORE = (
    "electron density",
    "reduced density gradient",
    "NMR",
    "exciton",
    "charge transfer",
    "reorganization energy",
    "solvation free energy",
    "transition state theory",
    "kinetic isotope effect",
    "reaction kinetics",
    "glass transition",
    "contact angle",
    "radius of gyration",
    "oxygen vacancy",
    "defect formation energy",
    "doping",
    "ion transport",
    "nudged elastic band",
    "carrier concentration",
)
_TOPICS = (
    "lithium ion",
    "polyether",
    "conjugated polymer",
    "polymer",
    "molecular cluster",
    "transition metal",
    "radical",
    "zinc oxide",
)
_ZH = {en: zh for group in GROUPS.values() for zh, en, *_ in group}
_ZH.update(
    {
        "counterpoise correction": "反平衡校正",
        "BSSE": "基组重叠误差",
        "electron density difference": "差分电子密度",
        "vibrational frequencies": "振动频率",
        "atomic forces": "原子力",
        "k-point sampling": "k 点采样",
        "grid convergence": "网格收敛",
        "bulk modulus": "体积模量",
        "band structure": "能带结构",
        "phonons": "声子",
        "density of states": "态密度",
        "periodic DFT": "周期密度泛函理论",
        "implicit solvation": "隐式溶剂",
        "silicon": "硅",
        "NMR": "核磁共振",
        "UV-Vis": "紫外可见光谱",
        "natural bond orbital": "自然键轨道",
        "QTAIM": "分子中的原子理论",
        "reduced density gradient": "约化密度梯度",
        "nudged elastic band": "微动弹性带",
        "carrier concentration": "载流子浓度",
        "electron density": "电子密度",
        "pKa": "酸解离常数",
        "radical": "自由基",
        "reaction kinetics": "反应动力学",
    }
)


def _methods(plan):
    method, task = plan["method"], plan["task"]
    words = list(_METHODS.get(method, ()))
    why = "用本方案的理论方法或算法名称定位原文中的计算细节。"
    if task == "periodic":
        words.insert(0, "CP2K")
        why = (
            "同时限定程序、泛函和 D3 色散校正。核对所用色散参数。"
            if method == "PBE-D3"
            else "同时限定程序和泛函。核对论文是否另加色散校正。"
        )
    elif method == "PBE1PBE":
        why = "PBE1PBE 是 PBE0 在 Gaussian 输入中的写法。查论文优先用 PBE0。"
    elif method == "wB97XD":
        why = "输入采用 wB97XD，论文常写作 ωB97X-D。未命中时可手动换用输入写法。"
    elif method == "GFN2-xTB":
        if task == "xtb-alpb":
            words.append("ALPB")
            why = "核对 GFN2-xTB 与 ALPB 隐式溶剂的配对。气相单点不能代替溶剂对照。"
        else:
            why = "锁定 GFN2-xTB 参数化。本方案只做气相固定几何单点。"
    elif method == "HF":
        why = "查 Hartree-Fock 原词，并用基组限定教学对照。要另查电子相关和色散效应。"
    elif method == "MP2":
        why = "用 MP2 核对二阶微扰相关能，另查片段的基组重叠误差和弥散函数。"
    elif task == "conformers":
        why = "前者用于构象生成，后者是构象筛查力场。"
    for keyword in ("TD-DFT", "GIAO", "SMD", "IEFPCM"):
        if keyword in plan["keywords"]:
            words.append(keyword)
    return words, why


def _topics(project, plan):
    topics = [w for w in _TOPICS if w in plan["keywords"]]
    why = "这些主题来自本方案的公开分类。请对照实际体系，检索相近材料时可去掉主题限制。"
    if len(project["systems"]) == len(project.get("structures", [])) == 1:
        s = project["structures"][0]
        if (
            not s.get("periodic")
            and s.get("fragments")
            and groups_ok(s)
            and all(is_water(members(s, g)) for g in s["fragments"])
        ):
            return ["water dimer" if len(s["fragments"]) == 2 else "water cluster"], (
                "按原分片及 O–H 几何给出水簇主题，需核对是否有质子转移。"
            )
        if s.get("periodic") and {a["element"] for a in s["atoms"]} == {"Si"}:
            return ["silicon"], "按周期结构中的元素选词。硅这一主题不指定晶型、掺杂或实验条件。"
    return topics[:2], why


def _goals(plan, question):
    task = plan["task"]
    options = [w for w in plan["keywords"] if w in _GOALS or w in _MORE]
    if task in {"cp", "pyscf-cp", "pyscf-li-cp", "pyscf-neutral-cp"}:
        options = ["counterpoise correction", "BSSE", "interaction energy", *options]
        if task not in {"cp", "pyscf-neutral-cp"} or plan["id"] == "hf-sto3g":
            options.append("electron density difference")
    elif task == "xtb-alpb":
        options = ["implicit solvation"]
    elif task == "xtb-sp":
        options = ["atomic forces", "single point energy", *(w for w in options if w != "periodic DFT")]
    elif task == "periodic" or plan["id"] == "pw-pbe":
        if task == "periodic":
            options.insert(0, "atomic forces")
        options += ["k-point sampling", "grid convergence"]
        # A literature target may still require a separate calculation.
        options.extend(
            key
            for key in ("phonons", "band structure", "density of states", "bulk modulus")
            if re.search(_GOALS[key], question, re.IGNORECASE | re.ASCII)
        )
    elif task == "pyscf-sp" or plan["id"] == "hf-sto3g":
        options.insert(0, "single point energy")
    elif task == "raman":
        options.insert(0, "Raman spectroscopy")
    elif task == "opt":
        options += ["geometry optimization", "vibrational frequencies"]
    options = list(dict.fromkeys(options))
    matched = [
        w for w in options if w in _GOALS and re.search(_GOALS[w], question, re.IGNORECASE | re.ASCII)
    ]
    # Prefer specific targets over generic workflow terms, then preserve route order.
    broad = {"periodic DFT": 2, "electronic structure": 1, "single point energy": 1}
    matched.sort(key=lambda t: broad.get(t, 0))
    goals = list(dict.fromkeys([*matched, *options]))[:3]
    if "BSSE" in options:
        return list(dict.fromkeys([*goals, "counterpoise correction", "BSSE"]))
    return goals


def _paired(terms):
    return [v for word in terms for v in (word, _ZH.get(word)) if v]


def guide(project, plan):
    """Accept only regenerated plans. A digest distinguishes otherwise similar questions."""
    groups, focuses, notes = [], [], []

    def group(kind, label, terms, reason):
        if terms:
            groups.append({"kind": kind, "label": label, "terms": terms, "reason": reason})

    def focus(key, label, terms, reason):
        terms = list(dict.fromkeys(terms))
        if not 1 <= len(terms) <= 5 or any(f["terms"] == terms for f in focuses):
            return
        try:
            # Apply even the raw-structure collision rule before offering a draft.
            terms = _validate_terms(terms, project, ["crossref"])
        except ValueError:
            return
        focuses.append({"id": key, "label": label, "terms": terms, "reason": reason})

    method, why = _methods(plan)
    basis = list(_BASES.get(plan["basis"], ()))
    goals = _goals(plan, project["direction"])
    topics, topic_reason = _topics(project, plan)
    surface = public_topics(plan)
    if surface is not None:
        topics = surface
        goals = ["adsorption"]
        if re.search("羟基化|hydroxylation", project["direction"], re.IGNORECASE):
            goals.append("surface hydroxylation")
        for term in ("infrared spectroscopy", "Raman spectroscopy", "vibrational frequencies"):
            if re.search(_GOALS[term], project["direction"], re.IGNORECASE | re.ASCII):
                goals.append(term)
        goals.extend(["periodic DFT", "k-point sampling"])
        topic_reason = (
            "只从明确给出的材料、晶相、晶面和客体选取公开词，不据此确定坐标、终止面或覆盖度。"
        )
        notes.append("先核对体系和晶面。遇到题名筛选过窄，可手动换用更宽的首词。CO 与 Co 请分别核对。")
    if plan["id"].startswith("clarify-"):
        notes.append("尚未确定可测量目标。请先明确要比较的性质与条件，再选择检索重点。")
    else:
        group("method", "方法与算法", method, why)
        sampling = []
        if plan["task"] == "periodic":
            sampling = ["Monkhorst-Pack", "k-point sampling"]
            basis_reason = "DZVP-MOLOPT-SR-GTH 是轨道基组，GTH-PBE 是赝势。Monkhorst-Pack 用于 k 点采样，需与实空间网格截断分别核对。"
        elif plan["method"] == "PBE0" and plan["task"].startswith("pyscf-"):
            basis_reason = "def2-SVP 是双 ζ 极化基组，不含弥散函数。再核对积分网格和收敛要求，当前方案采用 PySCF 三级网格。"
        else:
            basis_reason = "用于查找相同基组或展开方式。弥散、极化、赝势与数值收敛须读正文核实。"
        group("basis", "基组或数值设置", [*basis, *sampling], basis_reason)
        group(
            "goal",
            "分析目标",
            _paired(goals),
            "从本问与当前路线提取待核的物理量或分析步骤。英文原词与中文通用表达可分别检索。",
        )
        if surface is not None:
            group("topic", "体系主题", [v for t in topics for v in (t, PUBLIC_ZH[t])], topic_reason)
            focus(
                "topic",
                "体系与吸附",
                [*topics, "adsorption"],
                "先按基底与吸附物找相近的研究，再逐篇核对理论级别。",
            )
            focus(
                "zh",
                "中文主题词",
                [*(PUBLIC_ZH[t] for t in topics), "吸附"],
                "核对中文题名和关键词，若期刊只提供英文题录请改试英文。",
            )
        else:
            group("topic", "体系主题", _paired(topics), topic_reason)
        if goals:
            focus(
                "goal",
                "方法与目标" if method else "分析目标",
                [*method, goals[0]],
                "优先查找涉及这一分析步骤的工作，需从正文核对条件。",
            )
        if "BSSE" in goals and method:
            focus(
                "correction",
                "反平衡与 BSSE",
                [*method, "counterpoise correction", "BSSE"],
                "查找如何用全体系基函数计算冻结片段，核对基组重叠误差的定义。",
            )
        if method:
            focus(
                "method",
                "同方法与基组" if basis else "方法原词",
                [*method, *basis],
                "缩小到相近的计算设置。若过窄，可去掉基组或程序名再预览。"
                if basis
                else "用方法或算法原词查找应用实例，核对实现版本及适用范围。",
            )
        if sampling:
            focus(
                "sampling",
                "周期采样",
                ["CP2K", *sampling],
                "查找如何选择倒空间采样密度。还需用当前晶胞单独确认收敛。",
            )
        if surface is None and topics and goals:
            focus(
                "topic",
                "体系与目标",
                [*topics, goals[0]],
                "保留体系和研究目标，放宽方法限制以比较其他路线。",
            )
        chinese = [_ZH[t] for t in (*topics, *goals[:1]) if t in _ZH]
        if surface is None and chinese:
            focus(
                "zh", "中文主题词", chinese, "用于中文题名或关键词。仅收英文元数据的期刊可改试英文词。"
            )
        if plan["method"] == "GFN2-xTB":
            notes.append("采用内置参数化轨道，无需另选高斯基组。请核对参数版本、电子态及环境。")
        elif plan["id"] == "ion-shell-md":
            notes.append("此处只列显式力场部分的关键词。短程量化对照还须另查平面波截断和赝势。")
        elif "无轨道基组" in plan["basis"]:
            notes.append("本步骤不使用轨道基组。请另核对模型参数或采样条件。")
        if plan["task"] == "periodic":
            notes.append(
                "这些词供比较不同位点的研究。固定晶胞单点只给能量和力，须另备清洁表面和孤立参照。"
                if surface is not None
                else "本输入仅给固定晶胞的能量和力。声子、能带及体积模量等目标还需另行计算。"
            )
        if plan["id"] == "binding-wb97xd":
            notes.append("本方案关注接触构型和振动变化。若要做反平衡校正，请另选有片段参照的路线。")
        if plan["id"] == "hf-sto3g":
            notes.append("最小基组仅作教学对照，不能据此判断弱相互作用强度。")
        if plan["task"] == "pyscf-cp" and "charge distribution" in goals:
            notes.append("电荷分布是待查的研究目标。此路线给出的密度差不能替代原子布居分析。")
        if plan["task"] in ("pyscf-cp", "pyscf-sp", "pyscf-li-cp", "pyscf-neutral-cp", "cp"):
            notes.append(
                "固定几何电子能不等于结合自由能。查反平衡时还须核对片段参照和全体系基组。"
                if plan["task"] != "pyscf-sp"
                else "整簇单点只作电子能对照，不能替代分片相互作用能或原子布居分析。"
            )
        if not plan["ready"]:
            notes.append("当前仅供规划，不能直接准备计算。请另核对方案缺项。")
        if not focuses:
            notes.append("没有可直接带入的公开组合，请按实际目标手动填写短词。")
    notes.append("这些词来自本机，尚未检索。命中后仍需核对原文方法、期刊收录和分区。")
    view = {"plan_id": plan["id"], "groups": groups, "focuses": focuses, "notes": notes}
    raw = json.dumps([project["direction"], view], sort_keys=True, ensure_ascii=False)
    return {**view, "guide_id": sha256(raw.encode()).hexdigest()}
