"""Independent Li+ | neutral ligand set, fixed geometry. Never infer a fragment state."""

import math
import re
import unicodedata
from itertools import combinations

from . import lithium
from .complexes import neighbors
from .context import position

PLAN = "li-cp-pbe0-svp"
TIMEOUT = 600

# Additional screening bands, in Å. Distances up to the looser contact
# thresholds lying outside these bands are ambiguous and rejected.
_BANDS = {
    ("H", "O"): (0.80, 1.15),
    ("C", "H"): (0.90, 1.22),
    ("C", "O"): (1.30, 1.62),
    ("C", "C"): (1.34, 1.75),
}
_MIN = {("H", "H"): 1.10, ("H", "Li"): 1.60, ("C", "Li"): 1.90}
_GOAL = re.compile(
    r"相互作用|反平衡|重叠误差|基组叠加|差分(?:电子|电荷)?密度|(?:电子|电荷)?密度差|"
    r"interaction|counter[- ]?poise|basis set superposition|density difference|difference (?:electron )?density|"
    r"\b(?:cp|bsse)\b",
    re.IGNORECASE | re.ASCII,
)


def requested(direction: str) -> bool:
    return bool(_GOAL.search(unicodedata.normalize("NFKC", direction)))


# Restrict only this opt-in task. A mixed request must not silently lose
# the user's explicit functional, basis, dispersion or physical environment.
_OTHER_LEVEL = re.compile(
    r"\b(?:[ru]?hf|rohf|uks|(?:s?cs-?)?mp[2-5]|r?ccsd\w*|cc[23]|casscf|caspt2|nevpt2|"
    r"m(?:05|06|08|11|12|15|N1[25])\w*|(?:cam-?)?b[23]?lyp|b3\w*|bhhlyp|b97\w*|"
    r"wb97\w*|pbesol|tpss\w*|revpbe\w*|r?2?scan\w*|b2plyp|bhlyp|"
    r"bp86|hse\d*|lda|svwn\w*|dftb\w*|(?:pbe0|pbe1pbe)[-+ ]?(?:d[234]|vv10|ts)\w*|"
    r"d[234](?:bj)?|dft-?d\w*|ri-?jk|rijcosx|dlpno|td.?dft|"
    r"(?:3|4|6)[- ]?(?:21|31|311)\+{0,2}g\w*|sto-?\d+g|(?:aug-?|d-?aug-?)?cc-?p\w*z\w*|"
    r"(?:ma-|jun-)?def2[- ]?(?!svp\b)\w+|def2[- ]?svp(?:[-/]jk|[-/]c\b)|"
    r"[dtq]z[pvd]+(?:all)?|lanl\w*|sdd|ecp|pcseg\w*|ano(?:-rcc)?|gth\w*|pseudopotential)\b|"
    r"\bpbe(?!0\b|1pbe\b)\w*|\b(?:ma|aug)-def2|\bdef2[- ]?svp(?:\(d\)|[+*])|"
    r"平面波|赝势|双杂化|双混合|密度拟合|长程校正|三[重倍](?:ζ|zeta)|"
    r"\b(?:density fitting|plane[- ]wave|double hybrid|triple[- ]zeta)",
    re.IGNORECASE | re.ASCII,
)


def _purpose(c):
    lithium._environment(c)
    if c.has(
        r"固相|固体|固溶|薄膜|聚集态|凝聚相|熔融|熔体|气液|气固|液固|"
        r"\b(?:solids?|crystalline|lattice|condensed|bulk|film|melt|molten|electrode|vacuum slab)\b|"
        r"(?<!聚)氧化(?!物)|还原|电化学|电离能|电子亲和|水分解|析氧|析氢|"
        r"\b(?:oxid(?:ation|ative|ant|i[sz]\w*)|reduc(?:tion|tive|tant|e\w*|ing)|electrochem\w*|"
        r"ionization|electron affinity|water splitting|oer|her)\b",
        all_text=True,
    ):
        raise ValueError(
            "相别或目标不符。此方案只算气相有限簇的固定几何，不能处理体相、氧化还原或电化学过程。"
        )
    goal = re.sub(r"[‐‑‒–—−]", "-", c.query)
    # A requested level given as functional/basis must match both parts.
    # Leave descriptive slashes such as Li/O and CP/BSSE alone.
    if re.search(
        r"\b(?:pbe0|pbe1pbe)\s*/\s*(?!\s*def2[- ]?svp\b)[a-z0-9]|"
        r"\b(?!(?:(?:rks-)?(?:pbe0|pbe1pbe)|rks|dft)\b)[a-z][a-z0-9-]*\s*/\s*def2[- ]?svp\b",
        goal,
        re.IGNORECASE | re.ASCII,
    ):
        raise ValueError("指定的方法与基组组合不符，请核实是否需要 PBE0/def2-SVP。")
    if _OTHER_LEVEL.search(goal) or re.search(
        r"\b(?:use|using|with)\s+(?:gfn\w*-?)?xtb\b|用\s*(?:gfn\w*-?)?xtb|"
        r"\b(?:gfn\w*-?)?xtb\s*(?:方法|计算|单点)|\b(?:pm[367]|am1)\b",
        goal,
        re.IGNORECASE | re.ASCII,
    ):
        raise ValueError("与指定的理论层级不符。仅支持 RKS PBE0/def2-SVP，不另加色散校正。")
    if c.has(
        r"阴离子|反离子|负离子|锂盐|盐类|离子对|碳酸酯|醇盐|羧酸|氢氧化|氧化锂|"
        r"锂原子|中性锂|金属锂|零价锂|锂金属|锂负离子|单重态氧|三重态氧|氧气|氢气|分子氧|"
        r"(?<![a-z])li(?:\s*\(\s*(?:0|-|ii+)\s*\)|\s*(?:\d+\+|\+(?!1\b)\d+|[-−](?!(?:o|ion|water|ether|glyme|diglyme|h2o|ligand)\b))|0\b)|"
        r"anion|counter.?ion|\bsalt\b|ion pair|carbonate|alkoxide|hydroxide|dioxygen|molecular oxygen|"
        r"(?:neutral|metallic|atomic) (?:lithium|li\b)|lithium (?:atom|metal)|\bLiH\b|"
        r"自由能|质子转移|迁移|动力学|反应|解离|配位数|光谱|激发|势垒|能垒|输运|定量电荷|"
        r"逐水|逐个配体|逐步脱水|分解分析|电荷转移量|自旋密度|"
        r"free energ|redox|barrier|reaction|transport|dynamics|dissociat|coordination number|"
        r"proton transfer|spin density|energy decomposition|\b(?:irc|ts|neb|eda|sapt)\b",
        all_text=True,
    ):
        raise ValueError("请核实目标和物种。仅支持 Li⁺ 与中性水或饱和醚整体的气相固定几何相互作用。")
    if c.has(
        r"热力学|结合能|溶剂化|去溶剂|焓变|熵变|电势|电位|电导|扩散|氧化还原|电子转移|"
        r"频率|振动|振型|红外|部分电荷|电荷转移|布居|氧化态|机理|键级|键能|吸附|"
        r"扫描|轨迹|能量分解|(?<!已)(?:松弛|优化|弛豫)(?!后|过|收敛|得到)|"
        r"thermo|enthalp|entropy|binding energ|solvation|transfer|frequency|vibrat|spectr|kinetic|"
        r"optimi[sz](?!ed)|\b(?:md|scan|pmf|nmr|ir|nbo|qtaim|nci)\b"
    ):
        raise ValueError("此方案只做固定几何 PBE0/def2-SVP 与反平衡校正，所述目标需要其他方法。")
    if not requested(c.query) and not c.has(
        r"单点|螯合|配位|水合|电子结构|电子密度|固定几何|single[- ]?point|"
        r"coordination|chelat|hydrat|electron density|\bpbe0\b"
    ):
        raise ValueError("请说明是否研究气相 Li⁺ 与含氧配体的固定几何相互作用能或差分电子密度。")


def _angle(i, j, k, xyz):
    def unit(target):
        length = math.dist(xyz[target], xyz[i])
        return [(x - y) / length for x, y in zip(xyz[target], xyz[i])]

    return sum(a * b for a, b in zip(unit(j), unit(k)))


def _ligands(c, atoms):
    lithium._contacts(atoms)
    elements = [a["element"] for a in atoms]
    if "H" not in elements or len(atoms) < 4:
        raise ValueError("请给出含全部氢的完整水或饱和醚配体。")
    xyz = [position(a) for a in atoms]
    li = elements.index("Li")
    graph = [set() for _ in atoms]
    for i, j in combinations(range(len(atoms)), 2):
        pair = tuple(sorted((elements[i], elements[j])))
        distance = math.dist(xyz[i], xyz[j])
        if distance < _MIN.get(pair, 0) or (pair == ("O", "O") and distance <= 1.70):
            raise ValueError(
                f"请核实 {elements[i]}{i + 1} 与 {elements[j]}{j + 1} 的距离及配体完整性。"
            )
        if pair not in _BANDS or distance > lithium._CONTACT[pair][1]:
            continue
        low, high = _BANDS[pair]
        if not low <= distance <= high:
            raise ValueError(
                f"无法确认 {elements[i]}{i + 1} 与 {elements[j]}{j + 1} 的局部几何，请核实配体。"
            )
        graph[i].add(j)
        graph[j].add(i)
    water = 0
    for i, adjacent in enumerate(graph):
        if i == li:
            continue
        element = elements[i]
        kinds = {elements[j] for j in adjacent}
        if len(adjacent) != {"H": 1, "O": 2, "C": 4}[element] or (
            element == "O" and kinds not in ({"H"}, {"C"})
        ):
            raise ValueError(
                f"请核对 {element}{i + 1}。仅支持含完整氢的中性水分子或饱和醚，不补氢或拆分共价骨架。"
            )
        if element == "O" and kinds == {"H"}:
            water += 1
        for j, k in combinations(adjacent, 2):
            if not math.cos(math.radians(145)) <= _angle(i, j, k, xyz) <= math.cos(math.radians(75)):
                raise ValueError(f"{element}{i + 1} 周围夹角异常，请核对水或饱和醚几何。")
    # Each component must contact Li through O. The Li/O contact graph in
    # lithium._contacts alone could connect molecules via ambiguous O/O contacts.
    remaining = set(range(len(atoms))) - {li}
    while remaining:
        pending = [remaining.pop()]
        contact = False
        while pending:
            i = pending.pop()
            contact |= elements[i] == "O" and math.dist(xyz[i], xyz[li]) <= 3
            new = graph[i] & remaining
            remaining.difference_update(new)
            pending.extend(new)
        if not contact:
            raise ValueError("每个中性配体须至少有一个 O 接近 Li⁺。请核对第一壳层几何。")
    if (c.has(r"水合|水分子|水簇|hydrated|\bwater\b|\bh2o\b", all_text=True) and not water) or (
        c.has(r"醚|ether|glyme", all_text=True) and "C" not in elements
    ):
        raise ValueError("所述配体与坐标中可核对的水或醚不一致。")
    return li


def li_cp_plan(project: dict) -> dict:
    """Propose the physical partition. Execution always needs separate confirmation."""
    c, atoms, electrons = lithium._composition(project)
    _purpose(c)
    li = _ligands(c, atoms)
    plan = c.plan(
        PLAN,
        "Li⁺ 与含氧配体 · 固定几何相互作用能",
        "固定几何相互作用与差分电子密度",
        f"请确认 Li{li + 1} 为 Li⁺，其余全部合为一个中性片段。气相 {c.size} 原子、{electrons} 电子。"
        "用 5 次单点对照校正前后相互作用能，查看 Li–O 区域电子密度的增减。",
        "PBE0",
        "def2-SVP",
        "高",
        "PBE0 的 25% 精确交换可减轻局部近似的过度离域。带极化函数的双 ζ 基组能描述氧附近的方向性响应，"
        "规模适合本机复算。紧凑基组会使片段互借基函数，反平衡校正用同一全簇基组作参照。",
        [
            "未加额外色散校正，缺少弥散函数。校正无法消除基组不完备和泛函误差，可用含弥散的三 ζ 基组与更密积分格另行复核。",
            "其余全部按一个片段处理，保留配体间相互作用。没有形变、热力学或溶剂贡献，不能给出结合自由能、逐水解离、去溶剂化或迁移势垒。",
        ],
        [
            f"逐个核对坐标、氢和电子态。A 为 Li{li + 1}（+1，单重态），B 为其余全部（0，单重态），AB 为 +1 单重态。",
            f"同一固定几何用 RKS，3 级积分网格，收敛阈值 10⁻¹⁰，每步最多 80 轮。单线程共 5 次 SCF，全批最多 {TIMEOUT} 秒。",
            "用整簇能量减去两片段自有基组能量和。改用全簇基组计算两片段得 CP 值，校正量为 CP 减未校正值。",
            "以整簇密度减去两个片段在全簇基组的密度。只解释当前参考态下的局部变化，不由颜色推断电子轨迹、键级或电荷转移量。",
        ],
        ["lithium ion", "PBE0", "def2-SVP", "counterpoise correction", "density difference"],
        engines=["pyscf"],
        task="pyscf-li-cp",
        notes=[
            *neighbors(c, {"Li"}, {"O"}),
            "几何筛查不能判定键或价态。仅在确认 Li⁺ 和中性闭壳层水或饱和醚后计算。",
        ],
    )
    plan.pop("solvent_model")
    plan["cp_fragments"] = [
        {"label": "Li⁺", "atoms": [li + 1], "charge": 1, "multiplicity": 1, "electrons": 2},
        {
            "label": "其余全部",
            "atoms": [i + 1 for i in range(len(atoms)) if i != li],
            "charge": 0,
            "multiplicity": 1,
            "electrons": electrons - 2,
        },
    ]
    return plan
