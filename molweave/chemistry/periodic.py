"""CP2K Quickstep molecular-orbital/auxiliary-grid starting points, input generation."""

import math

import numpy as np

from .context import Context, position, valid_scalar
from .surface import Surface, study_card

# Joint entries in cp2k/data/{BASIS_MOLOPT,GTH_POTENTIALS}, selected main-group subset.
VALENCE = {
    "H": 1,
    "Li": 3,
    "Be": 4,
    "B": 3,
    "C": 4,
    "N": 5,
    "O": 6,
    "F": 7,
    "Na": 9,
    "Mg": 10,
    "Al": 3,
    "Si": 4,
    "P": 5,
    "S": 6,
    "Cl": 7,
    "K": 9,
    "Ca": 10,
    "Ge": 4,
    "As": 5,
    "Se": 6,
    "Br": 7,
}


def mesh(cell, spacing=0.32):
    # Rows are direct lattice vectors in Å. Reciprocal row norms in Å^-1.
    reciprocal = 2 * math.pi * np.linalg.inv(cell).T
    return [math.ceil(x / spacing) for x in np.linalg.norm(reciprocal, axis=1)]


def convergence(s, *, slab):
    """Distinguish the actual generated mesh from a suggested independent rerun."""
    cell = s["cell"]
    initial = "×".join(map(str, mesh(cell)))
    denser = "×".join(map(str, mesh(cell, spacing=0.24)))
    detail = (
        "请先确定真空法向，单独检验该方向仅取 Γ 的误差，再加密面内网格。"
        if slab
        else f"外部复算可先试 0.24 Å⁻¹ 对应的 {denser}，若网格相同需继续收紧。"
    )
    return f"{s['id']} 输入晶胞体积 {np.linalg.det(cell):.2f} Å³，初始网格 {initial}。{detail}"


def check_cell(s):
    name, cell = s["id"], s["cell"]
    if (
        not s["periodic"]
        or not isinstance(cell, list)
        or len(cell) != 3
        or not all(
            isinstance(row, list) and len(row) == 3 and all(valid_scalar(x) for x in row)
            for row in cell
        )
    ):
        return [f"{name} 缺少完整周期晶胞及展开后的原子，需提供 POSCAR 或解析通过的 CIF"]
    if np.linalg.det(cell) < 1e-4 or np.linalg.cond(cell) > 1000:
        return [f"{name} 晶胞须为非退化的右手晶格，请检查尺度与轴顺序"]
    if max(mesh(cell)) > 20:
        return [f"{name} 晶胞过窄或严重倾斜，需先复核单位和取向"]
    if len(s["atoms"]) > 512:
        return [f"{name} 超出本模板 512 原子预算，需另评估内存、超胞约化与采样方式"]
    if s["atoms"]:
        pos = np.array([position(a) for a in s["atoms"]])
        frac = pos @ np.linalg.inv(cell)
        for i in range(1, len(frac)):
            delta = frac[:i] - frac[i]
            if np.any(np.linalg.norm((delta - np.rint(delta)) @ cell, axis=1) < 0.35):
                return [f"{name} 检测到跨周期边界的原子重合或过近，检查重复位点、单位及占据"]
    return []


def periodic(c: Context, signal: Surface | None = None):
    signal = signal or Surface()
    adsorption = c.has("吸附|adsorp|adsorb|desorp|解吸", all_text=True)
    porous = c.has(r"孔道|孔隙|多孔|沸石|\b(?:MOF|COF)\b|zeolite|porous", all_text=True)
    if signal.kind == "pore":
        porous = True
        adsorption = adsorption or "adsorbate" in c.roles
    study = study_card(signal, c) if signal.kind == "adsorption" and not porous else None
    if study:
        adsorption = True
    if signal.kind in {"bulk", "facet"}:
        adsorption = False
    slab = (
        signal.kind == "facet"
        or (adsorption and not porous)
        or "surface" in c.roles
        or c.has(r"表面|薄膜|二维|slab|surface|monolayer|graphene", all_text=True)
        or (not c.legacy and c.has(r"薄层|thin.film|nanofilm", all_text=True))
    )
    if signal.kind in {"bulk", "pore"}:
        slab = False
    target = (
        "孔道吸附与迁移"
        if porous and adsorption
        else "表面吸附与界面能"
        if adsorption
        else "周期材料与电子结构"
    )
    words = ["periodic DFT", "adsorption" if adsorption else "electronic structure", "PBE"]
    blocks = [msg for s in c.systems for msg in check_cell(s)]
    if signal.kind == "finite":
        blocks.append("有限模型与周期晶胞或体系角色冲突，请核对边界并分开建项。")
    if study:
        if blocks or not c.elements:
            blocks.append("请准备带吸附位点的板层，核对终止、层数、真空和覆盖度。")
        if {"adsorbate", "surface"} <= c.roles:
            blocks.append("分列的基底与吸附物不会自动组装。请分别准备完整吸附态、清洁表面及孤立参照。")
        if c.elements and (
            signal.required - c.elements or (signal.material == "oxide" and "O" not in c.elements)
        ):
            blocks.append("文字中的基底或客体与坐标元素不符。请核对完整吸附态，不能从名称补入元素。")
    cell_errors = blocks[:]
    if signal.material == "metal":
        blocks.append("金属基底需检查展宽、空轨道与面内 k 点，当前整数占据模板不适用。")
    unknown = (c.elements | signal.required) - VALENCE.keys()
    if unknown:
        blocks.append(
            "模板未覆盖 " + "、".join(sorted(unknown)) + "，需匹配赝势价电子数、半芯态与自旋设置"
        )
    if c.solvent:
        blocks.append("体相溶剂名不能转换为周期界面，请明确溶剂层、离子及周期静电模型")
    if any(s["charge"] for s in c.systems):
        blocks.append("带电晶胞需明确补偿背景、有限尺寸修正和电势基准")
    magnetic = (
        "磁性|铁磁|磁序|磁矩|magnet|spin.polar"
        if c.legacy
        else r"(?<!非)磁性|铁磁|磁序|磁矩|(?<!non)(?<!non-)magnet|spin.polar"
    )
    if c.unrestricted or c.has(magnetic):
        blocks.append("需按位点给出磁序与初始磁矩，比较自旋极化解，模板仅支持非磁性闭壳层")
    if (
        not c.legacy
        and signal.material != "metal"
        and (
            c.has(r"金属态|金属性|金属导体|金属表面|费米面|\bmetallic\b|metal surface|fermi surface")
            or any(
                s["atoms"]
                and len(composition := {a["element"] for a in s["atoms"]}) == 1
                and composition <= {"Li", "Be", "Na", "Mg", "Al", "K", "Ca"}
                for s in c.systems
            )
        )
    ):
        blocks.append("金属需要展宽、足够的空轨道并收敛费米面采样。当前固定整数占据输入不适用。")
    notes = [
        "CP2K 固定晶胞 ENERGY_FORCE 初筛可下载输入或在配置软件并授权后运行，假设非磁性、整数占据。金属需调整展宽、空轨道及 k 点。",
        "准备 CP2K 数据目录中的 BASIS_MOLOPT 和 GTH_POTENTIALS，色散方案还需 dftd3.dat。",
    ]
    blocked_slab = (study is not None or signal.kind == "facet") and bool(blocks or c.blockers)
    if blocked_slab:
        notes = [
            "当前仅供规划，不生成 CP2K 输入。下列基组与截断是比较起点，实际计算前须另验各元素的基组、赝势和占据设置。"
        ]
    steps = [
        "核查原胞、单位、占据和化学计量。以 500/60 Ry 起测密度网格 CUTOFF/REL_CUTOFF，独立加密网格、k 点并扩大轨道基组。",
        "按倒格矢约 0.32 Å⁻¹ 的初始间隔取 Monkhorst-Pack 网格。检验能量差与力变化，例如低于 1 meV/原子与 0.01 eV/Å，按目标收紧。",
    ]
    if not c.legacy:
        if not cell_errors:
            notes.extend(convergence(s, slab=slab) for s in c.systems)
        steps.extend(
            [
                "先保持赝势与几何固定，分别将 CUTOFF 从 500 提至 650 Ry、REL_CUTOFF 从 60 提至 80 Ry，再单独加密 k 点。每次只改变一项并记录最大力差及目标能差。"
                + (
                    "符合条件的小晶胞可在计算页另做四点网格敏感性实验。"
                    if c.grid_experiment and not slab and not adsorption
                    else "这些测试需在合适的模型上另行完成。"
                    if blocked_slab
                    else "仅生成起始输入。"
                ),
                "检验更大轨道基组与同价电子 GTH-PBE 的配对。比较材料同一物理量在 PBE 和 PBE-D3 下的变化，不能把跨方法总能差直接当作吸附能或相稳定性。",
            ]
        )
        if (
            c.volume_experiment
            and not (slab or adsorption or blocks)
            and len(c.systems) == 1
            and c.size <= 32
            and not c.has(r"真空|簇|层状|vacuum|cluster|layered", all_text=True)
        ):
            steps.append(
                "若要比较三维体相的均匀压缩和拉伸，可在计算页预览七点体积扫描。"
                "固定晶胞形状、分数坐标和整数 k 网格，核对能量随体积的变化与未松弛的原子力。"
            )
    shared_from = len(steps)
    if slab and not study:
        steps += [
            "检查真空法向，比较更厚的板层、真空和横向超胞，评估偶极修正。明确固定层，再松弛其余原子。"
        ]
        notes.append("三维周期重复板层须由用户建好。不会添加真空、吸附物或固定原子。")
    if study:
        words.extend(signal.topics)
        steps += [
            "核对晶胞几何和静电的周期方向。三维重复板层需收敛层数、真空厚度、面内 k 点与横向间距。加上吸附物后重查真空，不对称板层另查偶极修正。",
            *(f"{r['label']}　{r['detail']}" for r in study["references"]),
            study["comparison"],
            study["limit"],
            *study["follow_up"],
        ]
        notes += [
            study["reason"],
            study["substrate"],
            "请自行核对真空法向并准备各构型。固定晶胞单点仅给一份结构的能量与力，不会生成三份参照或直接计算吸附能。",
        ]
    elif porous and adsorption:
        steps += [
            "保留完整三维孔道，比较客体位点、载量和骨架弛豫，以同级空骨架和气相客体为参照。检查基组重叠误差。",
            "吸附等温线需另行定义温压、化学势和采样模型。扩散势垒不能直接代替有限温度的扩散系数。",
        ]
        notes.append("静态周期单点不计算吸附等温线或长时间传输，含开放金属位点需先明确自旋和电子态。")
    elif adsorption:
        sign = "负值表明该参照下放热" if c.legacy else "负值表示相对所选参照电子能降低"
        steps += [
            f"同口径比较不同位点和覆盖度。E吸附 = E界面 − E净表面 − E孤立吸附物，{sign}。核查局域基组 BSSE。"
        ]
        notes.append(
            "需另备洁净表面和孤立参照，确保晶胞、取样和参照能可比。单个结构只能给出该结构的能与力。"
        )
        if not c.legacy:
            steps.append(
                "含 n 个相同吸附物时，单分子平均吸附能为 [E(板层+n客体) − E(净板层) − nE(孤立客体)]/n。净板层沿用同一面内晶胞与采样，气相客体另收敛盒长、电子态与镜像作用。"
            )
    else:
        steps += [
            "松弛晶体后复核应力。在收敛密度上另取对称路径算能带，用致密网格算态密度。PBE 带隙偏差需独立校验。"
        ]
    if c.has("扩散|迁移|势垒|能垒|diffusion|migration|neb"):
        if c.legacy:
            steps.append(
                "对等组成且原子映射一致的两端先松弛，再以 CI-NEB 定位迁移鞍点，增加图像数并检查切向力和不稳定模式。"
            )
        else:
            if not adsorption:
                target = "周期材料中的迁移路径与势垒"
            steps.extend(
                [
                    "先在相同晶胞、组成和电荷下松弛两端，核对跨边界原子映射。另行用 CI-NEB 比较不同迁移通道和图像密度。",
                    "检查路径垂直方向的受力、图像间距及攀爬图像的残余力，复核鞍点沿目标方向的不稳定模式。分别给出正反向势垒，不能由单条势垒推出离子电导率。",
                ]
            )
        notes.append("当前文件不包含路径图像或 NEB 运行设置。")
        words += ["nudged elastic band"]
    if c.has("弹性常数|弹性模量|elastic"):
        steps += [
            "分别施加成对小应变并弛豫内部坐标，按对称性拟合应力–应变关系，改变应变范围核对线性及稳定性。二维材料注明厚度或报告面内单位。"
        ]
        notes.append("单个未形变晶胞的能量和力不足以计算弹性张量，须在外部另做多组应变与应力评估。")
        words += ["elastic constants"]
    if c.has("缺陷|defect"):
        words.append("defect formation energy")
        steps += [
            "计算缺陷形成能还需完美超胞、组分化学势和费米能级。带电缺陷应校准势能零点并做有限尺寸修正。"
        ]
        if not c.legacy:
            steps.append(
                "以加入超胞为正的 ΔNᵢ 计，中性缺陷形成能为 E缺陷 − E完整 − ΣΔNᵢμᵢ。分别检验富集与贫化边界、竞争相及超胞尺寸。带电缺陷需另加电子库项和校正。"
            )
    plans = []
    for d3 in (True, False) if (slab or adsorption) else (False, True):
        method = "PBE-D3" if d3 else "PBE"
        plans.append(
            c.plan(
                "cp2k-pbe-d3" if d3 else "cp2k-pbe",
                f"CP2K · {method} 周期能量与力",
                target,
                "在输入晶胞上检验色散对结合与受力的影响。"
                if d3
                else "建立半局域泛函的能量与受力基线。",
                method,
                "DZVP-MOLOPT-SR-GTH / GTH-PBE",
                "中高" if d3 else "中",
                (
                    "周期板层保留面内重复与覆盖度。局域双 ζ 极化轨道便于比较多个位点，辅助平面波网格表示密度，GTH 赝势约化芯层。"
                    if study
                    else "局域双 ζ 极化轨道描述成键，辅助平面波网格表示密度，GTH 赝势约化芯层。"
                )
                + (
                    "D3 补充长程色散，宜与无 D3 的同一结构成对比较。"
                    if d3
                    else "PBE 成本较低，可先排查晶胞和采样误差。"
                ),
                [
                    "D3 对金属屏蔽和多体作用的处理有限。"
                    if d3
                    else "层状或弱吸附体系可能因缺少长程色散而欠结合。",
                    "增加网格截断不能消除局域轨道基组的不完备误差。",
                ],
                steps,
                [*words, "dispersion correction" if d3 else "CP2K"],
                engines=["cp2k"],
                blocks=blocks,
                notes=notes,
                task="periodic",
            )
        )
    plans.append(
        c.plan(
            "pw-pbe",
            "平面波与赝势交叉检验",
            target,
            "以独立的轨道展开方式核查局域基组误差和电子态。",
            "Quantum ESPRESSO · PBE" + (" + D3" if slab else ""),
            "平面波 / PBE PAW 或范数守恒 UPF",
            "高",
            "在相同晶胞中平面波基组不依赖原子中心，适于统一处理不同位置和组分。",
            ["含真空超胞成本上升。绝对总能不可跨赝势比较。"],
            [
                "核对 UPF 的价电子、相对论处理和功能泛函，从库建议值分别收敛波函数及电荷密度截断。",
                "金属用多组展宽与稠密 k 网格，磁性体系多组初始磁矩。强关联时标定 U 或采用杂化泛函。",
                *steps[shared_from:],
            ],
            [*words, "plane wave"],
            blocks=[*cell_errors, "需在外部验证 UPF 文件、磁序与截断参数，未提供可运行的 pw.x 输入。"],
        )
    )
    if porous and adsorption:
        plans[-1] = c.plan(
            "porous-gcmc",
            "吸附等温线与孔道载量",
            target,
            "从位点相互作用扩展到指定温度和气相逸度下的吸附等温线。",
            "GCMC",
            "主客体非键势与电荷模型，无轨道基组",
            "中高",
            "巨正则系综允许粒子数波动，能在固定体积、温度和化学势下比较平衡载量。",
            ["GCMC 步数没有物理时间。扩散需另采动力学轨迹，柔性骨架需考虑结构响应。"],
            [
                "核查孔道可及性、骨架电荷及客体参数。用已验证的吸附位点能量检验力场。",
                "定义温度、气体组成与逸度，比较不同随机初态的区块均值，报告绝对或过量吸附量的定义。",
            ],
            ["grand canonical Monte Carlo", "adsorption"],
            blocks=[*cell_errors, "需晶胞、力场、电荷和吸附采样程序，当前仅提供研究设计。"],
        )
    if study:
        for plan in plans:
            plan["surface_study"] = study
    return plans


def cp2k_text(s, d3):
    lines = [
        "&GLOBAL",
        f"  PROJECT mw_{s['id']}_{'d3' if d3 else 'pbe'}",
        "  RUN_TYPE ENERGY_FORCE",
        "&END GLOBAL",
        "&FORCE_EVAL",
        "  METHOD Quickstep",
        "  &DFT",
        "    BASIS_SET_FILE_NAME BASIS_MOLOPT",
        "    POTENTIAL_FILE_NAME GTH_POTENTIALS",
        "    CHARGE 0",
        "    MULTIPLICITY 1",
        "    &QS",
        "      METHOD GPW",
        "    &END QS",
        "    &MGRID",
        "      CUTOFF 500",
        "      REL_CUTOFF 60",
        "    &END MGRID",
        "    &KPOINTS",
        "      SCHEME MONKHORST-PACK " + " ".join(map(str, mesh(s["cell"]))),
        "    &END KPOINTS",
        "    &SCF",
        "      EPS_SCF 1.0E-7",
        "      MAX_SCF 120",
        "      &DIAGONALIZATION",
        "        ALGORITHM STANDARD",
        "      &END DIAGONALIZATION",
        "    &END SCF",
        "    &XC",
        "      &XC_FUNCTIONAL PBE",
        "      &END XC_FUNCTIONAL",
    ]
    if d3:
        lines += [
            "      &VDW_POTENTIAL",
            "        POTENTIAL_TYPE PAIR_POTENTIAL",
            "        &PAIR_POTENTIAL",
            "          TYPE DFTD3",
            "          PARAMETER_FILE_NAME dftd3.dat",
            "          REFERENCE_FUNCTIONAL PBE",
            "        &END PAIR_POTENTIAL",
            "      &END VDW_POTENTIAL",
        ]
    lines += ["    &END XC", "  &END DFT", "  &SUBSYS", "    &CELL", "      PERIODIC XYZ"]
    for key, vector in zip("ABC", s["cell"]):
        lines.append(f"      {key} " + " ".join(f"{x:.12f}" for x in vector))
    lines += ["    &END CELL", "    &COORD", "      UNIT angstrom"]
    for a in s["atoms"]:
        lines.append("      " + a["element"] + " " + " ".join(f"{x:.12f}" for x in position(a)))
    lines.append("    &END COORD")
    for el in sorted({a["element"] for a in s["atoms"]}):
        lines += [
            f"    &KIND {el}",
            f"      BASIS_SET DZVP-MOLOPT-SR-GTH-q{VALENCE[el]}",
            f"      POTENTIAL GTH-PBE-q{VALENCE[el]}",
            "    &END KIND",
        ]
    return "\n".join(
        [
            *lines,
            "  &END SUBSYS",
            "  &PRINT",
            "    &FORCES ON",
            "      FILENAME __STD_OUT__",
            "    &END FORCES",
            "  &END PRINT",
            "&END FORCE_EVAL",
            "",
        ]
    )


def defect_study(c):
    """Materials-specific defect requests can arrive without a cell or a role."""
    structural = c.has(
        r"氧空位|阴离子空位|阳离子空位|掺杂|替位|点缺陷|oxygen vacanc|anion vacanc|cation vacanc|dop(?:ed|ing|ant)|point defect",
        all_text=True,
    )
    electronic = c.has(
        r"载流子|电子结构|费米能|能带|电导率|施主|受主|carrier|electronic structure|fermi|donor level|acceptor level"
    )
    return (
        structural
        and electronic
        and (
            c.has(
                r"氧空位|氧化锌|氧化物|纳米薄膜|半导体|晶体|晶胞|晶格|氧化钛|氧化锡|氧化镓|"
                r"oxygen vacanc|\b(?:ZnO|TiO2|SnO2|ITO|AZO)\b|oxide|semiconductor|crystal",
                all_text=True,
            )
            or bool(c.roles & {"bulk", "surface"})
            or any(s["periodic"] for s in c.systems)
        )
    )


def defect_plans(c):
    film = "surface" in c.roles or c.has(
        r"薄膜|表面|晶面|二维|薄层|film|slab|surface|monolayer", all_text=True
    )
    zno = c.has(r"氧化锌|zinc oxide|\b(?:ZnO|AZO)\b", all_text=True)
    vacancy = c.has("氧空位|oxygen vacanc", all_text=True)
    target = ("薄膜" if film else "晶体") + "掺杂、缺陷能级与载流子"
    words = ["defect formation energy", "periodic DFT", "electronic structure"]
    geometry = (
        "指定晶面、终止和基底。分开比较表面、次表层和内部位点，收敛横向超胞、板层厚度与真空层，检查两侧对称性和偶极修正。"
        if film
        else "在相同晶相下逐步扩大超胞，比较等效和非等效位点，检验缺陷镜像相互作用和掺杂浓度效应。"
    )
    controls = [
        geometry,
        "按相同超胞和采样比较本征、仅掺杂、仅空位和掺杂–空位复合体。逐一松弛不同距离、电荷态 q 和局域自旋初猜。",
        "以加入模型为正的 ΔNᵢ 计，形成能为 E缺陷 − E参照 − ΣΔNᵢμᵢ + q(Eᵥ + E_F) + E修正。E_F 相对价带顶 Eᵥ，标明对齐和镜像项，避免重复修正。",
        "对带电薄膜使用适合二维周期边界的静电校正和明确的补偿模型。普通三维体相修正或仅加厚真空不足以消除虚假电场。"
        if film
        else "比较带电超胞尺寸、介电屏蔽和电势对齐。带电缺陷与中性参照不能直接相减后判稳。",
    ]
    if vacancy:
        words.append("oxygen vacancy")
        controls.append(
            "给出富氧、贫氧和竞争相约束下的氧化学势。比较不同电荷态形成能的交点与带边，区分热力学转变能级和光学跃迁。"
        )
    if zno:
        words.append("zinc oxide")
        controls.append(
            "Zn 3d 纳入价层，检查其与 O 2p 的杂化及带隙偏差。ZnO 氧空位可能形成深施主，不能按每个空位贡献两个自由电子计数。"
        )
        if c.has(r"铝|alumini?um|\bAl\b|\bAZO\b", all_text=True):
            controls.append(
                "分别检查 Al 替位 Zn、补偿性 Zn 空位及与氧空位的缔合，核对 Al 含量和可能的富铝竞争相。"
            )
    problems = [issue for s in c.systems for issue in check_cell(s)]
    if zno and c.elements and not {"Zn", "O"} <= c.elements:
        c.blockers.append("所述氧化锌与坐标组成不符，须核实 Zn、O 的占据和结构文件。")
    hybrid = c.plan(
        "defect-hse06",
        "周期缺陷超胞 · 杂化泛函能级",
        target,
        "用匹配的完美晶体和缺陷超胞判断局域态、补偿及施主深浅。",
        "HSE06",
        "平面波 / 含所需半芯态的 PAW 数据集",
        "很高",
        "屏蔽杂化交换可缓解半局域泛函对带隙的低估和缺陷态过度离域。平面波便于在同一超胞内比较不同缺陷位置。",
        ["带隙吻合不能保证缺陷能级正确。单个缺陷态密度峰或费米能移动不足以确定载流子浓度。"],
        [
            *controls,
            "分别收敛截断、k 点和超胞尺寸。用同一电势基准比较能带、投影态密度和局域电荷。复核带边与缺陷位置对交换处理和几何弛豫的敏感性。",
        ],
        [*words, "hybrid functional", "HSE06"],
        blocks=[
            *problems,
            "需明确掺杂占位、缺陷参照、电荷与自旋序列，使用支持周期杂化泛函和相应静电校正的外部程序。",
        ],
    )
    baseline = periodic(c)[0]
    baseline["direction"] = target
    baseline["summary"] = "先检查单份给定晶胞的电子能和原子力，再外部比较匹配参照与缺陷超胞。"
    baseline["steps"] += controls
    baseline["keywords"] = list(dict.fromkeys([*words, *baseline["keywords"]]))
    baseline["tradeoffs"].append("固定非磁性单点不分析带电缺陷、局域磁矩、热力学能级或载流子浓度。")
    carriers = c.plan(
        "defect-neutrality",
        "电荷中性与载流子统计",
        target,
        "由形成自由能、温度和能带态密度求自洽费米能与电子、空穴浓度。",
        "缺陷热力学与费米–狄拉克统计",
        "沿用收敛的周期能级与态密度，无新增轨道基组",
        "中高",
        "缺陷浓度取决于形成自由能和可占据位点。载流子还受带边、费米占据与其他带电缺陷补偿控制。",
        ["稀缺陷近似在重掺杂、强缔合或退化载流子条件下需复核。输运还涉及迁移率和散射。"],
        [
            "按位点数和简并度估算各缺陷电荷态的浓度，区分生长温度下平衡、淬火后冻结的总缺陷量和测量温度的电荷再分配。",
            "积分能带态密度求 n、p，联立 p − n + Σq c_q = 0，并纳入其他固定电荷。避免将同一掺杂物同时作为固定电荷和可电离缺陷。",
            "按实际导电层厚度区分面密度与体浓度，不能把真空体积计入薄膜。检查基底与表面态后对比同温度的 Hall 数据。"
            if film
            else "使用一致的体积与能量基准，检查化学势及温度变化，对比同温度的 Hall 数据。",
        ],
        [*words, "carrier concentration", "charge neutrality"],
        blocks=[*problems, "需已计算的缺陷能级、位点计量、态密度、化学势和温度，当前不自动拟合浓度。"],
    )
    return [hybrid, baseline, carriers]
