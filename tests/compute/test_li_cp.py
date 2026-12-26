"""Li⁺ and a single neutral ligand group. Actual archived SCFs and opt-in recomputation."""

import json
import math
import os
from copy import deepcopy
from hashlib import sha256
from pathlib import Path

import numpy as np
import pytest

from molweave import chemistry, compute, visual
from molweave.compute import _difference as audit
from molweave.compute import _run, _water, _worker
from molweave.examples import EXAMPLES

ID = "li-cp-pbe0-svp"
ARCHIVE = Path(__file__).parent / "evidence" / ID
JOB = "s1-pyscf-job.json"
CUBE = "s1-pyscf-difference.cube"
RAW = "s1-pyscf-difference.json"
LOG = "s1-pyscf.out"
RESULT = "s1-pyscf-result.json"
AQUA = "4\nsynthetic\nO 0 0 0\nLi 0 -1.95 0\nH 0.757 0.586 0\nH -0.757 0.586 0\n"
WATERS = (
    "7\nsynthetic\nLi 0 0 0\nO 1.95 0 0\nO -1.95 0 0\n"
    "H 2.536 0.757 0\nH -2.536 0 0.757\nH -2.536 0 -0.757\nH 2.536 -0.757 0\n"
)


def case(text=AQUA):
    p = deepcopy(next(x for x in EXAMPLES if x["name"] == "二甘醇二甲醚与锂离子"))
    (s,) = p["systems"]
    s.update(id="s1", fragments=[])
    if text is not None:
        p["name"] = s["name"] = "锂离子与含氧配体"
        s["text"] = text
    p["direction"] = "气相固定几何相互作用能、BSSE 与差分电子密度"
    p.update(selected_plan_id=ID, structures=[visual.prepare_structure(s)])
    plan = chemistry.li_cp_plan(p)
    p["plans"] = [plan]
    return p, plan


def archive(name):
    return (ARCHIVE / name).read_bytes().replace(b"\r\n", b"\n")


def no_engine(*args, **kwargs):
    pytest.fail("Preview, replay and invalid input must not probe an engine")


@pytest.mark.parametrize(
    "text,li,ne,nao", [(AQUA, 2, 12, 33), (WATERS, 1, 22, 57), (None, 24, 76, 205)]
)
def test_preview_preserves_order_and_keeps_ligands_together(monkeypatch, text, li, ne, nao):
    monkeypatch.setattr(_run, "executable", no_engine)
    project, plan = case(text)
    before = deepcopy((project, plan))
    payload = compute.li_cp_input(project, plan)
    job = json.loads(payload)
    _worker.validate_li_cp(job)
    assert (project, plan) == before
    assert not project["structures"][0]["fragments"]
    assert job["source_sha256"] == sha256(project["systems"][0]["text"].encode()).hexdigest()
    assert job["geometry_sha256"] == sha256(project["structures"][0]["xyz"].encode()).hexdigest()
    assert job["timeout"] == 600 and job["grid_level"] == 3 and job["max_cycle"] == 80
    rest = [i for i in range(1, len(job["atoms"]) + 1) if i != li]
    assert job["fragments"] == [[li], rest]
    assert (
        job["cp_fragments"]
        == plan["cp_fragments"]
        == [
            {"label": "Li⁺", "charge": 1, "multiplicity": 1, "atoms": [li], "electrons": 2},
            {"label": "其余全部", "charge": 0, "multiplicity": 1, "atoms": rest, "electrons": ne - 2},
        ]
    )
    assert [_water.state(job, active, ghost) for _, active, ghost in _water.steps(job)] == [
        (1, ne, nao),
        (1, 2, 9),
        (1, 2, nao),
        (0, ne - 2, nao - 9),
        (0, ne - 2, nao),
    ]
    with pytest.raises(ValueError):
        compute.li_pbe0_input(project, plan)
    with pytest.raises(ValueError):
        _worker.validate_li(job)
    with pytest.raises(ValueError):
        _water.validate_job(job)


def test_archived_energies_states_and_full_basis_field(monkeypatch):
    monkeypatch.setattr(_run, "executable", no_engine)
    payload = compute.li_cp_input(*case())
    assert payload == archive(JOB)
    job = json.loads(payload)
    evidence = json.loads(archive(RAW))
    r = json.loads(archive(RESULT))
    assert evidence["schema"] == "molweave.li-cp-density.v1"
    assert r["input_sha256"] == evidence["input_sha256"] == sha256(payload).hexdigest()
    assert r["output_sha256"] == sha256(archive(LOG)).hexdigest()
    digest = sha256(archive(RAW)).hexdigest()
    assert r["density_difference"] == dict(evidence["grid"], evidence_sha256=digest)
    derived = _run._open_result("s1", job, evidence["calculation"])
    assert derived.items() <= r.items()
    assert r["cp_fragments"] == job["cp_fragments"]
    assert [s["charge"] for s in r["steps"]] == [1, 1, 1, 0, 0]
    assert [s["electrons"] for s in r["steps"]] == [12, 2, 2, 10, 10]
    assert [s["basis_functions"] for s in r["steps"]] == [33, 9, 33, 24, 33]
    assert [s["label"] for s in r["steps"]] == [
        "system",
        "fragment_1",
        "ghost_1",
        "fragment_2",
        "ghost_2",
    ]
    assert all(s["converged"] and s["multiplicity"] == 1 for s in r["steps"])
    energies = [s["energy_eh"] for s in r["steps"]]
    # Separate PySCF 2.15.0 RKS calculations at the same coordinates and settings.
    assert energies == pytest.approx(
        [
            -83.60047641486534,
            -7.258238597820955,
            -7.258317685694294,
            -76.27625438820904,
            -76.28273017742055,
        ],
        abs=1e-10,
    )
    ab, a, ag, b, bg = energies
    factor = r["eh_to_kj_mol"]
    assert factor == 2625.499639479163
    raw = math.fsum([ab, -a, -b]) * factor
    cp = math.fsum([ab, -ag, -bg]) * factor
    assert r["interaction_kj_mol"] == raw
    assert r["interaction_cp_kj_mol"] == cp
    assert r["bsse_kj_mol"] == cp - raw
    assert not any("片段均按中性" in note or "水簇" in note for note in r["warnings"])
    audit._transcript(job, evidence, archive(LOG), digest)
    delta = audit._matrix(job, evidence)
    assert (
        np.max(
            abs(
                audit._overlap(job, evidence["shells"])
                - audit._unpack(evidence["matrices"][0]["overlap"], 33)
            )
        )
        < 1e-12
    )
    assert all(abs(m["trace_residual"]) < 1e-10 for m in evidence["matrices"])
    assert abs(evidence["grid"]["trace_delta"]) < 1e-10
    field = audit._reconstruct(job, evidence["shells"], delta)
    assert field.shape == (65,) * 3
    assert [field.min(), field.max(), field[32, 32, 32]] == pytest.approx(
        [-0.22813247809043516, 0.034559944181908164, 0.011657439082393518], abs=1e-12
    )
    header = _water.header(job, sha256(payload).hexdigest()).splitlines()
    assert b"Li+" in header[0] and b"water" not in header[0]
    assert [int(line.split()[0]) for line in header[6:]] == [8, 3, 1, 1]


@pytest.mark.parametrize(
    "target,edit",
    [
        ("project", {"selected_plan_id": "li-pbe0-svp"}),
        ("project", {"direction": "逐水解离自由能"}),
        ("project", {"plans": []}),
        ("project", {"solvent": "water"}),
        ("system", {"fragments": [[2], [1, 3, 4]]}),
        ("system", {"charge": None}),
        ("system", {"charge": True}),
        ("system", {"multiplicity": 2}),
        ("system", {"text": AQUA + "\n"}),
        ("system", {"periodic": True}),
        ("structure", {"charge": 0}),
        ("structure", {"fragments": [[2], [1, 3, 4]]}),
        ("structure", {"xyz": AQUA}),
        ("structure", {"pbc": [True, False, False]}),
        ("plan", {"task": "pyscf-sp"}),
        ("plan", {"basis": "def2-TZVP"}),
        ("plan", {"solvent_model": "PCM"}),
        ("plan", {"cp_fragments": []}),
        ("fragment", {"charge": True}),
        ("fragment", {"multiplicity": 2}),
        ("fragment", {"electrons": 3}),
        ("fragment", {"atoms": [1]}),
        ("fragment", {"label": "Li"}),
        ("runtime", {"timeout": 601}),
        ("runtime", {"timeout": True}),
        ("runtime", {"engine": "gaussian"}),
        ("runtime", {"inputs": [Path("external.json")]}),
    ],
)
def test_preflight_failure_never_probes_engine(tmp_path, monkeypatch, target, edit):
    monkeypatch.setattr(_run, "executable", no_engine)
    p, plan = case()
    run = {"engine": "pyscf", "inputs": [], "timeout": 600}
    {
        "project": p,
        "system": p["systems"][0],
        "structure": p["structures"][0],
        "plan": plan,
        "fragment": plan["cp_fragments"][0],
        "runtime": run,
    }[target].update(edit)
    with pytest.raises(ValueError):
        compute.run_calculation(p, plan, tmp_path, **run)
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize(
    "text",
    [
        AQUA.replace("-1.95", "-1.40"),
        AQUA.replace("-1.95", "-3.25"),
        AQUA.replace("0.586", "0.00").replace("0.757", "0.96"),
        AQUA.replace("0.757", "0.999"),
        AQUA.replace("O ", "S "),
        WATERS.replace("7\n", "5\n").split("H -2.536 0 -")[0],
        WATERS.replace("H 2.536 0.757", "Li 2.536 0.757"),
    ],
)
def test_reject_incompatible_geometry_on_rebuild(text):
    p, plan = case()
    p["systems"][0]["text"] = text
    p["structures"] = [visual.prepare_structure(p["systems"][0])]
    with pytest.raises(ValueError):
        compute.li_cp_input(p, plan)


@pytest.mark.parametrize(
    "target,edit",
    [
        ("job", {"plan_id": "li-pbe0-svp"}),
        ("job", {"charge": 0}),
        ("job", {"task": "pyscf-sp"}),
        ("job", {"multiplicity": True}),
        ("job", {"grid_level": 1}),
        ("job", {"timeout": 601}),
        ("job", {"medium": "water"}),
        ("job", {"source_sha256": "g" * 64}),
        ("job", {"geometry_sha256": "0" * 64}),
        ("job", {"fragments": [[2], [3, 4, 1]]}),
        ("job", {"fragments": []}),
        ("job", {"cp_fragments": []}),
        ("job", {"density_fitting": True}),
        ("job", {"basis": "STO-3G"}),
        ("job", {"conv_tol": 1e-8}),
        ("group", {"electrons": 2}),
        ("group", {"charge": False}),
        ("group", {"atoms": [1, 3, 4, 2]}),
        ("group", {"label": "水簇"}),
        ("group", {"multiplicity": 3}),
        ("grid", {"grid": 49}),
        ("grid", {"reference": "neutral singlet water in full cluster basis"}),
        ("grid", {"source_sha256": "0" * 64}),
    ],
)
def test_worker_reconstructs_partition_and_limits(target, edit):
    job = json.loads(archive(JOB))
    {"job": job, "group": job["cp_fragments"][1], "grid": job["density_difference"]}[target].update(
        edit
    )
    with pytest.raises(ValueError):
        _worker.validate_li_cp(job)


@pytest.mark.parametrize(
    "index,edit",
    [
        (0, {"multiplicity": 2}),
        (1, {"charge": 0}),
        (2, {"charge": True}),
        (2, {"active": [1, 3, 4]}),
        (2, {"basis_functions": 9}),
        (3, {"electrons": 12}),
        (4, {"ghost_basis": False}),
        (4, {"converged": False}),
        (4, {"grid_points": 0}),
    ],
)
def test_replayed_electronic_states_rechecked(index, edit):
    evidence = json.loads(archive(RAW))
    evidence["calculation"]["steps"][index].update(edit)
    with pytest.raises(ValueError):
        audit._matrix(json.loads(archive(JOB)), evidence)


@pytest.mark.parametrize(
    "fault", ["own", "swapped", "charge", "spin", "basis", "signal", "trace", "history"]
)
def test_replay_rejects_mismatched_matrices(fault):
    evidence = json.loads(archive(RAW))
    records = evidence["matrices"]
    if fault == "own":
        records[2]["density"] = records[1]["density"]
    if fault == "swapped":
        records[4]["density"] = records[2]["density"]
    if fault == "charge":
        records[2]["charge"] = 0
    if fault == "spin":
        records[4]["spin"] = 2
    if fault == "basis":
        evidence["shells"]["Li"][0][1][0] *= 1.01
    if fault == "signal":
        records[4]["trace_ds"] = 0.0
    if fault == "trace":
        evidence["grid"]["trace_delta"] = 0.01
    if fault == "history":
        records[2]["history_eh"][-1] += 0.1
    with pytest.raises(ValueError):
        audit._matrix(json.loads(archive(JOB)), evidence)


def test_transcript_checks_native_charged_reference():
    digest = sha256(archive(RAW)).hexdigest()
    log = archive(LOG).replace(b"ghost=True charge=1", b"ghost=True charge=0")
    with pytest.raises(ValueError):
        audit._transcript(json.loads(archive(JOB)), json.loads(archive(RAW)), log, digest)


@pytest.mark.parametrize("fault", ["scf", "partial", "late"])
def test_failure_never_offers_energy_or_grid(tmp_path, monkeypatch, fault):
    def execute(engine, exe, work, deadline):
        assert engine == "pyscf" and (work / "job.json").read_bytes() == archive(JOB)
        if fault == "late":
            from types import SimpleNamespace

            monkeypatch.setattr(_run, "time", SimpleNamespace(monotonic=lambda: deadline + 1))
        if fault == "partial":
            (work / "done.json").write_bytes(archive(RESULT))
        return archive(LOG).split(b"ghost_2 def2-SVP")[0], b"", "SCF 未收敛" if fault == "scf" else ""

    monkeypatch.setattr(_run, "executable", lambda _: None)
    monkeypatch.setattr(_run, "execute", execute)
    result = compute.run_calculation(*case(), tmp_path, engine="pyscf", inputs=[], timeout=600)
    (r,) = result["results"]
    assert r["status"] == "failed" and not r["values"] and r["warnings"]
    assert (
        not {
            "energy_eh",
            "interaction_kj_mol",
            "interaction_cp_kj_mol",
            "bsse_kj_mol",
            "density_difference",
        }
        & r.keys()
    )
    assert {f.name for f in tmp_path.iterdir()} == {JOB, LOG, RESULT}


@pytest.mark.skipif(
    os.getenv("MOLWEAVE_TEST_PYSCF") != "1", reason="需单独授权本机 PySCF 锂离子相互作用实算"
)
@pytest.mark.parametrize(
    "text,raw,cp",
    [
        (AQUA, -173.23946861879998, -156.0296411957065),
        (WATERS, -336.2150303363563, -300.92640518925555),
        (None, -349.00141818717015, -329.0076531831551),
    ],
    ids=["water", "two-waters", "diglyme"],
)
def test_live_li_cp(tmp_path, monkeypatch, text, raw, cp):
    if text is None and os.getenv("MOLWEAVE_TEST_PYSCF_LARGE") != "1":
        pytest.skip("内置 24 原子算例另需授权最多 600 秒计算")
    p, plan = case(text)
    payload = compute.li_cp_input(p, plan)
    data = compute.run_calculation(p, plan, tmp_path, engine="pyscf", inputs=[], timeout=600)
    (r,) = data["results"]
    assert r["status"] == "success", r["warnings"]
    assert r["interaction_kj_mol"] == pytest.approx(raw, abs=2e-3)
    assert r["interaction_cp_kj_mol"] == pytest.approx(cp, abs=2e-3)
    assert r["bsse_kj_mol"] == r["interaction_cp_kj_mol"] - r["interaction_kj_mol"]
    assert r["cp_fragments"] == plan["cp_fragments"]
    assert len(r["steps"]) == 5
    files = {f["path"]: (tmp_path / f["path"]).read_bytes() for f in data["files"]}
    assert files.keys() == {JOB, RAW, CUBE, LOG, RESULT, "s1-pyscf-density.cube", "s1-pyscf-homo.cube"}
    assert files[JOB] == payload
    assert all(f["sha256"] == sha256(files[f["path"]]).hexdigest() for f in data["files"])
    assert len(files[RAW]) <= 24 * 1024**2 and len(files[CUBE]) <= 8 * 1024**2
    monkeypatch.setattr(_run, "executable", no_engine)
    field = compute.verify_density_difference(p, plan, system_id="s1", files=files)
    assert field["values"].shape == (65, 65, 65)
    assert field["values"].min() < 0 < field["values"].max()
    if text != AQUA:
        return
    for name in files:
        with pytest.raises(ValueError):
            compute.verify_density_difference(
                p, plan, system_id="s1", files=files | {name: files[name][:-1]}
            )
    for edit in ({"bsse_kj_mol": -r["bsse_kj_mol"]}, {"cp_fragments": []}, {"interaction_kj_mol": cp}):
        with pytest.raises(ValueError):
            compute.verify_density_difference(
                p, plan, system_id="s1", files=files | {RESULT: _run._json(r | edit)}
            )
    with pytest.raises(ValueError):
        compute.verify_density_difference(*case(WATERS), system_id="s1", files=files)
