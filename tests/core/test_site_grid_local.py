"""Controlled site batches using generated CP2K-shaped logs. No solver or downloads."""

import json
import re
import threading
import time
from decimal import Decimal
from hashlib import sha256

import pytest

from molweave import site_grid_store as evidence
from molweave.consent import Previews
from molweave.sdf_group import fingerprint
from molweave.solid import _process, _run
from molweave.storage import encode
from tests.core import test_site_energy as site
from tests.core import test_site_grid as external
from tests.core.test_frame_project import reject, snapshot, url
from tests.core.test_instances import request, server
from tests.core.test_library import FORM
from tests.core.test_report_check import inspect, original, unpack
from tests.core.test_workbench import submit
from tests.solid.site_grid_fixture import ENERGIES, output

calculate = site.calculate
_levels = {(500, 60): "a", (750, 60): "b", (500, 85): "c", (750, 85): "d"}


class Synthetic:
    def __init__(self, path):
        self.data = path
        self.exe = path / "unused.txt"
        self.folders = []
        self.dirs = []
        self.fault = None
        for name in (self.exe.name, "BASIS_MOLOPT", "GTH_POTENTIALS", "dftd3.dat"):
            (path / name).write_bytes(b"synthetic private-marker")

    def execute(self, exe, data, work, deadline, *, cancelled):
        assert (exe, data) == (self.exe, self.data)
        assert 0 < deadline - time.monotonic() <= 600
        assert list(work.iterdir()) == [work / "input.inp"]
        assert not any(f.exists() for f in self.dirs)
        self.dirs.append(work)
        deck = (work / "input.inp").read_bytes()
        grid = tuple(map(int, re.findall(rb"(?:REL_)?CUTOFF (\d+)\n", deck)))
        sid = re.search(rb"PROJECT mw_(s[12])_", deck)[1].decode()
        folder = "7" + _levels[grid] + sid
        self.folders.append(folder)
        raw = output(folder, deck).replace(b"Input file name deck.inp", b"Input file name input.inp")
        if self.fault:
            return self.fault(folder, raw, cancelled)
        return raw, b"", ""


@pytest.fixture
def engine(tmp_path, monkeypatch):
    engine = Synthetic(tmp_path.resolve())
    monkeypatch.setattr(_process, "configuration", lambda **kw: (engine.exe, engine.data))
    monkeypatch.setattr(_process, "execute", engine.execute)
    return engine


def _preview(c, p, order="12"):
    q = site._query(p, order)
    v = submit(c, external._route(p) + "local", **q)
    return v, dict(q, consent=True, preview_id=v["preview_id"])


def _wait(c, job, status="success"):
    deadline = time.monotonic() + 20
    while job["status"] in ("queued", "running"):
        assert time.monotonic() < deadline, job
        time.sleep(0.02)
        current = c.get("/api/jobs/" + job["id"]).json()
        assert current["site_grid_run_id"] == job["site_grid_run_id"]
        assert current["completed"] >= job["completed"]
        job = current
    assert job["status"] == status, job
    return job


def _run_local(c, p, order="12", status="success"):
    view, body = _preview(c, p, order)
    assert view["local"]["ready"]
    job = _wait(c, submit(c, external._route(p) + "run", **body), status)
    return job, dict(site._query(p, order), site_grid_run_id=job["site_grid_run_id"])


def _ticket(query, data):
    return dict(query, preview_id=data["preview_id"], consent=True)


def _folder(root, job):
    (folder,) = root.glob("**/site-grid-local/" + job["site_grid_run_id"] + "-*")
    return folder


@pytest.mark.parametrize("plan,order", [("cp2k-pbe", "12"), ("cp2k-pbe-d3", "21")])
def test_serial_fresh_points_history_receipt_and_report(calculate, engine, tmp_path, plan, order):
    c, p = calculate(plan)
    path = external._route(p)
    before = snapshot(tmp_path)
    view, body = _preview(c, p, order)
    assert view["local"]["ready"] and view["local"]["history"] == []
    assert view["local"]["point_seconds"] == 600 and view["local"]["total_seconds"] == 4800
    assert not engine.folders and before == snapshot(tmp_path)
    job = _wait(c, submit(c, path + "run", **body))
    assert job["completed"] == 8 and job["point"] is None
    assert engine.folders == [p["folder"] for p in view["points"]]
    assert len(set(engine.dirs)) == 8 and not any(f.exists() for f in engine.dirs)
    reject(c, path + "run", body)
    folder = _folder(tmp_path, job)
    assert len(snapshot(folder)) == 25
    assert before == {k: v for k, v in snapshot(tmp_path).items() if evidence.DIRECTORY not in k}
    assert p == c.get(url(p)).json()
    query = dict(site._query(p, order), site_grid_run_id=job["site_grid_run_id"])
    reverse = site._query(p, order[::-1])
    reject(c, path + "result", {**query, **reverse})
    assert not _preview(c, p, order[::-1])[0]["local"]["history"]
    assert _preview(c, p, order)[0]["local"]["history"][0]["id"] == job["site_grid_run_id"]
    result = submit(c, path + "result", **query)
    assert result["archive_sha256"] is None and result["batch_sha256"] == view["batch_sha256"]
    assert result["receipt_sha256"] == fingerprint(
        {k: v for k, v in result.items() if k not in ("receipt_sha256", "preview_id", "expires_in")}
    )
    for point in result["points"]:
        log = (folder / point["folder"] / "run.out").read_bytes()
        assert point["output_sha256"] == sha256(log).hexdigest()
        assert (
            point["energy_printed"] in log.decode().splitlines()[point["evidence_lines"]["energy"] - 1]
        )
    for row in result["rows"]:
        a, b = map(Decimal, ENERGIES[row["key"]])
        expected = b - a if order == "12" else a - b
        assert Decimal(row["delta"]["exact_eh"]) == expected
        assert row["delta"]["kj_mol"] == float(expected * Decimal("2625.49964"))
    ticket = _ticket(query, result)
    response = c.post(path + "review", json=ticket)
    assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
    assert response.headers["content-disposition"].endswith('"MolWeave-site-grid-local.zip"')
    files = unpack(response.content)
    assert json.loads(files["manifest.json"])["kind"] == "site-grid-local"
    assert json.loads(files["review.json"]) == {
        k: v for k, v in result.items() if k not in ("preview_id", "expires_in")
    }
    assert len(external._read(files, "points.csv")) == 8
    assert {f: sha256(raw).hexdigest() for f, raw in files.items() if f != "SHA256SUMS"} == {
        f: h for h, f in (line.split("  ") for line in files["SHA256SUMS"].decode().splitlines())
    }
    for word in [
        ticket["preview_id"],
        "SYNTHETIC TEST ONLY",
        "private-marker",
        str(tmp_path),
        p["id"],
        " &COORD",
    ]:
        assert word.encode() not in b"".join(files.values())
    reject(c, path + "review", ticket)
    report = original(c, url(p))
    assert not any("site-grid-local" in k for k in unpack(report))
    assert job["site_grid_run_id"].encode() not in b"".join(unpack(report).values())
    inspect(c, report)


def test_one_use_project_order_revision_installation_and_scope(calculate, engine, monkeypatch):
    c, p = calculate()
    _, other = calculate()
    path = external._route(p)

    def opened():
        return _preview(c, p)[1]

    q = site._query(p, "12")
    for order in ("1", "11", "123"):
        reject(c, path + "local", site._query(p, order), 422)
    for key, value in (("plan_id", "cp2k-pbe-d3"), ("updated_at", "stale"), ("run_id", "0" * 12)):
        reject(c, path + "local", dict(q, **{key: value}))
    reject(c, path + "local", dict(q, surplus="x" * 4096), 413)
    assert c.post(path + "local", json=q, headers={"X-MolWeave-Token": "bad"}).status_code == 403
    reject(c, path + "run", dict(opened(), consent=False), 403)
    for key in ("consent", "files", "archive", "command", "cutoff_ry", "input", "timeout"):
        ticket = opened()
        reject(c, path + "run", dict(ticket, **{key: "private-marker"}), 422)
        reject(c, path + "run", ticket)
    reject(c, external._route(other) + "run", {**opened(), **site._query(other, "12")})
    reject(c, path + "run", {**opened(), **site._query(p, "21")})
    first = opened()
    replacement = opened()
    reject(c, path + "run", first)
    assert submit(c, path + "local-revoke", preview_id=replacement["preview_id"]) == {"revoked": True}
    reject(c, path + "run", replacement)
    portable = external._preview(c, p)[1]
    reject(c, path + "run", portable)
    external._zip(c, p, "inputs", portable)
    ticket = opened()
    engine.exe.write_bytes(b"different executable")
    reject(c, path + "run", ticket)
    ticket = opened()
    (engine.data / "GTH_POTENTIALS").unlink()
    reject(c, path + "run", ticket)
    view, ticket = _preview(c, p)
    assert not view["local"]["ready"] and "外部" in view["local"]["detail"]
    reject(c, path + "run", ticket)
    (engine.data / "GTH_POTENTIALS").write_bytes(b"new")
    monkeypatch.setattr(Previews, "TTL", 0)
    reject(c, path + "run", opened())
    assert not engine.folders


def test_cancel_after_first_point_reconnect_contention_and_retry(calculate, engine, tmp_path):
    c, p = calculate()
    _, other = calculate()
    path = external._route(p)
    reached = threading.Event()

    def stall(folder, raw, cancelled):
        if folder == "7as2":
            reached.set()
            until = time.monotonic() + 10
            while not cancelled() and time.monotonic() < until:
                time.sleep(0.01)
        return raw, b"", ""

    engine.fault = stall
    _, body = _preview(c, p)
    job = submit(c, path + "run", **body)
    assert reached.wait(8)
    cancel = {"job_id": job["id"], "run_id": body["run_id"], "plan_id": body["plan_id"]}
    try:
        reject(c, path + "run", body)
        reject(c, path + "cancel", dict(cancel, run_id="0" * 12))
        reject(c, external._route(other) + "cancel", cancel)
        reject(c, path + "cancel", dict(cancel, plan_id="cp2k-pbe-d3"))
        reject(c, url(p) + "/select", {"plan_id": "cp2k-pbe"})
        site._preview(c, p, "12")
        external._preview(c, p)
        reversed_view, blocked = _preview(c, p, "21")
        assert reversed_view["local"]["active"] is None and not reversed_view["local"]["ready"]
        view, blocked = _preview(c, p)
        current = view["local"]["active"]
        assert current["id"] == job["id"] and not view["local"]["ready"]
        assert current["completed"] == 1 and current["point"] == "7as2"
    finally:
        result = submit(c, path + "cancel", **cancel)
    assert "取消" in result["message"]
    job = _wait(c, job, "failed")
    assert job["completed"] == 1 and "取消" in job["message"]
    assert all(not d.exists() for d in engine.dirs)
    assert list(snapshot(_folder(tmp_path, job))) == ["record.json"]
    reject(c, path + "cancel", cancel)
    reject(c, path + "run", blocked)
    h = _preview(c, p)[0]["local"]["history"]
    assert len(h) == 1 and h[0]["status"] == "cancelled" and h[0]["failed_point"] == "7as2"
    reject(c, path + "result", dict(site._query(p, "12"), site_grid_run_id=h[0]["id"]))
    engine.fault = None
    success, q = _run_local(c, p)
    assert success["completed"] == 8 and len(engine.folders) == 10
    assert submit(c, path + "result", **q)["local"]["id"] != h[0]["id"]


def test_incomplete_points_do_not_combine_and_storage_limit(calculate, engine, tmp_path):
    c, p = calculate("cp2k-pbe-d3")
    path = external._route(p)
    seen = set()
    for i, (reason, modify) in enumerate(
        [
            ("timeout", lambda b: (b, b"", "计算超时")),
            ("process", lambda b: (b, b"", "private-marker")),
            ("invalid", lambda b: (b[:100], b"", "")),
            ("invalid", lambda b: (b.replace(b"input.inp", b"deck.inp"), b"", "")),
            ("quota", lambda b: (b, b"?" * (evidence.MAX_DIAG + 1), "")),
            ("scf", lambda b: (b, b"SCF run NOT converged", "")),
            ("scf", lambda b: (b.replace(b"SCF run converged", b"SCF run NOT converged"), b"", "")),
            ("changed", lambda b: (engine.exe.write_bytes(b"changed") and b, b"", "")),
        ]
    ):

        def fault(folder, raw, cancelled, modify=modify):
            return modify(raw) if folder == "7bs1" else (raw, b"", "")

        engine.fault = fault
        job, query = _run_local(c, p, status="failed")
        assert job["completed"] == 2 and job["point"] == "7bs1" and "private-marker" not in str(job)
        folder = _folder(tmp_path, job)
        assert folder not in seen and list(snapshot(folder)) == ["record.json"]
        seen.add(folder)
        row = json.loads((folder / "record.json").read_bytes())
        assert row["reason"] == reason and row["proof"] is None and row["files"] == {}, i
        reject(c, path + "result", query)
    assert len(engine.folders) == 24
    v, blocked = _preview(c, p)
    assert not v["local"]["ready"] and len(v["local"]["history"]) == 8
    reject(c, path + "run", blocked)
    assert not any(f.exists() for f in engine.dirs)
    assert c.get(url(p)).json() == p
    assert external._preview(c, p)[0]["batch_sha256"] == v["batch_sha256"]


def test_restart_real_http_without_engine_and_no_ticket_reuse(calculate, engine, tmp_path, monkeypatch):
    c, p = calculate("cp2k-pbe-d3")
    path = external._route(p)
    job, query = _run_local(c, p)
    result = submit(c, path + "result", **query)
    ticket = _ticket(query, result)
    for key in ("EXE", "DATA"):
        monkeypatch.delenv("MOLWEAVE_CP2K_" + key, raising=False)
    with server(tmp_path, tmp_path / "local-test.log") as (_, port):
        token = request(port, "/api/bootstrap")["token"]
        site._post(port, token, path + "review", ticket, 409)
        view = request(port, path + "local", site._query(p, "12"), token)
        assert (
            not view["local"]["ready"] and view["local"]["history"][0]["id"] == job["site_grid_run_id"]
        )
        site._post(port, token, path + "run", _ticket(site._query(p, "12"), view), 409)
        reopened = request(port, path + "result", query, token)
        assert reopened["preview_id"] != result["preview_id"]
        assert reopened["receipt_sha256"] == result["receipt_sha256"]
        new = _ticket(query, reopened)
        receipt = unpack(site._post(port, token, path + "review", new, 200))
        assert json.loads(receipt["review.json"])["points"] == result["points"]
        site._post(port, token, path + "review", new, 409)
    assert len(engine.folders) == 8


def test_tampering_private_originals_indexes_and_public_source(calculate, engine, tmp_path):
    c, p = calculate()
    path = external._route(p)
    job, q = _run_local(c, p)
    folder = _folder(tmp_path, job)
    root = tmp_path / p["id"]
    doc = root / "project.json"
    project = json.loads(doc.read_bytes())
    source = next(f for f in project["files"] if f["kind"] == "log" and f["system_id"] == "s1")
    source_log = root / "files" / source["bundle"] / source["path"]

    def receipt():
        return _ticket(q, submit(c, path + "result", **q))

    t = receipt()
    reject(c, path + "review", dict(t, consent=False), 403)
    reject(c, path + "review", t)
    t = receipt()
    submit(c, path + "local-revoke", preview_id=t["preview_id"])
    reject(c, path + "review", t)
    t = receipt()
    reject(c, path + "result", dict(q, run_id="0" * 12))
    reject(c, path + "review", t)
    reject(c, path + "result", dict(q, site_grid_run_id="../private-marker"), 422)
    for file in [
        source_log,
        folder / "7as2" / "input.inp",
        folder / "7ds1" / "run.out",
        folder / "7cs2" / "stderr.txt",
        folder / "record.json",
    ]:
        t = receipt()
        data = file.read_bytes()
        file.write_bytes(data + b"private-marker")
        reject(c, path + "review", t)
        reject(c, path + "result", q)
        file.unlink()
        reject(c, path + "result", q)
        file.write_bytes(data)
        reject(c, path + "review", t)
    extra = folder / "7bs1" / "foreign"
    extra.write_bytes(b"")
    reject(c, path + "result", q)
    extra.unlink()
    log = folder / "7bs1" / "run.out"
    backup = log.read_bytes()
    log.unlink()
    try:
        log.hardlink_to(folder / "7bs2" / "run.out")
        reject(c, path + "result", q)
    finally:
        log.unlink(missing_ok=True)
        log.write_bytes(backup)
    # A new check of the original files must survive a benign unrelated edit.
    t = receipt()
    form = dict(FORM, plan_id=p["selected_plan_id"])
    preview = submit(c, url(p) + "/curation/preview", **form)
    new_project = submit(
        c, url(p) + "/curation/save", **form, confirmed=True, preview_id=preview["preview_id"]
    )
    assert new_project["updated_at"] != p["updated_at"]
    reject(c, path + "review", t)
    reject(c, path + "result", q)
    q.update(updated_at=new_project["updated_at"])
    receipt()
    # Rehash the edited output, record and directory. This cannot replace SCF evidence.
    record = folder / "record.json"
    row = json.loads(record.read_bytes())
    changed = backup.replace(b"SCF run converged", b"SCF run NOT converged")
    assert changed != backup
    log.write_bytes(changed)
    row["files"]["7bs1/run.out"] = sha256(changed).hexdigest()
    record.write_bytes(encode(row))
    folder.rename(folder.with_name(row["id"] + "-" + sha256(record.read_bytes()).hexdigest()))
    reject(c, path + "result", q)
    # Even a damaged local run leaves the independent portable route available.
    external._preview(c, new_project)
    assert len(engine.folders) == 8


def test_unchanged_source_and_durable_publication_required(calculate, engine, tmp_path, monkeypatch):
    from molweave import storage

    c, p = calculate()
    path = external._route(p)
    root = tmp_path / p["id"]
    project = root / "project.json"
    original_bytes = project.read_bytes()

    def alter_source(folder, raw, cancelled):
        if folder == "7ds2":
            item = json.loads(original_bytes)
            item["updated_at"] = "different"
            project.write_bytes(encode(item))
        return raw, b"", ""

    engine.fault = alter_source
    job, q = _run_local(c, p, status="failed")
    assert job["completed"] == 8 and "正在" not in job["message"]
    assert not (root / evidence.DIRECTORY).exists()
    project.write_bytes(original_bytes)
    reject(c, path + "result", q)
    engine.fault = None
    # Exercise the global gate, followed by an atomic-publication failure.
    with _run._GATE:
        blocked, _ = _run_local(c, p, status="failed")
        assert blocked["completed"] == 0 and "占用" in blocked["message"]

    def fail(*args):
        raise OSError("private-marker")

    with monkeypatch.context() as patch:
        patch.setattr(evidence.Path, "rename", fail)
        failed, selection = _run_local(c, p, status="failed")
    assert "private-marker" not in failed["message"]
    assert not list(root.glob(".site-*"))
    assert [r["id"] for r in _preview(c, p)[0]["local"]["history"]] == [blocked["site_grid_run_id"]]
    reject(c, path + "result", selection)
    store = storage.Store(tmp_path)
    project_dict = store.load(p["id"])
    _, count = storage.usage(project_dict)
    monkeypatch.setattr(storage, "MAX_FILES", count + storage.SITE_FILES - 1)
    view, ticket = _preview(c, p)
    assert not view["local"]["ready"]
    reject(c, path + "run", ticket)
    with pytest.raises(storage.Conflict), store.transaction(project_dict):
        pass
    assert project.read_bytes() == original_bytes


def test_review_during_replacement_or_revocation_is_not_delivered(
    calculate, engine, tmp_path, monkeypatch
):
    from concurrent.futures import ThreadPoolExecutor

    from molweave import site_grid_files

    c, p = calculate()
    path = external._route(p)
    job, q = _run_local(c, p)
    file = _folder(tmp_path, job) / "7as2" / "run.out"
    raw = file.read_bytes()
    make = site_grid_files.review
    entered = threading.Event()
    release = threading.Event()

    def wait(data):
        result = make(data)
        entered.set()
        assert release.wait(6)
        return result

    monkeypatch.setattr(site_grid_files, "review", wait)
    with ThreadPoolExecutor(max_workers=1) as executor:
        for mode in ("tamper", "revoke", "race"):
            entered.clear()
            release.clear()
            ticket = _ticket(q, submit(c, path + "result", **q))
            future = executor.submit(c.post, path + "review", json=ticket)
            try:
                assert entered.wait(6)
                if mode == "tamper":
                    file.write_bytes(raw + b"private-marker")
                elif mode == "revoke":
                    submit(c, path + "local-revoke", preview_id=ticket["preview_id"])
                else:
                    reject(c, path + "review", ticket)
            finally:
                release.set()
            response = future.result(timeout=10)
            assert response.status_code == (200 if mode == "race" else 409)
            if mode == "tamper":
                file.write_bytes(raw)
            reject(c, path + "review", ticket)


def test_cancel_before_start_blocks_queued_project_without_starting_engine(calculate, engine):
    c, p = calculate()
    _, second = calculate()
    barrier = threading.Event()
    started = threading.Event()

    def first(folder, raw, cancelled):
        started.set()
        assert barrier.wait(8)
        return raw, b"", "计算超时"

    engine.fault = first
    a = submit(c, external._route(p) + "run", **_preview(c, p)[1])
    assert started.wait(5)
    try:
        route = external._route(second)
        grant = _preview(c, second)[1]
        queued = submit(c, route + "run", **grant)
        assert queued["status"] == "queued" and queued["completed"] == 0
        submit(
            c, route + "cancel", job_id=queued["id"], plan_id=grant["plan_id"], run_id=grant["run_id"]
        )
    finally:
        barrier.set()
    assert "超时" in _wait(c, a, "failed")["message"]
    assert "取消" in _wait(c, queued, "failed")["message"]
    assert engine.folders == ["7as1"]
