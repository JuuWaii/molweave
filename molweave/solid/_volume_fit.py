"""Third-order Birch–Murnaghan interpolation, restricted to the sampled volumes."""

from decimal import Decimal, localcontext

from ._grid_report import EV_PER_EH

GPA_PER_EV_A3 = Decimal("160.2176634")
_SCALE = 20
METHOD = (
    "三阶 Birch–Murnaghan。以 100% 为参考，等权最小二乘拟合 E−Eref 对 "
    "t=20[(Vref/V)^(2/3)−1] 的三次多项式 P。区间内求 P′=0，"
    "V₀=Vref/(1+t/20)^(3/2)，B₀=(4/9)(20+t)²P″/V₀，按 Eh/Å³ 换算为 GPa。"
    "RMS 是各点能量残差平方均值的平方根，单位 meV/原子。使用 60 位十进制中间量。"
)
GUARDS = (
    "保守筛查规则，非通用精度标准。要求唯一内部采样最低点、严格递增的相邻割线斜率、"
    "能量跨度大于 max(10⁻⁸ Eh, 10⁻¹² × 最大 |E|)、RMS 不超过跨度的 3%、"
    "全窗口正曲率、拟合极小点在最低采样点相邻两点之间、0 < B₀ ≤ 10000 GPa。"
    "中央五点最低点在边界时仅评估七点。若中央五点有内部采样最低点但未通过筛查，"
    "或 V₀ 差超过参考体积的 1%，或 B₀ 差超过七点值的 25%，则不报告估计。"
)


def _invalid(reason, rms=None):
    return {
        "valid": False,
        "reason": reason,
        "volume0_a3": None,
        "bulk_modulus_gpa": None,
        "rms_mev_per_atom": rms,
    }


def _coefficients(t, y):
    # These two fixed windows have |t| < 1. Solve the four moment equations
    # with pivoting in Decimal so the ZIP replay does not depend on BLAS.
    moments = [sum(v**j for v in t) if j else len(t) for j in range(7)]
    rows = []
    for i in range(4):
        rhs = sum(e * (v**i if i else 1) for v, e in zip(t, y, strict=True))
        rows.append([*moments[i : i + 4], rhs])
    for j in range(4):
        p = max(range(j, 4), key=lambda k: abs(rows[k][j]))
        rows[j], rows[p] = rows[p], rows[j]
        pivot = Decimal(rows[j][j])
        if not pivot:
            raise ValueError("体积点无法确定独立的三次多项式。")
        rows[j] = [v / pivot for v in rows[j]]
        for k, row in enumerate(rows):
            if k != j:
                factor = row[j]
                rows[k] = [a - factor * b for a, b in zip(row, rows[j], strict=True)]
    return [row[-1] for row in rows]


def _window(volumes, energies, count):
    lowest = min(energies)
    if energies.count(lowest) > 1:
        return _invalid("最低采样能量并列，无法定位唯一极小点。")
    i = energies.index(lowest)
    if i in (0, len(energies) - 1):
        return _invalid("最低采样点在窗口边界，不向区间外推算。")
    span = max(energies) - lowest
    if span <= max(Decimal("1e-8"), max(map(abs, energies)) * Decimal("1e-12")):
        return _invalid("能量变化过小，无法可靠区分曲率。")
    slopes = [
        (energies[j] - energies[j - 1]) / (volumes[j] - volumes[j - 1]) for j in range(1, len(volumes))
    ]
    if any(slopes[j] <= slopes[j - 1] for j in range(1, len(slopes))):
        return _invalid("采样能量随体积的变化不满足严格凸性。")

    center = len(volumes) // 2
    ref = volumes[center]
    t = [_SCALE * ((ref / v) ** (Decimal(2) / 3) - 1) for v in volumes]
    y = [e - energies[center] for e in energies]
    c0, a, b, c = _coefficients(t, y)
    errors = [((c * v + b) * v + a) * v + c0 - e for v, e in zip(t, y, strict=True)]
    rms = (sum(x * x for x in errors) / len(t)).sqrt()
    rms_mev = float(rms * EV_PER_EH * 1000 / count)
    if rms > span * Decimal("0.03"):
        return _invalid("拟合残差超过能量跨度的 3%，估计不稳定。", rms_mev)

    def slope(v):
        return a + v * (2 * b + 3 * c * v)

    # d²E/dV² has the sign of (20+t)P''(t)+(5/2)P'(t). Its minimum
    # over the window occurs at an endpoint or the quadratic's vertex.
    lo, hi = t[-1], t[0]
    probes = [lo, hi]
    if c > 0:
        vertex = -(6 * _SCALE * c + 7 * b) / (27 * c)
        if lo < vertex < hi:
            probes.append(vertex)
    if any((_SCALE + v) * (2 * b + 6 * c * v) + Decimal("2.5") * slope(v) <= 0 for v in probes):
        return _invalid("拟合曲线在窗口内未保持正曲率。", rms_mev)
    if not slope(lo) < 0 < slope(hi):
        return _invalid("拟合窗口内没有唯一的内部极小点。", rms_mev)
    # Bracketed bisection also handles a vanishing cubic coefficient.
    for _ in range(144):
        mid = (lo + hi) / 2
        if slope(mid) < 0:
            lo = mid
        else:
            hi = mid
    root = (lo + hi) / 2
    ratio = 1 + root / _SCALE
    v0 = ref / (ratio * ratio.sqrt())
    bulk = Decimal(4) / 9 * (_SCALE + root) ** 2 * (2 * b + 6 * c * root) / v0
    gpa = bulk * EV_PER_EH * GPA_PER_EV_A3
    if not volumes[i - 1] < v0 < volumes[i + 1]:
        return _invalid("估计极小点偏离最低采样点相邻区间。", rms_mev)
    if not 0 < gpa <= 10000:
        return _invalid("曲率换算值超出本筛查的可信范围。", rms_mev)
    return {
        "valid": True,
        "reason": "窗口内有唯一正曲率极小点。仅作固定分数坐标下的区间估计。",
        "volume0_a3": float(v0),
        "bulk_modulus_gpa": float(gpa),
        "rms_mev_per_atom": rms_mev,
    }


def estimates(records, atom_count):
    """Only called for a complete, verified series, ordered by increasing volume."""
    volumes = [Decimal(str(row["volume_a3"])) for row in records]
    energies = [Decimal(row["energy_eh_printed"]) for row in records]
    if (
        len(records) != 7
        or not all(v.is_finite() and v > 0 for v in volumes)
        or not all(e.is_finite() for e in energies)
        or not all(volumes[i] > volumes[i - 1] for i in range(1, 7))
        or not 1 <= atom_count <= 32
    ):
        raise ValueError("拟合需要完整且严格按体积递增的七点数据。")
    with localcontext() as ctx:
        ctx.prec = 60
        full = _window(volumes, energies, atom_count)
        if not full["valid"]:
            return full, _invalid("七点估计未通过，不单独报告中央五点。")
        inner = _window(volumes[1:-1], energies[1:-1], atom_count)
        if not inner["valid"] and energies.index(min(energies)) not in (1, 5):
            return _invalid("中央五点估计不稳，暂不报告七点估计。", full["rms_mev_per_atom"]), inner
        if inner["valid"] and (
            abs(inner["volume0_a3"] - full["volume0_a3"]) > float(volumes[3]) * 0.01
            or abs(inner["bulk_modulus_gpa"] - full["bulk_modulus_gpa"])
            > full["bulk_modulus_gpa"] * 0.25
        ):
            reason = "两窗口估计差异过大，结果对取样范围敏感。"
            return _invalid(reason, full["rms_mev_per_atom"]), _invalid(
                reason, inner["rms_mev_per_atom"]
            )
        return full, inner
