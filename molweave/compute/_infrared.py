"""Harmonic electric-dipole derivatives, from an already replayed two-step job."""

from math import fsum, hypot

import numpy as np

from ._freq_worker import BOHR, DIPOLE_SOURCE, STEPS

SPAN = 5.0  # cm^-1. A grouping convention, not a linewidth.
FLOOR = 1e-8  # e^2/u. A display guard, not an instrument detection limit.


def _stencil(block, dx):
    """Columns of dx are dipole components. Rows of C satisfy C M Cᵀ = I."""
    frequencies = block["frequencies_cm1"]
    cart = np.asarray(block["mass_normalized_cartesian_modes"], dtype=float)
    derivatives = cart.reshape(len(frequencies), -1) @ dx
    # Keep display normalization strictly downstream of the contraction.
    arrows = cart / np.linalg.norm(cart, axis=2).max(axis=1)[:, None, None]
    modes, clusters = [], []
    for i, (f, derivative, arrow) in enumerate(zip(frequencies, derivatives, arrows, strict=True), 1):
        if f > 0 and (not clusters or f - clusters[-1][0]["frequency_cm1"] > SPAN):
            clusters.append([])
        mode = {
            "index": i,
            "frequency_cm1": f,
            "group_index": len(clusters) if f > 0 else None,
            "derivative_e_sqrt_u": derivative.tolist(),
            "strength_e2_u": fsum(float(v) ** 2 for v in derivative),
            "displacements": arrow.tolist(),
        }
        modes.append(mode)
        if f > 0:
            clusters[-1].append(mode)

    groups = []
    for i, cluster in enumerate(clusters, 1):
        freq = [m["frequency_cm1"] for m in cluster]
        groups.append(
            {
                "index": i,
                "mode_indices": [m["index"] for m in cluster],
                "min_cm1": freq[0],
                "max_cm1": freq[-1],
                "frequency_cm1": fsum(freq) / len(freq),
                "strength_e2_u": fsum(m["strength_e2_u"] for m in cluster),
                "low": freq[0] < 100,
            }
        )
    return {
        "step_angstrom": block["step_angstrom"],
        "negative_count": sum(f < 0 for f in frequencies),
        "low_count": sum(abs(f) < 100 for f in frequencies),
        "modes": modes,
        "groups": groups,
        "cartesian_derivatives_e": dx.tolist(),
    }


def analyze(proof):
    """Use the archived, verified bases, including their arbitrary signs and rotations."""
    n = len(proof["masses_amu"])
    moments = np.asarray(proof["dipoles_e_bohr"], dtype=float)
    if (
        proof["dipole_source"] != DIPOLE_SOURCE
        or moments.shape != (12 * n + 1, 3)
        or not np.isfinite(moments).all()
        or np.max(np.abs(moments)) >= 1e8
    ):
        raise ValueError("缺少同次电子求值的完整总偶极记录。")
    pairs = moments[1:].reshape(2, 3 * n, 2, 3)
    stencils, matrices = [], []
    for h, block, points in zip(STEPS, proof["stencils"], pairs, strict=True):
        if h != block["step_angstrom"]:
            raise ValueError("偶极与梯度的位移步长不符。")
        dx = (points[:, 0] - points[:, 1]) / (2 * h / BOHR)
        matrices.append(dx)
        stencils.append(_stencil(block, dx))

    # Compare derivative matrices *in the same basis*. No matching of eigenvectors
    # across stencils, even if their frequencies happen to be nearly identical.
    basis = np.asarray(proof["stencils"][0]["mass_normalized_cartesian_modes"]).reshape(-1, 3 * n)
    delta = hypot(*(basis @ (matrices[1] - matrices[0])).flat)
    norms = [hypot(*(basis @ dx).flat) for dx in matrices]
    tops = [max((g["strength_e2_u"] for g in s["groups"]), default=0.0) for s in stencils]
    unstable = max(tops) > FLOOR and (2 * delta > min(norms) or min(tops) <= FLOOR)
    floor = max(tops) if unstable else FLOOR
    for s, top in zip(stencils, tops, strict=True):
        s["max_strength_e2_u"] = top if top > floor else None
        for g in s["groups"]:
            strength = g["strength_e2_u"]
            g["relative"] = 100 * (strength / top) if strength > floor else None
    return {
        "center_dipole_e_bohr": moments[0].tolist(),
        "group_tolerance_cm1": SPAN,
        "signal_floor_e2_u": floor,
        "base_floor_e2_u": FLOOR,
        "derivative_norms_e_sqrt_u": norms,
        "step_difference_norm_e_sqrt_u": delta,
        "normalization_blocked": unstable,
        "stencils": stencils,
    }
