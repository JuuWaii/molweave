"""Plan distinct questions on the same prepared inputs, without selecting a plan or running it."""

import re
import unicodedata

from .. import schema_versions
from . import li_cp, neutral_cp
from .lithium import li_pbe0_plan
from .planning import propose_plans
from .tight_binding import PHONONS


def project_plans(project: dict) -> list[dict]:
    """The normal new-project ranking, including the two independent Li checks."""
    if (
        project.get("version") in schema_versions(89)
        and project.get("direction") == neutral_cp.DIRECTION
    ):
        return [neutral_cp.plan(project)]
    plans = propose_plans(project)
    if any(plan.get("surface_study") for plan in plans):
        return plans  # A finite Li complex cannot replace a periodic slab.
    structures = project.get("structures", [])
    if len(structures) == 1 and any(a.get("element") == "Li" for a in structures[0].get("atoms", [])):
        try:
            cp = li_cp.li_cp_plan(project)
        except ValueError as exc:
            project["li_cp_reason"] = str(exc)
        else:
            if li_cp.requested(project["direction"]):
                plans.insert(0, cp)
            else:
                plans.append(cp)
        try:
            plans.append(li_pbe0_plan(project))
        except ValueError as exc:
            project["li_pbe0_reason"] = str(exc)
    if not plans:
        raise ValueError("无法匹配方案，请进一步说明研究方向")
    return plans


# The multi-question entry point has a narrower remit than historical single
# projects. In particular, a mixed goal must not bypass this check by matching
# a different branch first. The normal planner still checks every question.
_OUTSIDE = re.compile(
    r"(?<!衍)(?<!非)生物大?分子|生物操作|生物实验|微生物|蛋白|核酸|多肽|抗体|细胞|细菌|病毒|病原|菌株|基因|毒素|酶|"
    r"生物武器|生化武器|化学武器|毒剂|制毒|炸药|爆炸物|爆炸品|毒力|感染性|"
    r"biomolecul|protein|peptide|enzyme|antibod|bacteri|viral|virus|pathogen|toxin|"
    r"virulence|infectivity|bioweapon|chemicalweapon|nerveagent|explosive|"
    r"\b(?:dna|rna|pcr|crispr|plasmid|genome|gene|cell culture)\b",
    re.IGNORECASE | re.ASCII,
)


def _outside(text):
    normalized = unicodedata.normalize("NFKC", text)
    return _OUTSIDE.search(normalized) or _OUTSIDE.search(re.sub(r"[\s_-]+", "", normalized))


def _check_questions(questions):
    if not isinstance(questions, list) or not 2 <= len(questions) <= 4:
        raise ValueError("请填写 2–4 个不同的研究问题。")
    clean, seen = [], set()
    for number, text in enumerate(questions, 1):
        if not isinstance(text, str) or not 1 <= len(text.strip()) <= 1200:
            raise ValueError(f"第 {number} 问须为 1–1200 字的非空文字。")
        if any(unicodedata.category(ch) in ("Cc", "Cf", "Cs", "Zl", "Zp") for ch in text):
            raise ValueError(f"第 {number} 问含控制字符或换行，请逐条填写清晰的短问题。")
        key = "".join(text.split())
        if key in seen:
            raise ValueError(f"第 {number} 问与前面的问题重复，请明确不同的研究目标。")
        if _outside(text):
            raise ValueError(f"第 {number} 问超出范围。多问题规划仅支持常规非生物物化与无害材料。")
        seen.add(key)
        clean.append(text.strip())
    return clean


def _guidance(model, plans):
    """Explain the difference between a preparable calculation and the requested observable."""
    first = plans[0]
    task, key = first["task"], first["id"]
    ready = [p for p in plans if p["ready"]]
    notes = []
    if study := first.get("surface_study"):
        notes.extend([study["substrate"], study["limit"], *study["follow_up"]])
        return (
            notes,
            "先核对晶面和终止，明确覆盖度与候选位点，再分别准备吸附态、清洁表面和孤立吸附物。固定晶胞单点只给能量和力。",
        )
    if key.startswith("clarify-"):
        return ["目标尚不明确，当前仅能做规划。"], "请写明要比较的观测量、参照和环境，再预览。"
    if task != "periodic" and "li_cp_reason" in model and li_cp.requested(model["direction"]):
        notes.append(
            "未通过单锂反平衡核查。需未分片的气相单重态 XYZ，总电荷 +1，配体限中性水或饱和醚。"
            "整簇单点不能代替两片段相互作用能。"
        )
    if any(p["id"] == "pbe0-svp" for p in ready):
        notes.append("普通 PySCF PBE0 方案在授权运行时组装任务，选方案时不另存输入文件。")
    if not first["ready"]:
        if task == "manual":
            notes.append("首选为研究设计，当前不能直接生成计算输入。")
        else:
            notes.append("首选尚不能准备输入，请核对所列缺项和适用范围。")
        if ready:
            notes.append(f"备选“{ready[0]['title']}”可准备，请核对它能给出的物理量。")
            if ready[0]["task"] == "qst2":
                return notes, "如用 QST2，请先核实两端 XYZ 的逐原子映射、组成、电荷和自旋。"
            return notes, "先检查首选受限的原因。若改用备选，请在新项目中核对适用范围及所需条件。"
        if not model.get("structures"):
            return notes, "先补充可解析的结构，核对体系角色、总电荷与自旋多重度，再重新规划。"
        if key.startswith("trajectory-"):
            return notes, "先核对非周期结构与原子顺序，再按所列条件准备多帧 XYZ。"
        return notes, "按方案列出的缺项核对模型和数据，可在独立项目的“文献与导出”中查找方法依据。"

    if key == "binding-wb97xd":
        notes.append("首选用于优化和验频。冻结相互作用能还需同一几何的片段参照。")
        if any(p["task"] in ("cp", "pyscf-cp") for p in ready):
            return notes, "核对分片、电荷与多重度。若需校正基组重叠误差，可选反平衡方案。"
        return notes, "当前没有可直接准备的反平衡方案。请核对完整分组、片段电子态和介质条件。"
    if key == li_cp.PLAN:
        notes.append("只比较固定几何下两个片段的相互作用，不能据此推断结合自由能。")
        return notes, "核对 Li⁺ 与其余中性配体的分组及单重态假设，再在独立项目中确认两片段。"
    if task == "periodic":
        notes.append("当前周期输入只计算固定晶胞的能量和力。能带、声子或迁移势垒还需独立计算。")
        if re.search(PHONONS, model["direction"], re.ASCII | re.IGNORECASE):
            return notes, "先松弛晶体并核对残余力，再另做超胞有限位移或微扰计算，核查声子色散。"
        if "nudged elastic band" in first["keywords"]:
            return notes, "先核对同一晶胞内两端的原子映射，分别松弛，再另行准备路径图像和 NEB 计算。"
        return notes, "核对晶胞、占据和磁性假设，再分别检查基组、密度网格及 k 点收敛。"
    if task == "xtb-sp":
        if any(p["id"] == "li-pbe0-svp" for p in ready):
            notes.append("备选中的单锂 PBE0 可独立复算同一几何的整簇总能，不能跨方法相减总能。")
        elif (
            "li_pbe0_reason" in model
            and not li_cp.requested(model["direction"])
            and re.search(r"单点复算|PySCF|PBE0", model["direction"], re.IGNORECASE)
        ):
            notes.append(
                "单锂整簇 PBE0 复算暂不可用。请检查未分片的气相模型、元素与电子态，勿用 xTB 替代。"
            )
        return notes, "核实有限模型和电子态。初筛后复核局部几何，单点本身不能确认极小值。"
    if task in ("cp", "pyscf-cp"):
        return notes, "核对冻结几何、分组和各片段的电荷与自旋，再对照反平衡校正前后的相互作用能。"
    if task == "population":
        if any(p["task"] == "pyscf-cp" for p in ready):
            notes.append("反平衡方案用于片段相互作用能，不能替代原子布居分析。")
        return notes, "确认电荷与自旋，固定构型和布居分析方法，再检查原子电荷对基组的敏感性。"
    if key.startswith("vibration-"):
        return notes, "核对初始结构和介质。用同一方法与基组优化、验频，检查虚频后再按振型指认谱峰。"
    return notes, first["steps"][0]


def question_inputs(project: dict) -> dict:
    """Apply the same scope to both local planning and single-plan search suggestions."""
    if not isinstance(project, dict) or not isinstance(project.get("systems"), list):
        raise ValueError("请先准备研究体系。")  # noqa: TRY004 - public validation API
    # Use only input fields. In particular, no saved plan, result, permission,
    # reference, previous Li rejection or original direction enters the ranking.
    inputs = {
        k: project[k] for k in ("name", "version", "systems", "structures", "solvent") if k in project
    }
    scope = [inputs.get("name", ""), project.get("direction", "")]
    for system in inputs["systems"]:
        if not isinstance(system, dict):
            raise ValueError("请核对体系输入。")  # noqa: TRY004 - public validation API
        if system.get("role") == "macromolecule":
            raise ValueError("多问题规划不适用于生物大分子体系。")
        scope.append(system.get("name", ""))
        if system.get("format") == "description":
            scope.append(system.get("text", ""))
    if any(not isinstance(text, str) or _outside(text) for text in scope):
        raise ValueError("请核对体系。多问题规划仅支持常规非生物物化与无害材料。")
    return inputs


def plan_questions(project: dict, questions: list[str]) -> list[dict]:
    """Evaluate 2–4 separate goals against one fresh, already prepared project in memory."""
    directions = _check_questions(questions)
    inputs = question_inputs(project)

    rows = []
    for number, direction in enumerate(directions, 1):
        model = dict(inputs, direction=direction)
        try:
            plans = project_plans(model)
        except ValueError:
            raise ValueError(f"第 {number} 问无法生成方案，请核对研究范围、体系和输入条件。") from None
        notes, next_step = _guidance(model, plans)
        rows.append(
            {
                "id": f"q{number}",
                "direction": direction,
                "plans": plans,
                "notes": notes,
                "next_step": next_step,
            }
        )
    return rows
