"""Offline mutation tests for the v0.5 portable ZIP checker."""

import runpy
from pathlib import Path

import pytest

HERE = Path(__file__).parent


@pytest.fixture
def checker(monkeypatch):
    monkeypatch.syspath_prepend(str(HERE))
    return runpy.run_path(str(HERE / "xtb_frequencies.py"))


def test_both_displacement_signs(checker):
    verify = checker["verify_shift"]
    origin = [("O", -1.2, 0, 0), ("C", 0, 0, 0), ("O", 1.2, 0, 0)]
    direction = {"displacements": [[-1, 0, 0], [0, 0, 0], [1, 0, 0]]}
    positive = [("O", -1.3, 0, 0), ("C", 0, 0, 0), ("O", 1.3, 0, 0)]
    verify(positive, origin, direction, 0.1)
    for wrong in (0.0, -0.1, 0.01):
        with pytest.raises(AssertionError):
            verify(positive, origin, direction, wrong)
    with pytest.raises(AssertionError):
        verify(positive[::-1], origin, direction, 0.1)


def test_linear_summary(checker):
    # Rounded observations from the local tblite 0.8.0 CO2 regression.
    # The actual ZIP test rebuilds both spectra afresh from gradients.
    data = [
        (601.102766, 601.228986),
        (601.102766, 601.228986),
        (1424.153937, 1424.519531),
        (2592.030113, 2592.714232),
    ]
    row = {
        "atom_count": 3,
        "charge": 0,
        "multiplicity": 1,
        "linear": True,
        "rigid_modes": 5,
        "mode_count": 4,
        "method": "GFN2-xTB",
        "status": "success",
        "termination": "completed",
        "electronic_converged": True,
        "steps_angstrom": [0.005, 0.01],
        "evaluations": 37,
        "max_evaluations": 37,
        "energy_eh": -10.30845220148,
        "max_force_eh_bohr": 0.000340571834,
        "geometry_sha256": "digest",
        "negative_count": 0,
        "low_count": 0,
        "uncertain_count": 0,
        "modes": [
            {
                "index": i,
                "frequency_cm1": f,
                "check_frequency_cm1": g,
                "delta_cm1": abs(f - g),
                "uncertain": False,
            }
            for i, (f, g) in enumerate(data, 1)
        ],
    }
    check = checker["check_summary"]
    check(row, row)
    for wrong in (
        {"rigid_modes": 6},
        {"linear": False},
        {"evaluations": 36},
        {"negative_count": 1},
        {"uncertain_count": 1},
        {"low_count": 1},
        {"steps_angstrom": [0.01, 0.005]},
        {"modes": row["modes"][:-1]},
        {"electronic_converged": False},
    ):
        changed = {**row, **wrong}
        with pytest.raises(AssertionError):
            check(changed, changed)
    for wrong in ({"delta_cm1": 0.0}, {"uncertain": True}, {"frequency_cm1": float("inf")}):
        modes = [{**row["modes"][0], **wrong}, *row["modes"][1:]]
        with pytest.raises(AssertionError):
            check(dict(row, modes=modes), dict(row, modes=modes))
