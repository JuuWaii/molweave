"""Incoming citations are read-only. All remote works and credentials below are synthetic."""

from __future__ import annotations

import json
from copy import deepcopy
from email.message import Message
from io import BytesIO
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import pytest

from molweave import __version__, citing_report, citing_works
from molweave.consent import Previews
from molweave.literature import doi, online
from tests.core.test_library import PLAN, Books
from tests.core.test_reference_trace import disk

ROUTE = "/literature/citing"
PREVIEW = ROUTE + "/preview"
RESTORE = ROUTE + "/restore"
EXAMPLE = ROUTE + "/example"
SOURCE = "10.5555/local-method-fixture"
WORK_ID = "W8765432100"
CHILD = "10.5555/local-example-article"
SECRET = "SYNTHETIC-ONLY-OPENALEX-KEY"
PRIVATE = "TEST-PRIVATE-DATA"
QUERY = {
    "doi": SOURCE,
    "date_from": "2024-02-29",
    "date_to": "2025-12-31",
    "page": 1,
    "limit": 5,
    "work_type": "article",
}


def args(book, **kwargs):
    data = {**QUERY, **kwargs}
    view = book.post(PREVIEW, data)
    return {**data, "consent": True, "preview_id": view["preview_id"]}


def work(wid, identifier):
    return {
        "id": "https://openalex.org/" + wid,
        "doi": "https://doi.org/" + identifier if identifier else None,
        "publication_date": "2025-05-01",
        "publication_year": 2025,
        "title": "固体晶胞的合成题录练习",
        "type": "article",
        "is_retracted": False,
        "is_paratext": False,
        "referenced_works": ["https://openalex.org/" + WORK_ID],
        "referenced_works_count": 1,
        "primary_location": {"source": {"display_name": "Test journal", "type": "journal"}},
        "abstract_inverted_index": {PRIVATE: [1]},
        "authorships": [{"raw_author_name": PRIVATE}],
    }


@pytest.fixture
def wire(monkeypatch):
    works = [
        work("W200001", CHILD),
        work("W200002", None),
        {**work("W200003", "10.5555/local-retracted"), "is_retracted": True},
    ]
    requests = SimpleNamespace(
        calls=[],
        parent=work(WORK_ID, SOURCE),
        page={"meta": {"count": 3, "page": 1, "per_page": 5}, "results": works},
        status=[200, 200],
    )
    requests.parent.update(referenced_works=[], referenced_works_count=0)

    class Connection:
        sock = None

        def __init__(self, host, timeout):
            assert host == "api.openalex.org"
            self.host = host

        def request(self, method, target, headers):
            assert method == "GET" and target.startswith("/works")
            self.index = int(target.startswith("/works?"))
            requests.calls.append((self.host, target, headers))

        def getresponse(self):
            headers = Message()
            headers["Content-Type"] = "application/json"
            status = requests.status[self.index]
            if status != 200:
                headers["Retry-After"] = "60"
                headers["Location"] = "https://example.invalid/" + SECRET
                data = {"error": SECRET}
            else:
                data = requests.page if self.index else requests.parent
            buf = BytesIO(json.dumps(data).encode())
            return SimpleNamespace(headers=headers, status=status, read1=buf.read1)

        def close(self):
            pass

    monkeypatch.setattr(online, "HTTPSConnection", Connection)
    return requests


def test_example_is_isolated_even_when_renamed_or_selected(service, wire, tmp_path):
    book = Books(service, PRIVATE)
    original = disk(tmp_path)
    page = book.post(EXAMPLE)
    assert page["demo"] is True and page["kind"] == "citing-works"
    assert page["selected_dois"] == [] and "合成" in str(page["warnings"])
    assert page["provided"] == len(page["items"]) == sum(page["counts"].values())
    assert all(page["counts"].values())
    fake = [row["doi"] for row in page["items"] if row["status"] == "verified"]
    assert fake and PRIVATE not in str(page)
    for identifier in [page["doi"], *fake]:
        book.post(PREVIEW, dict(QUERY, doi=identifier), 422)
        book.post("/literature/doi/preview", {"dois": [identifier]}, 422)
    for raw in (page, dict(page, selected_dois=fake), dict(page, demo=False)):
        book.post(RESTORE, {"text": json.dumps(raw)}, 422)
    book.post(EXAMPLE, {"doi": SOURCE}, 422)
    assert disk(tmp_path) == original and not wire.calls


@pytest.mark.parametrize("route", [PREVIEW, ROUTE, RESTORE, EXAMPLE])
def test_request_boundary(service, wire, route):
    book = Books(service)
    path, client = book.path + route, book.client
    plan = {"plan_id": PLAN}
    limit = citing_works.RESTORE_BYTES if route == RESTORE else citing_works.MAX_BYTES
    for headers, code in [
        ({"Origin": "null"}, 403),
        ({"Sec-Fetch-Site": "cross-site"}, 403),
        ({"Authorization": SECRET}, 422),
        ({"X-Api-Key": SECRET}, 422),
        ({"Content-Length": str(limit + 1)}, 413),
        ({"Content-Type": "text/plain"}, 415),
        ({"X-Molweave-Token": SECRET}, 403),
    ]:
        response = client.post(path, json=plan, headers=headers)
        assert response.status_code == code
        assert SECRET not in response.text and response.headers["cache-control"] == "no-store"
    assert client.post(path + "?test=" + SECRET, json=plan).status_code == 422
    for body in (
        json.dumps({**plan, "unknown": SECRET}).encode(),
        (json.dumps(plan)[:-1] + ', "plan_id":"' + PLAN + '"}').encode(),
        b'{"plan_id":' + b"[" * 1500 + b"0" + b"]" * 1500 + b"}",
        b"\xff",
    ):
        response = client.post(path, content=body, headers={"Content-Type": "application/json"})
        assert response.status_code == 422 and SECRET not in response.text
    assert not wire.calls


@pytest.mark.parametrize("keyed", [False, True])
def test_confirmed_requests_exact_projection_and_offline_reopen(
    service, wire, tmp_path, keyed, monkeypatch
):
    monkeypatch.setenv("MOLWEAVE_AI_API_KEY", PRIVATE)
    monkeypatch.setenv("OPENALEX_API_KEY", PRIVATE)
    book = Books(service, PRIVATE)
    before = disk(tmp_path)
    query = dict(QUERY, use_openalex_key=keyed, doi="https://doi.org/" + SOURCE.upper())
    view = book.post(PREVIEW, query)
    assert not wire.calls and view["expires_in"] == 600
    assert view["doi"] == SOURCE and view["use_openalex_key"] is keyed
    assert view["sources"] == view["openalex_sources"] == ["openalex"]
    first, second = view["queries"]
    assert first["url"].split("?")[0] == "https://api.openalex.org/works/doi:" + SOURCE
    assert "cites:W..." in second["params"]["filter"]
    assert WORK_ID not in str(view) and PRIVATE not in str(view)
    auth = dict(query, preview_id=view["preview_id"], consent=True)
    if keyed:
        auth["openalex_api_key"] = SECRET
    report = book.post(ROUTE, auth)
    assert len(wire.calls) == 2
    for (host, target, headers), expected in zip(wire.calls, [first, second], strict=True):
        assert host == "api.openalex.org"
        actual = urlsplit(expected["url"].replace("W...", WORK_ID))
        path = urlsplit(target)
        assert path.path == actual.path and parse_qs(path.query) == parse_qs(actual.query)
        assert PRIVATE not in str(headers) and SECRET not in target and book.id not in target
        assert headers.get("Authorization") == ("Bearer " + SECRET if keyed else None)
    assert SOURCE not in wire.calls[1][1]
    qs = parse_qs(urlsplit(wire.calls[1][1]).query)
    assert qs["sort"] == ["publication_date:desc"] and qs["page"] == ["1"]
    assert set(qs["filter"][0].split(",")) == {
        "cites:" + WORK_ID,
        "from_publication_date:" + QUERY["date_from"],
        "to_publication_date:" + QUERY["date_to"],
        "type:article",
    }
    assert report["kind"] == "citing-works" and report["schema_version"] == 1
    assert report["source"] == "openalex" and report["demo"] is False
    assert report["software"]["version"] == __version__
    assert report["doi"] == SOURCE and report["work_id"] == WORK_ID
    assert report["total"] == report["provided"] == 3
    assert report["counts"] == {"verified": 1, "pending": 1, "skipped": 1}
    assert [x["index"] for x in report["items"]] == [1, 2, 3]
    assert report["items"][0]["doi"] == CHILD and report["items"][1]["doi"] == ""
    assert report["selected_dois"] == []
    for hidden in (
        SECRET,
        PRIVATE,
        "referenced_works",
        "abstract_inverted_index",
        "authorships",
        "Authorization",
        "use_openalex_key",
        "openalex_api_key",
        book.id,
        PLAN,
        view["preview_id"],
    ):
        assert hidden not in str(report)
    chosen = dict(report, selected_dois=[CHILD])
    assert book.post(RESTORE, {"text": json.dumps(chosen, ensure_ascii=False, indent=2)}) == chosen
    book.post(ROUTE, auth, 409)
    assert len(wire.calls) == 2 and book.project() == book.before and disk(tmp_path) == before
    assert SOURCE.encode() not in b"".join(book.archive().values())


@pytest.mark.parametrize(
    "changed",
    [
        {"date_from": "2024-01-01"},
        {"date_to": "2025-12-30"},
        {"page": 2},
        {"limit": 1},
        {"work_type": "all"},
        {"work_type": "review"},
        {"doi": CHILD},
        {"use_openalex_key": True},
    ],
)
def test_every_public_condition_is_bound_and_replay_is_refused(service, wire, changed):
    book = Books(service)
    body = args(book)
    book.post(ROUTE, {**body, **changed}, 409)
    book.post(ROUTE, body, 409)
    assert not wire.calls


def test_invalid_fields_have_no_downgrade_or_side_effects(service, wire):
    book = Books(service)
    for bad in [
        {"page": False},
        {"limit": "5"},
        {"page": 11},
        {"limit": 21},
        {"work_type": "article,review"},
        {"date_from": "2025-02-29"},
        {"date_to": "2024-01-01"},
        {"date_from": "2024-2-1"},
        {"doi": SOURCE + "\n" + CHILD},
        {"doi": "https://example.invalid/" + SOURCE},
        {"use_openalex_key": 1},
        {"openalex_api_key": SECRET},
        {"work_id": WORK_ID},
        {"terms": [PRIVATE]},
    ]:
        res = book.post(PREVIEW, {**QUERY, **bad}, 422)
        assert not any(hidden in res["error"] for hidden in (PRIVATE, SECRET))
    for use_key, override, code in [
        (False, {"consent": False}, 403),
        (False, {"openalex_api_key": SECRET}, 422),
        (True, {}, 422),
        (True, {"openalex_api_key": " " + SECRET}, 422),
        (True, {"openalex_api_key": "SYNTHETIC" * 32}, 422),
        (True, {"openalex_api_key": SOURCE}, 422),
        (True, {"openalex_api_key": SECRET, "plan_id": "other"}, 409),
    ]:
        auth = args(book, use_openalex_key=use_key)
        assert SECRET not in book.post(ROUTE, {**auth, **override}, code)["error"]
        book.post(ROUTE, auth, 409)
    assert not wire.calls and book.project() == book.before


def test_scope_single_use_and_expiry(service, wire, monkeypatch):
    first, second = Books(service), Books(service)
    old = args(first)
    other = args(second)
    current = args(first, page=2)
    first.post(ROUTE, old, 409)
    first.post(EXAMPLE)
    first.post(ROUTE, current, 409)
    just_created = args(first)
    second.post(ROUTE, just_created, 409)
    first.post(ROUTE, just_created, 409)
    assert not wire.calls
    assert second.post(ROUTE, other)["provided"] == 3  # a separate project's preview survived
    revoked = args(first)
    first.post(RESTORE, {"text": "{}"}, 422)
    first.post(ROUTE, revoked, 409)
    forgotten = args(first)
    first.post("/references", {"ids": []})
    first.post(ROUTE, forgotten, 409)
    monkeypatch.setattr(Previews, "TTL", 0)
    first.post(ROUTE, args(first), 409)
    assert len(wire.calls) == 2


@pytest.mark.parametrize("stage,status", [(0, 401), (1, 403), (1, 429), (0, 302), (1, 500)])
def test_no_retry_redirect_or_reflected_error(service, wire, stage, status):
    book = Books(service)
    wire.status[stage] = status
    request = dict(args(book, use_openalex_key=True), openalex_api_key=SECRET)
    failure = book.post(ROUTE, request, 503)["error"]
    assert SECRET not in failure and "example.invalid" not in failure
    if status in (401, 403):
        assert str(status) in failure
    if status == 429:
        assert "限流" in failure and "UTC" in failure
    book.post(ROUTE, request, 409)
    assert len(wire.calls) == stage + 1 and book.project() == book.before


@pytest.mark.parametrize("stage", ["parent", "page"])
def test_both_legs_refuse_reflection_even_outside_public_fields(service, wire, stage):
    book = Books(service)
    getattr(wire, stage)["ignored"] = [SECRET]
    failure = book.post(ROUTE, dict(args(book, use_openalex_key=True), openalex_api_key=SECRET), 503)
    assert SECRET not in str(failure) and len(wire.calls) == (1 if stage == "parent" else 2)
    assert book.project() == book.before


def test_changed_source_or_missing_citation_rejected(service, wire):
    book = Books(service)
    wire.parent["doi"] = CHILD
    book.post(ROUTE, args(book), 503)
    assert len(wire.calls) == 1
    wire.parent["doi"] = SOURCE
    wire.page["results"][0]["referenced_works"] = ["https://openalex.org/W987654"]
    data = book.post(ROUTE, args(book))
    assert data["counts"]["verified"] == 0 and not data["selected_dois"]
    res = book.post(RESTORE, {"text": json.dumps(dict(data, selected_dois=[CHILD]))}, 422)
    assert CHILD not in res["error"] and len(wire.calls) == 3


def sign(data):
    page = {k: v for k, v in data.items() if k not in ("selected_dois", "snapshot_sha256")}
    return dict(data, snapshot_sha256=citing_report._digest(page))


@pytest.mark.parametrize(
    "version",
    [
        "0.30.0",
        "0.31.0",
        "0.32.0",
        "0.33.0",
        "0.34.0",
        "0.35.0",
        "0.36.0",
        "0.37.0",
        "0.38.0",
        "0.39.0",
        "0.40.0",
        "0.41.0",
        "0.42.0",
        "0.43.0",
        "0.44.0",
        "0.45.0",
        "0.46.0",
        "0.47.0",
        "0.48.0",
        "0.49.0",
        "0.50.0",
        "0.51.0",
        "0.52.0",
        "0.53.0",
        "0.54.0",
        "0.55.0",
        "0.56.0",
        "0.57.0",
    ],
)
def test_old_report_keeps_original_version_checksum_and_selection(service, wire, version):
    book = Books(service)
    report = book.post(ROUTE, args(book))
    previous = dict(report, software={**report["software"], "version": version}, selected_dois=[CHILD])
    old = sign(previous)
    assert report["snapshot_sha256"] != old["snapshot_sha256"]
    book.post(RESTORE, {"text": json.dumps(previous)}, 422)
    assert book.post(RESTORE, {"text": json.dumps(old)}) == old
    future_version = f"0.{int(__version__.split('.')[1]) + 1}.0"
    for bad in (None, "0.30.1", "0.3.0", future_version, [], 30):
        invalid = sign(dict(old, software={**old["software"], "version": bad}))
        book.post(RESTORE, {"text": json.dumps(invalid)}, 422)
    assert len(wire.calls) == 2 and book.project() == book.before


def test_edited_or_inconsistent_files_cannot_seed_a_lookup(service, wire, tmp_path):
    book = Books(service)
    initial = disk(tmp_path)
    page = book.post(ROUTE, args(book))
    raw = json.dumps(page, ensure_ascii=False)
    invalid = [
        raw.replace("固体晶胞", "改动标题"),
        raw.replace('"kind":', '"kind":null,"kind":', 1),
        raw.replace('"index":', '"index":42,"index":', 1),
        "[" * 1500 + "]" * 1500,
        "微" * (citing_report.FILE_LIMIT // 3 + 1),
        r'{"wrong":"\ud800"}',
        "null",
        "{}",
        "[]",
    ]
    for bad in invalid:
        book.post(RESTORE, {"text": bad}, 422)
    # A new checksum on edited JSON does not replace the field and selection checks.
    for override in (
        {"schema_version": True},
        {"schema_version": 2},
        {"kind": "reference-trace"},
        {"demo": 0},
        {"software": {**page["software"], "version": "0.29.0"}},
        {"software": {**page["software"], "url": "https://example.invalid/"}},
        {"queried_at": "2025-02-29T12:00:00.000+00:00"},
        {"queried_at": [0] * 29},
        {"source": "crossref"},
        {"total": False},
        {"provided": 100},
        {"counts": {}},
        {"page": 0},
        {"warnings": [PRIVATE]},
        {"work_id": "W01"},
        {"selected_dois": [""]},
        {"selected_dois": [CHILD, CHILD]},
        {"selected_dois": [SOURCE]},
        {"selected_dois": ["10.5555/local-retracted"]},
        {"selected_dois": [[CHILD]]},
        {"selected_dois": [CHILD.upper()]},
        {"selected_dois": [1]},
        {"selected_dois": CHILD},
        {"openalex_api_key": SECRET},
        {"query": PRIVATE},
        {"work_type": "unknown"},
    ):
        data = sign({**page, **override})
        response = book.post(RESTORE, {"text": json.dumps(data)}, 422)
        assert PRIVATE not in str(response) and SECRET not in str(response)
    for override in (
        {"index": 2},
        {"date": "2023-12-31"},
        {"doi": SOURCE},
        {"title": "<script>test</script>"},
        {"status": "untrusted"},
        {"work_id": WORK_ID},
        {"method": PRIVATE},
        {"reason": PRIVATE},
    ):
        data = deepcopy(page)
        data["items"][0].update(override)
        book.post(RESTORE, {"text": json.dumps(sign(data))}, 422)
    assert book.post(RESTORE, {"text": raw}) == page
    assert disk(tmp_path) == initial and len(wire.calls) == 2


def test_page_limit_individual_approval_and_eight_doi_bound(service, wire):
    book = Books(service)
    rows = [work(f"W2000{i:02}", f"10.5555/synthetic-{i}") for i in range(1, 21)]
    wire.page = {"meta": {"per_page": 20, "page": 10, "count": 200}, "results": rows}
    auth = args(book, page=10, limit=20, work_type="all")
    page = book.post(ROUTE, auth)
    assert page["provided"] == page["counts"]["verified"] == 20
    assert page["total"] == 200 and page["page"] == 10 and page["work_type"] == "all"
    assert "type:" not in parse_qs(urlsplit(wire.calls[-1][1]).query)["filter"][0]
    selected = [x["doi"] for x in reversed(page["items"])]
    transfer = dict(page, selected_dois=selected[:8])
    assert book.post(RESTORE, {"text": json.dumps(transfer)}) == transfer
    book.post(RESTORE, {"text": json.dumps(dict(page, selected_dois=selected[:9]))}, 422)
    assert book.post("/literature/doi/preview", {"dois": selected[:8]})["dois"] == selected[:8]
    assert len(wire.calls) == 2 and book.project() == book.before


def test_isolated_access_and_ordinary_bibliography_only(service, wire, monkeypatch):
    book = Books(service)
    old = next(x for x in book.before["literature"] if x["eligible"]["jcr"])
    book.post("/references", {"ids": [old["id"]]})
    original = book.project()
    child_requests = []

    def crossref(identifier, deadline):
        child_requests.append(identifier)
        return {
            "status": "ok",
            "message": {
                "DOI": identifier,
                "title": ["Synthetic page for a unit test"],
                "type": "journal-article",
                "container-title": ["Test journal"],
                "author": [{"family": "Example"}],
                "published-print": {"date-parts": [[2025, 5, 1]]},
                "volume": "2",
                "page": "3-5",
            },
        }

    monkeypatch.setattr(doi, "_request_doi", crossref)
    source = dict(args(book, use_openalex_key=True), openalex_api_key=SECRET)
    report = book.post(ROUTE, source)
    selected = [x["doi"] for x in report["items"] if x["status"] == "verified"]
    assert selected == [CHILD]
    next_path = "/literature/doi"
    lookup = {"dois": selected, "source": "crossref"}
    book.post(next_path, dict(lookup, preview_id=source["preview_id"], consent=True), 409)
    view = book.post(next_path + "/preview", lookup)
    assert not view["use_openalex_key"] and view["dois"] == selected
    assert not child_requests and book.project() == original
    added = book.post(next_path, dict(lookup, preview_id=view["preview_id"], consent=True))
    assert child_requests == selected and len(wire.calls) == 2
    assert added["selected_literature_ids"] == [old["id"]] and not added["selected_bibliography_ids"]
    row = next(r for r in added["literature"] if r["doi"] == CHILD)
    assert not any(row["eligible"].values()) and not row["verified"] and not row["scie"]
    assert added["search_history"][-1]["dois"] == selected
    book.post("/references", {"ids": [row["id"]]}, 422)
    book.post("/bibliography", {"ids": [row["id"]]})
    files = book.archive()
    for ext in ("ris", "enw", "csl.json"):
        assert CHILD.encode() in files["bibliography/bibliography." + ext]
        assert CHILD.encode() not in files["references/references." + ext]
    for text in (SOURCE, WORK_ID, SECRET, source["preview_id"], report["snapshot_sha256"]):
        assert text not in str(added) and text.encode() not in b"".join(files.values())


def test_inconsistent_adapter_or_exception_cannot_leak(service, wire, monkeypatch):
    from molweave.literature import citing

    book = Books(service)
    data = citing.fetch_citing(**QUERY)
    for update in ({"doi": CHILD}, {"page": 2}, {"private": PRIVATE}, {"items": []}, {"limit": 10}):
        monkeypatch.setattr(citing, "fetch_citing", lambda changes=update, **kw: {**data, **changes})
        error = book.post(ROUTE, args(book), 503)["error"]
        assert PRIVATE not in error and SOURCE not in error
    for err in (citing.CitingUnavailable(SECRET), RuntimeError(PRIVATE), ValueError(SECRET)):

        def fail(error=err, **kwargs):
            raise error

        monkeypatch.setattr(citing, "fetch_citing", fail)
        failure = book.post(
            ROUTE, dict(args(book, use_openalex_key=True), openalex_api_key=SECRET), 503
        )
        assert SECRET not in str(failure) and PRIVATE not in str(failure)
    assert len(wire.calls) == 2 and book.project() == book.before


def test_restart_preserves_reopening_but_revokes_approval(service, wire, tmp_path):
    from fastapi.testclient import TestClient

    from molweave.server import create_app

    book = Books(service)
    report = book.post(ROUTE, args(book))
    saved = json.dumps(dict(report, selected_dois=[CHILD]), ensure_ascii=False)
    ticket = args(book)
    with TestClient(create_app(tmp_path), base_url="http://127.0.0.1", client=("127.0.0.1", 4072)) as c:
        c.headers["X-MolWeave-Token"] = c.get("/api/bootstrap").json()["token"]
        response = c.post(book.path + ROUTE, json=dict(ticket, plan_id=PLAN))
        assert response.status_code == 409
        reopened = c.post(book.path + RESTORE, json={"plan_id": PLAN, "text": saved}).json()
        assert reopened == json.loads(saved)
    assert len(wire.calls) == 2


def test_double_submit_and_concurrent_project_change(service, wire, monkeypatch):
    import threading
    from concurrent.futures import ThreadPoolExecutor

    from molweave.literature import citing

    book = Books(service)
    entered, finish = threading.Event(), threading.Event()
    actual = citing.fetch_citing

    def wait_for_review(**kwargs):
        entered.set()
        assert finish.wait(5)
        return actual(**kwargs)

    monkeypatch.setattr(citing, "fetch_citing", wait_for_review)
    body = args(book)
    with ThreadPoolExecutor(max_workers=1) as pool:
        result = pool.submit(book.post, ROUTE, body)
        try:
            assert entered.wait(5)
            book.post(ROUTE, body, 409)
            book.post("/references", {"ids": []}, 409)
        finally:
            finish.set()
        assert result.result(timeout=5)["provided"] == 3
    assert len(wire.calls) == 2 and book.project() == book.before


def test_unrelated_doi_ticket_survives_read_only_views(service, wire):
    book = Books(service)
    query = {"dois": [SOURCE], "source": "openalex"}
    lookup = book.post("/literature/doi/preview", query)
    book.post(PREVIEW, QUERY)
    book.post(EXAMPLE)
    book.post(PREVIEW, dict(QUERY, page=3))
    wire.parent.update(authorships=[{"raw_author_name": "Example"}], biblio={"volume": "1"})
    result = book.post("/literature/doi", dict(query, preview_id=lookup["preview_id"], consent=True))
    assert result["search_history"][-1]["dois"] == [SOURCE]
    assert len(wire.calls) == 1


def test_external_project_change_while_answer_is_in_flight(service, wire, monkeypatch):
    from molweave.literature import citing
    from molweave.storage import Store

    book = Books(service)
    original = Store.load
    authorize = args(book)
    actual = citing.fetch_citing

    def change_revision(**kwargs):
        data = actual(**kwargs)
        monkeypatch.setattr(
            Store, "load", lambda self, pid: dict(original(self, pid), updated_at="other revision")
        )
        return data

    monkeypatch.setattr(citing, "fetch_citing", change_revision)
    error = book.post(ROUTE, authorize, 409)
    assert CHILD not in str(error) and len(wire.calls) == 2
