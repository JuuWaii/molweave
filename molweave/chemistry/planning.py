"""Bilingual intent routing. Model boundaries take priority over property keywords."""

from dataclasses import replace

from .alpb import alpb_options, alpb_requested
from .complexes import CHAIN, METAL_ION, cluster, finite, ion_mismatch, ion_target, ionic, neighbors
from .context import METALS, Context, context
from .distance import distance_options, distance_requested
from .molecular import (
    electronic,
    geometry,
    interaction,
    molecular_checks,
    reaction,
    solvation,
    spectroscopy,
)
from .periodic import defect_plans, defect_study, periodic
from .properties import acid, bonding, clarify, emission, exciton, oligomer_spectra, rates, redox
from .sampling import dynamics, screening, trajectory
from .surface import classify
from .tight_binding import (
    BULK_MODEL,
    PHONONS,
    POLYETHER,
    XTB,
    frequency_issues,
    harmonic_model_issues,
    xtb_plan,
)

EXCHANGE = r"磁交换|自旋交换|交换耦合|铁磁耦合|magnetic exchange|exchange coupling|superexchange"
MULTI = r"双核|二核|多核配|异核配|binuclear|dinuclear|bimetallic|polynuclear|heteronuclear complex"
MODES = (
    r"谐振|虚频|频率|振动模式|简正模|振型|局部曲率|海森矩阵|黑塞矩阵|"
    r"\b(?:hess|hessian|freq|frequenc(?:y|ies))\b|normal.modes?|harmonic vibration"
)
SPECTRA = (
    r"红外|拉曼|光谱|跃迁强度|吸收强度|实验峰|峰强|\bir\b|ftir|infrared|raman|intensit|spectru|spectra"
)
THERMAL = r"热力学|自由能|零点能|振动熵|热校正|\bzpe\b|thermochem|free energ|zero.point|entropy"


def metal(c):
    ts = c.has(r"过渡态|反应|能垒|催化|\bts\b|barrier|catal|reaction")
    target = "金属配位反应与自旋面" if ts else "配位结构与自旋态"
    words = ["transition metal", "coordination chemistry", "spin state"]
    exchange = not c.legacy and (
        c.has(EXCHANGE, all_text=True)
        or c.has(MULTI, all_text=True)
        or any(sum(a["element"] in METALS for a in s["atoms"]) > 1 for s in c.systems)
    )
    steps = [
        "按价态、配位数、配体质子化及可能的总自旋逐一建立模型。对比多种初始占据，核查自旋密度和 ⟨S²⟩。",
        "分别优化与核查频率，再比较同组成的自旋能差、键长和实验光谱。",
    ]
    if not c.legacy:
        c.notes.extend(neighbors(c, METALS, {"N", "O", "S", "P", "Cl", "F", "Br", "C"}))
        steps.extend(
            [
                "先固定几何比较垂直自旋能隙，再在各自极小值比较绝热能隙。统一基组、色散和介质，另外列出零点与温度修正。交换比例改变排序时保留备选态。",
                "第一过渡系对比全电子双 ζ 与三 ζ 极化结果。较重中心核实 ECP 替代的芯电子数，不与全电子相对论基组混搭。自旋轨道耦合强时另算态混合。",
            ]
        )
        if exchange:
            if not ts:
                target = "桥联配位、磁交换耦合与电荷转移"
            words = ["magnetic exchange", "exchange coupling", *words]
            if c.has(r"电荷转移|charge transfer"):
                words.append("charge transfer")
            steps.insert(
                0,
                "先以氧化态、d 电子数、局域自旋密度及配体自由基检查是否至少有两个非零自旋中心。双核结构本身不能保证存在可拟合的磁交换。",
            )
            cu_zn = {"Cu", "Zn"} <= c.elements or (
                c.has(r"铜|copper|\bCu", all_text=True) and c.has(r"锌|zinc|Zn\b", all_text=True)
            )
            if cu_zn:
                c.notes.append(
                    "若为 Cu(II) d⁹ 和 Zn(II) d¹⁰ 且桥联配体闭壳层，Zn(II) 的 S = 0，仅一个磁中心，不能拟合 Cu–Zn 双自旋交换常数 J。先检验配体自由基或其他磁中心。"
                )
            steps.extend(
                [
                    "明确自旋哈密顿量与符号，例如 H = −2J S₁·S₂ 中 J > 0 表示铁磁。强离域、混合价、多个交换通道或显著自旋轨道耦合时，单个各向同性 J 可能无意义。",
                    "固定氧化态和质子化，对比不同桥联配体、桥角与金属间距。结合局域轨道、差分密度及 EPR 或变温磁化率交叉验证。电荷转移幅度不能直接换算成 J。",
                ]
            )
    if ts:
        steps += [
            "在各自旋面分别验证鞍点的唯一目标虚频与双向 IRC。自旋发生变化时需另求交叉点并评估自旋轨道耦合。"
        ]
        words.append("transition state")
    blocks = ["须核对氧化态、局域自旋耦合、磁性和基组/ECP 配对，当前不自动生成含金属的分子输入。"]
    dft_steps, dft_words = steps.copy(), words.copy()
    if exchange:
        dft_words.append("broken symmetry")
        dft_steps.insert(
            2,
            "仅在有两个局域自旋时，在同一几何上比较高自旋和反平行破缺对称解。检查 ⟨S²⟩、局域占据与解塌缩。破缺对称解并非纯自旋本征态，需说明近似投影和误差。",
        )
        steps.insert(
            2,
            "若确认两个局域自旋，在同一几何用可比活性空间核对不同总自旋的本征态能差与局域性质。配体自由基或桥联电荷转移参与时，显式纳入相应配体轨道并检验自旋模型。",
        )
    return [
        c.plan(
            "metal-dft",
            "先判定磁中心 · 交换耦合与桥联效应" if exchange else "比较交换比例与自旋分裂",
            target,
            "区分桥联电荷转移和两个局域自旋之间的磁交换，确认模型是否有可辨识的 J。"
            if exchange
            else "先筛查可能的配位构型及近简并自旋态。",
            "PBE 与 PBE0 + D3(BJ)",
            "def2-TZVP / 重元素匹配 def2-ECP",
            "中高",
            "对比纯泛函和杂化泛函，量化精确交换对高低自旋排序的影响。三 ζ 极化基组可描述金属–配体成键。",
            [
                "需选支持这些组合的程序。自旋能差受自相互作用及静态相关影响，单个 SCF 解不足以定态。",
                *(
                    ["缺少第二个磁中心时只比较配位和局域电子结构，不报告双中心交换常数。"]
                    if exchange
                    else []
                ),
            ],
            dft_steps,
            dft_words,
            blocks=blocks,
        ),
        c.plan(
            "metal-casscf",
            "多参考电子态复核",
            target,
            "复核电子态排序及配体电荷转移。",
            "SA-CASSCF / NEVPT2",
            "匹配标量相对论哈密顿量的三 ζ 极化基组",
            "很高",
            "活性空间处理多组态近简并，二阶微扰补充动态相关。",
            ["计算量随活性空间迅速增长，需用自然轨道占据及实验数据检验选轨偏差。"],
            [
                steps[0],
                "检查金属 d 轨道、成键和反键配体轨道，展开不同活性空间，按态性质追踪根并复核能隙。",
                *(
                    []
                    if c.legacy
                    else [
                        "保持各构型和电子态的活性空间可比，报告活性电子数、轨道数、平均根数及权重。检验配体到金属电荷转移轨道与第二套 d 轨道加入后的能隙变化。"
                    ]
                ),
                *steps[1:],
            ],
            [*words, "CASSCF", "NEVPT2"],
            blocks=[*blocks, "需有多参考程序、明确的活性电子数和轨道选择。"],
        ),
    ]


def large(c, bio=False, polymer=False):
    if bio:
        target = "大分子静态几何与物化描述"
        blocks = ["仅分析已有结构或已获授权的公开物化统计，不提供生物功能改造、干预或操作工作流。"]
        return [
            c.plan(
                "macro-shape",
                "整体形状比较",
                target,
                "比较现有结构的空间尺度和紧致度。",
                "几何统计",
                "原子坐标，无电子基组",
                "低",
                "回转半径及主轴能描述整体尺寸，不需要推定电子态。",
                ["缺失片段、替代构象、质量权重和坐标单位会影响结果。"],
                [
                    "核对结构来源、缺失记录和坐标单位。",
                    "相同原子选择下比较质量加权回转半径、主轴比与不确定度。",
                ],
                ["radius of gyration", "structural analysis"],
                blocks=blocks,
            ),
            c.plan(
                "macro-ensemble",
                "已有构象集合的波动比较",
                target,
                "比较整体构象分布与波动幅度。",
                "RMSD 分布与主成分分析",
                "既有坐标集合，无电子基组",
                "中",
                "对齐后用集合分布刻画多个构象间差异。",
                ["几何相关无法推出生物功能、因果或动力学速率。"],
                [
                    "检查模型间原子对应及数据来源。",
                    "统一对齐基准，比较 RMSD 与主成分分布，报告样本相关性。",
                ],
                ["conformational analysis", "principal component analysis"],
                blocks=[*blocks, "需可比构象集合和统一原子映射。"],
            ),
        ]
    target = "聚合物与界面采样" if polymer else "大体系与构象采样"
    words = (
        ["polymer", "molecular dynamics"]
        if polymer
        else ["molecular dynamics", "conformational analysis"]
    )
    interface = c.has("吸附|界面|adsorp|interface", all_text=True)
    if interface:
        words.append("adsorption")
    blocks = ["需明确体系边界、初始构型、拓扑、电荷和参数来源。当前仅规划，不生成力场输入。"]
    if polymer:
        blocks.append("补充重复单元、链长分布、端基、立构规整度及链间堆积。")
    if c.size > 80:
        blocks.append("超出本地分子模板 80 原子的预算，须评估分区边界和所需采样量。")
    steps = [
        "核验参数覆盖和电中性，检查边界、尺寸、温压和密度是否匹配目标相态。",
        "比较独立初态的平衡与相关时间，按区块给出统计误差。聚合物另查链长、缠结及有限尺寸效应。",
    ]
    if interface:
        steps += [
            "比较多个覆盖度和界面取向。吸附自由能须另定义反应坐标、参考体积和充分重叠的采样窗口。"
        ]
    if polymer and not c.legacy:
        steps.extend(
            [
                CHAIN,
                "对比独立堆积与退火历史，验证密度、回转半径与端到端距离分布。逐步增大盒长及链数，在相同温压和分子量分布下报告分块误差。",
            ]
        )
    return [
        c.plan(
            "ensemble-ff",
            "经典分子动力学系综",
            target,
            "比较密度、链段分布和构象统计。",
            "全原子 MD",
            "已验证力场，无轨道基组",
            "中",
            "显式非键与扭转势能使长时间和大尺寸的统计采样可行。",
            ["固定拓扑不能描述断键；非键参数、混合规则和截断会影响界面性质。"],
            steps,
            words,
            blocks=blocks,
        ),
        c.plan(
            "ensemble-qm",
            "代表构象与有限区域量化",
            target,
            "从构象集合检查局部极化和接触能。",
            "静电嵌入 QM/MM",
            "QM 区 ωB97X-D / 6-31++G(d,p)，环境为经典力场",
            "高",
            "以含色散的量子区处理局域接触，环境保留构象约束与静电场。",
            ["边界封端、极化截断及快照选择会影响局部量；单一构型无法代表宏观自由能。"],
            [
                "检查采样代表性并按权重选取构象。",
                "核实分区电荷、封端与双计数。扩大 QM 区和基组复算，报告快照间差异。",
                *(
                    [
                        CHAIN,
                        "让量化区覆盖完整相互作用位点，向相邻重复单元递增，避免沿共轭键、带电基团或配位键切分。",
                    ]
                    if polymer and not c.legacy
                    else []
                ),
            ],
            [*words, "QM/MM"],
            blocks=[*blocks, "还需指定 QM 区、连接边界与嵌入电荷。"],
        ),
    ]


def _specific_goal(c: Context):
    """Explicit observables that a generic coordination or cluster model misses."""
    if c.has(
        r"反应速率|速率常数|同位素效应|过渡态理论|rate constant|reaction rate|kinetic isotope|\b(?:kie|tst)\b"
    ):
        return rates(c)
    if c.has(
        r"\b(?:nbo|qtaim|nci|rdg)\b|自然键轨道|约化密度梯度|电子密度拓扑|成键分析|natural bond orbital"
    ):
        return bonding(c)
    if (
        "ts" in c.roles
        or (not c.pre_v04 and c.has(r"鞍点|saddle.point"))
        or c.has(
            r"过渡态|能垒|势垒|活化能|路径|反应机理|反应机制|异构化|质子转移|"
            r"\b(?:ts|irc|qst[23])\b|transition.state|barrier|reaction (?:path|mechanism)|kinetic|反应动力学|proton transfer"
        )
    ):
        return reaction(c)
    if c.has(r"酸碱|酸解离|解离常数|去质子化|pka|deprotonation|acid dissociation"):
        return acid(c)
    if c.has(
        r"氧化还原|电极电势|还原电位|氧化电位|电子转移|redox|electron transfer|reduction potential|oxidation potential"
    ):
        return redox(c)
    if c.has(r"荧光|发射光谱|发光|激发态弛豫|fluorescen|emission|excited.state relaxation"):
        return emission(c)
    if c.has(r"反应热|反应自由能|反应焓|反应能|reaction energy|reaction free energy|reaction enthalpy"):
        return geometry(c, "thermo")
    if c.has(r"核磁|化学位移|\bnmr\b|giao"):
        return spectroscopy(c, "nmr")
    if c.has(
        r"紫外|可见光|激发态|电子吸收|吸收光谱|荧光|发光|发射光谱|\buv|td.?dft|excited.state|fluorescen|emission|optical absorption"
    ):
        return spectroscopy(c, "td")
    return None


def _mode_screen(c: Context, check: Context):
    """Keep the ordinary xTB primary task and offer independently computed DFT controls."""
    c.blockers.extend(frequency_issues(c))
    if ion_target(c):
        first = ionic(c)[0]
    else:
        first = xtb_plan(c, "局部曲率核验的几何初筛", ["geometry optimization"])
    first["summary"] = (
        "选此方案可单独预览气相几何松弛。松弛成功后，另选该次末态并授权核验谐振频率。"
        "固定几何单点本身不提供频率。"
        if first["ready"]
        else "当前模型尚不符合局部谐振核验条件。请先检查所列限制和需要的补充输入。"
    )
    first["steps"].append(
        "以 GFN2-xTB 松弛后的实际坐标核验局部曲率。对照两组差分步长和振型方向，低频及虚频须另行核实。新核验可查看红外相对棒谱，不含拉曼强度或热化学修正。"
    )
    if "polymer" in c.roles or c.has(POLYETHER + r"|聚合物|polymer|寡聚|oligomer", all_text=True):
        first["warnings"].append(
            "只核验所给有限链段。需检查端基、链长和扭转构象，不能从孤立链推断体相振动。"
        )
    return [first, *spectroscopy(check, "vibration")[:2]]


def _complex_goal(c: Context, *, request_xtb: bool):
    # Keep the general ionic templates free of molecular-only restrictions.
    check = replace(c, blockers=c.blockers.copy(), notes=c.notes.copy())
    molecular_checks(check)
    check.blockers.extend(ion_mismatch(check))
    if not c.pre_v05 and c.has(MODES + "|" + SPECTRA):
        check.blockers.extend(harmonic_model_issues(c))
    goals = _specific_goal(check)
    if not goals and c.has(
        r"溶剂化自由能|水合自由能|(?:solvation|hydration) free energ|free energ\w* of (?:solvation|hydration)"
    ):
        check.notes.append(
            "若计算单离子溶剂化自由能，需说明电势零点约定、标准态和显式水分子的守恒参照。"
        )
        goals = solvation(check)
    if not goals and not c.pre_v05 and request_xtb and c.has(MODES):
        if c.has(THERMAL):
            goals = geometry(check, "thermo")
        elif c.has(SPECTRA):
            goals = spectroscopy(check, "vibration")
        else:
            return _mode_screen(c, check)
    if not goals and c.has(
        r"红外|拉曼|振动光谱|频率|虚频|\b(?:ir|hess|freq|frequenc(?:y|ies))\b|ftir|infrared|raman|vibrational spect"
    ):
        goals = spectroscopy(check, "vibration")
    if not goals or not request_xtb:
        return goals
    blocked = xtb_plan(
        c,
        "所需物性的计算边界",
        [],
        blocks=[
            "当前 xTB 仅用于单点和局部几何初筛，不能直接计算所需物性。请按目标另选验证方案。"
            if c.pre_v05
            else "本地 xTB 仅支持单点、松弛和松弛后的局部谐振核验。所需物性须另用对应方法，不能从振型推断强度、自由能或反应路径。"
        ],
    )
    return [*goals[:2], blocked]


def _molecular_ether_question(c: Context) -> bool:
    """A named glyme can be the isolated molecule rather than a polymer model."""
    if (
        not c.glyme_single_point
        or len(c.systems) != 1
        or c.solvent != ""
        or not c.has(r"甘醇二甲醚|二乙二醇二甲醚|\b(?:mono|di|tri|tetra)?glyme\b", all_text=True)
        or not c.has(r"单点|电子结构|\bsingle[- ]point\b|\belectronic structure\b")
        or c.has(
            BULK_MODEL + r"|聚醚|聚氧|聚环氧|聚乙二醇|链长|链段|末端基|重复单元|"
            r"构象(?:搜索|分布|筛选|采样|系综)|分子动力学|热化学|聚集态|"
            r"polyether|polyethylene|\b(?:PEO|PEG|chain|ensemble|md)\b|"
            r"conformer search|molecular dynamics|thermochemistry",
            all_text=True,
        )
    ):
        return False
    s = c.systems[0]
    return (
        s["role"] == "primary"
        and s["format"] == "xyz"
        and not (s["fragments"] or s["periodic"] or s["cell"])
        and s["charge"] == 0
        and s["multiplicity"] == 1
        and c.elements == {"C", "H", "O"}
        and c.size <= 24
    )


def plans(c: Context):
    def mentions(pattern):
        return c.has(pattern, all_text=True)

    if not c.pre_v08 and alpb_requested(c):
        return alpb_options(c)

    bio = "macromolecule" in c.roles or mentions(
        r"生物大分子|蛋白|多肽|核酸|抗体|酶[活促]|protein|peptide|biomolecul|\b(?:dna|rna|enzyme|antibody)\b"
    )
    if bio:
        return large(c, bio=True)
    if not c.legacy and defect_study(c):
        return defect_plans(c)
    cell = any(s["periodic"] or s["cell"] or s["format"] in ("cif", "poscar") for s in c.systems)
    solid_path = (
        not c.legacy
        and (
            cell
            or c.roles & {"surface", "bulk"}
            or mentions(r"晶体|晶胞|固态电解质|crystal|solid.state")
        )
        and c.has(r"势垒|能垒|迁移路径|\bneb\b|barrier|migration path")
    )
    if c.has(r"玻璃化|玻璃转变|glass.transition|\bTg\b"):
        return dynamics(c, "glass")
    if c.has(r"润湿|接触角|疏水性|亲水性|wettability|wetting|contact angle"):
        return dynamics(c, "wet")
    saddle = not c.pre_v04 and c.has(
        r"过渡态|鞍点|transition.state|saddle.point|\b(?:ts|irc|qst[23])\b"
    )
    if (
        not solid_path
        and not saddle
        and c.has(
            r"电导率|离子.{0,6}(?:扩散|迁移|输运|传输)|去溶剂化|ion(?:ic)?.{0,12}(?:conduct|transport|diffusion)|desolvation"
        )
    ):
        return dynamics(c, "ion")
    if c.has(r"径向分布|液体结构|radial distribution|\brdf\b"):
        return dynamics(c, "liquid")
    distance = not c.pre_v07 and distance_requested(c)
    request_xtb = not c.legacy and (c.has(XTB) or distance)
    if c.has(
        r"轨迹分析|回转半径|构象波动|\b(?:rmsd|rmsf)\b|radius of gyration|trajectory analysis"
    ) or (c.has("多帧") and (c.pre_v04 or not request_xtb)):
        return trajectory(c)
    glyme = not request_xtb and _molecular_ether_question(c)
    polymer = (
        "polymer" in c.roles
        or mentions(
            r"高分子|聚合物|聚乙烯|聚丙烯|\b(?:PMMA|PVDF|PET|PTFE)\b|polymer|polyethylene|macromolecul"
        )
        or (
            not c.legacy
            and (mentions(r"低聚物|寡聚物|oligomer") or (not glyme and mentions(POLYETHER)))
        )
    )
    conjugated = mentions(
        r"共轭长度|共轭链|共轭高分子|共轭聚合物|聚噻吩|聚芴|polythiophene|polyfluorene|conjugat(?:ed|ion) length"
    )
    if (
        not c.legacy
        and (polymer or conjugated)
        and (
            c.has(
                r"发射|发光|荧光|激发态|光吸收|吸收谱|吸收光谱|紫外|可见光|激子|exciton|excited.state|fluorescen|emission|luminescen|optical absorption|\buv"
            )
            or (conjugated and c.has(r"吸收|absorption"))
        )
    ):
        return oligomer_spectra(c)
    if c.has(r"激子|exciton"):
        return exciton(c)
    surface = classify(c, cell=cell, polymer=polymer)
    crystal = bool(c.roles & {"surface", "bulk"}) or mentions(
        r"晶胞|晶体|晶面|(?<!非)周期|晶格|钙钛矿|石墨烯|金属表面|固体表面|二维材料|能带|态密度|"
        r"\b(?:mof|cof|pbc|slab|dos|pdos|bulk)\b|crystal|(?<!non-)(?<!non )\bperiodic|graphene|band structure|surface adsorption"
    )
    if not c.pre_v05 and mentions(PHONONS):
        crystal = True
        c.notes.append(
            "周期声子需另用收敛的超胞有限位移或密度泛函微扰理论，核实声学和规则、波矢网格和虚频色散。当前周期单点仅提供基线能量与力，不能按有限分子的刚体模式投影。"
        )
    if c.legacy:
        crystal = crystal or mentions("周期|periodic")
    elif (
        not polymer
        and mentions(r"薄膜|薄层|thin.film|nanofilm")
        and mentions(r"氧化[锌钛锡镓]|氧化物|半导体|oxide|semiconductor|\b(?:ZnO|TiO2|ITO|AZO)\b")
    ):
        crystal = True
    # A label such as “adsorption on a finite cluster” must not override
    # the stated model. Conversely a real cell cannot become a molecular job.
    periodic_text = (
        crystal
        or ("adsorbate" in c.roles and not (c.roles & {"complex", "polymer"}))
        or (
            not polymer
            and mentions(r"表面吸附|表面催化|吸附表面|固体材料|界面吸附|adsorption on|solid.state")
        )
    )
    if surface.kind in {"finite", "molecule"}:
        if (
            periodic_text
            and not cell
            and (surface.kind == "finite" or not (c.roles & {"bulk", "surface"}))
        ):
            c.blockers.append("有限模型与周期表面线索并存，请核对边界、截断和封端后单独规划。")
            periodic_text = False
    elif surface.kind:
        periodic_text = True
    if cell or periodic_text or solid_path:
        options = periodic(c, surface)
        if request_xtb:
            options[-1] = xtb_plan(
                c,
                "周期材料的分子模型边界",
                ["periodic DFT"],
                blocks=["周期目标不能直接用有限簇替代，请先定义截断、封端和嵌入。"],
            )
        return options
    if not c.legacy:
        if (
            c.elements & METALS
            or mentions(r"过渡金属|自旋交叉|transition metal|spin crossover")
            or (not c.pre_v04 and mentions(METAL_ION))
            or (mentions(EXCHANGE) and mentions(MULTI + r"|配位|配合物|桥联|ligand|complex"))
        ):
            options = metal(c)
            if request_xtb:
                options.append(
                    xtb_plan(
                        c,
                        "配位体系的初筛边界",
                        ["coordination chemistry"],
                        blocks=["当前路线不处理过渡金属配位或自旋排序。"],
                    )
                )
            return options
        if not c.pre_v05 and polymer and mentions(BULK_MODEL) and c.has(MODES):
            c.notes.append("体相聚合物需核实链间堆积、构象和相态，单个有限分子振型不足以代表体相。")
            return large(c, polymer=True)
        ion = ion_target(c)
        many = any(len(s["fragments"]) >= 3 for s in c.systems) or c.has(
            r"多片段|三聚体|多体作用|非加和|多体展开|trimer|many.body|multi.fragment|non.additiv"
        )
        if (
            not c.pre_v04
            and (ion or many or saddle or request_xtb)
            and (goals := _complex_goal(c, request_xtb=request_xtb))
        ):
            return goals
        if distance:
            return distance_options(c)
        if ion and (
            request_xtb
            or not c.has(
                r"氧化还原|电极电势|还原电位|氧化电位|电子转移|redox|electron transfer|reduction potential|oxidation potential|pka|酸解离"
            )
        ):
            return ionic(c)
        if many or (request_xtb and any(s["fragments"] for s in c.systems)):
            return cluster(c, xtb_first=request_xtb)
        if request_xtb or polymer or c.size > 80 or c.has(r"大体系|大分子|large (?:molecule|system)"):
            options = large(c, polymer=polymer)
            if not request_xtb and (not c.size or c.has(r"分子动力学|molecular dynamics|\bmd\b")):
                return options
            return finite(c, options, polymer=polymer)
    if polymer or c.size > 80 or mentions(r"大体系|分子动力学|molecular dynamics|\bmd\b|大分子"):
        return large(c, polymer=polymer)
    if c.elements & METALS or mentions(
        r"配位|配合物|过渡金属|金属络合|自旋交叉|transition metal|coordination|organometallic|metal complex|spin crossover"
    ):
        return metal(c)
    conformer = c.has(r"构象|布居|conformer|conformation|boltzmann")
    screening_plans = screening(c) if conformer else []
    molecular_checks(c)
    if goal := _specific_goal(c):
        return goal
    if c.has(r"溶剂效应|溶剂化|溶解自由能|solvation|solvent effect|\bsmd\b"):
        return solvation(c)
    if c.has(
        r"氢键|非共价|范德华|吸附|结合能|相互作用|团簇|多分子|二聚体|色散作用|反平衡|基组重叠|counterpoise|堆积|弱作用|"
        r"hydrogen.bond|h.bond|non.?covalent|binding|adsorp|adsorb|interaction|cluster|dimer|\bbsse\b|stacking"
    ):
        return interaction(c)
    if c.has(r"红外|拉曼|振动光谱|光谱|\bir\b|ftir|infrared|raman|vibrational spect"):
        return spectroscopy(c, "vibration")
    if (
        glyme
        and c.has(r"单点|\bsingle[- ]point\b")
        and not c.has(
            r"优化|松弛|频率|振动|热力学|自由能|optimi[sz]|relax|frequen|vibrat|thermodynam|free energy"
        )
    ):
        c.notes.append("只核对给定单分子构型的气相单点，不代表构象分布、溶液或聚合物体相。")
        return electronic(c)
    if conformer:
        return [*screening_plans, *geometry(c, "conformer")]
    if c.has(
        r"热力学|反应能|自由能|反应焓|焓变|熵变|酸碱|酸解离|pka|thermo|free energy|reaction energy|enthalpy|entropy"
    ):
        return geometry(c, "thermo")
    if c.has(
        r"极性|偶极|极化率|电荷|电子结构|轨道|静电势|电子密度|自旋|电离能|氧化还原|电子亲和|能隙|电势|"
        r"自由基|开壳层|顺磁|charge|electronic|orbital|spin|dipole|polar|radical|homo|lumo|redox|ionization|\b(?:esp|epr)\b"
    ):
        return electronic(c)
    if (
        mentions(r"水二聚|water dimer")
        or "complex" in c.roles
        or any(s["fragments"] for s in c.systems)
    ):
        return interaction(c)
    if c.has(
        r"几何|结构|优化|频率|振动|键长|键角|稳定性|geometry|optimization|optimisation|structure|frequen|vibration|stability"
    ):
        return geometry(c, "geometry")
    if c.unrestricted or c.has(r"单点|single.point|阴离子|负离子|阳离子|anion|cation|能量|energy"):
        return electronic(c)
    return clarify(c)


def propose_plans(project: dict) -> list[dict]:
    return plans(context(project))


def xtb_ready(project: dict) -> bool:
    """Re-evaluate the current inputs, never a stored flag or executable path."""
    try:
        return any(p["id"] == "xtb-gfn2" and p["ready"] for p in propose_plans(project))
    except (TypeError, ValueError, OverflowError):
        return False
