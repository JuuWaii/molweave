"""Number-preserving comparison of two Cartesian tables printed to 1e-6 Å."""

from __future__ import annotations

import math

import numpy as np

# Each rounded atom is within sqrt(3) * 0.5e-6 Å of its exact position.
# At the true rotation, subtracting two printed structures doubles that
# bound. The optimum unweighted RMSD cannot be worse. For a distance change
# four endpoints contribute. Also impose this second, conservative cap on
# every fitted atom to prevent one poor fit hiding in a large molecule.
_ROUND = math.sqrt(3) * 1e-6
RMSD_LIMIT = _ROUND + 1e-10
PAIR_LIMIT = RESIDUAL_LIMIT = 2 * _ROUND + 1e-10


def positions(xyz: str) -> np.ndarray:
    """Read only canonical XYZ just produced by the two validated parsers."""
    return np.array([s.split()[1:] for s in xyz.splitlines()[2:]], dtype=float)


def _rms(rows):
    return float(np.linalg.norm(rows) / math.sqrt(len(rows)))


def _fit(reference, mobile):
    """Row vectors. Use all atoms in their original order, no fitted scale."""
    x = reference.mean(axis=0)
    y = mobile.mean(axis=0)
    a, b = reference - x, mobile - y
    u, _, vt = np.linalg.svd(b.T @ a)
    improper = np.linalg.det(u @ vt) < 0
    if improper:
        u[:, -1] *= -1
    rotation = u @ vt
    translation = x - y @ rotation
    aligned = b @ rotation + x
    if (
        not np.isfinite(aligned).all()
        or abs(np.linalg.det(rotation) - 1) > 1e-10
        or np.linalg.norm(rotation @ rotation.T - np.eye(3)) > 1e-10
    ):
        raise ValueError("无法确认无反射的刚体叠合，请检查坐标。")
    return aligned, rotation, translation, improper


def _pair_errors(x, y):
    i, j = np.triu_indices(len(x), 1)
    errors = abs(np.linalg.norm(x[i] - x[j], axis=1) - np.linalg.norm(y[i] - y[j], axis=1))
    k = int(errors.argmax())
    return float(errors[k]), [int(i[k]) + 1, int(j[k]) + 1]


def matches(reference, mobile, *, exact=False):
    """Corroborate a duplicate geometry or locate an earlier printed step."""
    aligned, *_ = _fit(reference, mobile)
    delta = aligned - reference
    if exact:
        # Distinguish a repeated printed table (possibly reoriented)
        # from a correspondence which relies on the printing tolerance.
        return np.linalg.norm(delta, axis=1).max() <= 1e-10
    return (
        _rms(delta) <= RMSD_LIMIT
        and np.linalg.norm(delta, axis=1).max() <= RESIDUAL_LIMIT
        and _pair_errors(reference, mobile)[0] <= PAIR_LIMIT
    )


def _widths(xyz):
    widths = np.linalg.svd(xyz - xyz.mean(axis=0), compute_uv=False) / math.sqrt(len(xyz))
    return widths[1], widths[2] if len(widths) > 2 else 0.0


def compare(opt, freq):
    reference, mobile = positions(opt["xyz"]), positions(freq["xyz"])
    aligned, rotation, translation, improper = _fit(reference, mobile)
    delta = aligned - reference
    raw = mobile - reference
    errors = np.linalg.norm(delta, axis=1)
    change, pair = _pair_errors(reference, mobile)
    widths = [_widths(xyz) for xyz in (reference, mobile)]
    elements = opt["elements"]
    coordinates = "".join(
        f"{symbol} {x:.12f} {y:.12f} {z:.12f}\n"
        for symbol, (x, y, z) in zip(elements, aligned, strict=True)
    )
    return {
        "raw_rmsd_a": _rms(raw),
        "rmsd_a": _rms(delta),
        "max_residual_a": float(errors.max()),
        "max_atom": int(errors.argmax()) + 1,
        "max_pair_delta_a": change,
        "max_pair": pair,
        "rmsd_limit_a": RMSD_LIMIT,
        "pair_limit_a": PAIR_LIMIT,
        "residual_limit_a": RESIDUAL_LIMIT,
        "degenerate": bool(min(w[0] for w in widths) < 1e-4),
        "reflection_risk": bool(improper and min(w[1] for w in widths) > RMSD_LIMIT),
        "rotation": rotation.tolist(),
        "translation_a": translation.tolist(),
        "aligned_xyz": f"{len(elements)}\nG09 Freq aligned to Opt (angstrom)\n{coordinates}",
        "atoms": [
            {
                "index": i + 1,
                "element": element,
                "raw_a": raw[i].tolist(),
                "aligned_a": delta[i].tolist(),
                "residual_a": float(errors[i]),
            }
            for i, element in enumerate(elements)
        ],
    }
