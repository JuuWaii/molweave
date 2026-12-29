"""Independent teaching numbers only. No native Gaussian execution or vendor fixtures."""

import math
from hashlib import sha256

import pytest

from molweave import g09_pair, g09_thermo, g09_vibrations
from molweave.compute import _g09_thermo as reader
from molweave.compute import _g09_vibrations
from tests.compute.test_g09_vibrations import linear

LESSON = g09_thermo._EXAMPLES["lesson"]
# Invented linear triatomic, T=350 K, 2 atm. Calculated independently using
# a rotor with I=2*m*r² and oscillator partition functions; no auxiliary rows.
LINEAR = (
    linear()
    .replace(b"SYNTHETIC STRUCTURE", b"MOLWEAVE SYNTHETIC EXAMPLE")
    .replace(b"-180.00 ", b"-180.000000000 ")
    .replace(b"Atom 1 has", b"Temperature 350.000 Kelvin. Pressure 2.00000 Atm.\nAtom 1 has")
    .replace(
        b"Normal termination",
        b"""Rotational symmetry number 2.
Rotational temperature (Kelvin) 0.56346
Zero-point correction= 0.009819 (Hartree/Particle)
Thermal correction to Energy= 0.013290
Thermal correction to Enthalpy= 0.014398
Thermal correction to Gibbs Free Energy= -0.014544
Sum of electronic and zero-point Energies= -179.990181
Sum of electronic and thermal Energies= -179.986710
Sum of electronic and thermal Enthalpies= -179.985602
Sum of electronic and thermal Free Energies= -180.014544
E (Thermal) CV S
KCal/Mol Cal/Mol-Kelvin Cal/Mol-Kelvin
Total 8.339 8.104 51.889
Electronic 0.000 0.000 0.000
Translational 1.043 2.981 36.689
Rotational 0.696 1.987 13.391
Vibrational 6.601 3.136 1.809
Normal termination""",
    )
)


def test_measured_lines_precision_and_common_scf_without_replacing_totals():
    raw = b"\xef\xbb\xbf" + LESSON.replace(b"\n", b"\r\n")
    v = reader.parse(raw)
    assert v["source_sha256"] == sha256(raw).hexdigest() and v["synthetic"]
    assert (v["method"], v["scf_method"], v["multiplicity"], v["linear"]) == ("HF", "RHF", 1, False)
    lines = raw.decode("utf-8-sig").splitlines()
    for k, t in zip(
        ("scf", "temperature", "pressure", "symmetry"),
        ("-74.003236549", "298.150", "1.00000", "2."),
        strict=True,
    ):
        assert v[k]["value"] == float(t) and t == v[k]["printed"] and t in lines[v[k]["line"] - 1]
    assert [t["key"] for t in v["terms"]] == ["zpe", "e", "h", "g"]
    for t in v["terms"]:
        for k in ("correction", "total"):
            assert t[k]["printed"] in lines[t[k]["line"] - 1]
        assert t["correction_kj_mol"] == pytest.approx(t["correction"]["value"] * 2625.49964)
    assert [t["total"]["printed"] for t in v["terms"]] == [
        "-73.986417",
        "-73.982811",
        "-73.981866",
        "-74.005137",
    ]
    assert v["terms"][-1]["correction"]["printed"] == "-0.001900"
    checks = {c["key"]: c for c in v["checks"]}
    for c in [*v["checks"], *v["supplemental"]]:
        assert (
            c["ok"]
            and abs(c["delta"]) <= c["tolerance"]
            and all(1 <= i <= len(lines) for i in c["lines"])
        )
        assert c["left"] - c["right"] == pytest.approx(c["delta"], abs=2e-10)
    assert checks["total_h"]["delta"] == pytest.approx(0.000000549)
    assert checks["total_h"]["tolerance"] == pytest.approx(0.0000010005)
    assert checks["sum_cv"]["tolerance"] == 0.0025
    assert checks["sum_energy"]["delta"] == -0.001
    assert checks["total_rt"]["right"] == pytest.approx(8.314462618 * 298.15 / 1000)
    assert checks["correction_ts"]["right"] == pytest.approx(298.15 * 48.977 * 4.184 / 1000)
    assert checks["thermal_energy"]["left"] == 12.817
    assert checks["thermal_energy"]["right"] == pytest.approx(0.020426 * 2625.49964 / 4.184)
    # Independent rounding of SCF, correction and total can straddle two adjacent last digits.
    assert (
        reader.parse(LESSON.replace(b"-73.981866", b"-73.981867"))["terms"][2]["total"]["printed"]
        == "-73.981867"
    )
    with pytest.raises(reader.InvalidThermo, match="容许"):
        reader.parse(LESSON.replace(b"-73.981866", b"-73.981865"))


@pytest.mark.parametrize("raw,linear_case", [(LESSON, False), (LINEAR, True)])
def test_rebuild_rrho_and_distinguish_degenerate_modes(raw, linear_case):
    v = reader.parse(raw)
    assert v["linear"] is linear_case and v["mode_count"] == 3 * v["atom_count"] - (
        5 if linear_case else 6
    )
    assert v["low_count"] == int(not linear_case)
    assert v["components"][3]["cv"]["value"] == pytest.approx(
        (1 if linear_case else 1.5) * 8.314462618 / 4.184, abs=0.0005
    )
    if linear_case:
        assert v["components"][2]["entropy"]["printed"] == "36.689"
        assert v["modes"][0]["frequency_cm1"] == v["modes"][1]["frequency_cm1"]
        assert v["modes"][0]["line"] < v["modes"][-1]["line"]
    zpe = entropy = 0.0
    for i, m in enumerate(v["modes"], 1):
        assert m["index"] == i and m["frequency_printed"] in raw.decode().splitlines()[m["line"] - 1]
        theta = 1.4387768775 * m["frequency_cm1"]
        x = theta / v["temperature"]["value"]
        occupation = 1 / math.expm1(x)
        # Equivalent independent Bose-oscillator entropy representation.
        s = 8.314462618 * (
            (1 + occupation) * math.log1p(occupation) - occupation * math.log(occupation)
        )
        assert m["entropy_j_mol_k"] == pytest.approx(s, abs=1e-8)
        assert m["zpe_kj_mol"] == pytest.approx(8.314462618 * theta / 2000)
        zpe += m["zpe_kj_mol"]
        entropy += s
    assert entropy / 4.184 == pytest.approx(v["components"][-1]["entropy"]["value"], abs=0.0005)
    assert zpe / 2625.49964 == pytest.approx(v["terms"][0]["correction"]["value"], abs=0.0000005)
    if not linear_case:
        assert v["modes"][0]["low"] and v["modes"][0]["entropy_j_mol_k"] > 0.99 * entropy


def _add(line):
    return LESSON.replace(b" Normal termination", line + b"\n Normal termination")


def test_archive_partition_and_additional_oscillator_rows():
    archive = rb"1\1\x\Freq\RHF\STO-3G\\#p HF/STO-3G Freq=Raman\\Private\\0,1\O,0,0,0\H,0.76,0,0.59\H,-0.76,0,0.59\\Version=G09RevD.01\HF=-74.003236549\ZeroPoint=0.0168197\Thermal=0.0204256\NImag=0\\@"
    data = _add(
        b"Vibration 1 0.600 1.963 3.891\nQ Log10(Q) Ln(Q)\nElectronic 1.000D+00 0.000 0.000\n" + archive
    )
    v = reader.parse(data)
    keys = [q["key"] for q in v["supplemental"]]
    assert {"archive_zpe", "archive_e", "mode_1_entropy", "theta_3", "rot_temp_2"}.issubset(keys)
    for a, b in (
        (b"0.0168197", b"0.0168301"),
        (b"0.0204256", b"0.0204320"),
        (b"0.600", b"1.500"),
        (b"Vibration 1", b"Vibration 2"),
        (b"1.000D+00", b"1.000"),
        (b"NImag=0", b"NImag=1"),
    ):
        with pytest.raises(ValueError):
            reader.parse(data.replace(a, b))


def test_disallow_incomplete_special_or_ambiguous_models_without_narrowing_vibrations():
    old = g09_vibrations._EXAMPLE
    assert _g09_vibrations.parse(old)["mode_count"] == 3
    for raw in (
        old,
        LESSON + LESSON,
        LESSON[:-18],
        LESSON.replace(b"Freq=Raman", b"Opt Freq=Raman"),
        LESSON.replace(b"Freq=Raman", b"Freq=HinderedRotor"),
        LESSON.replace(b"HF/STO", b"UHF/STO").replace(b"(RHF)", b"(UHF)"),
        LESSON.replace(b"80.0000", b"0.0000").replace(b"0.0041", b"0.0000"),
        g09_pair._EXAMPLES["rotated"],
        LESSON.replace(b"Normal termination", b"Error termination"),
        LESSON.replace(b"-74.003236549 ", b"-74.00324 "),
        _add(b"Electronic 0.000 0.000 0.000"),
        _add(b"Vibrational 11.040 1.963 3.891"),
        _add(b"Rotational symmetry number 2."),
        _add(b"Thermal correction to Enthalpy= 0.021370"),
        _add(b"Temperature 298.150 Kelvin. Pressure 1.00000 Atm."),
        _add(b"- Thermochemistry -"),
    ):
        with pytest.raises(ValueError):
            reader.parse(raw)
    for text in (
        b"Anharmonic",
        b"Hindered rotor",
        b"Quasi-RRHO",
        b"Scale= 0.98",
        b"Scaling frequencies by 0.98",
        b"Frequency scaling factor 0.99",
        b"imaginary frequencies",
        b"solvation model",
    ):
        with pytest.raises(ValueError):
            reader.parse(_add(text))


def test_printed_units_order_limits_and_finite_numbers():
    for a, b in (
        (b"Atm.", b"Bar."),
        (b"Kelvin.", b"Celsius."),
        (b"1.00000 Atm", b"1.0 Atm"),
        (b"298.150", b"0.000"),
        (b"298.150", b"3000.001"),
        (b"1.00000 Atm", b"100.00001 Atm"),
        (b"number   2.", b"number 0."),
        (b"number   2.", b"number 1.5"),
        (b"0.016820", b"0.01682"),
        (b"(Hartree/Particle)", b"(kcal/mol)"),
        (b"E (Thermal)", b"U"),
        (b"KCal/Mol", b"kJ/Mol"),
        (b"Cal/Mol-Kelvin", b"J/mol/K"),
        (b"thermal Energies", b"thermal Free Energies"),
        (b"11.040", b"*******"),
        (b"48.977", b"NaN"),
        (b"12.817", b"1e309"),
        (b"Vibrational ", b"Vibration "),
        (b"115.10", b""),
        (b"(Kelvin)\n", b"(K)\n"),
        (b"10.55453 (Kcal/Mol)", b""),
    ):
        assert a in LESSON
        with pytest.raises(ValueError):
            reader.parse(LESSON.replace(a, b))


def test_coherent_totals_are_still_checked_against_thermodynamics_and_vibration_source():
    for swaps in (
        [(b"0.021370", b"0.021380"), (b"-73.981866", b"-73.981856")],
        [(b"-0.001900", b"-0.001920"), (b"-74.005137", b"-74.005157")],
        [(b"0.020426", b"0.020446"), (b"-73.982811", b"-73.982791")],
        [(b"0.016820", b"0.016920"), (b"-73.986417", b"-73.986317")],
        [(b"12.817", b"12.820")],
        [(b"7.924", b"7.921")],
        [(b"48.977", b"48.972")],
        [(b"34.608", b"34.408"), (b"3.891", b"4.091")],
        [(b"11.040", b"10.040"), (b"0.889", b"1.389")],
        [(b"44160.1", b"44161.5")],
        [(b"5251.54", b"5251.66")],
        [(b"38.92372", b"38.92572")],
        [(b"298.150", b"300.000")],
        [(b"1.00000 Atm", b"2.00000 Atm")],
        [(b"number   2.", b"number 1.")],
    ):
        raw = LESSON
        for src, dst in swaps:
            assert src in raw
            raw = raw.replace(src, dst)
        with pytest.raises(reader.InvalidThermo, match="行"):
            reader.parse(raw)


def test_warnings_are_located_and_model_totals_checked_separately():
    raw = LESSON.replace(
        b" Vibrational temperatures:",
        b" Warning -- explicit consideration of a low mode\n PRIVATE SIMULATED NOTE\n Vibrational temperatures:",
    )
    v = reader.parse(raw)
    assert raw.splitlines()[v["vibration_warning_line"] - 1].strip().startswith(b"Warning")
    assert any(str(v["vibration_warning_line"]) in s for s in v["warnings"])
    assert "PRIVATE" not in str(v)
    with pytest.raises(reader.InvalidThermo, match="额外的热化学分项"):
        reader.parse(_add(b"Extra term 2.000 1.000 1.500"))
    # These printed columns can add to 7.923 within the independent
    # half-units of the four rounded rows. The model sum is more precise.
    with pytest.raises(reader.InvalidThermo, match="总计Cv"):
        reader.parse(LESSON.replace(b"7.924", b"7.923"))
