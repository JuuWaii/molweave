"""Paired gas/ALPB results. Synthetic comparisons by default, in-memory AI only."""

import json
import math
import os
from copy import deepcopy
from hashlib import sha256

import pytest

from molweave import assistant, chemistry
from molweave.assistant import _protocol
from molweave.compute._common import EH_KJ
from tests.assistant.test_relaxation import envelope
from tests.assistant.test_result_preview import RID, project_for

ENGINE = "xtb-alpb"


def _digest(text):
    return sha256(text.encode()).hexdigest()


def _case(shift=-0.0125):
    """The coordinates come from the built-in example. All measurements here are synthetic."""
    row = {"engine": ENGINE}
    sample = chemistry.xtb_alpb_example()
    sample["systems"][0]["name"] = "PRIVATE_SOLUTE"
    p, plan = project_for(sample, ENGINE, row)
    p["files"] = []
    p["literature"] = [{"id": "PRIVATE_REF", "title": "PRIVATE_ARTICLE"}]
    p["rankings"] = {"PRIVATE_RANKING": []}
    p["events"] = [{"preview_id": "PRIVATE_TICKET"}]
    structure = p["structures"][0]
    n = len(structure["atoms"])
    energy = -24.12345678

    def point(value):
        return {
            "status": "success",
            "energy_eh": value,
            "max_force_atom": 1,
            "atomic_charges_e": [1.0] + [0.0] * (n - 1),
            "force_vectors_au": [[0.013579, 0.0, 0.0]] + [[0.0] * 3 for _ in range(n - 1)],
            "max_force_eh_bohr": 0.013579,
            "summary": "PRIVATE_POINT",
        }

    row.update(
        system_id="s1",
        method=plan["method"],
        basis=plan["basis"],
        status="success",
        complete=True,
        charge=structure["charge"],
        multiplicity=1,
        atom_count=n,
        solvent="acetonitrile",
        solvent_zh="乙腈",
        convention="gsolv",
        geometry_sha256=_digest(structure["xyz"]),
        source_sha256=_digest(p["systems"][0]["text"]),
        gas=point(energy),
        alpb=point(energy + shift),
        delta_eh=(energy + shift) - energy,
        delta_kj_mol=((energy + shift) - energy) * EH_KJ,
        values=[{"label": "PRIVATE_VALUE"}],
        summary="PRIVATE_SUMMARY",
        warnings=["PRIVATE"],
        path="/PRIVATE/file",
        raw_log="PRIVATE",
        notes="PRIVATE",
    )
    paths = [
        "input/snapshot.json",
        "input/geometry.xyz",
        "records/points.json",
        "records/comparison.json",
    ]
    for medium in ("gas", "alpb"):
        paths.extend(
            f"output/s1-xtb-{medium}{s}" for s in ("-job.json", ".out", "-raw.json", "-result.json")
        )
    for path in paths:
        p["files"].append(
            {
                "path": f"results/{RID}/{ENGINE}/{path}",
                "run_id": RID,
                "scope": "result",
                "bundle": "d" * 32,
                "sha256": row["geometry_sha256"] if path == "input/geometry.xyz" else _digest(path),
            }
        )
    return p, plan


def _reply(view):
    return json.loads(next(t for t in view["messages"][0]["content"].splitlines() if t.startswith("{")))


def _mock(monkeypatch):
    calls = []

    def send(target, payload, key, timeout):
        assert target.local and key == "synthetic-pair"
        calls.append(json.loads(payload))
        return envelope(_reply(calls[-1]))

    monkeypatch.setattr(assistant._transport, "send", send)
    monkeypatch.setattr(_protocol, "_evidence", lambda *_: pytest.fail("No bibliography for a pair"))
    return calls


@pytest.mark.parametrize("shift", [-0.0125, 0.0, 0.0125])
def test_only_the_signed_difference_is_sent(monkeypatch, shift):
    p, plan = _case(shift)
    row = p["results"][0]
    before = deepcopy(p)
    calls = _mock(monkeypatch)
    with pytest.raises(ValueError, match="附带体系"):
        assistant.preview(p, plan, run_id=RID, include_system=True)
    view = assistant.preview(p, plan, run_id=RID)
    s = view["result_summary"]
    assert set(s) == {
        "engine",
        "method",
        "basis",
        "status",
        "complete",
        "geometry",
        "solvent",
        "convention",
        "delta_kj_mol",
        "units",
        "limitations",
    }
    assert s["status"] == "success" and s["complete"] is True and s["geometry"] == "fixed"
    assert s["engine"] == ENGINE and s["solvent"] == "acetonitrile" and s["convention"] == "gsolv"
    assert s["units"] == {"delta_kj_mol": "kJ/mol"}
    assert s["delta_kj_mol"] == (row["alpb"]["energy_eh"] - row["gas"]["energy_eh"]) * EH_KJ
    assert "ALPB 单点总能减气相单点总能" in str(s["limitations"])
    assert not calls and not view["evidence_ids"]
    result = assistant.advise(view, api_key="synthetic-pair")
    assert len(calls) == 1 and p == before and not result["evidence_ids"]
    assert calls[0]["messages"] == view["messages"]
    assert json.loads(calls[0]["messages"][1]["content"]) == {"result_summary": s, "evidence": []}
    assert f"{s['delta_kj_mol']:+.4g} kJ/mol" in result["explanation"]
    assert "乙腈" in result["explanation"] and "减气相" in result["explanation"]
    for private in (
        "PRIVATE",
        RID,
        p["id"],
        "synthetic-pair",
        "energy_eh",
        "delta_eh",
        "24.12345678",
        "0.013579",
        "sha256",
        "xyz",
        "system_id",
        "charge",
        "atom_count",
        "multiplicity",
        "fragment",
        "s1-xtb",
        "preview_id",
        "atomic_charges_e",
        "force_vectors",
        "ranking",
        "literature",
        "raw_log",
    ):
        assert private not in str(calls)


def _reject(p, plan):
    with pytest.raises(ValueError) as exc:
        assistant.preview(p, plan, run_id=RID)
    assert "PRIVATE" not in str(exc.value)


@pytest.mark.parametrize("side", ["gas", "alpb"])
def test_both_sides_are_required_and_rechecked(side):
    p, plan = _case()
    for patch in (
        {"status": "failed"},
        {"status": "partial"},
        {"converged": False},
        {"medium": "alpb" if side == "gas" else "gas"},
        {"energy_eh": True},
        {"energy_eh": math.nan},
        {"energy_eh": -24.0},
        {"atomic_charges_e": []},
        {"atomic_charges_e": [0.0] * 24},
        {"atomic_charges": []},
        {"max_force_atom": True},
        {"max_force_atom": 2},
        {"max_force_eh_bohr": 0.0},
        {"force_vectors_au": [[0.0] * 3] * 24},
        {"solvent": "PRIVATE"},
        {"convention": "reference"},
    ):
        bad = deepcopy(p)
        bad["results"][0][side].update(patch)
        _reject(bad, plan)
    del p["results"][0][side]
    _reject(p, plan)


@pytest.mark.parametrize(
    "patch",
    [
        {"source": "import"},
        {"engine": "xtb", "source": "xtb"},
        {"association": "other"},
        {"plan_id": "xtb-gfn2"},
        {"calculation_plan_id": "xtb-gfn2"},
        {"medium": "gas"},
        {"system_id": "s2"},
        {"status": "failed"},
        {"complete": False},
        {"complete": 1},
        {"atom_count": 23},
        {"charge": 0},
        {"multiplicity": 3},
        {"solvent": "water"},
        {"solvent_zh": "PRIVATE"},
        {"convention": "bar1mol"},
        {"geometry_sha256": "9" * 64},
        {"source_sha256": "b" * 64},
        {"delta_eh": -0.025},
        {"delta_kj_mol": math.inf},
        {"delta_eh": False},
    ],
)
def test_result_admission(patch):
    p, plan = _case()
    p["results"][0].update(patch)
    _reject(p, plan)


def test_direction_and_all_local_artifacts_are_checked():
    p, plan = _case()
    row = p["results"][0]
    for key in ("delta_eh", "delta_kj_mol"):
        bad = deepcopy(p)
        bad["results"][0][key] = math.nextafter(row[key], 0)
        _reject(bad, plan)
    for i in range(len(p["files"])):
        _reject(p | {"files": p["files"][:i] + p["files"][i + 1 :]}, plan)
    for patch in (
        {"solvent": "water"},
        {"solvent_model": ""},
        {"engines": ["xtb"]},
        {"task": "xtb-sp"},
    ):
        _reject(p, plan | patch)
    _reject(p | {"results": [row, row]}, plan)
    row["gas"], row["alpb"] = row["alpb"], row["gas"]
    _reject(p, plan)


def test_reject_modified_wire_messages(monkeypatch):
    view = assistant.preview(*_case(), run_id=RID)
    calls = _mock(monkeypatch)
    for patch in (
        {"engine": "xtb"},
        {"solvent": "PRIVATE"},
        {"convention": "reference"},
        {"gas": {"energy_eh": 0}},
        {"system": "PRIVATE"},
        {"charge": 1},
        {"path": "PRIVATE"},
        {"delta_kj_mol": False},
        {"units": {"delta_kj_mol": "eV"}},
        {"limitations": ["PRIVATE"]},
        {"evidence": ["PRIVATE"]},
    ):
        changed = deepcopy(view)
        changed["result_summary"].update(patch)
        changed["messages"][1]["content"] = _protocol.encode(
            {"result_summary": changed["result_summary"], "evidence": []}
        )
        with pytest.raises(ValueError):
            assistant.advise(changed, api_key="synthetic-pair")
    assert not calls


def test_pair_prompt_keeps_three_method_terms_without_inviting_expansion(monkeypatch):
    view = assistant.preview(*_case(), run_id=RID)
    prompt = view["messages"][0]["content"]
    assert "原样保留" in prompt and "三个英文方法短语" in prompt
    assert _protocol._RESULT_FORMAT not in prompt and _protocol._TERMS not in prompt
    assert "物理量作为检索词" not in prompt
    terms = ["implicit solvent", "single point", "solvent effects"]
    assert _reply(view)["terms"] == terms
    calls = _mock(monkeypatch)
    assert assistant.advise(view, api_key="synthetic-pair")["terms"] == terms
    assert calls[0]["messages"] == view["messages"]


def test_pair_prompt_preserves_json_types_and_rejects_flattened_arrays():
    view = assistant.preview(*_case(), run_id=RID)
    prompt = view["messages"][0]["content"]
    assert "explanation 是字符串" in prompt
    assert "warnings 必须是含一条中文复核建议的字符串数组" in prompt
    assert "terms 和 evidence_ids 也必须保留示例的数组类型" in prompt
    answer = _reply(view)
    assert isinstance(answer["explanation"], str)
    assert isinstance(answer["warnings"], list) and len(answer["warnings"]) == 1
    assert isinstance(answer["warnings"][0], str) and answer["evidence_ids"] == []
    for invalid in (
        {"explanation": [answer["explanation"]]},
        {"warnings": answer["warnings"][0]},
        {"terms": answer["terms"][0]},
        {"evidence_ids": "[]"},
    ):
        with pytest.raises(RuntimeError, match="格式不符"):
            _protocol.parse_response(envelope(answer | invalid), [], (), summary=view["result_summary"])


def test_pair_rejects_expanded_terms_instead_of_dropping_free_energy():
    view = assistant.preview(*_case(), run_id=RID)
    answer = _reply(view)
    answer["terms"].extend(["gas phase", "total energy", "free energy"])
    with pytest.raises(RuntimeError, match="已拦截"):
        _protocol.parse_response(envelope(answer), [], (), summary=view["result_summary"])


def test_model_cannot_add_energy_claims_or_reverse_the_subtraction():
    view = assistant.preview(*_case(), run_id=RID)
    summary = view["result_summary"]
    answer = _reply(view)
    for claim in (
        "气相减去溶剂相",
        "气相－ALPB",
        "能差为负",
        "介质下总能更低",
        "溶剂相能量低于气相",
        "介质下总能偏高",
        "能量减少",
        "不能直接推断实验溶剂化自由能，但溶液更稳定",
        "溶剂化能较大",
        "能差就是活化能",
        "ΔG 为负",
        "溶剂化自由能显著降低",
        "溶液更稳定",
        "乙腈中易溶",
        "结合能增大",
        "自发形成配合物",
        "证明反应机理",
        "能差为１",
        "能差约为一百",
        "增加两千焦",
        "gas minus ALPB",
        "gas-phase - ALPB",
        "negative energy",
        "lower energy",
        "solvation free energy",
        "Gibbs energy",
        "stable complex",
    ):
        for change in ({"explanation": claim}, {"warnings": [claim]}, {"terms": [claim]}):
            with pytest.raises(RuntimeError):
                _protocol.parse_response(envelope(answer | change), [], (), summary=summary)
    with pytest.raises(RuntimeError):
        _protocol.parse_response(
            envelope(answer | {"evidence_ids": ["PRIVATE"]}), [], (), summary=summary
        )
    caution = answer | {
        "warnings": ["不能直接推断实验溶剂化自由能。", "该差值不等于实验溶剂化自由能。"],
        "terms": ["gas-phase calculation", "implicit solvent", "single point"],
    }
    result = _protocol.parse_response(envelope(caution), [], (), summary=summary)
    assert result["terms"] == caution["terms"]


@pytest.mark.parametrize(
    "source",
    [
        "archive",
        pytest.param(
            "live",
            marks=pytest.mark.skipif(
                os.getenv("MOLWEAVE_TEST_XTB") != "1", reason="需授权使用独立本机 tblite"
            ),
        ),
    ],
)
def test_pair_with_separate_one_use_approval(tmp_path, monkeypatch, source):
    """Replay the archive or run both SCCs. The model request never leaves this test."""
    from fastapi.testclient import TestClient

    from molweave.server import create_app
    from molweave.storage import Store
    from tests.core.test_alpb import PairDesk, _simulator

    if source == "archive":
        _simulator(monkeypatch)

    calls = _mock(monkeypatch)
    with TestClient(
        create_app(tmp_path), base_url="http://127.0.0.1:8765", client=("127.0.0.1", 4987)
    ) as c:
        boot = c.get("/api/bootstrap").json()
        c.headers["X-MolWeave-Token"] = boot["token"]
        d = PairDesk((c, boot))
        request, before = d.approve("/xtb/alpb", solvent="acetonitrile")
        assert before["ready"] and before["point_count"] == 2
        p = d.job("/xtb/alpb/run", request)
        row = p["results"][-1]
        assert row["complete"] and row["engine"] == ENGINE
        selector = {"plan_id": ENGINE, "run_id": row["run_id"]}
        d.post("/assistant/preview", selector | {"include_system": True}, 409)
        args, view = d.approve("/assistant", run_id=row["run_id"])
        s = view["result_summary"]
        assert s["delta_kj_mol"] == (row["alpb"]["energy_eh"] - row["gas"]["energy_eh"]) * EH_KJ
        assert s["solvent"] == "acetonitrile" and not view["evidence_ids"]
        d.post("/assistant", args | {"consent": False}, 403)
        d.post("/assistant", args | {"result_summary": s}, 422)
        assert not calls
        args, view = d.approve("/assistant", run_id=row["run_id"])
        approved = args | {"api_key": "synthetic-pair"}
        result = d.post("/assistant", approved)
        assert f"{s['delta_kj_mol']:+.4g} kJ/mol" in result["explanation"]
        assert not result["evidence_ids"] and d.read() == p
        d.post("/assistant", approved, 409)
        assert calls[0]["messages"] == view["messages"]
        assert json.loads(calls[0]["messages"][1]["content"]) == {"result_summary": s, "evidence": []}
        for private in (
            p["id"],
            row["run_id"],
            row["source_sha256"],
            args["preview_id"],
            p["name"],
            p["systems"][0]["name"],
            "energy_eh",
            "atomic_charges_e",
            "force_vectors_au",
            "synthetic-pair",
        ):
            assert private not in str(calls)

        store = Store(tmp_path)
        for medium in ("gas", "alpb"):
            args, _ = d.approve("/assistant", run_id=row["run_id"])
            artifact = next(f for f in p["files"] if f["path"].endswith(f"s1-xtb-{medium}-raw.json"))
            path = store.file(p, artifact)
            original = path.read_bytes()
            path.write_bytes(b"{}")
            d.post("/assistant", args, 409)
            d.post("/assistant/preview", selector, 409)
            path.write_bytes(original)

        # The signed delta alone cannot detect a common shift to both totals.
        altered = store.load(p["id"])
        saved = altered["results"][-1]
        for medium in ("gas", "alpb"):
            saved[medium]["energy_eh"] += 1.0
        assert saved["delta_eh"] == saved["alpb"]["energy_eh"] - saved["gas"]["energy_eh"]
        store.save(altered)
        d.post("/assistant/preview", selector, 409)
        assert len(calls) == 1
