"""Offline grid workflow. All apparent CP2K output here is deliberately synthetic."""

import csv
import io
import json
import os
import runpy
import sys
import threading
import time
from hashlib import sha256
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient

from molweave import __version__, grid, solid
from molweave.consent import Previews
from molweave.server import create_app
from molweave.solid import _process
from molweave.storage import Store, encode
from tests.core.test_workbench import archive, reset_plan, start, submit
from tests.visual.test_structure import CIF

TEST_OUTPUT = runpy.run_path(str(Path(__file__).parents[1] / "solid/grid_fixture.py"))["output"]
PREFIX = "/cp2k/grid/"
PLAN = "cp2k-pbe"
D3 = "cp2k-pbe-d3"
ARGS = {"plan_id": PLAN}


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    for key in ("MOLWEAVE_CP2K_EXE", "MOLWEAVE_CP2K_DATA"):
        monkeypatch.delenv(key, raising=False)


@pytest.fixture
def fake(tmp_path, monkeypatch):
    data = tmp_path / "test data"
    data.mkdir()
    for name in ("BASIS_MOLOPT", "GTH_POTENTIALS", "dftd3.dat"):
        (data / name).write_bytes(b"SYNTHETIC TEST ONLY")
    monkeypatch.setenv("MOLWEAVE_CP2K_DATA", str(data.resolve()))
    monkeypatch.setenv("MOLWEAVE_CP2K_EXE", str(Path(sys.executable).resolve()))
    calls = []

    def execute(exe, data, work, deadline, *, cancelled):
        assert not cancelled()
        calls.append(work)
        return TEST_OUTPUT((work / "input.inp").read_bytes()), b"", ""

    monkeypatch.setattr(_process, "execute", execute)
    return calls


def zip_files(response):
    assert response.status_code == 200, response.content[:128]
    assert response.headers["content-type"] == "application/zip"
    with ZipFile(io.BytesIO(response.content)) as z:
        assert z.testzip() is None
        data = {name: z.read(name) for name in z.namelist()}
        assert len(data) == len(z.namelist())
    meta = json.loads(data["manifest.json"])
    assert meta["version"] == __version__ and meta["software"]["source"].startswith(
        "https://github.com/"
    )
    assert sorted(data) == meta["files"]
    assert {"LICENSE", "NOTICE", "software/CITATION.cff", "README.md"} <= data.keys()
    checks = {
        name: h for h, name in (line.split("  ") for line in data["SHA256SUMS"].decode().splitlines())
    }
    assert checks == {k: sha256(v).hexdigest() for k, v in data.items() if k != "SHA256SUMS"}
    return data


def ticket(c, base, plan=PLAN):
    view = submit(c, base + PREFIX + "preview", plan_id=plan)
    return {"plan_id": plan, "preview_id": view["preview_id"]}


def run(c, base, plan=PLAN):
    return submit(c, base + PREFIX + "run", **ticket(c, base, plan), consent=True)


def wait(c, job, state="success"):
    end = time.monotonic() + 10
    while job["status"] in ("queued", "running") and time.monotonic() < end:
        time.sleep(0.01)
        job = c.get("/api/jobs/" + job["id"]).json()
    assert job["status"] == state, job
    return job


def read(c, base, index=0):
    p = c.get(base).json()
    record = p["grid_runs"][index]
    assert set(record) == {"id", "plan_id", "status", "created_at"}
    args = {"plan_id": p["selected_plan_id"], "run_id": record["id"]}
    view = submit(c, base + PREFIX + "result", **args)
    assert view["status"] == record["status"] and view["run_id"] == record["id"]
    return view, {**args, "snapshot_id": view["snapshot_id"]}


@pytest.mark.parametrize("plan", [PLAN, D3])
def test_offline_decks_only(service, tmp_path, plan):
    c, base, p = start(service, "poscar", plan)
    root = tmp_path / p["id"]
    original = (root / "project.json").read_bytes()
    view = submit(c, base + PREFIX + "preview", plan_id=plan)
    assert not view["ready"] and view["k_mesh"] == [4, 4, 4] and view["atom_count"] == 8
    assert view["system_id"] == "s1" and view["timeout"] == 1200 and view["point_timeout"] == 300
    assert view["volume_a3"] == pytest.approx(160.103007)
    args = {"plan_id": plan, "preview_id": view["preview_id"]}
    res = c.post(base + PREFIX + "inputs", json=args)
    assert "MolWeave-grid-inputs.zip" in res.headers["content-disposition"]
    data = zip_files(res)
    assert res.content == c.post(base + PREFIX + "inputs", json=args).content
    meta = json.loads(data["manifest.json"])
    assert meta["status"] == "not_run" and meta["run"] is None
    assert "grid.json" not in data and "summary.json" not in data
    assert not any(p["name"].encode() in v or view["preview_id"].encode() in v for v in data.values())
    for label, (cut, rel) in grid.POINTS.items():
        raw = data[label + "/input.inp"]
        assert sha256(raw).hexdigest() == meta["source"]["inputs_sha256"][label]
        assert f"      CUTOFF {cut}\n      REL_CUTOFF {rel}\n".encode() in raw
        assert (b"TYPE DFTD3" in raw) == (plan == D3)
    assert c.post(base + PREFIX + "run", json={**args, "consent": True}).status_code == 409
    assert (root / "project.json").read_bytes() == original
    assert c.get(base).json() == p


@pytest.mark.parametrize("variant", ["cif", "limit", "pbe-d3", "nonmetal"])
def test_supported_cells(service, variant):
    c, state = service
    payload = next(x for x in state["examples"] if x["name"] == "晶体硅").copy()
    payload.pop("description")
    spec = payload["systems"][0]
    if variant == "cif":
        spec.update(format="cif", text=CIF, role="primary")
    if variant == "nonmetal":
        payload["direction"] = "周期材料电子结构 nonmetallic Si crystal"
    if variant == "limit":
        spec["text"] = spec["text"].replace("5.43", "10")
    project = submit(c, "/api/projects", **payload)
    base = "/api/projects/" + project["id"]
    plan = D3 if variant == "pbe-d3" else PLAN
    submit(c, base + "/select", plan_id=plan)
    v = submit(c, base + PREFIX + "preview", plan_id=plan)
    assert v["d3"] == (plan == D3)
    if variant == "limit":
        assert v["volume_a3"] == 1000
    if variant == "cif":
        assert v["atom_count"] == 2


@pytest.mark.parametrize(
    "change", ["surface", "multi", "metal", "volume", "mesh", "count", "spin", "solvent", "role"]
)
def test_prevent_ineligible_experiments(service, change):
    c, state = service
    payload = next(x for x in state["examples"] if x["name"] == "晶体硅").copy()
    payload.pop("description")
    s = payload["systems"][0]
    if change == "multi":
        payload["systems"].append(s.copy())
    elif change == "surface":
        payload["direction"] = "周期薄膜表面吸附"
    elif change == "metal":
        payload["direction"] = "晶体金属态与费米面"
    elif change == "role":
        s["role"] = "surface"
    elif change == "volume":
        s["text"] = s["text"].replace("5.43", "10.01")
    elif change == "mesh":
        s["text"] = s["text"].replace("5.43", "2.4")
    elif change == "count":
        s["text"] = (
            s["text"].split("Si\n8")[0]
            + "Si\n33\nDirect\n"
            + "\n".join(f"{i % 4 / 4} {i // 4 % 4 / 4} {i // 16 / 4}" for i in range(33))
        )
    elif change == "spin":
        s["multiplicity"] = 3
    elif change == "solvent":
        payload["solvent"] = "水"
    project = submit(c, "/api/projects", **payload)
    base = "/api/projects/" + project["id"]
    submit(c, base + "/select", **ARGS)
    assert c.post(base + PREFIX + "preview", json=ARGS).status_code == 409


@pytest.mark.parametrize("action", ["preview", "inputs", "run", "cancel", "result", "download"])
def test_grid_api_locked(service, action):
    c, base, _ = start(service, "poscar", PLAN)
    path = base + PREFIX + action
    for kwargs, status in [
        ({"headers": {"Origin": "null"}, "json": ARGS}, 403),
        ({"headers": {"X-MolWeave-Token": ""}, "json": ARGS}, 403),
        ({"params": {"path": "abc"}, "json": ARGS}, 422),
        ({"headers": {"Authorization": "Bearer TEST-ONLY"}, "json": ARGS}, 422),
        ({"headers": {"X-Api-Key": "TEST-ONLY"}, "json": ARGS}, 422),
        ({"json": {**ARGS, "CUTOFF": 400, "input": "/tmp/TEST-ONLY"}}, 422),
        ({"json": {**ARGS, "cmd": "x" * 4096}}, 413),
        (
            {
                "content": b'{"plan_id":"cp2k-pbe","plan_id":"cp2k-pbe"}',
                "headers": {"content-type": "application/json"},
            },
            422,
        ),
    ]:
        response = c.post(path, **kwargs)
        assert response.status_code == status and "TEST-ONLY" not in response.text
    assert c.get(path).status_code == 405


def test_bound_once_only_and_recheck_data(service, fake, tmp_path, monkeypatch):
    c, base, p = start(service, "poscar", PLAN)
    _, other, _ = start(service, "poscar", PLAN)
    args = {**ticket(c, base), "consent": True}
    assert c.post(other + PREFIX + "run", json=args).status_code == 409
    assert c.post(base + PREFIX + "run", json=args).status_code == 409
    args = ticket(c, base)
    assert c.post(base + PREFIX + "run", json=args).status_code == 403
    assert c.post(base + PREFIX + "run", json={**args, "consent": 1}).status_code == 422
    assert (
        c.post(base + PREFIX + "run", json={**args, "consent": True, "plan_id": D3}).status_code == 409
    )
    (tmp_path / "test data" / "GTH_POTENTIALS").write_bytes(b"SYNTHETIC CHANGE")
    assert c.post(base + PREFIX + "run", json={**args, "consent": True}).status_code == 409
    monkeypatch.setattr(Previews, "TTL", 0)
    args = ticket(c, base)
    assert c.post(base + PREFIX + "run", json={**args, "consent": True}).status_code == 409
    assert not fake and c.get(base).json() == p


@pytest.mark.parametrize("plan", [PLAN, D3])
def test_replay_without_engine_and_preserve_single_point(service, fake, plan, monkeypatch, tmp_path):
    c, base, p = start(service, "poscar", plan)
    args = ticket(c, base, plan)
    decks = zip_files(c.post(base + PREFIX + "inputs", json=args))
    job = submit(c, base + PREFIX + "run", **args, consent=True)
    wait(c, job)
    assert c.post(base + PREFIX + "run", json={**args, "consent": True}).status_code == 409
    assert len(set(fake)) == 4 and all(not work.exists() for work in fake)
    view, download = read(c, base)
    v = c.get(base).json()
    assert all(v[k] == p[k] for k in p if k != "updated_at")
    assert len(v["grid_runs"]) == 1 and not v["results"]
    assert view["status"] == "success" and len(view["comparisons"]) == 4
    first = view["comparisons"][0]
    assert first["delta_mev_per_atom"] == pytest.approx(-2e-6 * 27211.386245981 / 8)
    assert first["max_force_delta_ev_a"] == pytest.approx(
        1e-8 * 27.211386245981 / 0.529177210544, rel=1e-9
    )
    assert first["element"] == "Si" and first["atom"] == 1
    resp = c.post(base + PREFIX + "download", json=download)
    assert "MolWeave-grid-results.zip" in resp.headers["content-disposition"]
    data = zip_files(resp)
    image = ET.fromstring(data["comparison.svg"])
    assert {x.tag.rsplit("}", 1)[-1] for x in image.iter()} == {
        "svg",
        "title",
        "rect",
        "circle",
        "text",
    }
    assert len(image.findall("{*}circle")) == 8
    text = " ".join(image.itertext())
    assert all(
        k in text
        for k in (
            "A → B",
            "C → D",
            "A → C",
            "B → D",
            "eV/Å",
            "meV",
            "MolWeave",
            view["source_sha256"][:12],
        )
    )
    assert f"{first['max_force_delta_ev_a']:.6g}" in text
    report = json.loads(data["grid.json"])
    manifest = json.loads(data["manifest.json"])
    assert manifest["run"]["engine_fingerprint"] == report["fingerprint"]
    assert manifest["run"]["run_id"] == download["run_id"]
    assert json.loads(data["summary.json"]) == {k: v for k, v in view.items() if k != "snapshot_id"}
    assert len(list(csv.DictReader(io.StringIO(data["force-deltas.csv"].decode())))) == 32
    for label in grid.POINTS:
        assert data[label + "/input.inp"] == decks[label + "/input.inp"]
        assert b"SYNTHETIC TEST ONLY" in data[label + "/output.out"]
    assert not any(
        download["snapshot_id"].encode() in x or p["id"].encode() in x for x in data.values()
    )
    standard = archive(c, base)
    assert "grid_runs" not in json.loads(standard["metadata/project.json"])
    assert not any("grid" in name for name in standard)
    monkeypatch.delenv("MOLWEAVE_CP2K_EXE")
    monkeypatch.delenv("MOLWEAVE_CP2K_DATA")

    def forbid(*args, **kwargs):
        raise AssertionError("readback must not depend on the executable")

    monkeypatch.setattr(solid, "grid_capability", forbid)
    with TestClient(
        create_app(tmp_path), base_url="http://127.0.0.1:8765", client=("127.0.0.1", 4070)
    ) as cold:
        cold.headers["X-MolWeave-Token"] = cold.get("/api/bootstrap").json()["token"]
        assert cold.post(base + PREFIX + "download", json=download).status_code == 409
        again, query = read(cold, base)
        assert again["comparisons"] == view["comparisons"]
        assert cold.post(base + PREFIX + "download", json=query).content == resp.content


def test_cancel_while_running_is_project_scoped_and_stops_following_points(service, fake, monkeypatch):
    c, base, _ = start(service, "poscar", PLAN)
    _, other, _ = start(service, "poscar", PLAN)
    entered = threading.Event()

    def stop(exe, data, work, end, *, cancelled):
        fake.append(work)
        entered.set()
        until = time.monotonic() + 4
        while not cancelled() and time.monotonic() < until:
            time.sleep(0.01)
        return b"SYNTHETIC INTERRUPTED", b"", "取消"

    monkeypatch.setattr(_process, "execute", stop)
    running = run(c, base)
    assert entered.wait(2)
    control = {**ARGS, "job_id": running["id"]}
    assert c.post(other + PREFIX + "cancel", json=control).status_code == 409
    assert c.post(base + PREFIX + "cancel", json={**control, "plan_id": D3}).status_code == 409
    assert c.post(base + "/select", json={"plan_id": D3}).status_code == 409
    assert c.post(base + PREFIX + "preview", json=ARGS).status_code == 409
    assert c.post(base + PREFIX + "cancel", json=control).status_code == 200
    assert "取消" in wait(c, running, "failed")["message"]
    assert c.post(base + PREFIX + "cancel", json=control).status_code == 409
    view, download = read(c, base)
    assert view["status"] == "cancelled" and view["comparisons"] == []
    assert [r["status"] for r in view["points"]] == ["cancelled", "skipped", "skipped", "skipped"]
    data = zip_files(c.post(base + PREFIX + "download", json=download))
    assert data["a/output.out"] == b"SYNTHETIC INTERRUPTED"
    assert len(fake) == 1 and not fake[0].exists()
    assert {"comparisons.csv", "force-deltas.csv", "comparison.svg"}.isdisjoint(data)


def test_cancel_queued_before_first_process_and_release_lock(service, fake, monkeypatch):
    c, base, _ = start(service, "poscar", PLAN)
    _, other, _ = start(service, "poscar", D3)
    entered = threading.Event()
    release = threading.Event()
    execute = _process.execute

    def block(*args, **kw):
        entered.set()
        assert release.wait(5)
        return execute(*args, **kw)

    monkeypatch.setattr(_process, "execute", block)
    first = run(c, base)
    try:
        assert entered.wait(2)
        job = run(c, other, D3)
        assert job["status"] == "queued"
        submit(c, other + PREFIX + "cancel", plan_id=D3, job_id=job["id"])
    finally:
        release.set()
    wait(c, first)
    wait(c, job, "failed")
    assert len(fake) == 4
    assert read(c, other)[0]["status"] == "cancelled"
    assert read(c, base)[0]["status"] == "success"


@pytest.mark.parametrize("failure", ["scf", "force", "cross", "timeout", "config", "error"])
def test_bad_second_point_never_produces_differences(service, fake, monkeypatch, failure):
    c, base, p = start(service, "poscar", PLAN)
    execute = _process.execute

    def fail(exe, data, work, end, *, cancelled):
        log, _, _ = execute(exe, data, work, end, cancelled=cancelled)
        if len(fake) == 2:
            if failure == "scf":
                log = log.replace(b"SCF run converged", b"SCF run NOT converged")
            elif failure == "force":
                log = log.replace(b"FORCES| Atomic forces", b"OMITTED")
            elif failure == "cross":
                log = log.replace(b"mw_s1_pbe_b", b"mw_s1_pbe_a")
            elif failure == "timeout":
                return log, b"", "超时"
            elif failure == "error":
                return log, b"FATAL ERROR", ""
            else:
                (data / "BASIS_MOLOPT").write_text("CHANGED")
        return log, b"", ""

    monkeypatch.setattr(_process, "execute", fail)
    wait(c, run(c, base), "failed")
    view, args = read(c, base)
    assert len(fake) == 2 and view["status"] == "failed" and not view["comparisons"]
    assert [p["status"] for p in view["points"]] == ["success", "failed", "skipped", "skipped"]
    assert all(p["energy_eh"] is None for p in view["points"][1:])
    data = zip_files(c.post(base + PREFIX + "download", json=args))
    assert {"comparisons.csv", "force-deltas.csv", "comparison.svg"}.isdisjoint(data)
    assert "b/output.out" in data and "c/output.out" not in data and "d/input.inp" in data
    assert c.get(base).json()["results"] == p["results"] == []


def test_switch_clears_runs_only_after_confirmation_and_rejects_stale_downloads(
    service, fake, tmp_path
):
    c, base, p = start(service, "poscar", PLAN)
    wait(c, run(c, base))
    view, old = read(c, base)
    wait(c, run(c, base))
    assert c.post(base + PREFIX + "download", json=old).status_code == 409
    newer, new = read(c, base)
    assert newer["run_id"] != view["run_id"] and read(c, base, 1)[0]["run_id"] == view["run_id"]
    assert c.post(base + PREFIX + "download", json=dict(new, run_id=old["run_id"])).status_code == 409
    fork = submit(c, base + "/fork", plan_id=D3)
    assert "grid_runs" not in fork["project"]
    info = submit(c, base + "/select/preview", plan_id=D3)
    assert info["counts"]["grid_runs"] == 2 and info["requires_confirmation"]
    assert "网格" in "".join(info["warnings"])
    old_files = Store(tmp_path).load(p["id"])["grid_runs"]
    changed = reset_plan(c, base, D3)
    assert not changed.get("grid_runs")
    assert all(not (tmp_path / p["id"] / "files" / r["bundle"]).exists() for r in old_files)
    assert c.post(base + PREFIX + "download", json=new).status_code == 409
    assert not submit(c, base + "/select", **ARGS).get("grid_runs")


@pytest.mark.parametrize(
    "target",
    [
        "input",
        "log",
        "csv",
        "receipt",
        "newfile",
        "link",
        "record",
        "metadata",
        "swapped",
        "numeric",
        "missing",
        "fingerprint",
    ],
)
def test_tampering_rejected_before_redisplay_and_download(service, fake, tmp_path, target):
    c, base, p = start(service, "poscar", PLAN)
    wait(c, run(c, base))
    view, args = read(c, base)
    store = Store(tmp_path)
    project = store.load(p["id"])
    record = project["grid_runs"][0]
    folder = store.project_dir(p["id"]) / "files" / record["bundle"]
    document = folder / "receipt.json"
    root = folder / "grid"
    if target == "input":
        f = root / "d/input.inp"
        f.write_bytes(f.read_bytes().replace(b"650", b"651"))
    elif target == "log":
        (root / "b/output.out").write_bytes(b"TAMPER")
    elif target == "csv":
        (root / "points.csv").write_text("TAMPER")
    elif target == "missing":
        (root / "d/forces.csv").unlink()
    elif target == "receipt":
        document.write_bytes(document.read_bytes() + b" ")
    elif target == "newfile":
        (root / "a/other.txt").write_text("UNKNOWN")
    elif target == "link":
        f = root / "a/output.out"
        extra = tmp_path / "copied.out"
        extra.write_bytes(f.read_bytes())
        f.unlink()
        os.link(extra, f)
    elif target == "swapped":
        a, b = root / "a/output.out", root / "b/output.out"
        first = a.read_bytes()
        a.write_bytes(b.read_bytes())
        b.write_bytes(first)
    elif target in {"numeric", "fingerprint"}:
        # Even a rewritten outer digest does not replace recomputation of every table and setting.
        receipt = json.loads(document.read_bytes())
        if target == "numeric":
            f = root / "comparisons.csv"
            raw = f.read_bytes()
            data = raw.replace(b"-0.", b"-9.", 1)
            assert data != raw and len(data) == len(raw)
            f.write_bytes(data)
            receipt["files"][f.name] = sha256(data).hexdigest()
        else:
            receipt["engine_fingerprint"] = "0" * 64
        document.write_bytes(encode(receipt))
        record["sha256"] = sha256(document.read_bytes()).hexdigest()
    elif target == "record":
        record["status"] = "failed"
    else:
        project["structures"][0]["cell"][0][0] += 0.01
    (tmp_path / p["id"] / "project.json").write_bytes(encode(project))
    assert c.post(base + PREFIX + "result", json={**ARGS, "run_id": view["run_id"]}).status_code == 409
    assert c.post(base + PREFIX + "download", json=args).status_code == 409
    assert len(fake) == 4


@pytest.mark.parametrize(
    "target", ["original", "xyz", "deck", "state", "atom", "order", "pbc", "project"]
)
def test_never_start_from_changed_source(service, fake, tmp_path, target):
    c, base, p = start(service, "poscar", PLAN)
    args = ticket(c, base)
    store = Store(tmp_path)
    data = store.load(p["id"])
    st = data["structures"][0]
    if target in {"original", "xyz", "deck"}:
        suffix = {"original": ".poscar", "xyz": ".xyz", "deck": ".inp"}[target]
        f = next(f for f in data["files"] if f["path"].endswith(suffix))
        path = store.file(data, f)
        path.write_bytes(path.read_bytes() + b" ")
        f.update(sha256=sha256(path.read_bytes()).hexdigest(), size=path.stat().st_size)
    elif target == "state":
        data["systems"][0]["charge"] = 1
    elif target == "atom":
        st["atoms"][0]["x"] += 0.1
    elif target == "order":
        st["atoms"].reverse()
    elif target == "project":
        data["updated_at"] = "2020-01-01T00:00:00.000+00:00"
    else:
        st["pbc"][2] = False
    (tmp_path / p["id"] / "project.json").write_bytes(encode(data))
    assert c.post(base + PREFIX + "inputs", json=args).status_code == 409
    assert c.post(base + PREFIX + "run", json={**args, "consent": True}).status_code == 409
    assert not fake


def test_file_quota_is_shared_with_other_bundles(service, fake, tmp_path, monkeypatch):
    c, base, p = start(service, "poscar", PLAN)
    wait(c, run(c, base))
    store = Store(tmp_path)
    record = store.load(p["id"])["grid_runs"][0]
    monkeypatch.setattr(grid, "MAX_FILES", record["count"] + len(p["files"]) + 31)
    v = submit(c, base + PREFIX + "preview", **ARGS)
    assert not v["ready"] and "配额" in v["detail"]
    assert (
        c.post(
            base + PREFIX + "run", json={**ARGS, "preview_id": v["preview_id"], "consent": True}
        ).status_code
        == 409
    )
    assert len(fake) == 4
    assert read(c, base)[0]["status"] == "success"
