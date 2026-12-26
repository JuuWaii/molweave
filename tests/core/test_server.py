import threading
import time

import pytest
from fastapi.testclient import TestClient

from molweave import workflow
from molweave.server import create_app

ORIGIN = "http://127.0.0.1:8765"


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(
        workflow, "capabilities", lambda: {"pyscf": {"available": True, "detail": "test"}}
    )
    with TestClient(create_app(tmp_path), base_url=ORIGIN, client=("127.0.0.1", 4000)) as c:
        c.headers["X-MolWeave-Token"] = c.get("/api/bootstrap").json()["token"]
        yield c


def test_loopback_guard(client, tmp_path):
    with TestClient(create_app(tmp_path), base_url=ORIGIN, client=("192.0.2.1", 5)) as remote:
        assert remote.get("/").status_code == 403
    for header in [
        {"Host": "offsite.invalid"},
        {"Origin": "http://localhost:1234"},
        {"Sec-Fetch-Site": "cross-site"},
    ]:
        assert client.get("/api/bootstrap", headers=header).status_code == 403
    assert client.post("/api/projects", headers={"X-MolWeave-Token": ""}, json={}).status_code == 403
    assert client.post("/api/projects", data={"x": "no"}).status_code == 415
    assert (
        client.post("/api/projects", headers={"content-length": "250000000"}, json={}).status_code
        == 413
    )
    assert (
        client.post("/api/projects", json={"name": "a", "direction": "b", "path": "x"}).status_code
        == 422
    )
    r = client.get("/")
    assert r.status_code == 200 and "script-src 'self'" in r.headers["Content-Security-Policy"]
    assert client.get("/api/projects/not-an-id").status_code == 404
    assert client.get("/assets/..%2F..%2Fcontract.md").status_code == 404


def test_authorization_and_lock(client, monkeypatch):
    def fake(module, name, fn):
        monkeypatch.setattr(module, name, fn, raising=False)

    fake(
        workflow.chemistry,
        "project_plans",
        lambda p: [{"id": "test", "ready": True, "engines": ["pyscf"]}],
    )
    fake(workflow.chemistry, "write_gaussian_inputs", None)
    fake(workflow.chemistry, "write_periodic_inputs", None)
    fake(workflow.literature, "search_literature", lambda p, plan, online: [])
    project = client.post("/api/projects", json={"name": "test", "direction": "test"}).json()
    base = "/api/projects/" + project["id"]
    assert client.post(base + "/select", json={"plan_id": "test"}).status_code == 200
    assert client.post(base + "/literature", json={"online": True, "consent": False}).status_code == 403
    assert client.post(base + "/run", json={"engine": "pyscf", "consent": False}).status_code == 403
    assert client.post(base + "/run", json={"engine": "gaussian", "consent": True}).status_code == 409
    job = {"engine": "pyscf", "consent": True}
    assert client.post(base + "/run", json=job).status_code == 409
    entered = threading.Event()
    resume = threading.Event()

    def pause(*args):
        entered.set()
        return resume.wait(5)

    fake(workflow, "authorize", lambda *args: None)
    fake(workflow, "run", pause)
    result = client.post(base + "/run", json=job).json()
    assert entered.wait(1)
    try:
        assert client.post(base + "/run", json=job).status_code == 409
        assert client.post(base + "/select", json={"plan_id": "test"}).status_code == 409
        assert client.get(base).status_code == 200
    finally:
        resume.set()
    for _ in range(40):
        r = client.get("/api/jobs/" + result["id"]).json()
        if r["status"] == "success":
            break
        time.sleep(0.01)
    assert r["status"] == "success"


def test_wrong_log_kept_separate():
    p = {
        "systems": [{"id": "s1", "charge": 0, "multiplicity": 1}],
        "structures": [{"id": "s1", "atoms": [{"element": "He"}]}],
        "warnings": [],
    }
    result = {
        "system_id": "s1",
        "engine": "gaussian",
        "status": "success",
        "summary": "测试",
        "method": "RHF",
        "basis": "STO-3G",
        "atom_count": 6,
    }
    workflow.assess_import(p, {"method": "HF", "basis": "STO-3G"}, result)
    assert result["status"] == "partial" and result["parser_status"] == "success"
    assert "原子数" in p["warnings"][0] and "方法标记" not in p["warnings"][0]
