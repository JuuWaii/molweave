"""Synthetic Crossref envelopes. These tests make no network calls."""

import json
from datetime import date
from urllib.parse import urlsplit

import pytest

from molweave.literature import (
    apply_rankings,
    doi,
    export_bibliography,
    export_endnote,
    lookup_dois,
    merge_references,
    online,
    preview_dois,
    search_literature,
)

DAY = date(2026, 12, 22)
PROJECT = {"name": "private-study", "systems": [{"name": "private-sample", "text": "raw-structure"}]}
PLAN = {"id": "xtb-gfn2", "method": "GFN2-xTB", "keywords": ["ion solvation"]}


def work(identifier, **fields):
    return {
        "status": "ok",
        "message-type": "work",
        "message": {
            "DOI": identifier,
            "type": "journal-article",
            "title": ["<i>Test</i> chemistry"],
            "container-title": ["Nature Communications"],
            "ISSN": ["2041-1723"],
            "author": [
                {"family": "Test", "given": "Author", "affiliation": [{"name": "private-affiliation"}]}
            ],
            "published-print": {"date-parts": [[2027, 1, 3]]},
            "published-online": {"date-parts": [[2026, 1, 4]]},
            "volume": "7",
            "article-number": "301",
            "abstract": "private-abstract",
            "URL": "https://example.invalid/untrusted",
            **fields,
        },
    }


def execute(dois):
    return lookup_dois(PROJECT, PLAN, dois=dois, online=True, as_of=DAY)


def statuses(rows):
    return [r["status"] for r in rows.search_info["providers"]]


def test_normalize_in_order_without_network_or_hidden_values(monkeypatch):
    monkeypatch.setattr(online, "HTTPSConnection", lambda *_a, **_k: pytest.fail("unexpected network"))
    values = [
        "doi:10.5555/Foo",
        "https://DOI.org/10.5555/foo",
        "http://dx.doi.org/10.5555/a%28b%29",
        " 10.5555/abc/105/0001 ",
        "https://doi.org/10.5555%2Ffoo",
    ]
    preview = preview_dois(values)
    assert preview["dois"] == ["10.5555/foo", "10.5555/a(b)", "10.5555/abc/105/0001"]
    assert preview == preview_dois(preview["dois"])
    assert preview["terms"] == [] and preview["sources"] == ["crossref"]
    assert len(preview["queries"]) == 3 and "dx.doi.org" not in str(preview)
    assert all(q["query"] == "GET " + q["endpoint"] for q in preview["queries"])
    assert preview["queries"][1]["url"] == "https://api.crossref.org/works/10.5555/a%28b%29"
    for consent in (None, False, 1, "true"):
        with pytest.raises(ValueError):
            lookup_dois(PROJECT, PLAN, dois=values, online=consent)


@pytest.mark.parametrize(
    "bad",
    [
        "",
        None,
        12,
        {},
        "10.12/notdoi",
        "10.5555/no spaces",
        "10.5555/abc#fragment",
        "10.5555/a?q=1",
        "https://example.invalid/10.5555/b",
        "https://doi.org.example.invalid/10.5555/b",
        "https://doi.org:443/10.5555/b",
        "https://user:pass@doi.org/10.5555/x",
        "doi:https://doi.org/10.5555/x",
        "10.5555/id@host.example",
        "10.5555/api_key-private",
        "10.5555/Users/person/structure.xyz",
        "10.5555/../text",
        "10.5555/a//b",
        "10.5555/a/./b",
        "10.5555/ftp:foo",
        "10.5555/path/back\\slash",
        "10.5555/ab\r\ncc",
        "10.5555/abc\u200d",
        "https://doi.org/10.5555/%2e%2e%2Fpath",
        "10.5555/home/person/docs",
        "10.5555/a;10.5555/b",
        "10.5555/secret.pdf",
        "10.5555/" + "a" * 231,
    ],
)
def test_bad_identifier_blocks_every_request_and_is_not_echoed(monkeypatch, bad):
    monkeypatch.setattr(doi, "_request_doi", lambda *_: pytest.fail("unexpected network"))
    with pytest.raises(ValueError, match="第 2 项") as err:
        execute(["10.5555/valid", bad])
    assert "person" not in str(err.value) and "example.invalid" not in str(err.value)


@pytest.mark.parametrize("batch", [None, "10.5555/a", [], ["10.5555/a"] * 9])
def test_limits_checked_before_deduplication(batch):
    with pytest.raises(ValueError):
        preview_dois(batch)


def test_eight_independent_outcomes_no_redirect_or_fallback(monkeypatch, tmp_path):
    ids = [f"10.5555/id{x}" for x in range(8)]
    observed = []

    def respond(value, deadline):
        observed.append(value)
        case = ids.index(value)
        if case == 0:
            return work(value, **{"published-online": {"date-parts": [[1998, 2]]}})
        if case == 1:
            return work("10.5555/different")
        if case == 2:
            raise online._NotFound
        if case == 3:
            return work(value, **{"update-to": [{}]})
        if case == 4:
            raise TimeoutError("private-response")
        if case == 5:
            raise OSError("private-response")
        if case == 6:
            return work(value, author=[])
        return work(value)

    monkeypatch.setattr(doi, "_request_doi", respond)
    refs = execute(ids)
    assert statuses(refs) == [
        "ok",
        "mismatch",
        "not_found",
        "unsupported",
        "timeout",
        "error",
        "partial",
        "ok",
    ]
    assert observed == ids and refs.search_info["returned"] == len(refs) == 3
    assert [r["doi"] for r in refs] == [ids[0], ids[6], ids[7]]
    assert refs[0]["date"] == "1998-02" and not refs[0]["in_window"]
    assert not refs[1]["bibliography_exportable"] and refs[2]["date"] == "2026-01-04"
    assert all(not r["verified"] and not r["method_verified"] for r in refs)
    assert all(r["sources"] == ["crossref"] and r["source_records"][0]["mode"] == "doi" for r in refs)
    assert all(r["upstreams"] == ["crossref"] for r in refs)
    report = json.dumps([refs, refs.search_info, refs.warnings])
    assert (
        "private-" not in report and "example.invalid" not in report and "raw-structure" not in report
    )
    assert not export_endnote(refs, tmp_path)["files"]
    assert export_bibliography(refs, tmp_path)["files"]
    for ext in ("ris", "enw"):
        content = (tmp_path / f"bibliography.{ext}").read_text(encoding="utf-8")
        assert "1998" in content and ids[0] in content and ids[6] not in content and ids[7] in content
        assert "DOI 精确补录" in content


def test_429_does_not_retry_or_send_remaining_dois(monkeypatch):
    calls = []

    def request(identifier, deadline):
        calls.append(identifier)
        if len(calls) == 1:
            return work(identifier)
        raise online._RateLimited

    monkeypatch.setattr(doi, "_request_doi", request)
    refs = execute(["10.5555/a", "10.5555/b", "10.5555/c"])
    assert calls == ["10.5555/a", "10.5555/b"]
    assert statuses(refs) == ["ok", "rate_limited", "skipped"] and len(refs) == 1


def test_budget_does_not_start_late_requests(monkeypatch):
    clock = [0.0]

    def request(identifier, deadline):
        assert deadline == 45
        clock[0] = 45
        raise TimeoutError

    monkeypatch.setattr(doi, "monotonic", lambda: clock[0])
    monkeypatch.setattr(doi, "_request_doi", request)
    assert statuses(execute(["10.5555/a", "10.5555/b"])) == ["timeout", "skipped"]


@pytest.mark.parametrize(
    ("code", "expected"), [(302, "error"), (429, "rate_limited"), (404, "not_found"), (200, "ok")]
)
def test_transport_sends_only_approved_host_path_and_no_personal_data(monkeypatch, code, expected):
    seen = []
    identifier = "10.5555/abc(123)"

    class Connection:
        sock = None
        status = code
        response = json.dumps(work(identifier)).encode()

        def __init__(self, host, timeout):
            assert host == "api.crossref.org" and 0 < timeout <= 8

        def request(self, method, path, headers):
            assert method == "GET" and not urlsplit(path).query
            assert set(headers) == {"Accept", "User-Agent"}
            seen.append(path)

        def getresponse(self):
            return self

        def read1(self, _size):
            value, self.response = self.response, b""
            return value

        def close(self):
            pass

    monkeypatch.setattr(online, "_next_crossref", 0)
    monkeypatch.setattr(online, "HTTPSConnection", Connection)
    refs = execute([identifier])
    assert statuses(refs) == [expected]
    assert seen == [urlsplit(preview_dois([identifier])["queries"][0]["endpoint"]).path]


def test_same_doi_does_not_certify_new_record_or_replace_builtin(monkeypatch):
    old = next(r for r in search_literature({}, PLAN, as_of=DAY) if r["verified"])
    monkeypatch.setattr(doi, "_request_doi", lambda identifier, _: work(identifier))
    fresh = execute([old["doi"]])[0]
    assert not fresh["verified"] and not fresh.get("pmcid")
    for rows in ([old, fresh], [fresh, old]):
        merged = apply_rankings(merge_references(rows), {}, as_of=DAY)
        assert len(merged) == 1 and merged[0]["verified"]
        assert merged[0]["title"] == old["title"] and merged[0]["relevance"] == old["relevance"]
        assert set(merged[0]["sources"]) == {"builtin", "crossref"}


@pytest.mark.parametrize(
    ("category", "expected"),
    [
        ("proceedings-article", "conference"),
        ("book", "book"),
        ("dissertation", "thesis"),
        ("book-chapter", "other"),
        ("other", "other"),
    ],
)
def test_non_journal_metadata_is_general_only(monkeypatch, category, expected):
    monkeypatch.setattr(doi, "_request_doi", lambda identifier, _: work(identifier, type=category))
    ref = execute(["10.5555/work"])[0]
    assert ref["document_type"] == expected and ref["bibliography_exportable"]
    assert not ref["scie"] and not ref["verified"]
    assert ref["rankings"] == {"jcr": [], "cas": []} and not any(ref["eligible"].values())


def test_crossref_other_is_literal_exact_only_and_preserves_prior_records(monkeypatch):
    identifier = "10.5555/generic"
    generic = work(identifier, type="other")
    assert online._parse(generic["message"]) is None
    monkeypatch.setattr(online, "_request", lambda _: [generic["message"]])
    assert not online.crossref(["ion_solvation"], "", "2025-01-01", "2026-12-01", [])
    monkeypatch.setattr(doi, "_request_doi", lambda *_: generic)
    refs = execute([identifier, identifier.upper()])
    assert statuses(refs) == ["ok"] and "其他" in refs.search_info["providers"][0]["message"]
    assert refs[0]["candidate_exportable"] and not refs[0]["method_verified"]
    assert refs[0]["domestic"] is None
    for typ in ("journal-article", "book-chapter"):
        monkeypatch.setattr(doi, "_request_doi", lambda *_, typ=typ: work(identifier, type=typ))
        previous = json.loads(json.dumps(execute([identifier])))
        merged = apply_rankings(merge_references([*previous, *refs]), {}, as_of=DAY)
        assert len(merged) == 1 and merged[0]["id"] == previous[0]["id"]
        assert merged[0]["document_type"] == previous[0]["document_type"]
        assert not merged[0]["verified"] and not merged[0]["method_verified"]


@pytest.mark.parametrize(
    "changes",
    [
        {"type": "unknown"},
        {"type": "Other"},
        {"type": None},
        {"update-to": [{"type": "correction"}]},
        {"is-retracted": True},
        {"subtype": "withdrawal"},
        {"title": ["Correction: test"]},
        {"title": ["  "]},
        {"container-title": [], "publisher": "Not a container"},
        {"issued": {}},
        {"issued": {"date-parts": [[2025, 2, 29]]}},
        {"DOI": "10.5555/unrelated"},
    ],
)
def test_crossref_other_keeps_exact_lookup_guards(monkeypatch, changes):
    result = work("10.5555/generic", type="other")
    item = result["message"]
    del item["published-print"], item["published-online"]
    item.update({"issued": {"date-parts": [[2025, 2, 1]]}}, **changes)
    monkeypatch.setattr(doi, "_request_doi", lambda *_: result)
    rows = execute(["10.5555/generic"])
    assert not rows and statuses(rows)[0] in {"unsupported", "mismatch", "error"}


def test_incomplete_crossref_other_stays_pending(monkeypatch, tmp_path):
    result = work("10.5555/generic", type="other", author=[{"family": "private@example.invalid"}])
    monkeypatch.setattr(doi, "_request_doi", lambda *_: result)
    rows = execute(["10.5555/generic"])
    assert statuses(rows) == ["partial"] and "private@" not in str(rows)
    assert not rows[0]["candidate_exportable"] and not export_bibliography(rows, tmp_path)["files"]


@pytest.mark.parametrize(
    ("journal", "issn", "year", "domestic"),
    [
        ("中国科学：化学", "1674-7224", 2009, None),
        ("中国科学：化学", "1674-7224", 2010, True),
        ("中国科学B辑：化学", "1006-9240", 2009, True),
        ("中国科学B辑：化学", "1006-9240", 2010, None),
    ],
)
def test_exact_doi_does_not_relabel_the_previous_edition(monkeypatch, journal, issn, year, domestic):
    fields = {
        "container-title": [journal],
        "ISSN": [issn],
        "published-online": {"date-parts": [[year]]},
    }
    monkeypatch.setattr(doi, "_request_doi", lambda identifier, _: work(identifier, **fields))
    ref = execute(["10.5555/work"])[0]
    assert ref["domestic"] is domestic
    assert ref["date"] == str(year) and not ref["verified"]


@pytest.mark.parametrize(
    "item",
    [
        {"title": ["Retraction: test"]},
        {"title": ["撤稿声明"]},
        {"type": "posted-content"},
        {"is-retracted": True},
        {"subtype": "withdrawal"},
    ],
)
def test_crossref_notices_and_nonpublication_records_are_not_promoted(monkeypatch, item):
    monkeypatch.setattr(doi, "_request_doi", lambda identifier, _: work(identifier, **item))
    rows = execute(["10.5555/work"])
    assert not rows and statuses(rows) == ["unsupported"]


def test_address_and_email_fields_dropped_from_incomplete_byline(monkeypatch):
    authors = [
        {"family": "测试", "given": "甲"},
        {"name": "private-postal-address"},
        {"family": "contact@example.invalid"},
    ]
    monkeypatch.setattr(doi, "_request_doi", lambda identifier, _: work(identifier, author=authors))
    rows = execute(["10.5555/work"])
    assert statuses(rows) == ["partial"] and rows[0]["authors"] == ["测试甲"]
    assert not rows[0]["bibliography_exportable"]
    assert "private-postal-address" not in str(rows) and "contact@" not in str(rows)
