"""Synthetic journal metadata, real project transitions, never a live upstream."""

import json
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from hashlib import sha256
from threading import Event

import pytest
from fastapi.testclient import TestClient

from molweave import cnjournals, search_returns
from molweave.literature import online
from molweave.server import create_app
from molweave.storage import Store
from tests.core.test_discovery import Desk

ROUTE = "/literature"
COMPARE = search_returns.ROUTE
TOPIC = ["PBE0", "counterpoise correction", "BSSE"]
JOURNAL = "合成材料测试刊"
DOI = "10.0000/test-receipt"
SAMPLE = "PBE0 and counterpoise correction for water dimers"
SECRET = "TEST-ONLY-PRIVACY"
DATE = "2025-05-12"


def article(doi=DOI, title=SAMPLE):
    return {
        "type": "journal-article",
        "DOI": doi,
        "title": [title],
        "container-title": [JOURNAL],
        "author": [{"family": "合成署名甲"}],
        "published": {"date-parts": [[2025, 5, 12]]},
        "ISSN": ["0253-2786"],
        "abstract": SECRET,
        "URL": "https://example.invalid/" + SECRET,
    }


def europe(doi=DOI, title=SAMPLE):
    return {
        "title": title,
        "doi": doi,
        "pubTypeList": {"pubType": ["journal article"]},
        "firstPublicationDate": DATE,
        "journalInfo": {"journal": {"title": JOURNAL}},
        "authorList": {"author": [{"lastName": "合成署名甲"}]},
        "abstractText": SECRET + " BSSE",
    }


def domestic(doi=DOI, title=SAMPLE, year=2025):
    return {
        "title": title,
        "journal": JOURNAL,
        "date": str(year),
        "doi": doi,
        "authors": ["合成署名甲"],
    }


@pytest.fixture
def desk(service, monkeypatch):
    monkeypatch.setattr(online, "_wait_until", lambda *_: None)
    monkeypatch.setattr(
        online, "HTTPSConnection", lambda *_a, **_k: pytest.fail("No external requests")
    )
    return Desk(service)


def search(d, *, terms=TOPIC, sources=("crossref",), **extra):
    form = {
        **d.plan,
        "terms": terms,
        "sources": list(sources),
        "date_from": "2025-01-01",
        "date_to": "2026-12-21",
        **extra,
    }
    view = d.send(ROUTE + "/preview", form)
    return d.send(ROUTE, dict(form, consent=True, online=True, preview_id=view["preview_id"]))


def request(p, *indices):
    return {
        "plan_id": p["selected_plan_id"],
        "updated_at": p["updated_at"],
        "return_ids": [p["search_history"][i]["return_id"] for i in indices],
    }


def compare(d, p, *indices):
    return d.send(COMPARE, request(p, *indices))


def test_same_second_reversed_words_repeats_builtin_and_cross_source(desk, monkeypatch, tmp_path):
    d = desk
    monkeypatch.setattr("molweave.records.timestamp", lambda: "2026-12-21T04:01:02.000+00:00")
    built = next(r for r in d.project["literature"] if r["eligible"]["jcr"])
    d.send("/references", {"ids": [built["id"]]})
    first = article()
    same = article("HTTPS://doi.org/" + DOI.upper(), "Counterpoise correction revisited")
    other = article(DOI + "-other", SAMPLE)
    stamps = []

    def cross(params):
        stamps.append(params["query.title"])
        if len(stamps) == 1:
            return [
                first,
                {**first, "type": "erratum"},
                first,
                article(built["doi"], "A different provider title"),
            ]
        return [same, other]

    monkeypatch.setattr(online, "_request", cross)
    monkeypatch.setattr(online, "_request_europe_pmc", lambda _: [europe(title="PBE0 test")])
    initial = search(d, sources=["crossref", "europe_pmc"])
    assert "search_returns" not in initial
    frozen = compare(d, initial, 0)
    assert frozen["counts"] == {"a_only": 2, "both": 0, "b_only": 0, "uncertain": 0}
    assert [r["doi"] for r in frozen["rows"]] == [DOI, built["doi"]]
    a, b = frozen["rows"]
    assert [(r["source"], r["position"]) for r in a["a"]] == [
        ("crossref", 1),
        ("crossref", 3),
        ("europe_pmc", 1),
    ]
    assert a["a"][0]["hits"] == TOPIC[:2] and a["a"][2]["hits"] == ["PBE0"]
    assert a["a"][2]["previous_sources"] == []
    assert b["a"][0]["title"] != built["title"] and b["a"][0]["previous_sources"] == ["builtin"]
    assert b["a"][0]["status"] == "missed" and b["reference_id"] == built["id"]
    other_terms = [TOPIC[1], TOPIC[0], TOPIC[2]]
    p = search(d, terms=other_terms)
    one, two = p["search_history"]
    assert one["time"] == two["time"] and one["return_id"] != two["return_id"]
    assert (one["returned"], one["return_count"], one["return_occurrences"], one["added"]) == (
        2,
        2,
        4,
        1,
    )
    assert (two["returned"], two["added"]) == (2, 1)
    before = (tmp_path / p["id"] / "project.json").read_bytes()
    both = compare(d, p, 0, 1)
    assert both["counts"] == {"a_only": 1, "both": 1, "b_only": 1, "uncertain": 0}
    hit, old, new = both["rows"]
    assert (hit["side"], old["side"], new["side"]) == ("both", "a_only", "b_only")
    assert hit["a"] == a["a"] and hit["b"][0]["title"] == same["title"][0]
    assert hit["b"][0]["hits"] == ["counterpoise correction"]
    assert hit["b"][0]["previous_sources"] == ["crossref", "europe_pmc"]
    assert old["doi"] == built["doi"] and new["doi"] == other["DOI"]
    assert compare(d, p, 0)["rows"] == frozen["rows"]
    back = compare(d, p, 1, 0)
    assert back["rows"][0]["b"] == hit["a"] and back["rows"][-1]["doi"] == old["doi"]
    assert "合成署名" not in str(both) and SECRET not in str(both)
    assert not p["selected_bibliography_ids"] and p["selected_literature_ids"] == [built["id"]]
    assert (tmp_path / p["id"] / "project.json").read_bytes() == before
    with TestClient(
        create_app(tmp_path), base_url="http://127.0.0.1:8766", client=("127.0.0.1", 4071)
    ) as c:
        c.headers["X-MolWeave-Token"] = c.get("/api/bootstrap").json()["token"]
        assert c.get(d.base).json() == p
        resumed = c.post(d.base + COMPARE, json=request(p, 0, 1))
        assert resumed.status_code == 200 and resumed.json() == both
    d.send(COMPARE, request(initial, 0), 409)
    d.send("/bibliography", dict(d.plan, ids=[new["bibliography_id"]]))
    archive = d.archive()
    for ext in ("ris", "enw", "csl.json"):
        path = f"bibliography/bibliography.{ext}"
        assert archive[path] == d.read(f"/bibliography.{ext}")
        assert other["DOI"].encode() in archive[path] and built["doi"].encode() not in archive[path]
        assert other["DOI"].encode() not in archive[f"references/references.{ext}"]
    public = archive[search_returns.FILE]
    assert all(
        v.encode() not in public
        for v in (
            SECRET,
            p["name"],
            p["id"],
            "合成署名甲",
            "preview_id",
            "source_sha256",
            "abstractText",
        )
    )
    exported = json.loads(public)
    assert (
        exported["schema"] == "molweave.search-returns.v1" and exported["plan_id"] == d.plan["plan_id"]
    )
    r, s = exported["searches"]
    assert r["terms"] == TOPIC and s["terms"] == other_terms
    assert [h["doi"] for h in r["occurrences"]] == [DOI, DOI, built["doi"], DOI]
    assert s["occurrences"][0] == dict(hit["b"][0], doi=DOI, identity="doi")
    assert sha256(public).hexdigest().encode() in archive["SHA256SUMS"]
    assert search_returns.FILE in archive["report.html"].decode()
    assert "search_returns" not in json.loads(archive["metadata/project.json"])
    assert stamps == ["PBE0", "counterpoise correction"]


def test_doi_less_never_join_by_metadata_or_adopt_later_doi(desk, monkeypatch):
    d = desk
    monkeypatch.setattr(online, "_request_europe_pmc", lambda _: [europe(""), europe("")])
    monkeypatch.setattr(online, "_request", lambda _: [article()])
    search(d, sources=["europe_pmc"])
    p = search(d, sources=["europe_pmc"])
    assert p["search_history"][1]["added"] == 0
    v = compare(d, p, 0, 1)
    assert v["counts"] == {"a_only": 2, "both": 0, "b_only": 2, "uncertain": 4}
    assert all(r["identity"] == "uncertain" and r["exportable"] for r in v["rows"])
    assert all(r["bibliography_id"] == r["reference_id"] for r in v["rows"])
    assert all("source_sha256" not in r for r in v["rows"])
    assert len({r["reference_id"] for r in v["rows"]}) == 1
    assert "无 DOI" in str(v["warnings"])
    p = search(d)
    old = compare(d, p, 0, 2)
    assert old["counts"]["both"] == 0
    assert all(not r["doi"] and r["reference_id"] is None for r in old["rows"][:2])
    assert old["rows"][2]["doi"] == DOI
    assert len(json.loads(d.archive()[search_returns.FILE])["searches"]) == 3


def test_incomplete_hit_imported_metadata_and_explicit_correction(desk, monkeypatch):
    d = desk
    imported = (
        f"TY  - JOUR\nAU  - 原署名\nTI  - 导入的题名\nJO  - {JOURNAL}\nPY  - 2025\nDO  - {DOI}\nER  -\n"
    )
    p = d.send(ROUTE + "/import", dict(d.plan, text=imported, source="cnki"))
    assert "return_id" not in p["search_history"][0] and search_returns.FILE not in d.archive()
    incomplete = article(DOI + "-short", "水模型的 PBE0 分析")
    incomplete["author"].append({"name": "省略的合成署名"})
    monkeypatch.setattr(online, "_request", lambda _: [incomplete, article()])
    p = search(d)
    short, old = compare(d, p, 1)["rows"]
    assert old["a"][0]["previous_sources"] == ["cnki"] and old["a"][0]["title"] == SAMPLE
    assert short["a"][0]["metadata_incomplete"] and not short["exportable"]
    assert short["a"][0]["hits"] == ["PBE0"]
    payload = dict(
        d.plan,
        reference_id=short["reference_id"],
        fields={
            "title": incomplete["title"][0],
            "journal": JOURNAL,
            "date": DATE,
            "doi": incomplete["DOI"],
            "authors": ["核对后的合成署名"],
        },
        basis="合成测试说明仅用于校补",
    )
    d.send("/bibliography", dict(d.plan, ids=[short["reference_id"]]), 409)
    v = d.send("/curation/preview", payload)
    updated = d.send("/curation/save", dict(payload, confirmed=True, preview_id=v["preview_id"]))
    corrected, again = compare(d, updated, 1)["rows"]
    assert corrected["curated"] and corrected["exportable"] and old == again
    assert corrected["reference_id"] == short["reference_id"]
    assert corrected["bibliography_id"] == updated["curated"][0]["id"]
    assert corrected["a"] == short["a"] and not updated["selected_bibliography_ids"]
    d.send("/references", {"ids": [corrected["bibliography_id"]]}, 404)
    d.send("/bibliography", dict(d.plan, ids=[corrected["bibliography_id"]]))
    out = d.archive()
    assert "核对后的合成署名" in out["bibliography/bibliography.ris"].decode()
    assert "合成测试说明" not in out[search_returns.FILE].decode()
    assert "导入的题名" not in out[search_returns.FILE].decode()
    assert json.loads(out[search_returns.FILE])["searches"][0]["history_number"] == 2


def test_domestic_date_edge_and_local_screen_of_topics_not_issn_or_journal(desk, monkeypatch):
    d = desk
    calls = []

    def results(terms, start, end, limit, **kw):
        calls.append((terms, kw))
        return [
            dict(domestic(DOI, "物理学报 水模型与 CP2K 测试", 2026), position=3),
            dict(domestic(DOI + "-2017", "其它年份", 2017), position=4),
        ]

    monkeypatch.setattr(cnjournals, "search_crossref", results)
    args = {
        "terms": ["物理学报", "水模型", "cp2k"],
        "sources": ["cn_crossref"],
        "page": 4,
        "limit": 5,
        "include_partial_dates": True,
    }
    p = search(d, **args)
    occurrence = compare(d, p, 0)["rows"][0]["a"][0]
    assert occurrence["hits"] == ["水模型", "cp2k"]
    assert occurrence["partial_date"] and occurrence["date"] == "2026" and occurrence["position"] == 3
    history = p["search_history"][0]
    assert history["page"] == 4 and history["return_count"] == 1 and history["return_occurrences"] == 1
    form = d.send(
        ROUTE + "/restore", dict(d.plan, source="cn_crossref", index=0, updated_at=p["updated_at"])
    )
    assert form["options"] == dict(args, date_from="2025-01-01", date_to="2026-12-21")
    p = search(d, **dict(form["options"], terms=["物理学报"]))
    second = compare(d, p, 1)["rows"][0]["a"][0]
    assert second["hits"] == [] and second["status"] == "review" and "只限定期刊" in second["reason"]
    assert len(calls) == 2


def test_empty_failed_page_recovery_and_scoped_clear(desk, monkeypatch, tmp_path):
    d = desk
    monkeypatch.setattr(online, "_request_europe_pmc", lambda _: [])

    def cross(params):
        if params.get("offset"):
            return [article()]
        raise TimeoutError(SECRET)

    monkeypatch.setattr(online, "_request", cross)
    a = search(d, sources=["crossref", "europe_pmc"])
    original = a["search_history"][0]
    assert original["return_count"] == original["return_occurrences"] == 0
    assert [p["status"] for p in original["providers"]] == ["timeout", "empty"]
    assert SECRET not in str(a)
    single = compare(d, a, 0)
    assert not single["rows"] and "超时" in str(single["warnings"])
    saved = d.send(
        ROUTE + "/restore", dict(d.plan, updated_at=a["updated_at"], source="crossref", index=0)
    )
    b = search(d, **dict(saved["options"], page=2))
    both = compare(d, b, 0, 1)
    assert both["counts"] == {"a_only": 0, "both": 0, "b_only": 1, "uncertain": 0}
    assert both["rows"][0]["side"] == "b_only"
    pages = json.loads(d.archive()[search_returns.FILE])["searches"]
    assert (
        pages[0]["occurrences"] == []
        and pages[1]["page"] == 2
        and pages[1]["occurrences"][0]["doi"] == DOI
    )
    assert [r["status"] for r in pages[0]["providers"]] == ["timeout", "empty"]
    target = {"plan_id": "hf-sto3g"}
    ticket = d.send("/select/preview", target)
    assert ticket["counts"]["searches"] == 2
    changed = d.send("/select", dict(target, preview_id=ticket["preview_id"], confirmed=True))
    assert changed["search_history"] == [] and "search_returns" not in Store(tmp_path).load(a["id"])
    d.send(COMPARE, dict(request(b, 0), updated_at=changed["updated_at"], **target), 409)
    assert search_returns.FILE not in d.archive()


def test_legacy_no_claim_and_cross_project_guard(desk, service, monkeypatch, tmp_path):
    d = desk
    monkeypatch.setattr(online, "_request", lambda _: [article()])
    a = search(d)
    before = request(a, 0)
    store = Store(tmp_path)
    old = store.load(a["id"])
    old.pop("search_returns")
    for field in ("return_id", "return_count", "return_occurrences"):
        old["search_history"][0].pop(field)
    old["version"] = "0.50.0"
    store.save(old)
    legacy = json.loads(d.read())
    d.send(COMPARE, dict(before, updated_at=legacy["updated_at"]), 409)
    assert search_returns.FILE not in d.archive()
    b = search(d)
    assert b["search_history"][1]["added"] == 0
    assert compare(d, b, 1)["rows"][0]["a"][0]["previous_sources"] == ["crossref"]
    exported = json.loads(d.archive()[search_returns.FILE])["searches"]
    assert len(exported) == 1 and exported[0]["history_number"] == 2
    other = Desk(service)
    c = search(other)
    other.send(COMPARE, dict(request(b, 1), updated_at=c["updated_at"]), 409)
    # A copied receipt and its original history entry must not work outside that project.
    copy = store.load(c["id"])
    original = store.load(b["id"])
    for k in ["search_returns", "search_history"]:
        copy[k] = original[k]
    store.save(copy)
    other.send(COMPARE, request(copy, 1), 409)


def test_strict_binding_rejects_tamper_and_invalid_requests(desk, tmp_path, monkeypatch):
    d = desk
    monkeypatch.setattr(online, "_request", lambda _: [article()])
    p = search(d)
    payload = request(p, 0)
    for wrong in (
        [],
        [True],
        [1],
        [""],
        ["Z" * 32],
        ["0" * 31],
        None,
        {},
        payload["return_ids"] * 2,
        ["1" * 32, "2" * 32, "3" * 32],
    ):
        d.send(COMPARE, dict(payload, return_ids=wrong), 422)
    d.send(COMPARE, dict(payload, return_ids=["0" * 32]), 409)
    d.send(COMPARE, dict(payload, plan_id="wrong"), 409)
    for extra in [
        {"terms": TOPIC},
        {"openalex_api_key": SECRET},
        {SECRET: True},
        {"index": 0},
        {"preview_id": "other"},
    ]:
        assert SECRET not in str(d.send(COMPARE, payload | extra, 422))
    url = d.base + COMPARE
    for suffix, headers, status in [
        ("?term=1", {}, 422),
        ("", {"Authorization": SECRET}, 422),
        ("", {"X-API-KEY": SECRET}, 422),
        ("", {"X-MolWeave-Token": "stale"}, 403),
    ]:
        response = d.client.post(url + suffix, headers=headers, json=payload)
        assert response.status_code == status and SECRET not in response.text
    duplicate = json.dumps(payload)[:-1] + ',"return_ids":[]}'
    for body, status in [(duplicate, 422), ("[" * 1200, 422), ("x" * 4097, 413)]:
        assert (
            d.client.post(url, headers={"content-type": "application/json"}, content=body).status_code
            == status
        )
    store = Store(tmp_path)
    clean = store.load(p["id"])
    assert "search_returns" in clean and "search_returns" not in p
    key = payload["return_ids"][0]
    paths = [
        ("search_history", 0, "terms", 0),
        ("search_history", 0, "page"),
        ("search_history", 0, "providers", 0, "count"),
        ("search_history", 0, "queries", 0, "query"),
        ("search_history", 0, "return_count"),
        ("search_returns", key, "items", 0, "doi"),
        ("search_returns", key, "items", 0, "title"),
        ("search_returns", key, "items", 0, "position"),
        ("search_returns", key, "sha256"),
        ("search_returns", key),
    ]
    for path in paths:
        bad = deepcopy(clean)
        target = bad
        for k in path[:-1]:
            target = target[k]
        target[path[-1]] = SECRET
        store.save(bad)
        assert SECRET not in str(d.send(COMPARE, request(bad, 0), 409))
        assert SECRET not in str(d.send("/export", {}, 409))
    store.save(clean)
    assert compare(d, clean, 0)["rows"][0]["doi"] == DOI


def test_concurrent_read_during_lookup_and_stale_library_save(desk, monkeypatch):
    d = desk
    entered, release = Event(), Event()

    def fetch(params):
        if params.get("offset"):
            entered.set()
            assert release.wait(7)
        return [article()]

    monkeypatch.setattr(online, "_request", fetch)
    a = search(d)
    ids = [compare(d, a, 0)["rows"][0]["bibliography_id"]]
    payload = d.query(terms=TOPIC, sources=["crossref"], page=2)
    with ThreadPoolExecutor(max_workers=1) as pool:
        waiting = pool.submit(d.client.post, d.base + ROUTE, json=payload)
        try:
            assert entered.wait(5)
            d.send(ROUTE, payload, 409)
            assert compare(d, a, 0)["rows"][0]["doi"] == DOI
        finally:
            release.set()
        response = waiting.result(timeout=6)
    assert response.status_code == 200
    p = response.json()
    assert len(p["search_history"]) == 2 and compare(d, p, 0, 1)["counts"]["both"] == 1
    d.send(ROUTE, payload, 409)
    latest = d.send("/bibliography", dict(d.plan, ids=ids, updated_at=p["updated_at"]))
    d.send("/bibliography", dict(d.plan, ids=[], updated_at=p["updated_at"]), 409)
    d.send(COMPARE, request(p, 0), 409)
    assert latest["selected_bibliography_ids"] == ids and json.loads(d.read()) == latest


def test_unchanged_library_still_captures_two_different_page_results(desk, monkeypatch):
    d = desk

    def response(params):
        return [article(title=f"合成测试 {params.get('offset', 0)} 结构与 MoS₂")]

    monkeypatch.setattr(online, "_request", response)
    search(d, terms=["MoS2", "CO"])
    p = search(d, terms=["mos2", "CO"], page=3, limit=2)
    r = compare(d, p, 0, 1)["rows"][0]
    assert r["a"][0]["title"] != r["b"][0]["title"]
    assert r["a"][0]["hits"] == ["MoS2"] and not r["b"][0]["hits"]
    assert r["b"][0]["status"] == "review"
    assert r["b"][0]["previous_sources"] == ["crossref"]
    before = compare(d, p, 0)
    q = search(d, terms=["MoS2", "CO"])
    assert compare(d, q, 0)["rows"] == before["rows"]
    assert compare(d, q, 0, 2)["counts"]["both"] == 1


def test_mixed_years_same_doi_and_suspicious_public_fields(desk, monkeypatch):
    d = desk
    withheld = article(DOI + "-invalid", "PBE0 https://example.invalid/" + SECRET)
    withheld["container-title"] = ["Authorization: Bearer " + SECRET]
    updated = dict(article(), published={"date-parts": [[2026, 1]]})
    monkeypatch.setattr(online, "_request", lambda _: [article(), updated, withheld])
    p = search(d)
    joined, unsafe = compare(d, p, 0)["rows"]
    assert [x["date"] for x in joined["a"]] == [DATE, "2026-01"]
    assert all(x["metadata_conflict"] for x in joined["a"])
    assert not joined["exportable"] and joined["side"] == "a_only"
    private = unsafe["a"][0]
    assert not private["title"] and not private["journal"] and private["metadata_incomplete"]
    assert private["hits"] == [] and private["status"] == "review"
    assert SECRET not in str(unsafe)
    assert SECRET.encode() not in d.archive()[search_returns.FILE]


def test_all_seven_concurrent_source_positions_and_last_search_word(desk, monkeypatch):
    """After parsing, preserve up to 7 x 50 retained positions, even if the library stays small."""
    from molweave.literature import search as engine

    d = desk
    sources = list(online.UPSTREAMS)
    words = [
        "物理学报",
        "氢键",
        "团簇",
        "团聚",
        "振动",
        "溶剂",
        "气相",
        "材料",
        "表面",
        "光谱",
        "DFT",
        "BSSE",
    ]

    def receive(preview):
        assert preview["sources"] == sources and preview["limit"] == 50
        for source in sources:
            rows = [
                {
                    "source": source,
                    "position": index,
                    "doi": DOI + f"-{index}",
                    "title": f"合成测试 {index} BSSE",
                    "date": DATE,
                    "authors": ["合成甲"],
                    "journal": JOURNAL,
                    "issns": [],
                }
                for index in range(1, 51)
            ]
            yield (
                rows,
                {
                    "source": source,
                    "upstream": online.UPSTREAMS[source],
                    "status": "ok",
                    "page": 1,
                    "limit": 50,
                    "count": 50,
                    "message": "合成测试",
                },
            )

    monkeypatch.setattr(engine, "retrieve", receive)
    search(d, sources=sources, terms=words, limit=50)
    p = search(d, sources=sources, terms=words, limit=50)
    a, b = p["search_history"]
    assert a["return_occurrences"] == b["return_occurrences"] == 350
    assert a["return_count"] == b["return_count"] == a["added"] == 50
    assert not b["added"]
    result = compare(d, p, 0, 1)
    assert result["counts"] == {"both": 50, "a_only": 0, "b_only": 0, "uncertain": 0}
    for i, row in enumerate(result["rows"], 1):
        for side in ("a", "b"):
            assert [o["source"] for o in row[side]] == sources
            assert all(o["hits"] == ["BSSE"] and o["position"] == i for o in row[side])
    saved = json.loads(d.archive()[search_returns.FILE])["searches"]
    assert len(saved) == 2 and all(len(x["occurrences"]) == 350 for x in saved)
    assert all(o["identity"] == "doi" for o in saved[0]["occurrences"])
