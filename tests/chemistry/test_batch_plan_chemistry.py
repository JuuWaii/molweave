"""Read-only batch eligibility and deterministic synthetic geometries, offline."""

import json
import math
import subprocess
from copy import deepcopy

import pytest

from molweave import chemistry, visual
from molweave.examples import EXAMPLES


def chosen(build, name, plan_id, *, version="0.2.0"):
    example = next(x for x in EXAMPLES if x["name"] == name)
    p = build(example["direction"], *deepcopy(example["systems"]), solvent=example["solvent"])
    p.update(name=name, version=version, selected_plan_id=plan_id, results=[], literature=[])
    p["plans"] = chemistry.propose_plans(p)
    if version == "0.1.0":
        for item in p["plans"]:
            item.pop("recipe_version", None)
    return p


@pytest.fixture
def glyme(build):
    return chosen(build, "二甘醇二甲醚与锂离子", "xtb-gfn2")


@pytest.mark.parametrize("version", ["0.1.0", "0.2.0", "0.3.0"])
def test_secondary_rdkit_comparison_keeps_source_data(build, version, monkeypatch):
    def no_launch(*args, **kwargs):
        pytest.fail("planning must never invoke an external program")

    monkeypatch.setattr(subprocess, "Popen", no_launch)
    p = chosen(build, "丁烷", "rdkit-conformers", version=version)
    p["results"].append({"run_id": "archived", "engine": "rdkit"})
    p["literature"].append({"test": "original record"})
    p["plans"][0]["summary"] = "旧版本地显示说明"
    snapshot = deepcopy(p)
    fresh = chemistry.batch_xtb_plan(p)
    assert p == snapshot
    assert fresh["id"] == "xtb-gfn2" and fresh["system_ids"] == ["s1"]
    assert fresh["method"] == "GFN2-xTB" and fresh["basis"] == "内置参数化原子轨道"
    assert fresh["ready"] is True and fresh["engines"] == ["xtb"]
    assert fresh["task"] == "xtb-sp" and fresh["solvent_model"] == ""
    assert "MMFF94s" in str(fresh["assumptions"]) and "代表序号" in str(fresh["steps"])
    assert "original record" not in str(fresh) and "旧版本地" not in str(fresh)
    assert not chemistry.xtb_ready(p)
    assert fresh == chemistry.batch_xtb_plan(json.loads(json.dumps(p)))
    fresh["keywords"].clear()
    fresh["steps"].append("mutated")
    assert p == snapshot and chemistry.batch_xtb_plan(p) != fresh


def test_fixed_geometry_assumptions(glyme):
    snapshot = deepcopy(glyme)
    child = chemistry.batch_xtb_plan(glyme)
    assert child is not glyme["plans"][0] and child != glyme["plans"][0]
    assert child["id"] == glyme["selected_plan_id"] and child["ready"] is True
    assert "GFN2-xTB" in child["purpose"]
    for term in (
        "同序",
        "同元素",
        "24",
        "+1",
        "闭壳层",
        "单重态",
        "气相",
        "1024",
        "不能证明",
        "负梯度",
        "自由能",
        "布居",
    ):
        assert term in str(child["assumptions"])
    assert "不自动" in str(child["assumptions"]) and "失败" in str(child["steps"])
    assert "Li24" not in str(child["warnings"])
    assert glyme == snapshot


def test_glyme_example_preserves_first_frame_and_ligand(glyme):
    p = glyme["systems"][0]
    text = chemistry.xtb_batch_example()
    assert text == chemistry.xtb_batch_example() and text.startswith(p["text"] + "\n")
    rows = text.splitlines()
    assert len(rows) == 3 * 26 and text.isascii()
    distances = []
    for i, delta in enumerate(((0, 0, 0), (0.25, 0, 0), (0, 0, 0.35))):
        frame = rows[26 * i : 26 * (i + 1)]
        assert frame[0] == "24" and frame[2:-1] == rows[2:25]
        if i:
            assert all(t in frame[1] for t in ("manually", "non-equilibrium", "unoptimized"))
        parsed = visual.prepare_structure(dict(p, text="\n".join(frame)))
        assert parsed["formula"] == "C6H14LiO3" and parsed["charge"] == 1
        assert parsed["multiplicity"] == 1 and not parsed["periodic"]
        atoms = parsed["atoms"]
        assert atoms[-1]["element"] == "Li"
        li = [atoms[-1][k] for k in "xyz"]
        assert tuple(li) == delta
        oxygen = [math.dist(li, [a[k] for k in "xyz"]) for a in atoms if a["element"] == "O"]
        assert len(oxygen) == 3 and all(1.90 < d < 2.40 for d in oxygen)
        distances.append(oxygen)
    assert distances[0] == pytest.approx([2.1] * 3, abs=1e-6)
    assert min(distances[1]) < 2.0 and min(distances[2]) > 2.1


@pytest.mark.parametrize(
    "issue",
    [
        "unselected",
        "unrelated",
        "unsupported",
        "stale-source",
        "stale-structure",
        "missing-charge",
        "missing-spin",
        "not-ready",
        "open-shell",
        "wrong-charge",
        "solvent",
        "broadened-method",
        "wrong-task",
        "forged-engine",
        "fragment",
        "pbc",
        "cell",
        "duplicate-plan",
        "duplicate-system",
        "missing-structure",
        "bio",
        "unsafe",
        "wrong-source-id",
        "unknown-format",
        "stale-xyz",
    ],
)
def test_reject_stale_or_ineligible_sources(glyme, issue):
    p = glyme
    original, st = p["systems"][0], p["structures"][0]
    saved = p["plans"][0]
    if issue == "unselected":
        p["selected_plan_id"] = None
    elif issue == "unrelated":
        p["selected_plan_id"] = "cluster-wb97xd"
    elif issue == "unsupported":
        st["atoms"][0]["element"] = "U"
    elif issue == "stale-source":
        original["text"] = original["text"].replace("Li 0.", "Li 1.")
    elif issue == "stale-structure":
        st["atoms"][0]["x"] += 0.2
    elif issue == "missing-charge":
        del original["charge"]
    elif issue == "missing-spin":
        del original["multiplicity"]
    elif issue == "not-ready":
        saved["ready"] = False
    elif issue == "open-shell":
        original["multiplicity"] = st["multiplicity"] = 3
    elif issue == "wrong-charge":
        original["charge"] = st["charge"] = -1
    elif issue == "solvent":
        p["solvent"] = "乙腈"
    elif issue == "broadened-method":
        saved["method"] = "GFN1-xTB"
    elif issue == "wrong-task":
        saved["task"] = "opt"
    elif issue == "forged-engine":
        saved["engines"].append("rdkit")
    elif issue == "fragment":
        st["fragments"] = [[24], list(range(1, 24))]
    elif issue == "pbc":
        st["pbc"] = [True, False, False]
    elif issue == "cell":
        st["cell"] = [[9, 0, 0], [0, 9, 0], [0, 0, 9]]
    elif issue == "duplicate-plan":
        p["plans"].append(deepcopy(saved))
    elif issue == "duplicate-system":
        p["systems"].append(dict(original, id="s2"))
        p["structures"].append(dict(st, id="s2"))
    elif issue == "missing-structure":
        p["structures"] = []
    elif issue == "bio":
        p["direction"] = "蛋白质 xTB"
    elif issue == "unsafe":
        p["direction"] = "化学武器 xTB"
    elif issue == "wrong-source-id":
        original["id"] = st["id"] = "s2"
    elif issue == "unknown-format":
        original["format"] = "fake"
    elif issue == "stale-xyz":
        # A consistent atoms / xyz pair is still stale against the original text.
        shifted = original["text"].replace("Li 0.", "Li 1.")
        p["structures"] = [
            dict(visual.prepare_structure(dict(original, text=shifted)), original=original["text"])
        ]
    before = deepcopy(p)
    with pytest.raises(ValueError):
        chemistry.batch_xtb_plan(p)
    assert p == before


def test_rdkit_stale_bond_table(build):
    p = chosen(build, "丁烷", "rdkit-conformers")
    p["structures"][0]["bonds"] = []
    with pytest.raises(ValueError, match="键表"):
        chemistry.batch_xtb_plan(p)


def test_batch_original_criteria_not_just_the_claimed_method(build, make_system):
    p = build("GFN2-xTB 固定几何", make_system("CCO", "smiles"))
    p["selected_plan_id"] = "xtb-gfn2"
    assert chemistry.batch_xtb_plan(p)["ready"]
    p["direction"] = "材料表面吸附能"
    with pytest.raises(ValueError):
        chemistry.batch_xtb_plan(p)


@pytest.mark.parametrize("p", [None, {}, [], {"selected_plan_id": "xtb-gfn2", "systems": []}])
def test_corrupt_project_returns_safe_input_error(p):
    with pytest.raises(ValueError):
        chemistry.batch_xtb_plan(p)


def test_example_normalization_and_header_conflicts(glyme):
    from molweave.ensemble import prepare_xtb_frames

    text = chemistry.xtb_batch_example()
    result = prepare_xtb_frames(glyme, text=text)
    assert result["indices"] == [1, 2, 3]
    assert result["frame_count"] == 3 and result["atom_count"] == 24
    for i, canonical in enumerate(result["frames"]):
        original = "\n".join(text.splitlines()[26 * i : 26 * i + 26])
        system = glyme["systems"][0]
        assert (
            visual.prepare_structure(dict(system, text=canonical))["atoms"]
            == visual.prepare_structure(dict(system, text=original))["atoms"]
        )
    for header in ("charge=0", "multiplicity=3", 'Lattice="3 0 0 0 3 0 0 0 3"'):
        lines = text.splitlines()
        lines[27] = header
        with pytest.raises(ValueError):
            prepare_xtb_frames(glyme, text="\n".join(lines))
    lines = text.splitlines()
    lines[28], lines[29] = lines[29], lines[28]
    with pytest.raises(ValueError):
        prepare_xtb_frames(glyme, text="\n".join(lines))


def test_eligible_aggregate_still_has_frame_and_total_budgets(build, make_system):
    from molweave.ensemble import prepare_xtb_frames

    # Separated H2 units are a dimensional boundary fixture, not a stability test.
    for count, maximum in ((128, 8), (256, 4)):
        rows = [f"H {3 * (i // 2) + 0.74 * (i % 2):.5f} 0 0" for i in range(count)]
        text = "\n".join([str(count), "Synthetic count fixture", *rows]) + "\n"
        source = make_system(text, role="complex", fragments=[[i, i + 1] for i in range(1, count, 2)])
        p = build("多片段簇 GFN2-xTB 半经验初筛", source)
        p["plans"] = chemistry.propose_plans(p)
        p["selected_plan_id"] = "xtb-gfn2"
        assert chemistry.batch_xtb_plan(p)["ready"]
        for n in (2, maximum):
            projected = prepare_xtb_frames(p, text=text * n)
            assert projected["frame_count"] == n and projected["atom_count"] == count
        for n in (1, maximum + 1):
            with pytest.raises(ValueError):
                prepare_xtb_frames(p, text=text * n)
