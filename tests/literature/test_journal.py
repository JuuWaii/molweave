"""Single-ISSN retrieval uses public test numbers, synthetic articles and no live requests."""

from datetime import date
from urllib.parse import parse_qs, unquote, urlsplit

import pytest

from molweave.literature import (
    apply_rankings,
    export_bibliography,
    export_candidates,
    export_endnote,
    merge_references,
    online,
    preview_search,
    search_literature,
)

DAY = date(2026, 12, 22)
PROJECT = {"name": "private-example", "direction": "氢键", "systems": []}
PLAN = {"id": "test"}
SOURCES = ["crossref", "doaj"]
PRINT = "0317-8471"
ELECTRONIC = "1050-124X"
DOI = "10.5555/journal-test"


@pytest.fixture(autouse=True)
def no_external_calls(monkeypatch):
    def deny(*_args, **_kwargs):
        pytest.fail("unapproved network request")

    monkeypatch.setattr(online, "HTTPSConnection", deny)
    monkeypatch.setattr(online, "_next_crossref", 0.0)
    monkeypatch.setattr(online, "_next_doaj", 0.0)


def options(**more):
    return {
        "sources": SOURCES,
        "terms": ["hydrogen bond", "Li+", "水"],
        "date_from": "2022-01-01",
        "date_to": DAY.isoformat(),
        "as_of": DAY,
        "page": 2,
        "limit": 4,
        "journal_issn": "1050124x",
        **more,
    }


def preview(**more):
    return preview_search(PROJECT, PLAN, **options(**more))


def run(**more):
    return search_literature(PROJECT, PLAN, online=True, **options(**more))


@pytest.mark.parametrize("code", ["1050-124x", "1050-124X", "1050124x", "1050124X"])
def test_normalized_code_and_existing_page_terms_and_date_fields(code):
    view = preview(journal_issn=code)
    assert view["journal_issn"] == ELECTRONIC and view["sources"] == SOURCES
    cr, da = view["queries"]
    assert all(q["journal_issn"] == ELECTRONIC and ELECTRONIC in q["query"] for q in (cr, da))
    assert "private-" not in str(view)
    url = urlsplit(cr["url"])
    assert (url.netloc, url.path) == ("api.crossref.org", "/works")
    fields = parse_qs(url.query)
    assert fields["query.title"] == ["hydrogen bond"]
    assert fields["query.bibliographic"] == ["hydrogen bond Li+ 水"]
    assert fields["offset"] == ["4"] and fields["rows"] == ["4"]
    assert fields["filter"] == [
        "type:journal-article,from-pub-date:2022-01-01,until-pub-date:2026-12-22,issn:1050-124X"
    ]
    url = urlsplit(da["url"])
    assert url.netloc == "doaj.org" and url.query == "pageSize=4&page=2"
    expr = da["params"]["expression"]
    assert unquote(url.path) == "/api/search/articles/" + expr
    assert expr.startswith('bibjson.journal.issns:"1050-124X" AND bibjson.title:"hydrogen bond"')
    assert 'bibjson.abstract:"水"' in expr and 'bibjson.title:"Li+"' in expr
    assert expr.endswith("AND bibjson.year:[2022 TO 2026]")


@pytest.mark.parametrize(
    "code",
    [
        "",
        " ",
        "0000-0000",
        "00000000",
        "1234-567X",
        "0317847x",
        "1050124×",
        "1050–124x",
        "１０５０１２４ｘ",
        "10X01240",
        " ISSN 1050-124X",
        "1050-124X ",
        "1050124X\n",
        "1050-124X,0317-8471",
        "1050124X&mail=a@b",
        10501240,
        True,
        [],
        {},
    ],
)
def test_invalid_code_rejected_before_request(code):
    with pytest.raises(ValueError, match="ISSN"):
        preview(journal_issn=code)
    with pytest.raises(ValueError, match="ISSN"):
        run(journal_issn=code)


@pytest.mark.parametrize("other", ["europe_pmc", "openalex", "cnjournals", "cn_crossref", "cn_doaj"])
def test_unsupported_or_mixed_never_pruned_by_software(other):
    for sources in ([other], ["doaj", other, "crossref"]):
        with pytest.raises(ValueError, match="Crossref.*DOAJ"):
            preview(sources=sources, page=1)
        with pytest.raises(ValueError, match="Crossref.*DOAJ"):
            run(sources=sources, page=1)


def test_preview_auto_terms_only_and_no_inherited_default_or_legacy_query():
    view = preview(journal_issn="03178471", terms=None)
    assert view["terms"] and view["journal_issn"] == PRINT
    assert all(PRINT not in term for term in view["terms"])
    with pytest.raises(ValueError, match="ISSN"):
        preview_search(PROJECT, PLAN, journal_issn=PRINT)
    with pytest.raises(ValueError, match="检索词"):
        preview(terms=[])
    for online_option in (True, False):
        with pytest.raises(ValueError, match="ISSN"):
            search_literature(PROJECT, PLAN, online=online_option, journal_issn=PRINT)
    assert preview_search(PROJECT, PLAN) == preview_search(PROJECT, PLAN, journal_issn=None)
    assert "journal_issn" not in str(preview(journal_issn=None))


def crossref(codes):
    return {
        "DOI": DOI,
        "ISSN": codes,
        "title": ["Hydrogen bond in a fixture"],
        "type": "journal-article",
        "container-title": ["Synthetic journal"],
        "published": {"date-parts": [[2026, 2, 3]]},
        "author": [{"family": "Test"}],
    }


def doaj(codes, *typed):
    return {
        "id": "b" * 32,
        "bibjson": {
            "title": "Hydrogen bond in a fixture",
            "journal": {"title": "Synthetic journal", "issns": codes},
            "year": "2026",
            "month": "02",
            "day": "03",
            "author": [{"name": "Test"}],
            "identifier": [{"type": "doi", "id": DOI}, *typed],
        },
    }


def test_filtered_then_merged_without_filling_issns_or_raising_evidence(monkeypatch, tmp_path):
    calls = []

    def stub(host, target, deadline):
        calls.append("https://" + host + target)
        if host == "api.crossref.org":
            return {
                "status": "ok",
                "message": {
                    "items": [
                        crossref([]),
                        crossref([PRINT]),
                        crossref(["1050-124X", "10501240"]),
                        crossref([PRINT, "1050124x", ELECTRONIC]),
                    ]
                },
            }
        assert host == "doaj.org"
        return {
            "results": [
                doaj([PRINT], {"type": "eissn", "id": ELECTRONIC}),
                doaj([PRINT, ELECTRONIC], {"type": "pissn", "id": PRINT}),
                doaj([], {"type": "other", "id": ELECTRONIC}),
                doaj([ELECTRONIC + " "]),
            ]
        }

    monkeypatch.setattr(online, "_read_json", stub)
    view = preview()
    refs = run()
    assert sorted(calls) == sorted(q["url"] for q in view["queries"])
    assert refs.search_info["journal_issn"] == ELECTRONIC and refs.search_info["returned"] == 1
    for provider in refs.search_info["providers"]:
        assert provider["status"] == "partial" and provider["rejected_issn"] == 3
        assert provider["journal_issn"] == ELECTRONIC and provider["count"] == 1
        assert "排除 3 条" in provider["message"]
    (ref,) = refs
    assert not ref["verified"] and not ref["scie"] and not any(ref["eligible"].values())
    assert ref["domestic"] is None and ref["issn"] == PRINT
    assert ref["sources"] == SOURCES
    assert [s["position"] for s in ref["source_records"]] == [4, 2]
    for s in ref["source_records"]:
        assert s["page"] == 2 and s["journal_issn"] == ELECTRONIC and s["issns"] == [PRINT, ELECTRONIC]
    assert not export_endnote(refs, tmp_path)["files"]
    assert export_bibliography(refs, tmp_path)["files"]
    assert export_candidates(refs, tmp_path)["files"]
    for stem in ("candidates", "bibliography"):
        for ext, tag in (("ris", "SN  - "), ("enw", "%@ ")):
            data = (tmp_path / f"{stem}.{ext}").read_text(encoding="utf-8")
            assert tag + PRINT in data and tag + ELECTRONIC not in data
            assert "单刊 ISSN " + ELECTRONIC in data and "第 2 页" in data


@pytest.mark.parametrize("source", SOURCES)
def test_no_verified_issn_no_lookup_of_journal_or_fallback(monkeypatch, source):
    calls = []

    def stub(provider, params):
        calls.append(provider)
        if provider == "crossref":
            other = crossref([PRINT])
            other["title"] = [ELECTRONIC]
            other["issn-type"] = [{"value": ELECTRONIC, "type": "electronic"}]
            return {"status": "ok", "message": {"items": [other, crossref(ELECTRONIC), crossref(None)]}}
        return {"results": [doaj([PRINT]), doaj([], {"type": "url", "id": ELECTRONIC}), doaj(None)]}

    monkeypatch.setattr(online, "_json_request", stub)
    refs = run(sources=[source])
    assert not refs and calls == [source]
    (provider,) = refs.search_info["providers"]
    assert provider["status"] == "empty" and provider["rejected_issn"] == 3
    assert "刊号" in provider["message"] and ELECTRONIC in provider["message"]


@pytest.mark.parametrize("kind", ["eissn", "pissn", "issn"])
def test_typed_doaj_issn_without_journal_array_or_doi(monkeypatch, kind):
    paper = doaj([])
    paper["bibjson"]["journal"].pop("issns")
    paper["bibjson"]["identifier"] = [{"type": kind, "id": "1050124x"}]
    monkeypatch.setattr(online, "_request_doaj", lambda _: [paper])
    (ref,) = run(sources=["doaj"])
    assert ref["issns"] == [ELECTRONIC] and not ref["doi"] and not ref["verified"]


def test_merge_legacy_unfiltered_and_distinct_exact_conditions_one_doi(monkeypatch):
    monkeypatch.setattr(online, "_request", lambda _: [crossref([PRINT, ELECTRONIC])])

    def find(code):
        return run(sources=["crossref"], journal_issn=code)[0]

    first, second, third = find(None), find(PRINT), find(ELECTRONIC)
    (combined,) = apply_rankings(merge_references([first, second, third, second]), {}, as_of=DAY)
    assert [r.get("journal_issn") for r in combined["source_records"]] == [None, PRINT, ELECTRONIC]
    assert all("单刊 ISSN " + code in combined["evidence"] for code in (PRINT, ELECTRONIC))
    assert not combined["metadata_differences"] and not combined["verified"]
