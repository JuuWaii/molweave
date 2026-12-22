"""The optional tighter numerical criteria must not alter standard recipes."""

import json
import os
import subprocess
from copy import deepcopy

import pytest

from molweave import chemistry, compute, ensemble
from molweave.examples import EXAMPLES


def _selected(build, name, version="0.6.0"):
    sample = next(x for x in EXAMPLES if x["name"] == name)
    p = build(sample["direction"], *deepcopy(sample["systems"]), solvent=sample["solvent"])
    p.update(name=name, version=version, results=[], literature=[])
    p["plans"] = chemistry.propose_plans(p)
    p["selected_plan_id"] = p["plans"][0]["id"]
    return p


@pytest.fixture
def hydrated(build):
    return _selected(build, "四水合锂离子")


def test_standard_defaults_and_offline_tight_assumptions(hydrated, monkeypatch):
    def reject_launch(*args, **kwargs):
        pytest.fail("planning must stay offline")

    monkeypatch.setattr(subprocess, "Popen", reject_launch)
    p = hydrated
    p["results"] = [{"precision": "tight", "run_id": "old-record"}]
    p["literature"] = [{"title": "unrelated study"}]
    before = deepcopy(p)
    old = chemistry.relax_xtb_plan(p)
    prior = chemistry.frequency_xtb_plan(p)
    assert old == chemistry.relax_xtb_plan(p, precision="standard")
    assert "precision" not in old and "accuracy" not in old
    assert "2–96" in str(old["assumptions"]) and "0.0005 Eh/bohr" in str(old["assumptions"])
    child = chemistry.relax_xtb_plan(p, precision="tight")
    for name in ("method", "basis", "id", "system_ids", "engines", "task", "solvent_model", "ready"):
        assert child[name] == old[name]
    assert child["id"] == "xtb-relax" and child["ready"]
    assert child["precision"] == "tight" and child["accuracy"] == 0.0001
    assert "2–96" not in str(child) and "1–120" not in str(child)
    assert "old-record" not in str(child) and "unrelated study" not in str(child)
    for term in (
        "2–32",
        "1–240",
        "200",
        "481",
        "600",
        "0.00001 Eh/bohr",
        "accuracy=0.0001",
        "极小值",
        "电子自洽",
        "气相",
        "单重态",
        "标准松弛",
        "过渡态",
        "低频",
        "自由能",
        "溶液",
    ):
        assert term in str(child["assumptions"])
    assert "梯度噪声" in child["rationale"] and "同一" in str(child["steps"])
    assert child == chemistry.relax_xtb_plan(json.loads(json.dumps(p)), precision="tight")
    child["steps"].clear()
    assert chemistry.relax_xtb_plan(p) == old and chemistry.frequency_xtb_plan(p) == prior
    assert p == before


@pytest.mark.parametrize("value", [None, True, 1, "", "TIGHT", "tight ", "custom", [], {}])
def test_unknown_precision_is_not_a_default(hydrated, value):
    with pytest.raises(ValueError, match="standard.*tight"):
        chemistry.relax_xtb_plan(hydrated, precision=value)


@pytest.mark.parametrize(
    ("name", "version"),
    [
        ("丁烷", "0.1.0"),
        ("丁烷", "0.5.0"),
        ("二甘醇二甲醚与锂离子", "0.2.0"),
        ("二甘醇二甲醚与锂离子", "0.3.0"),
        ("四水合锂离子", "0.4.0"),
        ("线性二氧化碳", "0.5.0"),
    ],
)
def test_older_small_models_can_request_tight(build, name, version):
    p = _selected(build, name, version)
    if version == "0.1.0":
        for item in p["plans"]:
            item.pop("recipe_version", None)
    recipe = chemistry.relax_xtb_plan(p, precision="tight")
    assert recipe["ready"] and chemistry.frequency_xtb_plan(p)["ready"]
    if name == "丁烷":
        assert p["selected_plan_id"] == "rdkit-conformers"
        assert "RDKit" in recipe["assumptions"][0] and "原结构" not in recipe["assumptions"][0]
    else:
        assert p["selected_plan_id"] == "xtb-gfn2"
        assert "原结构" in recipe["assumptions"][0]
    assert "批次" in recipe["assumptions"][0] and "标准松弛" in recipe["assumptions"][0]


@pytest.mark.parametrize("n", [2, 32, 33, 96, 97])
def test_size_budgets_are_independent(n, build, make_system):
    # Synthetic dimension checks only. Keep an even electron count.
    symbols = (["O"] if n % 2 else []) + ["H"] * (n - n % 2)
    text = f"{n}\nsize only\n" + "\n".join(f"{e} {1.2 * i} 0 0" for i, e in enumerate(symbols))
    p = dict(build("GFN2-xTB 单点初筛", make_system(text)), selected_plan_id="xtb-gfn2")
    if n <= 96:
        assert chemistry.relax_xtb_plan(p)["ready"]
    if n <= 32:
        assert chemistry.relax_xtb_plan(p, precision="tight")["ready"]
    else:
        with pytest.raises(ValueError, match="2–32"):
            chemistry.relax_xtb_plan(p, precision="tight")
        with pytest.raises(ValueError):
            chemistry.frequency_xtb_plan(p)


@pytest.mark.parametrize("issue", ["isotope", "custom", "bulk", "anharmonic"])
def test_tight_and_frequency_share_model_boundaries(build, make_system, issue):
    p = dict(build("气相 GFN2-xTB 结构松弛", make_system("CO", "smiles")), selected_plan_id="xtb-gfn2")
    if issue == "custom":
        p["systems"][0]["masses_amu"] = [12, 16, 1, 1, 1, 1]
    else:
        p["name"] = {"isotope": "13C 标记", "bulk": "体相聚集", "anharmonic": "示例"}[issue]
        if issue == "anharmonic":
            p["direction"] += " 非谐修正"
    assert chemistry.relax_xtb_plan(p)["ready"]
    for f in (
        lambda: chemistry.relax_xtb_plan(p, precision="tight"),
        lambda: chemistry.frequency_xtb_plan(p),
    ):
        with pytest.raises(ValueError):
            f()


@pytest.mark.parametrize("issue", ["spin", "charge", "stale", "solvent", "plan", "boundary", "path"])
def test_tight_cannot_expand_basic_relaxation_scope(hydrated, issue):
    p = hydrated
    raw, parsed = p["systems"][0], p["structures"][0]
    if issue == "spin":
        raw["multiplicity"] = parsed["multiplicity"] = 3
    elif issue == "charge":
        del raw["charge"]
    elif issue == "stale":
        raw["text"] = raw["text"].replace("Li 0.", "Li 1.")
    elif issue == "solvent":
        p["solvent"] = "水"
    elif issue == "plan":
        p["plans"][0]["method"] = "GFN1-xTB"
    elif issue == "boundary":
        parsed["pbc"] = [True, True, True]
    else:
        p["direction"] += " 过渡态与 IRC"
    before = deepcopy(p)
    with pytest.raises(ValueError):
        chemistry.relax_xtb_plan(p, precision="tight")
    assert before == p


@pytest.mark.skipif(os.getenv("MOLWEAVE_TEST_XTB") != "1", reason="需明确授权本地隔离 tblite 实算")
def test_live_tight_rechecks_standard_linear_endpoint(build, tmp_path):
    p = _selected(build, "线性二氧化碳", "0.5.0")
    old = deepcopy(p)
    xyz = ensemble.prepare_relaxation(p, source="structure")["xyz"]
    for precision, steps, accuracy, limit in (
        ("standard", 80, 0.1, 5e-4),
        ("tight", 200, 1e-4, 1e-5),
    ):
        folder = tmp_path / precision
        folder.mkdir()
        plan = chemistry.relax_xtb_plan(p, precision=precision)
        raw = compute.run_xtb_relaxation(
            p,
            plan,
            folder,
            xyz=xyz,
            max_steps=steps,
            max_evaluations=steps * 2 + 1,
            precision=precision,
        )["results"][0]
        assert raw["status"] == "success" and raw["electronic_converged"] and raw["geometry_converged"]
        assert raw["accuracy"] == accuracy and raw["force_threshold_eh_bohr"] == limit
        assert raw["trajectory"][0]["xyz"] == xyz
        assert raw["trajectory"][-1]["max_force_eh_bohr"] <= limit
        assert raw["evaluations"] <= 2 * steps + 1
        xyz = raw["trajectory"][-1]["xyz"]
    out = tmp_path / "frequency"
    out.mkdir()
    result = compute.run_xtb_frequencies(
        p, chemistry.frequency_xtb_plan(p), out, xyz=xyz, max_evaluations=37
    )["results"][0]
    assert result["status"] == "success" and len(result["modes"]) == 4
    assert result["max_force_eh_bohr"] == pytest.approx(
        raw["trajectory"][-1]["max_force_eh_bohr"], abs=1e-8
    )
    assert p == old
