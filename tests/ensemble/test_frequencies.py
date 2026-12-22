"""Signed-frequency and displacement invariants, with separate opt-in real tblite checks."""

import csv
import json
import math
import os
from copy import deepcopy
from hashlib import sha256
from xml.etree import ElementTree

import numpy as np
import pytest
from PIL import Image

from molweave import chemistry, compute, ensemble, visual


def sample(linear=True):
    project = chemistry.xtb_frequency_example() if linear else chemistry.xtb_relax_example()
    (system,) = project["systems"]
    system["id"] = "s1"
    system.setdefault("fragments", [])
    project.update(selected_plan_id="xtb-gfn2", structures=[visual.prepare_structure(system)])
    project["plans"] = chemistry.propose_plans(project)
    return (
        project,
        chemistry.frequency_xtb_plan(project),
        ensemble.prepare_relaxation(project, source="structure")["xyz"],
    )


@pytest.fixture
def synthetic():
    """Exactly mass-balanced Cartesian basis and invented values, solely for format/edge tests."""
    p, plan, xyz = sample()
    a = 12.011 / (2 * 15.999)
    vectors = [
        [[0, a, 0], [0, -1, 0], [0, a, 0]],
        [[0, 0, a], [0, 0, -1], [0, 0, a]],
        [[1, 0, 0], [0, 0, 0], [-1, 0, 0]],
        [[a, 0, 0], [-1, 0, 0], [a, 0, 0]],
    ]
    pairs = [(-120, -122, False), (-30, -28, True), (0, 0.08, True), (100, 106, True)]
    modes = [
        {
            "index": i,
            "frequency_cm1": f,
            "check_frequency_cm1": g,
            "delta_cm1": abs(f - g),
            "uncertain": review,
            "displacements": vectors[i - 1],
        }
        for i, (f, g, review) in enumerate(pairs, 1)
    ]
    raw = {
        "engine": "xtb-frequencies",
        "system_id": "s1",
        "method": "GFN2-xTB",
        "basis": plan["basis"],
        "charge": 0,
        "multiplicity": 1,
        "atom_count": 3,
        "status": "success",
        "termination": "completed",
        "electronic_converged": True,
        "geometry_sha256": sha256(xyz.encode()).hexdigest(),
        "evaluations": 37,
        "max_evaluations": 37,
        "steps_angstrom": [0.005, 0.01],
        "energy_eh": -1.5,
        "max_force_eh_bohr": 0.0005,
        "linear": True,
        "rigid_modes": 5,
        "masses_amu": [15.999, 12.011, 15.999],
        "modes": modes,
        "input_sha256": "a" * 64,
        "output_sha256": "b" * 64,
        "warnings": [],
    }
    return p, plan, xyz, raw


def table(path):
    with path.open(encoding="utf8", newline="") as f:
        return list(csv.DictReader(f))


def coords(xyz):
    return np.asarray([r.split()[1:] for r in xyz.splitlines()[2:]], dtype=float)


def frames(text, n):
    lines = text.splitlines(keepends=True)
    return ["".join(lines[i : i + n + 2]) for i in range(0, len(lines), n + 2)]


def figure(data, directory):
    (f,) = data["figures"]
    assert f["caption"] and f["analysis"]
    path = directory / f["path"]
    with Image.open(path) as im:
        assert im.size == (2880, 1680)
        im.verify()
    return " ".join(ElementTree.parse(path.with_suffix(".svg")).getroot().itertext())


def test_signs_thresholds_and_vectors(synthetic, tmp_path):
    p, plan, xyz, r = synthetic
    before = deepcopy(synthetic)
    data = ensemble.summarize_frequencies(p, plan, tmp_path, xyz=xyz, result=r)
    assert before == synthetic
    assert len(data["files"]) == 5
    (row,) = data["results"]
    assert row["mode_count"] == 4 and row["low_count"] == 2 and row["negative_count"] == 2
    assert row["uncertain_count"] == 3
    encoded = json.dumps(data, allow_nan=False)
    assert not any(k in encoded for k in ("displacements", "ir_intensities", "raman_activities"))
    modes = table(tmp_path / "modes.csv")
    assert [m["negative"] for m in modes] == list("1100")
    assert [m["low_abs_lt_100"] for m in modes] == list("0110")
    assert [m["uncertain"] for m in modes] == list("0111")
    assert [float(m["frequency_cm1"]) for m in modes] == [-120, -30, 0, 100]
    vectors = table(tmp_path / "mode-vectors.csv")
    assert len(vectors) == 12 and vectors[1]["element"] == "C"
    assert float(vectors[1]["direction_y"]) == -1 and float(vectors[1]["mass_amu"]) == 12.011
    svg = figure(data, tmp_path)
    assert "cm^-1" in svg and "imaginary" in svg and "-120.00" in svg
    assert "强度" in (tmp_path / "s1-frequencies-status.txt").read_text(encoding="utf8")


@pytest.mark.parametrize("reverse", [False, True])
def test_retains_arbitrary_phase_and_center_of_mass(tmp_path, synthetic, reverse):
    p, plan, xyz, r = synthetic
    mode = r["modes"][0]
    if reverse:
        mode["displacements"] = (-np.asarray(mode["displacements"])).tolist()
    direction = np.asarray(mode["displacements"])
    args = {"xyz": xyz, "result": r, "mode_index": 1}
    out = ensemble.render_frequency_mode(p, plan, tmp_path, **args)
    text = (tmp_path / "mode.xyz").read_bytes().decode()
    items = frames(text, 3)
    assert len(items) == 21 and items[10] == xyz
    for i, item in enumerate(items):
        changes = coords(item) - coords(xyz)
        np.testing.assert_allclose(changes, 0.01 * (i - 10) * direction, rtol=0, atol=1e-14)
        np.testing.assert_allclose(np.average(changes, weights=r["masses_amu"], axis=0), 0, atol=1e-14)
    for sign, index in [(-1, 0), (1, 20)]:
        assert items[index] == ensemble.displace_frequency_mode(p, plan, sign=sign, **args)
    assert len(out["files"]) == 6 and "imaginary" in figure(out, tmp_path)
    assert "相位任意" in out["figures"][0]["caption"]
    c = table(tmp_path / "s1-mode.csv")[1]
    assert float(c["plus_dy_angstrom"]) == (0.1 if reverse else -0.1)
    assert float(c["minus_dy_angstrom"]) == -float(c["plus_dy_angstrom"])
    script = (tmp_path / "mode.vmd").read_text(encoding="utf8")
    assert "mode.xyz" in script and "autobonds off" in script and "numframes] != 21" in script
    assert not any(token in script for token in ("exec ", "http", "socket", "https", "open "))


@pytest.mark.parametrize("bad", [0, -1, 5, None, True, 1.0, "1"])
def test_reject_bad_mode_numbers(synthetic, tmp_path, bad):
    p, plan, xyz, r = synthetic
    with pytest.raises(ValueError):
        ensemble.render_frequency_mode(p, plan, tmp_path, xyz=xyz, result=r, mode_index=bad)
    assert not list(tmp_path.iterdir())


def test_reject_invalid_displacement_and_overlap(synthetic, tmp_path):
    p, plan, xyz, r = synthetic
    for sign in (True, 0, 2, -1.0, "+1"):
        with pytest.raises(ValueError):
            ensemble.displace_frequency_mode(p, plan, xyz=xyz, result=r, mode_index=1, sign=sign)
    # A valid center distance can fall below 0.50 Å along the positive direction.
    xyz = xyz.replace("1.2 ", "0.55 ")
    r["geometry_sha256"] = sha256(xyz.encode()).hexdigest()
    args = {"xyz": xyz, "result": r, "mode_index": 3}
    with pytest.raises(ValueError, match="间距"):
        ensemble.displace_frequency_mode(p, plan, sign=1, **args)
    with pytest.raises(ValueError, match="间距"):
        ensemble.render_frequency_mode(p, plan, tmp_path, **args)
    assert not list(tmp_path.iterdir())


def test_fail_closed_on_incomplete_or_inconsistent_parent(synthetic, tmp_path):
    p, plan, xyz, r = synthetic
    for change in (
        {"engine": "xtb-relax"},
        {"method": "MMFF94s"},
        {"charge": False},
        {"multiplicity": 3},
        {"geometry_sha256": "0" * 64},
        {"system_id": "s2"},
        {"atom_count": 4},
        {"basis": "test"},
        {"status": "failed"},
        {"termination": "timeout"},
        {"electronic_converged": False},
        {"evaluations": 36},
        {"max_evaluations": 38},
        {"energy_eh": math.nan},
        {"max_force_eh_bohr": 0.00050001},
        {"output_sha256": None},
        {"steps_angstrom": [0.01, 0.005]},
        {"linear": False},
        {"rigid_modes": 6},
        {"masses_amu": [12.011, 15.999, 15.999]},
        {"masses_amu": [math.nan] * 3},
        {"modes": r["modes"][:-1]},
    ):
        with pytest.raises(ValueError):
            ensemble.summarize_frequencies(p, plan, tmp_path, xyz=xyz, result={**r, **change})
    with pytest.raises(ValueError):
        ensemble.summarize_frequencies(p, {**plan, "task": "xtb-relax"}, tmp_path, xyz=xyz, result=r)
    assert not list(tmp_path.iterdir())


def test_reject_unphysical_modes_even_if_other_mode_requested(synthetic, tmp_path):
    p, plan, xyz, r = synthetic
    for change in (
        {"index": True},
        {"index": 2},
        {"frequency_cm1": math.inf},
        {"check_frequency_cm1": None},
        {"delta_cm1": -0.5},
        {"delta_cm1": 1.9},
        {"uncertain": True},
        {"frequency_cm1": -1, "delta_cm1": 121, "uncertain": True},
        {"frequency_cm1": -10, "check_frequency_cm1": -8, "uncertain": True},
        {"displacements": [[0, 1]] * 3},
        {"displacements": [[0, 0, 0]] * 3},
        {"displacements": [[0, 0, math.nan]] * 3},
        {"displacements": [[0, 1, 0]] * 3},
        {"displacements": [[0, 0, 1], [0, 0, 0], [0, 0, -1]]},
        {"displacements": r["modes"][1]["displacements"]},
    ):
        raw = deepcopy(r)
        raw["modes"][0].update(change)
        with pytest.raises(ValueError):
            ensemble.render_frequency_mode(p, plan, tmp_path, xyz=xyz, result=raw, mode_index=3)
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("term", ["force_limit", "electronic_failure", "timeout", "failed"])
def test_failed_runs_never_offer_counts_or_geometry(tmp_path, synthetic, term):
    p, plan, xyz, r = synthetic
    r.update(
        status="failed",
        termination=term,
        modes=[],
        evaluations=1,
        linear=None,
        rigid_modes=None,
        max_force_eh_bohr=0.01 if term == "force_limit" else None,
        electronic_converged=term == "force_limit",
    )
    data = ensemble.summarize_frequencies(p, plan, tmp_path, xyz=xyz, result=r)
    (row,) = data["results"]
    assert (
        row["mode_count"] is row["negative_count"] is row["low_count"] is row["uncertain_count"] is None
    )
    assert not row["modes"] and not data["figures"] and len(data["files"]) == 1
    assert not list(tmp_path.glob("*.csv"))
    with pytest.raises(ValueError):
        ensemble.displace_frequency_mode(p, plan, xyz=xyz, result=r, mode_index=1, sign=1)


@pytest.mark.skipif(os.environ.get("MOLWEAVE_TEST_XTB") != "1", reason="需明确启用独立 tblite 验收")
@pytest.mark.parametrize("linear", [True, False])
def test_real_relaxation_frequency_and_mode(tmp_path, linear):
    p, plan, initial = sample(linear)
    opt, calc, analysis, view = [tmp_path / key for key in ("opt", "calc", "analysis", "view")]
    for d in (opt, calc, analysis, view):
        d.mkdir()
    (relaxed,) = compute.run_xtb_relaxation(p, chemistry.relax_xtb_plan(p), opt, xyz=initial)["results"]
    assert relaxed["geometry_converged"]
    xyz = relaxed["trajectory"][-1]["xyz"]
    n = int(xyz.splitlines()[0])
    (raw,) = compute.run_xtb_frequencies(p, plan, calc, xyz=xyz, max_evaluations=12 * n + 1)["results"]
    assert raw["status"] == "success"
    data = ensemble.summarize_frequencies(p, plan, analysis, xyz=xyz, result=raw)
    (row,) = data["results"]
    assert row["linear"] is linear and row["mode_count"] == 3 * n - (5 if linear else 6)
    assert row["negative_count"] == sum(m["frequency_cm1"] < 0 for m in raw["modes"])
    assert row["low_count"] == sum(abs(m["frequency_cm1"]) < 100 for m in raw["modes"])
    assert len(table(analysis / "mode-vectors.csv")) == n * row["mode_count"]
    ensemble.render_frequency_mode(p, plan, view, xyz=xyz, result=raw, mode_index=1)
    items = frames((view / "mode.xyz").read_bytes().decode(), n)
    assert len(items) == 21 and items[10] == xyz
    for sign in (-1, 1):
        draft = ensemble.displace_frequency_mode(p, plan, xyz=xyz, result=raw, mode_index=1, sign=sign)
        assert draft == items[0 if sign < 0 else -1]
        diff = coords(draft) - coords(xyz)
        np.testing.assert_allclose(
            diff, sign * 0.1 * np.asarray(raw["modes"][0]["displacements"]), atol=1e-13
        )
        np.testing.assert_allclose(np.average(diff, axis=0, weights=raw["masses_amu"]), 0, atol=1e-13)


def test_single_vibration_and_review_cutoffs(tmp_path, synthetic):
    p, _, _, r = synthetic
    s = p["systems"][0]
    s.update(name="氮气", text="2\nN2 in angstrom\nN 0 0 0\nN 1.1 0 0\n")
    p.update(
        name="氮气",
        direction="气相 GFN2-xTB 几何松弛与谐振模式核验",
        structures=[visual.prepare_structure(s)],
    )
    p["plans"] = chemistry.propose_plans(p)
    plan = chemistry.frequency_xtb_plan(p)
    xyz = ensemble.prepare_relaxation(p, source="structure")["xyz"]
    m = {
        "index": 1,
        "frequency_cm1": 100,
        "check_frequency_cm1": 105,
        "delta_cm1": 5,
        "uncertain": False,
        "displacements": [[1, 0, 0], [-1, 0, 0]],
    }
    r.update(
        atom_count=2,
        masses_amu=[14.007, 14.007],
        modes=[m],
        evaluations=25,
        max_evaluations=25,
        geometry_sha256=sha256(xyz.encode()).hexdigest(),
    )
    data = ensemble.summarize_frequencies(p, plan, tmp_path, xyz=xyz, result=r)
    (row,) = data["results"]
    assert (
        row["mode_count"] == 1
        and row["negative_count"] == row["low_count"] == row["uncertain_count"] == 0
    )
    assert "100.00" in figure(data, tmp_path)
    m.update(frequency_cm1=-1e-5, check_frequency_cm1=1e-5, delta_cm1=2e-5, uncertain=True)
    single = tmp_path / "single"
    single.mkdir()
    view = ensemble.render_frequency_mode(p, plan, single, xyz=xyz, result=r, mode_index=1)
    assert "-1e-05" in figure(view, single)
    assert frames((single / "mode.xyz").read_text(encoding="utf8"), 2)[10] == xyz


def test_reject_near_linear_or_mismatched_element_order(synthetic, tmp_path):
    p, plan, xyz, r = synthetic
    for bad in (xyz.replace("C 0.0 0.0", "C 0.0 0.0001"), xyz.replace("C ", "O ", 1)):
        assert xyz != bad
        r["geometry_sha256"] = sha256(bad.encode()).hexdigest()
        with pytest.raises(ValueError):
            ensemble.summarize_frequencies(p, plan, tmp_path, xyz=bad, result=r)
        assert not list(tmp_path.iterdir())


def test_refuse_an_existing_output_even_if_failed(tmp_path, synthetic):
    p, plan, xyz, r = synthetic
    old = tmp_path / "modes.csv"
    old.write_bytes(b"old spectrum")
    r.update(
        status="failed", termination="timeout", modes=[], evaluations=0, electronic_converged=False
    )
    with pytest.raises(ValueError, match="空目录"):
        ensemble.summarize_frequencies(p, plan, tmp_path, xyz=xyz, result=r)
    assert list(tmp_path.iterdir()) == [old] and old.read_bytes() == b"old spectrum"
