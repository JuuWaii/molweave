"""Offline scientific eligibility only. All coordinates here are illustrative inputs."""

from copy import deepcopy

import pytest

from molweave.chemistry import (
    li_pbe0_plan,
    propose_plans,
    xtb_alpb_example,
    xtb_batch_example,
    xtb_relax_example,
)
from molweave.examples import EXAMPLES
from molweave.visual.formats import xyz_text

XYZ = """4
synthetic
O 0 0 0
H 0.757 0.586 0
H -0.757 0.586 0
Li 0 -1.95 0
"""
GOAL = "单锂含氧簇气相固定几何单点复算"
DRAFT = "气相分子电子结构与偶极矩"


@pytest.fixture
def small(build, make_system):
    return build(GOAL, make_system(XYZ, charge=1))


def test_optional_plan_has_no_side_effect_or_inherited_evidence(build):
    example = next(item for item in EXAMPLES if item["name"] == "二甘醇二甲醚与锂离子")
    p = build(example["direction"], *example["systems"])
    primary = propose_plans(p)
    assert [x["id"] for x in primary] == ["xtb-gfn2", "cluster-wb97xd", "ion-shell-md"]
    plan = li_pbe0_plan(p)
    expected = {
        "id": "li-pbe0-svp",
        "task": "pyscf-sp",
        "method": "PBE0",
        "basis": "def2-SVP",
        "ready": True,
        "system_ids": ["s1"],
        "engines": ["pyscf"],
        "blockers": [],
        "recipe_version": 2,
    }
    assert expected.items() <= plan.items()
    assert "solvent_model" not in plan
    assert "76 个电子" in plan["summary"] and "24 个原子" in plan["summary"]
    assert "Li24" in str(plan["warnings"]) and str(plan["warnings"]).count("2.10") == 3
    assert {"PBE0", "def2-SVP", "single point energy", "lithium ion"} == set(plan["keywords"])
    for term in (
        "RKS",
        "25%",
        "极化",
        "双 ζ",
        "弥散",
        "色散",
        "基组",
        "网格",
        "level 3",
        "1e-10",
        "80 轮",
        "单线程",
        "300 秒",
        "氧化态",
        "闭壳层",
        "xTB",
        "新项目",
        "授权",
        "配位数",
        "稳定性",
        "结合自由能",
        "动力学",
        "不能跨方法相减总能",
    ):
        assert term in str(plan)
    assert propose_plans(p) == primary
    p.update(
        plans=primary,
        selected_plan_id="xtb-gfn2",
        results=[{"method": "GFN2-xTB"}],
        version="0.12.0",
        authorized=True,
    )
    before = deepcopy(p)
    assert li_pbe0_plan(p) == plan
    assert p == before and propose_plans(p) == primary
    # Even if a saved plan is altered, a new recipe uses the current explicit model only.
    p.update(version="0.1.0", plans=[{"id": "li-pbe0-svp", "basis": "STO-3G"}])
    assert li_pbe0_plan(p) == plan
    p["systems"][0]["charge"] = 0
    with pytest.raises(ValueError, match="总电荷"):
        li_pbe0_plan(p)


def test_three_single_frame_inputs_and_draft_header(build, make_system):
    lines = xtb_batch_example().splitlines()
    for offset in (0, 26, 52):
        frame = "\n".join(lines[offset : offset + 26])
        p = build("gas phase lithium coordination", make_system(frame, charge=1, role="complex"))
        assert li_pbe0_plan(p)["ready"]
    # Exercise the metadata emitted by the xTB workflow, without claiming a relaxation.
    lines[1] = "MolWeave GFN2-xTB Angstrom charge=1 multiplicity=1"
    p = build(DRAFT, make_system("\n".join(lines[:26]), charge=1, name="二甘醇二甲醚与锂离子 · 松弛后"))
    plan = li_pbe0_plan(p)
    assert "不输出原子力或偶极矩" in str(plan["warnings"])


@pytest.mark.parametrize(
    ("goal", "solvent"),
    [
        (GOAL, "气相"),
        ("水合锂配位的电子结构", "真空"),
        ("xTB 松弛后同构型单点复算", "无溶剂"),
        ("非周期显式水合簇的 PBE0 单点", "gas"),
        ("non-periodic cluster single-point energy", " gas phase "),
        ("PBE0/def2-SVP on the relaxed geometry", "VACUUM"),
    ],
)
def test_water_cluster_in_vacuum(small, goal, solvent):
    p = dict(small, direction=goal, solvent=solvent)
    plan = li_pbe0_plan(p)
    assert "12 个电子" in plan["summary"] and "O1 1.95" in str(plan["warnings"])
    assert all("pyscf" not in old["engines"] for old in propose_plans(p))


def test_small_ether_with_li_first(build, make_system):
    xyz = """10
synthetic dimethyl ether and Li
Li 0 -2.00 0
O 0 0 0
C 1.20 0.80 0
C -1.20 0.80 0
H 2.076 0.16 0
H -2.076 0.16 0
H 1.20 1.44 0.89
H 1.20 1.44 -0.89
H -1.20 1.44 0.89
H -1.20 1.44 -0.89
"""
    p = build("醚氧配位的气相单点", make_system(xyz, charge=1))
    plan = li_pbe0_plan(p)
    assert "28 个电子" in plan["summary"] and "O2 2.00" in str(plan["warnings"])


@pytest.mark.parametrize("example", [xtb_relax_example, xtb_alpb_example])
def test_do_not_drop_explicit_groups_or_medium(build, example):
    data = example()
    p = build(data["direction"], *data["systems"], solvent=data["solvent"])
    before = deepcopy(p)
    with pytest.raises(ValueError, match="分片"):
        li_pbe0_plan(p)
    assert p == before and propose_plans(p)[0]["ready"]


@pytest.mark.parametrize("side", ["systems", "structures"])
@pytest.mark.parametrize(
    ("field", "value", "reason"),
    [
        ("id", "s2", "s1"),
        ("format", "pdb", "XYZ"),
        ("role", "ts", "主体系"),
        ("charge", True, "总电荷"),
        ("charge", -1, "总电荷"),
        ("charge", 1.0, "总电荷"),
        ("multiplicity", True, "多重度"),
        ("multiplicity", 3, "多重度"),
        ("fragments", [[1, 2, 3], [4]], "分片"),
        ("cell", [[1, 0, 0], [0, 1, 0], [0, 0, 1]], "晶胞"),
        ("periodic", True, "周期"),
        ("pbc", [True, False, False], "周期"),
        ("pbc", [0, 0, 0], "周期"),
        ("solvent", "water", "气相"),
    ],
)
def test_reject_inconsistent_metadata(small, side, field, value, reason):
    small[side][0][field] = value
    with pytest.raises(ValueError, match=reason):
        li_pbe0_plan(small)


@pytest.mark.parametrize("key", ["charge", "multiplicity"])
@pytest.mark.parametrize("side", ["systems", "structures"])
def test_no_state_from_missing_values(small, key, side):
    del small[side][0][key]
    with pytest.raises(ValueError, match="明确整数"):
        li_pbe0_plan(small)


@pytest.mark.parametrize("key", ["systems", "structures"])
def test_exactly_one_prepared_system(small, key):
    item = small[key].pop()
    with pytest.raises(ValueError, match="s1"):
        li_pbe0_plan(small)
    small[key] = [item, item]
    with pytest.raises(ValueError, match="s1"):
        li_pbe0_plan(small)


@pytest.mark.parametrize(
    "xyz_header", ["charge=0", "spin=2", "triplet", 'pbc="F F F"', "units=cm", "ALPB", "solvent=water"]
)
def test_conflicting_header_is_never_silently_ignored(build, make_system, xyz_header):
    xyz = XYZ.replace("synthetic", xyz_header)
    p = build(GOAL, make_system(xyz, charge=1))
    with pytest.raises(ValueError):
        li_pbe0_plan(p)


@pytest.mark.parametrize("coordinate", [float("inf"), float("nan"), False, 1e5, 0.005])
def test_reparse_raw_even_when_prepared_atoms_and_xyz_agree(small, coordinate):
    st = small["structures"][0]
    st["atoms"][0]["x"] = coordinate
    st["xyz"] = xyz_text(st)
    with pytest.raises(ValueError):
        li_pbe0_plan(small)


def test_edited_original_and_source(small):
    raw, st = small["systems"][0], small["structures"][0]
    raw["text"] = st["original"] = XYZ.replace("-1.95", "-2.05")
    with pytest.raises(ValueError, match="重新准备"):
        li_pbe0_plan(small)


def test_odd_electron_input_cannot_borrow_prepared_singlet(small):
    raw, st = small["systems"][0], small["structures"][0]
    raw["text"] = st["original"] = XYZ.replace("4\n", "3\n").replace("H -0.757 0.586 0\n", "")
    del st["atoms"][2]
    st["xyz"] = xyz_text(st)
    with pytest.raises(ValueError, match="电子数"):
        li_pbe0_plan(small)


@pytest.mark.parametrize("solvent", ["水", "Acetonitrile", "unknown", None, False])
def test_no_implicit_medium_fallback(small, solvent):
    with pytest.raises(ValueError, match="气相"):
        li_pbe0_plan(dict(small, solvent=solvent))


@pytest.mark.parametrize(
    "goal",
    [
        "猜一下",
        "钠离子配位",
        "四水合锂配位",
        "聚醚锂单点",
        "diglyme single point",
        "自由基单点",
        "开壳层单重态配位",
        "激发态单点",
        "triplet electronic structure",
        "单点复算与迁移势垒",
        "配位数分布",
        "气相结合自由能",
        "反平衡单点",
        "单点与谐振频率",
        "single-point BSSE",
        "fixed geometry binding energy",
        "transition state single point",
        "ion transport and coordination",
        "配位与分子动力学",
        "晶体锂离子配位",
        "体相配位",
        "表面单点",
        "protein coordination",
        "配位场反应",
        "配位与几何优化",
        "配位与氧化还原电位",
        "配位与氧化态",
        "单点与 NBO",
        "partial charges by single point",
        "ALPB paired single point",
        "PCM single point",
        "single point in acetonitrile",
        "气相与水中配位",
        "水相锂离子配位",
        "aqueous coordination",
        "SMD 溶剂单点",
        "水溶液电子结构",
        "溶剂化能单点",
        "周期材料电子结构",
        "HF/STO-3G 单点",
        "MP2 配位能",
        "PBE0-D3 single point",
        "PBE0/def2-TZVP 电子结构",
    ],
)
def test_no_substitution_for_other_properties_or_composition(small, goal):
    with pytest.raises(ValueError):
        li_pbe0_plan(dict(small, direction=goal))


@pytest.mark.parametrize("distance", ["1.50", "3.00"])
def test_li_o_contact_endpoints(build, make_system, distance):
    p = build(GOAL, make_system(XYZ.replace("1.95", distance), charge=1))
    assert li_pbe0_plan(p)["ready"]


@pytest.mark.parametrize(
    ("xyz", "reason"),
    [
        (XYZ.replace("Li", "Na"), "恰有"),
        (XYZ.replace("O 0", "C 0"), "至少"),
        (XYZ.replace("O 0", "S 0"), "仅含"),
        (XYZ.replace("H 0.757", "Li 0.757"), "恰有"),
        (XYZ.replace("1.95", "1.499999"), "1.50"),
        (XYZ.replace("1.95", "3.000001"), "3.00"),
        (XYZ.replace("0.757 0.586", "0.4 0.1"), "过近"),
        (XYZ.replace("-0.757", "-5.757"), "脱离"),
        ("2\nsynthetic\nLi 0 0 0\nO 2 0 0", "缺少"),
        ("3\nsynthetic\nLi 0 0 0\nO 2 0 0\nO 3.21 0 0", "缺少"),
        ("7" + XYZ[1:] + "O 10 0 0\nH 10.757 0.586 0\nH 9.243 0.586 0", "脱离"),
        ("13" + XYZ[1:] + "".join(f"O {i + 4} 0 0\n" for i in range(9)), "80"),
        ("25" + XYZ[1:] + "".join(f"C {i + 4} 0 0\n" for i in range(21)), "24"),
    ],
)
def test_composition_budget_and_proximity(build, make_system, xyz, reason):
    p = build(GOAL, make_system(xyz, charge=1))
    with pytest.raises(ValueError, match=reason):
        li_pbe0_plan(p)


@pytest.mark.parametrize(
    "extra", ["固体表面", "表面单点", "电极", "solid surface", "solvation model", "晶胞", "表面吸附"]
)
def test_molecular_esp_does_not_override_another_environment(small, extra):
    p = dict(small, direction="气相分子表面静电势与" + extra)
    with pytest.raises(ValueError):
        li_pbe0_plan(p)


def test_molecular_esp_cannot_hide_a_contradictory_header(small):
    p = dict(small, direction="分子表面静电势", name="固体表面")
    with pytest.raises(ValueError, match="界面"):
        li_pbe0_plan(p)
