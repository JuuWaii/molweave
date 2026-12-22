"""Replay an archived tblite result offline. Live calculations require explicit opt-in."""

import copy
import csv
import hashlib
import json
import math
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from molweave import chemistry, compute, visual
from molweave.compute import _process, _run, _xtb
from molweave.examples import EXAMPLES

ARCHIVE = Path(__file__).parent / "evidence" / "xtb-gfn2"
LIVE = pytest.mark.skipif(
    os.getenv("MOLWEAVE_TEST_XTB") != "1", reason="仅在明确授权并配置独立 tblite 后进行实算"
)
HYDRATE = """7
Li + two waters, illustrative input in angstrom
Li 0 0 0
O 1.95 0 0
H 2.536 .757 0
H 2.536 -.757 0
O -1.95 0 0
H -2.536 0 .757
H -2.536 0 -.757"""


def glyme():
    system = next(p["systems"][0] for p in EXAMPLES if p["name"] == "二甘醇二甲醚与锂离子")
    return copy.deepcopy(system)


def prepare(system):
    source = {"id": "s1", "fragments": [], **system}
    p = {
        "name": source["name"],
        "direction": "GFN2-xTB 半经验构象初筛",
        "solvent": "",
        "systems": [source],
        "structures": [visual.prepare_structure(source)],
        "selected_plan_id": "xtb-gfn2",
    }
    plan = next(pl for pl in chemistry.propose_plans(p) if pl["id"] == "xtb-gfn2")
    assert plan["ready"], plan["blockers"]
    return p, plan


def recorded(ext):
    # Git checkouts on Windows may apply a working-tree line-ending conversion.
    return (ARCHIVE / ("s1-xtb" + ext)).read_bytes().replace(b"\r\n", b"\n")


def test_export_without_probe_or_user_commands(monkeypatch, tmp_path):
    def reject(*a, **k):
        pytest.fail("an offline operation must not launch any executable")

    monkeypatch.setattr(subprocess, "Popen", reject)
    monkeypatch.setenv("MOLWEAVE_XTB_PYTHON", "python -c false")
    assert not compute.capabilities()["xtb"]["available"]
    p, plan = prepare(glyme())
    with pytest.raises(RuntimeError, match="MOLWEAVE_XTB_PYTHON"):
        compute.run_calculation(p, plan, tmp_path, engine="xtb", inputs=[])
    assert not list(tmp_path.iterdir())
    monkeypatch.setenv("MOLWEAVE_XTB_PYTHON", sys.executable)
    assert compute.capabilities()["xtb"]["available"]
    assert sys.executable not in str(compute.capabilities()["xtb"])
    p["name"] = "sample $(ignored) ; # arbitrary-title"
    plan.update(max_iter=1, script="/ignored", accuracy=500)
    saved = copy.deepcopy((p, plan))
    output = compute.write_xtb_inputs(p, plan, tmp_path)
    assert (p, plan) == saved
    assert {f["kind"] for f in output["files"]} == {"xyz", "json", "txt"}
    for f in output["files"]:
        content = (tmp_path / f["path"]).read_bytes()
        assert hashlib.sha256(content).hexdigest() == f["sha256"]
        assert b"ignored" not in content
    assert (tmp_path / "s1-xtb-job.json").read_bytes() == recorded("-job.json")
    assert (tmp_path / "s1-xtb.xyz").read_bytes().splitlines()[0] == b"24"
    with pytest.raises(ValueError, match="已存在"):
        compute.write_xtb_inputs(p, plan, tmp_path)
    with pytest.raises(ValueError, match="外部"):
        compute.run_calculation(p, plan, tmp_path, engine="xtb", inputs=[tmp_path / "s1-xtb.xyz"])


@pytest.mark.parametrize(
    "field,bad",
    [
        ("id", "other"),
        ("task", "opt"),
        ("ready", False),
        ("method", "GFN1-xTB"),
        ("basis", "def2-SVP"),
        ("engines", ["xtb", "gaussian"]),
        ("system_ids", ["s1", "s1"]),
        ("solvent_model", "water"),
    ],
)
def test_reject_stale_plan(field, bad, tmp_path):
    p, plan = prepare(glyme())
    plan[field] = bad
    with pytest.raises(ValueError):
        compute.write_xtb_inputs(p, plan, tmp_path)
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize(
    "case",
    [
        "changed",
        "periodic",
        "cell",
        "oversize",
        "duplicate",
        "missing",
        "coincident",
        "invalid",
        "stale",
        "element",
        "charge",
        "charge_missing",
        "multiplicity",
        "multiplicity_missing",
        "parity",
        "solvent",
        "groups",
        "macromolecule",
    ],
)
def test_recheck_before_running(case, monkeypatch, tmp_path):
    p, plan = prepare(glyme())
    st, src = p["structures"][0], p["systems"][0]
    atoms = st["atoms"]
    if case == "changed":
        p["selected_plan_id"] = None
    elif case == "periodic":
        st["pbc"] = [True, False, False]
    elif case == "cell":
        st["cell"] = [[10, 0, 0], [0, 10, 0], [0, 0, 10]]
    elif case == "oversize":
        st["atoms"] = [{"element": "H", "x": i, "y": 0, "z": 0} for i in range(257)]
    elif case == "duplicate":
        p["systems"].append(dict(src, id="s2"))
    elif case == "missing":
        src.pop("text")
    elif case == "coincident":
        atoms[0] = atoms[1].copy()
    elif case == "invalid":
        atoms[0]["x"] = math.inf
    elif case == "stale":
        atoms[0]["x"] += 0.05
    elif case == "element":
        atoms[0]["element"] = "Fe"
    elif case == "charge":
        st["charge"] = src["charge"] = 7
    elif case == "charge_missing":
        src.pop("charge")
    elif case == "multiplicity":
        st["multiplicity"] = src["multiplicity"] = 3
    elif case == "multiplicity_missing":
        src.pop("multiplicity")
    elif case == "parity":
        st["charge"] = src["charge"] = 0
    elif case == "solvent":
        p["solvent"] = "水"
    elif case == "groups":
        st["fragments"] = src["fragments"] = [[1, 2], [2, 3]]
    elif case == "macromolecule":
        st["role"] = src["role"] = "macromolecule"
    monkeypatch.setattr(_run, "executable", lambda *_: pytest.fail("invalid input reached engine"))
    with pytest.raises(ValueError):
        compute.run_calculation(p, plan, tmp_path, engine="xtb", inputs=[])
    assert not list(tmp_path.iterdir())


def test_archived_glyme():
    payload, data, log = [recorded(ext) for ext in ("-job.json", "-raw.json", ".out")]
    job = json.loads(payload)
    r = _xtb.result(payload, data, log)
    assert job["valence_electrons"] == 56 and job["spatial_orbitals"] == 54
    assert job["charge"] == 1 and job["multiplicity"] == 1 and job["numbers"][-1] == 3
    assert r["raw_sha256"] == hashlib.sha256(data).hexdigest()
    assert r["scf_steps"] == len(r["scf_history_eh"]) == 12
    assert r["scf_history_eh"][-1] == pytest.approx(r["energy_eh"], abs=1e-9)
    assert r["energy_eh"] == pytest.approx(-32.12154977917656, abs=1e-10)
    assert r["max_force_atom"] == 2
    assert r["max_force_eh_bohr"] == pytest.approx(0.01790367629929)
    assert r["atomic_charges_e"][-1] == pytest.approx(0.6766658127)
    assert math.fsum(r["atomic_charges_e"]) == pytest.approx(1)
    for f, g in zip(r["force_vectors_au"], r["gradient_eh_bohr"], strict=True):
        assert f == [-v for v in g]
    assert {v["unit"] for v in r["values"]} == {"Eh", "Eh/bohr", "e"}
    assert "interaction_kj_mol" not in r and "mulliken_charges_e" not in r


@pytest.mark.parametrize(
    "field",
    [
        "energy",
        "shape",
        "infinite",
        "charge",
        "hash",
        "convergence",
        "version",
        "electrons",
        "oversize",
        "missing",
        "log",
    ],
)
def test_invalid_output_never_reported_as_success(field, tmp_path, monkeypatch):
    def replay(engine, exe, work, deadline):
        raw = json.loads(recorded("-raw.json"))
        if field == "energy":
            raw["energy_eh"] += 0.5
        elif field == "shape":
            raw["gradient_eh_bohr"][0].pop()
        elif field == "infinite":
            raw["gradient_eh_bohr"][0][0] = float("inf")
        elif field == "charge":
            raw["atomic_charges_e"][0] += 0.1
        elif field == "hash":
            raw["input_sha256"] = ""
        elif field == "convergence":
            raw["converged"] = False
        elif field == "version":
            raw["versions"]["tblite"] = "0.0.0"
        elif field == "electrons":
            raw["orbital_occupations_e"][0] = 0
        if field == "oversize":
            (work / "done.json").write_bytes(b" " * (1024**2 + 1))
        elif field != "missing":
            (work / "done.json").write_bytes(json.dumps(raw).encode())
        return (b"" if field == "log" else recorded(".out")), b"", ""

    monkeypatch.setattr(_run, "execute", replay)
    monkeypatch.setattr(_run, "executable", lambda _: Path(sys.executable))
    p, plan = prepare(glyme())
    [r] = compute.run_calculation(p, plan, tmp_path, engine="xtb", inputs=[])["results"]
    assert r["status"] == "failed" and not r["values"] and "energy_eh" not in r
    assert r["warnings"] and not (tmp_path / "s1-xtb-raw.json").exists()


def test_worker_isolation_and_failure(tmp_path, monkeypatch):
    monkeypatch.setenv("MOLWEAVE_XTB_PYTHON", sys.executable)
    monkeypatch.setenv("MOLWEAVE_AI_API_KEY", "test-only")
    monkeypatch.setenv("PYTHONPATH", "ignored")

    def launch(command, *, cwd, env, shell, stderr, **kw):
        assert not shell and command[:4] == [sys.executable, "-I", "-B", "-u"]
        assert Path(command[4]).name == "_xtb_worker.py" and len(command) == 5
        assert "MOLWEAVE_AI_API_KEY" not in env and "PYTHONPATH" not in env
        assert env["OMP_THREAD_LIMIT"] == env["OPENBLAS_NUM_THREADS"] == "1"
        assert Path(env["HOME"]) == cwd != tmp_path
        assert (cwd / "job.json").read_bytes() == recorded("-job.json")
        stderr.write(b"XTB_SCC_NOT_CONVERGED\n")
        child = subprocess.CompletedProcess(command, 1)
        child.poll = lambda: 1
        return child

    monkeypatch.setattr(subprocess, "Popen", launch)
    p, plan = prepare(glyme())
    [r] = compute.run_calculation(p, plan, tmp_path, engine="xtb", inputs=[])["results"]
    assert r["status"] == "failed" and "未收敛" in r["summary"] and "energy_eh" not in r
    assert (tmp_path / "s1-xtb-stderr.txt").read_bytes().strip() == b"XTB_SCC_NOT_CONVERGED"


def live(system, out):
    out.mkdir()
    p, plan = prepare(system)
    info = compute.run_calculation(p, plan, out, engine="xtb", inputs=[])
    [r] = info["results"]
    assert r["status"] == "success", r["summary"]
    assert r["engine"] == "xtb" and r["method"] == plan["method"] and r["basis"] == plan["basis"]
    assert len(r["force_vectors_au"]) == len(r["gradient_eh_bohr"]) == r["atom_count"]
    assert abs(math.fsum(r["atomic_charges_e"]) - system["charge"]) < 1e-5
    assert all(abs(math.fsum(v)) < 1e-5 for v in zip(*r["force_vectors_au"], strict=True))
    for f in info["files"]:
        assert f["sha256"] == hashlib.sha256((out / f["path"]).read_bytes()).hexdigest()
    assert r == json.loads((out / "s1-xtb-result.json").read_bytes())
    return r


@LIVE
def test_real_glyme_gradient(tmp_path):
    original = glyme()
    r = live(original, tmp_path / "center")
    assert r["energy_eh"] == pytest.approx(-32.12154977917656, abs=1e-6)
    step = 0.001
    e = []
    for sign in (-1, 1):
        shifted = dict(
            original,
            text=original["text"].rstrip().rsplit("\n", 1)[0]
            + f"\nLi {sign * step * 0.529177210544} 0 0",
        )
        e.append(live(shifted, tmp_path / str(sign))["energy_eh"])
    derivative = (e[1] - e[0]) / (2 * step)
    assert r["gradient_eh_bohr"][-1][0] == pytest.approx(derivative, abs=1e-6)
    assert r["force_vectors_au"][-1][0] == pytest.approx(-derivative, abs=1e-6)


@LIVE
def test_real_hydrate_groups(tmp_path):
    water = dict(glyme(), name="锂离子与两分子水", text=HYDRATE, fragments=[[1], [2, 3, 4], [5, 6, 7]])
    out = tmp_path / "hydrate"
    r = live(water, out)
    assert r["energy_eh"] == pytest.approx(-10.098924472512186, abs=1e-6)
    assert r["fragment_charges_e"] == pytest.approx([0.71102816, 0.14448592, 0.14448592], abs=1e-5)
    assert not any("interaction" in key for key in r)
    with (out / "s1-xtb-atoms.csv").open(encoding="utf8", newline="") as f:
        rows = list(csv.DictReader(f))
    assert [int(row["fragment"]) for row in rows] == [1, 2, 2, 2, 3, 3, 3]
    assert [float(row["charge_e"]) for row in rows] == r["atomic_charges_e"]
    assert [float(row["force_z_eh_bohr"]) for row in rows] == [v[2] for v in r["force_vectors_au"]]


@LIVE
def test_real_oligomer(tmp_path):
    chain = {
        "name": "封端聚醚",
        "role": "polymer",
        "format": "smiles",
        "text": "CO" + "CCO" * 11 + "C",
        "charge": 0,
        "multiplicity": 1,
    }
    r = live(chain, tmp_path / "chain")
    assert r["atom_count"] == 86 and r["charge"] == 0
    assert not r["fragment_charges_e"] and "optimization_converged" not in r


@LIVE
def test_real_scc_failure(tmp_path):
    job = json.loads(recorded("-job.json"))
    job["max_iter"] = 1
    (tmp_path / "job.json").write_bytes(_run._json(job))
    _, diag, error = _process.execute(
        "xtb", _process.executable("xtb"), tmp_path, time.monotonic() + 30
    )
    assert "未收敛" in error and b"XTB_SCC_NOT_CONVERGED" in diag
    assert not (tmp_path / "done.json").exists()
