"""Local release uses two live parent computations. Only the opt-in test launches tblite."""

import csv
import io
import json
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from zipfile import ZipFile

import numpy as np
import pytest
from fastapi.testclient import TestClient

from molweave import path_descent as api
from molweave import path_geometry, path_neb
from molweave.compute import _process
from molweave.consent import Previews
from molweave.server import create_app
from tests.compute.test_curvature import changed, synthetic
from tests.compute.test_descent import synthetic_release
from tests.core import test_path_curvature as pc
from tests.core import test_path_neb as pn
from tests.core import test_path_seed as ps
from tests.core.test_isotopes import _project_files

model = pc.model
projects = ps.projects
ROOT = "/api/path-descent/"


@pytest.fixture
def engine(model, monkeypatch):
    old = _process.execute

    def worker(name, exe, work, deadline, *, cancelled):
        if name != "xtb-descent":
            return old(name, exe, work, deadline, cancelled=cancelled)
        job = json.loads((work / "job.json").read_bytes())
        assert 0 < deadline - time.monotonic() <= 600 and not cancelled()
        assert job["task"] == "path-descent" and job["precision"] == "tight"
        model.append(job["sign"])
        log = synthetic_release(job)
        (work / "stdout.txt").write_bytes(log)
        assert not cancelled()
        return log, b"", ""

    monkeypatch.setattr(_process, "execute", worker)
    return model


def post(c, action, data, status=200):
    r = c.post(ROOT + action, json=data)
    assert r.status_code == status, r.text[:180]
    assert r.headers["cache-control"] == "no-store" and b"LOCAL-PRIVATE" not in r.content
    if status != 200:
        assert set(r.json()) == {"error"}
    elif action == "download":
        assert r.headers["content-disposition"].endswith('filename="MolWeave-path-descent.zip"')
        return r.content
    return r.json()


def prepare(c, source=None):
    req, _, old = pc.prepare(c, source)
    args, peak, save = pc.run(c, req)
    return dict(req, curvature_task_id=args["task_id"]), peak, old, save


def permit(c, q):
    v = post(c, "prepare", q)
    assert v["runnable"] and 0 < v["expires_in"] <= 600
    cfg = v["config"]
    assert cfg["timeout_s"] == 600 and cfg["threads"] == 1
    assert cfg["max_evaluations"] == 962 and cfg["images"] == q["input"]["images"]
    return dict(q, preview_id=v["preview_id"], confirmed=True)


def wait(c, tid):
    end = time.monotonic() + 30
    while time.monotonic() < end:
        state = post(c, "status", {"task_id": tid})
        if state["status"] not in ("running", "canceling"):
            return state
        time.sleep(0.02)
    pytest.fail("release worker hung")


def run(c, q):
    req = permit(c, q)
    tid = post(c, "start", req)["task_id"]
    done = wait(c, tid)
    assert done["status"] == "succeeded", done
    query = dict(q, task_id=tid)
    view = post(c, "review", query)
    result = view["result"]
    assert done["progress"]["phase"] == "audit"
    assert done["progress"]["evaluations"] == result["evaluations"]
    return query, result, dict(query, confirmed=True, preview_id=view["preview_id"])


def check_zip(blob, r, peak, save):
    with ZipFile(io.BytesIO(blob)) as z:
        assert z.testzip() is None
        data = {k: z.read(k) for k in z.namelist()}
    hashes = {k: v for v, k in (s.split("  ") for s in data["SHA256SUMS"].decode().splitlines())}
    assert hashes == {k: sha256(v).hexdigest() for k, v in data.items() if k != "SHA256SUMS"}
    manifest = json.loads(data["manifest.json"])
    assert set(manifest["files"]) == set(data) and manifest["matched"] is r["matched"]
    for filename, key in (
        ("neb/events.jsonl", "neb"),
        ("curvature/events.jsonl", "curvature"),
        ("curvature/probes.jsonl", "probe"),
    ):
        assert hashes[filename] == r["config"][key + "_log_sha256"]
    parsed = json.loads(data["review.json"])
    assert (
        parsed["schema"] == "molweave.path-descent/1"
        and parsed["result"] == r
        and parsed["peak"] == peak
    )
    assert "IRC" in data["report.html"].decode() and r["verdict"] in data["report.html"].decode()
    combined = b"".join(data.values())
    for v in [
        "LOCAL-PRIVATE",
        "/Users/",
        "<script",
        *[v for k, v in save.items() if k.endswith("_id")],
    ]:
        assert v.encode() not in combined
    rows = list(csv.DictReader(io.StringIO(data["energies.csv"].decode("utf-8-sig"))))
    assert len(rows) == r["evaluations"]
    assert len(list(csv.DictReader(io.StringIO(data["comparisons.csv"].decode("utf-8-sig"))))) == 4
    for i, folder in enumerate(("negative", "positive")):
        side = r["sides"][i]
        numeric = [row for row in rows if row["side"] == folder]
        assert [int(row["evaluation"]) for row in numeric] == list(range(1, side["evaluations"] + 1))
        assert [float(row["energy_eh"]) for row in numeric if row["event"] == "step"] == [
            frame["energy_eh"] for frame in side["trajectory"]
        ]
        assert hashes[folder + "/job.json"] == side["input_sha256"]
        assert hashes[folder + "/events.jsonl"] == side["log_sha256"]
        assert data[folder + "/trajectory.xyz"].decode() == "".join(
            path_geometry.coordinates(f["atoms"]) for f in side["trajectory"]
        )
        assert side["trajectory"][0]["atoms"] == peak["sides"][i]["atoms"]


def test_own_grants_no_injection_disable_and_revoke(service, engine, tmp_path, monkeypatch):
    c = service[0]
    before = _project_files(tmp_path)
    q, _, neb, peak = prepare(c, ps.XYZ)
    for k in (
        "energy_eh",
        "sign",
        "probe",
        "config",
        "job",
        "gradient",
        "path",
        "positions_angstrom",
        "method",
        "zip",
    ):
        post(c, "prepare", dict(q, **{k: "LOCAL-PRIVATE"}), 422)
    post(c, "prepare", dict(q, input=dict(q["input"], mapping_confirmed=False)), 403)
    post(c, "prepare", dict(q, input=dict(q["input"], images=5)), 409)
    post(c, "prepare", dict(q, curvature_task_id=q["neb_task_id"]), 409)
    for header in ("X-MolWeave-Token", "Origin"):
        assert c.post(ROOT + "prepare", json=q, headers={header: "LOCAL-PRIVATE"}).status_code == 403
    assert c.post(ROOT + "prepare?x=1", json=q).status_code == 422
    post(c, "start", dict(q, preview_id=peak["preview_id"], confirmed=True), 409)
    auth = permit(c, q)
    post(c, "start", dict(auth, confirmed=False), 403)
    post(c, "start", auth, 409)
    auth = permit(c, q)
    post(c, "revoke", {"preview_id": auth["preview_id"]})
    post(c, "start", auth, 409)
    auth = permit(c, q)
    now = time.monotonic()
    with monkeypatch.context() as patch:
        patch.setattr(
            "molweave.consent.time", type("Clock", (), {"monotonic": lambda: now + Previews.TTL + 1})
        )
        post(c, "start", auth, 409)
    auth = permit(c, q)
    monkeypatch.delenv("MOLWEAVE_XTB_PYTHON")
    disabled = post(c, "prepare", q)
    assert not disabled["runnable"] and disabled["preview_id"] is None and disabled["reason"]
    post(c, "start", auth, 409)
    assert pn.post(c, "download", neb)
    assert pc.post(c, "download", peak)
    assert engine == ["xtb-neb", "xtb-frequencies", "xtb-peak"]
    assert _project_files(tmp_path) == before


def test_two_real_service_instances_and_synthetic_trial_zip(service, engine, tmp_path, monkeypatch):
    c = service[0]
    q, peak, _, _ = prepare(c, ps.XYZ)
    query, r, save = run(c, q)
    assert engine[-2:] == [-1, 1] and r["evaluations"] == 6
    assert not r["matched"] and r["reasons"]
    other, _, _, _ = prepare(c, ps.XYZ)
    post(c, "review", dict(other, task_id=query["task_id"]), 409)
    post(c, "review", dict(query, neb_task_id=other["neb_task_id"]), 409)
    post(c, "start", dict(permit(c, q), curvature_task_id=other["curvature_task_id"]), 409)
    post(c, "status", {"task_id": q["curvature_task_id"]}, 409)
    pc.post(c, "cancel", {"task_id": query["task_id"]}, 409)
    auth = permit(c, q)
    monkeypatch.delenv("MOLWEAVE_XTB_PYTHON")
    with TestClient(
        create_app(tmp_path), base_url="http://127.0.0.1:8765", client=("127.0.0.1", 4071)
    ) as second:
        second.headers["X-MolWeave-Token"] = second.get("/api/bootstrap").json()["token"]
        for action, p in (("prepare", q), ("start", auth), ("review", query), ("download", save)):
            post(second, action, p, 409)
    post(c, "download", dict(save, confirmed=False), 403)
    post(c, "download", save, 409)
    save.update(preview_id=post(c, "review", query)["preview_id"])
    check_zip(post(c, "download", save), r, peak, save)
    post(c, "download", save, 409)
    assert engine.count(1) == engine.count(-1) == 1


def test_reject_non_candidate_without_blocking_peak_report(service, engine, monkeypatch):
    c = service[0]
    original = _process.execute

    def multiple(name, exe, work, *a, **k):
        if name == "xtb-frequencies":
            return synthetic(json.loads((work / "job.json").read_bytes()), second=-300), b"", ""
        return original(name, exe, work, *a, **k)

    monkeypatch.setattr(_process, "execute", multiple)
    q, peak, _, save = prepare(c)
    assert not peak["candidate"] and not peak["sides"]
    assert "曲率" in post(c, "prepare", q, 422)["error"]
    assert pc.post(c, "download", save) and engine == ["xtb-neb"]


def test_cancel_second_side_retry_and_close_during_download(service, engine, monkeypatch):
    c = service[0]
    q, *_ = prepare(c)
    old = _process.execute
    entered, release = threading.Event(), threading.Event()

    def hold(name, exe, work, deadline, *, cancelled):
        if json.loads((work / "job.json").read_bytes())["sign"] == 1:
            entered.set()
            assert release.wait(10)
            assert cancelled()
            return b"", b"", "已取消"
        return old(name, exe, work, deadline, cancelled=cancelled)

    auth = permit(c, q)
    with monkeypatch.context() as patch:
        patch.setattr(_process, "execute", hold)
        try:
            tid = post(c, "start", auth)["task_id"]
            assert entered.wait(10)
            post(c, "start", auth, 409)
            post(c, "start", permit(c, q), 409)
            assert post(c, "cancel", {"task_id": tid})["status"] == "canceling"
        finally:
            release.set()
        assert wait(c, tid)["status"] == "canceled"
        post(c, "review", dict(q, task_id=tid), 409)
    query, r, save = run(c, q)
    original = api.path_descent_report.archive
    entered.clear()
    release.clear()

    def delayed(*args):
        data = original(*args)
        entered.set()
        assert release.wait(10)
        return data

    monkeypatch.setattr(api.path_descent_report, "archive", delayed)
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(post, c, "download", save, 409)
        try:
            assert entered.wait(10)
            post(c, "revoke", {"preview_id": save["preview_id"]})
        finally:
            release.set()
        future.result()
    assert post(c, "review", query)["result"] == r


def test_replay_all_three_stages_reject_swapped_and_expired(service, engine, monkeypatch):
    c = service[0]
    items = []
    original = path_neb.Registry.submit

    def capture(reg, record, *args):
        items.append(record)
        return original(reg, record, *args)

    monkeypatch.setattr(path_neb.Registry, "submit", capture)
    q, *_ = prepare(c)
    query, _, save = run(c, q)
    path, peak, child = items
    sources = [item.data for item in items]
    logs, seal = child.data
    child.data = (logs[::-1], seal)
    post(c, "download", save, 409)
    child.data = sources[2]
    post(c, "download", save, 409)
    logs, seal = peak.data
    peak.data = ((logs[0], changed(logs[1], 2, energy_eh=-8)), seal)
    post(c, "review", query, 409)
    post(c, "prepare", q, 409)
    peak.data = sources[1]
    result, trace, raw, _ = path.data
    bad = dict(result, peak_index=2, climb_index=2, peaks=[2])
    path.data = (bad, trace, raw, path_neb._digest((bad, trace)))
    post(c, "prepare", q, 409)
    path.data = sources[0]
    auth = permit(c, q)
    peak.expires = time.monotonic() - 1
    post(c, "start", auth, 409)
    post(c, "review", query, 409)
    assert peak.data is None
    child.expires = time.monotonic() - 1
    post(c, "status", {"task_id": query["task_id"]}, 409)
    assert child.data is None


def test_worker_failure_and_recovery(service, engine, monkeypatch):
    c = service[0]
    q, *_ = prepare(c)
    old = _process.execute
    for mode in ("timeout", "job", "short", "first"):

        def broken(name, exe, work, *args, mode=mode, **kw):
            log, diag, _ = old(name, exe, work, *args, **kw)
            if mode == "timeout":
                return b"", b"", "任务运行超时"
            if mode == "job":
                (work / "job.json").write_bytes(b"{}")
            if mode == "first":
                job = json.loads((work / "job.json").read_bytes())
                log = synthetic_release(job, bad_probe=True)
            return (log[:-12] if mode == "short" else log), diag, ""

        monkeypatch.setattr(_process, "execute", broken)
        tid = post(c, "start", permit(c, q))["task_id"]
        state = wait(c, tid)
        assert state["status"] == "failed"
        assert ("超时" if mode == "timeout" else "首点" if mode == "first" else "不完整") in state[
            "message"
        ]
        post(c, "review", dict(q, task_id=tid), 409)
    monkeypatch.setattr(_process, "execute", old)
    assert run(c, q)[1]["evaluations"] == 6


def test_archive_rechecks_both_projects(projects, engine, monkeypatch, tmp_path):
    pair, source = projects
    c = pair.c
    before = _project_files(tmp_path)
    q, *_ = prepare(c, source)
    query, _, save = run(c, q)
    auth = permit(c, q)
    first = next(pair.a.rglob("s1-xtb-frequencies-hessian.json"))
    a = first.read_bytes()
    first.write_bytes(a + b"?")
    post(c, "start", auth, 409)
    post(c, "review", query, 409)
    first.write_bytes(a)
    post(c, "start", auth, 409)
    second = next(pair.b.rglob("relaxed.xyz"))
    b = second.read_bytes()
    old = api.path_descent_report.archive

    def changed_source(*args):
        data = old(*args)
        second.write_bytes(b + b"!")
        return data

    monkeypatch.setattr(api.path_descent_report, "archive", changed_source)
    post(c, "download", save, 409)
    second.write_bytes(b)
    post(c, "download", save, 409)
    assert _project_files(tmp_path) == before


@pytest.mark.skipif(os.getenv("MOLWEAVE_TEST_XTB") != "1", reason="两种顺序的甲酸路径实算须显式选择")
def test_live_formic_acid_both_orders(service):
    c = service[0]
    a, b = path_geometry.EXAMPLE
    originals = []
    for x, y, direction in ((a, b, "positive"), (b, a, "negative")):
        q = ps.prepare(c, {"kind": "xyz", "a": x, "b": y})
        q["direction"] = direction
        _, neb = pn.run(c, q)
        args, peak, _ = pc.run(c, {"input": q, "neb_task_id": neb["task_id"]})
        req = {"input": q, "neb_task_id": neb["task_id"], "curvature_task_id": args["task_id"]}
        _, result, save = run(c, req)
        assert result["matched"] and result["assignment"] in ("AB", "BA")
        ordered = {}
        for i, side in enumerate(result["sides"]):
            label = result["assignment"][i]
            assert side["converged"] and side["trajectory"][-1]["max_force_eh_bohr"] <= 1e-5
            assert side["trajectory"][0]["energy_eh"] == pytest.approx(
                peak["sides"][i]["energy_eh"], abs=1e-9, rel=0
            )
            assert side["trajectory"][-1]["delta_kj_mol"] < side["trajectory"][0]["delta_kj_mol"] < 0
            assert [f["endpoint"] for f in side["comparisons"] if f["similar"]] == [label]
            ordered[label] = side["trajectory"][-1]["energy_eh"]
        originals.append([ordered["A"], ordered["B"]])
        check_zip(post(c, "download", save), result, peak, save)
    np.testing.assert_allclose(originals[0], originals[1][::-1], rtol=0, atol=1e-7)
