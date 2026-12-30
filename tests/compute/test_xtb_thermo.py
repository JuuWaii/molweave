"""Independent partition functions, limits and sign checks. No engine or project required."""

import math

import numpy as np
import pytest

from molweave.compute import _rrho

K = 1.380649e-23
NA = 6.02214076e23
H = 6.62607015e-34
MU = 1.66053906892e-27
R = NA * K
WATER = [[0, 0, 0], [0.8, 0.6, 0], [-0.8, 0.6, 0]]
CO = [[0, 0, 0], [1.125, 0, 0]]


def line(i, f, g=None, uncertain=False):
    return {
        "index": i,
        "frequency_cm1": f,
        "check_frequency_cm1": f if g is None else g,
        "uncertain": uncertain,
    }


def analyze(*, t=298.15, p=101.325, sigma=1, linear=True, **args):
    inputs = (
        {"coords": CO, "masses": [12.011, 15.999], "modes": [line(1, 2123.375)]}
        if linear
        else {
            "coords": WATER,
            "masses": [15.999, 1.008, 1.008],
            "modes": [line(1, 1500), line(2, 3510), line(3, 3600)],
        }
    )
    return _rrho.calculate(
        **(inputs | args), linear=linear, temperature_k=t, pressure_kpa=p, symmetry_number=sigma
    )


@pytest.mark.parametrize("linear", [True, False])
@pytest.mark.parametrize(("temperature", "pressure"), [(298.15, 101.325), (93.5, 0.001), (5000, 10000)])
def test_explicit_ideal_gas_partition_function(linear, temperature, pressure):
    # Use log of the *combined* partition function (ground state includes the
    # half quantum) and a symmetric finite derivative of G at constant pressure.
    sigma = 1 if linear else 2
    v = analyze(t=temperature, p=pressure, sigma=sigma, linear=linear)
    assert v["ready"] and v["conditions"]["pressure_pa"] == pressure * 1000
    if linear:
        mass = 12.011 + 15.999
        i = 12.011 * 15.999 / mass * 1.125**2
        inertia = [0, i, i]
        quanta = [H * 29979245800 * 2123.375]
    else:
        mass = 15.999 + 2 * 1.008
        ix = 15.999 * 2 * 1.008 / mass * 0.6**2
        iy = 2 * 1.008 * 0.8**2
        inertia = [ix, iy, ix + iy]
        quanta = [H * 29979245800 * w for w in (1500, 3510, 3600)]
    assert v["moments_amu_angstrom2"] == pytest.approx(inertia, abs=1e-12)
    assert v["mass_amu"] == pytest.approx(mass)

    def gibbs(t):
        wavelength = H / math.sqrt(2 * math.pi * mass * MU * K * t)
        qtrans = K * t / (pressure * 1000 * wavelength**3)
        rot = 8 * math.pi**2 * K * t * MU * 1e-20 / H**2
        qrot = rot * inertia[1] if linear else math.sqrt(math.pi * rot**3 * math.prod(inertia))
        qvib = math.prod(1 / (2 * math.sinh(energy / (2 * K * t))) for energy in quanta)
        return -R * t * math.log(qtrans * qrot * qvib / sigma)

    h = temperature * 1e-5
    s = (gibbs(temperature - h) - gibbs(temperature + h)) / (2 * h)
    g = gibbs(temperature)
    totals = v["totals"]
    assert totals["s_j_mol_k"] == pytest.approx(s, abs=1e-7)
    assert totals["zpe_kj_mol"] == pytest.approx(math.fsum(quanta) * NA / 2000, abs=1e-11)
    assert totals["g_kj_mol"] == pytest.approx(g / 1000, abs=1e-11)
    assert totals["h_kj_mol"] == pytest.approx((g + temperature * s) / 1000, rel=1e-8)
    assert totals["h_kj_mol"] - totals["u_kj_mol"] == pytest.approx(R * temperature / 1000, abs=1e-11)
    assert totals["g_kj_mol"] == pytest.approx(
        totals["h_kj_mol"] - temperature * totals["s_j_mol_k"] / 1000, abs=1e-11
    )
    for key, amount in totals.items():
        assert amount == math.fsum(c[key] for c in v["components"])
    for key in ("zpe_kj_mol", "u_kj_mol", "s_j_mol_k"):
        assert math.fsum(row[key] for row in v["modes"]) == pytest.approx(
            v["components"][2][key], abs=1e-12
        )


def test_continuous_coordinates_and_order_leave_inertia_and_all_corrections_invariant():
    original = analyze(linear=False)
    rotation, _ = np.linalg.qr([[4.0, 1, 2], [0, 2, 1], [1, 1, -3]])
    moved = np.array(WATER)[[2, 0, 1]] @ rotation + [87, -42, 51]
    other = analyze(linear=False, coords=moved, masses=[1.008, 15.999, 1.008])
    assert other["center_of_mass_angstrom"] != original["center_of_mass_angstrom"]
    for key in ("totals", "moments_amu_angstrom2", "rotational_temperatures_k"):
        assert other[key] == pytest.approx(original[key], rel=1e-11)


def test_pressure_and_sigma_enter_entropy_separately_as_logarithms():
    base = analyze()
    for v, factor, index in (
        (analyze(p=100), 100 / 101.325, 0),
        (analyze(p=202.65), 2, 0),
        (analyze(linear=False, sigma=3), 3, 1),
    ):
        ref = analyze(linear=False) if index else base
        for key in ("h_kj_mol", "u_kj_mol", "zpe_kj_mol"):
            assert v["totals"][key] == ref["totals"][key]
        for i, part in enumerate(v["components"]):
            change = part["s_j_mol_k"] - ref["components"][i]["s_j_mol_k"]
            assert change == pytest.approx(-R * math.log(factor) if i == index else 0, abs=1e-11)
        assert v["totals"]["g_kj_mol"] - ref["totals"]["g_kj_mol"] == pytest.approx(
            R * 298.15 * math.log(factor) / 1000, abs=1e-12
        )


def test_linear_three_atoms_and_low_temperature_underflow():
    rows = [line(i + 1, f) for i, f in enumerate([420, 420, 1400, 2400])]
    params = {
        "coords": [[-1.2, 0, 0], [0, 0, 0], [1.2, 0, 0]],
        "masses": [15.999, 12.011, 15.999],
        "sigma": 2,
        "p": 0.001,
        "modes": rows,
    }
    v = analyze(t=2, **params)
    assert v["ready"] and v["warnings"] and len(v["rotational_temperatures_k"]) == 1
    assert v["modes"][-1]["s_j_mol_k"] == 0
    assert v["components"][2]["zpe_kj_mol"] == v["components"][2]["u_kj_mol"]
    for unsupported in (
        analyze(t=1),
        analyze(t=1, **params),
        analyze(linear=False, coords=[[0, 0, 0], [1, 0, 0], [-1, 0.01, 0]]),
    ):
        assert unsupported["blockers"] and not unsupported["ready"] and unsupported["totals"] is None
        assert any("转动" in note for note in unsupported["blockers"])


def test_two_signed_spectra_thresholds_and_no_repair():
    for f, g, uncertain, message in (
        (-200, -200, False, "虚频"),
        (100, -100, True, "符号"),
        (0, 0, True, "零频"),
        (99.999, 100, True, "低正频"),
        (100, 99.999, True, "低正频"),
        (100, 105.001, True, "步长差"),
        (1000, 1010.001, True, "步长差"),
    ):
        v = analyze(modes=[line(1, f, g, uncertain)])
        assert not v["ready"] and not v["components"] and v["totals"] is None
        (row,) = v["modes"]
        assert row["frequency_cm1"] == f and row["check_frequency_cm1"] == g
        assert message in str(row["issues"]) and row["zpe_kj_mol"] is row["s_j_mol_k"] is None
    assert analyze(modes=[line(1, 100, 105)])["totals"] == analyze(modes=[line(1, 100)])["totals"]
    assert analyze(modes=[line(1, 1000, 1010)])["ready"]


def test_invalid_inputs_are_never_dropped_or_rounded():
    for params in (
        {"masses": [0, 1]},
        {"masses": [math.inf, 1]},
        {"masses": [1]},
        {"coords": [[0, 0, 0]] * 2},
        {"coords": [[math.nan, 1, 0], [1, 0, 0]]},
        {"linear": False, "coords": [[0, 0, 0], [1, 0, 0], [-1, 1e-5, 0]]},
        {"linear": False, "coords": [[0, 0, 0], [1, 0, 0], [-1, 0, 0]]},
        {"modes": []},
        {"modes": [line(2, 1000)]},
        {"modes": [line(1, 50)]},
        {"modes": [line(1, float("nan"))]},
        {"modes": [line(1, 123, math.inf)]},
        {"t": True},
        {"t": 0},
        {"t": 5000.01},
        {"p": 0},
        {"p": 10000.01},
        {"p": math.inf},
        {"sigma": 1.5},
        {"sigma": True},
        {"sigma": 0},
        {"sigma": 3},
        {"linear": False, "sigma": 121},
    ):
        with pytest.raises(ValueError):
            analyze(**params)
