"""An immutable trajectory source, separately authorized fixed-geometry comparison, and replay."""

import csv
import hashlib
import io
import json
from copy import deepcopy

import pytest

from molweave import assistant, batches, compute
from molweave.models import BatchPreview
from molweave.storage import Conflict, Store
from tests.core.test_batches import BatchDesk, requires_xtb
from tests.core.test_frequencies import _file


def source(d, *, text=None, measurements=True):
    demo = d.state["xtb_trajectory_example"]
    assert demo["text"] == d.state["xtb_batch_example"]
    assert demo["measurements"] == [{"atoms": [24, i]} for i in (2, 5, 8)]
    p = d.post(
        "/trajectory",
        {
            **d.plan,
            "system_id": "s1",
            "text": text or demo["text"],
            "measurements": demo["measurements"] if measurements else [],
        },
    )
    d.args = {
        **d.plan,
        "source": "trajectory",
        "source_run_id": p["results"][-1]["run_id"],
        "indices": [3, 1, 2],
    }
    return p


def test_offline_selector_preserves_order_boundaries_and_bytes(service, monkeypatch, tmp_path):
    monkeypatch.delenv("MOLWEAVE_XTB_PYTHON", raising=False)
    d = BatchDesk(service)
    raw = d.args["text"].replace("Diglyme + Li(+)", "PRIVATE-TEST").replace("\n", "\r\n")
    p = source(d, text=raw)
    row = p["results"][-1]
    preview = d.preview()
    assert preview["ready"] is False and preview["timeout"] == 600
    assert "按选择顺序编号" in preview["assumptions"][0]
    assert preview["total_atoms"] == 72 and preview["charge"] == preview["multiplicity"] == 1
    assert preview["source_run_id"] == row["run_id"]
    assert preview["source_sha256"] == hashlib.sha256(raw.encode()).hexdigest()
    receipt = _file(tmp_path, p, "trajectory/source.json")
    assert (
        preview["origin_sha256"]
        == row["origin_sha256"]
        == hashlib.sha256(receipt.read_bytes()).hexdigest()
    )
    assert preview["indices"] == [3, 1, 2] and preview["available_count"] == 3
    assert "PRIVATE-TEST" not in json.dumps(preview)
    assert preview["sha256"] == hashlib.sha256("".join(preview["preview_frames"]).encode()).hexdigest()
    original = raw.splitlines()
    for i, (index, xyz) in enumerate(zip(preview["indices"], preview["preview_frames"], strict=True)):
        lines = xyz.splitlines()
        assert len(lines) == 26 and lines[0] == "24" and "charge=1 multiplicity=1" in lines[1]
        for j, atom in enumerate(lines[2:]):
            before = original[(index - 1) * 26 + j + 2].split()
            assert atom.split()[0] == before[0]
            assert list(map(float, atom.split()[1:])) == list(map(float, before[1:]))
        for k, m in enumerate(preview["selected_measurements"]):
            assert m["series"][i] == row["measurements"][k]["series"][index - 1]
    args = d.approved()
    d.post("/xtb/run", dict(args, consent=False), 403)
    d.post("/xtb/run", args, 409)
    assert d.c.get(d.url).json() == p


def test_invalid_foreign_changed_and_consumed_selections(service, monkeypatch):
    monkeypatch.delenv("MOLWEAVE_XTB_PYTHON", raising=False)
    d = BatchDesk(service)
    source(d)
    first = d.args.copy()
    pending = d.approved()
    p = source(d, measurements=False)
    assert d.preview()["selected_measurements"] == []
    assert d.args["source_run_id"] != first["source_run_id"]
    d.post("/xtb/run", pending, 409)
    for extra in [
        {"indices": None},
        {"indices": [1]},
        {"indices": [1, 1]},
        {"indices": [1, 2.0]},
        {"indices": [True, 1]},
        {"indices": [0, 3]},
        {"indices": [1, 4]},
        {"indices": [1, 2001]},
        {"indices": list(range(1, 10))},
        {"source_run_id": None},
        {"text": None},
        {"scan": None},
        {"text": d.state["xtb_batch_example"]},
        {"path": "trajectory.xyz"},
        {"source": "xyz"},
        {"preview_frames": []},
        {"charge": 0},
        {"source_index": 1},
        {"engine": "xtb"},
    ]:
        d.post("/xtb/preview", d.args | extra, 422)
    d.post("/xtb/preview", {k: v for k, v in d.args.items() if k != "indices"}, 422)
    d.post("/xtb/preview", d.args | {"plan_id": "rdkit-conformers"}, 409)
    stranger = BatchDesk(service)
    source(stranger)
    d.post("/xtb/preview", stranger.args, 409)
    for change in [first, {"indices": [1, 3, 2]}, stranger.args]:
        args = d.approved()
        d.post("/xtb/run", args | change, 409)
    assert d.c.get(d.url).json() == p


def test_legacy_unmeasured_high_frame_and_unselected_electronic_state(service, tmp_path):
    d = BatchDesk(service)
    first = d.args["text"].splitlines()[:26]
    last = d.args["text"].splitlines()[-26:]
    text = "\n".join(first * 1999 + last) + "\n"
    p = source(d, text=text, measurements=False)
    d.args["indices"] = [2000, 1]
    store = Store(tmp_path)
    legacy = store.load(p["id"])
    legacy["version"] = "0.9.0"
    legacy["results"][0].pop("origin_sha256")
    legacy["files"] = [f for f in legacy["files"] if not f["path"].endswith("trajectory/source.json")]
    store.save(legacy)
    view = d.preview()
    assert view["available_count"] == 2000 and view["indices"] == [2000, 1]
    assert view["preview_frames"][0].splitlines()[-1] == "Li 0.0 0.0 0.35"
    assert view["selected_measurements"] == []
    # Even an unselected frame cannot contradict the shared electronic state.
    text = d.state["xtb_batch_example"].replace("Frame 2 of 3", "charge=0")
    source(d, text=text)
    d.args["indices"] = [3, 1]
    d.post("/xtb/preview", d.args, 422)


def test_checks_before_queue_and_before_engine(service, tmp_path, monkeypatch):
    d = BatchDesk(service)
    p = source(d)
    store = Store(tmp_path)
    original = store.load(p["id"])
    req = BatchPreview(**d.args)
    batch = batches.prepare(store, original, req)

    def fail(*a, **kw):
        pytest.fail("Changed inputs must never start a calculation")

    monkeypatch.setattr(compute, "run_xtb_batch", fail)
    for suffix in [
        "trajectory/trajectory.xyz",
        "trajectory/source.json",
        "s1-trajectory-measurements.csv",
        "s1-trajectory.csv",
        "inputs/xtb/s1-xtb-job.json",
        "structures/s1/s1.xyz",
    ]:
        path = _file(tmp_path, p, suffix)
        old = path.read_bytes()
        path.write_bytes(old + b"x")
        with pytest.raises(Conflict):
            batches.run(store, original, batch)
        d.post("/xtb/preview", d.args, 409)
        path.write_bytes(old)
    for key, val in [("charge", -1), ("multiplicity", 3)]:
        alt = deepcopy(original)
        for field in ("systems", "structures"):
            alt[field][0][key] = val
        with pytest.raises((Conflict, ValueError)):
            batches.prepare(store, alt, req)
    batch.view["indices"] = [2, 1, 3]
    with pytest.raises(Conflict):
        batches.run(store, original, batch)
    assert store.load(p["id"]) == original


@requires_xtb
def test_true_geometry_comparison_report_replay_and_summary(service, tmp_path, monkeypatch):
    d = BatchDesk(service)
    original = source(d, text=d.args["text"].replace("Diglyme + Li(+)", "TEST-RAW-ONLY"))
    pending = d.approved()
    stale = dict(pending, indices=[1, 2, 3])
    d.post("/xtb/run", stale, 409)
    d.post("/xtb/run", pending, 409)
    args = d.approved()
    p = d.job("/xtb/run", args)
    d.post("/xtb/run", args, 409)
    assert p["results"][:-1] == original["results"]
    old, row = p["results"]
    rid = row["run_id"]
    assert row["status"] == "success" and row["complete"] and row["lowest_frame"] == 2
    assert row["batch_source"] == "trajectory" and row["source_run_id"] == old["run_id"]
    assert (
        row["origin_sha256"] == old["origin_sha256"]
        and row["source_sha256"] == old["trajectory_sha256"]
    )
    assert [f["source_index"] for f in row["frames"]] == [3, 1, 2]
    assert [f["relative_kj_mol"] for f in row["frames"]] == pytest.approx(
        [17.19846, 0, 5.28142], abs=0.002
    )
    files = d.archive()
    prefix = f"results/{rid}/xtb-batch/"
    assert prefix + "input/original.xyz" not in files
    assert json.loads(files["manifest.json"])["xtb_trajectory_batch_count"] == 1
    assert json.loads(files[prefix + "records/trajectory.json"]) == row
    assert b"TEST-RAW-ONLY" not in files[prefix + "input/snapshot.json"]
    assert not any(args["preview_id"].encode() in data for data in files.values())
    table = files[prefix + "records/trajectory-comparison.csv"]
    values = list(csv.DictReader(io.StringIO(table.decode())))
    assert len(values) == 3
    for rec, frame in zip(values, row["frames"], strict=True):
        assert rec["source_run_id"] == old["run_id"] and rec["batch_run_id"] == rid
        assert int(rec["frame_index"]) == frame["frame_index"]
        assert int(rec["source_index"]) == frame["source_index"]
        assert float(rec["relative_kj_mol"]) == frame["relative_kj_mol"]
        assert (
            float(rec["m3_distance_Li24-O8_A"])
            == old["measurements"][2]["series"][frame["source_index"] - 1]
        )
    for name in ["report.html", "report.md"]:
        report = files[name].decode()
        assert all(
            s in report
            for s in [
                "原始帧号",
                "Li24–O2",
                "原帧几何",
                "3、1、2",
                prefix + "records/trajectory-comparison.csv",
            ]
        )
    relax = {**d.plan, "source": "batch", "source_run_id": rid, "frame_index": 2, "max_steps": 2}
    start = d.post("/xtb/relax/preview", relax)
    assert start["source_index"] == 1 and start["frame_index"] == 2
    choice = {**d.plan, "run_id": rid}
    d.post("/assistant/preview", dict(choice, include_system=True), 409)
    ai = d.post("/assistant/preview", choice)
    summary = ai["result_summary"]
    assert set(summary) == {
        "engine",
        "batch_source",
        "method",
        "basis",
        "status",
        "medium",
        "geometry",
        "complete",
        "frame_count",
        "spread_kj_mol",
        "max_force_eh_bohr",
        "units",
        "limitations",
    }
    assert summary["batch_source"] == "trajectory"
    assert summary["spread_kj_mol"] == row["spread_kj_mol"]
    assert summary["max_force_eh_bohr"] == max(f["max_force_eh_bohr"] for f in row["frames"])
    sent = []

    def intercept(target, payload, key, timeout):
        sent.append(payload.decode())
        out = {
            "explanation": "电子能跨度描述所选几何间的总能差异。",
            "terms": ["fixed geometry"],
            "warnings": ["请核对原始帧的原子顺序。"],
            "evidence_ids": [],
        }
        return json.dumps({"choices": [{"message": {"content": json.dumps(out)}}]}).encode()

    monkeypatch.setattr(assistant._transport, "send", intercept)
    ask = dict(choice, preview_id=ai["preview_id"], consent=True, api_key="test-only-mock-key")
    d.post("/assistant", ask)
    d.post("/assistant", ask, 409)
    assert len(sent) == 1 and not any(
        x in sent[0]
        for x in (rid, old["run_id"], p["id"], "TEST-RAW-ONLY", "Li24", "O8", "s1-trajectory")
    )
    assert json.loads(json.loads(sent[0])["messages"][1]["content"]) == {
        "result_summary": summary,
        "evidence": [],
    }
    assert d.c.get(d.url).json() == p
    # No working engine needed to restore a verified historical result.
    monkeypatch.delenv("MOLWEAVE_XTB_PYTHON", raising=False)
    assert d.archive()[prefix + "records/trajectory-comparison.csv"] == table
    store = Store(tmp_path)
    before = store.load(p["id"])
    for key, val in [
        ("indices", [1, 2, 3]),
        ("source_run_id", "0" * 12),
        ("batch_source", "xyz"),
        ("selected_measurements", []),
    ]:
        alt = deepcopy(before)
        alt["results"][-1][key] = val
        store.save(alt)
        d.post("/export", {}, 409)
        d.post("/assistant/preview", choice, 409)
    store.save(before)
    for suffix in [
        "trajectory/trajectory.xyz",
        "records/trajectory-comparison.csv",
        "output/s1-xtb-f02-raw.json",
        "input/snapshot.json",
    ]:
        path = _file(tmp_path, p, suffix)
        data = path.read_bytes()
        path.write_bytes(data + b"!")
        d.post("/xtb/relax/preview", relax, 409)
        d.post("/assistant/preview", choice, 409)
        d.post("/export", {}, 409)
        path.write_bytes(data)


@requires_xtb
def test_interrupted_selection_preserves_mapping_without_relative_energy(service, monkeypatch):
    from molweave.compute import _run

    d = BatchDesk(service)
    source(d, measurements=False)
    execute = _run._execute_frame

    def interrupt(exe, work, deadline):
        if json.loads((work / "job.json").read_bytes())["frame_index"] == 2:
            return b"", b"", "Test-only rejected worker"
        return execute(exe, work, deadline)

    monkeypatch.setattr(_run, "_execute_frame", interrupt)
    p = d.job("/xtb/run", d.approved(), "failed")
    row = p["results"][-1]
    assert row["success_count"] == 2 and row["lowest_frame"] is None
    assert row["selected_measurements"] == []
    assert not row["complete"] and row["status"] == "failed"
    d.post(
        "/xtb/relax/preview",
        {**d.plan, "source": "batch", "source_run_id": row["run_id"], "frame_index": 1},
        409,
    )
    d.post("/assistant/preview", {**d.plan, "run_id": row["run_id"]}, 409)
    files = d.archive()
    name = next(n for n in files if n.endswith("/trajectory-comparison.csv"))
    table = list(csv.DictReader(io.StringIO(files[name].decode())))
    assert [x["source_index"] for x in table] == ["3", "1", "2"]
    assert [x["status"] for x in table] == ["success", "failed", "success"]
    assert not any(x["relative_kj_mol"] for x in table)
    assert not table[1]["energy_eh"] and not any("batch-lowest" in key for key in files)


@requires_xtb
def test_zero_and_undefined_angles_survive_real_batch_and_relaxation(service, monkeypatch):
    from tests.core.test_relaxation import RELAX, Desk

    d = Desk(service, "水二聚体距离序列")
    demo = d.boot["trajectory_example"]
    original = d.post(
        "/trajectory",
        {
            "system_id": "s1",
            "plan_id": d.plan,
            "text": demo["text"],
            "measurements": [{"atoms": [3, 1, 4, 5]}, {"atoms": [1, 2, 4, 5]}],
        },
    )
    (parent,) = original["results"]
    body, preview = d.approve(
        "/xtb", source="trajectory", source_run_id=parent["run_id"], indices=[4, 2]
    )
    assert [m["series"] for m in preview["selected_measurements"]] == [[0.0, 0.0], [None, None]]
    batch = d.job("/xtb/run", body)["results"][-1]
    assert batch["selected_measurements"] == preview["selected_measurements"]
    args, start = d.approve(
        RELAX, source="batch", source_run_id=batch["run_id"], frame_index=2, max_steps=120
    )
    assert start["xyz"] == preview["preview_frames"][1] and start["source_index"] == 2
    p = d.job(RELAX + "/run", args)
    assert p["results"][:2] == [parent, batch]
    relaxed = p["results"][-1]
    assert relaxed["start_sha256"] == start["sha256"] and relaxed["source_index"] == 2
    monkeypatch.delenv("MOLWEAVE_XTB_PYTHON", raising=False)
    files = d.archive()
    table = files[f"results/{batch['run_id']}/xtb-batch/records/trajectory-comparison.csv"]
    for row in list(csv.reader(io.StringIO(table.decode())))[1:]:
        assert row[-2:] == ["0.0", ""]
    assert "未定义" in files["report.html"].decode()
    view = d.post("/assistant/preview", {"plan_id": d.plan, "run_id": relaxed["run_id"]})
    assert view["result_summary"]["engine"] == "xtb-relax" and not view["evidence_ids"]
