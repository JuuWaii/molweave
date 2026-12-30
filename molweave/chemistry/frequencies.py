"""Scientific eligibility and interpretation of a separately authorized Hessian."""

from dataclasses import replace

from .context import context
from .relaxation import relax_xtb_plan
from .tight_binding import frequency_issues


def xtb_frequency_example() -> dict:
    """A deliberately stretched linear seed with no computed or experimental data."""
    name = "线性二氧化碳"
    return {
        "name": name,
        "direction": "气相线性 CO₂ 的 GFN2-xTB 几何松弛与谐振模式核验",
        "description": "O–C–O 沿直线排列，两侧初始 C–O 各 1.20 Å，手工初猜。选 GFN2-xTB，从原结构松弛成功后再核验频率。查看红外棒谱，检查四个振动自由度和一对简并弯曲模式。",
        "solvent": "",
        "systems": [
            {
                "name": name,
                "format": "xyz",
                "role": "primary",
                "charge": 0,
                "multiplicity": 1,
                "fragments": [],
                "text": (
                    "3\nLinear CO2, illustrative unoptimized geometry in angstrom\n"
                    "O -1.20000000 0.00000000 0.00000000\n"
                    "C 0.00000000 0.00000000 0.00000000\n"
                    "O 1.20000000 0.00000000 0.00000000\n"
                ),
            }
        ],
    }


def frequency_xtb_plan(project: dict) -> dict:
    """Recheck the recipe. The host verifies the selected relaxation and its exact XYZ."""
    try:
        relaxed = relax_xtb_plan(project)
    except ValueError as exc:
        raise ValueError(f"频率核验限 2–32 原子，须先满足同体系的松弛准入。{exc}") from exc
    c = replace(context(project), legacy=False)
    if issues := frequency_issues(c):
        raise ValueError("频率核验不适用。" + " ".join(issues))
    s = c.systems[0]
    n = c.size
    purpose = "在指定的 GFN2-xTB 松弛末态上核验局部曲率，比较两组位移步长的谐振波数和可疑模式。"
    assumptions = [
        f"只使用所选成功松弛的原始末态，s1 共 {n} 个原子、总电荷 {s['charge']:+d}、闭壳层基态单重态，气相非周期，原子同序。单点或未收敛轨迹不能代替。",
        "原松弛的力阈值只检验一阶导数。用更严格的电子自洽重算中心，最大原子力向量模长须 ≤ 0.0005 Eh/bohr，另用二阶导数检查曲率。",
        f"每个笛卡尔坐标分别位移 ±0.005 Å 和 ±0.010 Å，对解析梯度作中心差分。2–32 原子，本次预算 12N+1 = {12 * n + 1} 次评估，限时 600 秒。失败时不拼接残缺频率表。",
        "从中心和各位移同一次电子求值中同时采集分子总偶极（e·bohr）。据其导数估算电偶极近似下的谐振红外相对棒谱，无额外电子求值。",
        "采用 CIAAW 2024 简表天然元素标准原子量，无同位素替换。质量加权后投影整体平移和转动。线性分子保留 3N−5 个振动模式，非线性分子保留 3N−6 个，按实际末态判定。近线性难以区分时停止。",
        "负波数表示虚频。主步长绝对波数 < 100 cm⁻¹ 的模式计入低频，可能同时是虚频。先查振型、残余力和步长敏感性。",
    ]
    limitations = [
        "局部谐振模型未含非谐性。没有检出负曲率也不能证明极小值、全局稳定性或构象布居。",
        "单个虚频不能证明过渡态。振型的正负方向可整体反转，沿模式的位移示意不能代替反应路径。",
        "红外棒谱只比较模型相对强度。模式数不等于实验峰数。频率任务本身未计算拉曼强度、零点能、焓、熵或自由能。精细松弛后的完整记录可另在结果图谱点“气相热化学”，核对适用性和转动对称数。",
        "两组波数按有符号升序逐项对照。简并、近简并或换序时同名次未必是同一振型。步长差用于检查数值敏感性，不能给出统计置信区间。",
    ]
    if s["charge"] or s["fragments"]:
        limitations.append(
            "显式有限簇可能存在片段摆动、扭转和解离等软模式。核查配位与氢键重排、反离子及溶剂壳层，气相结果不能直接代表溶液。"
        )
    steps = [
        "复核松弛的电子和几何双收敛、末态文件与原子顺序。使用 tblite 的 accuracy=0.0001，自洽最多 250 轮，300 K 仅用于电子占据。",
        "各位移点的原子间距须 ≥ 0.50 Å。按两个步长独立建立并检查 Hessian 的对称性。质量加权转动矩阵的最小与最大奇异值之比 ≤ 10⁻⁷ 按线性处理，≥ 10⁻³ 按非线性处理，中间范围停止并核实几何。",
        "在振动子空间对角化质量加权 Hessian。负本征值对应虚频，以负号记录其波数。振型经质量反加权，以最大原子位移模长归一化，幅度只表示方向。",
        "主波数 f 与对照 g 均以 cm⁻¹ 计。任一绝对值 < 100、f×g ≤ 0 或 |f−g| > max(5, 0.01×|f|) 时标记待复核。检查简并子空间，不能按序号强配模式。",
        "对可疑模式查看原子运动，沿正负两侧小幅位移，在独立项目中核对几何并重新松弛。收紧几何及电子收敛，复查低频和数值噪声。另用含色散 DFT 同级优化与验频，检验极化、弥散函数与基组收敛。",
        "若研究过渡态，另行做鞍点优化，核实唯一显著虚频对应目标运动，沿双向 IRC 连接预期端点并验证端点频率。热力学另需参考态、温度、低频处理和构象采样。",
    ]
    child = c.plan(
        "xtb-frequencies",
        "GFN2-xTB · 松弛后谐振频率核验",
        "气相有限体系的局部振动模式与曲率",
        purpose,
        relaxed["method"],
        relaxed["basis"],
        "中，需两组数值差分",
        "沿用松弛的 GFN2-xTB 能量模型和内置参数化价层轨道，避免更换势能面后把非驻点当作驻点。紧凑轨道降低重复求梯度的成本，多极静电与自洽 D4 处理非键作用，离子极化和软模式仍需更高层次复核。无需额外 Gaussian 基组。",
        limitations,
        steps,
        ["GFN2-xTB", "harmonic vibrational frequencies", "normal mode analysis"],
        engines=["xtb"],
        notes=["仅核验当前模型的局部曲率。须单独核实频率方法证据，不沿用原单点或松弛文献作为实证。"],
        task="xtb-frequencies",
    )
    child.update(purpose=purpose, assumptions=assumptions, limitations=limitations)
    return child
