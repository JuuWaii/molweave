"""Synthetic article responses under the real, single-use local search and export paths."""

import json

import pytest

from molweave.cnjournals import _online as domestic
from molweave.literature import online
from molweave.storage import Store
from tests.core.test_discovery import Desk

ROUTE = "/literature"
PREVIEW = ROUTE + "/preview"
SETTINGS = {
    "sources": ["cn_crossref"],
    "terms": ["carbonyl oxidative addition", "有机化学"],
    "date_from": "2025-01-01",
    "date_to": "2026-12-21",
    "limit": 6,
}


def item(parts):
    code = "-".join(map(str, parts))
    return {
        "DOI": f"10.0000/synthetic-dates-{code}",
        "type": "journal-article",
        "title": ["Carbonyl oxidative addition test " + code],
        "container-title": ["有机化学"],
        "ISSN": ["0253-2786"],
        "published": {"date-parts": [parts]},
        "author": [{"family": "测试甲"}],
        "volume": "1",
        "page": "1-2",
    }


@pytest.fixture
def calls(monkeypatch):
    calls = []

    def response(host, params):
        assert host == domestic.CROSSREF_HOST
        calls.append(params)
        parts = [[2025], [2026], [2026, 12], [2026, 12, 21], [2026, 12, 22], [2026, 2, 29]]
        return {"status": "ok", "message": {"items": list(map(item, parts))}}

    monkeypatch.setattr(domestic, "_read_json", response)
    monkeypatch.setattr(online, "_wait_until", lambda *_: None)
    return calls


def prepare(d, **options):
    args = {**d.plan, **SETTINGS, **options}
    view = d.send(PREVIEW, args)
    return view, dict(args, preview_id=view["preview_id"], consent=True, online=True)


def test_restrict_option_to_explicit_domestic_keyword_previews(service, calls):
    d = Desk(service)
    before = d.read()
    args = {**d.plan, **SETTINGS}
    for bad in (1, 0, None, "true", [True], {}):
        d.send(PREVIEW, dict(args, include_partial_dates=bad), 422)
    for sources in (["crossref", "openalex", "doaj"], ["europe_pmc"]):
        d.send(PREVIEW, dict(args, sources=sources, include_partial_dates=True), 422)
    d.send(ROUTE + "/doi/preview", dict(d.plan, dois=["10.0000/test"], include_partial_dates=True), 422)
    d.send(ROUTE, {"online": True, "consent": True, "include_partial_dates": True}, 403)
    d.send(PREVIEW, dict(args, include_partial_dates=True, date_from="2025-02-29"), 422)
    closed, narrow = prepare(d)
    opened, wide = prepare(d, include_partial_dates=True)
    assert closed["queries"] == opened["queries"] and not closed["include_partial_dates"]
    assert opened["include_partial_dates"] and "include_partial_dates" not in str(opened["queries"])
    d.send(ROUTE, dict(narrow, include_partial_dates=True), 409)
    d.send(ROUTE, narrow, 409)
    d.send(ROUTE, dict(wide, consent=False), 403)
    d.send(ROUTE, {k: v for k, v in wide.items() if k != "include_partial_dates"}, 409)
    d.send(ROUTE, wide, 409)
    assert not calls and d.read() == before


def test_search_save_reopen_and_export_without_promoting_dates(service, calls, tmp_path):
    d = Desk(service)
    chosen = next(r for r in d.project["literature"] if r["eligible"]["jcr"])
    d.send("/references", {"ids": [chosen["id"]]})
    view, narrow = prepare(d)
    saved = d.send(ROUTE, narrow)
    assert saved["search_history"][-1]["returned"] == 2
    assert {r["date"] for r in saved["literature"] if "cn_crossref" in r["sources"]} == {
        "2025",
        "2026-12-21",
    }
    _, wide = prepare(d, include_partial_dates=True)
    p = d.send(ROUTE, wide)
    d.send(ROUTE, wide, 409)
    assert calls == [view["queries"][0]["params"]] * 2
    assert p["selected_literature_ids"] == [chosen["id"]] and not p["selected_bibliography_ids"]
    before, after = p["search_history"]
    assert before["include_partial_dates"] is False and after["include_partial_dates"] is True
    assert before["providers"][0]["date_stats"] == {"checked": 5, "excluded": 3, "partial": 0}
    assert after["providers"][0]["date_stats"] == {"checked": 5, "excluded": 1, "partial": 2}
    assert after["returned"] == 4 and after["added"] == 2
    rows = {r["date"]: r for r in p["literature"] if "cn_crossref" in r["sources"]}
    assert set(rows) == {"2025", "2026", "2026-12", "2026-12-21"}
    for raw in ("2026", "2026-12"):
        r = rows[raw]
        (source,) = r["source_records"]
        assert source["date"] == raw and source["date_match"]["partial"]
        assert not r["in_window"] and not r["method_verified"] and not r["metadata_verified"]
        assert not r["verified"] and r["eligible"] == {"jcr": False, "cas": False}
        assert "发表日期不确定" in r["evidence"] and r["bibliography_exportable"]
        for scheme, ranks in (("jcr", ["Q1", "Q2"]), ("cas", ["1", "2"])):
            d.send("/references", {"ids": [r["id"]], "scheme": scheme, "ranks": ranks}, 422)
        review = dict(
            d.plan,
            reference_id=r["id"],
            doi=r["doi"],
            source_url="https://example.org/fixture",
            confirmed=True,
            locator="Test section 1",
            method="wB97XD",
            basis="6-31++G(d,p)",
            relevance="Fixture only, validate the review flow",
        )
        assert "精确到日" in str(d.send("/review", review, 422))
    selected = [rows[raw]["id"] for raw in ("2026", "2026-12")]
    d.send("/bibliography", dict(d.plan, ids=selected))
    restored = Store(tmp_path).load(p["id"])
    assert restored["search_history"] == p["search_history"]
    assert restored["selected_bibliography_ids"] == selected
    z = d.archive()
    assert json.loads(z["metadata/searches.json"]) == p["search_history"]
    assert [r["id"] for r in json.loads(z["metadata/evidence.json"])] == [chosen["id"]]
    assert len(json.loads(z["bibliography/records.json"])) == 2
    for kind in ("bibliography", "candidates"):
        csl = json.loads(z[f"{kind}/{kind}.csl.json"])
        for raw, parts in (("2026", [2026]), ("2026-12", [2026, 12])):
            doi = rows[raw]["doi"]
            item = next(i for i in csl if i.get("DOI") == doi)
            assert item["issued"]["date-parts"] == [parts] and "日期不确定" in item["note"]
            assert "2026-12-21" not in item["note"]
            assert doi.encode() not in z["references/references.csl.json"]
        for ext in ("ris", "enw"):
            data = d.read(f"/{kind}.{ext}").decode()
            assert "发表日期不确定" in data and rows["2026-12"]["doi"] in data
            assert b"synthetic-dates" not in z[f"references/references.{ext}"]
    for name in ("report.html", "report.md"):
        text = z[name].decode()
        assert all(
            s in text for s in ("只保留日期完全", "边界保留 2 条", "日期筛除 3 条", "发表日期不确定")
        )
    assert "发表日期不确定" in z["candidates/candidates.csv"].decode("utf-8-sig")
    assert len(calls) == 2


def test_uncertain_hit_only_describes_its_source_when_doi_has_independent_evidence(
    service, monkeypatch
):
    d = Desk(service)
    chosen = next(r for r in d.project["literature"] if r["eligible"]["jcr"] and r["eligible"]["cas"])
    d.send("/references", {"ids": [chosen["id"]]})
    # Deliberately conflicting synthetic response with the same DOI as a checked article.
    low = {**item([2026]), "DOI": chosen["doi"]}
    monkeypatch.setattr(domestic, "_request_crossref", lambda _: [low])
    monkeypatch.setattr(online, "_wait_until", lambda *_: None)
    _, body = prepare(d, include_partial_dates=True)
    p = d.send(ROUTE, body)
    (merged,) = [r for r in p["literature"] if r["doi"] == chosen["doi"]]
    for field in (
        "id",
        "date",
        "title",
        "journal",
        "method_verified",
        "eligible",
        "verified",
        "rankings",
    ):
        assert merged[field] == chosen[field]
    original, alternative = merged["source_records"]
    assert original == chosen["source_records"][0] and "date_match" not in original
    assert alternative["date"] == "2026" and alternative["date_match"]["partial"]
    assert p["selected_literature_ids"] == [chosen["id"]] and not p["selected_bibliography_ids"]
    assert p["search_history"][-1]["added"] == 0
    (exported,) = json.loads(d.read("/references.csl.json"))
    assert exported["title"] == chosen["title"] and "日期不确定" not in exported["note"]
    assert exported["issued"]["date-parts"] == [list(map(int, chosen["date"].split("-")))]
