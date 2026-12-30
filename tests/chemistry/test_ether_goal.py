"""Small neutral ethers are not bulk polymer models merely because of their names."""

from copy import deepcopy

import pytest

from molweave.chemistry import project_plans, propose_plans
from molweave.examples import EXAMPLES

GOAL = "气相单点能和电子结构，作为同一构型的基组核对"
MOLECULE = ["electronic-pbe1pbe", "electronic-wb97xd", "pbe0-svp"]
SAMPLE = next(item for item in EXAMPLES if item["name"] == "二甘醇二甲醚与锂离子")


@pytest.fixture
def ether(build, make_system):
    # Drop the illustrative Li ion, reset the title and set an explicit neutral singlet.
    rows = SAMPLE["systems"][0]["text"].splitlines()[2:]
    rows = [row for row in rows if row.split()[0] != "Li"]
    assert len(rows) == 23
    text = "\n".join(["23", "test input in angstrom", *rows])
    p = build(GOAL, make_system(text, name="PubChem CID 8150"))
    return {**p, "version": "0.88.0", "name": "气相模型"}


def ids(project):
    return [p["id"] for p in propose_plans(project)]


@pytest.mark.parametrize("field", ["name", "system", "direction"])
@pytest.mark.parametrize("name", ["二甘醇二甲醚", "二乙二醇二甲醚", "diglyme", "DIGLYME"])
def test_ether_name_compatible_with_explicit_gas_phase_question(ether, field, name):
    if field == "system":
        ether["systems"][0]["name"] = name
    else:
        ether[field] += " · " + name
    copy = deepcopy(ether)
    assert ids(ether) == MOLECULE
    assert any(p["id"] == "pbe0-svp" and p["ready"] for p in project_plans(ether))
    assert ether == copy


def test_previous_ether_proposals_remain_replayable(ether):
    ether["name"] = "二甘醇二甲醚"
    old = {**ether, "version": "0.87.0"}
    old["plans"] = propose_plans(old)
    assert ids(old) == ["xtb-gfn2", "ensemble-ff", "ensemble-qm"]
    assert propose_plans(old) == old["plans"]
    assert ids(ether) == MOLECULE
    assert ids({**ether, "version": "1.0.0"}) == MOLECULE


@pytest.mark.parametrize(
    "goal",
    [
        "Gas-phase single point on diglyme",
        "electronic structure of diglyme",
        "二甘醇二甲醚气相单点能",
        "固定几何单点，二甘醇二甲醚",
    ],
)
def test_direct_single_point_is_molecular(ether, goal):
    assert ids({**ether, "direction": goal}) == MOLECULE


@pytest.mark.parametrize(
    "goal",
    [
        "聚合物单点能和电子结构",
        "醚链低聚物的电子结构",
        "聚醚电子结构",
        "PEG chain single point",
        "PMMA 单点能",
        "聚乙烯单点能",
        "electronic structure of a polyether film",
        "体相单点",
        "单点与构象分布",
        "GFN2-xTB 气相单点",
        "分子动力学与单点能",
        "振动谱初筛",
        "电子结构与分子动力学",
    ],
)
def test_explicit_chain_ensemble_or_other_goal_keeps_existing_route(ether, goal):
    p = {**ether, "name": "diglyme", "direction": goal}
    assert ids(p) == ids({**p, "version": "0.87.0"})
    assert "pbe0-svp" not in ids(p)


def test_no_change_to_explicit_polymer_or_lithium(ether, build):
    ether["name"] = "二甘醇二甲醚"
    ether["systems"][0]["role"] = ether["structures"][0]["role"] = "polymer"
    assert ids(ether) == ids({**ether, "version": "0.87.0"})
    ions = build(SAMPLE["direction"], *SAMPLE["systems"])
    assert ids({**ions, "version": "0.88.0"}) == ids({**ions, "version": "0.87.0"})


@pytest.mark.parametrize(
    ("charge", "spin", "medium", "fragments"),
    [
        (None, 1, "", []),
        (0, None, "", []),
        (-1, 2, "", []),
        (0, 3, "", []),
        (0, 1, "乙腈", []),
        (0, 1, "", [[1], list(range(2, 24))]),
    ],
)
def test_ether_rule_never_supplies_missing_or_different_states(ether, charge, spin, medium, fragments):
    p = {**ether, "name": "二甘醇二甲醚", "solvent": medium}
    for entry in (p["systems"][0], p["structures"][0]):
        entry.update(charge=charge, multiplicity=spin, fragments=fragments)
    assert ids(p) == ids({**p, "version": "0.87.0"})
    assert "pbe0-svp" not in ids(p)
