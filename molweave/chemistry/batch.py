"""Offline scientific eligibility for a separately consented set of xTB single points."""

from dataclasses import replace

from .context import context
from .planning import propose_plans
from .tight_binding import xtb_plan

XTB = "xtb-gfn2"
RDKIT = "rdkit-conformers"


def _selected(project):
    """Rebuild the source recipe. Neither a saved flag nor a result grants eligibility."""
    if not isinstance(project, dict) or project.get("selected_plan_id") not in (XTB, RDKIT):
        raise ValueError("请先选择 GFN2-xTB 单点或 RDKit 代表构象方案。")
    key = project["selected_plan_id"]
    source = next((p for p in propose_plans(project) if p["id"] == key), None)
    if not source:
        raise ValueError("所选方案与当前研究方向或体系不符，请重新准备并选择。")
    if not source["ready"]:
        raise ValueError("当前体系不满足批量单点条件。" + " ".join(source["blockers"]))
    # Older projects do not have a recipe_version. Validate executable fields
    # rather than display text, and leave every original record untouched.
    if "plans" in project:
        saved = project["plans"]
        if not isinstance(saved, list):
            raise ValueError("原方案列表格式无效，请重新准备项目。")
        matches = [p for p in saved if isinstance(p, dict) and p.get("id") == key]
        fields = ("method", "basis", "engines", "task", "system_ids", "solvent_model")
        if (
            len(matches) != 1
            or matches[0].get("ready") is not True
            or any(matches[0].get(k) != source[k] for k in fields)
        ):
            raise ValueError("保存的方案与当前体系或方法不一致，请重新核实原方案。")
    return source


def _check_original(s):
    original, st = s["source_system"], s["structure"]
    if (
        type(original.get("charge")) is not int
        or type(original.get("multiplicity")) is not int
        or original["multiplicity"] != 1
    ):
        raise ValueError("原体系需明确总电荷和单重态，不能从 XYZ 标题或默认值推断。")
    if not original.get("text", "").strip() or not st.get("atoms"):
        raise ValueError("请提供完整的原始输入与已准备的三维结构。")
    if st.get("periodic", False) is not False or st.get("pbc", []) not in ([], [False, False, False]):
        raise ValueError("批量单点只接受明确的非周期边界。")
    if original.get("fragments", []) != st.get("fragments", []):
        raise ValueError("原始分片与已准备结构不一致，需重新核对。")
    if s["format"] in ("xyz", "pdb"):
        from molweave.visual import prepare_structure

        fresh = prepare_structure(original)
        if fresh["cell"] or any(fresh["pbc"]) or fresh["atoms"] != s["atoms"]:
            raise ValueError("原始坐标、顺序或周期边界与解析结构不一致，请重新准备。")
    elif s["format"] == "smiles":
        # Verify the graph, never regenerate a stochastic starting conformer.
        # Element order, formal charge and radical state are checked in xtb_plan.
        from rdkit import Chem

        mol = Chem.AddHs(Chem.MolFromSmiles(original["text"].strip()))
        expected = sorted(
            [*sorted((b.GetBeginAtomIdx() + 1, b.GetEndAtomIdx() + 1)), b.GetBondTypeAsDouble()]
            for b in mol.GetBonds()
        )
        if st.get("bonds") != expected:
            raise ValueError("SMILES 键表与已准备的结构不一致，请核对原子编号及连接关系。")


def batch_xtb_plan(project: dict) -> dict:
    """Produce a fresh secondary plan. Frame selection and execution are separate."""
    try:
        return _batch_plan(project)
    except (TypeError, KeyError, IndexError, OverflowError) as exc:
        raise ValueError("批量单点的项目字段或已准备结构无效，请重新核对。") from exc


def _batch_plan(project):
    source = _selected(project)
    if not isinstance(project.get("solvent", ""), str):
        raise ValueError("请明确气相或显式有限簇条件。")  # noqa: TRY004 - public contract
    c = replace(context(project), legacy=False)
    if len(c.systems) != 1 or c.systems[0]["id"] != "s1":
        raise ValueError("批量 xTB 仅比较同一个已准备体系 s1 的多帧几何。")
    s = c.systems[0]
    rdkit = source["id"] == RDKIT
    origin = (
        "使用本轮 RDKit 成功生成并选定的代表构象，保留代表序号与本批帧序号的对应。MMFF94s 势能与 xTB 总能各自取相对值，不跨方法相减。"
        if rdkit
        else "使用明确提交的多帧 XYZ，以输入顺序编号。坐标单位为 Å，不自动平移、重排、补氢或优化。"
    )
    purpose = "在同一电子态和计算条件下比较候选几何的 GFN2-xTB 单点相对能和原子力，筛选待复核结构。"
    child = xtb_plan(
        c,
        "固定几何的多帧相对能与原子力",
        ["conformational analysis"] if rdkit else source["keywords"],
        steps=[
            origin,
            "所有帧都收敛并通过复核后，用各帧总能减去本批最低总能。出现失败或缺帧时保留原始记录，不给出完整排序或最低帧。",
            "对接近的能差检查自洽与数值精度、构型采样和方法敏感性，必要时用同级含色散 DFT 复核。不能只凭能差大小判定实验可分辨性。",
        ],
    )
    if not child["ready"]:
        raise ValueError("批量 xTB 准入失败。" + " ".join(child["blockers"]))
    _check_original(s)
    child.update(
        title="GFN2-xTB · 多帧固定几何比较",
        summary=purpose,
        purpose=purpose,
        assumptions=[
            origin,
            f"每帧须与 s1 的 {len(s['atoms'])} 个原子逐一同序对应，总电荷 {s['charge']:+d}，闭壳层基态单重态。请人工确认同元素原子身份、分片、质子化与立体化学。",
            "非周期气相或原样保留的显式有限簇，不含隐式介质。请保持相同组分、溶剂分子数和边界条件。",
            "每批 2–8 帧、每帧 2–256 原子、总计最多 1024 个原子位置。这些限额只控制资源消耗，不能证明模型可靠。",
            "GFN2-xTB 是参数化近似。总能以 Eh 记录，原子力为负梯度（Eh/Bohr）。300 K 仅用于电子占据。核对自洽收敛、受力较大的原子和近简并情况。",
            "本批能量最低的结构未必是平衡构型。相对电子能不含弛豫、零点、热和熵修正，不能直接给出结合自由能、构象布居或动力学结论。",
        ],
    )
    return child


def xtb_batch_example() -> str:
    """Three artificial geometries. Only Li24 moves relative to the original ligand."""
    from molweave.examples import EXAMPLES

    demo = next((p for p in EXAMPLES if p["name"] == "二甘醇二甲醚与锂离子"), None)
    if not demo or len(demo["systems"]) != 1:
        raise ValueError("缺少二甘醇二甲醚与锂离子的基础示例。")
    system = demo["systems"][0]
    first = system["text"].strip("\r\n")
    rows = first.splitlines()
    if (
        system["charge"] != 1
        or system["multiplicity"] != 1
        or len(rows) != 26
        or rows[0] != "24"
        or rows[-1].split()[0] != "Li"
        or [float(x) for x in rows[-1].split()[1:]] != [0.0, 0.0, 0.0]
    ):
        raise ValueError("基础示例的锂位置、原子数或电荷态已变更，需重新核查多帧初猜。")
    frames = [first]
    for i, shift in enumerate(((0.25, 0, 0), (0, 0, 0.35)), 2):
        title = f"Frame {i} of 3, manually displaced Li24, illustrative non-equilibrium unoptimized geometries, angstrom"
        lithium = "Li " + " ".join(f"{d:.8f}" for d in shift)
        frames.append("\n".join([rows[0], title, *rows[2:-1], lithium]))
    return "\n".join(frames) + "\n"
