"""Local journal discovery and two separate approvals over synthetic HTTP responses."""

import json
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from email.message import Message
from io import BytesIO
from threading import Event
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi.testclient import TestClient

from molweave import literature
from molweave.consent import Previews
from molweave.literature import journals, online
from molweave.server import create_app
from tests.core.test_discovery import Desk

LOCAL = "/journals/local"
PREVIEW = "/journals/preview"
LOOKUP = "/journals/lookup"
SEARCH = "/literature"
FIND = "/literature/preview"
KEY = "TEST-ONLY-OPENALEX-FAKE"
ALEX = "api.openalex.org"
NAME = "合成材料测试刊"
TITLE = "Synthetic Materials Test"
FIRST = "0317-8471"
ISSN = "1050-124X"
DOI = "10.5555/molweave-journal-test"
PAPER = "Hydrogen bonds in a synthetic material"
SCOPE = {
    "sources": ["openalex"],
    "terms": ["hydrogen bonds"],
    "limit": 12,
    "date_from": "2025-01-01",
    "date_to": "2025-12-31",
}


def publication(n=1, *, kind="article", source_type="journal", codes=None):
    return {
        "id": f"https://openalex.org/W12345{n}",
        "doi": "https://doi.org/" + (DOI if n == 1 else DOI + f"-{n}"),
        "title": PAPER if n == 1 else f"{PAPER} {n}",
        "type": kind,
        "is_retracted": False,
        "publication_date": "2025-06-01",
        "publication_year": 2025,
        "language": "en",
        "primary_location": {
            "source": {
                "display_name": TITLE,
                "issn": [FIRST, ISSN] if codes is None else codes,
                "issn_l": ISSN,
                "type": source_type,
            }
        },
        "authorships": [{"raw_author_name": "Example A"}],
        "biblio": {"volume": "3", "first_page": "21", "last_page": "27"},
    }


@pytest.fixture
def wire(monkeypatch):
    match = {
        "type": "journal",
        "id": "https://openalex.org/S1002",
        "display_name": TITLE,
        "alternate_titles": [NAME],
        "issn_l": FIRST,
        "issn": [FIRST, ISSN, "0000-0000"],
        "is_oa": True,
    }
    rows = [
        dict(
            match,
            id="https://openalex.org/S1001",
            display_name=TITLE + " Letters",
            alternate_titles=["合成材料测试刊快报"],
            issn=[FIRST],
        ),
        match,
        dict(
            match,
            id="https://openalex.org/S1003",
            display_name=TITLE + " Archive",
            alternate_titles=[],
            issn=[],
            issn_l=ISSN,
        ),
        dict(match, id="https://openalex.org/S1004", type="repository"),
    ]
    test = SimpleNamespace(
        calls=[],
        status=200,
        catalog={"results": rows, "meta": {"count": 14, "page": 1, "per_page": 10}},
        works=[publication()],
        headers={},
    )

    class Connection:
        sock = None

        def __init__(self, host, timeout):
            assert host in (ALEX, "api.crossref.org", "doaj.org") and 0 < timeout <= 10
            self.host = host

        def request(self, method, path, headers):
            assert method == "GET"
            self.path = path
            test.calls.append((self.host, path, headers))

        def getresponse(self):
            headers = Message()
            headers["Content-Type"] = "application/json"
            for k, v in test.headers.items():
                headers[k] = v
            status = test.status if self.host == ALEX else 200
            if status != 200:
                data = {"error": "SYNTHETIC PRIVATE MESSAGE " + KEY}
            elif self.host == ALEX:
                data = test.catalog if self.path.startswith("/sources?") else {"results": test.works}
            elif self.host == "api.crossref.org":
                item = {
                    "type": "journal-article",
                    "DOI": DOI,
                    "title": [PAPER],
                    "author": [{"family": "Example A"}],
                    "container-title": [TITLE],
                    "published": {"date-parts": [[2025, 6, 1]]},
                    "ISSN": [FIRST, ISSN],
                }
                data = {"status": "ok", "message": {"items": [item]}}
            else:
                data = {
                    "results": [
                        {
                            "id": "a" * 32,
                            "bibjson": {
                                "title": PAPER,
                                "identifier": [{"type": "doi", "id": DOI}],
                                "journal": {"title": TITLE, "issns": [FIRST, ISSN]},
                                "author": [{"name": "Example A"}],
                                "year": "2025",
                                "month": "06",
                                "day": "01",
                            },
                        }
                    ]
                }
            body = BytesIO(json.dumps(data).encode())
            return SimpleNamespace(status=status, headers=headers, read1=body.read1)

        def close(self):
            pass

    monkeypatch.setattr(online, "HTTPSConnection", Connection)
    monkeypatch.setattr(online, "_next_crossref", 0.0)
    monkeypatch.setattr(online, "_next_doaj", 0.0)
    return test


def confirm(d, name=NAME, *, keyed=False):
    body = dict(d.plan, name=name, use_openalex_key=keyed)
    v = d.send(PREVIEW, body)
    return v, dict(
        body, consent=True, preview_id=v["preview_id"], **({"openalex_api_key": KEY} if keyed else {})
    )


def search(d, **options):
    q = {**d.plan, **SCOPE, **options}
    view = d.send(FIND, q)
    return view, dict(q, consent=True, online=True, preview_id=view["preview_id"])


def test_directory_is_offline_and_can_supersede_a_pending_request(service, wire):
    d = Desk(service)
    before = d.read()
    _, ticket = confirm(d)

    def local(name):
        return d.send(LOCAL, dict(d.plan, name=name))

    all_rows = local("")
    assert all_rows["received"] == all_rows["total"] == len(all_rows["rows"]) == 64
    assert all_rows["source"] == "local" and not all_rows["skipped"]
    rows = local("物理学报")["rows"]
    assert len(rows) >= 2 and not any("selected" in r for r in rows)
    hit = next(r for r in rows if r["display_name"] == "物理学报")
    for name in ("Acta Physica Sinica", "10003290", "1000-3290"):
        row = local(name)["rows"][0]
        assert row["issns"] == hit["issns"] and row["id"] == "1000-3290"
        if name.startswith("Acta"):
            assert row["matched_alias"] == name
    assert not local("不存在的测试刊")["rows"]
    for value in ("1000-3291", "eISSN 0000-0000"):
        issue = d.send(LOCAL, dict(d.plan, name=value), 422)
        assert "校验位" in issue["error"] and value not in str(issue)
    d.send(LOOKUP, ticket, 409)
    assert not wire.calls and d.read() == before


@pytest.mark.parametrize("keyed", [True, False])
def test_only_one_query_transmits_the_name_and_nothing_else(
    service, wire, keyed, monkeypatch, tmp_path, caplog
):
    d = Desk(service)
    monkeypatch.setenv("OPENALEX_API_KEY", "TEST-UNUSED-ENV")
    monkeypatch.setenv("HTTPS_PROXY", "https://example.invalid/")
    before = d.read()
    v, body = confirm(d, keyed=keyed)
    assert not wire.calls and v["expires_in"] == 600
    assert v["sources"] == v["openalex_sources"] == ["openalex"]
    assert v["use_openalex_key"] is keyed
    (q,) = v["queries"]
    assert q["endpoint"] == "https://api.openalex.org/sources"
    assert set(q["params"]) == {"search", "filter", "per_page", "select"}
    assert q["params"]["search"] == NAME and q["params"]["filter"] == "type:journal"
    assert q["params"]["per_page"] == 10
    r = d.send(LOOKUP, body)
    d.send(LOOKUP, body, 409)
    (call,) = wire.calls
    host, path, headers = call
    assert q["url"] == "https://" + host + path and urlsplit(path).path == "/sources"
    assert parse_qs(urlsplit(path).query) == {k: [str(val)] for k, val in q["params"].items()}
    assert headers.get("Authorization") == ("Bearer " + KEY if keyed else None)
    assert "TEST-UNUSED-ENV" not in str(headers)
    assert KEY not in path and KEY not in str([v, r, caplog.text])
    assert "private-fixture-name" not in str([v, r, call])
    assert (r["total"], r["received"], r["skipped"]) == (14, 4, 1)
    assert [j["id"] for j in r["rows"]] == ["S1001", "S1002", "S1003"]
    _, chosen, missing = r["rows"]
    assert chosen["matched_alias"] == NAME and chosen["issns"] == [FIRST, ISSN]
    assert missing["issn_l"] == ISSN and not missing["issns"]
    assert d.read() == before
    for data in [*d.archive().values(), *(p.read_bytes() for p in tmp_path.rglob("project.json"))]:
        assert KEY.encode() not in data and NAME.encode() not in data and b"S1002" not in data
    assert len(wire.calls) == 1


@pytest.mark.parametrize("endpoint", [LOCAL, PREVIEW, LOOKUP])
def test_only_small_same_origin_json_without_other_project_data(service, wire, endpoint):
    d = Desk(service)
    before = d.read()
    path = d.base + endpoint
    options = dict(d.plan, name=NAME)
    if endpoint == LOOKUP:
        _, options = confirm(d)
    for extra in ({"terms": ["not accepted"]}, {"source": "openalex"}, {"subject": KEY}, {KEY: KEY}):
        assert KEY not in str(d.send(endpoint, options | extra, 422))
    for suffix, header in (
        ("?alias=private", {}),
        ("", {"authorization": "Bearer " + KEY}),
        ("", {"x-api-key": KEY}),
    ):
        r = d.client.post(path + suffix, json=options, headers=header)
        assert r.status_code == 422 and KEY not in r.text
    r = d.client.post(path, json=options, headers={"x-molweave-token": "no"})
    assert r.status_code == 403
    assert (
        d.client.post(
            path, content=b'{"name":"a","name":"b"}', headers={"content-type": "application/json"}
        ).status_code
        == 422
    )
    d.send(endpoint, dict(options, name="x" * 4097), 413)
    assert not wire.calls and d.read() == before


def test_invalid_query_or_replayed_ticket_never_transmits(service, wire, monkeypatch):
    d = Desk(service)
    for name in (
        "",
        " ",
        ISSN,
        "https://example.invalid/",
        NAME + "\t",
        NAME + "\n",
        NAME + "\u202e",
        "name@example.invalid",
        "../file",
        1,
        "A" * 121,
    ):
        d.send(PREVIEW, dict(d.plan, name=name), 422)
    for endpoint in (PREVIEW, LOCAL):
        d.send(endpoint, dict(d.plan, name=NAME, openalex_api_key=KEY), 422)
    d.send(LOCAL, dict(d.plan, name=NAME, use_openalex_key=True), 422)
    d.send(PREVIEW, dict(d.plan, name=NAME, use_openalex_key=1), 422)
    for keyed, extra, expected in (
        (False, {"consent": False}, 403),
        (False, {"name": NAME + "甲"}, 409),
        (False, {"plan_id": "other"}, 409),
        (False, {"use_openalex_key": True}, 409),
        (False, {"openalex_api_key": KEY}, 422),
        (True, {"openalex_api_key": None}, 422),
        (True, {"openalex_api_key": "bad"}, 422),
        (True, {"openalex_api_key": KEY + " "}, 422),
        (True, {"openalex_api_key": [KEY]}, 422),
    ):
        _, q = confirm(d, keyed=keyed)
        assert KEY not in str(d.send(LOOKUP, q | extra, expected))
        d.send(LOOKUP, q, 409)
    _, q = confirm(d)
    d.send(LOOKUP, dict(q, plan_id=d.plan["plan_id"], preview_id=search(d)[0]["preview_id"]), 409)
    second = Desk(service)
    second.send(LOOKUP, q, 409)
    _, first = confirm(d)
    _, changed = confirm(d)
    d.send(LOOKUP, first, 409)
    d.send(SEARCH, dict(search(d)[1], preview_id=changed["preview_id"]), 409)
    monkeypatch.setattr(Previews, "TTL", 0)
    d.send(LOOKUP, confirm(d)[1], 409)
    assert not wire.calls and json.loads(d.read()) == d.project


def test_no_hidden_request_when_double_clicked(service, wire, monkeypatch):
    d = Desk(service)
    _, body = confirm(d)
    waiting, proceed = Event(), Event()
    original = Previews.consume

    def pause(self, kind, project, data, key):
        waiting.set()
        assert proceed.wait(5)
        return original(self, kind, project, data, key)

    monkeypatch.setattr(Previews, "consume", pause)
    with ThreadPoolExecutor(max_workers=1) as pool:
        first = pool.submit(d.client.post, d.base + LOOKUP, json=body)
        try:
            assert waiting.wait(5)
            d.send(LOOKUP, body, 409)
        finally:
            proceed.set()
        assert first.result().status_code == 200
    d.send(LOOKUP, body, 409)
    assert len(wire.calls) == 1 and json.loads(d.read()) == d.project


@pytest.mark.parametrize("status", [200, 302, 401, 403, 429, 500])
def test_failure_is_single_use_no_fallback_and_no_reflection(service, wire, status, caplog):
    d = Desk(service)
    before = d.read()
    wire.status = status
    wire.headers = {"Location": "https://example.invalid/" + KEY, "Retry-After": "120"}
    _, q = confirm(d, keyed=True)
    r = d.send(LOOKUP, q, 503)
    assert KEY not in str([r, caplog.text]) and "example.invalid" not in str(r)
    if status == 429:
        assert "限流" in r["error"] and "2 分钟" in r["error"] and "UTC" in r["error"]
    if status in (401, 403):
        assert str(status) in r["error"]
    d.send(LOOKUP, q, 409)
    assert d.send(LOCAL, dict(d.plan, name="物理学报"))["rows"]
    assert len(wire.calls) == 1 and d.read() == before


def test_no_forward_or_free_text_on_adapter_error(service, wire, monkeypatch):
    d = Desk(service)
    raw = journals.preview_journals(NAME)
    for extra in (
        {"url": "https://api.openalex.org/works?"},
        {"endpoint": "https://example.invalid/"},
        {"params": {"extra": "material"}},
        {"source": "crossref"},
    ):
        mutation = deepcopy(raw)
        mutation["queries"][0].update(extra)
        with monkeypatch.context() as patch:
            patch.setattr(journals, "preview_journals", lambda _, data=mutation: data)
            d.send(PREVIEW, dict(d.plan, name=NAME), 409)
    assert not wire.calls
    wire.catalog["meta"]["unused"] = KEY
    d.send(LOOKUP, confirm(d, keyed=True)[1], 503)
    assert len(wire.calls) == 1
    projected = journals.local_journals("物理学报")
    projected.update(source="openalex", name=NAME)
    for j, id_ in zip(projected["rows"], ["S1001", "S1002"], strict=True):
        j["id"] = id_
    for bad in (
        {"issns": ["0000-0000"]},
        {"extra": KEY},
        {"id": "https://example.invalid"},
        {"publisher": KEY},
    ):
        mutated = deepcopy(projected)
        mutated["rows"][0].update(bad)
        with monkeypatch.context() as patch:
            patch.setattr(journals, "lookup_journals", lambda name, data=mutated, **kw: data)
            assert KEY not in str(d.send(LOOKUP, confirm(d, keyed=True)[1], 503))
    assert len(wire.calls) == 1 and json.loads(d.read()) == d.project


def test_journal_to_exact_article_retrieval_restart_and_exports(service, wire, tmp_path):
    d = Desk(service)
    projected = d.send(LOOKUP, confirm(d, keyed=True)[1])
    chosen = projected["rows"][1]["issns"][1]
    assert len(wire.calls) == 1 and chosen == ISSN
    wire.calls.clear()
    wrong = publication(4, codes=[FIRST])
    wrong["locations"] = [publication()["primary_location"]]
    wire.works = [
        publication(),
        publication(2, kind="review"),
        publication(3, kind="dataset"),
        wrong,
        publication(5, codes=[]),
        publication(6, source_type="repository"),
    ]
    args = {
        "sources": ["openalex", "crossref", "doaj"],
        "journal_issn": "1050124x",
        "page": 2,
        "openalex_journals_only": True,
    }
    v, q = search(d, **args)
    assert not wire.calls and v["openalex_journals_only"] and v["journal_issn"] == ISSN
    assert NAME not in str(v) and "S1002" not in str(v)
    assert v["use_openalex_key"] is False
    assert [i.get("openalex_journals_only") for i in v["queries"]] == [True, None, None]
    assert v["queries"][0]["params"]["filter"] == (
        "from_publication_date:2025-01-01,to_publication_date:2025-12-31,is_retracted:false,"
        "primary_location.source.type:journal,type:article|review,primary_location.source.issn:" + ISSN
    )
    # A directory approval cannot provide a key or permission to the new article search.
    saved = d.send(SEARCH, q)
    d.send(SEARCH, q, 409)
    assert sorted("https://" + h + u for h, u, _ in wire.calls) == sorted(
        i["url"] for i in v["queries"]
    )
    assert all("Authorization" not in headers and NAME not in url for _, url, headers in wire.calls)
    (entry,) = saved["search_history"]
    assert entry["openalex_journals_only"] is True and entry["journal_issn"] == ISSN
    alex = next(i for i in entry["providers"] if i["source"] == "openalex")
    assert alex["rejected_issn"] == alex["rejected_journal_type"] == 2
    assert alex["openalex_journals_only"] is True and alex["count"] == 2
    found = [r for r in saved["literature"] if r.get("doi", "").startswith(DOI)]
    assert {r["doi"] for r in found} == {DOI, DOI + "-2"}
    main = next(r for r in found if r["doi"] == DOI)
    assert set(main["sources"]) == set(args["sources"])
    assert all(not r["verified"] and not r["scie"] and not any(r["eligible"].values()) for r in found)
    assert all(
        r.get("openalex_journals_only", False) is (r["source"] == "openalex")
        and r["journal_issn"] == ISSN
        for r in main["source_records"]
    )
    d.send("/references", {"ids": [main["id"]]}, 422)
    d.send("/bibliography", dict(d.plan, ids=[main["id"]]))
    exported = d.archive()
    assert json.loads(exported["metadata/searches.json"]) == [entry]
    for doc in ("report.md", "report.html"):
        text = exported[doc].decode().replace(r"\-", "-")
        assert "OpenAlex 仅期刊论文和综述" in text and ISSN in text
        assert "主来源或类型不符 2 条" in text and "刊号缺失或不符 2 条" in text
    for suffix in ("ris", "enw", "json"):
        assert any(
            k.startswith("bibliography/bibliography.")
            and k.endswith("." + suffix)
            and DOI.encode() in data
            for k, data in exported.items()
        )
    assert all(KEY.encode() not in data and b"S1002" not in data for data in exported.values())
    assert not json.loads(exported["metadata/evidence.json"])
    # Reopen on a fresh service and explicitly request only the next page.
    with TestClient(
        create_app(tmp_path), base_url="http://127.0.0.1:8765", client=("127.0.0.1", 4070)
    ) as c:
        c.headers["X-MolWeave-Token"] = c.get("/api/bootstrap").json()["token"]
        state = c.get(d.base).json()
        assert state["search_history"] == [entry] and state["selected_bibliography_ids"] == [main["id"]]
        repeat = {
            k: entry[k]
            for k in (
                "terms",
                "limit",
                "plan_id",
                "sources",
                "date_from",
                "date_to",
                "journal_issn",
                "openalex_journals_only",
            )
        }
        v2 = c.post(d.base + FIND, json=repeat | {"page": 3}).json()
        assert v2["openalex_journals_only"] and not v2["use_openalex_key"] and len(wire.calls) == 3
        assert v2["queries"][0]["params"]["page"] == 3
        payload = repeat | {"page": 3, "preview_id": v2["preview_id"], "online": True, "consent": True}
        result = c.post(d.base + SEARCH, json=payload).json()
        assert len(wire.calls) == 6 and result["search_history"][-1]["added"] == 0
        assert [e["page"] for e in result["search_history"]] == [2, 3]


def test_scope_explicit_default_and_rejection_without_network(service, wire):
    d = Desk(service)
    reason = "openalex_journals_only"
    for bad in ("true", 1, 0, None, [], {}):
        d.send(FIND, {**d.plan, **SCOPE, reason: bad}, 422)
    for source in ("crossref", "doaj", "cnjournals", "europe_pmc", "cn_doaj", "cn_crossref"):
        d.send(FIND, {**d.plan, **SCOPE, "sources": [source], reason: True}, 422)
    for change in (
        {"journal_issn": FIRST},
        {reason: False},
        {"sources": ["crossref", "openalex"]},
        {"page": 2},
    ):
        _, q = search(d, openalex_journals_only=True, journal_issn=ISSN)
        d.send(SEARCH, q | change, 409)
        d.send(SEARCH, q, 409)
    assert not wire.calls
    for scope in ({}, {reason: False}, {reason: True}, {"journal_issn": ISSN}):
        v, q = search(d, **scope)
        flagged = scope.get(reason, False)
        assert v.get(reason, False) is flagged
        assert ("primary_location.source.type:journal" in v["queries"][0]["params"]["filter"]) == bool(
            flagged or scope.get("journal_issn")
        )
        wire.works = [
            publication(),
            publication(2, kind="dataset"),
            publication(3, source_type="repository"),
        ]
        data = d.send(SEARCH, q)
        entry = data["search_history"][-1]
        assert (reason in entry) == flagged
        (provider,) = entry["providers"]
        assert provider["count"] == (1 if flagged or "journal_issn" in scope else 3)
    assert len(wire.calls) == 4


@pytest.mark.parametrize(
    "change", ["openalex_journals_only", "url", "params", "journal_issn", "source"]
)
def test_wrong_adapter_condition_cannot_be_authorized(service, wire, monkeypatch, change):
    d = Desk(service)
    preview = literature.preview_search

    def corrupt(*a, **kw):
        view = preview(*a, **kw)
        if change == "openalex_journals_only":
            view.pop(change)
        else:
            view["queries"][0][change] = {} if change == "params" else "changed"
        return view

    monkeypatch.setattr(literature, "preview_search", corrupt)
    d.send(FIND, {**d.plan, **SCOPE, "journal_issn": ISSN, "openalex_journals_only": True}, 409)
    assert not wire.calls and json.loads(d.read()) == d.project
