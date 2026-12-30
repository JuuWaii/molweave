"""Separate worksheet and execution consents. Synthetic states except explicit opt-in."""

import math
import os
import shutil
import time
from threading import Event

import pytest

from molweave import examples, metal_pair, metal_spin, storage, workflow
from molweave.compute import _metal_pair as calc
from molweave.compute import _metal_worker as worker
from molweave.compute import _process
from molweave.consent import Previews
from molweave.models import NewProject, Selection
from tests.compute import metal_fixture as fake
from tests.core.test_frame_project import reject, snapshot, url
from tests.core.test_instances import request, server
from tests.core.test_metal_spin import IRON, MODEL, OXYGENS, _base, _identity, _input, _query
from tests.core.test_report_check import inspect, original, unpack
from tests.core.test_site_energy import _post
from tests.core.test_workbench import submit


def _project(store, model=MODEL, plan="metal-dft"):
    p = workflow.create(store, NewProject(**model))
    if not plan:
        return p
    return workflow.select(store, p, Selection(plan_id=plan))


@pytest.fixture
def desk(service, tmp_path, monkeypatch):
    c, _ = service
    store = storage.Store(tmp_path)
    p = _project(store)
    monkeypatch.setattr(metal_pair, "installation", fake.installation)
    monkeypatch.setattr(calc, "execute", lambda data, *args: ("success", fake.fixture(data)))
    return c, store, p


def _open(c, p, method="pbe", choice=IRON):
    q = _query(p, choice)
    sheet = submit(c, _base(p) + "preview", **q)
    return dict(q, method=method, worksheet_id=sheet["preview_id"])


def _permit(c, p, method="pbe", choice=IRON):
    q = _open(c, p, method, choice)
    v = submit(c, _base(p) + "run-preview", **q)
    assert v["ready"] and v["preview_id"] != q["worksheet_id"] and v["expires_in"] == 600
    assert [w["oxygen"] for w in v["waters"]] == sorted(choice["donors"])
    assert v["settings"]["xc"] == ("pbe0" if method == "pbe0" else "pbe,pbe")
    return dict(q, confirmed=True, preview_id=v["preview_id"])


def _finish(c, job, status="success", seconds=10):
    deadline = time.monotonic() + seconds
    while job["status"] in ("running", "queued"):
        time.sleep(0.02)
        assert time.monotonic() < deadline
        current = c.get("/api/jobs/" + job["id"]).json()
        assert current["metal_run_id"] == job["metal_run_id"]
        job = current
    assert job["status"] == status, job
    return job


def _batch(c, p, method="pbe", choice=IRON, *, status="success", seconds=10):
    q = _permit(c, p, method, choice)
    job = _finish(c, submit(c, _base(p) + "run", **q), status, seconds)
    reject(c, _base(p) + "run", q)
    return dict(_identity(p), run_id=job["metal_run_id"])


def _folder(store, p, key):
    directory = store.project_dir(p["id"]) / storage.METAL_DIRECTORY
    (path,) = directory.glob(key + "-*")
    return path


def _read(c, p, q):
    result = submit(c, _base(p) + "result", **q)
    assert result["run_id"] == q["run_id"]
    one, five = result["states"]
    assert [
        (r["multiplicity"], r["spin"], r["n_alpha"], r["n_beta"], r["target_s2"]) for r in [one, five]
    ] == [(1, 0, 42, 42, 0), (5, 4, 44, 40, 6)]
    assert all(r["converged"] and r["cycles"] == len(r["trace"]) for r in [one, five])
    assert (
        math.isfinite(result["delta_eh"]) and result["delta_eh"] == five["energy_eh"] - one["energy_eh"]
    )
    assert result["delta_kj_mol"] == pytest.approx(2625.49963948 * result["delta_eh"])
    assert all(
        k not in str(result)
        for k in (p["id"], p["direction"], "private-marker", "preview_id", "worksheet_id", "occupied")
    )
    return result


@pytest.mark.parametrize("method", ["pbe0", "pbe"])
def test_persist_original_order_signed_gap_separate_reports(desk, method, monkeypatch):
    c, store, p = desk
    root = store.project_dir(p["id"])
    before = snapshot(root)
    choice = dict(IRON, multiplicities=[5, 1], donors=OXYGENS[::-1])
    q = _batch(c, p, method, choice)
    view = _read(c, p, q)
    assert view["selection"] == choice and view["method"] == method
    assert view["delta_kj_mol"] > 0 if method == "pbe0" else view["delta_kj_mol"] < 0
    assert view["states"][1]["s2_deviation"] == pytest.approx(0.01)
    assert "自旋污染" in str(view["warnings"])
    assert all(r["energy_eh"] != r["trace"][-1]["energy_eh"] for r in view["states"])
    directory = _folder(store, p, q["run_id"])
    assert directory.name == q["run_id"] + "-" + view["record_sha256"]
    assert {f.name for f in directory.iterdir()} == {
        "geometry.xyz",
        "job.json",
        "done.json",
        "record.json",
        "output.log",
    }
    assert all(snapshot(root)[k] == v for k, v in before.items())
    assert store.load(p["id"]) == p
    assert not any(
        j in str((directory / "record.json").read_bytes())
        for j in (p["id"], "worksheet_id", "preview_id")
    )
    report = original(c, url(p))
    assert all(
        storage.METAL_DIRECTORY not in k and q["run_id"].encode() not in v
        for k, v in unpack(report).items()
    )
    inspect(c, report)
    monkeypatch.setattr(metal_pair, "installation", lambda: pytest.fail("no solver on read"))
    again = store.load(p["id"])
    assert _read(c, again, dict(_identity(again), run_id=q["run_id"])) == view


def test_legacy_reordered_deformed_ordinary_xyz_real_http_restart(desk, tmp_path, monkeypatch):
    c, store, _ = desk
    lines = examples.AQUA_IRON.strip().splitlines()
    rows = lines[2:][::-1]
    rows[-2] = "O 2.14 0 0"
    text = "\r\n".join(["19", "private-marker", *rows]) + "\r\n"
    choice = dict(IRON, center=19, donors=[20 - i for i in OXYGENS])
    p = _project(store, _input(text, charge=2))
    p["version"] = "0.107.0"
    (store.project_dir(p["id"]) / "project.json").write_bytes(storage.encode(p))
    q = _batch(c, p, choice=choice)
    view = _read(c, p, q)
    assert view["waters"][-1]["fe_o"] == 2.14 and view["selection"] == choice
    folder = _folder(store, p, q["run_id"])
    assert all(b"private-marker" not in f.read_bytes() for f in folder.iterdir())
    earlier = _permit(c, p, choice=choice)
    before = snapshot(store.project_dir(p["id"]))
    monkeypatch.delenv("MOLWEAVE_PYSCF_PYTHON", raising=False)
    with server(tmp_path, tmp_path / "service.out") as (_, port):
        token = request(port, "/api/bootstrap")["token"]
        path = _base(p)
        _post(port, token, path + "run", earlier, 409)
        history = request(port, path + "history", _identity(p), token)
        assert not history["active"] and history["history"][0]["run_id"] == q["run_id"]
        assert request(port, path + "result", q, token) == view
        sheet = request(port, path + "preview", _query(p, choice), token)
        new = dict(_query(p, choice), method="pbe", worksheet_id=sheet["preview_id"])
        v = request(port, path + "run-preview", new, token)
        assert not v["ready"] and v["preview_id"] is None
    assert snapshot(store.project_dir(p["id"])) == before


def test_cannot_run_other_plans_or_inappropriate_preparations(desk):
    c, store, p = desk
    for plan in (None, "metal-casscf"):
        other = _project(store, plan=plan)
        reject(c, _base(other) + "run-preview", _open(c, other), 422)
    for edit in (
        {"donors": OXYGENS[:-1]},
        {"oxidation": 4},
        {"closed_shell_ligands": False},
        {"multiplicities": [1, 3]},
    ):
        q = _open(c, p, choice=dict(IRON, **edit))
        reject(c, _base(p) + "run-preview", q, 422)
        sheet = dict(_query(p, dict(IRON, **edit)), preview_id=q["worksheet_id"], confirmed=True)
        assert c.post(_base(p) + "export", json=sheet).status_code == 200
    bohr = examples.AQUA_IRON.splitlines()
    bohr[1] = "units=Bohr"
    wrong_unit = _project(store, _input("\n".join(bohr), charge=2))
    reject(c, _base(wrong_unit) + "preview", _query(wrong_unit), 422)
    for comment in ("box 10 10 10", "extxyz", "PCM", "fragment 2", "周期晶胞"):
        xyz = examples.AQUA_IRON.splitlines()
        xyz[1] = comment
        other = _project(store, _input("\n".join(xyz), charge=2))
        reject(c, _base(other) + "run-preview", _open(c, other), 422)
    wrong = _project(store, _input(examples.AQUA_IRON, charge=0))
    reject(c, _base(wrong) + "run-preview", _open(c, wrong), 422)
    assert not any(store.root.glob("*/" + storage.METAL_DIRECTORY))


def test_six_intact_ligands_no_extra_contact(desk):
    _, store, p = desk
    s = metal_spin.inspect(store, p)
    original_atoms = metal_pair.model(s, metal_spin.Selection(**IRON), "pbe")[0]
    for i, value in [
        (0, ["Co", [0, 0, 0]]),
        (1, ["O", [3, 0, 0]]),
        (2, ["H", [0.2, 0, 0]]),
        (3, ["H", [2.14, 0.96, 0]]),
    ]:
        atoms = original_atoms.copy()
        atoms[i] = value
        with pytest.raises(ValueError):
            worker.waters(atoms)
    atoms = original_atoms.copy()
    atoms[2] = ["H", [1.175, 0, 0]]
    atoms[3] = ["H", [2.38, 0.93, 0]]
    with pytest.raises(ValueError, match="短接触"):
        worker.waters(atoms)
    with pytest.raises(ValueError):
        worker.waters(original_atoms[:-1])


def test_preview_identity_and_consent_revocation(desk, monkeypatch):
    c, store, p = desk
    path = _base(p)
    other = _project(store)

    def forbid(*a, **kw):
        pytest.fail("engine probe or network before permission")

    monkeypatch.setattr("socket.create_connection", forbid)
    monkeypatch.setattr("subprocess.Popen", forbid)
    for change, code in [
        ({"confirmed": False}, 403),
        ({"confirmed": 1}, 422),
        ({"method": "pbe0"}, 409),
        ({"multiplicities": [5, 1]}, 409),
        ({"updated_at": "x"}, 409),
        ({"path": "/private-marker"}, 422),
        ({"settings": {"basis": "fake"}}, 422),
    ]:
        permit = _permit(c, p)
        reject(c, path + "run", dict(permit, **change), code)
        reject(c, path + "run", permit)
    permit = _permit(c, p)
    ticket = {"preview_id": permit["preview_id"]}
    reject(c, _base(other) + "run-revoke", ticket)
    reject(c, path + "revoke", ticket)
    assert submit(c, path + "run-revoke", **ticket) == {"revoked": True}
    reject(c, path + "run", permit)
    permit = _permit(c, p)
    submit(c, path + "revoke", preview_id=permit["worksheet_id"])
    reject(c, path + "run", permit)
    permit = _permit(c, p)
    submit_status = c.post(
        path + "export", json=dict(_query(p), preview_id=permit["worksheet_id"], confirmed=True)
    )
    assert submit_status.status_code == 200
    reject(c, path + "run", permit)
    q = _open(c, p)
    monkeypatch.setattr(Previews, "TTL", -1)
    expired = submit(c, path + "run-preview", **q)
    reject(c, path + "run", dict(q, preview_id=expired["preview_id"], confirmed=True))
    assert c.post(path + "run", json=q, headers={"X-MolWeave-Token": "bad"}).status_code == 403
    assert c.post(path + "run", json={"x": "s" * 24576}).status_code == 413
    assert not (store.project_dir(p["id"]) / storage.METAL_DIRECTORY).exists()


def test_two_tabs_cancel_busy_then_retry(desk, monkeypatch):
    c, store, p = desk
    path = _base(p)
    other = _project(store)
    ready = Event()

    def wait(data, exe, cancelled, progress, deadline):
        progress(5)
        ready.set()
        while not cancelled():
            assert time.monotonic() < deadline - 1780
            time.sleep(0.01)
        return "success", fake.fixture(data)

    valid = _permit(c, p)
    late = _permit(c, p)
    stale = _permit(c, p)
    with monkeypatch.context() as m:
        m.setattr(calc, "execute", wait)
        job = submit(c, path + "run", **valid)
        assert ready.wait(5)
        active = submit(c, path + "history", **_identity(p))["active"]
        assert active["id"] == job["id"] and "M=5" in active["message"]
        reject(c, path + "run", late)
        cancel = dict(_identity(p), job_id=job["id"], run_id=job["metal_run_id"])
        reject(c, _base(other) + "cancel", cancel)
        reject(c, path + "cancel", dict(cancel, run_id="1" * 12))
        submit(c, path + "cancel", **cancel)
        assert "取消" in _finish(c, job, "failed")["message"]
        reject(c, path + "cancel", cancel)
    reject(c, path + "run", stale)
    assert submit(c, path + "history", **_identity(p))["history"][0]["status"] == "cancelled"
    reject(c, path + "result", dict(_identity(p), run_id=job["metal_run_id"]))
    _read(c, p, _batch(c, p))


@pytest.mark.parametrize("reason", ["scf", "process", "installation", "timeout", "invalid"])
def test_partial_or_failed_task_never_yields_gap(desk, monkeypatch, reason):
    c, store, p = desk
    monkeypatch.setattr(
        calc,
        "execute",
        lambda *args: ("success" if reason == "invalid" else reason, {"done.json": b"{}"}),
    )
    q = _batch(c, p, status="failed")
    row = submit(c, _base(p) + "history", **_identity(p))["history"][0]
    assert row["message"] == calc.REASONS[reason]
    assert {x.name for x in _folder(store, p, q["run_id"]).iterdir()} == {
        "geometry.xyz",
        "record.json",
        "job.json",
    }
    reject(c, _base(p) + "result", q)


def test_source_evidence_interpreter_and_quota_rechecked(desk, monkeypatch):
    c, store, p = desk
    path = _base(p)
    source = store.file(p, next(f for f in p["files"] if f["path"].endswith("-original.xyz")))
    raw = source.read_bytes()
    q = _permit(c, p)
    with monkeypatch.context() as m:
        m.setattr(metal_pair, "installation", lambda: (fake.installation()[0], "0" * 64))
        reject(c, path + "run", q)
    q = _permit(c, p)
    source.write_bytes(raw + b" ")
    reject(c, path + "run", q)
    source.write_bytes(raw)

    def alter(data, *args):
        source.write_bytes(raw + b" ")
        return "success", fake.fixture(data)

    with monkeypatch.context() as m:
        m.setattr(calc, "execute", alter)
        _batch(c, p, status="failed")
    source.write_bytes(raw)
    assert not submit(c, path + "history", **_identity(p))["history"]
    with monkeypatch.context() as m:
        m.setattr(storage, "MAX_TOTAL", storage.METAL_RESERVE - 1)
        reject(c, path + "run-preview", _open(c, p))
    _read(c, p, _batch(c, p))


def test_missing_replaced_or_wrong_project_evidence(desk):
    c, store, p = desk
    q = _batch(c, p)
    path = _base(p) + "result"
    before = snapshot(store.project_dir(p["id"]))
    folder = _folder(store, p, q["run_id"])
    for item in folder.iterdir():
        raw = item.read_bytes()
        item.write_bytes(raw + b"!")
        reject(c, path, q)
        item.unlink()
        reject(c, path, q)
        item.write_bytes(raw)
    (folder / "unexpected").touch()
    reject(c, path, q)
    (folder / "unexpected").unlink()
    other = _project(store)
    shutil.copytree(folder, store.project_dir(other["id"]) / storage.METAL_DIRECTORY / folder.name)
    reject(c, _base(other) + "result", dict(_identity(other), run_id=q["run_id"]))
    _read(c, p, q)
    assert snapshot(store.project_dir(p["id"])) == before


@pytest.mark.skipif(
    os.environ.get("MW_TEST_METAL_PAIR") != "1", reason="Explicit opt-in, two local PySCF single points"
)
def test_real_pyscf_vertical_pair(service, tmp_path, monkeypatch):
    """Exactly one serial pair. Never use a calculated reference constant as the oracle."""
    assert _process.executable("pyscf").is_file()
    c, _ = service
    store = storage.Store(tmp_path)
    p = _project(store)
    q = _batch(c, p, method=os.environ.get("MW_TEST_METAL_METHOD", "pbe"), seconds=1890)
    result = _read(c, p, q)
    assert result["versions"]["pyscf"] == "2.15.0"
    monkeypatch.delenv("MOLWEAVE_PYSCF_PYTHON")
    assert metal_pair.result(store, store.load(p["id"]), metal_pair.Result(**q)) == result
    print(
        [(r["multiplicity"], r["energy_eh"], r["s2"], r["cycles"]) for r in result["states"]],
        result["delta_kj_mol"],
    )
