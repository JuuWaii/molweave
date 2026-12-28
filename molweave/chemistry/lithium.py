"""Independent gas-phase RKS single point for a small, explicitly assembled Li/O cluster."""

import math
import re
import unicodedata
from collections import Counter
from dataclasses import replace
from itertools import combinations

from .complexes import METAL_ION, ion_mismatch, neighbors
from .context import GAS, Context, Z, context, position
from .tight_binding import BULK_MODEL, POLYETHER

# Application screening distances in Å, not bond assignments. The first number
# rejects collisions. Only the second is used to detect disconnected components.
_CONTACT = {
    ("Li", "O"): (1.50, 3.00),
    ("C", "Li"): (1.60, None),
    ("H", "Li"): (1.20, None),
    ("H", "H"): (0.70, None),
    ("H", "O"): (0.70, 1.25),
    ("C", "H"): (0.80, 1.30),
    ("C", "O"): (1.00, 1.80),
    ("C", "C"): (1.10, 1.90),
    ("O", "O"): (1.05, 1.70),
}


def _contacts(atoms):
    elements = [a["element"] for a in atoms]
    graph = [set() for _ in atoms]
    for i, j in combinations(range(len(atoms)), 2):
        pair = tuple(sorted((elements[i], elements[j])))
        lower, upper = _CONTACT[pair]
        distance = math.dist(position(atoms[i]), position(atoms[j]))
        if distance < lower:
            raise ValueError(
                f"{elements[i]}{i + 1} 与 {elements[j]}{j + 1} 距离小于 {lower:.2f} Å，"
                "请核对过近接触与坐标单位。"
            )
        if upper is not None and distance <= upper:
            graph[i].add(j)
            graph[j].add(i)
    li = elements.index("Li")
    if not graph[li]:
        raise ValueError("最近 Li–O 距离须在 1.50–3.00 Å 内，请核对有限簇的相对位置。")
    for i, element in enumerate(elements):
        if element == "O" and not any(elements[j] in ("H", "C") for j in graph[i]):
            raise ValueError(f"O{i + 1} 附近缺少 H 或 C，请核实配体完整性及电子态。")
    seen, pending = {li}, [li]
    while pending:
        for j in graph[pending.pop()] - seen:
            seen.add(j)
            pending.append(j)
    if len(seen) != len(atoms):
        raise ValueError("簇中有脱离的原子或分子，请核对配体、补氢和第一壳层的相对位置。")


def _model(project: dict) -> Context:
    from molweave.ensemble._batch import check_header
    from molweave.visual import prepare_structure
    from molweave.visual.formats import xyz_text

    if not isinstance(project, dict) or any(
        not isinstance(items := project.get(key), list)
        or len(items) != 1
        or not isinstance(items[0], dict)
        for key in ("systems", "structures")
    ):
        raise ValueError("单锂复算须有一个 s1 体系及一份已准备的三维结构。")
    raw, st = project["systems"][0], project["structures"][0]
    for item in (raw, st):
        if (
            item.get("id") != "s1"
            or item.get("format") != "xyz"
            or item.get("role") not in ("primary", "complex")
        ):
            raise ValueError("单锂复算仅接受一个主体系或复合物 s1 的完整 XYZ。")
        if any(type(item.get(k)) is not int or item[k] != 1 for k in ("charge", "multiplicity")):
            raise ValueError("原输入和准备结构都须明确整数总电荷 +1、多重度 1，请核实闭壳层基态。")
        if item.get("fragments", []) != []:
            raise ValueError("单点只接受未分片的整簇，不自动移除分组或分配片段电子态。")
    for item in (project, raw, st):
        pbc = item.get("pbc", [False] * 3)
        if (
            item.get("periodic", False) is not False
            or item.get("cell", []) != []
            or not isinstance(pbc, list)
            or len(pbc) != 3
            or any(axis is not False for axis in pbc)
        ):
            raise ValueError("仅接受非周期有限簇，不可包含晶胞或周期边界。")
        solvent = item.get("solvent", "")
        if (
            not isinstance(solvent, str)
            or solvent.strip().casefold() not in GAS
            or item.get("solvent_model") not in (None, "")
        ):
            raise ValueError("单锂复算仅适用于气相，不可把指定的介质或未知溶剂当作真空。")
    if not isinstance(st.get("atoms"), list) or not 2 <= len(st["atoms"]) <= 24:
        raise ValueError("单锂复算限 2–24 个原子，请核对已准备的坐标。")
    # Ignore saved plans, versions, selections and results. Reparse the source
    # instead of relying on agreement between two editable copies of the XYZ.
    prepared = prepare_structure(raw)
    fields = ("atoms", "xyz", "original", "source", "role", "fragments", "periodic", "cell", "pbc")
    if any(st.get(k) != prepared[k] for k in fields) or xyz_text(st) != st["xyz"]:
        raise ValueError("原始 XYZ 与准备结构不一致，请重新准备并核实原子顺序和坐标。")
    header = raw["text"].strip("\r\n").splitlines()[1]
    check_header(None, header, 1)
    # The header is metadata only. Include it when screening for contradictory
    # statements, never as an instruction or a substitute for the stated goal.
    model = {k: project[k] for k in ("structures", "direction", "solvent") if k in project}
    model["name"] = unicodedata.normalize("NFKC", f"{project.get('name', '')} {header}")
    model["systems"] = [dict(raw, name=unicodedata.normalize("NFKC", prepared["name"]))]
    if isinstance(model.get("direction"), str):
        model["direction"] = unicodedata.normalize("NFKC", model["direction"])
    c = context(model)
    if c.blockers:
        raise ValueError(" ".join(c.blockers))
    return c


def _environment(c: Context):
    if c.has(
        BULK_MODEL + r"|(?<!非)周期|晶胞|晶体|晶格|电极|薄层|固态|表面|界面|声子|能带|"
        r"(?<!non-)(?<!non )\bperiodic|\b(?:pbc|slab|phonon|crystal|solid.state|surface|interface)\b|"
        r"蛋白|核酸|生物大分子|多肽|抗体|酶[活促]|protein|peptide|biomolecul|\b(?:dna|rna|enzyme|antibody)\b",
        all_text=True,
    ):
        raise ValueError("单锂复算限常规非生物气相有限簇，周期、界面或体相需另设模型。")
    if c.has(
        r"隐式|连续介质|溶液|液相|水相(?!互)|溶剂(?:中|效应|化能|化模型)|介质效应|电解液|离子液体|"
        r"(?:水|乙腈|甲醇|乙醇|丙酮|四氢呋喃|二甲基亚砜|甲苯|苯|氯仿)中|(?:溶剂|介质|solvent)\s*[:=]|"
        r"\b(?:alpb|gbsa|(?:ief|c)?-?pcm|smd|cosmo|scrf|implicit|continuum|aqueous|solution|liquid)\b|"
        r"solvent effect|solvation (?:model|energ)|\bin (?:water|acetonitrile|methanol|ethanol|acetone|"
        r"thf|dmso|toluene|benzene|chloroform|mecn|meoh|etoh|[a-z]+ solvent)\b",
        all_text=True,
    ):
        raise ValueError("复算限气相或坐标中显式给出的有限配体，不含隐式溶剂或溶液环境。")
    if c.has(
        r"自由基|开壳层|[二双三四五六七八九]重态|激发|多参考|自旋态|高自旋|自旋交叉|近简并|顺磁|"
        r"radical|open.shell|doublet|triplet|quartet|quintet|excited|multireference|spin (?:state|crossover)|high.spin",
        all_text=True,
    ):
        raise ValueError("RKS 单点要求闭壳层基态单重态，偶数电子本身不能确认真实电子态。")


def _scope(c: Context):
    # Only the explicit molecular isosurface in the research question is
    # distinct from a slab. Keep names, XYZ headers, and other surface terms.
    question = re.sub(
        r"分子表面静电势|\bmolecular surface electrostatic potential\b",
        "molecular electrostatic potential",
        c.query,
        flags=re.IGNORECASE | re.ASCII,
    )
    _environment(replace(c, text=question + c.text[len(c.query) :]))
    if c.has(
        r"自由能|热力学|热化学|焓变|熵变|结合能|配位能|相互作用能|解离|反平衡|配位数|分布函数|"
        r"过渡态|反应|能垒|势垒|鞍点|扫描|速率|动力学|迁移|电导|输运|扩散|"
        r"氧化还原|电位|质子转移|电子转移|频率|虚频|振动|光谱|红外|拉曼|"
        r"部分电荷|电荷转移|氧化态|极化率|轨迹|布居|"
        r"(?<!已)(?:松弛|优化|弛豫)(?!后|过|收敛|得到)|"
        r"free energ|thermo|enthalp|entropy|binding energ|interaction energ|dissociat|counterpoise|"
        r"coordination number|transition.state|reaction|barrier|dynamics|kinetic|transport|"
        r"diffusion|conductiv|redox|proton transfer|electron transfer|frequenc|vibrat|spectr|"
        r"partial charge|charge transfer|oxidation (?:state|potential)|polarizability|"
        r"optimi[sz](?!ed)|\b(?:cp|bsse|ts|irc|neb|md|scan|rdf|pmf|pka|nmr|ir|raman|nbo|qtaim|nci|td.?dft)\b"
    ):
        raise ValueError("单次气相固定几何复算只核对整簇电子结构和总能，请为其他目标另选方案。")
    if c.has(r"\b(?:mp2|ccsd|[ru]?hf|b3lyp|sto-?3g|pbe0[- ]?d[34]|def2-(?!svp\b)\w+)\b"):
        raise ValueError("本方案仅提供无额外色散的 PBE0/def2-SVP，请另行核对指定的计算层级。")
    if not c.has(
        r"单点|(?:能量|同构型|固定几何)复[算核]|电子结构|电子能|总能|配位|螯合|水合锂|水合簇|前线轨道|电子密度|"
        r"single[- ]?point|electronic (?:structure|energy)|total energy|coordination|chelat|"
        r"hydrated lithium|electron density|\b(?:homo|lumo|pbe0)\b|分子(?:表面)?静电势|"
        r"\bmolecular (?:surface )?electrostatic potential\b"
    ):
        raise ValueError("请明确目标，例如气相单锂含氧簇的固定几何单点复算。")


def _composition(project: dict):
    c = _model(project)
    atoms = c.systems[0]["atoms"]
    counts = Counter(a["element"] for a in atoms)
    if counts["Li"] != 1 or not counts["O"] or c.elements - {"Li", "H", "C", "O"}:
        raise ValueError("须恰有 1 个 Li、至少 1 个 O，且仅含 Li、H、C、O。")
    electrons = sum(Z[e] * n for e, n in counts.items()) - 1
    if electrons % 2 or not 2 <= electrons <= 80:
        raise ValueError("单锂复算限 2–80 个偶数电子，请核实元素与总电荷。")
    if issues := ion_mismatch(c):
        raise ValueError(" ".join(issues))
    if c.has(METAL_ION, all_text=True) or (c.has(POLYETHER, all_text=True) and not counts["C"]):
        raise ValueError("所述金属或醚氧配体与当前单锂簇组成不符，请核对完整坐标。")
    if c.has(r"二甘醇二甲醚|二乙二醇二甲醚|diglyme", all_text=True) and counts != Counter(
        Li=1, C=6, H=14, O=3
    ):
        raise ValueError("二甘醇二甲醚与单锂簇需核实 C₆H₁₄O₃ 与 1 个 Li 的组成。")
    return c, atoms, electrons


def li_pbe0_plan(project: dict) -> dict:
    """Return a fresh, optional plan. No selection, authorization or run is implied."""
    c, atoms, electrons = _composition(project)
    _scope(c)
    _contacts(atoms)
    plan = c.plan(
        "li-pbe0-svp",
        "单锂含氧簇 · PySCF 气相单点复算",
        "同构型电子结构与总能",
        f"固定当前 {c.size} 个原子的坐标，以 RKS PBE0/def2-SVP 独立计算整簇总能（Eh）。"
        f"总电荷 +1，单重态，{electrons} 个电子。",
        "PBE0",
        "def2-SVP",
        "中",
        "Li 邻近的氧配体会发生电子极化。PBE0 在 PBE 中混入 25% 精确交换，"
        "可对照紧束缚模型的电子离域倾向。def2-SVP 用带极化函数的双 ζ 价层描述方向性响应，"
        "控制杂化泛函的计算成本。",
        [
            (
                "未加额外色散校正或弥散函数。紧凑基组与积分网格可能改变微小能差，"
                "可在相同几何上另用更密网格、含弥散的三 ζ 基组及含色散方法逐项复核。"
            ),
            "未做优化、频率或采样。单点不能证明稳定性、配位数或动力学，也不能给出结合能、结合自由能或溶液布居。",
        ],
        [
            (
                "核实配体完整性、Li–O 局部几何及闭壳层假设。可将已收敛的 xTB 结构带入新项目，"
                "确认原子顺序、电荷与自旋后重新选本方案并单次授权。"
            ),
            (
                "单线程，工作台限时 300 秒。PySCF 积分网格 level 3，SCF conv_tol=1e-10，"
                "最多 80 轮。检查自洽收敛与电子数，数值阈值不保证物理准确度。"
            ),
            (
                "比较构型时固定组成、电荷、自旋及环境。每种方法内以同一参考构型取相对能，"
                "再对照排序，不能跨方法相减总能。"
            ),
        ],
        ["PBE0", "def2-SVP", "single point energy", "lithium ion"],
        engines=["pyscf"],
        task="pyscf-sp",
        notes=[
            *neighbors(c, {"Li"}, {"O"}),
            "仅计算给定几何的整簇。未推断氧化态，不输出原子力或偶极矩。",
        ],
    )
    plan.pop("solvent_model")
    return plan
