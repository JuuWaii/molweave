"""Synthetic admission tests plus one explicitly enabled offline end-to-end model call."""

import hashlib
import json
import math
import os
import time
from copy import deepcopy

import pytest

from molweave import assistant, chemistry
from molweave.assistant import _protocol
from molweave.compute._common import EH_KJ
from tests.assistant.test_result_preview import RID, archived, batch

RUN = "5f11cede5678"
START = "a" * 64
END = "c" * 64
LIMIT = 0.0005


def case(origin="structure"):
    """Fabricated project metadata exercises the pure validator, never scientific evidence."""
    source = origin == "structure"
    p, plan = archived() if source else batch(origin == "rdkit")
    p["files"] = []
    p["curated"] = [{"curation": {"basis": "PRIVATE"}, "title": "PRIVATE"}]
    p["literature"] = [{"verified": True, "title": "PRIVATE"}]
    digest = hashlib.sha256(p["systems"][0]["text"].encode()).hexdigest()
    frame = None
    if source:
        p["results"] = []
    else:
        frame = p["results"][0]["frames"][0]
        frame["frame_sha256"] = START
        digest = "b" * 64
        p["results"][0]["input_sha256"] = digest
        p["files"].append(
            {
                "scope": "result",
                "run_id": RID,
                "path": f"results/{RID}/xtb-batch/input/frames.xyz",
                "sha256": digest,
            }
        )
    for file, sha in (
        ("input/start.xyz", START),
        ("input/snapshot.json", "d" * 64),
        ("records/relaxation.json", "e" * 64),
        ("analysis/relaxed.xyz", END),
    ):
        p["files"].append(
            {
                "scope": "result",
                "run_id": RUN,
                "bundle": "f" * 32,
                "path": f"results/{RUN}/xtb-relax/{file}",
                "sha256": sha,
            }
        )
    st = p["structures"][0]
    p["results"].append(
        {
            "engine": "xtb-relax",
            "source": "xtb-relax",
            "system_id": "s1",
            "run_id": RUN,
            "calculation_plan_id": "xtb-relax",
            "plan_id": plan["id"],
            "status": "success",
            "method": "GFN2-xTB",
            "basis": "内置参数化原子轨道",
            "atom_count": len(st["atoms"]),
            "multiplicity": 1,
            "charge": st["charge"],
            "optimizer": "L-BFGS",
            "timeout": 600,
            "steps": 2,
            "evaluations": 5,
            "max_steps": 2,
            "max_evaluations": 5,
            "start_source": "structure" if source else "batch",
            "source_run_id": None if source else RID,
            "frame_index": None if source else 1,
            "source_index": None if source else frame["source_index"],
            "start_sha256": START,
            "relaxed_sha256": END,
            "source_sha256": digest,
            "termination": "converged",
            "electronic_converged": True,
            "geometry_converged": True,
            "force_threshold_eh_bohr": LIMIT,
            "initial_max_force_eh_bohr": 0.1,
            "max_force_eh_bohr": LIMIT,
            "initial_energy_eh": -1.0,
            "final_energy_eh": -1.01,
            "delta_kj_mol": -0.01 * EH_KJ,
            "history": [
                {"step": 0, "energy_eh": -1.0, "max_force_eh_bohr": 0.1},
                {"step": 1, "energy_eh": -1.005, "max_force_eh_bohr": 0.02},
                {"step": 2, "energy_eh": -1.01, "max_force_eh_bohr": LIMIT},
            ],
            "trajectory": ["PRIVATE"],
            "warnings": ["PRIVATE"],
            "summary": "PRIVATE",
            "notes": "PRIVATE",
            "raw_log": "PRIVATE",
            "values": [{"label": "PRIVATE"}],
        }
    )
    return p, plan


def envelope(content):
    return json.dumps({"choices": [{"message": {"content": json.dumps(content)}}]}).encode()


def rejected(p, plan):
    with pytest.raises(ValueError) as err:
        assistant.preview(p, plan, run_id=RUN)
    assert "PRIVATE" not in str(err.value)


@pytest.mark.parametrize("origin", ["structure", "batch", "rdkit"])
def test_relaxation_scope_and_one_call(monkeypatch, origin):
    p, plan = case(origin)
    before = deepcopy(p)
    monkeypatch.setattr(_protocol, "_evidence", lambda *_: pytest.fail("Parent evidence used"))
    with pytest.raises(ValueError, match="附带体系"):
        assistant.preview(p, plan, run_id=RUN, include_system=True)
    view = assistant.preview(p, plan, run_id=RUN)
    state = view["result_summary"]
    assert state["geometry"] == "relaxed" and state["minimum_verified"] is False
    assert state["max_force_eh_bohr"] == state["force_threshold_eh_bohr"] == LIMIT
    assert set(state) == {
        "engine",
        "method",
        "basis",
        "geometry",
        "status",
        "medium",
        "atom_count",
        "charge",
        "multiplicity",
        "electronic_converged",
        "geometry_converged",
        "minimum_verified",
        "steps",
        "evaluations",
        "initial_energy_eh",
        "final_energy_eh",
        "delta_kj_mol",
        "initial_max_force_eh_bohr",
        "max_force_eh_bohr",
        "force_threshold_eh_bohr",
        "limitations",
        "units",
    }
    assert state["units"]["delta_kj_mol"] == "kJ/mol"
    assert state["units"]["max_force_eh_bohr"] == "Eh/bohr"
    assert view["evidence_ids"] == []
    assert json.loads(view["messages"][1]["content"]) == {"result_summary": state, "evidence": []}
    prompt = view["messages"][0]["content"]
    assert "振动" in prompt and "这是固定几何单点" not in prompt
    example = json.loads(next(line for line in prompt.splitlines() if line.startswith("{")))
    calls = []

    def fake(target, payload, key, timeout):
        assert key == "fictional-opt-key"
        calls.append(json.loads(payload))
        return envelope(example)

    monkeypatch.setattr(assistant._transport, "send", fake)
    answer = assistant.advise(view, api_key="fictional-opt-key")
    assert len(calls) == 1 and calls[0]["messages"] == view["messages"] and p == before
    wire = str(calls[0])
    for token in (
        "PRIVATE",
        RUN,
        RID,
        START,
        END,
        "fictional-opt-key",
        "xyz",
        "sha256",
        "trajectory",
        "history",
        "source_index",
        "curated",
        "raw_log",
        "project-private",
    ):
        assert token not in wire
    assert all(word in answer["explanation"] for word in ("SCC", "几何判据达标", "尚未验证极小值"))
    assert "虚频" in str(answer["warnings"])
    tampered = deepcopy(view)
    tampered["messages"][1]["content"] = json.dumps(
        {"result_summary": state, "evidence": [], "system": {"names": ["PRIVATE"]}}
    )
    with pytest.raises(ValueError):
        assistant.advise(tampered)
    assert len(calls) == 1


def test_initial_geometry_can_pass_without_a_move():
    p, plan = case()
    row = p["results"][-1]
    row.update(
        steps=0,
        evaluations=1,
        initial_energy_eh=row["final_energy_eh"],
        delta_kj_mol=0.0,
        initial_max_force_eh_bohr=LIMIT,
        history=[dict(row["history"][-1], step=0)],
    )
    view = assistant.preview(p, plan, run_id=RUN)
    assert view["result_summary"]["steps"] == 0
    row["evaluations"] = 2
    rejected(p, plan)


@pytest.mark.parametrize(
    ("field", "invalid"),
    [
        ("engine", "xtb"),
        ("source", "import"),
        ("system_id", "s2"),
        ("association", "other"),
        ("status", "failed"),
        ("status", "partial"),
        ("termination", "step_limit"),
        ("termination", "electronic_failure"),
        ("termination", "timeout"),
        ("electronic_converged", False),
        ("electronic_converged", 1),
        ("geometry_converged", False),
        ("calculation_plan_id", "xtb-gfn2"),
        ("optimizer", "PRIVATE"),
        ("timeout", 601),
        ("atom_count", 97),
        ("charge", -1),
        ("multiplicity", 3),
        ("medium", "solvent"),
        ("force_threshold_eh_bohr", 0.00051),
        ("max_force_eh_bohr", math.nan),
        ("initial_max_force_eh_bohr", True),
        ("delta_kj_mol", 0.0),
        ("initial_energy_eh", 0.1),
        ("final_energy_eh", -math.inf),
        ("steps", True),
        ("max_steps", 121),
        ("steps", 3),
        ("max_evaluations", 6),
        ("evaluations", 2),
        ("evaluations", 6),
        ("history", []),
        ("start_source", "upload"),
        ("source_run_id", RID),
        ("source_index", 1),
        ("start_sha256", END),
        ("source_sha256", END),
        ("relaxed_sha256", START),
    ],
)
def test_rejects_mismatched_summary(field, invalid):
    p, plan = case()
    p["results"][-1][field] = invalid
    rejected(p, plan)


def test_rechecks_all_points_and_threshold_without_rounding():
    p, plan = case()
    for field, invalid in (
        ("step", 0),
        ("step", True),
        ("energy_eh", math.inf),
        ("energy_eh", -0.9),
        ("max_force_eh_bohr", -1),
        ("max_force_eh_bohr", LIMIT),
    ):
        other = deepcopy(p)
        other["results"][-1]["history"][1][field] = invalid
        rejected(other, plan)
    row = p["results"][-1]
    row["max_force_eh_bohr"] = row["history"][-1]["max_force_eh_bohr"] = math.nextafter(LIMIT, 1)
    rejected(p, plan)


def test_artifacts_and_batch_lineage_must_agree():
    p, plan = case("rdkit")
    for corrupt in (
        {"frame_index": 2},
        {"source_index": 1},
        {"source_run_id": RUN},
        {"start_source": "structure"},
    ):
        altered = deepcopy(p)
        altered["results"][-1].update(corrupt)
        rejected(altered, plan)
    for corrupt in ({"status": "failed"}, {"complete": False}, {"source": "import"}):
        altered = deepcopy(p)
        altered["results"][0].update(corrupt)
        rejected(altered, plan)
    for corrupt in ({"frame_sha256": END}, {"max_force_eh_bohr": 0.003}):
        altered = deepcopy(p)
        altered["results"][0]["frames"][0].update(corrupt)
        rejected(altered, plan)
    for corrupt in ({"bundle": "a" * 32}, {"scope": "plan"}, {"run_id": RID}, {"sha256": "123"}):
        altered = deepcopy(p)
        altered["files"][-1].update(corrupt)
        rejected(altered, plan)
    rejected(p | {"files": p["files"][:-1]}, plan)
    rejected(p | {"files": [*p["files"], p["files"][-1]]}, plan)


@pytest.mark.parametrize(
    "text",
    [
        "优化已证明这是局部极小值。",
        "SCC 收敛，电子自洽意味着几何达标。",
        "末点为局部极小点。",
        "已找到鞍点。",
        "得到了反应路径。",
        "不存在虚频。",
        "振动频率均为正。",
        "完成了过渡态验证。",
        "能量降低证明体系稳定。",
        "几何已收敛。",
        "自由能更低。",
        "检出负频为 ０。",
        "It is a local minimum.",
        "There are no imaginary frequencies.",
        "The reaction pathway is known.",
    ],
)
def test_no_unverified_minimum_or_measurements(answer, text):
    p, plan = case()
    state = assistant.preview(p, plan, run_id=RUN)["result_summary"]
    for change in ({"explanation": text}, {"warnings": [text]}):
        with pytest.raises(RuntimeError, match="已拦截"):
            _protocol.parse_response(envelope(answer | change), [], (), summary=state)


def test_future_check_is_not_a_claim(answer):
    p, plan = case()
    summary = assistant.preview(p, plan, run_id=RUN)["result_summary"]
    answer.update(
        explanation="电子自洽不代表几何达标，几何收敛不能证明是局部极小值。",
        warnings=["建议检查振动模式是否仍存在虚频。"],
    )
    response = _protocol.parse_response(envelope(answer), [], (), summary=summary)
    assert answer["warnings"][0] in response["warnings"]
    assert response["explanation"].endswith(answer["explanation"])


def test_scc_question_is_scoped_to_relaxation_and_one_whole_clause(answer):
    p, plan = case()
    state = assistant.preview(p, plan, run_id=RUN)["result_summary"]
    question = "电子自洽检查电荷迭代是否稳定"
    answer.update(
        explanation=question + "，几何判据检查原子力矢量是否在阈值内。",
        terms=[
            "electron self-consistency",
            "residual atomic force magnitude",
            "vibrational frequency analysis",
        ],
        warnings=["建议在同一理论水平下复核振动模式是否存在虚频。"],
    )
    parsed = _protocol.parse_response(envelope(answer), [], (), summary=state)
    assert parsed["explanation"].endswith(answer["explanation"])
    assert parsed["terms"] == answer["terms"] and answer["warnings"][0] in parsed["warnings"]
    variant = answer | {"explanation": "SCC 判据用于判断电荷迭代是否稳定。"}
    _protocol.parse_response(envelope(variant), [], (), summary=state)
    other, fixed = archived()
    single = assistant.preview(other, fixed, run_id=RID)["result_summary"]
    with pytest.raises(RuntimeError, match="已拦截"):
        _protocol.parse_response(envelope(answer), [], (), summary=single)
    for text in (
        "电子自洽检查电荷迭代已经稳定。",
        "电子自洽检查结构是否稳定。",
        question + "并说明结构稳定。",
        question + "，体系稳定。",
        question + "，已算频率。",
        question + "，已完成振动频率计算。",
        question + "，没有虚频。",
        question + "，已找到极小值。",
        question + "，自由能降低。",
        question + "，电子自洽意味着几何达标。",
        question + "，最大力为０.０００４。",
        answer["explanation"] + "已经确认反应路径。",
        answer["explanation"] + "体系达到平衡。",
    ):
        for change in ({"explanation": text}, {"warnings": [text]}):
            with pytest.raises(RuntimeError, match="已拦截"):
                _protocol.parse_response(envelope(answer | change), [], (), summary=state)


def test_result_terms_cannot_hide_measurements_or_frequency_claims(answer):
    p, plan = case()
    state = assistant.preview(p, plan, run_id=RUN)["result_summary"]
    for term in ("force 0.005", "it is a minimum", "无虚频", "no imaginary modes"):
        with pytest.raises(RuntimeError, match="已拦截"):
            _protocol.parse_response(envelope(answer | {"terms": [term]}), [], (), summary=state)
    search = answer | {"terms": ["GFN2-xTB", "local minimum", "vibrational analysis"]}
    assert _protocol.parse_response(envelope(search), [], (), summary=state)["terms"] == search["terms"]


@pytest.mark.skipif(
    os.getenv("MOLWEAVE_TEST_LOCAL_AI") != "1" or os.getenv("MOLWEAVE_TEST_XTB") != "1",
    reason="需单独授权本机离线模型与隔离 tblite 环境",
)
def test_one_local_model_turn(settings, tmp_path, monkeypatch):
    """Opt in to one real local relaxation and one credential-free, loopback model turn."""
    from fastapi.testclient import TestClient

    from molweave.server import create_app

    settings.update(
        MOLWEAVE_AI_BASE_URL=os.environ["MOLWEAVE_TEST_LOCAL_AI_URL"],
        MOLWEAVE_AI_MODEL=os.environ["MOLWEAVE_TEST_LOCAL_AI_MODEL"],
    )
    target, key = assistant._transport.configuration()
    assert target.local and not key
    calls = []
    send = assistant._transport.send

    def local_only(endpoint, payload, credential, timeout):
        assert not calls and not credential and endpoint == target and endpoint.local
        calls.append(json.loads(payload))
        return send(endpoint, payload, credential, timeout)

    monkeypatch.setattr(assistant._transport, "send", local_only)
    with TestClient(
        create_app(tmp_path), base_url="http://127.0.0.1:8765", client=("127.0.0.1", 4987)
    ) as c:
        c.headers["X-MolWeave-Token"] = c.get("/api/bootstrap").json()["token"]
        sample = chemistry.xtb_relax_example()
        sample.pop("description")
        base = "/api/projects/" + c.post("/api/projects", json=sample).json()["id"]

        def post(route, args, status=200):
            response = c.post(base + route, json=args)
            assert response.status_code == status, response.text[:240]
            return response.json()

        plan = {"plan_id": "xtb-gfn2"}
        post("/select", plan)
        start = plan | {"source": "structure", "max_steps": 80}
        preview = post("/xtb/relax/preview", start)
        assert preview["ready"]
        job = post("/xtb/relax/run", start | {"preview_id": preview["preview_id"], "consent": True})
        deadline = time.monotonic() + 90
        while job["status"] in ("queued", "running") and time.monotonic() < deadline:
            time.sleep(0.05)
            job = c.get("/api/jobs/" + job["id"]).json()
        assert job["status"] == "success", job.get("message")
        before = c.get(base).json()
        row = before["results"][-1]
        assert (
            row["engine"] == "xtb-relax" and row["geometry_converged"] and row["electronic_converged"]
        )
        query = plan | {"run_id": row["run_id"]}
        post("/assistant/preview", query | {"include_system": True}, 409)
        view = post("/assistant/preview", query)
        assert not calls and view["local"]
        msg = json.loads(view["messages"][1]["content"])
        assert msg == {"result_summary": view["result_summary"], "evidence": []}
        assert msg["result_summary"]["max_force_eh_bohr"] == row["max_force_eh_bohr"] <= LIMIT
        assert not any(
            token in str(msg)
            for token in (sample["name"], row["run_id"], "sha256", "xyz", "history", "trajectory")
        )
        approved = query | {"preview_id": view["preview_id"], "consent": True}
        result = post("/assistant", approved)
        assert "尚未验证极小值" in result["explanation"] and "AI 解读" in result["explanation"]
        interpretation = result["explanation"].split("AI 解读 · ", 1)[1]
        assert any(term in interpretation for term in ("SCC", "自洽", "电子", "电荷"))
        assert any(term in interpretation for term in ("几何", "力", "梯度"))
        checks = result["warnings"][len(view["result_summary"]["limitations"]) + 1 :]
        assert any(term in " ".join(checks) for term in ("虚频", "振动", "频率", "Hessian"))
        assert not result["evidence_ids"]
        post("/assistant", approved, 409)
        assert len(calls) == 1 and calls[0]["messages"] == view["messages"]
        assert c.get(base).json() == before
