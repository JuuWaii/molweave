"""Verify both endpoint stencils and their displayed eigenspaces from recorded gradients."""

import numpy as np

from . import path_geometry, path_minima_runner
from .compute import _harmonic, _minimum_modes
from .path_neb_runner import encode_job
from .path_replay_audit import _log, _same, _stage
from .storage import encode

_SOURCE = "无法从两侧松弛记录重建末态任务。请核对两侧都已收敛且来自同一原包。"
_RECORD = "末态中心、受力、位移次序或梯度证据与松弛原件不符。请索取完整原包。"
_REVIEW = "末态判据、两侧对应、频率或结论与原始梯度重放不符。"
_FOLDERS = ("negative", "positive")

# The numerical basis of a rigid or degenerate subspace can vary freely.
# Require the same finite float shapes first, then check the projected
# equations, reduced masses and full spans, never column signs. The widest
# elementwise guards below bound the distance of two unit vectors or two
# reduced masses within CHNOF. They are NOT the equivalence test.
_PROOF_TOL = {
    "center_of_mass_angstrom": 1e-11,
    "rotational_singular_values_sqrt_u_angstrom": 1e-10,
    "linearity_ratio": 1e-11,
    "skew_relative_frobenius": 1e-12,
    "eigenvalues_eh_bohr2_u": 1e-11,
    "frequencies_cm1": 1e-4,
    "mass_weighted_rigid_basis_columns": 2.000001,
    "mass_normalized_cartesian_modes": 2.000001,
    "reduced_masses_amu": 20.0,
}
_RESULT_TOL = {
    "max_force_eh_bohr": 1e-14,
    "overlap": 1e-9,
    "lowest_cm1": 1e-4,
    "frequency_cm1": 1e-4,
    "coarse_cm1": 1e-4,
    "delta_cm1": 2e-4,
    "vector": 2.000001,
    "coarse_vector": 2.000001,
}


def _spans(saved, proof, modes):
    roots = np.sqrt(np.repeat(proof["masses_amu"], 3))

    def weighted(block):
        return np.array(block["mass_normalized_cartesian_modes"]).reshape(len(modes), -1) * roots

    for old, new in zip(saved["stencils"], proof["stencils"], strict=True):
        a, b = weighted(old), weighted(new)
        for m in modes:
            first, last = m["group"]
            if first != m["index"]:
                continue
            group = slice(first - 1, last)
            overlap = a[group] @ b[group].T
            if np.linalg.svd(overlap, compute_uv=False)[-1] < 1 - 1e-9:
                raise ValueError


def verify_modes(saved, proof, side):
    """Validate sender vectors against the sender display AND the local Hessian."""
    _same(saved, proof, tolerance=_PROOF_TOL)
    modes = side["modes"]
    _harmonic.verify_stencils(saved, proof)
    diagnosis = _minimum_modes.diagnose(saved)
    # A coherent phase change or rotation in a degenerate block must also
    # explain the normalized displacement for EACH step in review.json.
    _same(
        {k: side[k] for k in diagnosis},
        diagnosis,
        tolerance={"overlap": 1e-10, "vector": 1e-12, "coarse_vector": 1e-12},
    )
    _spans(saved, proof, modes)


def replay(z, parent, descent, logs, saved):
    with _stage(_SOURCE):
        plan = path_minima_runner.build(parent, descent, logs)
    events = []
    for folder, label, job in zip(_FOLDERS, path_minima_runner.LABELS, plan[1], strict=True):
        problem = f"{label}末态输入、坐标、原子次序、质量或记录与原松弛不符。"
        with _stage(problem):
            z.match(folder + "/job.json", encode_job(job), problem)
            events.append(_log(z, folder + "/events.jsonl", plan[0]["max_log_bytes_per_side"]))
    with _stage(_RECORD):
        result, proofs = path_minima_runner.replay(plan, descent["versions"], events)
    with _stage(_REVIEW):
        _same(saved, result, tolerance=_RESULT_TOL)
    for i, (folder, label) in enumerate(zip(_FOLDERS, path_minima_runner.LABELS, strict=True)):
        problem = f"{label}末态矩阵、质量加权投影、振型或判据不符。请核对原包。"
        with _stage(problem):
            xyz = path_geometry.coordinates(result["sides"][i]["atoms"]).encode()
            z.match(folder + "/end.xyz", xyz, f"{label}末态 XYZ 与最后接受步不符。")
            name = folder + "/hessian.json"
            evidence = z.json(name)
            verify_modes(evidence, proofs[i], saved["sides"][i])
            z.match(name, encode(evidence), problem)
    return result
