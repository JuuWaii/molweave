"""Synthetic DOAJ records. The public API is never contacted by these tests."""

import json
from copy import deepcopy
from datetime import date
from urllib.parse import quote, unquote, urlsplit

import pytest

from molweave import cnjournals
from molweave.literature import (
    apply_rankings,
    doaj,
    export_bibliography,
    export_candidates,
    export_endnote,
    filter_references,
    merge_references,
    normalize_references,
    online,
    preview_search,
    review_reference,
    search_literature,
)

DAY = date(2026, 12, 22)
PLAN = {"id": "example"}
PROJECT = {
    "name": "private-project",
    "systems": [{"format": "smiles", "text": "CCCCC", "name": "private-sample"}],
}
ID = "0123456789abcdef" * 2
DOI = "10.5555/doaj-fixture"
BASE = "https://doaj.org/api/search/articles/"
ARTICLE = "https://doaj.org/article/" + ID


def sample(**bib):
    return {
        "id": ID,
        "last_updated": "2026-06-13T01:23:45Z",
        "created_date": "2026-02-01T01:23:45Z",
        "bibjson": {
            "title": "锂离子与<i>氢键</i>",
            "identifier": [
                {"type": "pissn", "id": "1000-6818"},
                {"type": "doi", "id": "https://doi.org/" + DOI.upper()},
            ],
            "journal": {
                "title": "Acta Physico-Chimica Sinica",
                "country": "CN",
                "language": ["ZH", "EN"],
                "issns": ["1000-6818", "1872-1508"],
                "volume": "10",
                "number": "3",
            },
            "author": [
                {
                    "name": "测试 甲",
                    "email": "private-mail@example.invalid",
                    "affiliations": ["private-location"],
                },
                {"name": "乙 测试", "orcid_id": "private-id"},
            ],
            "year": "2026",
            "month": "3",
            "start_page": 22,
            "end_page": "25",
            "abstract": "A synthetic hydrogen bond. private-abstract",
            "link": [{"type": "fulltext", "url": "https://private-host.invalid"}],
            "scie": True,
            "verified": True,
            "eligible": {"jcr": True, "cas": True},
            **bib,
        },
    }


@pytest.fixture(autouse=True)
def isolation(monkeypatch):
    monkeypatch.setattr(online, "_next_doaj", 0.0)
    monkeypatch.setattr(online, "HTTPSConnection", lambda *_a, **_kw: pytest.fail("unexpected network"))


def options(**extra):
    return {
        "sources": ["doaj"],
        "terms": ["锂离子", "hydrogen bond"],
        "limit": 2,
        "as_of": DAY,
        **extra,
    }


def lookup(**extra):
    return search_literature(PROJECT, PLAN, online=True, **options(**extra))


def test_preview_default_and_separate_consent(monkeypatch):
    assert preview_search(PROJECT, PLAN)["sources"] == ["crossref", "europe_pmc"]
    view = preview_search(PROJECT, PLAN, **options())
    expression = 'bibjson.title:"锂离子" AND (bibjson.title:"hydrogen bond" OR bibjson.abstract:"hydrogen bond") AND bibjson.year:[2024 TO 2026]'
    (query,) = view["queries"]
    assert query["source"] == query["upstream"] == "doaj"
    assert (
        query["endpoint"] == BASE and query["url"] == BASE + quote(expression, safe="") + "?pageSize=2"
    )
    assert query["params"] == {"expression": expression, "pageSize": 2}
    assert expression in query["query"] and "private-" not in str(view) and "CCCCC" not in str(view)
    assert search_literature(PROJECT, PLAN, online=False, **options()).search_info == {}
    monkeypatch.setattr(online, "_request_doaj", lambda *_: pytest.fail("default sent DOAJ"))
    monkeypatch.setattr(online, "_request", lambda *_: [])
    search_literature(PROJECT, PLAN, online=True, as_of=DAY)


@pytest.mark.parametrize(
    "bad",
    [
        "CCCCC",
        "../secret",
        "hydrogen*",
        "test~3",
        "https://invalid.example",
        "bad@invalid",
        "x\nOR test",
        'foo" OR *',
        "ISSN:9999-9999",
        "api_key abc",
    ],
)
def test_bad_terms_are_not_sent(bad):
    with pytest.raises(ValueError):
        lookup(terms=[bad])


@pytest.mark.parametrize(
    "code,status",
    [(200, "partial"), (302, "error"), (404, "error"), (429, "rate_limited"), (500, "error")],
)
def test_fixed_request_no_redirection_and_no_private_fields(monkeypatch, code, status):
    seen = []

    class Transport:
        sock = None

        def __init__(self, host, timeout):
            assert host == "doaj.org" and 0 < timeout <= 8
            self.status = code
            self.data = json.dumps(
                {"results": [sample()], "next": "https://private-next.invalid"}
            ).encode()

        def request(self, method, target, headers):
            assert method == "GET" and set(headers) == {"User-Agent", "Accept"}
            seen.append("https://doaj.org" + target)

        def getresponse(self):
            return self

        def read1(self, size):
            data, self.data = self.data[:size], self.data[size:]
            return data

        def close(self):
            pass

    monkeypatch.setattr(online, "HTTPSConnection", Transport)
    view = preview_search(PROJECT, PLAN, **options())
    rows = lookup()
    assert seen == [view["queries"][0]["url"]]
    assert "private-" not in str([rows, rows.warnings, rows.search_info])
    assert rows.search_info["providers"][0]["status"] == status
    if code != 200:
        assert not rows
        return
    (r,) = rows
    assert (
        not r["verified"] and not r["method_verified"] and not r["metadata_verified"] and not r["scie"]
    )
    assert r["rankings"] == {"jcr": [], "cas": []} and not any(r["eligible"].values())
    assert r["volume"] == "10" and r["issue"] == "3" and r["pages"] == "22-25"
    assert r["matched_terms"] == ["锂离子", "hydrogen bond"] and "摘要命中" in r["relevance"]
    assert r["title"] == "锂离子与氢键" and r["authors"] == ["测试 甲", "乙 测试"]
    assert r["source_id"] == ID and r["metadata_url"] == ARTICLE and r["doi"] == DOI
    assert r["date"] == "2026-03" and not r["in_window"] and r["bibliography_exportable"]
    assert r["language"] == "unknown" and r["journal_languages"] == ["zh", "en"]
    assert r["issns"] == ["1000-6818", "1872-1508"] and r["domestic"]
    assert r["source_records"][0]["journal_languages"] == ["zh", "en"]
    assert not filter_references(rows, language="zh") and filter_references(
        rows, sources=["doaj"], domestic=True
    )
    with pytest.raises(ValueError, match="精确到日"):
        review_reference(
            r,
            PLAN,
            {"plan_id": PLAN["id"], "reference_id": r["id"], "doi": DOI, "confirmed": True},
            as_of=DAY,
        )


@pytest.mark.parametrize(
    "entry",
    [
        None,
        {},
        {"id": ID, "bibjson": {"title": "Journal only"}},
        sample(title="Retraction: Example"),
        sample(title="撤稿声明"),
        sample(is_retracted=True),
        sample(year=None),
        sample(month="13"),
        sample(month="02", day=30),
        sample(identifier=[{"type": "doi", "id": "https://example.invalid"}]),
        sample(identifier=[{"type": "doi", "id": DOI}, {"type": "doi", "id": "10.5555/disagrees"}]),
        {**sample(), "id": "../../private"},
    ],
)
def test_malformed_or_nonarticle_entries_are_not_citations(entry):
    assert doaj.parse_article(entry) is None


def test_no_doi_author_order_and_utf8_exports(monkeypatch, tmp_path):
    monkeypatch.setattr(
        online, "_request_doaj", lambda _: [sample(identifier=[], year="2010", month=None)]
    )
    rows = lookup(date_from="1000-01-01")
    (r,) = rows
    assert r["date"] == "2010" and not r["doi"] and r["metadata_url"] == ARTICLE
    assert not export_endnote(rows, tmp_path)["files"]
    assert export_bibliography(rows, tmp_path)["files"] and export_candidates(rows, tmp_path)["files"]
    for stem in ("bibliography", "candidates"):
        for extension, author, uri, doi_field in (
            ("ris", "AU  - ", "UR  - ", "DO  - "),
            ("enw", "%A ", "%U ", "%R "),
        ):
            text = (tmp_path / f"{stem}.{extension}").read_text(encoding="utf-8")
            assert text.index(author + "测试 甲") < text.index(author + "乙 测试")
            assert uri + ARTICLE in text and doi_field not in text and "DOAJ" in text
            assert "private-" not in text


def test_explicit_language_and_partial_dates_are_not_inferred(monkeypatch):
    data = [
        sample(month="04", language=["en"]),
        sample(month="07"),
        sample(month="08"),
        sample(month="03"),
        sample(year="2014"),
    ]
    monkeypatch.setattr(online, "_request_doaj", lambda _: data)
    rows = lookup(date_from="2026-04-01", date_to="2026-07-31", limit=5)
    assert len(rows) == 1 and rows[0]["language"] == "en"
    assert [s["date"] for s in rows[0]["source_records"]] == ["2026-04", "2026-07"]
    assert "已跳过 3" in rows.search_info["providers"][0]["message"]
    assert doaj.parse_article(sample(language=["ZH", "EN"]))["language"] == "unknown"


def test_skips_bad_names_and_marks_incomplete(monkeypatch):
    monkeypatch.setattr(
        online,
        "_request_doaj",
        lambda _: [sample(author=[{"name": "测试"}, {"name": "private-mail@example.invalid"}])],
    )
    rows = lookup()
    assert rows[0]["authors"] == ["测试"] and not rows[0]["candidate_exportable"]
    assert "private-" not in str(rows) and not rows[0]["bibliography_exportable"]


def test_no_cross_service_fallback_when_doaj_times_out(monkeypatch):
    def timeout(_):
        raise TimeoutError("private-origin")

    monkeypatch.setattr(online, "_request_doaj", timeout)
    monkeypatch.setattr(online, "_request_europe_pmc", lambda _: [])
    rows = lookup(sources=["doaj", "europe_pmc"])
    assert [p["status"] for p in rows.search_info["providers"]] == ["timeout", "empty"]
    assert "private-origin" not in str(rows.search_info)


def test_same_doi_no_replacement_and_no_manual_promotion(monkeypatch):
    monkeypatch.setattr(online, "_request_doaj", lambda _: [sample()])
    fresh = lookup()[0]
    old = normalize_references(
        [{**fresh, "authors": ["原始署名"], "title": "待核对题名"}], PLAN, source="import", as_of=DAY
    )[0]
    before = deepcopy(old)
    (result,) = apply_rankings(merge_references([old, fresh, fresh]), {}, as_of=DAY)
    assert old == before and result["authors"] == old["authors"] and len(result["source_records"]) == 2
    assert {"authors", "title"}.issubset(result["metadata_differences"])
    assert not result["verified"] and not result["method_verified"] and fresh["sources"] == ["doaj"]


def test_doaj_budget_is_shared_by_both_entries(monkeypatch):
    clock = [10.0]
    monkeypatch.setattr(online, "monotonic", lambda: clock[0])
    monkeypatch.setattr(online, "sleep", lambda delta: clock.__setitem__(0, clock[0] + delta))
    with online.doaj_slot(11):
        assert clock[0] == 10
    with online.doaj_slot(11):
        assert clock[0] >= 10.5
    with pytest.raises(TimeoutError), online.doaj_slot(10.7):
        pytest.fail("expired budget")


def test_all_seven_sources_and_domestic_title_or_issn_alias():
    sources = ["crossref", "europe_pmc", "openalex", "cnjournals", "cn_crossref", "doaj", "cn_doaj"]
    for term in ("《Wuli Huaxue Xuebao》", "ISSN：1000-6818", "pISSN:10006818"):
        view = preview_search(PROJECT, PLAN, **options(terms=[term, "锂离子"], sources=sources))
        assert view["sources"] == sources and view["upstreams"] == [
            "crossref",
            "europe_pmc",
            "openalex",
            "doaj",
        ]
        assert [q["source"] for q in view["queries"]] == sources
        assert view["queries"][-1]["issns"] == ["1000-6818"]
        for q in view["queries"][-2:]:
            url = urlsplit(q["url"])
            assert url.hostname == "doaj.org" and url.query == "pageSize=2"
            assert q["endpoint"] == BASE and q["upstream"] == "doaj"
            assert unquote(url.path.removeprefix("/api/search/articles/")) == q["params"]["expression"]
    with pytest.raises(ValueError):
        preview_search(PROJECT, PLAN, **options(sources=["doaj", "doaj"]))


def test_domestic_print_and_electronic_issns_count_once(monkeypatch):
    first = cnjournals.match_journal("1000-6818")
    first["issns"] = ["1000-6818", "1872-1508"]
    monkeypatch.setattr(cnjournals, "catalog", lambda: [first])
    row = doaj.parse_article(sample())
    print_ref = normalize_references(
        [{**row, "issns": ["1000-6818"]}], PLAN, source="crossref", as_of=DAY
    )[0]
    for codes in (["1872-1508"], ["1000-6818", "1872-1508"]):
        entry = {**row, "country": "", "journal": "Wuli Huaxue Xuebao", "issns": codes}
        ref = normalize_references([entry], PLAN, source="doaj", as_of=DAY)[0]
        assert ref["domestic"] and not ref.get("domestic_conflict")
        (combined,) = apply_rankings(merge_references([print_ref, ref]), {}, as_of=DAY)
        assert combined["domestic"] and combined["bibliography_exportable"]
        assert not combined.get("metadata_conflict")
        conflict = normalize_references([{**entry, "country": "US"}], PLAN, source="doaj", as_of=DAY)[0]
        assert conflict["domestic"] is None and conflict["domestic_conflict"]


@pytest.mark.parametrize("limited", ["cn_doaj", "doaj"])
def test_doaj_limit_skips_other_view_but_not_other_upstreams(monkeypatch, limited):
    other = "doaj" if limited == "cn_doaj" else "cn_doaj"
    calls = []

    def doaj_call(params):
        calls.append("doaj")
        raise online._RateLimited

    class Throttled(list):
        status = "rate_limited"

    def cn_call(*_args):
        calls.append("cn_doaj")
        return Throttled()

    monkeypatch.setattr(online, "_request_doaj", doaj_call)
    monkeypatch.setattr(cnjournals, "search_doaj", cn_call)
    monkeypatch.setattr(online, "_request_europe_pmc", lambda _: [])
    rows = lookup(sources=[limited, "europe_pmc", other])
    assert [p["status"] for p in rows.search_info["providers"]] == ["rate_limited", "empty", "skipped"]
    assert calls == [limited] and not rows


@pytest.mark.parametrize("with_doi", [False, True])
def test_both_doaj_views_deduplicate_without_promoting(monkeypatch, with_doi):
    article = sample()
    if not with_doi:
        article["bibjson"]["identifier"] = []

    def cn_call(terms, start, end, limit):
        assert (terms, start, end, limit) == (["锂离子"], "2024-12-22", "2026-12-22", 2)
        return [{**doaj.parse_article(article), "source": "cn_doaj", "domestic": True}]

    monkeypatch.setattr(online, "_request_doaj", lambda _: [article])
    monkeypatch.setattr(cnjournals, "search_doaj", cn_call)
    rows = lookup(sources=["cn_doaj", "doaj"], terms=["锂离子"])
    (ref,) = rows
    assert rows.search_info["returned"] == 1 and ref["sources"] == ["cn_doaj", "doaj"]
    assert ref["upstreams"] == ["doaj"] and not ref["verified"] and "共享 DOAJ" in ref["evidence"]
    assert all(s["journal_languages"] == ["zh", "en"] for s in ref["source_records"])
    assert all(s["source_id"] == ID for s in ref["source_records"])
