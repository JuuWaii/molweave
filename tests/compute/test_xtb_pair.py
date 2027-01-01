"""Check signs and conditioning independently of the project replay tests."""

import math
from copy import deepcopy
from xml.etree import ElementTree as ET

import pytest

from molweave.compute import _rrho, _rrho_pair
from molweave.xtb_thermo_export import signed_chart

R = 8.31446261815324
T = 298.15


def reviewed(run, *, p=101.325, sigma=2, length=1.15, energy=-10.0, wave=1200):
    coords = [[0, 0, 0], [length, 0, 0]]
    v = _rrho.calculate(
        coords=coords,
        masses=[14.007] * 2,
        linear=True,
        temperature_k=T,
        pressure_kpa=p,
        symmetry_number=sigma,
        modes=[
            {
                "index": 1,
                "frequency_cm1": wave,
                "check_frequency_cm1": wave,
                "uncertain": abs(wave) < 100,
            }
        ],
    )
    v.update(
        atoms=[{"element": "N", "xyz_angstrom": xyz, "mass_amu": 14.007} for xyz in coords],
        mass_source="original",
        constants=_rrho.CONSTANTS,
        source={
            "run_id": run,
            "method": "GFN2-xTB",
            "basis": "parameters",
            "tblite_version": "0.8.0",
            "charge": 0,
            "multiplicity": 1,
            "medium": "gas",
            "source_precision": "tight",
            "steps_angstrom": [0.005, 0.01],
            "electronic_temperature_k": 300,
            "accuracy": 0.0001,
            "max_iter": 250,
            "relaxation_force_threshold_eh_bohr": 0.0001,
            "energy_eh": energy,
        },
    )
    return v


def differences(a, b):
    pair = _rrho_pair.compare(a, b)
    assert pair["ready"] and pair["direction"] == "B-A"
    return {x["key"]: x["delta"] for x in pair["rows"]}


def test_same_pressure_cancels_and_rotational_term_is_analytic():
    # For a linear rotor I ∝ length², changing sigma 2 -> 1 doubles qrot.
    entropy = R * math.log(2 * (1.21 / 1.15) ** 2)
    previous = None
    for pressure in (0.001, 100, 101.325, 10000):
        a = reviewed("a", p=pressure)
        b = reviewed("b", p=pressure, length=1.21, sigma=1, energy=-9.999)
        d = differences(a, b)
        assert d["model_eh"] == 0.001
        assert d["model"] == pytest.approx(2.62549964)
        assert d["s"] == pytest.approx(entropy, abs=1e-12)
        assert d["zpe"] == d["u"] == d["h"] == 0
        assert d["model_zpe"] == d["model_u"] == d["model_h"] == d["model"]
        assert d["minus_ts"] == d["g"] == pytest.approx(-T * entropy / 1000)
        assert d["model_g"] == pytest.approx(2.62549964 - T * entropy / 1000)
        assert differences(b, a) == {k: -v for k, v in d.items()}
        if previous:
            assert d == previous
        previous = d


def test_unrounded_energy_and_vibrational_change_never_double_count_zpe():
    a = reviewed("a", energy=-150.00000000000003)
    b = reviewed("b", energy=-150.0)
    d = differences(a, b)
    assert d["model_eh"] == 3e-14 and d["model_g"] == 7.87649892e-11
    b = reviewed("b", wave=1945, energy=-150)
    d = differences(a, b)
    assert d["zpe"] == pytest.approx(
        (1945 - 1200) * 6.62607015e-34 * 29979245800 * 6.02214076e23 / 2000
    )
    assert d["h"] == pytest.approx(d["u"])
    for k in ("zpe", "h", "u", "g"):
        assert d["model_" + k] == pytest.approx(d["model"] + d[k], abs=1e-12)
    assert d["model_g"] == pytest.approx(d["model_h"] - T * d["s"] / 1000, abs=1e-12)


def test_equal_points_different_order_and_zero_span_chart():
    a, b = reviewed("a"), reviewed("b")
    b["atoms"].reverse()
    v = _rrho_pair.compare(a, b)
    assert v["identical_geometry"] and v["warnings"]
    assert not any(differences(a, b).values())
    b["atoms"][0]["xyz_angstrom"] = [3, 5.15, 2]
    b["atoms"][1]["xyz_angstrom"] = [3, 4, 2]
    moved = _rrho_pair.compare(a, b)
    assert not moved["identical_geometry"] and "镜像" in str(moved["warnings"])
    chart = ET.fromstring(signed_chart([("A", 0), ("B", 0)], "0"))
    assert all(float(r.attrib["width"]) == 0 for r in chart.findall(".//rect"))
    tiny = ET.fromstring(signed_chart([("one", -1e-310), ("two", 1e-310)], "tiny"))
    left, right = tiny.findall(".//rect")
    assert float(left.attrib["x"]) < 364 == float(right.attrib["x"])
    assert float(left.attrib["width"]) == float(right.attrib["width"]) == 346


def test_same_formula_cannot_override_masses_charge_protocol_or_a_bad_mode():
    a = reviewed("a")
    for k in (*_rrho_pair.PROTOCOL, "charge", "multiplicity", "run_id"):
        b = reviewed("b")
        b["source"][k] = "a" if k == "run_id" else None
        with pytest.raises(_rrho_pair.Incompatible):
            differences(a, b)
    for k in ("temperature_k", "pressure_kpa"):
        b = reviewed("b")
        b["conditions"][k] += 1
        with pytest.raises(_rrho_pair.Incompatible):
            differences(a, b)
    b = reviewed("b")
    b["atoms"][0]["mass_amu"] = 15.0
    with pytest.raises(_rrho_pair.Incompatible):
        differences(a, b)
    for wave in (-300, 0, 56):
        b = reviewed("b", wave=wave)
        before = deepcopy(b)
        v = _rrho_pair.compare(a, b)
        assert v["blockers"] and not v["ready"] and v["rows"] == []
        assert b == before
    b = reviewed("b", energy=math.inf)
    with pytest.raises(ValueError):
        differences(a, b)
