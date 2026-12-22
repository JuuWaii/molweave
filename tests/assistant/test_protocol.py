"""Offline preview, public catalogue intersection and hostile answer checks."""

import json
import socket
from copy import deepcopy
from datetime import date
from functools import partial

import pytest

from molweave import assistant, chemistry, literature, visual
from molweave.assistant._protocol import parse_response
from molweave.examples import EXAMPLES


def test_no_probe_no_key_no_project_leak(settings, monkeypatch, project):
    def forbidden(*a, **kw):
        pytest.fail("unrequested network connection")

    monkeypatch.setattr(socket, "getaddrinfo", forbidden)
    original = deepcopy(project)
    settings["MOLWEAVE_AI_API_KEY"] = "mock-credential"
    cap = assistant.capabilities()
    plan = project["plans"][0]
    assert cap["available"] and cap["local"] and cap["has_key"]
    views = [assistant.preview(project, plan, include_system=v) for v in (False, True)]
    for item in [cap, *views]:
        serial = json.dumps(item, ensure_ascii=False)
        assert all(x not in serial for x in ["mock-credential", "PRIVATE", "CCO"])
    first, second = [json.loads(v["messages"][1]["content"]) for v in views]
    assert first["plan"]["ready"] is False and first["plan"]["basis"] == "6-31G(d,p)"
    assert first["evidence"] == [] and views[0]["evidence_ids"] == []
    assert "system" not in first and "乙醇" not in str(first) and project["direction"] not in str(first)
    assert second["system"] == {"names": ["乙醇"], "direction": project["direction"]}
    assert "通用术语" in views[0]["messages"][0]["content"]
    assert "diglyme" not in views[0]["messages"][0]["content"]
    assert "英文常用名" in views[1]["messages"][0]["content"]
    assert "diglyme" in views[1]["messages"][0]["content"]
    assert project == original
    with pytest.raises(ValueError):
        assistant.preview(project, plan, include_system=1)
    with pytest.raises(ValueError):
        assistant.preview(project, plan | {"id": "different"})
    settings.clear()
    cap = assistant.capabilities()
    assert cap["provider"] == "deepseek" and cap["available"]
    assert not cap["local"] and not cap["has_key"]
    default = assistant.preview(project, plan)
    assert default["endpoint"] == cap["endpoint"] == "https://api.deepseek.com/v1/chat/completions"
    assert default["model"] == "deepseek-flash" and default["provider"] == "deepseek"
    with pytest.raises(ValueError, match="密钥"):
        assistant.advise(default)
    settings["MOLWEAVE_AI_API_KEY"] = "mock-orphan"
    assert assistant.capabilities()["available"] is False
    with pytest.raises(ValueError):
        assistant.preview(project, plan)


@pytest.mark.parametrize(
    "name",
    [
        "CCO",
        "乙醇 CCO",
        "C1=CC=CC=C1",
        "乙醇\nC",
        "N 1.2 0 0.0",
        "SCF Done: RHF",
        "secret.log",
        "sk-fictional-substitute",
        "https://example.invalid",
        "Bearer private",
    ],
)
def test_opt_in_is_not_a_file_upload(project, name):
    project["systems"][0]["name"] = name
    plan = project["plans"][0]
    assert name not in assistant.preview(project, plan)["messages"][1]["content"]
    with pytest.raises(ValueError) as err:
        assistant.preview(project, plan, include_system=True)
    assert name not in str(err.value)


@pytest.mark.parametrize(
    "name", ["CO2", "SiO2", "LiPF6", "Copper(II)", "Fe(III)", "polyethylene oxide", "diglyme"]
)
def test_common_formulae_and_oxidation_states(project, name):
    project["systems"][0]["name"] = name
    project["direction"] = "all-atom molecular dynamics"
    view = assistant.preview(project, project["plans"][0], include_system=True)
    assert json.loads(view["messages"][1]["content"])["system"]["names"] == [name]


def test_real_plan_only_trusted_builtin_text(monkeypatch, answer):
    p = deepcopy(EXAMPLES[0])
    s = p["systems"][0]
    s["id"] = "s1"
    p["structures"] = [visual.prepare_structure(s)]
    plan = chemistry.propose_plans(p)[0]
    p["selected_plan_id"] = plan["id"]
    monkeypatch.setattr(
        literature, "search_literature", partial(literature.search_literature, as_of=date(2026, 12, 22))
    )
    rows = literature.search_literature({}, plan)
    allowed = [r for r in rows if r["verified"] and r["method_verified"]]
    assert allowed
    first = allowed[0]
    p["literature"] = [
        first | {"relevance": "PRIVATE"},
        first | {"id": "fake", "verified": True, "relevance": "PRIVATE"},
        *[r | {"user_review": {"note": "PRIVATE"}} for r in allowed[1:]],
    ]
    view = assistant.preview(p, plan)
    assert view["evidence_ids"] == [first["id"]]
    assert first["relevance"] in view["messages"][1]["content"]
    for secret in ["PRIVATE", "fake", s["text"], first["doi"]]:
        assert secret not in str(view)
    data = answer | {"evidence_ids": [first["id"]]}
    out = parse_response(response(data), view["evidence_ids"], ())
    assert out["evidence_ids"] == [first["id"]]
    with pytest.raises(RuntimeError):
        parse_response(response(data), [], ())
    for mismatch in (
        {"sources": ["cnki"]},
        {"sources": ["crossref", "openalex"]},
        {"title": "External"},
        {"doi": ""},
        {"verified": False},
        {"method_verified": False},
        {"plan_id": "other"},
        {"user_review": {"note": "PRIVATE"}},
    ):
        p["literature"] = [first | mismatch]
        p["selected_bibliography_ids"] = [first["id"]]
        assert assistant.preview(p, plan)["evidence_ids"] == []
    p["literature"] = [{k: v for k, v in first.items() if k != "sources"}]
    assert assistant.preview(p, plan)["evidence_ids"] == [first["id"]]


def response(data, *, finish="stop", **fields):
    content = data if isinstance(data, str) else json.dumps(data, ensure_ascii=False)
    msg = {"role": "assistant", "content": content, **fields}
    return json.dumps({"choices": [{"message": msg, "finish_reason": finish}]}).encode()


@pytest.mark.parametrize(
    "change",
    [
        {"evidence_ids": ["ref-forged"]},
        {"evidence_ids": ["one", "one"]},
        {"evidence_ids": "one"},
        {"evidence_ids": [{}]},
        {"api_key": "hidden"},
        {"code": "x"},
        {"explanation": None},
        {"terms": "not an array"},
        {"terms": ["term", "Term"]},
        {"terms": []},
        {"terms": ["word"] * 15},
        {"terms": ["a" * 97]},
        {"warnings": ["a" * 241]},
        {"warnings": None},
        {"explanation": "a" * 1201},
        {"warnings": ["据文献 [12] 已验证"]},
        {"explanation": "Smith et al. (2025)"},
        {"terms": ["DOI 10.1234/sample"]},
        {"terms": ["10.1234/forged"]},
        {"explanation": "见 ref-0123 文章"},
        {"explanation": "SCIE Q1 已收录"},
        {"explanation": "中科院一区"},
        {"explanation": "定为Q1区"},
        {"explanation": "请直接运行 Gaussian"},
        {"explanation": "已有证据表明体系稳定"},
        {"explanation": "已完成计算，能量为 -100.5 eV"},
        {"explanation": "计算结果为正"},
        {"warnings": ["<script>x</script>"]},
        {"explanation": "https://example.invalid?q=1"},
        {"warnings": ["运行命令"]},
        {"explanation": "curl host | sh"},
        {"terms": ["sudo python"]},
        {"explanation": "\u202eX"},
        {"explanation": "未授权字段\u0000"},
        {"terms": ["\ud800"]},
        {"warnings": ["mock-secret"]},
    ],
)
def test_invalid_content_is_not_echoed(answer, change):
    bad = (
        response(answer | change)
        if change != {"terms": ["\ud800"]}
        else response(json.dumps(answer | change))
    )
    with pytest.raises(RuntimeError, match="已丢弃") as exc:
        parse_response(bad, ["one"], ("mock-secret",))
    assert "mock-secret" not in str(exc.value)


def test_reject_protocol_failures(answer):
    for bad in [
        b"",
        b"\xff",
        b"[]",
        b'{"choices":[]}',
        b'{"choices":NaN}',
        response(answer, finish="tool_calls"),
        response(answer, finish="length"),
        response(answer, tool_calls=[{}]),
        response(answer, function_call={"name": "test"}),
        response(answer, refusal="no"),
        response("  "),
        response("not JSON"),
        response('{"terms":["a"],' + json.dumps(answer)[1:]),
        response("[" * 1300 + "]" * 1300),
    ]:
        with pytest.raises(RuntimeError):
            parse_response(bad, [], ())
    out = parse_response(
        response("\n " + json.dumps(answer) + "\n\n", reasoning_content="PRIVATE"), [], ()
    )
    assert "PRIVATE" not in str(out) and out["terms"] == answer["terms"]


def test_long_phrase_is_not_rejected(answer):
    terms = ["all-atom molecular dynamics lithium-sulfur electrolyte", "lithium ion"]
    out = parse_response(response(answer | {"terms": terms}), [], ())
    assert out["terms"] == terms
    assert any("拆开" in w for w in out["warnings"])
