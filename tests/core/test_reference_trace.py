"""Offline transfer from one synthetic parent to a separately confirmed DOI lookup."""

import json
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from hashlib import sha256

import pytest
from fastapi.testclient import TestClient

from molweave import __version__
from molweave.attribution import AUTHOR, LICENSE, NAME, SOURCE
from molweave.consent import Previews
from molweave.literature import doi, online, trace
from molweave.server import create_app
from tests.core.test_library import PLAN, Books

ROUTE = "/literature/trace"
PREVIEW = ROUTE + "/preview"
LOOKUP = "/literature/doi"
PARENT = "10.5555/synthetic-parent"
CHILD = "10.5555/synthetic-child"
PRIVATE = "TEST-PRIVATE-ONLY"


def record(parent=PARENT):
    return {
        "status": "ok",
        "message-type": "work",
        "message": {
            "DOI": parent,
            "title": [PRIVATE],
            "author": [{"family": PRIVATE}],
            "reference-count": 8,
            "is-referenced-by-count": 900,
            "reference": [
                {"unstructured": PRIVATE, "year": "2002"},
                {"DOI": CHILD, "year": 2020, "article-title": "材料计算", "journal-title": "合成刊"},
                {"DOI": "https://doi.org/" + CHILD.upper(), "key": PRIVATE},
                {"DOI": "https://example.invalid/" + PRIVATE, "URL": PRIVATE},
                {"DOI": parent.upper()},
                {"DOI": "10.5555/example", "article-title": f"<script>{PRIVATE}</script>"},
                None,
            ],
        },
    }


def disk(root):
    return {
        f.relative_to(root): sha256(f.read_bytes()).digest() for f in root.rglob("*") if f.is_file()
    }


def ticket(book, parent=PARENT):
    view = book.post(PREVIEW, {"doi": parent})
    return {"doi": view["doi"], "preview_id": view["preview_id"], "consent": True}


@pytest.fixture
def sent(monkeypatch):
    calls = []

    def request(identifier, deadline):
        calls.append(identifier)
        assert identifier == PARENT
        return record()

    monkeypatch.setattr(doi, "_request_doi", request)
    monkeypatch.setattr(doi, "_request_openalex_doi", lambda *a, **kw: pytest.fail("other source"))
    return calls


def test_trace_returns_only_public_fields_and_never_changes_a_project(
    service, sent, tmp_path, monkeypatch
):
    monkeypatch.setenv("MOLWEAVE_AI_API_KEY", PRIVATE)
    book = Books(service, name=PRIVATE)
    data = disk(tmp_path)
    view = book.post(PREVIEW, {"doi": "https://doi.org/" + PARENT.upper()})
    assert view["kind"] == "trace" and view["source"] == "crossref" and view["doi"] == PARENT
    assert view["query"]["url"] == "https://api.crossref.org/works/" + PARENT
    assert view["query"]["params"] == {} and not sent
    assert PRIVATE not in str(view) and disk(tmp_path) == data
    args = {"preview_id": view["preview_id"], "consent": True, "doi": PARENT}
    start = datetime.now(UTC)
    report = book.post(ROUTE, args)
    assert report["kind"] == "reference-trace" and report["schema_version"] == 1
    assert (
        start - timedelta(milliseconds=1)
        <= datetime.fromisoformat(report["queried_at"])
        <= datetime.now(UTC)
    )
    assert report["software"] == {
        "name": NAME,
        "authors": AUTHOR,
        "version": __version__,
        "license": LICENSE,
        "url": SOURCE,
    }
    assert report["source"] == "crossref" and report["doi"] == PARENT
    assert (report["declared"], report["provided"], report["truncated"]) == (8, 7, 0)
    assert report["counts"] == {"unique": 2, "self": 1, "missing": 1, "invalid": 2, "duplicate": 1}
    assert report["references"][1] == {
        "index": 2,
        "doi": CHILD,
        "status": "unique",
        "journal": "合成刊",
        "title": "材料计算",
        "year": "2020",
        "duplicate_of": None,
    }
    assert report["references"][2]["duplicate_of"] == 2
    assert report["warnings"]
    for forbidden in (PRIVATE, args["preview_id"], PLAN, book.id, "unstructured", "example.invalid"):
        assert forbidden not in str(report)
    book.post(ROUTE, args, 409)
    assert sent == [PARENT] and disk(tmp_path) == data and book.project() == book.before
    assert PARENT.encode() not in b"".join(book.archive().values())


@pytest.mark.parametrize(
    "source,kind",
    [("crossref", "journal-article"), ("crossref", "other"), ("openalex", "article")],
)
def test_separate_consent_only_the_selected_child_can_enter_the_usual_library(
    service, source, kind, monkeypatch
):
    book = Books(service)
    eligible = next(r for r in book.before["literature"] if r["eligible"]["jcr"])
    book.post("/references", {"ids": [eligible["id"]]})
    saved = book.project()
    calls = []

    def crossref(identifier, deadline):
        calls.append(("crossref", identifier))
        if identifier == PARENT:
            return record()
        fields = {
            "author": [{"family": "Example"}],
            "published-print": {"date-parts": [[2014, 3]]},
            "volume": "1",
        }
        if kind == "other":
            fields = {
                "author": [{"family": name} for name in ("Alpha", "Beta", "Gamma", "Delta")],
                "issued": {"date-parts": [[2014, 3, 2]]},
                "ISBN": ["9780000000002"],
            }
        return {
            "status": "ok",
            "message": {
                "DOI": identifier,
                "title": ["Synthetic calculations"],
                "type": kind,
                "container-title": ["Test materials"],
                **fields,
                "page": "2-4",
                "reference": [{"DOI": "10.5555/must-not-follow"}],
            },
        }

    def openalex(identifier, deadline):
        calls.append(("openalex", identifier))
        return {
            "title": "Synthetic calculations",
            "type": kind,
            "doi": "https://doi.org/" + identifier,
            "publication_year": 2014,
            "publication_date": "2014-03-01",
            "primary_location": {"source": {"display_name": "Test materials", "type": "journal"}},
            "authorships": [{"raw_author_name": "Example"}],
            "biblio": {"volume": "1", "first_page": "2", "last_page": "4"},
        }

    monkeypatch.setattr(doi, "_request_doi", crossref)
    monkeypatch.setattr(doi, "_request_openalex_doi", openalex)
    initial = ticket(book)
    result = book.post(ROUTE, initial)
    picked = result["references"][1]
    payload = {"dois": [picked["doi"]], "source": source}
    book.post(LOOKUP, {**payload, "preview_id": initial["preview_id"], "consent": True}, 409)
    view = book.post(LOOKUP + "/preview", payload)
    assert view["dois"] == [CHILD] and not view["use_openalex_key"]
    assert calls == [("crossref", PARENT)] and book.project() == saved
    added = book.post(LOOKUP, {**payload, "preview_id": view["preview_id"], "consent": True})
    assert calls == [("crossref", PARENT), (source, CHILD)]
    assert len(added["search_history"]) == 1 and added["search_history"][0]["dois"] == [CHILD]
    assert added["selected_literature_ids"] == [eligible["id"]]
    assert not added["selected_bibliography_ids"]
    child = next(r for r in added["literature"] if r["doi"] == CHILD)
    assert not child["verified"] and not child["scie"] and not any(child["eligible"].values())
    assert PARENT not in str(added) and "must-not-follow" not in str(added)
    book.post("/references", {"ids": [child["id"]]}, 422)
    book.post("/bibliography", {"ids": [child["id"]]})
    files = book.archive()
    for ext in ("ris", "enw", "csl.json"):
        assert CHILD.encode() in files["bibliography/bibliography." + ext]
        assert CHILD.encode() not in files["references/references." + ext]
    if kind == "other":
        assert child["document_type"] == "other" and child["sources"] == ["crossref"]
        assert child["source_records"][0]["mode"] == "doi" and not child["metadata_verified"]
        enw = files["bibliography/bibliography.enw"].decode().splitlines()
        ris = files["bibliography/bibliography.ris"].decode().splitlines()
        assert {"%0 Generic", "%B Test materials", "%P 2-4"}.issubset(enw)
        assert {"TY  - GEN", "T2  - Test materials", "SP  - 2", "EP  - 4"}.issubset(ris)
        (csl,) = json.loads(files["bibliography/bibliography.csl.json"])
        assert csl["source"] == "Crossref" and csl["type"] == "document"
        assert csl["container-title"] == "Test materials" and csl["page"] == "2-4"
        assert csl["issued"] == {"date-parts": [[2014, 3, 2]]}
        assert [a["literal"] for a in csl["author"]] == ["Alpha", "Beta", "Gamma", "Delta"]
    assert PARENT.encode() not in b"".join(files.values())


@pytest.mark.parametrize("path", [PREVIEW, ROUTE])
def test_strict_json_origin_and_secret_boundary(service, sent, path):
    book = Books(service)
    body = {"plan_id": PLAN, "doi": PARENT}
    if path == ROUTE:
        body.update(ticket(book))
    path = book.path + path
    c = book.client
    for header, expected in [
        ({"Origin": "null"}, 403),
        ({"Sec-Fetch-Site": "cross-site"}, 403),
        ({"X-MolWeave-Token": PRIVATE}, 403),
        ({"Authorization": PRIVATE}, 422),
        ({"X-API-Key": PRIVATE}, 422),
        ({"Content-Type": "text/plain"}, 415),
        ({"Content-Length": "4097"}, 413),
    ]:
        r = c.post(path, json=body, headers=header)
        assert r.status_code == expected and PRIVATE not in r.text
        assert r.headers["cache-control"] == "no-store"
    assert c.post(path + "?" + PRIVATE, json=body).status_code == 422
    for extra in [
        {"source": "openalex"},
        {"use_openalex_key": False},
        {"openalex_api_key": PRIVATE},
        {"token": PRIVATE},
        {PRIVATE: "field"},
        {"doi": [PARENT]},
        {"dois": [PARENT]},
        {"doi": "https://doi.org/" + PARENT + "?mailto=" + PRIVATE},
        {"doi": "10.5555/users/" + PRIVATE},
        {"doi": PARENT + "\n" + CHILD},
        {"doi": "10.5555/.."},
        {"doi": "file://" + PRIVATE},
        {"consent": "true"},
        {"preview_id": ["not-a-ticket"]},
        {"doi": "   "},
    ]:
        r = c.post(path, json={**body, **extra})
        assert r.status_code == 422 and PRIVATE not in r.text
    raw = json.dumps(body).encode()
    for data in (b'{"doi": "10.5555/duplicate",' + raw[1:], b"\xff", b"[" * 1200 + b"]" * 1200):
        r = c.post(path, content=data, headers={"Content-Type": "application/json"})
        assert r.status_code == 422 and "duplicate" not in r.text
    assert not sent and book.project() == book.before


@pytest.mark.parametrize("change", ["parent", "project", "revision", "plan", "ttl", "scope", "restart"])
def test_authorization_is_bound_to_one_active_preview(service, sent, tmp_path, monkeypatch, change):
    book = Books(service)
    args = ticket(book)
    route = ROUTE
    if change == "parent":
        args["doi"] = CHILD
    elif change == "project":
        book = Books(service, name="另一项目")
    elif change == "revision":
        book.post("/bibliography", {"ids": []})
    elif change == "plan":
        book.post("/select", {"plan_id": "pbe0-svp"})
    elif change == "ttl":
        monkeypatch.setattr(Previews, "TTL", -1)
        args = ticket(book)
    elif change == "scope":
        separate = book.post(LOOKUP + "/preview", {"dois": [PARENT]})
        book.post(ROUTE, dict(args, preview_id=separate["preview_id"]), 409)
        args = {"dois": [PARENT], "preview_id": args["preview_id"], "consent": True}
        route = LOOKUP
    elif change == "restart":
        with TestClient(
            create_app(tmp_path), base_url="http://127.0.0.1:8765", client=("127.0.0.1", 4062)
        ) as fresh:
            fresh.headers["X-MolWeave-Token"] = fresh.get("/api/bootstrap").json()["token"]
            response = fresh.post(book.path + ROUTE, json=dict(args, plan_id=PLAN))
            assert response.status_code == 409 and not sent
        return
    before = disk(tmp_path)
    book.post(route, args, 409)
    assert not sent and before == disk(tmp_path)


def test_one_request_cannot_run_twice_or_overlap_an_edit(service, tmp_path, monkeypatch):
    book = Books(service)
    before = disk(tmp_path)
    args = ticket(book)
    started, done = threading.Event(), threading.Event()
    calls = []

    def hold(identifier, deadline):
        calls.append(identifier)
        started.set()
        assert done.wait(10)
        return record()

    monkeypatch.setattr(doi, "_request_doi", hold)
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(book.post, ROUTE, args)
        try:
            assert started.wait(10)
            book.post(ROUTE, args, 409)
            book.post("/bibliography", {"ids": []}, 409)
        finally:
            done.set()
        assert future.result(timeout=10)["doi"] == PARENT
    book.post(ROUTE, args, 409)
    assert calls == [PARENT] and disk(tmp_path) == before


@pytest.mark.parametrize(
    ("failure", "expect"),
    [
        (TimeoutError(PRIVATE), "超时"),
        (online._NotFound(PRIVATE), "未找到"),
        (online._RateLimited("120"), "UTC"),
        ({"status": "ok", "message-type": "work", "message": {"DOI": CHILD}}, "不一致"),
        (OSError(PRIVATE), "失败"),
        (KeyError(PRIVATE), "失败"),
        (AssertionError(PRIVATE), "核对"),
    ],
)
def test_upstream_failure_does_not_disclose_retry_or_keep_permission(
    service, tmp_path, monkeypatch, failure, expect
):
    book = Books(service)
    args = ticket(book)
    before = disk(tmp_path)
    calls = []

    def unavailable(parent, deadline):
        calls.append(parent)
        if isinstance(failure, Exception):
            raise failure
        return failure

    monkeypatch.setattr(doi, "_request_doi", unavailable)
    message = book.post(ROUTE, args, 503)
    assert set(message) == {"error"} and expect in message["error"]
    assert PRIVATE not in message["error"] and CHILD not in message["error"]
    book.post(ROUTE, args, 409)
    assert calls == [PARENT] and disk(tmp_path) == before


@pytest.mark.parametrize("variant", ["empty", "missing", "invalid", "large"])
def test_partial_data_is_explained_without_following_a_single_item(service, monkeypatch, variant):
    book = Books(service)
    payload = record()
    obj = payload["message"]
    obj["reference-count"] = 1020
    del obj["reference"]
    if variant == "large":
        obj["reference"] = [{"DOI": f"10.5555/item-{i}"} for i in range(1006)]
        obj["reference"][17]["DOI"] = "10.5555/item-0"
    elif variant == "invalid":
        obj["reference"] = PRIVATE
    elif variant == "empty":
        obj["reference"] = []
    calls = []

    def response(parent, deadline):
        calls.append(parent)
        return payload

    monkeypatch.setattr(doi, "_request_doi", response)
    report = book.post(ROUTE, ticket(book))
    assert report["declared"] == 1020 and report["warnings"]
    if variant == "large":
        assert report["list_status"] == "provided"
        assert report["provided"] == 1006 and report["truncated"] == 6
        assert len(report["references"]) == sum(report["counts"].values()) == 1000
        assert report["counts"]["unique"] == 999
        assert report["references"][17]["duplicate_of"] == 1
        assert report["references"][-1]["index"] == 1000
    else:
        assert report["list_status"] == ("unavailable" if variant == "missing" else variant)
        assert report["provided"] == report["truncated"] == 0 and report["references"] == []
    assert PRIVATE not in str(report) and calls == [PARENT] and book.project() == book.before


@pytest.mark.parametrize(
    "field", ["duplicate", "status", "doi", "index", "count", "truncated", "private", "parent"]
)
def test_do_not_export_an_inconsistent_projection(service, monkeypatch, field):
    book = Books(service)
    monkeypatch.setattr(doi, "_request_doi", lambda *args: record())
    data = trace.fetch_trace(PARENT)
    row = data["references"][1]
    if field == "duplicate":
        data["references"][2]["duplicate_of"] = 1
    elif field == "count":
        data["counts"]["unique"] += 1
    elif field == "truncated":
        data["truncated"] += 1
    elif field == "parent":
        data["doi"] = CHILD
    else:
        row[field] = {"doi": "10.5555/private/path", "index": 9, "status": "self"}.get(field, PRIVATE)
    monkeypatch.setattr(trace, "fetch_trace", lambda parent: data)
    assert PRIVATE not in book.post(ROUTE, ticket(book), 503)["error"]
    assert book.project() == book.before
