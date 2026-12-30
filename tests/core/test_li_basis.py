"""Dedicated ten-SCF consent, immutable provenance and offline replay."""

import csv
import json
import os
import sys
import threading
import time
from copy import deepcopy
from hashlib import sha256

import pytest

from molweave import __version__, frontier_records, lithium, report_check
from molweave.compute import _li_basis as calc
from molweave.compute import _process
from molweave.compute._li_basis import execute
from molweave.consent import Previews
from molweave.storage import Store
from tests.compute.li_basis_packet import replay
from tests.core import test_research_doc as research
from tests.core.test_frontier import ENV, package, wait
from tests.core.test_report_check import inspect, original, pack, unpack
from tests.core.test_workbench import reset_plan, submit

PLAN = {"plan_id": lithium.CP}
SCOPE = "/li_basis/"


def start(service, example="单水合锂"):
    c, boot = service
    data = next(v for v in boot["examples"] if v["name"] == example)
    p = submit(c, "/api/projects", **{k: v for k, v in data.items() if k != "description"})
    base = "/api/projects/" + p["id"]
    view = submit(c, base + "/select", **PLAN)
    return c, base, view


def ticket(c, base):
    v = submit(c, base + SCOPE + "preview", **PLAN)
    return v, dict(PLAN, preview_id=v["preview_id"], consent=True, confirm_fragments=True)


@pytest.mark.parametrize("example,n,e", [("单水合锂", 4, 12), ("二甘醇二甲醚与锂离子", 24, 76)])
def test_prepare_offline(service, monkeypatch, example, n, e):
    monkeypatch.delenv(ENV, raising=False)
    c, base, p = start(service, example)
    v, q = ticket(c, base)
    assert not v["available"] and v["scf_count"] == 10 and v["timeout_seconds"] == 5400
    assert v["atom_count"] == n and v["electrons"] == e
    assert [g["electrons"] for g in v["cp_fragments"]] == [2, e - 2]
    assert v["xyz"] == p["systems"][0]["text"]
    assert sha256(v["xyz"].encode()).hexdigest() == v["source_sha256"]
    original = submit(c, base + "/pyscf/li-cp/preview", **PLAN)
    assert original["scf_count"] == 5 and original["timeout"] == 600
    assert v["parent_input_sha256"] == original["input_sha256"] != v["input_sha256"]
    files = package(c, base + SCOPE + "inputs", **PLAN, preview_id=v["preview_id"])
    assert sha256(files["job.json"]).hexdigest() == v["input_sha256"]
    assert sha256(files["geometry.xyz"]).hexdigest() == v["geometry_sha256"]
    job = json.loads(files["job.json"])
    steps = list(calc.worker.points(job, "f" * 12))
    small, large = (33, 57) if n == 4 else (205, 377)
    assert [s["basis_functions"] for s in steps] == [
        small,
        9,
        small - 9,
        small,
        small,
        large,
        14,
        large - 14,
        large,
        large,
    ]
    assert [s["electrons"] for s in steps] == [e, 2, e - 2, 2, e - 2] * 2
    assert "done.json" not in files and "未执行" in files["README.txt"].decode()
    assert c.post(base + SCOPE + "run", json=q).status_code == 409
    assert c.get(base).json() == p


@pytest.mark.skipif(os.getenv("MOLWEAVE_TEST_PYSCF") != "1", reason="需明确授权小体系 10 次 PySCF 复算")
def test_live(service, monkeypatch):
    c, base, _ = start(service)
    v, q = ticket(c, base)
    assert v["available"]
    result = wait(c, submit(c, base + SCOPE + "run", **q))
    rid = result["li_basis_run_id"]
    monkeypatch.delenv(ENV, raising=False)
    view = submit(c, base + SCOPE + "result", **PLAN, run_id=rid)
    assert view["delta_cp_kj_mol"] == pytest.approx(7.7892, abs=0.02)
    assert not c.get(base).json()["results"]
    files = package(c, base + SCOPE + "download", **PLAN, run_id=rid, preview_id=view["preview_id"])
    assert json.loads(files["summary.json"])["levels"] == view["levels"]
    receipt = inspect(c, original(c, base))
    assert any("单锂换基组" in row for row in receipt["highlights"])


@pytest.fixture()
def offline(service, monkeypatch):
    monkeypatch.setenv(ENV, sys.executable)
    monkeypatch.setattr(calc, "execute", replay)
    return start(service)


def save(c, base):
    v, q = ticket(c, base)
    assert v["available"]
    job = wait(c, submit(c, base + SCOPE + "run", **q))
    assert c.post(base + SCOPE + "run", json=q).status_code == 409
    return {**PLAN, "run_id": job["li_basis_run_id"]}


def test_history_and_report_are_independent(offline, monkeypatch, tmp_path):
    c, base, p = offline
    store = Store(tmp_path)
    legacy = store.load(p["id"])
    legacy["version"] = "0.83.0"
    store.save(legacy)
    first = save(c, base)
    v = submit(c, base + SCOPE + "result", **first)
    old = dict(first, preview_id=v["preview_id"])
    second = save(c, base)
    assert first != second and c.post(base + SCOPE + "download", json=old).status_code == 409
    monkeypatch.delenv(ENV)
    monkeypatch.setattr(calc, "execute", lambda *a, **kw: pytest.fail("禁止离线补算"))
    reread = c.get(base).json()
    assert reread["results"] == p["results"] == [] and reread["files"] == p["files"]
    assert len(reread["li_basis_runs"]) == 2 and "bundle" not in reread["li_basis_runs"][0]
    v = submit(c, base + SCOPE + "result", **first)
    q = dict(first, preview_id=v["preview_id"])
    assert submit(c, base + SCOPE + "check", **q)["valid"]
    assert (
        c.post(base + SCOPE + "download", json=dict(second, preview_id=q["preview_id"])).status_code
        == 409
    )
    files = package(c, base + SCOPE + "download", **q)
    for secret in (p["id"], q["preview_id"], "Li water teaching guess", str(tmp_path)):
        assert all(secret.encode() not in data for data in files.values())
    draft = research.preview(c, base, **PLAN)
    assert draft["counts"]["results"] == 2
    doc = research.manuscript(research.download(c, base, draft, **PLAN))
    assert doc.count("单锂换基组复算") == doc.count("+7.7892 kJ/mol") == 2
    assert "未见本方案的计算" not in doc
    report = original(c, base)
    raw = unpack(report)
    prefix = f"li_basis/{first['run_id']}/"
    for name in (
        "comparison.csv",
        "points.csv",
        "job.json",
        "done.json",
        "output.log",
        "receipt.json",
        "summary.json",
        "geometry.xyz",
    ):
        assert raw[prefix + name] == files[name]
    rows = list(csv.DictReader(files["comparison.csv"].decode("utf-8-sig").splitlines()))
    assert len(rows) == 3 and float(rows[-1]["cp_kj_mol"]) == v["delta_cp_kj_mol"]
    assert len(list(csv.DictReader(files["points.csv"].decode("utf-8-sig").splitlines()))) == 10
    assert "换基组复算" in raw["report.md"].decode()
    assert "TZVP − SVP" in raw["report.html"].decode()
    assert json.loads(raw["manifest.json"])["li_basis_count"] == 2
    receipt = inspect(c, report)
    assert any("单锂换基组" in r for r in receipt["highlights"])
    assert any(r["purpose"] == "换基组相互作用能对照" for r in receipt["suggestions"])
    # Other tools use the same basename. Never label those as a basis comparison.
    assert "换基组" not in report_check._purpose("conformer-g09/abc/comparison.csv")
    for name in ("comparison.csv", "summary.json", "output.log", "receipt.json", "README.txt"):
        inspect(c, pack({**raw, prefix + name: raw[prefix + name] + b" "}), 422)
    # Simulate the prior report version. Both versions ship the same standalone guide.
    prior = {
        k: v.replace(__version__.encode(), b"0.84.0").replace(
            __version__.replace(".", "_").encode(), b"0_84_0"
        )
        for k, v in raw.items()
    }
    assert inspect(c, pack(prior))["report_version"] == "0.84.0"
    prior[prefix + "README.txt"] += b" "
    inspect(c, pack(prior), 422)
    snapshot = json.loads(raw["metadata/project.json"])
    snapshot["structures"][0]["atoms"][0]["x"] += 1e-6
    inspect(c, pack({**raw, "metadata/project.json": json.dumps(snapshot).encode()}), 422)
    target = next(plan["id"] for plan in reread["plans"] if plan["id"] != lithium.CP)
    prompt = submit(c, base + "/select/preview", plan_id=target)
    assert prompt["counts"]["li_basis_runs"] == 2 and "换基组" in "".join(prompt["warnings"])
    assert "li_basis_runs" not in reset_plan(c, base, target)
    assert c.post(base + SCOPE + "result", json=first).status_code == 409


def test_strict_grant_and_other_task_isolation(offline, service, monkeypatch):
    c, base, p = offline
    _, other, _ = start(service)
    url = base + SCOPE
    monkeypatch.setattr(calc, "execute", lambda *a, **kw: pytest.fail("未授权执行"))
    for field in ("consent", "confirm_fragments"):
        _, q = ticket(c, base)
        assert c.post(url + "run", json={**q, field: False}).status_code == 403
        assert c.post(url + "run", json=q).status_code == 409
        assert c.post(url + "run", json={**q, field: 1}).status_code == 422
    _, q = ticket(c, base)
    assert c.post(url + "preview", json={"plan_id": lithium.PLAN}).status_code == 422
    assert c.post(base + "/frontier/preview", json=PLAN).status_code == 422
    assert c.post(url + "run", json=dict(q, basis="def2-TZVP")).status_code == 422
    assert (
        c.post(url + "run", json={k: v for k, v in q.items() if k != "confirm_fragments"}).status_code
        == 422
    )
    assert (
        c.post(
            url + "run", headers={"Content-Type": "application/json"}, content=b" " * 2049
        ).status_code
        == 413
    )
    assert c.post(url + "run?more=yes", json=q).status_code in (400, 422)
    assert c.post(other + SCOPE + "run", json=q).status_code == 409
    v = submit(c, base + "/pyscf/li-cp/preview", **PLAN)
    assert c.post(url + "run", json=dict(q, preview_id=v["preview_id"])).status_code == 409
    _, q = ticket(c, base)
    assert c.post(base + "/pyscf/li-cp/run", json=q).status_code == 409
    _, old = ticket(c, base)
    ticket(c, base)
    assert c.post(url + "run", json=old).status_code == 409
    monkeypatch.setattr(Previews, "TTL", -1)
    _, stale = ticket(c, base)
    assert c.post(url + "run", json=stale).status_code == 409
    assert c.get(base).json() == p


def test_cancel_and_progress(offline, monkeypatch, service):
    c, base, p = offline
    _, other, _ = start(service)
    ready, release = threading.Event(), threading.Event()

    def pending(engine, exe, work, deadline, *, cancelled):
        assert engine == "pyscf-li-basis" and 5390 < deadline - time.monotonic() <= 5400
        assert not cancelled()
        (work / "progress").write_bytes(b"." * 7)
        assert not cancelled()
        ready.set()
        assert release.wait(10) and cancelled()
        return b"", b"secret stderr", "已取消"

    monkeypatch.setattr(calc, "execute", execute)
    monkeypatch.setattr(_process, "execute", pending)
    _, q = ticket(c, base)
    job = submit(c, base + SCOPE + "run", **q)
    cancel = dict(PLAN, job_id=job["id"])
    try:
        assert ready.wait(10)
        assert "第 7/10" in c.get("/api/jobs/" + job["id"]).json()["message"]
        assert c.post(base + SCOPE + "run", json=q).status_code == 409
        assert c.post(base + "/select", json=PLAN).status_code == 409
        assert c.post(other + SCOPE + "cancel", json=cancel).status_code == 409
        assert c.post(base + "/esp/cancel", json=dict(cancel, plan_id=lithium.PLAN)).status_code == 409
        submit(c, base + SCOPE + "cancel", **cancel)
        assert c.post(base + SCOPE + "cancel", json=cancel).status_code == 409
    finally:
        release.set()
    assert "取消" in wait(c, job, "failed")["message"]
    assert c.get(base).json() == p


def test_incomplete_job_keeps_previous_and_success_can_retry(offline, monkeypatch):
    c, base, _ = offline
    first = save(c, base)
    before = c.get(base).json()

    def incomplete(*args, **kw):
        return replay(*args, **kw, change=lambda rows, _: rows[7].update(converged=False))

    monkeypatch.setattr(calc, "execute", incomplete)
    _, q = ticket(c, base)
    failed = wait(c, submit(c, base + SCOPE + "run", **q), "failed")
    assert "未保存" in failed["message"] and c.get(base).json() == before
    assert c.post(base + SCOPE + "run", json=q).status_code == 409
    monkeypatch.setattr(calc, "execute", replay)
    assert save(c, base) != first
    monkeypatch.setattr(frontier_records, "MAX_RUNS", 2)
    v, q = ticket(c, base)
    assert not v["available"] and "配额" in v["detail"]
    assert c.post(base + SCOPE + "run", json=q).status_code == 409
    assert submit(c, base + SCOPE + "result", **first)["run_id"] == first["run_id"]


def test_verify_before_download_and_report(offline, tmp_path):
    c, base, p = offline
    info = save(c, base)
    v = submit(c, base + SCOPE + "result", **info)
    q = dict(info, preview_id=v["preview_id"])
    store = Store(tmp_path)
    project = store.load(p["id"])
    root = store.project_dir(p["id"]) / "files" / project["li_basis_runs"][0]["bundle"]
    files = [root / n for n in (*calc.limits(None), "receipt.json")]
    files.extend(
        store.file(project, f) for f in project["files"] if f["path"].endswith((".xyz", "-job.json"))
    )
    for path in files:
        raw = path.read_bytes()
        try:
            path.write_bytes(raw + b" ")
            assert c.post(base + SCOPE + "download", json=q).status_code == 409
            assert c.post(base + "/export", json={}).status_code == 409
        finally:
            path.write_bytes(raw)
    event = next(e for e in project["events"] if e.get("li_basis_run_id"))
    event.pop("confirmed_fragments")
    store.save(project)
    assert c.post(base + SCOPE + "result", json=info).status_code == 409


def test_changed_input_during_job(offline, monkeypatch, tmp_path):
    c, base, p = offline
    store = Store(tmp_path)

    def change(*args, **kwargs):
        project = store.load(p["id"])
        project["name"] = "changed"
        store.save(project)
        return replay(*args, **kwargs)

    monkeypatch.setattr(calc, "execute", change)
    _, q = ticket(c, base)
    wait(c, submit(c, base + SCOPE + "run", **q), "failed")
    fresh = store.load(p["id"])
    assert fresh["name"] == "changed" and not fresh.get("li_basis_runs")


def test_original_domain_rechecked(offline, tmp_path):
    c, base, p = offline
    store = Store(tmp_path)
    original_project = store.load(p["id"])
    for change in (
        "solvent",
        "charge",
        "multiplicity",
        "geometry",
        "fragment",
        "state",
        "basis",
        "periodic",
    ):
        project = deepcopy(original_project)
        system = project["systems"][0]
        plan = next(plan for plan in project["plans"] if plan["id"] == lithium.CP)
        if change == "solvent":
            project["solvent"] = "水"
        if change in ("charge", "multiplicity"):
            system[change] += 1
        if change == "geometry":
            system["text"] = system["text"].replace("-1.95", "-5.95")
        if change == "fragment":
            plan["cp_fragments"][0]["atoms"] = [1]
        if change == "state":
            plan["cp_fragments"][1]["electrons"] = 9
        if change == "basis":
            plan["basis"] = "def2-TZVP"
        if change == "periodic":
            project["structures"][0]["periodic"] = True
        store.save(project)
        assert c.post(base + SCOPE + "preview", json=PLAN).status_code == 409
