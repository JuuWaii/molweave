"""Synthetic index pages. No credentials, external calls, imported papers or AI."""

import json
from copy import deepcopy

import pytest

from molweave import cnjournals, journal_retry, literature, search_returns
from molweave.cnjournals import _online as domestic
from molweave.literature import online
from molweave.literature.terms import suggest_terms
from molweave.storage import Store, encode
from tests.core.test_discovery import Desk
from tests.core.test_instances import request, server
from tests.core.test_report_check import inspect, unpack
from tests.core.test_report_check import original as exported
from tests.core.test_search_returns import SECRET, article, compare, search
from tests.core.test_site_energy import _post

ROUTE = journal_retry.ROUTE
JOURNAL = cnjournals.match_journal("物理学报")
CODE = JOURNAL["issn"]
SOURCE = "cn_crossref"


def item(title="A synthetic spin example"):
    return {
        **article(title=title),
        "container-title": [JOURNAL["name"]],
        "ISSN": [CODE],
    }


@pytest.fixture
def case(service, monkeypatch):
    def deny(*a, **kw):
        pytest.fail("Unexpected network, external adapter or AI request")

    monkeypatch.setattr(online, "_wait_until", lambda *_: None)
    monkeypatch.setattr(online, "HTTPSConnection", deny)
    monkeypatch.setattr(domestic, "_read_json", deny)
    calls = []

    def fetch(params):
        calls.append(params)
        return [item()]

    monkeypatch.setattr(domestic, "_request_crossref", fetch)
    return Desk(service), calls


def run(d, *words, source=SOURCE, journal=CODE, **kw):
    return search(d, terms=[journal, *words], sources=[source], **kw)


def form(p, number=0, **kw):
    return {
        "updated_at": p["updated_at"],
        "plan_id": p["selected_plan_id"],
        "return_id": p["search_history"][number]["return_id"],
        "index": number,
        **kw,
    }


def test_empty_local_title_to_english_then_reverse(case, tmp_path):
    d, calls = case
    p = search(d, terms=["自旋", "《物理学报》"], sources=[SOURCE], limit=5, page=3, wait_seconds=30)
    q = form(p)
    document = tmp_path / p["id"] / "project.json"
    original = document.read_bytes()
    first = d.send(ROUTE, q)
    assert first["journal"] == {k: JOURNAL[k] for k in ("name", "english_name", "issn")}
    assert first["original"]["page"] == 3 and first["original"]["terms"] == ["自旋", "《物理学报》"]
    assert first["topics"] == ["自旋"] and first["options"] is None
    assert first["outcome"]["status"] == "empty" and "题名未命中" in first["outcome"]["summary"]
    assert first["rows"][0]["suggestions"][0] == {"text": "spin", "kind": "equivalent", "ids": ["spin"]}
    assert "private-fixture-name" not in str(first) and SECRET not in str(first)
    assert "preview_id" not in first
    previous = d.query(terms=[CODE, "other"], sources=[SOURCE])
    suggestion = {**q, "topics": ["spin"]}
    changed = d.send(ROUTE, suggestion)
    assert not changed["previous"]
    assert changed["options"] == {
        **first["original"],
        "terms": ["spin", "《物理学报》"],
        "page": 1,
    }
    assert d.send(ROUTE, dict(suggestion, apply=True)) == changed
    d.send("/literature", previous, 409)
    assert document.read_bytes() == original and len(calls) == 1
    next_form = {**changed["options"], **d.plan, "updated_at": p["updated_at"]}
    preview = d.send("/literature/preview", next_form)
    assert preview["wait_seconds"] == 10 and preview["use_openalex_key"] is False
    assert preview["queries"][0]["params"]["query.title"] == "spin"
    assert preview["queries"][0]["issns"] == [CODE] and len(calls) == 1
    confirm = {
        **d.plan,
        **changed["options"],
        "preview_id": preview["preview_id"],
        "online": True,
        "consent": True,
    }
    d.send("/literature", dict(confirm, consent=False), 403)
    assert len(calls) == 1
    p2 = d.send("/literature", confirm)
    d.send("/literature", confirm, 409)
    d.send(ROUTE, suggestion, 409)
    again = d.send(ROUTE, form(p2, topics=["spin"]))
    assert len(again["previous"]) == 1
    prior = again["previous"][0]
    assert prior["same"] and prior["index"] == 1 and prior["outcome"]["count"] == 1
    reverse = d.send(ROUTE, form(p2, 1, topics=["自旋"]))
    assert reverse["rows"][0]["suggestions"][0]["text"] == "自旋"
    assert reverse["previous"][0]["differences"] == ["检索页码"]
    assert compare(d, p2, 0, 1)["counts"]["b_only"] == 1
    assert len(calls) == 2 and "offset" not in calls[-1] and calls[0]["offset"] == 10
    assert p2["search_history"][0] == p["search_history"][0]
    assert (
        json.loads(d.archive()[search_returns.FILE])["searches"][1]["occurrences"][0]["title"]
        == item()["title"][0]
    )
    assert Store(tmp_path).load(p["id"])["search_history"] == p2["search_history"]


def test_three_routes_exact_scope_dates_and_occurrences(case, monkeypatch):
    d, calls = case
    monkeypatch.setattr(domestic, "_request", lambda _: [])
    monkeypatch.setattr(domestic, "_request_doaj", lambda _: [])
    run(d, "自旋", "水")
    run(d, "spin", "水", journal="物理学报")
    run(d, "spin", "水", source="cnjournals")
    run(d, "spin", "水", source="cn_doaj")
    run(d, "spin", "水", limit=11)
    run(d, "spin", "水", page=2)
    run(d, "spin", "水", include_partial_dates=True)
    run(d, "spin", "水", date_from="2024-01-01")
    run(d, "spin", "水", date_to="2026-01-01")
    run(d, "spin", "水", journal="物理化学学报")
    run(d, "Spin", "水")
    run(d, "水", "spin")
    run(d, "spin")
    p = run(d, "spin", "水", wait_seconds=30)
    before = len(calls)
    result = d.send(ROUTE, form(p, topics=["spin", "水"]))
    assert result["options"]["terms"] == [CODE, "spin", "水"]
    previous = result["previous"]
    assert [r["index"] for r in previous] == [13, 1, 8, 7, 6, 5, 4, 3, 2]
    assert [r["differences"] for r in previous] == [
        [],
        [],
        ["截止日期"],
        ["起始日期"],
        ["日期不确定的候选"],
        ["检索页码"],
        ["每页上限"],
        ["检索索引"],
        ["检索索引"],
    ]
    assert all(r["same"] == (i < 2) for i, r in enumerate(previous))
    for index, upstream in ((2, "openalex"), (3, "doaj")):
        draft = d.send(ROUTE, form(p, index, topics=["自旋", "水"], apply=True))
        assert draft["upstream"] == upstream
        assert draft["options"]["sources"] == p["search_history"][index]["sources"]
        assert draft["previous"][0]["index"] == 0 and not draft["previous"][0]["same"]
        assert "上游本页为空" in draft["outcome"]["summary"]
    assert len(calls) == before


def test_date_exclusion_partial_and_no_metadata_overstatement(case, monkeypatch):
    d, _ = case
    uncertain = dict(item(), published={"date-parts": [[2025]]}, author=[])
    monkeypatch.setattr(domestic, "_request_crossref", lambda params: [uncertain])
    first = run(d, "spin", date_from="2025-03-01")
    result = d.send(ROUTE, form(first))
    o = result["outcome"]
    assert o["date_stats"] == {"checked": 1, "excluded": 1, "partial": 0} and o["count"] == 0
    assert o["status"] == "empty" and "筛除 1 条" in o["summary"] and "上游本页为空" not in o["summary"]
    second = run(d, "spin", date_from="2025-03-01", include_partial_dates=True)
    r = d.send(ROUTE, form(second, 1, topics=["自旋"]))
    assert r["options"]["include_partial_dates"] and r["original"]["include_partial_dates"]
    assert r["outcome"]["date_stats"] == {"checked": 1, "excluded": 0, "partial": 1}
    assert r["outcome"]["status"] == "partial" and r["outcome"]["count"] == 1
    assert r["outcome"]["incomplete_records"] == r["outcome"]["imprecise_dates"] == 1
    for phrase in ("部分可用", "题录不完整", "只有年或月", "仅部分落在"):
        assert phrase in r["outcome"]["summary"]


def test_not_dispatched_and_failed_routes_are_not_empty_pages(case, monkeypatch):
    d, calls = case
    run(d, "自旋")

    def skip(*args):
        raise online._NotDispatched

    with monkeypatch.context() as m:
        m.setattr(online, "_article_slot", skip)
        run(d, "spin")
    for exc in [TimeoutError, ValueError]:

        def broken(*args, kind=exc):
            raise kind(SECRET)

        monkeypatch.setattr(domestic, "_request_crossref", broken)
        p = run(d, "spin")
    answer = d.send(ROUTE, form(p, topics=["spin"]))
    assert [r["outcome"]["status"] for r in answer["previous"]] == ["error", "timeout", "skipped"]
    for v, label in zip(answer["previous"], ["失败", "超时", "未发送"], strict=True):
        assert v["same"] and label in v["outcome"]["summary"]
        error = d.send(ROUTE, form(p, v["index"], topics=["another"], apply=True), 422)
        assert label in error["error"] and "零命中" in error["error"] and SECRET not in str(error)
    assert len(calls) == 1
    assert SECRET not in str(answer)


def test_scope_round_identity_exclusions_and_manual_edit(case, monkeypatch):
    d, calls = case
    monkeypatch.setattr(domestic, "_request", lambda _: [])
    search(d, terms=["水"], sources=[SOURCE])
    run(d, "水", "化学学报")
    run(d)
    search(d, terms=[CODE, "水"], sources=[SOURCE, "cnjournals"])
    run(d, "CO", "Co")
    run(d, "Co", "CO")
    p = run(d, "CO", "水")
    for i in range(4):
        err = d.send(ROUTE, form(p, i), 422)
        assert "单一国内" in err["error"]
    new = d.send(ROUTE, form(p, 6, topics=["CO", "Co"]))
    assert new["options"]["terms"] == [CODE, "CO", "Co"] and not new["rows"][0]["suggestions"]
    assert [r["index"] for r in new["previous"]] == [4]
    for topics in [
        ["水"],
        ["CO", "水"],
        ["CO", "Co", "Ni"],
        ["CO", "CO"],
        ["CO", "物理学报"],
        ["CO", CODE],
        ["CO", "化学学报"],
    ]:
        d.send(ROUTE, form(p, 6, topics=topics), 422)
    assert len(calls) == 7


def test_word_only_aliases_and_expansions():
    for zh, en in [
        ("自旋", "spin"),
        ("自旋态", "spin state"),
        ("自旋交叉", "spin crossover"),
        ("高自旋", "high spin"),
        ("低自旋", "low spin"),
        ("低自旋态", "low-spin state"),
        ("五重态", "quintet state"),
        ("晶体场", "crystal field"),
        ("光催化", "photocatalysis"),
        ("溶液", "solution"),
        ("拉曼散射", "Raman scattering"),
        ("晶格常数", "lattice constant"),
    ]:
        for word, expected in [(zh, en), (en.upper(), zh)]:
            first, *related = suggest_terms([word], words_only=True)["rows"][0]["suggestions"]
            assert first["kind"] == "equivalent" and first["text"] == expected
            assert all(r["kind"] == "related" and r["text"] != expected for r in related)
    words = [
        "F",
        "Co",
        "CO",
        "CO₂",
        "NH3",
        "Fe(II)",
        "H2O",
        "NaCl",
        "TiO₂",
        "Li⁺",
        "Pt(111)",
        "未知自旋型",
    ]
    for row in suggest_terms(words, words_only=True)["rows"]:
        assert row["reason"] and not row["suggestions"]
    assert suggest_terms(["H2O"])["rows"][0]["suggestions"][0]["text"] == "水"
    row = suggest_terms(["自旋"], words_only=True)["rows"][0]
    assert {v["text"] for v in row["suggestions"][1:]} == {
        "spin state",
        "spin crossover",
        "high spin",
        "low spin",
    }


def test_headers_body_and_revision_guard(case, service, tmp_path):
    d, calls = case
    p = run(d, "CO")
    q = form(p)
    for key, value in [
        ("index", 1),
        ("plan_id", "unknown"),
        ("updated_at", "old"),
        ("return_id", "0" * 32),
    ]:
        d.send(ROUTE, {**q, key: value}, 409)
    for edits in [
        {"index": True},
        {"return_id": 1},
        {"apply": True},
        {"topics": None},
        {"topics": []},
        {"apply": 1},
        {"sources": [SOURCE]},
        {"journal_issn": CODE},
        {"key": SECRET},
        {"openalex_api_key": SECRET},
        {"consent": True},
        {"preview_id": SECRET},
        {"plan": {}},
        *[
            {"topics": [t]}
            for t in (
                "",
                " " * 3,
                "X" * 97,
                "a\b",
                "a\nb",
                "https://example.invalid",
                "C 1 2 3",
                "/tmp/a.cif",
                "Bearer " + SECRET,
                "GHp_" + "X" * 12,
                "user@invalid.test",
                "µ\u200b",
            )
        ],
    ]:
        assert SECRET not in str(d.send(ROUTE, {**q, **edits}, 422))
    url = d.base + ROUTE
    for extra, headers, code in [
        ("?key=1", {}, 422),
        ("", {"X-API-Key": SECRET}, 422),
        ("", {"Authorization": SECRET}, 422),
        ("", {"X-MolWeave-Token": SECRET}, 403),
        ("", {"Origin": "https://example.invalid"}, 403),
    ]:
        r = d.client.post(url + extra, headers=headers, json=q)
        assert r.status_code == code and SECRET not in r.text
    for raw, code in [
        (json.dumps(q)[:-1] + ',"apply":true,"apply":false}', 422),
        ("[" * 1100, 422),
        ("NaN", 422),
        (b"\xff", 422),
        ("x" * (journal_retry.MAX_REQUEST + 1), 413),
    ]:
        r = d.client.post(url, headers={"content-type": "application/json"}, content=raw)
        assert r.status_code == code
    r = d.client.post(url, json=q)
    assert r.status_code == 200 and r.headers["Cache-Control"] == "no-store"
    other = Desk(service)
    p2 = run(other, "CO")
    other.send(ROUTE, dict(q, updated_at=p2["updated_at"]), 409)
    assert len(calls) == 2 and SECRET not in str(Store(tmp_path).load(p["id"]))


def rebind(p, index):
    hit = p["search_history"][index]
    receipt = p["search_returns"][hit["return_id"]]
    receipt["sha256"] = search_returns._digest(p, index, hit, receipt["items"])


def test_bad_receipt_missing_and_conflicting_fields_never_fill(case, tmp_path):
    d, calls = case
    p = run(d, "spin")
    path = tmp_path / p["id"] / "project.json"
    base = json.loads(path.read_bytes())
    q = form(p, topics=["自旋"], apply=True)
    for key, path_suffix, bad in [
        ("queries", (0, "url"), "https://example.invalid/" + SECRET),
        ("queries", (0, "params", "query.title"), "spin crossover"),
        ("queries", (0, "issns"), ["0000-0000"]),
        ("queries", (0, "topics"), ["Co"]),
        ("queries", (0, "upstream"), "doaj"),
        ("providers", (0, "status"), "empty"),
        ("providers", (0, "count"), True),
        ("providers", (0, "page_stats", "received"), 0),
        ("providers", (0, "page_stats", "title_misses"), 1),
        ("providers", (0, "date_stats", "excluded"), True),
        ("providers", (0, "imprecise_dates"), 1),
        ("providers", (0, "incomplete_records"), 2),
        ("providers", (0, "incomplete_records"), 1),
        ("providers", (0, "limit"), 99),
        ("plan_id", (), "another"),
        ("date_to", (), "2020-05-01"),
        ("terms", (), [CODE, "CO"]),
        ("return_count", (), True),
        ("page", (), 2),
    ]:
        corrupt = deepcopy(base)
        target = corrupt["search_history"][0]
        fields = (key, *path_suffix)
        for part in fields[:-1]:
            target = target[part]
        target[fields[-1]] = bad
        rebind(corrupt, 0)
        path.write_bytes(encode(corrupt))
        assert SECRET not in str(d.send(ROUTE, q, 409))
    for field in [
        "date_to",
        "terms",
        "sources",
        "page",
        "limit",
        "include_partial_dates",
        "queries",
        "providers",
    ]:
        corrupt = deepcopy(base)
        corrupt["search_history"][0].pop(field)
        rebind(corrupt, 0)
        path.write_bytes(encode(corrupt))
        d.send(ROUTE, q, 409)
    for mode in ("lost", "swapped", "duplicate", "uncertain"):
        corrupt = deepcopy(base)
        if mode == "lost":
            corrupt.pop("search_returns")
        elif mode == "swapped":
            corrupt["search_returns"][q["return_id"]]["items"][0]["title"] = SECRET
        elif mode == "duplicate":
            corrupt["search_history"].append(corrupt["search_history"][0])
        else:
            corrupt["search_history"][0]["include_partial_dates"] = True
        path.write_bytes(encode(corrupt))
        assert SECRET not in str(d.send(ROUTE, q, 409))
    path.write_bytes(encode(base))
    assert d.send(ROUTE, q)["options"]["terms"] == [CODE, "自旋"]
    assert len(calls) == 1


def test_repeated_previous_keeps_latest_and_same_first_no_guess_for_damaged_rows(case, tmp_path):
    d, _ = case
    run(d, "自旋")
    run(d, "spin")
    for i in range(13):
        p = run(d, "spin", page=i % 2 + 2)
    before = d.send(ROUTE, form(p, topics=["spin"]))
    assert before["omitted"] == 2 and [r["index"] for r in before["previous"]] == [1, *range(14, 3, -1)]
    path = tmp_path / p["id"] / "project.json"
    changed = json.loads(path.read_bytes())
    changed["search_history"][1]["queries"][0]["topics"][0] = SECRET
    changed["search_history"][-1]["queries"][0]["url"] = SECRET
    path.write_bytes(encode(changed))
    result = d.send(ROUTE, form(p, topics=["spin"]))
    assert not result["omitted"] and not any(h["same"] for h in result["previous"])
    assert SECRET not in str(result) and "无法核对" in str(result["warnings"])


def test_prior_version_no_new_stats_real_http_reopen_no_replayed_consent(case, tmp_path):
    d, _ = case
    # The CLI uses the actual clock, unlike the in-process fixture.
    run(d, "自旋", date_to="2025-06-01")
    p = run(d, "spin", date_to="2025-06-01")
    doc = tmp_path / p["id"] / "project.json"
    legacy = json.loads(doc.read_bytes())
    legacy["version"] = "0.109.0"
    for i, hit in enumerate(legacy["search_history"]):
        hit["providers"][0].pop("page_stats")
        if i == 1:
            for k in ("imprecise_dates", "incomplete_records", "date_stats"):
                hit["providers"][0].pop(k)
        rebind(legacy, i)
    before = encode(legacy)
    doc.write_bytes(before)
    q = form(p, topics=["spin"])
    path = d.base + ROUTE
    with server(tmp_path, tmp_path / "first.log") as (_, port):
        token = request(port, "/api/bootstrap")["token"]
        result = request(port, path, q, token)
        assert "未区分" in result["outcome"]["summary"]
        other = result["previous"][0]["outcome"]
        assert other["incomplete_records"] is None and "未注明" in other["summary"]
        assert result == request(port, path, dict(q, apply=True), token)
        options = {**d.plan, **result["options"]}
        preview = request(port, d.base + "/literature/preview", options, token)
    with server(tmp_path, tmp_path / "second.log") as (_, port):
        fresh = request(port, "/api/bootstrap")["token"]
        assert token != fresh
        _post(port, token, path, q, 403)
        assert request(port, path, q, fresh) == result
        _post(
            port,
            fresh,
            d.base + "/literature",
            dict(options, consent=True, online=True, preview_id=preview["preview_id"]),
            409,
        )
        renewed = request(port, d.base + "/literature/preview", options, fresh)
        assert (
            renewed["queries"] == preview["queries"] and renewed["preview_id"] != preview["preview_id"]
        )
    assert doc.read_bytes() == before


def test_old_result_cannot_land_after_an_explicit_replacement(case, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    d, calls = case
    p = run(d, "自旋")
    arrived, finish = Event(), Event()

    def delayed(params):
        arrived.set()
        assert finish.wait(8)
        return [item()]

    monkeypatch.setattr(domestic, "_request_crossref", delayed)
    draft = d.query(terms=[CODE, "older"], sources=[SOURCE])
    with ThreadPoolExecutor(max_workers=1) as pool:
        late = pool.submit(d.client.post, d.base + "/literature", json=draft)
        try:
            assert arrived.wait(5)
            result = d.send(ROUTE, form(p, topics=["spin"], apply=True))
            assert result["options"]["terms"] == [CODE, "spin"]
        finally:
            finish.set()
        assert late.result(timeout=8).status_code == 409
    assert json.loads(d.read())["search_history"] == p["search_history"] and len(calls) == 1


def test_disk_edit_during_review_fails_closed(case, tmp_path, monkeypatch):
    d, _ = case
    p = run(d, "自旋")
    path = tmp_path / p["id"] / "project.json"
    before = path.read_bytes()
    real = journal_retry.review

    def change(*args):
        result = real(*args)
        external = json.loads(before)
        external["search_history"][0]["page"] = 3
        path.write_bytes(encode(external))
        return result

    monkeypatch.setattr(journal_retry, "review", change)
    d.send(ROUTE, form(p, topics=["spin"], apply=True), 409)


def test_catalog_terms_only_and_report_keeps_actual_queries(case, monkeypatch):
    d, calls = case
    p = run(d, "自旋")
    q = form(p, topics=["spin crossover"], apply=True)
    draft = d.send(ROUTE, q)
    assert draft["options"]["terms"] == [CODE, "spin crossover"]
    actual = literature.suggest_terms

    def altered(*args, **kw):
        response = actual(*args, **kw)
        response["rows"][0]["suggestions"][0]["text"] = SECRET
        return response

    monkeypatch.setattr(literature, "suggest_terms", altered)
    assert SECRET not in str(d.send(ROUTE, q, 503))
    archive = exported(d.client, d.base)
    assert inspect(d.client, archive)["counts"]["searches"] == 1
    members = unpack(archive)
    records = json.loads(members["metadata/searches.json"])
    assert records == p["search_history"] and len(calls) == 1
    assert records[0]["providers"][0]["page_stats"] == {"received": 1, "title_misses": 1}
    assert b"spin crossover" not in members["metadata/searches.json"]


def test_exact_receipt_position_date_and_assignment_even_after_resealing(case, tmp_path, monkeypatch):
    d, _ = case
    monkeypatch.setattr(
        domestic,
        "_request_crossref",
        lambda _: [item(), dict(item("Second synthetic spin row"), DOI="10.0000/other")],
    )
    p = run(d, "spin")
    q = form(p, topics=["自旋"])
    path = tmp_path / p["id"] / "project.json"
    saved = json.loads(path.read_bytes())
    assert d.send(ROUTE, q)["outcome"]["count"] == 2
    for field, bad in [
        ("date", "2018-01-01"),
        ("partial_date", 1),
        ("metadata_incomplete", True),
        ("position", 1),
    ]:
        changed = deepcopy(saved)
        changed["search_returns"][q["return_id"]]["items"][1][field] = bad
        rebind(changed, 0)
        path.write_bytes(encode(changed))
        d.send(ROUTE, q, 409)


@pytest.mark.parametrize("source", ["cnjournals", "cn_doaj", "cn_crossref"])
def test_retained_partial_date_by_route_and_canonical_journal(case, monkeypatch, source):
    from tests.cnjournals.test_partial_dates import article as indexed

    d, _ = case
    pages = []

    def fetch(params):
        pages.append(params)
        return [indexed(source, "2025", 1), indexed(source, "2022", 2)]

    adapter = {"cnjournals": "_request", "cn_doaj": "_request_doaj", "cn_crossref": "_request_crossref"}
    monkeypatch.setattr(domestic, adapter[source], fetch)
    j = cnjournals.match_journal("有机化学")
    p = run(
        d,
        "spin",
        source=source,
        journal=j["english_name"],
        include_partial_dates=True,
        date_from="2025-03-01",
    )
    v = d.send(ROUTE, form(p, topics=["自旋"]))
    assert v["original"]["terms"] == [j["english_name"], "spin"]
    assert v["journal"]["issn"] == j["issn"]
    assert v["options"]["terms"] == [j["english_name"], "自旋"]
    assert v["outcome"]["status"] == "partial" and v["outcome"]["count"] == 1
    assert v["outcome"]["date_stats"] == {"checked": 2, "excluded": 1, "partial": 1}
    assert len(pages) == 1
    planned = d.send("/literature/preview", {**d.plan, **v["options"]})
    assert planned["queries"][0]["topics"] == ["自旋"] and planned["sources"] == [source]
    assert len(pages) == 1


def test_legacy_crossref_page_keeps_issued_query_while_new_preview_asks_both_directions(
    case, monkeypatch, tmp_path
):
    from molweave.cnjournals import _query

    d, calls = case
    original = _query._preview

    def historical(source, host, upstream, params, *a):
        params["select"] = params["select"].removesuffix(",updated-by")
        return original(source, host, upstream, params, *a)

    with monkeypatch.context() as patch:
        patch.setattr(_query, "_preview", historical)
        old = run(d, "spin")
    assert calls[0]["select"].endswith(",update-to")
    document = tmp_path / old["id"] / "project.json"
    archived = document.read_bytes()
    assert b"updated-by" not in archived
    changed = d.send(ROUTE, {**form(old), "topics": ["自旋"]})
    view = d.send(
        "/literature/preview", {**changed["options"], **d.plan, "updated_at": old["updated_at"]}
    )
    assert view["queries"][0]["params"]["select"].endswith(",update-to,updated-by")
    assert document.read_bytes() == archived and len(calls) == 1
    assert compare(d, old, 0)["rows"][0]["doi"] == item()["DOI"]
