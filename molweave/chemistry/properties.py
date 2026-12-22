"""Property-specific references, prerequisites and limits beyond geometry optimization."""

from .molecular import (
    MINIMUM,
    PLUS,
    THERMO,
    TRIPLE,
    WB,
    dft,
    formula,
    molecular_checks,
    reaction,
    spectroscopy,
)


def clarify(c):
    question = "请明确希望比较的可测量性质、候选机制、参照态和环境条件，再选择相应模型。"
    return [
        c.plan(
            "clarify-observable",
            "从实验信号明确目标",
            "待明确研究目标",
            "希望解释的是哪个信号？例如红外峰位、吸收波长、偶极矩或平衡常数。",
            "待确认观测量",
            "待指定模型",
            "待评估",
            "同一结构的不同实验量对应不同的理论响应。",
            ["仅有化学名称不能确定实验条件、电子态和参照。"],
            ["补充信号及单位、测量介质、温度与拟比较对象。", "在研究方向中填写具体性质后重新生成。"],
            [],
            blocks=[question],
        ),
        c.plan(
            "clarify-hypothesis",
            "从竞争机理明确目标",
            "待明确研究目标",
            "哪些候选过程需要区分？可注明可能的反应物、产物、吸附位点或构象。",
            "待确认物理过程",
            "待指定模型",
            "待评估",
            "热力学稳定性和动力学速率需要不同的参照与验证。",
            ["未知反应物和产物时不能推断路径或能垒。"],
            [
                "列出候选过程及判据，明确关心能量差、速率还是结构变化。",
                "提供匹配的体系与电荷、自旋和边界条件。",
            ],
            [],
            blocks=[question],
        ),
    ]


def bonding(c):
    notes = ["固定输入构型。检查点需在能保存 .chk 的授权环境中取得，只有日志时无法还原三维密度。"]
    nbo = dft(
        c,
        "bond-nbo",
        "局域轨道与供受体",
        "NBO 成键分析",
        "检查自然布居、成键轨道占据和供受体离域。",
        [
            "核对构象和自旋，用 Pop=NBO 请求 Gaussian 09 内置 NBO 3 分析。",
            "逐项核查自然电荷、孤对与反键轨道占据，比较同级二阶微扰稳定化指标和重叠情况。",
        ],
        ["NBO", "natural bond orbital", "electronic structure"],
        task="nbo",
        method="B3LYP",
        basis=PLUS,
        tradeoffs=["局域化依赖选定的电子结构和轨道表示，二阶项不能直接相加得到键能。"],
    )
    top = dft(
        c,
        "bond-qtaim",
        "密度拓扑与临界点",
        "QTAIM 分析",
        "由单点密度检查原子盆、键径与临界点。",
        [
            "在核对过的几何上求单点，用 formchk 转为格式化检查点，并另用支持 QTAIM 的程序。",
            "定位临界点，检验 Hessian 特征值和梯度残差，比较键临界点处密度及拉普拉斯量，复核盆积分电子数。",
        ],
        ["QTAIM", "electron density", "electronic structure"],
        task="sp",
        basis=TRIPLE,
        notes=notes,
        tradeoffs=["本输入只生成密度来源。存在键径不等于证明吸引或化学键强度。"],
    )
    nci = dft(
        c,
        "bond-nci",
        "非共价相互作用区域",
        "NCI 分析",
        "从密度和约化密度梯度定位弱接触。",
        [
            "单点后由格式化检查点另算密度、约化密度梯度 s 与密度 Hessian 的第二特征值 λ₂。",
            "用统一网格、密度截断和等值面绘制 s 与 sign(λ₂)ρ 的关系。比较不同网格和构象，回查对应接触。",
        ],
        ["NCI", "reduced density gradient", "noncovalent interaction"],
        task="sp",
        notes=notes,
        tradeoffs=["本输入只提供密度来源。NCI 色块不定量给出结合能，单一密度切片不能替代三维导数。"],
    )
    return (
        [top, nci, nbo]
        if c.has(r"qtaim|拓扑") and not c.has("nbo")
        else [nci, top, nbo]
        if c.has("nci|约化密度") and not c.has("nbo")
        else [nbo, top, nci]
    )


def rates(c):
    plans = reaction(c)
    for p in plans:
        p["title"] = (
            "速率与同位素效应 · " + p["title"]
            if c.has("同位素|isotope|kie")
            else "反应速率 · " + p["title"]
        )
        p["direction"] = "反应速率与过渡态理论"
        p["keywords"] += ["reaction kinetics", "transition state theory"]
        p["steps"] += [
            "按反应级数统一浓度和时间单位。单分子近似用 k = κ(k_BT/h) exp(−ΔG‡/RT)，双分子需标准浓度因子。",
            "比较不同温度及竞争路径的速率；检验扩散、回穿和隧穿对传输系数 κ 的影响。",
        ]
        p["warnings"].append(
            "仅生成驻点和路径相关输入。需另给温度、标准态、反应级数和传输模型后计算速率。"
        )
        if c.has("同位素|isotope|kie"):
            p["keywords"].append("kinetic isotope effect")
            p["steps"].append(
                "明确取代原子和同位素质量，在同一电子势能面用相同 Hessian 分别重做质量加权振动与热分析。比较 k轻/k重，并检查隧穿敏感性。"
            )
            p["warnings"].append("未指定质量和位点，不自动生成同位素频率任务。")
    return plans


def acid(c):
    words = ["pKa", "deprotonation", "solvation free energy", "thermochemistry"]
    blocks = []
    if not c.solvent:
        blocks.append("需指定溶剂和温度，并明确解离级次与质子化微态")

    def conjugates(a, b):
        acid_formula = formula(a["atoms"])
        acid_formula["H"] -= 1
        return acid_formula == formula(b["atoms"]) and (a["charge"] or 0) == (b["charge"] or 0) + 1

    if not any(conjugates(a, b) for a in c.systems for b in c.systems):
        blocks.append("需输入相差一个 H⁺ 的酸和共轭碱，核对结构、电荷、去质子化位点和微态")
    steps = ["枚举互变异构体和逐级解离微态，使用相同温度、溶剂和标准态。", MINIMUM, THERMO]
    return [
        dft(
            c,
            "pka-relative",
            "同系参比的相对酸度",
            "酸碱解离常数 pKa",
            "用已知 pKa 的同类参比抵消质子溶剂化及部分系统误差。",
            [
                *steps,
                "比较 HA + B⁻ → A⁻ + HB。pKa(HA) = pKa(HB) + ΔG交换/(RT ln 10)，核对参比酸的实验条件。",
            ],
            words,
            blocks=blocks,
            notes=["缺少同介质的参比酸、共轭碱或实测 pKa 时，仅能完成已有物种的优化与热校正。"],
            tradeoffs=["连续介质难以反映离子配对；多元酸的微观与宏观解离常数不能混用。"],
        ),
        dft(
            c,
            "pka-cycle",
            "气相与溶液的热力学循环",
            "酸碱解离常数 pKa",
            "对已有酸碱对成对求气相和 SMD 单点，估计溶剂化修正。",
            [
                *steps,
                "合并气相去质子化自由能和溶剂化差，注明质子自由能约定及标准态转换。用 ΔG解离/(RT ln 10) 得到 pKa。",
            ],
            words,
            task="solvation",
            basis=TRIPLE,
            blocks=blocks,
            notes=["只输出两相单点，需另做极小值验证、热校正并选取一致的质子参照。"],
            tradeoffs=["对质子参照和第一溶剂壳层高度敏感，应与已知同系物对照。"],
        )
        | {"continuum": "SMD"},
    ]


def redox(c):
    words = ["redox potential", "electron transfer", "solvation free energy"]
    pairs = [
        (a, b)
        for a in c.systems
        for b in c.systems
        if a["atoms"]
        and formula(a["atoms"]) == formula(b["atoms"])
        and (a["charge"] or 0) > (b["charge"] or 0)
    ]
    blocks = [] if pairs else ["需有相同组成且电荷不同的氧化态和还原态，核实电子数与各自多重度"]
    if not c.solvent:
        blocks.append("需给定溶液介质和参比电极。气相电离能不能直接换算电极电势。")
    return [
        dft(
            c,
            "redox-cycle",
            "绝热还原电势与参比校准",
            "氧化还原电位与电子转移",
            "在相同连续介质模型中比较各电荷态的松弛结构和自由能。",
            [
                "核实还原半反应 Ox + n e⁻ → Red，检查质子耦合及离子配对。",
                MINIMUM,
                THERMO,
                "以同条件参比构建配平的交换反应，从 ΔE电位 = −ΔG交换/(nF) 换算相对电势。",
            ],
            words,
            blocks=blocks,
            notes=["只计算已有电荷态，电极标尺和参比数据需另给。"],
            tradeoffs=["连续介质忽略具体电极界面，溶剂重组和反离子可能改变排序。"],
        ),
        dft(
            c,
            "redox-reorg",
            "四点法与内重组能",
            "氧化还原电位与电子转移",
            "在两套优化几何分别计算氧化态、还原态，分离几何重组的代价。",
            [
                "准备两套几何与两种电子态的四个组合，保持相同原子顺序、介质和自旋定义。",
                "逐个态用异态几何能减自身最低点能。评估两条势能面的曲率，不对非等价反应盲目求和。",
                "另需外球重组能、反应驱动力和电子耦合才能估算非绝热转移速率。",
            ],
            [*words, "reorganization energy"],
            task="sp",
            basis=TRIPLE,
            blocks=blocks,
            notes=["仅生成已提供组合的固定几何单点，不自动复制几何或修改电子态。"],
            tradeoffs=["平衡连续介质单点不能直接描述垂直过程中的慢溶剂极化。"],
        ),
    ]


def emission(c):
    plans = spectroscopy(c, "td")
    for plan in plans:
        plan["direction"] = "激发态弛豫与荧光"
        plan["keywords"] += ["fluorescence", "excited state relaxation"]
        plan["summary"] = "先求垂直吸收，按跃迁性质追踪发射态，再比较弛豫前后的能量与振子强度。"
        plan["steps"] += [
            "确认发射态后再以 TD 的 Root 指定目标根，逐步核对态交换及电荷转移特征。分别考虑吸收和发射的非平衡溶剂响应。",
            "用激发态极小值上的能隙估算垂直发射，和垂直吸收以同一能量单位比较 Stokes 位移。",
        ]
        plan["tradeoffs"].append("单次垂直激发无法给出量子产率、非辐射速率或 0–0 发射能。")
    return plans


def exciton(c):
    words = ["exciton", "charge transfer", "excited state", "UV-Vis"]
    return [
        c.plan(
            "exciton-dimer",
            "分子对与电荷转移激发",
            "薄膜激子与光诱导电荷转移",
            "比较代表堆积构型中的局域激发和电荷转移态。",
            "TD-wB97XD",
            "6-311++G(d,p)",
            "高",
            "长程交换和弥散函数有利于检验空间分离的电子与空穴。",
            ["有限簇缺少长程介电屏蔽和能带色散，构型选择影响激子分裂。"],
            [
                "准备单体、不同堆积与环境模型。",
                "比较跃迁密度、自然跃迁轨道、电子空穴间距及激发能对簇尺寸的变化。",
            ],
            [*words, "TD-DFT"],
            blocks=["需提供可靠的堆积结构、嵌入边界和态追踪设置。"],
        ),
        c.plan(
            "exciton-bse",
            "周期准粒子与电子空穴耦合",
            "薄膜激子与光诱导电荷转移",
            "用准粒子带隙与光学吸收边比较激子束缚。",
            "GW / BSE",
            "平面波与匹配的赝势",
            "很高",
            "GW 修正准粒子能量，Bethe–Salpeter 方程显式处理电子空穴相互作用。",
            ["结果依赖屏蔽模型、起始点和维度；需区分暗态及明亮吸收边。"],
            [
                "核实周期薄膜结构、真空层和库仑截断。",
                "收敛 k 网格、空带数和介电矩阵截断，比较光学谱及激子空间分布。",
            ],
            [*words, "Bethe-Salpeter equation"],
            blocks=["需晶胞、赝势和支持 GW/BSE 的外部程序。"],
        ),
    ]


def oligomer_spectra(c):
    """Compare finite chain lengths without implying automatic excited-state relaxation."""
    film = exciton(c)[1]
    molecular_checks(c)
    if any(
        s["periodic"] or s["cell"] or s["format"] in ("cif", "poscar") for s in c.systems
    ) or c.roles & {"surface", "bulk"}:
        c.blockers.append("请另建有限、封端的寡聚体序列。周期晶胞或板层不能直接作为分子 TD-DFT 输入。")
    if c.unrestricted:
        c.blockers.append(
            "本单重激发模板只覆盖闭壳层基态。掺杂极化子或自由基需另行检查自旋和激发态模型。"
        )
    if any(s["atoms"] and len(s["atoms"]) < 3 for s in c.systems):
        c.blockers.append("请提供完整的重复单元与封端，当前坐标不足以描述共轭链段。")
    target = "共轭长度、激发态结构与吸收发射"
    words = [
        "TD-DFT",
        "UV-Vis",
        "excited state",
        "fluorescence",
        "conjugated polymer",
        "oligomer",
        "polymer",
    ]
    steps = [
        "建立同端基、同立构、同介质的封端寡聚体链长序列，例如 n = 2、4、6，再按收敛性加长。逐一标记重复单元数、取代和扭转，勿把名义链长当作有效共轭长度。",
        "先筛选扭转构象，逐一优化 S₀ 并核验无真实虚频。构象筛查只提供输入。保持方法、基组与展宽可比，按构象权重汇总光谱。",
        "在基态几何 R₀ 上计算垂直吸收 Eₙ(R₀) − E₀(R₀) 和振子强度。以 10 个单重态起步，加根至覆盖同一能窗。用自然跃迁轨道、跃迁密度区分暗态、亮态与电荷转移态。",
        "另选实际发射态逐步跟踪根并优化至 R*，在每步检查态交换及电子空穴分布。复核激发态极小值，比较键长交替、平面化和激发局域长度。",
        "在 R* 求垂直发射 E发射态(R*) − E₀(R*)。统一以 eV 比较吸收与发射及 Stokes 位移，分别考虑溶剂非平衡响应。0–0 能量需两态极小值和零点修正。",
        "逐段检查峰能、强度和局域范围是否饱和，增加链长并改变端基复核。对比相同介质和聚集状态的实验光谱，避免仅靠短链线性外推。",
    ]
    notes = [
        "仅为给定几何生成基态上的垂直吸收输入。不会自动造链、松弛基态或激发态、求发射谱或量子产率。"
    ]
    if len(c.systems) < 2:
        notes.append("一份结构只能给单个长度的吸收起点。需再提供不同长度的可比模型才能判断长度效应。")
    plans = [
        dft(
            c,
            "oligomer-" + method.lower(),
            title,
            target,
            "比较同端基寡聚体的低能吸收、发射态弛豫和共轭长度饱和趋势。",
            [*steps, control],
            words,
            method=method,
            basis=PLUS,
            task="td",
            notes=notes,
            reason=reason,
            tradeoffs=[
                "固定几何吸收不等于发射。孤立短链缺少链间堆积和长程屏蔽，强双激发或近简并时需多参考方法复核。",
                limitation,
            ],
        )
        for method, title, reason, control, limitation in (
            (
                WB,
                "寡聚体链长序列 · 长程修正 TD-DFT",
                "长程交换可减轻沿共轭链过度离域的风险。先用双分裂基组控制链长序列的成本。",
                "选短链和接近饱和的代表长度，以 6-311++G(d,p) 复核吸收峰排序、弥散函数线性相关和端基偏差。",
                "固定长程交换参数未按具体聚合物或环境标定，应检查电荷转移激发能的系统误差。",
            ),
            (
                "B3LYP",
                "相同链长与基组 · TD-B3LYP 对照",
                "以同一基组和几何只改变泛函，便于检验较局域跃迁的敏感性。",
                "先在统一几何上对照相同态，再分别松弛，区分泛函误差与构象差异。",
                "长链或电荷转移态可能过度离域、能量偏低，不宜单独外推长链极限。",
            ),
        )
    ]
    # GW/BSE is a manual film alternative. It also needs a complete periodic model.
    film["direction"] = "链间堆积对薄膜吸收的影响"
    film["keywords"] += ["conjugated polymer", "polymer"]
    film["tradeoffs"].append(
        "周期吸收不能替代有限链发射态的几何弛豫。需按相同光学环境区分链长与堆积效应。"
    )
    return [*plans, film]
