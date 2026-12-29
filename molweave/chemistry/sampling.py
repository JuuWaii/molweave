"""Screen conformers only after eligibility checks. Separate trajectory statistics from MD."""

from molweave.ensemble import rdkit_ready


def screening(c):
    s = c.systems[0]
    if (
        len(c.systems) != 1
        or not s["atoms"]
        or c.blockers
        or c.solvent
        or not rdkit_ready(s["source_system"])
    ):
        return []
    return [
        c.plan(
            "rdkit-conformers",
            "先筛查代表构象",
            "构象筛查与相对势能",
            "用多组初始构型寻找不重复的局部低势能构象，供后续量化计算选取。",
            "ETKDGv3 + MMFF94s",
            "分子力场，无轨道基组",
            "低",
            "ETKDGv3 结合距离约束与经验扭转偏好，MMFF94s 以参数化力场快速松弛有机分子的局部几何。",
            [
                "势能差只适合同一力场、同一分子及立体异构体的初筛。未含溶剂、热熵和量子化学修正。",
                "随机筛选的出现次数不能当平衡布居，也不能保证已找到全局最低点。",
            ],
            [
                "从已指定立体化学的单分子 SMILES 重新采样，记录种子、实际嵌入数及最小化收敛情况。",
                "按结构重合度去重，检查关键二面角与最低点的相对势能。独立复核不同局部极小值。",
                "如需布居，另将代表几何提交同级 DFT 优化和频率计算，以相同温度的自由能及简并度加权。",
            ],
            ["conformational analysis", "ETKDGv3", "MMFF94s", "molecular mechanics"],
            engines=["rdkit"],
            task="conformers",
        )
    ]


def dynamics(c, kind):
    settings = {
        "glass": (
            "聚合物玻璃化与力学响应",
            ["polymer", "glass transition", "mechanical properties"],
            "比较密度随温度的变化和小应变下的力学响应。",
            [
                "核对端基、链长、分散度和立构规整度。使用多个独立平衡构型，记录密度、温度和压力。",
                "在多个冷却速率下拟合比容–温度曲线两段斜率，用区块重采样估计交点及不确定度。",
                "在各方向的小应变区检验应力–应变斜率，报告温度、应变率和线性范围。",
            ],
            "冷却和变形速率远高于实验时，玻璃化区间和模量可能系统偏移。",
        ),
        "liquid": (
            "液相结构与径向分布",
            ["radial distribution function", "liquid structure"],
            "由可比较的液相系综提取指定组分的 gᵢⱼ(r) 与累计近邻数，人工核对壳层边界。",
            [
                "确认原子对、是否排除分子内原子对及每帧盒矢。检查密度与能量平衡，截断半径不超过最短周期尺度的一半。",
                "三向周期恒定正交盒可用“周期径向分布”核对等权 XYZ 或 LAMMPS dump（先确认单位和类型映射）。按球壳体积和每中心可选目标数归一，含分子内原子对。",
                "比较分箱宽度、独立区块与盒尺寸。界面体系需改用分层或二维归一化。",
            ],
            "未记录盒矢、配对定义和密度的多帧 XYZ 无法单独给出规范化体相 RDF。",
        ),
        "ion": (
            "电解质离子输运与去溶剂化",
            ["ion transport", "ionic conductivity", "diffusion", "radial distribution function"],
            "分开评估离子自扩散、集体电导与配位壳变化。",
            [
                "明确盐浓度、电中性、离子物种、温度和盒矢，检查离子配对和溶剂化壳层的统计收敛。",
                "对轨迹按周期边界展开并去除整体漂移。三维扩散区用 MSD 对时间斜率除以 6，改变时间窗和盒长复核。",
                "比较 Nernst–Einstein 近似和集体电荷位移或电流自关联的电导率，检查离子间交叉相关。",
                "去溶剂化另选配位数或界面距离作为集体变量，检验自由能窗口重叠及滞后。",
            ],
            "静态溶剂化能、单粒子扩散和电导率不可相互替代。帧时间、盒信息和电荷缺失时不能给出输运系数。",
        ),
        "wet": (
            "界面润湿与接触角",
            ["wettability", "contact angle", "adsorption"],
            "比较不同表面状态和液滴尺寸下的表观接触角。",
            [
                "核实表面终止、羟基化、粗糙度、液体组成与温度。检查基底厚度、横向周期镜像和液滴平衡。",
                "由分块平均密度选定液气分界面，避开近壁分层，拟合轮廓与基底参考面的交角。",
                "改变拟合区间、参考面、液滴尺寸与初始形状，比较前进和后退方向并报告误差。",
            ],
            "纳米液滴的线张力、钉扎和有限尺寸影响明显，单个吸附能推不出宏观接触角。",
        ),
    }
    target, words, summary, steps, risk = settings[kind]
    missing = [
        "需提供适用的拓扑、相互作用参数、周期边界、温压条件和经过平衡的采样。当前不自动启动分子动力学。"
    ]
    notes = [
        "非周期结构可另导入同原子次序、已展开边界的多帧 XYZ，统计 RMSD 和回转半径。该入口不生成轨迹或推断时间。"
    ]
    if kind == "liquid":
        notes.append(
            "已有恒定正交盒的等权普通 XYZ，可独立打开“周期径向分布”。本机不代跑 MD 或判定平衡。"
        )
    msd = "有恒定正交盒和展开坐标或完整镜像的 dump，可用“LAMMPS 均方位移”比较窗口平均和首帧起算。保留整体漂移，不自动拟合扩散系数。"
    if kind in ("liquid", "ion"):
        notes.append(msd)
    base = c.plan(
        "md-" + kind,
        "经典系综 · " + target,
        target,
        summary,
        "MD",
        "经验证的全原子力场，无轨道基组",
        "中高",
        "经典势能面可覆盖更长时间与更大空间。先检验力场对密度、结构和相应组分相互作用的再现性。",
        [risk, "固定电荷和固定拓扑可能遗漏诱导极化及成键变化。"],
        steps,
        ["molecular dynamics", *words],
        blocks=missing,
        notes=notes,
    )
    if kind == "glass":
        alt = c.plan(
            "cg-glass",
            "粗粒化与时间尺度对照",
            target,
            "考察链长、缠结和尺寸对转变区间的影响。",
            "粗粒化 MD",
            "映射后的有效势，无轨道基组",
            "高",
            "减小自由度有利于采样更长链的松弛。",
            ["有效势的温度可迁移性与动力学时间映射需单独验证。"],
            ["选定映射并用全原子分布和多个温度下的密度校准。", *steps[1:]],
            ["molecular dynamics", "coarse grained", *words],
            blocks=[*missing, "需补充映射与独立验证集。"],
        )
    else:
        alt = c.plan(
            "aimd-" + kind,
            "第一性原理局部结构复核",
            target,
            "用显式电子结构检验力场在局部配位和界面作用上的偏差。",
            "PBE-D3",
            "GPW / MOLOPT 极化轨道 + 匹配 GTH-PBE",
            "很高",
            "显式电子密度可响应配位环境。辅助网格和局域轨道基组需分别检验收敛。",
            [risk, "小盒短轨迹只适合局部结构复核，未必能统计长时间输运或宏观液滴。"],
            [
                steps[0],
                "在代表快照检查力和电子态，验证自旋、赝势和色散模型，比较不同时间步的能量漂移。",
                "以局域配位分布、取向及相互作用与大体系结果交叉检查。",
            ],
            ["ab initio molecular dynamics", "molecular dynamics", *words],
            notes=notes if kind == "liquid" else [msd] if kind == "ion" else [],
            blocks=["需明确周期盒、离子组成、轨迹系综、采样长度和电子态，当前仅给研究设计。"],
        )
    return [base, alt]


def trajectory(c):
    blocks = ["选择后在导入入口提供同编号、已展开周期边界的多帧 XYZ。需至少两帧且每帧至少两个原子。"]
    if c.roles & {"bulk", "surface"} or any(s["cell"] or s["periodic"] for s in c.systems):
        blocks = ["只接受非周期几何。请先按原始晶胞展开轨迹，并用对应的非周期坐标另建项目。"]
    shared = [
        "统一元素与原子次序，手工确认同元素原子映射，坐标单位为 Å。",
        "导入后比较帧号和实际构型，核对是否存在周期跳变。",
    ]
    notes = ["统计使用所有帧，未知帧间隔时不推断时间、速率、平衡布居或自由能。"]
    return [
        c.plan(
            "trajectory-alignment",
            "对齐偏差与局部波动",
            "多帧结构统计",
            "对同一组原子比较相对首帧的 RMSD 和相对平均位置的 RMSF。",
            "等权 Kabsch 对齐与 RMSD",
            "导入的非周期坐标，无轨道基组",
            "低",
            "刚体对齐消除整体平移和转动，再比较形状差异。",
            ["柔性末端会影响全原子拟合，共线几何绕轴取向不唯一。"],
            [*shared, "比较对齐偏差、逐原子波动与最接近平均结构的实际帧。"],
            ["RMSD", "conformational analysis"],
            blocks=blocks,
            notes=notes,
        ),
        c.plan(
            "trajectory-size",
            "紧致度与构象变化",
            "多帧结构统计",
            "用回转半径 Rg 检查几何尺寸是否改变。",
            "几何统计",
            "导入的非周期坐标，无轨道基组",
            "低",
            "以几何中心为参考的等权回转半径对刚体转动和平移不敏感。",
            ["该值采用原子等权，片段分离也会改变 Rg。"],
            [*shared, "比较 Rg 的极值帧和对应 RMSD，区分整体伸展与局部重排。"],
            ["radius of gyration", "conformational analysis"],
            blocks=blocks,
            notes=notes,
        ),
    ]
