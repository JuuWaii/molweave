"""Rebuild the two projected Hessians from raw gradients using the ZIP's NumPy only."""

import json
import sys

import numpy as np

# Independent unit conversion from Hartree, bohr, unified atomic mass and cm/s.
BOHR = 0.529177210903
SCALE = np.sqrt(4.3597447222071e-18 / (1.66053906660e-27 * (BOHR * 1e-10) ** 2)) / (
    2 * np.pi * 29979245800
)
MASS = {"H": 1.008, "O": 15.999, "Li": 6.94, "C": 12.011}


def basis(x, masses, linear):
    """Both reference inputs are nonperiodic. CO2 lies along the x-axis."""
    x = x - np.average(x, axis=0, weights=masses)
    translations = [np.tile(axis, (len(x), 1)) for axis in np.eye(3)]
    rotations = [np.cross(axis, x) for axis in np.eye(3)]
    if linear:
        assert np.max(abs(x[:, 1:])) < 1e-7
        rotations = rotations[1:]
    rigid = np.array(translations + rotations) * np.sqrt(masses)[None, :, None]
    q, r = np.linalg.qr(rigid.reshape(len(rigid), -1).T, mode="complete")
    assert np.linalg.matrix_rank(r) == len(rigid)
    return q[:, len(rigid) :]


def verify(job, raw, events, hessian):
    masses = np.array([MASS[s] for s in job["elements"]])
    assert masses.tolist() == raw["masses_amu"]
    x = np.asarray(job["positions_angstrom"])
    q = basis(x, masses, raw["linear"])
    weight = np.repeat(np.sqrt(masses), 3)
    b = q / weight[:, None]
    modes = raw["modes"]
    vectors = np.asarray([m["displacements"] for m in modes])
    assert vectors.shape == (b.shape[1], len(x), 3) and np.isfinite(vectors).all()
    assert np.max(abs(np.linalg.norm(vectors, axis=2).max(axis=1) - 1)) < 1e-8
    u = vectors.reshape(len(modes), -1).T * weight[:, None]
    u /= np.linalg.norm(u, axis=0)
    projected = q.T @ u
    assert np.max(abs(projected.T @ projected - np.eye(len(modes)))) < 1e-7
    assert np.max(abs(q @ projected - u)) < 1e-7

    assert events[0]["event"] == "start" and events[-1]["reason"] == "completed"
    budget = 12 * len(x) + 1
    assert len(events) == 2 * budget + 2 and events[-1]["evaluations"] == budget
    samples = {}
    for i in range(1, budget + 1):
        probe, sample = events[i * 2 - 1 : i * 2 + 1]
        assert probe["event"] == "evaluate" and sample["event"] == "gradient" and sample["converged"]
        assert probe["evaluation"] == sample["evaluation"] == i
        component, h = probe["coordinate"], probe["offset_angstrom"]
        expected = x.copy()
        if component != -1:
            expected.flat[component] += h
        assert np.max(abs(expected - np.array(sample["positions_angstrom"]))) < 1e-10
        grad = np.array(sample["gradient_eh_bohr"])
        assert grad.shape == x.shape and np.isfinite(grad).all()
        assert (component, h) not in samples
        samples[component, h] = grad.ravel()
    center = samples[-1, 0.0].reshape(x.shape)
    peak = np.linalg.norm(center, axis=1).max()
    assert peak <= 0.0005 and abs(raw["max_force_eh_bohr"] - peak) < 1e-10
    assert events[2]["energy_eh"] == raw["energy_eh"]
    for h, key, block in zip(
        (0.005, 0.010), ("frequency_cm1", "check_frequency_cm1"), hessian["stencils"], strict=True
    ):
        assert h == block["step_angstrom"]
        response = np.stack([samples[i, h] - samples[i, -h] for i in range(x.size)]) * BOHR / (2 * h)
        assert np.max(abs(response.T - np.array(block["raw_hessian_eh_bohr2"]))) < 1e-8
        k = b.T @ ((response + response.T) / 2) @ b
        eig = np.linalg.eigvalsh(k)
        freq = np.sign(eig) * np.sqrt(abs(eig)) * SCALE
        observed = np.array([m[key] for m in modes])
        error = max(abs(observed - freq))
        assert error < 0.001, f"Independent frequency mismatch {error} cm^-1"
        if key == "frequency_cm1":
            # A residual, rather than a sign or axis convention, also covers degenerate bends.
            assert np.max(abs(k @ projected - projected * eig)) < 1e-8
        print(
            f"QR check {h:g} A: {len(modes)} modes, {freq[0]:.4f} to {freq[-1]:.4f} cm^-1, max error {error:.3g}"
        )


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Assertions required")
    verify(**json.load(sys.stdin))
