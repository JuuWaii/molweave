"""Local two-fragment scan, stored geometry and explicit follow-up approval."""

import hashlib
import json
import math

import pytest

from tests.core.test_frequencies import _file
from tests.core.test_relaxation import RELAX, Desk, requires_xtb

SCAN = {"anchor_a": 1, "anchor_b": 4, "start_angstrom": 2.6, "stop_angstrom": 3.8, "count": 7}
EXAMPLE = "水二聚体距离序列"


def test_rigid_scan_preview_and_single_consent(service, monkeypatch):
    d = Desk(service, EXAMPLE)
    body, view = d.approve("/xtb", source="distance", scan=SCAN)
    assert view["scan"] == SCAN
    assert view["indices"] == list(range(1, 8))
    assert view["fragments"] == [[1, 2, 3], [4, 5, 6]]
    assert view["total_atoms"] == 42 and view["timeout"] == 600
    assert view["distances_angstrom"] == pytest.approx([2.6 + 0.2 * i for i in range(7)])
    assert view["sha256"] == hashlib.sha256("".join(view["preview_frames"]).encode()).hexdigest()

    def coordinates(text):
        return [list(map(float, line.split()[1:])) for line in text.splitlines()[2:]]

    start = coordinates(d.original["systems"][0]["text"])
    for xyz, target in zip(view["preview_frames"], view["distances_angstrom"], strict=True):
        frame = coordinates(xyz)
        assert frame[:3] == start[:3] and len(frame) == 6
        assert math.dist(frame[0], frame[3]) == pytest.approx(target)
        for m, n in ((3, 4), (4, 5), (5, 3)):
            assert math.dist(frame[m], frame[n]) == pytest.approx(math.dist(start[m], start[n]))
    args = {"plan_id": d.plan, "source": "distance", "scan": SCAN}
    for extra in (
        {"source": "rdkit"},
        {"source": "xyz", "text": "other"},
        {"indices": None},
        {"source_run_id": "a" * 12},
        {"scan": None},
        {"text": "local"},
        {"path": "/tmp/scan"},
    ):
        d.post("/xtb/preview", {**args, **extra}, 422)
    for changes in (
        {"anchor_a": 0},
        {"anchor_a": True},
        {"anchor_a": 4, "anchor_b": 1},
        {"anchor_b": 7},
        {"anchor_b": 2},
        {"anchor_b": 1},
        {"count": 2},
        {"count": 9},
        {"count": 3.5},
        {"count": "3"},
        {"stop_angstrom": 20.01},
        {"stop_angstrom": 2.6},
        {"stop_angstrom": 2.63},
        {"start_angstrom": 1.0},
        {"start_angstrom": "2.6"},
        {"fragments": [[1], [2]]},
    ):
        d.post("/xtb/preview", {**args, "scan": {**SCAN, **changes}}, 422)
    d.post("/xtb/run", {**body, "consent": False}, 403)
    d.post("/xtb/run", {**body, "scan": {**SCAN, "count": 4}}, 409)
    d.post("/xtb/run", body, 409)
    assert not d.read()["results"]
    monkeypatch.delenv("MOLWEAVE_XTB_PYTHON", raising=False)
    body, view = d.approve("/xtb", source="distance", scan={**SCAN, "stop_angstrom": 2.67, "count": 8})
    if not view["ready"]:
        d.post("/xtb/run", body, 409)


def test_saved_geometry_and_queue_cannot_change_after_preview(service, tmp_path, monkeypatch):
    from molweave import batches
    from molweave.models import BatchPreview
    from molweave.storage import Conflict, Store

    d = Desk(service, EXAMPLE)
    store = Store(tmp_path)
    p = store.load(d.original["id"])
    request = BatchPreview(plan_id=d.plan, source="distance", scan=SCAN)
    batch = batches.prepare(store, p, request)
    monkeypatch.setattr(batches.compute, "run_xtb_batch", lambda *a, **k: pytest.fail("unexpected run"))
    # A changed preview must fail even when the stored project revision is unchanged.
    batch.view["scan"]["count"] = 6
    with pytest.raises(Conflict, match="排队"):
        batches.run(store, p, batch)
    batch = batches.prepare(store, p, request)
    _file(tmp_path, p, "structures/s1/s1-original.xyz").write_bytes(b"changed")
    with pytest.raises(Conflict):
        batches.run(store, p, batch)
    d.post("/xtb/preview", request.model_dump(exclude_none=True), 409)
    assert not d.read()["results"]


@requires_xtb
def test_distance_ledger_replay_derived_job_and_report(service, tmp_path, monkeypatch):
    d = Desk(service, EXAMPLE)
    body, view = d.approve("/xtb", source="distance", scan=SCAN)
    p = d.job("/xtb/run", body)
    d.post("/xtb/run", body, 409)
    (row,) = p["results"]
    rid = row["run_id"]
    assert row["complete"] and row["batch_source"] == "distance" and row["success_count"] == 7
    assert row["scan"] == SCAN and row["input_sha256"] == view["sha256"]
    files = d.archive()
    base = f"results/{rid}/xtb-batch/"
    assert files[base + "input/frames.xyz"].decode() == "".join(view["preview_frames"])
    assert files[base + "input/original.xyz"].decode() == p["systems"][0]["text"]
    assert files[base + "comparison/s1-xtb-batch-lowest.xyz"]
    assert b"distance_angstrom" in files[base + "comparison/s1-xtb-batch.csv"]
    assert json.loads(files["manifest.json"])["xtb_distance_count"] == 1
    for name in ("report.html", "report.md"):
        text = files[name].decode()
        assert all(
            v in text for v in ("刚性片段间距离序列", "实测锚距", "平衡距离", "结合能", "反应路径")
        )
    raw = json.loads(files[base + "records/frames.json"])
    assert json.loads(files[base + "records/distance.json"]) == row
    low = min(item["energy_eh"] for item in raw)
    for r, f, dist in zip(raw, row["frames"], view["distances_angstrom"], strict=True):
        assert r["energy_eh"] == f["energy_eh"]
        assert dist == f["distance_angstrom"]
        assert f["relative_kj_mol"] == pytest.approx((r["energy_eh"] - low) * 2625.49963948, abs=1e-5)
        assert f["max_force_eh_bohr"] == pytest.approx(
            max(math.hypot(*vector) for vector in r["force_vectors_au"])
        )
    summary = {"plan_id": d.plan, "run_id": rid}
    d.post("/assistant/preview", {**summary, "include_system": True}, 409)
    msg = d.post("/assistant/preview", summary)
    assert msg["mode"] == "result" and EXAMPLE not in json.dumps(msg, ensure_ascii=False)
    sel = {"source": "batch", "source_run_id": rid, "frame_index": 3, "max_steps": 120}
    relax, start = d.approve(RELAX, **sel)
    assert start["xyz"] == view["preview_frames"][2] and "解除" in "".join(start["warnings"])
    result = d.job(RELAX + "/run", relax)
    assert result["results"][0] == row and result["results"][1]["start_sha256"] == start["sha256"]
    monkeypatch.delenv("MOLWEAVE_XTB_PYTHON", raising=False)
    assert d.archive()[base + "input/frames.xyz"] == files[base + "input/frames.xyz"]
    ledger = tmp_path / p["id"] / "project.json"
    original = ledger.read_bytes()
    for bad in (
        {"batch_source": "xyz"},
        {"distances_angstrom": [3.0] * 7},
        {"scan": {**SCAN, "anchor_b": 5}},
        {"summary": "edited"},
    ):
        edited = json.loads(original)
        edited["results"][0].update(bad)
        ledger.write_text(json.dumps(edited), encoding="utf-8")
        d.post("/assistant/preview", summary, 409)
        d.post("/export", {}, 409)
    ledger.write_bytes(original)
    _file(tmp_path, p, "output/s1-xtb-f07-raw.json").write_bytes(b"{}")
    d.post("/assistant/preview", summary, 409)
    d.post(RELAX + "/preview", {"plan_id": d.plan, **sel}, 409)
    d.post("/export", {}, 409)


@requires_xtb
def test_distance_partial_is_unranked_and_unusable(service, monkeypatch):
    from molweave.compute import _xtb

    d = Desk(service, EXAMPLE)
    run, view = d.approve("/xtb", source="distance", scan={**SCAN, "count": 3})
    make_jobs = _xtb.frame_jobs

    def interrupt(*args):
        jobs = make_jobs(*args)
        jobs[1]["max_iter"] = 1
        return jobs

    monkeypatch.setattr(_xtb, "frame_jobs", interrupt)
    p = d.job("/xtb/run", run, "failed")
    (row,) = p["results"]
    assert row["success_count"] == 2 and row["lowest_frame"] is None and not row["complete"]
    assert all(r["relative_kj_mol"] is None for r in row["frames"])
    assert row["distances_angstrom"] == view["distances_angstrom"]
    assert not any("/comparison/" in k and not k.endswith(".csv") for k in d.archive())
    d.post("/assistant/preview", {"plan_id": d.plan, "run_id": row["run_id"]}, 409)
    d.post(
        RELAX + "/preview",
        {"plan_id": d.plan, "source": "batch", "source_run_id": row["run_id"], "frame_index": 1},
        409,
    )
