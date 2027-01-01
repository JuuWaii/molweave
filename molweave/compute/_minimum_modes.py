"""Two-step local curvature checks for relaxed path endpoints, without a bond model."""

import numpy as np

from . import _harmonic

SOFT = 100.0
SEPARATION = 5.0
OVERLAP = 0.95
ABSOLUTE = 5.0
RELATIVE = 0.01

VERDICTS = {
    "positive": "双步长均为可靠正曲率，支持局部极小值附近的判断。",
    "negative": "存在可重复的显著负曲率，暂不支持局部极小值。",
    "uncertain": "有软模或数值不稳，暂不能判断局部极小值。",
}


def _groups(fine, coarse):
    """Join touching frequency intervals. Inside a block compare spans, not columns."""
    start = 0
    for j in range(1, len(fine)):
        gap = min(fine[j], coarse[j]) - max(fine[j - 1], coarse[j - 1])
        if gap >= SEPARATION:
            yield start, j
            start = j
    yield start, len(fine)


def _display(v):
    return (v / np.linalg.norm(v, axis=1).max()).tolist()


def diagnose(proof):
    projection = proof["projection"]
    masses = np.array(proof["masses_amu"])
    count = 3 * len(masses) - projection["rigid_modes"]
    spectra = []
    vectors = []
    weighted = []
    for block in proof["stencils"]:
        f = np.array(block["frequencies_cm1"])
        v = np.array(block["mass_normalized_cartesian_modes"])
        if (
            f.shape != (count,)
            or not np.isfinite(f).all()
            or np.any(np.diff(f) < 0)
            or v.shape != (count, len(masses), 3)
            or not np.isfinite(v).all()
        ):
            raise _harmonic.InvalidHessian("末态振动数量、波数顺序或向量异常。")
        w = (v * np.sqrt(masses)[None, :, None]).reshape(count, -1)
        if (
            not np.allclose(w @ w.T, np.eye(count), rtol=0, atol=1e-9)
            or np.max(abs(w @ projection["mass_weighted_rigid_basis_columns"])) > 1e-8
        ):
            raise _harmonic.InvalidHessian("末态振型正交性或平移转动投影不符。")
        # Check the returned, mass-normalized modes in Cartesian coordinates
        # against the projected Hessian, independently of the internal basis.
        roots = np.sqrt(np.repeat(masses, 3))
        h = np.asarray(block["symmetric_hessian_eh_bohr2"]) / np.outer(roots, roots)
        values = np.sign(f) * (f / _harmonic.CM1) ** 2
        if not np.allclose(w @ h @ w.T, np.diag(values), rtol=1e-10, atol=1e-9):
            raise _harmonic.InvalidHessian("末态本征值与投影后的质量加权 Hessian 不符。")
        spectra.append(f)
        vectors.append(v)
        weighted.append(w)
    fine, coarse = spectra
    modes, reasons = [], []
    for left, right in _groups(fine, coarse):
        interval = slice(left, right)
        a, b = fine[interval], coarse[interval]
        # Minimum singular value = cosine of the largest principal angle.
        # This also reduces to absolute mass-weighted overlap for a singleton.
        cross = weighted[0][interval] @ weighted[1][interval].T
        overlap = min(1.0, float(np.linalg.svd(cross, compute_uv=False)[-1]))
        issues = []
        if np.any(np.minimum(abs(a), abs(b)) < SOFT):
            issues.append("至少一档有低于 100 cm⁻¹ 的软模（按绝对值，含近零）")
        if not (np.all((a > 0) & (b > 0)) or np.all((a < 0) & (b < 0))):
            issues.append("两档或组内符号不一致，或出现零频")
        if np.any(abs(a - b) > np.maximum(ABSOLUTE, RELATIVE * abs(a))):
            issues.append("按升序比较，波数差超过 5 cm⁻¹ 和细步长波数绝对值的 1%")
        if overlap < OVERLAP:
            issues.append("质量加权振动子空间重合不足 0.95，可能发生换序或混合")
        status = "uncertain" if issues else "positive" if a[0] > 0 else "negative"
        label = f"{left + 1}–{right}" if right - left > 1 else str(right)
        if status != "positive":
            reasons.append(
                f"第 {label} 模" + ("，" + "，".join(issues) if issues else "有显著负曲率") + "。"
            )
        for k in range(left, right):
            modes.append(
                {
                    "index": k + 1,
                    "frequency_cm1": float(fine[k]),
                    "coarse_cm1": float(coarse[k]),
                    "delta_cm1": float(abs(fine[k] - coarse[k])),
                    "vector": _display(vectors[0][k]),
                    "coarse_vector": _display(vectors[1][k]),
                    "group": [left + 1, right],
                    "overlap": overlap,
                    "stable": not issues,
                    "status": status,
                    "reasons": issues,
                }
            )
    labels = {m["status"] for m in modes}
    status = next(k for k in ("negative", "uncertain", "positive") if k in labels)
    return {
        "rigid_modes": projection["rigid_modes"],
        "linear": projection["linear"],
        "negative_counts": [int((f < 0).sum()) for f in spectra],
        "soft_counts": [int((abs(f) < SOFT).sum()) for f in spectra],
        "lowest_cm1": [float(f[0]) for f in spectra],
        "status": status,
        "verdict": VERDICTS[status],
        "reasons": reasons,
        "modes": modes,
    }


def analyze(job, gradients):
    _, proof = _harmonic.analyze(job, gradients)
    return diagnose(proof), proof
