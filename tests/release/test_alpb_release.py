"""Negative controls for native pair and citation checks. No engine, web or package required."""

import runpy
from pathlib import Path

import pytest

HERE = Path(__file__).parent


@pytest.fixture
def alpb(monkeypatch):
    monkeypatch.syspath_prepend(str(HERE))
    return runpy.run_path(str(HERE / "xtb_alpb.py"))


@pytest.mark.parametrize("solvent", ["water", "acetonitrile"])
def test_signed_difference_and_absolute_reference(alpb, solvent):
    gas, solution = alpb["REFERENCE"][solvent]
    delta = solution[0] - gas[0]

    def side(pair):
        return {"status": "success", "energy_eh": pair[0], "max_force_eh_bohr": pair[1]}

    row = {
        "status": "success",
        "solvent": solvent,
        "complete": True,
        "gas": side(gas),
        "alpb": side(solution),
        "delta_eh": delta,
        "delta_kj_mol": delta * 2625.49963948,
    }
    check = alpb["check_difference"]
    check(row)
    for change in (
        {"complete": False},
        {"delta_eh": -delta},
        {"delta_kj_mol": delta},
        {
            "gas": side(solution),
            "alpb": side(gas),
            "delta_eh": -delta,
            "delta_kj_mol": -row["delta_kj_mol"],
        },
        {"gas": side((gas[0] + 0.1, gas[1])), "alpb": side((solution[0] + 0.1, solution[1]))},
        {"gas": side((gas[0], -gas[1]))},
    ):
        with pytest.raises(AssertionError):
            check(dict(row, **change))


def test_parameters_and_same_geometry(alpb):
    view = {
        "xyz": alpb["WATER"],
        "solvent": "water",
        "charge": 0,
        "basis": "test",
        "sha256": "geom",
        "source_sha256": "original",
    }
    job = {
        **alpb["SETTINGS"],
        "task": "xtb-alpb",
        "medium": "gas",
        "pair_solvent": "water",
        "method": "GFN2-xTB",
        "bohr_angstrom": 0.529177210544,
        "electronic_kbt_eh": 0.0009500434690369221,
        "uhf": 0,
        "charge": 0,
        "multiplicity": 1,
        "basis": "test",
        "geometry_sha256": "geom",
        "source_sha256": "original",
        "tblite": "0.8.0",
        "point_count": 2,
        "timeout_s": 600,
        "threads": 1,
        "elements": ["O", "H", "H"],
        "positions_angstrom": [[0, 0, 0], [0.957, 0, 0], [-0.239, 0.927, 0]],
    }
    check = alpb["check_job"]
    check(job, view, "gas")
    wet = dict(job, medium="alpb", solvent="water", convention="gsolv")
    check(wet, view, "alpb")
    with pytest.raises(AssertionError):
        check(dict(job, solvent="water"), view, "gas")
    for change in (
        {"solvent": "ethanol"},
        {"convention": "bar1mol"},
        {"max_iter": 200},
        {"accuracy": 1},
        {"electronic_kbt_eh": 0},
        {"positions_angstrom": job["positions_angstrom"][::-1]},
    ):
        with pytest.raises(AssertionError):
            check(dict(wet, **change), view, "alpb")


@pytest.mark.parametrize(
    "ext,kind,paper",
    [("ris", "TY  - COMP", "TY  - JOUR"), ("enw", "%0 Computer Program", "%0 Journal Article")],
)
def test_software_never_journal(ext, kind, paper):
    module = runpy.run_path(str(HERE / "software_citation.py"))
    version = "0.8.0"
    author, source = module["AUTHOR"], module["SOURCE"]
    text = (
        f"{kind}\nAU  - {author},\nET  - {version}\nUR  - {source}\nER  - \n"
        if ext == "ris"
        else f"{kind}\n%A {author},\n%7 {version}\n%U {source}\n"
    )
    check = module["check_format"]
    check(ext, text.encode(), version)
    for bad in (text.replace(kind, paper), text + text, text.replace(version, "0.7.0")):
        with pytest.raises(AssertionError):
            check(ext, bad.encode(), version)
