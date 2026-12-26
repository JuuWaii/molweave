"""Independent analytic EOS and noisy least-squares checks. No physical observations."""

from decimal import Decimal, localcontext

import numpy as np
import pytest

from molweave.solid._volume_fit import estimates

EV = 27.211386245981
GPA = 160.2176634


def curve(v0, gpa, derivative, ref=160.103007):
    # Generate E(V) directly in V0, B0, B' form, without the implementation's
    # shifted reference, coefficient solver, stationary-point or curvature code.
    with localcontext() as ctx:
        ctx.prec = 50
        v0 = Decimal(str(v0))
        b0 = Decimal(str(gpa)) / Decimal(str(EV)) / Decimal(str(GPA))
        rows = []
        for pct in range(94, 107, 2):
            v = Decimal(str(ref)) * pct / 100
            strain = (v0 / v) ** (Decimal(2) / 3) - 1
            e = -Decimal("231.9876") + 9 * b0 * v0 / 16 * strain**2 * (2 + (derivative - 4) * strain)
            rows.append({"volume_a3": float(v), "energy_eh_printed": f"{e:.22f}"})
    return rows


@pytest.mark.parametrize(
    ("v0", "gpa", "derivative"), [(160.103007, 100, 4), (162.84, 82, 5), (157.2, 240, 3)]
)
def test_exact_third_order_analytic_data(v0, gpa, derivative):
    obs = curve(v0, gpa, derivative)
    for result in estimates(obs, 8):
        assert result["valid"]
        assert result["volume0_a3"] == pytest.approx(v0, abs=1e-10)
        assert result["bulk_modulus_gpa"] == pytest.approx(gpa, abs=1e-9)
        assert result["rms_mev_per_atom"] < 1e-11


def test_independent_noisy_cubic_and_per_atom_residual():
    obs = curve(162, 114, 6)
    obs[1]["energy_eh_printed"] = str(Decimal(obs[1]["energy_eh_printed"]) + Decimal("0.000013"))
    for result, subset in zip(estimates(obs, 8), [obs, obs[1:-1]], strict=True):
        v = np.array([r["volume_a3"] for r in subset])
        e = np.array([float(r["energy_eh_printed"]) for r in subset])
        # Independent coordinates V^(-2/3) and numpy's SVD-based fit.
        x = v ** (-2 / 3)
        y = e - e.min()
        p = np.poly1d(np.polyfit(x, y, 3))
        roots = [r for r in p.deriv().r if x.min() < r < x.max()]
        assert len(roots) == 1 and result["valid"]
        x0 = roots[0]
        volume = x0 ** (-1.5)
        modulus = volume * p.deriv(2)(x0) * ((-2 / 3) * volume ** (-5 / 3)) ** 2 * EV * GPA
        rms = np.sqrt(np.mean((y - p(x)) ** 2)) * EV * 1000 / 8
        assert result["volume0_a3"] == pytest.approx(volume, abs=1e-8)
        assert result["bulk_modulus_gpa"] == pytest.approx(modulus, abs=1e-7)
        assert result["rms_mev_per_atom"] == pytest.approx(rms, abs=1e-9)


def test_report_seven_but_not_inner_window_with_boundary_minimum():
    full, five = estimates(curve(166.3, 140, 4), 8)
    assert full["valid"] and full["volume0_a3"] == pytest.approx(166.3)
    assert not five["valid"] and "边界" in five["reason"]
    assert five["volume0_a3"] is five["bulk_modulus_gpa"] is None


@pytest.mark.parametrize(
    ("es", "reason"),
    [
        ([7, 6, 5, 4, 3, 2, 1], "边界"),
        ([0, 1, 2, 3, 4, 5, 6], "边界"),
        ([6, 4, 1, 1, 3, 5, 7], "并列"),
        ([0] * 7, "并列"),
        ([4, 2, 3, 0, 1, 2, 4], "凸性"),
        ([9e-10, 4e-10, 1e-10, 0, 1e-10, 4e-10, 9e-10], "过小"),
        ([12, 4, 1, 0, 1, 4, 12], "残差"),
        ([0, -10, -18, -24, -21, -13, 10], "正曲率"),
        ([0, -12, -21, -22, -14, -3, 15], "敏感"),
        ([10, 5, 2, 0, 1, 4, 8], "中央五点估计不稳"),
    ],
)
def test_no_inference_when_sampled_series_is_unsafe(es, reason):
    rows = [
        {"volume_a3": v, "energy_eh_printed": str(-10 + e / 10000)}
        for v, e in zip(range(94, 107, 2), es, strict=True)
    ]
    result = estimates(rows, 8)
    assert reason in result[0]["reason"]
    for fit in result:
        assert not fit["valid"] and fit["reason"]
        assert fit["volume0_a3"] is fit["bulk_modulus_gpa"] is None


def test_absurd_curvature_is_not_reported():
    seven, five = estimates(curve(160, 15000, 4), 2)
    assert not seven["valid"] and not five["valid"]
    assert "可信范围" in seven["reason"]


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("volume_a3", 0),
        ("volume_a3", float("nan")),
        ("volume_a3", 1000),
        ("energy_eh_printed", "NaN"),
        ("energy_eh_printed", "Infinity"),
    ],
)
def test_reject_nonfinite_or_disordered_series(field, value):
    rows = curve(160, 100, 4)
    rows[1][field] = value
    with pytest.raises(ValueError):
        estimates(rows, 2)
