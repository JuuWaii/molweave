"""Handwritten teaching inputs. No imported decks and no external Gaussian program."""

from hashlib import sha256

import pytest

from molweave.chemistry.writers import header, molecule
from molweave.compute import _g09_input as reader
from molweave.visual.formats import read_xyz

WATER = "O 0 0 0\nH 0.76 0 .59\nH -.76 0 .59"


def deck(atoms=WATER, *, state="0 1", route="# HF/STO-3G SP", title="练习 · 未执行", preamble=""):
    return f"{preamble}{route}\n\n{title}\n\n{state}\n{atoms}\n\n".encode()


def test_byte_identity_original_lines_and_exact_signed_coordinate_tokens():
    data = deck(
        "1, -0.00000000, .60000000000001D+00, 0\n"
        "o\t+.00e02 0 0.\nH +7.66000d-01 -0.60 +1.23456789123456789123E-5",
        preamble="%chk=C:\\Users\\private\\文件.chk\n%mem=1GB\n%nprocshared=2\n",
        route="#p Opt=(Tight, CalcFC) Freq\nB3LYP/6-31++G(d,p) Units = Angstrom",
        title="private title\n第二行不进入结构",
        state="+0, 1",
    )
    raw = b"\xef\xbb\xbf" + data.replace(b"\n", b"\r\n")
    view = reader.parse(raw)
    assert "private" not in str(view) and "B3LYP" not in str(view) and "第二行" not in str(view)
    assert (view["charge"], view["multiplicity"], view["electrons"]) == (0, 1, 10)
    assert view["source_sha256"] == sha256(raw).hexdigest() != reader.parse(data)["source_sha256"]
    assert (
        view["route_line"],
        view["charge_line"],
        view["first_atom_line"],
        view["last_atom_line"],
    ) == (4, 10, 11, 13)
    assert view["unit"] == "angstrom" and view["units_explicit"] and view["formula"] == "H2O"
    assert [(a["index"], a["line"], a["atomic_number"]) for a in view["atoms"]] == [
        (1, 11, 1),
        (2, 12, 8),
        (3, 13, 1),
    ]
    xyz = view["xyz"]
    assert xyz.endswith(
        "H -0.00000000 .60000000000001E+00 0\nO +.00e02 0 0.\nH +7.66000E-01 -0.60 +1.23456789123456789123E-5\n"
    )
    assert sha256(xyz.encode()).hexdigest() == view["xyz_sha256"]
    assert view["source_sha256"] in xyz and "atom-lines=11-13" in xyz
    assert [a["element"] for a in read_xyz(xyz).atoms] == ["H", "O", "H"]


@pytest.mark.parametrize(
    ("method", "basis", "job", "solvent"),
    [
        ("B3LYP", "6-31G(d,p)", "Opt=Tight Freq", None),
        ("wB97XD", "6-311++G(d,p)", "Opt=Tight Freq=Raman", None),
        ("PBE1PBE", "6-31++G(d,p)", "SP", "SMD"),
        ("PBE1PBE", "6-311++G(d,p)", "NMR=GIAO", "IEFPCM"),
        ("MP2", "6-311++G(d,p)", "SP", None),
        ("HF", "STO-3G", "Pop=Full", None),
        ("B3LYP", "6-31G(d,p)", "Pop=NBO", None),
        ("B3LYP", "6-31++G(d,p)", "Polar", None),
        ("B3LYP", "6-31++G(d,p)", "TD=(Singlets,NStates=10)", None),
    ],
)
def test_molweave_generated_ordinary_templates(method, basis, job, solvent):
    plan = {
        "method": method,
        "basis": basis,
        "solvent_model": "Water" if solvent else None,
        "continuum": solvent,
    }
    system = {"charge": 0, "multiplicity": 1, "atoms": read_xyz("3\nexample\n" + WATER).atoms}
    raw = header(plan, system, "s1-trial", job) + molecule(system, "s1-trial")
    v = reader.parse(raw.encode())
    assert v["formula"] == "H2O" and not v["units_explicit"]
    assert [a["element"] for a in v["atoms"]] == ["O", "H", "H"]
    assert not any(part in str(v) for part in ("s1-trial", "IEFPCM", "SMD", "Water", "chk"))


@pytest.mark.parametrize(
    ("route", "atoms", "state", "formula", "electrons"),
    [
        ("#P SP PBE1PBE/6-31G(d,p) SCF=Tight Int=UltraFine NoSymm 5D", "cL 0 0 0", "-1 1", "Cl", 18),
        ("#P Freq ROHF/CC-PVTZ 5D 7F\n SCF=(Tight) INT=FINE", "8 0 0 0\n8 .0 .0 1.21", "0 3", "O2", 16),
        ("# B3LYP/def2-SVP opt Units=Ang", "Li 0 0 -1.95\n" + WATER, "1 1", "H2LiO", 12),
        ("#n PM6 opt", "N 0 0 0\nH 0 0 1\n1 0 1 0\nH 1 0 0", "0 1", "H3N", 10),
        ("# UHF/6-31G** Freq=NoRaman", "O 0 0 0\nH .98 0 0", "0 2", "HO", 9),
    ],
)
def test_formal_state_and_conventional_spellings(route, atoms, state, formula, electrons):
    v = reader.parse(deck(atoms, state=state, route=route))
    assert (v["formula"], v["electrons"]) == (formula, electrons)
    assert v["unit"] == "angstrom" and v["units_explicit"] == ("Units=" in route)


@pytest.mark.parametrize(
    "route",
    [
        "# HF/sto-3g Units=Bohr",
        "# HF/STO-3G Units=AU",
        "#HF/sto-3g\n Units=Angstrom Units=Ang",
        "# Opt HF/STO-3G Units=(Angstrom,Rad)",
        "# HF/STO-3G geom=check",
        "#p opt geom=allcheck",
        "#p hf/chkbasis",
        "#p HF/sto-3g Guess=Read",
        "#p HF/sto-3g Guess=(Read,Mix)",
        "#p HF/sto-3g Geom=Connectivity",
        "#p opt=(modredundant) b3lyp/6-31g(d)",
        "# HF/STO-3G Counterpoise=2",
        "#P oniom(b3lyp/sto-3g:uff) opt",
        "#p B3LYP/GenECP",
        "#p qst2 HF/sto-3g",
        "#P HF/STO-3G Opt=(TS,CalcFC)",
        "# PBE1PBE/6-31G(d,p) external=private",
        "# opt\n @private",
        "#p HF/sto-3g\n#p B3LYP/sto-3g",
        "#p b3lyp/6-31g(d) ! unknown",
        "#p HF/sto-3g Opt SP",
        "#p HF/STO-3G SCF=Restart",
        "#p",
        "HF/STO-3G",
        "#p Opt=ReadFC",
        "#p b3lyp/sto-3g scf=(tight,unknown)",
    ],
)
def test_untrusted_special_or_ambiguous_routes_cannot_supply_coordinates(route):
    with pytest.raises(ValueError, match="行") as exc:
        reader.parse(deck(route=route))
    assert "private" not in str(exc.value)


@pytest.mark.parametrize(
    "raw",
    [
        b"",
        b"MZ\x00\xff",
        b"\xef\xbb\xbf\xef\xbb\xbf" + deck(),
        deck() + b"\0",
        deck().replace(b"\n", b"\r"),
        deck() + b"private" * (40000),
        deck(preamble="%oldchk=private\n"),
        deck(preamble="%chk=test\n%chk=private\n"),
        deck(preamble="%substitutelink=private\n"),
        deck(preamble="@private\n"),
        deck(title="@private"),
        deck(title="--LinK1--"),
        deck(title=""),
        deck(title="a\n" * 6),
        deck() + b"--Link1--\n" + deck(),
        deck() + deck(),
        deck() + b"1 2 1.0\n",
        deck() + b"@private\n",
        deck() + b"B 1 2 F\n",
        deck() + b"\n0 1\nC 0 0 0\n\n",
        deck().replace(b"\n\n", b"\n"),
        deck().replace(b"\n\n0", b"\n0"),
        deck(title="0 1\nH 0 0 0"),
        deck(title="private\u202e"),
        deck(title="x" * 4097),
        deck() + b"\n" * 4096,
        deck(route="#P opt" + "\n x" * 16),
    ],
)
def test_binary_encoding_layout_and_job_boundaries(raw):
    with pytest.raises(ValueError) as exc:
        reader.parse(raw)
    assert "private" not in str(exc.value)


@pytest.mark.parametrize(
    "row",
    [
        "",
        "8",
        "O\nH 1 r\nH 1 r 2 a",
        "O 0 0 0 0",
        "O 0 0 0 F",
        "O 0 0",
        "O-Bq 0 0 0",
        "O1 0 0 0",
        "O(Fragment=1) 0 0 0",
        "Bq 0 0 0",
        "X 0 0 0",
        "Tv 0 0 0",
        "119 0 0 0",
        "0 0 0 0",
        "8.0 0 0 0",
        "D 0 0 0",
        "O(iso=18) 0 0 0",
        "O 0,0 0 0",
        "O 1,21 0.0 0.0",
        "O 0.2 0 0\nO .25 0 0",
        "O 0 0 0\nO 0 0 0",
        "O 0 0 0\n\nO 1 0 0",
        "O 0 0 0\nTV 1.1 0 0",
        "O NaN 0 0",
        "O 0.0 Inf 0",
        "O 1/2 0 0",
        "O 1e400 0 0",
        "O 100000 0 0",
        "O 1D-400 0 0",
        "O -0.0 0 0" + ("1" * 48),
        "O 0 ０ 0",
        "O 0 0 0 @private",
    ],
)
def test_ambiguous_or_invalid_structure_never_partially_converted(row):
    with pytest.raises(ValueError, match="行") as exc:
        reader.parse(deck(row))
    assert "private" not in str(exc.value)


def test_state_and_size_boundaries():
    for state in ("", "0", "0 1 0 1", "0 1 0", "1 1", "0 0", "0 13", "0 2", "-999 2", "10 1", "0 1.0"):
        with pytest.raises(ValueError):
            reader.parse(deck(state=state))
    atoms = "\n".join(f"He 0 0 {i}" for i in range(512))
    assert reader.parse(deck(atoms))["atom_count"] == 512
    with pytest.raises(ValueError, match="512"):
        reader.parse(deck(atoms + "\nHe 0 0 512"))


def test_missing_final_newline_does_not_hide_incomplete_last_atom():
    raw = deck().rstrip(b"\n")
    view = reader.parse(raw)
    assert view["atoms"][-1]["z"] == ".59"
    assert any("末行" in s for s in view["warnings"])
    with pytest.raises(ValueError, match="四列"):
        reader.parse(raw.rsplit(b" ", 1)[0])


def test_decimal_xyz_exact_signed_expansion_even_beyond_context_precision():
    from decimal import Decimal, localcontext

    raw = deck(
        "C +1.2345678901234567890123456789012345e+01 -1.23000d-4 2.0E3\n"
        "C 0E+999999999999999999999999999999999 -0d-99999999999999999999999999999999 5E-324"
    )
    v = reader.parse(raw)
    with localcontext() as ctx:
        ctx.prec = 3
        rendered = reader.decimal_xyz(v).decode("ascii")
    assert len(rendered) < 1024 and rendered.endswith("\n")
    assert rendered.splitlines()[:2] == v["xyz"].splitlines()[:2]
    assert rendered.splitlines()[2] == "C 12.345678901234567890123456789012345 -0.000123000 2000"
    assert rendered.splitlines()[3] == "C 0 -0 0." + "0" * 323 + "5"
    for row, atom in zip(rendered.splitlines()[2:], v["atoms"], strict=True):
        for token, axis in zip(row.split()[1:], "xyz", strict=True):
            # Decimal itself cannot construct 0E±(33 digits), regardless of its exact zero value.
            if atom["index"] == 2 and axis in "xy":
                assert Decimal(token).is_zero()
            else:
                assert Decimal(token) == Decimal(atom[axis])
    # The interoperable representation is additive. Do not mutate the original proof.
    assert v == reader.parse(raw)
    assert "5E-324" in v["xyz"] and "0E+99999999999" in v["xyz"]
    for token in ("1E-99999999999999999999", "-1D+99999999999999999999"):
        with pytest.raises(ValueError, match="指数"):
            reader.parse(deck("C " + token + " 0 0"))
        with pytest.raises(ValueError, match="指数"):
            reader._decimal(token.replace("D", "E"))
