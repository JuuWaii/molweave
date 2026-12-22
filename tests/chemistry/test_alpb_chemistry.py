"""A named ALPB comparison is neither a gas calculation nor a solvent fallback."""

import json
import math
import os
import subprocess
from copy import deepcopy

import pytest

from molweave import chemistry, compute
from molweave.examples import DIGLYME_LI, EXAMPLES

MEDIA = {
    "water": "水",
    "acetonitrile": "乙腈",
    "methanol": "甲醇",
    "ethanol": "乙醇",
    "acetone": "丙酮",
    "dmso": "二甲基亚砜",
    "thf": "四氢呋喃",
    "toluene": "甲苯",
}


def _selected(p):
    p.update(selected_plan_id="xtb-alpb", plans=chemistry.propose_plans(p))
    return p


def _rejected(p):
    plan = next(x for x in chemistry.propose_plans(p) if x["id"] == "xtb-alpb")
    assert plan["blockers"] and not plan["ready"] and not plan["engines"]
    assert not chemistry.xtb_ready(p)
    with pytest.raises(ValueError):
        chemistry.alpb_xtb_plan(dict(p, selected_plan_id="xtb-alpb"))


@pytest.fixture
def lithium(build):
    ex = chemistry.xtb_alpb_example()
    return _selected(
        dict(
            build(ex["direction"], *ex["systems"], solvent=ex["solvent"]),
            name=ex["name"],
            version="0.8.0",
        )
    )


def test_new_example_and_offline_pair_are_independent(lithium, monkeypatch, render):
    def reject(*args, **kwargs):
        pytest.fail("offline planning cannot launch a worker")

    monkeypatch.setattr(subprocess, "Popen", reject)
    ex = chemistry.xtb_alpb_example()
    assert ex["name"] == "聚醚锂与乙腈溶剂对照" and ex["solvent"] == "乙腈"
    assert EXAMPLES[14] == ex
    assert ex["systems"][0]["text"] == DIGLYME_LI
    ex["systems"][0]["fragments"][0].clear()
    assert chemistry.xtb_alpb_example()["systems"][0]["fragments"][0] == list(range(1, 24))
    assert list(chemistry.alpb_solvents().items()) == list(MEDIA.items())
    chemistry.alpb_solvents().clear()
    assert chemistry.alpb_solvents() == MEDIA
    p = lithium
    p.update(results=[{"solvent": "water"}], literature=[{"title": "unrelated study"}])
    saved = deepcopy(p)
    plan, pcm, smd = p["plans"]
    assert chemistry.alpb_xtb_plan(p) == plan == chemistry.alpb_xtb_plan(json.loads(json.dumps(p)))
    assert plan["task"] == plan["id"] == "xtb-alpb" and plan["engines"] == ["xtb-alpb"]
    assert plan["method"] == "GFN2-xTB" and plan["basis"] == "内置参数化原子轨道"
    assert plan["system_ids"] == ["s1"] and plan["solvent_model"] == "ALPB"
    assert plan["solvent"] == "acetonitrile" and plan["solvent_zh"] == "乙腈"
    assert plan["convention"] == "gsolv" and "ALPB" in plan["keywords"]
    assert "D4" in plan["rationale"] and "unrelated study" not in str(plan)
    assert plan["ready"] and not chemistry.xtb_ready(p)
    for term in (
        "1 L",
        "1 bar",
        "1 mol/L",
        "等体积",
        "gsolv",
        "单重态",
        "非周期",
        "固定",
        "2–256",
        "24",
        "总电荷",
        "600 秒",
        "250",
        "300 K",
        "E(ALPB) − E(gas)",
        "失败",
    ):
        assert term in str(plan["assumptions"])
    for term in ("实验溶剂化自由能", "溶解度", "结合能", "反应机理", "电势零点", "离子", "构象采样"):
        assert term in str(plan["limitations"])
    for builder in (
        chemistry.batch_xtb_plan,
        chemistry.distance_xtb_plan,
        chemistry.relax_xtb_plan,
        chemistry.frequency_xtb_plan,
    ):
        with pytest.raises(ValueError):
            builder(p)
    for item in (pcm, smd):
        assert item["engines"] == ["gaussian"] and item["task"] == "solvation"
        assert item["solvent_model"] == "Acetonitrile"
        _, decks, _ = render(p, item["id"])
        assert "SCRF" not in decks["s1-gas.gjf"] and "Solvent=Acetonitrile" in decks["s1-solution.gjf"]
    chemistry.alpb_xtb_plan(p)["assumptions"].clear()
    assert saved == p


@pytest.mark.parametrize("code", MEDIA)
def test_each_named_medium_has_one_normalized_recipe(code, lithium):
    p = lithium
    recipes = []
    for name in (MEDIA[code], code, f"  {code.upper()}  "):
        p["solvent"] = name
        recipes.append(chemistry.alpb_xtb_plan(_selected(p)))
    assert recipes[0] == recipes[1] == recipes[2]
    assert recipes[0]["solvent"] == code and recipes[0]["solvent_zh"] == MEDIA[code]


@pytest.mark.parametrize(
    ("name", "code"),
    [
        ("H2O", "water"),
        ("CH3CN", "acetonitrile"),
        ("MeCN", "acetonitrile"),
        ("MeOH", "methanol"),
        ("EtOH", "ethanol"),
        ("tetrahydrofuran", "thf"),
        ("dimethyl sulfoxide", "dmso"),
        ("Dimethylsulfoxide", "dmso"),
    ],
)
def test_complete_aliases_only(name, code, build):
    p = _selected(build("GFN2-xTB 溶剂效应", solvent=name))
    assert chemistry.alpb_xtb_plan(p)["solvent"] == code


@pytest.mark.parametrize(
    "medium",
    [
        "",
        " ",
        None,
        "gas",
        "气相",
        "vacuum",
        "water(dilute)",
        "benzene",
        "二氯甲烷",
        "氯仿",
        "水/乙腈",
        "水、乙腈",
        "water + MeCN",
        "water, water",
        "acetone\nethanol",
        "acetonitrile\0",
        "dmſo",
        "盐水",
        "aqueous buffer",
    ],
)
def test_missing_unknown_or_mixed_media_never_fall_back(build, medium):
    p = build("气相与 ALPB 同构型对照", solvent=medium)
    _rejected(p)
    assert not any(plan["ready"] for plan in chemistry.propose_plans(p))


@pytest.mark.parametrize(
    "query",
    [
        "气相与水相 ALPB 对照",
        "ALPB in aqueous solution",
        "ALPB(水)",
        "ALPB DMSO",
        "ALPB 仅算气相",
        "ALPB 水与乙腈混合溶剂",
        "ALPB acetonitrile / water",
        "ALPB in hexane",
        "ALPB GBSA",
        "ALPB bar1mol",
        "ALPB 频率",
        "ALPB optimization",
        "ALPB 过渡态",
        "ALPB relaxed scan",
        "ALPB 溶解度",
        "ALPB 反应机理",
        "ALPB binding energy",
        "ALPB redox potential",
        "ALPB 过渡金属",
        "ALPB 蛋白",
        "ALPB 固体表面",
        "ALPB 体相聚合物",
        "ALPB 开壳层",
        "ALPB 激发态",
    ],
)
def test_conflicting_or_unsupported_conditions(build, query):
    _rejected(build(query, solvent="乙腈"))


@pytest.mark.parametrize(
    "query",
    [
        "ALPB",
        "xTB solvent effect",
        "GFN2xTB 溶剂效应",
        "GFN2-xTB 隐式溶剂对照",
        "GFN2-xTB 溶剂化",
        "丙酮在水中的 ALPB 单点",
        "丙酮的 ALPB 溶剂效应",
        "已优化几何的 ALPB 单点",
        "ALPB single points on an optimized geometry",
        "acetone in water ALPB",
        "xTB aqueous solvation",
    ],
)
def test_direct_intent_and_named_solute(query, build, make_system):
    p = _selected(build(query, make_system("CC(=O)C", "smiles", name="丙酮"), solvent="水"))
    assert p["plans"][0]["id"] == "xtb-alpb"
    assert chemistry.alpb_xtb_plan(p)["solvent"] == "water"


@pytest.mark.parametrize("n", [1, 2, 256, 257])
def test_same_atom_budget_as_fixed_gas_single_point(build, make_system, n):
    # Synthetic dimensions only. No energies or chemical conclusions are requested.
    rows = ["O 0 0 -3"] if n % 2 else []
    rows.extend(f"H {0.74 * (i % 2)} {3 * (i // 2)} 0" for i in range(n - n % 2))
    text = f"{n}\nshape only\n" + "\n".join(rows)
    p = _selected(build("GFN2-xTB ALPB", make_system(text), solvent="乙醇"))
    if 2 <= n <= 256:
        assert chemistry.alpb_xtb_plan(p)["ready"]
    else:
        _rejected(p)


def test_nonphysical_assemblies_and_unsupported_electronic_models(build, make_system):
    for text in ("O.O", "[CH2][CH2]"):
        _rejected(build("ALPB", make_system(text, "smiles"), solvent="水"))
    _rejected(build("ALPB", make_system("2\nmodel\nXe 0 0 0\nXe 4 0 0"), solvent="水"))
    _rejected(build("ALPB", make_system("2\nmodel\nO 0 0 0\nO 1.2 0 0"), solvent="乙醇"))
    _rejected(build("ALPB", make_system("2\nmodel\nF 0 0 0\nF 1.4 0 0", charge=-4), solvent="水"))


@pytest.mark.parametrize(
    "field",
    [
        "stale",
        "format",
        "xyz",
        "fragments",
        "structure_q",
        "input_q",
        "triplet",
        "wrong_parity",
        "periodic",
        "boundary",
        "role",
        "second",
        "source_header",
        "solvent",
        "saved",
        "modified",
        "ready",
        "duplicate",
        "id",
    ],
)
def test_no_snapshot_or_electronic_state_shortcut(lithium, field):
    p = lithium
    raw, st = p["systems"][0], p["structures"][0]
    if field == "stale":
        raw["text"] = raw["text"].replace("Li 0.", "Li 1.")
    elif field == "format":
        st["format"] = "pdb"
    elif field == "xyz":
        st["xyz"] = st["xyz"].replace("MolWeave Angstrom", "replacement")
    elif field == "fragments":
        st["fragments"] = [[True, *range(2, 24)], [24]]
    elif field == "structure_q":
        del st["charge"]
    elif field == "input_q":
        del raw["charge"]
    elif field == "triplet":
        raw["multiplicity"] = st["multiplicity"] = 3
    elif field == "wrong_parity":
        raw["charge"] = st["charge"] = 0
    elif field == "periodic":
        st["periodic"] = True
    elif field == "boundary":
        st["pbc"] = [True, True, False]
    elif field == "role":
        raw["role"] = st["role"] = "macromolecule"
    elif field == "second":
        p["systems"].append(dict(raw, id="s2"))
        p["structures"].append(dict(st, id="s2"))
    elif field == "source_header":
        raw["text"] = st["original"] = raw["text"].replace("Diglyme", "charge=0")
    elif field == "solvent":
        p["solvent"] = "水"
    elif field == "saved":
        p["plans"][0]["convention"] = "bar1mol"
    elif field == "modified":
        p["plans"][0]["method"] = "GFN1-xTB"
    elif field == "ready":
        p["plans"][0]["ready"] = 1
    elif field == "duplicate":
        p["plans"].append(deepcopy(p["plans"][0]))
    else:
        p["selected_plan_id"] = "xtb-gfn2"
    before = deepcopy(p)
    with pytest.raises(ValueError):
        chemistry.alpb_xtb_plan(p)
    assert p == before


@pytest.mark.parametrize("minor", range(1, 8))
def test_older_alpb_wording_keeps_prior_block_and_does_not_gain_a_new_engine(build, minor):
    p = dict(build("气相与 ALPB 对照的 GFN2-xTB", solvent="乙腈"), version=f"0.{minor}.0")
    assert all(plan["id"] != "xtb-alpb" for plan in chemistry.propose_plans(p))
    with pytest.raises(ValueError):
        chemistry.alpb_xtb_plan(dict(p, selected_plan_id="xtb-alpb"))


def test_unsolicited_plain_solvation_and_original_gas_controls(build):
    p = build("溶剂效应与溶剂化自由能", solvent="水")
    assert [plan["id"] for plan in chemistry.propose_plans(p)] == ["solvation-iefpcm", "solvation-smd"]
    gas = next(row for row in EXAMPLES if row["name"] == "二甘醇二甲醚与锂离子")
    p = build(gas["direction"], *deepcopy(gas["systems"]))
    assert chemistry.xtb_ready(p)
    p["solvent"] = "水"
    assert not chemistry.xtb_ready(p)
    assert all(plan["id"] != "xtb-alpb" for plan in chemistry.propose_plans(p))


@pytest.mark.skipif(os.getenv("MOLWEAVE_TEST_XTB") != "1", reason="需明确授权本地隔离 tblite 实算")
def test_real_alpb_pair_shares_prepared_coordinates_and_one_convention(lithium, tmp_path):
    p = lithium
    before = deepcopy(p)
    plan = chemistry.alpb_xtb_plan(p)
    inputs = tmp_path / "inputs"
    inputs.mkdir()
    out = tmp_path / "out"
    out.mkdir()
    compute.write_alpb_inputs(p, plan, inputs)
    gas, solution = compute.run_xtb_alpb(p, plan, out)["results"]
    assert gas["status"] == solution["status"] == "success"
    assert gas["medium"] == "gas" and "solvent" not in gas and "convention" not in gas
    assert (
        solution["medium"] == "alpb"
        and solution["solvent"] == "acetonitrile"
        and solution["convention"] == "gsolv"
    )
    assert gas["xyz"] == solution["xyz"] == p["structures"][0]["xyz"]
    for row in (gas, solution):
        assert math.isclose(sum(row["atomic_charges_e"]), 1, abs_tol=1e-6)
        job = row["job_label"] + "-job.json"
        assert (inputs / job).read_bytes() == (out / job).read_bytes()
    assert math.isfinite(solution["energy_eh"] - gas["energy_eh"]) and p == before
