"""Powder diffraction on an explicit 3D unit cell. No symmetry expansion or fitted profile."""

import itertools
import math

from . import periodic_images as lattice
from .periodic_images import Unsupported, _dot
from .visual.formats import NUMBERS

MAX_ATOMS = 256
MAX_SPECIES = 16
MAX_REFLECTIONS = 8192
MAX_WORK = 500_000
MAX_BOX = 300_000
GROUP_WIDTH = 1e-7
CANCELLATION = 1e-8
WEAK = 0.01
SCHEMA = "molweave.xrd.v1"

LIMITATIONS = [
    "只按输入三维晶胞、完整占位和给出的全部原子计算。请排除薄板、真空层、无序或未展开的不对称单元。",
    "省略原点，正负指标都计入。按 2θ 与组首相差不超过 10⁻⁷° 并组，等角未必对称等价。重数已计入，勿再乘一次。",
    "逐元素相位和的模均不超过对应原子数的 10⁻⁸ 才标相消。微小位移、输入精度会影响相消与分组。",
    "未计热运动、异常或多重散射、LP 校正、择优取向和仪器展宽。不能据此唯一鉴相、判断纯度或验证实验。",
]


def _check_spacing(vectors, xyz, normals, det, scale):
    # Search short periodic contacts with complete bounds even for skew axes.
    # A duplicate position cannot be treated as two fully occupied sites.
    guard = math.ceil(0.35 * scale)
    count = 0
    spans = [math.isqrt(guard**2 * _dot(n, n)) for n in normals]
    for i, center in enumerate(xyz):
        for j in range(i + 1):
            delta = lattice._plus(xyz[j], -1, center)
            box = [
                lattice._interval(_dot(delta, n), r, det) for n, r in zip(normals, spans, strict=True)
            ]
            count += math.prod(map(len, box))
            if count > MAX_BOX:
                raise Unsupported("近接触检查超过 30 万项。请检查晶胞单位和倾斜程度。")
            for h, k, l, _ in lattice._inside(vectors, delta, box, guard**2):
                if i != j or (h, k, l) != (0, 0, 0):
                    raise Unsupported(
                        "发现重复占位或周期原子间距不超过 0.35 Å。请核对完整占位、坐标与单位。"
                    )


def _vector(index, rows):
    return tuple(_dot(index, col) for col in zip(*rows, strict=True))


def _check_gaps(frac, normals, det, scale):
    # A long empty interval normal to a low-index lattice plane is evidence
    # against assuming a bulk model. Its absence does not establish bulk.
    for index in itertools.product(range(-3, 4), repeat=3):
        if index <= (0, 0, 0) or math.gcd(*index) != 1:
            continue
        g = _vector(index, normals)
        if _dot(g, g) * (8 * scale) ** 2 > det**2:
            continue
        heights = sorted(_dot(index, site) % det for site in frac)
        largest = max(b - a for a, b in itertools.pairwise([*heights, heights[0] + det]))
        if largest**2 >= (8 * scale) ** 2 * _dot(g, g):
            raise Unsupported("低指数晶面法向存在至少 8 Å 的空隙，可能有真空层。请先核对三维体相晶胞。")


def _sphere(vectors, normals, scale, det, wavelength, low, high, atoms):
    """For every admissible g, |h_i|=|g·a_i| <= |g| |a_i|. Never limit hkl by d along one axis."""
    # Padding only widens the prefilter. Square norms are compared as integers.
    radius = 2 * math.sin(math.radians(high / 2)) / wavelength + 1e-11
    num, den = radius.as_integer_ratio()
    bounds = [math.isqrt((_dot(v, v) * num**2) // (den * scale) ** 2) for v in vectors]
    if math.prod(2 * n + 1 for n in bounds) > MAX_BOX:
        raise Unsupported("倒易格点包围盒超过 30 万项。请降低最大 2θ、增大波长或采用等价小晶胞。")
    upper = (num * det) ** 2 // (den * scale) ** 2
    found = []
    for hkl in itertools.product(*(range(n, -n - 1, -1) for n in bounds)):
        if hkl == (0, 0, 0):
            continue
        g = _vector(hkl, normals)
        norm = _dot(g, g)
        if norm > upper:
            continue
        s2 = (norm * scale**2) / (4 * det**2)
        angle = round(math.degrees(math.asin(wavelength * math.sqrt(s2))) * 2, 12)
        if low <= angle <= high:
            found.append((norm, hkl, angle, s2))
            if len(found) > MAX_REFLECTIONS or len(found) * atoms > MAX_WORK:
                raise Unsupported("窗口超过 8192 条反射或原子×反射数超过 50 万。请缩小角度窗口。")
    # Stable order on exact norms; prefer positive indices in exact ties.
    return sorted(found, key=lambda r: r[0])


def _phase(residue, det):
    # Reduce modulo 1 in integer arithmetic *before* conversion to radians.
    # Exact quarter turns include conventional fcc and diamond basis phases.
    quadrant, numerator = divmod(residue * 4 + det // 2, det)
    angle = (numerator - det // 2) / det * (math.pi / 2)
    c, s = math.cos(angle), math.sin(angle)
    return ((c, s), (-s, c), (-c, -s), (s, -c))[quadrant % 4]


def _species(hkl, group, det):
    vals = [_phase(_dot(hkl, point) % det, det) for point in group]
    return [math.fsum(x) for x in zip(*vals, strict=True)]


def _groups(reflections):
    peaks = []
    for row in reflections:
        angle = row["two_theta"]
        if not peaks or angle - peaks[-1]["two_theta"] > GROUP_WIDTH:
            peaks.append(
                {
                    "index": len(peaks) + 1,
                    "two_theta": angle,
                    "d": row["d"],
                    "multiplicity": 0,
                    "cancelled_count": 0,
                    "status": "candidate",
                    "sum_f2": None,
                    "relative": None,
                }
            )
        peak = peaks[-1]
        peak["multiplicity"] += 1
        peak["cancelled_count"] += int(row["cancelled"])
        row["peak_index"] = peak["index"]
    for peak in peaks:
        if peak["cancelled_count"] == peak["multiplicity"]:
            peak["status"] = "cancelled"
    return peaks


def geometry(cell, atoms, wavelength, two_theta_min, two_theta_max):
    """Return every hkl and per-species complex phase sum, no inferred intensities."""
    if not (0.5 <= wavelength <= 3 and 0 <= two_theta_min < two_theta_max <= 165):
        raise Unsupported("单色波长须在 0.5–3 Å，2θ 的起止角须在 0–165° 内且递增。")
    if not 1 <= len(atoms) <= MAX_ATOMS:
        raise Unsupported("粉末衍射限 1–256 个显式原子。请核对是否可用更小的完整晶胞。")
    elements = list(dict.fromkeys(a["element"] for a in atoms))
    if len(elements) > MAX_SPECIES or not all(e in NUMBERS for e in elements):
        raise Unsupported("单个晶胞限 16 种明确的元素。")
    positions = [[a[k] for k in "xyz"] for a in atoms]
    scale, vectors, xyz = lattice._scaled(cell, positions)
    normals, det = lattice._dual(vectors, scale)
    for point in xyz:
        lattice._offset(point, normals, det)
    frac = [[_dot(point, n) for n in normals] for point in xyz]
    _check_gaps(frac, normals, det, scale)
    _check_spacing(vectors, xyz, normals, det, scale)
    rows = _sphere(vectors, normals, scale, det, wavelength, two_theta_min, two_theta_max, len(atoms))
    groups = {e: [] for e in elements}
    sites = []
    for i, (atom, point, f) in enumerate(zip(atoms, positions, frac, strict=True), 1):
        groups[atom["element"]].append(f)
        sites.append(
            {"index": i, "element": atom["element"], "xyz": point, "fractional": [u / det for u in f]}
        )
    counts = list(map(len, groups.values()))
    reflections = []
    for _, hkl, angle, s2 in rows:
        phase = [_species(hkl, g, det) for g in groups.values()]
        cancelled = all(math.hypot(*p) <= CANCELLATION * n for p, n in zip(phase, counts, strict=True))
        reflections.append(
            {
                "hkl": list(hkl),
                "two_theta": angle,
                "d": 0.5 / math.sqrt(s2),
                "s2": s2,
                "phase": phase,
                "cancelled": cancelled,
                "f0": None,
                "f": None,
                "f2": None,
            }
        )
    peaks = _groups(reflections)
    cancelled_count = sum(r["cancelled"] for r in reflections)
    warnings = []
    if not rows:
        warnings.append("该角度窗口没有非零倒易格点。可扩大窗口或缩短波长再核对。")
    elif cancelled_count == len(rows):
        warnings.append("本窗口所有候选均按元素相消。请扩大窗口，不将舍入残差归一为峰。")
    return {
        "schema": SCHEMA,
        "mode": "geometry",
        "gemmi_version": None,
        "cell": cell,
        "volume": det / scale**3,
        "atom_count": len(atoms),
        "atoms": sites,
        "elements": elements,
        "element_counts": counts,
        "wavelength": wavelength,
        "two_theta_min": two_theta_min,
        "two_theta_max": two_theta_max,
        "reflection_count": len(rows),
        "peak_count": len(peaks),
        "cancelled_count": cancelled_count,
        "peaks": peaks,
        "reflections": reflections,
        "warnings": warnings,
    }


def weight(data, factors):
    """Decorate a fresh pattern with verified neutral IT92 values for each actual s²."""
    rows = data["reflections"]
    if not rows or data["mode"] != "geometry":
        raise Unsupported("请重新预览包含几何候选的窗口。")
    for row in rows:
        f0 = factors[row["s2"]]
        real, imag = zip(*row["phase"], strict=True)
        f = [math.fsum(x * y for x, y in zip(f0, part, strict=True)) for part in (real, imag)]
        row.update(f0=f0, f=f, f2=f[0] * f[0] + f[1] * f[1])
    start = 0
    maximum = 0.0
    for peak in data["peaks"]:
        end = start + peak["multiplicity"]
        value = math.fsum(r["f2"] for r in rows[start:end])
        peak["sum_f2"] = value
        if peak["status"] != "cancelled":
            maximum = max(maximum, value)
        start = end
    for peak in data["peaks"]:
        if not maximum:
            if peak["status"] != "cancelled":
                peak["status"] = "weak"
        elif peak["status"] == "cancelled":
            peak["relative"] = 0.0
        else:
            peak["relative"] = 100 * (peak["sum_f2"] / maximum)
            peak["status"] = "weak" if peak["relative"] < WEAK else "weighted"
    if maximum == 0 and data["cancelled_count"] < len(rows):
        data["warnings"].append("非相消组的计算权重均为零，不能归一。")
    data.update(mode="it92", gemmi_version="0.7.5")


def replay_geometry(data, stored):
    """After exact file/hash verification, account for platform libm differences only.

    Rederive every hkl, d, s² and classification. Accept the original last
    decimal of a rounded angle and last bits of sin/cos, then use those
    exact values again for the grouping and all factor arithmetic.
    """
    counts = data["element_counts"]
    for row, prior in zip(data["reflections"], stored["reflections"], strict=True):
        angle = prior["two_theta"]
        if (
            type(angle) is not float
            or not data["two_theta_min"] <= angle <= data["two_theta_max"]
            or abs(angle - row["two_theta"]) > 1.1e-12
            or round(angle, 12) != angle
        ):
            raise ValueError
        for current, old, n in zip(row["phase"], prior["phase"], counts, strict=True):
            if type(old) is not list or any(
                type(y) is not float or not abs(x - y) <= 2e-15 * n
                for x, y in zip(current, old, strict=True)
            ):
                raise ValueError
        row.update(two_theta=angle, phase=prior["phase"])
    data["peaks"] = _groups(data["reflections"])
    if data["peak_count"] != len(data["peaks"]):
        raise ValueError
