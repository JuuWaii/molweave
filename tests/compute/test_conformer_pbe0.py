"""Real archived RDKit → PySCF records, hostile inputs, cancellation and live opt-in."""

import json
import os
import subprocess
import sys
from copy import deepcopy
from hashlib import sha256
from pathlib import Path

import pytest

from molweave import compute, visual
from molweave.compute import _conformer_worker as worker
from molweave.compute import _process
from molweave.ensemble import _sample
from molweave.geometry_source import source_digest

ARCHIVE = Path(__file__).parent / "evidence" / "conformer-pbe0"


def archived(name):
    return (ARCHIVE / name).read_bytes().replace(b"\r\n", b"\n")


def case(pos=1):
    p = json.loads(archived("source.json"))
    (plan,) = p["plans"]
    xyz = archived(f"{pos:02}-frame.xyz")
    frame = {
        "position": pos,
        "rank": 3 - pos,
        "rdkit_id": {1: 22, 2: 13}[pos],
        "source_run_id": p["results"][0]["run_id"],
        "xyz": xyz.decode(),
        "xyz_sha256": sha256(xyz).hexdigest(),
    }
    return p, plan, frame


def archive(pos=1):
    return {
        "output.log": archived(f"{pos:02}-output.out"),
        "result.json": archived(f"{pos:02}-result.json"),
    }


def no_call(*args, **kwargs):
    pytest.fail("An offline operation tried to sample or launch a solver")


def test_archived_original_order_and_single_points(monkeypatch):
    monkeypatch.setattr(_process, "executable", no_call)
    monkeypatch.setattr(_process, "execute", no_call)
    monkeypatch.setattr(_sample, "sample", no_call)
    monkeypatch.setattr(visual, "prepare_structure", no_call)
    for pos, reference in enumerate((-158.1374579413301, -158.1382229452261), 1):
        p, plan, frame = case(pos)
        files = archive(pos)
        before = deepcopy((p, plan, frame, files))
        payload = compute.conformer_pbe0_input(p, plan, frame)
        assert payload == archived(f"{pos:02}-input.json")
        job = worker.validate(payload)
        assert job["source_digest"] == p["events"][0]["source_digest"]
        assert job["atom_count"] == 14 and job["heavy_atom_count"] == 4
        assert job["electrons"] == 34 and job["basis_functions"] == 106
        assert job["xyz_sha256"] == frame["xyz_sha256"]
        assert job["rank"] == 3 - pos and job["position"] == pos
        assert job["rdkit_id"] == frame["rdkit_id"]
        assert job["charge"] == 0 and job["multiplicity"] == 1
        assert job["grid_level"] == 3 and job["max_cycle"] == 80 and job["conv_tol"] == 1e-10
        assert job["reference"] == "RKS" and job["basis"] == "def2-SVP" and job["method"] == "PBE0"
        assert job["max_seconds"] == 300 and job["threads"] == 1
        assert frame["xyz"] != p["structures"][0]["xyz"]
        assert [a[1] for a in job["atoms"]] == [
            [float(x) for x in line.split()[1:]] for line in frame["xyz"].splitlines()[2:]
        ]
        data = json.loads(files["result.json"])
        assert data["input_sha256"] == sha256(payload).hexdigest()
        assert abs(data["trace_ds"] - 34) < 1e-10
        out = compute.verify_conformer_pbe0(p, plan, frame, files)
        assert out["status"] == "success" and out["pyscf_version"] == "2.15.0" and out["cycles"] == 9
        assert out["energy_eh"] == pytest.approx(reference, abs=1e-10)
        assert "relative_kj_mol" not in out
        assert before == (p, plan, frame, files)


def test_partial_only_for_recovered_representatives():
    p, plan, frame = case()
    row = p["results"][0]
    row["status"] = "partial"
    p["events"][0]["statuses"] = ["partial"]
    p["events"][0]["source_digest"] = source_digest(p, row)
    with pytest.raises(ValueError):
        compute.conformer_pbe0_input(p, plan, frame)
    next(v for v in row["values"] if v["label"] == "校验通过")["value"] = 23
    p["events"][0]["source_digest"] = source_digest(p, row)
    assert json.loads(compute.conformer_pbe0_input(p, plan, frame))["source_status"] == "partial"
    with pytest.raises(ValueError):
        compute.verify_conformer_pbe0(p, plan, frame, archive())


@pytest.mark.parametrize(
    "target,edit",
    [
        ("project", {"selected_plan_id": "xtb-gfn2"}),
        ("project", {"solvent": "water"}),
        ("project", {"structures": []}),
        ("project", {"results": []}),
        ("project", {"events": []}),
        ("project", {"files": []}),
        ("project", {"id": "000000000000"}),
        ("plan", {"id": "pbe0-svp"}),
        ("plan", {"engines": ["pyscf"]}),
        ("plan", {"method": "HF"}),
        ("plan", {"task": "pyscf-sp"}),
        ("plan", {"recipe_version": 99}),
        ("plan", {"ready": 1}),
        ("system", {"text": "CC(C)C"}),
        ("system", {"charge": False}),
        ("system", {"multiplicity": True}),
        ("system", {"fragments": [[1]]}),
        ("system", {"periodic": True}),
        ("system", {"solvent_model": "PCM"}),
        ("system", {"text": "C[CH]CC"}),
        ("system", {"text": "C[13CH2]CC"}),
        ("system", {"text": "CC.CC"}),
        ("system", {"text": "CCC[NH3+]"}),
        ("system", {"role": "bulk"}),
        ("structure", {"formal_charge": 1}),
        ("structure", {"pbc": [False, True, False]}),
        ("structure", {"charge": 1}),
        ("structure", {"bonds": []}),
        ("structure", {"xyz": "bad"}),
        ("record", {"source": "gaussian"}),
        ("record", {"status": "failed"}),
        ("record", {"representative_count": 1}),
        ("params", {"rdkit_version": "unknown"}),
        ("params", {"rdkit_version": "2020.09.2"}),
        ("params", {"threads": True}),
        ("params", {"seed": 0}),
        ("params", {"requested": 25}),
        ("event", {"source_digest": "x" * 64}),
        ("event", {"run_id": "000000000000"}),
        ("event", {"statuses": ["failed"]}),
        ("frame", {"rank": 0}),
        ("frame", {"rank": 1}),
        ("frame", {"rank": True}),
        ("frame", {"rank": 4}),
        ("frame", {"rdkit_id": False}),
        ("frame", {"rdkit_id": 24}),
        ("frame", {"position": 5}),
        ("frame", {"position": 1.0}),
        ("frame", {"xyz_sha256": "0" * 64}),
        ("frame", {"source_run_id": "ABCDEF123456"}),
        ("frame", {"command": "unsupported"}),
        ("frame", {"xyz": b"not text"}),
    ],
)
def test_reject_before_engine(monkeypatch, target, edit):
    monkeypatch.setattr(_process, "executable", no_call)
    p, plan, frame = case()
    {
        "project": p,
        "plan": plan,
        "system": p["systems"][0],
        "structure": p["structures"][0],
        "record": p["results"][0],
        "params": p["results"][0]["parameters"],
        "event": p["events"][0],
        "frame": frame,
    }[target].update(edit)
    if target in {"record", "params"}:
        # Exercise the protocol even if a modified row has a matching source digest.
        p["events"][0]["source_digest"] = source_digest(p, p["results"][0])
    with pytest.raises(ValueError):
        compute.run_conformer_pbe0(p, plan, frame)


@pytest.mark.parametrize(
    "fault",
    [
        "rank",
        "title",
        "extra",
        "no_lf",
        "space",
        "precision",
        "nan",
        "element",
        "flat",
        "permutation",
        "guess",
    ],
)
def test_reject_rehashed_nonrepresentative(monkeypatch, fault):
    monkeypatch.setattr(_process, "executable", no_call)
    p, plan, frame = case()
    lines = frame["xyz"].splitlines()
    if fault == "rank":
        lines[1] = lines[1].replace("Representative 2", "Representative 1")
    if fault == "title":
        lines[1] += " extra"
    if fault == "extra":
        lines.extend(lines)
    if fault == "space":
        lines[2] = lines[2].replace(" ", "  ")
    if fault == "precision":
        lines[2] = lines[2][:-1]
    if fault == "nan":
        lines[2] = "C nan 0.0000000000 0.0000000000"
    if fault == "element":
        lines[2] = lines[2].replace("C", "O")
    if fault == "flat":
        lines[3] = lines[2]
    if fault == "permutation":
        lines[2], lines[4] = lines[4], lines[2]
    if fault == "guess":
        lines = p["structures"][0]["xyz"].splitlines()
    frame["xyz"] = "\n".join(lines) + ("" if fault == "no_lf" else "\n")
    frame["xyz_sha256"] = sha256(frame["xyz"].encode()).hexdigest()
    with pytest.raises(ValueError):
        compute.run_conformer_pbe0(p, plan, frame)


@pytest.mark.parametrize(
    "edit",
    [
        {"charge": 1},
        {"charge": False},
        {"multiplicity": 2},
        {"threads": 2},
        {"max_memory_mb": 4096},
        {"method": "B3LYP"},
        {"basis": "STO-3G"},
        {"reference": "UKS"},
        {"medium": "water"},
        {"electrons": 32},
        {"pyscf_version": "2.14.0"},
        {"grid_level": 2},
        {"conv_tol": 1e-7},
        {"max_cycle": 81},
        {"max_seconds": 301},
        {"cube_grid": 49},
        {"bonds": []},
        {"atoms": []},
        {"rank": 1},
        {"command": "rejected"},
    ],
)
def test_worker_rebuilds_strict_input(edit):
    job = json.loads(archived("01-input.json"))
    with pytest.raises(ValueError):
        worker.validate(worker.encode(job | edit))


@pytest.mark.parametrize("key", ["atoms", "bonds", "rdkit_id", "source_digest", "rank", "threads"])
def test_worker_rejects_incomplete_job(key):
    job = json.loads(archived("01-input.json"))
    del job[key]
    with pytest.raises(ValueError):
        worker.validate(worker.encode(job))


@pytest.mark.parametrize("smiles", ["CCCl", "CCS", "FC(F)(F)F", "CCCCCCCC", "FC(F)(F)C(F)(F)C(F)(F)C"])
def test_original_rdkit_screening_keeps_its_wider_scope(smiles):
    p, plan, frame = case()
    s = p["systems"][0]
    s["text"] = smiles
    assert _sample.rdkit_ready(s)
    p["structures"] = [visual.prepare_structure(s)]
    with pytest.raises(ValueError, match="24 个原子"):
        compute.conformer_pbe0_input(p, plan, frame)


def reseal(raw, log):
    """Fault injection. Recompute the two outer hashes to exercise numerical replay."""
    lines = log.splitlines()
    native = b"\n".join(lines[1:-2]) + b"\n"
    raw["scf_log_sha256"] = sha256(native).hexdigest()
    result = worker.encode(raw)
    summary = json.loads(lines[-2])
    lines[-2] = json.dumps({k: raw[k] for k in summary}, sort_keys=True).encode()
    lines[-1] = b"result_sha256=" + sha256(result).hexdigest().encode()
    return {"result.json": result, "output.log": b"\n".join(lines) + b"\n"}


@pytest.mark.parametrize(
    "edit",
    [
        {"energy_eh": -1.0},
        {"energy_eh": 0},
        {"cycles": False},
        {"cycles": 8},
        {"converged": False},
        {"status": "failed"},
        {"input_sha256": "0" * 64},
        {"source_digest": "a" * 64},
        {"rank": 1},
        {"rdkit_id": 0},
        {"position": 2},
        {"trace_ds": 33.0},
        {"trace_ds": True},
        {"scf_history_eh": [-1.0] * 81},
        {"grid_points": 0},
        {"basis_functions": 99},
        {"electrons": 12},
        {"grid_level": 4},
        {"max_cycle": 999},
        {"threads": False},
        {"versions": {"pyscf": "9.99"}},
        {"unknown": 1},
    ],
)
def test_reject_inconsistent_even_with_replaced_digest(edit):
    files = archive()
    bad = reseal(json.loads(files["result.json"]) | edit, files["output.log"])
    with pytest.raises(ValueError):
        compute.verify_conformer_pbe0(*case(), bad)


@pytest.mark.parametrize(
    "old,new",
    [
        (b"method = RKS", b"method = UKS"),
        (b"XC functionals = PBE0", b"XC functionals = B3LYP"),
        (b"SCF conv_tol = 1e-10", b"SCF conv_tol = 1e-5"),
        (b"cycle= 4", b"cycle= 5"),
        (b"cycle= 2 E= -158", b"cycle= 2 E= -159"),
        (b"Extra cycle", b"cycle= 10"),
        (b"converged SCF energy", b"SCF not converged"),
        (b"|g|= 3.61e-07", b"|g|= 0.01"),
        (b"|g|= 0.348", b"|g|= nan"),
        (b"init E=", b"unexpected line\ninit E="),
    ],
)
def test_native_settings_and_convergence_are_checked(old, new):
    files = archive()
    assert old in files["output.log"]
    bad = reseal(json.loads(files["result.json"]), files["output.log"].replace(old, new))
    with pytest.raises(ValueError):
        compute.verify_conformer_pbe0(*case(), bad)


@pytest.mark.parametrize("name", ["result.json", "output.log"])
def test_replay_is_single_source_and_bounded(name):
    files = archive()
    for edit in [archive(2)[name], files[name][:-1], b"x" * (256 * 1024 + 1), None]:
        bad = files | {name: edit}
        if edit is None:
            del bad[name]
        with pytest.raises(ValueError):
            compute.verify_conformer_pbe0(*case(), bad)
    with pytest.raises(ValueError):
        compute.verify_conformer_pbe0(*case(2), files)
    with pytest.raises(ValueError):
        compute.verify_conformer_pbe0(*case(), files | {"extra.out": b"external"})
    p, plan, frame = case()
    for change in ({"position": 2}, {"rdkit_id": 13}):
        with pytest.raises(ValueError):
            compute.verify_conformer_pbe0(p, plan, frame | change, files)
    p["events"][0]["source_digest"] = "0" * 64
    with pytest.raises(ValueError):
        compute.verify_conformer_pbe0(p, plan, frame, files)


def test_nonfinite_and_duplicate_json_do_not_parse():
    files = archive()
    for replacement in (
        b'"energy_eh": NaN,',
        b'"energy_eh": Infinity,',
        b'"energy_eh": -158.1374579413301,' * 2,
    ):
        data = files["result.json"].replace(b'"energy_eh": -158.1374579413301,', replacement)
        assert data != files["result.json"]
        with pytest.raises(ValueError):
            compute.verify_conformer_pbe0(*case(), files | {"result.json": data})


@pytest.mark.parametrize("timeout", [True, 0, 301, -1, 1.0, "5", None])
def test_invalid_budget_never_launches(monkeypatch, timeout):
    monkeypatch.setattr(_process, "executable", no_call)
    with pytest.raises(ValueError):
        compute.run_conformer_pbe0(*case(), timeout=timeout)


def test_cancelled_before_start_and_missing_engine(monkeypatch):
    monkeypatch.delenv("MOLWEAVE_PYSCF_PYTHON", raising=False)
    monkeypatch.setattr(_process, "execute", no_call)
    with pytest.raises(RuntimeError, match="取消"):
        compute.run_conformer_pbe0(*case(), cancelled=lambda: True)
    with pytest.raises(RuntimeError, match="MOLWEAVE_PYSCF_PYTHON"):
        compute.run_conformer_pbe0(*case())
    with pytest.raises(ValueError):
        compute.run_conformer_pbe0(*case(), cancelled="invalid")
    with pytest.raises(RuntimeError, match="取消状态无效"):
        compute.run_conformer_pbe0(*case(), cancelled=lambda: None)


def test_cancel_in_flight_terminates_child_and_cleans_private_workdir(monkeypatch):
    child = []
    popen = subprocess.Popen
    monkeypatch.setattr(_process, "executable", lambda engine: Path(sys.executable))
    monkeypatch.setenv("TEST_PRIVATE_VALUE", "do not inherit")
    monkeypatch.setenv("PYSCF_CONFIG_FILE", "ignore.py")

    def start(command, **kwargs):
        assert not kwargs["shell"]
        assert command[1:4] == ["-I", "-B", "-u"] and Path(command[-1]).name == "_conformer_worker.py"
        assert "TEST_PRIVATE_VALUE" not in kwargs["env"] and "PYSCF_CONFIG_FILE" not in kwargs["env"]
        wd = kwargs["cwd"]
        assert str(wd) == kwargs["env"]["PYSCF_TMPDIR"] == kwargs["env"]["HOME"]
        assert kwargs["env"]["OMP_NUM_THREADS"] == "1"
        assert (wd / "job.json").read_bytes() == archived("01-input.json")
        # A sleeping interpreter exercises real cancellation without requiring PySCF.
        proc = popen([sys.executable, "-I", "-B", "-c", "import time; time.sleep(15)"], **kwargs)
        child.append((proc, wd))
        return proc

    monkeypatch.setattr(subprocess, "Popen", start)
    with pytest.raises(RuntimeError, match="取消"):
        compute.run_conformer_pbe0(*case(), cancelled=lambda: bool(child))
    ((proc, wd),) = child
    assert proc.poll() not in (None, 0) and not wd.exists()


@pytest.mark.parametrize("fault", ["timeout", "cancel", "corrupt", "wrong", "missing", "scf"])
def test_no_late_or_failed_frame_is_returned(monkeypatch, fault):
    from types import SimpleNamespace

    from molweave.compute import _conformer

    touched = []

    def execute(engine, exe, work, deadline, *, cancelled):
        assert engine == "pyscf-conformer" and not cancelled()
        files = archive(2 if fault == "wrong" else 1)
        touched.append(work)
        if fault != "missing":
            (work / "done.json").write_bytes(b"{}" if fault == "corrupt" else files["result.json"])
        if fault == "timeout":
            monkeypatch.setattr(_conformer, "time", SimpleNamespace(monotonic=lambda: deadline + 1))
        return files["output.log"], b"/private/test/path", "SCF 未收敛" if fault == "scf" else ""

    monkeypatch.setattr(_process, "executable", lambda _: Path(sys.executable))
    monkeypatch.setattr(_process, "execute", execute)
    with pytest.raises(RuntimeError) as exc:
        compute.run_conformer_pbe0(*case(), cancelled=lambda: fault == "cancel" and bool(touched))
    assert "private" not in str(exc.value) and touched and not touched[0].exists()


@pytest.mark.skipif(os.getenv("MOLWEAVE_TEST_PYSCF") != "1", reason="需单独授权真实 PySCF 代表构象复算")
def test_live_original_frames_in_selected_order(monkeypatch):
    rows = []
    for i in (1, 2):
        inputs = case(i)
        outputs = compute.run_conformer_pbe0(*inputs)
        assert outputs.keys() == {"output.log", "result.json"}
        with monkeypatch.context() as ctx:
            ctx.setattr(_process, "executable", no_call)
            r = compute.verify_conformer_pbe0(*inputs, outputs)
        assert r["energy_eh"] == pytest.approx(
            json.loads(archive(i)["result.json"])["energy_eh"], abs=1e-7
        )
        rows.append((inputs[2]["rank"], r["energy_eh"]))
    assert [row[0] for row in rows] == [2, 1]
    assert (rows[0][1] - rows[1][1]) * 2625.49964 == pytest.approx(2.0085, abs=0.002)
