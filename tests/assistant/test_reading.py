"""Only a complete label permutation may cross back into the application."""

import json
from copy import deepcopy
from itertools import permutations

import pytest

from molweave.assistant import _transport, reading

TITLES = ["晶体硅与表面吸附", "Adsorption on a MoS₂ surface"]
FAKE = "SYNTHETIC-NOT-A-CREDENTIAL"
OK = '{"order":["L2","L1"]}'


def envelope(content=OK, *, finish="stop", **extra):
    return json.dumps(
        {
            "choices": [
                {
                    "message": {"role": "assistant", "content": content, **extra},
                    "finish_reason": finish,
                }
            ]
        }
    ).encode()


def test_approve_the_exact_two_message_body(settings, monkeypatch):
    sent = []

    def send(target, payload, key, timeout):
        sent.append((target, key, timeout, json.loads(payload)))
        return envelope()

    monkeypatch.setattr(_transport, "send", send)
    settings["MOLWEAVE_AI_API_KEY"] = FAKE
    plan = "cp2k-pbe-d3"
    preview = reading.preview(plan, TITLES)
    assert not sent and FAKE not in str(preview)
    assert preview["local"]
    assert reading.order(preview, plan, TITLES) == {"order": ["L2", "L1"]}
    (item,) = sent
    target, key, timeout, request = item
    assert key == FAKE and timeout == 45 and target.endpoint == preview["endpoint"]
    assert request == dict(model=target.model, messages=preview["messages"], **preview["options"])
    assert [m["role"] for m in request["messages"]] == ["system", "user"]
    assert json.loads(request["messages"][1]["content"]) == {
        "topic": "CP2K · 周期 PBE-D3 计算",
        "titles": [{"label": f"L{i}", "title": t} for i, t in enumerate(TITLES, 1)],
    }
    assert FAKE not in str(request) and plan not in str(request)
    for field in ("messages", "endpoint", "provider", "local", "model", "options", "warnings", "other"):
        bad = deepcopy(preview)
        bad[field] = "untrusted"
        with pytest.raises(ValueError):
            reading.order(bad, plan, TITLES)
    with pytest.raises(ValueError):
        reading.order(preview, plan, TITLES[::-1])
    with pytest.raises(ValueError):
        reading.order(preview, "xtb-gfn2", TITLES)
    settings["MOLWEAVE_AI_MODEL"] = "replacement"
    with pytest.raises(ValueError):
        reading.order(preview, plan, TITLES)
    assert len(sent) == 1


@pytest.mark.parametrize("count", [2, 6])
def test_preview_requires_every_title_even_when_only_some_match(settings, monkeypatch, count):
    titles = [
        *TITLES,
        "聚醚薄膜中的离子",
        "CP2K 与周期材料",
        "CP2K for clusters",
        "A CP2K calculation of silicon",
    ][:count]
    view = reading.preview("cp2k-pbe", titles)
    system, user = view["messages"]
    assert system == {
        "role": "system",
        "content": reading._TASK + f"本次必须排完全部 {count} 篇，哪怕无关也要保留，排在后面。"
        f"输出前检查数组长度恰好是 {count}，没有遗漏或重复。",
    }
    assert len(json.loads(user["content"])["titles"]) == count
    partial = ["L2"] if count == 2 else ["L4", "L5", "L6"]
    reply = envelope(json.dumps({"order": partial}))
    monkeypatch.setattr(_transport, "send", lambda *_args, **_kwargs: reply)
    with pytest.raises(RuntimeError, match="已丢弃回复"):
        reading.order(view, "cp2k-pbe", titles)


def test_unknown_plan_uses_fixed_generic_scope(settings, monkeypatch):
    monkeypatch.setattr(_transport, "send", lambda *_a, **_kw: pytest.fail("no outgoing requests"))
    view = reading.preview("user content must never become a topic", TITLES)
    assert "user content" not in str(view)
    assert json.loads(view["messages"][1]["content"])["topic"] == "物理化学研究方法与应用"
    with pytest.raises(ValueError):
        reading.order(view, "other", TITLES, api_key="MoS")
    settings["MOLWEAVE_AI_API_KEY"] = "MoS"
    with pytest.raises(ValueError):
        reading.preview("other", TITLES)
    settings.clear()
    view = reading.preview("other", TITLES)
    assert not view["local"] and any("离开本机" in w for w in view["warnings"])
    with pytest.raises(ValueError):
        reading.order(view, "other", TITLES)


@pytest.mark.parametrize(
    "titles",
    [
        [],
        ["One"],
        ["A"] * 7,
        ["ABC", "ABC"],
        ["é", "e\u0301"],
        ["课题", "xy\nzzz"],
        ["A", "密度\x00"],
        ["A", "\u2066abc"],
        ["A", "http s : / /test.invalid"],
        ["A", "10.5555/abc"],
        ["A", "１０．５５５５／abc"],
        ["A", "<svg>"],
        ["A", "a" * 401],
        ["A", "test@local.invalid"],
        ["A", "/Users/example"],
        ["A", "API_KEY"],
        ["A", "题名 Bearer"],
        ["A", "Title `code`"],
        ["A", None],
    ],
)
def test_title_fails_closed_at_body_boundary(titles):
    with pytest.raises(ValueError):
        reading.preview("dummy", titles)


@pytest.mark.parametrize(
    "raw",
    [
        b"",
        b"\xff",
        b"[]",
        b"{}",
        b'{"choices":[{"message":{"content":"{}"}}],"choices":[]}',
        envelope(finish="length"),
        envelope(finish="tool_calls"),
        envelope(role="tool"),
        envelope(refusal="not now"),
        envelope(tool_calls=[{"name": "test"}]),
        envelope(function_call={"name": "open"}),
        envelope('{"order":["L2","L1"],"explanation":"不要显示"}'),
        envelope('{"order":["L2","L1"],"order":["L1","L2"]}'),
        envelope('{"order":["L2","L1"],"a":NaN}'),
        envelope("```json\n" + OK + "\n```"),
        envelope(OK + " text"),
        envelope(OK + " " * 500),
        envelope('{"order":["L1","L1"]}'),
        envelope('{"order":["L1","L3"]}'),
        envelope('{"order":["L1","L2","L3"]}'),
        envelope('{"order":["L1"]}'),
        envelope('{"order":["l1","L2"]}'),
        envelope('{"order":["L１","L2"]}'),
        envelope('{"order":[1,2]}'),
        envelope('{"order":["L1",{}]}'),
        envelope('{"order":null}'),
        envelope('{"order":"L1 L2"}'),
        envelope("[1,2]"),
        envelope({"order": ["L1", "L2"]}),
        envelope("[" * 1000),
        envelope(OK, reasoning_content=FAKE),
        b" " * 131073,
        json.dumps({"choices": json.loads(envelope())["choices"] * 2}).encode(),
    ],
)
def test_no_prose_secret_tool_call_or_partial_result(raw):
    with pytest.raises(RuntimeError) as caught:
        reading._permutation(raw, 2, (FAKE, ""))
    assert FAKE not in str(caught.value) and "L1" not in str(caught.value)


def test_every_valid_size_and_order():
    for count in range(2, 7):
        for items in permutations(f"L{i}" for i in range(1, count + 1)):
            answer = {"order": list(items)}
            assert reading._permutation(envelope(json.dumps(answer)), count, ("",)) == answer


def test_label_identity_preserves_chemical_spelling_with_fixed_topic():
    titles = ["CO adsorption on surfaces", "Co adsorption on surfaces"]
    proposed = reading.preview("vibration-unpublished-case", titles)
    data = json.loads(proposed["messages"][1]["content"])
    assert data["topic"] == "振动光谱"
    assert "unpublished" not in str(proposed)
    assert [item["title"] for item in data["titles"]] == titles
