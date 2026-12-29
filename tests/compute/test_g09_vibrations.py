"""Independent, invented miniature printouts. No Gaussian invocation or copied molecular data."""

from hashlib import sha256

import pytest

from molweave.compute import _g09_vibrations as reader
from molweave.compute import parse_gaussian_log
from molweave.g09_vibrations import _EXAMPLE

HEADER = """Center Atomic Atomic Coordinates (Angstroms)
Number Number Type X Y Z
--------"""
START = """Entering Gaussian System, Link 0=g09
Gaussian 09: G09RevD.01
--------
#P B3LYP/6-31G* Freq
--------
SYNTHETIC STRUCTURE / FORMAT TEST
Charge = 0 Multiplicity = 1
"""
ORIENTATION = f"""Standard orientation:
--------
{HEADER}
1 8 0 0.000000 0.000000 -1.160000
2 6 0 0.000000 0.000000 0.000000
3 8 0 0.000000 0.000000 1.160000
--------
"""
BODY = """Standard basis: 6-31G(d) (6D, 7F)
NAtoms= 3 NActive= 3
11 alpha electrons 11 beta electrons
SCF Done: E(RB3LYP) = -180.00 A.U. after 4 cycles
Harmonic frequencies (cm**-1), IR intensities (KM/Mole), Raman scattering
activities (A**4/AMU), depolarization ratios for plane and unpolarized
incident light, reduced masses (AMU), force constants (mDyne/A),
and normal coordinates:
"""
END = """- Thermochemistry -
Atom 1 has atomic number 8 and mass 15.99491
Atom 2 has atomic number 6 and mass 12.00000
Atom 3 has atomic number 8 and mass 15.99491
Molecular mass: 43.98982 amu.
Normal termination of Gaussian 09 at Sun Jun  1 00:00:00 2025.
"""
FIRST = """Atom AN X Y Z X Y Z X Y Z
1 8 0.33 0.00 0.00 0.00 0.33 0.00 0.00 0.00 -0.71
2 6 -0.88 0.00 0.00 0.00 -0.88 0.00 0.00 0.00 0.00
3 8 0.33 0.00 0.00 0.00 0.33 0.00 0.00 0.00 0.71
"""
LAST = """Atom AN X Y Z
1 8 0.00 0.00 0.33
2 6 0.00 0.00 -0.88
3 8 0.00 0.00 0.33
"""


def linear(freq=(500, 500, 1300, 2010), ir=(5, 2, 0, 991)):
    # Equally displaced ends and a central atom with the opposite momentum.
    o = 15.99491
    r = 2 * o / 12
    mu = (2 * o + 12 * r * r) / (2 + r * r)
    masses = [mu, mu, o, mu]
    k = [f * abs(f) * m * 5.89183e-7 for f, m in zip(freq, masses, strict=True)]
    s = START + ORIENTATION + BODY
    for sl, tags, rows in [(slice(3), "1 2 3\nPIU PIU SGG\n", FIRST), (slice(3, 4), "4\nSGU\n", LAST)]:
        s += tags
        for tag, seq in zip(
            ("Frequencies", "Red. masses", "Frc consts", "IR Inten"), (freq, masses, k, ir), strict=True
        ):
            s += tag + " -- " + " ".join(f"{x:.4f}" for x in seq[sl]) + "\n"
        s += rows
    return (s + END).encode()


def test_linear_two_blocks_native_indices_and_both_orientations():
    # Different axes for Input (x) and Standard (z). Never borrow the first table.
    inp = (
        ORIENTATION.replace("Standard", "Input")
        .replace("0.000000 0.000000 -1.160000", "-1.160000 0.000000 0.000000")
        .replace("0.000000 0.000000 1.160000", "1.160000 0.000000 0.000000")
    )
    data = linear().replace(ORIENTATION.encode(), (inp + ORIENTATION).encode()).replace(b"\n", b"\r\n")
    data = b"\xef\xbb\xbf" + data
    v = reader.parse(data)
    rows = data.decode("utf-8-sig").splitlines()
    assert v["mode_count"] == 4 and v["linear"] and v["elements"] == ["O", "C", "O"]
    assert v["revision"] == "G09RevD.01" and v["method"] == "B3LYP" and v["scf_method"] == "RB3LYP"
    assert v["basis"] == "6-31G(d) (6D, 7F)" and not v["has_raman"]
    assert v["xyz"].splitlines()[2] == "O 0.000000 0.000000 -1.160000"
    assert v["source_sha256"] == sha256(data).hexdigest()
    assert rows[v["orientation_line"] - 1] == "Standard orientation:"
    assert rows[v["frequency_line"] - 1].startswith("Harmonic")
    assert rows[v["termination_line"] - 1].startswith("Normal termination")
    assert [m["ir_km_mol"] for m in v["modes"]] == [5, 2, 0, 991]
    assert [m["near_indices"] for m in v["modes"]] == [[2], [1], [], []]
    for i, m in enumerate(v["modes"]):
        assert m["index"] == i + 1 and m["raman_a4_amu"] is None
        assert rows[m["line"] - 1].startswith("Frequencies")
        assert rows[m["first_atom_line"] - 1].startswith("1 8 ")
        assert rows[m["last_atom_line"] - 1].startswith("3 8 ")
    assert v["modes"][2]["displacements"] == [[0, 0, -0.71], [0, 0, 0], [0, 0, 0.71]]
    assert v["modes"][3]["displacements"][1] == [0, 0, -0.88]


@pytest.mark.parametrize("f,neighbors", [(36.1001, [2]), (36.1000, [])])
def test_rounding_boundary_and_missing_peak_not_zero_fill(f, neighbors):
    v = reader.parse(linear(freq=(f, 41.1001, 100, 2300), ir=(0, 0, 0, 0)))
    assert v["low_count"] == 2 and not v["negative_count"]
    assert v["modes"][0]["near_indices"] == neighbors
    assert all(m["ir_km_mol"] == 0 and m["raman_a4_amu"] is None for m in v["modes"])
    assert "打印零" in "".join(v["warnings"])


def test_imaginary_and_printed_zero_not_grouped():
    v = reader.parse(linear(freq=(-158, 0, 2, 1250), ir=(8, 2, 7, 0)))
    assert v["low_count"] == 2 and v["negative_count"] == 1
    assert v["modes"][0]["frequency_cm1"] == -158 and v["modes"][0]["force_constant_mdyne_a"] < 0
    assert not any(m["near_indices"] for m in v["modes"])


def test_semiempirical_internal_representation_and_repeated_link_counts():
    data = (
        linear()
        .replace(b"B3LYP/6-31G*", b"AM1")
        .replace(b"RB3LYP", b"RAM1")
        .replace(b"6-31G(d)", b"VSTO-6G")
        .replace(b"NAtoms= 3", b"NAtoms= 3 NQM= 3 NTot= 3.\nNAtoms= 3")
    )
    v = reader.parse(data)
    assert v["method"] == "AM1" and v["basis"].startswith("VSTO-6G")
    assert any("内部表示" in s for s in v["warnings"])
    with pytest.raises(ValueError):
        reader.parse(data.replace(b"VSTO-6G", b"6-31G(d)"))


@pytest.mark.parametrize("label", [b"Charge=", b"Charge ="])
def test_synthetic_water_printed_raman_and_no_false_opt(label):
    data = _EXAMPLE.replace(b"Molecular mass:", label + b" 0.000 electrons\nMolecular mass:").replace(
        b" Normal termination",
        b" Optimization completed.\n -- Stationary point found.\n Normal termination",
    )
    v = reader.parse(data)
    assert v["mode_count"] == 3 and not v["linear"] and v["has_raman"]
    assert [m["raman_a4_amu"] for m in v["modes"]] == [0.5, 7, 2.7]
    assert [m["reduced_mass_u"] for m in v["modes"]] == [1.075, 1.0524, 1.0817]
    assert [m["force_constant_mdyne_a"] for m in v["modes"]] == [1.6214, 8.261, 8.5047]
    assert v["modes"][0]["displacements"][2] == [-0.46, 0, -0.53]
    assert "Raman 活性" in "".join(v["warnings"])
    assert parse_gaussian_log(data.decode())["raman_activities"] == [0.5, 7, 2.7]


@pytest.mark.parametrize(
    "old,new",
    [
        ("G09RevD.01", "G16RevD.01"),
        ("G09RevD.01", "G09RevX.00"),
        ("Gaussian 09:", "Gaussian 16:"),
        ("Normal termination", "Error termination"),
        ("Normal termination", "SCF not converged\nNormal termination"),
        ("Normal termination", "--Link1--\nNormal termination"),
        ("Normal termination", "# HF/STO-3G Freq\nNormal termination"),
        ("Normal termination", "Gaussian 16: fake\nNormal termination"),
        ("Freq", "Opt Freq"),
        ("Freq", "Freq=HPModes"),
        ("Freq", "Freq=(ReadIsotopes)"),
        ("Freq", "Freq=Raman"),
        ("Freq", "Freq Counterpoise=2"),
        ("Freq", "Freq ONIOM"),
        ("Freq", "Freq SCRF=Water"),
        ("Freq", "Freq Freq"),
        ("Freq", "SP"),
        ("Charge =", "C(Iso=13)\nCharge ="),
        ("Charge =", "Charge = 0 Multiplicity = 1\nCharge ="),
        ("Charge = 0", "Charge = -2"),
        ("Charge = 0", "Charge = 1"),
        ("Multiplicity = 1", "Multiplicity = 3"),
        ("Standard orientation:", "Input orientation:"),
        ("Standard orientation:", "Standard orientation:\nStandard orientation:"),
        ("Coordinates (Angstroms)", "Coordinates (Bohr)"),
        ("1 8 0 0.000000", "1 0 0 0.000000"),
        ("1 8 0 0.000000", "1 8 1 0.000000"),
        ("2 6 0", "1 6 0"),
        ("1.160000", "NaN"),
        ("-1.160000", "1.160000"),
        ("2 6 0 0.000000", "2 6 0 0.000050"),
        ("NAtoms= 3", "NAtoms= 2"),
        ("NActive= 3", "NActive= 2"),
        ("NActive= 3", "NActive= 3 NActive= 2"),
        ("NActive= 3", "NActive= 3.5"),
        ("NActive= 3", "NActive= 3\nNQM= 2"),
        ("RB3LYP", "RHF"),
        ("6-31G(d)", "6-31++G(d)"),
        ("6-31G(d)", "6-31G(d)/path"),
        ("-180.00", "NaN"),
        ("-180.00", "******"),
        ("SCF Done:", "SCF Done:\nSCF Done:"),
        ("Harmonic frequencies", "Harmonic frequencies\nHarmonic frequencies"),
        ("KM/Mole", "esu"),
        ("AMU), force", "amu), xxxx"),
        ("1 2 3", "1 3 2"),
        ("4\nSGU", "3\nSGU"),
        ("4\nSGU", "5\nSGU"),
        ("SGU", "=RUN()"),
        ("PIU PIU", "PIU"),
        ("Frequencies --", "Frequencies ---"),
        ("500.0000", "NaN"),
        ("1300.0000", "400.0000"),
        ("1300.0000", "1301.0000"),
        ("1300.0000", "1300.00"),
        ("IR Inten -- 5.0000", "IR Inten -- -5.0000"),
        ("IR Inten -- 991.0000", "IR Inten --"),
        ("IR Inten -- 991.0000", "IR Inten -- 991.0000 2.0000"),
        ("Red. masses --", "Bad masses --"),
        ("Frc consts --", "Red. masses --"),
        ("Atom AN X Y Z", "Atom AN Z Y X"),
        ("1 8 0.33", "1 1 0.33"),
        ("1 8 0.33", "2 8 0.33"),
        ("1 8 0.33", "1 8 .33"),
        ("1 8 0.33", "1 8 0.12"),
        ("1 8 0.33", "1 8 0.33333"),
        ("2 6 -0.88", "2 6 0.88"),
        ("1 8 0.33", "1 8 0.33 0.32"),
        ("3 8 0.00 0.00 0.33", "3 8 0.00 0.00"),
        ("- Thermochemistry -", "4 8 0.00 0.00 0.00\n- Thermochemistry -"),
        ("- Thermochemistry -", "Frequencies -- 1.0000\n- Thermochemistry -"),
        ("12.00000", "13.00335"),
        ("Atom 1 has", "Atom 2 has"),
        ("43.98982", "NaN"),
        ("Molecular mass", "AtmWgt= 1 2 3\nMolecular mass"),
        ("Normal termination", "Frequencies -- 5020.0000\nNormal termination"),
        ("Normal termination", "1\\1\\dummy\nNormal termination"),
    ],
)
def test_reject_ambiguous_and_malformed_fields(old, new):
    data = linear()
    assert old.encode() in data
    with pytest.raises(ValueError):
        reader.parse(data.replace(old.encode(), new.encode(), 1))


@pytest.mark.parametrize(
    "edit",
    [
        lambda b: b[:-16],
        lambda b: b + b,
        lambda b: b + b"trailing",
        lambda b: b + b"\x00",
        lambda b: b[:100] + b[-100:],
        lambda b: b.replace(LAST.encode(), b""),
        lambda b: b.replace(FIRST.encode(), LAST.encode()),
        lambda b: b.replace(LAST.encode(), LAST.encode() * 2),
        lambda b: b.replace(
            LAST.encode(),
            LAST.encode()
            .replace(b"0.00 0.00 0.33", b"0.33 0.00 0.00")
            .replace(b"0.00 0.00 -0.88", b"-0.88 0.00 0.00"),
        ),
        lambda b: b.replace(
            ORIENTATION.encode(),
            ORIENTATION.replace("Standard", "Input").replace("1.160000", "1.150000").encode()
            + ORIENTATION.encode(),
        ),
        lambda b: b.replace(b" 0.000000 -1.16", b" 0.000000 -0.16"),
        lambda b: b.replace(
            ORIENTATION.encode(),
            ORIENTATION.replace("0.000000 -1.16", "-1.160000 0.00")
            .replace("0.000000 1.16", "1.160000 0.00")
            .encode(),
        ),
    ],
)
def test_single_step_and_unchanged_axes(edit):
    with pytest.raises(ValueError):
        reader.parse(edit(linear()))


@pytest.mark.parametrize(
    "before,after",
    [
        ("0.5000     7.0000", "0.5000"),
        ("0.5000     7.0000", "0.5000    -7.0000"),
        ("Depolar (P)", "Depolar (U)"),
        ("0.8571", "1.1000"),
        ("Freq=Raman", "Freq=NoRaman"),
        ("0.53", "*****"),
        ("1600.0000", "-1600.0000"),
        ("  42.0000", "       inf"),
    ],
)
def test_print_columns_must_be_complete(before, after):
    assert before.encode() in _EXAMPLE
    with pytest.raises(ValueError):
        reader.parse(_EXAMPLE.replace(before.encode(), after.encode(), 1))


def test_optional_packed_record_must_agree():
    info = r"1\1\dummy\Freq\RB3LYP\6-31G(d)\test\\#P B3LYP/6-31G* Freq\\title\\0,1\O\C\O\\Version=G09RevD.01\NImag=0\\@"
    data = linear().replace(
        END.splitlines()[-1].encode(), (info + "\n" + END.splitlines()[-1]).encode()
    )
    assert reader.parse(data)["linear"]
    for key in (r"\Freq", r"\RB3LYP", "6-31G(d)", r"\0,1", "G09RevD.01", "NImag=0", "@"):
        changed = data.replace(info.encode(), info.replace(key, "bogus").encode())
        with pytest.raises(ValueError):
            reader.parse(changed)


@pytest.mark.parametrize(
    "data",
    [b"", None, b"\xff", b"\x00", b"x" * 8193, b"\n" * 100001, b"x" * (reader.MAX_FILE + 1)],
    ids=("empty", "none", "encoding", "binary", "line", "lines", "oversize"),
)
def test_bounds(data):
    with pytest.raises(ValueError):
        reader.parse(data)
