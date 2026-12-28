"""Explicit approval for frontier orbitals, independent of ordinary single points."""

import base64
import csv
import io
import json
import os
import sys
import threading
import time
import xml.etree.ElementTree as xml
from hashlib import sha256
from zipfile import ZipFile

import numpy as np
import pytest

from molweave.compute import _frontier as calc
from molweave.compute import _process
from molweave.compute._frontier import execute
from molweave.consent import Previews
from molweave.storage import Store
from tests.compute.test_frontier import replay
from tests.core.test_lithium import SMALL
from tests.core.test_workbench import archive, reset_plan, submit

ENV = "MOLWEAVE_PYSCF_PYTHON"
LIVE = pytest.mark.skipif(
    os.getenv("MOLWEAVE_TEST_PYSCF") != "1", reason="需单独授权真实 PySCF 前线轨道计算"
)
HF = "hf-sto3g"
PBE = "pbe0-svp"
LI = "li-pbe0-svp"


def setup_case(service, plan, example="水分子"):
    c, boot = service
    if isinstance(example, str):
        item = next(e for e in boot["examples"] if e["name"] == example)
        example = {k: v for k, v in item.items() if k != "description"}
    p = submit(c, "/api/projects", **example)
    base = "/api/projects/" + p["id"]
    submit(c, base + "/select", plan_id=plan)
    return c, base + "/frontier/"


def preview(c, url, plan):
    view = submit(c, url + "preview", plan_id=plan)
    return view, {"plan_id": plan, "preview_id": view["preview_id"]}


def wait(c, job, status="success"):
    limit = time.monotonic() + 75
    while job["status"] in ("running", "queued") and time.monotonic() < limit:
        time.sleep(0.05)
        job = c.get("/api/jobs/" + job["id"]).json()
    assert job["status"] == status, job
    return job


def package(c, url, **kwargs):
    result = c.post(url, json=kwargs)
    assert result.status_code == 200, result.text[:240]
    with ZipFile(io.BytesIO(result.content)) as z:
        assert z.testzip() is None
        for line in z.read("SHA256SUMS").decode().splitlines():
            digest, path = line.split("  ")
            assert digest == sha256(z.read(path)).hexdigest()
        return {name: z.read(name) for name in z.namelist()}


@pytest.mark.parametrize(
    ("plan", "example"), [(HF, "水分子"), (PBE, "水二聚体"), (LI, "二甘醇二甲醚与锂离子")]
)
def test_inputs_no_engine(service, monkeypatch, plan, example):
    monkeypatch.delenv(ENV, raising=False)
    monkeypatch.setattr(_process, "execute", lambda *a, **k: pytest.fail("未授权执行"))
    c, url = setup_case(service, plan, example)
    before = c.get(url[:-10]).json()
    v, req = preview(c, url, plan)
    assert v["available"] is False and v["pyscf_version"] == "2.15.0"
    assert v["grid"]["size"] == 49 and v["grid"]["margin_bohr"] == 4
    assert v["charge"] == int(plan == LI) and v["multiplicity"] == 1
    assert v["fragment_count"] == (2 if plan == PBE else 0)
    assert v["max_cycle"] == 80 and v["threads"] == 1 and v["timeout_seconds"] == 300
    files = package(c, url + "inputs", **req)
    assert v["geometry_sha256"] == sha256(files["geometry.xyz"]).hexdigest()
    assert v["input_sha256"] == sha256(files["job.json"]).hexdigest()
    assert not any(name.endswith(".cube") for name in files)
    assert c.post(url + "run", json={**req, "consent": True}).status_code == 409
    assert c.get(url[:-10]).json() == before


@LIVE
@pytest.mark.parametrize(("plan", "example"), [(HF, "水分子"), (PBE, "水分子"), (LI, SMALL)])
def test_real_scf_two_signed_fields_and_replay(service, monkeypatch, plan, example):
    c, url = setup_case(service, plan, example)
    base = url[:-10]
    before = c.get(base).json()
    v, req = preview(c, url, plan)
    assert v["available"]
    job = wait(c, submit(c, url + "run", **req, consent=True))
    assert c.post(url + "run", json={**req, "consent": True}).status_code == 409
    monkeypatch.delenv(ENV)
    p = c.get(base).json()
    assert p["results"] == before["results"] == [] and p["files"] == before["files"]
    run = job["frontier_run_id"]
    assert p["frontier_runs"][0]["run_id"] == run
    assert "bundle" not in p["frontier_runs"][0]
    source = {"plan_id": plan, "run_id": run}
    result = submit(c, url + "result", **source)
    download = {**source, "preview_id": result["preview_id"]}
    assert submit(c, url + "check", **download)["valid"]
    assert result["homo"] * 2 == result["electrons"]
    h = result["homo"]
    assert result["lumo"] == h + 1
    levels = result["levels"]
    assert levels[h - 1]["occupation"] == 2 and levels[h]["occupation"] == 0
    assert result["gap_eh"] == levels[h]["energy_eh"] - levels[h - 1]["energy_eh"]
    assert result["gap_ev"] == pytest.approx(result["gap_eh"] * 27.211386245981)
    files = package(c, url + "download", **download)
    assert files["geometry.xyz"] == v["xyz"].encode()
    assert set(files) >= {
        "homo.cube",
        "lumo.cube",
        "output.log",
        "job.json",
        "done.json",
        "view.vmd",
        "frontier.svg",
    }
    assert xml.fromstring(files["frontier.svg"]).tag.endswith("svg")
    rows = list(csv.DictReader(files["levels.csv"].decode("utf-8-sig").splitlines()))
    assert len(rows) == len(levels)
    for field in result["orbitals"]:
        row = rows[field["index"] - 1]
        cube = files[row["cube"]]
        assert row["label"] == field["label"]
        assert sha256(cube).hexdigest() == row["sha256"] == field["cube_sha256"]
        plotted = np.frombuffer(base64.b64decode(field["values_b64"]), dtype="<f8")
        printed = np.fromstring(cube.split(b"\n", 6 + v["atom_count"])[-1], sep=" ")
        assert np.array_equal(plotted, printed) and len(printed) == 49**3
        assert printed.min() == field["min"] < 0 < field["max"] == printed.max()
    report = archive(c, base)
    assert json.loads(report["manifest.json"])["frontier_count"] == 1
    assert report[f"frontier/{run}/lumo.cube"] == files["lumo.cube"]
    assert f"frontier/{run}/frontier.svg".encode() in report["report.html"]


@pytest.fixture
def fake(service, monkeypatch):
    """Replay the archived SCF. This fixture never launches the configured interpreter."""
    monkeypatch.setenv(ENV, sys.executable)
    monkeypatch.setattr(calc, "execute", replay)
    return setup_case(service, HF)


def replay_job(c, url):
    view, req = preview(c, url, HF)
    assert view["available"]
    job = wait(c, submit(c, url + "run", **req, consent=True))
    return {"plan_id": HF, "run_id": job["frontier_run_id"]}


def test_static_map_has_one_scale_and_both_sets_of_projections(fake):
    from molweave.frontier_export import _color

    assert [_color(x, 4) for x in (-4, -1, 0, 1, 4)] == [
        "0e3c88",
        "64aee6",
        "ffffff",
        "fdab53",
        "ae300c",
    ]
    c, url = fake
    source = replay_job(c, url)
    v = submit(c, url + "result", **source)
    files = package(c, url + "download", **source, preview_id=v["preview_id"])
    chart = xml.fromstring(files["frontier.svg"])
    names = [e.text.split()[0] for e in chart.findall(".//{*}circle/{*}title")]
    assert sorted(names) == sorted([f"{a['element']}{a['index']}" for a in v["atoms"]] * 2)
    assert "平方根色阶" in "".join(chart.itertext())
    assert not chart.findall(".//{*}script")
    assert not any("href" in attr for node in chart.iter() for attr in node.attrib)
    assert b"{homo.cube lumo.cube}" in files["view.vmd"]
    assert b"{0.04 -0.04}" in files["view.vmd"]
    assert b"exec" not in files["view.vmd"]


def test_isolated_confirmation_required_and_cannot_be_reused(fake, service, monkeypatch):
    c, url = fake
    _, other = setup_case(service, HF)
    before = c.get(url[:-10]).json()
    monkeypatch.setattr(calc, "execute", lambda *a, **k: pytest.fail("不应启动"))
    _, req = preview(c, url, HF)
    run = {**req, "consent": True}
    for fields in (
        {"consent": 1},
        {"preview_id": "x"},
        {"path": "/tmp"},
        {"run_id": "a" * 12},
        {"grid_level": 2},
        {"charge": 1},
        {"plan_id": "mp2"},
    ):
        assert c.post(url + "run", json={**run, **fields}).status_code == 422
    assert c.post(url + "run", json={**run, "consent": False}).status_code == 403
    assert c.post(url + "run", json=run).status_code == 409
    assert (
        c.post(
            url + "preview",
            content=b'{"plan_id":"hf-sto3g","plan_id":"hf-sto3g"}',
            headers={"Content-Type": "application/json"},
        ).status_code
        == 422
    )
    assert c.post(url + "preview", json={"plan_id": PBE}).status_code == 409
    assert c.post(url + "preview", json={"plan_id": HF, "raw": "x" * 2048}).status_code == 413
    assert c.post(url + "preview?unsafe=1", json={"plan_id": HF}).status_code == 422
    _, req = preview(c, url, HF)
    assert c.post(other + "run", json={**req, "consent": True}).status_code == 409
    assert c.post(url + "run", json={**req, "consent": True}).status_code == 409
    _, req = preview(c, url, HF)
    preview(c, url, HF)
    assert c.post(url + "inputs", json=req).status_code == 409
    _, req = preview(c, url, HF)
    monkeypatch.delenv(ENV)
    assert c.post(url + "run", json={**req, "consent": True}).status_code == 409
    monkeypatch.setattr(Previews, "TTL", -1)
    _, req = preview(c, url, HF)
    assert c.post(url + "inputs", json=req).status_code == 409
    assert c.get(url[:-10]).json() == before


def test_cancel_and_competing_requests(fake, monkeypatch, service):
    c, url = fake
    _, other = setup_case(service, HF)
    started = threading.Event()
    ended = threading.Event()

    def blocked(engine, exe, work, deadline, *, cancelled):
        assert engine == "pyscf-frontier" and 290 < deadline - time.monotonic() <= 300
        assert not cancelled()
        started.set()
        assert ended.wait(10)
        assert cancelled()
        return b"", b"private test diagnosis", "任务已取消"

    monkeypatch.setattr(calc, "execute", execute)
    monkeypatch.setattr(_process, "execute", blocked)
    before = c.get(url[:-10]).json()
    _, req = preview(c, url, HF)
    job = submit(c, url + "run", **req, consent=True)
    try:
        assert started.wait(10)
        assert c.post(url + "run", json={**req, "consent": True}).status_code == 409
        assert c.post(url + "preview", json={"plan_id": HF}).status_code == 409
        cancel = {"plan_id": HF, "job_id": job["id"]}
        assert c.post(other + "cancel", json=cancel).status_code == 409
        assert c.post(url + "cancel", json={**cancel, "plan_id": PBE}).status_code == 409
        submit(c, url + "cancel", **cancel)
        assert c.post(url + "cancel", json=cancel).status_code == 409
    finally:
        ended.set()
    stored = wait(c, job, "failed")
    assert "取消" in stored["message"] and "private" not in stored["message"]
    assert c.get(url[:-10]).json() == before


@pytest.mark.parametrize("reason", ["超时", "SCF 未收敛", "PySCF 版本不符", "文件缺失"])
def test_failed_jobs_leave_no_success_record(fake, monkeypatch, reason):
    c, url = fake
    monkeypatch.setattr(calc, "execute", execute)

    def fail(*args, **kwargs):
        return b"result", b"test-private", ("" if reason == "文件缺失" else reason)

    monkeypatch.setattr(_process, "execute", fail)
    before = c.get(url[:-10]).json()
    _, req = preview(c, url, HF)
    failed = wait(c, submit(c, url + "run", **req, consent=True), "failed")
    assert "test-private" not in failed["message"]
    assert c.get(url[:-10]).json() == before
    assert c.post(url + "run", json={**req, "consent": True}).status_code == 409


def test_repeated_runs_are_independent_offline_history_and_protected_reset(fake, monkeypatch, tmp_path):
    c, url = fake
    base = url[:-10]
    store = Store(tmp_path)
    pid = base.rsplit("/", 1)[1]
    p = store.load(pid)
    p["version"] = "0.54.0"
    store.save(p)
    assert "frontier_runs" not in c.get(base).json()
    assert c.post(url + "result", json={"plan_id": HF, "run_id": "0" * 12}).status_code == 409
    first = replay_job(c, url)
    v = submit(c, url + "result", **first)
    old = {**first, "preview_id": v["preview_id"]}
    second = replay_job(c, url)
    assert first != second and c.post(url + "check", json=old).status_code == 409
    p = store.load(pid)
    assert len(p["frontier_runs"]) == 2 and not p["results"]
    monkeypatch.delenv(ENV)
    monkeypatch.setattr(calc, "execute", lambda *a, **k: pytest.fail("离线重开不能补算"))
    a = submit(c, url + "result", **first)
    b = submit(c, url + "result", **second)
    assert a["gap_ev"] == b["gap_ev"]
    assert a["orbitals"][1]["cube_sha256"] != b["orbitals"][1]["cube_sha256"]
    assert c.post(url + "check", json={**first, "preview_id": a["preview_id"]}).status_code == 409
    assert c.post(url + "download", json={**first, "preview_id": b["preview_id"]}).status_code == 409
    files = package(c, url + "download", **second, preview_id=b["preview_id"])
    for secret in (pid, b["preview_id"], p["systems"][0]["name"], str(tmp_path)):
        assert all(secret.encode() not in raw for raw in files.values())
    assert b"exec " not in files["view.vmd"] and b"source " not in files["view.vmd"]
    assert submit(c, base + "/select/preview", plan_id=PBE)["counts"]["frontier_runs"] == 2
    result = reset_plan(c, base, PBE)
    assert "frontier_runs" not in result and not result["results"]
    assert c.post(url + "result", json=first).status_code == 409


def test_project_limits_keep_history_and_allow_inputs_only(fake, tmp_path, monkeypatch):
    from molweave import frontier_records, storage

    c, url = fake
    source = replay_job(c, url)
    base = url[:-10]
    p = Store(tmp_path).load(base.split("/")[-1])
    size, count = storage.usage(p)
    assert size == sum(f["size"] for f in p["files"]) + p["frontier_runs"][0]["size"]
    assert count == len(p["files"]) + p["frontier_runs"][0]["count"]
    assert frontier_records.MAX_RUNS == 8
    monkeypatch.setattr(calc, "execute", lambda *a, **k: pytest.fail("超出配额不能执行"))
    for module, key, limit in (
        (storage, "MAX_TOTAL", size + 1),
        (storage, "MAX_FILES", count + 1),
        (frontier_records, "MAX_RUNS", 1),
    ):
        with monkeypatch.context() as m:
            m.setattr(module, key, limit)
            v, req = preview(c, url, HF)
            assert not v["available"] and "配额" in v["detail"]
            assert "geometry.xyz" in package(c, url + "inputs", **req)
            assert c.post(url + "run", json={**req, "consent": True}).status_code == 409
    assert Store(tmp_path).load(p["id"]) == p
    assert submit(c, url + "result", **source)["run_id"] == source["run_id"]


def test_recheck_both_cubes_and_originals_before_any_export(fake, tmp_path, monkeypatch):
    c, url = fake
    base = url[:-10]
    store = Store(tmp_path)
    pid = base.rsplit("/", 1)[1]
    src = replay_job(c, url)
    v = submit(c, url + "result", **src)
    proof = {**src, "preview_id": v["preview_id"]}
    p = store.load(pid)
    bundle = store.project_dir(pid) / "files" / p["frontier_runs"][0]["bundle"]
    structure = store.file(p, next(r for r in p["files"] if r["path"].endswith("/s1.xyz")))
    for file in [
        structure,
        *(
            bundle / n
            for n in (
                "done.json",
                "output.log",
                "lumo.cube",
                "homo.cube",
                "geometry.xyz",
                "job.json",
                "receipt.json",
                "run.txt",
            )
        ),
    ]:
        raw = file.read_bytes()
        try:
            file.write_bytes(bytes([raw[0] ^ 1]) + raw[1:])
            for action in ("download", "check"):
                assert c.post(url + action, json=proof).status_code == 409
            assert c.post(base + "/export", json={}).status_code == 409
            file.unlink()
            assert c.post(url + "result", json=src).status_code == 409
        finally:
            file.write_bytes(raw)
    assert submit(c, url + "check", **proof)["valid"]
    monkeypatch.setattr(Previews, "TTL", -1)
    expired = submit(c, url + "result", **src)
    assert (
        c.post(url + "download", json={**src, "preview_id": expired["preview_id"]}).status_code == 409
    )
    p["frontier_runs"][0]["header"]["gap_ev"] += 0.1
    store.save(p)
    assert c.post(url + "result", json=src).status_code == 409
    assert c.post(base + "/export", json={}).status_code == 409


def test_authorized_source_change_during_job_is_discarded(fake, tmp_path, monkeypatch):
    c, url = fake
    store = Store(tmp_path)
    pid = url.split("/")[-3]

    def changed(*args, **kwargs):
        p = store.load(pid)
        p["name"] = "changed"
        store.save(p)
        return replay(*args, **kwargs)

    monkeypatch.setattr(calc, "execute", changed)
    _, req = preview(c, url, HF)
    wait(c, submit(c, url + "run", **req, consent=True), "failed")
    p = store.load(pid)
    assert p["name"] == "changed" and not p.get("frontier_runs")


@pytest.mark.parametrize("condition", ["spin", "charge", "pbc", "solvent", "site", "extra", "plan"])
def test_current_project_must_match_input(service, tmp_path, condition):
    c, url = setup_case(service, HF)
    store = Store(tmp_path)
    p = store.load(url.split("/")[-3])
    if condition in ("spin", "charge"):
        for part in ("systems", "structures"):
            p[part][0]["charge" if condition == "charge" else "multiplicity"] = (
                2 if condition == "charge" else 3
            )
    elif condition == "pbc":
        p["structures"][0]["pbc"] = [True, False, False]
    elif condition == "site":
        p["structures"][0]["atoms"][0]["x"] += 0.1
    elif condition == "plan":
        next(q for q in p["plans"] if q["id"] == HF)["method"] = "MP2"
    elif condition == "extra":
        p["systems"].append(p["systems"][0])
    else:
        p["solvent"] = "water"
    store.save(p)
    assert c.post(url + "preview", json={"plan_id": HF}).status_code == 409


def test_smiles_saved_structure_check_without_embedding(service, tmp_path):
    c, url = setup_case(
        service,
        PBE,
        {
            "name": "乙烯",
            "direction": "前线轨道与电子结构",
            "systems": [
                {"name": "乙烯", "format": "smiles", "text": "C=C", "charge": 0, "multiplicity": 1}
            ],
        },
    )
    assert preview(c, url, PBE)[0]["atom_count"] == 6
    store = Store(tmp_path)
    p = store.load(url.split("/")[-3])
    item = next(x for x in p["files"] if x["path"].endswith("/s1.sdf"))
    path = store.file(p, item)
    lines = p["structures"][0]["sdf"].splitlines(keepends=True)
    lines[4] = "    9.4321" + lines[4][10:]
    text = "".join(lines)
    p["structures"][0]["sdf"] = text
    path.write_bytes(text.encode())
    item["sha256"] = sha256(text.encode()).hexdigest()
    store.save(p)
    assert c.post(url + "preview", json={"plan_id": PBE}).status_code == 409


@LIVE
def test_real_linear_co2_near_degeneracy(service):
    c, url = setup_case(
        service,
        PBE,
        {
            "name": "二氧化碳",
            "direction": "前线轨道与电子结构",
            "systems": [
                {
                    "name": "CO2",
                    "format": "xyz",
                    "text": "3\nCO2\nO -1.16 0 0\nC 0 0 0\nO 1.16 0 0\n",
                    "charge": 0,
                    "multiplicity": 1,
                }
            ],
        },
    )
    _, req = preview(c, url, PBE)
    job = wait(c, submit(c, url + "run", **req, consent=True))
    result = submit(c, url + "result", plan_id=PBE, run_id=job["frontier_run_id"])
    assert result["homo"] == 11
    assert any("近简并" in warning for warning in result["warnings"])


@LIVE
def test_real_worker_smallest_basis():
    # Exercise the numerical boundary without extending the plan catalog.
    data = calc.worker.job(
        HF, [["H", [0.0, 0.0, 0.0]], ["H", [0.74, 0.0, 0.0]]], "a" * 64, "b" * 64, []
    )
    run = "d" * 12
    files = execute(data, run, cancelled=lambda: False, deadline=time.monotonic() + 60)
    result = calc.verify(data, run, files)
    assert [o["label"] for o in result["orbitals"]] == ["HOMO", "LUMO"]
    assert result["gap_ev"] > 0
