"""Self-written format fragments with invented values. No Gaussian output redistributed."""

from hashlib import sha256

import pytest

from molweave import g09_optimization as reader
from molweave.compute import _g09_optimization as opt

DONE, STOP = (reader._EXAMPLES[k] for k in ("converged", "exhausted"))


def job(n=2, count=1):
    header = """Entering Gaussian System
Gaussian 09: G09RevC.01
-----
#p HF/STO-3G Opt
-----
PRIVATE TEST TITLE
Charge = 0 Multiplicity = 1
"""
    coords = "".join(f"{i + 1} 1 0 0.000000 0.000000 {i * 0.74:.6f}\n" for i in range(n))
    orientation = f"""Standard orientation:
-----
Center Atomic Atomic Coordinates (Angstroms)
Number Number Type X Y Z
-----
{coords}-----
"""
    step = (
        orientation
        + """Standard basis: STO-3G (5D, 7F)
SCF Done: E(RHF) = -1.100000000 A.U. after 2 cycles
Step number {} out of a maximum of 500
RMS Force = .10000D-03 SwitMx= .20000D-03
Item Value Threshold Converged?
Maximum Force 0.000450 0.000450 NO
RMS Force 0.000100 0.000300 YES
Maximum Displacement 0.000801 0.001800 YES
RMS Displacement 0.000220 0.001200 YES
"""
    )
    status = """Optimization completed.
-- Stationary point found.
Normal termination of Gaussian 09 at Wed Jan  1 00:00:00 2025.
"""
    return (header + "".join(step.format(i + 1) for i in range(count)) + status).encode()


def corroborated():
    text = job().decode()
    orientation = text[text.index("Standard orientation:") : text.index("Standard basis:")]
    table = """Center Atomic Forces (Hartrees/Bohr)
Number Number X Y Z
-----
1 1 0.000000000 0.000000000 0.000450000
2 1 0.000000000 0.000000000 -0.000450000
-----
"""
    archive = r"1\1\IGNORED\FOpt\RHF\STO-3G\\#p HF/STO-3G Opt\\private\\0,1\H,0,0,0\H,0,0,0.74\\Version=G09RevC.01\HF=-1.1000000\\@"
    original = orientation.replace("Standard", "Input").replace("0.740000", "-0.740000")
    return (
        text.replace(orientation, "NAtoms= 2 NActive= 2\n" + original + orientation)
        .replace("Step number", table + "Step number")
        .replace("Normal termination", original + orientation + archive + "\nNormal termination")
    ).encode()


@pytest.mark.parametrize("status", ["converged", "exhausted"])
def test_steps_follow_original_lines_and_verdict(status):
    data = b"\xef\xbb\xbf" + reader._EXAMPLES[status].replace(b"\n", b"\r\n")
    log = data.splitlines()
    v = opt.parse(data)
    assert v["source_sha256"] == sha256(data).hexdigest()
    assert v["status"] == status and v["synthetic"]
    assert v["step_count"] == len(v["steps"]) == 3
    assert v["max_steps"] == (20 if status == "converged" else 3)
    assert v["method"] == "HF" and v["basis"] == "STO-3G (5D, 7F)"
    assert v["elements"] == ["O", "H", "H"] and v["charge"] == 0
    assert v["revision"] == "G09RevD.01" and v["multiplicity"] == 1
    assert b"Opt" in log[v["route_line"] - 1] and b"Charge" in log[v["charge_line"] - 1]
    assert b"Optimization" in log[v["status_line"] - 1]
    assert b"termination" in log[v["termination_line"] - 1]
    assert v["status_line"] < v["trailing_orientation_line"] < v["termination_line"]
    for i, st in enumerate(v["steps"], 1):
        assert st["index"] == i
        assert (
            st["orientation_line"]
            < st["first_atom_line"]
            < st["last_atom_line"]
            < st["basis_line"]
            < st["scf_line"]
            < st["step_line"]
            < st["table_line"]
        )
        assert st["energy_printed"].encode() in log[st["scf_line"] - 1]
        assert f"Step number {i} ".encode() in log[st["step_line"] - 1]
        for j, line in enumerate(st["xyz"].splitlines()[2:]):
            assert line.split()[1:] == log[st["first_atom_line"] - 1 + j].decode().split()[3:]
        for j, c in enumerate(st["criteria"], 1):
            assert c["line"] == st["table_line"] + j
            assert c["key"] == opt.KEYS[j - 1]
            assert log[c["line"] - 1].split()[-1].decode() == c["flag"]
            assert c["ratio"] == c["value"] / c["threshold"]
    a, b, c = v["steps"]
    assert a["delta_first_kj_mol"] == 0 and a["delta_previous_kj_mol"] is None
    assert b["delta_first_kj_mol"] == -0.038 * 2625.499639479163
    assert (
        c["delta_previous_kj_mol"]
        == (-0.00028 if status == "converged" else -0.00011) * 2625.499639479163
    )
    assert b["criteria"][2]["flag"] == "NO"
    assert c["criteria"][-1]["flag"] == ("YES" if status == "converged" else "NO")


@pytest.mark.parametrize("flag", [b"YES", b"NO"])
def test_rounded_equality_keeps_flag_independent_of_job(flag):
    raw = corroborated().replace(b"450 NO", b"450 " + flag)
    v = opt.parse(raw)
    assert v["status"] == "converged" and v["step_count"] == 1
    row = v["steps"][0]["criteria"][0]
    assert row["flag"] == flag.decode() and row["ratio"] == 1
    assert not v["synthetic"]


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("NActive= 2", "NActive= 1"),
        ("NAtoms= 2", "NAtoms= 3"),
        ("-0.740000", "-0.750000"),
        ("0.740000", "0.750000"),
        ("1 1 0.000000000", "1 8 0.000000000"),
        ("Hartrees/Bohr", "eV/Angstrom"),
        ("0.000450000", "NaN"),
        (" .10000D-03", " .10002D-01"),
        (r"\FOpt", r"\Scan"),
        (r"\RHF", r"\RB3LYP"),
        (r"\H,0,0,0.74", r"\H,0,0,0.75"),
        (r"\\0,1", r"\\1,2"),
        ("Version=G09RevC", "Version=G09RevD"),
        ("HF=-1.1000000", "HF=-1.1000001"),
        (r"\\@", r"\@"),
        (r"\\#p HF", r"\\#p MP2"),
    ],
)
def test_additional_evidence_must_agree(old, new):
    _reject(corroborated(), old, new)


def _reject(data, old, new):
    assert old.encode() in data
    with pytest.raises(opt.InvalidOptimization):
        opt.parse(data.replace(old.encode(), new.encode(), 1))


@pytest.mark.parametrize(
    "route",
    [
        "Freq",
        "SP",
        "Opt Freq",
        "Opt IRC",
        "Opt=TS",
        "Opt(QST3)",
        "Opt=(CalcAll)",
        "Opt(ModRedundant)",
        "Opt Scan",
        "Opt=Restart",
        "Opt Counterpoise=2",
        "Opt TD",
        "Opt SCRF=SMD",
        "Opt ONIOM",
        "Opt NoSymm",
        "Opt EmpiricalDispersion=GD3",
        "Opt ReadIsotopes",
        "Opt=(MaxCycle=3)",
        "Opt=()",
        "Opt=(Loose,Tight)",
        "Opt=MaxStep=0",
        "Opt Opt",
    ],
)
def test_scope(route):
    _reject(DONE, "Opt(MaxCycles=20)", route)


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("Gaussian 09:", "Gaussian 16:"),
        ("G09RevD.01", "Rev01"),
        ("Charge = 0", "Charge = 1"),
        ("Multiplicity = 1", "Multiplicity = 2"),
        (" Charge =", " --Link1--\n Charge ="),
        (" Charge =", " C(Fragment= 2)\n Charge ="),
        (" Charge =", " O(Iso= 18)\n Charge ="),
        (" Charge =", " Excited State 1\n Charge ="),
        (" Charge =", " Frequencies -- 100\n Charge ="),
        (" Charge =", " SCRF=Water\n Charge ="),
        (" Charge =", " SCF has not converged\n Charge ="),
        (" Charge =", " #p HF/STO-3G Opt\n Charge ="),
        ("5 beta", "4 beta"),
        ("STO-3G (5D", "6-31G (5D"),
        ("HF/STO-3G", "UHF/STO-3G"),
        ("RHF", "RB3LYP"),
        ("-74.921000000", "NaN"),
        ("A.U.", "eV"),
        ("6 cycles", "0 cycles"),
        ("SCF Done:", "SCF Failed:"),
        ("SCF Done:", "SCF Done: E(RHF) = -1.0000 A.U. after 2 cycles\n SCF Done:"),
        ("Standard orientation:", "Input orientation:"),
        ("Angstroms", "Bohr"),
        ("0.820000", "0.82"),
        ("1 8 0", "1 6 0"),
        ("2 1 0", "3 1 0"),
        ("1 8 0", "1 8 -1"),
        ("Step number 2", "Step number 3"),
        ("out of a maximum of 20", "out of a maximum of 21"),
        ("Item ", "Item Invalid "),
        ("Maximum Force", "RMS Force"),
        ("NO\n", "YES\n"),
        ("0.012800", "0.000800"),
        ("0.000450", "0.000000"),
        ("0.000450", "0.000460"),
        ("0.012800", "0.01280"),
        ("Optimization completed.", "Optimization stopped."),
        ("-- Stationary point found.", ""),
        ("Normal termination", "Error termination"),
        ("2025.", "2025"),
        ("Normal termination", "Step number 4 out of a maximum of 20\nNormal termination"),
    ],
)
def test_missing_inconsistent_or_reordered_rows(old, new):
    _reject(DONE, old, new)


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("NStep=   3", "NStep=   2"),
        ("Optimization stopped.", "Optimization completed."),
        ("steps exceeded", "steps exhausted"),
        ("link 9999", "link 9998"),
        ("l9999.exe", "l502.exe"),
        ("Error termination via", "Normal termination via"),
        ("Job cpu time:", ""),
        ("File lengths", ""),
        ("Scr= 0", "Scr="),
        ("Charge =", "Convergence failure\n Charge ="),
    ],
)
def test_step_limit_needs_specific_failure_and_complete_ending(old, new):
    _reject(STOP, old, new)


def test_echo_cannot_swap_or_become_extra_frame():
    head, _, tail = DONE.rpartition(b" Standard orientation:")
    with pytest.raises(opt.InvalidOptimization, match="末尾"):
        opt.parse(head + b" Standard orientation:" + tail.replace(b"0.760000", b"0.750000"))
    without = head + b" Normal termination" + tail.split(b" Normal termination", 1)[1]
    assert opt.parse(without)["trailing_orientation_line"] is None
    for bad in [head, DONE + DONE, STOP + DONE, DONE + STOP, DONE + b"junk", DONE[:700], STOP[:-3]]:
        with pytest.raises(opt.InvalidOptimization):
            opt.parse(bad)


def test_supported_dft_and_nonmonotonic_energy():
    changed = (
        DONE.replace(b"HF/STO-3G", b"B3LYP/6-31G(d,p)")
        .replace(b"STO-3G (5D", b"6-31G** (5D")
        .replace(b"RHF", b"RB3LYP")
        .replace(b"74.959280000", b"74.950000000")
    )
    result = opt.parse(changed)
    assert result["method"] == "B3LYP" and result["steps"][-1]["delta_previous_kj_mol"] > 0
    assert result["status"] == "converged"


def test_bounded_text_and_work():
    for raw in [
        None,
        "",
        b"",
        b"\xff",
        b"\x00" + DONE,
        b"\r" + DONE,
        b"a" * 8193 + b"\n" + DONE,
        b"\n" * 100001 + DONE,
        b"\n" * opt.MAX_FILE + DONE,
    ]:
        with pytest.raises(opt.InvalidOptimization):
            opt.parse(raw)
    assert opt.parse(job(200))["atom_count"] == 200
    assert opt.parse(job(count=500))["step_count"] == 500
    for data in (job(201), job(count=501), job(102, 491)):
        with pytest.raises(opt.InvalidOptimization, match="500"):
            opt.parse(data)
