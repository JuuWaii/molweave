"""Finite ion clusters, oligomers and the controls needed to compare them."""

import math
import re
from collections import Counter
from dataclasses import replace

from .context import MAIN, Context, groups_ok, position
from .molecular import dft, interaction, molecular_checks, pbe0
from .tight_binding import ALKALI, LITHIUM, POLYETHER, xtb_plan

SOLVATION = r"水合|溶剂化|水化|溶剂壳|配位|离子对|螯合|hydration|solvat|coordination|chelat|ion.pair"
ION_NAMES = {
    "Li": LITHIUM,
    "Na": r"钠离子|sodium|\bNa[+⁺]",
    "K": r"钾离子|potassium|\bK[+⁺]",
    "Mg": r"镁离子|magnesium|\bMg(?:2\+|²⁺)",
    "Ca": r"钙离子|calcium|\bCa(?:2\+|²⁺)",
}
# Require named constituents, without assigning oxidation states or inventing
# counterions. Restrict these patterns to explicit ionic species, e.g. not the
# neutral covalent 'chloride' in an organic name.
OTHER_IONS = (
    (r"氟离子|fluoride ion|\bF[-−⁻](?!\w)", {"F"}),
    (r"氯离子|氯化物离子|chloride ion|\bCl[-−⁻](?!\w)", {"Cl"}),
    (r"溴离子|bromide ion|\bBr[-−⁻](?!\w)", {"Br"}),
    (r"碘离子|iodide ion|\bI[-−⁻](?!\w)", {"I"}),
    (r"铵根|铵离子|ammonium ion|\bNH[4₄][+⁺]", {"H", "N"}),
    (r"硝酸根|nitrate ion|\bNO[3₃][-−⁻]", {"N", "O"}),
    (r"硫酸根|sulfate ion|\bSO[4₄](?:2-|²⁻)", {"S", "O"}),
    (r"六氟磷酸根|\bPF[6₆][-−⁻]", {"P", "F"}),
    (r"四氟硼酸根|\bBF[4₄][-−⁻]", {"B", "F"}),
)
SALT = re.compile(r"\b(Li|Na|K)(PF6|BF4|TFSI|FSI|Cl)\b", re.ASCII)
ANION_ELEMENTS = {
    "PF6": {"P", "F"},
    "BF4": {"B", "F"},
    "TFSI": {"C", "F", "N", "O", "S"},
    "FSI": {"F", "N", "O", "S"},
    "Cl": {"Cl"},
}
METAL_ION = (
    r"(?:铜|铁|钴|镍|锰|锌|铬|钌|钯|铂|银|亚铁|亚铜)离子|"
    r"\b(?:copper|iron|cobalt|nickel|manganese|zinc|silver|ferrous|ferric) ions?\b|"
    r"\b(?-i:Fe|Cu|Co|Ni|Mn|Zn|Cr|Ru|Pd|Pt|Ag)(?:\s*\([IVX]+\)|[1-6]?\+|[¹²³⁴⁵⁶]?⁺)"
)
HYDRATION = r"水合|水化|hydrat(?:ion|ed)|aqua complex"
WATER_ION_CHARGE = {"Li": 1, "Na": 1, "K": 1, "Mg": 2, "Ca": 2, "F": -1, "Cl": -1, "Br": -1, "I": -1}
CHAIN = "保持端基与立构序列可比，分别增加链长与构象样本。比较内部重复单元的扭转分布、局域受力及同链长异构体能差，不能用不同链长的总能差判定稳定性。"


def ion_target(c: Context):
    if c.elements & ALKALI or any(c.has(p, all_text=True) for p in ION_NAMES.values()):
        return True
    if not c.pre_v04 and (
        any(c.has(pattern, all_text=True) for pattern, _ in OTHER_IONS)
        or c.has(r"离子液体|ionic liquid", all_text=True)
        or SALT.search(c.text)
    ):
        return True
    charged = any(s["charge"] for s in c.systems) or c.has(
        r"离子|\b(?:ion|ionic|cation|anion)\b", all_text=True
    )
    return charged and c.has(SOLVATION)


def ion_mismatch(c: Context):
    """Catch explicit composition conflicts, never infer missing input values."""
    problems = []
    for element, pattern in ION_NAMES.items():
        if c.has(pattern, all_text=True) and element not in c.elements:
            label = "锂离子 Li" if element == "Li" else element
            problems.append(f"请补充 {label} 的坐标并明确整个模型的电荷。")
    if c.pre_v04:
        return problems
    for pattern, required in OTHER_IONS:
        if (missing := required - c.elements) and c.has(pattern, all_text=True):
            problems.append("所述离子缺少 " + "、".join(sorted(missing)) + " 坐标，请核对完整模型。")
    for metal, anion in SALT.findall(c.text):
        if missing := ({metal} | ANION_ELEMENTS[anion]) - c.elements:
            problems.append(
                f"所述 {metal}{anion} 缺少 "
                + "、".join(sorted(missing))
                + " 坐标。请补足离子对，或明确只研究所给子体系。"
            )
    if len(c.systems) != 1 or not c.has(HYDRATION, all_text=True):
        return problems
    system = c.systems[0]
    counts = Counter(a["element"] for a in system["atoms"])
    if c.has("四水合锂", all_text=True) and (counts["O"] < 4 or counts["H"] < 8):
        problems.append("四水合锂初猜需含至少四个完整水分子，请核对组成。")
    # Only the restricted monatomic ion + n neutral waters case has a
    # predefined charge here. No charge assertion for salts or mixed ligands.
    ions = c.elements - {"H", "O"}
    if len(ions) == 1 and counts["H"] == 2 * counts["O"] and counts["O"]:
        ion = next(iter(ions))
        charge = WATER_ION_CHARGE.get(ion)
        if charge and counts[ion] == 1 and system["charge"] != charge:
            problems.append(
                f"若为一个 {ion} 离子与中性水分子的显式水合簇，总电荷须为 {charge:+d}。请核对质子化及反离子。"
            )
    return problems


def neighbors(c, centers, donors):
    """Nearest input distances only. Do not assign bonds, oxidation states or CN."""
    if len(c.systems) != 1 or c.size > 256:
        return []
    atoms = list(enumerate(c.systems[0]["atoms"], 1))
    sites = [(i, a) for i, a in atoms if a["element"] in centers]
    notes = []
    for i, a in sites[:3]:
        close = sorted(
            (math.dist(position(a), position(b)), j, b["element"])
            for j, b in atoms
            if j != i and b["element"] in donors
        )
        if close:
            listing = "、".join(f"{e}{j} {d:.2f}" for d, j, e in close[:6])
            notes.append(
                f"输入几何中 {a['element']}{i} 的邻近候选距离（Å，最多六个）为 {listing}。距离不等于成键或配位数。"
            )
    if len(sites) > 3:
        notes.append("仅列前三个中心的几何提示，其余中心也需单独检查。")
    return notes


def reference(c, target, words, steps, *, ionic=False):
    # This specific Pople-basis single point also covers alkali/alkaline earth
    # ions. Never widen the element list of the MP2/aug-cc-pVDZ or PySCF paths.
    check = replace(c, blockers=c.blockers.copy(), notes=c.notes.copy())
    molecular_checks(check, elements=MAIN | ALKALI)
    return dft(
        check,
        "cluster-wb97xd" if ionic else "screen-wb97xd",
        "同构型复核 · 含色散 DFT 单点",
        target,
        "用同一批已核实的几何重新排序，区分近似方法偏差与几何差异。",
        [
            "逐份固定原子坐标，核对电荷、介质与电子态，在 Tight SCF、UltraFine 网格下检查自洽收敛。",
            *steps,
            "在每种方法内以同一个构型为零点，比较相对能和排序。若排序反转，增加构象并扩大至弥散三 ζ 基组，核查线性相关和数值收敛。",
            "若需结合能，另算电荷守恒的独立参照，分开冻结相互作用、形变与 BSSE。溶液自由能还需热、熵、溶剂化与标准态修正。",
        ],
        words,
        task="sp",
        reason="离子会诱导近邻密度极化，需检验紧凑轨道模型对不同配位构型的相对偏差。" if ionic else "",
        tradeoffs=[
            "单点不产生优化结构和频率。双分裂基组仍有重叠误差。勿把不同介质下的差别归因于方法。"
        ],
    )


def ionic(c: Context):
    ether = c.has(POLYETHER, all_text=True)
    if not c.pre_v04:
        ether = ether or c.has(r"冠醚|冠[- ]?\d|crown[- ]?(?:ether|\d)", all_text=True)
    lithium = "Li" in c.elements or c.has(LITHIUM, all_text=True)
    words = ["ion solvation", "coordination chemistry"]
    if ether:
        words.append("polyether")
    if lithium:
        words.append("lithium ion")
    target = "聚醚与锂离子的局域配位" if ether and lithium else "离子配位与溶剂壳层"
    if ether and not {"C", "O"} <= c.elements:
        c.blockers.append("请核对醚氧配体及完整端基，当前坐标未覆盖所述醚类组成。")
    c.blockers.extend(ion_mismatch(c))
    if len(c.systems) == 1:
        s = c.systems[0]
        if (
            c.has(r"二甘醇二甲醚|二乙二醇二甲醚|diglyme", all_text=True)
            and Counter(a["element"] for a in s["atoms"]) == Counter(Li=1, C=6, H=14, O=3)
            and s["charge"] != 1
        ):
            c.blockers.append(
                "一分子中性二甘醇二甲醚与一个 Li⁺ 且无反离子的模型需总电荷 +1。请核实物种。"
            )
    comparisons = [
        "同一组成下分别比较单齿、螯合和桥联候选，标记醚氧、溶剂氧和阴离子来源，记录金属–氧距离及链内扭转。"
        if ether
        else "在等溶剂数、同电荷的模型内比较不同第一壳层排列。若包含反离子，区分接触离子对与溶剂分离离子对。",
        "改变溶剂数时，逐步结合能用 E(簇ₙ₊₁) − E(簇ₙ) − E(溶剂) 核算。另检验第二壳层、外层介质与气相参照。",
    ]
    notes = neighbors(c, ALKALI, {"O"} if ether else {"O", "N", "S", "F", "Cl"})
    notes.append(
        "总电荷包括配体和反离子。显式簇有边界效应，不代表体相。未自动添加任何溶剂、配体或参照。"
    )
    return [
        xtb_plan(c, target, words, steps=comparisons, notes=notes),
        reference(c, target, words, comparisons, ionic=True),
        c.plan(
            "ion-shell-md",
            "显式环境 · 配位分布与交换",
            target,
            "验证静态低能构型在给定温度和组成下是否常见，并比较配位驻留时间。",
            "显式极化力场 MD / 短程从头算 MD 对照",
            "力场无轨道基组，量化对照用 PBE-D3 / 收敛的平面波与 PBE 赝势",
            "高",
            "诱导偶极能响应离子附近的强局部电场。利用量化快照的受力与配位分布检验极化、排斥及电荷参数。",
            ["固定拓扑不能检验成键反应。短轨迹可能遗漏交换，单离子溶剂化自由能还依赖电势零点约定。"],
            [
                "固定温度、盐种和浓度，构造电中性体系。记录醚氧与盐的摩尔比、链长、端基和水含量。"
                if ether
                else "固定温度、盐种、浓度及含水量，构造电中性体系，比较不同盒长及独立起点。",
                "按配位原子类型分别求 g(r)，以第一谷为截断，积分 4πρ∫r²g(r)dr 并与逐帧直接计数核对。改变截断报告敏感性。",
                "分别定义连续驻留和允许短暂脱离的间歇相关，核查时间分辨率、独立交换次数和分块误差。轨迹不足时只报静态分布。",
                "扩大周期盒和采样长度。用相同密度下从头算快照复核，改变赝势截断和采样，避免以单一壳层配位数推断电导率。",
            ],
            [*words, "molecular dynamics", "radial distribution function"],
            blocks=[
                "需明确反离子、浓度、边界、极化参数和动力学引擎。该路线仅规划，普通 XYZ 帧统计不提供配位寿命。"
            ],
        ),
    ]


def finite(c, alternatives, *, polymer=False):
    words = ["conformational analysis"]
    target = "有限分子与构象能量初筛"
    steps = []
    if polymer:
        target = "封端链段与高分子构象"
        words.append("polymer")
        steps.append(CHAIN)
    first = xtb_plan(c, target, words, steps=steps)
    if polymer or c.size > 80:
        return [first, *alternatives]
    second = reference(c, target, words, steps)
    if c.size <= 24 and not c.solvent and not c.anion and c.elements <= MAIN:
        check = replace(c, blockers=c.blockers.copy(), notes=c.notes.copy())
        molecular_checks(check)
        return [first, second, pbe0(check, words)]
    return [first, second, alternatives[-1]]


def _contacts(c):
    main = [s for s in c.systems if s["role"] != "fragment"]
    if len(main) != 1 or c.size > 256 or not groups_ok(main[0]):
        return []
    s = main[0]
    groups = s["fragments"]
    pairs = []
    positions = [position(a) for a in s["atoms"]]
    for j, group in enumerate(groups):
        for i, other in enumerate(groups[:j]):
            distance = min(math.dist(positions[a - 1], positions[b - 1]) for a in other for b in group)
            pairs.append((distance, i + 1, j + 1))
    contact = "、".join(f"{i}–{j} 组 {distance:.2f}" for distance, i, j in sorted(pairs)[:6])
    return [
        f"输入中 {len(groups)} 个片段，共 {len(pairs)} 对。最近的片段间核距（Å，最多六对）为 {contact}。需检查分组是否切断共价键。"
    ]


def cluster(c, *, xtb_first):
    target = "多片段相互作用与非加和性"
    words = ["noncovalent interaction", "molecular cluster", "many-body interaction"]
    steps = [
        "保持各片段在复合物中的几何，明确片段电荷与自旋并核对守恒。区分总相互作用、逐对贡献与更高阶项。",
        "按相同能量定义比较不同取向和尺寸。增加片段时报告逐步结合能和边界收敛，勿将整个簇的能量按片段数简单平分。",
    ]
    notes = _contacts(c)
    screen = xtb_plan(c, target, words, steps=steps, notes=notes)
    check = replace(c, blockers=c.blockers.copy(), notes=[*c.notes, *notes])
    molecular_checks(check)
    options = {p["id"]: p for p in interaction(check)}
    cp = options.get("mp2-cp")
    pbe0 = options.get("pbe0-svp")
    opt = options.get("binding-wb97xd")
    groups = max(len(s["fragments"]) for s in c.systems)
    if groups >= 3:
        for p in (cp, pbe0):
            if not p:
                continue
            p["keywords"].append("many-body interaction")
            p["steps"] = [step.replace("E(AB)", "E(全簇)") for step in p["steps"]]
            p["steps"].append("全簇与 N 个片段的反平衡计算只校正基组借用，不能自动分离三体贡献。")
            if groups == 3:
                p["steps"].append(
                    "按分组顺序定义 A、B、C。所有能量使用同一冻结几何与完整 ABC 基组，三体非加和项 ΔE₃ = E(ABC) − E(AB) − E(AC) − E(BC) + E(A) + E(B) + E(C)。"
                )
            else:
                p["steps"].append(
                    "在统一全簇基组上逐级扣除低阶贡献，检查截断阶数。全簇相互作用减去成对项后仍包含全部三阶及更高阶贡献。"
                )
        if cp and cp["ready"] and groups == 3:
            cp["three_body_manual"] = True
            cp["steps"].append(
                "另附六份三体项手动输入。检查各实片段电荷、多重度和 -Bq 虚基中心后独立运行。结合主输入 complex 的未校正全簇 MP2 总能核算，不能混用自身基组单体或 SCF 能。"
            )
        if opt:
            opt["steps"].extend(steps)
    if xtb_first:
        return [screen, *(p for p in (cp, pbe0, opt) if p)][:3]
    if cp and cp["ready"]:
        return [p for p in (cp, pbe0 if pbe0 and pbe0["ready"] else opt, screen) if p]
    if pbe0 and pbe0["ready"]:
        return [pbe0, screen, cp or opt]
    return [screen, *(p for p in (opt, cp, pbe0) if p)][:3]
