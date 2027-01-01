"""Offline resource, trajectory and replay tests. Synthetic rows contain no real energies."""

from copy import deepcopy

import numpy as np
import pytest

from molweave import path_curvature_runner as peak
from molweave import path_geometry as geom
from molweave import path_neb_runner as runner
from molweave.compute import _neb, _neb_worker, _path_checks
from molweave.compute import _path_budget as budget
from molweave.compute._common import MAX_LOG
from tests.compute.path_alkane import starting_pair
from tests.compute.test_curvature import changed, synthetic
from tests.compute.test_neb import fake_rows, stream


def alkane(carbons, images):
    v = geom.inspect(*starting_pair(carbons))
    return geom.seed(v, "arc", images, [1, 2, 3, 4], "positive")


def test_tiers_reserve_full_iterations_and_bound_two_separate_workers():
    assert MAX_LOG == budget.LOG_LIMIT == 16 * 1024 * 1024
    for n in range(4, 33):
        permitted = [5, 7, 9] if n <= 16 else [5, 7] if n <= 24 else [5]
        for z, m in ((1, n), (6, 4 * n), (9, 4 * n)):
            b = budget.estimate([z] * n)
            assert (b["atoms_count"], b["spatial_orbitals"], b["threads"]) == (n, m, 1)
            assert b["allowed_images"] == permitted
            assert [r["images"] for r in b["options"]] == [5, 7, 9]
            for r, calls in zip(b["options"], (1265, 2107, 2949), strict=True):
                assert r["allowed"] == (r["images"] in permitted) == (not r["reason"])
                assert r["max_steps"] == 420 and r["max_evaluations"] == calls
                assert r["timeout_s"] == 600
                assert r["log_bytes"] == 2048 + 256 * 421 + calls * (26 * (7 * n + m + 1) + 4 * n + 320)
                if r["allowed"]:
                    assert r["log_bytes"] <= MAX_LOG
            assert b["curvature"]["max_evaluations"] == 12 * n + 3
            assert b["curvature"]["timeout_s"] == 300
            assert b["curvature"]["log_bytes"] <= MAX_LOG
    assert budget.estimate([6] * 32)["options"][1]["log_bytes"] > MAX_LOG
    assert budget.orbitals([1, 6, 7, 8, 9]) == 17
    for values in ([6] * 3, [6] * 33, [1, 6, 8, True], [6.0] * 6, [1, 6, 7, 17]):
        with pytest.raises(ValueError):
            budget.estimate(values)
    for args in ((3, 12, 5), (33, 80, 5), (16, 65, 5), (14, 13, 5), (14, 26, 5.0), (14, 26, 11)):
        assert not budget.allowed(*args)


@pytest.mark.parametrize("n", [4, 16, 24, 32])
def test_wide_ascii_records_fit_the_allowance_even_with_crlf(n):
    m = 4 * n
    wide = -1.7976931348623157e-308
    xyz = [[wide] * 3] * n
    fields = {
        "positions_angstrom": xyz,
        "gradient_eh_bohr": xyz,
        "atomic_charges_e": [wide] * n,
        "orbital_occupations_e": [wide] * m,
        "energy_eh": wide,
    }
    line = runner.encode_job({"event": "point", "step": 420, "index": 9, **fields})
    assert len(line) + 2 <= budget.point_bytes(n, m) < 32768
    grad = runner.encode_job(
        {
            "event": "gradient",
            "evaluation": 385,
            "converged": True,
            "dipole_e_bohr": [wide] * 3,
            "point_sha256": "0" * 64,
            **fields,
        }
    )
    request = runner.encode_job(
        {"event": "evaluate", "evaluation": 385, "coordinate": 95, "offset_angstrom": -0.005}
    )
    assert len(grad) + len(request) + 4 <= budget.point_bytes(n, m) + 512
    step = runner.encode_job(
        {
            "event": "step",
            "step": 420,
            "evaluations": 2949,
            "phase": "neb",
            "max_force_ev_angstrom": wide,
            "peak_index": 8,
            "climb_index": None,
        }
    )
    assert len(step) + 2 <= 256


@pytest.mark.parametrize(("carbons", "images"), [(4, 9), (6, 7), (8, 5), (10, 5)])
def test_execution_and_replay_require_the_same_size_and_protocol(carbons, images):
    s = alkane(carbons, images)
    assert s["ready"] and s["atoms_count"] == 3 * carbons + 2
    job = runner.build(s)
    assert _neb_worker.valid(job, _neb)
    assert job["spatial_orbitals"] == 6 * carbons + 2
    assert not _neb_worker.valid(dict(job, spatial_orbitals=job["spatial_orbitals"] - 1), _neb)
    if images < 9:
        extra = alkane(carbons, images + 2)
        assert extra["ready"]
        with pytest.raises(ValueError, match="改用"):
            runner.build(extra)
        more = dict(
            job,
            path_angstrom=job["path_angstrom"] + [job["path_angstrom"][-1]] * 2,
            config=_neb.config(images + 2, s["atoms_count"]),
        )
        assert not _neb_worker.valid(more, _neb)
    wrong = deepcopy(s)
    wrong["frames"][2]["atoms"].reverse()
    with pytest.raises(ValueError, match="顺序"):
        runner.build(wrong)
    rows, reason = fake_rows(job)
    data = stream(job, rows, reason)
    result, _ = runner.replay(job, s, data, lambda: False)
    assert result["converged"] and len(result["frames"]) == images
    assert len(data) < budget.log_bytes(s["atoms_count"], job["spatial_orbitals"], images)
    check = peak.build(job, result)
    assert check["config"]["max_evaluations"] == 12 * s["atoms_count"] + 3
    assert len(check["masses_amu"]) == s["atoms_count"]
    with pytest.raises(ValueError):
        peak.build(dict(job, spatial_orbitals=1), result)
    with pytest.raises(ValueError):
        peak.build(job, dict(result, config=_neb.config(images, 12)))
    rows[3]["positions_angstrom"][-1][1] += 1e-3
    with pytest.raises(runner.Failed):
        runner.replay(job, s, stream(job, rows, reason), lambda: False)


def test_large_log_cap_and_resealed_gradient_evidence():
    s = alkane(6, 7)
    job = runner.build(s)
    data = stream(job, *fake_rows(job))
    result, _ = runner.replay(job, s, data, lambda: False)
    q = peak.build(job, result)
    log = synthetic(q)
    args = peak._analyze(q, result, log)
    assert args[2] and len(args[0]["modes"]) == 54
    with pytest.raises(runner.Failed):
        peak._analyze(q, result, changed(log, -2, positions_angstrom=q["positions_angstrom"]))
    with pytest.raises(runner.Failed):
        peak._analyze(q, result, b" " * budget.peak_bytes(20, 38, 241) + log)
    with pytest.raises(runner.Failed):
        runner.replay(job, s, b" " * budget.log_bytes(20, 38, 7) + data, lambda: False)


def test_fast_clearance_is_conservative_at_crossings_and_limits():
    # Two otherwise well-separated sites pass through each other between frames.
    segment = np.array([[[0.0, 0, 0], [2.0, 0, 0]], [[0.0, 0, 0], [-2.0, 0, 0]]])
    contact = [(0, 1, 1.0, 2.0, None)]
    guard = _path_checks.PairClearance(contact)
    assert not guard.clear(segment)
    assert _path_checks._check(segment[1], segment[0], contact, 1, {}, {})[2]
    for pairs, lo, hi in ((contact, 1.2, 10.0), ([(0, 1, 1.0, 2.0, [1.0, 1.0])], 0.8, 1.2)):
        check = _path_checks.PairClearance(pairs)
        for d in (lo - 1e-10, lo, lo + 1e-10, hi - 1e-10, hi, hi + 1e-10, (lo + hi) / 2):
            points = np.array([[0.0, 0, 0], [d, 0, 0]])
            clear = check.clear(np.stack((points, points)))
            if clear:
                assert not _path_checks._check(points, points, pairs, 0.5, {}, {})[2]
            if abs(d - lo) < 1e-9 or (hi == 1.2 and abs(d - hi) < 1e-9):
                assert not clear


def test_larger_band_preserves_detailed_guards_including_handedness():
    job = runner.build(alkane(4, 7))
    fast, scalar = _neb.Band(job), _neb.Band(job)
    scalar.clearance = None
    rng = np.random.default_rng(53)
    x = fast.x.copy()
    assert fast.clearance.clear(x)
    for noise in (0.0, 0.001, 0.02, 0.12, 0.4):
        trial = x + rng.normal(size=x.shape) * noise
        fast.x = scalar.x = trial
        try:
            scalar.guard()
        except _neb.Stop as e:
            with pytest.raises(_neb.Stop, match=str(e)):
                fast.guard()
        else:
            fast.guard()
    fast.x = x.copy()
    fast.x[:, :, 2] *= -1
    assert fast.clearance.clear(fast.x)
    with pytest.raises(_neb.Stop, match="geometry"):
        fast.guard()
