"""Full local HTTP chain. Only the explicitly gated test uses the real calculator."""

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

from molweave import __version__, end_replay, path_geometry, path_minima, path_neb, path_replay
from molweave.compute import _process
from molweave.consent import Previews
from molweave.server import create_app
from tests.compute.test_minima import quadratic_log
from tests.core import test_path_descent as pd

model = pd.model
engine = pd.engine
projects = pd.projects
ROOT = "/api/path-minima/"


def post(c, action, q, status=200):
    r = c.post(ROOT + action, json=q)
    assert r.status_code == status, r.text[:180]
    assert r.headers["cache-control"] == "no-store"
    if status != 200:
        assert set(r.json()) == {"error"}
    elif action == "download":
        assert r.headers["content-disposition"].endswith('filename="MolWeave-path-minima.zip"')
        return r.content
    return r.json()


def prepare(c, source=None):
    req, *_ = pd.prepare(c, source)
    query, descent, save = pd.run(c, req)
    return dict(req, descent_task_id=query["task_id"]), descent, save


def permit(c, req):
    view = post(c, "prepare", req)
    assert view["runnable"] and 0 < view["expires_in"] <= 600
    cfg = view["config"]
    assert cfg["max_evaluations"] == 122 and cfg["timeout_s"] == 600
    assert cfg["steps_angstrom"] == [0.005, 0.01] and cfg["max_force_eh_bohr"] == 1e-5
    return dict(req, confirmed=True, preview_id=view["preview_id"])


def wait(c, tid):
    deadline = time.monotonic() + 45
    while time.monotonic() < deadline:
        row = post(c, "status", {"task_id": tid})
        if row["status"] not in ("running", "canceling"):
            return row
        time.sleep(0.02)
    pytest.fail("frequency worker hung")


def run(c, req):
    ticket = permit(c, req)
    tid = post(c, "start", ticket)["task_id"]
    row = wait(c, tid)
    assert row["status"] == "succeeded", row
    assert row["progress"] == {"phase": "audit", "evaluations": 122, "side_evaluations": 0}
    query = dict(req, task_id=tid)
    review = post(c, "review", query)
    return query, review["result"], dict(query, confirmed=True, preview_id=review["preview_id"])


def check_zip(blob, result, save, descent):
    received = end_replay.check(io.BytesIO(blob))
    assert received["result"] == result and received["descent"]["result"] == descent
    with ZipFile(io.BytesIO(blob)) as z:
        manifest = json.loads(z.read("manifest.json"))
        assert manifest["kind"] == "path-minima" and manifest["version"] == __version__
        assert sorted(z.namelist()) == manifest["files"]
        for line in z.read("SHA256SUMS").decode().splitlines():
            digest, name = line.split("  ")
            assert sha256(z.read(name)).hexdigest() == digest
        for name in z.namelist():
            for sensitive in [
                save["preview_id"],
                save["task_id"],
                save["descent_task_id"],
                "LOCAL-PRIVATE",
            ]:
                assert sensitive.encode() not in z.read(name)
        nested = z.read("source/path-descent.zip")
        assert sha256(nested).hexdigest() == manifest["descent_zip_sha256"]
        assert path_replay.check(io.BytesIO(nested))["result"] == descent
        assert json.loads(z.read("review.json"))["result"] == result
        for folder, side in zip(("negative", "positive"), result["sides"], strict=True):
            assert z.read(folder + "/end.xyz").decode() == path_geometry.coordinates(side["atoms"])
            assert sha256(z.read(folder + "/job.json")).hexdigest() == side["input_sha256"]
            assert sha256(z.read(folder + "/events.jsonl")).hexdigest() == side["log_sha256"]
            h = json.loads(z.read(folder + "/hessian.json"))
            assert len(h["stencils"]) == 2 and h["masses_amu"] == result["masses_amu"]
            assert h["projection"]["rigid_modes"] == 6
            assert [s["frequencies_cm1"][0] for s in h["stencils"]] == side["lowest_cm1"]
        report = z.read("report.html").decode()
        assert "<script" not in report and "IRC" in report and result["verdict"] in report
        assert result["sides"][1]["verdict"] in report
        for name, count in [("summary", 2), ("modes", 18)]:
            rows = list(csv.DictReader(io.StringIO(z.read(name + ".csv").decode("utf-8-sig"))))
            assert len(rows) == count


@pytest.mark.skipif(os.getenv("MOLWEAVE_TEST_XTB") != "1", reason="甲酸双向四阶段实算须显式启用")
def test_live_formic_acid_both_orders(service):
    from tests.core import test_path_exchange as handoff

    c = service[0]
    a, b = path_geometry.EXAMPLE
    both = []
    for x, y, direction in ((a, b, "positive"), (b, a, "negative")):
        q = pd.ps.prepare(c, {"kind": "xyz", "a": x, "b": y})
        q["direction"] = direction
        _, neb = pd.pn.run(c, q)
        args, peak, _ = pd.pc.run(c, {"input": q, "neb_task_id": neb["task_id"]})
        assert peak["candidate"]
        req = {"input": q, "neb_task_id": neb["task_id"], "curvature_task_id": args["task_id"]}
        ds, descent, _ = pd.run(c, req)
        query, r, save = run(c, dict(req, descent_task_id=ds["task_id"]))
        assert r["matched"] and r["assignment"] == descent["assignment"]
        assert r["both_positive"] and r["evaluations"] == 122
        ordered = {}
        for s, d in zip(r["sides"], descent["sides"], strict=True):
            assert s["step"] == d["steps"] and s["atoms"] == d["trajectory"][-1]["atoms"]
            assert s["status"] == "positive" and s["max_force_eh_bohr"] <= 1e-5
            ordered[s["reference"]] = s["lowest_cm1"]
            print(
                direction,
                s["sign"],
                s["reference"],
                s["step"],
                s["energy_eh"],
                s["max_force_eh_bohr"],
                s["lowest_cm1"],
                min(m["overlap"] for m in s["modes"]),
            )
        both.append([ordered["A"], ordered["B"]])
        blob = post(c, "download", save)
        print(r["versions"], "zip size", len(blob))
        check_zip(blob, r, save, descent)
        # Exercise the actual download handlers on two different DOS ZIP
        # times, without changing clocks or consuming a grant twice.
        landing = pd.post(
            c,
            "download",
            {**ds, "confirmed": True, "preview_id": pd.post(c, "review", ds)["preview_id"]},
        )
        assert landing == handoff.unpack(blob)[handoff.replay.SOURCE]
        view = handoff.replay.send(c, blob)
        exported = handoff.exchange(c, blob)
        handoff.assert_package(blob, exported, view)
        for raw in (landing, blob, exported):
            handoff.fixed_envelope(raw)
        before = time.time()
        time.sleep(2.05)
        assert int(time.time()) // 2 > int(before) // 2
        post(c, "download", save, 409)
        review = post(c, "review", query)
        assert review["result"] == r
        assert blob == post(c, "download", dict(save, preview_id=review["preview_id"]))
        assert landing == pd.post(
            c,
            "download",
            {**ds, "confirmed": True, "preview_id": pd.post(c, "review", ds)["preview_id"]},
        )
        assert exported == handoff.exchange(c, blob)
        print(
            "Repeated ZIP SHA-256 (descent, minima, exchange)",
            *(sha256(raw).hexdigest() for raw in (landing, blob, exported)),
        )
    np.testing.assert_allclose(both[0], both[1][::-1], rtol=0, atol=0.5)


@pytest.fixture
def simulated(engine, monkeypatch):
    earlier = _process.execute
    calls = []

    def worker(name, exe, work, deadline, *, cancelled):
        job = json.loads((work / "job.json").read_bytes())
        if job["task"] != "minimum-frequencies":
            return earlier(name, exe, work, deadline, cancelled=cancelled)
        assert name == "xtb-frequencies" and not cancelled()
        assert 0 < deadline - time.monotonic() <= 300
        calls.append(job["sign"])
        log = quadratic_log(job, first=250 if job["sign"] < 0 else 50)
        (work / "stdout.txt").write_bytes(log)
        assert not cancelled()
        return log, b"", ""

    monkeypatch.setattr(_process, "execute", worker)
    return calls


def test_bound_scopes_block_injection_and_expired_grants(service, simulated, monkeypatch, tmp_path):
    c = service[0]
    before = pd._project_files(tmp_path)
    q, desc, prior = prepare(c, pd.ps.XYZ)
    for field in (
        "job",
        "sign",
        "gradient",
        "path",
        "positions_angstrom",
        "method",
        "zip",
        "frequencies",
        "config",
        "status",
        "log",
        "energy_eh",
        "executable",
        "assignment",
    ):
        post(c, "prepare", dict(q, **{field: "LOCAL-PRIVATE"}), 422)
    for header in ("Origin", "X-MolWeave-Token"):
        assert c.post(ROOT + "prepare", json=q, headers={header: "LOCAL-PRIVATE"}).status_code == 403
    assert c.post(ROOT + "prepare?x=1", json=q).status_code == 422
    post(c, "prepare", dict(q, input=dict(q["input"], mapping_confirmed=False)), 403)
    post(c, "prepare", dict(q, input=dict(q["input"], images=5)), 409)
    post(c, "prepare", dict(q, descent_task_id=q["curvature_task_id"]), 409)
    post(c, "start", dict(q, confirmed=True, preview_id=prior["preview_id"]), 409)
    auth = permit(c, q)
    post(c, "start", dict(auth, confirmed=False), 403)
    post(c, "start", auth, 409)
    auth = permit(c, q)
    post(c, "revoke", {"preview_id": auth["preview_id"]})
    post(c, "start", auth, 409)
    auth = permit(c, q)
    now = time.monotonic()
    with monkeypatch.context() as m:
        m.setattr(
            "molweave.consent.time", type("Clock", (), {"monotonic": lambda: now + Previews.TTL + 1})
        )
        post(c, "start", auth, 409)
    auth = permit(c, q)
    monkeypatch.delenv("MOLWEAVE_XTB_PYTHON")
    disabled = post(c, "prepare", q)
    assert disabled["config"]["last_steps"] == [s["steps"] for s in desc["sides"]]
    assert not disabled["runnable"] and disabled["preview_id"] is None and disabled["reason"]
    post(c, "start", auth, 409)
    assert pd.post(c, "download", prior)
    assert not simulated and pd._project_files(tmp_path) == before


def test_explicit_pair_and_retained_parent_restart_and_no_engine(
    service, simulated, tmp_path, monkeypatch
):
    c = service[0]
    q, desc, prior = prepare(c)
    query, r, save = run(c, q)
    assert simulated == [-1, 1] and not r["matched"] and not r["both_positive"]
    assert [s["status"] for s in r["sides"]] == ["positive", "uncertain"]
    assert r["sides"][1]["soft_counts"] == [1, 1]
    other, *_ = prepare(c)
    post(c, "review", dict(other, task_id=query["task_id"]), 409)
    post(c, "start", dict(permit(c, q), descent_task_id=other["descent_task_id"]), 409)
    post(c, "status", {"task_id": q["descent_task_id"]}, 409)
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
    view = post(c, "review", query)
    assert view["result"] == r
    save.update(preview_id=view["preview_id"])
    check_zip(post(c, "download", save), r, save, desc)
    post(c, "download", save, 409)
    assert pd.post(c, "download", prior)
    assert simulated == [-1, 1]


def test_nonconvergence_retains_original_report(service, engine, monkeypatch):
    c = service[0]
    req, *_ = pd.prepare(c)
    simulate = pd.synthetic_release
    monkeypatch.setattr(pd, "synthetic_release", lambda j: simulate(j, reject_all=j["sign"] == 1))
    query, d, old = pd.run(c, req)
    assert d["sides"][0]["converged"] and not d["sides"][1]["converged"]
    assert "正侧" in post(c, "prepare", dict(req, descent_task_id=query["task_id"]), 422)["error"]
    assert pd.post(c, "download", old)


def test_cancel_during_second_stop_duplicate_expire_and_revoke(service, simulated, monkeypatch):
    c = service[0]
    q, _, prior = prepare(c)
    entered, release = threading.Event(), threading.Event()
    earlier = _process.execute

    def hold(name, exe, work, deadline, *, cancelled):
        if json.loads((work / "job.json").read_bytes())["sign"] == 1:
            entered.set()
            assert release.wait(10) and cancelled()
            return b"", b"", "已取消"
        return earlier(name, exe, work, deadline, cancelled=cancelled)

    with monkeypatch.context() as m:
        m.setattr(_process, "execute", hold)
        try:
            auth = permit(c, q)
            tid = post(c, "start", auth)["task_id"]
            assert entered.wait(10)
            task = {"task_id": tid}
            assert post(c, "status", task)["progress"] == {
                "phase": "positive",
                "evaluations": 61,
                "side_evaluations": 0,
            }
            post(c, "start", auth, 409)
            busy = permit(c, q)
            post(c, "start", busy, 409)
            post(c, "review", dict(q, task_id=tid), 409)
            assert post(c, "cancel", task)["status"] == "canceling"
        finally:
            release.set()
        assert wait(c, tid)["status"] == "canceled"
    post(c, "review", dict(q, task_id=tid), 409)
    post(c, "start", busy, 409)
    assert pd.post(c, "download", prior)
    query, r, save = run(c, q)
    entered.clear()
    release.clear()
    old = path_minima.path_minima_report.archive

    def delayed(*args):
        blob = old(*args)
        entered.set()
        assert release.wait(10)
        return blob

    monkeypatch.setattr(path_minima.path_minima_report, "archive", delayed)
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(post, c, "download", save, 409)
        try:
            assert entered.wait(10)
            post(c, "revoke", {"preview_id": save["preview_id"]})
        finally:
            release.set()
        future.result()
    assert post(c, "review", query)["result"] == r


def test_tampering_and_earliest_parent_expiry(service, simulated, monkeypatch):
    c = service[0]
    records = []
    old = path_neb.Registry.submit

    def capture(reg, record, *args):
        records.append(record)
        return old(reg, record, *args)

    monkeypatch.setattr(path_neb.Registry, "submit", capture)
    q, _, prior = prepare(c)
    query, r, save = run(c, q)
    neb, peak, desc, child = records
    assert child.valid_until == desc.valid_until == peak.valid_until == neb.expires
    for rec in (child, desc, peak):
        logs, seal = original = rec.data
        rec.data = (logs[::-1], seal)
        post(c, "download", save, 409)
        post(c, "review", query, 409)
        rec.data = original
        post(c, "download", save, 409)
        view = post(c, "review", query)
        assert view["result"] == r
        save.update(preview_id=view["preview_id"])
    child.expires = time.monotonic() - 1
    post(c, "download", save, 409)
    assert child.data is None and pd.post(c, "download", prior)
    auth = permit(c, q)
    neb.expires = time.monotonic() - 1
    post(c, "start", auth, 409)
    post(c, "prepare", q, 409)
    assert simulated == [-1, 1]


@pytest.mark.parametrize("failure", ["corrupt", "timeout", "center", "job"])
def test_failure_does_not_publish_one_side(service, simulated, monkeypatch, failure):
    c = service[0]
    q, _, prior = prepare(c)
    old = _process.execute

    def stub(name, exe, work, deadline, *, cancelled):
        data, diag, msg = old(name, exe, work, deadline, cancelled=cancelled)
        job = json.loads((work / "job.json").read_bytes())
        if job["sign"] == 1:
            if failure == "timeout":
                return b"", b"", "已超时"
            if failure == "corrupt":
                data = data[:-60]
            if failure == "center":
                data = pd.changed(data, 2, energy_eh=job["source_energy_eh"] - 1e-6)
            if failure == "job":
                (work / "job.json").write_bytes(b"{}")
        return data, diag, msg

    with monkeypatch.context() as m:
        m.setattr(_process, "execute", stub)
        tid = post(c, "start", permit(c, q))["task_id"]
        row = wait(c, tid)
        assert row["status"] == "failed" and "正侧" in row["message"]
        post(c, "review", dict(q, task_id=tid), 409)
    assert pd.post(c, "download", prior)
    run(c, q)


def test_project_files_rechecked_before_start_and_after_archive(
    projects, simulated, monkeypatch, tmp_path
):
    pair, source = projects
    before = pd._project_files(tmp_path)
    q, _, _ = prepare(pair.c, source)
    query, _, save = run(pair.c, q)
    auth = permit(pair.c, q)
    first = next(pair.a.rglob("s1-xtb-frequencies-hessian.json"))
    value = first.read_bytes()
    first.write_bytes(value + b"?")
    post(pair.c, "start", auth, 409)
    post(pair.c, "review", query, 409)
    first.write_bytes(value)
    post(pair.c, "start", auth, 409)
    last = next(pair.b.rglob("relaxed.xyz"))
    value = last.read_bytes()
    original = path_minima.path_minima_report.archive

    def replace(*args):
        blob = original(*args)
        last.write_bytes(value + b"?")
        return blob

    monkeypatch.setattr(path_minima.path_minima_report, "archive", replace)
    post(pair.c, "download", save, 409)
    last.write_bytes(value)
    post(pair.c, "download", save, 409)
    assert pd._project_files(tmp_path) == before


def test_upstream_deadline_stops_an_active_worker(service, simulated, monkeypatch):
    c = service[0]
    q, *_ = prepare(c)
    records = []
    submit = path_minima.Registry.submit

    def capture(registry, record, *args):
        records.append(record)
        return submit(registry, record, *args)

    entered, done = threading.Event(), threading.Event()

    def timeout(name, exe, work, deadline, *, cancelled):
        assert not cancelled()
        rec = records[-1]
        origin = rec.descents.peaks.paths.get(q["neb_task_id"])
        assert rec.valid_until == origin.expires
        # Make the inherited cutoff elapse during evaluation without changing any clock.
        origin.expires = rec.valid_until = time.monotonic() - 1
        entered.set()
        assert cancelled()
        done.set()
        return b"", b"", "已停止"

    monkeypatch.setattr(path_minima.Registry, "submit", capture)
    monkeypatch.setattr(_process, "execute", timeout)
    tid = post(c, "start", permit(c, q))["task_id"]
    assert entered.wait(5) and done.wait(5)
    rec = records[-1]
    limit = time.monotonic() + 5
    while rec.status()["status"] == "running" and time.monotonic() < limit:
        time.sleep(0.01)
    assert rec.status()["status"] == "failed" and rec.data is None
    post(c, "review", dict(q, task_id=tid), 409)
    post(c, "status", {"task_id": tid}, 409)


def test_first_bad_center_stops_before_second(service, simulated, monkeypatch):
    c = service[0]
    q, _, previous = prepare(c)

    def mismatch(name, exe, work, deadline, *, cancelled):
        j = json.loads((work / "job.json").read_bytes())
        simulated.append(j["sign"])
        return b'{"event":"end","reason":"center_mismatch","evaluations":1}\n', b"", ""

    monkeypatch.setattr(_process, "execute", mismatch)
    tid = post(c, "start", permit(c, q))["task_id"]
    row = wait(c, tid)
    assert simulated == [-1] and row["status"] == "failed"
    assert "负侧" in row["message"] and "复算" in row["message"]
    post(c, "review", dict(q, task_id=tid), 409)
    assert pd.post(c, "download", previous)
