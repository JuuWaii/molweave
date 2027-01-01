"""Labelled print-format tests. No licensed Gaussian executable or measured energies."""

from decimal import Decimal

import pytest

from molweave.compute import _g09_exchange, _g09_path, _g09_print
from molweave.compute._common import EH_KJ
from molweave.path_g09_report import compare
from tests.compute.g09_synthetic import synthetic_log

XYZ = b"""4
positions for a format test
C 0.00000 0.00000 0.00000
O 1.20484 0.00000 0.00000
H -0.55000 0.95000 0.00000
H -0.55000 -0.95000 0.00000
"""


def tasks():
    inputs, logs = [], []
    for i, role in enumerate(("A", "peak", "B")):
        xyz = XYZ.replace(b"1.20484", f"{1.20484 + i * 0.001:.5f}".encode())
        title = f"MW126-{i}-{role}-" + "a" * 24 + "-" + str(i) * 20
        gjf = _g09_exchange.single_point(xyz, title)
        inputs.append(({"frame": i}, xyz, title, gjf))
        logs.append(synthetic_log(gjf, energy=-112.0 - i * 0.001))
    return inputs, logs


@pytest.mark.parametrize("revision", ["A.01", "A.02", "B.01", "C.01", "D.01", "E.01"])
def test_unordered_full_standard_output_and_normalizations(revision):
    jobs, _ = tasks()
    logs = [synthetic_log(x[-1], revision=revision) for x in jobs]
    logs[0] = b"\xef\xbb\xbf" + logs[0].replace(b"\n", b"\r\n")
    logs[2] = logs[2].replace(b"Link 0=TEST", "Link 0=测试/数据".encode()).replace(b"\\", b"|")
    rows, labelled = _g09_path.read(jobs, logs[::-1], 16)
    assert labelled and [r["log_index"] for r in rows] == [3, 2, 1]
    for i, row in enumerate(rows):
        assert row["revision"] == revision and row["cycles"] == 9
        assert row["alpha"] == row["beta"] == 8 and row["basis_functions"] == 38
        assert row["max_error_angstrom"] == 0.0
        assert row["title"] == jobs[i][2]
        assert row["iterations"][-1][0] == row["cycles"]
        assert b"SCF Done" in logs[i].splitlines()[row["scf_line"] - 1]
        with pytest.raises(_g09_print.Invalid, match="MW034"):
            _g09_print.envelope(logs[i], _g09_exchange.ROUTE)


@pytest.mark.parametrize(
    ("before", "after"),
    [
        (b"09:", b"16:"),
        (b"RevD.01", b"RevX.01"),
        (b"ES64L", b"AMD64"),
        (b"MW126-", b"MW034-"),
        (b"MW126-1-", b"MW126-0-"),
        (b" SP ", b" Opt "),
        (b"5D", b"6D"),
        (b"NoSymm", b"Symm"),
        (b"PBE1PBE/6", b"PBE1PBE/3"),
        (b"UltraFine", b"Fine"),
        (b"SCF=Tight", b"SCF=Loose"),
        (b"Symbolic Z-matrix:", b"Symbolic Z-matrix:\n Symbolic Z-matrix:"),
        (b"0 Multiplicity = 1", b"1 Multiplicity = 2"),
        (b"1.20584 ", b"1.20484 "),
        (b"1.205840", b"1.205839"),
        (b"Angstroms", b"Bohr"),
        (b"Input orientation:", b"Standard orientation:"),
        (b"turned off", b"turned on"),
        (b"38 basis functions", b"39 basis functions"),
        (b"40 cartesian", b"39 cartesian"),
        (b"8 alpha", b"9 alpha"),
        (b"8 beta", b"7 beta"),
        (b"0.250000", b"0.000000"),
        (b"1.00D-08", b"1.00D-07"),
        (b"128 cycles", b"129 cycles"),
        (b"Cycle   4", b"Cycle   5"),
        (b"3.12D-09", b"5.65D-04"),
        (b"4.23D-08", b"1.54D-05"),
        (b"-112.001000000000", b"-112.000001000000"),
        (b"RPBE1PBE)", b"UPBE1PBE)"),
        (b"A.U.", b"eV"),
        (b"0.31D-08", b"0.31D-06"),
        (b"-112.001000000     A.U.", b"-112.001     A.U."),
        (b"after    9 cycles", b"after    5 cycles"),
        (b"HF=-112", b"HF=-119"),
        (b"RMSD=3.12", b"RMSD=8.23"),
        (b"\\State=1-A", b"\\State=3-A"),
        (b"Normal termination", b"Error termination"),
        (b"Link 0=TEST", b"Link 0=\x00"),
        (b"Link 0=TEST", b"Link 0=\xff"),
    ],
)
def test_one_damaged_record_blocks_whole_set_without_echo(before, after):
    jobs, logs = tasks()
    assert before in logs[1]
    logs[1] = (
        logs[1].replace(before, after, 1).replace(b"SYNTHETIC TEST", b"secret-value SYNTHETIC TEST")
    )
    with pytest.raises(_g09_print.Invalid, match="第 2 份日志") as e:
        _g09_path.read(jobs, logs, 16)
    assert "secret" not in str(e.value)


@pytest.mark.parametrize(
    "line",
    [
        b" --Link1--",
        b" Entering Gaussian System",
        b" Link1: Proceeding to internal job step number 2.",
        b" NAtoms= 5",
        b" NBasis= 37",
        b" Nbasis = 37",
        b" EmpiricalDispersion=GD3",
        b" SCRF=PCM",
        b" Symmetry turned on",
        b" Standard orientation:",
        b" MW034-conflict",
        b" SCF Done: extra",
        b" SCF has not converged",
        b" NFock= 8",
        b" Cycle   1  Pass 1  IDiag  1:",
        b" RMSDP=1.0D-01 MaxDP=2.0D-01",
        b" 7 Alpha Electrons  7 Beta Electrons",
        b" 45 Basis Functions,  90 Primitive Gaussians, 47 Cartesian Basis Functions",
        b" Requested Convergence on energy=1.0D-04.",
        b" Int=Fine",
        b" %chk=PRIVATE",
        b" #P freq",
        b" Frequencies --",
        b" Error termination",
        b" NaN",
        b"x" * 8193,
    ],
)
def test_conflicting_markers(line):
    jobs, logs = tasks()
    logs[0] = logs[0].replace(b"\n", b"\n" + line + b"\n", 1)
    with pytest.raises(_g09_print.Invalid, match="第 1 份日志"):
        _g09_path.read(jobs, logs, 16)


def test_twice_truncated_mixed_revision_or_geometry_crossed():
    jobs, logs = tasks()
    a, middle, b = logs
    for bad in (
        b"",
        a[:-9],
        a + b,
        a + a,
        b,
        a.replace(b"D.01", b"C.01"),
        a.replace(b"ES64L", b"WIN32"),
        a.replace(b"SYNTHETIC", b"UNMARKED"),
        a + b"!" * (_g09_path.MAX_LOG - len(a) + 1),
        a.replace(b"1.20484", b"1.20684"),
    ):
        with pytest.raises(_g09_print.Invalid):
            _g09_path.read(jobs, [bad, middle, b], 16)
    for subset in (logs[:2], logs + [a]):
        with pytest.raises(_g09_print.Invalid):
            _g09_path.read(jobs, subset, 16)
    with pytest.raises(_g09_print.Invalid):
        _g09_path.read(jobs, logs, 15)


def test_eh_print_precision_direction_change_near_tie_and_both_zeros():
    frames = [
        {"role": r, "energy_eh": x, "energy_printed_eh": g}
        for r, x, g in (
            ("A", -53.125, "-189.123456789123457"),
            ("peak", -53.100, "-189.103456789123457"),
            ("B", -53.124, "-189.123456789123458"),
        )
    ]
    result = compare(frames)
    assert frames[0]["g09_kj_mol"] == frames[0]["xtb_kj_mol"] == frames[0]["shift_kj_mol"] == 0
    assert result["g09_order"] == ["B", "A", "peak"] and result["xtb_order"] == ["A", "B", "peak"]
    assert result["order_changed"] and result["warnings"]
    assert result["differences"][0]["g09_kj_mol"] == float(Decimal("-1e-15") * Decimal(str(EH_KJ)))
    assert result["differences"][2]["xtb_kj_mol"] == pytest.approx(0.024 * EH_KJ)
    assert result["differences"][2]["shift_kj_mol"] == pytest.approx(-0.004 * EH_KJ)
    for f in frames:
        f.update(energy_eh=-2.0, energy_printed_eh="-999.999999999")
    tie = compare(frames)
    assert not tie["order_changed"] and len(tie["warnings"]) == 3
    assert all(row["shift_kj_mol"] == 0 for row in tie["differences"])
