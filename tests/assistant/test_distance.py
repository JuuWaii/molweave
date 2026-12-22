"""Distance summaries use a rigid built-in XYZ and synthetic records unless xTB is opted in."""

import json
import math
import os
from copy import deepcopy
from hashlib import sha256

import pytest

from molweave import assistant, chemistry, ensemble
from molweave.assistant import _protocol
from molweave.compute._common import EH_KJ
from tests.assistant.test_relaxation import envelope
from tests.assistant.test_result_preview import RID, project_for

SCAN = {"anchor_a": 1, "anchor_b": 4, "start_angstrom": 2.6, "stop_angstrom": 3.8, "count": 7}


def _hash(value):
    return sha256(value.encode()).hexdigest()


def _sample(energies=(-1.0, -1.001, -1.0002)):
    """Mock only the scalar records and file manifest. Use the actual geometry builder."""
    row = {"engine": "xtb-batch"}
    p, plan = project_for(chemistry.xtb_distance_example(), "xtb-gfn2", row)
    p["systems"][0]["name"] = "PRIVATE_NAME"
    p["literature"] = [{"id": "PRIVATE_ID", "title": "PRIVATE_TITLE"}]
    p["search_history"] = [{"terms": ["PRIVATE_TOPIC"]}]
    p["files"] = []
    scan = SCAN | {"count": len(energies)}
    info = ensemble.prepare_distance_frames(p, scan=scan)

    def file(path, content="PRIVATE"):
        digest = _hash(content)
        p["files"].append(
            {
                "scope": "result",
                "run_id": RID,
                "bundle": "c" * 32,
                "path": f"results/{RID}/xtb-batch/{path}",
                "sha256": digest,
            }
        )
        return digest

    file("input/snapshot.json")
    file("records/frames.json")
    low = min(energies)
    row.update(
        system_id="s1",
        method=plan["method"],
        basis=plan["basis"],
        status="success",
        charge=0,
        multiplicity=1,
        calculation_plan_id=plan["id"],
        batch_source="distance",
        source_run_id=None,
        scan=scan,
        indices=info["indices"],
        atom_count=info["atom_count"],
        complete=True,
        frame_count=len(energies),
        success_count=len(energies),
        distances_angstrom=info["distances_angstrom"],
        initial_distance_angstrom=info["initial_distance_angstrom"],
        source_sha256=file("input/original.xyz", p["systems"][0]["text"]),
        input_sha256=file("input/frames.xyz", "".join(info["frames"])),
        lowest_frame=energies.index(low) + 1,
        spread_kj_mol=(max(energies) - low) * EH_KJ,
        frames=[],
        summary="PRIVATE_SUMMARY",
        trajectory=["PRIVATE"],
        raw_log="PRIVATE",
    )
    for i, (xyz, energy, d) in enumerate(
        zip(info["frames"], energies, info["distances_angstrom"], strict=True), 1
    ):
        label = f"s1-xtb-f{i:02d}"
        stem = "output/" + label
        file(stem + "-result.json")
        gap = min(abs(v - energy) for j, v in enumerate(energies, 1) if j != i) * EH_KJ
        row["frames"].append(
            {
                "frame_index": i,
                "source_index": i,
                "distance_angstrom": d,
                "energy_eh": energy,
                "relative_kj_mol": (energy - low) * EH_KJ,
                "energy_rank": sorted(energies).index(energy) + 1,
                "closest_gap_kj_mol": gap,
                "close_pair_le_1_kj_mol": int(gap <= 1.0),
                "max_force_atom": 1,
                "max_force_eh_bohr": 0.01 * i,
                "force_component_rms_eh_bohr": 0.004 * i,
                "frame_sha256": file(stem + ".xyz", xyz),
                "input_sha256": file(stem + "-job.json"),
                "output_sha256": file(stem + ".out"),
                "raw_sha256": file(stem + "-raw.json"),
                "job_label": label,
                "status": "success",
                "summary": "PRIVATE",
                "force_site": "PRIVATE",
            }
        )
    return p, plan


def _reply(view):
    prompt = view["messages"][0]["content"]
    return json.loads(next(line for line in prompt.splitlines() if line.startswith("{")))


def _denied(p, plan):
    with pytest.raises(ValueError) as exc:
        assistant.preview(p, plan, run_id=RID)
    assert "PRIVATE" not in str(exc.value)


def _transport(monkeypatch):
    calls = []

    def send(target, payload, key, timeout):
        assert target.local and key == "synthetic-distance"
        calls.append(json.loads(payload))
        return envelope(_reply(calls[-1]))

    monkeypatch.setattr(assistant._transport, "send", send)
    return calls


@pytest.mark.parametrize(
    "energies,edge",
    [
        ((-1.0, -1.001, -1.0002), False),
        ((-1.0, -1.2, -1.2), True),
        ((-1.0,) * 8, True),
        ((-1.2, -1.0, -1.1), True),
    ],
)
def test_aggregates_only_and_tied_boundaries(monkeypatch, energies, edge):
    p, plan = _sample(energies)
    before = deepcopy(p)
    calls = _transport(monkeypatch)
    monkeypatch.setattr(_protocol, "_evidence", lambda *_: pytest.fail("No evidence lookup for scans"))
    with pytest.raises(ValueError, match="附带体系"):
        assistant.preview(p, plan, run_id=RID, include_system=True)
    view = assistant.preview(p, plan, run_id=RID)
    s = view["result_summary"]
    assert set(s) == {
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
        "lowest_at_boundary",
        "units",
        "limitations",
    }
    assert s["batch_source"] == "distance" and s["geometry"] == "fixed" and s["complete"] is True
    assert s["frame_count"] == len(energies) and s["lowest_at_boundary"] is edge
    assert s["max_force_eh_bohr"] == len(energies) * 0.01
    assert s["spread_kj_mol"] == (max(energies) - min(energies)) * EH_KJ
    assert s["units"] == {"spread_kj_mol": "kJ/mol", "max_force_eh_bohr": "Eh/bohr"}
    assert not calls and not view["evidence_ids"]
    answer = assistant.advise(view, api_key="synthetic-distance")
    assert not answer["evidence_ids"] and "刚性距离采样" in answer["explanation"]
    assert ("出现在采样区间端点" if edge else "出现在区间内部") in answer["explanation"]
    assert p == before and len(calls) == 1 and calls[0]["messages"] == view["messages"]
    assert json.loads(calls[0]["messages"][1]["content"]) == {"result_summary": s, "evidence": []}
    for token in (
        p["id"],
        RID,
        "synthetic-distance",
        "PRIVATE",
        "水二聚体",
        "anchor",
        "fragment",
        "frame_index",
        "source_index",
        "distance_angstrom",
        "energy_eh",
        "atom_count",
        "xyz",
        "sha256",
        "run_id",
        "trajectory",
    ):
        assert token not in str(calls)


def test_scan_manifest_and_geometry_must_agree():
    p, plan = _sample()
    for i in range(len(p["files"])):
        modified = deepcopy(p)
        modified["files"][i]["bundle"] = "a" * 32
        _denied(modified, plan)
    for key, value in (
        ("anchor_a", 4),
        ("anchor_b", True),
        ("count", 4),
        ("start_angstrom", 2.7),
        ("stop_angstrom", math.nan),
        ("text", "PRIVATE"),
    ):
        modified = deepcopy(p)
        modified["results"][0]["scan"][key] = value
        _denied(modified, plan)
    p["systems"][0]["fragments"] = [[1, 2], [3, 4, 5, 6]]
    _denied(p, plan)


@pytest.mark.parametrize(
    "target,change",
    [
        ("batch", {"batch_source": "xyz"}),
        ("batch", {"batch_source": "rdkit"}),
        ("batch", {"source_run_id": "PRIVATE"}),
        ("batch", {"input_sha256": "b" * 64}),
        ("batch", {"source_sha256": "a" * 64}),
        ("batch", {"indices": [True, 2, 3]}),
        ("batch", {"complete": False}),
        ("batch", {"success_count": 2}),
        ("batch", {"frame_count": 2}),
        ("batch", {"lowest_frame": 3}),
        ("batch", {"spread_kj_mol": math.inf}),
        ("batch", {"distances_angstrom": [2.6, 3.1, 3.8]}),
        ("batch", {"initial_distance_angstrom": 1.2}),
        ("frame", {"distance_angstrom": 3.1}),
        ("frame", {"relative_kj_mol": 1e-12}),
        ("frame", {"energy_eh": -1.0001}),
        ("frame", {"energy_rank": True}),
        ("frame", {"closest_gap_kj_mol": 0}),
        ("frame", {"close_pair_le_1_kj_mol": 1}),
        ("frame", {"max_force_atom": 7}),
        ("frame", {"max_force_eh_bohr": -0.1}),
        ("frame", {"force_component_rms_eh_bohr": math.nan}),
        ("frame", {"status": "failed"}),
        ("frame", {"frame_sha256": "a" * 64}),
        ("frame", {"raw_sha256": "b" * 64}),
        ("frame", {"output_sha256": "c" * 64}),
        ("frame", {"job_label": "PRIVATE"}),
    ],
)
def test_invalid_batch_or_point(target, change):
    p, plan = _sample()
    row = p["results"][0]
    (row if target == "batch" else row["frames"][1]).update(change)
    _denied(p, plan)


def test_no_hidden_fields_even_if_both_messages_change(monkeypatch):
    view = assistant.preview(*_sample(), run_id=RID)
    calls = _transport(monkeypatch)
    for patch in (
        {"frames": [{"distance_angstrom": 2.6}]},
        {"anchor_a": 1},
        {"charge": 0},
        {"batch_source": "xyz"},
        {"lowest_at_boundary": 1},
        {"frame_count": 2},
        {"spread_kj_mol": -1},
        {"max_force_eh_bohr": True},
        {"units": {"PRIVATE": "PRIVATE"}},
        {"limitations": ["PRIVATE"]},
        {"source_run_id": "PRIVATE"},
    ):
        other = deepcopy(view)
        other["result_summary"].update(patch)
        other["messages"][1]["content"] = _protocol.encode(
            {"result_summary": other["result_summary"], "evidence": []}
        )
        with pytest.raises(ValueError):
            assistant.advise(other, api_key="synthetic-distance")
    assert not calls


def test_no_unverified_trend_or_physical_claims():
    view = assistant.preview(*_sample(), run_id=RID)
    summary = view["result_summary"]
    answer = _reply(view)
    for claim in (
        "该序列给出了平衡距离",
        "最低点是稳定构型",
        "机理已经成立",
        "能量先降后升",
        "能量随距离增大而减小",
        "最远点可以作为无限远参考",
        "最大原子力就是沿扫描方向的分力",
        "这就是反应路径",
        "由此可知过渡态",
        "能量跨度等于结合能",
        "等同于自由能",
        "存在势垒",
        "最大力为０.０２",
        "interaction energy",
        "transition state",
        "kinetic barrier",
        "reaction mechanism",
        "free energy",
        "equilibrium separation",
        "the energy increases",
    ):
        for change in ({"explanation": claim}, {"warnings": [claim]}, {"terms": [claim]}):
            with pytest.raises(RuntimeError):
                _protocol.parse_response(envelope(answer | change), [], (), summary=summary)
    caveat = answer | {"warnings": ["不能据此确定平衡距离。"]}
    assert (
        _protocol.parse_response(envelope(caveat), [], (), summary=summary)["terms"] == answer["terms"]
    )


def test_derived_jobs_recheck_the_chosen_frame_without_sending_it(monkeypatch):
    from molweave.compute import XTB_MASSES_AMU
    from tests.assistant.test_tight import FID, RUN, STANDARD, _tight

    p, plan = _sample()
    batch = p["results"][0]
    selected = batch["frames"][0]
    later, _ = _tight("batch")
    standard, tight, freq = later["results"][-3:]
    p["results"].extend([standard, tight, freq])
    for f in later["files"]:
        if f["run_id"] == RID:
            continue
        if f["run_id"] == STANDARD and f["path"].endswith("start.xyz"):
            f["sha256"] = selected["frame_sha256"]
        p["files"].append(f)
    for row in (standard, tight, freq):
        row.update(atom_count=6, charge=0)
    standard.update(
        source_sha256=batch["input_sha256"],
        start_sha256=selected["frame_sha256"],
        initial_max_force_eh_bohr=selected["max_force_eh_bohr"],
    )
    standard["history"][0]["max_force_eh_bohr"] = selected["max_force_eh_bohr"]
    freq.update(
        evaluations=73,
        max_evaluations=73,
        mode_count=12,
        modes=freq["modes"][:12],
        masses_amu=[XTB_MASSES_AMU[a["element"]] for a in p["structures"][0]["atoms"]],
    )
    calls = _transport(monkeypatch)
    for rid in (STANDARD, RUN, FID):
        view = assistant.preview(p, plan, run_id=rid)
        assert "已解除刚性条件" in str(view["result_summary"]["limitations"])
        answer = assistant.advise(view, api_key="synthetic-distance")
        assert not answer["evidence_ids"]
        for token in ("anchor", "fragment", "distance_angstrom", "frame_index", "PRIVATE", RID):
            assert token not in str(calls[-1])
        reply = _reply(view) | {"warnings": ["平衡距离已确定。"]}
        with pytest.raises(RuntimeError):
            _protocol.parse_response(envelope(reply), [], (), summary=view["result_summary"])
    assert len(calls) == 3
    # A change to an unselected point also breaks this entire provenance chain.
    batch["frames"][-1]["distance_angstrom"] += 0.1
    for rid in (STANDARD, RUN, FID):
        with pytest.raises(ValueError):
            assistant.preview(p, plan, run_id=rid)


@pytest.mark.skipif(os.getenv("MOLWEAVE_TEST_XTB") != "1", reason="需授权使用独立本机 tblite")
def test_live_water_batch_and_one_use_mock_advice(tmp_path, monkeypatch):
    """A real seven-point scan. AI transport remains a strict in-memory substitute."""
    from fastapi.testclient import TestClient

    from molweave.server import create_app
    from molweave.storage import Store
    from tests.core.test_relaxation import Desk

    calls = _transport(monkeypatch)
    with TestClient(
        create_app(tmp_path), base_url="http://127.0.0.1:8765", client=("127.0.0.1", 4987)
    ) as c:
        boot = c.get("/api/bootstrap").json()
        c.headers["X-MolWeave-Token"] = boot["token"]
        d = Desk((c, boot), "水二聚体距离序列")
        request, preview = d.approve("/xtb", source="distance", scan=SCAN)
        assert preview["ready"] and preview["frame_count"] == SCAN["count"]
        p = d.job("/xtb/run", request)
        row = p["results"][-1]
        assert row["complete"] and row["batch_source"] == "distance"
        selector = {"plan_id": d.plan, "run_id": row["run_id"]}
        d.post("/assistant/preview", selector | {"include_system": True}, 409)
        args, view = d.approve("/assistant", run_id=row["run_id"])
        s = view["result_summary"]
        energies = [f["energy_eh"] for f in row["frames"]]
        assert s["spread_kj_mol"] == (max(energies) - min(energies)) * EH_KJ
        assert s["lowest_at_boundary"] == (min(energies) in (energies[0], energies[-1]))
        assert s["max_force_eh_bohr"] == max(f["max_force_eh_bohr"] for f in row["frames"])
        assert "frames" not in s and "scan" not in s
        d.post("/assistant", args | {"consent": False}, 403)
        d.post("/assistant", args | {"result_summary": s}, 422)
        assert not calls
        args, view = d.approve("/assistant", run_id=row["run_id"])
        approved = args | {"api_key": "synthetic-distance"}
        result = d.post("/assistant", approved)
        assert "刚性距离采样" in result["explanation"]
        assert not result["evidence_ids"] and d.read() == p
        d.post("/assistant", approved, 409)
        assert calls[0]["messages"] == view["messages"]
        for secret in (
            p["id"],
            row["run_id"],
            row["input_sha256"],
            "水二聚体",
            "xyz",
            "anchor",
            "fragment",
            "frame_index",
        ):
            assert secret not in str(calls)
        args, _ = d.approve("/assistant", run_id=row["run_id"])
        store = Store(tmp_path)
        artifact = next(f for f in p["files"] if f["path"].endswith("s1-xtb-f02-raw.json"))
        path = store.file(p, artifact)
        original = path.read_bytes()
        path.write_bytes(b"{}")
        d.post("/assistant", args, 409)
        d.post("/assistant/preview", selector, 409)
        path.write_bytes(original)
        original_project = store.load(p["id"])
        stored = deepcopy(original_project)
        # In-range change at a non-peak point leaves the aggregate unchanged.
        scan = stored["results"][0]
        point = min(scan["frames"], key=lambda f: f["max_force_eh_bohr"])
        point["max_force_eh_bohr"] *= 0.99
        store.save(stored)
        d.post("/assistant/preview", selector, 409)
        # Even removing all scan markers cannot turn it into a normal XYZ batch.
        stored = original_project
        scan = stored["results"][0]
        scan["batch_source"] = "xyz"
        for name in ("scan", "initial_distance_angstrom", "distances_angstrom", "source_sha256"):
            del scan[name]
        for f in scan["frames"]:
            del f["distance_angstrom"]
        store.save(stored)
        d.post("/assistant/preview", selector, 409)
        assert len(calls) == 1
