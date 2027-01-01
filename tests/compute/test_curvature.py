"""Synthetic quadratic surfaces with a prescribed mass-weighted spectrum. No live data."""

import json
import math
from copy import deepcopy
from hashlib import sha256

import numpy as np
import pytest

from molweave import path_curvature_runner as runner
from molweave import path_neb_runner as parent
from molweave.compute import _curvature as peak
from molweave.compute import _freq_worker as worker
from molweave.compute import _frequencies, _harmonic
from tests.compute.test_neb import demo, fake_rows, stream


def origin():
    seed = demo()
    job = parent.build(seed)
    result, _ = parent.replay(job, seed, stream(job, *fake_rows(job)), lambda: False)
    return runner.build(job, result), result


def quadratic(job, first=-500, second=350, tilt=0):
    """Give the first eigenvector the projected tangent, then rotate two internal modes."""
    w = np.sqrt(np.repeat(job["masses_amu"], 3))
    q, _ = _harmonic.space(job["positions_angstrom"], job["masses_amu"])
    along = w * np.ravel(job["tangent"])
    # QR can insert an arbitrary completion if a column is dependent. Work in Q explicitly.
    axes = q @ np.linalg.qr((q.T @ along)[:, None], mode="complete")[0]
    c, s = math.cos(tilt), math.sin(tilt)
    axes[:, :2] = axes[:, :2] @ np.array([[c, -s], [s, c]])
    values = np.arange(axes.shape[1], dtype=float) * 220 + 300
    values[:2] = first, second
    vectors = axes * w[:, None]
    return (vectors * (np.sign(values) * (values / _harmonic.CM1) ** 2)) @ vectors.T


def synthetic(job, *, first=-500, second=350, coarse=None, tilt=0):
    """Serialize the real worker protocol from a polynomial, never invoke a solver."""
    data = parent.encode_job(job)
    digest = sha256(data).hexdigest()
    versions = {"tblite": "0.8.0", "numpy": "0.0.0", "python": "0.0.0"}
    rows = [{"event": "start", "input_sha256": digest, "versions": versions}]
    n = len(job["numbers"])
    small = quadratic(job, first, second)
    large = quadratic(job, first if coarse is None else coarse, second, tilt)
    sequence = worker.probes() if job["task"] == "peak-probes" else worker.stencil(n)
    for i, (j, h) in enumerate(sequence, 1):
        rows.append({"event": "evaluate", "evaluation": i, "coordinate": j, "offset_angstrom": h})
        xyz = _frequencies._positions(job, j, h)
        dx = (np.array(xyz) - job["positions_angstrom"]).ravel() / worker.BOHR
        g = (large if abs(h) == 0.01 else small) @ dx
        occ = [2.0] * (job["valence_electrons"] // 2)
        p = {
            "event": "gradient",
            "evaluation": i,
            "converged": True,
            "positions_angstrom": xyz,
            "energy_eh": -1 + float(g @ dx) / 2,
            "gradient_eh_bohr": g.reshape(n, 3).tolist(),
            "dipole_e_bohr": [0.0] * 3,
            "atomic_charges_e": [0.0] * n,
            "orbital_occupations_e": occ + [0.0] * (job["spatial_orbitals"] - len(occ)),
        }
        p["point_sha256"] = worker.point_digest(digest, p)
        rows.append(p)
    rows.append({"event": "end", "reason": "completed", "evaluations": job["max_evaluations"]})
    return encode(rows)


def encode(rows):
    return b"".join((json.dumps(r, separators=(",", ":")) + "\n").encode() for r in rows)


def changed(log, index, **edits):
    """Reseal the row as well, to test more than checksum failure."""
    rows = list(map(json.loads, log.splitlines()))
    row = rows[index]
    row.update(edits)
    if "point_sha256" in row:
        row.pop("point_sha256")
        row["point_sha256"] = worker.point_digest(rows[0]["input_sha256"], row)
    return encode(rows)


def test_two_stencils_project_six_rigid_directions_and_normalize_signs():
    job, neb = origin()
    log = synthetic(job)
    analysis, h, probe, _, _ = runner._analyze(job, neb, log)
    assert analysis["mode_index"] == 1
    assert h["projection"]["rigid_modes"] == 6 and len(analysis["modes"]) == 9
    assert h["masses_amu"] == [12.011, 15.999, 15.999, 1.008, 1.008]
    stand_in = synthetic(probe)
    r, _, _ = runner.replay(job, neb, [log, stand_in])
    assert r["candidate"] and r["evaluations"] == 63
    for step in h["stencils"]:
        np.testing.assert_allclose(step["raw_hessian_eh_bohr2"], quadratic(job), atol=1e-12)
        np.testing.assert_allclose(step["frequencies_cm1"][:2], [-500, 350], atol=1e-7)
    for m in r["modes"]:
        assert m["overlap"] == pytest.approx(1)
        assert np.linalg.norm(m["vector"], axis=1).max() == pytest.approx(1)
    assert r["modes"][0]["tangent_overlap"] > 0.5
    x = np.array(job["positions_angstrom"])
    for side in r["sides"]:
        dx = runner.geometry._points(side["atoms"]) - x
        assert np.linalg.norm(dx, axis=1).max() == pytest.approx(0.05)
        assert side["outward_slope_eh_angstrom"] < 0
        assert side["delta_kj_mol"] == pytest.approx(
            0.025 * side["outward_slope_eh_angstrom"] * runner.EH_KJ
        )
    flipped = deepcopy(job)
    flipped["tangent"] = (-np.array(job["tangent"])).tolist()
    other = runner._analyze(flipped, neb, synthetic(flipped))[0]["modes"][0]
    assert other["tangent_overlap"] == pytest.approx(r["modes"][0]["tangent_overlap"])
    assert peak._cos(x, -x) == pytest.approx(1)


def test_only_single_stable_negative_mode_qualifies_for_side_probes():
    job, neb = origin()
    for kwargs, expected in [
        ({"first": 220}, "负模"),
        ({"first": -60}, "低频"),
        ({"first": -99.9}, "显著"),
        ({"first": 0}, "近零"),
        ({"second": -205}, "负模"),
        ({"coarse": 230}, "符号"),
        ({"coarse": -515}, "波数差"),
        ({"tilt": 0.5}, "方向重叠"),
    ]:
        r, _, probe = runner.replay(job, neb, [synthetic(job, **kwargs)])
        assert not r["candidate"] and not r["sides"] and probe is None and r["evaluations"] == 61
        assert expected in "".join(r["reasons"])
    for second, why in [(60, "低频"), (739, "近简并")]:
        log = synthetic(job, second=second)
        p = runner._analyze(job, neb, log)[2]
        result, _, _ = runner.replay(job, neb, [log, synthetic(p, second=second)])
        assert (
            len(result["sides"]) == 2 and not result["candidate"] and why in "".join(result["reasons"])
        )


def test_exact_threshold_does_not_trigger_probes(monkeypatch):
    job, neb = origin()
    # Supply exactly -100 to the decision rule, independent of eigensolver rounding.
    _, proof, *_ = runner._analyze(job, neb, synthetic(job, first=-100))
    for st in proof["stencils"]:
        assert st["frequencies_cm1"][0] == pytest.approx(-100)
        st["frequencies_cm1"][0] = -100.0
    monkeypatch.setattr(_harmonic, "analyze", lambda *args: (None, proof))
    result, _ = peak.analyze(job, [])
    assert result["negative_counts"] == [1, 1] and result["significant_counts"] == [0, 0]
    assert result["mode_index"] is None and not peak.judge(result, -1, [])["candidate"]


def test_tangent_and_sides_are_additional_evidence():
    job, neb = origin()
    log = synthetic(job)
    probe = runner._analyze(job, neb, log)[2]
    side = synthetic(probe)
    for changes, why in [
        ({"energy_eh": -0.99}, "未可靠降低"),
        ({"gradient_eh_bohr": [[0.0, 0.0, 0.0] for _ in job["numbers"]]}, "斜率"),
    ]:
        r, _, _ = runner.replay(job, neb, [log, changed(side, 2, **changes)])
        assert not r["candidate"] and why in "".join(r["reasons"])
    q = deepcopy(job)
    q["tangent"] = np.roll(q["tangent"], 1, axis=0).tolist()
    grads = [
        row["gradient_eh_bohr"]
        for row in map(json.loads, log.splitlines())
        if row["event"] == "gradient"
    ]
    assert "切向" in "".join(peak.analyze(q, grads)[0]["reasons"])


def test_unresolved_peaks_and_force_limits_are_not_runnable():
    _, neb = origin()
    for change in (
        {"peaks": [3, 4]},
        {"climb_index": 2},
        {"max_force_ev_angstrom": 0.002},
        {"forward_kj_mol": None},
        {"converged": False},
        {"peaks": []},
    ):
        with pytest.raises(ValueError):
            peak.select(dict(neb, **change))
    for field in ("true_max_ev_angstrom", "band_max_ev_angstrom"):
        other = deepcopy(neb)
        other["frames"][3][field] = 0.002
        with pytest.raises(ValueError):
            peak.select(other)
    neb["frames"][2]["energy_eh"] = neb["frames"][1]["energy_eh"]
    with pytest.raises(ValueError, match="平台"):
        peak.select(neb)


def test_reject_missing_reordered_foreign_resealed_and_asymmetric_evidence():
    job, neb = origin()
    log = synthetic(job)
    probe = runner._analyze(job, neb, log)[2]
    sides = synthetic(probe)
    grad = np.zeros((5, 3))
    grad[0, 1] = 0.00001
    asymmetric = changed(log, 4, gradient_eh_bohr=grad.tolist())
    with pytest.raises(_harmonic.InvalidHessian, match="对称化前"):
        runner._analyze(job, neb, asymmetric)
    for logs in (
        [],
        [log],
        [log, sides, sides],
        [log[:-1], sides],
        [log, sides[::-1]],
        [log, changed(sides, 2, positions_angstrom=job["positions_angstrom"])],
        [log, changed(sides, 3, offset_angstrom=-0.05)],
        [changed(log, 2, energy_eh=-1.000001), sides],
        [changed(log, 2, gradient_eh_bohr=grad.tolist()), sides],
        [changed(log, 2, converged=False), sides],
        [changed(log, 45, coordinate=2), sides],
        [changed(log, 6, atomic_charges_e=[1.0] * 5), sides],
        [changed(log, 0, input_sha256="a" * 64), sides],
        [changed(log, 0, versions=dict(neb["versions"], numpy="2.1.0")), sides],
        [log.replace(b'"energy_eh":-1.0,', b'"energy_eh":NaN,', 1), sides],
        [log, changed(sides, 2, orbital_occupations_e=[])],
        [asymmetric, sides],
    ):
        with pytest.raises(runner.Failed):
            runner.replay(job, neb, logs)
