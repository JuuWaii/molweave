"""Offline geometry, file round trips and bounded-scale regressions."""

import json
from copy import deepcopy

import numpy as np
import pytest
from rdkit import Chem

from molweave import visual

DIMER = """6
water dimer initial geometry
O 0 0 0
H 0.9572 0 0
H -0.239 0.927 0
O 2.9 0 0
H 3.486 0.757 0
H 3.486 -0.757 0
"""

PDB = """HETATM   15  O   HOH A   1       0.000   0.000   0.000  1.00  0.00           O
HETATM   22  H1  HOH A   1       0.957   0.000   0.000  1.00  0.00           H
HETATM   33  H2  HOH A   1      -0.239   0.927   0.000  1.00  0.00           H
CONECT   15   22   33
END"""

POSCAR = """Silicon
1.0
5.43 0 0
0 5.43 0
0 0 5.43
Si
8
Direct
0 0 0
0 0.5 0.5
0.5 0 0.5
0.5 0.5 0
0.25 0.25 0.25
0.25 0.75 0.75
0.75 0.25 0.75
0.75 0.75 0.25"""

CIF = """data_Si
_space_group_name_H-M_alt 'P 1'
_cell_length_a 5.43(1)
_cell_length_b 5.43
_cell_length_c 5.43
_cell_angle_alpha 90
_cell_angle_beta 90
_cell_angle_gamma 90
loop_
_atom_site_label
_atom_site_fract_x
_atom_site_fract_y
_atom_site_fract_z
_atom_site_occupancy
Si1 0 0 0 1
Si2 .25 .25 .25 1
"""


def system(text, fmt="xyz", **kwargs):
    return {
        "id": "s1",
        "name": "示例",
        "role": "primary",
        "format": fmt,
        "text": text,
        "charge": 0,
        "multiplicity": 1,
        **kwargs,
    }


def test_dimer_data_and_numbering():
    data = system(DIMER, fragments=[[1, 2, 3], [4, 5, 6]])
    original = deepcopy(data)
    s = visual.prepare_structure(data)
    assert data == original
    assert s["formula"] == "H4O2" and len(s["bonds"]) == 4
    assert s["original"] == DIMER
    assert visual.prepare_structure(system(s["xyz"]))["atoms"] == s["atoms"]
    assert visual.distance(s, 2, 4) == pytest.approx(1.9428)
    assert visual.angle(s, 2, 1, 3) == pytest.approx(104.46, abs=0.04)
    m = visual.measure_geometry(s)
    assert len(m["distances"]) == 15
    assert len(m["angles"]) == 2
    assert len(m["hbond_candidates"]) == 1
    assert m["hbond_candidates"][0] == pytest.approx([1, 2, 4, 1.9428, 2.9, 180.0])
    for a, b in [(0, 1), (1, 1), (1, 7), (False, 1)]:
        with pytest.raises(ValueError):
            visual.distance(s, a, b)
    s["fragments"][0].append(7)
    assert data == original


def test_smiles_geometry_and_reproducibility():
    s = visual.prepare_structure(system("CCO", "smiles"))
    assert s["xyz"] == visual.prepare_structure(system("CCO", "smiles"))["xyz"]
    assert s["source"].startswith("ETKDGv3")
    assert s["formula"] == "C2H6O"
    mol = Chem.MolFromMolBlock(s["sdf"], removeHs=False)
    assert mol.GetNumAtoms() == 9 and mol.GetConformer().Is3D()
    assert 1.35 < visual.distance(s, 2, 3) < 1.55
    assert "初猜" in "".join(s["warnings"])
    dimer = visual.prepare_structure(system("O.O", "smiles"))
    assert dimer["source"] == "water_dimer_guess"
    assert visual.distance(dimer, 1, 4) == pytest.approx(2.9)
    assert visual.angle(dimer, 5, 4, 6) == pytest.approx(104.52)
    assert len(visual.measure_geometry(dimer)["hbond_candidates"]) == 1


def test_unknown_spin_and_radicals():
    s = visual.prepare_structure(system("[CH3]", "smiles", multiplicity=2))
    assert s["formula"] == "CH3"
    s = visual.prepare_structure(system("[NH4+]", "smiles", charge=None, multiplicity=None))
    assert s["formal_charge"] == 1 and s["charge"] is None and s["multiplicity"] is None
    assert "未知" in "".join(s["warnings"])
    s = visual.prepare_structure(system("1\n\nFe 0 0 0", charge=2, multiplicity=5))
    assert s["formula"] == "Fe" and not s["bonds"]


@pytest.mark.parametrize(
    "payload",
    [
        system("2\n\nC 0 0 0"),
        system("0\n\nH 0 0 0"),
        system("1\n\nXx 0 0 0"),
        system("1\n\nC NaN 0 0"),
        system("1\n\nC 1e999 0 0"),
        system("1\n\nC 1_0 0 0"),
        system("1\nBohr\nC 1 2 3"),
        system("2\n\nC 0 0 0\nC 0.001 0 0"),
        system(DIMER + DIMER),
        system("1\n\nH 0 0 0"),
        system("1\n\nHe 0 0 0", multiplicity=5),
        system(DIMER, fragments=[[1, 2, 3], [4, 5, 5]]),
        system(DIMER, fragments=[[1, 2, 3]]),
        system(DIMER, id="../evil"),
        system(DIMER, multiplicity=True),
        system(DIMER, charge=0.0),
        system("C1CC", "smiles"),
        system("CCO note", "smiles"),
        system("C\nN", "smiles"),
        system("[NH4+]", "smiles"),
        system("[13CH4]", "smiles"),
        system("C.C", "smiles"),
        system("*CC", "smiles"),
        system("C" * 200, "smiles"),
        system(PDB + "\nMODEL        2", "pdb"),
        system(PDB.replace(" O   HOH", " O  AHOH"), "pdb"),
        system(PDB.replace("   33\nEND", "   34\nEND"), "pdb"),
        system(POSCAR.replace("5.43 0 0", "0 0 0"), "poscar"),
        system(POSCAR.replace("0 0 0\n0 0.5", "1 0.5 0.5\n0 0.5"), "poscar"),
        system(POSCAR + "\n1 2 3", "poscar"),
        system(CIF.replace("P 1", "P -1"), "cif"),
        system(CIF.replace(".25 1", ".25 0.5"), "cif"),
        system('1\npbc="T T F"\nC 1 0 0'),
        system('1\nLattice="1 2 3"\nC 1 0 0'),
    ],
)
def test_invalid_inputs(payload):
    with pytest.raises(ValueError, match=r"[\u4e00-\u9fff]"):
        visual.prepare_structure(payload)


def test_pdb_numbering_and_cell():
    s = visual.prepare_structure(system(PDB, "pdb"))
    assert [a["serial"] for a in s["atoms"]] == [15, 22, 33]
    assert s["bonds"] == [[1, 2, 1], [1, 3, 1]]
    assert s["atoms"][0]["residue"] == "HOH"
    box = "CRYST1   10.000   11.000   12.000  90.00  90.00  90.00 P 1           1\n"
    s = visual.prepare_structure(system(box + PDB, "pdb"))
    assert s["periodic"] and np.linalg.det(s["cell"]) == pytest.approx(1320)


def test_cell_formats_and_units():
    s = visual.prepare_structure(system(POSCAR, "poscar"))
    assert s["periodic"] and s["formula"] == "Si8"
    assert s["atoms"][4]["x"] == pytest.approx(5.43 / 4)
    ext = visual.prepare_structure(system(s["xyz"].replace("T T T", "T T F")))
    assert ext["cell"] == s["cell"] and ext["pbc"] == [True, True, False]
    assert ext["atoms"] == s["atoms"]
    c = visual.prepare_structure(system(CIF, "cif"))
    assert c["periodic"] and c["atoms"][1]["z"] == pytest.approx(5.43 / 4)
    assert not visual.measure_geometry(c)["hbond_candidates"]
    json.dumps(s, allow_nan=False)
    cart = """unit
-8
1 0 0
0 1 0
0 0 1
C
1
Selective dynamics
Cartesian
.5 0 0 T T F"""
    p = visual.prepare_structure(system(cart, "poscar"))
    assert p["selective_dynamics"] == [["T", "T", "F"]]
    assert p["atoms"][0]["x"] == pytest.approx(1)
    assert np.linalg.det(p["cell"]) == pytest.approx(8)
    p = visual.prepare_structure(system(cart.replace("-8", "3 2 1"), "poscar"))
    assert p["atoms"][0]["x"] == pytest.approx(1.5)


def test_large_xyz_local_search():
    n = 20000
    lines = [f"C {i % 100 * 1.5} {i // 100 % 100 * 1.5} {i // 10000 * 1.5}" for i in range(n)]
    p = visual.prepare_structure(system(f"{n}\nspatial grid\n" + "\n".join(lines)))
    m = visual.measure_geometry(p)
    assert len(p["atoms"]) == n and len(m["distances"]) == 49600
    assert m["warnings"] and not m["angles"]


def test_no_implicit_three_dimensional_periodicity():
    header = '1\nLattice="3 0 0 0 3 0 0 0 12" pbc="T T F"\nSi 1 1 1'
    s = visual.prepare_structure(system(header))
    assert s["cell"] and not s["periodic"] and s["pbc"] == [True, True, False]
    assert "部分周期" in "".join(s["warnings"])
    cryst = "CRYST1   10.000   11.000   12.000  90.00  90.00  90.00 P 21 21 21    4\n"
    s = visual.prepare_structure(system(cryst + PDB, "pdb"))
    assert s["asymmetric_unit"] and s["cell"] and not s["periodic"]
