"""Independent vector examples and synthetic xTB protocol. No electronic structure software."""

import math
from copy import deepcopy
from hashlib import sha256

import numpy as np
import pytest

from molweave import path_geometry as geom
from molweave import path_neb_runner as runner
from molweave.compute import _neb as neb
from molweave.compute import _neb_worker as worker
from molweave.compute._common import EH_KJ


def demo(m=7):
    return geom.seed(geom.inspect(*geom.EXAMPLE), "arc", m, [4, 1, 3, 5], "positive")


def fake_rows(job):
    """Parabolic test values and zero gradients exercise only the solver and protocol."""
    assert worker.valid(job, neb)
    rows = [
        {
            "event": "start",
            "input_sha256": sha256(runner.encode_job(job)).hexdigest(),
            "versions": {"tblite": "0.8.0", "numpy": "0.0.0", "python": "0.0.0"},
        }
    ]
    m = len(job["path_angstrom"])
    order = iter([0, m - 1] + list(range(1, m - 1)) * (neb.STEPS + 1))

    def evaluate(x):
        energy = -1.0 - (next(order) - m // 2) ** 2 / 100
        occ = [2.0] * (job["valence_electrons"] // 2)
        return (
            energy,
            np.zeros_like(x),
            {
                "atomic_charges_e": [0.0] * len(x),
                "orbital_occupations_e": occ + [0.0] * (job["spatial_orbitals"] - len(occ)),
            },
        )

    reason = worker.run(job, neb.Band(job), evaluate, lambda **row: rows.append(row))
    return rows, reason


def stream(job, rows, reason):
    data = [runner.encode_job(row) for row in rows]
    seal = sha256(runner.encode_job(job) + b"".join(data)).hexdigest()
    return b"\n".join(
        [*data, runner.encode_job({"event": "end", "reason": reason, "evidence_sha256": seal}), b""]
    )


def test_tangent_extrema_and_climbing_reflection():
    b, f = np.array([1.0, 0.0]), np.array([0.0, 2.0])
    assert neb.tangent(b, f, [0, 1, 3]).tolist() == [0, 1]
    assert neb.tangent(b, f, [2, 1, 0]).tolist() == [1, 0]
    # Right neighbour is higher at this maximum: large jump weights forward.
    np.testing.assert_allclose(neb.tangent(b, f, [0, 4, 3]), [1 / math.sqrt(65), 8 / math.sqrt(65)])
    np.testing.assert_allclose(neb.tangent(b, f, [4, 0, 1]), [4 / math.sqrt(20), 2 / math.sqrt(20)])
    np.testing.assert_allclose(neb.tangent(b, f, [1, 1, 1]), [1 / math.sqrt(5), 2 / math.sqrt(5)])
    with pytest.raises(neb.Stop, match="degenerate"):
        neb.tangent(b, -b, [0, 1, 0])
    np.testing.assert_allclose(neb.project(np.array([3.0, -4.0]), b, -2, False), [-0.56, -4.0])
    np.testing.assert_allclose(neb.project(np.array([3.0, -4.0]), b, 100, True), [-3.0, -4.0])


def test_unweighted_internal_motion_and_force_equivariance():
    band = neb.Band(runner.build(demo()))
    x = band.x[2]
    v = np.cross([0.5, -1.0, 0.2], x) + [5.0, -2.0, 0.1]
    assert neb.maximum(neb.internal(x, v)) < 1e-12
    e = np.array([0.0, 2.0, 5.0, 8.0, 6.0, 5.0, 4.0])
    true = np.arange(band.x.size, dtype=float).reshape(band.x.shape) / 30
    f, units = neb.forces(band.x, e, true, 3)
    np.testing.assert_allclose(np.linalg.norm(units, axis=(1, 2)), 1)
    np.testing.assert_allclose(f.sum(axis=1), 0, atol=1e-12)
    np.testing.assert_allclose(np.cross(band.x[1:-1], f).sum(axis=1), 0, atol=1e-12)
    for i in range(5):
        angle = 0.4 * (i + 1)
        rot = np.array(
            [[math.cos(angle), math.sin(angle), 0], [-math.sin(angle), math.cos(angle), 0], [0, 0, 1]]
        )
        moved = band.x.copy()
        moved[i + 1] = moved[i + 1] @ rot + [11.0, 2.0, -9.0]
        force = true.copy()
        force[i + 1] = force[i + 1] @ rot
        actual = neb.forces(moved, e, force, 3)[0]
        expected = f.copy()
        expected[i] = expected[i] @ rot
        np.testing.assert_allclose(actual, expected, atol=1e-12)


def test_fire_cap_endpoints_and_switch_reset():
    b = neb.Band(runner.build(demo()))
    original = b.x.copy()
    b.e[2] = 1.0
    b.g[2, 0, 1] = -0.1
    assert b.resolve()["phase"] == "neb"
    moved = b.fire.move(original, b.band * 1e6)
    assert 0.04 < neb.maximum(moved - original) <= 0.04800000000001
    np.testing.assert_array_equal(moved[[0, -1]], original[[0, -1]])
    b.g.fill(0)
    assert b.resolve()["phase"] == "ci" and b.climb == 2
    assert b.fire.velocity is None
    b.e[4] = 2.0
    b.fire.velocity = np.ones_like(b.band)
    assert b.resolve()["climb_index"] == 5 and b.fire.velocity is None


def test_gate_at_each_endpoint_and_unsafe_or_collapsed_path():
    seed = demo()
    job = runner.build(seed)
    for i, name in [(0, "endpoint_a"), (6, "endpoint_b")]:
        band = neb.Band(job)
        gradient = np.zeros_like(band.x[i])
        gradient[1, 1] = 0.002001 * neb.BOHR / neb.EV_PER_EH
        with pytest.raises(neb.Stop, match=name):
            band.point(i, 0.0, gradient)
    with pytest.raises(ValueError, match="高风险"):
        runner.build(geom.seed(geom.inspect(*geom.EXAMPLE), "linear", 7, [], None))
    with pytest.raises(ValueError, match="过近"):
        duplicate = deepcopy(seed)
        duplicate["frames"][3] = duplicate["frames"][2]
        runner.build(duplicate)
    with pytest.raises(ValueError, match="4–12"):
        runner.build(dict(seed, atoms_count=13))
    band.x[2][1] = band.x[2][0]
    with pytest.raises(neb.Stop, match="geometry"):
        band.guard()
    assert not worker.valid(dict(job, charge=1), neb)
    assert not worker.valid(dict(job, config=dict(job["config"], max_steps=9999)), neb)


def test_replay_geometry_gradients_order_and_checksums_even_after_resealing():
    seed = demo(5)
    job = runner.build(seed)
    rows, reason = fake_rows(job)
    review = lambda raw: runner.replay(job, seed, raw, lambda: False)
    log = stream(job, rows, reason)
    result, trace = review(log)
    assert result["converged"] and result["evaluations"] == 2 + 3 * (result["steps"] + 1)
    assert trace[-1]["phase"] == "ci" and result["peak_index"] == 3
    assert result["forward_kj_mol"] == pytest.approx(0.04 * EH_KJ)
    assert result["reverse_kj_mol"] == result["forward_kj_mol"]
    for damaged in (
        log[:-1],
        log + b"{}\n",
        log.replace(b'"energy_eh":-1.', b'"energy_eh":-2.'),
        stream(job, rows, "step_limit"),
        stream(job, rows[:-1], reason),
    ):
        with pytest.raises(runner.Failed):
            review(damaged)
    for modify in (
        lambda x: x[0].update(input_sha256="a" * 64),
        lambda x: x[0]["versions"].update(python="private-python-name"),
        lambda x: x[1].update(index=2),
        lambda x: x[2]["gradient_eh_bohr"][1].__setitem__(0, 1.0),
        lambda x: x[3]["orbital_occupations_e"].pop(),
        lambda x: x[3]["atomic_charges_e"].__setitem__(0, 0.4),
        lambda x: x[4].update(energy_eh=1e18),
        lambda x: x[5].update(energy_eh=False),
        lambda x: x[6].update(max_force_ev_angstrom=0.0),
        lambda x: x[7]["positions_angstrom"][0].__setitem__(2, 0.02),
        lambda x: x[-1].update(phase="neb"),
    ):
        changed = deepcopy(rows)
        modify(changed)
        with pytest.raises(runner.Failed):
            review(stream(job, changed, reason))


def test_no_claim_for_ties_monotone_or_unfinished_band(monkeypatch):
    monkeypatch.setattr(neb, "STEPS", 1)
    seed = demo()
    job = runner.build(seed)
    result, _ = runner.replay(job, seed, stream(job, *fake_rows(job)), lambda: False)
    assert not result["converged"] and result["reason"] == "step_limit"
    assert result["warnings"] and result["reverse_kj_mol"] is result["forward_kj_mol"] is None
    b = neb.Band(job)
    for energy, peaks, accepted in [
        ([0, 2, 5, 3, 4, 2, 1], [3, 5], True),
        ([0, 1, 4, 3, 4, 2, 1], [3, 5], False),
        (list(range(7)), [], False),
        ([4, 1, 3, 2, 1, 0, 0], [3], False),
    ]:
        b.e[:] = energy
        last = b.resolve()
        b.reason = "converged"
        info = runner._outcome(b, runner._frames(job, seed, b), last)
        assert info["peaks"] == peaks and info["warnings"]
        assert (info["forward_kj_mol"] is not None) == accepted
        assert (info["reverse_kj_mol"] is not None) == accepted
