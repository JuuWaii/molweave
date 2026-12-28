"""Exercise the real HTTP handlers and serializers. Every upstream connection is a local test double."""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from email.message import Message
from io import BytesIO
from threading import Barrier
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from molweave import literature
from molweave.cnjournals import _online
from molweave.literature import online
from molweave.literature.search import References
from molweave.models import Lookup
from molweave.server import create_app
from tests.core.test_discovery import Desk

TEST_KEY = "TEST-OPENALEX-ONLY-0001"
API = "api.openalex.org"
CROSSREF = "api.crossref.org"
DOI = "10.5555/test-openalex-access"
ROUTE = "/literature"
SINGLE = "/literature/doi"
COMPARE = "/curation/compare"
MIXED = {"sources": ["cnjournals", "crossref", "openalex"], "terms": ["物理化学学报", "氢键"]}


@pytest.fixture
def wire(monkeypatch):
    test = SimpleNamespace(calls=[], status=200, barrier=None, title="氢键合成测试题录")

    class Connection:
        sock = None

        def __init__(self, host, timeout):
            assert host in (API, CROSSREF)
            self.host = host

        def request(self, method, path, headers):
            assert method == "GET"
            test.calls.append((self.host, path, headers))
            self.path = path
            if test.barrier:
                test.barrier.wait(5)

        def getresponse(self):
            headers = Message()
            headers["Content-Type"] = "application/json"
            status = test.status if self.host == API else 200
            if status != 200:
                headers["Retry-After"] = "43896"
                headers["Location"] = "https://example.invalid/" + TEST_KEY
                data = {"error": "test echo " + TEST_KEY}
            elif self.host == CROSSREF:
                item = {
                    "title": ["测试 DOI 对照"],
                    "type": "journal-article",
                    "DOI": DOI,
                    "container-title": ["物理化学学报"],
                    "published": {"date-parts": [[2025, 6, 1]]},
                }
                data = {"status": "ok", "message": {"items": []} if "?" in self.path else item}
            else:
                article = {
                    "id": "https://openalex.org/W1234567",
                    "doi": "https://doi.org/" + DOI,
                    "title": test.title,
                    "type": "article",
                    "is_retracted": False,
                    "publication_date": "2025-06-01",
                    "publication_year": 2025,
                    "language": "zh",
                    "primary_location": {
                        "source": {
                            "display_name": "物理化学学报",
                            "issn": ["1000-6818"],
                            "type": "journal",
                        }
                    },
                    "authorships": [{"raw_author_name": "测试甲"}],
                    "biblio": {"volume": "12", "first_page": "1", "last_page": "4"},
                }
                data = {"results": [article]} if "?" in self.path else article
            body = BytesIO(json.dumps(data).encode())
            return SimpleNamespace(status=status, headers=headers, read1=body.read1)

        def close(self):
            pass

    for module in (online, _online):
        monkeypatch.setattr(module, "HTTPSConnection", Connection)
    monkeypatch.setattr(online, "_next_crossref", 0.0)
    return test


def prepare(desk, route=ROUTE, *, keyed=True, **settings):
    args = {**desk.plan, **settings, "use_openalex_key": keyed}
    view = desk.send(route + "/preview", args)
    assert view["use_openalex_key"] is keyed
    assert view["openalex_sources"] == [s for s in view["sources"] if s in ("cnjournals", "openalex")]
    assert TEST_KEY not in str(view) and "openalex_api_key" not in str(view)
    if route == ROUTE:
        args["online"] = True
    return {**args, "consent": True, "preview_id": view["preview_id"]}


def assert_private(data):
    raw = data if isinstance(data, bytes) else json.dumps(data).encode()
    for term in (TEST_KEY, "openalex_api_key", "use_openalex_key", "openalex_sources", "Authorization"):
        assert term.lower().encode() not in raw.lower()


def test_mixed_lookup_shares_access_only_with_openalex_and_never_persists_it(
    service, wire, tmp_path, monkeypatch, caplog
):
    desk = Desk(service)
    monkeypatch.setenv("MOLWEAVE_AI_BASE_URL", "http://127.0.0.1:9876/v1")
    monkeypatch.setenv("MOLWEAVE_AI_MODEL", "TEST-AI-MODEL")
    monkeypatch.setenv("MOLWEAVE_AI_API_KEY", "TEST-AI-KEY-ONLY")
    monkeypatch.setenv("OPENALEX_API_KEY", "TEST-UNUSED-ENV-KEY")
    request = prepare(desk, **MIXED)
    assert not wire.calls
    payload = dict(request, openalex_api_key=TEST_KEY)
    model = Lookup(**payload)
    assert TEST_KEY not in repr(model) and "openalex_api_key" not in model.model_dump()
    result = desk.send(ROUTE, payload)
    desk.send(ROUTE, payload, 409)
    assert [p["count"] for p in result["search_history"][-1]["providers"]] == [1, 0, 1]
    assert sorted(host for host, *_ in wire.calls) == sorted([API, API, CROSSREF])
    for host, url, headers in wire.calls:
        assert TEST_KEY not in url and "api_key" not in url
        assert headers.get("Authorization") == ("Bearer " + TEST_KEY if host == API else None)
    (found,) = [r for r in result["literature"] if r.get("doi") == DOI]
    assert set(found["sources"]) == {"openalex", "cnjournals"} and not found["verified"]
    assert_private(result)
    reply = desk.send(
        ROUTE + "/returns",
        dict(
            desk.plan,
            updated_at=result["updated_at"],
            return_ids=[result["search_history"][-1]["return_id"]],
        ),
    )
    assert_private(reply)
    assert len(reply["rows"]) == 1
    assert [o["source"] for o in reply["rows"][0]["a"]] == ["cnjournals", "openalex"]
    assert len(wire.calls) == 3
    desk.send("/bibliography", {**desk.plan, "ids": [found["id"]]})
    assert_private(desk.send("/assistant/preview", desk.plan))
    exported = desk.archive()
    assert "literature/search-returns.json" in exported
    assert DOI.encode() in exported["bibliography/bibliography.enw"]
    for data in exported.values():
        assert_private(data)
    for file in tmp_path.rglob("project.json"):
        assert_private(file.read_bytes())
    wire.calls.clear()
    with TestClient(
        create_app(tmp_path), base_url="http://127.0.0.1:8765", client=("127.0.0.1", 4088)
    ) as client:
        state = client.get("/api/bootstrap").json()
        client.headers["X-MolWeave-Token"] = state["token"]
        desk.client = client
        assert_private(state)
        assert_private(desk.read())
        desk.send(ROUTE, payload, 409)
        desk.send(ROUTE, desk.query(sources=["openalex"], terms=["氢键"]))
        assert len(wire.calls) == 1 and "Authorization" not in wire.calls[0][2]
    assert TEST_KEY not in caplog.text


def test_single_and_dual_doi_access_are_distinct_and_do_not_mutate_the_candidate(service, wire):
    desk = Desk(service)
    args = prepare(desk, SINGLE, source="openalex", dois=[DOI])
    result = desk.send(SINGLE, dict(args, openalex_api_key=TEST_KEY))
    assert_private(result)
    candidate = next(r for r in result["literature"] if r.get("doi") == DOI)
    body = prepare(desk, COMPARE, reference_id=candidate["id"])
    assert len(wire.calls) == 1
    desk.send(COMPARE, body, 422)
    body["openalex_api_key"] = TEST_KEY
    compared = desk.send(COMPARE, body)
    assert_private(compared)
    assert all(option["record"]["doi"] == DOI for option in compared["options"])
    assert [(host, h.get("Authorization")) for host, _, h in wire.calls] == [
        (API, "Bearer " + TEST_KEY),
        (CROSSREF, None),
        (API, "Bearer " + TEST_KEY),
    ]
    assert all(TEST_KEY not in path for _, path, _ in wire.calls)
    desk.send(COMPARE, body, 409)
    assert json.loads(desk.read()) == result


def test_invalid_input_and_tampered_permission_have_no_network_effect(service, wire):
    desk = Desk(service)
    base = {**desk.plan, **MIXED}
    for extra in ({"openalex_api_key": TEST_KEY}, {TEST_KEY: True}, {"use_openalex_key": 1}):
        assert TEST_KEY not in str(desk.send(ROUTE + "/preview", base | extra, 422))
    desk.send(ROUTE + "/preview", {**desk.plan, "use_openalex_key": True}, 422)
    desk.send(SINGLE + "/preview", {**desk.plan, "dois": [DOI], "use_openalex_key": True}, 422)
    request = prepare(desk, **MIXED)
    for bad in (None, "", [TEST_KEY], {"nested": TEST_KEY}, TEST_KEY * 20, TEST_KEY + "\r\n", "short"):
        assert TEST_KEY not in str(desk.send(ROUTE, dict(request, openalex_api_key=bad), 422))
    approved = dict(request, openalex_api_key=TEST_KEY)
    for tail, headers in (("?api_key=unused", {}), ("", {"Authorization": "Bearer " + TEST_KEY})):
        response = desk.client.post(desk.base + ROUTE + tail, json=approved, headers=headers)
        assert response.status_code == 422 and TEST_KEY not in response.text
    desk.send(ROUTE, dict(approved, consent=False), 403)
    desk.send(ROUTE, dict(request, use_openalex_key=False), 409)
    desk.send(ROUTE, approved, 409)
    anonymous = prepare(desk, keyed=False, **MIXED)
    desk.send(ROUTE, dict(anonymous, openalex_api_key=TEST_KEY), 422)
    desk.send(ROUTE, dict(anonymous, use_openalex_key=True, openalex_api_key=TEST_KEY), 409)
    desk.send(ROUTE, anonymous, 409)
    desk.send(ROUTE, {"online": True, "consent": True, "openalex_api_key": TEST_KEY}, 422)
    public = "TEST-PUBLIC-ONLY"
    overlap = prepare(desk, sources=MIXED["sources"], terms=[public])
    assert public not in str(desk.send(ROUTE, dict(overlap, openalex_api_key=public), 422))
    assert not wire.calls and json.loads(desk.read()) == desk.project


def test_empty_credentials_keep_legacy_and_current_requests_anonymous(service, wire, monkeypatch):
    desk = Desk(service)
    query = {"online": True, "consent": True}
    # The original 0.1 shortcut must not be upgraded to a keyed request.
    with monkeypatch.context() as patch:
        calls = []

        def legacy(project, plan, **options):
            calls.append(options)
            return References()

        patch.setattr(literature, "search_literature", legacy)
        for extra in ({}, {"openalex_api_key": ""}, {"openalex_api_key": None}):
            assert_private(desk.send(ROUTE, query | extra))
        desk.send(ROUTE, query | {"use_openalex_key": True, "openalex_api_key": TEST_KEY}, 422)
        assert calls == [{"online": True}] * 3
    for empty in (None, ""):
        args = desk.query(sources=["openalex"], terms=["氢键"])
        assert_private(desk.send(ROUTE, dict(args, openalex_api_key=empty)))
    assert len(wire.calls) == 2
    assert all(host == API and "Authorization" not in headers for host, _, headers in wire.calls)


@pytest.mark.parametrize("status", [401, 403, 429])
def test_denied_upstream_never_retries_or_loses_other_sources(service, wire, status):
    desk = Desk(service)
    wire.status = status
    body = prepare(desk, **MIXED)
    result = desk.send(ROUTE, dict(body, openalex_api_key=TEST_KEY))
    assert_private(result)
    first, crossref, skipped = result["search_history"][-1]["providers"]
    reply = desk.send(
        ROUTE + "/returns",
        dict(
            desk.plan,
            updated_at=result["updated_at"],
            return_ids=[result["search_history"][-1]["return_id"]],
        ),
    )
    assert_private(reply)
    assert reply["rows"] == [] and "未发送" in str(reply["warnings"])
    assert [h for h, _, _ in wire.calls].count(API) == 1
    assert len(wire.calls) == 2 and crossref["source"] == "crossref" and skipped["status"] == "skipped"
    if status == 429:
        assert first["status"] == "rate_limited" and first["retry_after_seconds"] == 43896
        retry = datetime.fromisoformat(first["retry_at"])
        assert retry.tzinfo == UTC and retry.strftime("%Y-%m-%d %H:%M:%S") in first["message"]
    else:
        assert first["status"] == "auth_error" and str(status) in first["message"]


@pytest.mark.parametrize("failure", ["exception", "provider", "warning", "url"])
def test_unexpected_provider_echo_aborts_before_persistence(service, wire, monkeypatch, failure):
    desk = Desk(service)

    def reflected(*args, **kwargs):
        rows = References()
        if failure == "exception":
            raise RuntimeError("synthetic failure " + TEST_KEY)
        if failure == "provider":
            rows.search_info["providers"] = [{"message": TEST_KEY.lower()}]
        elif failure == "warning":
            rows.warnings.append(TEST_KEY)
        else:
            rows.append({"url": "https://example.invalid/" + TEST_KEY.replace("-", "%2D")})
        return rows

    monkeypatch.setattr(literature, "search_literature", reflected)
    args = dict(prepare(desk, **MIXED), openalex_api_key=TEST_KEY)
    assert_private(desk.send(ROUTE, args, 503))
    desk.send(ROUTE, args, 409)
    assert not wire.calls and json.loads(desk.read()) == desk.project


def test_simultaneous_projects_do_not_share_credentials(service, wire):
    desks = [Desk(service) for _ in range(2)]
    requests = [
        prepare(desk, keyed=index == 0, sources=["openalex"], terms=[term])
        for index, (desk, term) in enumerate(zip(desks, ("water", "ethanol"), strict=True))
    ]
    requests[0]["openalex_api_key"] = TEST_KEY
    wire.barrier = Barrier(2)
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = [pool.submit(d.send, ROUTE, r) for d, r in zip(desks, requests, strict=True)]
        for response in responses:
            result = response.result(timeout=10)
            assert_private(result)
            assert result["search_history"][-1]["returned"] == 1
    assert len(wire.calls) == 2
    for _, target, headers in wire.calls:
        assert headers.get("Authorization") == ("Bearer " + TEST_KEY if "water" in target else None)
