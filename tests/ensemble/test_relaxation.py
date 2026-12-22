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
