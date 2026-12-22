"""One-step continuation, strict replay and independent frequency checks."""

import hashlib
import json

import pytest

from molweave import assistant
from tests.core.test_frequencies import FREQ, _file, _relax
from tests.core.test_relaxation import RELAX, Desk, requires_xtb


def _continue(row):
    return {"source": "relaxed", "source_run_id": row["run_id"], "precision": "tight"}


def test_tier_is_bound_to_the_preview_without_an_engine(service, monkeypatch):
    monkeypatch.delenv("MOLWEAVE_XTB_PYTHON", raising=False)
    d = Desk(service, "四水合")
    args, standard = d.approve(RELAX, source="structure")
    assert (standard["precision"], standard["accuracy"], standard["max_steps"]) == ("standard", 0.1, 80)
    assert standard["force_threshold_eh_bohr"] == 0.0005
    _, tight = d.approve(RELAX, source="structure", precision="tight")
    assert tight["sha256"] == standard["sha256"] and not tight["ready"]
    assert tight["accuracy"] == 0.0001 and tight["force_threshold_eh_bohr"] == 0.00001
    assert tight["max_steps"] == 200 and tight["max_evaluations"] == 401
    maximum, view = d.approve(RELAX, source="structure", precision="tight", max_steps=240)
    assert view["max_evaluations"] == 481 and view["timeout"] == 600
    d.post(RELAX + "/run", {**args, "precision": "tight", "max_steps": 80}, 409)
    d.post(RELAX + "/run", args, 409)
    d.post(RELAX + "/run", {**maximum, "consent": False}, 403)
    d.post(RELAX + "/run", maximum, 409)
    previous = _continue({"run_id": "a" * 12})
    base = {"source": "structure", "precision": "tight", "plan_id": d.plan}
    for invalid in (
        {"precision": "fast"},
        {"precision": True},
        {"precision": None},
        {"max_steps": 241},
        {"max_steps": 0},
        {"max_steps": "1"},
        {"max_steps": False},
        {"precision": "standard", "max_steps": 121},
        {"source": "relaxed"},
        {**previous, "frame_index": 1},
        {**previous, "precision": "standard"},
        {**previous, "source_run_id": "../bad"},
        {"accuracy": 0.0001},
        {"max_evaluations": 481},
    ):
        d.post(RELAX + "/preview", {**base, **invalid}, 422)
    d.post(RELAX + "/preview", {**base, **previous}, 409)
    assert d.read() == d.original


@requires_xtb
def test_tight_failure_does_not_inherit_the_standard_threshold(service):
    d = Desk(service, "线性二氧化碳")
    parent = _relax(d)
    args, _ = d.approve(RELAX, **_continue(parent), max_steps=1)
    p = d.job(RELAX + "/run", args, "failed")
    first, row = p["results"]
    assert first == parent and row["termination"] == "step_limit"
    assert row["precision"] == "tight" and row["accuracy"] == 0.0001
    assert not row["geometry_converged"] and "relaxed_sha256" not in row
    assert row["max_force_eh_bohr"] > row["force_threshold_eh_bohr"] == 0.00001
    d.post(FREQ + "/preview", {"plan_id": d.plan, "source_run_id": row["run_id"]}, 409)
    d.post(RELAX + "/structure", {"plan_id": d.plan, "run_id": row["run_id"]}, 409)
    d.post(RELAX + "/preview", {"plan_id": d.plan, **_continue(row)}, 409)
    z = d.archive()
    assert f"results/{row['run_id']}/xtb-relax/analysis/relaxed.xyz" not in z
    assert "step_limit" in z["report.html"].decode()


@requires_xtb
def test_refine_then_recheck_without_replacing_parent(service, tmp_path, monkeypatch):
    d = Desk(service, "线性二氧化碳")
    parent = _relax(d)
    before = d.read()
    args, view = d.approve(RELAX, **_continue(parent))
    assert view["source_sha256"] == view["sha256"] == parent["relaxed_sha256"]
    assert view["source_index"] is view["frame_index"] is None
    assert _file(tmp_path, before, "analysis/relaxed.xyz").read_bytes() == view["xyz"].encode()
    approval = d.approve(RELAX, source="structure", precision="tight")[0]
    d.post(RELAX + "/run", {**approval, **_continue(parent)}, 409)
    d.post(RELAX + "/run", approval, 409)
    updated = d.job(RELAX + "/run", args)
    d.post(RELAX + "/run", args, 409)
    old, refined = updated["results"]
    assert old == parent and updated["files"][: len(before["files"])] == before["files"]
    for k in ("structures", "systems", "literature", "selected_plan_id", "plans"):
        assert updated[k] == before[k]
    assert refined["start_source"] == "relaxed" and refined["source_run_id"] == old["run_id"]
    assert refined["run_id"] != old["run_id"]
    for k in ("accuracy", "precision", "max_evaluations", "force_threshold_eh_bohr"):
        assert refined[k] == view[k]
    assert refined["max_force_eh_bohr"] <= 0.00001
    d.post(RELAX + "/preview", {"plan_id": d.plan, **_continue(refined)}, 409)
    args, center = d.approve(FREQ, source_run_id=refined["run_id"])
    assert center["source_precision"] == "tight" and center["source_force_threshold_eh_bohr"] == 0.00001
    assert center["force_threshold_eh_bohr"] == 0.0005
    p = d.job(FREQ + "/run", args)
    freq = p["results"][-1]
    assert freq["source_precision"] == "tight" and freq["geometry_sha256"] == refined["relaxed_sha256"]
    monkeypatch.delenv("MOLWEAVE_XTB_PYTHON")
    geometry = {"plan_id": d.plan, "run_id": refined["run_id"]}
    mode = {"plan_id": d.plan, "run_id": freq["run_id"], "mode_index": 1}
    assert d.post(RELAX + "/structure", geometry)["xyz"] == d.post(FREQ + "/mode", mode)["xyz"]
    for r in (refined, freq):
        ai = d.post("/assistant/preview", {"plan_id": d.plan, "run_id": r["run_id"]})
        for private in (
            old["run_id"],
            refined["run_id"],
            freq["run_id"],
            view["sha256"],
            center["xyz"],
        ):
            assert private not in str(ai["messages"])
    z = d.archive()
    m = json.loads(z["manifest.json"])
    assert m["xtb_tight_count"] == m["xtb_refinement_count"] == m["xtb_frequencies_count"] == 1
    assert m["xtb_relax_count"] == 2
    for path in ("report.html", "report.md"):
        report = z[path].decode()
        assert all(
            s in report
            for s in ("精细松弛", "标准松弛", "0.00001 Eh/bohr", old["run_id"], refined["run_id"])
        )
    monkeypatch.setattr(assistant, "advise", lambda *a, **kw: pytest.fail("不得外发受损结果"))
    _file(tmp_path, p, f"{old['run_id']}/xtb-relax/analysis/relaxed.xyz").write_bytes(b"changed")
    d.post(RELAX + "/structure", geometry, 409)
    d.post(FREQ + "/mode", mode, 409)
    d.post(
        "/assistant",
        {"plan_id": d.plan, "run_id": freq["run_id"], "preview_id": ai["preview_id"], "consent": True},
        409,
    )
    d.post("/export", {}, 409)


@requires_xtb
def test_reject_altered_tiers_or_recursive_sources_before_following_them(service, tmp_path):
    d = Desk(service, "线性二氧化碳")
    parent = _relax(d)
    args, _ = d.approve(RELAX, **_continue(parent))
    p = d.read()
    saved = tmp_path / p["id"] / "project.json"
    p = json.loads(saved.read_bytes())
    row = p["results"][0]
    for changes in (
        {"accuracy": 0.0001},
        {"precision": "tight"},
        {"max_evaluations": 481},
        {"start_source": "relaxed", "source_run_id": row["run_id"]},
        {"force_threshold_eh_bohr": 0.00001},
        {"geometry_converged": False},
        {"stop_reason": "step_limit"},
        {"max_steps": float(row["max_steps"])},
    ):
        saved.write_text(json.dumps({**p, "results": [{**row, **changes}]}))
        d.post(RELAX + "/run", args, 409)
    snap = _file(tmp_path, p, "xtb-relax/input/snapshot.json")
    snapshot = json.loads(snap.read_bytes())
    item = next(f for f in p["files"] if f["path"].endswith("xtb-relax/input/snapshot.json"))
    snapshot["preview"].update(**_continue(parent))
    snap.write_text(json.dumps(snapshot))
    item["sha256"] = hashlib.sha256(snap.read_bytes()).hexdigest()
    item["size"] = snap.stat().st_size
    saved.write_text(json.dumps(p))
    detail = d.post(RELAX + "/run", args, 409)
    assert "嵌套来源" in str(detail)
    assert d.read()["results"] == [parent]
