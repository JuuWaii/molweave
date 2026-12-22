"""Offline scientific checks for secondary, explicitly requested local relaxation."""

import json
import math
import subprocess
from copy import deepcopy

import pytest

from molweave import chemistry
from molweave.examples import EXAMPLES


def _selected(build, sample, key="xtb-gfn2", version="0.4.0"):
    p = build(sample["direction"], *deepcopy(sample["systems"]), solvent=sample["solvent"])
    p.update(name=sample["name"], version=version, selected_plan_id=key, results=[], literature=[])
    p["plans"] = chemistry.propose_plans(p)
    return p


@pytest.fixture
def lithium(build):
    return _selected(build, chemistry.xtb_relax_example())


def test_reproducible_hydration_seed_and_dft_control(lithium, render):
    demo = chemistry.xtb_relax_example()
    assert demo["solvent"] == "" and "尚未优化" in demo["description"]
    s = demo["systems"][0]
    assert (s["charge"], s["multiplicity"], s["role"]) == (1, 1, "complex")
    rows = s["text"].splitlines()
    assert rows[0] == "13" and "unoptimized" in rows[1]
    assert [r.split()[0] for r in rows[2:]] == ["Li"] + ["O", "H", "H"] * 4
    xyz = [list(map(float, r.split()[1:])) for r in rows[2:]]
    for i, radius in enumerate((1.99, 2.06, 1.97, 2.03)):
        oxygen, h1, h2 = xyz[1 + 3 * i : 4 + 3 * i]
        assert math.dist(xyz[0], oxygen) == pytest.approx(radius)
        for h in (h1, h2):
            assert math.dist(oxygen, h) == pytest.approx(0.9572)
            assert math.dist(xyz[0], h) > radius
        assert math.dist(h1, h2) == pytest.approx(2 * 0.9572 * math.sin(math.radians(52.26)))
    s["fragments"][0].append(55)
    assert (
        chemistry.xtb_relax_example()["systems"][0]["fragments"] == lithium["systems"][0]["fragments"]
    )
    primary, control, shell = lithium["plans"]
    assert [p["id"] for p in (primary, control, shell)] == [
        "xtb-gfn2",
        "cluster-wb97xd",
        "ion-shell-md",
    ]
    assert primary["ready"] and primary["task"] == "xtb-sp"
    assert control["ready"] and control["task"] == "sp" and not shell["ready"]
    _, files, _ = render(lithium, control["id"])
    assert "wB97XD/6-31++G(d,p) SP" in files["s1-sp.gjf"]
    assert "\n1 1\nLi " in files["s1-sp.gjf"]


def test_plan_independent_and_readonly(lithium, monkeypatch):
    def no_execution(*args, **kwargs):
        pytest.fail("planning cannot start an optimizer")

    monkeypatch.setattr(subprocess, "Popen", no_execution)
    lithium["results"] = [{"run_id": "old-record", "status": "success"}]
    lithium["literature"] = [{"title": "old-paper"}]
    old = deepcopy(lithium)
    child = chemistry.relax_xtb_plan(lithium)
    assert lithium == old
    assert child["id"] == child["task"] == "xtb-relax"
    assert child["engines"] == ["xtb"] and child["system_ids"] == ["s1"]
    assert child["ready"] is True and not child["blockers"] and child["solvent_model"] == ""
    assert child["method"] == "GFN2-xTB" and child["basis"] == lithium["plans"][0]["basis"]
    assert "GFN2-xTB" in child["purpose"] and "geometry optimization" in child["keywords"]
    assert "old-paper" not in str(child) and "old-record" not in str(child)
    assert "只有固定几何单点" not in str(child) and "2–256" not in str(child)
    for term in (
        "+1",
        "13",
        "单重态",
        "同序",
        "气相",
        "配位",
        "电子自洽",
        "0.0005 Eh/bohr",
        "能量下降",
        "分量",
        "未计算频率",
        "极小值",
        "自由能",
        "2–96",
        "120",
        "600",
    ):
        assert term in str(child["assumptions"])
    for term in (
        "L-BFGS",
        "300 K",
        "解析梯度",
        "失败",
        "频率",
        "虚频",
        "BSSE",
        "标准态",
        "极化",
        "弥散",
    ):
        assert term in str(child["steps"])
    assert child == chemistry.relax_xtb_plan(json.loads(json.dumps(old)))
    child["steps"].clear()
    assert lithium == old and chemistry.relax_xtb_plan(lithium)["steps"]


@pytest.mark.parametrize("version", ["0.1.0", "0.2.0", "0.3.0", "0.4.0"])
def test_rdkit_plan_requires_a_separately_checked_batch(build, version):
    butane = next(x for x in EXAMPLES if x["name"] == "丁烷")
    project = _selected(build, butane, "rdkit-conformers", version)
    if version == "0.1.0":
        for plan in project["plans"]:
            plan.pop("recipe_version", None)
    original = deepcopy(project)
    child = chemistry.relax_xtb_plan(project)
    assert project == original
    assert "已完整成功" in str(child["assumptions"]) and "代表序号" in str(child["assumptions"])
    assert "MMFF94s" in str(child["steps"]) and "去重" in str(child["assumptions"])
    assert child["method"] == "GFN2-xTB" and child["basis"] == "内置参数化原子轨道"
    assert all(p["id"] != child["id"] for p in project["plans"])
    project["structures"][0]["bonds"].clear()
    with pytest.raises(ValueError, match="键表"):
        chemistry.relax_xtb_plan(project)


@pytest.mark.parametrize("n", [2, 96, 97, 256])
def test_independent_atom_budgets(n, build, make_system):
    # Count boundary fixtures only. Avoid parity failures obscuring the budget.
    elements = (["O"] if n % 2 else []) + ["H"] * (n - n % 2)
    xyz = f"{n}\nbudget check\n" + "\n".join(
        f"{symbol} {i * 1.2} 0 0" for i, symbol in enumerate(elements)
    )
    p = build("GFN2-xTB unconstrained relaxation", make_system(xyz))
    p["selected_plan_id"] = "xtb-gfn2"
    assert chemistry.batch_xtb_plan(p)["ready"]
    if n <= 96:
        assert chemistry.relax_xtb_plan(p)["ready"]
    else:
        with pytest.raises(ValueError, match="2–96"):
            chemistry.relax_xtb_plan(p)


@pytest.mark.parametrize(
    "issue",
    [
        "selected",
        "recipe",
        "method",
        "spin",
        "charge",
        "missing",
        "solvent",
        "periodic",
        "stale",
        "order",
        "fragment",
        "multiple",
        "constraint",
        "scan",
        "open",
        "implicit",
        "transition",
    ],
)
def test_relaxation_rechecks_current_inputs(lithium, issue):
    p = lithium
    raw, st = p["systems"][0], p["structures"][0]
    if issue == "selected":
        p["selected_plan_id"] = "cluster-wb97xd"
    elif issue == "recipe":
        p["plans"][0]["task"] = "xtb-relax"
    elif issue == "method":
        p["plans"][0]["method"] = "GFN1-xTB"
    elif issue == "spin":
        raw["multiplicity"] = st["multiplicity"] = 3
    elif issue == "charge":
        raw["charge"] = st["charge"] = -1
    elif issue == "missing":
        del raw["charge"]
    elif issue == "solvent":
        p["solvent"] = "水"
    elif issue == "periodic":
        st["periodic"] = True
    elif issue == "stale":
        raw["text"] = raw["text"].replace("Li 0.", "Li 1.")
    elif issue == "order":
        st["atoms"][2], st["atoms"][3] = st["atoms"][3], st["atoms"][2]
    elif issue == "fragment":
        raw["fragments"] = []
    elif issue == "multiple":
        p["systems"].append(dict(raw, id="s2"))
        p["structures"].append(dict(st, id="s2"))
    else:
        p["direction"] += {
            "constraint": " 冻结原子",
            "scan": " relaxed scan",
            "open": " 开壳层单重态",
            "implicit": " ALPB",
            "transition": " 过渡态与 IRC",
        }[issue]
    old = deepcopy(p)
    with pytest.raises(ValueError):
        chemistry.relax_xtb_plan(p)
    assert old == p


@pytest.mark.parametrize(
    ("direction", "first"),
    [
        ("多帧 GFN2-xTB 单点比较与无约束松弛", "xtb-gfn2"),
        ("GFN2-xTB 轨迹分析、多帧 RMSD", "trajectory-alignment"),
        ("锂离子扩散电导率", "md-ion"),
        ("锂离子迁移势垒与过渡态 IRC", "ts-wb97xd"),
        ("水合锂振动光谱和频率", "vibration-b3lyp"),
        ("GFN2-xTB frequencies", "vibration-b3lyp"),
        ("GFN2-xTB saddle point optimization", "ts-wb97xd"),
        ("水合锂 GFN2-xTB 红外频率", "vibration-b3lyp"),
        ("水合锂的电子吸收与激发态", "td-b3lyp"),
        ("四水合锂离子水合自由能", "solvation-iefpcm"),
        ("hydration free energy", "solvation-iefpcm"),
        ("氧化还原电位", "redox-cycle"),
        ("离子水合簇 QTAIM 和 NBO", "bond-nbo"),
    ],
)
def test_property_precedence_and_geometry_scope(lithium, direction, first):
    lithium["direction"] = direction
    plans = chemistry.propose_plans(lithium)
    assert plans[0]["id"] == first
    assert 2 <= len(plans) <= 3
    if first == "xtb-gfn2":
        assert chemistry.relax_xtb_plan(lithium)["ready"]
    else:
        assert not chemistry.xtb_ready(lithium)
        with pytest.raises(ValueError):
            chemistry.relax_xtb_plan(lithium)
    if first == "solvation-iefpcm":
        assert "电势零点" in str(plans[0]["warnings"])


@pytest.mark.parametrize(
    ("direction", "element"),
    [
        ("氯离子水合 GFN2-xTB", "Cl"),
        ("NH₄⁺ hydration xTB", "N"),
        ("硫酸根与水的配位 xTB", "S"),
        ("PF₆⁻ hydration xTB", "P"),
        ("以LiPF6为盐的电解液局域配位 xTB", "P"),
        ("NaTFSI ion pair xTB", "Na"),
        ("KBF4 GFN2-xTB relaxation", "B"),
        ("二甘醇二甲醚与锂离子 xTB", "Li"),
    ],
)
def test_no_calculation_with_named_constituents_missing(build, direction, element):
    # A valid water molecule cannot stand in for the requested ion-containing model.
    p = build(direction)
    p["selected_plan_id"] = "xtb-gfn2"
    options = chemistry.propose_plans(p)
    assert options[0]["id"] == "xtb-gfn2"
    assert not any(a["ready"] for a in options)
    assert element in str(options[0]["blockers"])
    with pytest.raises(ValueError):
        chemistry.relax_xtb_plan(p)


@pytest.mark.parametrize(
    "target",
    [
        "铜离子配位 xTB",
        "Fe(II) ligand coordination xTB",
        "Cu²⁺ coordination xTB",
        "双核铁离子的磁交换耦合 xTB",
    ],
)
def test_incomplete_metal_placement_does_not_unlock_xtb(build, target):
    p = build(target)
    assert chemistry.propose_plans(p)[0]["id"] == "metal-dft"
    assert not chemistry.xtb_ready(p)


def test_counterion_and_solvent_charge_reference(build, make_system):
    sodium_chloride = "5\nsynthetic ion pair with one water\nNa 0 0 0\nCl 2.5 0 0\nO -2.4 0 0\nH -3 .75 0\nH -3 -.75 0"
    p = build("NaCl 离子对水合 GFN2-xTB", make_system(sodium_chloride, charge=0))
    p["selected_plan_id"] = "xtb-gfn2"
    assert chemistry.relax_xtb_plan(p)["ready"]
    assert "同电荷" in str(chemistry.relax_xtb_plan(p)["assumptions"])
    k_water = "4\nsynthetic geometry\nK 0 0 0\nO -2.4 0 0\nH -3 .75 0\nH -3 -.75 0"
    p = build("18-crown-6 与 K⁺配位 xTB", make_system(k_water, charge=1))
    assert not chemistry.xtb_ready(p)
    assert "醚氧配体" in str(chemistry.propose_plans(p)[0]["blockers"])


def test_method_and_boundary_are_explicit(build, silicon):
    assert not chemistry.xtb_ready(build("xTB GFN-FF 优化"))
    silicon["direction"] = "多帧 GFN2-xTB 晶体几何松弛"
    assert chemistry.propose_plans(silicon)[0]["id"].startswith("cp2k-")
    assert not chemistry.xtb_ready(silicon)


@pytest.mark.parametrize("version", ["0.2.0", "0.3.0"])
def test_keep_earlier_recipes_but_recheck_new_secondary_task(build, version):
    p = dict(build("气相水合氯离子 GFN2-xTB"), version=version, selected_plan_id="xtb-gfn2")
    p["plans"] = chemistry.propose_plans(p)
    before = deepcopy(p)
    assert p["plans"][0]["ready"]
    with pytest.raises(ValueError, match="旧方案"):
        chemistry.relax_xtb_plan(p)
    assert p == before
    assert not chemistry.xtb_ready(dict(p, version="0.4.0"))
    p["direction"] = "多帧 GFN2-xTB 单点比较"
    assert chemistry.propose_plans(p)[0]["id"] == "trajectory-alignment"
    assert chemistry.propose_plans(dict(p, version="0.4.0"))[0]["id"] == "xtb-gfn2"


def test_brominated_molecule_requires_other_dft_template(build, make_system):
    p = build("GFN2-xTB 初筛", make_system("CCBr", "smiles"))
    p["selected_plan_id"] = "xtb-gfn2"
    child = chemistry.relax_xtb_plan(p)
    assert child["ready"]
    assert "超出本地分子 DFT" in str(child["steps"]) and "ECP" in str(child["steps"])
    assert "6-31++G" not in str(child["steps"])


@pytest.mark.parametrize("direction", ["xTB 水相几何松弛", "xTB optimization in water", "xTB COSMO"])
def test_gas_phase_selection_cannot_supply_requested_medium(build, direction):
    project = dict(build(direction), selected_plan_id="xtb-gfn2")
    with pytest.raises(ValueError, match="溶液环境"):
        chemistry.relax_xtb_plan(project)
    assert chemistry.xtb_ready(build("GFN2-xTB 气相分子与水相互作用"))
