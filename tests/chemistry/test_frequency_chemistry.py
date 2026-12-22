"""Unlabeled molecular Hessian scope and controls for harmonic interpretation."""

import json
import math
import os
import subprocess
from copy import deepcopy

import pytest

from molweave import chemistry, compute, ensemble
from molweave.examples import EXAMPLES


def _selected(build, sample, *, version="0.5.0", selected="xtb-gfn2"):
    p = build(sample["direction"], *deepcopy(sample["systems"]), solvent=sample["solvent"])
    p.update(version=version, name=sample["name"], selected_plan_id=selected)
    p["plans"] = chemistry.propose_plans(p)
    return p


@pytest.fixture
def carbon_dioxide(build):
    return _selected(build, chemistry.xtb_frequency_example())


def test_linear_seed_and_offline_recipe(carbon_dioxide, monkeypatch):
    def reject_launch(*args, **kwargs):
        pytest.fail("eligibility must not launch an engine")

    monkeypatch.setattr(subprocess, "Popen", reject_launch)
    p = carbon_dioxide
    s = p["structures"][0]
    assert [a["element"] for a in s["atoms"]] == ["O", "C", "O"]
    assert [a["x"] for a in s["atoms"]] == [-1.2, 0.0, 1.2]
    assert all(a["y"] == a["z"] == 0 for a in s["atoms"])
    assert s["charge"] == 0 and s["multiplicity"] == 1 and not s["periodic"]
    assert p["plans"][0]["id"] == "xtb-gfn2" and p["plans"][0]["task"] == "xtb-sp"
    assert [a["id"] for a in p["plans"][1:]] == ["vibration-b3lyp", "vibration-wb97xd"]
    p["results"] = [{"engine": "xtb-relax", "run_id": "old-run"}]
    p["literature"] = [{"title": "unrelated parent paper"}]
    old = deepcopy(p)
    child = chemistry.frequency_xtb_plan(p)
    assert old == p
    assert child["id"] == child["task"] == "xtb-frequencies"
    assert child["ready"] and child["engines"] == ["xtb"] and child["system_ids"] == ["s1"]
    assert child["solvent_model"] == "" and child["method"] == "GFN2-xTB"
    assert child["basis"] == chemistry.relax_xtb_plan(p)["basis"]
    assert "old-run" not in str(child) and "unrelated parent paper" not in str(child)
    assert "GFN2-xTB" in child["purpose"]
    for t in ("一阶", "二阶", "0.0005 Eh/bohr", "0.005", "0.010", "37 次", "3N−5", "3N−6", "100 cm⁻¹"):
        assert t in str(child["assumptions"])
    for t in ("局部", "极小值", "过渡态", "自由能", "拉曼", "强度", "简并", "置信区间"):
        assert t in str(child["limitations"])
    for t in ("Hessian", "奇异值", "数值噪声", "IRC", "色散", "300 K"):
        assert t in str(child["steps"])
    assert child == chemistry.frequency_xtb_plan(json.loads(json.dumps(old)))
    child["steps"].clear()
    assert p == old and chemistry.frequency_xtb_plan(p)["steps"]
    demo = chemistry.xtb_frequency_example()
    demo["systems"][0]["text"] = "changed"
    assert chemistry.xtb_frequency_example()["systems"][0]["text"] == p["systems"][0]["text"]


@pytest.mark.parametrize(
    ("name", "selected", "budget"),
    [
        ("丁烷", "rdkit-conformers", 169),
        ("二甘醇二甲醚与锂离子", "xtb-gfn2", 289),
        ("四水合锂离子", "xtb-gfn2", 157),
    ],
)
def test_historical_04_scientific_scope(build, name, selected, budget):
    example = next(x for x in EXAMPLES if x["name"] == name)
    p = _selected(build, example, selected=selected, version="0.4.0")
    assert p["plans"][0]["id"] == selected
    before = deepcopy(p)
    child = chemistry.frequency_xtb_plan(p)
    assert p == before
    assert f"= {budget} 次" in str(child["assumptions"])
    if selected == "xtb-gfn2":
        assert "气相结果不能直接代表溶液" in str(child["limitations"])


@pytest.mark.parametrize("count", [2, 32, 33, 40])
def test_separate_budget(build, make_system, count):
    # Parity-compatible size fixtures only.
    symbols = (["O"] if count % 2 else []) + ["H"] * (count - count % 2)
    xyz = f"{count}\nsize only\n" + "\n".join(f"{e} {1.1 * i} 0 0" for i, e in enumerate(symbols))
    p = dict(build("GFN2-xTB 局部预优化", make_system(xyz)), selected_plan_id="xtb-gfn2")
    assert chemistry.relax_xtb_plan(p)["ready"]
    if count <= 32:
        assert f"{count * 12 + 1} 次" in str(chemistry.frequency_xtb_plan(p)["assumptions"])
    else:
        with pytest.raises(ValueError, match="2–32"):
            chemistry.frequency_xtb_plan(p)


@pytest.mark.parametrize(
    "case",
    [
        "source",
        "selected",
        "missing",
        "mass",
        "isotope",
        "changed",
        "charge",
        "spin",
        "unlabeled",
        "recipe",
        "solvent",
        "periodic",
        "multi",
        "state",
        "criterion",
    ],
)
def test_revalidate_inputs_and_mass_model(carbon_dioxide, case):
    p = carbon_dioxide
    raw, st = p["systems"][0], p["structures"][0]
    if case == "source":
        p["plans"] = []
    elif case == "selected":
        p["selected_plan_id"] = "xtb-relax"
    elif case == "missing":
        p["structures"] = []
    elif case == "mass":
        raw["masses_amu"] = [16.0, 13.0, 16.0]
    elif case == "isotope":
        st["atoms"][1]["isotope"] = 13
    elif case == "changed":
        raw["text"] = raw["text"].replace("-1.20", "-1.15")
    elif case == "charge":
        del raw["charge"]
    elif case == "spin":
        raw["multiplicity"] = st["multiplicity"] = 3
    elif case == "unlabeled":
        raw["name"] = "13C 标记的二氧化碳"
    elif case == "recipe":
        p["plans"][0]["task"] = "xtb-frequencies"
    elif case == "solvent":
        p["solvent"] = "水"
    elif case == "periodic":
        st["pbc"] = [True, True, True]
    elif case == "multi":
        p["systems"].append(dict(raw, id="s2"))
        p["structures"].append(dict(st, id="s2"))
    elif case == "state":
        p["direction"] += " 自由基"
    else:
        p["direction"] += " 冻结原子"
    old = deepcopy(p)
    with pytest.raises(ValueError):
        chemistry.frequency_xtb_plan(p)
    assert p == old


def test_near_linearity_checked_only_on_selected_endpoint(carbon_dioxide, monkeypatch, tmp_path):
    def reject_launch(*args, **kwargs):
        pytest.fail("ambiguous rotational rank must fail before evaluation")

    monkeypatch.setattr(subprocess, "Popen", reject_launch)
    p = carbon_dioxide
    child = chemistry.frequency_xtb_plan(p)
    xyz = ensemble.prepare_relaxation(p, source="structure")["xyz"]
    xyz = xyz.replace("C 0.0 0.0 0.0", "C 0.0 0.0001 0.0")
    with pytest.raises(ValueError, match="近线性"):
        compute.run_xtb_frequencies(p, child, tmp_path, xyz=xyz, max_evaluations=37)
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize(
    ("goal", "first", "eligible"),
    [
        ("GFN2-xTB geometry relaxation and vibrational frequencies", "xtb-gfn2", True),
        ("xTB 数值 Hessian 与简正模式", "xtb-gfn2", True),
        ("xTB 松弛后检查虚频", "xtb-gfn2", True),
        ("GFN2-xTB Raman frequencies and intensities", "vibration-b3lyp", False),
        ("GFN2-xTB 频率和红外强度", "vibration-b3lyp", False),
        ("GFN2-xTB 振动频率和自由能", "thermo-1", False),
        ("GFN2-xTB saddle point and imaginary frequencies", "ts-wb97xd", False),
        ("GFN2-xTB 激发态振动频率", "td-b3lyp", False),
        ("GFN2-xTB 体相聚合物的振动频率", "ensemble-ff", False),
        ("GFN2-xTB 气相局部非谐振动频率", "xtb-gfn2", False),
        ("GFN2-xTB 氘代后的振动频率", "xtb-gfn2", False),
        ("GFN2-xTB periodic phonon spectrum", "cp2k-pbe", False),
    ],
)
def test_separate_vibrational_goals(carbon_dioxide, goal, first, eligible):
    p = carbon_dioxide
    p["direction"] = goal
    p["plans"] = chemistry.propose_plans(p)
    assert p["plans"][0]["id"] == first
    assert len(p["plans"]) in (2, 3)
    assert not any(x["id"] == "xtb-frequencies" for x in p["plans"])
    assert chemistry.xtb_ready(p) is eligible
    if eligible:
        assert chemistry.frequency_xtb_plan(p)["ready"]
    else:
        with pytest.raises(ValueError):
            chemistry.frequency_xtb_plan(p)
    if "氘代" in goal or "非谐" in goal:
        assert not any(x["ready"] for x in p["plans"])


def test_earlier_frequency_route_not_rewritten(carbon_dioxide):
    p = dict(carbon_dioxide, direction="GFN2-xTB frequencies", version="0.4.0")
    p["plans"] = chemistry.propose_plans(p)
    assert p["plans"][0]["id"] == "vibration-b3lyp"
    assert not chemistry.xtb_ready(p)
    assert chemistry.xtb_ready(dict(p, version="0.5.0"))


def test_finite_chain_versus_bulk_and_periodic_modes(build, make_system, silicon):
    p = build("GFN2-xTB 封端聚醚链段的振动频率", make_system("COCCOC", "smiles", "polymer"))
    p["selected_plan_id"] = "xtb-gfn2"
    assert chemistry.frequency_xtb_plan(p)["ready"]
    assert "有限链段" in str(chemistry.propose_plans(p)[0]["warnings"])
    p["direction"] = "GFN2-xTB 聚醚熔体的振动频率"
    assert not chemistry.xtb_ready(p)
    silicon["direction"] = "xTB 晶格振动、声子谱"
    plans = chemistry.propose_plans(silicon)
    assert plans[0]["id"] == "cp2k-pbe" and "声子" in str(plans[0]["warnings"])
    assert not chemistry.xtb_ready(silicon)


def test_explicit_ion_identity_and_fixed_mass_boundaries(build, make_system):
    p = _selected(build, chemistry.xtb_relax_example())
    p["direction"] += " 复核 GFN2-xTB 计算的振动频率"
    assert chemistry.frequency_xtb_plan(p)["ready"]
    p["direction"] += " 对比 LiPF6 离子对"
    assert not chemistry.xtb_ready(p)
    p = build("GFN2-xTB 几何松弛", make_system("3\nD2O\nO 0 0 0\nH .95 0 0\nH -.2 .92 0"))
    p["selected_plan_id"] = "xtb-gfn2"
    with pytest.raises(ValueError, match="同位素"):
        chemistry.frequency_xtb_plan(p)


@pytest.mark.skipif(os.getenv("MOLWEAVE_TEST_XTB") != "1", reason="需明确授权隔离 tblite 实算")
def test_real_linear_modes_after_separate_relaxation(carbon_dioxide, tmp_path):
    p = carbon_dioxide
    original = deepcopy(p)
    start = ensemble.prepare_relaxation(p, source="structure")
    opt, out = tmp_path / "relax", tmp_path / "frequency"
    opt.mkdir()
    out.mkdir()
    raw = compute.run_xtb_relaxation(p, chemistry.relax_xtb_plan(p), opt, xyz=start["xyz"])["results"][
        0
    ]
    assert raw["status"] == "success" and raw["geometry_converged"] and raw["electronic_converged"]
    xyz = raw["trajectory"][-1]["xyz"]
    result = compute.run_xtb_frequencies(
        p, chemistry.frequency_xtb_plan(p), out, xyz=xyz, max_evaluations=37
    )["results"][0]
    assert result["status"] == "success" and result["evaluations"] == 37
    assert result["linear"] and result["rigid_modes"] == 5
    assert result["max_force_eh_bohr"] <= 0.0005
    modes = result["modes"]
    assert len(modes) == 4
    for key in ("frequency_cm1", "check_frequency_cm1"):
        bend_a, bend_b, stretch_a, stretch_b = [m[key] for m in modes]
        assert bend_a == pytest.approx(bend_b, abs=0.01)
        assert 0 < bend_a < stretch_a < stretch_b
    # Both directions in a degenerate bending pair are transverse to O-C-O.
    # Do not impose an ordering or a particular sign for the eigenvectors.
    for m in modes[:2]:
        assert max(abs(x) for x, _, _ in m["displacements"]) < 1e-5
        assert max(math.hypot(*v) for v in m["displacements"]) == pytest.approx(1)
    assert p == original
