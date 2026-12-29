"""Reconstruct real gradients offline and opt in to local high-precision tblite checks."""

import copy
import json
import math
import os
import sys
from hashlib import sha256
from pathlib import Path

import numpy as np
import pytest

from molweave import chemistry, compute, ensemble, visual
from molweave.compute import _freq_worker, _frequencies, _harmonic, _infrared, _xtb
from molweave.examples import EXAMPLES

LIVE = pytest.mark.skipif(
    os.getenv("MOLWEAVE_TEST_XTB") != "1", reason="需明确授权独立 tblite 谐振核验"
)
ARCHIVE = Path(__file__).parent / "evidence" / "xtb-frequencies"
STEM = "s1-xtb-frequencies"


def recorded(name):
    return (ARCHIVE / name).read_bytes().replace(b"\r\n", b"\n")


def sample(name="co2"):
    if name == "hydrate":
        p = chemistry.xtb_relax_example()
    elif name == "glyme":
        p = copy.deepcopy(next(e for e in EXAMPLES if e["name"] == "二甘醇二甲醚与锂离子"))
    else:
        p = chemistry.xtb_frequency_example()
    s = p["systems"][0]
    s.update(id="s1")
    if name in ("permuted", "water", "h2"):
        s["text"] = {
            "permuted": "3\nlinear\nC 2 3 -1\nO 2 3 -2.2\nO 2 3 0.2\n",
            "water": "3\nwater\nO 0 0 0\nH .96 0 0\nH -.24 .935 0\n",
            "h2": "2\nhydrogen\nH .76 0 0\nH 0 0 0\n",
        }[name]
        s["name"] = p["name"] = name
        p["direction"] = "GFN2-xTB 几何松弛与局部曲率"
    p.update(version="0.4.0", selected_plan_id="xtb-gfn2", structures=[visual.prepare_structure(s)])
    p["plans"] = chemistry.propose_plans(p)
    return p, chemistry.frequency_xtb_plan(p)


def run(p, plan, out, xyz, **options):
    orig = copy.deepcopy((p, plan))
    info = compute.run_xtb_frequencies(
        p, plan, out, xyz=xyz, max_evaluations=12 * len(p["structures"][0]["atoms"]) + 1, **options
    )
    assert orig == (p, plan)
    [raw] = info["results"]
    assert raw["engine"] == "xtb-frequencies" and raw["system_id"] == "s1"
    assert raw["geometry_sha256"] == sha256(xyz.encode()).hexdigest()
    assert raw["input_sha256"] == sha256((out / (STEM + "-job.json")).read_bytes()).hexdigest()
    for item in info["files"]:
        assert item["sha256"] == sha256((out / item["path"]).read_bytes()).hexdigest()
    log = out / (STEM + ".out")
    assert raw["output_sha256"] == (sha256(log.read_bytes()).hexdigest() if log.exists() else None)
    hessian = out / (STEM + "-hessian.json")
    if raw["status"] == "success":
        assert raw["termination"] == "completed" and raw["electronic_converged"] is True
        assert raw["hessian_sha256"] == sha256(hessian.read_bytes()).hexdigest()
        assert raw["evaluations"] == raw["max_evaluations"] == 12 * raw["atom_count"] + 1
        assert raw["max_force_eh_bohr"] <= 0.0005
        assert len(raw["modes"]) == 3 * raw["atom_count"] - raw["rigid_modes"]
    else:
        assert raw["modes"] == [] and not hessian.exists() and raw["warnings"]
    return raw


def offline(tmp_path, monkeypatch, log=None, failure=""):
    def replay(engine, exe, work, deadline):
        assert engine == "xtb-frequencies" and work != tmp_path
        assert (work / "job.json").read_bytes() == recorded(STEM + "-job.json")
        return (recorded(STEM + ".out") if log is None else log), b"", failure

    monkeypatch.setenv("MOLWEAVE_XTB_PYTHON", sys.executable)
    # Replay the original gradient-only producer with its original input digest.
    monkeypatch.setattr(_frequencies, "_current_job", _frequencies._job)
    monkeypatch.setattr(_frequencies, "execute", replay)
    return run(*sample(), tmp_path, recorded("geometry.xyz").decode())


def check_directions(r, xyz):
    m = np.array(r["masses_amu"])
    x = np.array([list(map(float, row.split()[1:])) for row in xyz.splitlines()[2:]])
    x -= np.average(x, axis=0, weights=m)
    directions = np.array([mode["displacements"] for mode in r["modes"]])
    np.testing.assert_allclose(np.linalg.norm(directions, axis=2).max(axis=1), 1, atol=1e-12)
    np.testing.assert_allclose((m[:, None] * directions).sum(axis=1), 0, atol=1e-8)
    np.testing.assert_allclose((m[:, None] * np.cross(x, directions)).sum(axis=1), 0, atol=1e-8)
    vec = (np.sqrt(m)[:, None] * directions).reshape(len(directions), -1)
    vec /= np.linalg.norm(vec, axis=1)[:, None]
    np.testing.assert_allclose(vec @ vec.T, np.eye(len(vec)), atol=1e-10)
    for i, mode in enumerate(r["modes"], 1):
        f, g = mode["frequency_cm1"], mode["check_frequency_cm1"]
        assert mode["index"] == i and mode["delta_cm1"] == abs(f - g)
        assert mode["uncertain"] is (
            min(abs(f), abs(g)) < 100 or f * g <= 0 or abs(f - g) > max(5.0, 0.01 * abs(f))
        )


def test_co2_gradient_archive_rebuild(tmp_path, monkeypatch):
    r = offline(tmp_path, monkeypatch)
    assert r["status"] == "success" and r["linear"] and r["rigid_modes"] == 5
    assert r["masses_amu"] == [15.999, 12.011, 15.999]
    assert [m["frequency_cm1"] for m in r["modes"]] == pytest.approx(
        [601.1028, 601.1028, 1424.1539, 2592.0301], abs=0.0002
    )
    assert [m["check_frequency_cm1"] for m in r["modes"]] == pytest.approx(
        [601.229, 601.229, 1424.5195, 2592.7142], abs=0.0002
    )
    check_directions(r, recorded("geometry.xyz").decode())
    evidence = json.loads((tmp_path / (STEM + "-hessian.json")).read_bytes())
    assert (
        evidence["input_sha256"] == r["input_sha256"]
        and evidence["output_sha256"] == r["output_sha256"]
    )
    gradients = [
        row["gradient_eh_bohr"]
        for row in map(json.loads, recorded(STEM + ".out").splitlines())
        if row["event"] == "gradient"
    ]
    for i, block in enumerate(evidence["stencils"]):
        h = np.array(block["raw_hessian_eh_bohr2"])
        assert block["step_angstrom"] == [0.005, 0.01][i]
        for j in range(9):
            k = 1 + 18 * i + 2 * j
            column = (
                (np.array(gradients[k]) - gradients[k + 1]).flatten()
                * 0.529177210544
                / (2 * block["step_angstrom"])
            )
            np.testing.assert_allclose(h[:, j], column, atol=1e-14)
        np.testing.assert_allclose(block["symmetric_hessian_eh_bohr2"], (h + h.T) / 2)
        assert block["skew_relative_frobenius"] == pytest.approx(
            np.linalg.norm(h - h.T) / np.linalg.norm(h)
        )
        assert block["skew_max_eh_bohr2"] == pytest.approx(np.max(abs(h - h.T)))
        modes = np.array(block["mass_normalized_cartesian_modes"])
        np.testing.assert_allclose(
            (modes**2 * np.array(r["masses_amu"])[:, None]).sum(axis=(1, 2)), 1, atol=1e-12
        )


@pytest.mark.parametrize(
    "case",
    [
        "hash",
        "wrong_version",
        "missing_displacement",
        "mislabeled_step",
        "wrong_index",
        "reordered",
        "wrong_position",
        "missing_end",
        "false_success",
        "partial_scc",
        "nonfinite",
        "charge_loss",
        "occupations",
        "bad_shape",
        "bool",
        "asymmetry",
        "empty_curvature",
        "wrong_budget",
        "extra",
        "truncation",
        "timeout",
    ],
)
def test_bad_gradient_records_cannot_produce_modes(case, tmp_path, monkeypatch):
    rows = list(map(json.loads, recorded(STEM + ".out").splitlines()))
    failure = ""
    if case == "hash":
        rows[0]["input_sha256"] = "0" * 64
    elif case == "wrong_version":
        rows[0]["versions"]["tblite"] = "0.7.0"
    elif case == "missing_displacement":
        del rows[5:7]
    elif case == "mislabeled_step":
        rows[3]["offset_angstrom"] = -0.005
    elif case == "wrong_index":
        rows[3]["coordinate"] = 2
    elif case == "reordered":
        rows[4], rows[6] = rows[6], rows[4]
    elif case == "wrong_position":
        rows[4]["positions_angstrom"][1][0] += 0.002
    elif case == "missing_end":
        rows.pop()
    elif case == "false_success":
        rows[4]["converged"] = False
    elif case == "partial_scc":
        rows = rows[:4] + [{"event": "end", "reason": "scc", "evaluations": 2}]
    elif case == "nonfinite":
        rows[6]["energy_eh"] = math.nan
    elif case == "charge_loss":
        rows[4]["atomic_charges_e"][1] += 1
    elif case == "occupations":
        rows[4]["orbital_occupations_e"][0] = -1
    elif case == "bad_shape":
        rows[6]["gradient_eh_bohr"][1].pop()
    elif case == "bool":
        rows[2]["evaluation"] = True
    elif case == "asymmetry":
        rows[6]["gradient_eh_bohr"][1][2] += 0.1
    elif case == "empty_curvature":
        for row in rows[2:-1:2]:
            row["gradient_eh_bohr"] = rows[2]["gradient_eh_bohr"]
    elif case == "wrong_budget":
        rows[-1]["evaluations"] = 1
    elif case == "extra":
        rows.append(rows[-1])
    elif case == "truncation":
        rows = rows[:42]
    elif case == "timeout":
        failure = "任务运行超时，已中止。"
    r = offline(tmp_path, monkeypatch, b"\n".join(json.dumps(row).encode() for row in rows), failure)
    assert r["status"] == "failed"
    if case == "partial_scc":
        assert r["termination"] == "electronic_failure" and r["evaluations"] == 2
    elif case == "timeout":
        assert r["termination"] == "timeout"
    elif case in ("asymmetry", "empty_curvature"):
        assert r["stop_reason"] == "numerical"
    else:
        assert r["stop_reason"] == "invalid_output"


@pytest.mark.parametrize(
    "case",
    [
        "charge",
        "spin",
        "order",
        "collision",
        "displaced_collision",
        "near_linear",
        "nonfinite",
        "path",
        "periodic",
        "solvent",
        "unselected",
        "stale",
        "method",
        "budget",
        "boolean",
        "timeout",
        "over_size",
    ],
)
def test_refuse_before_process(case, tmp_path, monkeypatch):
    p, plan = sample()
    rows = recorded("geometry.xyz").decode().splitlines()
    args = {"max_evaluations": 37}
    if case == "charge":
        rows[1] = rows[1].replace("charge=0", "charge=1")
    elif case == "spin":
        p["systems"][0]["multiplicity"] = 3
    elif case == "order":
        rows[2], rows[3] = rows[3], rows[2]
    elif case == "collision":
        rows[3] = "C -1.1 0 0"
    elif case == "displaced_collision":
        rows[3] = "C -0.64 0.0 0.0"
    elif case == "near_linear":
        rows[3] = "C 0.0 0.0001 0.0"
    elif case == "nonfinite":
        rows[3] = "C nan 0.0 0.0"
    elif case == "periodic":
        p["structures"][0]["pbc"] = [True, False, False]
    elif case == "solvent":
        p["solvent"] = "水"
    elif case == "unselected":
        p["selected_plan_id"] = None
    elif case == "stale":
        p["structures"][0]["atoms"][0]["x"] += 0.3
    elif case == "method":
        plan["method"] = "GFN1-xTB"
    elif case == "budget":
        args["max_evaluations"] = 19
    elif case == "boolean":
        args["timeout"] = True
    elif case == "timeout":
        args["timeout"] = 601
    elif case == "over_size":
        p["structures"][0]["atoms"] *= 11
        args["max_evaluations"] = 397
    xyz = Path("external.xyz") if case == "path" else "\n".join(rows) + "\n"
    monkeypatch.setattr(
        _frequencies, "executable", lambda *_: pytest.fail("invalid job reached worker")
    )
    with pytest.raises(ValueError):
        compute.run_xtb_frequencies(p, plan, tmp_path, xyz=xyz, **args)
    assert not list(tmp_path.iterdir())


def test_unavailable_engine_saves_job_only(tmp_path, monkeypatch):
    monkeypatch.delenv("MOLWEAVE_XTB_PYTHON", raising=False)
    r = run(*sample(), tmp_path, recorded("geometry.xyz").decode())
    assert r["status"] == "failed" and r["evaluations"] == 0 and not r["electronic_converged"]
    expected = dict(json.loads(recorded(STEM + "-job.json")), dipole_source="tblite-result-dipole-v1")
    assert (tmp_path / (STEM + "-job.json")).read_bytes() == _frequencies._run._json(expected)


def test_mass_coverage_and_analytic_diatomic_oscillator():
    assert set(compute.XTB_MASSES_AMU) == set(_xtb.VALENCE)
    assert compute.XTB_MASSES_AMU["Li"] == 6.94
    with pytest.raises(TypeError):
        compute.XTB_MASSES_AMU["H"] = 2
    # Controlled unit fixture, not a calculation. A single x-axis spring gives k/mu.
    masses = np.array([1.008, 35.45])
    q, info = _harmonic.space([[3, 4, 7], [4.2, 4, 7]], masses)
    assert info["linear"] and q.shape == (6, 1)
    stiffness = np.zeros((6, 6))
    stiffness[0, 0] = stiffness[3, 3] = 0.5
    stiffness[0, 3] = stiffness[3, 0] = -0.5
    vec, b = _harmonic._diagonalize(stiffness, q, masses, 0.005)
    mu = masses.prod() / masses.sum()
    assert b["frequencies_cm1"] == pytest.approx([5140.48714361 * math.sqrt(0.5 / mu)])
    assert vec[0, 0, 0] / vec[0, 1, 0] == pytest.approx(-masses[1] / masses[0])
    assert b["reduced_masses_amu"] == pytest.approx(
        [np.dot(masses, vec[0, :, 0] ** 2) / np.sum(vec[0] ** 2)]
    )
    assert len(list(_freq_worker.stencil(32))) == 385


def test_signed_near_zero_modes_are_not_deleted_with_rotations():
    m = np.ones(3)
    q, _ = _harmonic.space([[0, 0, 0], [0, 1, 0], [1, 0, 0]], m)
    h = q @ np.diag([-4e-6, 0, 1]) @ q.T
    _, block = _harmonic._diagonalize(h, q, m, 0.005)
    a, b, c = block["frequencies_cm1"]
    assert a == pytest.approx(-10.2809742872) and abs(b) < 0.001 and c == pytest.approx(5140.48714361)
    assert _harmonic.uncertain(a, a) and _harmonic.uncertain(0, 0)
    assert _harmonic.uncertain(100, -100) and _harmonic.uncertain(1000, 1011)
    assert not _harmonic.uncertain(100, 105) and not _harmonic.uncertain(1000, 1010)


@LIVE
@pytest.mark.parametrize(
    "name,n_modes",
    [("h2", 1), ("water", 3), ("co2", 4), ("permuted", 4), ("hydrate", 33), ("glyme", 66)],
)
def test_live_relaxation_to_harmonics(tmp_path, name, n_modes):
    p, plan = sample(name)
    xyz = ensemble.prepare_relaxation(p, source="structure")["xyz"]
    relaxed = tmp_path / "relax"
    out = tmp_path / "freq"
    relaxed.mkdir()
    out.mkdir()
    [r] = compute.run_xtb_relaxation(p, chemistry.relax_xtb_plan(p), relaxed, xyz=xyz)["results"]
    assert r["status"] == "success"
    center = r["trajectory"][-1]["xyz"]
    result = run(p, plan, out, center)
    assert result["status"] == "success" and len(result["modes"]) == n_modes
    assert result["linear"] is (name in ("co2", "permuted", "h2"))
    assert result["energy_eh"] == pytest.approx(r["trajectory"][-1]["energy_eh"], abs=1e-6)
    check_directions(result, center)
    if name in ("co2", "permuted"):
        assert [row["frequency_cm1"] for row in result["modes"]] == pytest.approx(
            [601.1028, 601.1028, 1424.1539, 2592.0301], abs=0.2
        )
    lines = list(map(json.loads, (out / (STEM + ".out")).read_bytes().splitlines()))
    assert sum(r["event"] == "gradient" for r in lines) == 12 * result["atom_count"] + 1
    assert result["infrared"] is True
    proof = json.loads((out / (STEM + "-hessian.json")).read_bytes())
    assert proof["dipoles_e_bohr"] == [r["dipole_e_bohr"] for r in lines if r["event"] == "gradient"]
    view = _infrared.analyze(proof)
    for s in view["stencils"]:
        assert len(s["modes"]) == n_modes
        if name == "h2":
            assert s["max_strength_e2_u"] is None and s["groups"][0]["relative"] is None
        elif name in ("co2", "permuted"):
            assert s["groups"][0]["mode_indices"] == [1, 2]
            assert s["groups"][1]["relative"] is None and s["groups"][2]["relative"] == 100
        elif name == "water":
            assert s["max_strength_e2_u"] > 0 and len(s["groups"]) == 3


@LIVE
@pytest.mark.parametrize("case", ["scc", "force"])
def test_live_stop_after_one_evaluation(tmp_path, monkeypatch, case):
    p, plan = sample()
    xyz = ensemble.prepare_relaxation(p, source="structure")["xyz"]
    if case == "scc":
        build = _frequencies._job

        def one_cycle(*args):
            return dict(build(*args), max_iter=1)

        monkeypatch.setattr(_frequencies, "_job", one_cycle)
        xyz = recorded("geometry.xyz").decode()
    r = run(p, plan, tmp_path, xyz)
    assert r["status"] == "failed" and r["evaluations"] == 1
    assert "infrared" not in r
    if case == "scc":
        assert r["termination"] == "electronic_failure" and not r["electronic_converged"]
    else:
        assert r["termination"] == "force_limit" and r["max_force_eh_bohr"] > 0.0005


@pytest.mark.parametrize(
    "case",
    [
        "valid",
        "mode_direction",
        "mode_index",
        "force",
        "energy",
        "job",
        "incomplete",
        "mass",
        "phase",
        "raw_hessian",
        "swapped_basis",
        "bad_eigenvalue",
        "nonfinite",
        "rigid",
        "checker",
        "wrong_unit",
        "centroid",
    ],
)
def test_reverify_archived_spectrum_without_backend(tmp_path, monkeypatch, case):
    r = offline(tmp_path, monkeypatch)
    p, plan = sample()
    job = recorded(STEM + "-job.json").decode()
    log = recorded(STEM + ".out").decode()
    data = json.loads((tmp_path / (STEM + "-hessian.json")).read_bytes())
    monkeypatch.setattr(
        _frequencies, "executable", lambda *_: pytest.fail("verification launched an engine")
    )
    main = data["stencils"][0]
    if case == "mode_direction":
        r["modes"][0]["displacements"][1][0] += 0.1
    elif case == "mode_index":
        r["modes"][0]["index"] = 2
    elif case == "force":
        r["max_force_eh_bohr"] *= 0.9
    elif case == "energy":
        r["energy_eh"] += 0.001
    elif case == "job":
        job = job.replace("0.0001", "0.1")
    elif case == "incomplete":
        log = log[:-5]
    elif case == "mass":
        r["masses_amu"][0] = 15
    elif case == "phase":
        # Flipping both the archived eigenvector and its displayed direction is legitimate.
        main["mass_normalized_cartesian_modes"][0] = (
            -np.array(main["mass_normalized_cartesian_modes"][0])
        ).tolist()
        r["modes"][0]["displacements"] = (-np.array(r["modes"][0]["displacements"])).tolist()
    elif case == "raw_hessian":
        main["raw_hessian_eh_bohr2"][0][0] += 0.03
    elif case == "swapped_basis":
        # Preserve orthogonality and direction consistency, but swap distinct eigenvalues.
        for field in ("mass_normalized_cartesian_modes", "reduced_masses_amu"):
            main[field][2], main[field][3] = main[field][3], main[field][2]
        a, b = r["modes"][2:4]
        a["displacements"], b["displacements"] = b["displacements"], a["displacements"]
    elif case == "bad_eigenvalue":
        main["eigenvalues_eh_bohr2_u"][2] *= 0.5
    elif case == "nonfinite":
        main["frequencies_cm1"][0] = math.inf
    elif case == "rigid":
        data["projection"]["mass_weighted_rigid_basis_columns"][0][0] += 0.01
    elif case == "checker":
        r["modes"][1]["uncertain"] = True
    elif case == "wrong_unit":
        data["units"]["frequency_factor_cm1"] *= 100
    elif case == "centroid":
        data["projection"]["center_of_mass_angstrom"][0] += 1
    hessian = json.dumps(data)
    r["hessian_sha256"] = sha256(hessian.encode()).hexdigest()
    kw = {
        "xyz": recorded("geometry.xyz").decode(),
        "result": r,
        "job": job,
        "log": log,
        "hessian": hessian,
    }
    if case in ("valid", "phase"):
        assert compute.verify_xtb_frequencies(p, plan, **kw) is None
    else:
        with pytest.raises(ValueError):
            compute.verify_xtb_frequencies(p, plan, **kw)
