"""A rigid interfragment translation is a set of frozen supersystem single points."""

import math
from dataclasses import replace

from .complexes import ion_mismatch, ion_target, reference
from .context import Context, Z, context, groups_ok, position, valid_scalar
from .tight_binding import ALKALI, BULK_MODEL, VALENCE, xtb_plan
from .tight_binding import XTB as XTB_PATTERN

_DIRECTION = "两片段固定取向的距离序列"
_BINDING = r"反平衡|基组重叠|结合能|counterpoise|\b(?:bsse|cp)\b|binding energ"
_MOTION = (
    "按完整 XYZ 的全局原子序号从 1 选锚，A 在片段 1，B 在片段 2。固定片段 1，片段 2 沿原 A→B 方向"
    "整体平移至各个锚距。保持片内几何和相对取向，不旋转、不松弛。锚距不一定是最近接触距离。"
)
_LIMITS = [
    "每帧只计算复合物总电子能与梯度。未计算独立片段或虚基函数，未做反平衡或 BSSE 校正。最远点仍可能有相互作用，不能当作无限远零点。",
    "最低采样帧只对应本取向和这组离散距离，不能确定平衡距离、极小值、过渡态、最低能路径或势垒。最大原子力不是沿锚距的力。",
    "未计片段形变、零点、热和熵修正，不能据此报告结合能、键解离能、自由能、溶液布居或速率。",
]
_COMPARE = (
    "所有帧都通过自洽和完整性核查后，以本批最低总能为零点，按实际锚距查看相对能和原子力。"
    "出现失败或缺帧时不作完整排名。优先复核端点、近接触和低能点，换取向并加密采样。"
)
_CONTROL = (
    "在相同几何和电子态下另用含色散 DFT 单点核对能差趋势，检查极化、弥散函数与基组收敛。"
    "若另求冻结相互作用能，先核实片段电荷与自旋，再按相同几何在复合物全基组做反平衡对照。"
)


def xtb_distance_example() -> dict:
    """Return a fresh two-group model. The host owns the Cartesian example."""
    from molweave.examples import WATER_DIMER

    return {
        "name": "水二聚体距离序列",
        "direction": "水二聚体氢键的 GFN2-xTB 刚性片段间距离序列",
        "description": "两个水分子的气相初猜。以 O1 和 O4 为锚，建议从 2.6 到 3.8 Å 取 7 点。固定第一个水，只平移第二个水，比较固定取向的总能与原子力。",
        "solvent": "",
        "systems": [
            {
                "name": "水二聚体",
                "format": "xyz",
                "role": "complex",
                "charge": 0,
                "multiplicity": 1,
                "fragments": [[1, 2, 3], [4, 5, 6]],
                "text": WATER_DIMER,
            }
        ],
    }


def check_distance_contacts(elements, coordinates, fragments) -> None:
    """Check actual atom pairs, never the inferred bond lines in an XYZ drawing."""
    from rdkit import Chem

    n = len(elements)
    if (
        not 2 <= n <= 256
        or len(coordinates) != n
        or not all(isinstance(e, str) and e in VALENCE for e in elements)
        or any(len(row) != 3 or not all(valid_scalar(x) for x in row) for row in coordinates)
    ):
        raise ValueError("请核实距离序列的元素、原子数和 Å 坐标。")
    if not groups_ok({"atoms": elements, "fragments": fragments}) or len(fragments) != 2:
        raise ValueError("须明确两个非空互斥片段，原子从 1 编号并各归属一次。")
    first = set(fragments[0])
    table = Chem.GetPeriodicTable()
    radii = [table.GetRcovalent(Z[e]) for e in elements]
    # Isolated main-group cations commonly approach O/N donors within the
    # covalent drawing cutoff. This exception does not assign formal charges.
    centers = {g[0] for g in fragments if len(g) == 1 and elements[g[0] - 1] in ALKALI}
    donors = {"N", "O", "F", "S", "Cl", "Br", "I"}
    for j in range(n):
        for i in range(j):
            d = math.dist(coordinates[i], coordinates[j])
            radii_sum = radii[i] + radii[j]
            if d < max(0.5, 0.55 * radii_sum):
                raise ValueError(
                    f"原子 {i + 1} 与 {j + 1} 间距仅 {d:.3f} Å，疑似碰撞，请检查单位和几何。"
                )
            if (i + 1 in first) == (j + 1 in first):
                continue
            coordination = (i + 1 in centers and elements[j] in donors) or (
                j + 1 in centers and elements[i] in donors
            )
            cutoff = max(0.8, (0.85 if coordination else 1.16) * radii_sum)
            if d <= cutoff:
                raise ValueError(
                    f"跨片段原子 {i + 1} 与 {j + 1} 间距仅 {d:.3f} Å，疑似切断共价键或过近接触。"
                    "请核对非共价分组、初始几何和采样区间。"
                )


def _check_model(c: Context) -> None:
    from molweave.ensemble._batch import check_header

    if len(c.systems) != 1 or c.systems[0]["format"] != "xyz":
        raise ValueError("距离序列只接受一份已组装的普通 XYZ 复合物，不能拼接独立片段。")
    s = c.systems[0]
    raw = s["source_system"]
    if (
        type(raw.get("charge")) is not int
        or type(raw.get("multiplicity")) is not int
        or raw["multiplicity"] != 1
    ):
        raise ValueError("请明确复合物整数总电荷和闭壳层基态单重态。")
    if s["role"] not in {"complex", "primary", "polymer"} or c.has(BULK_MODEL, all_text=True):
        raise ValueError("请用一个气相非共价复合物或有限离子簇，不能用体相、反应端点或独立片段替代。")
    if c.has(_BINDING):
        raise ValueError(
            "刚性距离序列不计算结合能或反平衡校正。请另选相互作用方案并核实片段电荷与自旋。"
        )
    if c.has(
        r"断键|成键反应|共价键(?:断裂|解离|拉伸|扫描)|键解离|质子转移|反应坐标|最低能路径|最小能量路径|"
        r"过渡态|鞍点|反应路径|势垒|能垒|弛豫扫描|松弛扫描|约束优化|"
        r"bond (?:dissociation|breaking|cleavage|formation|stretch)|proton transfer|reaction (?:path|coordinate|barrier)|"
        r"minimum.energy.path|transition.state|relaxed scan|constrained optimi[sz]ation|\b(?:bde|mep|neb|irc|ts|barrier)\b"
    ):
        raise ValueError("刚性平移仅用于非共价接触初筛。断键、反应路径和约束优化需另定模型与验证方法。")
    if c.has(r"自由能|势能均值|平均力势|free energ|potential of mean force|\bpmf\b"):
        raise ValueError("刚性距离序列不提供自由能或平均力势，需另设环境、温度和统计采样。")
    if c.solvent != "" or c.has(
        r"溶液相|溶液体系|隐式介质|隐式溶剂|\bin water\b|solution.phase|implicit solvent"
    ):
        raise ValueError("刚性距离序列仅支持气相或显式有限簇，不含溶液环境。")
    header = raw.get("text", "").splitlines()
    if len(header) < 2:
        raise ValueError("请提供普通非周期 XYZ，不含晶胞、边界或扩展列声明。")
    check_header(None, header[1], raw["charge"])
    if (
        not raw.get("fragments")
        or len(s["fragments"]) != 2
        or not groups_ok(s)
        or s["structure"].get("fragments") != s["fragments"]
        or not groups_ok(s["structure"])
    ):
        raise ValueError("原始 XYZ 及准备结构均须明确两个非空片段，每个原子恰好归属一次。")
    if issues := ion_mismatch(c):
        raise ValueError(" ".join(issues))
    check_distance_contacts(
        [a["element"] for a in s["atoms"]], [position(a) for a in s["atoms"]], s["fragments"]
    )


def distance_xtb_plan(project: dict) -> dict:
    """Verify the current model and parent recipe. No scan, run or coordinates are inferred."""
    from .batch import XTB, batch_xtb_plan

    if not isinstance(project, dict) or project.get("selected_plan_id") != XTB:
        raise ValueError("距离序列须先选择 GFN2-xTB 固定几何单点方案。")
    child = batch_xtb_plan(project)
    saved = context(project)
    c = replace(saved, legacy=False, pre_v04=False, pre_v05=False, pre_v07=False)
    if saved.pre_v04:
        # Replaying the historical parent is distinct from authorizing a new calculation.
        current = xtb_plan(c, _DIRECTION, [])
        if not current["ready"]:
            raise ValueError("原方案未通过当前单点核查。" + " ".join(current["blockers"]))
    _check_model(c)
    s = c.systems[0]
    purpose = "用 GFN2-xTB 比较同一复合物沿固定方向平移的离散采样点，检查相对总电子能和梯度。"
    assumptions = [
        _MOTION,
        (
            f"各帧与 s1 的 {c.size} 个原子同序，气相非周期，整个复合物总电荷 {s['charge']:+d}、闭壳层基态单重态。"
            "未推断或固定片段电荷。逐帧确认未切共价键、未碰撞，注意质子转移、电荷转移和电子态变化。"
        ),
        "3–8 帧等间距递增且含端点，1.0–20.0 Å，步长至少 0.01 Å。每帧 2–256 原子，合计最多 1024 个原子位置，限时 600 秒。限额不保证模型有效。",
        "每帧独立电子自洽，accuracy=0.1，最多 250 轮。300 K 只用于电子占据。总能单位为 Eh，原子力是负梯度（Eh/Bohr）。",
        _COMPARE,
        *_LIMITS,
    ]
    if s["charge"] or ion_target(c):
        assumptions.append(
            "离子簇长程静电作用明显。改变一个锚距会同时改变其他配位接触，不能拆成单对离子的贡献。"
        )
    if c.anion:
        assumptions.append("阴离子需用带弥散函数的更大基组复核电子束缚及电荷离域。")
    child.update(
        batch_source="distance",
        title="GFN2-xTB · 刚性片段间距离序列",
        direction=_DIRECTION,
        purpose=purpose,
        summary=purpose,
        assumptions=assumptions,
        limitations=_LIMITS.copy(),
        warnings=[*c.notes, *_LIMITS],
        cost="逐帧单点，成本随原子数、帧数及自洽迭代增加",
        steps=[
            _MOTION,
            _COMPARE,
            "若用完整批次中的一帧另启松弛，将解除刚性距离条件，优化后距离可能变化。",
            _CONTROL,
        ],
        keywords=["GFN2-xTB", "semiempirical tight binding", *_keywords(c)],
    )
    return child


def _keywords(c):
    words = ["noncovalent interaction"]
    if c.has(r"水二聚体|氢键|hydrogen.bond|water dimer", all_text=True):
        words.append("hydrogen bond")
    if ion_target(c):
        words.append("coordination chemistry")
        if "Li" in c.elements:
            words.append("lithium ion")
    return words


def distance_requested(c: Context) -> bool:
    """Do not redirect binding, counterpoise or reaction studies to a rigid scan."""
    if not c.has(r"距离(?:序列|扫描)|锚距|distance (?:series|scan)|separation scan"):
        return False
    if c.has(_BINDING):
        return False
    return c.has(XTB_PATTERN) or c.has(
        r"刚性|刚体|固定取向|片段间|分子间|氢键|非共价|水二聚体|配位簇|离子对|"
        r"rigid|inter.?fragment|intermolecular|non.?covalent|hydrogen.bond|water dimer|ion pair"
    )


def distance_options(c: Context) -> list[dict]:
    """Keep the primary input a single point. Only the batch workflow moves atoms."""
    check = replace(c, blockers=c.blockers.copy(), notes=c.notes.copy())
    try:
        _check_model(check)
    except ValueError as exc:
        check.blockers.append(str(exc))
    words = _keywords(check)
    first = xtb_plan(check, _DIRECTION, words, steps=[_MOTION, _COMPARE, _CONTROL], notes=_LIMITS)
    first["summary"] = (
        "选择此方案后，另在距离序列中设置两锚、区间和帧数，预览后逐帧比较总能和原子力。直接单点只计算原始几何。"
        if first["ready"]
        else "请先核实非共价模型、两个片段和电子态，再准备距离序列。"
    )
    control = reference(
        check,
        _DIRECTION,
        words,
        [
            "此处只导出当前原始几何的单点。按实际采样的完整 XYZ 分别新建同条件项目，逐帧核对总电子能。",
            "用同一组锚距、同一参考帧分别比较各方法的相对能曲线，避免跨方法相减绝对总能。",
        ],
        ionic=ion_target(check),
    )
    return (
        [control, first]
        if c.has(r"\bdft\b|密度泛函|wb97xd|ωb97x-d") and not c.has(XTB_PATTERN)
        else [first, control]
    )
