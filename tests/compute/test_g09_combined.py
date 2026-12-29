"""Only hand-built records. No external Gaussian file or proprietary calculation."""

from hashlib import sha256

import pytest

from molweave import g09_combined, g09_optimization, g09_thermo, g09_vibrations
from molweave.compute import _g09_combined as reader
from molweave.compute import _g09_optimization, _g09_pair, _g09_vibrations
from tests.compute.test_g09_thermo import LINEAR
from tests.compute.test_g09_vibrations import ORIENTATION, START

MATCHED = g09_combined._EXAMPLES["matched"]
CUT = MATCHED.index(b" Link1:")
OPT, FREQ = MATCHED[:CUT], MATCHED[CUT:]
FINISH = b" Normal termination"
BAD = reader.InvalidCombined


def test_absolute_positions_are_indices_in_original_bytes_even_after_crlf_and_bom():
    b = b"\xef\xbb\xbf\r\n" + MATCHED.replace(b"\n", b"\r\n")
    v = reader.parse(b)
    lines = [s.strip() for s in b.decode("utf-8-sig").splitlines()]
    o, f, t = v["opt"], v["freq"], v["thermo"]
    assert o["source_sha256"] == f["source_sha256"] == v["source_sha256"] == sha256(b).hexdigest()
    assert o["start_line"] == 2 and o["end_line"] == o["termination_line"]
    assert o["end_line"] + 1 == v["link_line"] == f["start_line"]
    assert f["end_line"] == f["termination_line"] == len(lines)
    assert lines[v["link_line"] - 1].startswith("Link1:")
    assert v["synthetic"] and o["synthetic"] and f["synthetic"]
    for stage in o, f:
        for key, start in [
            ("route", "#"),
            ("charge", "Charge ="),
            ("termination", "Normal termination"),
        ]:
            assert lines[stage[key + "_line"] - 1].startswith(start)
        assert stage["basis"] == "STO-3G (5D, 7F)" and stage["scf_method"] == "RHF"
        assert stage["elements"] == ["O", "H", "H"]
    assert o["step_count"] == len(o["steps"]) == f["mode_count"] == 3
    assert o["status"] == "converged" and o["trailing_orientation_line"]
    for row in [*o["steps"], f]:
        for key, start in [
            ("orientation", "Standard orientation:"),
            ("scf", "SCF Done:"),
            ("basis", "Standard basis:"),
        ]:
            assert lines[row[key + "_line"] - 1].startswith(start)
        assert row["energy_printed"] in lines[row["scf_line"] - 1]
    assert f["mode_count"] == 3 and f["low_count"] == 1 and f["has_raman"]
    assert f["modes"][1]["near_indices"] == [3]
    assert f["negative_count"] == 0 and v["checks"]["energy_delta_eh"] == 0
    assert v["checks"]["rmsd_a"] < 1e-12
    assert lines[f["checkpoint_line"] - 1].startswith("Structure from")
    assert lines[f["frequency_line"] - 1].startswith("Harmonic frequencies")
    for m in f["modes"]:
        assert f"{m['frequency_cm1']:.4f}" in lines[m["line"] - 1]
        for atom, i in enumerate(range(m["first_atom_line"] - 1, m["last_atom_line"])):
            printed = lines[i].split()
            assert printed[0] == str(atom + 1)
            pos = 2 + (m["index"] - 1) * 3
            assert list(map(float, printed[pos : pos + 3])) == m["displacements"][atom]
    for row in [*o["steps"], f["stationary_check"]]:
        assert lines[row["step_line"] - 1].startswith("Step number")
        assert lines[row["table_line"] - 1].startswith("Item")
        for c in row["criteria"]:
            assert lines[c["line"] - 1].endswith(c["flag"])
    assert f["stationary_check"]["step_line"] > t["gibbs_line"]
    assert (t["temperature_k"], t["pressure_atm"], t["zpe_eh"], t["gibbs_eh"]) == (
        298.15,
        1,
        0.01682,
        -74.005137,
    )
    for key, prefix in [
        ("temperature", "Temperature"),
        ("zpe", "Zero-point correction"),
        ("gibbs", "Sum of electronic and thermal Free"),
    ]:
        assert lines[t[key + "_line"] - 1].startswith(prefix)


def test_verbose_start_automatic_recovery_wrapped_basis_and_explicit_print_options():
    b = MATCHED.replace(
        b"Entering Gaussian System, Link 0=g09", b"Entering Link 1 = /private/test/l1.exe PID=   10."
    ).replace(b" Link1:", b" (Enter l1.exe)\n Link1:")
    b = b.replace(
        b"Structure from the checkpoint file: teaching",
        b"Redundant internal coordinates taken from checkpoint file:",
    )
    b = b.replace(b"Opt(MaxCycles=20)", b"Opt Pop=(MK,Hirshfeld,Regular) GFInput")
    b = (
        b.replace(b"STO-3G", b"6-311++G(3df,3pd)")
        .replace(b"RHF", b"RB3LYP")
        .replace(b" HF/", b" B3LYP/")
    )
    line = next(x for x in b.splitlines() if b"#P Geom" in x)
    assert b"3pd" in line[65:75]
    b = b.replace(line, line[:71] + b"\n " + line[71:])
    v = reader.parse(b)
    assert v["freq"]["method"] == "B3LYP" and v["freq"]["basis"] == "6-311++G(3df,3pd) (5D, 7F)"
    assert v["freq"]["start_line"] == v["opt"]["end_line"] + 2
    assert v["thermo"] and v["freq"]["checkpoint_line"] > v["freq"]["route_line"]


def test_linear_no_extra_berny_check_and_unmerged_degenerate_columns():
    # One invented linear O-C-O geometry. A rotated and translated Opt table.
    header = START.replace("Freq", "Opt Freq").replace(
        "SYNTHETIC STRUCTURE", "MOLWEAVE SYNTHETIC EXAMPLE"
    )
    geometry = (
        ORIENTATION.replace("0.000000 0.000000 -1.160000", "-1.160000 0.400000 0.000000")
        .replace("0.000000 0.000000 1.160000", "1.160000 0.400000 0.000000")
        .replace("0.000000 0.000000 0.000000", "0.000000 0.400000 0.000000")
    )
    raw = (
        header
        + geometry
        + """Standard basis: 6-31G(d) (6D, 7F)
SCF Done: E(RB3LYP) = -180.000000000 A.U. after 4 cycles
Step number 1 out of a maximum of 16
Item Value Threshold Converged?
Maximum Force 0.000022 0.000450 YES
RMS Force 0.000019 0.000300 YES
Maximum Displacement 0.000008 0.001800 YES
RMS Displacement 0.000004 0.001200 YES
Optimization completed.
-- Stationary point found.
Normal termination of Gaussian 09 at Sun Jun  1 00:00:00 2025.
Link1: Proceeding to internal job step number 2.
--------
#N Geom=AllCheck Guess=TCheck SCRF=Check GenChk RB3LYP/6-31G* Freq
--------
Structure from the checkpoint file: CLASS
"""
    ).encode() + LINEAR[LINEAR.index(b"Charge =") :]
    v = reader.parse(raw)
    f = v["freq"]
    assert f["linear"] and f["stationary_check"] is None and v["opt"]["step_count"] == 1
    assert f["mode_count"] == 4 and f["modes"][0]["near_indices"] == [2]
    assert v["thermo"]["temperature_k"] == 350 and v["checks"]["max_residual_a"] < 1e-12
    assert v["opt"]["steps"][0]["xyz"] != f["xyz"]


def test_optional_thermochemistry_is_fail_closed_without_losing_valid_modes():
    imaginary = FREQ.replace(b"80.0000", b"-80.0000").replace(b"0.0041", b"-0.0041")
    v = reader.parse(OPT + imaginary)
    assert v["freq"]["negative_count"] == 1 and v["freq"]["modes"][0]["frequency_cm1"] == -80
    for text in (
        imaginary,
        FREQ.replace(b"-74.005137", b"-74.101234"),
        FREQ.replace(b"Temperature", b"No header"),
    ):
        v = reader.parse(OPT + text)
        assert v["thermo"] is None and v["freq"]["mode_count"] == 3
        assert "不" in v["warnings"][-1]
    # Keep the sign and compare decimal subtraction at the allowed limit.
    close = reader.parse(OPT + FREQ.replace(b"-74.003236549", b"-74.003236538"))
    assert close["checks"]["energy_delta_eh"] == close["checks"]["energy_tolerance_eh"] == 1.1e-8
    with pytest.raises(BAD, match="能量与优化末步"):
        reader.parse(OPT + FREQ.replace(b"-74.003236549", b"-74.003236537"))


def test_unrelated_log_pairs_single_jobs_and_truncation_never_produce_a_preview():
    opt = g09_optimization._EXAMPLES["converged"]
    freq = g09_vibrations._EXAMPLE
    for raw in [
        b"",
        b"\x00" + MATCHED,
        OPT,
        FREQ,
        opt,
        freq,
        opt + freq,
        OPT + freq,
        OPT + MATCHED,
        MATCHED + freq,
        MATCHED + MATCHED,
        MATCHED[:-9],
        MATCHED + b"critical",
        MATCHED + b"\n" * 100001,
        MATCHED + b"x" * 8193,
        MATCHED.ljust(4 * 1024**2 + 1),
        b"\xff" + MATCHED,
    ]:
        with pytest.raises(BAD):
            reader.parse(raw)
    for legacy in (
        _g09_optimization.parse,
        _g09_vibrations.parse,
        g09_thermo.parser.parse,
        _g09_pair.inspect,
    ):
        with pytest.raises(ValueError):
            legacy(MATCHED)
    assert _g09_optimization.parse(opt)["step_count"] == 3
    assert _g09_vibrations.parse(freq)["mode_count"] == 3
    assert _g09_pair.inspect(opt, g09_thermo._LESSON)["can_download"] is False


@pytest.mark.parametrize(
    "old,new",
    [
        (b"Link1:", b"--Link1--\n Link1:"),
        (b"Link1:", b"Entering Gaussian System\nLink1:"),
        (b"internal job step number  2.", b"internal job step number  3."),
        (b"Link1:", b"Gaussian 09: G09RevB.01\nLink1:"),
        (b"Link1:", b"Task 2\nLink1:"),
        (b"GenChk", b"GenChk Opt"),
        (b"GenChk", b"GenChk GenChk"),
        (b"Geom=AllCheck", b"Geom=Check"),
        (b"Guess=TCheck", b"Guess=Read"),
        (b"GenChk", b""),
        (b"SCRF=Check", b"SCRF=(SMD,Solvent=Water)"),
        (b"Structure from the checkpoint file:", b"other:"),
        (b"RHF/STO-3G", b"RHF/Gen"),
        (b"Freq=Raman", b"Freq=HPModes"),
        (b"Freq=Raman", b"Freq=NoRaman"),
        (b"Freq=Raman", b"Freq=Raman int=UltraFine"),
        (b"5D, 7F", b"6D, 7F"),
        (b"Multiplicity = 1", b"Multiplicity = 3"),
        (b"Charge = 0", b"Charge = 2"),
        (b"SCF Done:", b"Polarizable Continuum Model\nSCF Done:"),
        (b"SCF Done:", b"SCF failed to converge\nSCF Done:"),
        (b"SCF Done:", b"SCF Done: E(RHF) = -74.003236549 A.U. after 3 cycles\nSCF Done:"),
        (b"SCF Done:", b"Excited State 1\nSCF Done:"),
        (b"E(RHF)", b"E(UHF)"),
        (b"A.U.", b"eV"),
        (b"Standard orientation:", b"Input orientation:"),
        (b"0.760000", b"0.780000"),
        (b"0.760000", b"0.76000"),
        (b"Frequencies --", b"Frequencies ---"),
        (b"3 1 -0.46", b"2 1 -0.46"),
        (b"IR Inten", b"Raman"),
        (b"1.00783", b"2.01410"),
        (b"Step number 1 out of a maximum of 2", b"Step number 2 out of a maximum of 2"),
        (b"0.000420 0.001200 YES", b"0.000420 0.001200 NO"),
        (b"Optimization completed.", b""),
        (b"Normal termination", b"Error termination"),
        (b"Normal termination", b"Step number 1 out of a maximum of 2\nNormal termination"),
    ],
)
def test_reject_damaged_continuation(old, new):
    assert old in FREQ
    with pytest.raises(BAD):
        reader.parse(OPT + FREQ.replace(old, new, 1))


def test_opt_integrity_and_conflict_with_earlier_step():
    for old, new in [
        (b"Freq=Raman", b""),
        (b"Opt(MaxCycles=20)", b"Opt(TS)"),
        (b"Opt", b"Opt IRC"),
        (b"Opt", b"Opt Pop=(MK,Unknown)"),
        (b"Opt", b"Opt SCRF=Check"),
        (b"Opt", b"Opt TD"),
        (b"HF/STO-3G", b"HF/STO-3G SomeOption"),
        (b"Optimization completed.", b"Optimization stopped."),
        (b"Stationary point", b"No point"),
        (b"0.000000", b"nan"),
        (b"Step number 2", b"Step number 1"),
        (b"Standard basis:", b"SCF Done: E(RHF) = -74.000000 A.U. after 4 cycles\nStandard basis:"),
        (b"0.000000 0.590000", b"0.000000 0.520000"),
        (FINISH, b""),
    ]:
        assert old in OPT
        with pytest.raises(BAD):
            reader.parse(OPT.replace(old, new, 1) + FREQ)
    with pytest.raises(BAD, match="结构与优化末步"):
        reader.parse(g09_combined._EXAMPLES["conflict"])
    # Even if the energy happens to agree, do not pair the first geometry to Freq.
    earlier = (
        OPT.replace(b"0.760000", b"0.781000")
        .replace(b"0.820000", b"0.760000")
        .replace(b"0.613000", b"0.590000")
        .replace(b"-73.976000000", b"-74.003236549")
    )
    with pytest.raises(BAD, match="结构与优化末步"):
        reader.parse(earlier + FREQ)


def test_link2_error_uses_absolute_line_numbers_without_echoing_bad_data():
    raw = MATCHED.replace(b"IR Inten", b"BAD_LABEL")
    n = next(i for i, s in enumerate(raw.splitlines(), 1) if b"BAD_LABEL" in s)
    with pytest.raises(BAD) as exc:
        reader.parse(raw)
    assert f"第 {n} 行" in str(exc.value) and "BAD_LABEL" not in str(exc.value)


def test_two_packed_archives_must_each_restate_its_own_route_revision_state_and_geometry():
    def archived(section, task):
        route = next(s.strip() for s in section.splitlines() if s.strip().startswith(b"#"))
        record = (
            b"1|1|local|"
            + task
            + b"|RHF|STO-3G||"
            + route
            + b"||Private||0,1|O,0,0,0|H,0.76,0,0.59|H,-0.76,0,0.59||Version=G09RevD.01|HF=-74.003236549"
            + (b"|NImag=0" if task == b"Freq" else b"")
            + b"||@\n"
        )
        return section.replace(FINISH, record + FINISH)

    a, b = archived(OPT, b"FOpt"), archived(FREQ, b"Freq")
    for torn in (a + FREQ, OPT + b):
        with pytest.raises(BAD, match="归档缺段"):
            reader.parse(torn)
    value = reader.parse(a + b)
    assert value["opt"]["step_count"] == 3 and value["freq"]["mode_count"] == 3
    assert "Private" not in str(value)
    for old, new in [
        (b"G09RevD.01|", b"G09RevC.01|"),
        (b"|HF=-74.003236549", b"|HF=-75.003236549"),
        (b"|H,-0.76", b"|H,-0.71"),
        (b"|0,1|", b"|2,1|"),
        (b"|RHF|", b"|RB3LYP|"),
        (b"||#P ", b"||#P TD "),
        (b"||@", b"|@"),
    ]:
        for first in (True, False):
            s = a if first else b
            source = old if old in s else old.lower()
            assert source in s
            changed = s.replace(source, new)
            with pytest.raises(BAD):
                reader.parse(changed + b if first else a + changed)
    with pytest.raises(BAD):
        reader.parse(a + b.replace(b"NImag=0", b"NImag=1"))


def test_exact_previous_step_contradicts_a_merely_rounded_final_match():
    opt = (
        OPT.replace(b"0.762000", b"0.760000")
        .replace(b"0.595000", b"0.590000")
        .replace(b"-74.003000000", b"-74.003236549")
    )
    # A one-digit difference can be benign in isolation.
    last = OPT.replace(b"0.760000", b"0.760001")
    assert 0 < reader.parse(last + FREQ)["checks"]["rmsd_a"] < 1.8e-6
    # Here geometry and energy explicitly identify the prior step.
    conflict = opt.replace(b"0.760000", b"0.760001").replace(b"0.760001", b"0.760000", 2)
    with pytest.raises(BAD, match="较早的第 2 步"):
        reader.parse(conflict + FREQ)


def test_rejected_continuation_suggests_correct_automatic_route_only():
    with pytest.raises(BAD, match="自动续算") as error:
        reader.parse(OPT + FREQ.replace(b"GenChk", b"GenChk Unknown=Secret"))
    assert "分开输出" not in str(error.value) and "Secret" not in str(error.value)
