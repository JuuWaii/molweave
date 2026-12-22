"""Offline replay, optimizer safeguards, and opt-in real GFN2-xTB relaxations."""

import copy
import json
import math
import os
import sys
from hashlib import sha256
from pathlib import Path

import numpy as np
import pytest

from molweave import chemistry, compute, ensemble, visual
from molweave.compute import _opt_worker, _optimize, _process
from molweave.examples import EXAMPLES

LIVE = pytest.mark.skipif(
    os.getenv("MOLWEAVE_TEST_XTB") != "1", reason="需明确授权独立 tblite 几何松弛测试"
)
ARCHIVE = Path(__file__).parent / "evidence" / "xtb-relax"


def sample(kind="hydrate"):
    if kind == "hydrate":
        p = chemistry.xtb_relax_example()
    else:
        p = copy.deepcopy(next(e for e in EXAMPLES if e["name"] == "二甘醇二甲醚与锂离子"))
    source = p["systems"][0]
    source["id"] = "s1"
    source.setdefault("fragments", [])
    p.update(
        version="0.3.0", selected_plan_id="xtb-gfn2", structures=[visual.prepare_structure(source)]
    )
    p["plans"] = chemistry.propose_plans(p)
    plan = chemistry.relax_xtb_plan(p)
    xyz = ensemble.prepare_relaxation(p, source="structure")["xyz"]
    return p, plan, xyz


def recorded(suffix):
    return (ARCHIVE / ("s1-xtb-relax" + suffix)).read_bytes().replace(b"\r\n", b"\n")


def run(inputs, out, **kw):
    p, plan, xyz = inputs
    before = copy.deepcopy(inputs)
    info = compute.run_xtb_relaxation(p, plan, out, xyz=xyz, **kw)
    assert inputs == before
    [r] = info["results"]
    assert r["engine"] == "xtb-relax" and r["optimizer"] == "L-BFGS"
    assert r["method"] == plan["method"] and r["basis"] == plan["basis"]
    assert r["start_sha256"] == sha256(xyz.encode()).hexdigest()
    assert r["input_sha256"] == sha256((out / "s1-xtb-relax-job.json").read_bytes()).hexdigest()
    for item in info["files"]:
        assert sha256((out / item["path"]).read_bytes()).hexdigest() == item["sha256"]
    points = r["trajectory"]
    if points:
        assert points[0]["xyz"] == xyz
        assert len(points) == r["steps"] + 1 <= r["evaluations"] <= r["max_evaluations"]
    for i, pt in enumerate(points):
        assert pt["step"] == i and len(pt["force_vectors_au"]) == r["atom_count"]
        assert max(math.hypot(*v) for v in pt["force_vectors_au"]) == pt["max_force_eh_bohr"]
        if i:
            assert pt["energy_eh"] < points[i - 1]["energy_eh"]
    return r


def test_real_archive_replay(tmp_path, monkeypatch):
    def replay(engine, exe, work, deadline):
        assert engine == "xtb-relax" and work != tmp_path
        assert (work / "job.json").read_bytes() == recorded("-job.json")
        return recorded(".out"), b"", ""

    monkeypatch.setenv("MOLWEAVE_XTB_PYTHON", sys.executable)
    monkeypatch.setattr(_optimize, "execute", replay)
    p, plan, xyz = sample()
    r = run((p, plan, xyz), tmp_path)
    assert r["status"] == "success" and r["geometry_converged"] and r["electronic_converged"]
    assert r["steps"] == 13 and r["evaluations"] == 15 and r["termination"] == "converged"
    assert r["versions"]["tblite"] == "0.8.0"
    assert r["output_sha256"] == sha256(recorded(".out")).hexdigest()
    steps = [row for row in map(json.loads, recorded(".out").splitlines()) if row["event"] == "step"]
    for pt, row in zip(r["trajectory"], steps, strict=True):
        assert pt["force_vectors_au"] == [[-g for g in grad] for grad in row["gradient_eh_bohr"]]
        assert [list(map(float, line.split()[1:])) for line in pt["xyz"].splitlines()[2:]] == row[
            "positions_angstrom"
        ]
    assert r["trajectory"][-1]["max_force_eh_bohr"] <= 0.0005
    assert r["trajectory"][-1]["energy_eh"] == pytest.approx(-20.318855358619363, abs=1e-10)


@pytest.mark.parametrize(
    "case",
    [
        "charge",
        "spin",
        "header",
        "reorder",
        "overlap",
        "nan",
        "file",
        "huge",
        "periodic",
        "solvent",
        "unselected",
        "stale",
        "method",
        "basis",
        "step_zero",
        "step_max",
        "eval",
        "timeout",
        "boolean",
    ],
)
def test_invalid_before_launch(tmp_path, monkeypatch, case):
    p, plan, xyz = sample()
    args = {}
    rows = xyz.splitlines()
    if case == "charge":
        rows[1] = rows[1].replace("charge=1", "charge=-1")
    elif case == "spin":
        rows[1] = rows[1].replace("multiplicity=1", "multiplicity=3")
    elif case == "header":
        rows[1] += " $(unknown)"
    elif case == "reorder":
        rows[2], rows[3] = rows[3], rows[2]
    elif case == "overlap":
        rows[3] = "O 0.49 0.0 0.0"
    elif case == "nan":
        rows[2] = "Li 0.0 nan 0.0"
    elif case == "huge":
        rows[2] = "Li 1e10 0.0 0.0"
    elif case == "periodic":
        p["structures"][0]["pbc"] = [True, False, False]
    elif case == "solvent":
        p["solvent"] = "水"
    elif case == "unselected":
        p["selected_plan_id"] = None
    elif case == "stale":
        p["structures"][0]["atoms"][1]["z"] += 1
    elif case == "method":
        plan["method"] = "GFN1-xTB"
    elif case == "basis":
        plan["basis"] = "def2-SVP"
    elif case == "step_zero":
        args.update(max_steps=0, max_evaluations=1)
    elif case == "step_max":
        args.update(max_steps=121, max_evaluations=243)
    elif case == "eval":
        args["max_evaluations"] = 162
    elif case == "timeout":
        args["timeout"] = 601
    elif case == "boolean":
        args.update(max_steps=True, max_evaluations=3)
    xyz = Path("not-input.xyz") if case == "file" else "\n".join(rows) + "\n"
    monkeypatch.setattr(_optimize, "executable", lambda *_: pytest.fail("invalid input reached worker"))
    with pytest.raises(ValueError):
        compute.run_xtb_relaxation(p, plan, tmp_path, xyz=xyz, **args)
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize(
    "case",
    [
        "wrong_input",
        "wrong_count",
        "wrong_version",
        "truncated",
        "bad_end",
        "extra_end",
        "false_convergence",
        "wrong_step",
        "bad_distance",
        "wrong_start",
        "charge_loss",
        "nonfinite",
        "uphill",
        "wrong_sign",
        "fake_peak",
        "spurious_trial",
        "timeout",
    ],
)
def test_corrupt_trace_cannot_claim_stationary_point(tmp_path, monkeypatch, case):
    events = list(map(json.loads, recorded(".out").splitlines()))
    points = [r for r in events if r["event"] == "step"]
    failure = ""
    if case == "wrong_input":
        events[0]["input_sha256"] = "0" * 64
    elif case == "wrong_count":
        events[-1]["evaluations"] += 1
    elif case == "wrong_version":
        events[0]["versions"]["tblite"] = "0.7.0"
    elif case == "truncated":
        events.pop()
    elif case == "bad_end":
        events[-1]["reason"] = "step_limit"
    elif case == "extra_end":
        events.append(events[-1])
    elif case == "false_convergence":
        events = [*events[:3], dict(events[-1], steps=0, evaluations=1)]
    elif case == "wrong_step":
        points[1]["step"] = 0
    elif case == "bad_distance":
        points[1]["positions_angstrom"][2] = points[1]["positions_angstrom"][1]
    elif case == "wrong_start":
        points[0]["positions_angstrom"][0][0] += 0.1
    elif case == "charge_loss":
        points[1]["atomic_charges_e"][0] += 0.1
    elif case == "nonfinite":
        points[2]["gradient_eh_bohr"][0][0] = math.inf
    elif case == "uphill":
        points[1]["energy_eh"] = points[0]["energy_eh"] + 0.5
    elif case == "wrong_sign":
        points[0]["gradient_eh_bohr"] = [[-v for v in row] for row in points[0]["gradient_eh_bohr"]]
    elif case == "fake_peak":
        points[1]["max_force_eh_bohr"] = 0.0
    elif case == "spurious_trial":
        events.insert(-1, {"event": "evaluate", "evaluation": 16})
    elif case == "timeout":
        events = events[:3]
        failure = "运行超时"
    log = b"\n".join(json.dumps(e).encode() for e in events)
    monkeypatch.setattr(_optimize, "execute", lambda *_: (log, b"", failure))
    monkeypatch.setenv("MOLWEAVE_XTB_PYTHON", sys.executable)
    r = run(sample(), tmp_path)
    assert r["status"] == "failed" and not r["geometry_converged"]
    if case == "timeout":
        assert r["termination"] == "timeout" and len(r["trajectory"]) == 1
    else:
        assert r["termination"] == "failed" and r["stop_reason"] == "invalid_output"


def test_no_engine_retains_job_without_numerical_claims(monkeypatch, tmp_path):
    monkeypatch.delenv("MOLWEAVE_XTB_PYTHON", raising=False)
    monkeypatch.setattr(_optimize, "execute", lambda *_: pytest.fail("implicit execution"))
    r = run(sample(), tmp_path)
    assert not r["trajectory"] and not r["electronic_converged"] and not r["geometry_converged"]
    assert r["evaluations"] == r["steps"] == 0 and r["status"] == "failed"
    assert (tmp_path / "s1-xtb-relax-job.json").read_bytes() == recorded("-job.json")


def test_real_process_timeout(monkeypatch, tmp_path):
    # Local sleep fixture under the same isolated launcher, no backend required.
    fixture = tmp_path / "worker directory"
    fixture.mkdir()
    (fixture / "_opt_worker.py").write_text("import time\ntime.sleep(10)\n", encoding="utf8")
    monkeypatch.setattr(_process, "__file__", str(fixture / "_process.py"))
    monkeypatch.setenv("MOLWEAVE_XTB_PYTHON", sys.executable)
    r = run(sample(), tmp_path, timeout=1)
    assert r["termination"] == "timeout" and not r["trajectory"] and r["status"] == "failed"


@pytest.mark.parametrize("case", ["no_descent", "geometry", "evaluation_limit", "scc"])
def test_line_search_does_not_accept_failed_trials(monkeypatch, case):
    # Deterministic numerical fixtures exercise stop boundaries only.
    rows = []
    monkeypatch.setattr(_opt_worker, "emit", lambda **row: rows.append(row))
    distance = 0.50 if case == "geometry" else 1.0
    job = {
        "numbers": [1, 1],
        "positions_angstrom": [[0.0, 0.0, 0.0], [distance, 0.0, 0.0]],
        "optimizer": _opt_worker.OPTIONS,
        "max_steps": 1 if case == "evaluation_limit" else 20,
        "max_evaluations": 3 if case == "evaluation_limit" else 41,
    }

    def evaluate(x):
        if case == "scc" and len(rows) > 1:
            raise _opt_worker.Stop("scc")
        # Every component is below threshold, but the atom vector norm is not.
        return 0.0, np.array([[-0.0004, -0.0004, 0.0], [0.0004, 0.0004, 0.0]]), {}

    _opt_worker.solve(np, job, evaluate)
    assert rows[-1]["reason"] == case and rows[-1]["steps"] == 0
    assert len([row for row in rows if row["event"] == "step"]) == 1
    assert rows[-1]["evaluations"] <= job["max_evaluations"]


@LIVE
@pytest.mark.parametrize("kind", ["glyme", "hydrate"])
def test_real_relaxation_and_fresh_singlepoint(kind, tmp_path):
    p, plan, xyz = sample(kind)
    r = run((p, plan, xyz), tmp_path)
    assert r["status"] == "success" and r["geometry_converged"] and r["electronic_converged"]
    first, last = r["trajectory"][0], r["trajectory"][-1]
    assert 0 < r["steps"] <= 80 and r["evaluations"] <= 161
    assert first["max_force_eh_bohr"] > 0.0005 >= last["max_force_eh_bohr"]
    assert last["energy_eh"] < first["energy_eh"]
    st = p["systems"][0]
    st["text"] = last["xyz"]
    p["structures"] = [visual.prepare_structure(st)]
    p["plans"] = chemistry.propose_plans(p)
    selected = next(pl for pl in p["plans"] if pl["id"] == "xtb-gfn2")
    single = tmp_path / "sp"
    single.mkdir()
    [sp] = compute.run_calculation(p, selected, single, engine="xtb", inputs=[])["results"]
    assert sp["energy_eh"] == pytest.approx(last["energy_eh"], abs=1e-8)
    for a, b in zip(sp["force_vectors_au"], last["force_vectors_au"], strict=True):
        assert math.dist(a, b) < 1e-7
    restart = tmp_path / "restart"
    restart.mkdir()
    r2 = run((p, chemistry.relax_xtb_plan(p), last["xyz"]), restart)
    assert r2["status"] == "success" and r2["steps"] == 0 and r2["evaluations"] == 1


@LIVE
def test_real_step_limit(tmp_path):
    r = run(sample("glyme"), tmp_path, max_steps=1, max_evaluations=3)
    assert r["status"] == "failed" and r["termination"] == "step_limit"
    assert not r["geometry_converged"] and r["electronic_converged"] and r["steps"] == 1


@LIVE
def test_real_relaxation_of_selected_rdkit_batch_frame(tmp_path):
    p = copy.deepcopy(next(e for e in EXAMPLES if e["name"] == "丁烷"))
    p["systems"][0].update(id="s1", fragments=[])
    p.update(
        version="0.3.0",
        selected_plan_id="rdkit-conformers",
        structures=[visual.prepare_structure(p["systems"][0])],
    )
    p["plans"] = chemistry.propose_plans(p)
    parent = next(pl for pl in p["plans"] if pl["id"] == "rdkit-conformers")
    source, energy, comparison, output, analysis = (
        tmp_path / name for name in ("rdkit", "sp", "comparison", "relax", "analysis")
    )
    for folder in (source, energy, comparison, output, analysis):
        folder.mkdir()
    p["results"] = ensemble.run_calculation(p, parent, source, engine="rdkit", inputs=[])["results"]
    indices = [2, 1]
    frames = ensemble.prepare_xtb_frames(
        p,
        source="rdkit",
        text=(source / "s1-conformers.xyz").read_text(encoding="utf8"),
        indices=indices,
    )["frames"]
    plan = chemistry.batch_xtb_plan(p)
    results = compute.run_xtb_batch(p, plan, energy, frames=frames)["results"]
    [batch] = ensemble.compare_xtb(
        p, plan, comparison, frames=frames, results=results, indices=indices, source="rdkit"
    )["results"]
    text = "".join(frames)
    batch.update(
        source="xtb-batch",
        plan_id=parent["id"],
        calculation_plan_id=plan["id"],
        batch_source="rdkit",
        indices=indices,
        input_sha256=sha256(text.encode()).hexdigest(),
    )
    start = ensemble.prepare_relaxation(p, source="batch", batch=batch, text=text, frame_index=1)
    assert start["source_index"] == 2 and start["xyz"] == frames[0] != frames[1]
    opt = chemistry.relax_xtb_plan(p)
    r = run((p, opt, start["xyz"]), output)
    assert r["status"] == "success" and r["steps"] > 0
    assert r["trajectory"][0]["energy_eh"] == pytest.approx(results[0]["energy_eh"], abs=1e-9)
    ensemble.summarize_relaxation(p, opt, analysis, xyz=start["xyz"], result=r)
    assert (analysis / "relaxed.xyz").read_bytes() == r["trajectory"][-1]["xyz"].encode()


@LIVE
def test_real_scc_failure(monkeypatch, tmp_path):
    original = _optimize._job

    def one_cycle(*args):
        job = original(*args)
        job["max_iter"] = 1
        return job

    monkeypatch.setattr(_optimize, "_job", one_cycle)
    r = run(sample("glyme"), tmp_path)
    assert r["status"] == "failed" and r["termination"] == "electronic_failure"
    assert not r["electronic_converged"] and r["evaluations"] == 1 and not r["trajectory"]


@pytest.mark.parametrize(
    "case",
    ["valid", "start", "truncated", "reordered", "vector", "energy", "status", "summary", "hash"],
)
def test_recheck_successful_04_trajectory_from_files(tmp_path, monkeypatch, case):
    def replay(engine, exe, work, deadline):
        return recorded(".out"), b"", ""

    monkeypatch.setenv("MOLWEAVE_XTB_PYTHON", sys.executable)
    monkeypatch.setattr(_optimize, "execute", replay)
    p, plan, xyz = sample()
    r = run((p, plan, xyz), tmp_path)
    job = recorded("-job.json").decode()
    log = recorded(".out").decode()
    monkeypatch.setattr(_optimize, "executable", lambda *_: pytest.fail("replay launched an engine"))
    if case == "start":
        xyz = xyz.replace("Li 0.0", "Li 0.1")
    elif case == "truncated":
        log = log[:-10]
    elif case == "reordered":
        r["trajectory"][1:3] = reversed(r["trajectory"][1:3])
    elif case == "vector":
        r["trajectory"][1]["force_vectors_au"][0][1] *= -1
    elif case == "energy":
        r["trajectory"][2]["energy_eh"] += 1e-7
    elif case == "status":
        r["geometry_converged"] = False
    elif case == "summary":
        r["summary"] = "0.4 归档说明"
    elif case == "hash":
        r["input_sha256"] = "0" * 64
    if case in ("valid", "summary"):
        assert compute.verify_xtb_relaxation(p, plan, xyz=xyz, result=r, job=job, log=log) is None
    else:
        with pytest.raises(ValueError):
            compute.verify_xtb_relaxation(p, plan, xyz=xyz, result=r, job=job, log=log)
