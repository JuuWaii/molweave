"""Precision-specific result admission. Synthetic fixtures and opt-in local xTB, mock AI only."""

import json
import math
import os
from copy import deepcopy

import pytest

from molweave import assistant
from molweave.assistant import _protocol
from molweave.compute._common import EH_KJ
from tests.assistant.test_frequencies import FID, example
from tests.assistant.test_relaxation import END, LIMIT, RUN, START, envelope
from tests.assistant.test_result_preview import RID

STANDARD = "9c7e011f029d"
MIDDLE = "8" * 64
TIGHT = 0.00001
ACCURACY = 0.0001


def _tight(origin="structure", *, continuation=True, legacy=False):
    """Synthetic summaries for direct starts or one verified standard parent."""
    p, plan = example(origin)
    row, freq = p["results"][-2:]
    if continuation:
        parent = deepcopy(row)
        if not legacy:
            parent.update(precision="standard", accuracy=0.1)
        parent.update(run_id=STANDARD, relaxed_sha256=MIDDLE)
        p["results"].insert(len(p["results"]) - 2, parent)
        for file in list(p["files"]):
            if file["run_id"] != RUN:
                continue
            copy = dict(
                file, bundle="9" * 32, run_id=STANDARD, path=file["path"].replace(RUN, STANDARD)
            )
            p["files"].append(copy)
            if file["path"].endswith("relaxed.xyz"):
                copy["sha256"] = MIDDLE
            if file["path"].endswith("start.xyz"):
                file["sha256"] = MIDDLE
        row.update(
            start_source="relaxed",
            source_run_id=STANDARD,
            source_sha256=MIDDLE,
            start_sha256=MIDDLE,
            frame_index=None,
            source_index=None,
            initial_max_force_eh_bohr=LIMIT,
            initial_energy_eh=-1.01,
            final_energy_eh=-1.010002,
            delta_kj_mol=-0.000002 * EH_KJ,
        )
        row["history"][0].update(energy_eh=-1.01, max_force_eh_bohr=LIMIT)
        row["history"][1]["energy_eh"] = -1.010001
        row["history"][2]["energy_eh"] = -1.010002
    row.update(
        precision="tight",
        accuracy=ACCURACY,
        max_steps=240,
        max_evaluations=481,
        force_threshold_eh_bohr=TIGHT,
        max_force_eh_bohr=TIGHT,
    )
    row["history"][1]["max_force_eh_bohr"] = 2 * TIGHT
    row["history"][2]["max_force_eh_bohr"] = TIGHT
    freq.update(
        source_precision="tight",
        source_force_threshold_eh_bohr=TIGHT,
        source_max_force_eh_bohr=TIGHT,
        energy_eh=row["final_energy_eh"],
    )
    return p, plan


def _answer(view):
    prompt = view["messages"][0]["content"]
    return json.loads(next(line for line in prompt.splitlines() if line.startswith("{")))


@pytest.mark.parametrize("origin", ["structure", "batch", "rdkit"])
@pytest.mark.parametrize("continuation,legacy", [(False, False), (True, True), (True, False)])
def test_tight_whitelist_and_independent_thresholds(monkeypatch, origin, continuation, legacy):
    p, plan = _tight(origin, continuation=continuation, legacy=legacy)
    before = deepcopy(p)
    calls = []

    def send(target, body, key, timeout):
        assert key == "synthetic-precision" and target.local
        calls.append(json.loads(body))
        return envelope(_answer(calls[-1]))

    monkeypatch.setattr(assistant._transport, "send", send)
    for rid in (RUN, FID):
        with pytest.raises(ValueError, match="附带体系"):
            assistant.preview(p, plan, run_id=rid, include_system=True)
        view = assistant.preview(p, plan, run_id=rid)
        summary = view["result_summary"]
        result = assistant.advise(view, api_key="synthetic-precision")
        assert not result["evidence_ids"] and not view["evidence_ids"]
        assert calls[-1]["messages"] == view["messages"]
        assert json.loads(view["messages"][1]["content"]) == {"result_summary": summary, "evidence": []}
        assert "精细松弛" in result["explanation"]
        if rid == RUN:
            assert summary["precision"] == "tight" and summary["accuracy"] == ACCURACY
            assert summary["force_threshold_eh_bohr"] == summary["max_force_eh_bohr"] == TIGHT
            assert summary["minimum_verified"] is False and "尚未验证极小值" in result["explanation"]
            assert "source_precision" not in summary
        else:
            assert summary["source_precision"] == "tight"
            assert summary["source_force_threshold_eh_bohr"] == TIGHT
            assert summary["units"]["source_force_threshold_eh_bohr"] == "Eh/bohr"
            assert summary["force_threshold_eh_bohr"] == summary["max_force_eh_bohr"] == LIMIT
            assert "频率中心独立复查阈值" in result["explanation"]
            assert "accuracy" not in summary and "initial_energy_eh" not in summary
    assert len(calls) == 2 and p == before
    for secret in (
        "PRIVATE",
        "SECRET",
        "project-private",
        "synthetic-precision",
        RUN,
        RID,
        STANDARD,
        FID,
        START,
        MIDDLE,
        END,
        "max_steps",
        "max_evaluations",
        "sha256",
        "run_id",
        "history",
        "source_index",
        "frame_index",
        "frequency_cm1",
        "123.456789",
        "displacements",
        "xyz",
        "trajectory",
        "raw_log",
        "masses_amu",
        "hessian_sha256",
        "literature",
        "curation",
    ):
        assert secret not in str(calls)


def test_standard_messages_match_legacy_even_below_tight_force():
    p, plan = example()
    row, freq = p["results"][-2:]
    row["max_force_eh_bohr"] = row["history"][-1]["max_force_eh_bohr"] = TIGHT / 2
    freq["source_max_force_eh_bohr"] = TIGHT / 2
    old = [assistant.preview(p, plan, run_id=i) for i in (RUN, FID)]
    freq.update(source_precision="standard", source_force_threshold_eh_bohr=LIMIT)
    assert assistant.preview(p, plan, run_id=FID) == old[1]
    row.update(precision="standard", accuracy=0.1)
    assert [assistant.preview(p, plan, run_id=i) for i in (RUN, FID)] == old
    assert all(v["result_summary"]["force_threshold_eh_bohr"] == LIMIT for v in old)
    del freq["source_precision"], freq["source_force_threshold_eh_bohr"]
    _reject(p, plan, FID)


def _reject(p, plan, *ids):
    for rid in ids:
        with pytest.raises(ValueError) as err:
            assistant.preview(p, plan, run_id=rid)
        assert "PRIVATE" not in str(err.value)


def test_deny_incomplete_settings_downgrade_and_missing_source():
    p, plan = _tight()
    for index, fields in (
        (-3, ("precision", "accuracy")),
        (-2, ("precision", "accuracy")),
        (-1, ("source_precision", "source_force_threshold_eh_bohr")),
    ):
        for remove in ([fields[0]], [fields[1]], fields):
            if index == -3 and remove == fields:
                continue  # Real legacy parent.
            bad = deepcopy(p)
            for key in remove:
                del bad["results"][index][key]
            _reject(bad, plan, *([FID] if index == -1 else [RUN, FID]))
    for bad_index in (-3, -2):
        _reject(
            p | {"results": [r for r in p["results"] if r != p["results"][bad_index]]}, plan, RUN, FID
        )
        _reject(p | {"results": [*p["results"], p["results"][bad_index]]}, plan, RUN, FID)
    for file in p["files"]:
        bad = p | {"files": [f for f in p["files"] if f != file]}
        _reject(bad, plan, *([FID] if file["run_id"] == FID else [RUN, FID]))


@pytest.mark.parametrize(
    "index,change",
    [
        (-3, {"precision": "tight", "accuracy": ACCURACY, "force_threshold_eh_bohr": TIGHT}),
        (-3, {"precision": None}),
        (-3, {"accuracy": ACCURACY}),
        (-3, {"max_steps": 121, "max_evaluations": 243}),
        (-3, {"status": "failed"}),
        (-3, {"geometry_converged": False}),
        (-3, {"electronic_converged": False}),
        (-3, {"plan_id": "other"}),
        (-3, {"source": "import"}),
        (-3, {"association": "other"}),
        (-3, {"start_source": "relaxed", "source_run_id": RUN}),
        (-3, {"start_source": "relaxed", "source_run_id": STANDARD}),
        (-2, {"source_run_id": RUN}),
        (-2, {"source_run_id": FID}),
        (-2, {"source_run_id": RID}),
        (-2, {"frame_index": 1}),
        (-2, {"source_index": 1}),
        (-2, {"source_sha256": START}),
        (-2, {"start_sha256": END}),
        (-2, {"precision": "PRIVATE"}),
        (-2, {"precision": "standard", "accuracy": 0.1}),
        (-2, {"accuracy": math.nextafter(ACCURACY, 0)}),
        (-2, {"accuracy": True}),
        (-2, {"force_threshold_eh_bohr": LIMIT}),
        (-2, {"max_steps": 241, "max_evaluations": 483}),
        (-2, {"max_evaluations": 480}),
        (-2, {"evaluations": 482}),
        (-2, {"timeout": 601}),
        (-2, {"termination": "step_limit"}),
        (-2, {"delta_kj_mol": 0.0}),
        (-1, {"source_run_id": STANDARD}),
        (-1, {"source_precision": "standard"}),
        (-1, {"source_max_force_eh_bohr": LIMIT}),
        (-1, {"source_force_threshold_eh_bohr": LIMIT}),
        (-1, {"force_threshold_eh_bohr": TIGHT}),
        (-1, {"max_force_eh_bohr": math.nextafter(LIMIT, 1)}),
    ],
)
def test_deny_mixed_profiles_or_unproven_lineage(index, change):
    p, plan = _tight()
    p["results"][index].update(change)
    _reject(p, plan, *([FID] if index == -1 else [RUN, FID]))


def test_tight_stopping_rule_and_atom_budget():
    p, plan = _tight(continuation=False)
    row = p["results"][-2]
    row["history"][1]["max_force_eh_bohr"] = TIGHT
    _reject(p, plan, RUN, FID)
    row["history"][1]["max_force_eh_bohr"] = math.nextafter(TIGHT, 1)
    assert assistant.preview(p, plan, run_id=RUN)["result_summary"]["steps"] == 2
    row["max_force_eh_bohr"] = row["history"][-1]["max_force_eh_bohr"] = math.nextafter(TIGHT, 1)
    _reject(p, plan, RUN)
    row["max_force_eh_bohr"] = row["history"][-1]["max_force_eh_bohr"] = TIGHT
    atoms = p["structures"][0]["atoms"]
    atoms.extend(deepcopy(atoms[: 33 - len(atoms)]))
    row["atom_count"] = len(atoms)
    assert len(atoms) == 33
    _reject(p, plan, RUN)


def test_zero_move_continuation_and_batch_recheck():
    p, plan = _tight("rdkit")
    parent, row = p["results"][-3:-1]
    parent["max_force_eh_bohr"] = parent["history"][-1]["max_force_eh_bohr"] = TIGHT
    row.update(
        initial_max_force_eh_bohr=TIGHT,
        initial_energy_eh=parent["final_energy_eh"],
        final_energy_eh=parent["final_energy_eh"],
        history=[dict(parent["history"][-1], step=0)],
        delta_kj_mol=0.0,
        steps=0,
        evaluations=1,
        relaxed_sha256=MIDDLE,
    )
    for f in p["files"]:
        if f["run_id"] == RUN and f["path"].endswith("relaxed.xyz"):
            f["sha256"] = MIDDLE
    assert assistant.preview(p, plan, run_id=RUN)["result_summary"]["steps"] == 0
    row["evaluations"] = 2
    _reject(p, plan, RUN)
    for direct in (True, False):
        p, plan = _tight("batch", continuation=not direct)
        p["results"][0]["frames"][0]["max_force_eh_bohr"] += 0.01
        _reject(p, plan, RUN, FID)


@pytest.mark.parametrize("rid", [RUN, FID])
def test_deny_rewritten_messages_and_scientific_overclaim(monkeypatch, rid):
    view = assistant.preview(*_tight(), run_id=rid)
    monkeypatch.setattr(assistant._transport, "send", lambda *_: pytest.fail("Untrusted preview"))
    for altered in (
        {"engine": "xtb", "path": "PRIVATE"},
        {"source_run_id": RUN},
        {"modes": [8]},
        {"trajectory": ["PRIVATE"]},
        {"path": "PRIVATE"},
        {"limitations": ["PRIVATE"]},
        {"units": {"note": "PRIVATE"}},
        {"accuracy": "PRIVATE"},
        {"force_threshold_eh_bohr": 1.0},
        {"source_precision": "PRIVATE"},
        {"max_force_eh_bohr": True},
        {"minimum_verified": True},
        {"evidence": ["PRIVATE"]},
    ):
        bad = deepcopy(view)
        bad["result_summary"].update(altered)
        bad["messages"][1]["content"] = _protocol.encode(
            {"result_summary": bad["result_summary"], "evidence": []}
        )
        with pytest.raises(ValueError):
            assistant.advise(bad)
    answer = _answer(view)
    summary = view["result_summary"]
    for claim in (
        "正波数说明机理成立",
        "梯度很小所以机制得到确认",
        "证实反应机理",
        "正波数对应局部最小点",
        "小梯度表明局部极小值",
        "The mechanism is established",
        "Validated reaction mechanism",
        "Positive wavenumbers prove a minimum",
        "Small gradients confirm the reaction mechanism",
    ):
        for change in ({"explanation": claim}, {"warnings": [claim]}, {"terms": [claim]}):
            with pytest.raises(RuntimeError):
                _protocol.parse_response(envelope(answer | change), [], (), summary=summary)
    caution = answer | {"warnings": ["不能据此确认反应机理。"]}
    assert (
        _protocol.parse_response(envelope(caution), [], (), summary=summary)["terms"] == answer["terms"]
    )


@pytest.mark.skipif(os.getenv("MOLWEAVE_TEST_XTB") != "1", reason="需授权使用独立本机 tblite")
def test_local_tight_revalidation_and_consent(tmp_path, monkeypatch):
    """CO₂, standard → tight → harmonics. No real AI request or credential."""
    from fastapi.testclient import TestClient

    from molweave.server import create_app
    from molweave.storage import Store
    from tests.core.test_relaxation import Desk

    calls = []

    def send(target, body, key, timeout):
        assert key == "synthetic-precision" and target.local
        calls.append(json.loads(body))
        return envelope(_answer(calls[-1]))

    monkeypatch.setattr(assistant._transport, "send", send)
    with TestClient(
        create_app(tmp_path), base_url="http://127.0.0.1:8765", client=("127.0.0.1", 4987)
    ) as c:
        state = c.get("/api/bootstrap").json()
        c.headers["X-MolWeave-Token"] = state["token"]
        d = Desk((c, state), "线性二氧化碳")

        def run(route, **fields):
            args, view = d.approve(route, **fields)
            assert view["ready"]
            return d.job(route + "/run", args)["results"][-1]

        parent = run("/xtb/relax", source="structure")
        child = run("/xtb/relax", source="relaxed", precision="tight", source_run_id=parent["run_id"])
        freq = run("/xtb/frequencies", source_run_id=child["run_id"])
        assert parent["precision"] == "standard" and parent["accuracy"] == 0.1
        assert parent["relaxed_sha256"] == child["source_sha256"] == child["start_sha256"]
        assert child["relaxed_sha256"] == freq["geometry_sha256"]
        assert child["precision"] == freq["source_precision"] == "tight"
        assert child["max_force_eh_bohr"] <= freq["source_force_threshold_eh_bohr"] == TIGHT
        assert freq["max_force_eh_bohr"] <= freq["force_threshold_eh_bohr"] == LIMIT
        before = d.read()
        for i, row in enumerate((child, freq)):
            args, view = d.approve("/assistant", run_id=row["run_id"])
            assert not view["evidence_ids"] and view["local"]
            summary = view["result_summary"]
            assert summary["source_precision" if i else "precision"] == "tight"
            assert summary["max_force_eh_bohr"] == row["max_force_eh_bohr"]
            assert summary["force_threshold_eh_bohr"] == row["force_threshold_eh_bohr"]
            d.post("/assistant", args | {"consent": False}, 403)
            d.post("/assistant", args | {"result_summary": summary}, 422)
            d.post("/assistant", args | {"run_id": parent["run_id"]}, 409)
            assert len(calls) == i
            args, view = d.approve("/assistant", run_id=row["run_id"])
            request = args | {"api_key": "synthetic-precision"}
            reply = d.post("/assistant", request)
            d.post("/assistant", request, 409)
            assert "精细松弛" in reply["explanation"]
            assert len(calls) == i + 1 and calls[i]["messages"] == view["messages"]
            for private in (
                before["id"],
                parent["run_id"],
                child["run_id"],
                freq["run_id"],
                "xyz",
                "sha256",
            ):
                assert private not in str(calls[i])
        assert before == d.read()
        # A valid ticket also requires all upstream raw records at authorization time.
        tickets = [d.approve("/assistant", run_id=r["run_id"])[0] for r in (child, freq)]
        store = Store(tmp_path)
        raw = next(
            f
            for f in before["files"]
            if f.get("run_id") == parent["run_id"] and f["path"].endswith("/records/relaxation.json")
        )
        store.file(before, raw).write_bytes(b"{}")
        for ticket in tickets:
            d.post("/assistant", ticket, 409)
            d.post("/assistant/preview", {"plan_id": d.plan, "run_id": ticket["run_id"]}, 409)
        assert len(calls) == 2
