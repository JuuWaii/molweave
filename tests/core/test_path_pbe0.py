"""All gradients and RKS records here are synthetic unless explicitly opted into the live test."""

import csv
import io
import json
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient

from molweave import end_replay, metal_pair
from molweave import path_pbe0 as api
from molweave import path_pbe0_runner as calc
from molweave._report_zip import digest
from molweave.compute import _conformer_worker as worker
from molweave.compute import _process, _xtb_pbe0
from molweave.consent import Previews
from molweave.server import create_app
from tests.compute.xtb_pbe0_fixture import transcript
from tests.core.test_path_exchange import exchange, sample
from tests.core.test_path_replay import HEADERS, SHA, pack, unpack

BASE = "/api/path-pbe0/"
PREPARE = "X-MolWeave-Prepare"
PRIVATE = "MUST-NOT-ESCAPE"
ENGINE = (None, "synthetic")


@pytest.fixture(scope="module")
def blob():
    return sample()


def prepare(c, blob, status=200, **headers):
    auth = HEADERS | {SHA: digest(blob), PREPARE: "confirm"}
    r = c.post(api.PREPARE, headers=auth | headers, content=blob)
    assert r.status_code == status, r.text[:150]
    assert r.headers["cache-control"] == "no-store" and PRIVATE not in r.text
    return r.json()


def query(p):
    return {k: p[k] for k in ("task_id", "sha256")}


def grant(p):
    return dict(query(p), preview_id=p["preview_id"], confirmed=True)


def post(c, action, data, status=200):
    r = c.post(BASE + action, json=data)
    assert r.status_code == status, r.content[:150]
    assert r.headers["cache-control"] == "no-store" and PRIVATE.encode() not in r.content
    if status != 200:
        assert set(r.json()) == {"error"}
    elif action == "download":
        assert r.headers["content-type"] == "application/zip"
        assert r.headers["content-disposition"] == 'attachment; filename="MW-path-PBE0.zip"'
        assert r.headers["x-molweave-source-sha256"] == data["sha256"]
        assert r.headers["x-molweave-zip-sha256"] == digest(r.content)
        assert int(r.headers["content-length"]) == len(r.content) <= 2 * 1024**2
        return r.content
    return r.json()


def wait(c, p, state="succeeded", seconds=10):
    limit = time.monotonic() + seconds
    while time.monotonic() < limit:
        v = post(c, "status", query(p))
        if v["status"] not in ("running", "canceling"):
            assert v["status"] == state, v
            return v
        time.sleep(0.04 if seconds == 10 else 0.5)
    pytest.fail("job did not reach a terminal state")


def synthetic(engine, raw, exe, cancelled, deadline):
    assert engine == "pyscf-path-pbe0" and exe is None and not cancelled()
    assert 0 < deadline - time.monotonic() <= 300
    data = worker.validate_path(raw)
    return transcript(data, {"A": -79.0, "peak": -78.8, "B": -79.000000000001}[data["role"]])


@pytest.fixture
def desk(service, monkeypatch):
    monkeypatch.setattr(metal_pair, "installation", lambda: ENGINE)
    monkeypatch.setattr(_xtb_pbe0, "execute_point", synthetic)
    return service[0]


def check_bytes(blob, old, data, v):
    f = unpack(data)
    with ZipFile(io.BytesIO(data)) as z:
        assert len(z.infolist()) == 24 and all(
            i.date_time == (1980, 1, 1, 0, 0, 0) for i in z.infolist()
        )
    assert list(f) == sorted(f)
    manifest = json.loads(f["manifest.json"])
    assert manifest["kind"] == "path-pbe0" and sorted(f) == manifest["files"]
    assert manifest["minima_zip_sha256"] == digest(blob)
    assert manifest["descent_zip_sha256"] == digest(unpack(blob)["source/path-descent.zip"])
    expected = "".join(f"{digest(b)}  {name}\n" for name, b in f.items() if name != "SHA256SUMS")
    assert f["SHA256SUMS"].decode() == expected
    doc = f["report.html"].decode()
    assert "script" not in doc and "href=" not in doc and "src=" not in doc and digest(blob) in doc
    result = v["result"]
    record = json.loads(f["frames.json"])
    assert record["schema"] == "molweave.path-pbe0/1"
    assert all(record[k] == val for k, val in result.items())
    rows = list(csv.DictReader(io.StringIO(f["frames.csv"].decode("utf-8-sig"))))
    assert [r["role"] for r in rows] == ["A", "peak", "B"]
    originals = unpack(old)
    for row, frame in zip(rows, result["frames"], strict=True):
        assert float(row["pbe0_eh"]) == frame["pbe0_eh"]
        assert float(row["energy_eh"]) == frame["energy_eh"]
        for k in ("pbe0", "xtb"):
            key = "energy_eh" if k == "xtb" else "pbe0_eh"
            delta = (frame[key] - result["frames"][0][key]) * 2625.49963948
            assert float(row[k + "_kj_mol"]) == pytest.approx(delta, abs=1e-8)
        assert float(row["shift_kj_mol"]) == pytest.approx(
            frame["pbe0_kj_mol"] - frame["xtb_kj_mol"], abs=1e-10
        )
        role = row["role"]
        xyz = f[role + "/geometry.xyz"]
        assert xyz == originals[role + ".xyz"]
        raw = f[role + "/job.json"]
        job = worker.validate_path(raw)
        assert job["role"] == role and job["source_sha256"] == digest(blob)
        assert job["xyz_sha256"] == digest(xyz) == row["xyz_sha256"]
        assert job["atoms"] == [
            [l.split()[0], list(map(float, l.split()[1:]))] for l in xyz.decode().splitlines()[2:]
        ]
        assert digest(raw) == row["input_sha256"]
        receipt = {n: f[role + "/" + n] for n in ("output.log", "result.json")}
        assert calc._read(raw, receipt)["energy_eh"] == frame["pbe0_eh"]
        for k in ("task_id", "preview_id"):
            assert all(v[k].encode() not in b for b in f.values())


@pytest.mark.parametrize("order", ["AB", "BA"])
def test_real_replay_with_synthetic_scf(desk, blob, order):
    c = desk
    raw = blob if order == "BA" else sample("AB")
    old = exchange(c, raw)
    p = prepare(c, raw)
    assert p["runnable"] and p["assignment"] == order and p["expires_in"] == 600
    assert p["config"]["basis_functions"] == 52 and p["config"]["electrons"] == 24
    assert p["config"]["total_seconds"] == 900 and p["config"]["threads"] == 1
    assert [f["sign"] for f in p["frames"]] == ([1, 0, -1] if order == "BA" else [-1, 0, 1])
    assert post(c, "start", grant(p))["status"] == "running"
    post(c, "start", grant(p), 409)
    assert wait(c, p)["progress"] == {"phase": "audit", "completed": 3}
    v = post(c, "review", query(p))
    r = v["result"]
    assert r["versions"]["numpy"] == "1.synthetic" and r["warnings"]
    assert r["pbe0_order"] == ["B", "A", "peak"]
    assert -1e-8 < r["frames"][-1]["pbe0_kj_mol"] < 0
    data = post(c, "download", grant(v))
    check_bytes(raw, old, data, v)
    post(c, "download", grant(v), 409)
    v2 = post(c, "review", query(p))
    assert post(c, "download", grant(v2)) == data
    v3 = post(c, "review", query(p))
    post(c, "forget", query(v))
    post(c, "download", grant(v3), 409)
    post(c, "status", query(p), 409)
    assert c.get("/api/bootstrap").json()["projects"] == []


def test_no_solver_and_no_launch_by_reading(desk, blob, monkeypatch):
    calls = []
    monkeypatch.setattr(metal_pair, "installation", lambda: calls.append(True))

    def deny(*a, **kw):
        pytest.fail("no computation or ticket permitted")

    monkeypatch.setattr(_process, "execute", deny)
    monkeypatch.setattr(Previews, "issue", deny)
    assert desk.post(end_replay.ROUTE, content=blob, headers=HEADERS).status_code == 200
    exchange(desk, blob)
    assert not calls
    p = prepare(desk, blob)
    assert calls == [True] and not p["runnable"] and p["reason"] and p["expires_in"] == 0
    assert p["task_id"] is p["preview_id"] is None
    post(desk, "start", dict(grant(p), task_id="a" * 32, preview_id="b" * 32), 409)


def test_bound_upload_and_nested_checks(desk, blob):
    assert desk.post(api.PREPARE, content=blob, headers=HEADERS).status_code == 422
    for h in (
        {SHA: "bad"},
        {PREPARE: "true"},
        {"X-MolWeave-Check": "no"},
        {"X-MolWeave-Export": "confirm"},
        {"X-MolWeave-Coords": "1"},
        {"Authorization": "1"},
    ):
        prepare(desk, blob, 422, **h)
    prepare(desk, blob, 403, **{"X-MolWeave-Token": "wrong"})
    prepare(desk, blob, 409, **{SHA: "0" * 64})
    prepare(desk, blob, 413, **{"Content-Length": str(end_replay.MAX_UPLOAD + 1)})
    prepare(desk, blob, 415, **{"Content-Type": "application/json"})
    prepare(desk, sample("AA"), 422)
    prepare(desk, sample(first=40), 422)
    changed = unpack(blob)
    changed["review.json"] = changed["review.json"].replace(
        b'"both_positive": true', b'"both_positive": false'
    )
    assert changed["review.json"] != unpack(blob)["review.json"]
    prepare(desk, pack(changed), 422)
    prepare(desk, pack(dict(changed, **{"extra.py": PRIVATE.encode()})), 422)
    assert prepare(desk, blob)["runnable"]


def test_invalid_parameters_consent_and_mutation(desk, blob, monkeypatch):
    p = prepare(desk, blob)
    for key in ("energy", "basis", "atoms", "path", "command", "route", "worker"):
        post(desk, "status", dict(query(p), **{key: PRIVATE}), 422)
    assert desk.post(BASE + "start", json={"path": "X" * 1024}).status_code == 413
    post(desk, "start", dict(grant(p), confirmed=False), 403)
    post(desk, "start", grant(p), 409)
    p = prepare(desk, blob)
    post(desk, "start", dict(grant(p), confirmed=1), 422)
    post(desk, "start", grant(p), 409)
    p = prepare(desk, blob)
    post(desk, "start", dict(grant(p), sha256="a" * 64), 409)
    post(desk, "start", grant(p), 409)
    p = prepare(desk, blob)
    post(desk, "forget", query(p))
    post(desk, "start", grant(p), 409)
    p = prepare(desk, blob)
    monkeypatch.setattr(metal_pair, "installation", lambda: (None, "changed"))
    post(desk, "start", grant(p), 409)


def test_single_use_under_contention_and_swapped_tickets(desk, blob):
    a, b = prepare(desk, blob), prepare(desk, blob)
    post(desk, "start", dict(grant(b), task_id=a["task_id"]), 409)
    post(desk, "start", grant(b), 409)

    def twice(name, p):
        with ThreadPoolExecutor(2) as pool:
            states = pool.map(lambda _: desk.post(BASE + name, json=grant(p)).status_code, range(2))
            assert sorted(states) == [200, 409]

    twice("start", a)
    wait(desk, a)
    v = post(desk, "review", query(a))
    v2 = post(desk, "review", query(a))
    post(desk, "download", grant(v), 409)
    twice("download", v2)
    post(desk, "start", grant(post(desk, "review", query(a))), 409)
    post(desk, "download", grant(prepare(desk, blob)), 409)


@pytest.mark.parametrize("failure", ["scf", "engine", "timeout", "invalid", "corrupt", "wrong_role"])
def test_no_partial_results(desk, blob, monkeypatch, failure):
    saved = []

    def fail(*args):
        ok, receipt = synthetic(*args)
        if not saved:
            saved.append(receipt)
            return ok, receipt
        if failure == "corrupt":
            receipt["output.log"] += PRIVATE.encode()
            return ok, receipt
        if failure == "wrong_role":
            return ok, saved[0]
        return failure, {}

    monkeypatch.setattr(_xtb_pbe0, "execute_point", fail)
    p = prepare(desk, blob)
    post(desk, "start", grant(p))
    t = wait(desk, p, "failed")
    assert t["progress"] == {"phase": "peak", "completed": 1}
    assert "frames" not in t
    post(desk, "review", query(p), 409)
    post(desk, "download", grant(p), 409)


def test_cancel_forget_race_busy_retry(desk, blob, monkeypatch):
    entered, stopped = threading.Event(), threading.Event()

    def hold(engine, raw, exe, cancelled, deadline):
        entered.set()
        for _ in range(1000):
            if cancelled():
                stopped.set()
                return "cancelled", {}
            time.sleep(0.01)
        raise RuntimeError(PRIVATE)

    monkeypatch.setattr(_xtb_pbe0, "execute_point", hold)
    p, q = prepare(desk, blob), prepare(desk, blob)
    post(desk, "start", grant(p))
    assert entered.wait(3)
    post(desk, "start", grant(q), 409)
    post(desk, "review", query(p), 409)
    assert post(desk, "cancel", query(p))["status"] == "canceling"
    assert stopped.wait(3)
    wait(desk, p, "canceled")
    post(desk, "review", query(p), 409)
    entered.clear()
    stopped.clear()
    other = prepare(desk, blob)
    post(desk, "start", grant(other))
    assert entered.wait(3)
    post(desk, "forget", query(other))
    assert stopped.wait(3)
    post(desk, "review", query(other), 409)
    monkeypatch.setattr(_xtb_pbe0, "execute_point", synthetic)
    retry = prepare(desk, blob)
    post(desk, "start", grant(retry))
    wait(desk, retry)


def test_expiry_reboot_tamper(desk, blob, tmp_path, monkeypatch):
    tasks = []
    old = api.Task.__init__

    def capture(self, *args):
        old(self, *args)
        tasks.append(self)

    monkeypatch.setattr(api.Task, "__init__", capture)
    p = prepare(desk, blob)
    tasks[-1].expires = 0
    post(desk, "start", grant(p), 409)
    p = prepare(desk, blob)
    tasks[-1].plan.view["frames"].reverse()
    post(desk, "start", grant(p), 409)
    p = prepare(desk, blob)
    post(desk, "start", grant(p))
    wait(desk, p)
    v = post(desk, "review", query(p))
    with TestClient(
        create_app(tmp_path / "new"), base_url="http://127.0.0.1:8765", client=("127.0.0.1", 4123)
    ) as other:
        other.headers["X-MolWeave-Token"] = other.get("/api/bootstrap").json()["token"]
        for action in ("review", "status", "download", "start"):
            post(other, action, grant(v) if action in ("download", "start") else query(p), 409)
    tasks[-1].evidence[0]["result.json"] += b" "
    post(desk, "download", grant(v), 409)
    post(desk, "review", query(p), 409)


@pytest.mark.skipif(
    os.getenv("MOLWEAVE_TEST_PYSCF") != "1" or not os.getenv("MOLWEAVE_PATH_MINIMA"),
    reason="Opt-in real local PySCF and an independently supplied original minima ZIP",
)
def test_live_three_points(service):
    c = service[0]
    raw = Path(os.environ["MOLWEAVE_PATH_MINIMA"]).read_bytes()
    p = prepare(c, raw)
    assert p["runnable"]
    post(c, "start", grant(p))
    wait(c, p, seconds=920)
    v = post(c, "review", query(p))
    assert "synthetic" not in str(v["result"]["versions"])
    check_bytes(raw, exchange(c, raw), post(c, "download", grant(v)), v)


def test_cancel_can_arrive_before_start_and_spares_another_tab(desk, blob, monkeypatch):
    monkeypatch.setattr(api, "CAPACITY", 2)
    a, b = prepare(desk, blob), prepare(desk, blob)
    prepare(desk, blob, 409)
    canceled = post(desk, "cancel", query(a))
    assert canceled["status"] == "canceled" and not canceled["progress"]["completed"]
    post(desk, "start", grant(a), 409)
    post(desk, "start", grant(b))
    wait(desk, b)
    # The preview of an unrelated operation cannot supply a download permission.
    third = prepare(desk, blob)
    v = post(desk, "review", query(b))
    post(desk, "download", dict(grant(v), preview_id=third["preview_id"]), 409)
    post(desk, "download", dict(grant(v), confirmed=False), 403)
    post(desk, "download", grant(v), 409)
    post(desk, "download", grant(post(desk, "review", query(b))))


def test_save_expiry_and_changed_environment_between_points(desk, blob, monkeypatch):
    installed = [ENGINE]
    tasks = []
    old = api.Task.__init__

    def capture(self, *args):
        old(self, *args)
        tasks.append(self)

    def change(*args):
        installed[0] = None
        return synthetic(*args)

    monkeypatch.setattr(api.Task, "__init__", capture)
    monkeypatch.setattr(metal_pair, "installation", lambda: installed[0])
    monkeypatch.setattr(_xtb_pbe0, "execute_point", change)
    p = prepare(desk, blob)
    post(desk, "start", grant(p))
    assert wait(desk, p, "failed")["progress"]["completed"] == 1
    post(desk, "review", query(p), 409)
    installed[0] = ENGINE
    monkeypatch.setattr(_xtb_pbe0, "execute_point", synthetic)
    p = prepare(desk, blob)
    post(desk, "start", grant(p))
    wait(desk, p)
    tasks[-1].expires = time.monotonic() + 40
    v = post(desk, "review", query(p))
    assert 0 < v["expires_in"] <= 40
    tasks[-1].expires = 0
    post(desk, "download", grant(v), 409)
    post(desk, "review", query(p), 409)
