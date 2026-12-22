"""Isolate provenance, geometry and failure tests from the optional real tblite exercise."""

import csv
import json
import math
import os
from copy import deepcopy
from hashlib import sha256

import pytest
from PIL import Image

from molweave import chemistry, compute, ensemble, visual
from molweave.examples import EXAMPLES


def project(name=None):
    p = (
        chemistry.xtb_relax_example()
        if name is None
        else deepcopy(next(x for x in EXAMPLES if x["name"] == name))
    )
    s = p["systems"][0]
    s.update(id="s1", fragments=[])
    p.update(
        selected_plan_id="rdkit-conformers" if name == "丁烷" else "xtb-gfn2",
        structures=[visual.prepare_structure(s)],
    )
    p["plans"] = chemistry.propose_plans(p)
    return p


def digest(text):
    return sha256(text.encode()).hexdigest()


def batch_record(p, prepared, source):
    """Invented energies solely for the order, identity and integrity tests."""
    frames = prepared["frames"]
    text = "".join(frames)
    rows = [
        {
            "status": "success",
            "frame_index": i,
            "source_index": idx,
            "frame_sha256": digest(xyz),
            "energy_eh": -i,
            "relative_kj_mol": (len(frames) - i) * 2625.4996394798254,
            "max_force_eh_bohr": 0.02,
        }
        for i, (idx, xyz) in enumerate(zip(prepared["indices"], frames, strict=True), 1)
    ]
    batch = {
        "engine": "xtb-batch",
        "source": "xtb-batch",
        "status": "success",
        "complete": True,
        "system_id": "s1",
        "method": "GFN2-xTB",
        "basis": "内置参数化原子轨道",
        "plan_id": p["selected_plan_id"],
        "calculation_plan_id": "xtb-gfn2",
        "charge": p["systems"][0]["charge"],
        "multiplicity": 1,
        "atom_count": prepared["atom_count"],
        "indices": prepared["indices"],
        "batch_source": source,
        "success_count": len(frames),
        "frame_count": len(frames),
        "frames": rows,
        "input_sha256": digest(text),
        "lowest_frame": len(frames),
        "spread_kj_mol": rows[0]["relative_kj_mol"],
    }
    return {"source": "batch", "batch": batch, "text": text, "frame_index": 2}


def test_restore_selected_frame_and_reject_corrupt_archive():
    p = project("二甘醇二甲醚与锂离子")
    prepared = ensemble.prepare_xtb_frames(p, text=chemistry.xtb_batch_example())
    req = batch_record(p, prepared, "xyz")
    original = deepcopy((p, req))
    restored = ensemble.prepare_relaxation(p, **req)
    assert (p, req) == original
    assert restored["xyz"] == prepared["frames"][1] and restored["source_index"] == 2
    assert restored["atom_count"] == 24 and restored["warnings"]
    for index in (True, 0, 1.0, None, "2", 4):
        with pytest.raises(ValueError):
            ensemble.prepare_relaxation(p, **dict(req, frame_index=index))
    for changes in (
        {"status": "failed"},
        {"complete": False},
        {"success_count": 2},
        {"frame_count": 4},
        {"charge": True},
        {"charge": 0},
        {"multiplicity": 3},
        {"batch_source": "rdkit"},
        {"indices": [2, 1, 3]},
        {"input_sha256": "f" * 64},
        {"lowest_frame": 1},
        {"spread_kj_mol": 0},
        {"plan_id": "other"},
        {"source": "xtb-relax"},
    ):
        with pytest.raises(ValueError):
            ensemble.prepare_relaxation(p, **dict(req, batch={**req["batch"], **changes}))
    # Corrupt a different frame. The start must still be refused.
    for changes in (
        {"status": "failed"},
        {"frame_sha256": "0" * 64},
        {"frame_index": True},
        {"source_index": 2},
        {"energy_eh": math.nan},
        {"max_force_eh_bohr": -1},
        {"relative_kj_mol": 12.3},
    ):
        bad = deepcopy(req)
        bad["batch"]["frames"][0].update(changes)
        with pytest.raises(ValueError):
            ensemble.prepare_relaxation(p, **bad)
    text = req["text"]
    for bad in (
        text[:-1],
        text + prepared["frames"][0],
        text.replace("charge=1", "charge=0"),
        text.replace("C ", "O ", 1),
        text.replace("\n", "\r\n"),
    ):
        with pytest.raises(ValueError):
            ensemble.prepare_relaxation(
                p, **dict(req, text=bad, batch=dict(req["batch"], input_sha256=digest(bad)))
            )


def test_reordered_rdkit_batch_restores_original_representative(tmp_path):
    p = project("丁烷")
    with pytest.raises(ValueError):
        ensemble.prepare_relaxation(p, source="structure")
    plan = next(r for r in p["plans"] if r["id"] == "rdkit-conformers")
    ensemble.run_calculation(p, plan, tmp_path, inputs=[])
    prepared = ensemble.prepare_xtb_frames(
        p,
        text=(tmp_path / "s1-conformers.xyz").read_text(encoding="utf-8"),
        source="rdkit",
        indices=[3, 1, 2],
    )
    req = batch_record(p, prepared, "rdkit")
    out = ensemble.prepare_relaxation(p, **dict(req, frame_index=1))
    assert out["xyz"] == prepared["frames"][0] and out["source_index"] == 3
    req["batch"]["indices"] = [1, 2, 3]
    with pytest.raises(ValueError):
        ensemble.prepare_relaxation(p, **req)


def test_structure_cannot_be_overridden_or_change_state():
    p = project()
    for args in (
        {"source": "structure", "text": "foreign"},
        {"source": "structure", "frame_index": 1},
        {"source": "structure", "batch": {}},
        {"source": "xyz"},
        {"source": "batch"},
    ):
        with pytest.raises(ValueError):
            ensemble.prepare_relaxation(p, **args)
    for field, bad in (
        ("charge", 0),
        ("multiplicity", True),
        ("pbc", [False, True, False]),
        ("periodic", True),
    ):
        q = deepcopy(p)
        q["structures"][0][field] = bad
        with pytest.raises(ValueError):
            ensemble.prepare_relaxation(q, source="structure")


def transform(xyz, mirror=False):
    # Pure rigid motion or the same motion followed by a reflection.
    lines = xyz.splitlines()
    for i in range(2, len(lines)):
        el, *coords = lines[i].split()
        x, y, z = map(float, coords)
        lines[i] = f"{el} {2 - y} {x + 5} {-z if mirror else z}"
    return "\n".join(lines) + "\n"


def record(xyz, term="converged", count=2):
    """Synthetic records for numerical tests. Force magnitude deliberately differs from max component."""
    points = []
    success = term == "converged"
    for i in range(count):
        small = success and i == count - 1
        vectors = [[0.0] * 3 for _ in range(13)]
        vectors[2] = [0.0003, 0.0004, 0.0] if small else [0.003, 0.004, 0.0]
        points.append(
            {
                "step": i,
                "xyz": xyz if i == 0 else transform(xyz),
                "energy_eh": -20.0 - 0.001 * i,
                "max_force_eh_bohr": 0.0005 if small else 0.005,
                "force_vectors_au": vectors,
            }
        )
    return {
        "engine": "xtb-relax",
        "system_id": "s1",
        "method": "GFN2-xTB",
        "basis": "内置参数化原子轨道",
        "charge": 1,
        "multiplicity": 1,
        "atom_count": 13,
        "optimizer": "L-BFGS",
        "force_threshold_eh_bohr": 0.0005,
        "status": "success" if success else "failed",
        "termination": term,
        "geometry_converged": success,
        "electronic_converged": term in ("converged", "step_limit", "evaluation_limit"),
        "max_steps": 1,
        "max_evaluations": 3,
        "steps": max(0, count - 1),
        "evaluations": 3 if term == "evaluation_limit" else count,
        "warnings": [],
        "summary": "synthetic",
        "trajectory": points,
        "start_sha256": digest(xyz),
    }


@pytest.fixture
def setup_case():
    p = project()
    return p, chemistry.relax_xtb_plan(p), ensemble.prepare_relaxation(p, source="structure")["xyz"]


def table(folder):
    with (folder / "trajectory.csv").open(newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


@pytest.mark.parametrize("mirror", [False, True])
def test_energy_force_fit_and_original_coordinates(tmp_path, setup_case, mirror):
    p, plan, start = setup_case
    raw = record(start)
    end = transform(start, mirror)
    raw["trajectory"][-1]["xyz"] = end
    original = deepcopy((p, plan, raw))
    data = ensemble.summarize_relaxation(p, plan, tmp_path, xyz=start, result=raw)
    assert (p, plan, raw) == original
    (row,) = data["results"]
    assert "trajectory" not in row and len(row["history"]) == 2
    assert "force_vectors_au" not in json.dumps(data, allow_nan=False)
    assert row["delta_kj_mol"] == pytest.approx(-2.62549964)
    assert row["max_force_eh_bohr"] == 0.0005 and row["initial_max_force_eh_bohr"] == 0.005
    assert (tmp_path / "initial.xyz").read_bytes() == start.encode()
    assert (tmp_path / "relaxed.xyz").read_bytes() == end.encode()
    assert (tmp_path / "trajectory.xyz").read_bytes() == (start + end).encode()
    script = (tmp_path / "s1-relaxation.tcl").read_text(encoding="utf-8")
    assert "trajectory.xyz" in script and "numframes] != 2" in script and "autobonds off" in script
    assert not (tmp_path / "last.xyz").exists()
    first, last = table(tmp_path)
    assert first["step"] == "0" and last["max_force_atom"] == "3" and last["xyz_sha256"] == digest(end)
    assert float(last["rms_force_component_eh_bohr"]) == pytest.approx(0.0005 / math.sqrt(39))
    assert float(last["distance_change_angstrom"]) == 0
    rmsd = float(last["rmsd_to_start_angstrom"])
    assert rmsd > 0.5 if mirror else rmsd == 0
    assert len(data["figures"]) == 2
    for f in data["figures"]:
        path = tmp_path / f["path"]
        assert path.with_suffix(".svg").is_file() and f["analysis"]
        with Image.open(path) as im:
            assert im.size == (2880, 1680)
            im.verify()


@pytest.mark.parametrize(
    ("term", "n"),
    [
        ("converged", 1),
        ("timeout", 1),
        ("electronic_failure", 0),
        ("step_limit", 2),
        ("evaluation_limit", 1),
        ("failed", 1),
    ],
)
def test_actual_points_only(tmp_path, setup_case, term, n):
    p, plan, start = setup_case
    raw = record(start, term, n)
    if term == "failed":
        raw["stop_reason"] = "no_descent"
    data = ensemble.summarize_relaxation(p, plan, tmp_path, xyz=start, result=raw)
    (row,) = data["results"]
    assert len(table(tmp_path)) == len(row["history"]) == n
    status = (tmp_path / "s1-relaxation-status.txt").read_text(encoding="utf-8")
    assert term in status and "Eh/bohr" in status
    if term == "failed":
        assert "下降步" in status
    if term != "converged":
        assert not (tmp_path / "relaxed.xyz").exists() and "未收敛" in status
        assert (tmp_path / "last.xyz").exists() == bool(n)
    else:
        assert (tmp_path / "relaxed.xyz").read_bytes() == start.encode()
    if n == 0:
        assert not data["figures"] and not (tmp_path / "trajectory.xyz").exists()
        assert all(
            row[k] is None
            for k in (
                "initial_energy_eh",
                "final_energy_eh",
                "delta_kj_mol",
                "initial_max_force_eh_bohr",
                "max_force_eh_bohr",
            )
        )
        assert {x.name for x in tmp_path.iterdir()} == {
            "initial.xyz",
            "trajectory.csv",
            "s1-relaxation-status.txt",
        }
        return
    svg = (tmp_path / "s1-relaxation.svg").read_text(encoding="utf-8")
    assert ("NOT CONVERGED" in svg) == (term != "converged")
    assert ("Initial evaluation only" in svg) == (n == 1)
    if n == 1:
        assert (tmp_path / "trajectory.xyz").read_bytes() == start.encode()
        assert row["delta_kj_mol"] == 0 and row["steps"] == 0 and "仅有起点" in row["summary"]


def test_invalid_identity_budget_and_status_never_produce_outputs(tmp_path, setup_case):
    p, plan, xyz = setup_case
    raw = record(xyz)
    for changes in (
        {"engine": "xtb-batch"},
        {"charge": 0},
        {"charge": True},
        {"atom_count": 2},
        {"multiplicity": 2},
        {"medium": "water"},
        {"electronic_temperature_k": 290},
        {"basis": "MMFF"},
        {"method": "MMFF94s"},
        {"system_id": "s2"},
        {"start_sha256": "0" * 64},
        {"optimizer": "CG"},
        {"force_threshold_eh_bohr": 0.01},
        {"max_steps": 121, "max_evaluations": 243},
        {"max_steps": True},
        {"max_evaluations": 2},
        {"steps": True},
        {"steps": 0},
        {"evaluations": 4},
        {"evaluations": 1},
        {"trajectory": []},
        {"status": "failed"},
        {"geometry_converged": False},
        {"electronic_converged": False},
        {"termination": "timeout"},
        {"warnings": None},
    ):
        with pytest.raises(ValueError):
            ensemble.summarize_relaxation(p, plan, tmp_path, xyz=xyz, result={**raw, **changes})
    for term in ("step_limit", "evaluation_limit"):
        wrong = record(xyz, term, 1)
        wrong["evaluations"] = 1
        with pytest.raises(ValueError):
            ensemble.summarize_relaxation(p, plan, tmp_path, xyz=xyz, result=wrong)
    with pytest.raises(ValueError):
        ensemble.summarize_relaxation(p, dict(plan, id="xtb-gfn2"), tmp_path, xyz=xyz, result=raw)
    assert not list(tmp_path.iterdir())


def test_invalid_coordinates_force_and_energy_never_produce_outputs(tmp_path, setup_case):
    p, plan, xyz = setup_case
    raw = record(xyz)
    vectors = raw["trajectory"][1]["force_vectors_au"]
    for changes in (
        {"xyz": xyz + xyz},
        {"xyz": xyz.replace("Li ", "C ", 1)},
        {"xyz": xyz.replace("charge=1", "charge=0")},
        {"xyz": xyz.replace("0.0", "nan", 1)},
        {"step": True},
        {"step": 2},
        {"energy_eh": math.nan},
        {"energy_eh": -19},
        {"max_force_eh_bohr": math.inf},
        {"force_vectors_au": vectors[1:]},
        {"force_vectors_au": [[0, 0]] * 13},
        {"force_vectors_au": [[math.inf, 0, 0]] * 13},
        {"max_force_eh_bohr": 0.0004},
        {
            "force_vectors_au": [[0.0004, 0.0004, 0]] * 13,
            "max_force_eh_bohr": math.hypot(0.0004, 0.0004),
        },
    ):
        sample = deepcopy(raw)
        sample["trajectory"][1].update(changes)
        with pytest.raises(ValueError):
            ensemble.summarize_relaxation(p, plan, tmp_path, xyz=xyz, result=sample)
    raw["trajectory"][0]["xyz"] = transform(xyz)
    with pytest.raises(ValueError):
        ensemble.summarize_relaxation(p, plan, tmp_path, xyz=xyz, result=raw)
    assert not list(tmp_path.iterdir())


def test_stale_relaxed_file_cannot_survive_as_new_result(tmp_path, setup_case):
    p, plan, start = setup_case
    stale = tmp_path / "relaxed.xyz"
    stale.write_bytes(b"old")
    with pytest.raises(ValueError, match="空目录"):
        ensemble.summarize_relaxation(p, plan, tmp_path, xyz=start, result=record(start, "timeout", 1))
    assert stale.read_bytes() == b"old" and list(tmp_path.iterdir()) == [stale]


@pytest.mark.skipif(os.environ.get("MOLWEAVE_TEST_XTB") != "1", reason="需明确启用本机 tblite 验收")
@pytest.mark.parametrize("budget", [1, 80])
def test_real_hydrate_relaxation(tmp_path, setup_case, budget):
    p, plan, start = setup_case
    calc = tmp_path / "calc"
    analysis = tmp_path / "analysis"
    calc.mkdir()
    analysis.mkdir()
    (raw,) = compute.run_xtb_relaxation(
        p, plan, calc, xyz=start, max_steps=budget, max_evaluations=2 * budget + 1
    )["results"]
    (row,) = ensemble.summarize_relaxation(p, plan, analysis, xyz=start, result=raw)["results"]
    assert row["steps"] + 1 == len(table(analysis)) == len(row["history"]) <= row["evaluations"]
    assert (analysis / "trajectory.xyz").read_bytes() == b"".join(
        x["xyz"].encode() for x in raw["trajectory"]
    )
    assert row["delta_kj_mol"] < 0
    if budget == 1:
        assert row["termination"] == "step_limit" and row["max_force_eh_bohr"] > 0.0005
        assert not (analysis / "relaxed.xyz").exists() and row["steps"] == 1
        end = analysis / "last.xyz"
    else:
        assert row["termination"] == "converged" and row["max_force_eh_bohr"] <= 0.0005
        assert not (analysis / "last.xyz").exists() and row["steps"] > 1
        last = table(analysis)[-1]
        assert float(last["rmsd_to_start_angstrom"]) > 0.05
        assert float(last["distance_change_angstrom"]) < -0.05 and last["pair_i"] == "1"
        end = analysis / "relaxed.xyz"
    assert end.read_bytes() == raw["trajectory"][-1]["xyz"].encode()


def tight_record(xyz, term="converged", count=2):
    """Synthetic force vectors for the two sides of the tighter boundary."""
    raw = record(xyz, term, count)
    raw.update(precision="tight", accuracy=0.0001, force_threshold_eh_bohr=0.00001)
    for i, point in enumerate(raw["trajectory"]):
        if i:
            point["xyz"] = xyz.replace("Li 0.0 0.0 0.0", f"Li {i * 1e-5} 0.0 0.0")
        force = 0.00001 if term == "converged" and i == count - 1 else 0.005 / (1 + i)
        point["force_vectors_au"][2] = [force, 0.0, 0.0]
        point["max_force_eh_bohr"] = force
    return raw


def test_240_steps_render_all_points_and_no_success_artifact(tmp_path, setup_case):
    p, _, xyz = setup_case
    plan = chemistry.relax_xtb_plan(p, precision="tight")
    raw = tight_record(xyz, "step_limit", 241)
    raw.update(max_steps=240, max_evaluations=481, evaluations=251)
    data = ensemble.summarize_relaxation(p, plan, tmp_path, xyz=xyz, result=raw)
    (row,) = data["results"]
    assert "未收敛" in row["summary"] and row["precision"] == "tight"
    assert 0.00001 < row["max_force_eh_bohr"] < 0.0005
    assert not (tmp_path / "relaxed.xyz").exists()
    assert (tmp_path / "last.xyz").read_bytes() == raw["trajectory"][-1]["xyz"].encode()
    items = table(tmp_path)
    assert len(items) == len(row["history"]) == 241
    for i, (t, frame) in enumerate(zip(items, raw["trajectory"], strict=True)):
        assert t["step"] == str(i) and t["xyz_sha256"] == digest(frame["xyz"])
        assert t["precision"] == "tight" and t["accuracy"] == "0.0001"
        assert t["max_steps"] == "240" and t["max_evaluations"] == "481" and t["evaluations"] == "251"
        assert t["force_threshold_eh_bohr"] == "0.00001" and t["run_status"] == "failed"
        assert float(t["max_force_eh_bohr"]) == frame["max_force_eh_bohr"]
        assert float(t["delta_kj_mol"]) == pytest.approx(-i * 2.62549963948)
    for stem in ("s1-relaxation", "s1-relaxation-geometry"):
        svg = (tmp_path / (stem + ".svg")).read_text(encoding="utf-8")
        assert "NOT CONVERGED" in svg and "TIGHT" in svg and "0.00001 Eh/bohr" in svg
        if stem == "s1-relaxation":
            assert "log10 scale" in svg and "above limit" in svg and "kJ/mol" in svg
            assert all(f">{i}</text>" in svg for i in range(0, 241, 40))
    status = (tmp_path / "s1-relaxation-status.txt").read_text(encoding="utf-8")
    assert "240/240" in status and "251/481" in status and "accuracy=0.0001" in status


@pytest.mark.parametrize("force", [0.0, 0.00001, math.nextafter(0.00001, math.inf)])
def test_tight_force_boundary_matches_vectors_and_labels(tmp_path, setup_case, force):
    p, _, xyz = setup_case
    plan = chemistry.relax_xtb_plan(p, precision="tight")
    accepted = force <= 0.00001
    raw = tight_record(xyz, "converged" if accepted else "step_limit")
    point = raw["trajectory"][-1]
    point["force_vectors_au"][2][0] = point["max_force_eh_bohr"] = force
    (row,) = ensemble.summarize_relaxation(p, plan, tmp_path, xyz=xyz, result=raw)["results"]
    assert row["geometry_converged"] is accepted
    assert (tmp_path / "relaxed.xyz").is_file() is accepted
    assert (tmp_path / "last.xyz").is_file() is not accepted
    svg = (tmp_path / "s1-relaxation.svg").read_text(encoding="utf-8")
    assert ("log10 scale" in svg) == bool(force)
    assert ("within limit" in svg) is accepted
    if not accepted:
        assert str(force) in svg and str(force) in row["summary"]


def test_mixed_levels_budgets_and_false_stops_fail_before_export(tmp_path, setup_case):
    p, standard, xyz = setup_case
    plan = chemistry.relax_xtb_plan(p, precision="tight")
    raw = tight_record(xyz)
    cases = [(standard, raw), (plan, record(xyz)), (plan, tight_record(xyz, "evaluation_limit", 2))]
    for field in ("accuracy", "precision"):
        cases.append((plan, {k: v for k, v in raw.items() if k != field}))
        cases.append(({k: v for k, v in plan.items() if k != field}, raw))
    for changes in (
        {"precision": None},
        {"precision": "standard"},
        {"accuracy": 0.1},
        {"force_threshold_eh_bohr": 0.0005},
        {"accuracy": math.nan},
        {"max_steps": 241, "max_evaluations": 483},
        {"max_steps": 240, "max_evaluations": 480},
        {"stop_reason": "no_descent"},
    ):
        cases.append((plan, {**raw, **changes}))
    for changes in (
        {"precision": "standard"},
        {"accuracy": 0.1},
        {"precision": "tight", "accuracy": 0.0001},
    ):
        cases.append((standard, {**record(xyz), **changes}))
    near = deepcopy(raw)
    near["trajectory"][-1]["force_vectors_au"][2][0] = math.nextafter(0.00001, math.inf)
    early = deepcopy(raw)
    early["trajectory"][0].update(
        max_force_eh_bohr=0.00001, force_vectors_au=raw["trajectory"][1]["force_vectors_au"]
    )
    cases.extend([(plan, near), (plan, early), (plan, dict(tight_record(xyz, count=1), evaluations=2))])
    for recipe, data in cases:
        with pytest.raises(ValueError):
            ensemble.summarize_relaxation(p, recipe, tmp_path, xyz=xyz, result=data)
    assert not list(tmp_path.iterdir())


def bind_standard(p, row, xyz, end):
    row.update(
        run_id="0123456789ab",
        source="xtb-relax",
        calculation_plan_id="xtb-relax",
        plan_id=p["selected_plan_id"],
        timeout=600,
        start_source="structure",
        source_run_id=None,
        frame_index=None,
        source_index=None,
        start_sha256=digest(xyz),
        source_sha256=digest(p["systems"][0]["text"]),
        relaxed_sha256=digest(end),
    )
    p["results"] = [row]
    return {"source": "relaxed", "relaxed": row, "text": end}


@pytest.mark.parametrize("legacy", [True, False])
def test_only_one_saved_standard_endpoint_may_be_refined(tmp_path, setup_case, legacy):
    p, plan, xyz = setup_case
    raw = record(xyz)
    if not legacy:
        raw.update(precision="standard", accuracy=0.1)
    raw.update(max_steps=120, max_evaluations=241)
    (row,) = ensemble.summarize_relaxation(p, plan, tmp_path, xyz=xyz, result=raw)["results"]
    assert row["precision"] == "standard" and row["accuracy"] == 0.1
    assert table(tmp_path)[0]["force_threshold_eh_bohr"] == "0.0005"
    if legacy:
        del row["precision"], row["accuracy"]
    end = (tmp_path / "relaxed.xyz").read_bytes().decode()
    req = bind_standard(p, row, xyz, end)
    prior = deepcopy((p, req))
    restored = ensemble.prepare_relaxation(p, **req)
    assert (p, req) == prior and restored["xyz"] == end and restored["source_index"] is None
    for args in (
        {"text": xyz},
        {"batch": {}},
        {"frame_index": 1},
        {"source": "structure"},
        {"relaxed": None},
    ):
        with pytest.raises(ValueError):
            ensemble.prepare_relaxation(p, **dict(req, **args))
    for changes in (
        {"status": "failed"},
        {"history": row["history"][:1]},
        {"precision": "tight", "accuracy": 0.0001},
        {"charge": 0},
        {"plan_id": "other"},
        {"start_source": "relaxed"},
        {"source_sha256": digest(end)},
        {"start_sha256": digest(end)},
        {"relaxed_sha256": digest(xyz)},
        {"source_index": 1},
        {"timeout": 601},
        {"max_steps": 121, "max_evaluations": 243},
        {"max_force_eh_bohr": 0.00001},
        {"initial_energy_eh": 1},
        {"delta_kj_mol": 1},
        {"comparison": True},
    ):
        bad = dict(row, **changes)
        with pytest.raises(ValueError):
            ensemble.prepare_relaxation(dict(p, results=[bad]), **dict(req, relaxed=bad))
    for bad in ([], [row, row], [dict(row, run_id="other")], [dict(row, summary="other")]):
        with pytest.raises(ValueError):
            ensemble.prepare_relaxation(dict(p, results=bad), **req)


def test_refine_a_batch_endpoint_checks_parent_and_original_index(tmp_path, setup_case):
    p, plan, xyz = setup_case
    args = batch_record(p, ensemble.prepare_xtb_frames(p, text=transform(xyz) + xyz), "xyz")
    assert ensemble.prepare_relaxation(p, **args)["xyz"] == xyz
    batch = dict(args["batch"], run_id="b123456789ab")
    (row,) = ensemble.summarize_relaxation(p, plan, tmp_path, xyz=xyz, result=record(xyz))["results"]
    req = bind_standard(p, row, xyz, transform(xyz))
    p["results"].insert(0, batch)
    row.update(
        start_source="batch",
        source_run_id=batch["run_id"],
        frame_index=2,
        source_index=2,
        source_sha256=batch["input_sha256"],
    )
    assert ensemble.prepare_relaxation(p, **req)["xyz"] == req["text"]
    for changes in (
        {"source_index": 1},
        {"frame_index": 1},
        {"source_run_id": row["run_id"]},
        {"start_sha256": "f" * 64},
    ):
        bad = dict(row, **changes)
        with pytest.raises(ValueError):
            ensemble.prepare_relaxation(dict(p, results=[batch, bad]), **dict(req, relaxed=bad))
    batch["frames"][0]["status"] = "failed"
    with pytest.raises(ValueError):
        ensemble.prepare_relaxation(p, **req)


@pytest.mark.parametrize(("n", "level"), [(2, "tight"), (32, "tight"), (33, "tight"), (96, "standard")])
def test_precision_size_gate_even_on_empty_traces(tmp_path, n, level):
    # Shape-only fixture. Never submitted to a calculator.
    p = project()
    symbols = (["O"] if n % 2 else []) + ["H"] * (n - n % 2)
    text = f"{n}\nsize only\n" + "\n".join(f"{e} {1.2 * i} 0 0" for i, e in enumerate(symbols))
    p["systems"][0].update(text=text, charge=0, name="size test")
    p.update(
        name="size test",
        direction="GFN2-xTB 单点初筛",
        structures=[visual.prepare_structure(p["systems"][0])],
    )
    p["plans"] = chemistry.propose_plans(p)
    start = ensemble.prepare_relaxation(p, source="structure")["xyz"]
    raw = (tight_record if level == "tight" else record)(start, "electronic_failure", 0)
    raw.update(atom_count=n, charge=0)
    if n == 33:
        plan = chemistry.relax_xtb_plan(project(), precision=level)
        with pytest.raises(ValueError, match="2–32"):
            ensemble.summarize_relaxation(p, plan, tmp_path, xyz=start, result=raw)
        assert not list(tmp_path.iterdir())
        return
    plan = chemistry.relax_xtb_plan(p, precision=level)
    out = ensemble.summarize_relaxation(p, plan, tmp_path, xyz=start, result=raw)
    assert not out["figures"] and not table(tmp_path)
    assert out["results"][0]["precision"] == level
    assert not (tmp_path / "relaxed.xyz").exists() and not (tmp_path / "last.xyz").exists()


@pytest.mark.skipif(os.environ.get("MOLWEAVE_TEST_XTB") != "1", reason="需明确启用本机 tblite 验收")
def test_real_co2_refinement_preserves_initial_bytes_and_resets_reference(tmp_path):
    p = project("线性二氧化碳")
    xyz = ensemble.prepare_relaxation(p, source="structure")["xyz"]
    for precision, budget in (("standard", 80), ("tight", 200)):
        calc, analysis = tmp_path / precision, tmp_path / (precision + "-report")
        calc.mkdir()
        analysis.mkdir()
        plan = chemistry.relax_xtb_plan(p, precision=precision)
        (raw,) = compute.run_xtb_relaxation(
            p,
            plan,
            calc,
            xyz=xyz,
            max_steps=budget,
            max_evaluations=2 * budget + 1,
            precision=precision,
        )["results"]
        compute.verify_xtb_relaxation(
            p,
            plan,
            xyz=xyz,
            result=raw,
            job=(calc / "s1-xtb-relax-job.json").read_bytes().decode(),
            log=(calc / "s1-xtb-relax.out").read_bytes().decode(),
        )
        (row,) = ensemble.summarize_relaxation(p, plan, analysis, xyz=xyz, result=raw)["results"]
        assert row["precision"] == precision and row["status"] == "success"
        assert (analysis / "initial.xyz").read_bytes() == xyz.encode()
        assert row["initial_energy_eh"] == raw["trajectory"][0]["energy_eh"]
        assert float(table(analysis)[0]["delta_kj_mol"]) == 0
        if precision == "standard":
            end = (analysis / "relaxed.xyz").read_bytes().decode()
            req = bind_standard(p, row, xyz, end)
            xyz = ensemble.prepare_relaxation(p, **req)["xyz"]
            assert xyz == end
        else:
            assert row["max_force_eh_bohr"] <= 0.00001 and row["accuracy"] == 0.0001
            assert table(analysis)[0]["xyz_sha256"] == p["results"][0]["relaxed_sha256"]
