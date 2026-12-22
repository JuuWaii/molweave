"""Two fixed-geometry GFN2-xTB points. Default tests use archived tblite 0.8.0 evidence."""

import json
import math
import os
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace

import pytest

from molweave import chemistry, compute, ensemble, visual
from molweave.compute import _alpb, _alpb_worker, _process
from molweave.compute._common import EH_KJ
from molweave.examples import EXAMPLES

ARCHIVE = Path(__file__).parent / "evidence" / "xtb-alpb"
MEDIA = ("gas", "alpb")
LIVE = pytest.mark.skipif(
    os.getenv("MOLWEAVE_TEST_XTB") != "1", reason="须授权独立 tblite 气相与 ALPB 实算"
)


def example(solvent=None, perturb=0.0):
    p = chemistry.xtb_alpb_example()
    if solvent:
        water = next(x for x in EXAMPLES if x["name"] == "水分子")
        p.update(
            name="固定水分子",
            solvent=solvent,
            direction="同一几何 GFN2-xTB ALPB 对照",
            systems=[dict(water["systems"][0], fragments=[])],
        )
    s = p["systems"][0]
    if perturb:
        rows = s["text"].splitlines()
        lithium, x, y, z = rows[-1].split()
        assert lithium == "Li"
        rows[-1] = f"Li {float(x) + perturb * 0.529177210544} {y} {z}"
        s["text"] = "\n".join(rows)
    s["id"] = "s1"
    p.update(version="0.8.0", selected_plan_id="xtb-alpb", structures=[visual.prepare_structure(s)])
    p["plans"] = chemistry.propose_plans(p)
    return p, chemistry.alpb_xtb_plan(p)


def archived(medium, suffix):
    return (ARCHIVE / f"s1-xtb-{medium}{suffix}").read_bytes().replace(b"\r\n", b"\n")


def replay(engine, exe, work, deadline):
    payload = (work / "job.json").read_bytes()
    medium = json.loads(payload)["medium"]
    assert engine == "xtb-alpb" and payload == archived(medium, "-job.json")
    (work / "done.json").write_bytes(archived(medium, "-raw.json"))
    return archived(medium, ".out"), b"", ""


def evidence(out, results):
    def texts(suffix):
        return [(out / f"s1-xtb-{m}{suffix}").read_bytes().decode() for m in MEDIA]

    assert [json.loads(t) for t in texts("-result.json")] == results
    return {
        "results": results,
        "jobs": texts("-job.json"),
        "logs": texts(".out"),
        "raw_outputs": texts("-raw.json"),
    }


@pytest.fixture
def recorded(tmp_path, monkeypatch):
    p, plan = example()
    monkeypatch.setattr(_alpb, "executable", lambda engine: "offline")
    monkeypatch.setattr(_alpb, "execute", replay)
    results = compute.run_xtb_alpb(p, plan, tmp_path)["results"]
    proof = evidence(tmp_path, results)
    monkeypatch.setattr(_alpb, "executable", lambda *_: pytest.fail("离线复核不得探测外部程序"))
    return p, plan, proof


def test_two_inputs_without_execution(monkeypatch, tmp_path):
    p, plan = example()
    before = deepcopy((p, plan))
    monkeypatch.setattr(_alpb, "executable", lambda *_: pytest.fail("导出输入不得探测程序"))
    exported = compute.write_alpb_inputs(p, plan, tmp_path)
    assert before == (p, plan)
    assert list(_alpb_worker.SOLVENTS) == list(chemistry.alpb_solvents())
    assert [item["path"] for item in exported["files"]] == [f"s1-xtb-{m}-job.json" for m in MEDIA]
    for item, m in zip(exported["files"], MEDIA, strict=True):
        data = (tmp_path / item["path"]).read_bytes()
        assert data == archived(m, "-job.json") and sha256(data).hexdigest() == item["sha256"]
        job = json.loads(data)
        assert job["geometry_sha256"] == sha256(p["structures"][0]["xyz"].encode()).hexdigest()
        assert job["source_sha256"] == sha256(p["systems"][0]["text"].encode()).hexdigest()
        assert job["point_count"] == 2 and job["timeout_s"] == 600 and job["threads"] == 1
        assert _alpb_worker.xyz(job) == p["structures"][0]["xyz"]
    with pytest.raises(ValueError):
        compute.run_xtb_alpb(p, plan, tmp_path)
    with pytest.raises(ValueError):
        compute.run_calculation(p, plan, tmp_path, engine="xtb", inputs=[])
    with pytest.raises(ValueError):
        compute.write_xtb_inputs(p, plan, tmp_path)


def test_archived_pair_replay_and_comparison(recorded, tmp_path):
    p, plan, proof = recorded
    compute.verify_xtb_alpb(p, plan, **proof)
    results = proof["results"]
    gas, alpb = results
    assert "solvent" not in gas and "convention" not in gas
    assert alpb["solvent"] == "acetonitrile" and alpb["convention"] == "gsolv"
    assert gas["xyz"] == alpb["xyz"] == p["structures"][0]["xyz"]
    assert gas["versions"] == alpb["versions"]
    for i, r in enumerate(results):
        assert r["status"] == "success" and r["medium"] == MEDIA[i]
        assert r["scf_steps"] == len(r["scf_history_eh"]) == 12
        assert abs(math.fsum(r["atomic_charges_e"]) - 1) < 1e-9
        assert r["max_force_eh_bohr"] == max(math.hypot(*v) for v in r["force_vectors_au"])
        assert r["force_vectors_au"] == [[-x for x in g] for g in r["gradient_eh_bohr"]]
        raw = json.loads(proof["raw_outputs"][i])
        assert raw["settings"]["interaction"] == (
            ["alpb-solvation", "acetonitrile", "gsolv"] if i else []
        )
        assert raw["settings"]["geometry_sha256"] == r["geometry_sha256"]
        for key, data in (("input", "jobs"), ("output", "logs"), ("raw", "raw_outputs")):
            assert r[key + "_sha256"] == sha256(proof[data][i].encode()).hexdigest()
    folder = tmp_path / "comparison"
    folder.mkdir()
    [row] = ensemble.compare_alpb(p, plan, folder, results=results)["results"]
    assert row["complete"] is True
    assert row["delta_eh"] == alpb["energy_eh"] - gas["energy_eh"]
    assert row["delta_kj_mol"] == pytest.approx(-198.8283536, abs=1e-6)


@pytest.mark.parametrize("field", ["jobs", "logs", "raw_outputs", "results"])
def test_missing_swapped_or_duplicated_point_rejected(recorded, field):
    p, plan, proof = recorded
    for seq in (proof[field][::-1], proof[field][:1], proof[field][:1] * 2, None):
        with pytest.raises(ValueError):
            compute.verify_xtb_alpb(p, plan, **{**proof, field: seq})


def test_crlf_native_log_is_verified_byte_for_byte(recorded):
    p, plan, proof = recorded
    proof["logs"] = [s.replace("\n", "\r\n") for s in proof["logs"]]
    for row, log in zip(proof["results"], proof["logs"], strict=True):
        row["output_sha256"] = sha256(log.encode()).hexdigest()
    compute.verify_xtb_alpb(p, plan, **proof)
    proof["logs"][0] = proof["logs"][0].replace("\r\n", "\n")
    with pytest.raises(ValueError):
        compute.verify_xtb_alpb(p, plan, **proof)


def test_archive_tampering(recorded):
    p, plan, proof = recorded
    for fault in (
        "source",
        "input",
        "version",
        "medium",
        "xyz",
        "charge",
        "force",
        "energy",
        "log",
        "raw",
        "budget",
        "flag",
        "units",
        "steps",
        "injected",
    ):
        changed = deepcopy(proof)
        row = changed["results"][1]
        source = deepcopy(p)
        if fault == "source":
            s = source["systems"][0]
            s["text"] += "\n"
            source["structures"] = [visual.prepare_structure(s)]
        elif fault == "input":
            changed["jobs"][1] = changed["jobs"][1].replace("gsolv", "reference")
            row["input_sha256"] = sha256(changed["jobs"][1].encode()).hexdigest()
        elif fault == "version":
            row["versions"]["tblite"] = "0.9"
        elif fault == "medium":
            row["medium"] = "gas"
        elif fault == "xyz":
            row["xyz"] += "\n"
        elif fault == "charge":
            row["atomic_charges_e"][0] += 0.01
        elif fault == "force":
            row["force_vectors_au"][1][0] += 0.01
        elif fault == "energy":
            row["energy_eh"] = changed["results"][0]["energy_eh"]
        elif fault == "log":
            changed["logs"][1] = changed["logs"][1].replace("0.005", "1.234") + "partial\n"
            row["output_sha256"] = sha256(changed["logs"][1].encode()).hexdigest()
        elif fault == "raw":
            changed["raw_outputs"][1] = changed["raw_outputs"][1].replace("acetonitrile", "water")
            row["raw_sha256"] = sha256(changed["raw_outputs"][1].encode()).hexdigest()
        elif fault == "budget":
            changed["results"][0]["timeout_s"] = 601
        elif fault == "flag":
            row["converged"] = 1
        elif fault == "units":
            row["force_unit"] = "eV/Å"
        elif fault == "steps":
            row["scf_steps"] = 251
        else:
            row["delta_kj_mol"] = 0
        with pytest.raises(ValueError):
            compute.verify_xtb_alpb(source, plan, **changed)


@pytest.mark.parametrize(
    "invalid", ["", None, "water;command", "water,ethanol", "../water", "x.toml", "乙腈 + 水", "water"]
)
def test_wrong_project_or_solvent_never_launches(invalid, monkeypatch, tmp_path):
    p, plan = example()
    monkeypatch.setattr(_alpb, "executable", lambda *_: pytest.fail("参数应在运行前被拒绝"))
    for source, candidate in ((dict(p, solvent=invalid), plan), (p, dict(plan, solvent=invalid))):
        with pytest.raises(ValueError):
            compute.run_xtb_alpb(source, candidate, tmp_path)
    assert not list(tmp_path.iterdir())


def test_invalid_geometry_electronic_state_or_budget(monkeypatch, tmp_path):
    p, plan = example()
    monkeypatch.setattr(_alpb, "executable", lambda *_: pytest.fail("不应启动"))
    for timeout in (0, True, 601, 1.5, None):
        with pytest.raises(ValueError):
            compute.run_xtb_alpb(p, plan, tmp_path, timeout=timeout)
    for mismatch in (
        "atoms",
        "multiplicity",
        "charge",
        "cell",
        "periodic",
        "xyz",
        "pbc",
        "selection",
        "solvent_model",
        "convention",
    ):
        src, candidate = deepcopy((p, plan))
        st = src["structures"][0]
        if mismatch == "atoms":
            st["atoms"][1]["x"] += 0.4
        elif mismatch == "xyz":
            st["xyz"] += "\n"
        elif mismatch == "selection":
            src["selected_plan_id"] = "xtb-gfn2"
        elif mismatch in ("solvent_model", "convention"):
            candidate[mismatch] = "gbsa"
        else:
            st[mismatch] = {
                "multiplicity": 3,
                "charge": 2,
                "cell": [1, 2, 3],
                "periodic": True,
                "pbc": [True] * 3,
            }[mismatch]
        with pytest.raises(ValueError):
            compute.run_xtb_alpb(src, candidate, tmp_path)
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize(
    "fault",
    [
        "missing",
        "gas",
        "crash",
        "timeout",
        "log",
        "truncated",
        "reused",
        "charges",
        "gradient",
        "occupations",
        "version",
        "scc",
        "settings",
        "failure",
    ],
)
def test_no_partial_comparison(fault, tmp_path, monkeypatch):
    p, plan = example()
    now = 0
    folders = []

    def child(engine, exe, work, deadline):
        nonlocal now
        assert deadline == 600 and work not in folders and not any(path.exists() for path in folders)
        folders.append(work)
        if fault == "gas":
            raise RuntimeError
        log, diag, error = replay(engine, exe, work, deadline)
        if len(folders) == 1:
            return log, diag, error
        path = work / "done.json"
        if fault == "crash":
            raise OSError
        if fault == "timeout":
            now = 601
        elif fault == "log":
            log = log.split(b"GFN2-xTB energy")[0]
        elif fault == "truncated":
            path.write_bytes(b"{")
        elif fault == "reused":
            path.write_bytes(archived("gas", "-raw.json"))
            log = archived("gas", ".out")
        elif fault == "failure":
            error = "本次未收敛"
        else:
            raw = json.loads(path.read_bytes())
            if fault == "gradient":
                raw["gradient_eh_bohr"].pop()
            elif fault == "charges":
                raw["atomic_charges_e"][0] += 1
            elif fault == "occupations":
                raw["orbital_occupations_e"][0] = 3
            elif fault == "version":
                raw["versions"]["tblite"] = "0.7.0"
            elif fault == "scc":
                raw["converged"] = False
            elif fault == "settings":
                raw["settings"]["interaction"] = []
            # Even a rewritten raw output and matching digest cannot excuse invalid observables.
            raw_bytes = (json.dumps(raw, indent=2) + "\n").encode()
            path.write_bytes(raw_bytes)
            log = (
                log.rsplit(b"raw_sha256=", 1)[0]
                + b"raw_sha256="
                + sha256(raw_bytes).hexdigest().encode()
                + b"\n"
            )
        return log, diag, error

    monkeypatch.setattr(_alpb, "time", SimpleNamespace(monotonic=lambda: now))
    monkeypatch.setattr(_alpb, "executable", lambda _: None if fault == "missing" else "offline")
    monkeypatch.setattr(_alpb, "execute", child)
    data = compute.run_xtb_alpb(p, plan, tmp_path)
    gas, alpb = data["results"]
    assert len(folders) == {"missing": 0, "gas": 1}.get(fault, 2)
    assert (gas["status"] == "success") == (len(folders) == 2)
    assert data["warnings"] and alpb["status"] == "failed" and not alpb["converged"]
    assert not any(
        k in alpb for k in ("energy_eh", "force_vectors_au", "atomic_charges_e", "raw_sha256")
    )
    assert not (tmp_path / "s1-xtb-alpb-raw.json").exists()
    assert not any(path.exists() for path in folders)
    folder = tmp_path / "comparison"
    folder.mkdir()
    result = ensemble.compare_alpb(p, plan, folder, results=data["results"])
    [row] = result["results"]
    assert not row["complete"] and row["delta_kj_mol"] is row["delta_eh"] is None
    assert not list(folder.glob("*.png")) and not list(folder.glob("*.svg"))


def test_worker_uses_fixed_invocation_and_one_thread(tmp_path):
    assert _process._WORKERS["xtb-alpb"] == "_alpb_worker.py"
    env = _process._environment(tmp_path, "xtb-alpb")
    assert all(
        env[name] == "1"
        for name in ("OMP_THREAD_LIMIT", "OMP_NUM_THREADS", "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS")
    )
    job = json.loads(archived("alpb", "-job.json"))
    for changes in (
        {"solvent": "foo.toml", "pair_solvent": "foo.toml"},
        {"medium": "gas"},
        {"convention": "reference"},
        {"accuracy": 1},
        {"max_iter": 251},
        {"uhf": 1},
        {"point_count": 3},
        {"threads": True},
        {"timeout_s": 601},
    ):
        with pytest.raises(ValueError):
            _alpb_worker.validate(job | changes)


@LIVE
@pytest.mark.parametrize(
    ("solvent", "delta"),
    [
        ("water", -37.97357),
        ("acetonitrile", -20.26082),
        ("methanol", -22.24091),
        ("ethanol", -22.03803),
        ("acetone", -23.55955),
        ("dmso", -33.99602),
        ("thf", -28.27589),
        ("toluene", -6.60095),
    ],
)
def test_real_water_all_media(solvent, delta, tmp_path):
    p, plan = example(solvent)
    data = compute.run_xtb_alpb(p, plan, tmp_path)
    assert not data["warnings"]
    gas, alpb = data["results"]
    assert alpb["solvent"] == solvent
    assert gas["energy_eh"] == pytest.approx(-5.07036116449, abs=1e-6)
    assert (alpb["energy_eh"] - gas["energy_eh"]) * EH_KJ == pytest.approx(delta, abs=0.005)
    compute.verify_xtb_alpb(p, plan, **evidence(tmp_path, data["results"]))


@LIVE
def test_real_diglyme_pair_and_energy_derivatives(tmp_path):
    def run(step):
        p, plan = example(perturb=step)
        folder = tmp_path / str(step)
        folder.mkdir()
        data = compute.run_xtb_alpb(p, plan, folder)
        assert not data["warnings"] and len(data["files"]) == 8
        for item in data["files"]:
            assert item["sha256"] == sha256((folder / item["path"]).read_bytes()).hexdigest()
        results = data["results"]
        compute.verify_xtb_alpb(p, plan, **evidence(folder, results))
        return results

    h = 0.001  # bohr
    center, minus, plus = run(0), run(-h), run(h)
    assert (center[1]["energy_eh"] - center[0]["energy_eh"]) * EH_KJ == pytest.approx(
        -198.82835, abs=0.005
    )
    for r, low, high in zip(center, minus, plus, strict=True):
        assert r["charge"] == 1 and abs(math.fsum(r["atomic_charges_e"]) - 1) < 1e-7
        force = (low["energy_eh"] - high["energy_eh"]) / (2 * h)
        assert r["force_vectors_au"][23][0] == pytest.approx(force, abs=5e-6)
