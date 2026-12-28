"""Finite-system recipes. Statements here describe intended observables, never measurements."""

from collections import Counter

from .context import MAIN, Context, groups_ok, is_water, members

WB = "wB97XD"
SMALL = "6-31G(d,p)"
PLUS = "6-31++G(d,p)"
TRIPLE = "6-311++G(d,p)"
MINIMUM = "以同级 Opt=Tight 和 Freq 优化并核查极小值。要求优化收敛、无真实虚频，软模需检查振型并加密网格复算。"
THERMO = "注明温度、压力与标准态。谐振子近似对低频熵敏感，比较准谐处理并评估简并度、构象权重。"
CP_STEPS = [
    "固定同一组复合物坐标。按片段编号在复合物全基组计算各片段，另算各自基组的冻结片段。",
    "ΔE未校正 = E(AB) − ΣE(片段自身基组)。ΔE_CP = E(AB) − ΣE(含其余虚基函数的片段)。负值表示该构型下吸引。",
    "用 ΔE_CP − ΔE未校正 核对 BSSE。Gaussian 的 counterpoise corrected energy 是校正后总能，仍须减去冻结片段自身基组能。",
    "结合能还须加入各片段相对独立极小值的形变能。ΔG 另计零点、热、熵、溶剂及标准态项。",
]
WHY = {
    WB: "长程修正交换降低远距离电荷离域误差，内置经验色散可描述较弱的接触，无需叠加 D3。",
    "B3LYP": "全局杂化交换适合作常见共价骨架和局域振动基线，便于与既有同级结果比较。",
    "PBE1PBE": "PBE0 混入 25% 精确交换，可检验局域电子结构对泛函选择的敏感性。",
}
BASIS = {
    SMALL: "价层双分裂加重原子 d 和氢 p 极化函数，成本适中，缺弥散函数。",
    PLUS: "双分裂价层及 d,p 极化函数允许键区变形，重原子和氢上的弥散函数描述密度尾部。",
    TRIPLE: "三分裂价层提高径向弹性，弥散与极化函数改善密度响应，代价是矩阵增大及线性相关风险。",
}


def molecular_checks(c: Context, *, elements=MAIN):
    if any(abs(s["charge"] or 0) > 100 or (s["multiplicity"] or 0) > 100 for s in c.systems):
        c.blockers.append("请核对电荷和多重度，超出本地分子计算的范围。")
    if c.elements - elements:
        c.blockers.append(
            "本组 G09 分子模板未核对元素 "
            + "、".join(sorted(c.elements - elements))
            + " 的基组适配，请改用已核对的全电子基组或匹配 ECP。"
        )
    if c.size > 80:
        c.blockers.append("超过本地分子模板 80 原子预算，需评估基函数数目、内存和导数开销")
    if c.anion:
        c.notes.append(
            "负离子需弥散函数。检查电子是否束缚和基组线性相关，比较垂直脱附能，防止人为束缚。"
        )
    if c.unrestricted:
        c.notes.append(
            "对多重度 M>1 使用非限制解。检查 ⟨S²⟩ 与 S(S+1) 的偏差，S=(M−1)/2。对比自旋态与波函数稳定性。"
        )
    if c.has(r"双自由基|开壳层单重态|biradical|diradical|open.shell singlet"):
        c.blockers.append("需另建破缺对称与多参考波函数，常规单行列式无法确定开壳层单重态")
    if c.has("双重态|doublet") and not any(s["multiplicity"] == 2 for s in c.systems):
        c.blockers.append("研究方向中的双重态与体系多重度不符，请明确电子态。")
    if c.has("三重态|triplet") and not any(s["multiplicity"] == 3 for s in c.systems):
        c.blockers.append("本模板未指定三重态计算，请先核实目标态和多重度。")
    if c.has(r"自由基|开壳层|radical|open.shell") and not c.unrestricted:
        c.blockers.append("研究自由基需明确开壳层电荷和多重度，不能用缺省单重态替代")
    if c.has(r"阳离子|正离子|\bcation\b") and not any((s["charge"] or 0) > 0 for s in c.systems):
        c.blockers.append("研究阳离子需确认正电荷和多重度")
    if c.has(r"阴离子|负离子|\banion\b") and not c.anion:
        c.blockers.append("研究阴离子需确认相应体系的负电荷和自旋多重度")
    if any(s["role"] == "ts" and s["format"] not in ("xyz", "pdb") for s in c.systems):
        c.blockers.append("过渡态初猜须提交沿目标反应坐标检查过的 XYZ 或 PDB，不能使用 SMILES 平衡构象")


def dft(
    c,
    ident,
    title,
    direction,
    summary,
    steps,
    words,
    *,
    task="opt",
    method=WB,
    basis=PLUS,
    blocks=(),
    notes=(),
    tradeoffs=(),
    reason="",
):
    problems, advice = list(blocks), list(notes)
    if task in ("opt", "raman", "ts", "qst2") and any(len(s["atoms"]) == 1 for s in c.systems):
        problems.append("单原子无分子振动与内部几何自由度，应改作单点或原子热力学参照")
    if c.anion and basis == SMALL:
        basis = PLUS
    if c.solvent and task != "solvation":
        advice.append(f"使用 IEFPCM（{c.solvent}）连续介质近似，不含具体溶剂分子、离子配对或特殊氢键。")
    if c.solvent == "" and task != "solvation":
        advice.append("按气相处理。若需溶液性质，请指定溶剂并统一所有参照态。")
    limits = list(tradeoffs)
    if method != WB:
        limits.append("未显式补偿长程色散，弱接触与卷曲构象的相对能可能失真。")
    if task in ("opt", "raman", "ts", "qst2"):
        advice.append("采用 Tight SCF 和 UltraFine 积分网格。频率须与驻点使用同一方法、基组和介质。")
    return c.plan(
        ident,
        title,
        direction,
        summary,
        method,
        basis,
        "高" if basis == TRIPLE or task in ("ts", "qst2") else "中",
        WHY[method] + BASIS[basis] + reason,
        limits,
        steps,
        [*words, "density functional theory", method],
        blocks=problems,
        notes=advice,
        engines=["gaussian"],
        task=task,
    )


def formula(atoms):
    return Counter(a["element"] for a in atoms)


def fragment_states(c):
    """Only infer neutral singlets in water clusters. Other states need explicit references."""
    main = [s for s in c.systems if s["role"] != "fragment"]
    refs = [s for s in c.systems if s["role"] == "fragment"]
    if len(main) != 1 or not groups_ok(main[0]):
        return [], "需一份完整复合物几何和覆盖所有原子的至少两个分组，不能通过分别平移单体构造"
    s = main[0]
    groups = [members(s, g) for g in s["fragments"]]
    if s["multiplicity"] != 1:
        return [], "开壳层片段耦合需专门指定总自旋和片段态，不能套用闭壳层 CP"
    if not refs and s["charge"] == 0 and all(is_water(g) for g in groups):
        return [(0, 1)] * len(groups), ""
    if len(refs) != len(groups):
        return (
            [],
            "片段电荷与自旋未知。请按分组顺序另附各片段体系（角色 fragment），确认组成、电荷与多重度",
        )
    if any(
        r["multiplicity"] != 1 or r["charge"] is None or formula(r["atoms"]) != formula(g)
        for r, g in zip(refs, groups)
    ):
        return [], "请核对片段次序、原子组成及电荷，当前 CP 模板只处理全部为单重态的片段"
    if sum(r["charge"] for r in refs) != s["charge"]:
        return [], "各片段电荷之和与复合物电荷不符"
    return [(r["charge"], 1) for r in refs], ""


def hf(c, words, interaction=False):
    s = c.systems[0]
    fragmented = bool(s["fragments"])
    blocks = []
    if c.solvent or c.anion or c.unrestricted or len(c.systems) != 1 or s["charge"] != 0 or c.size > 12:
        blocks.append("此教学对照仅用于单个气相中性闭壳层小体系（至多 12 个原子）")
    if fragmented:
        states, issue = fragment_states(c)
        if issue:
            blocks.append(issue)
        elif len(states) != 2:
            blocks.append("教学对照只处理两个中性单重态片段")
    notes = ["教学对照，不可替代色散修正、优化、频率或收敛基组下的计算。"]
    if fragmented:
        notes.append("按两组水分子组成与 O–H 距离采用中性单重态，须核对质子转移与片段分组。")
    elif interaction:
        notes.append("未指定分片，只给整体总能。相互作用能需补充分组及片段态后重新建立项目。")
    return c.plan(
        "hf-sto3g",
        "HF 最小基组教学对照",
        "固定几何单点",
        "在原始几何核对复合物与两片段能量差和 BSSE。"
        if fragmented
        else "只核对输入几何上的 SCF 总能。",
        "HF",
        "STO-3G",
        "低",
        "最小基组和单行列式可快速检查电子数、单位与能量差符号。",
        ["HF 缺少动态相关和色散。极小基组缺少极化、弥散自由度，CP 也不能恢复这些缺失。"],
        CP_STEPS
        if fragmented
        else ["固定坐标检查电荷、多重度。", "确认 SCF 收敛，记录总能 Eh，不能由单点判定稳定构型。"],
        [*words, "Hartree-Fock", "STO-3G"],
        engines=["gaussian", "pyscf"],
        blocks=blocks,
        task="cp" if fragmented else "sp",
        notes=notes,
    )


def pbe0(c, words):
    s = c.systems[0]
    blocks, notes = [], []
    if c.size > 24:
        blocks.append("PySCF 这条路线限每个体系 24 原子以内，请改用较小模型或另行评估资源。")
    if c.solvent or c.anion or len(c.systems) != 1:
        blocks.append("此 PBE0 方案限单个气相体系。阴离子需改用含弥散函数的基组。")
    steps = [
        "固定输入几何。PySCF 使用 3 级积分网格，SCF 收敛阈值 10⁻¹⁰，最多 80 轮。检查收敛并改变网格复核。"
    ]
    if s["fragments"]:
        states, issue = fragment_states(c)
        if issue or not 2 <= len(states) <= 8 or s["charge"] or len(c.systems) != 1:
            blocks.append("当前 PySCF 片段态仅覆盖 2–8 个中性单重态水分子，请核对分组及 O–H 距离。")
        steps += [CP_STEPS[0], CP_STEPS[1], "用 ΔE_CP − ΔE未校正 核对 BSSE。", CP_STEPS[3]]
        notes.append("通过分片组成和 O–H 距离核验后，按中性单重态水分子分解，请确认没有质子转移。")
    else:
        steps.append("只读取输入构型的总能，不能据此判断稳定性、相互作用能或动力学。")
        notes.append("没有片段，单点只给整体总能。")
    if c.has(r"静电势|\besp\b|electrostatic potential") and not c.unrestricted and s["charge"] == 0:
        steps.append(
            "若需等密度面上的静电势，在“计算与导入”单独点“预览表面静电势”。"
            "仅支持符合该入口限制的气相闭壳层体系，需另行核对并授权。"
        )
    return c.plan(
        "pbe0-svp",
        "PBE0 固定几何与反平衡校正" if s["fragments"] else "PBE0 固定几何单点",
        "相互作用与 BSSE" if s["fragments"] else "固定几何电子能",
        "在相同坐标上分别计算复合物、单体和带虚基函数的单体能量。"
        if s["fragments"]
        else "以杂化泛函检查当前构型的电子能。",
        "PBE0",
        "def2-SVP",
        "中",
        "25% 精确交换配合 PBE 相关，双 ζ 极化基组可描述密度形变，适于初筛与方法交叉比较。",
        [
            "未加长程色散，基组不含弥散函数。弱结合和远距离相互作用需用含色散方法和更大弥散基组复核。",
            "固定几何的电子能不包含结构松弛、零点及热校正。",
        ],
        steps,
        [*words, "PBE0", "def2-SVP", *(["counterpoise", "BSSE"] if s["fragments"] else [])],
        engines=["pyscf"],
        blocks=blocks,
        notes=notes,
        task="pyscf-cp" if s["fragments"] else "pyscf-sp",
    )


def interaction(c):
    if (
        c.has("水二聚体|water dimer", all_text=True)
        and len(c.systems) == 1
        and c.systems[0]["atoms"]
        and formula(c.systems[0]["atoms"]) != Counter(H=4, O=2)
    ):
        c.blockers.append("水二聚体需完整的两份水分子及相对几何，请核对化学计量和输入结构。")
    hb = c.has(r"氢键|水二聚|hydrogen.bond|h.bond|water dimer", all_text=True)
    words = (["hydrogen bond"] if hb else []) + ["noncovalent interaction"]
    is_ads = c.has("吸附|adsorp|adsorb")
    if is_ads:
        words += ["adsorption"]
    if c.has("簇|cluster") or any(len(s["fragments"]) > 2 for s in c.systems):
        words += ["molecular cluster"]
    target = "氢键与相互作用能" if hb else ("有限簇吸附" if is_ads else "非共价相互作用与簇")
    states, issue = fragment_states(c)
    blocks = [issue] if issue else []
    if c.solvent:
        blocks.append("此 CP 模板仅处理气相。溶液中复合物与片段空腔不同，需定义一致的溶剂化循环")
    if c.size > 32:
        blocks.append("超过本地 MP2 模板 32 原子预算，请采用局域相关或缩小片段并评估边界影响")
    if len(states) > 6:
        blocks.append("超过本地 CP 模板的六片段预算，需先定义多体展开和参照")
    cp_notes = [
        "水片段依 O–H 几何和组成按中性单重态处理，请核验是否有质子转移。"
        if not issue and len(c.systems) == 1
        else "若有片段参照，仅用其组成及电子态。冻结坐标严格取自复合物。"
    ]
    opt = dft(
        c,
        "binding-wb97xd",
        "含色散的几何与振动",
        "非共价结构与频移",
        "定位可能的结合构型，检查接触距离和振动变化。",
        [
            "准备多种取向及独立单体，核对质子化、分片和几何。",
            MINIMUM,
            "比较供体–氢–受体角、接触距离及同级单体相应振型。频移方向本身不足以判定氢键。"
            if hb
            else "比较不同构型的接触距离与相对能，簇应检查多体非加和效应。",
            "分别松弛复合物和参照。E结合 = E复合物 − ΣE独立片段，另在复合物构型评估 BSSE。",
            THERMO,
        ],
        words,
        notes=["当前优化面未经 CP 校正。缺独立片段时仅能分析所给结构。"],
        tradeoffs=["浅势能面可能有多个极小值，单一初猜不能建立完整构象分布。"],
        blocks=["请先提供复合物三维几何，不能从孤立片段推断相对取向"]
        if c.roles <= {"fragment", "adsorbate"}
        else [],
    )
    cp = c.plan(
        "mp2-cp",
        "冻结几何的 MP2 反平衡校正",
        target,
        "在给定几何上区分基组重叠误差与相互作用。",
        "MP2",
        "aug-cc-pVDZ",
        "高",
        "二阶相关包含部分色散，相关一致双 ζ 基组的弥散函数补足远端密度。Counterpoise 评估借用对方基函数的误差。",
        ["常规 MP2 约五次方标度，对 π 堆积可能过结合。需以更大基组复核，近简并态不适用。"],
        CP_STEPS,
        [*words, "MP2", "counterpoise", "BSSE"],
        engines=["gaussian"],
        blocks=blocks,
        notes=cp_notes,
        task="cp",
    )
    cp["system_ids"] = [s["id"] for s in c.systems if s["role"] != "fragment"] or cp["system_ids"]
    if (
        len(c.systems) == 1
        and c.size <= 12
        and not c.solvent
        and not c.anion
        and not c.unrestricted
        and (not c.systems[0]["fragments"] or len(states) == 2)
        and c.systems[0]["charge"] == 0
    ):
        return [cp if c.has("MP2") else opt, pbe0(c, words), hf(c, words, True)]
    if len(c.systems) == 1 and not c.solvent and not c.anion and states:
        return [opt, cp, pbe0(c, words)]
    high = dft(
        c,
        "binding-tz",
        "弥散三分裂基组复核",
        target,
        "在所给构型比较电子能对价层径向自由度的敏感性。",
        [
            "输入同一套已优化的复合物与单体构型。",
            "逐份固定几何求能。只在相同介质与方法下作能量差，另检验 BSSE。",
        ],
        words,
        task="sp",
        basis=TRIPLE,
        tradeoffs=["无几何松弛、频率和反平衡校正，单一复合物总能不足以求结合能。"],
    )
    return [opt, cp, high]


def reaction(c):
    roles = {
        role: [s for s in c.systems if s["role"] == role] for role in ("ts", "reactant", "product")
    }
    r, p, t = roles["reactant"], roles["product"], roles["ts"]
    common, ts_blocks = [], []

    def composition(group):
        return (formula(a for s in group for a in s["atoms"]), sum(s["charge"] or 0 for s in group))

    if any(s["role"] not in roles for s in c.systems):
        common.append("请将各体系标为反应物、产物或过渡态（ts），当前路线不自动分配反应角色")
    if any(0 < len(s["atoms"]) < 3 for s in c.systems if s["role"] == "ts"):
        ts_blocks.append("此鞍点搜索模板限至少三原子的分子体系")
    if len(t) != 1:
        ts_blocks.append("需提供一个接近目标鞍点的过渡态初猜（角色 ts），不可将反应物当作过渡态")
    sides = [side for side in (r, p, t) if side]
    if sides and any(composition(side) != composition(sides[0]) for side in sides):
        common.append("两端与过渡态的元素组成或总电荷不守恒，检查缺失物种和化学计量")
    if any(len(side) > 1 and any(s["multiplicity"] != 1 for s in side) for side in sides):
        common.append("多开壳层物种需要确认自旋耦合，不能自动指定绝热路径")
    if len({side[0]["multiplicity"] for side in sides}) > 1:
        common.append("多重度随反应变化，需要评估自旋交叉和最低能交叉点，单一 IRC 不适用")
    steps = [
        "同级优化反应物和产物，各极小值应无真实虚频。用靠近成键、断键区域的几何启动 Opt=(TS,CalcFC,Tight)。",
        "过渡态须恰有一个虚频，并确认振型沿目标反应坐标。错误模式、多个虚频或优化未收敛均应重新搜索。",
        "核验后从频率检查点的两份副本分别沿正反向 IRC 追踪，必要时延长路径。再优化两端并复核结构和频率。",
        "用 ΔG‡ = G过渡态 − ΣG反应物。说明参照是预复合物还是分离物种，分别给出电子、零点和热校正。",
        THERMO,
    ]
    notes = [
        "IRC 输入需人工核验虚频后再使用，正向未必通向产物。",
        "用下载的过渡态输入在能保存 .chk 的授权环境中运行。若当前执行器只返回日志，须在本地重算以保留检查点。",
    ]
    if not r or not p:
        notes.append("缺少反应物或产物参照时只能检验鞍点，还不能确认反应连通性和双向能垒。")
    words = ["transition state", "intrinsic reaction coordinate", "reaction barrier"]
    plans = [
        dft(
            c,
            "ts-" + method.lower(),
            title,
            "反应能垒与过渡态",
            "定位一阶鞍点并通过 IRC 核实连通性。",
            steps,
            words,
            task="ts",
            method=method,
            basis=basis,
            blocks=common + ts_blocks,
            notes=notes,
            tradeoffs=["单一鞍点无法排除竞争路径。隧穿、扩散控制与多参考效应需另评估。"],
        )
        for method, basis, title in (
            (WB, PLUS, "含色散过渡态搜索与 IRC"),
            ("PBE1PBE", TRIPLE, "PBE0 三分裂基组复核"),
        )
    ]
    if not t:
        blocks = common[:]
        if (
            len(r) != 1
            or len(p) != 1
            or [a["element"] for a in r[0]["atoms"]] != [a["element"] for a in p[0]["atoms"]]
        ):
            blocks.append("QST2 需要反应物和产物各一套完整几何，逐原子顺序相同。请提供人工映射后的 XYZ")
        elif r[0]["format"] != "xyz" or p[0]["format"] != "xyz":
            blocks.append("不能由自动加氢顺序推定原子映射，请按相同原子次序分别提供两端 XYZ")
        elif r[0]["atoms"] == p[0]["atoms"] or len(r[0]["atoms"]) < 3:
            blocks.append("QST2 需要两份不同的已映射端点几何，本模板限至少三原子的分子体系")
        plans.append(
            dft(
                c,
                "ts-qst2",
                "从两端插值寻找过渡态",
                "反应能垒与过渡态",
                "已有明确原子映射的两端时，以 QST2 插值和同步转变搜索补足初猜。",
                [
                    "先核对两端的原子对应，尤其是同元素原子与转移氢。再以 Opt=QST2 建立鞍点初猜并优化。",
                    *steps[1:],
                ],
                words,
                task="qst2",
                notes=[*notes, "仅能检查元素顺序，须人工复核逐原子映射和两端是否为相应极小值。"],
                blocks=blocks,
                tradeoffs=["路径大幅重排或多步反应时，插值可能连接到错误的鞍点。"],
            )
        )
    return plans


def spectroscopy(c, kind):
    blocks, notes = [], []
    if kind in ("td", "nmr") and c.unrestricted:
        blocks.append("此激发态或屏蔽模板仅覆盖闭壳层单重态，需另行处理开壳层自旋污染与顺磁项")
    if kind == "td":
        target, task = "电子吸收与激发态", "td"
        summary = "在所给基态几何计算低能单重态的垂直激发能和振子强度。"
        words = ["UV-Vis", "TD-DFT", "excited state"]
        steps = [
            "使用已优化并通过频率检验的基态几何。以 10 个单重态起步，逐步增加直到覆盖目标能窗。",
            "比较激发能、振子强度及主要跃迁，按跃迁密度追踪态身份。展宽后对比实验波段并记录线形。",
            "电荷转移需对比长程修正，双激发或强多参考态另用波函数方法检验。",
        ]
        risks = ["垂直激发不含振动精细结构，不能代替发射或光化学反应路径。"]
        if c.has(r"荧光|发射|发光|fluorescen|emission"):
            steps += [
                "发射需进一步追踪目标根、优化激发态，并在该几何评估回到基态的垂直能差和溶剂响应。"
            ]
            notes.append("当前只输出吸收起点，未生成激发态松弛和发射任务。")
        choices = [("B3LYP", PLUS, "局域跃迁基线"), (WB, TRIPLE, "长程电荷转移复核")]
    elif kind == "nmr":
        target, task = "核磁共振与屏蔽张量", "nmr"
        summary = "以 GIAO 求输入几何的核屏蔽，建立与同级参照的差值。"
        words = ["NMR", "GIAO", "chemical shift"]
        steps = [
            "准备优化后的构象和对应核种的实测参照，例如 ¹H 或 ¹³C 的 TMS，统一介质和计算级别。",
            "核对原子归属，以 δ ≈ σ参照 − σ样品 估算化学位移。按温度布居平均快交换构象并报告参考尺度。",
        ]
        risks = ["绝对屏蔽不等于化学位移，未包含自旋耦合、交换动力学或重原子相对论效应。"]
        if "reference" not in c.roles:
            notes.append("未给参照体系，只输出屏蔽。")
        choices = [("B3LYP", PLUS, "GIAO 屏蔽筛选"), ("PBE1PBE", TRIPLE, "PBE0 屏蔽与基组复核")]
    else:
        raman = c.has("拉曼|raman")
        target, task = ("红外与拉曼振动光谱", "raman") if raman else ("振动频率与红外光谱", "opt")
        summary = "在同级极小值上获取谐振频率、红外强度" + ("和拉曼活性。" if raman else "。")
        words = ["infrared spectroscopy", "vibrational frequencies"] + (
            ["Raman spectroscopy"] if raman else []
        )
        steps = [
            MINIMUM,
            "非线性分子检查 3N−6 个振动模式，线性分子为 3N−5。按位移矢量指认峰，保留原始波数。",
            "经验缩放只用与该级别匹配的来源，写明展宽方式。比较溶剂、氢键和多个构象的影响。",
        ]
        if raman:
            steps += ["由极化率导数得到拉曼活性。与实验强度比较前需给出激光波长、温度和仪器响应。"]
        risks = ["谐近似可能高估伸缩频率，受氢键影响的宽峰和非谐共振需进一步验证。"]
        choices = [
            ("B3LYP", SMALL, "常规谐振光谱"),
            ("PBE1PBE" if raman else WB, TRIPLE, "扩展基组的振动复核"),
        ]
    if task in ("nmr", "td"):
        notes.append("固定输入几何，未自动优化。初猜结果仅用于筛查。")
    return [
        dft(
            c,
            kind + "-" + method.lower(),
            title,
            target,
            summary,
            steps,
            words,
            method=method,
            basis=basis,
            task=task,
            blocks=blocks,
            notes=notes,
            tradeoffs=risks,
        )
        for method, basis, title in choices
    ]


def solvation(c):
    blocks = [] if c.solvent else ["需明确目标溶剂，如水或乙腈，不能只凭研究方向猜测介质"]
    return [
        dft(
            c,
            "solvation-" + model.lower(),
            title,
            "溶剂效应与溶剂化自由能",
            "在同一输入几何生成气相和溶液两份独立单点，比较介质响应。",
            [
                "统一质子化和自旋，固定几何成对计算。比较溶液与气相的能量差、密度和偶极变化。",
                "读取与溶剂模型匹配的总能项，SMD 非静电贡献只计一次。几何松弛需另做两相优化和频率。",
                "注明标准态，核对 1 atm 与 1 mol/L 的转换。特异氢键或离子对需显式溶剂簇和构象采样。",
            ],
            ["solvation free energy", model],
            basis=basis,
            task="solvation",
            blocks=blocks,
            reason=why,
            notes=[f"溶液单点使用 {model}。" + (f"溶剂为 {c.solvent}。" if c.solvent else "")],
            tradeoffs=[risk],
        )
        | {"continuum": model}
        for model, title, basis, why, risk in (
            (
                "IEFPCM",
                "介电极化对照",
                PLUS,
                "连续极化反应场可分离介电环境效应。",
                "仅比较介电极化，能差不能直接作完整溶剂化自由能。",
            ),
            (
                "SMD",
                "含非静电项的连续介质",
                TRIPLE,
                "SMD 另含依赖溶剂与空腔表面的经验非静电项。",
                "需复核溶剂参数和模型适用域，单一构型不代表溶液系综。",
            ),
        )
    ]


def electronic(c):
    spin = c.unrestricted or c.has(r"自由基|自旋|开壳层|radical|spin|open.shell")
    redox = c.has(r"氧化还原|电极电势|电离能|电子亲和|redox|ionization|electron affinity")
    polar = c.has(r"极化率|polarizabil")
    words = ["electronic structure", "radical" if spin else "dipole moment", "charge distribution"]
    title = "自由基与自旋密度" if spin else ("静态极化率" if polar else "极性与电子结构")
    steps = [
        "固定输入几何。检查 SCF 收敛与波函数稳定性，统一构象、坐标取向和介质。",
        "对比前线轨道、偶极矩与原子布居。离子偶极依赖原点，须固定参照。基组敏感的 Mulliken 电荷仅供定性判断。",
    ]
    risks = ["轨道能隙不等于光学带隙或电离能，轨道图需从对应波函数另行导出。"]
    if spin:
        steps += ["分开跟踪 α 和 β 占据，复核自旋密度、⟨S²⟩ 与其他可行多重度，诊断破缺对称和强关联。"]
    if polar:
        steps += ["用 Polar 求静态极化率张量，比对主轴和迹的三分之一。核对单位与响应频率。"]
        words += ["polarizability"]
    if redox:
        title = "电荷态与氧化还原能"
        steps += [
            "ΔSCF 垂直能差需同一构型的两个电荷态。绝热能差则分别优化并做热校正。电势还需溶剂化循环、电子数和参比电极。"
        ]
        words += ["redox potential"]
        risks += ["只生成输入电荷态的单点，未提供成对状态和参比时不能报告电极电势。"]
    if c.has(r"静电势|esp\b|electrostatic potential"):
        steps += ["以同次计算的检查点在等电子密度面映射静电势，固定色标并说明单位。"]
    if c.has(r"\bepr\b|电子顺磁|超精细"):
        steps += ["若目标是 EPR，另用针对近核区的基组和自旋轨道处理验证超精细张量及 g 张量。"]
        risks += ["本单点只筛查自旋密度，不生成 EPR 谱。"]
    result = [
        dft(
            c,
            "electronic-" + method.lower(),
            name,
            title,
            "比较所给自旋态的密度、占据与分子响应。",
            steps,
            words,
            task="polar" if polar else "population",
            method=method,
            basis=basis,
            tradeoffs=risks,
        )
        for method, basis, name in (
            ("PBE1PBE", PLUS, "PBE0 密度筛查"),
            (WB, TRIPLE, "长程修正与弥散基组复核"),
        )
    ]

    if not c.solvent and not c.anion and len(c.systems) == 1:
        result.append(pbe0(c, words))
    return result


def geometry(c, kind):
    words, notes, blocks = ["geometry optimization", "vibrational frequencies"], [], []
    target = "分子结构与频率"
    steps = [MINIMUM, "比较键长、键角、二面角和偶极矩，检查优化是否改变了预期的连通关系。"]
    risks = ["局部极小值不保证是全局最低构象。"]
    if kind == "conformer":
        words += ["conformational analysis", "thermochemistry"]
        target = "构象热力学与布居"
        steps = [
            "系统采样可旋转键及氢键取向，按对称性去重。",
            MINIMUM,
            THERMO,
            "按相同组成、电荷、多重度比较 ΔG，以 pᵢ ∝ gᵢ exp(−ΔGᵢ/RT) 归一化，检查是否遗漏低能构象或重复计数。",
        ]
        notes += ["输入为单个构象，需另补不同初始构象后才可估算布居。"] if len(c.systems) == 1 else []
        if any(
            formula(s["atoms"]) != formula(c.systems[0]["atoms"])
            or (s["charge"], s["multiplicity"])
            != (c.systems[0]["charge"], c.systems[0]["multiplicity"])
            for s in c.systems
        ):
            blocks.append("构象比较需相同化学计量、电荷与自旋，并核对连接关系")
    elif kind == "thermo":
        words += ["thermochemistry", "reaction energy"]
        target = "热力学与反应自由能"
        steps += [
            THERMO,
            "按配平化学计量计算 ΣG产物 − ΣG反应物。缺少任一端时仅报告单体热校正，反应自由能不能给出速率。",
        ]
        reactants = [s for s in c.systems if s["role"] == "reactant"]
        products = [s for s in c.systems if s["role"] == "product"]
        if reactants and products:

            def totals(side):
                return (
                    formula(a for s in side for a in s["atoms"]),
                    sum(s["charge"] or 0 for s in side),
                )

            if totals(reactants) != totals(products):
                blocks.append("反应物和产物元素组成或电荷不守恒，须补足化学计量与遗漏物种")
        else:
            notes.append("尚未给齐两端。只能核验已给物种的频率和热校正，不计算反应自由能。")
    choices = (
        ((WB, PLUS, "含色散的构象优化"), (WB, TRIPLE, "三分裂价层再优化"))
        if kind == "conformer"
        else (("B3LYP", SMALL, "结构与谐频基线"), (WB, TRIPLE, "含色散的扩展基组优化"))
    )
    plans = [
        dft(
            c,
            kind + "-" + str(i),
            name,
            target,
            "逐一优化所给构型，在相同理论级别核验驻点与热校正。",
            steps,
            words,
            method=method,
            basis=basis,
            tradeoffs=risks,
            notes=notes,
            blocks=blocks,
        )
        for i, (method, basis, name) in enumerate(choices, 1)
    ]
    if (
        kind == "geometry"
        and len(c.systems) == 1
        and not c.unrestricted
        and c.systems[0]["charge"] == 0
        and 1 < c.size <= 12
        and not c.systems[0]["fragments"]
        and not c.solvent
    ):
        if c.size == 3 and is_water(c.systems[0]["atoms"]):
            plans = [plans[0], pbe0(c, ["electronic structure"]), hf(c, ["electronic structure"])]
        else:
            plans.append(pbe0(c, ["electronic structure"]))
    elif kind == "geometry" and len(c.systems) == 1 and not c.solvent and not c.anion:
        plans.append(pbe0(c, ["electronic structure"]))
    return plans
