"""Offline tests for the v0.4 release assertions. No scientific results are generated here."""

import runpy
from pathlib import Path

import pytest

HERE = Path(__file__).parent


@pytest.mark.parametrize(
    "bad",
    [
        {"id": "original"},
        {"method_verified": True},
        {"metadata_verified": True},
        {"eligible": {"jcr": True, "cas": False}},
        {"rankings": {"jcr": [], "cas": [{"rank": "1"}]}},
    ],
)
def test_reject_curated_evidence(bad):
    check = runpy.run_path(str(HERE / "curation.py"))["check_reading_only"]
    example = {
        "id": "bib-" + "0" * 20,
        "bibliography_exportable": True,
        "coverage": "candidate",
        "verified": False,
        "method_verified": False,
        "metadata_verified": False,
        "scie": False,
        "eligible": {"jcr": False, "cas": False},
        "rankings": {"jcr": [], "cas": []},
    }
    check(example)
    with pytest.raises(AssertionError):
        check({**example, **bad})


@pytest.mark.parametrize("converged", [False, True])
def test_trajectory_assertions(monkeypatch, converged):
    # Deliberately artificial arrays for mutation testing only. Never used by native.py.
    monkeypatch.syspath_prepend(str(HERE))
    module = runpy.run_path(str(HERE / "xtb_relax.py"))
    check = module["verify_steps"]
    initial = [("X", i, 0, 0) for i in range(24)]
    energy, peak = module["GLYME"][0 if converged else 1]
    end_force = 0.0004 if converged else 0.001
    history = []
    points = []
    events = []
    for i, force in enumerate((peak, end_force)):
        step = {"step": i, "energy_eh": energy - 0.013 * i, "max_force_eh_bohr": force}
        history.append(step)
        xyz = "24\nTest fixture\n" + "".join(f"X {j} 0 0\n" for j in range(24))
        points.append(dict(step, xyz=xyz, force_vectors_au=[[force, 0, 0]] * 24))
        events.append({"event": "evaluate"})
        events.append(
            dict(
                step,
                event="step",
                gradient_eh_bohr=[[-force, 0, 0]] * 24,
                positions_angstrom=[s[1:] for s in initial],
            )
        )
    limit = 120 if converged else 1
    raw = {
        "method": "GFN2-xTB",
        "optimizer": "L-BFGS",
        "charge": 1,
        "multiplicity": 1,
        "atom_count": 24,
        "geometry_converged": converged,
        "electronic_converged": True,
        "force_threshold_eh_bohr": 0.0005,
        "status": "success" if converged else "failed",
        "termination": "converged" if converged else "step_limit",
        "max_steps": limit,
        "max_evaluations": limit * 2 + 1,
        "steps": 1,
        "evaluations": 2,
        "trajectory": points,
    }
    events.append({"event": "end", "steps": 1, "evaluations": 2, "reason": raw["termination"]})
    row = dict(
        raw,
        history=history,
        initial_energy_eh=energy,
        final_energy_eh=energy - 0.013,
        initial_max_force_eh_bohr=peak,
        max_force_eh_bohr=end_force,
        delta_kj_mol=-0.013 * 2625.49964,
    )
    check(row, raw, events, initial, converged)
    for changes in (
        {"geometry_converged": not converged},
        {"electronic_converged": False},
        {"force_threshold_eh_bohr": 0.01},
        {"evaluations": 1},
        {"termination": "failed"},
        {"delta_kj_mol": -0.013},
    ):
        with pytest.raises(AssertionError):
            check({**row, **changes}, {**raw, **changes}, events, initial, converged)
    points[-1]["force_vectors_au"][0] = [-end_force, 0, 0]
    with pytest.raises(AssertionError):
        check(row, raw, events, initial, converged)
