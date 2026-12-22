"""End-to-end local approvals, retained source frames and geometry reuse."""

import hashlib
import io
import json
import os
import time
from zipfile import ZipFile

import pytest

from molweave import assistant

requires_xtb = pytest.mark.skipif(
    os.getenv("MOLWEAVE_TEST_XTB") != "1", reason="需启用独立 tblite 验收"
)
RELAX = "/xtb/relax"


class Desk:
    def __init__(self, service, name):
        self.c, self.boot = service
        self.url = "/api/projects"
        example = next(e for e in self.boot["examples"] if name in e["name"])
        self.url += "/" + self.post("", {k: v for k, v in example.items() if k != "description"})["id"]
        self.plan = "rdkit-conformers" if name == "丁烷" else "xtb-gfn2"
        self.original = self.post("/select", {"plan_id": self.plan})

    def post(self, path, args, status=200):
        r = self.c.post(self.url + path, json=args)
        assert r.status_code == status, (path, r.text[:180])
        return r.json()

    def read(self):
        return self.c.get(self.url).json()

    def job(self, path, request, expected="success"):
        job = self.post(path, request)
        limit = time.monotonic() + 90
        while job["status"] in {"queued", "running"} and time.monotonic() < limit:
            time.sleep(0.05)
            job = self.c.get("/api/jobs/" + job["id"]).json()
        assert job["status"] == expected, job
        return self.read()

    def approve(self, route, **params):
        request = {"plan_id": self.plan, **params}
        view = self.post(route + "/preview", request)
        return {**request, "preview_id": view["preview_id"], "consent": True}, view

    def archive(self):
        data = self.c.get(self.post("/export", {})["url"]).content
        with ZipFile(io.BytesIO(data)) as z:
            assert z.testzip() is None
            return {k: z.read(k) for k in z.namelist()}


def test_relaxation_offline_preview_is_budgeted_and_source_bound(service, monkeypatch):
    monkeypatch.delenv("MOLWEAVE_XTB_PYTHON", raising=False)
    d = Desk(service, "四水合")
    approval, view = d.approve(RELAX, source="structure")
    assert not view["ready"] and view["max_steps"] == 80 and view["max_evaluations"] == 161
    assert view["atom_count"] == 13 and view["timeout"] == 600
    assert view["sha256"] == hashlib.sha256(view["xyz"].encode()).hexdigest()
    assert (
        view["source_sha256"] == hashlib.sha256(d.original["systems"][0]["text"].encode()).hexdigest()
    )
    for extra in (
        {"max_steps": 121},
        {"max_steps": 0},
        {"max_steps": True},
        {"frame_index": 1},
        {"source": "batch"},
        {"xyz": view["xyz"]},
        {"timeout": 600},
        {"force_threshold_eh_bohr": 1},
    ):
        d.post(RELAX + "/preview", {"source": "structure", "plan_id": d.plan, **extra}, 422)
    d.post(RELAX + "/run", {**approval, "consent": False}, 403)
    d.post(RELAX + "/run", {**approval, "max_steps": 70}, 409)
    d.post(RELAX + "/run", approval, 409)
    d.post(RELAX + "/run", d.approve(RELAX, source="structure")[0], 409)
    d.post("/run", {"plan_id": d.plan, "engine": "xtb-relax", "consent": True}, 422)
    assert d.read() == d.original
    other = Desk(service, "丁烷")
    other.post(RELAX + "/preview", {"plan_id": other.plan, "source": "structure"}, 409)


@requires_xtb
def test_unconverged_last_step_is_diagnostic_only(service):
    d = Desk(service, "二甘醇")
    approval, view = d.approve(RELAX, source="structure", max_steps=1)
    p = d.job(RELAX + "/run", approval, "failed")
    d.post(RELAX + "/run", approval, 409)
    (row,) = p["results"]
    assert row["termination"] == "step_limit" and row["electronic_converged"]
    assert not row["geometry_converged"] and row["steps"] == 1 and len(row["history"]) == 2
    assert row["max_force_eh_bohr"] > view["force_threshold_eh_bohr"]
    assert p["structures"] == d.original["structures"] and not row.get("relaxed_sha256")
    key = {"run_id": row["run_id"], "plan_id": d.plan}
    d.post(RELAX + "/structure", key, 409)
    d.post("/assistant/preview", key, 409)
    d.post("/xtb/frequencies/preview", {"plan_id": d.plan, "source_run_id": row["run_id"]}, 409)
    z = d.archive()
    assert any(n.endswith("/analysis/last.xyz") for n in z)
    assert not any(n.endswith("relaxed.xyz") for n in z)
    for name in ("report.html", "report.md"):
        assert "未收敛" in z[name].decode() and "末次可用点" in z[name].decode()


@requires_xtb
@pytest.mark.parametrize("rdkit", [False, True])
def test_frame_relaxation_retains_original_and_revalidates_copied_geometry(
    service, tmp_path, monkeypatch, rdkit
):
    d = Desk(service, "丁烷" if rdkit else "二甘醇")
    if rdkit:
        source = d.job("/run", {"engine": "rdkit", "plan_id": d.plan, "consent": True})
        batch, _ = d.approve(
            "/xtb", source="rdkit", indices=[2, 1], source_run_id=source["results"][0]["run_id"]
        )
    else:
        batch, _ = d.approve("/xtb", source="xyz", text=d.boot["xtb_batch_example"])
    before = d.job("/xtb/run", batch)
    parent = before["results"][-1]
    index = 1 if rdkit else 2
    args = {"source": "batch", "frame_index": index, "source_run_id": parent["run_id"]}
    approval, view = d.approve(RELAX, **args)
    assert view["sha256"] == parent["frames"][index - 1]["frame_sha256"]
    assert view["source_sha256"] == parent["input_sha256"] and view["source_index"] == 2
    d.post(RELAX + "/run", {**approval, "frame_index": 3 - index}, 409)
    approval, view = d.approve(RELAX, **args)
    p = d.job(RELAX + "/run", approval)
    assert (
        p["results"][:-1] == before["results"] and p["files"][: len(before["files"])] == before["files"]
    )
    for field in ("systems", "structures", "selected_plan_id", "plans", "literature"):
        assert p[field] == before[field]
    row = p["results"][-1]
    assert row["engine"] == row["source"] == "xtb-relax" and row["source_run_id"] == parent["run_id"]
    assert row["geometry_converged"] is row["electronic_converged"] is True
    assert 0 < row["steps"] < row["evaluations"] <= view["max_evaluations"]
    assert row["max_force_eh_bohr"] <= view["force_threshold_eh_bohr"] == 0.0005
    assert row["initial_energy_eh"] == pytest.approx(parent["frames"][index - 1]["energy_eh"], abs=1e-7)
    assert row["final_energy_eh"] < row["initial_energy_eh"]
    key = {"run_id": row["run_id"], "plan_id": d.plan}
    draft = d.post(RELAX + "/structure", key)
    assert d.read() == p and draft["sha256"] == row["relaxed_sha256"]
    assert draft["project"]["systems"][0]["text"] == draft["xyz"]
    downstream = d.c.post("/api/projects", json=draft["project"]).json()
    assert downstream["id"] != p["id"] and not downstream["results"]
    assert any("gaussian" in plan["engines"] for plan in downstream["plans"])
    if rdkit:
        assert any("pyscf" in plan["engines"] for plan in downstream["plans"])
    d.post("/assistant/preview", {**key, "include_system": True}, 409)
    preview = d.post("/assistant/preview", key)
    assert preview["mode"] == "result" and not preview["evidence_ids"]
    assert row["start_sha256"] not in str(preview["result_summary"])
    z = d.archive()
    prefix = "results/" + row["run_id"] + "/xtb-relax/"
    assert json.loads(z["manifest.json"])["xtb_relax_count"] == 1
    assert z[prefix + "input/start.xyz"].decode() == view["xyz"]
    assert z[prefix + "analysis/relaxed.xyz"].decode() == draft["xyz"]
    assert view["preview_id"].encode() not in z[prefix + "input/snapshot.json"]
    assert "局部收敛结构" in z["report.html"].decode()
    assert "不能直接作为本次优化的证据" in z["report.md"].decode()
    assert len(json.loads(z[prefix + "records/relaxation.json"])["trajectory"]) == row["steps"] + 1
    monkeypatch.setattr(assistant, "advise", lambda *a, **kw: pytest.fail("不应发送不一致的记录"))
    file = next(f for f in p["files"] if f["path"] == prefix + "analysis/relaxed.xyz")
    path = tmp_path / p["id"] / "files" / file["bundle"] / file["path"]
    path.write_bytes(b"wrong")
    d.post(RELAX + "/structure", key, 409)
    d.post("/assistant/preview", key, 409)
    d.post("/assistant", {**key, "preview_id": preview["preview_id"], "consent": True}, 409)
    d.post("/export", {}, 409)
