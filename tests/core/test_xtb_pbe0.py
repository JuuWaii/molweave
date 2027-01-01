"""Frequency-centre refinement via real application routes and synthetic SCF transcripts."""

import io
import json
import shutil
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient

from molweave import storage, xtb_pbe0, xtb_pbe0_export
from molweave.compute import _conformer_worker as worker
from molweave.compute import _process
from molweave.consent import Previews
from molweave.server import create_app
from tests.compute import xtb_pbe0_fixture as fake
from tests.compute.xtb_thermo_fixture import seed
from tests.compute.xtb_thermo_pair_fixture import examples
from tests.core.test_isotopes import _no_execution, _project_files
from tests.core.test_xtb_pair import Pair, _asset


class Client(Pair):
    def post(self, action, body=None, status=200):
        response = self.c.post(self.url + "pbe0/" + action, json=self.left if body is None else body)
        assert response.status_code == status, response.text[:180]
        assert response.headers["cache-control"] == "no-store"
        if status != 200:
            assert set(response.json()) == {"error"} and "PRIVATE" not in response.text
        if action == "download" and status == 200:
            assert response.headers["content-disposition"].endswith('filename="MolWeave-xtb-pbe0.zip"')
            return response.content
        return response.json()

    def selection(self, basis="def2-SVP"):
        return dict(self.query, pair_id=self.call()["preview_id"], basis=basis, comparable=True)

    def grant_run(self, basis="def2-SVP"):
        q = self.selection(basis)
        view = self.post("preview", q)
        assert view["ready"] and view["a"]["source"]["run_id"] == self.left["run_id"]
        assert view["b"]["source"]["run_id"] == self.other["run_id"]
        assert view["settings"]["basis"] == basis
        return dict(q, preview_id=view["preview_id"], confirmed=True)

    def finish(self, job, status="success"):
        deadline = time.monotonic() + 15
        while job["status"] in ("queued", "running"):
            assert time.monotonic() < deadline
            time.sleep(0.01)
            job = self.c.get("/api/jobs/" + job["id"]).json()
        assert job["status"] == status, job["message"]
        return dict(self.left, batch_id=job["xtb_pbe0_run_id"])

    def result(self, basis="def2-SVP"):
        job = self.post("run", self.grant_run(basis))
        req = self.finish(job)
        return req, self.post("result", req)


@pytest.fixture(scope="module")
def originals(tmp_path_factory):
    store = storage.Store(tmp_path_factory.mktemp("synthetic"))
    items = examples(store)
    items["twice"] = seed(store, repeat=True)
    return {name: store.project_dir(row["id"]) for name, row in items.items()}


@pytest.fixture
def desk(service, originals, tmp_path, monkeypatch):
    _no_execution(monkeypatch)
    monkeypatch.delenv("MOLWEAVE_HOME", raising=False)
    monkeypatch.delenv("MOLWEAVE_PYSCF_PYTHON", raising=False)
    monkeypatch.setattr(_process, "execute", lambda *a, **kw: pytest.fail("solver started"))
    monkeypatch.setattr(xtb_pbe0, "installation", fake.installation)
    monkeypatch.setattr(xtb_pbe0.calc, "execute", fake.execute)

    def project(tag):
        folder = originals[tag]
        copy = tmp_path / folder.name
        if not copy.exists():
            shutil.copytree(folder, copy)
        return copy

    def open_case(a="a", b="b"):
        return Client(service[0], project(a), project(b))

    return open_case


def test_confirmed_application_job_reverse_and_same_project(desk):
    api = desk()
    before = _project_files(api.a.parent)
    req, view = api.result()
    assert api.post("history")["history"][0]["batch_id"] == req["batch_id"]
    root = api.a / storage.PBE0_DIRECTORY
    assert len(list(root.iterdir())) == 1
    assert _project_files(api.a.parent) == {
        **before,
        **{
            key: value
            for key, value in _project_files(api.a.parent).items()
            if key.parts[:2] == (api.a.name, storage.PBE0_DIRECTORY)
        },
    }
    assert view["direction"] == "B-A" and view["basis_functions"] == 24
    assert [p["side"] for p in view["points"]] == ["A", "B"]
    assert view["points"][0]["versions"]["numpy"] == "1.synthetic"
    reverse = desk("b", "a")
    _, other = reverse.result()
    assert other["basis_functions"] == view["basis_functions"] == 24
    assert [r["delta"] for r in view["rows"]] == [-r["delta"] for r in other["rows"]]
    same = desk("twice", "twice")
    req, v = same.result("def2-TZVP")
    assert v["basis_functions"] == 43
    assert v["identical_geometry"] and v["rows"][3]["delta"] == 0
    assert v["a"]["source"]["run_id"] != v["b"]["source"]["run_id"]
    same.post("result", dict(req, run_id=same.other["run_id"]), 409)


def test_real_pair_ticket_required_and_no_engine_no_start(desk, monkeypatch):
    api = desk()
    q = api.selection()
    before = _project_files(api.a.parent)
    uri = api.url + "pbe0/preview"
    for headers, status in (
        ({"X-MolWeave-Token": "bad"}, 403),
        ({"Origin": "https://invalid.example"}, 403),
        ({"X-Api-Key": "PRIVATE"}, 422),
        ({"X-MolWeave-Args": "PRIVATE"}, 422),
    ):
        assert api.c.post(uri, headers=headers, json=q).status_code == status
    assert api.c.post(uri + "?command=x", json=q).status_code == 422
    for text, code in ((" " * 2049, 413), ('{"basis":"def2-SVP",' + json.dumps(q)[1:], 422)):
        assert (
            api.c.post(uri, content=text, headers={"Content-Type": "application/json"}).status_code
            == code
        )
    for diff in (
        {"energy_eh": -80.0},
        {"atoms": []},
        {"command": "PRIVATE"},
        {"basis": "SVP"},
        {"max_seconds": 900},
        {"temperature_k": True},
        {"other": dict(q["other"], path="PRIVATE")},
    ):
        api.post("preview", q | diff, 422)
    api.post("preview", dict(q, comparable=False), 403)
    api.post("preview", dict(q, temperature_k=310.0), 409)
    api.post("preview", dict(q, pair_id="z" * 32), 409)
    for kind in ("negative", "low"):
        blocked = desk("a", kind)
        assert not blocked.call()["ready"]
        blocked.post(
            "preview", dict(blocked.query, pair_id=q["pair_id"], basis="def2-SVP", comparable=True), 409
        )
    with monkeypatch.context() as mp:
        mp.setattr(xtb_pbe0, "installation", lambda: None)
        view = api.post("preview", q)
        assert not view["ready"] and view["preview_id"] is None and "未配置" in view["detail"]
        api.post("run", dict(q, confirmed=True, preview_id="x" * 32), 409)
    assert all(_project_files(api.a.parent)[k] == v for k, v in before.items())
    assert not (api.a / storage.PBE0_DIRECTORY).exists()


def test_linked_permissions_one_shot_isolated_and_condition_bound(desk, monkeypatch):
    api = desk()
    for override, code in (
        ({"confirmed": False}, 403),
        ({"confirmed": 1}, 422),
        ({"basis": "def2-TZVP"}, 409),
        ({"pressure_kpa": 100.0}, 409),
        ({"other": dict(api.other, symmetry_number=1)}, 409),
    ):
        req = api.grant_run()
        api.post("run", req | override, code)
        api.post("run", req, 409)
    req = api.grant_run()
    api.post("revoke", {"preview_id": req["preview_id"]})
    api.post("run", req, 409)
    req = api.grant_run()
    api.call("download", dict(api.query, confirmed=True, preview_id=req["pair_id"]))
    api.post("run", req, 409)
    req = api.grant_run()
    monkeypatch.setattr(Previews, "TTL", -1)
    assert api.post("history")["history"] == []
    expired = api.selection()
    api.post("preview", expired, 409)
    job = api.post("run", req)
    api.finish(job)
    api.post("run", req, 409)
    api.call("download", dict(api.query, confirmed=True, preview_id=req["pair_id"]), 409)


def test_reboot_without_engine_export_requires_two_originals_and_one_new_grant(desk, monkeypatch):
    api = desk()
    req, v = api.result()
    ticket = dict(req, preview_id=v["preview_id"], confirmed=True)
    monkeypatch.setattr(xtb_pbe0, "installation", lambda: None)
    with TestClient(
        create_app(api.a.parent), base_url="http://127.0.0.1:8765", client=("127.0.0.1", 4070)
    ) as c:
        c.headers["X-MolWeave-Token"] = c.get("/api/bootstrap").json()["token"]
        cold = Client(c, api.a, api.b)
        cold.post("download", ticket, 409)
        assert not cold.post("preview", cold.selection())["ready"]
        assert "energy" not in json.dumps(cold.post("history"))
        for confirm in (False, True):
            result = cold.post("result", req)
            assert result["points"] == v["points"] and result["rows"] == v["rows"]
            grant = dict(req, preview_id=result["preview_id"], confirmed=confirm)
            blob = cold.post("download", grant, 200 if confirm else 403)
            cold.post("download", dict(grant, confirmed=True), 409)
    with ZipFile(io.BytesIO(blob)) as z:
        names = set(z.namelist())
        assert not z.testzip()
        sums = z.read("SHA256SUMS").decode().splitlines()
        assert len(sums) == len(names) - 1
        for line in sums:
            digest, name = line.split("  ")
            assert sha256(z.read(name)).hexdigest() == digest
        for side in "AB":
            inp = z.read(side + "/job.json")
            data = worker.validate_pair(inp)
            assert data["pair_sha256"] == v["pair_sha256"]
            assert data["atoms"] == [
                [a["element"], a["xyz_angstrom"]] for a in v[side.lower()]["atoms"]
            ]
            pt = v["points"]["AB".index(side)]
            assert pt["input_sha256"] == worker.digest(inp)
            assert pt["output_sha256"] == worker.digest(z.read(side + "/output.log"))
            assert pt["energy_eh"] == json.loads(z.read(side + "/result.json"))["energy_eh"]
        assert json.loads(z.read("comparison.json"))["rows"] == v["rows"]
        assert "PBE0" in z.read("comparison.csv").decode("utf-8-sig")
        html = z.read("report.html").decode()
        assert "B−A" in html and "<svg" in html and "<script" not in html
        data = b"".join(z.read(n) for n in names)
        for secret in ("PRIVATE", str(api.a.parent), api.a.name, api.b.name, result["preview_id"]):
            assert secret.encode() not in data


def test_cancel_while_a_owns_both_projects_and_recover(desk, monkeypatch):
    api = desk()
    reverse = desk("b", "a")
    other = reverse.grant_run()
    entered = threading.Event()
    stopped = threading.Event()

    def blocked(job, exe, cancelled):
        assert job["side"] == "A"
        entered.set()
        assert stopped.wait(10)
        assert cancelled()
        return "cancelled", {}

    with monkeypatch.context() as mp:
        mp.setattr(xtb_pbe0.calc, "execute", blocked)
        job = api.post("run", api.grant_run())
        try:
            assert entered.wait(10)
            active = api.post("history")["active"]
            assert active["id"] == job["id"] and "单点 A" in active["message"]
            reverse.post("run", other, 409)
            cancel = dict(api.left, job_id=job["id"], batch_id=job["xtb_pbe0_run_id"])
            api.post("cancel", dict(cancel, updated_at="old"), 409)
            reverse.post("cancel", cancel, 409)
            assert api.post("cancel", cancel) == {"cancelled": True}
            api.post("cancel", cancel, 409)
        finally:
            stopped.set()
        req = api.finish(job, "failed")
    assert "取消" in api.post("history")["history"][0]["message"]
    api.post("result", req, 409)
    reverse.post("run", other, 409)
    assert reverse.result()[1]["direction"] == "B-A"


@pytest.mark.parametrize("failure", ["scf", "timeout", "corrupt"])
def test_no_partial_difference_if_b_failed(desk, monkeypatch, failure):
    api = desk()

    def fail_b(job, exe, cancelled):
        if job["side"] == "A":
            return fake.execute(job, exe, cancelled)
        if failure == "corrupt":
            return "success", {"result.json": b"{}", "output.log": b"PRIVATE"}
        return failure, {}

    monkeypatch.setattr(xtb_pbe0.calc, "execute", fail_b)
    req = api.finish(api.post("run", api.grant_run()), "failed")
    (row,) = api.post("history")["history"]
    assert row["status"] == "failed" and "单点 B" in row["message"]
    api.post("result", req, 409)
    (folder,) = (api.a / storage.PBE0_DIRECTORY).iterdir()
    assert [f.name for f in folder.iterdir()] == ["record.json"]
    assert "energy" not in (folder / "record.json").read_text(encoding="utf-8")


def test_stale_before_submit_during_calculation_and_during_delivery(desk, monkeypatch):
    api = desk()
    grant = api.grant_run()

    def change(path):
        raw = path.read_bytes()
        path.write_bytes(raw + b" ")
        return raw

    for path in (api.a / "project.json", _asset(api.b, "s1-xtb-frequencies.out")):
        before = change(path)
        api.post("run", grant, 409)
        path.write_bytes(before)
        api.post("run", grant, 409)
        grant = api.grant_run()
    path = _asset(api.b, "s1-xtb-relax.out")
    raw = path.read_bytes()

    def moved(job, exe, cancelled):
        if job["side"] == "B":
            change(path)
        return fake.execute(job, exe, cancelled)

    with monkeypatch.context() as mp:
        mp.setattr(xtb_pbe0.calc, "execute", moved)
        api.finish(api.post("run", grant), "failed")
    path.write_bytes(raw)
    assert api.post("history")["history"] == []
    req, v = api.result()
    ticket = dict(req, confirmed=True, preview_id=v["preview_id"])
    archive = xtb_pbe0_export.archive
    for path in (
        _asset(api.a, "xtb-relax/input/start.xyz"),
        _asset(api.b, "s1-xtb-frequencies-hessian.json"),
        api.b / "project.json",
        next((api.a / storage.PBE0_DIRECTORY).glob("*/A-output.log")),
    ):
        raw = path.read_bytes()

        def replace(view, files, target=path):
            blob = archive(view, files)
            change(target)
            return blob

        monkeypatch.setattr(xtb_pbe0_export, "archive", replace)
        api.post("download", ticket, 409)
        if path.name != "project.json":
            api.post("result", req, 409)
        path.write_bytes(raw)
        api.post("download", ticket, 409)
        ticket["preview_id"] = api.post("result", req)["preview_id"]
    shutil.rmtree(api.b)
    api.post("result", req, 409)
    api.post("download", ticket, 409)


def test_rehashed_evidence_cannot_override_original_selection_or_solver(desk):
    api = desk()
    req, v = api.result()
    (folder,) = (api.a / storage.PBE0_DIRECTORY).iterdir()
    for name in ("A-job.json", "B-result.json", "B-output.log", "record.json", "conditions"):
        file = folder / ("record.json" if name == "conditions" else name)
        header = folder / "record.json"
        old = header.read_bytes()
        saved = file.read_bytes()
        row = json.loads(old)
        if name == "conditions":
            row["selection"]["pressure_kpa"] = 100.0
        elif name == "record.json":
            row["basis"] = "def2-TZVP"
        else:
            file.write_bytes(saved.replace(b"def2-SVP", b"def2-TZVP"))
            assert file.read_bytes() != saved
            row["files"][name] = worker.digest(file.read_bytes())
        new = worker.encode(row)
        header.write_bytes(new)
        destination = folder.with_name(req["batch_id"] + "-" + worker.digest(new))
        folder.rename(destination)
        api.post("result", req, 409)
        destination.rename(folder)
        file.write_bytes(saved)
        header.write_bytes(old)
    assert api.post("result", req)["rows"] == v["rows"]


def test_late_revocation_engine_change_and_budget(desk, monkeypatch):
    api = desk()
    req, v = api.result()
    grant = dict(req, confirmed=True, preview_id=v["preview_id"])
    archive = xtb_pbe0_export.archive
    in_zip = threading.Event()
    resume = threading.Event()

    def pause(view, files):
        in_zip.set()
        assert resume.wait(10)
        return archive(view, files)

    monkeypatch.setattr(xtb_pbe0_export, "archive", pause)
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(api.post, "download", grant, 409)
        try:
            assert in_zip.wait(10)
            api.post("revoke", {"preview_id": grant["preview_id"]})
        finally:
            resume.set()
        future.result(timeout=10)
    preview = api.grant_run()
    with monkeypatch.context() as mp:
        mp.setattr(xtb_pbe0, "installation", lambda: (None, "other"))
        api.post("run", preview, 409)
    monkeypatch.setattr(storage, "MAX_FILES", 1)
    assert not api.post("preview", api.selection())["ready"]
    assert api.post("result", req)["points"] == v["points"]


def test_history_preserves_original_pair_but_ignores_unrelated_later_edits(desk):
    api = desk()
    req, v = api.result()
    api.post("history", dict(api.left, run_id="0" * 12), 409)
    for path in (api.a, api.b):
        manifest = path / "project.json"
        p = json.loads(manifest.read_bytes())
        p["updated_at"] = "2026-12-01T02:03:04.567+00:00"
        manifest.write_bytes(storage.encode(p))
    api.post("download", dict(req, confirmed=True, preview_id=v["preview_id"]), 409)
    reopened = desk()
    (header,) = reopened.post("history")["history"]
    result = reopened.post("result", dict(reopened.left, batch_id=header["batch_id"]))
    assert result["points"] == v["points"] and result["pair_sha256"] == v["pair_sha256"]


def test_two_ticket_expiry_and_revoke_before_start(desk, monkeypatch):
    api = desk()
    q = api.selection()
    with monkeypatch.context() as mp:
        mp.setattr(Previews, "TTL", -1)
        expired = api.post("preview", q)
    api.post("run", dict(q, preview_id=expired["preview_id"], confirmed=True), 409)
    req = api.grant_run()
    api.call("revoke", {"preview_id": req["pair_id"]})
    api.post("run", req, 409)
    assert not (api.a / storage.PBE0_DIRECTORY).exists()
    req, v = api.result()
    with monkeypatch.context() as mp:
        mp.setattr(Previews, "TTL", -1)
        expired = api.post("result", req)
    api.post("download", dict(req, preview_id=expired["preview_id"], confirmed=True), 409)
    api.post("download", dict(req, preview_id=v["preview_id"], confirmed=True))
