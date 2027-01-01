"""GFN2-xTB finite-difference analysis in the internal mass-weighted subspace."""

import math

import numpy as np

from ._freq_worker import BOHR, STEPS

# CIAAW Abridged Standard Atomic Weights 2024. Masses are in u, not isotope masses.
MASS = {
    "H": 1.008,
    "Li": 6.94,
    "Be": 9.0122,
    "B": 10.81,
    "C": 12.011,
    "N": 14.007,
    "O": 15.999,
    "F": 18.998,
    "Na": 22.990,
    "Mg": 24.305,
    "Al": 26.982,
    "Si": 28.085,
    "P": 30.974,
    "S": 32.06,
    "Cl": 35.45,
    "K": 39.098,
    "Ca": 40.078,
    "Ga": 69.723,
    "Ge": 72.630,
    "As": 74.922,
    "Se": 78.971,
    "Br": 79.904,
    "I": 126.90,
}
# CODATA 2022. The square root gives angular frequency, hence the 2*pi.
HARTREE_J = 4.3597447222060e-18
AMU_KG = 1.66053906892e-27
LIGHT_CM_S = 29979245800
CM1 = math.sqrt(HARTREE_J / (AMU_KG * (BOHR * 1e-10) ** 2)) / (2 * math.pi * LIGHT_CM_S)
MAX_SKEW = 0.001
MAX_RELATIVE_SKEW = 0.005
LINEAR_MAX = 1e-7
NONLINEAR_MIN = 1e-3


class InvalidHessian(ValueError):
    """A numerical result for which a complete spectrum cannot be trusted."""


def space(positions, masses):
    """Build an orthonormal complement. Do not delete the lowest eigenvalues."""
    m = np.asarray(masses, dtype=float)
    x = np.asarray(positions, dtype=float)
    if (
        not 2 <= len(m) <= 32
        or x.shape != (len(m), 3)
        or m.ndim != 1
        or not np.isfinite(m).all()
        or not np.isfinite(x).all()
        or np.min(m) <= 0
    ):
        raise InvalidHessian("质量或几何长度不符。")
    center = np.average(x, axis=0, weights=m)
    w = np.sqrt(m)[:, None]
    t = np.kron(w, np.eye(3)) / math.sqrt(sum(m))
    r = np.column_stack([(w * np.cross(axis, x - center)).ravel() for axis in np.eye(3)])
    # Explicitly strip translations to avoid loss of rank for a distant origin.
    u, s, _ = np.linalg.svd(r - t @ (t.T @ r), full_matrices=False)
    if not np.isfinite(s).all() or s[1] <= 1e-12:
        raise InvalidHessian("质心转动子空间奇异。")
    ratio = float(s[-1] / s[0])
    if LINEAR_MAX < ratio < NONLINEAR_MIN:
        raise InvalidHessian("几何近线性，无法稳定区分 5 与 6 个刚体模。")
    linear = ratio <= LINEAR_MAX
    k = 5 if linear else 6
    rigid = np.column_stack((t, u[:, : k - 3]))
    q = np.linalg.qr(rigid, mode="complete")[0][:, k:]
    if np.linalg.norm(q.T @ q - np.eye(x.size - k)) > 1e-10 or np.linalg.norm(q.T @ rigid) > 1e-10:
        raise InvalidHessian("平移转动投影不稳定。")
    info = {
        "center_of_mass_angstrom": center.tolist(),
        "linear": linear,
        "rigid_modes": k,
        "rotational_singular_values_sqrt_u_angstrom": s.tolist(),
        "linearity_ratio": ratio,
        "linear_max": LINEAR_MAX,
        "nonlinear_min": NONLINEAR_MIN,
        "mass_weighted_rigid_basis_columns": rigid.tolist(),
    }
    return q, info


def _diagonalize(h, q, m, step):
    if h.shape != (q.shape[0], q.shape[0]) or not np.isfinite(h).all():
        raise InvalidHessian("Hessian 维数异常或含非有限值。")
    skew = h - h.T
    scale = float(np.linalg.norm(h))
    if scale < 1e-12:
        raise InvalidHessian("位移梯度没有可解析的变化。")
    absolute = float(np.max(np.abs(skew)))
    relative = float(np.linalg.norm(skew) / scale)
    if absolute > MAX_SKEW or relative > MAX_RELATIVE_SKEW:
        raise InvalidHessian("对称化前 Hessian 不对称度超限，请核查电子态及位移精度。")
    symmetric = (h + h.T) * 0.5
    root = np.sqrt(np.repeat(m, 3))
    # Q is a mass-weighted orthonormal internal basis. B = M^(-1/2) Q.
    b = q / root[:, None]
    internal = b.T @ symmetric @ b
    if np.linalg.norm(internal) < 1e-12:
        raise InvalidHessian("投影后无可分辨的内部曲率。")
    values, v = np.linalg.eigh((internal + internal.T) * 0.5)
    if (
        not np.isfinite(values).all()
        or not np.isfinite(v).all()
        or np.linalg.norm(internal @ v - v * values) > 1e-10 * max(1.0, np.linalg.norm(internal))
        or np.linalg.norm(v.T @ v - np.eye(len(values))) > 1e-10
    ):
        raise InvalidHessian("振动子空间本征求解校验失败。")
    frequencies = np.sign(values) * np.sqrt(np.abs(values)) * CM1
    directions = (b @ v).T
    # Deterministic phase for non-degenerate modes. A degenerate basis may rotate.
    for vec in directions:
        if vec[np.argmax(np.abs(vec))] < 0:
            vec *= -1
    reduced = 1 / np.sum(directions**2, axis=1)
    modes = directions.reshape(len(values), len(m), 3)
    lengths = np.linalg.norm(modes, axis=2).max(axis=1)
    if not np.isfinite(lengths).all() or np.min(lengths) <= 0:
        raise InvalidHessian("振型向量无法归一化。")
    vectors = modes / lengths[:, None, None]
    record = {
        "step_angstrom": step,
        "raw_hessian_eh_bohr2": h.tolist(),
        "symmetric_hessian_eh_bohr2": symmetric.tolist(),
        "skew_max_eh_bohr2": absolute,
        "skew_relative_frobenius": relative,
        "eigenvalues_eh_bohr2_u": values.tolist(),
        "frequencies_cm1": frequencies.tolist(),
        "reduced_masses_amu": reduced.tolist(),
        "mass_normalized_cartesian_modes": modes.tolist(),
    }
    return vectors, record


def uncertain(f, check):
    return min(abs(f), abs(check)) < 100 or f * check <= 0 or abs(f - check) > max(5.0, 0.01 * abs(f))


def analyze(job, gradients):
    g = np.asarray(gradients, dtype=float)
    n = len(job["masses_amu"])
    if g.shape != (12 * n + 1, n, 3) or not np.isfinite(g).all():
        raise InvalidHessian("中心差分梯度不完整。")
    pairs = g[1:].reshape(2, 3 * n, 2, 3 * n)
    # Each displacement gives a column of H, not a row.
    hessians = [(pairs[i, :, 0] - pairs[i, :, 1]).T / (2 * step / BOHR) for i, step in enumerate(STEPS)]
    return solve(
        job["positions_angstrom"],
        job["masses_amu"],
        hessians,
        "CIAAW Abridged Standard Atomic Weights 2024",
    )


def solve(positions, masses, hessians, mass_source):
    """For each composition rebuild the rigid subspace before projecting either stencil."""
    m = np.asarray(masses, dtype=float)
    q, projection = space(positions, m)
    evidence = {
        "mass_source": mass_source,
        "masses_amu": m.tolist(),
        "coordinate_order": "atom-major xyz",
        "units": {
            "atomic_mass_kg": AMU_KG,
            "hartree_j": HARTREE_J,
            "bohr_angstrom": BOHR,
            "light_cm_s": LIGHT_CM_S,
            "frequency_factor_cm1": CM1,
        },
        "max_skew_eh_bohr2": MAX_SKEW,
        "max_relative_skew": MAX_RELATIVE_SKEW,
        "projection": projection,
        "stencils": [],
    }
    for i, (step, h) in enumerate(zip(STEPS, hessians, strict=True)):
        vectors, block = _diagonalize(np.asarray(h, dtype=float), q, m, step)
        if i == 0:
            main = vectors
        evidence["stencils"].append(block)
    a, b = evidence["stencils"]
    modes = [
        {
            "index": i,
            "frequency_cm1": f,
            "check_frequency_cm1": c,
            "delta_cm1": abs(f - c),
            "uncertain": uncertain(f, c),
            "displacements": vec.tolist(),
        }
        for i, (f, c, vec) in enumerate(
            zip(a["frequencies_cm1"], b["frequencies_cm1"], main, strict=True), 1
        )
    ]
    return modes, evidence


def _array(values, shape):
    a = np.asarray(values)
    if a.shape != shape or a.dtype.kind not in "fiu" or not np.isfinite(a).all():
        raise InvalidHessian("归档数值维数或类型不符。")
    return a.astype(float)


def _same(saved, expected, atol=1e-10):
    expected = np.asarray(expected)
    if not np.allclose(_array(saved, expected.shape), expected, rtol=1e-10, atol=atol):
        raise InvalidHessian("归档梯度、Hessian 或模式与复算不符。")


def verify_stencils(saved, proof):
    """Compare eigenspaces through their equations, allowing rotation in degenerate spaces."""
    for name in proof.keys() - {"projection", "stencils"}:
        if saved[name] != proof[name]:
            raise InvalidHessian("归档单位、摘要或质量不一致。")
    p = proof["projection"]
    stored = saved["projection"]
    for name in p.keys() - {"mass_weighted_rigid_basis_columns", "linear"}:
        _same(stored[name], p[name])
    if stored["linear"] is not p["linear"]:
        raise InvalidHessian("线性判别不一致。")
    basis = np.array(p["mass_weighted_rigid_basis_columns"])
    b = _array(stored["mass_weighted_rigid_basis_columns"], basis.shape)
    _same(b @ b.T, basis @ basis.T, 1e-8)
    m = np.array(proof["masses_amu"])
    n = len(m)
    count = 3 * n - p["rigid_modes"]
    if len(saved["stencils"]) != 2:
        raise InvalidHessian("所存双步长模式数量不符。")
    for src, ref in zip(saved["stencils"], proof["stencils"], strict=True):
        for key in (
            "step_angstrom",
            "raw_hessian_eh_bohr2",
            "symmetric_hessian_eh_bohr2",
            "skew_max_eh_bohr2",
            "skew_relative_frobenius",
            "eigenvalues_eh_bohr2_u",
        ):
            _same(src[key], ref[key])
        _same(src["frequencies_cm1"], ref["frequencies_cm1"], 1e-3)
        eigenvalues = np.array(src["eigenvalues_eh_bohr2_u"])
        _same(src["frequencies_cm1"], np.sign(eigenvalues) * np.sqrt(abs(eigenvalues)) * CM1)
        cart = _array(src["mass_normalized_cartesian_modes"], (count, n, 3))
        roots = np.sqrt(np.repeat(m, 3))
        weighted = cart.reshape(count, 3 * n) * roots
        _same(weighted @ weighted.T, np.eye(count))
        _same(weighted @ basis, np.zeros((count, basis.shape[1])), 1e-8)
        h = np.asarray(ref["symmetric_hessian_eh_bohr2"]) / np.outer(roots, roots)
        _same(weighted @ h @ weighted.T, np.diag(eigenvalues), 1e-9)
        _same(src["reduced_masses_amu"], 1 / np.sum(cart**2, axis=(1, 2)))
    return count


def verify_evidence(saved, proof, modes):
    """Check a single-frequency record and its display convention."""
    if len(modes) != verify_stencils(saved, proof):
        raise InvalidHessian("所存双步长模式数量不符。")
    for j, src in enumerate(saved["stencils"]):
        key = "frequency_cm1" if j == 0 else "check_frequency_cm1"
        _same([mode[key] for mode in modes], src["frequencies_cm1"])
        if j == 0:
            cart = np.asarray(src["mass_normalized_cartesian_modes"])
            peak = np.linalg.norm(cart, axis=2).max(axis=1)
            _same([mode["displacements"] for mode in modes], cart / peak[:, None, None])
    for i, mode in enumerate(modes, 1):
        f, c = mode["frequency_cm1"], mode["check_frequency_cm1"]
        if (
            type(mode["index"]) is not int
            or mode["index"] != i
            or mode["uncertain"] is not uncertain(f, c)
            or mode["delta_cm1"] != abs(f - c)
        ):
            raise InvalidHessian("双步长差值或敏感性判别不一致。")
