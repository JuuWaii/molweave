"""Analytical quadratic surfaces and synthetic worker transcripts, never real frequencies."""

import json
from copy import deepcopy
from hashlib import sha256

import numpy as np
import pytest

from molweave import path_minima_runner as run
from molweave.compute import _freq_worker, _harmonic, _minimum_modes
from tests.compute import test_curvature as peak
from tests.compute import test_descent as release

source = release.source


def quadratic_log(job, first=205, **kwargs):
    along = [[1, 0, 0]] + [[0, 0, 0]] * (len(job["numbers"]) - 1)
    raw = peak.synthetic(dict(job, tangent=along), first=first, **kwargs)
    rows = list(map(json.loads, raw.splitlines()))
    digest = rows[0]["input_sha256"] = sha256(run.encode_job(job)).hexdigest()
    for row in rows:
        if row["event"] == "gradient":
            row["energy_eh"] += 1 + job["source_energy_eh"]
            row.pop("point_sha256")
            row["point_sha256"] = _freq_worker.point_digest(digest, row)
    return peak.encode(rows)


@pytest.fixture(scope="module")
def descent(source):
    parent, neb, top, _ = source
    plan = release.run.build(*source)
    logs = tuple(release.synthetic_release(j) for j in plan[1])
    r = release.run.replay(plan, neb, top, logs)
    return parent, r, logs


@pytest.fixture(scope="module")
def plan(descent):
    return run.build(*descent)


def test_minima_geometry_and_log_contract(plan, descent):
    parent, r, logs = descent
    cfg, jobs = plan
    assert cfg["last_steps"] == [1, 1] and not cfg["assignment"]
    assert cfg["descent_log_sha256"] == [sha256(log).hexdigest() for log in logs]
    for job, side in zip(jobs, r["sides"], strict=True):
        assert job["numbers"] == parent["numbers"] and job["task"] == "minimum-frequencies"
        assert job["force_threshold_eh_bohr"] == 1e-5 and job["max_evaluations"] == 61
        assert job["masses_amu"] == [12.011, 15.999, 15.999, 1.008, 1.008]
        assert job["sign"] == side["sign"] and job["accepted_step"] == 1
    calc, proofs = run.replay(plan, r["versions"], [quadratic_log(j) for j in jobs])
    assert calc["both_positive"] and not calc["matched"] and calc["evaluations"] == 122
    for i, side in enumerate(calc["sides"]):
        assert side["reference"] is None and side["atoms"] == r["sides"][i]["trajectory"][-1]["atoms"]
        assert side["energy_eh"] == pytest.approx(jobs[i]["source_energy_eh"], abs=1e-14)
        assert side["rigid_modes"] == 6 and not side["linear"]
        assert side["negative_counts"] == side["soft_counts"] == [0, 0]
        assert side["lowest_cm1"] == pytest.approx([205, 205], abs=1e-6)
        assert len(side["modes"]) == 9
        for m in side["modes"]:
            assert m["overlap"] == pytest.approx(1) and m["stable"]
            for v in ("vector", "coarse_vector"):
                assert np.linalg.norm(m[v], axis=1).max() == pytest.approx(1)
        proof = proofs[i]
        expected = peak.quadratic(dict(jobs[i], tangent=[[1, 0, 0]] + [[0, 0, 0]] * 4), first=205)
        for step in proof["stencils"]:
            np.testing.assert_allclose(step["raw_hessian_eh_bohr2"], expected, atol=1e-11)
        proof["stencils"][0]["mass_normalized_cartesian_modes"][1][0][0] += 0.5
        with pytest.raises(_harmonic.InvalidHessian):
            _minimum_modes.diagnose(proof)


@pytest.mark.parametrize(
    ("params", "status", "group"),
    [
        ({"first": -400}, "negative", [1, 1]),
        ({"first": -110, "second": -105.5}, "negative", [1, 2]),
        ({"first": -55}, "uncertain", [1, 1]),
        ({"first": 0}, "uncertain", [1, 1]),
        ({"first": 102, "coarse": 99}, "uncertain", [1, 1]),
        ({"first": -105, "coarse": 105}, "uncertain", [1, 1]),
        ({"first": 180, "coarse": 191}, "uncertain", [1, 1]),
        ({"first": 180, "tilt": 0.5}, "uncertain", [1, 1]),
        ({"first": 345.5, "second": 350, "tilt": np.pi / 2}, "positive", [1, 2]),
        ({"first": 350, "second": 350, "tilt": 0.70}, "positive", [1, 2]),
        ({"first": 348, "second": 350, "coarse": 352}, "positive", [1, 2]),
    ],
)
@pytest.mark.parametrize("which", [0, 1])
def test_sign_sensitive_blocks_do_not_hide_either_side(params, status, group, which, plan, descent):
    logs = [quadratic_log(job, **(params if k == which else {})) for k, job in enumerate(plan[1])]
    r, _ = run.replay(plan, descent[1]["versions"], logs)
    other, case = r["sides"][1 - which], r["sides"][which]
    assert other["status"] == "positive" and case["status"] == status
    assert r["both_positive"] is (status == "positive")
    m = case["modes"][0]
    assert m["group"] == group and m["stable"] is (status != "uncertain")
    assert bool(case["reasons"]) is (status != "positive")
    if group == [1, 2]:
        assert m["overlap"] == pytest.approx(1)
        assert case["modes"][1]["group"] == group


def test_exact_masses_rigid_rank_and_large_space():
    # Toy spectra in the complement, including a linear molecule and the 32-atom limit.
    for n, rank in [(4, 5), (32, 6)]:
        xyz = np.array([[i, i % 3 if rank == 6 else 0, 0] for i in range(n)])
        mass = [1.008, 15.999] * (n // 2)
        q, _ = _harmonic.space(xyz, mass)
        h = q * np.sqrt(np.repeat(mass, 3))[:, None]
        m = h @ h.T
        _, proof = _harmonic.solve(xyz, mass, [m, m], "synthetic")
        result = _minimum_modes.diagnose(proof)
        assert result["rigid_modes"] == rank and result["linear"] is (rank == 5)
        assert len(result["modes"]) == 3 * n - rank
        assert result["modes"][0]["group"] == [1, 3 * n - rank]
        assert result["status"] == "positive"


def test_terminal_mismatch_or_missing_side(descent):
    parent, r, logs = descent
    for edits in ({"converged": False}, {"steps": 2}, {"log_sha256": "f" * 64}, {"sign": -1}):
        changed = deepcopy(r)
        changed["sides"][1].update(edits)
        with pytest.raises(ValueError):
            run.build(parent, changed, logs)
    changed = deepcopy(r)
    changed["sides"][1]["trajectory"][-1]["energy_eh"] += 1e-7
    with pytest.raises(ValueError):
        run.build(parent, changed, logs)
    for altered in (logs[::-1], logs[:1]):
        with pytest.raises(ValueError):
            run.build(parent, r, altered)


def test_cannot_mix_center_versions_or_corrupted_logs(plan, descent):
    versions = descent[1]["versions"]
    a, b = [quadratic_log(j) for j in plan[1]]
    for bad in (
        b[:-1],
        b + b,
        b"x" * (plan[0]["max_log_bytes_per_side"] + 1),
        peak.changed(b, 2, energy_eh=plan[1][1]["source_energy_eh"] + 1.1e-9),
        peak.changed(b, 2, gradient_eh_bohr=[[0, 1.2e-8, 0]] * 5),
        peak.changed(b, 2, gradient_eh_bohr=[[0, 1.1e-5, 0]] * 5),
        peak.changed(b, 0, versions=dict(versions, numpy="1.0.0")),
        peak.changed(b, 4, gradient_eh_bohr=[[0, 0.05, 0]] * 5),
        peak.changed(b, 5, offset_angstrom=0.01),
        peak.changed(b, 6, positions_angstrom=plan[1][1]["positions_angstrom"]),
        peak.changed(b, 6, orbital_occupations_e=[0.0] * 18),
        peak.changed(b, 6, converged=False),
        peak.changed(b, -1, reason="scc"),
        a,
    ):
        with pytest.raises(run.Failed, match="正侧"):
            run.replay(plan, versions, [a, bad])
    with pytest.raises(run.Failed):
        run.replay(plan, versions, [a])
