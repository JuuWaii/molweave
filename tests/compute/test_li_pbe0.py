"""Offline checks of the dedicated gas-phase Li/O solver. Only the last test starts PySCF."""

import json
import os
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace

import pytest

from molweave import chemistry, compute, visual
from molweave.compute import _run, _worker
from molweave.examples import EXAMPLES

EVIDENCE = Path(__file__).parent / "evidence"
SOURCE = "4\nsynthetic\nO 0 0 0\nH 0.757 0.586 0\nH -0.757 0.586 0\nLi 0 -1.95 0\n"
ID = "li-pbe0-svp"


def case(text=SOURCE):
    if text is None:
        p = deepcopy(next(x for x in EXAMPLES if x["name"] == "二甘醇二甲醚与锂离子"))
    else:
        system = {
            "name": "水合锂",
            "text": text,
            "role": "complex",
            "charge": 1,
            "multiplicity": 1,
            "format": "xyz",
        }
        p = {
            "name": "水合锂",
            "direction": "气相分子电子结构与偶极矩",
            "solvent": "",
            "systems": [system],
        }
    (system,) = p["systems"]
    system["id"] = "s1"
    system.setdefault("fragments", [])
    p.update(selected_plan_id=ID, structures=[visual.prepare_structure(system)])
    plan = chemistry.li_pbe0_plan(p)
    p["plans"] = chemistry.propose_plans(p) + [deepcopy(plan)]
    return p, plan


def archived(suffix):
    return (EVIDENCE / ID / ("s1-pyscf" + suffix)).read_bytes().replace(b"\r\n", b"\n")


def evidence():
    return {"job": archived("-job.json"), "raw": archived("-raw.json"), "log": archived(".out")}


def no_engine(*args, **kwargs):
    pytest.fail("Offline checks must not probe or launch any engine")


def test_real_archive_no_engine(monkeypatch):
    monkeypatch.setattr(_run, "executable", no_engine)
    p, plan = case()
    before = deepcopy((p, plan))
    data = evidence()
    assert compute.li_pbe0_input(p, plan) == data["job"]
    r = compute.verify_li_pbe0(p, plan, **data)
    assert r == json.loads(archived("-result.json"))
    assert (p, plan) == before
    assert r["status"] == "success" and r["system_id"] == "s1"
    assert r["atom_count"] == 4 and r["charge"] == r["multiplicity"] == 1
    assert r["grid_level"] == 3 and r["grid_points"] == 47424
    assert r["scf_steps"] == len(r["scf_history_eh"]) == 7
    assert r["electron_integral"] == pytest.approx(12, abs=1e-10)
    (step,) = r["steps"]
    assert step["reference"] == "RKS" and step["electrons"] == 12 and step["basis_functions"] == 33
    assert step["active"] == [1, 2, 3, 4] and step["ghost_basis"] is False
    assert [v["unit"] for v in r["values"]] == ["Eh"] * 3
    assert not any(name.startswith(("interaction", "bsse", "free_energy")) for name in r)
    for key, name in (("job", "input"), ("raw", "raw"), ("log", "output")):
        assert r[name + "_sha256"] == sha256(data[key]).hexdigest()


def test_builtin_and_transferred_relaxed_cluster(monkeypatch):
    monkeypatch.setattr(_run, "executable", no_engine)
    p, plan = case(None)
    job = json.loads(compute.li_pbe0_input(p, plan))
    assert len(job["atoms"]) == 24 and _worker.li_counts(job["atoms"]) == (76, 205)
    assert job["plan_id"] == ID and job["medium"] == "gas" and job["fragments"] == []
    assert job["source_sha256"] == sha256(p["systems"][0]["text"].encode()).hexdigest()

    # Copy only the final coordinates of an archived converged Li(H2O)4+ relaxation.
    folder = EVIDENCE / "xtb-relax"
    els = json.loads((folder / "s1-xtb-relax-job.json").read_bytes())["elements"]
    last, end = (
        json.loads(row) for row in (folder / "s1-xtb-relax.out").read_bytes().splitlines()[-2:]
    )
    assert end["reason"] == "converged" and last["step"] == end["steps"]
    sites = [[el, pos] for el, pos in zip(els, last["positions_angstrom"], strict=True)]
    xyz = [str(len(sites)), "relaxed", *(e + " " + " ".join(map(str, pos)) for e, pos in sites)]
    actual = json.loads(compute.li_pbe0_input(*case("\n".join(xyz) + "\n")))
    assert actual["atoms"] == sites and _worker.li_counts(sites) == (42, 105)
    assert not {"energy_eh", "results", "run_id", "authorization"} & actual.keys()


@pytest.mark.parametrize(
    "edit",
    [
        {"engines": ["pyscf", "gaussian"]},
        {"system_ids": ["s2"]},
        {"task": "optimize"},
        {"method": "HF"},
        {"basis": "def2-TZVP"},
        {"solvent_model": "PCM"},
        {"grid_level": 4},
        {"fragments": [[1, 2, 3], [4]]},
        {"ready": 1},
    ],
)
def test_cannot_change_plan_even_if_saved_copy_matches(edit, monkeypatch, tmp_path):
    monkeypatch.setattr(_run, "executable", no_engine)
    p, plan = case()
    plan.update(edit)
    p["plans"] = [deepcopy(plan)]
    with pytest.raises(ValueError):
        compute.run_calculation(p, plan, tmp_path, engine="pyscf", inputs=[])
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("legacy", ["hf-sto3g", "pbe0-svp", "mp2-cp", "xtb-gfn2"])
def test_legacy_plan_ids_do_not_allow_lithium(legacy, monkeypatch, tmp_path):
    monkeypatch.setattr(_run, "executable", no_engine)
    p, plan = case()
    p["selected_plan_id"] = plan["id"] = legacy
    with pytest.raises(ValueError):
        compute.run_calculation(p, plan, tmp_path, engine="pyscf", inputs=[])


@pytest.mark.parametrize(
    "opts",
    [
        {"engine": "gaussian"},
        {"engine": "xtb"},
        {"inputs": [Path("input.gjf")]},
        {"timeout": True},
        {"timeout": 0},
        {"timeout": 301},
    ],
)
def test_run_rejects_foreign_settings(opts, monkeypatch, tmp_path):
    monkeypatch.setattr(_run, "executable", no_engine)
    with pytest.raises(ValueError):
        compute.run_calculation(*case(), tmp_path, **({"engine": "pyscf", "inputs": []} | opts))
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize(
    "target,edit",
    [
        ("project", {"plans": []}),
        ("project", {"selected_plan_id": "xtb-gfn2"}),
        ("project", {"cell": [1, 1, 1]}),
        ("project", {"solvent": "water"}),
        ("systems", {"format": "pdb"}),
        ("systems", {"text": SOURCE.replace("1.95", "1.97")}),
        ("systems", {"charge": True}),
        ("systems", {"multiplicity": None}),
        ("structures", {"charge": 0}),
        ("structures", {"fragments": [[1, 2, 3], [4]]}),
        ("structures", {"role": "bulk"}),
        ("structures", {"pbc": [False, False, 0]}),
        ("structures", {"solvent_model": "SMD"}),
        ("structures", {"source": "other"}),
        ("structures", {"periodic": True}),
        ("structures", {"xyz": SOURCE}),
    ],
)
def test_compute_rechecks_project_independently(monkeypatch, target, edit):
    p, plan = case()
    monkeypatch.setattr(chemistry, "li_pbe0_plan", lambda _: plan)
    (p if target == "project" else p[target][0]).update(edit)
    with pytest.raises(ValueError):
        compute.li_pbe0_input(p, plan)


@pytest.mark.parametrize(
    "edit",
    [
        {"charge": True},
        {"multiplicity": 1.0},
        {"medium": "water"},
        {"fragments": [[1, 2, 3], [4]]},
        {"method": "HF"},
        {"reference": "UKS"},
        {"basis": "STO-3G"},
        {"plan_id": "pbe0-svp"},
        {"density_fitting": 0},
        {"unit": "Bohr"},
        {"max_cycle": 81},
        {"conv_tol": 1e-8},
        {"grid_level": 4},
        {"threads": 2},
        {"max_memory_mb": 1024},
        {"geometry_sha256": "0" * 64},
        {"source_sha256": "invalid"},
        {"extra": "untrusted"},
    ],
)
def test_worker_rejects_noncanonical_parameters(edit):
    job = json.loads(archived("-job.json"))
    with pytest.raises(ValueError):
        _worker.validate_li(job | edit)


def test_worker_requires_explicit_plan_for_lithium():
    job = json.loads(archived("-job.json"))
    assert _worker._lithium_job(job)
    del job["plan_id"]
    for symbol in ("Li", "li", "Li1"):
        job["atoms"][-1][0] = symbol
        with pytest.raises(ValueError, match="UNSUPPORTED_LEGACY_ELEMENT"):
            _worker._lithium_job(job)
    for plan in ("hf-sto3g", "pbe0-svp"):
        for system in ("water", "dimer"):
            legacy = (EVIDENCE / plan / system / "s1-pyscf-job.json").read_bytes()
            assert not _worker._lithium_job(json.loads(legacy))


@pytest.mark.parametrize(
    "change",
    [
        "no_li",
        "no_o",
        "two_li",
        "wrong_element",
        "odd",
        "too_many",
        "electron_limit",
        "bare_o",
        "li_close",
        "li_far",
        "collision",
        "disconnected",
        "nan",
        "bool",
    ],
)
def test_worker_geometry_even_with_new_digest(change):
    job = json.loads(archived("-job.json"))
    a = job["atoms"]
    if change == "no_li":
        a.pop()
    elif change == "no_o":
        a[0][0] = "C"
    elif change == "two_li":
        a.extend([["Li", [0, 0, 2]], ["H", [0, 0, -2]]])
    elif change == "wrong_element":
        a[1][0] = "F"
    elif change == "odd":
        del a[1]
    elif change == "too_many":
        a.extend([["H", [i, 0, 0]] for i in range(22)])
    elif change == "electron_limit":
        a.extend([["C", [i * 1.5, 0, 0]] for i in range(1, 13)])
    elif change == "bare_o":
        del a[1:3]
    elif change == "li_close":
        a[3][1][1] = -1.49
    elif change == "li_far":
        a[3][1][1] = -3.01
    elif change == "collision":
        a[1][1] = a[2][1]
    elif change == "disconnected":
        a.append(["C", [6, 0, 0]])
    else:
        a[0][1][0] = float("nan") if change == "nan" else False
    lines = [str(len(a)), "MolWeave Angstrom", *(e + " " + " ".join(map(str, pos)) for e, pos in a)]
    job["geometry_sha256"] = sha256(("\n".join(lines) + "\n").encode()).hexdigest()
    with pytest.raises(ValueError):
        _worker.validate_li(job)


def reseal(data, raw):
    data["raw"] = (json.dumps(raw, indent=2) + "\n").encode()
    digest = sha256(data["raw"]).hexdigest().encode()
    data["log"] = data["log"].rsplit(b"raw_sha256=", 1)[0] + b"raw_sha256=" + digest + b"\n"


@pytest.mark.parametrize(
    "target,edit",
    [
        ("raw", {"versions": []}),
        ("raw", {"charge": True}),
        ("raw", {"grid_level": 4}),
        ("raw", {"threads": 2}),
        ("raw", {"max_cycle": 81}),
        ("raw", {"density_fitting": True}),
        ("raw", {"geometry_sha256": "0" * 64}),
        ("raw", {"electron_integral": 12.01}),
        ("raw", {"scf_steps": 6}),
        ("raw", {"grid_points": 0}),
        ("raw", {"scf_history_eh": []}),
        ("raw", {"xc": "B3LYP"}),
        ("raw", {"interaction_kj_mol": -1.0}),
        ("raw", {"scf_log_sha256": "1" * 64}),
        ("step", {"converged": False}),
        ("step", {"reference": "UKS"}),
        ("step", {"active": [1, 3, 2, 4]}),
        ("step", {"electrons": 10}),
        ("step", {"basis_functions": 32}),
        ("step", {"ghost_basis": True}),
        ("step", {"energy_eh": -84.0}),
        ("step", {"homo_eh": -0.51}),
        ("step", {"lumo_eh": float("nan")}),
        ("homo", {"orbital": 7}),
        ("homo", {"shape": [50, 49, 49]}),
        ("homo", {"sha256": "no"}),
    ],
)
def test_replay_checks_raw_even_if_footer_is_replaced(target, edit):
    data = evidence()
    raw = json.loads(data["raw"])
    step = raw["steps"][0]
    original = json.dumps(step).encode()
    {"raw": raw, "step": step, "homo": raw["cube_fields"]["homo"]}[target].update(edit)
    data["log"] = data["log"].replace(original, json.dumps(step).encode())
    reseal(data, raw)
    with pytest.raises(ValueError):
        compute.verify_li_pbe0(*case(), **data)


@pytest.mark.parametrize(
    "old,new",
    [
        (b"cycle= 2", b"cycle= 3"),
        (b"-83.5429796829368", b"-84.5"),
        (b"SCF conv_tol = 1e-10", b"SCF conv_tol = 1e-8"),
        (b"method = RKS", b"method = UKS"),
        (b"converged SCF", b"unconverged SCF"),
        (b"Extra cycle", b"Early exit"),
        (b"-2.66e-11", b"-2.66e-05"),
        (b"9.58e-07", b"9.58e-02"),
        (b"XC functionals = PBE0", b"XC functionals = B3LYP"),
    ],
)
def test_replay_checks_native_scf_even_with_refreshed_digests(old, new):
    data = evidence()
    raw = json.loads(data["raw"])
    assert old in data["log"]
    parts = data["log"].replace(old, new).split(b"\n")
    raw["scf_log_sha256"] = sha256(b"\n".join(parts[3:-3]) + b"\n").hexdigest()
    data["log"] = b"\n".join(parts)
    reseal(data, raw)
    with pytest.raises(ValueError):
        compute.verify_li_pbe0(*case(), **data)


def test_replay_mixed_inputs_and_truncation():
    p, plan = case(SOURCE.replace("1.95", "1.97"))
    data = evidence()
    with pytest.raises(ValueError):
        compute.verify_li_pbe0(p, plan, **data)
    with pytest.raises(ValueError):
        compute.verify_li_pbe0(p, plan, **(data | {"job": compute.li_pbe0_input(p, plan)}))
    for key, content in data.items():
        with pytest.raises(ValueError):
            compute.verify_li_pbe0(*case(), **(data | {key: content[:-1]}))


@pytest.mark.parametrize(
    "fault", ["timeout", "late", "failed", "incomplete", "corrupt", "missing", "unavailable"]
)
def test_failed_runs_have_no_values_and_unavailable_cube_is_optional(monkeypatch, tmp_path, fault):
    data = evidence()

    def replay(engine, exe, work, deadline):
        assert engine == "pyscf" and (work / "job.json").read_bytes() == data["job"]
        if fault in ("timeout", "late", "failed", "unavailable"):
            reseal(data, json.loads(data["raw"]) | {"cube_fields": {}})
        if fault == "late":
            monkeypatch.setattr(_run, "time", SimpleNamespace(monotonic=lambda: deadline + 1))
        if fault == "corrupt":
            (work / "density.cube").write_bytes(b"foreign grid")
        (work / "done.json").write_bytes(b"{" if fault == "incomplete" else data["raw"])
        return data["log"], b"diagnostic", {"failed": "SCF 未收敛", "timeout": "超时"}.get(fault, "")

    monkeypatch.setattr(_run, "executable", lambda engine: None)
    monkeypatch.setattr(_run, "execute", replay)
    p, plan = case()
    info = compute.run_calculation(p, plan, tmp_path, engine="pyscf", inputs=[])
    (r,) = info["results"]
    assert info["warnings"] and (tmp_path / "s1-pyscf-stderr.txt").read_bytes() == b"diagnostic"
    assert not list(tmp_path.glob("*.cube"))
    if fault == "unavailable":
        assert r["status"] == "success" and not r["cube_fields"]
        assert compute.verify_li_pbe0(p, plan, **data) == r
    else:
        assert r["status"] == "failed" and not r["values"] and "energy_eh" not in r and "steps" not in r
        assert not (tmp_path / "s1-pyscf-raw.json").exists()
        if fault == "late":
            assert "超过总时限" in r["summary"]


@pytest.mark.skipif(os.getenv("MOLWEAVE_TEST_PYSCF") != "1", reason="需单独授权运行 PySCF")
def test_live_water_lithium(tmp_path):
    p, plan = case()
    info = compute.run_calculation(p, plan, tmp_path, engine="pyscf", inputs=[])
    (r,) = info["results"]
    assert not info["warnings"] and r["status"] == "success" and len(info["files"]) == 6

    def read(suffix):
        return (tmp_path / ("s1-pyscf" + suffix)).read_bytes()

    replay = compute.verify_li_pbe0(
        p, plan, job=read("-job.json"), raw=read("-raw.json"), log=read(".out")
    )
    assert r == replay == json.loads(read("-result.json"))
    assert r["steps"][0]["reference"] == "RKS"
    assert [v["value"] for v in r["values"]] == pytest.approx(
        [-83.6004764148653, -0.5667210680497927, -0.2028967640761845], abs=1e-7
    )
    for field in ("density", "homo"):
        cube = read("-" + field + ".cube")
        assert sha256(cube).hexdigest() == r["cube_fields"][field]["sha256"]
        assert sum(len(line.split()) for line in cube.splitlines()[10:]) == 49**3
