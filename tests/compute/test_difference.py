"""Rebuild water difference fields from actual archived AO matrices, without PySCF."""

import json
import os
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from molweave import chemistry, compute, visual
from molweave.compute import _difference as audit
from molweave.compute import _run, _water
from molweave.examples import EXAMPLES

ARCHIVE = Path(__file__).parent / "evidence" / "water-difference"
JOB = "s1-pyscf-job.json"
CUBE = "s1-pyscf-difference.cube"
RAW = "s1-pyscf-difference.json"
LOG = "s1-pyscf.out"
RESULT = "s1-pyscf-result.json"


def case(ident="hf-sto3g", size=2, interleave=False):
    p = deepcopy(next(e for e in EXAMPLES if e["name"] == "水二聚体"))
    (s,) = p["systems"]
    s["id"] = "s1"
    if size != 2:
        p["name"] = s["name"] = "水簇"
        p["direction"] = "水分子簇的多片段相互作用"
        rows = []
        for i in range(size):
            x, y, z = [(i >> j & 1) * 3 for j in range(3)]
            rows.append([f"O {x} {y} {z}", f"H {x + 0.9572} {y} {z}", f"H {x - 0.239} {y + 0.927} {z}"])
        if interleave:
            rows = zip(*rows, strict=True)
        coords = [site for row in rows for site in row]
        s["text"] = str(len(coords)) + "\nsynthetic water cluster\n" + "\n".join(coords) + "\n"
        s["fragments"] = [
            [i + 1, i + 1 + size, i + 1 + 2 * size] if interleave else [3 * i + 1, 3 * i + 2, 3 * i + 3]
            for i in range(size)
        ]
    p["structures"] = [visual.prepare_structure(s)]
    p["selected_plan_id"] = ident
    p["plans"] = chemistry.propose_plans(p)
    return p, next(plan for plan in p["plans"] if plan["id"] == ident)


def archive(ident="hf-sto3g", size=2):
    folder = ARCHIVE / f"{ident}-{size}"
    return {f.name: f.read_bytes().replace(b"\r\n", b"\n") for f in folder.iterdir() if f.is_file()}


def no_engine(*args, **kwargs):
    pytest.fail("offline replay must neither probe nor launch PySCF")


@pytest.mark.parametrize(
    "ident,size,limits,nodes",
    [
        (
            "hf-sto3g",
            2,
            [-0.01798804489065624, 0.03129916595323121],
            [-0.0018389842623799844, 0.0011906001480104607, -4.637155524928853e-05],
        ),
        (
            "pbe0-svp",
            2,
            [-0.06775688707106306, 0.030195572371330387],
            [-0.0004723560819448517, 0.0015951888467507559, 1.3831828860776923e-05],
        ),
        (
            "pbe0-svp",
            3,
            [-0.013904612533086816, 0.012368944644102401],
            [6.642736721816907e-05, 0.0006994822107432405, 1.3406024154358515e-06],
        ),
    ],
)
def test_archived_scf_and_independent_ao_expansion(monkeypatch, ident, size, limits, nodes):
    monkeypatch.setattr(_run, "executable", no_engine)
    p, plan = case(ident, size)
    files = archive(ident, size)
    job = json.loads(files[JOB])
    assert _run._open_jobs(p, plan, _run._structures(p, plan, "pyscf"))[0][2] == files[JOB]
    _water.validate_job(job)
    evidence = json.loads(files[RAW])
    r = json.loads(files[RESULT])
    assert r["input_sha256"] == evidence["input_sha256"] == sha256(files[JOB]).hexdigest()
    assert r["output_sha256"] == sha256(files[LOG]).hexdigest()
    digest = sha256(files[RAW]).hexdigest()
    assert r["density_difference"] == dict(evidence["grid"], evidence_sha256=digest)
    assert r["steps"] == evidence["calculation"]["steps"]
    assert len(r["steps"]) == 1 + 2 * size
    audit._transcript(job, evidence, files[LOG], digest)
    delta = audit._matrix(job, evidence)
    assert abs(r["density_difference"]["trace_delta"]) < 1e-10
    assert all(abs(row["trace_residual"]) < 1e-10 for row in evidence["matrices"])
    full = evidence["matrices"][0]
    n = delta.shape[0]
    s = audit._unpack(full["overlap"], n)
    assert np.max(abs(s - audit._overlap(job, evidence["shells"]))) < 1e-12
    rebuilt = audit._reconstruct(job, evidence["shells"], delta)
    assert [rebuilt.min(), rebuilt.max()] == pytest.approx(limits, abs=1e-12)
    assert [rebuilt[32, 32, 32], rebuilt[22, 37, 29], rebuilt[43, 47, 27]] == pytest.approx(
        nodes, abs=1e-12
    )


def reseal(files, evidence):
    """Fault injection only. Replace nested hashes so checks must inspect the actual data."""
    evidence["grid"]["cube_sha256"] = sha256(files[CUBE]).hexdigest()
    files[RAW] = _water.encode(evidence)
    digest = sha256(files[RAW]).hexdigest()
    files[LOG] = (
        files[LOG].rsplit(b"difference_evidence_sha256=", 1)[0]
        + b"difference_evidence_sha256="
        + digest.encode()
        + b"\n"
    )
    r = json.loads(files[RESULT])
    r.update(
        output_sha256=sha256(files[LOG]).hexdigest(),
        cube_fields=evidence["calculation"]["cube_fields"],
        density_difference=dict(evidence["grid"], evidence_sha256=digest),
    )
    files[RESULT] = _run._json(r)


@pytest.fixture(scope="module")
def replay():
    # An in-memory test of file validation, with no stored synthetic result.
    # Reconstruct the physical field from recorded matrices and omit optional
    # 49³ previews. The opt-in tests below exercise unmodified live artifacts.
    files = archive()
    job = json.loads(files[JOB])
    evidence = json.loads(files[RAW])
    evidence["preview_sha256"] = {}
    evidence["calculation"]["cube_fields"] = {}
    field = audit._reconstruct(job, evidence["shells"], audit._matrix(job, evidence))
    rows = field.reshape(-1, 65)
    body = "\n".join(
        " ".join(f"{x:.16E}" for x in row[i : i + 6]) for row in rows for i in range(0, 65, 6)
    )
    files[CUBE] = _water.header(job, evidence["input_sha256"]) + (body + "\n").encode()
    reseal(files, evidence)
    return files


def test_verify_all_nodes_without_engine(monkeypatch, replay):
    monkeypatch.setattr(_run, "executable", no_engine)
    p, plan = case()
    before = deepcopy((p, plan))
    field = compute.verify_density_difference(p, plan, system_id="s1", files=replay)
    assert before == (p, plan)
    assert field["values"].shape == (65,) * 3 and field["values"].dtype == np.float64
    assert field["values"][22, 37, 29] == pytest.approx(0.0011906001480104607, abs=1e-12)
    xyz = np.array([a[1] for a in json.loads(replay[JOB])["atoms"]]) / field["bohr_angstrom"]
    assert field["origin_bohr"] == pytest.approx(xyz.min(axis=0) - 3)
    assert np.array(field["origin_bohr"]) + 64 * np.array(field["step_bohr"]) == pytest.approx(
        xyz.max(axis=0) + 3
    )


@pytest.mark.parametrize("key", [RAW, CUBE, LOG, JOB, RESULT])
def test_no_partial_or_truncated_evidence(replay, key):
    for edit in (None, replay[key][:-1]):
        files = replay.copy()
        if edit is None:
            files.pop(key)
        else:
            files[key] = edit
        with pytest.raises(ValueError, match="差分电子密度"):
            compute.verify_density_difference(*case(), system_id="s1", files=files)


@pytest.mark.parametrize(
    "fault",
    [
        "charge",
        "spin",
        "trace",
        "residual",
        "dm",
        "overlap",
        "nan",
        "shell",
        "own_basis",
        "wrong_active",
        "energy",
        "converged",
        "step_order",
        "iteration",
        "units",
        "shape",
        "trace_delta",
        "grid_direction",
        "grid_position",
        "negative_count",
        "wrong_value",
        "nonfinite",
        "old_preview",
        "origin",
        "plan",
        "foreign_log",
        "foreign_file",
        "source",
        "state",
        "result",
        "reference",
        "extra_density",
        "stale_job",
    ],
)
def test_corruption_even_with_new_checksums(replay, fault):
    files = replay.copy()
    job = json.loads(files[JOB])
    d = json.loads(files[RAW])
    rows = d["matrices"]
    steps = d["calculation"]["steps"]
    p, plan = case()
    if fault == "charge":
        rows[2]["charge"] = 1
    elif fault == "spin":
        rows[2]["spin"] = False
    elif fault == "trace":
        rows[0]["trace_ds"] += 0.1
    elif fault == "residual":
        rows[-1]["trace_residual"] = 1e-4
    elif fault in ("dm", "nan", "overlap"):
        key = "overlap" if fault == "overlap" else "density"
        matrix = audit._unpack(rows[0][key], 14).copy()
        matrix[0, 1] = matrix[1, 0] = np.nan if fault == "nan" else 0.456
        rows[0][key] = _water.pack(matrix)
    elif fault == "shell":
        d["shells"]["O"][0][1][0] += 1
    elif fault == "own_basis":
        rows[2]["density"] = rows[1]["density"]
    elif fault == "wrong_active":
        steps[-1]["active"] = [1, 2, 3]
    elif fault == "energy":
        steps[2]["energy_eh"] += 1
    elif fault == "converged":
        steps[2]["converged"] = False
    elif fault == "step_order":
        rows[4], rows[2] = rows[2], rows[4]
    elif fault == "iteration":
        rows[2]["history_eh"][1] += 0.1
    elif fault == "units":
        d["grid"]["unit"] = "e/angstrom^3"
    elif fault == "shape":
        d["grid"]["grid"] = 49
    elif fault == "trace_delta":
        d["grid"]["trace_delta"] = 1.0
    elif fault == "origin":
        d["grid"]["origin_bohr"][0] += 0.0001
    elif fault == "grid_direction":
        files[CUBE] = files[CUBE].replace(b"0.09375", b"-0.09375", 1)
    elif fault == "grid_position":
        files[CUBE] = files[CUBE].replace(b"-3.451644", b"-3.251644", 1)
    elif fault == "negative_count":
        files[CUBE] = files[CUBE].replace(b"   65 ", b"  -65 ", 1)
    elif fault in ("wrong_value", "nonfinite"):
        start = len(_water.header(job, d["input_sha256"]))
        stop = files[CUBE].index(b" ", start)
        files[CUBE] = (
            files[CUBE][:start] + (b"1.0" if fault == "wrong_value" else b"NaN") + files[CUBE][stop:]
        )
    elif fault == "old_preview":
        files["s1-pyscf-density.cube"] = b"unrelated"
    elif fault == "plan":
        plan["basis"] = "def2-SVP"
    elif fault == "foreign_log":
        files[LOG] = archive("pbe0-svp")[LOG]
    elif fault == "foreign_file":
        files["s2-pyscf.out"] = files[LOG]
    elif fault == "source":
        p["systems"][0]["text"] += "\n"
    elif fault == "state":
        p["systems"][0]["charge"] = p["structures"][0]["charge"] = 1
    elif fault == "result":
        r = json.loads(files[RESULT])
        r["energy_eh"] = 0.0
        files[RESULT] = _run._json(r)
    elif fault == "reference":
        steps[2]["ghost_basis"] = False
    elif fault == "extra_density":
        d["density"] = rows[0]["density"]
    elif fault == "stale_job":
        files[JOB] = archive("pbe0-svp")[JOB]
    reseal(files, d)
    with pytest.raises(ValueError, match="差分电子密度"):
        compute.verify_density_difference(p, plan, system_id="s1", files=files)


@pytest.mark.parametrize("count", [2, 3, 4, 5, 6, 7, 8])
def test_pbe0_fragment_limits(count):
    p, plan = case("pbe0-svp", count, interleave=True)
    payload = _run._open_jobs(p, plan, _run._structures(p, plan, "pyscf"))[0][2]
    job = json.loads(payload)
    _water.validate_job(job)
    assert job["fragments"] == p["systems"][0]["fragments"] and len(job["fragments"]) == count
    assert job["grid_level"] == 3 and job["density_difference"]["grid"] == 65
    if count > 2:
        del job["grid_level"]
        with pytest.raises(ValueError):
            _water.validate_job(job | {"method": "HF", "basis": "STO-3G"})


@pytest.mark.parametrize(
    "edit",
    [
        {"charge": False},
        {"multiplicity": 3},
        {"cube_grid": 65},
        {"conv_tol": 1e-8},
        {"max_cycle": 81},
        {"fragments": [[1, 2, 3], [1, 5, 6]]},
        {"fragments": [[1, 4, 6], [2, 3, 5]]},
        {"unit": "Bohr"},
        {"density_difference": {"grid": 81}},
        {"solvent": "water"},
        {"basis": "6-31G"},
    ],
)
def test_reject_incompatible_jobs(edit):
    job = json.loads(archive()[JOB])
    with pytest.raises((ValueError, KeyError)):
        _water.validate_job(job | edit)


@pytest.mark.parametrize("fault", ["late", "scf", "missing", "corrupt", "unrelated", "malformed"])
def test_failure_discards_field_and_values(tmp_path, monkeypatch, replay, fault):
    def execute(engine, exe, work, deadline):
        assert engine == "pyscf" and (work / "job.json").read_bytes() == replay[JOB]
        evidence = json.loads(replay[RAW])
        data = evidence["calculation"]
        data["density_difference"] = json.loads(replay[RESULT])["density_difference"]
        if fault == "unrelated":
            data["steps"][0]["energy_eh"] += 0.1
        (work / "done.json").write_bytes(_run._json(data))
        if fault != "missing":
            (work / "difference.cube").write_bytes(replay[CUBE] if fault != "corrupt" else b"broken")
        (work / "difference.json").write_bytes(replay[RAW] if fault != "malformed" else b"{")
        if fault == "late":
            monkeypatch.setattr(_run, "time", SimpleNamespace(monotonic=lambda: deadline + 1))
        return replay[LOG], b"diagnostic", "SCF 未收敛" if fault == "scf" else ""

    monkeypatch.setattr(_run, "executable", lambda _: None)
    monkeypatch.setattr(_run, "execute", execute)
    data = compute.run_calculation(*case(), tmp_path, engine="pyscf", inputs=[])
    (r,) = data["results"]
    assert r["status"] == "failed" and not r["values"] and "energy_eh" not in r
    assert "density_difference" not in r and not list(tmp_path.glob("*-difference.*"))
    assert (tmp_path / LOG).read_bytes() == replay[LOG] and data["warnings"]


@pytest.mark.parametrize("fault", ["source", "groups", "periodic", "budget", "medium"])
def test_invalid_water_project_stops_before_engine(monkeypatch, tmp_path, fault):
    monkeypatch.setattr(_run, "executable", no_engine)
    p, plan = case()
    if fault == "source":
        p["systems"][0]["text"] += "\n"
    if fault == "groups":
        p["systems"][0]["fragments"][0][0] = True
    if fault == "periodic":
        p["structures"][0]["pbc"] = [True, False, False]
    if fault == "medium":
        p["systems"][0]["solvent_model"] = "PCM"
    with pytest.raises(ValueError):
        compute.run_calculation(
            p, plan, tmp_path, engine="pyscf", inputs=[], timeout=301 if fault == "budget" else 300
        )
    assert not list(tmp_path.iterdir())


@pytest.mark.skipif(os.getenv("MOLWEAVE_TEST_PYSCF") != "1", reason="需明确授权独立 PySCF 水簇实算")
@pytest.mark.parametrize(
    "method,count,interleave",
    [
        ("hf-sto3g", 2, False),
        ("pbe0-svp", 2, False),
        ("pbe0-svp", 3, False),
        ("pbe0-svp", 3, True),
        ("pbe0-svp", 8, False),
    ],
)
def test_live_pipeline(tmp_path, method, count, interleave):
    if count > 3 and os.getenv("MOLWEAVE_TEST_PYSCF_LARGE") != "1":
        pytest.skip("八水另需授权最多 300 秒计算")
    p, plan = case(method, count, interleave)
    data = compute.run_calculation(p, plan, tmp_path, engine="pyscf", inputs=[])
    (r,) = data["results"]
    assert r["status"] == "success" and not data["warnings"]
    assert len(r["steps"]) == 2 * count + 1
    assert r["cube_fields"].keys() == {"density", "homo"}
    assert {f["quantity"] for f in data["files"] if f["kind"] == "cube"} == {
        "difference",
        "density",
        "orbital",
    }
    files = {f["path"]: (tmp_path / f["path"]).read_bytes() for f in data["files"]}
    assert all(f["sha256"] == sha256(files[f["path"]]).hexdigest() for f in data["files"])
    field = compute.verify_density_difference(p, plan, system_id="s1", files=files)
    assert field["values"].min() < 0 < field["values"].max()
    assert abs(r["density_difference"]["trace_delta"]) < 1e-7
    if count <= 3:
        reference = json.loads(archive(method, count)[RAW])
        job = json.loads(archive(method, count)[JOB])
        expected = audit._reconstruct(job, reference["shells"], audit._matrix(job, reference))
        assert np.allclose(field["values"], expected, rtol=1e-5, atol=1e-7)
    files[CUBE] = files[CUBE][:-128]
    with pytest.raises(ValueError):
        compute.verify_density_difference(p, plan, system_id="s1", files=files)


@pytest.mark.parametrize(
    "folder",
    [
        "water-difference/hf-sto3g-2",
        "water-difference/pbe0-svp-2",
        "water-difference/pbe0-svp-3",
        "li-cp-pbe0-svp",
    ],
)
def test_direct_samples_against_independent_pyscf_reference(monkeypatch, folder):
    """Frozen reference data comes from separate per-state eval_rho calls in line_reference.py."""
    monkeypatch.setattr(_run, "executable", no_engine)
    ref = json.loads((ARCHIVE.parent / "line-reference.json").read_bytes())[folder]
    source = ARCHIVE.parent / folder
    job = json.loads((source / JOB).read_bytes())
    raw = (source / RAW).read_bytes().replace(b"\r\n", b"\n")
    assert ref["evidence_sha256"] == sha256(raw).hexdigest()
    evidence = json.loads(raw)
    delta = audit._matrix(job, evidence)
    before = delta.copy()
    assert ref["lines"]
    for line in ref["lines"]:
        pair = tuple(line["pair"])
        values = audit._line_values(job, evidence["shells"], delta, pair)
        backwards = audit._line_values(job, evidence["shells"], delta, pair[::-1])
        assert values.shape == (201,) and values.dtype == np.float64
        assert np.isfinite(values).all()
        assert np.allclose(values, line["values"], rtol=0, atol=1e-11)
        assert np.allclose(values, backwards[::-1], rtol=0, atol=1e-12)
    assert np.array_equal(before, delta)


def test_direct_line_and_nearest_voxel_are_distinct(monkeypatch, replay):
    monkeypatch.setattr(_run, "executable", no_engine)
    p, plan = case()
    before = deepcopy((p, plan, replay))
    base = compute.verify_density_difference(p, plan, system_id="s1", files=replay)
    assert base.keys() == {"values", "origin_bohr", "step_bohr", "bohr_angstrom"}
    # Even a valid-looking request must fully verify the field, just once per line.
    calls = []
    original = audit._matrix

    def record(*args):
        calls.append(1)
        return original(*args)

    monkeypatch.setattr(audit, "_matrix", record)
    field = compute.verify_density_difference(p, plan, system_id="s1", files=replay, line=(2, 4))
    assert len(calls) == 1
    values = field.pop("line_values")
    assert field.keys() == base.keys() and all(np.array_equal(base[k], field[k]) for k in base)
    assert (p, plan, replay) == before
    assert values.shape == (201,) and values.dtype == np.float64
    # Input positions are in Å. The contact midpoint does not sit on a CUBE voxel.
    xyz = np.array([(0.9572 + 2.9) / 2, 0, 0])
    step = np.array(base["step_bohr"]) * base["bohr_angstrom"]
    origin = np.array(base["origin_bohr"]) * base["bohr_angstrom"]
    index = np.floor((xyz - origin) / step + 0.5).astype(int)
    assert np.linalg.norm(origin + index * step - xyz) == pytest.approx(0.02046379935346, abs=1e-12)
    assert base["values"][tuple(index)] == pytest.approx(-0.000996323589537413, abs=1e-12)
    assert values[[0, 100, 200]] == pytest.approx(
        [-0.01631979263794303, -0.0010273651182008542, -0.01460602015350787], abs=1e-11
    )
    rev = compute.verify_density_difference(p, plan, system_id="s1", files=replay, line=(4, 2))
    assert np.allclose(rev["line_values"][::-1], values, atol=1e-12, rtol=0)
    # A same-fragment pair is a valid coordinate selection as well.
    own = compute.verify_density_difference(p, plan, system_id="s1", files=replay, line=(1, 2))
    assert own["line_values"][-1] == pytest.approx(values[0], abs=1e-13)


@pytest.mark.parametrize(
    "line",
    [
        (),
        (1,),
        (2, 4, 5),
        (1, 1),
        (0, 4),
        (2, -1),
        (7, 4),
        (1, 10**100),
        (True, 4),
        (2, False),
        (2.0, 4),
        ("2", 4),
        (2, np.int64(4)),
        (None, 4),
        (2, {}),
        [2, 4],
        {"a": 2, "b": 4},
        "24",
        24,
    ],
)
def test_direct_line_requires_two_distinct_one_based_integers(monkeypatch, replay, line):
    monkeypatch.setattr(_run, "executable", no_engine)
    monkeypatch.setattr(
        audit, "_matrix", lambda *_: pytest.fail("Invalid atom pair reached matrix evaluation")
    )
    with pytest.raises(ValueError):
        compute.verify_density_difference(*case(), system_id="s1", files=replay, line=line)


@pytest.mark.parametrize("fault", ["matrix", "cube", "job", "result", "log", "foreign", "input"])
def test_direct_line_does_not_bypass_evidence_checks(monkeypatch, replay, fault):
    monkeypatch.setattr(_run, "executable", no_engine)
    p, plan = case()
    files = replay.copy()
    data = json.loads(files[RAW])
    if fault == "matrix":
        data["matrices"][2]["density"] = data["matrices"][0]["density"]
        reseal(files, data)
    if fault == "cube":
        # Change a distant grid point outside the sampled line, then refresh the digests.
        header = _water.header(json.loads(files[JOB]), data["input_sha256"])
        files[CUBE] = header + b"1.0 " + files[CUBE][len(header) :].split(b" ", 1)[1]
        reseal(files, data)
    if fault == "job":
        files[JOB] = archive("pbe0-svp")[JOB]
    if fault == "result":
        result = json.loads(files[RESULT])
        result["interaction_cp_kj_mol"] += 1
        files[RESULT] = _run._json(result)
    if fault == "log":
        files[LOG] = archive("pbe0-svp")[LOG]
    if fault == "foreign":
        files["other-matrix.json"] = files[RAW]
    if fault == "input":
        p["systems"][0]["text"] += "\n"
    with pytest.raises(ValueError):
        compute.verify_density_difference(p, plan, system_id="s1", files=files, line=(2, 4))
