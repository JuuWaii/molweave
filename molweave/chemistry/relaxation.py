"""Local gas-phase GFN2-xTB pre-optimization, separate from primary proposals."""

from dataclasses import replace

from .batch import RDKIT, batch_xtb_plan
from .context import MAIN, context
from .planning import plans
from .tight_binding import ALKALI, frequency_issues

# Unoptimized tetrahedral seed. O radii 1.99, 2.06, 1.97, 2.03 Å,
# O-H 0.9572 Å, H-O-H 104.52 degrees. Rotate waters independently
# around each radial direction to avoid imposing perfect symmetry.
_HYDRATE = """13
Li(H2O)4(+), artificial initial geometry in angstrom, unoptimized
Li 0.00000000 0.00000000 0.00000000
O 1.14892704 1.14892704 1.14892704
H 0.95194162 2.02243104 1.48718633
H 2.02243104 0.95194162 1.48718633
O 1.18934155 -1.18934155 -1.18934155
H 2.14480119 -1.24701322 -1.19098813
H 0.91040050 -1.80818847 -1.86421356
O -1.13738003 1.13738003 -1.13738003
H -1.85614727 0.86360676 -1.70716393
H -1.09513137 2.08767188 -1.24411471
O -1.17202105 -1.17202105 1.17202105
H -0.93723681 -1.59629590 1.99730830
H -2.08332386 -1.42426477 1.02325238
"""


def xtb_relax_example() -> dict:
    """New example data on each call, independent of the examples registry."""
    name = "四水合锂离子"
    return {
        "name": name,
        "direction": "显式水合锂簇的 GFN2-xTB 几何松弛与局域配位",
        "description": "气相 [Li(H₂O)₄]⁺，四个水分子环绕 Li⁺ 的手工初猜，尚未优化。选 GFN2-xTB 后从原结构启动局部松弛。此簇不代表水溶液。",
        "solvent": "",
        "systems": [
            {
                "name": name,
                "format": "xyz",
                "role": "complex",
                "charge": 1,
                "multiplicity": 1,
                "fragments": [[1], [2, 3, 4], [5, 6, 7], [8, 9, 10], [11, 12, 13]],
                "text": _HYDRATE,
            }
        ],
    }


def relax_xtb_plan(project: dict, *, precision: str = "standard") -> dict:
    """Rebuild the recipe, leaving verification of the chosen start to the host."""
    if not isinstance(precision, str) or precision not in ("standard", "tight"):
        raise ValueError("松弛精度仅支持 standard（标准）或 tight（精细）。")
    tight = precision == "tight"
    # A current, valid batch *recipe* suffices for this check. The workflow
    # separately requires an actual successful batch for any frame source.
    try:
        single = batch_xtb_plan(project)
    except ValueError as exc:
        raise ValueError(f"几何松弛需先通过单点准入。{exc}") from exc
    c = replace(context(project), legacy=False)
    s = c.systems[0]
    # Share the finite, unlabeled model checks without calling frequency_xtb_plan,
    # which itself requires the standard relaxation recipe.
    if tight and (issues := frequency_issues(c)):
        raise ValueError("精细松弛限符合谐振核验模型条件的体系。" + " ".join(issues))
    if not 2 <= c.size <= 96:
        raise ValueError("局部几何松弛限 2–96 原子，请先复核模型边界。单点预算不能沿用。")
    if c.pre_v04:
        # Historical exports use the original routes. A new calculation must
        # also satisfy current composition and target checks.
        current = replace(c, pre_v04=False, notes=c.notes.copy(), blockers=c.blockers.copy())
        if not any(p["id"] == project["selected_plan_id"] and p["ready"] for p in plans(current)):
            raise ValueError(
                "旧方案未通过当前松弛前的组成或目标核查，请按实际离子、电子态与目标重新准备。"
            )
    if c.has(
        r"(?<!无)(?<!非)约束(?:优化|松弛)|冻结原子|固定原子|固定键长|势能面扫描|"
        r"\bconstrained (?:optimi[sz]ation|relaxation)|frozen atoms|freeze atoms|fixed atoms|relaxed scan"
    ):
        raise ValueError("当前局部松弛将移动所有原子，不能执行冻结、几何约束或扫描。")
    rdkit = project["selected_plan_id"] == RDKIT
    if tight:
        origin = (
            "从已完整成功的 RDKit 代表构象批次选一帧，保留代表序号和帧号。MMFF94s 势能不能与 xTB 总能相减。"
            if rdkit
            else "可从已准备的原结构或完整成功批次中的一帧起步。批次最低单点能不保证松弛后排序。"
        )
        origin += "也可从本项目当前方案已成功的标准松弛末态精修一次。不能接续未收敛点或已有的精细末态。"
        purpose = "用 GFN2-xTB 和 L-BFGS 精细松弛一个气相构型，降低残余力对后续局部曲率核验的影响。"
        electronic = (
            "tblite 的 accuracy=0.0001 收紧电子自洽的数值阈值，最多 250 轮。300 K 仅用于电子占据。"
            "每次求力可能更耗时。该参数不能衡量模型对实验的准确率。"
        )
        budget = (
            "限 2–32 原子，允许 1–240 步，工作台默认 200 步。评估上限为步数预算的两倍加一，"
            "含起点及回溯试探，默认 401 次，至多 481 次，限时 600 秒。"
        )
        force_limit = "0.00001"
    else:
        # Historical previews and saved standard plans retain their original fields.
        origin = (
            "只从已完整成功的本项目批次选择一帧，保留 RDKit 代表序号与帧号。MMFF94s 势能不能与 xTB 总能相减。"
            if rdkit
            else "起点为已准备的原结构，或本项目已完整成功的批次中的一帧。批次最低单点能不保证松弛后排序。"
        )
        purpose = (
            "用 GFN2-xTB 原子力和 L-BFGS 对一个起点做无约束局部几何松弛，为后续高层次优化筛选候选结构。"
        )
        electronic = (
            "tblite 的 accuracy 为 0.1，自洽最多 250 轮。300 K 用于电子占据，不能作核温度或热力学采样。"
        )
        budget = "单次 2–96 原子，1–120 步。评估次数最多为步数预算的两倍加一，含起点及试探点，限时 600 秒。资源上限不保证收敛或模型精度。"
        force_limit = "0.0005"
    convergence = (
        f"每次计算须核实电子自洽。几何收敛另要求最大原子力向量模长 maxᵢ ‖Fᵢ‖₂ ≤ {force_limit} Eh/bohr。"
        "能量下降、单个力分量或电子收敛均不能替代该判据。"
    )
    limits = (
        "未计算频率，力小不能证明极小值或全局稳定性。轨迹是优化步骤，不含物理时间。"
        "能量变化不含零点、热和熵修正，不能当作结合能、自由能或反应能垒。"
    )
    checks = [
        origin,
        f"起点须与 s1 的 {c.size} 个原子同序对应，坐标单位 Å，总电荷 {s['charge']:+d}，闭壳层基态单重态。核对同元素原子身份、质子化和立体构型。",
        "气相非周期有限模型，显式配体及溶剂均可移动。未使用隐式介质或几何约束。请检查松弛后是否解离、转移质子或改变成键。",
        electronic,
        convergence,
        budget,
        limits,
    ]
    if tight:
        checks.extend(
            [
                "起点重新求能量和力，已达标可零步结束。电子失败、超时或耗尽预算时，末次接受点只供排查。",
                "同一参数化模型下收紧数值阈值不能消除方法误差。单次精修不能证明最低能构型、过渡态或完全稳定。",
                "频率须另行授权。该任务以相同电子精度复查中心，独立力上限为 0.0005 Eh/bohr。低频和虚频仍须检查振型及差分步长。",
            ]
        )
    if rdkit:
        checks.append(
            "从多个不同扭转构象分别松弛。按对称性和原子映射去重，同一局部构型不可按起点数重复计权。"
        )
    if s["fragments"]:
        checks.append(
            "分片仅用于追踪原子身份，未固定各片段的电荷或几何。未做片段分解与基组重叠误差校正。"
        )
    if s["charge"] or "ion solvation" in single["keywords"]:
        checks.append(
            "离子簇对极化和边界敏感。核对配位距离及反离子，在等组成、同电荷下比较多个起点，另查溶剂壳层大小。气相初筛不能推断溶液中的配位分布。"
        )
    if c.size <= 80 and c.elements <= MAIN | ALKALI:
        reference = "对不同起点的候选结构按同一介质用 ωB97X-D/6-31++G(d,p) 复算单点。极化与弥散函数有助于描述诱导响应和密度尾部。再检验三 ζ 基组敏感性及线性相关。"
    else:
        reference = "超出本地分子 DFT 复核模板。另用支持全部元素的含色散 DFT，核实重元素 ECP 与基组配套，从双 ζ 扩至三 ζ 极化基组。对阴离子及弱结合结构另检验弥散函数与线性相关。"
    plan = c.plan(
        "xtb-relax",
        "GFN2-xTB · 精细几何松弛" if tight else "GFN2-xTB · 实验性局部几何松弛",
        "气相有限体系的几何预优化",
        purpose,
        single["method"],
        single["basis"],
        "单次自洽与几何迭代均可能增加，成本取决于起点和软模式"
        if tight
        else "低至中，随电子结构评估次数增加",
        "GFN2-xTB 的紧凑价层轨道降低重复求力的成本，多极静电和自洽 D4 描述定向非键作用与色散。采用内置参数，无需另选 Gaussian 基组。L-BFGS 利用近期梯度变化估计曲率，适于局部预优化。",
        [
            "紧凑轨道和参数化近似可能偏离真实的离子极化、电荷转移及弱相互作用。阴离子须检查电子是否束缚。",
            "不同起点可能落入不同局部构型，单次运行不能给出完整构象分布。",
            limits,
        ],
        [
            origin,
            "逐点评估 GFN2-xTB 总能和解析梯度，原子力 F = −∇E。" + electronic,
            "用笛卡尔坐标 L-BFGS 和回溯线搜索调整几何，仅保留电子计算成功且已接受的点。" + convergence,
            "超限、超时或电子失败时，末次接受点只能用于排查。检查最大受力原子、近接触、分数占据和初猜合理性，核实后再独立重试。",
            reference,
            "另行用元素覆盖完整的含色散 DFT 重新优化并在同级计算振动频率。去除平动和转动，沿虚频振型检查并重优化，排除数值噪声后以无真实虚频支持局部极小值判断。",
            "只在同一层级、组成、电子态和环境内比较相对能。若需结合或溶液自由能，另备守恒参照，区分形变、BSSE、溶剂化、构象采样与标准态修正。",
        ],
        ["GFN2-xTB", "geometry optimization"],
        engines=["xtb"],
        task="xtb-relax",
        notes=[limits, "需独立核实优化方法证据，不继承原单点或构象方案的文献结论。"],
    )
    plan.update(purpose=purpose, assumptions=checks)
    if tight:
        plan.update(precision="tight", accuracy=0.0001)
        plan["rationale"] += (
            "在柔性构象和离子配位簇中，小的残余力也可能影响软模式。更严格的电子自洽有助于减少梯度噪声，"
            "更小的受力阈值使结构更接近该模型上的驻点，两项判据分别检查。"
        )
        plan["steps"].append(
            "比较精修前后几何、最大原子力和振型。若需比较能差，先按相同电子精度重新评估各候选，避免把数值设置差异算入结构变化。"
        )
    return plan
