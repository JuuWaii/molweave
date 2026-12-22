"""Synthetic page boundaries and transports. No live network access in this suite."""

import json
from datetime import date
from unittest.mock import Mock
from urllib.parse import parse_qs, urlsplit

import pytest

from molweave import cnjournals
from molweave.literature import (
    apply_rankings,
    export_bibliography,
    export_endnote,
    merge_references,
    online,
    preview_search,
    search_literature,
)

DAY = date(2026, 12, 22)
PLAN = {"id": "fixture"}
PROJECT = {
    "name": "private-project",
    "systems": [{"format": "smiles", "text": "CCCC", "name": "private-label"}],
}
GENERAL = ["crossref", "openalex", "doaj"]
DOMESTIC = ["cn_crossref", "cnjournals", "cn_doaj"]
DOI = "10.5555/pagination"


def options(**kwargs):
    return {"sources": GENERAL, "terms": ["hydrogen bond"], "limit": 2, "as_of": DAY, **kwargs}


def preview(**kwargs):
    return preview_search(PROJECT, PLAN, **options(**kwargs))


def run(**kwargs):
    return search_literature(PROJECT, PLAN, online=True, **options(**kwargs))


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    monkeypatch.setattr(online, "HTTPSConnection", lambda *_a, **_kw: pytest.fail("unexpected network"))
    monkeypatch.setattr(online, "_next_crossref", 0.0)
    monkeypatch.setattr(online, "_next_doaj", 0.0)


@pytest.mark.parametrize("value", [0, -1, 11, 1.0, True, False, None, "1", "2&mailto=test", {}, []])
def test_invalid_pages_rejected_without_network(value):
    with pytest.raises(ValueError, match="页码"):
        preview(page=value)
    with pytest.raises(ValueError, match="页码"):
        run(page=value)


@pytest.mark.parametrize(
    "sources", [None, ["europe_pmc"], ["doaj", "europe_pmc"], ["europe_pmc", *GENERAL, *DOMESTIC]]
)
def test_europe_pmc_cannot_be_silently_removed_or_retrieved_by_cursor(sources):
    with pytest.raises(ValueError, match="取消 Europe PMC"):
        preview(page=2, sources=sources)
    if sources is not None:
        with pytest.raises(ValueError, match="取消 Europe PMC"):
            run(page=2, sources=sources)


def test_default_and_legacy_are_first_page_only():
    assert preview() == preview(page=1)
    assert preview_search(PROJECT, PLAN)["sources"] == ["crossref", "europe_pmc"]
    assert all(
        "offset" not in q["params"] and "page" not in q["params"]
        for q in preview(sources=GENERAL + DOMESTIC)["queries"]
    )
    for consent in (False, True):
        with pytest.raises(ValueError, match="预览"):
            search_literature(PROJECT, PLAN, page=2, online=consent)


@pytest.mark.parametrize(
    "term",
    [
        "a@host.invalid",
        "acct%40host.invalid",
        "ORCID 0000-0001-0002-000X",
        "0000-0001-0002-000X",
        "session_id private",
        "user name private",
        "ＡＰＩ＿ＫＥＹ private",
        "mailto private",
        "api-token private",
        "CCCC",
    ],
)
def test_no_paged_requests_for_identity_or_structure_fields(term):
    with pytest.raises(ValueError, match="检索词"):
        run(page=3, terms=[term])


@pytest.mark.parametrize("page,limit", [(1, 1), (2, 15), (10, 50)])
def test_six_preview_targets_only_public_fields(page, limit):
    view = preview(page=page, limit=limit, sources=GENERAL + DOMESTIC)
    assert view["page"] == page and view["limit"] == limit and len(view["queries"]) == 6
    assert "private-" not in str(view) and "CCCC" not in str(view)
    for q in view["queries"]:
        assert q["page"] == page and q["limit"] == limit
        url = urlsplit(q["url"])
        fields = parse_qs(url.query)
        assert not set(fields).intersection(
            {"cursor", "cursorMark", "mailto", "email", "api_key", "author"}
        )
        assert url.scheme == "https" and not url.username and not url.fragment
        upstream = q["upstream"]
        assert (
            url.hostname
            == {"crossref": "api.crossref.org", "openalex": "api.openalex.org", "doaj": "doaj.org"}[
                upstream
            ]
        )
        if upstream == "crossref":
            assert fields["rows"] == [str(limit)] and fields.get("offset", ["0"]) == [
                str((page - 1) * limit)
            ]
        else:
            assert fields.get("page", ["1"]) == [str(page)]
            if upstream == "doaj":
                assert url.query == f"pageSize={limit}" + (f"&page={page}" if page > 1 else "")
            else:
                assert fields["per_page"] == [str(limit)]


def envelope(source, page):
    size = 2
    if source == "crossref":
        paper = {
            "DOI": DOI,
            "title": ["Hydrogen bond test"],
            "container-title": ["Fixture journal"],
            "author": [{"family": "Test"}],
            "type": "journal-article",
            "published": {"date-parts": [[2026, 1, 8]]},
        }
        return {
            "status": "ok",
            "message": {
                "query": {"start-index": (page - 1) * size},
                "items-per-page": size,
                "items": [{}, paper],
                "next-cursor": "private-cursor",
            },
        }
    if source == "openalex":
        paper = {
            "doi": DOI,
            "title": "Hydrogen bond test",
            "publication_date": "2026-01-08",
            "type": "article",
            "primary_location": {"source": {"display_name": "Fixture journal", "type": "journal"}},
            "authorships": [{"raw_author_name": "Test"}],
        }
        return {
            "meta": {"page": page, "per_page": size, "next_cursor": "private-cursor"},
            "results": [{}, paper],
        }
    paper = {
        "id": "a" * 32,
        "bibjson": {
            "title": "Hydrogen bond test",
            "year": "2026",
            "author": [{"name": "Test"}],
            "journal": {"title": "Fixture journal"},
            "identifier": [{"type": "doi", "id": DOI}],
        },
    }
    return {
        "page": page,
        "pageSize": size,
        "results": [{}, paper],
        "next": "https://private-origin.invalid",
    }


@pytest.mark.parametrize("source", GENERAL)
def test_exact_page_only_no_prefetch_preserve_original_position(monkeypatch, source):
    calls = []

    class Connection:
        sock = None
        status = 200

        def __init__(self, host, timeout):
            assert 0 < timeout <= 8
            self.host = host
            self.data = json.dumps(envelope(source, 10)).encode()

        def request(self, method, path, headers):
            assert method == "GET" and set(headers) == {"User-Agent", "Accept"}
            calls.append("https://" + self.host + path)

        def getresponse(self):
            return self

        def read1(self, size):
            data, self.data = self.data[:size], self.data[size:]
            return data

        def close(self):
            pass

    monkeypatch.setattr(online, "HTTPSConnection", Connection)
    view = preview(sources=[source], page=10)
    assert not calls
    rows = run(sources=[source], page=10)
    assert calls == [view["queries"][0]["url"]]
    (status,) = rows.search_info["providers"]
    assert status["page"] == 10 and status["limit"] == 2 and status["count"] == 1
    assert status["status"] == "partial"
    (row,) = rows
    (record,) = row["source_records"]
    assert (record["page"], record["limit"], record["position"]) == (10, 2, 2)
    assert "第 10 页" in row["evidence"] and not row["verified"]
    assert "private-" not in str([rows, rows.search_info])


@pytest.mark.parametrize("source", GENERAL)
def test_wrong_echo_produces_no_mislabeled_rows(monkeypatch, source):
    monkeypatch.setattr(online, "_json_request", lambda source, _: envelope(source, 1))
    rows = run(sources=[source], page=3)
    (status,) = rows.search_info["providers"]
    assert not rows and status["status"] == "error" and "不一致" in status["message"]


def test_duplicate_reappears_across_pages_without_overwrite_or_approval(monkeypatch, tmp_path):
    def response(source, params):
        page = params.get("page", 1)
        data = envelope(source, page)
        if page == 2:
            data["results"][1]["authorships"][0]["raw_author_name"] = "Changed"
        return data

    monkeypatch.setattr(online, "_json_request", response)
    first = run(sources=["openalex"])[0]
    second = run(sources=["openalex"], page=2)[0]
    rows = apply_rankings(merge_references([first, second, second]), {}, as_of=DAY)
    (ref,) = rows
    assert [r["page"] for r in ref["source_records"]] == [1, 2]
    assert ref["authors"] == ["Test"] and ref["metadata_differences"] == ["authors"]
    assert not ref["verified"] and not any(ref["eligible"].values())
    assert not export_endnote(rows, tmp_path)["files"]
    assert export_bibliography(rows, tmp_path)["files"]
    for ext in ("ris", "enw"):
        note = (tmp_path / f"bibliography.{ext}").read_text(encoding="utf-8")
        assert "第 1 页" in note and "第 2 页" in note and "Changed" not in note


@pytest.mark.parametrize(
    "source,method", list(zip(DOMESTIC, ["search_crossref", "search", "search_doaj"], strict=True))
)
def test_domestic_only_one_call_and_pre_filter_position(monkeypatch, source, method):
    seen = []

    def response(terms, start, end, limit, *, page):
        seen.append((page, limit))
        return [
            {
                "title": "氢键",
                "authors": ["测试甲"],
                "date": "2026-01-08",
                "journal": "化学学报",
                "position": 2,
                "country": "CN",
                "issn": "0567-7351",
                "doi": DOI,
            }
        ]

    monkeypatch.setattr(cnjournals, method, response)
    rows = run(sources=[source], page=3, terms=["氢键"])
    assert seen == [(3, 2)]
    (record,) = rows[0]["source_records"]
    assert (record["page"], record["limit"], record["position"]) == (3, 2, 2)


def test_throttled_shared_source_skips_secondary_only(monkeypatch):
    def respond(source, params):
        if source == "openalex":
            raise online._RateLimited("61")
        return {"results": [], "page": 4, "pageSize": 2}

    monkeypatch.setattr(online, "_json_request", respond)
    monkeypatch.setattr(cnjournals, "search", lambda *_a, **_kw: pytest.fail("no sibling request"))
    rows = run(sources=["openalex", "cnjournals", "doaj"], page=4)
    statuses = rows.search_info["providers"]
    assert [r["status"] for r in statuses] == ["rate_limited", "skipped", "empty"]
    assert all((r["page"], r["limit"]) == (4, 2) for r in statuses)
    assert statuses[0]["retry_after_seconds"] == 61 and "2 分钟" in statuses[0]["message"]
    assert not rows and not online._RateLimited("private-error").seconds


@pytest.mark.parametrize(
    "header,seconds", [("20732", 20732), ("private-info", None), ("9999999", None), (None, None)]
)
def test_retry_header_is_numeric_only_and_no_request_repeated(monkeypatch, header, seconds):
    conn = Mock(sock=None)
    conn.getresponse.return_value = Mock(
        status=429, headers={"Retry-After": header, "X-Debug": "private-response"}
    )
    monkeypatch.setattr(online, "HTTPSConnection", Mock(return_value=conn))
    rows = run(sources=["openalex"], page=2)
    (provider,) = rows.search_info["providers"]
    conn.request.assert_called_once()
    conn.close.assert_called_once()
    assert provider["status"] == "rate_limited"
    assert provider.get("retry_after_seconds") == seconds
    assert "private-" not in str(rows.search_info)


def test_domestic_rate_limit_without_legacy_page_and_empty_after_filter(monkeypatch):
    class Limited(list):
        status = "error"
        rate_limited = True
        retry_after_seconds = 142
        warnings = ("private-provider-detail",)

    class Filtered(list):
        status = "empty"
        warnings = ("private-provider-detail",)

    monkeypatch.setattr(cnjournals, "search", lambda *_args: Limited())
    monkeypatch.setattr(cnjournals, "search_doaj", lambda *_args: Filtered())
    view = preview(sources=["cnjournals", "openalex", "cn_doaj"])
    view.pop("page")
    for query in view["queries"]:
        query.pop("page")
    providers = [info for _, info in online.retrieve(view)]
    assert [p["status"] for p in providers] == ["rate_limited", "skipped", "empty"]
    assert all(p["page"] == 1 for p in providers)
    assert providers[0]["retry_after_seconds"] == 142
    assert "日期" in providers[2]["message"]
    assert "private-" not in str(providers)
