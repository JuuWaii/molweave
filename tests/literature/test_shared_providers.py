"""ISSN-selected views of public providers remain distinguishable without double counting."""

from datetime import date

import pytest

from molweave import cnjournals
from molweave.literature import (
    apply_rankings,
    doi,
    lookup_dois,
    merge_references,
    online,
    preview_search,
    search_literature,
)

DAY = date(2026, 12, 22)
PLAN = {"id": "xtb-gfn2", "method": "GFN2-xTB", "keywords": ["ion solvation"]}
PROJECT = {"systems": [{"name": "氯化锂 private-label"}]}
ALL = ["crossref", "cn_crossref", "europe_pmc", "openalex", "cnjournals"]
DOI = "10.5555/synthetic-item"


class Batch(list):
    def __init__(self, *rows, status="ok", limited=False):
        super().__init__(rows)
        self.rate_limited = limited
        self.status = status
        self.warnings = ["private-service-detail"] if status != "ok" else []


def domestic(**extra):
    return {
        "doi": DOI.upper(),
        "title": "氢键与离子对",
        "journal": "物理化学学报",
        "authors": ["测试甲"],
        "issn": "1000-6818",
        "year": 2026,
        "date": "2026-01-03",
        "country": "CN",
        "domestic": True,
        "metadata_url": "https://api.crossref.org/works/" + DOI,
        "source_url": "https://doi.org/" + DOI,
        **extra,
    }


def general():
    return {
        "DOI": DOI,
        "title": ["氢键与离子对"],
        "type": "journal-article",
        "container-title": ["Acta Physico Chimica Sinica"],
        "ISSN": ["1000-6818"],
        "author": [{"family": "测试", "given": "甲"}],
        "published": {"date-parts": [[2026, 1, 3]]},
    }


def search(sources):
    return search_literature(
        PROJECT, PLAN, as_of=DAY, online=True, sources=sources, terms=["氢键"], limit=4
    )


@pytest.mark.parametrize(
    ("journal", "issn"),
    [
        ("《化学学报》", "0567-7351"),
        ("Journal of Materials Science & Technology", "1005-0302"),
        ("中国科学：化学", "1674-7224"),
        ("1000-6818", "1000-6818"),
    ],
)
def test_preview_exact_catalog_and_public_topic(journal, issn):
    view = preview_search(PROJECT, PLAN, as_of=DAY, sources=ALL, terms=[journal, "氢键"], limit=4)
    assert view["sources"] == ALL and len(view["queries"]) == 5
    assert view["upstreams"] == ["crossref", "europe_pmc", "openalex"]
    q = view["queries"][1]
    assert q["params"]["query.title"] == "氢键" and q["issns"] == [issn]
    assert q["upstream"] == "crossref" and q["params"]["rows"] == 4
    assert "issn:" + issn in q["params"]["filter"]
    assert view["queries"][-1]["upstream"] == "openalex"
    assert "private-label" not in str(view)
    assert "共享" in str(view["warnings"]) and "限额" in str(view["warnings"])
    assert preview_search(PROJECT, PLAN)["sources"] == ["crossref", "europe_pmc"]


@pytest.mark.parametrize(
    "bad", ["Unknown & Journal", "https：//example.invalid/", "期刊＠账号", "《化学学报》&x=1"]
)
def test_punctuation_exception_only_for_exact_catalog_entry(bad):
    with pytest.raises(ValueError):
        preview_search(PROJECT, PLAN, terms=[bad], sources=["cn_crossref"])


def test_shared_doi_single_entry_and_known_upstream_with_independent_access_modes(monkeypatch):
    calls = []
    monkeypatch.setattr(online, "_next_crossref", 0)
    monkeypatch.setattr(online, "_request", lambda _: calls.append("crossref") or [general()])
    monkeypatch.setattr(
        cnjournals, "search_crossref", lambda *_: calls.append("cn_crossref") or [domestic()]
    )
    monkeypatch.setattr(online, "_request_openalex", lambda _: [])
    monkeypatch.setattr(online, "_request_europe_pmc", lambda _: [])
    monkeypatch.setattr(cnjournals, "search", lambda *_: [])
    rows = search(ALL)
    assert calls == ["crossref", "cn_crossref"]
    assert [p["source"] for p in rows.search_info["providers"]] == ALL
    assert rows.search_info["returned"] == 1
    [fresh] = [r for r in rows if "builtin" not in r["sources"]]
    assert fresh["sources"] == ["crossref", "cn_crossref"] and fresh["upstreams"] == ["crossref"]
    assert fresh["authors"] == ["测试甲"] and fresh["domestic"] and not fresh["verified"]
    assert "共享 Crossref 上游" in fresh["evidence"]
    assert len(fresh["source_records"]) == 2
    assert fresh["source_records"][1]["metadata_url"] == "https://api.crossref.org/works/" + DOI
    monkeypatch.setattr(doi, "_request_doi", lambda *_: {"status": "ok", "message": general()})
    exact = lookup_dois(PROJECT, PLAN, dois=[DOI], online=True, as_of=DAY)
    [merged] = apply_rankings(merge_references([fresh, *exact, *exact]), {}, as_of=DAY)
    assert merged["upstreams"] == ["crossref"] and len(merged["source_records"]) == 3
    assert sum(record.get("mode") == "doi" for record in merged["source_records"]) == 1
    assert not merged["verified"] and merged["bibliography_exportable"]


def test_429_skips_same_provider_only_and_does_not_echo_raw_errors(monkeypatch):
    def limited(_):
        raise online._RateLimited

    monkeypatch.setattr(online, "_request", limited)
    monkeypatch.setattr(cnjournals, "search_crossref", lambda *_: pytest.fail("no fallback"))
    monkeypatch.setattr(cnjournals, "search", lambda *_: Batch(status="error", limited=True))
    monkeypatch.setattr(online, "_request_openalex", lambda _: pytest.fail("no second OpenAlex call"))
    monkeypatch.setattr(online, "_request_europe_pmc", lambda _: [])
    rows = search(["crossref", "cnjournals", "europe_pmc", "cn_crossref", "openalex"])
    assert [p["status"] for p in rows.search_info["providers"]] == [
        "rate_limited",
        "rate_limited",
        "empty",
        "skipped",
        "skipped",
    ]
    assert "private-service-detail" not in str(rows.warnings)
    assert "未发送" in str(rows.warnings)
    assert rows and all(r["sources"] == ["builtin"] for r in rows)


def test_partial_and_truncated_records_keep_granularity_and_distinct_authorization(monkeypatch):
    monkeypatch.setattr(online, "_next_crossref", 0)
    monkeypatch.setattr(cnjournals, "search", lambda *_: pytest.fail("no automatic source change"))
    monkeypatch.setattr(online, "_request", lambda *_: pytest.fail("no unrestricted fallback"))
    monkeypatch.setattr(
        cnjournals,
        "search_crossref",
        lambda *_: Batch(
            domestic(date="2025", year=2025),
            domestic(doi="10.5555/missing", authors=[]),
            status="partial",
        ),
    )
    rows = search(["cn_crossref"])
    [p] = rows.search_info["providers"]
    assert p["status"] == "partial" and p["count"] == 2
    assert p["imprecise_dates"] == p["incomplete_records"] == 1
    assert "private-service-detail" not in str(rows.warnings)
    fresh = {r["doi"]: r for r in rows if "cn_crossref" in r["sources"]}
    assert fresh[DOI]["date"] == "2025" and fresh[DOI]["bibliography_exportable"]
    assert not fresh[DOI]["in_window"] and not fresh["10.5555/missing"]["bibliography_exportable"]


def test_domestic_429_blocks_general_crossref(monkeypatch):
    monkeypatch.setattr(online, "_next_crossref", 0)
    monkeypatch.setattr(cnjournals, "search_crossref", lambda *_: Batch(status="rate_limited"))
    monkeypatch.setattr(online, "_request", lambda _: pytest.fail("no remaining quota"))
    rows = search(["cn_crossref", "crossref"])
    assert [p["status"] for p in rows.search_info["providers"]] == ["rate_limited", "skipped"]
