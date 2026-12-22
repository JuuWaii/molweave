"""Offline planning for two matched GFN2-xTB points, gas then named ALPB."""

import re
from dataclasses import replace

from .complexes import METAL_ION, ion_mismatch, ion_target
from .context import MAIN, METALS, SOLVENTS, Context, groups_ok
from .molecular import molecular_checks, solvation
from .tight_binding import ALKALI, BULK_MODEL, PHONONS, xtb_issues

ALPB = "xtb-alpb"
# Named parameter sets checked in tblite 0.8.0, not a list of dielectric constants.
_MEDIA = {
    "water": "Water",
    "acetonitrile": "Acetonitrile",
    "methanol": "Methanol",
    "ethanol": "Ethanol",
    "acetone": "Acetone",
    "dmso": "DiMethylSulfoxide",
    "thf": "TetraHydroFuran",
    "toluene": "Toluene",
}
_NAMES = {label: key for key, label in _MEDIA.items()}
_ALIASES = {
    name.lower(): canonical for canonical, aliases in SOLVENTS.items() for name in (canonical, *aliases)
}
_ALIASES["dimethyl sulfoxide"] = "DiMethylSulfoxide"
_ALIASES["aqueous"] = "Water"
_OTHER_MEDIA = {
    "正己烷",
    "环己烷",
    "乙醚",
    "二甲基甲酰胺",
    "乙酸乙酯",
    "碳酸乙烯酯",
    "碳酸丙烯酯",
    "碳酸二甲酯",
    "碳酸二乙酯",
    "hexane",
    "cyclohexane",
    "diethyl ether",
    "dmf",
    "ethyl acetate",
    "dioxane",
}
_OTHER_TASK = (
    r"(?<!已)(?<!经)(?:优化|松弛)(?!后|过)|频率|光谱|分子动力学|扫描|势垒|能垒|解离能|溶解度|结合(?:自由)?能|"
    r"反应速率|反应路径|反应机理|氧化还原电位|电极电势|"
    r"optimi[sz](?!ed)|relaxation|frequenc|molecular dynamics|barrier|solubility|binding (?:free )?energ|"
    r"reaction (?:rate|mechanism|path)|redox potential|\b(?:md|scan|qst[23]|pka)\b"
)
_MENTION = re.compile(
    "|".join(
        rf"\b{re.escape(name)}\b" if name.isascii() else re.escape(name)
        for name in sorted(_ALIASES.keys() | _OTHER_MEDIA, key=lambda item: (-len(item), item))
    ),
    re.IGNORECASE | re.ASCII,
)


def alpb_solvents() -> dict[str, str]:
    """Fresh ordered mapping for the local selector."""
    return {key: SOLVENTS[label][0] for key, label in _MEDIA.items()}


def xtb_alpb_example() -> dict:
    from molweave.examples import DIGLYME_LI

    return {
        "name": "聚醚锂与乙腈溶剂对照",
        "direction": "聚醚与锂离子在气相和隐式溶剂中的 GFN2-xTB / ALPB 同构型单点对照",
        "description": "同一二甘醇二甲醚与 Li⁺ 配位初猜，固定几何，比较气相和隐式乙腈下的总能、原子力与部分电荷。未加入显式乙腈或反离子。",
        "solvent": "乙腈",
        "systems": [
            {
                "name": "二甘醇二甲醚与锂离子",
                "format": "xyz",
                "role": "complex",
                "charge": 1,
                "multiplicity": 1,
                "fragments": [list(range(1, 24)), [24]],
                "text": DIGLYME_LI,
            }
        ],
    }


def alpb_requested(c: Context) -> bool:
    if c.has(r"\balpb\b|analytical linearized poisson.boltzmann"):
        return True
    if not c.has(r"(?<![a-z])x[- ]?tb\b") or c.has(_OTHER_TASK):
        return False
    return c.has(
        r"溶剂(?:效应|对照|影响|化能|化自由能|响应|极化)|隐式(?:介质|溶剂)|连续介质|"
        r"溶液相|水相(?!互)|水溶液|溶液中|介质(?:响应|效应|对照)|"
        r"\bx-?tb\s*(?:溶剂化|solvation\b)|"
        r"solvent (?:effect|comparison|response)|implicit (?:solvent|solvation)|"
        r"solvation (?:energy|free energy|shift)|in solution|in water|aqueous"
    )


def _medium_problem(c: Context, code: str | None) -> str:
    if not code or _ALIASES.get(c.solvent_input.strip().lower()) != _MEDIA[code]:
        return (
            "ALPB 需要在溶剂栏明确填写一种支持的隐式介质。"
            + "、".join(alpb_solvents().values())
            + "。不能默认水或改用气相。"
        )
    if c.has(
        r"混合(?:溶剂|介质)|共溶剂|多种溶剂|混溶|混合物|mixed (?:solvent|medium)|solvent mixture|co.?solvent"
    ):
        return "只支持单一介质，不提供混合溶剂或多介质加权。请按目标环境另建模型。"
    if c.has(
        r"仅(?:算|做)?气相|只(?:算|做)气相|不(?:使用|用|加)隐式溶剂|gas(?:.phase)? only|no solvent"
    ):
        return "方向中的纯气相要求与 ALPB 配对冲突。请核实研究方向和介质。"
    # Look at direction, not project/solute labels. A named solute, e.g. acetone
    # in water, must not silently replace the explicitly selected solvent.
    for match in _MENTION.finditer(c.query):
        tail = c.query[match.end() :].lstrip()
        if (
            len(c.systems) == 1
            and match.group().lower() == c.systems[0]["source_system"].get("name", "").strip().lower()
            and re.match(r"的|气相|分子|\b(?:alpb|gfn2|xtb)\b", tail, re.IGNORECASE | re.ASCII)
        ):
            continue
        if re.match(
            r"在|于|作为溶质|作溶质|为溶质|分子|二聚体|合簇|合锂|配体|in\b|as solute",
            tail,
            re.IGNORECASE | re.ASCII,
        ):
            continue
        if _ALIASES.get(match.group().lower()) != _MEDIA[code]:
            return "研究方向与所选溶剂可能冲突。请明确区分溶质和唯一隐式介质，核对溶剂栏。"
    return ""


def _scope(c: Context) -> list[str]:
    if len(c.systems) != 1:
        return ["请只提交一个完整的 s1 体系，两相使用相同原子、坐标和电子态。"]
    s = c.systems[0]
    problems = ion_mismatch(c)
    if c.elements & METALS or c.has(METAL_ION + r"|过渡金属|transition metal", all_text=True):
        problems.append("本配对未核验过渡金属配位、氧化态或自旋面，请另选经验证的方法。")
    if (
        s["role"] not in {"primary", "complex", "polymer"}
        or c.has(BULK_MODEL + "|" + PHONONS, all_text=True)
        or c.has(
            r"晶胞|晶体|(?<!非)周期|固体表面|表面吸附|金属表面|晶格|蛋白|核酸|生物大分子|多肽|酶[活促]|"
            r"(?<!non-)(?<!non )\bperiodic|crystal|slab|protein|peptide|biomolecul|macromolecul|\b(?:pbc|dna|rna|enzyme)\b",
            all_text=True,
        )
    ):
        problems.append("仅限非周期有限分子或完整有限簇，不处理体相、周期表面、生物大分子或反应路径。")
    if c.has(_OTHER_TASK):
        problems.append(
            "本计划只做固定几何的配对单点。光谱、优化、反应机理、电势、酸碱平衡、溶解度和结合热力学需另作验证。"
        )
    if c.has(r"\b(?:gbsa|gbsa-solvation|cosmo|iefpcm|cpcm|pcm|smd|bar1mol|bar1m|reference state)\b"):
        problems.append("本配对固定使用 ALPB 和 gsolv。请分开定义其他溶剂模型或标准态。")
    return problems


def _geometry_problem(c: Context) -> str:
    from molweave.ensemble._batch import check_header
    from molweave.visual.formats import xyz_text

    from .batch import _check_original

    s = c.systems[0]
    st, raw = s["structure"], s["source_system"]
    if (
        raw.get("id") != "s1"
        or st.get("xyz") != xyz_text(st)
        or (s["fragments"] and (not st.get("fragments") or not groups_ok(st)))
    ):
        return "请重新准备可核对的原始坐标、原子顺序和片段。"
    try:
        _check_original(s)
        if s["format"] == "xyz":
            check_header(None, raw["text"].splitlines()[1], s["charge"])
    except ValueError as exc:
        return str(exc)
    return ""


def alpb_options(c: Context) -> list[dict]:
    code = _NAMES.get(c.solvent)
    zh = alpb_solvents().get(code)
    check = replace(c, blockers=c.blockers.copy(), notes=c.notes.copy())
    if problem := _medium_problem(c, code):
        check.blockers.append(problem)
    check.blockers.extend(_scope(c))
    problems = xtb_issues(c, alpb=True)
    if not problems and not check.blockers and (problem := _geometry_problem(c)):
        problems.append(problem)
    purpose = "在同一几何比较气相与 ALPB 隐式介质下的模型总能、原子力和部分电荷，初筛介质响应。"
    assumptions = [
        f"仅一个完整非周期有限体系 s1，{c.size} 个原子，闭壳层基态单重态。固定原子顺序、坐标、总电荷、组成和质子化状态。",
        f"先气相，再使用单一隐式介质 {zh}（{code}）。不自动添加显式溶剂分子、盐或反离子。"
        if code
        else "请明确一种已支持的 ALPB 介质。不猜测溶剂，也不退回气相。",
        "gsolv 采用 1 L 理想气体到 1 L 液体溶液的等体积约定。已含命名溶剂的经验项，不另加 1 bar 到 1 mol/L 的标准态换算。",
        "2–256 原子，固定 2 次单点串行，共用 600 秒。每侧独立自洽，accuracy=0.1，最多 250 轮。300 K 仅用于电子占据。",
        "两侧均成功后取 ΔE = E(ALPB) − E(gas)。任一侧失败均不报差值。负值仅说明本构型下 ALPB 模型总能较低。",
    ]
    limits = [
        "固定几何，未做介质优化、频率、零点与热修正或构象采样。差值不能直接作为实验溶剂化自由能、溶解度、结合能或反应机理。",
        "连续介质不解析具体溶剂取向、氢键网络和配体交换。原子力是负梯度，部分电荷依赖模型，不能指定氧化态。",
        "气相 GFN2-xTB 的引文不能代替 ALPB 方法与适用性证据。",
    ]
    if len(c.systems) == 1 and (q := c.systems[0]["charge"]) is not None:
        assumptions.append(f"两侧总电荷均为 {q:+d}。分片不固定局部电荷，不分解相互作用能。")
        if q or ion_target(c):
            limits.append(
                "离子须核实电势零点、反离子、配位壳层和电荷离域。单离子结果取决于参考约定，不能直接代表实际电解液。"
            )
        if q < 0:
            limits.append("阴离子在气相可能不束缚，需另用含弥散函数的基组核验电子脱附与密度尾部。")
    plan = check.plan(
        ALPB,
        "GFN2-xTB · 气相与 ALPB 配对单点",
        "固定几何的隐式溶剂效应",
        purpose,
        "GFN2-xTB",
        "内置参数化原子轨道",
        "低至中，需两次电子自洽",
        "GFN2-xTB 采用紧凑价层轨道、多极静电及自洽 D4 色散，不另选 Gaussian 基组。ALPB 近似求解线性化 Poisson–Boltzmann 问题，命名溶剂还含空腔、色散等非静电项及经验位移。保持相同几何以隔离模型环境变化。",
        limits,
        [
            "核实成键、质子化、总电荷及显式溶剂壳层。先预览气相与一个命名介质的共同输入，另行授权。",
            "核对两次自洽收敛、总能（Eh）、原子力（Eh/bohr）和电荷守恒。总能已含各自模型项，不重复相加。",
            "比较相同原子上的力矢量及部分电荷变化，另取多个合理构象验证趋势。过大的残余力提示复查初猜。",
            "用同几何含色散 DFT 和 IEFPCM 或 SMD 对照各自的两相能差，检查极化与弥散基组收敛、显式溶剂和标准态。不得跨方法相减绝对总能。",
        ],
        ["GFN2-xTB", "ALPB", "implicit solvation", "analytical linearized Poisson-Boltzmann"],
        engines=[ALPB],
        task=ALPB,
        blocks=problems,
        notes=limits,
    )
    plan.update(
        solvent_model="ALPB",
        solvent=code,
        solvent_zh=zh,
        convention="gsolv",
        purpose=purpose,
        assumptions=assumptions,
        limitations=limits.copy(),
    )
    molecular_checks(check, elements=MAIN | ALKALI)
    return [plan, *solvation(check)]


def alpb_xtb_plan(project: dict) -> dict:
    """Reconstruct the selected pair from the original project, never from a saved ready flag."""
    from .planning import propose_plans

    if not isinstance(project, dict) or project.get("selected_plan_id") != ALPB:
        raise ValueError("请先选择 GFN2-xTB 气相与 ALPB 配对单点方案。")
    try:
        plan = next((p for p in propose_plans(project) if p["id"] == ALPB), None)
        if not plan:
            raise ValueError("当前项目未请求 ALPB 配对。请明确方向与溶剂后重新建项。")
        if not plan["ready"]:
            raise ValueError("当前体系不满足 ALPB 配对条件。" + " ".join(plan["blockers"]))
        if "plans" in project:
            saved = project["plans"]
            if not isinstance(saved, list):
                raise ValueError("已保存的 ALPB 方案列表异常，请重新准备。")
            matches = [p for p in saved if isinstance(p, dict) and p.get("id") == ALPB]
            if matches != [plan] or matches[0].get("ready") is not True:
                raise ValueError("已保存的 ALPB 方案与当前条件不一致，请重新准备。")
        return plan
    except (TypeError, KeyError, IndexError, OverflowError) as exc:
        raise ValueError("ALPB 配对的原始项目或已准备结构无效，请重新核对。") from exc
