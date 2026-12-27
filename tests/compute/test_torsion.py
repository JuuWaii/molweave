"""Rigid RDKit representatives and actual tblite 0.8.0 reference points, with offline replay."""

import json
import math
import os
import subprocess
import sys
from copy import deepcopy
from hashlib import sha256
from itertools import combinations
from pathlib import Path

import numpy as np
import pytest
from rdkit import Chem
from rdkit.Chem import rdMolTransforms as transforms

from molweave import compute
from molweave.compute import _process, _torsion, _torsion_point, _xtb
from molweave.ensemble import _measurements, _sample
from tests.compute.test_conformer_pbe0 import case

ARCHIVE = Path(__file__).parent / "evidence" / "xtb-torsion"
BUTANE = [1, 2, 3, 4]
TARGETS = list(range(-180, 151, 30))


def source(key="butane"):
    if key in ("butane", "gauche"):
        p, plan, frame = case(2 if key == "butane" else 1)
        frame["position"] = 1
        return p, plan, frame
    saved = json.loads((ARCHIVE / (key + ".json")).read_bytes())
    p = saved["project"]
    return p, p["plans"][0], saved["source"]


def archive(i):
    point = json.loads((ARCHIVE / "butane.json").read_bytes())[i - 1]
    raw = (json.dumps(point["raw"], indent=2) + "\n").encode()
    log = ("\n".join(point["log_lines"]) + "\n").encode()
    assert sha256(log).hexdigest() == point["log_sha256"]
    return {"result.json": raw, "output.log": log}


def forbidden(*args, **kwargs):
    pytest.fail("Unexpected engine, re-embedding or file I/O during preflight or replay")


def coords(xyz):
    return np.array([list(map(float, line.split()[1:])) for line in xyz.splitlines()[2:]])


def reference(mol, origin, atoms):
    mol = Chem.Mol(mol)
    conf = Chem.Conformer(len(origin))
    for i, point in enumerate(origin):
        conf.SetAtomPosition(i, point)
    mol.AddConformer(conf)
    return mol, mol.GetConformer(), [i - 1 for i in atoms]


@pytest.mark.parametrize(
    "key,expected",
    [
        ("butane", [BUTANE]),
        ("gauche", [BUTANE]),
        ("branched", [[1, 2, 4, 5], [1, 2, 4, 6], [3, 2, 4, 5], [3, 2, 4, 6]]),
    ],
)
def test_original_frame_and_all_endpoint_pairs_against_rdkit(monkeypatch, key, expected):
    args = source(key)
    p, _, src = args
    before = deepcopy(args)
    monkeypatch.setattr(_sample, "sample", forbidden)
    monkeypatch.setattr(_process, "executable", forbidden)
    monkeypatch.setattr(subprocess, "Popen", forbidden)
    options = compute.torsion_options(*args)
    assert [row["atoms"] for row in options] == expected
    origin = coords(src["xyz"])
    mol = Chem.AddHs(Chem.MolFromSmiles(p["systems"][0]["text"]))
    for option in options:
        assert set(option) == {"atoms", "initial_deg", "fixed_atoms", "rotating_atoms"}
        atoms = option["atoms"]
        _, b, c, _ = atoms
        fixed, rotated = option["fixed_atoms"], option["rotating_atoms"]
        assert b < c and b in fixed and c in rotated
        assert sorted(fixed + rotated) == list(range(1, len(origin) + 1))
        assert any(i > mol.GetNumHeavyAtoms() for i in rotated)
        assert fixed == sorted(fixed) and rotated == sorted(rotated)
        frames = compute.torsion_frames(*args, atoms)
        assert [r["target_deg"] for r in frames] == TARGETS
        assert len({r["xyz_sha256"] for r in frames}) == 12
        for i, frame in enumerate(frames, 1):
            text = frame["xyz"]
            observed = coords(text)
            target = frame["target_deg"]
            assert set(frame) == {
                "position",
                "target_deg",
                "actual_deg",
                "xyz",
                "xyz_sha256",
                "input_json",
            }
            assert i == frame["position"] and text.endswith("\n")
            assert frame["xyz_sha256"] == sha256(text.encode()).hexdigest()
            assert [r.split()[0] for r in text.splitlines()[2:]] == [
                a.GetSymbol() for a in mol.GetAtoms()
            ]
            assert all(
                len(x.split(".")[1]) == 10 for row in text.splitlines()[2:] for x in row.split()[1:]
            )
            copy, conf, indices = reference(mol, origin, atoms)
            assert abs(transforms.GetDihedralDeg(conf, *indices) - option["initial_deg"]) < 1e-8
            transforms.SetDihedralDeg(conf, *indices, target)
            np.testing.assert_allclose(observed, copy.GetConformer().GetPositions(), atol=1e-9, rtol=0)
            for j in fixed + [c]:
                np.testing.assert_array_equal(observed[j - 1], origin[j - 1])
            for group in (fixed + [c], rotated + [b]):
                for left, right in combinations(group, 2):
                    assert (
                        abs(
                            math.dist(observed[left - 1], observed[right - 1])
                            - math.dist(origin[left - 1], origin[right - 1])
                        )
                        < 2e-10
                    )
            saved, measured, indices = reference(mol, observed, atoms)
            actual = transforms.GetDihedralDeg(measured, *indices)
            workbench = _measurements._series(observed[None, :, :], atoms)[0]
            for angle in (actual, workbench, frame["actual_deg"]):
                assert abs(math.remainder(angle - target, 360)) < 1e-7
            task = json.loads(frame["input_json"])
            assert task["torsion_position"] == i and "frame_index" not in task
            assert task["batch_source"] == "torsion" and task["task"] == "singlepoint"
            assert (
                task["atoms"] == atoms
                and task["target_deg"] == target
                and task["actual_deg"] == frame["actual_deg"]
            )
            assert task["fixed_atoms"] == fixed and task["rotating_atoms"] == rotated
            assert (
                task["source_xyz_sha256"] == src["xyz_sha256"]
                and task["xyz_sha256"] == frame["xyz_sha256"]
            )
            assert task["source_run_id"] == src["source_run_id"] and task["rank"] == src["rank"]
            assert task["rdkit_id"] == src["rdkit_id"]
            assert (
                task["method"] == "GFN2-xTB" and task["medium"] == "gas" and task["tblite"] == "0.8.0"
            )
            assert (
                task["charge"] == task["uhf"] == 0
                and task["multiplicity"] == 1
                and not task["fragments"]
            )
            assert (
                task["max_seconds"] == 60 and task["batch_max_seconds"] == 300 and task["threads"] == 1
            )
            assert (
                task["accuracy"] == 0.1
                and task["max_iter"] == 250
                and task["bohr_angstrom"] == 0.529177210544
            )
            assert task["numbers"] == [a.GetAtomicNum() for a in saved.GetAtoms()]
            assert task["positions_angstrom"] == observed.tolist()
        assert frames == compute.torsion_frames(*args, atoms)
    assert args == before


@pytest.mark.parametrize(
    "smiles", ["CC", "CCC", "C1CCCCC1", "c1ccccc1", "CC(=O)NC", "C/C=C/C", "CC#CC", "CC#CCC", "C=CC=C"]
)
def test_no_terminal_ring_aromatic_conjugated_multiple_or_sp_axis(smiles):
    mol = Chem.AddHs(Chem.MolFromSmiles(smiles))
    assert _torsion._options(mol, np.random.default_rng(1729).normal(size=(mol.GetNumAtoms(), 3))) == []


def test_defined_nonring_only_and_collinear_is_unavailable():
    mol = Chem.AddHs(Chem.MolFromSmiles("CCC1CCCCC1"))
    opt = _torsion._options(mol, np.random.default_rng(1729).normal(size=(mol.GetNumAtoms(), 3)))
    assert [o["atoms"] for o in opt] == [[1, 2, 3, 4], [1, 2, 3, 8]]
    mol = Chem.AddHs(Chem.MolFromSmiles("CCCC"))
    xyz = coords(source()[2]["xyz"])
    xyz[0] = 2 * xyz[1] - xyz[2] + 1e-5
    assert _torsion._options(mol, xyz) == []


@pytest.mark.parametrize(
    "atoms",
    [
        None,
        (1, 2, 3, 4),
        [4, 3, 2, 1],
        [1, 2, 3, 3],
        [1, 2, 3, 10],
        [0, 2, 3, 4],
        [True, 2, 3, 4],
        [1, 2.0, 3, 4],
        [1, 2, 4, 3],
        [1, 2, 3],
        [1, 2, 3, 4, 5],
    ],
)
def test_bad_axis_rejected_before_any_engine(monkeypatch, atoms):
    monkeypatch.setattr(_process, "executable", forbidden)
    with pytest.raises(ValueError):
        compute.run_torsion_point(*source(), atoms, 1)


@pytest.mark.parametrize(
    "edit",
    ["run", "position", "rank", "id", "sha", "source", "bond", "xyz", "charge", "extra", "stereo"],
)
def test_reject_inconsistent_source(edit):
    p, plan, frame = source()
    if edit == "run":
        frame["source_run_id"] = "1" * 12
    if edit == "position":
        frame["position"] = 2
    if edit == "rank":
        frame["rank"] = 2
    if edit == "id":
        frame["rdkit_id"] = False
    if edit == "sha":
        frame["xyz_sha256"] = "1" * 64
    if edit == "source":
        p["events"][0].pop("source_digest")
    if edit == "bond":
        p["structures"][0]["bonds"][1][2] = 2
    if edit == "xyz":
        frame["xyz"] = frame["xyz"].replace("1.9305400740", "1.9305400741")
        frame["xyz_sha256"] = sha256(frame["xyz"].encode()).hexdigest()
    if edit == "charge":
        p["systems"][0]["charge"] = 1
    if edit == "extra":
        frame["commands"] = []
    if edit == "stereo":
        p["systems"][0]["text"] = "C/C=C/C"
    with pytest.raises(ValueError):
        compute.torsion_options(p, plan, frame)


def test_heptane_collision_stops_even_a_request_for_an_earlier_point(monkeypatch):
    args = source("heptane")
    axes = [o["atoms"] for o in compute.torsion_options(*args)]
    assert axes == [[1, 2, 3, 4], [2, 3, 4, 5], [3, 4, 5, 6], [4, 5, 6, 7]]
    monkeypatch.setattr(_process, "executable", forbidden)
    with pytest.raises(ValueError, match=r"第 9 点（60°）.*2 与 21.*1.0941"):
        compute.torsion_frames(*args, axes[2])
    with pytest.raises(ValueError, match="60°"):
        compute.run_torsion_point(*args, axes[2], 1)


@pytest.mark.parametrize("kind", ["drift", "angle", "nonfinite", "pivot"])
def test_check_actual_serialized_geometry_before_releasing_preview(monkeypatch, kind):
    rotate = _torsion._rotate

    def wrong(coords, option, target):
        xyz = rotate(coords, option, target + (10 if kind == "angle" else 0))
        if kind == "drift":
            xyz[10, 0] += 0.01
        if kind == "nonfinite":
            xyz[10, 0] = float("nan")
        if kind == "pivot":
            xyz[2, 0] += 0.02
        return xyz

    monkeypatch.setattr(_torsion, "_rotate", wrong)
    with pytest.raises(ValueError, match="第 1 点"):
        compute.torsion_frames(*source(), BUTANE)


def test_replay_all_archived_points_without_solver(monkeypatch):
    monkeypatch.setattr(_process, "executable", forbidden)
    monkeypatch.setattr(subprocess, "Popen", forbidden)
    args = source()
    records = json.loads((ARCHIVE / "butane.json").read_bytes())
    frames = compute.torsion_frames(*args, BUTANE)
    energies = []
    for i, (point, expected) in enumerate(zip(frames, records, strict=True), 1):
        for k in ("position", "target_deg", "actual_deg", "xyz_sha256"):
            assert point[k] == expected[k]
        assert expected["raw"]["input_sha256"] == sha256(point["input_json"].encode()).hexdigest()
        result = compute.verify_torsion_point(*args, BUTANE, i, archive(i))
        assert result["status"] == "success" and result["xtb_version"] == "0.8.0"
        assert result["energy_eh"] == expected["raw"]["energy_eh"]
        assert set(result) == {"status", "energy_eh", "xtb_version", "message"}
        energies.append(result["energy_eh"])
    assert len(set(energies)) == 12 and min(energies) == energies[0]
    assert (energies[6] - energies[0]) * 2625.49964 == pytest.approx(32.98122246, abs=1e-8)


@pytest.mark.parametrize(
    "key,value",
    [
        ("converged", False),
        ("energy_eh", float("inf")),
        ("method", "GFN1-xTB"),
        ("input_sha256", "1" * 64),
        ("atomic_charges_e", [0.1] * 14),
        ("gradient_eh_bohr", [[1.0, 0.0, 0.0]] * 14),
        ("orbital_occupations_e", [0.0] * 26),
        ("unexpected", False),
        ("energy_eh", -140.0),
        ("versions", {"tblite": "0.7.0", "numpy": "2", "python": "3"}),
    ],
)
def test_reject_inconsistent_result_even_after_replacing_result_marker(key, value):
    files = archive(1)
    raw = files["result.json"]
    altered = (json.dumps(json.loads(raw) | {key: value}, indent=2) + "\n").encode()
    files["output.log"] = files["output.log"].replace(
        sha256(raw).hexdigest().encode(), sha256(altered).hexdigest().encode()
    )
    files["result.json"] = altered
    with pytest.raises(ValueError):
        compute.verify_torsion_point(*source(), BUTANE, 1, files)


@pytest.mark.parametrize(
    "old,new",
    [
        (b"torsion_point=1", b"torsion_point=12"),
        (b"input_sha256", b"wrong_sha256"),
        (b"result_sha256", b"other"),
        (b"atoms=14", b"atoms=15"),
        (b"0.8.0", b"0.7.0"),
        (b"-13.66481389703 ", b"-13.96481389703 "),
        (b"2.5964310E-07", b"2.5964310E-01"),
        (b"-3.8351544E-12", b"-3.8351544E-01"),
        (b" 7     -13.", b" 5     -13."),
        (b"total:", b"not converged"),
        (b"cycle", b"failed"),
        (b"energy (Eh)", b"energy (kJ)"),
    ],
)
def test_reject_incomplete_or_inconsistent_transcript(old, new):
    files = archive(1)
    assert old in files["output.log"]
    files["output.log"] = files["output.log"].replace(old, new, 1)
    with pytest.raises(ValueError):
        compute.verify_torsion_point(*source(), BUTANE, 1, files)


def test_reject_crossed_files_and_sources():
    first, last = archive(1), archive(12)
    for files in [
        first | {"extra": b"extra"},
        {},
        last,
        first | {"output.log": last["output.log"]},
        first | {"result.json": last["result.json"]},
        first | {"output.log": b"x" * 262145},
    ]:
        with pytest.raises(ValueError):
            compute.verify_torsion_point(*source(), BUTANE, 1, files)
    with pytest.raises(ValueError):
        compute.verify_torsion_point(*source("gauche"), BUTANE, 1, first)


@pytest.mark.parametrize(
    "position,timeout",
    [(1, True), (1, None), (1, 61), (1, 1.0), (1, -1), (0, 60), (13, 60), (False, 60), ("2", 60)],
)
def test_budget_and_index_must_be_valid(monkeypatch, position, timeout):
    monkeypatch.setattr(_process, "executable", forbidden)
    with pytest.raises(ValueError):
        compute.run_torsion_point(*source(), BUTANE, position, timeout=timeout)


def test_no_engine_or_cancelled_before_start(monkeypatch):
    monkeypatch.delenv("MOLWEAVE_XTB_PYTHON", raising=False)
    monkeypatch.setattr(_process, "execute", forbidden)
    with pytest.raises(RuntimeError, match="MOLWEAVE_XTB_PYTHON"):
        compute.run_torsion_point(*source(), BUTANE, 1)
    with pytest.raises(RuntimeError, match="取消"):
        compute.run_torsion_point(*source(), BUTANE, 1, cancelled=lambda: True)
    with pytest.raises(RuntimeError, match="取消状态"):
        compute.run_torsion_point(*source(), BUTANE, 1, cancelled=lambda: None)


def test_cancel_running_point_terminates_child(monkeypatch):
    children = []
    popen = subprocess.Popen
    monkeypatch.setattr(_process, "executable", lambda engine: Path(sys.executable))

    def start(cmd, **kwargs):
        assert cmd[1:4] == ["-I", "-B", "-u"] and Path(cmd[4]).name == "_xtb_worker.py"
        assert kwargs["shell"] is False and kwargs["env"]["OMP_NUM_THREADS"] == "1"
        path = kwargs["cwd"]
        assert json.loads((path / "job.json").read_bytes())["torsion_position"] == 12
        proc = popen([sys.executable, "-I", "-B", "-c", "import time; time.sleep(20)"], **kwargs)
        children.append((proc, path))
        return proc

    monkeypatch.setattr(subprocess, "Popen", start)
    with pytest.raises(RuntimeError, match="取消"):
        compute.run_torsion_point(*source(), BUTANE, 12, cancelled=lambda: bool(children))
    ((proc, path),) = children
    assert proc.poll() not in (None, 0) and not path.exists()


@pytest.mark.parametrize(
    "fault", ["timeout", "late_cancel", "failed", "missing", "corrupt", "mismatch"]
)
def test_no_invalid_or_late_value(monkeypatch, fault):
    from types import SimpleNamespace

    touched = []

    def execute(engine, exe, work, deadline, *, cancelled):
        assert engine == "xtb" and not cancelled()
        touched.append(work)
        files = archive(12 if fault == "mismatch" else 1)
        if fault != "missing":
            (work / "done.json").write_bytes(b"{}" if fault == "corrupt" else files["result.json"])
        if fault == "timeout":
            monkeypatch.setattr(_torsion_point, "time", SimpleNamespace(monotonic=lambda: deadline + 1))
        return files["output.log"], b"/private/unused", "SCC 未收敛" if fault == "failed" else ""

    monkeypatch.setattr(_process, "executable", lambda _: Path(sys.executable))
    monkeypatch.setattr(_process, "execute", execute)
    with pytest.raises(RuntimeError) as exc:
        compute.run_torsion_point(
            *source(), BUTANE, 1, cancelled=lambda: fault == "late_cancel" and bool(touched)
        )
    assert "private" not in str(exc.value) and touched and not touched[0].exists()


def test_original_batch_still_capped_at_eight_frames():
    with pytest.raises(ValueError, match="2–8"):
        _xtb.frame_jobs({}, {}, {}, [""] * 9)


@pytest.mark.skipif(os.getenv("MOLWEAVE_TEST_XTB") != "1", reason="须单独授权真实 tblite 扭转点")
def test_live_all_points():
    args = source()
    for i in range(1, 13):
        files = compute.run_torsion_point(*args, BUTANE, i)
        assert files.keys() == {"result.json", "output.log"}
        result = compute.verify_torsion_point(*args, BUTANE, i, files)
        expected = json.loads(archive(i)["result.json"])
        assert result["energy_eh"] == pytest.approx(expected["energy_eh"], abs=1e-7)


@pytest.mark.skipif(os.getenv("MOLWEAVE_TEST_XTB") != "1", reason="须授权检查隔离的 tblite 扭转点输入")
@pytest.mark.parametrize(
    "edit",
    [
        {"torsion_position": 13},
        {"torsion_position": True},
        {"frame_index": 1},
        {"actual_deg": 121.0},
        {"target_deg": 180},
        {"batch_source": "distance"},
        {"threads": 4},
        {"charge": 1},
        {"batch_max_seconds": 360},
    ],
)
def test_isolated_worker_rejects_wrong_or_mixed_protocol(tmp_path, edit):
    import time

    point = compute.torsion_frames(*source(), BUTANE)[-1]
    job = json.loads(point["input_json"]) | edit
    (tmp_path / "job.json").write_text(json.dumps(job), encoding="utf-8")
    _, diag, failure = _process.execute(
        "xtb", _process.executable("xtb"), tmp_path, time.monotonic() + 10
    )
    assert failure and b"INVALID_XTB_JOB" in diag
    assert not (tmp_path / "done.json").exists()
