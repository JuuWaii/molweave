"""Batch endpoints use built-in examples and temporary project stores exclusively."""

import hashlib
import io
import json
import os
import time
from zipfile import ZipFile

import pytest

from molweave import assistant, compute, workflow

requires_xtb = pytest.mark.skipif(
    os.getenv("MOLWEAVE_TEST_XTB") != "1", reason="需授权使用独立 tblite 环境"
)


class BatchDesk:
    def __init__(self, service, rdkit=False):
        self.c, self.state = service
        self.url = "/api/projects"
        name = "丁烷" if rdkit else "二甘醇二甲醚"
        sample = next(e for e in self.state["examples"] if name in e["name"])
        self.url += "/" + self.post("", {k: v for k, v in sample.items() if k != "description"})["id"]
        self.plan = {"plan_id": "rdkit-conformers" if rdkit else "xtb-gfn2"}
        self.start = self.post("/select", self.plan)
        if rdkit:
            self.start = self.job("/run", {**self.plan, "engine": "rdkit", "consent": True})
            self.args = {
                **self.plan,
                "source": "rdkit",
                "source_run_id": self.start["results"][0]["run_id"],
                "indices": [2, 1],
            }
        else:
            self.args = {**self.plan, "source": "xyz", "text": self.state["xtb_batch_example"]}

    def post(self, route, payload, expected=200):
        response = self.c.post(self.url + route, json=payload)
        assert response.status_code == expected, response.text[:260]
        return response.json()

    def job(self, route, payload, expected="success"):
        job = self.post(route, payload)
        deadline = time.monotonic() + 90
        while job["status"] in {"queued", "running"} and time.monotonic() < deadline:
            time.sleep(0.05)
            job = self.c.get("/api/jobs/" + job["id"]).json()
        assert job["status"] == expected, job
        return self.c.get(self.url).json()

    def preview(self):
        return self.post("/xtb/preview", self.args)

    def approved(self):
        return {**self.args, "preview_id": self.preview()["preview_id"], "consent": True}

    def archive(self):
        path = self.post("/export", {})["url"]
        with ZipFile(io.BytesIO(self.c.get(path).content)) as z:
            assert z.testzip() is None
            files = {k: z.read(k) for k in z.namelist()}
        for line in files["SHA256SUMS"].decode().splitlines():
            checksum, name = line.split("  ")
            assert hashlib.sha256(files[name]).hexdigest() == checksum
        return files


def test_batch_preview_constraints_and_one_use(service, monkeypatch):
    monkeypatch.delenv("MOLWEAVE_XTB_PYTHON", raising=False)
    desk = BatchDesk(service)
    view = desk.preview()
    assert view["ready"] is False and view["timeout"] == 600
    assert (view["frame_count"], view["atom_count"], view["total_atoms"]) == (3, 24, 72)
    assert (view["charge"], view["multiplicity"]) == (1, 1)
    assert view["assumptions"] and view["purpose"] and "frames" not in view
    assert view["source_sha256"] == hashlib.sha256(desk.args["text"].encode()).hexdigest()
    for args in (
        {"path": "../x"},
        {"indices": [1, 2]},
        {"text": desk.args["text"].replace("Li ", "Na ", 1)},
        {"source_run_id": "1" * 12},
    ):
        desk.post("/xtb/preview", {**desk.args, **args}, 422)
    desk.post("/run", {**desk.plan, "engine": "xtb-batch", "consent": True}, 422)
    desk.post("/xtb/run", {**desk.approved(), "consent": False}, 403)
    ticket = desk.approved()
    changed = dict(ticket, text=ticket["text"] + "\n")
    assert "预览" in str(desk.post("/xtb/run", changed, 409))
    assert "预览" in str(desk.post("/xtb/run", ticket, 409))
    assert "计算环境" in str(desk.post("/xtb/run", desk.approved(), 409))
    assert desk.c.get(desk.url).json() == desk.start


def test_batch_failed_is_recorded_and_never_ranked(service, monkeypatch):
    desk = BatchDesk(service)
    monkeypatch.setattr(compute, "capabilities", lambda: {"xtb": {"available": True}})
    monkeypatch.setattr(
        compute,
        "run_xtb_batch",
        lambda *a, **kw: {
            "results": [
                {"status": "failed", "frame_index": i, "summary": "本次测试未执行计算。"}
                for i in (1, 2, 3)
            ]
        },
    )
    updated = desk.job("/xtb/run", desk.approved(), "failed")
    (row,) = updated["results"]
    assert row["complete"] is False and row["status"] == "failed" and not row["lowest_frame"]
    assert not any(f["relative_kj_mol"] is not None for f in row["frames"])
    desk.post("/assistant/preview", {**desk.plan, "run_id": row["run_id"]}, 409)
    files = desk.archive()
    assert any(k.endswith("s1-xtb-batch.csv") for k in files)
    assert not any("batch-lowest" in k for k in files)
    assert "不给出最低帧" in files["report.html"].decode()


def test_saved_representatives_require_original_bytes(service, tmp_path):
    desk = BatchDesk(service, True)
    assert desk.preview()["indices"] == [2, 1]
    for invalid in (
        {"indices": [1, 1]},
        {"indices": [1, True]},
        {"text": "anything"},
        {"path": "file.xyz"},
    ):
        desk.post("/xtb/preview", {**desk.args, **invalid}, 422)
    desk.post("/xtb/preview", {**desk.args, "source_run_id": "0" * 12}, 409)
    desk.post("/xtb/run", {**desk.approved(), "indices": [1, 2]}, 409)
    ticket = desk.approved()
    (file,) = tmp_path.rglob("s1-conformers.xyz")
    file.write_bytes(file.read_bytes() + b"\n")
    desk.post("/xtb/run", ticket, 409)
    desk.post("/xtb/preview", desk.args, 409)
    assert desk.c.get(desk.url).json() == desk.start


@requires_xtb
@pytest.mark.parametrize("rdkit", [False, True])
def test_batch_local_run_archive_and_scoped_advice(service, monkeypatch, rdkit):
    desk = BatchDesk(service, rdkit)
    args = desk.approved()
    updated = desk.job("/xtb/run", args)
    desk.post("/xtb/run", args, 409)
    row = updated["results"][-1]
    rid = row["run_id"]
    assert updated["results"][:-1] == desk.start["results"]
    assert updated["files"][: len(desk.start["files"])] == desk.start["files"]
    assert updated["selected_plan_id"] == desk.plan["plan_id"] == row["plan_id"]
    assert row["source"] == row["engine"] == "xtb-batch" and row["complete"]
    assert row["batch_source"] == args["source"]
    assert [f["source_index"] for f in row["frames"]] == ([2, 1] if rdkit else [1, 2, 3])
    files = desk.archive()
    prefix = f"results/{rid}/xtb-batch/"
    raw = json.loads(files[prefix + "records/frames.json"])
    assert len(raw) == row["frame_count"] == row["success_count"]
    assert row["input_sha256"] == hashlib.sha256(files[prefix + "input/frames.xyz"]).hexdigest()
    assert json.loads(files["manifest.json"])["xtb_frame_count"] == len(raw)
    assert all(args["preview_id"].encode() not in data for data in files.values())
    if rdkit:
        assert row["source_run_id"] == args["source_run_id"]
        assert prefix + "input/original.xyz" not in files
    else:
        assert files[prefix + "input/original.xyz"] == args["text"].encode()
        assert raw[0]["energy_eh"] == pytest.approx(-32.12154978, abs=5e-6)
    assert files[prefix + "comparison/s1-xtb-batch-lowest.xyz"]
    minimum = min(r["energy_eh"] for r in raw)
    for f, r in zip(row["frames"], raw, strict=True):
        assert f["relative_kj_mol"] == pytest.approx(
            (r["energy_eh"] - minimum) * 2625.49963948, abs=1e-5
        )
        assert len(r["force_vectors_au"]) == row["atom_count"]
    for name in ("report.html", "report.md"):
        text = files[name].decode()
        assert "最大原子力" in text and "自由能" in text and "来源序号" in text
    choice = {**desk.plan, "run_id": rid}
    view = desk.post("/assistant/preview", choice)
    assert view["run_id"] == rid and view["mode"] == "result"
    sent = []

    def intercept(target, payload, key, timeout):
        sent.append(payload.decode("utf-8"))
        reply = {
            "explanation": "请核对输入的代表构象，并检查受力较大的位置。",
            "terms": ["conformer screening"],
            "warnings": ["仍需检查构型采样。"],
            "evidence_ids": [],
        }
        return json.dumps({"choices": [{"message": {"content": json.dumps(reply)}}]}).encode()

    monkeypatch.setattr(assistant._transport, "send", intercept)
    consent = {
        **choice,
        "preview_id": view["preview_id"],
        "consent": True,
        "api_key": "test-only-mock-key",
    }
    plan = desk.post("/assistant/preview", desk.plan)
    desk.post("/assistant", {**consent, "preview_id": plan["preview_id"]}, 409)
    assert not sent
    desk.post("/assistant", consent)
    desk.post("/assistant", consent, 409)
    assert len(sent) == 1 and rid not in sent[0] and updated["id"] not in sent[0]
    assert json.loads(sent[0])["messages"] == view["messages"]
    assert "xyz" not in json.loads(view["messages"][1]["content"])
    assert desk.c.get(desk.url).json() == updated


@requires_xtb
def test_real_partial_never_claims_lowest_frame(service, monkeypatch):
    from molweave.compute import _xtb

    desk = BatchDesk(service)
    build = _xtb.frame_jobs

    def one_cycle(*args):
        jobs = build(*args)
        # Only the test process can change the worker's convergence limit.
        jobs[1]["max_iter"] = 1
        return jobs

    monkeypatch.setattr(_xtb, "frame_jobs", one_cycle)
    p = desk.job("/xtb/run", desk.approved(), "failed")
    (row,) = p["results"]
    assert row["success_count"] == 2 and not row["complete"] and row["lowest_frame"] is None
    assert [r["status"] for r in row["frames"]] == ["success", "failed", "success"]
    assert all(r["relative_kj_mol"] is None and r.get("energy_rank") is None for r in row["frames"])
    files = desk.archive()
    prefix = f"results/{row['run_id']}/xtb-batch/"
    raw = json.loads(files[prefix + "records/frames.json"])
    assert "energy_eh" not in raw[1] and "未收敛" in raw[1]["summary"]
    assert files[prefix + "output/s1-xtb-f01-raw.json"] and files[prefix + "output/s1-xtb-f03-raw.json"]
    assert prefix + "comparison/s1-xtb-batch.csv" in files
    assert not any(f.startswith(prefix + "comparison/") and not f.endswith(".csv") for f in files)
    desk.post("/assistant/preview", {**desk.plan, "run_id": row["run_id"]}, 409)


def test_legacy_representative_count_and_revision_guard(service, tmp_path):
    desk = BatchDesk(service, True)
    path = tmp_path / desk.start["id"] / "project.json"
    p = json.loads(path.read_bytes())
    row = p["results"][0]
    row.pop("representative_count")
    row["status"] = "partial"
    path.write_text(json.dumps(p), encoding="utf-8")
    view = desk.preview()
    assert view["available_count"] >= 2 and any("原采样部分完成" in w for w in view["warnings"])
    assert "representative_count" not in json.loads(path.read_bytes())["results"][0]
    payload = desk.approved()
    desk.post("/references", {"ids": []})
    assert "预览" in str(desk.post("/xtb/run", payload, 409))


def test_result_term_is_not_another_conclusion_field():
    workflow.check_result_terms(
        [
            "free energy",
            "reference state",
            "GFN2-xTB",
            "结合能",
            "离子稳定性",
            "结构稳定性",
            "energy decrease",
        ]
    )
    for claim in (
        "自由能降低",
        "势垒显著升高",
        "能量差三千焦",
        "geometry is fully optimized",
        "free energy decreases",
    ):
        with pytest.raises(RuntimeError, match="已拦截"):
            workflow.check_result_terms([claim])


@requires_xtb
def test_term_claim_in_real_result_explanation_is_rejected_once(service, monkeypatch):
    desk = BatchDesk(service)
    result = desk.job("/xtb/run", desk.approved())
    choice = {**desk.plan, "run_id": result["results"][-1]["run_id"]}
    view = desk.post("/assistant/preview", choice)
    calls = []

    def reply(*args):
        calls.append(1)
        data = {"explanation": "请复核输入构型。", "terms": ["自由能降低"], "warnings": []}
        return json.dumps({"choices": [{"message": {"content": json.dumps(data)}}]}).encode()

    monkeypatch.setattr(assistant._transport, "send", reply)
    request = {**choice, "consent": True, "preview_id": view["preview_id"], "api_key": "local-fake-key"}
    rejected = str(desk.post("/assistant", request, 503))
    assert "检索建议" in rejected and "自由能降低" not in rejected
    desk.post("/assistant", request, 409)
    assert calls == [1] and desk.c.get(desk.url).json() == result
