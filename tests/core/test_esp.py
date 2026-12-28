"""Separate consent, bounded calculations, evidence, and hand-off for molecular ESP."""

import csv
import json
import sys
import threading
import time
import xml.etree.ElementTree as xml
from hashlib import sha256

import numpy as np
import pytest
from fastapi.testclient import TestClient

from molweave import esp_export, frontier_records
from molweave.compute import _esp, _process
from molweave.consent import Previews
from molweave.server import create_app
from molweave.storage import Store
from tests.compute.test_esp import _water_grids, replay
from tests.core.test_frontier import ENV, HF, LI, LIVE, PBE, package, preview, setup_case, wait
from tests.core.test_lithium import SMALL
from tests.core.test_workbench import archive, reset_plan, submit


def setup(service, plan=HF, example="水分子"):
    c, old = setup_case(service, plan, example)
    return c, old.removesuffix("frontier/") + "esp/"


def run(c, url, plan=HF):
    _, req = preview(c, url, plan)
    job = wait(c, submit(c, url + "run", **req, consent=True))
    assert "frontier_run_id" not in job and "conformer_batch_id" not in job
    assert c.post(url + "run", json={**req, "consent": True}).status_code == 409
    return {"plan_id": plan, "run_id": job["esp_run_id"]}


@pytest.fixture
def simulated(service, monkeypatch):
    monkeypatch.setenv(ENV, sys.executable)
    monkeypatch.setattr(_esp, "execute", replay)
    return setup(service)


def contents(c, url, source):
    view = submit(c, url + "result", **source)
    proof = {**source, "preview_id": view["preview_id"]}
    assert submit(c, url + "check", **proof) == {"valid": True, "run_id": source["run_id"]}
    files = package(c, url + "download", **proof)
    manifest = json.loads(files["manifest.json"])
    assert manifest["run_id"] == source["run_id"] and manifest["kind"] == "esp"
    assert json.loads(files["summary.json"]) == {
        k: v for k, v in view.items() if k not in ("preview_id", "expires_in")
    }
    assert set(manifest["files"]) == set(files)
    assert all(b"preview_id" not in content and b"/Users/" not in content for content in files.values())
    return view, files


@pytest.mark.parametrize(
    ("plan", "sample"), [(HF, "水分子"), (PBE, "水二聚体"), (LI, "二甘醇二甲醚与锂离子")]
)
def test_offline_inputs(service, monkeypatch, plan, sample):
    monkeypatch.delenv(ENV, raising=False)
    monkeypatch.setattr(_process, "execute", lambda *a, **k: pytest.fail("预览不能启动程序"))
    c, url = setup(service, plan, sample)
    base = url[:-5]
    before = c.get(base).json()
    v, args = preview(c, url, plan)
    assert not v["available"] and v["schema"] == "molweave.esp.v1"
    assert v["grid"]["margin_bohr"] == 5.5 and v["isovalue"] == 0.001 and v["color_limit"] == 0.05
    assert v["potential_unit"] == "Eh/e" and v["density_unit"] == "e/bohr^3"
    assert v["charge"] == int(plan == LI) and v["fragment_count"] == 2 * int(plan == PBE)
    assert v["threads"] == 1 and v["timeout_seconds"] == 300 and v["max_memory_mb"] == 512
    files = package(c, url + "inputs", **args)
    job = json.loads(files["job.json"])
    assert job["task"] == "esp" and job["origin_bohr"] == v["origin_bohr"]
    assert sha256(files["geometry.xyz"]).hexdigest() == v["geometry_sha256"]
    assert sha256(files["job.json"]).hexdigest() == v["input_sha256"]
    assert not any(name.endswith((".cube", ".tcl", ".bin")) for name in files)
    assert c.post(url + "run", json={**args, "consent": True}).status_code == 409
    assert before == c.get(base).json()


def test_authorization_and_isolation(simulated, service, monkeypatch):
    c, url = simulated
    _, other = setup(service)
    old = url[:-5] + "/frontier/"
    monkeypatch.setattr(_esp, "execute", lambda *a, **k: pytest.fail("无有效授权"))
    _, previous = preview(c, url, HF)
    _, req = preview(c, url, HF)
    assert c.post(url + "inputs", json=previous).status_code == 409
    assert c.post(old + "inputs", json=req).status_code == 409
    assert c.post(other + "inputs", json=req).status_code == 409
    for field, value in (
        ("isovalue", 0.01),
        ("xyz", "fake"),
        ("path", "job.json"),
        ("charge", 1),
        ("consent", "yes"),
    ):
        assert c.post(url + "run", json={**req, "consent": True, field: value}).status_code == 422
    for bad in (
        {"params": {"k": "x"}},
        {"headers": {"authorization": "test-only"}},
        {"headers": {"X-API-Key": "test-only"}},
    ):
        assert c.post(url + "preview", json={"plan_id": HF}, **bad).status_code == 422
    assert (
        c.post(
            url + "preview",
            content='{"plan_id":"hf-sto3g","plan_id":"hf-sto3g"}',
            headers={"Content-Type": "application/json"},
        ).status_code
        == 422
    )
    assert c.post(url + "run", json={**req, "consent": False}).status_code == 403
    assert c.post(url + "run", json={**req, "consent": True}).status_code == 409
    _, old_req = preview(c, old, HF)
    assert c.post(url + "run", json={**old_req, "consent": True}).status_code == 409
    _, expired = preview(c, url, HF)
    monkeypatch.delenv(ENV)
    assert c.post(url + "run", json={**expired, "consent": True}).status_code == 409


@pytest.mark.parametrize(
    "bad", ["charge", "multiplicity", "solvent", "method", "geometry", "unready", "pbc"]
)
def test_reject_noncanonical_project(simulated, tmp_path, bad):
    c, url = simulated
    db = Store(tmp_path)
    p = db.load(url.split("/")[-3])
    plan = next(q for q in p["plans"] if q["id"] == HF)
    if bad == "geometry":
        p["structures"][0]["atoms"][0]["x"] += 0.04
    elif bad in ("charge", "multiplicity"):
        p["systems"][0][bad] += 1
    elif bad == "solvent":
        p["solvent"] = "乙腈"
    elif bad == "pbc":
        p["structures"][0]["pbc"] = [True] * 3
    elif bad == "unready":
        plan["ready"] = False
    else:
        plan["method"] = "PBE0"
    db.save(p)
    assert c.post(url + "preview", json={"plan_id": HF}).status_code == 409


def test_archive_reboot_recheck_and_reset(simulated, tmp_path, monkeypatch):
    c, url = simulated
    base = url[:-5]
    source = run(c, url)
    rid = source["run_id"]
    p = c.get(base).json()
    assert p["results"] == [] and "frontier_runs" not in p
    assert p["esp_runs"][0]["run_id"] == rid and "bundle" not in p["esp_runs"][0]
    monkeypatch.delenv(ENV)
    result, files = contents(c, url, source)
    assert result["energy_hartree"] == pytest.approx(-74.96294134)
    assert result["trace_ds"] == pytest.approx(10)
    assert result["minimum_au"] < -0.05 and result["maximum_au"] > 0.05
    assert "surface-wide.svg" not in files
    svg = xml.fromstring(files["surface.svg"])
    assert len(svg.findall("{*}circle")) == 2 * result["point_count"] + 4
    labels = [node.text for node in svg.findall("{*}text")]
    assert labels.count("低") == labels.count("高") == 2
    for field in ("minimum", "maximum"):
        assert any(
            f"#{result[field + '_index'] + 1}　{result[field + '_au']:+.7f}" in s for s in labels
        )
    script = files["view.tcl"].decode("ascii")
    assert "Isosurface 0.001 0" in script and "Volume 1" in script and "RWB" in script
    assert not any(k in script for k in ("exec ", "eval ", "http:", "source ", "socket ", "open "))
    rows = list(csv.reader(files["surface.csv"].decode("utf-8-sig").splitlines()))[1:]
    assert len(rows) == len(result["points"])
    for i, (row, point, edge) in enumerate(
        zip(rows, result["points"], result["edges"], strict=True), 1
    ):
        assert int(row[0]) == i and list(map(float, row[1:5])) == point
        assert row[5] == "XYZ"[edge[0]] and list(map(float, row[6:])) == edge[1:]
    bundle = archive(c, base)
    assert json.loads(bundle["manifest.json"])["esp_count"] == 1
    for k in (
        "density.cube",
        "potential.cube",
        "view.tcl",
        "summary.json",
        "surface.csv",
        "receipt.json",
    ):
        assert bundle[f"esp/{rid}/{k}"] == files[k]
    assert f"esp/{rid}/surface.svg".encode() in bundle["report.html"]
    with TestClient(
        create_app(tmp_path), base_url="http://127.0.0.1:8765", client=("127.0.0.1", 4040)
    ) as new:
        new.headers["X-MolWeave-Token"] = new.get("/api/bootstrap").json()["token"]
        assert (
            new.post(url + "check", json={**source, "preview_id": result["preview_id"]}).status_code
            == 409
        )
        reopened, again = contents(new, url, source)
        assert reopened["points"] == result["points"] and again["surface.csv"] == files["surface.csv"]
    assert submit(c, base + "/select/preview", plan_id=PBE)["counts"]["esp_runs"] == 1
    assert "esp_runs" not in reset_plan(c, base, PBE)
    assert c.post(url + "result", json=source).status_code == 409


def test_distinct_history_and_changed_files(simulated, tmp_path, monkeypatch):
    c, url = simulated
    base = url[:-5]
    source = run(c, url)
    old = {**source, "preview_id": submit(c, url + "result", **source)["preview_id"]}
    second = run(c, url)
    assert second != source
    assert c.post(url + "download", json=old).status_code == 409
    proof = {**source, "preview_id": submit(c, url + "result", **source)["preview_id"]}
    assert c.post(url + "download", json={**proof, **second}).status_code == 409
    assert c.post(base + "/frontier/result", json=source).status_code == 409
    store = Store(tmp_path)
    p = store.load(base.split("/")[-1])
    directory = store.project_dir(p["id"]) / "files"
    a, b = [directory / r["bundle"] for r in p["esp_runs"]]
    assert (a / "density.cube").read_bytes() != (b / "density.cube").read_bytes()
    for path in [
        *a.iterdir(),
        store.file(p, next(x for x in p["files"] if x["path"].endswith("/s1.xyz"))),
    ]:
        raw = path.read_bytes()
        try:
            path.write_bytes((b / path.name).read_bytes() if path.suffix == ".cube" else raw[:-1])
            for action in ("download", "check"):
                assert c.post(url + action, json=proof).status_code == 409
            assert c.post(base + "/export", json={}).status_code == 409
            path.unlink()
            assert c.post(url + "result", json=source).status_code == 409
        finally:
            path.write_bytes(raw)
    assert submit(c, url + "check", **proof)["valid"]
    with monkeypatch.context() as m:
        m.setattr(Previews, "TTL", -1)
        key = submit(c, url + "result", **source)["preview_id"]
        assert c.post(url + "download", json={**source, "preview_id": key}).status_code == 409
    p["esp_runs"][0]["header"]["minimum_au"] = 42
    store.save(p)
    assert c.post(url + "result", json=source).status_code == 409
    assert c.post(base + "/export", json={}).status_code == 409


def test_cancel_and_scope(service, monkeypatch):
    monkeypatch.setenv(ENV, sys.executable)
    c, url = setup(service)
    entered = threading.Event()
    done = threading.Event()

    def hold(engine, exe, work, deadline, *, cancelled):
        assert engine == "pyscf-esp" and deadline - time.monotonic() <= 300
        entered.set()
        assert done.wait(5) and cancelled()
        return b"", b"private-test", "任务已取消"

    monkeypatch.setattr(_process, "execute", hold)
    _, req = preview(c, url, HF)
    job = submit(c, url + "run", **req, consent=True)
    cancel = {"plan_id": HF, "job_id": job["id"]}
    try:
        assert entered.wait(3)
        assert c.post(url + "run", json={**req, "consent": True}).status_code == 409
        assert c.post(url[:-5] + "/frontier/cancel", json=cancel).status_code == 409
        submit(c, url + "cancel", **cancel)
        assert c.post(url + "cancel", json=cancel).status_code == 409
    finally:
        done.set()
    failed = wait(c, job, "failed")
    assert "取消" in failed["message"] and "private" not in failed["message"]
    assert not c.get(url[:-5]).json().get("esp_runs")


@pytest.mark.parametrize("reason", ["SCF 未收敛", "超时", "版本不符", ""])
def test_no_partial_results(service, monkeypatch, reason):
    monkeypatch.setenv(ENV, sys.executable)
    c, url = setup(service)
    monkeypatch.setattr(_process, "execute", lambda *a, **k: (b"bad", b"private-test", reason))
    _, req = preview(c, url, HF)
    failed = wait(c, submit(c, url + "run", **req, consent=True), "failed")
    assert "private" not in failed["message"]
    assert not c.get(url[:-5]).json().get("esp_runs")


def test_capacity_changed_during_execution(simulated, monkeypatch, tmp_path):
    c, url = simulated
    store = Store(tmp_path)
    pid = url.split("/")[-3]

    def changed(*args, **kwargs):
        project = store.load(pid)
        project["name"] = "刚修改"
        store.save(project)
        return replay(*args, **kwargs)

    monkeypatch.setattr(_esp, "execute", changed)
    _, req = preview(c, url, HF)
    wait(c, submit(c, url + "run", **req, consent=True), "failed")
    assert store.load(pid)["name"] == "刚修改" and not store.load(pid).get("esp_runs")
    monkeypatch.setattr(frontier_records, "MAX_RUNS", 0)
    v, req = preview(c, url, HF)
    assert not v["available"]
    assert c.post(url + "run", json={**req, "consent": True}).status_code == 409


@LIVE
@pytest.mark.parametrize(("plan", "sample"), [(HF, "水分子"), (PBE, "水分子"), (LI, SMALL)])
def test_real_pyscf(service, monkeypatch, plan, sample):
    c, url = setup(service, plan, sample)
    source = run(c, url, plan)
    monkeypatch.delenv(ENV)
    view, files = contents(c, url, source)
    assert view["versions"]["pyscf"] == "2.15.0" and view["trace_ds"] == pytest.approx(
        view["electrons"]
    )
    assert 0 < view["boundary_max_density"] < 0.001
    assert view["point_count"] > 500
    if plan == LI:
        assert view["minimum_au"] > 0 and view["above_scale"] == view["point_count"]
        assert xml.fromstring(files["surface-wide.svg"]).tag.endswith("svg")
    else:
        assert view["minimum_au"] < 0 < view["maximum_au"]
    if plan == HF:
        for name, expected in zip(("density.cube", "potential.cube"), _water_grids()[:2], strict=True):
            field = np.fromstring(files[name].split(b"\n", 9)[9], sep=" ")
            np.testing.assert_allclose(field, expected, atol=1e-8, rtol=1e-9)


def test_fixed_colors():
    assert esp_export._color(-0.9, 0.05) == "#be1d3b"
    assert esp_export._color(0, 0.05) == "#ffffff"
    assert esp_export._color(0.2, 0.05) == "#1d57c7"


@pytest.mark.parametrize("direction", ["分子表面静电势", "molecular surface electrostatic potential"])
def test_lithium_molecular_surface_keeps_the_same_admission(service, direction):
    c, url = setup(service, LI, dict(SMALL, direction=direction))
    view, _ = preview(c, url, LI)
    assert view["charge"] == 1 and view["electrons"] == 12


def test_direction_routes_to_the_fixed_geometry_plan(service):
    c, state = service
    sample = next(e for e in state["examples"] if e["name"] == "水分子")
    data = {k: v for k, v in sample.items() if k != "description"}
    data["direction"] = "分子表面静电势"
    c, url = setup(service, PBE, data)
    plan = next(q for q in c.get(url[:-5]).json()["plans"] if q["id"] == PBE)
    assert any("预览表面静电势" in s for s in plan["steps"])
    assert preview(c, url, PBE)[0]["task"] == "esp"


def test_research_plan_replays_or_omits_surface(simulated, tmp_path):
    from tests.core import test_research_doc as docs

    c, url = simulated
    source = run(c, url)
    base = url[:-5]
    args = {"plan_id": HF}
    v = docs.preview(c, base, **args)
    assert v["counts"]["results"] == 1
    files = docs.download(c, base, v, **args)
    text = docs.manuscript(files)
    assert source["run_id"] in text and "格边采样范围" in text and "Eh/e" in text
    assert not any(k.endswith((".bin", ".cube", ".tcl")) for k in files)
    next(tmp_path.rglob("potential.cube")).write_bytes(b"invalid")
    docs.download(c, base, v, 409, **args)
    args["include_results"] = False
    v = docs.preview(c, base, **args)
    assert v["counts"]["results"] == 0
