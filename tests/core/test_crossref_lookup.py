"""Offline loopback tests. Only a synthetic HTTP peer is allowed to answer the lookup."""

import json
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from threading import Event
from urllib.parse import urlencode

import pytest

from molweave import storage
from molweave.consent import Previews
from molweave.literature import crossref_journals as cj
from molweave.literature import online
from tests.core import test_journal_lookup as previous
from tests.core.test_discovery import Desk
from tests.literature import test_crossref_journals as fixtures

# Independent fake peers. Only the mixed case allows the existing article transport.
peer = fixtures.wire
wire = previous.wire
PREVIEW = "/journals/crossref/preview"
LOOKUP = "/journals/crossref/lookup"
CANCEL = "/journals/cancel"
HOST = "https://api.crossref.org"
NAME = fixtures.NAME
KEY = previous.KEY
P, E = fixtures.P, fixtures.E


def proposal(d, name=NAME):
    query = dict(d.plan, name=name)
    preview = d.send(PREVIEW, query)
    return preview, dict(query, preview_id=preview["preview_id"], consent=True)


def withdraw(d, view, status=200):
    return d.send(CANCEL, dict(d.plan, preview_id=view["preview_id"]), status)


def test_similar_title_zero_hits_and_explicit_exact_recheck(
    service, peer, tmp_path, monkeypatch, caplog
):
    d = Desk(service)
    before = d.read()
    monkeypatch.setenv("OPENALEX_API_KEY", KEY)
    monkeypatch.setenv("HTTPS_PROXY", "https://example.invalid/")
    peer.body = fixtures.listing(
        fixtures.journal(
            "现代物理学报",
            ["3078-9443", "30789443"],
            **fixtures.labels(("3078-9443", "print"), ("3078-9443", "electronic")),
        )
    )
    v, req = proposal(d, " 物理学报 ")
    assert not peer.calls and v["name"] == "物理学报"
    assert v["expires_in"] == 600 and v["sources"] == ["crossref"]
    assert not {"openalex_sources", "use_openalex_key", "openalex_api_key"}.intersection(v)
    suggestion = v["local_suggestion"]
    assert suggestion["english_name"] == "Acta Physica Sinica" and "1000-3290" in suggestion["issns"]
    args = {"query": "物理学报", "rows": 8}
    url = HOST + "/journals?" + urlencode(args)
    assert v["queries"] == [
        {
            "source": "crossref",
            "upstream": "crossref",
            "url": url,
            "endpoint": HOST + "/journals",
            "params": args,
        }
    ]
    r = d.send(LOOKUP, req)
    d.send(LOOKUP, req, 409)
    assert peer.calls == [url.removeprefix(HOST)] and r["local_suggestion"] == suggestion
    (row,) = r["rows"]
    assert r["source"] == "crossref" and row["match"] == "related" and row["catalog_matches"] == []
    assert row["issns"] == ["3078-9443"] and row["issn_types"] == {"3078-9443": ["print", "electronic"]}
    assert "无共同有效刊号" in str(row["warnings"])
    peer.body = fixtures.listing()
    empty = d.send(LOOKUP, proposal(d, "化学学报")[1])
    assert not empty["rows"] and empty["total"] == 0 and "不能" in str(empty["warnings"])
    local = empty["local_suggestion"]
    assert "0567-7351" in local["issns"] and local["english_name"] == "Acta Chimica Sinica"
    exact, key = proposal(d, local["issns"][0])
    assert len(peer.calls) == 2
    target = "/journals/0567-7351"
    (q,) = exact["queries"]
    assert q["endpoint"] == q["url"] == HOST + target and q["params"] == {}
    peer.body = fixtures.one(fixtures.journal(local["english_name"], local["issns"]))
    result = d.send(LOOKUP, key)
    (hit,) = result["rows"]
    assert hit["match"] == "issn" and hit["issn_types"]["0567-7351"] == []
    assert hit["catalog_matches"] == [{**local, "title_match": True, "shared_issns": local["issns"]}]
    assert len(peer.calls) == 3 and peer.calls[-1] == target and d.read() == before
    assert KEY not in str((peer.calls, r, result, caplog.text, empty))
    assert "private-fixture-name" not in str((peer.calls, v, r))
    for content in (*d.archive().values(), *(f.read_bytes() for f in tmp_path.rglob("project.json"))):
        for marker in (v["preview_id"], "现代物理学报", "3078-9443", KEY):
            assert marker.encode() not in content


def test_joint_issn_conflicts_keep_distinct_catalog_reasons(service, peer):
    d = Desk(service)
    peer.body = fixtures.listing(
        fixtures.journal("Acta Physica Sinica", ["1000-3290", "0567-7351", P]),
        fixtures.journal("Another Journal", [P, E]),
        fixtures.journal("Article", [E], type="journal-article"),
    )
    v, key = proposal(d, "Acta Physica Sinica")
    assert "1000-3290" in v["local_suggestion"]["issns"]
    r = d.send(LOOKUP, key)
    assert r["received"] == 3 and r["skipped"] == 1
    first, second = r["rows"]
    assert first["match"] == "title" and second["match"] == "related"
    assert first["issns"] == ["1000-3290", "0567-7351"] and second["issns"] == [E]
    assert {m["name"]: m["title_match"] for m in first["catalog_matches"]} == {
        "物理学报": True,
        "化学学报": False,
    }
    for row in (first, second):
        assert P in str(row["warnings"]) and P not in row["issn_types"]


@pytest.mark.parametrize(
    "name",
    [
        "",
        "0000-0000",
        "1000-3291",
        "1050-124x,0317-8471",
        "https://example.invalid",
        "甲@乙",
        "api: text",
        "file/name",
        "a" * 121,
        12,
        None,
        ["A"],
        "刊\n名",
    ],
)
def test_reject_names_before_any_request(service, peer, name):
    d = Desk(service)
    d.send(PREVIEW, dict(d.plan, name=name), 422)
    assert not peer.calls


def test_crossref_never_accepts_secret_fields_headers_or_free_parameters(service, peer):
    d = Desk(service)
    args = dict(d.plan, name=NAME)
    for extra in (
        {"openalex_api_key": KEY},
        {"openalex_api_key": None},
        {"use_openalex_key": False},
        {"use_openalex_key": True},
        {"rows": 2},
        {"source": "crossref"},
        {"url": "https://example.invalid/" + KEY},
        {"terms": ["sample"]},
        {KEY: "untrusted"},
    ):
        assert KEY not in str(d.send(PREVIEW, args | extra, 422))
        _, key = proposal(d)
        assert KEY not in str(d.send(LOOKUP, key | extra, 422))
        d.send(LOOKUP, key, 409)
    v, key = proposal(d)
    for path, payload in (
        (PREVIEW, args),
        (LOOKUP, key),
        (CANCEL, dict(d.plan, preview_id=v["preview_id"])),
    ):
        for suffix, headers, status in (
            ("?token=unused", {}, 422),
            ("", {"x-api-key": KEY}, 422),
            ("", {"Authorization": "Bearer " + KEY}, 422),
            ("", {"X-MolWeave-Token": KEY}, 403),
        ):
            response = d.client.post(d.base + path + suffix, json=payload, headers=headers)
            assert response.status_code == status and KEY not in response.text
        raw = json.dumps(payload)[:-1] + ',"plan_id":"' + KEY + '"}'
        response = d.client.post(
            d.base + path, content=raw, headers={"Content-Type": "application/json"}
        )
        assert response.status_code == 422 and KEY not in response.text
        d.send(path, dict(payload, name="x" * 4097), 413)
    assert not peer.calls


def test_once_only_scoped_tickets_expiry_and_other_sources(service, peer, monkeypatch):
    d, other = Desk(service), Desk(service)
    for change, status in (
        ({"consent": False}, 403),
        ({"consent": 1}, 422),
        ({"plan_id": "different"}, 409),
        ({"name": NAME + " A"}, 409),
        ({"name": P}, 409),
    ):
        _, key = proposal(d)
        d.send(LOOKUP, key | change, status)
        d.send(LOOKUP, key, 409)
    v, key = proposal(d)
    other.send(LOOKUP, key, 409)
    v, key = proposal(d)
    withdraw(other, v, 409)
    assert withdraw(d, v) == {"cancelled": True}
    withdraw(d, v, 409)
    d.send(LOOKUP, key, 409)
    stale, old = proposal(d)
    fresh, new = proposal(d)
    withdraw(d, stale, 409)
    d.send(LOOKUP, old, 409)
    assert withdraw(d, fresh) == {"cancelled": True}
    d.send(LOOKUP, new, 409)
    openalex, oq = previous.confirm(d, keyed=True)
    _, key = proposal(d)
    withdraw(d, openalex, 409)
    d.send(previous.LOOKUP, oq, 409)
    v, _ = previous.confirm(d)
    d.send(LOOKUP, key, 409)
    assert withdraw(d, v) == {"cancelled": True}
    _, key = proposal(d)
    d.send(previous.LOCAL, dict(d.plan, name=""))
    d.send(LOOKUP, key, 409)
    # Even a correctly shaped request for the other platform may never use this ticket.
    _, key = proposal(d)
    d.send(previous.LOOKUP, key, 409)
    v, _ = previous.confirm(d)
    d.send(LOOKUP, dict(d.plan, name=previous.NAME, preview_id=v["preview_id"], consent=True), 409)
    article = previous.search(d)[0]
    withdraw(d, article, 409)
    d.send(LOOKUP, dict(d.plan, name=NAME, preview_id=article["preview_id"], consent=True), 409)
    assert not peer.calls
    monkeypatch.setattr(Previews, "TTL", 0)
    v, key = proposal(d)
    withdraw(d, v, 409)
    d.send(LOOKUP, key, 409)
    assert not peer.calls


def test_close_only_retires_this_ticket_even_during_editor_change(service, peer, monkeypatch):
    d = Desk(service)
    first, old = proposal(d)
    enter, go = Event(), Event()
    revoke = Previews.revoke

    def pause(self, key, *, scope):
        enter.set()
        assert go.wait(6)
        return revoke(self, key, scope=scope)

    monkeypatch.setattr(Previews, "revoke", pause)
    with ThreadPoolExecutor(max_workers=1) as pool:
        late = pool.submit(withdraw, d, first, 409)
        try:
            assert enter.wait(5)
            _, key = proposal(d, NAME + " B")
        finally:
            go.set()
        late.result(timeout=5)
    d.send(LOOKUP, old, 409)
    assert d.send(LOOKUP, key)["source"] == "crossref"
    assert len(peer.calls) == 1


def test_parallel_submission_and_a_changed_project_never_commit_a_response(
    service, peer, monkeypatch, tmp_path
):
    d = Desk(service)
    v, body = proposal(d)
    entered, go = Event(), Event()
    read = online._read_json

    def pause(*args):
        entered.set()
        assert go.wait(6)
        return read(*args)

    monkeypatch.setattr(online, "_read_json", pause)
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(d.send, LOOKUP, body, 409)
        try:
            assert entered.wait(5)
            d.send(LOOKUP, body, 409)
            withdraw(d, v, 409)
            store = storage.Store(tmp_path)
            snapshot = store.load(d.project["id"])
            snapshot["name"] = "Revised example"
            store.save(snapshot)
        finally:
            go.set()
        future.result(timeout=5)
    d.send(LOOKUP, body, 409)
    assert len(peer.calls) == 1 and not json.loads(d.read())["search_history"]


@pytest.mark.parametrize("status", [301, 302, 307, 404, 429, 503])
def test_no_retry_redirect_or_fallback_and_safe_error(service, peer, status, caplog):
    d = Desk(service)
    before = d.read()
    peer.status = status
    peer.headers = {"Location": "https://example.invalid/" + KEY, "Retry-After": "120"}
    peer.body = {"message": KEY}
    v, request = proposal(d, "ISSN:1050124x")
    assert v["queries"][0]["endpoint"] == HOST + "/journals/1050-124X"
    result = d.send(LOOKUP, request, 503)
    assert "Crossref" in result["error"] and "example.invalid" not in str(result)
    assert KEY not in str((result, caplog.text))
    if status == 429:
        assert "限流" in result["error"] and "UTC" in result["error"] and "2 分钟" in result["error"]
    d.send(LOOKUP, request, 409)
    assert d.send(previous.LOCAL, dict(d.plan, name="物理学报"))["rows"]
    assert peer.calls == ["/journals/1050-124X"] and d.read() == before


def test_identifier_must_be_present_and_independent_of_the_linking_or_typed_field(service, peer):
    d = Desk(service)
    # The requested number is a linking ISSN and typed, but not in the journal's ISSN array.
    peer.body = fixtures.one(
        fixtures.journal(NAME, [P], **{"ISSN-L": E}, **fixtures.labels((E, "electronic")))
    )
    result = d.send(LOOKUP, proposal(d, E)[1], 503)
    assert P not in str(result) and "所查 ISSN" in result["error"]
    assert peer.calls == ["/journals/" + E]


def test_unapproved_destination_and_inconsistent_projection_are_blocked(service, peer, monkeypatch):
    d = Desk(service)
    view = cj.preview_crossref_journals(NAME)
    for field, value in (
        ("params", {"query": NAME, "rows": 9}),
        ("endpoint", "https://example.invalid"),
        ("upstream", "openalex"),
        ("url", HOST + "/works"),
    ):
        bad = deepcopy(view)
        bad["queries"][0][field] = value
        with monkeypatch.context() as scope:
            scope.setattr(cj, "preview_crossref_journals", lambda _, bad=bad: bad)
            assert "example.invalid" not in str(d.send(PREVIEW, dict(d.plan, name=NAME), 409))
    assert not peer.calls
    good = cj.lookup_crossref_journals(NAME)
    row = good["rows"][0]
    for change in (
        {"id": "CR-8"},
        {"id": "S101"},
        {"match": "issn"},
        {"display_name": "https://example.invalid"},
        {"publisher": KEY + "@example.invalid"},
        {"issn_l": E},
        {"issns": [P, P]},
        {"issn_types": {P: ["print"], E: ["print", "print"]}},
        {"issn_types": {P: []}},
        {"catalog_matches": [{"name": "x"}]},
        {"extra": KEY},
    ):
        data = dict(good, rows=[row | change])
        with monkeypatch.context() as scope:
            scope.setattr(cj, "lookup_crossref_journals", lambda _, data=data: data)
            failure = d.send(LOOKUP, proposal(d)[1], 503)
            assert KEY not in str(failure) and "example.invalid" not in str(failure)
    assert len(peer.calls) == 1


def test_separate_authorizations_one_selected_issn_no_privilege_or_key_inheritance(
    service, wire, monkeypatch, tmp_path, caplog
):
    d = Desk(service)
    before = d.read()
    # A keyed OpenAlex lookup, then anonymous Crossref, then a separate article request.
    # The fake peer is the only place any synthetic header should be seen.
    actual = online._read_json

    def respond(host, target, deadline, **kwargs):
        if host == "api.crossref.org" and target.startswith("/journals?"):
            assert not kwargs
            wire.calls.append((host, target, {}))
            return fixtures.listing(
                fixtures.journal("Another Test Journal", ["1000-3290"]),
                fixtures.journal(NAME, [P, E], **fixtures.labels((P, "print"), (E, "electronic"))),
            )
        return actual(host, target, deadline, **kwargs)

    monkeypatch.setattr(online, "_read_json", respond)
    old, keyed = previous.confirm(d, keyed=True)
    d.send(previous.LOOKUP, keyed)
    assert len(wire.calls) == 1 and wire.calls[0][2]["Authorization"] == "Bearer " + KEY
    v, key = proposal(d)
    assert len(wire.calls) == 1 and KEY not in str(v)
    r = d.send(LOOKUP, key)
    assert len(wire.calls) == 2 and wire.calls[1][0] == "api.crossref.org"
    assert v["queries"][0]["url"] == "https://" + wire.calls[1][0] + wire.calls[1][1]
    assert old["name"] not in str(wire.calls[1])
    assert [item["match"] for item in r["rows"]] == ["related", "title"]
    selected = r["rows"][1]["issns"][1]
    assert selected == E and d.read() == before
    opts = {"journal_issn": selected, "sources": ["openalex", "crossref", "doaj"]}
    search, query = previous.search(d, **opts)
    assert not search["use_openalex_key"] and search["journal_issn"] == E
    assert NAME not in str(search)
    d.send(previous.SEARCH, dict(query, preview_id=v["preview_id"]), 409)
    assert len(wire.calls) == 2 and d.read() == before
    project = d.send(previous.SEARCH, query)
    assert len(wire.calls) == 5
    assert sorted("https://" + host + url for host, url, _ in wire.calls[2:]) == sorted(
        q["url"] for q in search["queries"]
    )
    assert all("Authorization" not in h and KEY not in url for _, url, h in wire.calls[1:])
    (record,) = [article for article in project["literature"] if article.get("doi") == previous.DOI]
    assert not record["verified"] and not record["scie"] and not any(record["eligible"].values())
    assert set(record["sources"]) == set(opts["sources"])
    assert not project["selected_bibliography_ids"]
    d.send("/references", {"ids": [record["id"]]}, 422)
    d.send("/bibliography", dict(d.plan, ids=[record["id"]]))
    archive = d.archive()
    history = json.loads(archive["metadata/searches.json"])
    assert len(history) == 1 and history[0]["journal_issn"] == E
    for ext in ("ris", "enw", "json"):
        assert any(
            n.startswith("bibliography/bibliography.")
            and n.endswith("." + ext)
            and previous.DOI.encode() in content
            for n, content in archive.items()
        )
    for text in (KEY, NAME, "Another Test Journal", old["preview_id"], v["preview_id"]):
        assert text not in caplog.text
        assert all(text.encode() not in data for data in archive.values())
        assert all(text.encode() not in file.read_bytes() for file in tmp_path.rglob("project.json"))
    assert len(wire.calls) == 5
