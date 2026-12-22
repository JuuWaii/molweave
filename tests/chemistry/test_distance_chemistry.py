"""Scientific scope, replay and optional numerical invariance of a rigid xTB distance series."""

import json
import os
import subprocess
from copy import deepcopy

import numpy as np
import pytest

from molweave import chemistry, compute, ensemble
from molweave.chemistry.distance import check_distance_contacts
from molweave.examples import DIGLYME_LI, EXAMPLES, WATER_DIMER


def _chosen(build, direction=None, *, reverse=False, version="0.7.0"):
    sample = chemistry.xtb_distance_example()
    s = sample["systems"][0]
    if reverse:
        s["fragments"].reverse()
    p = build(direction or sample["direction"], s)
    p.update(name=sample["name"], selected_plan_id="xtb-gfn2", version=version)
    p["plans"] = chemistry.propose_plans(p)
    return p


def test_example_is_one_fresh_complex_and_routing_preserves_binding(build, render, monkeypatch):
    def no_launch(*args, **kwargs):
        pytest.fail("offline planning should never launch an engine")

    monkeypatch.setattr(subprocess, "Popen", no_launch)
    sample = chemistry.xtb_distance_example()
    assert sample["name"] == "水二聚体距离序列" and sample["description"] and "scan" not in sample
    assert sample == EXAMPLES[13]
    assert len(sample["systems"]) == 1 and sample["solvent"] == ""
    s = sample["systems"][0]
    assert s["text"] == WATER_DIMER and s["role"] == "complex" and s["format"] == "xyz"
    assert s["fragments"] == [[1, 2, 3], [4, 5, 6]] and (s["charge"], s["multiplicity"]) == (0, 1)
    s["fragments"][0].clear()
    assert chemistry.xtb_distance_example()["systems"][0]["fragments"][0] == [1, 2, 3]
    # The existing binding example and its CP route are independent.
    original = EXAMPLES[0]
    assert original["name"] == "水二聚体"
    old = build(original["direction"], *deepcopy(original["systems"]))
    assert chemistry.propose_plans(old)[0]["id"] == "binding-wb97xd"
    p = _chosen(build)
    first, control = p["plans"]
    assert [first["id"], control["id"]] == ["xtb-gfn2", "screen-wb97xd"]
    assert first["ready"] and first["task"] == "xtb-sp"
    assert "距离序列" in first["summary"] and "many-body interaction" not in first["keywords"]
    assert "hydrogen bond" in first["keywords"] and "counterpoise" not in first["keywords"]
    assert control["task"] == "sp" and control["ready"]
    _, decks, _ = render(p, control["id"])
    assert [k for k in decks if k.endswith(".gjf")] == ["s1-sp.gjf"]
    text = decks["s1-sp.gjf"]
    assert "wB97XD/6-31++G(d,p) SP" in text and "Counterpoise" not in text and "-Bq" not in text


def test_distance_is_read_only_and_not_an_ordinary_uploaded_xyz(build):
    p = _chosen(build)
    p["results"] = [{"engine": "xtb-batch", "scan": {"count": 99}}]
    p["literature"] = [{"title": "unrelated evidence"}]
    old = deepcopy(p)
    normal = chemistry.batch_xtb_plan(p)
    child = chemistry.distance_xtb_plan(p)
    assert child["batch_source"] == "distance" and "batch_source" not in normal
    assert "scan" not in child and "unrelated evidence" not in str(child)
    for field in ("ready", "id", "engines", "system_ids", "method", "basis", "task", "solvent_model"):
        assert child[field] == normal[field]
    assert "2–8 帧" not in str(child) and "多帧 XYZ" not in str(child)
    assert "GFN2-xTB" in child["keywords"] and "D4" in child["rationale"]
    for word in (
        "闭壳层",
        "单重态",
        "总电荷 +0",
        "A→B",
        "原子同序",
        "片段电荷",
        "不松弛",
        "3–8",
        "0.01 Å",
        "1024",
        "600 秒",
        "总电子能",
        "负梯度",
        "失败",
        "最低采样帧",
        "极小值",
        "过渡态",
        "最低能路径",
        "键解离能",
        "自由能",
        "BSSE",
        "反平衡",
    ):
        assert word in str(child["assumptions"])
    assert "解除" in str(child["steps"]) and "基组收敛" in str(child["steps"])
    assert child == chemistry.distance_xtb_plan(json.loads(json.dumps(p)))
    child["limitations"].clear()
    assert chemistry.distance_xtb_plan(p)["limitations"] and p == old
    assert chemistry.batch_xtb_plan(p) == normal


@pytest.mark.parametrize("version", ["0.2.0", "0.3.0", "0.4.0", "0.5.0", "0.6.0"])
def test_historical_two_fragment_single_point_keeps_parent_recipe(build, version):
    p = _chosen(build, version=version)
    assert p["plans"][0]["id"] == "xtb-gfn2" and "距离序列" not in p["plans"][0]["summary"]
    saved = deepcopy(p)
    assert chemistry.distance_xtb_plan(p)["ready"]
    assert p == saved and chemistry.propose_plans(p) == saved["plans"]


@pytest.mark.parametrize(
    "direction",
    [
        "氢键片段间距离扫描",
        "rigid interfragment distance scan",
        "GFN2-xTB distance series",
        "水二聚体距离序列",
    ],
)
def test_bilingual_distance_intent_and_interleaved_groups(water, direction):
    water.update(direction=direction, selected_plan_id="xtb-gfn2")
    one, control = chemistry.propose_plans(water)
    assert one["id"] == "xtb-gfn2" and control["task"] == "sp"
    assert chemistry.distance_xtb_plan(water)["ready"]


def test_explicit_dft_prefers_single_point_control(water):
    water["direction"] = "刚性氢键距离扫描与 DFT 对照"
    control, screen = chemistry.propose_plans(water)
    assert control["task"] == "sp" and control["engines"] == ["gaussian"]
    assert screen["task"] == "xtb-sp"


@pytest.mark.parametrize("target", ["结合能", "counterpoise", "BSSE", "反平衡校正"])
def test_explicit_binding_targets_cannot_launch_distance_as_a_cp_protocol(build, target):
    p = _chosen(build, "GFN2-xTB 水二聚体距离扫描与 " + target)
    assert "距离序列" not in p["plans"][0]["summary"]
    with pytest.raises(ValueError, match="反平衡"):
        chemistry.distance_xtb_plan(p)


@pytest.mark.parametrize("version", ["0.2.0", "0.3.0"])
def test_old_solution_request_does_not_enable_gas_scan(build, version):
    p = _chosen(build, "GFN2-xTB 溶液相刚性片段间距离序列", version=version)
    assert chemistry.batch_xtb_plan(p)["ready"]
    with pytest.raises(ValueError, match="溶液"):
        chemistry.distance_xtb_plan(p)


def test_ion_coordination_is_not_a_drawing_bond(build, make_system, render):
    s = make_system(DIGLYME_LI, role="complex", charge=1, fragments=[list(range(1, 24)), [24]])
    p = build("聚醚与锂离子的刚性片段间距离序列", s)
    p.update(selected_plan_id="xtb-gfn2")
    child = chemistry.distance_xtb_plan(p)
    assert "总电荷 +1" in str(child["assumptions"]) and "其他配位接触" in str(child["assumptions"])
    assert "lithium ion" in child["keywords"]
    control, files, _ = render(p, "cluster-wb97xd")
    assert control["task"] == "sp" and "\n1 1\nC " in files["s1-sp.gjf"]
    assert "Counterpoise" not in files["s1-sp.gjf"]
    scan = {"anchor_a": 2, "anchor_b": 24, "start_angstrom": 2.0, "stop_angstrom": 2.6, "count": 7}
    frames = ensemble.prepare_distance_frames(p, scan=scan)["frames"]
    atoms = np.array([[line.split()[1:] for line in f.splitlines()[2:]] for f in frames], dtype=float)
    # The O2–Li24 distance increases while the O8–Li24 distance decreases.
    assert np.all(np.diff(np.linalg.norm(atoms[:, 1] - atoms[:, 23], axis=1)) > 0)
    assert np.all(np.diff(np.linalg.norm(atoms[:, 7] - atoms[:, 23], axis=1)) < 0)


@pytest.mark.parametrize(
    "groups",
    [
        [],
        [[1, 2, 3]],
        [[1, 2, 3], []],
        [[1, 2, 3], [4, 5], [6]],
        [[1, 2, 3], [4, 5, 5]],
        [[1, 2, 3], [4, 5, 7]],
        [[1, 2], [4, 5, 6]],
        [[True, 2, 3], [4, 5, 6]],
        [[1.0, 2, 3], [4, 5, 6]],
        [[1, 2], [3, 4, 5, 6]],
    ],
)
def test_malformed_or_cut_fragment_rejected_even_if_drawing_is_empty(build, groups):
    p = _chosen(build)
    for key in ("systems", "structures"):
        p[key][0]["fragments"] = deepcopy(groups)
    p["structures"][0]["bonds"] = []
    with pytest.raises(ValueError):
        chemistry.distance_xtb_plan(p)


@pytest.mark.parametrize(
    ("elements", "d"),
    [
        (("C", "C"), 1.54),
        (("O", "H"), 0.97),
        (("H", "H"), 0.74),
        (("Li", "O"), 1.4),
        (("Li", "C"), 2.01),
        (("Cl", "Cl"), 0.92),
    ],
)
def test_contacts_reject_covalent_cuts_and_extreme_coordination(elements, d):
    with pytest.raises(ValueError, match="疑似"):
        check_distance_contacts(elements, [(0, 0, 0), (d, 0, 0)], [[1], [2]])


@pytest.mark.parametrize(
    "change",
    [
        "solvent",
        "charge",
        "spin",
        "periodic",
        "source",
        "extra",
        "header",
        "mismatch",
        "method",
        "rdkit",
    ],
)
def test_original_source_and_method_must_match(build, change):
    p = _chosen(build)
    raw, st = p["systems"][0], p["structures"][0]
    if change == "solvent":
        p["solvent"] = "水"
    elif change == "charge":
        del raw["charge"]
    elif change == "spin":
        raw["multiplicity"] = st["multiplicity"] = 3
    elif change == "periodic":
        st["pbc"] = [True, False, False]
    elif change == "source":
        raw["text"] = raw["text"].replace("2.9000", "2.8000")
    elif change == "extra":
        p["systems"].append(dict(raw, id="s2", role="fragment"))
    elif change == "header":
        raw["text"] = st["original"] = raw["text"].replace("Water dimer", "charge=1")
    elif change == "mismatch":
        st["fragments"] = [[True, 2, 3], [4, 5, 6]]
    elif change == "method":
        p["plans"][0]["method"] = "GFN1-xTB"
    else:
        p["selected_plan_id"] = "rdkit-conformers"
    with pytest.raises(ValueError):
        chemistry.distance_xtb_plan(p)


@pytest.mark.parametrize(
    "request_text",
    [
        "开壳层",
        "质子转移",
        "过渡态与 IRC",
        "体相",
        "反应能垒",
        "键解离能",
        "约束优化",
        "minimum energy path",
        "bond breaking",
        "free energy",
        "relaxed scan",
    ],
)
def test_no_distance_substitution_for_other_physics(build, request_text):
    p = _chosen(build, "GFN2-xTB 刚性片段间距离扫描 " + request_text)
    assert not chemistry.xtb_ready(p)
    with pytest.raises(ValueError):
        chemistry.distance_xtb_plan(p)


@pytest.mark.skipif(os.getenv("MOLWEAVE_TEST_XTB") != "1", reason="需明确授权隔离 tblite 实算")
def test_live_fragment_swap_translates_the_system_without_changing_energies_or_forces(build, tmp_path):
    # With reversed anchors and groups, the same dimer geometries differ only by translation.
    data = []
    for reverse in (False, True):
        p = _chosen(build, reverse=reverse)
        a, b = (4, 1) if reverse else (1, 4)
        scan = {"anchor_a": a, "anchor_b": b, "start_angstrom": 2.6, "stop_angstrom": 3.4, "count": 3}
        frames = ensemble.prepare_distance_frames(p, scan=scan)["frames"]
        plan = chemistry.distance_xtb_plan(p)
        out = tmp_path / str(reverse)
        out.mkdir()
        rows = compute.run_xtb_batch(p, plan, out, frames=frames, scan=scan)["results"]
        assert len(rows) == 3 and all(row["status"] == "success" for row in rows)
        data.append(rows)
    for r, s in zip(*data, strict=True):
        assert r["energy_eh"] == pytest.approx(s["energy_eh"], abs=1e-8)
        assert np.allclose(r["force_vectors_au"], s["force_vectors_au"], rtol=0, atol=1e-7)
        assert np.allclose(np.sum(r["force_vectors_au"], axis=0), 0, rtol=0, atol=1e-7)
