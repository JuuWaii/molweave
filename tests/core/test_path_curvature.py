"""HTTP lifecycle and raw-gradient replay. Only the opt-in final test launches tblite."""

import csv
import io
import json
import os
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path
from zipfile import ZipFile

import numpy as np
import pytest
from fastapi.testclient import TestClient

from molweave import path_curvature as api
from molweave import path_neb
from molweave.compute import _process
from molweave.consent import Previews
from molweave.server import create_app
from tests.compute.test_curvature import changed, synthetic
from tests.compute.test_neb import fake_rows, stream
from tests.core import test_path_neb as pn
from tests.core import test_path_seed as ps
from tests.core.test_isotopes import _project_files

projects = ps.projects
ROOT = "/api/path-curvature/"


def post(c, step, data, status=200):
    response = c.post(ROOT + step, json=data)
    assert response.status_code == status, response.text[:160]
    assert response.headers["cache-control"] == "no-store"
    if status != 200:
        assert set(response.json()) == {"error"}
        assert "LOCAL-PRIVATE" not in response.text
    elif step == "download":
        assert response.headers["content-disposition"].endswith(
            'filename="MolWeave-path-curvature.zip"'
        )
        return response.content
    return response.json()


def prepare(c, source=None):
    q = ps.prepare(c, source)
    neb, download = pn.run(c, q)
    return {"input": q, "neb_task_id": download["task_id"]}, neb, download


def permit(c, req):
    v = post(c, "prepare", req)
    assert v["runnable"] and 0 < v["expires_in"] <= 600
    assert v["config"]["threads"] == 1 and v["config"]["timeout_s"] == 300
    return dict(req, preview_id=v["preview_id"], confirmed=True)


def wait(c, task_id):
    until = time.monotonic() + 30
    while time.monotonic() < until:
        job = post(c, "status", {"task_id": task_id})
        if job["status"] not in ("running", "canceling"):
            return job
        time.sleep(0.01)
    pytest.fail("peak job hung")


def run(c, req):
    job = post(c, "start", permit(c, req))
    task = job["task_id"]
    state = wait(c, task)
    assert state["status"] == "succeeded", state
    args = dict(req, task_id=task)
    preview = post(c, "review", args)
    assert state["progress"] == {"phase": "audit", "evaluations": preview["result"]["evaluations"]}
    return args, preview["result"], dict(args, preview_id=preview["preview_id"], confirmed=True)


@pytest.fixture
def model(monkeypatch):
    calls = []

    def solve(engine, exe, work, deadline, *, cancelled):
        assert exe == Path(sys.executable)
        assert deadline > time.monotonic() and not cancelled()
        job = json.loads((work / "job.json").read_bytes())
        calls.append(engine)
        if engine == "xtb-neb":
            return stream(job, *fake_rows(job)), b"", ""
        assert engine in ("xtb-frequencies", "xtb-peak")
        assert (engine == "xtb-peak") == ("direction" in job)
        log = synthetic(job)
        (work / "stdout.txt").write_bytes(log)
        assert not cancelled()
        return log, b"", ""

    monkeypatch.setenv("MOLWEAVE_XTB_PYTHON", sys.executable)
    monkeypatch.setattr(_process, "execute", solve)
    return calls


def check_zip(blob, result, neb, save):
    with ZipFile(io.BytesIO(blob)) as z:
        assert z.testzip() is None
        assert set(z.namelist()) == {*json.loads(z.read("manifest.json"))["files"]}
        data = {k: z.read(k) for k in z.namelist()}
    hashes = {k: v for v, k in (row.split("  ") for row in data["SHA256SUMS"].decode().splitlines())}
    assert hashes == {k: sha256(v).hexdigest() for k, v in data.items() if k != "SHA256SUMS"}
    doc = json.loads(data["review.json"])
    assert doc["schema"] == "molweave.path-curvature/1" and doc["result"] == result
    assert doc["neb"]["frames"] == neb["frames"]
    assert hashes["neb/events.jsonl"] == neb["log_sha256"]
    assert hashes["events.jsonl"] == result["log_sha256"]
    assert json.loads(data["manifest.json"])["candidate"] is result["candidate"]
    assert result["verdict"] in data["report.html"].decode()
    assert b"<script" not in data["report.html"] and b"href=" not in data["report.html"]
    joined = b"".join(data.values())
    for forbidden in (
        b"LOCAL-PRIVATE",
        save["task_id"].encode(),
        save["neb_task_id"].encode(),
        save["preview_id"].encode(),
        b"/Users/",
    ):
        assert forbidden not in joined

    def rows(k):
        return list(csv.DictReader(io.StringIO(data[k].decode("utf-8-sig"))))

    assert len(rows("energies.csv")) == 1 + len(result["sides"])
    assert [float(m["frequency_cm1"]) for m in rows("modes.csv")] == [
        m["frequency_cm1"] for m in result["modes"]
    ]
    assert len(json.loads(data["hessian.json"])["stencils"]) == 2
    if result["sides"]:
        assert hashes["probes.jsonl"] == result["probe_log_sha256"]
        points = data["sides.xyz"].decode().splitlines()
        n = len(result["atoms"])
        assert len(points) == 3 * (n + 2)
        for start, row in enumerate([result["sides"][0], result, result["sides"][1]]):
            for i, atom in enumerate(row["atoms"]):
                el, *x = points[start * (n + 2) + i + 2].split()
                assert el == atom["element"] and list(map(float, x)) == [atom[k] for k in "xyz"]
    else:
        assert {"sides.xyz", "probes.json", "probes.jsonl"}.isdisjoint(data)
    return doc


def test_exact_source_one_permission_per_action_and_no_engine(service, model, tmp_path, monkeypatch):
    c = service[0]
    before = _project_files(tmp_path)
    req, _neb, old = prepare(c, ps.XYZ)
    assert model == ["xtb-neb"]
    post(c, "prepare", dict(req, neb_task_id="a" * 32), 409)
    for bad in ("energy_eh", "gradient_eh_bohr", "peak_index", "input_sha256", "config", "zip", "path"):
        post(c, "prepare", dict(req, **{bad: "LOCAL-PRIVATE"}), 422)
    for k, v, code in [
        ("state_confirmed", False, 403),
        ("direction", "negative", 409),
        ("images", 5, 409),
    ]:
        post(c, "prepare", dict(req, input=dict(req["input"], **{k: v})), code)
    for header, status in [
        ("Origin", 403),
        ("X-MolWeave-Token", 403),
        ("X-MolWeave-X", 422),
        ("Content-Type", 415),
    ]:
        assert c.post(ROOT + "prepare", json=req, headers={header: "other"}).status_code == status
    post(c, "prepare", dict(req, more="x" * api.MAX_BYTES), 413)
    assert (
        c.post(
            ROOT + "prepare",
            content=b'{"input":0,"input":0}',
            headers={"content-type": "application/json"},
        ).status_code
        == 422
    )
    assert c.post(ROOT + "prepare?id=x", json=req).status_code == 422
    # Wrong-scope grants must not consume the NEB download.
    post(c, "start", dict(req, preview_id=old["preview_id"], confirmed=True), 409)
    a = permit(c, req)
    post(c, "start", dict(a, confirmed=False), 403)
    post(c, "start", a, 409)
    b = permit(c, req)
    post(c, "revoke", {"preview_id": b["preview_id"]})
    post(c, "start", b, 409)
    expired = permit(c, req)
    now = time.monotonic()
    with monkeypatch.context() as patch:
        patch.setattr(
            "molweave.consent.time", type("Clock", (), {"monotonic": lambda: now + Previews.TTL + 1})
        )
        post(c, "start", expired, 409)
    auth = permit(c, req)
    monkeypatch.delenv("MOLWEAVE_XTB_PYTHON")
    assert post(c, "prepare", req)["runnable"] is False
    post(c, "start", auth, 409)
    assert model == ["xtb-neb"]
    assert pn.post(c, "download", old)
    assert _project_files(tmp_path) == before


def test_real_service_restart_and_unchanged_legacy_export_with_synthetic_engine(
    service, model, tmp_path, monkeypatch
):
    c = service[0]
    req, neb, old = prepare(c, ps.XYZ)
    args, r, save = run(c, req)
    assert r["candidate"] and r["config"]["neb_log_sha256"] == neb["log_sha256"]
    assert r["evaluations"] == 63 and r["mode_index"] == 1
    other, _, _ = prepare(c, ps.XYZ)
    post(c, "review", dict(args, neb_task_id=other["neb_task_id"]), 409)
    pn.post(c, "status", {"task_id": args["task_id"]}, 409)
    post(c, "status", {"task_id": req["neb_task_id"]}, 409)
    post(c, "cancel", {"task_id": args["task_id"]}, 409)
    monkeypatch.delenv("MOLWEAVE_XTB_PYTHON")
    with TestClient(
        create_app(tmp_path), base_url="http://127.0.0.1:8765", client=("127.0.0.1", 4071)
    ) as other_c:
        other_c.headers["X-MolWeave-Token"] = other_c.get("/api/bootstrap").json()["token"]
        post(other_c, "review", args, 409)
        post(other_c, "download", save, 409)
    post(c, "download", dict(save, confirmed=False), 403)
    post(c, "download", save, 409)
    save.update(preview_id=post(c, "review", args)["preview_id"])
    check_zip(post(c, "download", save), r, neb, save)
    post(c, "download", save, 409)
    assert pn.post(c, "download", old)
    assert model == ["xtb-neb", "xtb-frequencies", "xtb-peak", "xtb-neb"]


def test_cancel_busy_duplicate_start_and_revocation_during_export(service, model, monkeypatch):
    c = service[0]
    req, _, _ = prepare(c)
    entered, release = threading.Event(), threading.Event()
    auth = permit(c, req)

    def hold(*args, **kw):
        entered.set()
        assert release.wait(8)
        return b"", b"", "过期结果"

    with monkeypatch.context() as patch:
        patch.setattr(_process, "execute", hold)
        try:
            task = post(c, "start", auth)["task_id"]
            assert entered.wait(8)
            post(c, "start", auth, 409)
            post(c, "start", permit(c, req), 409)
            assert post(c, "cancel", {"task_id": task})["status"] == "canceling"
        finally:
            release.set()
        assert wait(c, task)["status"] == "canceled"
        post(c, "review", dict(req, task_id=task), 409)
    args, _, save = run(c, req)
    original = api.path_curvature_report.archive
    entered.clear()
    release.clear()

    def slow(*a):
        blob = original(*a)
        entered.set()
        assert release.wait(8)
        return blob

    monkeypatch.setattr(api.path_curvature_report, "archive", slow)
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(post, c, "download", save, 409)
        try:
            assert entered.wait(8)
            post(c, "revoke", {"preview_id": save["preview_id"]})
        finally:
            release.set()
        future.result(timeout=8)
    assert post(c, "review", args)["result"]["candidate"]


def test_replayed_parent_and_gradient_tampering_and_eviction(service, model, monkeypatch):
    c = service[0]
    records = []
    original = path_neb.Registry.submit

    def capture(registry, record, *a):
        records.append(record)
        return original(registry, record, *a)

    monkeypatch.setattr(path_neb.Registry, "submit", capture)
    req, _, old = prepare(c)
    args, _, save = run(c, req)
    parent, child = records
    saved = parent.data
    result, trace, raw, _ = saved
    # A fabricated field and a new summary digest cannot substitute for the complete raw path.
    altered = dict(result, peak_index=3, climb_index=3, peaks=[3])
    parent.data = (altered, trace, raw, path_neb._digest((altered, trace)))
    post(c, "prepare", req, 409)
    parent.data = saved
    logs, seal = child.data
    child.data = ((logs[0], changed(logs[1], 2, energy_eh=-6.0)), seal)
    post(c, "download", save, 409)
    post(c, "review", args, 409)
    child.data = (logs, seal)
    post(c, "download", save, 409)
    assert pn.post(c, "download", old)
    parent.expires = time.monotonic() - 1
    post(c, "review", args, 409)
    post(c, "prepare", req, 409)
    assert parent.data is None


def test_partial_failure_timeout_recovery_and_no_unique_mode(service, model, monkeypatch):
    c = service[0]
    req, neb, _ = prepare(c)
    original = _process.execute
    for fail in ("程序超时", "短日志", "不同中心"):

        def broken(engine, exe, work, deadline, *, cancelled, case=fail):
            data = original(engine, exe, work, deadline, cancelled=cancelled)
            if case == "不同中心":
                return changed(data[0], 2, energy_eh=-2.0), b"", ""
            if engine == "xtb-peak":
                return (b"", b"", "程序超时") if case == "程序超时" else (data[0][:-1], b"", "")
            return data

        monkeypatch.setattr(_process, "execute", broken)
        task = post(c, "start", permit(c, req))["task_id"]
        assert wait(c, task)["status"] == "failed"
        post(c, "review", dict(req, task_id=task), 409)

    def multiple(engine, exe, work, deadline, *, cancelled):
        assert engine == "xtb-frequencies"
        return synthetic(json.loads((work / "job.json").read_bytes()), second=-250), b"", ""

    monkeypatch.setattr(_process, "execute", multiple)
    _, result, save = run(c, req)
    assert (
        not result["candidate"] and result["negative_counts"] == [2, 2] and result["evaluations"] == 61
    )
    check_zip(post(c, "download", save), result, neb, save)


def test_both_archives_rechecked_before_execution_and_after_export(
    projects, model, tmp_path, monkeypatch
):
    pair, src = projects
    c = pair.c
    before = _project_files(tmp_path)
    req, _, _ = prepare(c, src)
    args, _, save = run(c, req)
    auth = permit(c, req)
    first = next(pair.a.rglob("s1-xtb-frequencies-hessian.json"))
    a = first.read_bytes()
    first.write_bytes(a[:-1] + b"?")
    post(c, "start", auth, 409)
    post(c, "review", args, 409)
    first.write_bytes(a)
    post(c, "start", auth, 409)
    original_replay = path_neb.runner.replay

    def replace_during_replay(*a_):
        validated = original_replay(*a_)
        first.write_bytes(a[:-1] + b"?")
        return validated

    with monkeypatch.context() as patch:
        patch.setattr(path_neb.runner, "replay", replace_during_replay)
        for action, body in (("prepare", req), ("review", args)):
            post(c, action, body, 409)
            first.write_bytes(a)
    second = next(pair.b.rglob("relaxed.xyz"))
    b = second.read_bytes()
    original = api.path_curvature_report.archive

    def change(*a):
        blob = original(*a)
        second.write_bytes(b + b"?")
        return blob

    with monkeypatch.context() as patch:
        patch.setattr(api.path_curvature_report, "archive", change)
        post(c, "download", save, 409)
    second.write_bytes(b)
    post(c, "download", save, 409)
    assert _project_files(tmp_path) == before
    assert model == ["xtb-neb", "xtb-frequencies", "xtb-peak"]


@pytest.mark.skipif(os.getenv("MOLWEAVE_TEST_XTB") != "1", reason="峰顶和双步长梯度实算需明确授权")
def test_live_peak_stencil_and_real_probes(service):
    c = service[0]
    req, neb, old = prepare(c)
    args, r, save = run(c, req)
    assert r["candidate"] and r["negative_counts"] == r["significant_counts"] == [1, 1]
    assert r["energy_eh"] == pytest.approx(
        neb["frames"][neb["peak_index"] - 1]["energy_eh"], abs=1e-9, rel=0
    )
    assert len(r["modes"]) == 9 and r["mode_index"] == 1
    assert r["modes"][0]["overlap"] > 0.95 and r["modes"][0]["tangent_overlap"] > 0.5
    assert all(
        side["delta_kj_mol"] < 0 and side["outward_slope_eh_angstrom"] < 0 for side in r["sides"]
    )
    np.testing.assert_allclose([np.linalg.norm(m["vector"], axis=1).max() for m in r["modes"]], 1)
    check_zip(post(c, "download", save), r, neb, save)
    assert pn.post(c, "download", old) and post(c, "review", args)["result"] == r
