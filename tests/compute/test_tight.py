"""Tight GFN2-xTB optimization, full line-search replay and 0.4/0.5 compatibility."""

import copy
import json
import math
import os
import sys
from hashlib import sha256
from pathlib import Path

import pytest

from molweave import chemistry, compute, ensemble, visual
from molweave.compute import _optimize, _process
from molweave.examples import EXAMPLES

LIVE = pytest.mark.skipif(
    os.getenv("MOLWEAVE_TEST_XTB") != "1", reason="须授权隔离 tblite 精细松弛实算"
)
EVIDENCE = Path(__file__).parent / "evidence"
STEM = "s1-xtb-relax"


def example(name="h2"):
    if name == "glyme":
        p = copy.deepcopy(next(item for item in EXAMPLES if item["name"] == "二甘醇二甲醚与锂离子"))
    elif name == "hydrate":
        p = chemistry.xtb_relax_example()
    else:
        p = chemistry.xtb_frequency_example()
    s = p["systems"][0]
    s.update(id="s1")
    if name == "h2":
        s.update(name="H2", text="2\nH2\nH 0.0 0.0 0.0\nH 1.0 0.0 0.0\n")
        p.update(name="H2", direction="GFN2-xTB 气相局部松弛")
    p.update(version="0.5.0", selected_plan_id="xtb-gfn2", structures=[visual.prepare_structure(s)])
    p["plans"] = chemistry.propose_plans(p)
    xyz = ensemble.prepare_relaxation(p, source="structure")["xyz"]
    return p, xyz


def archive(suffix, precision="tight"):
    directory = "xtb-tight" if precision == "tight" else "xtb-relax"
    return (EVIDENCE / directory / (STEM + suffix)).read_bytes().replace(b"\r\n", b"\n")


def runner(p, xyz, out, precision="tight", steps=200, **extra):
    plan = chemistry.relax_xtb_plan(p, precision=precision)
    original = copy.deepcopy((p, plan))
    info = compute.run_xtb_relaxation(
        p,
        plan,
        out,
        xyz=xyz,
        max_steps=steps,
        max_evaluations=2 * steps + 1,
        precision=precision,
        **extra,
    )
    assert (p, plan) == original
    [r] = info["results"]
    assert r["precision"] == precision
    tight = precision == "tight"
    assert r["accuracy"] == (0.0001 if tight else 0.1)
    assert r["force_threshold_eh_bohr"] == (1e-5 if tight else 0.0005)
    assert r["steps"] <= r["max_steps"] == steps
    assert r["evaluations"] <= r["max_evaluations"] == 2 * steps + 1
    job = (out / (STEM + "-job.json")).read_bytes()
    assert sha256(job).hexdigest() == r["input_sha256"]
    params = json.loads(job)
    assert params.get("precision", "standard") == precision
    assert ("precision" in params) == tight
    assert params["optimizer"]["max_force_eh_bohr"] == r["force_threshold_eh_bohr"]
    assert params["accuracy"] == r["accuracy"]
    if r["status"] == "success":
        log = (out / (STEM + ".out")).read_bytes()
        assert r["geometry_converged"] and r["electronic_converged"]
        assert r["trajectory"][0]["xyz"] == xyz
        assert len(r["trajectory"]) == r["steps"] + 1
        for pt in r["trajectory"]:
            peak = max(math.hypot(*f) for f in pt["force_vectors_au"])
            assert peak == pt["max_force_eh_bohr"]
            assert (peak <= r["force_threshold_eh_bohr"]) == (pt["step"] == r["steps"])
        compute.verify_xtb_relaxation(p, plan, xyz=xyz, result=r, job=job.decode(), log=log.decode())
    else:
        assert r["status"] == "failed" and not r["geometry_converged"]
    return r


def replay(tmp_path, monkeypatch, *, precision="tight", log=None, failure=""):
    def recorded(engine, exe, work, deadline):
        assert engine == "xtb-relax" and work != tmp_path
        assert (work / "job.json").read_bytes() == archive("-job.json", precision)
        return log if log is not None else archive(".out", precision), b"", failure

    monkeypatch.setenv("MOLWEAVE_XTB_PYTHON", sys.executable)
    monkeypatch.setattr(_optimize, "execute", recorded)
    p, xyz = example("h2" if precision == "tight" else "hydrate")
    return runner(p, xyz, tmp_path, precision, 200 if precision == "tight" else 80)


def test_true_tight_archive_tracks_rejected_trial(tmp_path, monkeypatch):
    r = replay(tmp_path, monkeypatch)
    assert r["status"] == "success"
    events = list(map(json.loads, archive(".out").splitlines()))
    assert events[0]["accuracy"] == 0.0001 and events[0]["max_steps"] == 200
    [bad] = [ev for ev in events if ev["event"] == "reject"]
    assert r["evaluations"] == r["steps"] + 2 == 7
    assert bad["evaluations"] not in [ev["evaluations"] for ev in events if ev["event"] == "step"]
    assert r["trajectory"][-1]["energy_eh"] == pytest.approx(-0.9826861745924673, abs=1e-12)


@pytest.mark.parametrize(
    "case", ["legacy", "no_accuracy", "no_precision", "changed_force", "changed_legacy_budget"]
)
def test_legacy_records_must_be_fully_standard(tmp_path, monkeypatch, case):
    r = replay(tmp_path, monkeypatch, precision="standard")
    p, x = example("hydrate")
    plan = chemistry.relax_xtb_plan(p)
    assert r["status"] == "success"
    if case != "no_accuracy":
        del r["precision"]
    if case != "no_precision":
        del r["accuracy"]
    if case == "changed_force":
        r["force_threshold_eh_bohr"] = 1e-5
    if case == "changed_legacy_budget":
        r.update(max_steps=180, max_evaluations=361)
    args = {
        "xyz": x,
        "job": archive("-job.json", "standard").decode(),
        "log": archive(".out", "standard").decode(),
        "result": r,
    }
    if case == "legacy":
        assert compute.verify_xtb_relaxation(p, plan, **args) is None
    else:
        with pytest.raises(ValueError):
            compute.verify_xtb_relaxation(p, plan, **args)


@pytest.mark.parametrize(
    "case",
    [
        "downgrade",
        "missing_level",
        "missing_accuracy",
        "missing_both",
        "raw_accuracy",
        "raw_force",
        "trajectory",
        "energy",
        "force",
        "raw_budget",
        "job_budget",
        "job_precision",
        "job_force",
        "job_accuracy",
        "job_time",
    ],
)
def test_reject_unbound_precision_and_rewritten_records(tmp_path, monkeypatch, case):
    r = replay(tmp_path, monkeypatch)
    p, xyz = example()
    plan = chemistry.relax_xtb_plan(p, precision="tight")
    params = json.loads(archive("-job.json"))
    if case == "downgrade":
        r.update(precision="standard", accuracy=0.1, force_threshold_eh_bohr=0.0005)
        plan = chemistry.relax_xtb_plan(p)
    elif case == "missing_level":
        del r["precision"]
    elif case == "missing_accuracy":
        del r["accuracy"]
    elif case == "missing_both":
        del r["precision"], r["accuracy"]
        plan = chemistry.relax_xtb_plan(p)
    elif case == "raw_accuracy":
        r["accuracy"] = 0.1
    elif case == "raw_force":
        r["force_threshold_eh_bohr"] = 0.0005
    elif case == "trajectory":
        r["trajectory"][1]["xyz"] = r["trajectory"][2]["xyz"]
    elif case == "energy":
        r["trajectory"][2]["energy_eh"] += 1e-6
    elif case == "force":
        r["trajectory"][1]["force_vectors_au"][0][0] *= -1
    elif case == "raw_budget":
        r.update(max_steps=201, max_evaluations=403)
    elif case == "job_budget":
        params.update(max_steps=240, max_evaluations=481)
    elif case == "job_precision":
        del params["precision"]
    elif case == "job_force":
        params["optimizer"]["max_force_eh_bohr"] = 0.0005
    elif case == "job_accuracy":
        params["accuracy"] = 0.1
    elif case == "job_time":
        params["timeout_s"] = 601
    job = json.dumps(params, ensure_ascii=False, indent=2) + "\n"
    r["input_sha256"] = sha256(job.encode()).hexdigest()
    with pytest.raises(ValueError):
        compute.verify_xtb_relaxation(p, plan, xyz=xyz, result=r, job=job, log=archive(".out").decode())


@pytest.mark.parametrize(
    "case",
    [
        "level",
        "accuracy",
        "budget",
        "no_reject",
        "append_trial",
        "wrong_trial",
        "false_reject",
        "charge",
        "extra_trial",
        "changed_step",
        "gradient",
        "position",
        "wrong_move",
        "missing_move",
        "early",
        "terminal",
        "premature",
        "nan",
        "scc",
        "timeout",
    ],
)
def test_malformed_tight_worker_record_is_not_a_solution(tmp_path, monkeypatch, case):
    events = list(map(json.loads, archive(".out").splitlines()))
    start = events[0]
    steps = [ev for ev in events if ev["event"] == "step"]
    [bad] = [ev for ev in events if ev["event"] == "reject"]
    failure = ""
    if case == "level":
        del start["precision"]
    elif case == "accuracy":
        start["accuracy"] = 0.1
    elif case == "budget":
        start.update(max_steps=180, max_evaluations=361)
    elif case == "no_reject":
        events.remove(bad)
    elif case == "append_trial":
        events.insert(-1, {"event": "evaluate", "evaluation": 8})
    elif case == "wrong_trial":
        bad["positions_angstrom"][0][0] += 0.001
    elif case == "false_reject":
        bad["energy_eh"] = steps[1]["energy_eh"] - 0.01
    elif case == "charge":
        steps[2]["atomic_charges_e"][0] += 0.3
    elif case == "extra_trial":
        events.insert(events.index(bad), bad)
    elif case == "changed_step":
        steps[2]["evaluations"] = 3
    elif case == "gradient":
        # Preserve all norms, but rotate one gradient. Its next L-BFGS proposal must change.
        v = steps[1]["gradient_eh_bohr"][0]
        v[0], v[1] = v[1], v[0]
    elif case == "position":
        steps[1]["positions_angstrom"][0][0] += 0.0001
    elif case == "wrong_move":
        steps[1]["move_bohr"][0][0] += 0.001
    elif case == "missing_move":
        del steps[2]["move_bohr"]
    elif case == "early":
        events = events[: events.index(steps[-1]) - 1] + [dict(events[-1], steps=4, evaluations=6)]
    elif case == "terminal":
        events[-1]["reason"] = "step_limit"
    elif case == "premature":
        events.pop()
    elif case == "nan":
        steps[1]["move_bohr"][0][0] = float("nan")
    elif case == "scc":
        events = events[:4] + [{"event": "end", "reason": "scc", "steps": 0, "evaluations": 2}]
    elif case == "timeout":
        failure = "任务超时。"
    log = b"\n".join(json.dumps(ev).encode() for ev in events)
    r = replay(tmp_path, monkeypatch, log=log, failure=failure)
    assert r["status"] == "failed"
    if case == "timeout":
        assert r["termination"] == "timeout"
    elif case == "scc":
        assert r["termination"] == "electronic_failure" and len(r["trajectory"]) == 1
    else:
        assert r["stop_reason"] == "invalid_output"


@pytest.mark.parametrize(
    "case",
    [
        "invalid",
        "bool",
        "array",
        "none",
        "wrong_plan",
        "forged_plan",
        "forged_accuracy",
        "over",
        "zero",
        "boolean_steps",
        "floating",
        "bad_budget",
        "timeout",
        "bad_spin",
        "duplicate",
        "bad_header",
        "periodic",
        "missing_atoms",
    ],
)
def test_tight_invalid_request_never_launches(tmp_path, monkeypatch, case):
    p, xyz = example()
    plan = chemistry.relax_xtb_plan(p, precision="tight")
    args = {"max_steps": 200, "max_evaluations": 401, "precision": "tight"}
    if case == "invalid":
        args["precision"] = "TIGHT"
    elif case == "bool":
        args["precision"] = True
    elif case == "array":
        args["precision"] = ["tight"]
    elif case == "none":
        args["precision"] = None
    elif case == "wrong_plan":
        plan = chemistry.relax_xtb_plan(p)
    elif case == "forged_plan":
        plan["precision"] = "standard"
    elif case == "forged_accuracy":
        plan["accuracy"] = 0.1
    elif case == "over":
        args.update(max_steps=241, max_evaluations=483)
    elif case == "zero":
        args.update(max_steps=0, max_evaluations=1)
    elif case == "boolean_steps":
        args.update(max_steps=True, max_evaluations=3)
    elif case == "floating":
        args["max_evaluations"] = 401.0
    elif case == "bad_budget":
        args["max_evaluations"] = 400
    elif case == "timeout":
        args["timeout"] = 601
    elif case == "bad_spin":
        p["systems"][0]["multiplicity"] = 3
    elif case == "duplicate":
        xyz = xyz.replace("H 1.0", "H 0.0")
    elif case == "bad_header":
        xyz = xyz.replace("charge=0", "charge=1")
    elif case == "periodic":
        p["structures"][0]["pbc"] = [True, False, False]
    elif case == "missing_atoms":
        p["structures"][0]["atoms"] = []
    monkeypatch.setattr(_optimize, "executable", lambda *_: pytest.fail("improper launch"))
    with pytest.raises(ValueError):
        compute.run_xtb_relaxation(p, plan, tmp_path, xyz=xyz, **args)
    assert not list(tmp_path.iterdir())


@LIVE
@pytest.mark.parametrize("name", ["co2", "glyme"])
def test_real_tight_continuation_and_hessian(tmp_path, name):
    p, x = example(name)
    for directory in ("standard", "tight", "freq", "restart"):
        (tmp_path / directory).mkdir()
    standard = runner(p, x, tmp_path / "standard", "standard", 80)
    assert standard["status"] == "success"
    xyz = standard["trajectory"][-1]["xyz"]
    r = runner(p, xyz, tmp_path / "tight", steps=240)
    assert r["status"] == "success" and r["start_sha256"] == sha256(xyz.encode()).hexdigest()
    end = r["trajectory"][-1]
    assert end["max_force_eh_bohr"] <= 1e-5
    [fr] = compute.run_xtb_frequencies(
        p,
        chemistry.frequency_xtb_plan(p),
        tmp_path / "freq",
        xyz=end["xyz"],
        max_evaluations=12 * r["atom_count"] + 1,
    )["results"]
    assert fr["status"] == "success" and fr["force_threshold_eh_bohr"] == 0.0005
    assert fr["energy_eh"] == pytest.approx(end["energy_eh"], abs=1e-8)
    assert abs(fr["max_force_eh_bohr"] - end["max_force_eh_bohr"]) < 1e-7
    again = runner(p, end["xyz"], tmp_path / "restart")
    assert again["status"] == "success" and again["steps"] == 0 and again["evaluations"] == 1


@LIVE
def test_real_standard_threshold_does_not_prove_tight_convergence(tmp_path):
    p, x = example("glyme")
    a, b = tmp_path / "standard", tmp_path / "tight"
    a.mkdir()
    b.mkdir()
    std = runner(p, x, a, "standard", 80)
    r = runner(p, std["trajectory"][-1]["xyz"], b, steps=1)
    assert r["status"] == "failed" and r["termination"] == "step_limit"
    assert 1e-5 < r["trajectory"][0]["max_force_eh_bohr"] <= 0.0005


@LIVE
@pytest.mark.parametrize(
    "case", ["accuracy", "threshold", "budget", "label", "atom_limit", "iteration", "time"]
)
def test_live_worker_rejects_changed_profile(tmp_path, case):
    job = json.loads(archive("-job.json"))
    if case == "accuracy":
        job["accuracy"] = 0.1
    elif case == "threshold":
        job["optimizer"]["max_force_eh_bohr"] = 0.0005
    elif case == "budget":
        job["max_evaluations"] = 480
    elif case == "label":
        del job["precision"]
    elif case == "atom_limit":
        job["numbers"] *= 17
    elif case == "iteration":
        job["max_iter"] = 1
    elif case == "time":
        job["timeout_s"] = 601
    (tmp_path / "job.json").write_text(json.dumps(job), encoding="utf8")
    import time

    out, diag, failure = _process.execute(
        "xtb-relax", _process.executable("xtb"), tmp_path, time.monotonic() + 30
    )
    assert failure and not out and b"INVALID_XTB_JOB" in diag
