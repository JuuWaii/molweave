"""Local authorization, controlled synthetic worker and opt-in real tblite acceptance."""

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

from molweave import path_geometry, path_neb, path_neb_report
from molweave.compute import _process
from molweave.consent import Previews
from molweave.server import create_app
from tests.compute.test_neb import fake_rows, stream
from tests.core import test_path_seed
from tests.core.test_isotopes import _project_files
from tests.core.test_path_seed import XYZ, prepare, reviewed
from tests.core.test_path_seed import call as geometry

projects = test_path_seed.projects
ROOT = "/api/path-neb/"


def post(c, action, data, status=200):
    response = c.post(ROOT + action, json=data)
    assert response.status_code == status, response.text[:220]
    assert response.headers["cache-control"] == "no-store" and b"LOCAL-PRIVATE" not in response.content
    if status != 200:
        assert set(response.json()) == {"error"}
    if action == "download" and status == 200:
        assert 'filename="MolWeave-path-neb.zip"' in response.headers["content-disposition"]
        return response.content
    return response.json()


def grant(c, q):
    view = post(c, "prepare", {"input": q})
    assert view["runnable"] and view["expires_in"] == 600
    cfg = view["config"]
    assert cfg["images"] == q["images"] and cfg["fixed_endpoints"] and cfg["threads"] == 1
    assert cfg["max_evaluations"] == 2 + (cfg["max_steps"] + 1) * (q["images"] - 2)
    return {"input": q, "preview_id": view["preview_id"], "confirmed": True}


def wait(c, tid):
    end = time.monotonic() + 20
    while time.monotonic() < end:
        state = post(c, "status", tid)
        if state["status"] not in ("running", "canceling"):
            return state
        time.sleep(0.01)
    pytest.fail("path computation hung")


def run(c, q):
    auth = grant(c, q)
    tid = {"task_id": post(c, "start", auth)["task_id"]}
    done = wait(c, tid)
    assert done["status"] == "succeeded", done
    req = dict(input=q, **tid)
    r = post(c, "review", req)
    assert r["result"]["evaluations"] == done["progress"]["evaluations"]
    assert r["result"]["max_force_ev_angstrom"] == done["progress"]["max_force_ev_angstrom"]
    return r["result"], dict(**req, confirmed=True, preview_id=r["preview_id"])


@pytest.fixture
def synthetic(monkeypatch):
    """Drive the actual parent, validator and registry. Do not start any process."""
    calls = []

    def child(engine, exe, work, deadline, *, cancelled):
        assert engine == "xtb-neb" and exe == Path(sys.executable)
        assert deadline > time.monotonic() and not cancelled()
        job = json.loads((work / "job.json").read_bytes())
        calls.append(job)
        return stream(job, *fake_rows(job)), b"", ""

    monkeypatch.setenv("MOLWEAVE_XTB_PYTHON", sys.executable)
    monkeypatch.setattr(_process, "execute", child)
    return calls


def test_preflight_no_engine_no_geom_override_no_foreign_data(service, monkeypatch, tmp_path):
    c = service[0]
    q = prepare(c, XYZ)
    monkeypatch.delenv("MOLWEAVE_XTB_PYTHON", raising=False)
    monkeypatch.setattr(_process, "execute", lambda *a, **kw: pytest.fail("unapproved"))
    before = _project_files(tmp_path)
    preview = post(c, "prepare", {"input": q})
    assert preview["preview_id"] is None and not preview["runnable"] and "tblite" in preview["reason"]
    post(c, "start", {"input": q, "preview_id": "a" * 32, "confirmed": True}, 409)
    for field, value in (
        ("positions_angstrom", []),
        ("energy", 0.0),
        ("executable", "LOCAL-PRIVATE"),
        ("method", "ase"),
        ("images", True),
        ("charge", 0),
        ("state_confirmed", 1),
    ):
        post(c, "prepare", {"input": {**q, field: value}}, 422)
    for key in ["state_confirmed", "mapping_confirmed"]:
        post(c, "prepare", {"input": {**q, key: False}}, 403)
    post(c, "prepare", {"input": dict(q, method="linear", direction=None)}, 422)
    post(c, "prepare", {"source_digest": q["source_digest"]}, 422)
    for key, status in [
        ("Origin", 403),
        ("X-MolWeave-Token", 403),
        ("X-MolWeave-Other", 422),
        ("Content-Disposition", 422),
        ("Authorization", 422),
    ]:
        r = c.post(ROOT + "prepare", json={"input": q}, headers={key: "unrelated"})
        assert r.status_code == status
    assert c.post(ROOT + "prepare?hint=1", json={"input": q}).status_code == 422
    assert c.post(ROOT + "prepare", json={"body": "x" * path_neb.MAX_BYTES}).status_code == 413
    assert (
        c.post(
            ROOT + "prepare",
            content=b'{"input":0,"input":0}',
            headers={"content-type": "application/json"},
        ).status_code
        == 422
    )
    assert _project_files(tmp_path) == before


def test_distinct_one_use_grants_bind_input_environment_and_deadline(service, synthetic, monkeypatch):
    c = service[0]
    q = prepare(c)
    _, dl = reviewed(c, q)
    post(c, "start", dl, 409)
    assert geometry(c, "download", dl)
    for change, status in [
        ({"input": dict(q, direction="negative")}, 409),
        ({"confirmed": False}, 403),
        ({"input": dict(q, images=9)}, 409),
        ({"energy": 0.0}, 422),
        ({"input": dict(q, source_digest="0" * 64)}, 409),
    ]:
        body = grant(c, q)
        post(c, "start", {**body, **change}, status)
        post(c, "start", body, 409)
    body = grant(c, q)
    post(c, "revoke", {"preview_id": body["preview_id"]})
    post(c, "start", body, 409)
    body = grant(c, q)
    with monkeypatch.context() as patch:
        patch.delenv("MOLWEAVE_XTB_PYTHON")
        post(c, "start", body, 409)
    post(c, "start", body, 409)
    monkeypatch.setattr(Previews, "TTL", 0)
    token = post(c, "prepare", {"input": q})["preview_id"]
    post(c, "start", dict(body, preview_id=token), 409)
    assert not synthetic


def unpack(content, r, dl):
    with ZipFile(io.BytesIO(content)) as z:
        data = {k: z.read(k) for k in z.namelist()}
    assert sorted(data) == json.loads(data["manifest.json"])["files"]
    raw = b"".join(data.values())
    for name in [
        "LOCAL-PRIVATE",
        dl["preview_id"],
        dl["task_id"],
        dl["input"]["source_digest"],
        "project_id",
        "session_id",
        "X-MolWeave-Token",
        "/Users/",
        "<script",
    ]:
        assert name.encode() not in raw
    assert (
        data.pop("SHA256SUMS")
        == "".join(f"{sha256(v).hexdigest()}  {k}\n" for k, v in sorted(data.items())).encode()
    )
    doc = json.loads(data["review.json"])
    assert doc["schema"] == "molweave.path-neb/1" and r == doc["result"]
    assert sha256(data["job.json"]).hexdigest() == r["input_sha256"]
    assert sha256(data["events.jsonl"]).hexdigest() == r["log_sha256"]
    assert all(w in data["report.html"].decode() for w in ("<svg", "kJ/mol", "eV/Å", "未", "DOI"))
    for k in "AB":
        assert sha256(data[k + ".xyz"]).hexdigest() == doc["source"][k.lower()]["geometry_sha256"]
    for name, series in (("initial.xyz", "initial"), ("path.xyz", "frames")):
        assert data[name].decode() == "".join(path_geometry.coordinates(f["atoms"]) for f in r[series])
    rows = list(csv.DictReader(io.StringIO(data["frames.csv"].decode("utf-8-sig"))))
    assert len(rows) == 2 * len(r["frames"])
    for row, f in zip(rows, [*r["initial"], *r["frames"]], strict=True):
        assert float(row["energy_eh"]) == f["energy_eh"]
        assert float(row["relative_a_kj_mol"]) == f["relative_a_kj_mol"]
    return doc


def test_zip_and_restart_selection_direction_and_one_shot(service, synthetic, tmp_path, monkeypatch):
    c = service[0]
    before = _project_files(tmp_path)
    q = prepare(c, XYZ)
    result, dl = run(c, q)
    assert len(synthetic) == 1
    review = {"input": q, "task_id": dl["task_id"]}
    post(c, "review", dict(review, input=dict(q, direction="negative")), 409)
    post(c, "review", dict(review, input=prepare(c)), 409)
    tid = {"task_id": dl["task_id"]}
    post(c, "cancel", tid, 409)
    with TestClient(
        create_app(tmp_path), base_url="http://127.0.0.1:8765", client=("127.0.0.1", 4071)
    ) as other:
        other.headers["X-MolWeave-Token"] = other.get("/api/bootstrap").json()["token"]
        post(other, "status", tid, 409)
        post(other, "review", review, 409)
        post(other, "download", dl, 409)
    monkeypatch.delenv("MOLWEAVE_XTB_PYTHON")
    post(c, "download", dict(dl, confirmed=False), 403)
    post(c, "download", dl, 409)
    dl.update(preview_id=post(c, "review", review)["preview_id"])
    post(c, "revoke", {"preview_id": dl["preview_id"]})
    post(c, "download", dl, 409)
    dl.update(preview_id=post(c, "review", review)["preview_id"])
    unpack(post(c, "download", dl), result, dl)
    post(c, "download", dl, 409)
    assert len(synthetic) == 1 and before == _project_files(tmp_path)


def test_async_stop_busy_and_late_output_do_not_publish(service, monkeypatch, synthetic):
    c = service[0]
    q = prepare(c)
    auth, other = grant(c, q), grant(c, q)
    entered = threading.Event()
    release = threading.Event()
    original = _process.execute

    def wait_for_stop(*args, cancelled, **kwargs):
        raw = original(*args, cancelled=cancelled, **kwargs)
        entered.set()
        assert release.wait(10)
        assert cancelled()
        return raw

    monkeypatch.setattr(_process, "execute", wait_for_stop)
    try:
        tid = {"task_id": post(c, "start", auth)["task_id"]}
        assert entered.wait(10)
        post(c, "start", auth, 409)
        post(c, "start", other, 409)
        post(c, "review", dict(input=q, **tid), 409)
        post(c, "cancel", {"task_id": "A" * 32}, 409)
        assert post(c, "status", tid)["status"] == "running"
        assert post(c, "cancel", tid)["status"] == "canceling"
    finally:
        release.set()
    assert wait(c, tid)["status"] == "canceled"
    post(c, "review", dict(input=q, **tid), 409)
    monkeypatch.setattr(_process, "execute", original)
    result, dl = run(c, q)
    assert result["converged"] and dl["task_id"] != tid["task_id"] and len(synthetic) == 2


def test_single_grant_race_and_revocation_before_publication(service, synthetic, monkeypatch):
    c = service[0]
    q = prepare(c)
    auth = grant(c, q)
    with ThreadPoolExecutor(max_workers=2) as pool:
        rs = list(pool.map(lambda _: c.post(ROOT + "start", json=auth), range(2)))
        assert sorted(r.status_code for r in rs) == [200, 409]
        tid = {"task_id": next(r.json()["task_id"] for r in rs if r.status_code == 200)}
        assert wait(c, tid)["status"] == "succeeded" and len(synthetic) == 1
        args = dict(input=q, **tid)
        preview = post(c, "review", args)
        permit = {"preview_id": preview["preview_id"]}
        download = dict(**args, **permit, confirmed=True)
        started = threading.Event()
        release = threading.Event()
        original = path_neb_report.archive

        def slow(*a):
            started.set()
            assert release.wait(10)
            return original(*a)

        monkeypatch.setattr(path_neb_report, "archive", slow)
        response = pool.submit(post, c, "download", download, 409)
        try:
            assert started.wait(10)
            post(c, "revoke", permit)
        finally:
            release.set()
        response.result(timeout=10)
        assert post(c, "review", args)["result"] == preview["result"]


def test_timeout_stale_worker_output_and_recovery(service, synthetic, monkeypatch):
    c = service[0]
    q = prepare(c)
    for answer, why in [
        ((b"", b"", "程序超时"), "超时"),
        ((b'{"event":"SECRET"}\n', b"", ""), "复算"),
        ((b'{"event":"end","reason":"scc"}\n', b"", ""), "自洽"),
    ]:
        with monkeypatch.context() as patch:
            patch.setattr(_process, "execute", lambda *a, output=answer, **kw: output)
            tid = {"task_id": post(c, "start", grant(c, q))["task_id"]}
            failed = wait(c, tid)
            assert failed["status"] == "failed" and why in failed["message"]
            post(c, "review", dict(input=q, **tid), 409)
    assert run(c, q)[0]["converged"]


def test_original_archives_replayed_at_run_review_and_delivery(
    projects, synthetic, tmp_path, monkeypatch
):
    api, source = projects
    c = api.c
    q = prepare(c, source)
    before = _project_files(tmp_path)
    result, dl = run(c, q)
    args = {"input": q, "task_id": dl["task_id"]}
    doc = unpack(post(c, "download", dl), result, dl)
    assert doc["source"]["kind"] == "xtb" and set(doc["source"]["archive_sha256"]) == {"a", "b"}
    assert before == _project_files(tmp_path)
    for directory, name in [(api.a, "s1-xtb-frequencies-hessian.json"), (api.b, "relaxed.xyz")]:
        auth = grant(c, q)
        dl.update(preview_id=post(c, "review", args)["preview_id"])
        f = next(directory.rglob(name))
        saved = f.read_bytes()
        orig = path_neb_report.archive

        def damage(*a, path=f, old=saved, orig=orig):
            result = orig(*a)
            path.write_bytes(old[:-1] + b"?")
            return result

        with monkeypatch.context() as patch:
            patch.setattr(path_neb_report, "archive", damage)
            post(c, "download", dl, 409)
        post(c, "review", args, 409)
        post(c, "start", auth, 409)
        f.write_bytes(saved)
        post(c, "download", dl, 409)
        post(c, "start", auth, 409)
    assert len(synthetic) == 1 and before == _project_files(tmp_path)


@pytest.mark.skipif(os.getenv("MOLWEAVE_TEST_XTB") != "1", reason="独立 tblite 路径实算需显式启用")
def test_live_checked_ci_neb_and_blind_reverse(service):
    c = service[0]
    q = prepare(c)
    first, dl = run(c, q)
    unpack(post(c, "download", dl), first, dl)
    assert first["converged"] and first["forward_kj_mol"] is not None
    assert 0 < first["ci_start_step"] < first["steps"]
    assert first["max_force_ev_angstrom"] < 0.002 and first["ordinary_max_ev_angstrom"] < 0.06
    assert first["frames"][first["peak_index"] - 1]["true_max_ev_angstrom"] < 0.002
    a, b = path_geometry.EXAMPLE
    reverse = prepare(c, {"kind": "xyz", "a": b, "b": a})
    reverse.update(direction="negative")
    other, _ = run(c, reverse)
    assert other["converged"] and other["reverse_kj_mol"] == pytest.approx(
        first["forward_kj_mol"], abs=0.01
    )
    np.testing.assert_allclose(
        [r["energy_eh"] for r in first["frames"]],
        [r["energy_eh"] for r in reversed(other["frames"])],
        rtol=0,
        atol=2e-5,
    )


def test_evict_and_expire_previously_reviewed_paths(service, synthetic, monkeypatch):
    c = service[0]
    monkeypatch.setattr(path_neb, "CAPACITY", 1)
    q = prepare(c)
    _, first = run(c, q)
    captured = []
    execute = path_neb.Record.execute

    def record(self, *args):
        captured.append(self)
        execute(self, *args)

    monkeypatch.setattr(path_neb.Record, "execute", record)
    _, second = run(c, dict(q, direction="negative"))
    post(c, "status", {"task_id": first["task_id"]}, 409)
    post(c, "download", first, 409)
    task = captured[0]
    assert task.data and task.timer
    task.expires = time.monotonic() - 1
    post(c, "download", second, 409)
    post(c, "status", {"task_id": second["task_id"]}, 409)
    assert task.data is None and task.timer is None


def test_actual_subprocess_stopped_at_deadline(tmp_path, monkeypatch):
    # A test-only sibling stands in for the isolated solver, with no engine installed.
    lib = tmp_path / "scripts"
    lib.mkdir()
    (lib / "_neb_worker.py").write_text("import time\ntime.sleep(20)\n", encoding="utf8")
    monkeypatch.setattr(_process, "__file__", str(lib / "_process.py"))
    start = time.monotonic()
    log, diag, error = _process.execute("xtb-neb", Path(sys.executable), tmp_path, start + 0.5)
    assert not log and not diag and "超时" in error and time.monotonic() - start < 12
