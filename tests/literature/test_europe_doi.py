"""Offline exact DOI transport and projection. All identifiers and citations are synthetic."""

import io
import json
from copy import deepcopy
from urllib.parse import parse_qs, urlsplit

import pytest

from molweave.literature import _europe_doi, doi, online, preview_dois
from molweave.literature.stored import stored_sources

KEY = "10.5555/teaching-(oxide)+x:y;1"
SOURCE = "europe_pmc"


def journal_record(identifier=KEY, **overrides):
    return {
        "source": "MED",
        "id": "82001",
        "pmid": "82001",
        "doi": identifier.upper(),
        "title": "SampleGrid for a model oxide.",
        "language": "eng",
        "pubTypeList": {"pubType": ["Journal Article"]},
        "journalInfo": {
            "journal": {"title": "Synthetic Surface Notes", "issn": "1234-5679"},
            "dateOfPublication": "2008 Apr",
            "volume": "7",
            "issue": "02",
        },
        "firstPublicationDate": "2008-04-01",
        "pageInfo": "003712",
        "authorList": {
            "author": [
                {"lastName": f"Model{i:02}", "firstName": "Q", "affiliation": "OMIT"}
                for i in range(1, 50)
            ]
        },
        "abstractText": "OMIT",
        "fullTextUrlList": {"fullTextUrl": [{"url": "https://example.invalid/OMIT"}]},
        **overrides,
    }


def page(*items):
    return {"hitCount": len(items), "resultList": {"result": list(items)}}


def lookup(*ids, **kw):
    return doi.lookup_dois(
        {"name": "OMIT"}, {"id": "offline"}, dois=list(ids or (KEY,)), source=SOURCE, online=True, **kw
    )


@pytest.fixture(autouse=True)
def isolate(monkeypatch):
    monkeypatch.setattr(online, "HTTPSConnection", lambda *_a, **_k: pytest.fail("unmocked network"))
    monkeypatch.setattr(_europe_doi, "_next_request", 0.0)
    monkeypatch.setattr(online, "_wait_until", lambda *_: None)


def respond(monkeypatch, data):
    monkeypatch.setattr(doi, "_request_europe_pmc_doi", lambda *_: data)
    refs = lookup()
    return refs, refs.search_info["providers"][0]["status"]


def test_only_approved_get_and_exact_escaped_query(monkeypatch):
    calls = []
    data = page(journal_record())
    data["request"] = {
        "queryString": f'DOI:"{KEY}"',
        "pageSize": 4,
        "resultType": "core",
        "cursorMark": "*",
        "synonym": False,
    }
    wire(monkeypatch, calls, 200, json.dumps(data).encode())
    ids = [KEY.upper(), "https://doi.org/" + KEY]
    view = preview_dois(ids, source=SOURCE)
    assert not calls and view["sources"] == view["upstreams"] == [SOURCE]
    assert view["dois"] == [KEY] and view["terms"] == [] and len(view["queries"]) == 1
    query = view["queries"][0]
    assert query["url"] == query["endpoint"] and query["query"] == "GET " + query["url"]
    target = urlsplit(query["endpoint"])
    assert target.scheme == "https" and target.netloc == "www.ebi.ac.uk"
    assert target.path == "/europepmc/webservices/rest/search" and not target.fragment
    assert parse_qs(target.query) == {
        "query": [f'DOI:"{KEY}"'],
        "format": ["json"],
        "resultType": ["core"],
        "pageSize": ["4"],
    }
    assert "%28oxide%29%2Bx%3Ay%3B1" in target.query
    monkeypatch.setenv("OPENALEX_API_KEY", "OMIT")
    with pytest.raises(ValueError):
        lookup(openalex_api_key="OMIT")
    with pytest.raises(ValueError):
        doi.lookup_dois({}, {}, dois=ids, source=SOURCE)
    assert not calls
    rows = lookup(*ids)
    assert calls == [(target.netloc, "GET", target.path + "?" + target.query)]
    (r,) = rows
    assert r["doi"] == KEY and r["title"] == "SampleGrid for a model oxide."
    assert r["date"] == "2008-04" and r["issue"] == "02"
    assert r["pages"] == "003712" and not r["article_number"]
    assert r["authors"] == [f"Model{i:02}, Q" for i in range(1, 50)]
    assert not r["verified"] and not r.get("metadata_verified") and r["bibliography_exportable"]
    assert r["source_id"] == "MED:82001"
    assert "OMIT" not in repr((r, rows.search_info))
    (opt,) = stored_sources(r)["options"]
    assert opt["usable"] and opt["source"] == SOURCE and opt["mode"] == "doi"
    for k, v in (
        ("source_id", "MED:888/../../"),
        ("metadata_url", "https://example.invalid"),
        ("mode", "keyword"),
    ):
        changed = deepcopy(r)
        changed["source_records"][0][k] = v
        assert not stored_sources(changed)["options"][0]["usable"]


def wire(monkeypatch, calls, code, content):
    class Connection:
        status = code
        sock = None

        def __init__(self, host, timeout):
            assert 0 < timeout <= 8
            self.headers = {"Retry-After": "21", "Location": "https://example.invalid/OMIT"}
            self.host = host
            self.stream = io.BytesIO(content)

        def request(self, method, path, headers):
            assert set(headers) == {"Accept", "User-Agent"} and "OMIT" not in repr(headers)
            calls.append((self.host, method, path))

        def getresponse(self):
            return self

        def read1(self, n):
            assert self.status == 200
            return self.stream.read(n)

        def close(self):
            pass

    monkeypatch.setattr(online, "HTTPSConnection", Connection)


@pytest.mark.parametrize(
    "status,outcome",
    [(302, "error"), (404, "error"), (504, "timeout"), (403, "auth_error"), (429, "rate_limited")],
)
def test_no_redirect_body_retry_or_fallback(monkeypatch, status, outcome):
    calls = []
    wire(monkeypatch, calls, status, b"OMIT")
    stop = status in (403, 429)
    refs = lookup(KEY, "10.5555/other") if stop else lookup()
    assert len(calls) == 1 and not refs and "OMIT" not in repr(refs.search_info)
    assert [r["status"] for r in refs.search_info["providers"]] == (
        [outcome, "skipped"] if stop else [outcome]
    )


def test_duplicate_json_and_overlimit_response(monkeypatch):
    for payload in (b'{"hitCount":1,"hitCount":0,"resultList":{}}', b" " * (online._MAX_RESPONSE + 1)):
        calls = []
        wire(monkeypatch, calls, 200, payload)
        result = lookup()
        assert not result and result.search_info["providers"][0]["status"] == "error"
        assert len(calls) == 1


def test_same_linked_mirror_prefers_med_only_if_public_data_agree(monkeypatch):
    med = journal_record(pmcid="PMC6789")
    pmc = dict(med, source="PMC", id="PMC6789")
    for records in ([pmc, med], [med, pmc], [pmc]):
        rows, status = respond(monkeypatch, page(*records))
        assert status == "ok" and len(rows) == 1
        assert rows[0]["source_id"] == ("MED:82001" if len(records) == 2 else "PMC:PMC6789")
    for alt in (
        dict(pmc, title="Another record"),
        dict(pmc, pmid="5"),
        dict(med),
        dict(med, id="7", pmid="7"),
    ):
        rows, status = respond(monkeypatch, page(med, alt))
        assert not rows and status == "ambiguous"
    unrelated = journal_record(source="PMC", id="PMC6789")
    unrelated.pop("pmid")
    assert respond(monkeypatch, page(journal_record(), unrelated))[1] == "ambiguous"
    assert respond(monkeypatch, page(med, dict(pmc, doi="10.5555/other")))[1] == "mismatch"


@pytest.mark.parametrize(
    "fields",
    [
        {"doi": ""},
        {"doi": "https://doi.org/" + KEY},
        {"doi": KEY + "x"},
        {"id": "123/4"},
        {"source": "other"},
        {"pmid": "11"},
        {"pmcid": "../123"},
        {"pubTypeList": {"pubType": ["Journal Article", "Retraction of Publication"]}},
        {"isRetracted": "Y"},
        {"firstPublicationDate": "2022-02-29"},
        {"title": "OMIT https://example.invalid/token"},
        {"authorList": {"author": [{"lastName": "abc@example.invalid"}]}},
        {"pageInfo": "OMIT /private/folder"},
        {"journalInfo": None},
    ],
)
def test_missing_conflicting_or_unsafe_entry_is_never_a_candidate(monkeypatch, fields):
    rows, outcome = respond(monkeypatch, page(journal_record(**fields)))
    assert not rows and outcome in ("mismatch", "unsupported", "error")
    assert "OMIT" not in repr(rows.search_info)


def test_empty_page_vs_bad_count_mismatched_echo_and_truncated_set(monkeypatch):
    rows, status = respond(monkeypatch, page())
    assert not rows and status == "not_found"
    data = page(journal_record())
    for invalid in (
        {},
        dict(data, hitCount=True),
        dict(data, hitCount=0),
        dict(data, hitCount=2),
        dict(data, request={"queryString": "*"}),
        dict(data, request={"synonym": True}),
        dict(data, request={"resultType": "lite"}),
        dict(data, request={"cursorMark": "later"}),
        dict(data, request={"pageSize": 100}),
        dict(data, resultList={}),
        page(*[journal_record()] * 4),
    ):
        rows, status = respond(monkeypatch, invalid)
        assert not rows and status in ("error", "ambiguous")


def test_partial_authors_and_precision_are_not_guessed(monkeypatch):
    data = journal_record(firstPublicationDate=None, pubYear="1999")
    data["authorList"]["author"].append({})
    rows, status = respond(monkeypatch, page(data))
    assert status == "partial" and rows[0]["date"] == "1999"
    assert len(rows[0]["authors"]) == 49 and not rows[0]["bibliography_exportable"]
    data = journal_record(
        electronicPublicationDate="2008-04-01", pageInfo="125-137", articleNumber="0003"
    )
    rows, status = respond(monkeypatch, page(data))
    assert status == "ok" and rows[0]["date"] == "2008-04-01"
    assert rows[0]["pages"] == "125-137" and rows[0]["article_number"] == "0003"


def test_one_unsafe_doi_blocks_entire_batch():
    for tail in (
        'x" OR *',
        "x?query=y",
        "../x",
        "x#z",
        "x%2Fy",
        "https://example.invalid",
        "x/10.5555/other",
        "x&format=json",
    ):
        with pytest.raises(ValueError):
            lookup(KEY, "10.5555/" + tail)


def test_precision_needs_date_evidence_and_unsafe_fields_cannot_be_truncated_into_view(monkeypatch):
    record = journal_record()
    record["journalInfo"]["dateOfPublication"] = "2008"
    rows, status = respond(monkeypatch, page(record))
    assert status == "ok" and rows[0]["date"] == "2008"
    record["journalInfo"]["dateOfPublication"] = "2008 Apr 01"
    rows, status = respond(monkeypatch, page(record))
    assert status == "ok" and rows[0]["date"] == "2008-04-01"
    for title in ("X" * 4097, "Retraction of a sample citation"):
        assert not respond(monkeypatch, page(journal_record(title=title)))[0]


def test_nonfinite_json_outside_projected_fields_rejected(monkeypatch):
    calls = []
    wire(monkeypatch, calls, 200, b'{"hitCount":0,"resultList":{},"count":NaN}')
    assert lookup().search_info["providers"][0]["status"] == "error"


def test_comparison_requires_one_traceable_exact_lookup_for_the_second_source(monkeypatch):
    from molweave import curation

    (row,) = respond(monkeypatch, page(journal_record()))[0]
    assert curation.compare(row, options={SOURCE: row})["options"][1]["identity"] == "MED:82001"
    for options in (
        {"openalex": row},
        {SOURCE: row, "openalex": None},
        {SOURCE: dict(row, source_id="PMC:PMC1")},
        {SOURCE: dict(row, source_records=[])},
    ):
        with pytest.raises(ValueError):
            curation.compare(row, options=options)
    for k, v in (
        ("metadata_url", "https://example.invalid"),
        ("mode", "keyword"),
        ("doi", "10.5555/new"),
        ("source_id", "MED:2"),
        ("upstream", "openalex"),
    ):
        wrong = deepcopy(row)
        wrong["source_records"][0][k] = v
        with pytest.raises(ValueError):
            curation.compare(row, options={SOURCE: wrong})
