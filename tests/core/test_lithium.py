"""Dedicated consent and offline replay for an isolated Li(H2O)+ job."""

import json
import os
import sys
import time
from copy import deepcopy
from hashlib import sha256

import pytest

from molweave import lithium, report
from molweave.compute import _run
from molweave.storage import Conflict, Store
from tests.core.test_workbench import archive, submit

REQUEST = {"plan_id": lithium.PLAN}
TASK = "inputs/li-pbe0-svp/s1-pyscf-job.json"
SMALL = {
    "name": "单水合锂",
    "direction": "气相固定几何单点复算",
    "systems": [
        {
            "name": "单水合锂",
            "format": "xyz",
            "text": "4\nsynthetic\nO 0 0 0\nH 0.757 0.586 0\nH -0.757 0.586 0\nLi 0 -1.95 0\n",
            "charge": 1,
            "multiplicity": 1,
        }
    ],
}


def choose(c, project=SMALL):
    p = submit(c, "/api/projects", **project)
    base = "/api/projects/" + p["id"]
    return base, submit(c, base + "/select", **REQUEST)


def preview(c, base):
    view = submit(c, base + "/pyscf/li/preview", **REQUEST)
    run = dict(REQUEST, preview_id=view["preview_id"], consent=True)
    return view, run


def finish(c, base, run, expected):
    job = submit(c, base + "/pyscf/li/run", **run)
    deadline = time.monotonic() + 310
    while job["status"] in ("queued", "running") and time.monotonic() < deadline:
        time.sleep(0.1)
        job = c.get("/api/jobs/" + job["id"]).json()
    assert job["status"] == expected, job
    assert c.post(base + "/pyscf/li/run", json=run).status_code == 409
    return c.get(base).json()["results"][-1]


def test_builtin_additive_plan_without_executable(service, monkeypatch):
    monkeypatch.delenv("MOLWEAVE_PYSCF_PYTHON", raising=False)
    c, boot = service
    ex = next(x for x in boot["examples"] if x["name"] == "二甘醇二甲醚与锂离子")
    base, p = choose(c, {k: v for k, v in ex.items() if k != "description"})
    assert [x["id"] for x in p["plans"]] == [
        "xtb-gfn2",
        "cluster-wb97xd",
        "ion-shell-md",
        lithium.CP,
        lithium.PLAN,
    ]
    plan = p["plans"][-1]
    assert plan["task"] == "pyscf-sp" and plan["engines"] == ["pyscf"]
    v, run = preview(c, base)
    assert v["ready"] is False and v["atom_count"] == 24 and v["electrons"] == 76
    assert v["charge"] == v["multiplicity"] == 1 and v["xyz"] == ex["systems"][0]["text"]
    assert v["timeout"] == 300 and v["threads"] == 1 and v["reference"] == "RKS"
    assert c.post(base + "/pyscf/li/run", json=run).status_code == 409
    assert c.get(base).json() == p
    assert p["literature"] and not any(r["verified"] or r["method_verified"] for r in p["literature"])
    search = submit(c, base + "/literature/preview", **REQUEST)
    assert search["terms"] == ["lithium ion", "gas phase", "single point energy", "PBE0", "def2-SVP"]
    assert c.post(base + "/references", json={"ids": [p["literature"][0]["id"]]}).status_code == 422
    files = archive(c, base)
    assert sha256(files[TASK]).hexdigest() == v["input_sha256"]
    assert sha256(files["source/s1.xyz"]).hexdigest() == v["source_sha256"]
    job = json.loads(files[TASK])
    assert (job["grid_level"], job["max_cycle"], job["conv_tol"]) == (3, 80, 1e-10)
    assert not job["fragments"] and job["medium"] == "gas"
    assert not json.loads(files["metadata/evidence.json"])
    for name in ("report.html", "report.md"):
        text = files[name].decode()
        assert "10.1063/1.478522" in text and "10.1039/B508541A" in text
        assert "尚无计算记录" in text
    assert run["preview_id"].encode() not in b"".join(files.values())


@pytest.mark.parametrize(
    "change",
    [
        {"charge": None},
        {"charge": 0},
        {"multiplicity": None},
        {"multiplicity": 3},
        {"fragments": [[1, 2, 3], [4]]},
        {"role": "fragment"},
        {"text": SMALL["systems"][0]["text"].replace("1.95", "4.2")},
    ],
)
def test_unsupported_not_offered(service, change):
    c, _ = service
    item = deepcopy(SMALL)
    item["systems"][0].update(change)
    p = submit(c, "/api/projects", **item)
    assert lithium.PLAN not in [q["id"] for q in p["plans"]]
    assert p.get("li_pbe0_reason") or (not p["structures"] and p["warnings"])
    assert c.post("/api/projects/" + p["id"] + "/pyscf/li/preview", json=REQUEST).status_code == 409


def test_no_bypass_or_cross_project_and_no_implicit_ai(service, monkeypatch):
    monkeypatch.setenv("MOLWEAVE_PYSCF_PYTHON", sys.executable)
    c, _ = service
    base, p = choose(c)
    other, _ = choose(c)
    v, run = preview(c, base)
    assert v["ready"] and sys.executable not in str(v)
    assert v["medium"] == "gas" and not v["density_fitting"]
    message = submit(c, base + "/assistant/preview", **REQUEST)
    assert not message["evidence_ids"] and "result_summary" not in message
    content = json.dumps(message["messages"], ensure_ascii=False)
    assert all(t not in content for t in (p["id"], "synthetic", "0.757", v["input_sha256"], "s1.xyz"))
    for suffix, body, status in (
        ("/pyscf/li/preview", dict(REQUEST, xyz="overwrite"), 422),
        ("/pyscf/li/preview", {"plan_id": "pbe0-svp"}, 409),
        ("/pyscf/li/run", dict(run, consent=False), 403),
        ("/pyscf/li/run", dict(run, consent=1), 422),
        ("/pyscf/li/run", dict(run, timeout=600), 422),
        ("/pyscf/li/run", dict(run, plan_id="pbe0-svp"), 409),
        ("/run", dict(REQUEST, engine="pyscf", consent=True), 409),
        ("/run", {"engine": "pyscf", "consent": True}, 409),
        ("/import", {"system_id": "s1", "text": "fixture", "comparison": True}, 409),
        ("/cube", {"system_id": "s1", "text": "fixture", "quantity": "density"}, 409),
        ("/trajectory", {"system_id": "s1", "text": "fixture"}, 409),
        ("/assistant/preview", dict(REQUEST, run_id="b" * 12), 409),
    ):
        assert c.post(base + suffix, json=body).status_code == status, suffix
    assert c.post(other + "/pyscf/li/run", json=run).status_code == 409
    assert c.post(base + "/pyscf/li/run", json=run).status_code == 409
    assert c.get(base).json() == p
    _, stale = preview(c, base)
    submit(c, base + "/references", ids=[])
    assert c.post(base + "/pyscf/li/run", json=stale).status_code == 409


def test_legacy_fork_and_input_corruption(service, tmp_path):
    c, _ = service
    base, p = choose(c)
    store = Store(tmp_path)
    q = store.load(p["id"])
    task = next(f for f in q["files"] if f["path"] == TASK)
    path = store.file(q, task)
    raw = path.read_bytes()
    _, run = preview(c, base)
    path.write_bytes(raw.replace(b"PBE0", b"FAKE"))
    task["sha256"] = sha256(path.read_bytes()).hexdigest()
    store.save(q)
    assert c.post(base + "/pyscf/li/run", json=run).status_code == 409
    assert c.post(base + "/pyscf/li/preview", json=REQUEST).status_code == 409
    assert c.post(base + "/export", json={}).status_code == 409
    path.write_bytes(raw)
    task["sha256"] = sha256(raw).hexdigest()
    store.save(q)
    xtb = {"plan_id": "xtb-gfn2"}
    submit(c, base + "/select", **xtb)
    # Recreate the original 0.12 plan list, which lacks the additional entry.
    old = store.load(q["id"])
    old["version"] = "0.12.0"
    old["plans"] = [x for x in old["plans"] if x["id"] != lithium.PLAN]
    store.save(old)
    draft = submit(c, base + "/fork", **xtb)["project"]
    assert set(draft) == {"name", "direction", "solvent", "systems"}
    fresh = submit(c, "/api/projects", **draft)
    assert fresh["plans"][-1]["id"] == lithium.PLAN and not fresh["selected_plan_id"]
    assert fresh["id"] != old["id"] and store.load(q["id"]) == old


def test_failure_diagnostics_are_not_results(service, monkeypatch):
    c, _ = service
    monkeypatch.setenv("MOLWEAVE_PYSCF_PYTHON", sys.executable)
    calls = []

    def fail(engine, exe, work, deadline):
        calls.append((engine, json.loads((work / "job.json").read_bytes())))
        return b"", b"test only", "测试用超时"

    monkeypatch.setattr(_run, "execute", fail)
    base, _ = choose(c)
    _, run = preview(c, base)
    row = finish(c, base, run, "failed")
    assert len(calls) == 1 and calls[0][1]["plan_id"] == lithium.PLAN
    assert not row["values"] and "energy_eh" not in row
    files = archive(c, base)
    assert any(name.endswith("-stderr.txt") for name in files)
    assert not any(name.endswith(".cube") for name in files)
    assert "不提供可比较的单点能" in files["report.html"].decode()


@pytest.mark.skipif(os.getenv("MOLWEAVE_TEST_PYSCF") != "1", reason="本机 PySCF 需单独授权")
def test_li_water_real_job_and_offline_recheck(service, tmp_path, monkeypatch):
    c, _ = service
    base, p = choose(c)
    view, run = preview(c, base)
    assert view["ready"]
    row = finish(c, base, run, "success")
    assert row["energy_eh"] == pytest.approx(-83.600476415, abs=2e-6)
    assert row["steps"][0]["electrons"] == 12 and len(row["steps"]) == 1
    assert row["electron_integral"] == pytest.approx(12, abs=1e-6)
    assert not any(k.startswith("interaction") for k in row)
    monkeypatch.delenv("MOLWEAVE_PYSCF_PYTHON")
    assert c.get(base).json()["results"] == [row]
    files = archive(c, base)
    prefix = "results/" + row["run_id"] + "/output/"
    assert files[prefix + lithium.JOB] == files[TASK]
    assert "电子自洽收敛" in files["report.html"].decode()
    for name in ["density", "homo"]:
        assert (
            sha256(files[prefix + "s1-pyscf-" + name + ".cube"]).hexdigest()
            == row["cube_fields"][name]["sha256"]
        )
    store = Store(tmp_path)
    saved = store.load(p["id"])
    for change in ({"energy_eh": 0.0}, {"grid_level": 4}, {"multiplicity": True}, {"status": "failed"}):
        bad = deepcopy(saved)
        bad["results"][0].update(change)
        with pytest.raises(Conflict):
            report.make_archive(store, bad)
    for suffix in ("snapshot.json", "s1-pyscf.out", "s1-pyscf-raw.json", "s1-pyscf-density.cube"):
        bad = deepcopy(saved)
        item = next(f for f in bad["files"] if f["path"] == prefix + suffix)
        path = store.file(bad, item)
        raw = path.read_bytes()
        try:
            changed = raw + b" "
            path.write_bytes(changed)
            item.update(size=len(changed), sha256=sha256(changed).hexdigest())
            with pytest.raises(Conflict):
                report.make_archive(store, bad)
        finally:
            path.write_bytes(raw)
