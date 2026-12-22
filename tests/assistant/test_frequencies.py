"""Synthetic harmonic records and mock transport only. No solver, model or private data."""

import hashlib
import json
import math
import os
import time
from copy import deepcopy

import pytest

from molweave import assistant, chemistry
from molweave.assistant import _protocol
from molweave.compute import XTB_MASSES_AMU
from tests.assistant.test_relaxation import END, LIMIT, RUN, case, envelope
from tests.assistant.test_result_preview import project_for

FID = "ab5678012345"
ENGINE = "xtb-frequencies"


def example(origin="structure", *, linear_size=None):
    p, plan = case(origin)
    parent = p["results"][-1]
    if linear_size:
        sample = chemistry.xtb_frequency_example()
        if linear_size == 2:
            sample["systems"][0].update(name="氢分子", text="2\nH2\nH 0 0 0\nH 0 0 0.75\n")
        fresh, plan = project_for(sample, "xtb-gfn2", {"engine": "xtb-relax"})
        p.update({k: v for k, v in fresh.items() if k != "results"})
        parent.update(
            charge=0,
            atom_count=linear_size,
            source_sha256=hashlib.sha256(p["systems"][0]["text"].encode()).hexdigest(),
        )
    p["search_history"] = [{"terms": ["SECRET_TOPIC"]}]
    p["systems"][0]["name"] = "PRIVATE_NAME"
    atoms = p["structures"][0]["atoms"]
    n = len(atoms)
    rigid = 5 if linear_size else 6
    size = 3 * n - rigid
    pairs = [(123.456789 + i, 124.0 + i) for i in range(size)]
    if not linear_size:
        pairs[:4] = [(-100.0, -100.0), (-0.23, 0.01), (0.0, 0.02), (99.99, 100.0)]
    modes = [
        {
            "index": i,
            "frequency_cm1": f,
            "check_frequency_cm1": g,
            "delta_cm1": abs(f - g),
            "uncertain": abs(f) < 100,
        }
        for i, (f, g) in enumerate(pairs, 1)
    ]
    row = {
        "engine": ENGINE,
        "source": ENGINE,
        "calculation_plan_id": ENGINE,
        "plan_id": plan["id"],
        "run_id": FID,
        "source_run_id": RUN,
        "system_id": "s1",
        "method": "GFN2-xTB",
        "basis": parent["basis"],
        "status": "success",
        "termination": "completed",
        "electronic_converged": True,
        "timeout": 600,
        "evaluations": 12 * n + 1,
        "max_evaluations": 12 * n + 1,
        "steps_angstrom": [0.005, 0.01],
        "geometry_sha256": END,
        "input_sha256": "1" * 64,
        "output_sha256": "2" * 64,
        "hessian_sha256": "6" * 64,
        "records_sha256": "4" * 64,
        "energy_eh": parent["final_energy_eh"],
        "force_threshold_eh_bohr": LIMIT,
        "source_max_force_eh_bohr": parent["max_force_eh_bohr"],
        "max_force_eh_bohr": LIMIT,
        "atom_count": n,
        "charge": parent["charge"],
        "multiplicity": 1,
        "linear": bool(linear_size),
        "masses_amu": [XTB_MASSES_AMU[a["element"]] for a in atoms],
        "rigid_modes": rigid,
        "modes": modes,
        "mode_count": size,
        "low_count": 0 if linear_size else 3,
        "negative_count": 0 if linear_size else 2,
        "uncertain_count": 0 if linear_size else 3,
        "warnings": ["PRIVATE"],
        "summary": "PRIVATE",
        "trajectory": "PRIVATE",
        "raw_log": "PRIVATE",
        "path": "/PRIVATE/s1.csv",
        "hessian": ["PRIVATE"],
        "displacements": ["PRIVATE"],
    }
    p["results"].append(row)
    for name, digest in (
        ("input/geometry.xyz", END),
        ("input/snapshot.json", "3" * 64),
        ("output/s1-xtb-frequencies-job.json", row["input_sha256"]),
        ("output/s1-xtb-frequencies.out", row["output_sha256"]),
        ("output/s1-xtb-frequencies-hessian.json", row["hessian_sha256"]),
        ("records/frequencies.json", "4" * 64),
        ("analysis/modes.csv", "5" * 64),
    ):
        p["files"].append(
            {
                "path": f"results/{FID}/{ENGINE}/{name}",
                "scope": "result",
                "run_id": FID,
                "sha256": digest,
                "bundle": "e" * 32,
            }
        )
    return p, plan


def view_for(p, plan):
    return assistant.preview(p, plan, run_id=FID)


@pytest.mark.parametrize(
    ("origin", "n"),
    [("structure", None), ("batch", None), ("rdkit", None), ("structure", 2), ("structure", 3)],
)
def test_aggregate_only_even_for_a_single_vibration(monkeypatch, origin, n):
    p, plan = example(origin, linear_size=n)
    before = deepcopy(p)
    monkeypatch.setattr(_protocol, "_evidence", lambda *_: pytest.fail("Parent evidence reused"))
    with pytest.raises(ValueError, match="附带体系"):
        assistant.preview(p, plan, run_id=FID, include_system=True)
    view = view_for(p, plan)
    row = p["results"][-1]
    summary = view["result_summary"]
    assert summary["mode_count"] == row["mode_count"]
    assert summary["negative_count"] == (0 if n else 2)
    assert summary["low_count"] == summary["uncertain_count"] == (0 if n else 3)
    assert summary["low_negative_count"] == (0 if n else 1)
    assert set(summary) == {
        "engine",
        "status",
        "method",
        "basis",
        "electronic_converged",
        "max_force_eh_bohr",
        "force_threshold_eh_bohr",
        "primary_step_angstrom",
        "check_step_angstrom",
        "units",
        "limitations",
        "mode_count",
        "negative_count",
        "low_count",
        "low_negative_count",
        "uncertain_count",
    }
    assert not view["evidence_ids"]
    assert json.loads(view["messages"][1]["content"]) == {"result_summary": summary, "evidence": []}
    example_answer = json.loads(
        next(line for line in view["messages"][0]["content"].splitlines() if line.startswith("{"))
    )
    calls = []

    def fake(target, payload, key, timeout):
        assert target.local and key == "fake-frequency-only"
        calls.append(json.loads(payload))
        return envelope(example_answer)

    monkeypatch.setattr(assistant._transport, "send", fake)
    answer = assistant.advise(view, api_key="fake-frequency-only")
    assert "谐振" in answer["explanation"] and "不能判定极小值或过渡态" in answer["explanation"]
    assert len(calls) == 1 and calls[0]["messages"] == view["messages"] and p == before
    for token in (
        "PRIVATE",
        "SECRET_TOPIC",
        "input_sha",
        "xyz",
        FID,
        RUN,
        END,
        "masses_amu",
        "frequency_cm1",
        "displacements",
        "trajectory",
        "source_run",
        "fake-frequency-only",
        "123.456789",
        "12.011",
    ):
        assert token not in str(calls)


def test_deny_modified_messages_even_if_summary_and_user_are_both_altered(monkeypatch):
    view = view_for(*example())
    monkeypatch.setattr(
        assistant._transport, "send", lambda *_: pytest.fail("Must fail before transport")
    )
    for change in (
        {"modes": [123.456]},
        {"path": "PRIVATE"},
        {"low_count": -1},
        {"units": {}},
        {"limitations": ["PRIVATE"]},
        {"max_force_eh_bohr": True},
    ):
        changed = deepcopy(view)
        changed["result_summary"].update(change)
        changed["messages"][1]["content"] = _protocol.encode(
            {"result_summary": changed["result_summary"], "evidence": []}
        )
        with pytest.raises(ValueError):
            assistant.advise(changed)


@pytest.mark.parametrize(
    "change",
    [
        {"source": "import"},
        {"comparison": True},
        {"status": "failed"},
        {"termination": "force_limit"},
        {"termination": "electronic_failure"},
        {"electronic_converged": 1},
        {"electronic_converged": False},
        {"source_run_id": FID},
        {"source_run_id": "unknown"},
        {"geometry_sha256": "a" * 64},
        {"hessian_sha256": "a" * 64},
        {"records_sha256": "a" * 64},
        {"source_max_force_eh_bohr": 0.0},
        {"force_threshold_eh_bohr": 0.0006},
        {"input_sha256": "f" * 64},
        {"output_sha256": "f" * 64},
        {"basis": "PRIVATE"},
        {"timeout": 0},
        {"steps_angstrom": [0.01, 0.005]},
        {"evaluations": 1},
        {"max_evaluations": 1},
        {"modes": []},
        {"linear": True},
        {"rigid_modes": 5},
        {"mode_count": 5},
        {"uncertain_count": False},
        {"negative_count": 1},
        {"low_count": 4},
        {"energy_eh": math.inf},
        {"max_force_eh_bohr": math.nextafter(LIMIT, 1)},
        {"masses_amu": []},
        {"masses_amu": [1.0] * 24},
    ],
)
def test_reject_inconsistent_frequency_row(change):
    p, plan = example()
    p["results"][-1].update(change)
    with pytest.raises(ValueError):
        view_for(p, plan)


def test_recheck_parent_and_each_mode():
    p, plan = example()

    def denied(project):
        with pytest.raises(ValueError):
            view_for(project, plan)

    for change in (
        {"status": "failed"},
        {"geometry_converged": False},
        {"electronic_converged": False},
        {"relaxed_sha256": "0" * 64},
        {"source": "import"},
    ):
        altered = deepcopy(p)
        altered["results"][-2].update(change)
        denied(altered)
    for change in (
        {"frequency_cm1": math.nan},
        {"frequency_cm1": -200.0},
        {"uncertain": False},
        {"check_frequency_cm1": -200.0},
        {"index": 1},
        {"delta_cm1": 0.0},
    ):
        altered = deepcopy(p)
        altered["results"][-1]["modes"][1].update(change)
        denied(altered)
    denied(p | {"files": p["files"][:-1]})
    denied(p | {"files": [*p["files"], p["files"][-1]]})
    denied(p | {"results": [*p["results"], p["results"][-2]]})


@pytest.mark.parametrize(
    ("main", "control", "negative", "low", "flag"),
    [
        (-100.0, 100.0, 1, 0, 1),
        (-0.01, 0.01, 1, 1, 1),
        (0.0, 0.0, 0, 1, 1),
        (100.0, 105.0, 0, 0, 0),
        (100.0, 99.9, 0, 0, 1),
        (1000.0, 1010.0, 0, 0, 0),
        (1000.0, 1010.1, 0, 0, 1),
    ],
)
def test_low_mode_overlap_and_step_sensitivity(main, control, negative, low, flag):
    p, plan = example(linear_size=2)
    row = p["results"][-1]
    row["modes"][0].update(
        frequency_cm1=main,
        check_frequency_cm1=control,
        delta_cm1=abs(main - control),
        uncertain=bool(flag),
    )
    row.update(negative_count=negative, low_count=low, uncertain_count=flag)
    summary = view_for(p, plan)["result_summary"]
    assert summary["low_negative_count"] == (negative and low)
    assert summary["uncertain_count"] == flag


@pytest.mark.parametrize(
    "claim",
    [
        "只有一个小虚频，属于数值噪声，可以忽略。",
        "低频虚模只是数值噪声。",
        "小虚频可舍弃。",
        "未发现负曲率，因而这是极小值。",
        "不能证明极小值，但确认结构稳定。",
        "全部模式均为正频。",
        "没有虚频。",
        "没有负曲率。",
        "未见负波数。",
        "确认存在过渡态。",
        "该结构是TS。",
        "负曲率计数等于零。",
        "最稳定结构。",
        "热力学有利。",
        "反应速率较高。",
        "拉曼强度很弱。",
        "负频为－２。",
        "激发峰强度已知。",
        "A transition state was found.",
        "Zero imaginary modes.",
        "All frequencies are positive.",
        "Reaction rate is high.",
    ],
)
def test_model_cannot_add_unverified_conclusions(claim):
    view = view_for(*example())
    state = view["result_summary"]
    answer = {
        "explanation": "主波数用于检查局部曲率，不能据此确认极小值。",
        "warnings": ["应核对低频模式的步长敏感性。", "请复核是否存在虚频，小虚频不可直接忽略。"],
        "terms": ["harmonic frequencies", "residual force", "finite differences"],
        "evidence_ids": [],
    }
    assert _protocol.parse_response(envelope(answer), [], (), summary=state)["terms"] == answer["terms"]
    for field in ({"warnings": [claim]}, {"explanation": claim}, {"terms": [claim]}):
        with pytest.raises(RuntimeError):
            _protocol.parse_response(envelope(answer | field), [], (), summary=state)


@pytest.mark.skipif(os.environ.get("MOLWEAVE_TEST_XTB") != "1", reason="需授权使用独立本机 tblite")
@pytest.mark.parametrize("linear", [True, False])
def test_local_frequency_consent_and_revalidation(tmp_path, monkeypatch, linear):
    """Read a real frequency job from a temporary workbench and use a mock AI request."""
    from fastapi.testclient import TestClient

    from molweave.server import create_app
    from molweave.storage import Store

    calls = []

    def fake(target, payload, key, timeout):
        assert target.local and key == "synthetic-frequency-key"
        calls.append(json.loads(payload))
        return envelope(
            {
                "explanation": "谐振波数反映局部曲率。",
                "terms": ["harmonic frequencies", "normal modes", "finite differences"],
                "warnings": ["请复核两种差分步长下的模式对应关系。"],
                "evidence_ids": [],
            }
        )

    monkeypatch.setattr(assistant._transport, "send", fake)
    with TestClient(
        create_app(tmp_path), base_url="http://127.0.0.1:8765", client=("127.0.0.1", 4987)
    ) as c:
        c.headers["X-MolWeave-Token"] = c.get("/api/bootstrap").json()["token"]
        sample = chemistry.xtb_frequency_example() if linear else chemistry.xtb_relax_example()
        sample.pop("description")
        pid = c.post("/api/projects", json=sample).json()["id"]
        base = "/api/projects/" + pid

        def post(path, args, status=200):
            response = c.post(base + path, json=args)
            assert response.status_code == status, response.text[:200]
            return response.json()

        def run(path, fields):
            preview = post(path + "/preview", fields)
            assert preview["ready"]
            job = post(path + "/run", fields | {"preview_id": preview["preview_id"], "consent": True})
            deadline = time.monotonic() + 90
            while job["status"] in ("queued", "running") and time.monotonic() < deadline:
                time.sleep(0.05)
                job = c.get("/api/jobs/" + job["id"]).json()
            assert job["status"] == "success", job.get("message")
            return c.get(base).json()["results"][-1]

        plan = {"plan_id": "xtb-gfn2"}
        post("/select", plan)
        parent = run("/xtb/relax", plan | {"source": "structure", "max_steps": 80})
        row = run("/xtb/frequencies", plan | {"source_run_id": parent["run_id"]})
        assert row["linear"] is linear and row["mode_count"] == (4 if linear else 33)
        before = c.get(base).json()
        choice = plan | {"run_id": row["run_id"]}
        post("/assistant/preview", choice | {"include_system": True}, 409)
        view = post("/assistant/preview", choice)
        assert not calls and view["local"] and not view["evidence_ids"]
        summary = view["result_summary"]
        for key in (
            "mode_count",
            "low_count",
            "negative_count",
            "uncertain_count",
            "max_force_eh_bohr",
        ):
            assert summary[key] == row[key]
        request = choice | {
            "preview_id": view["preview_id"],
            "consent": True,
            "api_key": "synthetic-frequency-key",
        }
        post("/assistant", request | {"consent": False}, 403)
        post("/assistant", request | {"result_summary": {"mode_count": 42}}, 422)
        post("/assistant", request | {"run_id": parent["run_id"]}, 409)
        assert not calls
        view = post("/assistant/preview", choice)
        request["preview_id"] = view["preview_id"]
        result = post("/assistant", request)
        assert not result["evidence_ids"] and "不能判定极小值或过渡态" in result["explanation"]
        post("/assistant", request, 409)
        assert calls[0]["messages"] == view["messages"] and c.get(base).json() == before
        request["preview_id"] = post("/assistant/preview", choice)["preview_id"]
        store = Store(tmp_path)
        stored = store.load(pid)
        raw = next(f for f in stored["files"] if f["path"].endswith("/records/frequencies.json"))
        if linear:
            # An in-range number still has to match the actual raw record.
            stored["results"][-1]["max_force_eh_bohr"] *= 0.5
            store.save(stored)
            post("/assistant/preview", choice, 409)
        else:
            store.file(stored, raw).write_bytes(b"{}")
        post("/assistant", request, 409)
        assert len(calls) == 1
