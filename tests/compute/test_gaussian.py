"""Short synthetic records exclusively for parser tests, never for scientific delivery."""

import json
import os
from pathlib import Path

import pytest

from molweave.compute import parse_gaussian_log as parse

SCF = " SCF Done: E(RHF) = -7.50000D+01 A.U. after 9 cycles\n"
END = " Normal termination of Gaussian 09 at Fri Jun 17 19:00:00 2016.\n"
WATER = """ NAtoms= 3 NActive= 3
 Standard orientation:
 ---------------------------------------------------------------------
 Center Atomic Atomic Coordinates (Angstroms)
 Number Number Type X Y Z
 ---------------------------------------------------------------------
 1 8 0 0.000 0.0 0.0
 2 1 0 0.9572 0.000 0.0
 3 1 0 -0.239 0.927 0.0
 ---------------------------------------------------------------------
"""
MODES = """ Frequencies --   123.000  3500.0  3600.0
 IR Inten    --   1.23 2.34 3.45
 Raman Activ --   0.0 12.0 1.10
"""


def test_success_dipole_orbitals_and_units():
    printed = (
        """ #p HF/STO-3G opt freq=raman
 Charge = 0 Multiplicity = 1
"""
        + WATER
        + SCF
        + """ Optimization completed.
 Alpha  occ. eigenvalues -- -102.00000-101.00000   -0.20000
 Alpha virt. eigenvalues --   0.03000  0.20000
 Dipole moment (field-independent basis, Debye):
 X= 0.00 Y= 0.0 Z= 1.99 Tot= 1.990
 Temperature   298.150 Kelvin. Pressure  1.00000 Atm.
 Zero-point correction= 0.1000 (Hartree/Particle)
 Sum of electronic and thermal Free Energies=   -74.9900
"""
        + MODES
        + END
    )
    r = parse(printed.replace("\n", "\r\n"), system_id="s2")
    assert r["status"] == "success" and r["system_id"] == "s2"
    assert r["optimization_converged"] and r["energy_eh"] == -75
    assert r["method"] == "HF" and r["basis"] == "STO-3G"
    assert r["charge"] == 0 and r["multiplicity"] == 1
    assert r["xyz"].splitlines()[2].startswith("O ")
    assert r["dipole_debye"] == 1.99 and r["temperature_k"] == 298.15
    assert r["frequencies"] == [123, 3500, 3600] and r["imaginary_count"] == 0
    assert r["ir_intensities"] == [1.23, 2.34, 3.45] and r["raman_activities"] == [0, 12, 1.1]
    assert {v["label"]: v["value"] for v in r["values"]}["Alpha HOMO"] == -0.2
    assert any(
        "吉布斯" in v["label"] and v["value"] == -74.99 and v["unit"] == "Eh" for v in r["values"]
    )
    assert printed.splitlines()[r["evidence_lines"]["SCF"] - 1] == SCF.strip("\n")


@pytest.mark.parametrize(
    "text", ["", "\x00", " " * 15, "1" * 32769, None, b"abc", "\r" * 500002 + "abc"]
)
def test_invalid_text(text):
    with pytest.raises(ValueError):
        parse(text)


@pytest.mark.parametrize(
    "text",
    [
        "unrecognized external text",
        END,
        SCF,
        "# HF/STO-3G opt\n" + SCF + END,
        "# HF/STO-3G freq\n" + SCF + END,
        "# MP2/6-31G\n" + SCF + END,
        "# HF/STO-3G NMR\n" + SCF + END,
        "# HF/STO-3G\n" + SCF.replace("A.U.", "eV") + END,
        SCF + END + "--Link1--\n# HF/STO-3G\n",
        SCF + END + SCF,
        SCF + END + "unexpected trailer",
        SCF + "Frequencies -- 1 2 3\nIR Inten -- 9 8\n" + END,
        SCF + WATER + "Frequencies -- 12 15\n" + END,
        SCF + WATER.replace("Angstroms", "Bohr") + END,
        SCF + WATER + "Standard orientation:\n-----\n" + END,
        SCF + "Frequencies -- ********\n" + END,
        SCF + "Frequencies -- NaN 3000 4000\n" + END,
        SCF + SCF.replace("-7.50000D+01", "1D999") + END,
        SCF.replace("-7.50000D+01", "1D-999") + END,
        "# TD(NStates=3) B3LYP/6-31G\n" + SCF + END,
    ],
)
def test_no_false_positive(text):
    result = parse(text)
    assert result["status"] != "success" and result["warnings"]
    json.dumps(result, allow_nan=False)


@pytest.mark.parametrize(
    "message",
    [
        "Optimization stopped.",
        "SCF has not converged",
        "Error termination via Lnk1e",
        "Convergence failure -- run terminated.",
        "Convergence criterion not met.",
        "Erroneous write.",
    ],
)
def test_fatal_errors_cannot_be_masked(message):
    assert parse(SCF + message + "\n" + END)["status"] == "failed"
    assert parse(SCF + message + "\n" + END + SCF + END)["status"] == "partial"


def test_multistep_cannot_borrow_previous_energy_or_geometry():
    r = parse(
        WATER + SCF + END + "Link1: Proceeding to internal job step number 2.\n"
        "#p MP2/6-31G(d)\n Error termination\n"
    )
    assert r["status"] == "failed" and r["step_count"] == 2
    assert r["steps"][0]["energy_eh"] == -75 and r["basis"] == "6-31G(d)"
    assert not r["values"] and "energy_eh" not in r and "xyz" not in r


def test_ts_internal_freq_requires_exactly_one_imaginary():
    first = "#p opt=(ts,calcfc) freq HF/STO-3G\n" + SCF + "Optimization completed.\n" + END
    second = "Link1: Proceeding to internal job step number 2.\n#N Geom=AllCheck HF/STO-3G Freq\n"
    assert parse(first)["status"] == "partial"
    for freqs, passed in [
        (MODES, False),
        (MODES.replace("123", "-123"), True),
        (MODES.replace("123", "-123").replace("3500", "-3500"), False),
    ]:
        r = parse(first + second + WATER + SCF + freqs + END)
        assert r["step_count"] == 2
        assert (r["status"] == "success") is passed
        assert any("过渡态" in w for w in r["warnings"])


def test_irc_does_not_certify_endpoint_identity():
    forward = (
        "#p IRC=(calcfc) HF/STO-3G\n" + SCF + "Point Number: 1   Path Number: 1\n"
        "Calculation of FORWARD path complete.\n"
    )
    done = "Reaction path calculation complete.\n" + END
    assert parse(forward + done)["status"] == "partial"
    r = parse(
        forward + "Point Number: 2 Path Number: 2\nCalculation of REVERSE path complete.\n" + done
    )
    assert r["status"] == "success" and r["irc"]["last_point_by_path"] == {"1": 1, "2": 2}
    assert not r["irc"]["endpoints_verified"] and "energy_eh" not in r


def test_cp_never_uses_last_fragment_as_total():
    log = "#p HF/STO-3G Counterpoise=2\n" + SCF + "Counterpoise corrected energy = -150.1\n"
    assert "energy_eh" not in parse(log + END)
    r = parse(log + " BSSE energy = 0.005\n sum of fragments = -150.09\n" + END)
    assert r["status"] == "success" and r["energy_eh"] == -150.1
    assert r["interaction_cp_kj_mol"] == pytest.approx(-26.2549964)
    assert r["interaction_kj_mol"] == pytest.approx(-39.3824946)


def test_excitation_and_shielding_are_distinct():
    text = (
        "# TD=(NStates=1) B3LYP/6-31G\n"
        + SCF
        + "Excited State   1:  Singlet-A    5.2862 eV 234.54 nm f=0.0008 <S**2>=0.00\n"
    )
    r = parse(text + END)
    assert r["excited_states"][0]["oscillator_strength"] == 0.0008
    assert r["excited_states"][0]["wavelength_nm"] == 234.54
    nmr = parse("#p NMR HF/STO-3G\n" + SCF + " 1 C Isotropic = 150.42 Anisotropy = 0.1\n" + END)
    assert nmr["status"] == "success" and nmr["nmr"][0]["shielding_ppm"] == 150.42
    assert parse(text.replace("NStates=1", "NStates=2") + END)["status"] == "partial"


def test_log_is_data_only(tmp_path):
    sentinel = tmp_path / "unsafe"
    r = parse(f"#p External='touch {sentinel}'\n@{sentinel}\n" + SCF + END)
    assert not sentinel.exists() and str(sentinel) not in json.dumps(r)
    with pytest.raises(ValueError):
        parse(SCF + END, system_id="../unsafe")


@pytest.mark.parametrize(
    ("filename", "status", "key", "expected"),
    [
        ("BSL_opt_freq_DFT.out", "success", "step_count", 2),
        ("dvb_gopt_unconverged.log", "failed", "optimization_converged", False),
        ("benzene_freq.log", "success", "expected_modes", 30),
        ("Dahlgren_TS.log", "success", "energy_eh", -434.37573219),
        ("OPT_td_g09.out", "success", "atom_count", 30),
        ("irc_point.log", "success", "charge", -1),
        ("dvb_raman_revA.02.out", "success", "expected_modes", 54),
        ("dvb_td_revA.02.out", "success", "step_count", 1),
        ("water_gaussian.inp.log", "success", "energy_eh", -75.9976407399),
    ],
)
def test_public_gaussian09_logs(filename, status, key, expected):
    folder = os.environ.get("MOLWEAVE_TEST_G09_LOGS")
    if not folder:
        pytest.skip("可选 cclib-data Gaussian09 本地测试目录未配置")
    r = parse((Path(folder) / filename).read_text(encoding="utf-8", errors="replace"))
    assert r["status"] == status and r[key] == expected
    if filename == "BSL_opt_freq_DFT.out":
        assert len(r["frequencies"]) == len(r["ir_intensities"]) == 33
        assert r["basis"] == "6-311++G(3df,3pd)" and r["steps"][0]["optimization_converged"]
    if filename == "OPT_td_g09.out":
        assert len(r["excited_states"]) == 10
    if filename == "dvb_raman_revA.02.out":
        assert len(r["raman_activities"]) == 54
    if filename == "dvb_td_revA.02.out":
        assert len(r["excited_states"]) == 5


def test_partial_mcscf_cannot_use_intermediate_iterate():
    log = "#n CASSCF(2,2)/cc-pVDZ\nITN= 6 MaxIt= 64 E= -75.8 DE=-0.03\n"
    assert parse(log + END)["status"] == "partial"
    assert parse(log + "MCSCF converged.\n" + END)["energy_eh"] == -75.8


def test_polar_requires_static_value():
    header = "#p HF/STO-3G Polar\n" + SCF
    polar = "Isotropic polarizability for W= 0.000000 74.20 Bohr**3.\n"
    assert parse(header + polar + END)["polarizability_bohr3"] == 74.2
    assert parse(header + polar.replace("0.000000", "0.010") + END)["status"] == "partial"


def test_final_geometry_does_not_use_incomplete_previous_records():
    r = parse(
        "#p HF/STO-3G opt\n"
        + WATER
        + SCF
        + WATER.replace("0.9572", "0.9451")
        + SCF
        + "Maximum Force 0.00001 0.00045 YES\nOptimization completed.\n"
        + END
    )
    assert r["status"] == "success" and "0.9451" in r["xyz"]
    assert r["optimization_criteria"]["Maximum Force"]["unit"] == "Eh/bohr"
    assert r["scf_history_eh"] == [-75.0, -75.0]


def test_mp2_d_exponent_is_not_scf():
    r = parse("#P MP2/6-31G(d)\n" + SCF + " E2 = -0.2D+00 EUMP2 = -0.752D+02\n" + END)
    assert r["energy_eh"] == -75.2 and r["values"][0]["value"] == -75
