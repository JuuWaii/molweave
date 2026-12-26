"""No external services. Drive real lookup, merge, local screening and ticket boundaries."""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest
from fastapi.testclient import TestClient

from molweave import reading
from molweave.assistant import _transport
from molweave.consent import Previews
from molweave.literature import doi
from molweave.server import create_app
from tests.core.test_library import PLAN, Books
from tests.core.test_reference_trace import disk

SCREEN = "/reading"
PREVIEW = SCREEN + "/preview"
ORDER = SCREEN + "/order"
CANCEL = SCREEN + "/cancel"
PRIVATE = "SYNTHETIC-PRIVATE-ANNOTATION"
TEST_VALUE = "SYNTHETIC-CREDENTIAL-NOT-A-KEY"
TITLES = (
    "MoS₂ 单层的氢键与吸附",
    "Hydrogen bonding in neutral clusters",
    "Co sites in a model solid",
    "Intermolecular interactions in small clusters",
    "Molecular dynamics of ether mixtures",
    "晶体硅的电子结构",
)
DOIS = [f"10.5555/mw-triage-{i}" for i in range(len(TITLES))]


def seed(book):
    form = {"dois": DOIS, "source": "crossref"}
    ticket = book.post("/literature/doi/preview", form)
    project = book.post("/literature/doi", dict(form, consent=True, preview_id=ticket["preview_id"]))
    refs = {ref["doi"]: ref for ref in project["literature"]}
    return [refs[code] for code in DOIS]


def reply(order):
    content = json.dumps({"order": order})
    return json.dumps({"choices": [{"message": {"content": content}}]}).encode()


@pytest.fixture
def demo(service, monkeypatch):
    def crossref(identifier, _deadline):
        index = DOIS.index(identifier)
        return {
            "status": "ok",
            "message": {
                "DOI": identifier,
                "type": "journal-article",
                "title": [TITLES[index]],
                "author": [{"given": "Test", "family": PRIVATE}] if index else [{}],
                "published-print": {"date-parts": [[2025, 2]]},
                "container-title": ["Test Journal " + PRIVATE],
                "volume": "12",
                "page": "123-125",
            },
        }

    def send(target, payload, key, timeout):
        body = json.loads(payload)
        inputs = json.loads(body["messages"][1]["content"])
        book.calls.append((target, body, key, timeout))
        return reply([item["label"] for item in reversed(inputs["titles"])])

    monkeypatch.setattr(doi, "_request_doi", crossref)
    monkeypatch.setattr(_transport, "send", send)
    book = Books(service, PRIVATE)
    book.refs = seed(book)
    book.calls = []
    return book


def pick(book, count=2, view=None):
    screen = view or book.post(SCREEN)
    return {
        "snapshot_id": screen["snapshot_id"],
        "reference_ids": [r["id"] for r in book.refs[:count]],
    }


def consent(book, form=None):
    form = form or pick(book)
    preview = book.post(PREVIEW, form)
    return dict(form, consent=True, preview_id=preview["preview_id"], api_key=TEST_VALUE)


def test_local_title_screen_and_ai_are_orthogonal_to_selection_and_export(demo, tmp_path, monkeypatch):
    selected = [demo.refs[1]["id"]]
    demo.post("/bibliography", {"ids": selected})
    strict = next(r["id"] for r in demo.before["literature"] if r["eligible"]["jcr"])
    demo.post("/references", {"ids": [strict]})
    project = demo.project()
    original = disk(tmp_path)
    monkeypatch.setattr(doi, "_request_doi", lambda *_: pytest.fail("unexpected lookup"))
    baseline = demo.post(SCREEN)
    assert baseline["terms"] == baseline["suggestions"] and baseline["terms"]
    view = demo.post(SCREEN, {"terms": ["MoS2", "氢键", "Co", PRIVATE]})
    assert view["snapshot_id"] != baseline["snapshot_id"]
    by_id = {r["reference_id"]: r for r in view["rows"]}
    assert list(by_id) == [r["id"] for r in project["literature"]]
    rows = [by_id[ref["id"]] for ref in demo.refs]
    assert rows[0]["hits"] == ["MoS2", "氢键"]
    assert rows[1]["status"] == "missed" and rows[2]["status"] == "review"
    assert not demo.refs[0]["bibliography_exportable"]
    assert all(r["ai_eligible"] and r["source"] == "crossref" for r in rows), rows
    assert not by_id[strict]["ai_eligible"]
    form = pick(demo, 6, view)
    preview = demo.post(PREVIEW, form)
    assert not demo.calls and preview["provider"] == "deepseek"
    assert [item["reference_id"] for item in preview["items"]] == form["reference_ids"]
    assert [item["title"] for item in preview["items"]] == list(TITLES)
    request = dict(form, consent=True, preview_id=preview["preview_id"], api_key=TEST_VALUE)
    assert demo.post(ORDER, request) == {"order": ["L6", "L5", "L4", "L3", "L2", "L1"]}
    demo.post(ORDER, request, 409)
    (call,) = demo.calls
    target, sent, key, timeout = call
    assert key == TEST_VALUE and timeout == 45
    assert target.endpoint == preview["endpoint"]
    assert sent == {"model": preview["model"], "messages": preview["messages"], **preview["options"]}
    public = json.loads(sent["messages"][1]["content"])
    assert set(public) == {"topic", "titles"}
    assert public["titles"] == [{"label": f"L{i}", "title": t} for i, t in enumerate(TITLES, 1)]
    for hidden in [
        *DOIS,
        *form["reference_ids"],
        PRIVATE,
        TEST_VALUE,
        "Test Journal",
        PLAN,
        demo.id,
        project["direction"],
        project["systems"][0]["name"],
        project["systems"][0]["text"],
        preview["preview_id"],
        view["snapshot_id"],
        "crossref",
    ]:
        assert hidden and hidden not in str(sent)
    assert demo.project() == project and disk(tmp_path) == original
    assert project["selected_bibliography_ids"] == selected and project["selected_literature_ids"] == [
        strict
    ]
    archive = demo.archive()
    for data in archive.values():
        assert TEST_VALUE.encode() not in data
        assert preview["preview_id"].encode() not in data
        assert view["snapshot_id"].encode() not in data
        assert sent["messages"][0]["content"].encode() not in data


def test_title_source_and_identity_checks_on_every_step(demo, tmp_path):
    form = pick(demo)
    for ids in (
        [],
        form["reference_ids"][:1],
        [*form["reference_ids"]] * 4,
        ["ref-" + "a" * 20] * 2,
        [form["reference_ids"][0]] * 2,
    ):
        demo.post(PREVIEW, dict(form, reference_ids=ids), 422)
    demo.post(
        PREVIEW, dict(form, reference_ids=[demo.before["literature"][0]["id"], demo.refs[0]["id"]]), 422
    )
    request = consent(demo, form)
    path = tmp_path / demo.id / "project.json"
    data = json.loads(path.read_bytes())
    ref = next(row for row in data["literature"] if row["id"] == demo.refs[0]["id"])
    ref["source_records"][0]["title"] = "Changed only in stored source"
    path.write_text(json.dumps(data))
    demo.post(ORDER, request, 409)
    demo.post(PREVIEW, form, 409)
    result = demo.post(SCREEN)
    row = next(r for r in result["rows"] if r["reference_id"] == ref["id"])
    assert not row["ai_eligible"] and row["ai_reason"]
    demo.post(PREVIEW, pick(demo, view=result), 422)
    assert not demo.calls


def test_credential_rejection_and_ticket_isolation(demo, service, monkeypatch):
    other = Books(service)
    other.refs = seed(other)
    req = consent(demo)
    other.post(ORDER, req, 409)
    demo.post(ORDER, dict(req, consent=False), 403)
    demo.post(ORDER, req, 409)
    for change, expected in (
        ({"snapshot_id": "a" * 64}, 409),
        ({"plan_id": "another-method"}, 409),
        ({"api_key": None}, 422),
        ({"api_key": "TEST ONLY"}, 422),
        ({"reference_ids": req["reference_ids"][::-1]}, 409),
        ({"reference_ids": [ref["id"] for ref in demo.refs[2:4]]}, 409),
    ):
        value = consent(demo)
        result = demo.post(ORDER, dict(value, **change), expected)
        assert TEST_VALUE not in str(result)
        demo.post(ORDER, value, 409)
    value = consent(demo)
    monkeypatch.setenv("MOLWEAVE_AI_BASE_URL", "http://127.0.0.1:9868/v1")
    monkeypatch.setenv("MOLWEAVE_AI_MODEL", "test-model")
    demo.post(ORDER, value, 409)
    assert not demo.calls
    # Local service can be used without a credential. The previous key was not retained.
    local = consent(demo)
    del local["api_key"]
    assert demo.post(ORDER, local) == {"order": ["L2", "L1"]}
    assert len(demo.calls) == 1 and demo.calls[0][2] == ""


def test_cancellation_refresh_and_expiry_do_not_reuse_authority(demo, monkeypatch):
    form = pick(demo)
    first = consent(demo, form)
    next_one = consent(demo, form)
    demo.post(ORDER, first, 409)
    demo.post(CANCEL, {"preview_id": next_one["preview_id"]})
    demo.post(ORDER, next_one, 409)
    third = consent(demo, form)
    demo.post(SCREEN, {"terms": ["氢键"]})
    demo.post(ORDER, third, 409)
    demo.post(PREVIEW, form, 409)
    monkeypatch.setattr(Previews, "TTL", 0)
    expired = consent(demo)
    demo.post(ORDER, expired, 409)
    assert not demo.calls


@pytest.mark.parametrize("change", ["cancel", "screen", "preview", "project", "duplicate"])
def test_late_reply_cannot_replace_another_reading(demo, monkeypatch, change):
    entered, release = Event(), Event()
    calls = []

    def delayed(*_args, **_kwargs):
        calls.append(1)
        entered.set()
        assert release.wait(8)
        return reply(["L2", "L1"])

    monkeypatch.setattr(_transport, "send", delayed)
    form = pick(demo)
    request = consent(demo, form)
    with ThreadPoolExecutor(max_workers=1) as pool:
        waiting = pool.submit(demo.post, ORDER, request, 200 if change == "duplicate" else 409)
        try:
            assert entered.wait(8)
            if change == "cancel":
                demo.post(CANCEL, {"preview_id": request["preview_id"]})
            elif change == "screen":
                demo.post(SCREEN)
            elif change == "preview":
                demo.post(PREVIEW, form)
            elif change == "project":
                demo.post("/bibliography", {"ids": [demo.refs[1]["id"]]})
            else:
                demo.post(ORDER, request, 409)
        finally:
            release.set()
        result = waiting.result(timeout=8)
        assert ("order" in result) == (change == "duplicate")
    assert calls == [1]


def test_restart_and_other_panels_cannot_reuse_a_screen(demo, tmp_path):
    request = consent(demo)
    preview = demo.post("/assistant/preview", {"include_system": False})
    demo.post(ORDER, dict(request, preview_id=preview["preview_id"]), 409)
    demo.post(CANCEL, {"preview_id": preview["preview_id"]})
    # A cancellation outside this panel must not invalidate a separate flow.
    assert demo.post(ORDER, request)["order"] == ["L2", "L1"]
    current = consent(demo)
    before = disk(tmp_path)
    with TestClient(
        create_app(tmp_path), base_url="http://127.0.0.1:8765", client=("127.0.0.1", 4558)
    ) as other:
        other.headers["X-MolWeave-Token"] = other.get("/api/bootstrap").json()["token"]
        failed = other.post(demo.path + ORDER, json=dict(current, plan_id=PLAN))
        assert failed.status_code == 409 and TEST_VALUE not in failed.text
        assert other.post(demo.path + SCREEN, json={"plan_id": PLAN}).status_code == 200
    assert disk(tmp_path) == before and len(demo.calls) == 1


def test_hand_edited_copy_never_becomes_public_again(demo):
    raw = demo.refs[1]
    form = {
        "reference_id": raw["id"],
        "fields": {
            "doi": raw["doi"],
            "title": "离线人工调整的氢键题名",
            "journal": "教学期刊",
            "date": "2025",
            "authors": ["示例甲"],
        },
        "basis": "仅供本机核对的备注",
    }
    updated = demo.save(form)
    copy = updated["curated"][0]
    view = demo.post(SCREEN, {"terms": ["氢键"]})
    ids = {r["reference_id"]: r for r in view["rows"]}
    assert raw["id"] not in ids
    assert ids[copy["id"]]["hits"] == ["氢键"] and not ids[copy["id"]]["ai_eligible"]
    assert form["basis"] not in str(view)
    for code in (raw["id"], copy["id"]):
        demo.post(PREVIEW, dict(pick(demo, view=view), reference_ids=[code, demo.refs[0]["id"]]), 422)
    assert not demo.calls


def test_no_reflection_on_invalid_envelopes_or_service_errors(demo, monkeypatch):
    for endpoint in reading.ACTIONS:
        path = demo.path + endpoint
        for headers, extra in [
            ({"Authorization": "Bearer " + TEST_VALUE}, ""),
            ({"x-api-key": TEST_VALUE}, ""),
            ({}, "?x=" + TEST_VALUE),
        ]:
            response = demo.client.post(path + extra, json={"plan_id": PLAN}, headers=headers)
            assert response.status_code == 422 and TEST_VALUE not in response.text
        for payload in (
            json.dumps({TEST_VALUE: TEST_VALUE}),
            '{"plan_id":"' + PLAN + '","plan_id":"' + PLAN + '"}',
            '{"plan_id":"' + PLAN + '","terms":["\\ud800"]}',
            '{"api_key":"' + TEST_VALUE + '",',
            '{"terms":NaN}',
            "[]" * 3,
            "[" * 1800,
        ):
            result = demo.client.post(
                path, content=payload, headers={"Content-Type": "application/json"}
            )
            assert result.status_code == 422 and TEST_VALUE not in result.text
        too_big = demo.client.post(path, json={"x": "Z" * reading.MAX_BYTES})
        assert too_big.status_code == 413
    for bad in ([" "], ["term"] * 9, ["x" * 65], [1], ["a\nb"], None):
        demo.post(SCREEN, {"terms": bad}, 422)
    for change in (
        {"api_key": TEST_VALUE},
        {"titles": list(TITLES)},
        {"endpoint": "https://invalid.invalid"},
    ):
        assert TEST_VALUE not in str(demo.post(PREVIEW, dict(pick(demo), **change), 422))
    request = consent(demo)
    for extra in ({"consent": 1}, {"terms": ["Mo"]}, {"api_key": 1}, {"body": TEST_VALUE}):
        assert TEST_VALUE not in str(demo.post(ORDER, dict(request, **extra), 422))
    assert not demo.calls

    def faulty(*args, **kwargs):
        raise RuntimeError("AI 服务超时。" + TEST_VALUE)

    monkeypatch.setattr(_transport, "send", faulty)
    assert TEST_VALUE not in str(demo.post(ORDER, consent(demo), 503))


def test_ai_response_only_allows_an_exact_permutation_and_never_retries(demo, monkeypatch):
    attempted = []

    def faulty(*args, **kwargs):
        attempted.append(1)
        return reply(["L1", "L1"])

    monkeypatch.setattr(_transport, "send", faulty)
    form = pick(demo)
    request = consent(demo, form)
    before = demo.project()
    failed = demo.post(ORDER, request, 503)
    assert not any(s in str(failed) for s in ("L1", TEST_VALUE, *TITLES))
    demo.post(ORDER, request, 409)
    assert attempted == [1] and demo.project() == before
    assert demo.post(PREVIEW, form)["preview_id"] != request["preview_id"]


def test_plan_change_closes_selection_without_affecting_old_reading_data(demo):
    req = consent(demo)
    wrong_plan = next(plan["id"] for plan in demo.before["plans"] if plan["id"] != PLAN)
    demo.post(SCREEN, {"plan_id": wrong_plan}, 409)
    demo.post(ORDER, dict(req, plan_id=wrong_plan), 409)
    replacement = demo.post("/select/preview", {"plan_id": wrong_plan})
    demo.post(
        "/select", {"plan_id": wrong_plan, "confirmed": True, "preview_id": replacement["preview_id"]}
    )
    demo.post(ORDER, req, 409)
    assert not demo.calls


def test_only_spaces_can_differ_from_stored_title(demo, tmp_path):
    path = tmp_path / demo.id / "project.json"
    data = json.loads(path.read_bytes())
    row = next(r for r in data["literature"] if r["id"] == demo.refs[0]["id"])
    row["title"] = "  " + TITLES[0].replace(" ", "    ") + " "
    path.write_text(json.dumps(data))
    proposed = demo.post(PREVIEW, pick(demo))
    assert proposed["items"][0]["title"] == TITLES[0]
    assert json.loads(proposed["messages"][1]["content"])["titles"][0]["title"] == TITLES[0]
    row["title"] = TITLES[0].replace("₂", "2")
    path.write_text(json.dumps(data))
    failed = demo.post(SCREEN)
    assert not next(r for r in failed["rows"] if r["reference_id"] == row["id"])["ai_eligible"]
    demo.post(PREVIEW, pick(demo, view=failed), 422)
    assert not demo.calls
