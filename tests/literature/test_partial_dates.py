"""Only domestic views of an upstream can opt into uncertain boundary dates."""

from datetime import date

import pytest

from molweave import cnjournals, literature
from molweave.cnjournals import _online as adapters
from molweave.literature import online

PLAN = {"id": "test"}
DAY = date(2026, 12, 22)
WINDOW = {"date_from": "2025-01-01", "date_to": DAY.isoformat(), "as_of": DAY}
SOURCES = ["cnjournals", "cn_crossref", "cn_doaj"]
ARGS = dict(terms=["氢键"], sources=SOURCES, **WINDOW)
DOI = "10.5555/test-date-precision"


@pytest.fixture(autouse=True)
def local_only(monkeypatch):
    def deny(*args, **kwargs):
        pytest.fail("unexpected request")

    monkeypatch.setattr(online, "_json_request", deny)
    monkeypatch.setattr(adapters, "_read_json", deny)
    monkeypatch.setattr(online, "_wait_until", lambda *_: None)


def citation(when, doi=DOI):
    return {
        "title": "氢键示例",
        "journal": "合成测试刊",
        "authors": ["测试甲"],
        "date": when,
        "year": int(when[:4]),
        "doi": doi,
        "verified": True,
        "date_match": {"partial": False},  # Never inherit outside assertions.
    }


def search(**options):
    return literature.search_literature({}, PLAN, online=True, **(ARGS | options))


@pytest.mark.parametrize("flag", ["false", "true", 1, 0, 1.0, None, [], {}])
def test_non_booleans_are_never_permission(flag):
    with pytest.raises(ValueError, match="布尔"):
        literature.preview_search({}, PLAN, include_partial_dates=flag, **ARGS)
    with pytest.raises(ValueError, match="布尔"):
        search(include_partial_dates=flag)


def test_explicit_domestic_scope_required():
    for sources in (["crossref", "doaj", "openalex", "europe_pmc"], None):
        with pytest.raises(ValueError, match="国内"):
            literature.preview_search({}, PLAN, sources=sources, include_partial_dates=True)
    for extra in ({}, {"online": True}, ARGS):
        with pytest.raises(ValueError, match="预览"):
            literature.search_literature({}, PLAN, include_partial_dates=True, **extra)
    with pytest.raises(ValueError, match="国内"):
        search(sources=["doaj"], include_partial_dates=True)


@pytest.mark.parametrize(
    ("source", "adapter"),
    list(zip(SOURCES, ["search", "search_crossref", "search_doaj"], strict=True)),
)
def test_recheck_intersection_and_precision_before_merging(source, adapter, monkeypatch):
    calls = []

    def fake(terms, start, end, limit, **kwargs):
        calls.append((terms, start, end, kwargs))
        return [
            citation(value, DOI + str(i))
            for i, value in enumerate(
                ["2026", "2026-12", "2026-11", "2026-12-22", "2026-12-23", "2024", "2026-02-29", "2025"]
            )
        ]

    monkeypatch.setattr(cnjournals, adapter, fake)
    for flag in (False, True):
        rows = search(sources=[source], include_partial_dates=flag, page=2)
        fresh = [r for r in rows if source in r["sources"]]
        assert {r["date"] for r in fresh} == {"2026-11", "2026-12-22", "2025"} | (
            {"2026", "2026-12"} if flag else set()
        )
        for ref in fresh:
            assert not ref["verified"] and "date_match" not in ref
            (row,) = ref["source_records"]
            if not flag:
                assert "date_match" not in row
                continue
            m = row["date_match"]
            assert m["partial"] is (ref["date"] in ("2026", "2026-12"))
            assert m["precision"] == {4: "year", 7: "month", 10: "day"}[len(ref["date"])]
            assert m["start"].startswith(row["date"]) and m["end"].startswith(row["date"])
            assert m["date_from"] == "2025-01-01" and m["date_to"] == "2026-12-22"
    assert calls == [
        (["氢键"], "2025-01-01", "2026-12-22", {"page": 2}),
        (["氢键"], "2025-01-01", "2026-12-22", {"page": 2, "include_partial_dates": True}),
    ]


def test_same_doi_sources_and_search_windows_remain_distinct(monkeypatch):
    calls = []
    general = {
        "DOI": DOI,
        "type": "journal-article",
        "title": ["氢键示例"],
        "author": [{"family": "测试甲"}],
        "container-title": ["合成测试刊"],
        "published": {"date-parts": [[2026, 2, 4]]},
    }
    monkeypatch.setattr(online, "_request", lambda params: calls.append(params) or [general])
    monkeypatch.setattr(cnjournals, "search_crossref", lambda *a, **kw: [citation("2026")])
    options = dict(ARGS, sources=["crossref", "cn_crossref"])
    disabled = literature.preview_search({}, PLAN, **options)
    enabled = literature.preview_search({}, PLAN, **options, include_partial_dates=True)
    assert not calls and disabled["queries"] == enabled["queries"]
    assert disabled["include_partial_dates"] is False and enabled["include_partial_dates"] is True
    assert "日期不确定" in str(enabled["warnings"])
    records = []
    for end in ("2026-12-22", "2026-12-21", "2026-12-22"):
        result = search(sources=options["sources"], date_to=end, include_partial_dates=True)
        assert result.search_info["returned"] == 1
        assert "date_stats" not in result.search_info["providers"][0]
        (ref,) = [r for r in result if r["doi"] == DOI]
        records.append(ref)
    (merged,) = literature.merge_references(records)
    assert len(calls) == 3 and calls[0] == disabled["queries"][0]["params"]
    assert merged["date"] == "2026-02-04" and not merged["verified"]
    first, a, b = merged["source_records"]
    assert first["source"] == "crossref" and "date_match" not in first
    assert a["date_match"]["partial"] and b["date_match"]["partial"]
    assert a["date_match"]["date_to"] != b["date_match"]["date_to"]


def test_general_channel_keeps_its_own_year_policy(monkeypatch):
    general = {
        "DOI": DOI,
        "type": "journal-article",
        "title": ["氢键示例"],
        "container-title": ["合成测试刊"],
        "published": {"date-parts": [[2026]]},
    }
    monkeypatch.setattr(online, "_request", lambda _: [general])
    monkeypatch.setattr(cnjournals, "search_crossref", lambda *a, **kw: [citation("2026", DOI + "-cn")])
    for flag in (False, True):
        result = search(sources=["crossref", "cn_crossref"], include_partial_dates=flag)
        (record,) = [r for r in result if r["doi"] == DOI]
        assert record["date"] == "2026" and "date_match" not in record["source_records"][0]
        assert result.search_info["returned"] == 1 + int(flag)


def test_timeout_empty_and_excluded_are_different_outcomes(monkeypatch):
    def timeout(_):
        raise TimeoutError("untrusted response")

    monkeypatch.setattr(adapters, "_request", timeout)
    monkeypatch.setattr(adapters, "_request_doaj", lambda _: [])
    monkeypatch.setattr(
        adapters,
        "_request_crossref",
        lambda _: [
            {
                "DOI": DOI,
                "type": "journal-article",
                "title": ["氢键示例"],
                "container-title": ["物理化学学报"],
                "ISSN": ["1000-6818"],
                "published": {"date-parts": [[2024]]},
            }
        ],
    )
    result = search(terms=["氢键", "物理化学学报"], include_partial_dates=True)
    failed, filtered, empty = result.search_info["providers"]
    assert failed["status"] == "timeout" and "date_stats" not in failed
    assert filtered["status"] == empty["status"] == "empty"
    assert filtered["date_stats"] == {"checked": 1, "excluded": 1, "partial": 0}
    assert empty["date_stats"] == {"checked": 0, "excluded": 0, "partial": 0}
    assert "日期筛除 1 条" in filtered["message"]
    assert not result.search_info["returned"]
    assert "untrusted response" not in str(result.search_info)
