"""Read-only checks via the loopback API. No external calls or real deposits."""

import io
import json
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from threading import Event
from zipfile import ZipFile

import pytest

from molweave import reference_updates
from molweave.consent import Previews
from molweave.literature import doi, online, updates
from tests.core.test_library import CITATION, FORM, PLAN, Books
from tests.core.test_search_returns import article, compare, europe, search
from tests.literature.test_doi_lookup import work
from tests.literature.test_updates import CHANGE, OTHER, PAPER, association

ROOT = "/reference-updates/"
PREVIEW, SELECT, CHECK, DOWNLOAD, REVOKE = (
    ROOT + n for n in ("preview", "selected", "check", "download", "revoke")
)
SECRET = "local-secret-must-not-be-sent"


@pytest.fixture
def desk(service, monkeypatch):
    monkeypatch.setattr(online, "HTTPSConnection", lambda *a, **kw: pytest.fail("external access"))
    monkeypatch.setattr(online, "_wait_until", lambda *_: None)
    return Books(service, SECRET)


def scope(d):
    return {"plan_id": PLAN, "updated_at": d.project()["updated_at"]}


def request(d, *args):
    body = {**scope(d), "dois": list(args)}
    preview = d.post(PREVIEW, body)
    assert preview["expires_in"] == 600
    return dict(body, preview_id=preview["preview_id"], consent=True)


def revoke(d, key):
    return d.client.post(d.path + REVOKE, json={"preview_id": key})


def download(d, reply, **extra):
    return d.client.post(
        d.path + DOWNLOAD,
        json={**scope(d), "result_id": reply["result_id"], "confirmed": True, **extra},
    )


def test_saved_and_manual_normalized_readonly_single_download(desk, monkeypatch, tmp_path):
    d = desk
    seen = []

    def read(host, target, deadline):
        assert host == "api.crossref.org" and deadline > 0
        seen.append(target)
        if target.endswith(PAPER):
            return work(
                PAPER, **{"updated-by": [association(), association(source="retraction-watch")]}
            )
        return work(OTHER, **{"update-to": [association("correction", PAPER)]})

    monkeypatch.setattr(online, "_read_json", read)
    assert d.post(SELECT, scope(d)) == {"total": 0, "duplicates": 0, "dois": [], "missing": []}
    d.save(FORM)
    created = d.save({**FORM, "fields": dict(CITATION, title="原始题录乙", doi=PAPER)})
    d.post("/bibliography", {"ids": [r["id"] for r in created["curated"]]})
    project = d.project()
    path = tmp_path / d.id / "project.json"
    before = path.read_bytes()
    assert d.post(SELECT, scope(d)) == {"total": 2, "duplicates": 0, "dois": [PAPER], "missing": [1]}
    body = {**scope(d), "dois": ["https://doi.org/" + PAPER.upper(), PAPER, "doi:" + OTHER]}
    view = d.post(PREVIEW, body)
    assert not seen and view["dois"] == [PAPER, OTHER]
    assert [q["url"] for q in view["queries"]] == [
        "https://api.crossref.org/works/" + k for k in [PAPER, OTHER]
    ]
    call = dict(body, consent=True, preview_id=view["preview_id"])
    reply = d.post(CHECK, call)
    d.post(CHECK, call, 409)
    assert seen == ["/works/" + PAPER, "/works/" + OTHER]
    rows = reply["result"]["rows"]
    assert [r["status"] for r in rows] == ["retraction", "notice"]
    assert rows[0]["events"][0]["doi"] == CHANGE and len(rows[0]["events"][0]["evidence"]) == 2
    assert rows[1]["events"][0]["direction"] == "update-to"
    response = download(d, reply)
    assert response.status_code == 200
    assert response.headers["x-molweave-zip-sha256"] == sha256(response.content).hexdigest()
    with ZipFile(io.BytesIO(response.content)) as z:
        assert not z.testzip()
        for line in z.read("SHA256SUMS").decode().splitlines():
            digest, name = line.split("  ")
            assert sha256(z.read(name)).hexdigest() == digest
        assert json.loads(z.read("manifest.json"))["kind"] == "reference-updates"
        result = json.loads(z.read("updates.json"))
        html = z.read("report.html").decode()
        assert result["rows"] == rows and "撤稿" in html and "retraction-watch" in html
        assert CHANGE in html and "更正" in html and "default-src 'none'" in html
        for field in [SECRET, d.id, CITATION["title"], "private", "example.invalid", "<script"]:
            assert field not in html + str(result) + str(reply) + str(view)
        for ticket in [reply["result_id"], call["preview_id"]]:
            assert ticket.encode() not in b"".join(z.read(name) for name in z.namelist())
    assert download(d, reply).status_code == 409
    assert len(seen) == 2 and d.project() == project and path.read_bytes() == before


def test_errors_partial_and_no_auto_follow_or_retries(desk, monkeypatch):
    d = desk
    identifiers = [PAPER, CHANGE, OTHER, *[f"10.5555/m-{i}" for i in range(5)]]
    errors = [
        online._NotFound(),
        TimeoutError(),
        work(PAPER),
        {"status": "error", "message": SECRET},
        work(identifiers[4]),
        online._RateLimited("31"),
    ]
    calls = []

    def send(key, _deadline):
        row = errors[len(calls)]
        calls.append(key)
        if isinstance(row, Exception):
            raise row
        return row

    monkeypatch.setattr(doi, "_request_doi", send)
    reply = d.post(CHECK, request(d, *identifiers))
    rows = reply["result"]["rows"]
    assert [r["status"] for r in rows] == [
        "missing",
        "unavailable",
        "mismatch",
        "unavailable",
        "none",
        "unavailable",
        "unavailable",
        "unavailable",
    ]
    assert calls == identifiers[:6] and SECRET not in str(reply)
    assert (
        "超时" in str(rows[1]["notes"])
        and "约 1 分钟" in str(rows[5]["notes"])
        and "UTC" in str(rows[5]["notes"])
    )
    assert all("未发送" in str(row["notes"]) and not row["checked_at"] for row in rows[6:])
    assert all(row["checked_at"] for row in rows[:6])


def test_bad_input_headers_scope_and_consent(desk, service, monkeypatch):
    d = desk
    monkeypatch.setattr(doi, "_request_doi", lambda *_: pytest.fail("no permission"))
    p = scope(d)
    for fields in (
        {"dois": []},
        {"dois": [PAPER] * 9},
        {"dois": ["/tmp/" + SECRET]},
        {"dois": [PAPER], "api_key": SECRET},
        {"dois": [PAPER], "source": "openalex"},
    ):
        assert SECRET not in str(d.post(PREVIEW, {**p, **fields}, 422))
    for headers, status in [
        ({"Origin": "https://example.invalid"}, 403),
        ({"X-MolWeave-Token": "invalid"}, 403),
        ({"authorization": SECRET}, 422),
        ({"X-MolWeave-Path": SECRET}, 422),
    ]:
        response = d.client.post(d.path + PREVIEW, json={**p, "dois": [PAPER]}, headers=headers)
        assert response.status_code == status and SECRET not in response.text
    assert d.client.post(d.path + PREVIEW, json={"name": "x" * 8192}).status_code == 413
    d.post(PREVIEW, {**p, "updated_at": "stale", "dois": [PAPER]}, 409)
    for edit, code in [
        ({"consent": False}, 403),
        ({"consent": "true"}, 422),
        ({"dois": [OTHER]}, 409),
        ({"payload": SECRET}, 422),
    ]:
        call = request(d, PAPER)
        d.post(CHECK, {**call, **edit}, code)
        d.post(CHECK, call, 409)
    call = request(d, PAPER)
    other = Books(service)
    other.post(CHECK, {**call, **scope(other)}, 409)
    assert revoke(other, call["preview_id"]).status_code == 409
    assert revoke(d, call["preview_id"]).status_code == 200
    d.post(CHECK, call, 409)
    call = request(d, PAPER)
    d.save(FORM)
    d.post(CHECK, call, 409)


def test_expiry_consent_revoke_download_isolation_and_revision(desk, monkeypatch):
    d = desk
    calls = []

    def send(key, _deadline):
        calls.append(key)
        return work(key)

    monkeypatch.setattr(doi, "_request_doi", send)
    with monkeypatch.context() as m:
        m.setattr(Previews, "TTL", -1)
        body = dict(scope(d), dois=[PAPER])
        key = d.post(PREVIEW, body)["preview_id"]
        d.post(CHECK, dict(body, preview_id=key, consent=True), 409)
    assert calls == []
    call = request(d, PAPER)
    reply = d.post(CHECK, call)
    separate = d.post(CHECK, request(d, OTHER))
    assert revoke(d, call["preview_id"]).status_code == 200
    assert download(d, reply).status_code == 409
    assert download(d, separate, confirmed=False).status_code == 403
    assert download(d, separate).status_code == 409
    expired = d.post(CHECK, request(d, PAPER))
    with monkeypatch.context() as m:
        m.setattr(reference_updates, "monotonic", lambda: float("inf"))
        assert download(d, expired).status_code == 409
    changed = d.post(CHECK, request(d, OTHER))
    d.save(FORM)
    assert download(d, changed).status_code == 409
    assert calls == [PAPER, OTHER, PAPER, OTHER]


@pytest.mark.parametrize("waiting_for_slot", [True, False])
def test_cancel_pending_never_dispatch_remaining_or_issue_download(desk, monkeypatch, waiting_for_slot):
    d = desk
    entered, resume = Event(), Event()
    seen = []

    def wait(*_):
        entered.set()
        assert resume.wait(6)

    def read(host, target, deadline):
        seen.append(target)
        if not waiting_for_slot:
            wait()
        return work(PAPER)

    if waiting_for_slot:
        monkeypatch.setattr(online, "_wait_until", wait)
    monkeypatch.setattr(online, "_read_json", read)
    call = request(d, PAPER, OTHER)
    with ThreadPoolExecutor(max_workers=1) as pool:
        pending = pool.submit(d.client.post, d.path + CHECK, json=call)
        try:
            assert entered.wait(5)
            assert revoke(d, call["preview_id"]).status_code == 200
        finally:
            resume.set()
        result = pending.result(timeout=5)
    assert result.status_code == 409 and "result_id" not in result.text
    assert seen == ([] if waiting_for_slot else ["/works/" + PAPER])
    d.post(CHECK, call, 409)


@pytest.mark.parametrize("reverse", [True, False])
def test_notice_blocks_against_clean_same_doi_without_hiding_other_positions(
    service, monkeypatch, reverse
):
    from tests.core.test_discovery import Desk

    d = Desk(service)
    monkeypatch.setattr(online, "_wait_until", lambda *_: None)
    monkeypatch.setattr(
        online,
        "_request",
        lambda q: [
            article(PAPER),
            {**article(PAPER), "updated-by": [association()]},
            {**article(OTHER), "updated-by": [association("correction")]},
        ],
    )
    monkeypatch.setattr(online, "_request_europe_pmc", lambda q: [europe(PAPER), europe(OTHER)])
    sources = ["crossref", "europe_pmc"]
    p = search(d, sources=sources[::-1] if reverse else sources)
    assert not any(r["doi"] == PAPER for r in p["literature"])
    matching = next(r for r in p["literature"] if r["doi"] == OTHER)
    assert matching["update_note"] == updates.NOTE and not matching["metadata_verified"]
    (row,) = compare(d, p, 0)["rows"]
    assert row["doi"] == OTHER
    assert sorted((a["source"], a["position"]) for a in row["a"]) == [
        ("crossref", 3),
        ("europe_pmc", 2),
    ]
    assert "撤稿" in str(p["search_history"]) and "_updates" not in str(p["search_history"])


def test_crossref_retraction_prevents_cross_source_adoption_and_preserves_old_selection(
    desk, monkeypatch
):
    d = desk
    monkeypatch.setattr(doi, "_request_doi", lambda key, _deadline: work(key))
    data = {"dois": [PAPER], "source": "crossref"}
    project = d.post(
        "/literature/doi",
        dict(data, preview_id=d.post("/literature/doi/preview", data)["preview_id"], consent=True),
    )
    row = next(r for r in project["literature"] if r["doi"] == PAPER)
    d.post("/bibliography", {"ids": [row["id"]]})
    before = d.project()
    monkeypatch.setattr(
        doi, "_request_doi", lambda key, _deadline: work(key, **{"updated-by": [association()]})
    )

    def secondary(key, _deadline):
        return {
            "title": "Rotor lattice",
            "type": "article",
            "doi": key,
            "publication_year": 2025,
            "publication_date": "2025-07-01",
            "primary_location": {"source": {"display_name": "Model Journal", "type": "journal"}},
            "authorships": [{"raw_author_name": "合成甲"}],
        }

    monkeypatch.setattr(doi, "_request_openalex_doi", secondary)
    selection = {"reference_id": row["id"]}
    v = d.post("/curation/compare/preview", selection)
    reply = d.post("/curation/compare", dict(selection, preview_id=v["preview_id"], consent=True))
    assert "撤稿" in str(reply["warnings"]) and all(r["record"] is None for r in reply["options"])
    assert d.project() == before
    result = d.post(CHECK, request(d, PAPER))
    assert result["result"]["rows"][0]["status"] == "retraction" and d.project() == before
    assert d.post(SELECT, scope(d))["dois"] == [PAPER]


def test_queue_timeout_is_not_a_provider_error_or_a_sent_query(desk, monkeypatch):
    def wait(*_):
        raise TimeoutError

    monkeypatch.setattr(online, "_wait_until", wait)
    reply = desk.post(CHECK, request(desk, PAPER, OTHER))
    assert len(reply["result"]["rows"]) == 2
    for row in reply["result"]["rows"]:
        assert not row["checked_at"] and "队列" in str(row["notes"]) and row["status"] == "unavailable"


def test_only_an_incoming_link_identifies_a_notice_on_another_source(service, monkeypatch):
    from tests.core.test_discovery import Desk

    d = Desk(service)
    monkeypatch.setattr(online, "_wait_until", lambda *_: None)
    monkeypatch.setattr(
        online, "_request", lambda q: [{**article(PAPER), "updated-by": [association("correction")]}]
    )
    monkeypatch.setattr(online, "_request_europe_pmc", lambda q: [europe(CHANGE), europe(OTHER)])
    p = search(d, sources=["europe_pmc", "crossref"])
    assert {r["doi"] for r in compare(d, p, 0)["rows"]} == {PAPER, OTHER}
    a, b = p["search_history"][0]["providers"]
    assert a["count"] == b["count"] == 1 and "通知" in a["message"]
    assert updates.NOTE == next(r["update_note"] for r in p["literature"] if r["doi"] == PAPER)
    assert all("update_note" not in r for r in p["literature"] if r["doi"] == OTHER)


def test_more_than_eight_selected_and_manually_filled_no_silent_truncation(desk):
    d = desk
    ids = [f"10.5555/rotor-{i}" for i in range(9)]
    for i, code in enumerate(ids):
        p = d.save({**FORM, "fields": dict(CITATION, title=f"已存题录 {i}", doi=code)})
    d.post("/bibliography", {"ids": [r["id"] for r in p["curated"]][::-1]})
    saved = d.post(SELECT, scope(d))
    assert saved["total"] == 9 and saved["dois"] == ids[::-1] and not saved["missing"]
    d.post(PREVIEW, dict(scope(d), dois=saved["dois"]), 422)


def test_concurrent_replay_can_only_dispatch_once(desk, monkeypatch):
    d = desk
    started, finish = Event(), Event()
    calls = []

    def send(key, _deadline):
        calls.append(key)
        started.set()
        assert finish.wait(8)
        return work(key)

    monkeypatch.setattr(doi, "_request_doi", send)
    body = request(d, PAPER)
    with ThreadPoolExecutor(max_workers=1) as pool:
        first = pool.submit(d.client.post, d.path + CHECK, json=body)
        try:
            assert started.wait(6)
            d.post(CHECK, body, 409)
        finally:
            finish.set()
        # Presenting the ticket again invalidates the late response, never starts a second batch.
        assert first.result(timeout=6).status_code == 409
    assert calls == [PAPER]


@pytest.mark.parametrize(
    ("reverse", "status"),
    [
        ({"update-to": [association("retraction", PAPER)]}, ["retraction", "notice"]),
        ({"update-to": [association("correction", PAPER)]}, ["conflict", "conflict"]),
        ({"updated-by": [association("retraction", PAPER)]}, ["conflict", "conflict"]),
        ({}, ["retraction", "unknown"]),
    ],
)
def test_only_compare_directions_explicitly_in_batch(desk, monkeypatch, reverse, status):
    calls = []

    def read(key, _deadline):
        calls.append(key)
        return work(key, **({"updated-by": [association()]} if key == PAPER else reverse))

    monkeypatch.setattr(doi, "_request_doi", read)
    rows = desk.post(CHECK, request(desk, CHANGE, PAPER))["result"]["rows"]
    assert [row["status"] for row in rows] == status[::-1]
    assert calls == [CHANGE, PAPER]
    if not reverse:
        assert not rows[0]["events"] and "第 2 项" in str(rows[0]["notes"])


def test_single_journal_does_not_accept_clean_alternate_for_blocked_doi(service, monkeypatch):
    from tests.core.test_discovery import Desk
    from tests.core.test_journal_search import CODE

    d = Desk(service)
    sent = []

    def page(params):
        sent.append(params)
        return [
            {**article(PAPER), "ISSN": [CODE], "updated-by": [association("expression-of-concern")]},
            {**article(OTHER), "ISSN": [CODE]},
        ]

    monkeypatch.setattr(online, "_request", page)
    p = search(d, terms=["PBE0"], journal_issn=CODE)
    assert "issn:" + CODE in sent[0]["filter"] and sent[0]["select"].endswith("update-to,updated-by")
    (provider,) = p["search_history"][0]["providers"]
    assert provider["count"] == 1 and provider["journal_issn"] == CODE and "关切" in provider["message"]
    (result,) = compare(d, p, 0)["rows"]
    assert result["doi"] == OTHER and result["a"][0]["position"] == 2


def test_reference_trace_warns_without_following_notice(desk, monkeypatch):
    from tests.core import test_reference_trace as trace

    calls = []

    def read(key, _deadline):
        calls.append(key)
        record = trace.record()
        record["message"]["updated-by"] = [association()]
        return record

    monkeypatch.setattr(doi, "_request_doi", read)
    view = desk.post(trace.PREVIEW, {"doi": trace.PARENT})
    out = desk.post(
        trace.ROUTE, {"doi": trace.PARENT, "preview_id": view["preview_id"], "consent": True}
    )
    assert "撤稿" in str(out["warnings"]) and calls == [trace.PARENT]
