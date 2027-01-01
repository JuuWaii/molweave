"""Synthetic surfaces exercise release, trial replay and endpoint assignment, never an engine."""

import json
from copy import deepcopy
from hashlib import sha256

import numpy as np
import pytest

from molweave import path_curvature_runner as curvature
from molweave import path_descent_runner as run
from molweave import path_geometry as geom
from molweave import path_neb_runner as neb
from molweave.compute import _neb, _neb_worker, _opt_worker
from molweave.compute._common import EH_KJ
from molweave.compute._path_checks import DescentGuard
from tests.compute.test_curvature import synthetic
from tests.compute.test_neb import demo, fake_rows, stream


def reseal(job, rows):
    digest = sha256(neb.encode_job(job))
    for row in rows:
        row.pop("evidence_sha256", None)
        digest.update(neb.encode_job(row))
    rows[-1]["evidence_sha256"] = digest.hexdigest()
    return b"\n".join(neb.encode_job(row) for row in rows) + b"\n"


def synthetic_release(job, *, reject_all=False, bad_probe=False, target=None):
    """Match the stored probe exactly, then force an Armijo rejection and a stationary trial."""
    rows = [
        {
            "event": "start",
            "input_sha256": sha256(neb.encode_job(job)).hexdigest(),
            "versions": {"tblite": "0.8.0", "numpy": "0.0.0", "python": "0.0.0"},
            **_opt_worker.profile(job),
        }
    ]
    calls = []

    def evaluate(x):
        calls.append(x.copy())
        e = job["probe_energy_eh"]
        g = np.asarray(job["probe_gradient_eh_bohr"])
        if len(calls) == 1:
            if bad_probe:
                e += 0.01
        elif target is not None:
            # A fabricated quadratic minimum slightly displaced from a
            # reference. Exercise the actual tight optimizer and transcript.
            delta = x - target[0] / _opt_worker.BOHR
            e = target[1] + float(np.sum(delta**2)) * 0.01
            g = delta * 0.02
            # The companion synthetic Hessian fixtures are stationary.
            if np.max(np.linalg.norm(g, axis=1)) <= job["optimizer"]["max_force_eh_bohr"]:
                g = np.zeros_like(x)
        elif len(calls) == 2 or reject_all:
            e += 0.001
        else:
            e -= 0.001
            g = np.zeros_like(x)
        occ = [2.0] * (job["valence_electrons"] // 2)
        return (
            e,
            g,
            {
                "atomic_charges_e": [0.0] * len(x),
                "orbital_occupations_e": occ + [0.0] * (job["spatial_orbitals"] - len(occ)),
            },
        )

    _neb_worker.release(np, _neb, _opt_worker, job, evaluate, lambda **r: rows.append(r))
    if bad_probe:
        assert len(calls) == 1
    return reseal(job, rows)


@pytest.fixture(scope="module")
def source():
    seed = demo()
    parent = neb.build(seed)
    path, _ = neb.replay(parent, seed, stream(parent, *fake_rows(parent)), lambda: False)
    job = curvature.build(parent, path)
    log = synthetic(job)
    probes = curvature._analyze(job, path, log)[2]
    peak, _, _ = curvature.replay(job, path, [log, synthetic(probes)])
    assert peak["candidate"]
    return parent, path, peak, seed


def test_release_audit_and_incomplete_second_side(source):
    _, path, peak, _ = source
    cfg, jobs = plan = run.build(*source)
    assert cfg["max_evaluations"] == 962 and cfg["dihedral_atoms"] == [4, 1, 3, 5]
    assert [job["sign"] for job in jobs] == [-1, 1]
    logs = [synthetic_release(job) for job in jobs]
    result = run.replay(plan, path, peak, logs)
    assert result["evaluations"] == 6 and not result["matched"]
    for side, probe in zip(result["sides"], peak["sides"], strict=True):
        assert side["converged"] and side["steps"] == 1
        start, end = side["trajectory"]
        assert start["atoms"] == probe["atoms"] and start["energy_eh"] == probe["energy_eh"]
        assert end["evaluation"] == 3 and end["max_force_eh_bohr"] == 0
        assert end["delta_kj_mol"] == pytest.approx(probe["delta_kj_mol"] - 0.001 * EH_KJ)
    failed = run.replay(plan, path, peak, [logs[0], synthetic_release(jobs[1], reject_all=True)])
    assert not failed["matched"] and not failed["sides"][1]["converged"]
    assert failed["sides"][1]["evaluations"] == 12
    assert any("正向未收敛" in s and "回溯" in s for s in failed["reasons"])
    assert any("负向末帧" in s for s in failed["reasons"])
    for bad in (
        logs[::-1],
        logs[:1],
        [logs[0], logs[0]],
        [logs[0], logs[1][:-1]],
        [logs[0], synthetic_release(jobs[1], bad_probe=True)],
    ):
        with pytest.raises(neb.Failed):
            run.replay(plan, path, peak, bad)


@pytest.mark.parametrize(
    "field",
    ["candidate", "mode", "probe", "slope", "turn", "energy", "order", "origin", "versions", "control"],
)
def test_gate(source, field):
    parent, path, peak, seed = deepcopy(source)
    s = peak["sides"][0]
    if field == "candidate":
        peak["candidate"] = False
    elif field == "mode":
        peak["significant_counts"][1] = 2
    elif field == "probe":
        peak["sides"].pop()
    elif field == "slope":
        s["outward_slope_eh_angstrom"] = 0
    elif field == "turn":
        s["atoms"][2]["x"] += 1e-5
    elif field == "energy":
        s["energy_eh"] = peak["energy_eh"]
    elif field == "order":
        peak["sides"].reverse()
    elif field == "origin":
        parent["path_angstrom"][0][0][0] += 0.01
    elif field == "versions":
        peak["versions"] = dict(peak["versions"], python="0.0.1")
    else:
        path["config"]["medium"] = "water"
    with pytest.raises(ValueError):
        run.build(parent, path, peak, seed)


@pytest.mark.parametrize(
    "field",
    [
        "anchor",
        "force",
        "rejected",
        "accepted",
        "armijo",
        "step",
        "count",
        "end",
        "versions",
        "extra",
        "orbital",
        "charge",
        "nan",
        "truncated",
        "duplicate",
    ],
)
def test_corruption_is_not_fixed_by_a_new_digest(source, field):
    _, path, peak, _ = source
    _, jobs = plan = run.build(*source)
    x = jobs[0]
    rows = list(map(json.loads, synthetic_release(x).splitlines()))
    if field == "anchor":
        rows[2]["energy_eh"] += 0.0001
    elif field == "force":
        rows[2]["gradient_eh_bohr"][0][0] += 1.0
    elif field == "rejected":
        rows[4]["positions_angstrom"][0][0] += 0.001
    elif field == "accepted":
        rows[6]["move_bohr"][0][1] += 0.001
    elif field == "armijo":
        rows[4]["energy_eh"] -= 1
    elif field == "step":
        rows[6]["step"] = True
    elif field == "count":
        rows[3]["evaluation"] += 1
    elif field == "end":
        rows[7]["reason"] = "step_limit"
    elif field == "versions":
        rows[0]["versions"]["numpy"] = "0.0.1"
    elif field == "extra":
        rows[4]["path"] = "LOCAL-PRIVATE"
    elif field == "orbital":
        rows[4]["orbital_occupations_e"].pop()
    elif field == "charge":
        rows[6]["atomic_charges_e"][0] = 0.9
    elif field == "truncated":
        rows.pop()
    log = reseal(x, rows)
    if field == "duplicate":
        log = log.replace(b'"event":"step"', b'"event":"step","event":"step"', 1)
    if field == "nan":
        log = log.replace(b"0.0,", b"NaN,", 1)
    with pytest.raises(neb.Failed):
        run.replay(plan, path, peak, [log, synthetic_release(jobs[1])])


def test_geometry_guard_applies_before_solver(source):
    _, jobs = run.build(*source)
    job = jobs[0]
    guard = DescentGuard(job)
    x = guard.initial
    assert guard(x, x)
    broken = x.copy()
    broken[-1] += np.array([4.0, 2.0, 2.0])
    assert not guard(x, broken)
    touching = x.copy()
    touching[-1] = touching[0]
    assert not guard(x, touching)
    bad = deepcopy(job)
    bad["optimizer"]["max_step_angstrom"] = 1
    with pytest.raises(SystemExit, match="INVALID_XTB_JOB"):
        synthetic_release(bad)


def endpoints():
    a, b = demo()["frames"][::6]
    return [
        {"endpoint": name, "atoms": f["atoms"], "dihedral_deg": f["dihedral_deg"], "energy_eh": -1.0}
        for name, f in zip("AB", (a, b), strict=True)
    ]


def land(ref):
    return {"trajectory": [{}, deepcopy(ref)], "converged": True, "steps": 1, "reason": "完成"}


def test_paired_only_by_unique_proper_fit_and_circular_angle():
    refs = endpoints()
    a, b = refs
    x = geom._points(a["atoms"])
    a["dihedral_deg"] = -179.999
    sides = [land(b), land(a)]
    end = sides[1]["trajectory"][-1]
    end["atoms"] = geom._atoms([i["element"] for i in a["atoms"]], x[:, [1, 2, 0]] + [4, 8, 10])
    end["dihedral_deg"] = 179.999
    for order, expected in ((sides, "BA"), (sides[::-1], "AB")):
        answer = run.judge(order, refs, [4, 1, 3, 5])
        assert answer["assignment"] == expected and answer["matched"]
        assert [p["matched"] for p in answer["pairings"]] == [expected == "AB", expected == "BA"]
    match = sides[1]["comparisons"][0]
    assert match["rmsd_angstrom"] < 1e-12 and match["dihedral_difference_deg"] == pytest.approx(-0.002)
    end["dihedral_deg"] = None
    assert not run.judge(sides, refs, [4, 1, 3, 5])["matched"]
    assert run.judge(sides, refs, [])["matched"]
    end["energy_eh"] += 1.1 / EH_KJ
    assert not run.judge(sides, refs, [])["matched"]
    ref = {"atoms": geom._atoms("CHNO", np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1]]))}
    mirror = deepcopy(ref)
    mirror["atoms"][3]["z"] = -1.0
    assert run._rmsd(ref, mirror) > 0.10


def test_same_endpoint_or_ambiguous_or_unfinished_not_claimed():
    a, b = endpoints()
    for sides, refs in (
        ([land(a), land(a)], [a, b]),
        ([land(a), land(b)], [a, dict(a, endpoint="B")]),
        ([land(a), dict(land(b), converged=False)], [a, b]),
        ([land(a), dict(land(b), steps=0)], [a, b]),
    ):
        result = run.judge(sides, refs, [])
        assert not result["matched"] and result["assignment"] is None and result["reasons"]
        assert not any(p["matched"] for p in result["pairings"])
    # One landing is inside both geometry windows. Different energies do not break that tie.
    b = deepcopy(a)
    b.update(endpoint="B", energy_eh=-1.1)
    b["atoms"][1]["y"] += 0.45
    between = deepcopy(a)
    between["atoms"][1]["y"] += 0.225
    sides = [land(between), land(b)]
    r = run.judge(sides, [a, b], [])
    assert r["reference_rmsd_angstrom"] > 0.10 and not r["matched"]
    assert [c["geometry_similar"] for c in sides[0]["comparisons"]] == [True, True]
    assert [c["similar"] for c in sides[0]["comparisons"]] == [True, False]
