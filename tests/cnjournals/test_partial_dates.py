"""Offline synthetic publication dates. None of the generated records are actual papers."""

from unittest.mock import Mock

import pytest

from molweave import cnjournals as cn
from molweave.cnjournals import _online
from molweave.cnjournals._dates import date_bounds

SOURCES = {
    "cn_crossref": (cn.preview_crossref, cn.search_crossref),
    "cn_doaj": (cn.preview_doaj, cn.search_doaj),
    "cnjournals": (cn.preview, cn.search),
}
TERMS = ["carbonyl oxidative addition", "有机化学"]
WINDOW = ("2025-01-01", "2026-12-24")


def article(source, published, number=1):
    parts = [int(v) for v in published.split("-")]
    title = f"合成题录 {number}"
    doi = f"10.5555/synthetic-{number}"
    issns = ["0253-2786"]
    if source == "cn_crossref":
        return {
            "DOI": doi,
            "type": "journal-article",
            "title": [title],
            "container-title": ["有机化学"],
            "ISSN": issns,
            "published": {"date-parts": [parts]},
        }
    if source == "cn_doaj":
        return {
            "id": f"{number:032x}",
            "bibjson": {
                "title": title,
                "journal": {"title": "有机化学", "issns": issns},
                **dict(zip(("year", "month", "day"), parts, strict=False)),
            },
        }
    return {
        "id": f"https://openalex.org/W{number}",
        "doi": doi,
        "title": title,
        "type": "article",
        "language": "zh",
        "is_retracted": False,
        "publication_year": parts[0],
        "publication_date": published,
        "primary_location": {"source": {"type": "journal", "issn": issns}},
    }


@pytest.fixture
def transport(monkeypatch):
    mock = Mock()
    monkeypatch.setattr(_online, "_read_json", mock)
    return mock


def page(transport, source, articles):
    if source == "cn_crossref":
        transport.return_value = {"status": "ok", "message": {"items": articles}}
    else:
        transport.return_value = {"results": articles}


@pytest.mark.parametrize("source", SOURCES)
def test_one_local_policy_same_page_and_parameters(transport, source):
    preview, search = SOURCES[source]
    dates = ["2026", "2025", "2026-12", "2026-12-24", "2026-12-25", "2024", "2027-01", "2025-06"]
    page(transport, source, [article(source, d, n) for n, d in enumerate(dates, 1)])
    request = preview(TERMS, *WINDOW, 8, page=2)
    assert not transport.called
    for options in ({}, {"include_partial_dates": False}, {"include_partial_dates": True}):
        result = search(TERMS, *WINDOW, 8, page=2, **options)
        transport.assert_called_once()
        host, params = transport.call_args.args
        assert request["endpoint"].startswith("https://" + host + "/")
        assert params == request["params"] and "include_partial_dates" not in str(params)
        transport.reset_mock()
        positions = [1, 2, 3, 4, 8] if options.get("include_partial_dates") else [2, 4, 8]
        assert [(r["position"], r["date"]) for r in result] == [(i, dates[i - 1]) for i in positions]
        assert result.date_stats == {
            "checked": 8,
            "excluded": 8 - len(positions),
            "partial": len(positions) - 3,
        }
        assert all(r["page"] == 2 and r["limit"] == 8 for r in result)
        assert all(not r.get("verified") and not r.get("selected") for r in result)
        assert all(("检索范围" in r["relevance"]) == (r["position"] in (1, 3)) for r in result)


@pytest.mark.parametrize("source", SOURCES)
def test_exact_leap_day_is_shared_by_year_month_and_day(transport, source):
    _, search = SOURCES[source]
    dates = ["2024", "2024-02", "2024-02-29", "2024-02-28", "2024-03", "2023-02-29", "2024-02-30"]
    page(transport, source, [article(source, d, n) for n, d in enumerate(dates, 1)])
    day = "2024-02-29"
    strict = search(TERMS, day, day)
    assert [r["date"] for r in strict] == [day]
    assert strict.date_stats == {"checked": 5, "excluded": 4, "partial": 0}
    overlap = search(TERMS, day, day, include_partial_dates=True)
    assert [r["date"] for r in overlap] == dates[:3]
    assert overlap.date_stats == {"checked": 5, "excluded": 2, "partial": 2}
    full = search(TERMS, "2024-02-01", day)
    assert [r["date"] for r in full] == dates[1:4]
    assert full.date_stats == {"checked": 5, "excluded": 2, "partial": 0}


@pytest.mark.parametrize("source", SOURCES)
def test_local_date_rejection_empty_page_and_failure_are_distinct(transport, source):
    _, search = SOURCES[source]
    page(transport, source, [article(source, "2026-12")])
    strict = search(TERMS, *WINDOW)
    assert strict.status == "empty" and not strict and "精度不足" in strict.warnings[0]
    assert strict.date_stats == {"checked": 1, "excluded": 1, "partial": 0}
    overlap = search(TERMS, *WINDOW, include_partial_dates=True)
    assert overlap[0]["date"] == "2026-12"
    assert overlap.date_stats == {"checked": 1, "excluded": 0, "partial": 1}
    outside = search(TERMS, WINDOW[0], "2026-11-30", include_partial_dates=True)
    assert outside.status == "empty" and "范围外" in outside.warnings[0]
    assert outside.date_stats == strict.date_stats
    page(transport, source, [])
    empty = search(TERMS, *WINDOW, include_partial_dates=True)
    assert empty.status == "empty" and not empty.warnings
    assert empty.date_stats == {"checked": 0, "excluded": 0, "partial": 0}
    for error, status in [(TimeoutError, "timeout"), (OSError, "error"), (ValueError, "error")]:
        transport.reset_mock()
        transport.side_effect = error
        failed = search(TERMS, *WINDOW, include_partial_dates=True)
        assert not failed and failed.status == status and failed.date_stats is None
        transport.assert_called_once()


@pytest.mark.parametrize("source", SOURCES)
def test_opt_in_must_be_boolean_and_keyword_only(transport, source):
    _, search = SOURCES[source]
    for bad in ("true", "false", "0", 1, 0, 1.0, None, [], {}):
        with pytest.raises(ValueError, match="布尔"):
            search(TERMS, *WINDOW, include_partial_dates=bad)
    with pytest.raises(TypeError):
        search(TERMS, *WINDOW, 10, True)
    for start, end in [("2025-02-29", WINDOW[1]), WINDOW[::-1], ("2024-2-01", WINDOW[1])]:
        with pytest.raises(ValueError):
            search(TERMS, start, end, include_partial_dates=True)
    assert not transport.called


@pytest.mark.parametrize("source", SOURCES)
@pytest.mark.parametrize("reverse", [False, True])
def test_duplicate_boundary_never_replaces_strict_hit(transport, source, reverse):
    _, search = SOURCES[source]
    articles = [article(source, d) for d in ("2026", "2026-12", "2026-12-18")]
    page(transport, source, articles[::-1] if reverse else articles)
    result = search(TERMS, *WINDOW, include_partial_dates=True)
    assert result.status == "partial"
    assert result.date_stats == {"checked": 3, "excluded": 0, "partial": 2}
    (row,) = result
    assert row["date"] == "2026-12-18" and row["position"] == (1 if reverse else 3)
    assert "检索范围" not in row["relevance"]


def test_crossref_earliest_publication_and_chinese_title_gate(transport):
    def sample(n, **kwargs):
        return {**article("cn_crossref", "2026", n), **kwargs}

    articles = [
        sample(1, **{"published-online": {"date-parts": [[2024, 9, 15]]}}),
        sample(2, **{"published-print": {"date-parts": [[2026, 2, 29]]}}),
        sample(3, title=["不匹配的中文标题"]),
        sample(4, **{"container-title": ["化学学报"]}),
        sample(5, published={"date-parts": [[2026, True]]}),
        sample(6, published={"date-parts": [[2026], [2025]]}),
        sample(7, indexed={"date-parts": [[2025, 12, 31]]}),
    ]
    page(transport, "cn_crossref", articles)
    result = cn.search_crossref(["合成", "有机化学"], *WINDOW, include_partial_dates=True)
    assert result.date_stats == {"checked": 2, "excluded": 1, "partial": 1}
    (row,) = result
    assert row["position"] == 7 and row["date"] == "2026"
    assert transport.call_args.args[1]["query.title"] == "合成"


def test_an_earlier_edition_can_disprove_overlap_without_inventing_a_day(transport):
    items = []
    for n, parts in enumerate(([2026, 3], [2026, 4, 29], [2026, 4, 30], [2026, 5]), 1):
        item = article("cn_crossref", "2026", n)
        item["published-online"] = {"date-parts": [parts]}
        items.append(item)
    page(transport, "cn_crossref", items)
    result = cn.search_crossref(TERMS, "2026-04-30", "2026-06-30", include_partial_dates=True)
    assert [(r["position"], r["date"]) for r in result] == [(3, "2026"), (4, "2026")]
    assert all("_published_by" not in r for r in result)
    assert result.date_stats == {"checked": 4, "excluded": 2, "partial": 2}


def test_openalex_january_placeholder_and_invalid_field_types(transport):
    dates = [None, "2026-01-01", "2026-01-02", False, 0, [], {}, "", "2026-02-29", "2025-01-02"]
    items = [dict(article("cnjournals", "2026", n), publication_date=d) for n, d in enumerate(dates, 1)]
    page(transport, "cnjournals", items)
    result = cn.search(TERMS, *WINDOW, include_partial_dates=True)
    assert [r["date"] for r in result] == ["2026", "2026", "2026-01-02"]
    assert result.date_stats == {"checked": 3, "excluded": 0, "partial": 2}
    assert [r["date"] for r in cn.search(TERMS, *WINDOW)] == ["2026-01-02"]


@pytest.mark.parametrize("source", ["cn_doaj", "cn_crossref"])
def test_an_explicit_first_of_january_keeps_day_precision(transport, source):
    _, search = SOURCES[source]
    page(transport, source, [article(source, "2025-01-01"), article(source, "2025", 2)])
    result = search(TERMS, "2025-01-01", "2025-01-01", include_partial_dates=True)
    assert [r["date"] for r in result] == ["2025-01-01", "2025"]
    assert result.date_stats == {"checked": 2, "excluded": 0, "partial": 1}


@pytest.mark.parametrize("source", SOURCES)
def test_missing_or_illegal_publication_date_is_not_an_empty_search(transport, source):
    _, search = SOURCES[source]
    missing = article(source, "2026")
    if source == "cn_crossref":
        missing["deposited"] = missing.pop("published")
    elif source == "cn_doaj":
        del missing["bibjson"]["year"]
        missing["created_date"] = "2025-06-01"
    else:
        del missing["publication_year"], missing["publication_date"]
        missing["updated_date"] = "2025-06-01"
    page(transport, source, [missing, article(source, "2026-02-29", 2)])
    result = search(TERMS, *WINDOW, include_partial_dates=True)
    assert not result and result.status == "error" and result.date_stats is None


def test_doaj_day_without_month_and_indexing_dates_are_not_publication_dates(transport):
    items = []
    for n, fields in enumerate([{"day": "7"}, {"day": 32}, {"month": "00"}, {"year": None}, {}], 1):
        item = article("cn_doaj", "2026", n)
        item["bibjson"].update(fields)
        item["created_date"] = "2025-01-02"
        items.append(item)
    page(transport, "cn_doaj", items)
    rows = cn.search_doaj(TERMS, *WINDOW, include_partial_dates=True)
    assert [(r["date"], r["position"]) for r in rows] == [("2026", 5)]
    assert rows.date_stats == {"checked": 1, "excluded": 0, "partial": 1}


def test_date_bounds_respects_civil_calendar_and_original_precision():
    for value, end in [
        ("1900-02", "1900-02-28"),
        ("2000-02", "2000-02-29"),
        ("2024-02", "2024-02-29"),
        ("2026-04", "2026-04-30"),
        ("2026-12", "2026-12-31"),
    ]:
        assert date_bounds(value) == (value + "-01", end)
    assert date_bounds("2024") == ("2024-01-01", "2024-12-31")
    assert date_bounds("2024-02-29") == ("2024-02-29", "2024-02-29")
    for bad in (
        None,
        False,
        "",
        2026,
        "0200",
        "2024-2",
        "2024-00",
        "2024-13",
        "1900-02-29",
        "2026-12-00",
        "20260201",
        "2024-12\n",
    ):
        with pytest.raises(ValueError):
            date_bounds(bad)
