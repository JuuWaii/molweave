"""One saved entry, one authorized request. All bibliographic data here are invented."""

import json
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from io import BytesIO
from threading import Event
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import pytest

from molweave import bibliography, records
from molweave.consent import Previews
from molweave.literature import online
from tests.core.test_byline_review import get_bytes
from tests.core.test_instances import request, server
from tests.core.test_library import PLAN, Books
from tests.core.test_report_check import inspect, original, unpack

PREVIEW, SEARCH, APPLY, REVOKE = ("/doi-finder/" + k for k in ("preview", "search", "apply", "revoke"))
TITLE = "CO 在氧化物上的吸附模型"
EN = "CO on a model oxide: a synthetic title"
DOI = "10.5555/mw-97-synthetic"
ISSN = "0567-7351"
OTHER = "1050-124X"
CANARY = "PRIVATE-UNUSED-FIELD"
INDEX = {"mode": "index", "issn": ISSN, "year": "2025", "volume": "83", "locator": "52"}
BY_TITLE = {"mode": "title", "title": EN}
LOCAL = {
    "title": TITLE,
    "journal": "教学材料刊",
    "authors": ["合成甲", "合成乙"],
    "date": "2025",
    "volume": "83",
    "issue": "3",
    "pages": "52-61",
}


def deposit(**overrides):
    return {
        "type": "journal-article",
        "DOI": DOI.upper(),
        "title": [EN],
        "container-title": ["Model Journal"],
        "issued": {"date-parts": [[2025, 3]]},
        "volume": "83",
        "issue": "3",
        "page": "52",
        "ISSN": [ISSN],
        "abstract": CANARY,
        "author": [{"name": CANARY}],
        "URL": "https://example.invalid",
        **overrides,
    }


def response(*items):
    return {
        "status": "ok",
        "message-type": "work-list",
        "message": {
            "total-results": len(items),
            "items-per-page": 5,
            "query": {"start-index": 0},
            "items": list(items),
        },
    }


@pytest.fixture
def wire(monkeypatch):
    # Stop at the TLS transport so that parameter disclosure, encoding and the shared rate gate run.
    test = SimpleNamespace(calls=[], gate=[], data=response(deposit()), status=200)

    class Peer:
        sock = None

        def __init__(self, host, timeout):
            assert host == "api.crossref.org" and 0 < timeout <= 10

        def request(self, method, path, headers):
            test.calls.append((method, path, headers))

        def getresponse(self):
            if isinstance(test.data, Exception):
                raise test.data
            content = test.data if isinstance(test.data, bytes) else json.dumps(test.data).encode()
            return SimpleNamespace(status=test.status, headers={}, read1=BytesIO(content).read1)

        def close(self):
            pass

    monkeypatch.setattr(online, "HTTPSConnection", Peer)
    monkeypatch.setattr(
        online, "crossref_slot", lambda deadline: nullcontext(test.gate.append(deadline))
    )
    monkeypatch.setenv("OPENALEX_API_KEY", CANARY)
    return test


def imported(d):
    text = f"[1] 合成甲, 合成乙. {TITLE}[J]. 教学材料刊, 2025, 83(3): 52-61."
    body = {
        "format": "auto",
        "source": "auto",
        "review_items": True,
        "text": bibliography.decode_text(text.encode("gb18030")),
    }
    v = d.post("/literature/import/preview", body)
    p = d.post(
        "/literature/import", dict(body, selected_indices=[1], consent=True, preview_id=v["preview_id"])
    )
    (r,) = [r for r in p["literature"] if r.get("import_format") == "gb-journal"]
    assert not r["doi"] and not r.get("issn") and r["pages"] == "52-61"
    return r


def target(d, ref, query=BY_TITLE):
    return {
        "plan_id": PLAN,
        "updated_at": d.project()["updated_at"],
        "reference_id": ref["id"],
        "query": query,
    }


def confirm(d, body):
    view = d.post(PREVIEW, body)
    return dict(body, preview_id=view["preview_id"], consent=True)


def pick(body, result, position=1, identifier=DOI):
    return dict(body, result_id=result["result_id"], doi=identifier, position=position, reviewed=True)


def test_preview_single_journal_source_positions_and_only_doi_roundtrip(service, wire, tmp_path):
    d = Books(service, CANARY)
    ref = imported(d)
    body = target(d, ref, INDEX)
    saved = d.project()
    path = tmp_path / d.id / "project.json"
    before = path.read_bytes()
    wire.data = response(
        deposit(ISSN=[]),
        deposit(),
        deposit(ISSN=[OTHER]),
        deposit(type="component"),
        deposit(DOI="10.5555/../x"),
    )
    v = d.post(PREVIEW, body)
    assert not wire.calls and not wire.gate
    assert v["provider"] == "Crossref" and v["endpoint"] == "https://api.crossref.org/works"
    assert v["params"] == {
        "query.bibliographic": "2025 83 52",
        "filter": "issn:" + ISSN,
        "rows": "5",
        "select": "DOI,type,title,container-title,ISSN,issued,volume,issue,page,article-number,update-to,updated-by",
    }
    operation = dict(body, preview_id=v["preview_id"], consent=True)
    result = d.post(SEARCH, operation)
    d.post(SEARCH, operation, 409)
    assert result["params"] == v["params"] and len(wire.gate) == 1
    ((method, request_path, headers),) = wire.calls
    assert method == "GET" and urlsplit(request_path).path == "/works"
    assert parse_qs(urlsplit(request_path).query) == {k: [v] for k, v in v["params"].items()}
    assert set(headers) == {"User-Agent", "Accept"}
    assert all(text not in str(wire.calls) for text in [TITLE, CANARY, ref["id"], d.id, PLAN])
    assert result["returned"] == 5 and [s["position"] for s in result["skipped"]] == [1, 3, 4, 5]
    assert CANARY not in str(result) and "example.invalid" not in str(result)
    (item,) = result["items"]
    assert (item["position"], item["doi"], item["url"]) == (2, DOI, "https://doi.org/" + DOI)
    assert item["date"] == "2025-03" and item["can_apply"] and item["issns"] == [ISSN]
    checks = {row["label"]: row for row in item["checks"]}
    assert checks["出版日期"]["status"] == checks["页码"]["status"] == "partial"
    assert "首页" in checks["页码"]["note"] and checks["ISSN"]["status"] == "missing"
    assert checks["题名"]["original"] == TITLE and checks["题名"]["candidate"] == EN
    selection = pick(body, result, 2)
    selected = d.post(APPLY, selection)
    assert selected == {"position": 2, "doi": DOI, "reference_id": ref["id"]}
    d.post(APPLY, selection, 409)
    assert path.read_bytes() == before and d.project() == saved and len(wire.calls) == 1
    form = {
        "reference_id": ref["id"],
        "fields": dict(LOCAL, doi=selected["doi"]),
        "basis": "已核教学期刊卷页与原刊署名",
    }
    v = d.post("/curation/preview", form)
    assert not v["record"]["curation"]["original"]["doi"] and v["record"]["pages"] == "52-61"
    save = dict(form, preview_id=v["preview_id"], confirmed=True)
    d.post("/curation/save", dict(save, confirmed=False), 403)
    assert path.read_bytes() == before
    p = d.save(form)
    (book,) = p["curated"]
    assert not any(book[k] for k in ("verified", "method_verified", "scie"))
    assert book["rankings"] == {"jcr": [], "cas": []} and not p["selected_bibliography_ids"]
    assert p["literature"] == saved["literature"] and p["search_history"] == saved["search_history"]
    d.post("/references", {"ids": [book["id"]]}, 404)
    d.post("/bibliography", {"ids": [book["id"]]})
    package = original(d.client, d.path)
    assert inspect(d.client, package)["counts"]["bibliography"] == 1
    files = unpack(package)
    assert all(EN.encode() not in raw for raw in files.values())
    assert (
        result["result_id"].encode() not in path.read_bytes() and EN.encode() not in path.read_bytes()
    )
    frozen = path.read_bytes()
    with server(tmp_path, tmp_path / "reopen.log") as (_, port):
        p = request(port, d.path)
        assert p["curated"] == [book] and p["selected_bibliography_ids"] == [book["id"]]
        restored = next(r for r in p["literature"] if r["id"] == ref["id"])
        assert json.loads(frozen)["literature"] == json.loads(before)["literature"]
        # GET recalculates the rolling date window. The isolated fixture pins a different day.
        assert {k for k in (*restored, *ref) if restored.get(k) != ref.get(k)} <= {
            "date_status",
            "evidence",
        }
        assert frozen == path.read_bytes()
        for ext in ("ris", "enw", "csl.json"):
            binary = get_bytes(port, d.path + "/bibliography." + ext)
            assert files["bibliography/bibliography." + ext] == binary
            if ext == "csl.json":
                (entry,) = json.loads(binary)
                assert entry["author"] == [{"literal": n} for n in LOCAL["authors"]]
                assert (entry["DOI"], entry["title"], entry["container-title"], entry["page"]) == (
                    DOI,
                    TITLE,
                    LOCAL["journal"],
                    "52-61",
                )
            else:
                (entry,) = bibliography.parse(binary.decode())["records"]
                assert entry["doi"] == DOI and all(entry[k] == value for k, value in LOCAL.items())


def test_title_is_exact_not_identity_and_same_title_may_have_several_dois(service, wire):
    d = Books(service)
    row = imported(d)
    body = target(d, row, {"mode": "title", "title": TITLE})
    wire.data = response(
        deposit(title=[TITLE.replace("CO", "Co")], ISSN=[], issued={"date-parts": [[2024]]}),
        deposit(title=[TITLE], DOI=DOI + "-b"),
        deposit(title=[TITLE], DOI=DOI + "-c", issued={"date-parts": [[2025, 2, 30]]}),
        deposit(title=[], volume=None, issue=None, ISSN=[OTHER], page="", **{"article-number": "e015"}),
        deposit(title=["H<sub>2</sub>O"], DOI=DOI + "-d", issued={"date-parts": [[2025, 4, 2]]}),
    )
    v = d.post(PREVIEW, body)
    assert set(v["params"]) == {"query.bibliographic", "select", "rows"}
    result = d.post(SEARCH, dict(body, preview_id=v["preview_id"], consent=True))
    first, second, third, fourth, fifth = result["items"]
    assert parse_qs(urlsplit(wire.calls[0][1]).query)["query.bibliographic"] == [TITLE]
    assert first["title"].startswith("Co ") and first["date"] == "2024"
    assert {c["label"] for c in first["checks"] if c["status"] == "different"} >= {"题名", "出版日期"}
    assert all("同题名" in str(item["warnings"]) for item in [second, third])
    assert third["date"] == "" and not fourth["title"] and not fourth["pages"]
    assert fourth["article_number"] == "e015" and fourth["doi"] == first["doi"]
    assert (
        "同一 DOI" in str(fourth["warnings"])
        and fifth["title"] == "H₂O"
        and fifth["date"] == "2025-04-02"
    )
    d.post(APPLY, pick(body, result, 3, DOI + "-b"), 409)
    d.post(APPLY, pick(body, result, 3, DOI + "-c"), 409)
    assert not d.project()["curated"]


@pytest.mark.parametrize("kind", ["manual", "corrected", "reused"])
def test_existing_ordinary_copy_gets_separate_correctable_version(service, wire, kind):
    d = Books(service)
    form = {"fields": LOCAL, "basis": "初次人工确认"}
    if kind == "corrected":
        form["reference_id"] = imported(d)["id"]
    elif kind == "reused":
        other = Books(service, "另一独立教学项目")
        (source,) = other.save(form)["curated"]
        data = {"source_project_id": other.id, "ids": [source["id"]]}
        v = d.post("/curation/reuse/preview", data)
        p = d.post("/curation/reuse", dict(data, confirmed=True, preview_id=v["preview_id"]))
    if kind != "reused":
        p = d.save(form)
    (book,) = p["curated"]
    d.post("/bibliography", {"ids": [book["id"]]})
    body = target(d, book)
    suggestion = d.post(SEARCH, confirm(d, body))
    user_choice = d.post(APPLY, pick(body, suggestion))["doi"]
    assert d.project()["selected_bibliography_ids"] == [book["id"]]
    payload = {
        "fields": dict(LOCAL, doi=user_choice),
        "basis": "另查原刊并逐项核实",
        "reference_id": book["id"],
    }
    d.post("/curation/preview", dict(payload, fields=LOCAL), 422)
    v = d.post("/curation/preview", payload)
    assert "取消原条目" in str(v["warnings"])
    updated = d.save(payload)
    first, second = updated["curated"]
    assert first == book and second["curation"]["reference_id"] == book["id"]
    assert second["curation"]["original"]["pages"] == "52-61" and second["doi"] == DOI
    assert not updated["selected_bibliography_ids"]
    available = records.ordinary_rows(updated)
    assert second in available and first not in available
    d.post(PREVIEW, target(d, book), 409)
    d.post(PREVIEW, target(d, second), 422)
    d.post("/bibliography", {"ids": [book["id"]]}, 409)
    d.post("/bibliography", {"ids": [second["id"]]})
    remove = {"reference_id": book["id"], "confirmed": True}
    d.post("/curation/remove", remove, 409)
    restored = d.post("/curation/remove", dict(remove, reference_id=second["id"]))
    assert restored["curated"] == [book] and book in records.ordinary_rows(restored)
    assert not restored["selected_bibliography_ids"]


def test_invalid_or_additional_fields_do_not_leak_or_trigger_a_request(service, wire, caplog):
    d = Books(service)
    row = imported(d)
    body = target(d, row)
    url = d.path + PREVIEW
    for title in (
        "a",
        "S" * 501,
        "原刊\n备注",
        "CO\u200b试样",
        "原文 https://example.invalid",
        "/Users/example/secret.xyz",
        "token: do-not-send",
        "api_key=example",
        "ＪＯ － 附注",
        "摘要：未公开",
        "O 0.0 0.12 -2.5",
        "InChI 1S/CH4/h1H4",
    ):
        d.post(PREVIEW, dict(body, query=dict(BY_TITLE, title=title)), 422)
    for change in (
        {"issn": "0000-0000"},
        {"issn": "0567-7352"},
        {"year": 2025},
        {"year": "20X5"},
        {"locator": "52-61"},
        {"locator": "52–61"},
        {"locator": "1&token=xx"},
        {"locator": "abc"},
        {"volume": "../100"},
        {"volume": "sk-SYNTHETIC_SECRET"},
        {"volume": None},
        {"title": "不可两路"},
        {"source": "other"},
    ):
        d.post(PREVIEW, dict(body, query=INDEX | change), 422)
    for extra in ({"authors": [CANARY]}, {"api_key": CANARY}, {CANARY: True}, {"consent": True}):
        reply = d.post(PREVIEW, body | extra, 422)
        assert CANARY not in str(reply)
    c = d.client
    assert c.post(url + "?x=1", json=body).status_code == 422
    assert c.post(url, json=body, headers={"X-Api-Key": CANARY}).status_code == 422
    assert c.post(url, json=body, headers={"X-MolWeave-Token": "wrong"}).status_code == 403
    assert c.post(url, json={"test": "a" * 8300}).status_code == 413
    duplicated = json.dumps(body)[:-1] + ', "plan_id": "fake"}'
    assert (
        c.post(url, content=duplicated, headers={"Content-Type": "application/json"}).status_code == 422
    )
    ref = next(r for r in d.before["literature"] if r["verified"])
    d.post(PREVIEW, target(d, ref), 422)
    d.post(PREVIEW, dict(body, updated_at="old"), 409)
    d.post(PREVIEW, dict(body, plan_id="other"), 409)
    assert not wire.calls and CANARY not in caplog.text


def test_revoked_expired_wrong_payload_and_mismatched_authority(service, wire, monkeypatch):
    d = Books(service)
    body = target(d, imported(d))

    def revoke(key):
        answer = d.client.post(d.path + REVOKE, json={"preview_id": key})
        assert answer.status_code == 200 and answer.json() == {"revoked": True}

    for change, status in [
        ({"consent": False}, 403),
        ({"consent": 1}, 422),
        ({"query": INDEX}, 409),
        ({"query": dict(BY_TITLE, title=EN.lower())}, 409),
        ({"online": True}, 422),
        ({"updated_at": "before"}, 409),
        ({"plan_id": "another"}, 409),
    ]:
        form = confirm(d, body)
        d.post(SEARCH, form | change, status)
        d.post(SEARCH, form, 409)
    a = confirm(d, body)
    revoke(a["preview_id"])
    d.post(SEARCH, a, 409)
    previous = confirm(d, body)
    confirm(d, body)
    d.post(SEARCH, previous, 409)
    with monkeypatch.context() as mp:
        mp.setattr(Previews, "TTL", 0)
        expired = confirm(d, body)
    d.post(SEARCH, expired, 409)
    assert not wire.calls
    for change, status in [
        ({"reviewed": False}, 403),
        ({"reviewed": "yes"}, 422),
        ({"position": True}, 422),
        ({"position": 2}, 409),
        ({"doi": DOI + "-else"}, 409),
        ({"query": INDEX}, 409),
    ]:
        form = pick(body, d.post(SEARCH, confirm(d, body)))
        d.post(APPLY, form | change, status)
        d.post(APPLY, form, 409)
    form = pick(body, d.post(SEARCH, confirm(d, body)))
    revoke(form["result_id"])
    d.post(APPLY, form, 409)
    held = confirm(d, body)
    form = pick(body, d.post(SEARCH, held))
    assert held["preview_id"] != form["result_id"]
    revoke(held["preview_id"])  # response still in transit
    d.post(APPLY, form, 409)
    form = pick(body, d.post(SEARCH, confirm(d, body)))
    confirm(d, body)
    d.post(APPLY, form, 409)
    pending = confirm(d, body)
    with monkeypatch.context() as mp:
        mp.setattr(Previews, "TTL", 0)
        form = pick(body, d.post(SEARCH, pending))
    d.post(APPLY, form, 409)
    assert not d.project()["curated"]


def test_provider_failure_is_private_empty_is_distinct_and_retry_is_explicit(service, wire, caplog):
    d = Books(service)
    body = target(d, imported(d))
    before = d.project()
    cases = [
        (302, b""),
        (429, b""),
        (504, b""),
        (200, TimeoutError(CANARY)),
        (200, ValueError(CANARY)),
        (200, b"not a response"),
        (200, b"x" * (online._MAX_RESPONSE + 1)),
        (200, dict(response(), status="error")),
        (200, response(*[deposit()] * 6)),
        (
            200,
            {"message-type": "work-list", "status": "ok", "message": {"items": [], "total-results": 1}},
        ),
        (200, dict(response(), message=dict(response()["message"], query={"start-index": 5}))),
    ]
    for count, (wire.status, wire.data) in enumerate(cases, 1):
        form = confirm(d, body)
        error = d.post(SEARCH, form, 502)
        assert "Crossref" in error["error"] and CANARY not in str(error)
        d.post(SEARCH, form, 409)
        assert len(wire.calls) == count
    wire.data = response()
    page = d.post(SEARCH, confirm(d, body))
    assert page["returned"] == 0 and not page["items"] and not page["skipped"] and page["notes"]
    d.post(APPLY, pick(body, page), 409)
    wire.data = response(
        None,
        deposit(type="book-chapter"),
        deposit(DOI="10.5555/private/" + CANARY),
        deposit(DOI=DOI, title=["<script>" + CANARY + "</script>"], page="unsafe\n" + CANARY),
    )
    page = d.post(SEARCH, confirm(d, body))
    assert not page["items"][0]["title"] and not page["items"][0]["pages"]
    assert page["returned"] == 4 and len(page["skipped"]) == 3
    assert CANARY not in str(page) and CANARY not in caplog.text and d.project() == before


def test_existing_doi_conflict_does_not_suggest_or_create_a_duplicate(service, wire):
    d = Books(service)
    row = imported(d)
    other = dict(LOCAL, doi=DOI, title="另一条虚构教学模型示例")
    d.save({"fields": other, "basis": "手填核实"})
    before = d.project()
    body = target(d, row)
    result = d.post(SEARCH, confirm(d, body))
    (item,) = result["items"]
    assert not item["can_apply"] and "已有" in item["blocked_reason"]
    d.post(APPLY, pick(body, result), 409)
    d.post(
        "/curation/preview",
        {"fields": dict(LOCAL, doi=DOI), "basis": "再次核对", "reference_id": row["id"]},
        409,
    )
    assert d.project() == before


def test_superseded_during_request_no_delivery_to_another_editor(service, wire, monkeypatch):
    d = Books(service)
    row = imported(d)
    body = target(d, row)
    started, release = Event(), Event()

    def slow(*args):
        started.set()
        assert release.wait(10)
        return response(deposit())

    monkeypatch.setattr(online, "_json_request", slow)
    with ThreadPoolExecutor(max_workers=1) as pool:
        for operation in ("preview", "revoke", "edit"):
            started.clear()
            release.clear()
            form = confirm(d, body)
            pending = pool.submit(d.client.post, d.path + SEARCH, json=form)
            try:
                assert started.wait(10)
                d.post(SEARCH, form, 409)
                if operation == "preview":
                    confirm(d, dict(body, query=INDEX))
                elif operation == "revoke":
                    assert (
                        d.client.post(
                            d.path + REVOKE, json={"preview_id": form["preview_id"]}
                        ).status_code
                        == 200
                    )
                else:
                    d.post("/bibliography", {"ids": [row["id"]]})
            finally:
                release.set()
            late = pending.result(timeout=10)
            assert late.status_code == 409 and DOI not in late.text
    assert not d.project()["curated"]


def test_result_does_not_follow_revisions_restart_or_a_different_project(service, wire, tmp_path):
    d = Books(service)
    other = Books(service)
    body = target(d, imported(d))
    second = target(other, imported(other))
    before = d.project()
    form = pick(body, d.post(SEARCH, confirm(d, body)))
    other.post(APPLY, form | second, 409)
    assert d.post(APPLY, form)["doi"] == DOI
    form = pick(body, d.post(SEARCH, confirm(d, body)))
    with server(tmp_path, tmp_path / "expired.log") as (_, port):
        token = request(port, "/api/bootstrap")["token"]
        # No external requests even if the stale ticket were erroneously trusted.
        from http.client import HTTPConnection

        peer = HTTPConnection("127.0.0.1", port, timeout=10)
        try:
            peer.request(
                "POST",
                d.path + APPLY,
                json.dumps(form).encode(),
                {"Content-Type": "application/json", "X-MolWeave-Token": token},
            )
            assert peer.getresponse().status == 409
        finally:
            peer.close()
    assert d.project() == before
    path = tmp_path / d.id / "project.json"
    stored = json.loads(path.read_bytes())
    target_row = next(r for r in stored["literature"] if r["id"] == body["reference_id"])
    target_row["pages"] = "52-74"
    path.write_text(json.dumps(stored), encoding="utf-8")
    d.post(APPLY, form, 409)
    form = pick(body, d.post(SEARCH, confirm(d, body)))
    d.post("/bibliography", {"ids": [body["reference_id"]]})
    d.post(APPLY, form, 409)
    assert not d.project()["curated"]


def test_index_with_article_number_uses_input_spelling_and_checks_filters(service, wire):
    d = Books(service)
    source = imported(d)
    query = dict(INDEX, issn="1050124x", volume="S3", locator="e00067")
    body = target(d, source, query)
    wire.data = response(
        deposit(ISSN=[OTHER], page=None, volume="S3", **{"article-number": "e00067"}),
        deposit(ISSN=[OTHER], DOI=DOI + "-2", issued={"date-parts": [[2023]]}),
        deposit(ISSN=["1050-1241"]),
    )
    page = d.post(SEARCH, confirm(d, body))
    assert page["params"]["query.bibliographic"] == "2025 S3 e00067"
    assert page["params"]["filter"] == "issn:1050-124X"
    first, second = page["items"]
    assert not first["pages"] and first["article_number"] == "e00067"
    assert "校验位" in page["skipped"][0]["reason"]
    assert all(word in str(second["warnings"]) for word in ["年份", "卷号", "首页"])
    assert [r["position"] for r in page["items"]] == [1, 2]
    assert set(d.post(APPLY, pick(body, page))) == {"reference_id", "position", "doi"}
    assert source in d.project()["literature"]


def test_issn_search_keeps_positions_but_cannot_apply_a_notice_or_retracted_doi(service, wire):
    d = Books(service)
    ref = imported(d)
    body = target(d, ref, INDEX)
    event = {"type": "retraction", "DOI": "10.5555/model-note"}
    wire.data = response(
        deposit(),
        deposit(**{"updated-by": [event]}),
        deposit(DOI=event["DOI"], **{"update-to": [dict(event, DOI=DOI)]}),
        deposit(
            DOI="10.5555/model-new",
            **{"updated-by": [dict(event, DOI="10.5555/model-fix", type="erratum")]},
        ),
    )
    result = d.post(SEARCH, confirm(d, body))
    assert [r["position"] for r in result["skipped"]] == [1, 2, 3]
    assert "撤稿" in result["skipped"][0]["reason"] and "通知" in result["skipped"][2]["reason"]
    (hit,) = result["items"]
    assert hit["position"] == 4 and "勘误" in str(hit["warnings"])
    d.post(APPLY, pick(body, result), 409)
    assert not d.project()["curated"] and len(wire.calls) == 1
