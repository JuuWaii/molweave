"""Offline replay of the project's public single points. Batch values are unit-test fixtures."""

import json
from copy import deepcopy
from pathlib import Path

import pytest

from molweave import assistant, chemistry, visual
from molweave.compute import _xtb
from molweave.compute._common import EH_KJ
from molweave.examples import EXAMPLES

ARCHIVE = Path(__file__).parents[1] / "compute" / "evidence"
RID = "abc123abc123"
SOURCE_RID = "ee872abc198a"


def project_for(sample, pid, record):
    p = deepcopy(sample)
    s = p["systems"][0]
    s["id"] = "s1"
    p.update(id="project-private", selected_plan_id=pid, structures=[visual.prepare_structure(s)])
    p["plans"] = chemistry.propose_plans(p)
    plan = next(item for item in p["plans"] if item["id"] == pid)
    assert plan["ready"]
    record.update(source=record["engine"], run_id=RID, plan_id=pid)
    p["results"] = [record]
    return p, plan


def archived(name="xtb-gfn2"):
    path = ARCHIVE / name
    if name == "xtb-gfn2":
        example = next(e for e in EXAMPLES if e["name"] == "二甘醇二甲醚与锂离子")
        record = _xtb.result(
            *[
                (path / ("s1-xtb" + suffix)).read_bytes().replace(b"\r\n", b"\n")
                for suffix in ("-job.json", "-raw.json", ".out")
            ]
        )
        return project_for(example, name, record)
    job = json.loads((path / "s1-pyscf-job.json").read_bytes())
    record = json.loads((path / "s1-pyscf-result.json").read_bytes())
    xyz = f"{len(job['atoms'])}\nprivate-geometry\n" + "\n".join(
        el + " " + " ".join(map(str, coords)) for el, coords in job["atoms"]
    )
    s = {k: job[k] for k in ("charge", "multiplicity", "fragments")}
    s.update(name="private-molecule", format="xyz", role="primary", text=xyz)
    direction = "自由基电子结构" if name == "pbe0-cation" else "氢键结合能与几何、频率"
    sample = {"name": "water", "direction": direction, "solvent": "", "systems": [s]}
    return project_for(sample, "pbe0-svp" if name.startswith("pbe") else "hf-sto3g", record)


def batch(rdkit=False):
    record = {
        "engine": "xtb-batch",
        "system_id": "s1",
        "method": "GFN2-xTB",
        "basis": "内置参数化原子轨道",
        "status": "success",
        "frame_count": 2,
        "success_count": 2,
        "complete": True,
        "atom_count": 14 if rdkit else 24,
        "charge": 0 if rdkit else 1,
        "multiplicity": 1,
        "calculation_plan_id": "xtb-gfn2",
        "batch_source": "rdkit" if rdkit else "xyz",
        "source_run_id": SOURCE_RID if rdkit else None,
        "lowest_frame": 2,
        "spread_kj_mol": 0.001 * EH_KJ,
        "frames": [
            {
                "frame_index": i,
                "source_index": source,
                "status": "success",
                "energy_eh": energy,
                "relative_kj_mol": delta,
                "max_force_eh_bohr": 0.1,
                "summary": "SECRET",
                "force_site": "SECRET",
            }
            for i, source, energy, delta in [
                (1, 3 if rdkit else 1, -1.0, 0.001 * EH_KJ),
                (2, 1 if rdkit else 2, -1.001, 0),
            ]
        ],
    }
    if not rdkit:
        return project_for(
            next(e for e in EXAMPLES if e["name"] == "二甘醇二甲醚与锂离子"), "xtb-gfn2", record
        )
    p, plan = project_for(next(e for e in EXAMPLES if e["name"] == "丁烷"), "rdkit-conformers", record)
    p["results"].append(
        {
            "source": "rdkit",
            "engine": "rdkit",
            "system_id": "s1",
            "plan_id": plan["id"],
            "status": "partial",
            "run_id": SOURCE_RID,
            "values": [{"label": "代表构象数", "value": 3}],
        }
    )
    return p, plan


@pytest.mark.parametrize(
    "name",
    ["xtb-gfn2", "hf-sto3g/water", "hf-sto3g/dimer", "pbe0-svp/water", "pbe0-svp/dimer", "pbe0-cation"],
)
def test_archive_summary_and_minimal_disclosure(name, monkeypatch, answer):
    p, plan = archived(name)
    row = p["results"][0]
    row.update(
        summary="SECRET",
        warnings=["SECRET"],
        values=[{"label": "SECRET", "value": "SECRET"}],
        xyz="SECRET",
        versions={"x": "SECRET"},
        log="SECRET",
        files=["SECRET"],
    )
    plan.update(title="SECRET", steps=["SECRET"], rationale="SECRET", keywords=["SECRET"])
    before = deepcopy(p)
    view = assistant.preview(p, plan, run_id=RID)
    assert p == before and view["mode"] == "result"
    assert RID not in str(view) and "run_id" not in view and p["id"] not in str(view)
    summary = view["result_summary"]
    assert summary["energy_eh"] == row["energy_eh"] and summary["units"]["energy_eh"] == "Eh"
    assert summary["method"] == row["method"] and summary["basis"] == row["basis"]
    assert summary["converged"] and summary["status"] == "success"
    if name == "xtb-gfn2":
        assert summary["max_force_eh_bohr"] == row["max_force_eh_bohr"] and summary["charge"] == 1
    elif name == "pbe0-cation":
        assert summary["s2"] == row["steps"][0]["s2"] and summary["multiplicity"] == 2
    else:
        assert summary["homo_eh"] == row["steps"][0]["homo_eh"]
        assert ("interaction_cp_kj_mol" in summary) == name.endswith("dimer")
    data = json.loads(view["messages"][1]["content"])
    assert data == {"result_summary": summary, "evidence": []}
    sent = []

    def fake(target, payload, key, timeout):
        sent.append(json.loads(payload))
        assert key == "mock-result-key"
        msg = answer | {"explanation": "固定几何需要进一步复核，不能据此给出自由能。"}
        return json.dumps({"choices": [{"message": {"content": json.dumps(msg)}}]}).encode()

    monkeypatch.setattr(assistant._transport, "send", fake)
    outcome = assistant.advise(view, api_key="mock-result-key")
    assert "本机记录" in outcome["explanation"] and f"{row['energy_eh']:.12g}" in outcome["explanation"]
    assert "自由能" in str(outcome["warnings"])
    assert "定性解读" in outcome["warnings"][0] == view["warnings"][0]
    assert sent[0]["messages"] == view["messages"] and p == before
    for deny in (
        "SECRET",
        "private-",
        "project-private",
        RID,
        "mock-result-key",
        "xyz",
        "file",
        "forces_au",
        "force_vectors_au",
        'gradient_eh_bohr": [',
        "cube_fields",
        "job_label",
        "sha256",
        "versions",
    ):
        assert deny not in str(sent)
    opt = assistant.preview(p, plan, run_id=RID, include_system=True)
    assert json.loads(opt["messages"][1]["content"])["system"]["names"] == [p["systems"][0]["name"]]
    old = assistant.preview(p, plan)
    assert "result_summary" not in str(old) and str(row["energy_eh"]) not in str(old)


@pytest.mark.parametrize("rdkit", [False, True])
def test_batch_units_order_and_source_scope(rdkit, monkeypatch):
    p, plan = batch(rdkit)
    if rdkit:

        def no_evidence(*a, **kw):
            pytest.fail("Do not send RDKit bibliography for GFN2-xTB")

        monkeypatch.setattr(assistant._protocol, "_evidence", no_evidence)
    view = assistant.preview(p, plan, run_id=RID)
    data = json.loads(view["messages"][1]["content"])
    assert "SECRET" not in str(data) and SOURCE_RID not in str(data)
    assert not data["evidence"] and "plan" not in data
    summary = view["result_summary"]
    assert summary["frames"][0]["source_index"] == (3 if rdkit else 1)
    assert summary["units"]["relative_kj_mol"] == "kJ/mol" and summary["lowest_frame"] == 2
    assert summary["method"] == "GFN2-xTB"
    if rdkit:
        assert "原 RDKit 采样仅部分完成" in str(summary["limitations"])
        p["results"][-1].update(status="success", representative_count=3, values=[])
        assert "仅部分完成" not in str(assistant.preview(p, plan, run_id=RID))


def assert_rejected(p, plan):
    with pytest.raises(ValueError) as info:
        assistant.preview(p, plan, run_id=RID)
    assert "SECRET" not in str(info.value)


def test_refuse_ambiguous_failed_or_external():
    p, plan = archived()
    row = p["results"][0]
    for field, bad in [
        ("plan_id", "other"),
        ("system_id", "s2"),
        ("run_id", "invalid"),
        ("source", "import"),
        ("comparison", True),
        ("association", "comparison"),
        ("status", "failed"),
        ("status", "partial"),
        ("method", "SECRET"),
        ("basis", "SECRET"),
        ("charge", True),
        ("multiplicity", 2),
        ("atom_count", 23),
        ("converged", False),
        ("medium", "water"),
        ("electronic_temperature_k", 900),
        ("energy_eh", float("nan")),
        ("max_force_eh_bohr", 0),
        ("max_force_atom", True),
        ("force_vectors_au", [[0, 0, 0]]),
        ("gradient_eh_bohr", [[0, 0, 0]] * 24),
        ("scf_history_eh", [0]),
        ("rms_gradient_eh_bohr", float("inf")),
    ]:
        assert_rejected(p | {"results": [row | {field: bad}]}, plan)
    assert_rejected(p | {"results": [row, row]}, plan)
    assert_rejected(p | {"results": [row | {"source": "gaussian", "engine": "gaussian"}]}, plan)
    assert_rejected(p | {"selected_plan_id": "other"}, plan)
    assert_rejected(p | {"structures": []}, plan)
    assert_rejected(p, plan | {"ready": False})
    for rid in ("", False, []):
        with pytest.raises(ValueError):
            assistant.preview(p, plan, run_id=rid)


def test_pyscf_reject_inconsistent_or_partial():
    p, plan = archived("pbe0-svp/dimer")
    row = p["results"][0]
    for field, bad in [
        ("xc", "SECRET"),
        ("grid_level", 2),
        ("energy_eh", 0),
        ("eh_to_kj_mol", 1),
        ("bsse_kj_mol", -10),
        ("interaction_cp_kj_mol", False),
        ("interaction_kj_mol", float("inf")),
        ("steps", row["steps"][:-1]),
    ]:
        assert_rejected(p | {"results": [row | {field: bad}]}, plan)
    for index, change in [
        (0, {"converged": False}),
        (0, {"reference": "UKS"}),
        (0, {"homo_eh": 100}),
        (0, {"electrons": 1}),
        (1, {"energy_eh": 0}),
        (2, {"ghost_basis": False}),
        (3, {"active": [1]}),
        (4, {"converged": False}),
    ]:
        altered = deepcopy(p)
        altered["results"][0]["steps"][index].update(change)
        assert_rejected(altered, plan)


def test_batch_reject_incomplete_misordered_or_mislabeled():
    p, plan = batch(True)
    row, parent = p["results"]
    for field, bad in [
        ("batch_source", "xyz"),
        ("complete", False),
        ("source_run_id", "wrong"),
        ("frame_count", 8),
        ("success_count", 1),
        ("spread_kj_mol", 0),
        ("lowest_frame", 1),
        ("calculation_plan_id", "rdkit-conformers"),
    ]:
        assert_rejected(p | {"results": [row | {field: bad}, parent]}, plan)
    for field, bad in [
        ("frame_index", 2),
        ("source_index", 1),
        ("source_index", 4),
        ("energy_eh", float("nan")),
        ("relative_kj_mol", 1.0),
        ("status", "failed"),
        ("max_force_eh_bohr", -0.003),
    ]:
        alt = deepcopy(p)
        alt["results"][0]["frames"][0][field] = bad
        assert_rejected(alt, plan)
    for change in ({"status": "failed"}, {"plan_id": "other"}, {"source": "import"}, {"values": []}):
        assert_rejected(p | {"results": [row, parent | change]}, plan)


def test_model_cannot_rewrite_measurements_or_authorize_actions(answer, monkeypatch):
    p, plan = batch()
    view = assistant.preview(p, plan, run_id=RID)
    altered = deepcopy(view)
    altered["result_summary"]["lowest_frame"] = 1

    def fake(target, payload, key, timeout):
        return json.dumps({"choices": [{"message": {"content": json.dumps(answer)}}]}).encode()

    monkeypatch.setattr(assistant._transport, "send", fake)
    with pytest.raises(ValueError):
        assistant.advise(altered)
    with pytest.raises(ValueError):
        assistant.advise(view | {"mode": "plan"})
    for content in (
        "可确认自由能降低。",
        "找到全局最低点。",
        "总能为 -2.5。",
        "第九帧为全局最稳定结构。",
        "自由能为负。",
        "运行命令。",
        "Binding energy is favorable.",
        "比另一构型更稳定。",
    ):
        answer["explanation"] = content
        with pytest.raises(RuntimeError):
            assistant.advise(view)
    answer["explanation"] = "本批能量仅适用于给定几何间比较，不能作为全局最低点的证据。"
    response = assistant.advise(view)
    assert "第 2 帧" in response["explanation"] and "AI 解读" in response["explanation"]


@pytest.mark.parametrize(
    ("case", "focus"),
    [
        ("batch", "本批最低总能"),
        ("rdkit", "本批最低总能"),
        ("xtb-gfn2", "负梯度"),
        ("hf-sto3g/water", "前线轨道"),
        ("pbe0-svp/dimer", "基组重叠误差"),
        ("pbe0-cation", "自旋污染"),
    ],
)
def test_result_instruction_is_specific_and_example_is_accepted(case, focus):
    p, plan = batch(case == "rdkit") if case in {"batch", "rdkit"} else archived(case)
    view = assistant.preview(p, plan, run_id=RID)
    prompt = view["messages"][0]["content"]
    assert focus in prompt and "禁止出现数字" in prompt and "禁止推断" in prompt
    example = next(line for line in prompt.splitlines() if line.startswith("{"))
    answer = json.loads(example)
    assert set(answer) == {"explanation", "terms", "warnings", "evidence_ids"}
    body = json.dumps({"choices": [{"message": {"content": example}}]}).encode()
    parsed = assistant._protocol.parse_response(body, [], (), summary=view["result_summary"])
    assert parsed["explanation"].endswith(answer["explanation"])
    assert "本次的合规示例" not in assistant.preview(p, plan)["messages"][0]["content"]


@pytest.mark.parametrize(
    "claim",
    [
        "能量差约为 2.49 kJ/mol。",
        "力小于０.００７。",
        "能量差为三点五千焦。",
        "第三帧宜优先选取。",
        "结构稳定。",
        "梯度反映局部结构稳定性。",
        "本次结构已完成几何优化。",
        "梯度表明优化收敛。",
        "受力大小反映局部松弛程度。",
        "不能得到自由能，但结构已优化。",
        "前线轨道能隙对应光学激发能。",
        "自旋平方期望值偏离整数表明自旋污染。",
        "This is a stable conformer.",
        "The geometry is optimized.",
    ],
)
def test_result_unreliable_claim_is_distinct_from_bad_json(claim, answer):
    p, plan = batch()
    summary = assistant.preview(p, plan, run_id=RID)["result_summary"]
    for field in ({"explanation": claim}, {"warnings": [claim]}):
        content = json.dumps(answer | field, ensure_ascii=False)
        body = json.dumps({"choices": [{"message": {"content": content}}]}).encode()
        with pytest.raises(RuntimeError, match="数值或超出.*已拦截") as err:
            assistant._protocol.parse_response(body, [], (), summary=summary)
        assert claim not in str(err.value) and "JSON" not in str(err.value)


def test_result_negative_caveats_still_allowed(answer):
    p, plan = archived("hf-sto3g/water")
    summary = assistant.preview(p, plan, run_id=RID)["result_summary"]
    answer["explanation"] = "轨道能隙不能直接视为光学激发能。"
    answer["warnings"] = ["不能判断构型稳定性，不能据此断定结构已优化。"]
    body = json.dumps({"choices": [{"message": {"content": json.dumps(answer)}}]}).encode()
    parsed = assistant._protocol.parse_response(body, [], (), summary=summary)
    assert parsed["explanation"].endswith(answer["explanation"])
    assert answer["warnings"][0] in parsed["warnings"]


def test_pyscf_reference_state_is_a_literal_search_term_only(answer):
    p, plan = archived("pbe0-cation")
    summary = assistant.preview(p, plan, run_id=RID)["result_summary"]

    def parse(content, scope=summary):
        body = json.dumps({"choices": [{"message": {"content": json.dumps(content)}}]}).encode()
        return assistant._protocol.parse_response(body, [], (), summary=scope)

    answer["terms"] = ["spin contamination", "reference state"]
    assert parse(answer)["terms"] == answer["terms"]
    with pytest.raises(RuntimeError):
        parse(answer, None)
    with pytest.raises(RuntimeError):
        parse(answer | {"explanation": "reference state"})
    with pytest.raises(RuntimeError):
        parse(answer | {"evidence_ids": ["ref-forged"]})
    for term in ("reference", "reference state 7", "reference state DOI", "references"):
        with pytest.raises(RuntimeError):
            parse(answer | {"terms": [term]})


def test_archived_glyme_batch_roundtrip(monkeypatch, tmp_path):
    """Replay archived workers through the actual comparison and result-summary code."""
    import sys

    from molweave import compute, ensemble
    from molweave.compute import _run

    p, plan = archived()
    fmt = ensemble.prepare_xtb_frames(p, text=chemistry.xtb_batch_example())
    child = chemistry.batch_xtb_plan(p)
    raw = tmp_path / "raw"
    plots = tmp_path / "plots"
    raw.mkdir()
    plots.mkdir()

    def replay(engine, exe, work, deadline):
        assert engine == "xtb"
        job = (work / "job.json").read_bytes()
        frame = json.loads(job)["frame_index"]

        def read(suffix):
            name = f"s1-xtb-f{frame:02d}{suffix}"
            return (ARCHIVE / "xtb-gfn2" / "batch" / name).read_bytes().replace(b"\r\n", b"\n")

        assert job == read("-job.json")
        (work / "done.json").write_bytes(read("-raw.json"))
        return read(".out"), b"", ""

    monkeypatch.setattr(_run, "executable", lambda *_: sys.executable)
    monkeypatch.setattr(_run, "execute", replay)
    records = compute.run_xtb_batch(p, child, raw, frames=fmt["frames"])["results"]
    table = ensemble.compare_xtb(
        p, child, plots, frames=fmt["frames"], results=records, indices=fmt["indices"], source="xyz"
    )["results"][0]
    assert table["status"] == "success" and table["complete"] is True
    table.update(
        source="xtb-batch",
        run_id=SOURCE_RID,
        plan_id=plan["id"],
        calculation_plan_id=child["id"],
        batch_source="xyz",
    )
    p["results"].append(table)
    view = assistant.preview(p, plan, run_id=SOURCE_RID)
    summary = view["result_summary"]
    assert summary["lowest_frame"] == 1 and summary["spread_kj_mol"] == pytest.approx(
        17.198462, abs=0.005
    )
    assert [r["energy_eh"] for r in summary["frames"]] == [r["energy_eh"] for r in records]
    wire = str(view["messages"])
    assert all(k not in wire for k in (RID, SOURCE_RID, "sha256", "force_site", "tblite", "Angstrom"))
    assert assistant.preview(p, plan, run_id=RID)["result_summary"]["engine"] == "xtb"
