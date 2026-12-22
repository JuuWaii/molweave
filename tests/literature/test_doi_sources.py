"""Synthetic records for single-source consent, comparison and evidence isolation."""

import json
from copy import deepcopy
from datetime import date

import pytest

from molweave.literature import (
    apply_rankings,
    doi,
    export_bibliography,
    export_candidates,
    export_endnote,
    filter_references,
    lookup_dois,
    merge_references,
    normalize_references,
    online,
    preview_dois,
    review_reference,
)

DAY = date(2026, 12, 22)
PLAN = {"id": "example"}
IDENTIFIER = "10.5555/abc(123)"
PROJECT = {"name": "private-project", "systems": [{"text": "private-geometry"}]}


def alex(identifier, **overrides):
    return {
        "id": "https://openalex.org/W123",
        "doi": "https://doi.org/" + identifier,
        "ids": {"doi": identifier},
        "type": "article",
        "title": "测试题录",
        "publication_date": "2026-01-05",
        "publication_year": 2026,
        "language": "zh",
        "primary_location": {
            "source": {
                "display_name": "Nature Communications",
                "type": "journal",
                "issn": ["2041-1723"],
            },
            "landing_page_url": "https://private-landing.invalid",
        },
        "authorships": [
            {
                "raw_author_name": "甲 测试",
                "author": {"display_name": "private-alternate"},
                "raw_affiliation_strings": ["private-contact"],
            },
            {"raw_author_name": "测试 乙"},
        ],
        "biblio": {"volume": "7", "issue": "3", "first_page": "20", "last_page": "21"},
        "abstract_inverted_index": {"private-abstract": [0]},
        **overrides,
    }


def run(dois=None):
    return lookup_dois(
        PROJECT, PLAN, source="openalex", dois=dois or [IDENTIFIER], online=True, as_of=DAY
    )


def original(**overrides):
    item = {
        "doi": IDENTIFIER,
        "title": "待校补的题录",
        "journal": "Nature Communications",
        "issns": ["2041-1723"],
        "date": "2026-01",
        "authors": [],
        "metadata_incomplete": True,
        "volume": "6",
        "pages": "20",
        **overrides,
    }
    return normalize_references([item], PLAN, source="import", as_of=DAY)[0]


@pytest.mark.parametrize(
    "source",
    [None, True, "", "OpenAlex", "openalex ", ["openalex"], "https://api.openalex.org", "cn_crossref"],
)
def test_reject_unrecognized_sources_before_any_lookup(monkeypatch, source):
    monkeypatch.setattr(online, "_read_json", lambda *_: pytest.fail("unexpected network"))
    with pytest.raises(ValueError):
        preview_dois([IDENTIFIER], source=source)
    with pytest.raises(ValueError):
        lookup_dois(PROJECT, PLAN, dois=[IDENTIFIER], source=source, online=True)


@pytest.mark.parametrize(
    "status,expected",
    [(200, "ok"), (302, "error"), (404, "not_found"), (429, "rate_limited"), (500, "error")],
)
def test_only_previewed_openalex_address_is_requested(monkeypatch, status, expected):
    calls = []

    class Response:
        sock = None

        def __init__(self, host, timeout):
            assert host == "api.openalex.org" and 0 < timeout <= 8
            self.status = status
            self.data = json.dumps(alex(IDENTIFIER)).encode()

        def request(self, method, path, headers):
            assert method == "GET" and set(headers) == {"Accept", "User-Agent"}
            calls.append("https://api.openalex.org" + path)

        def getresponse(self):
            return self

        def read1(self, size):
            piece, self.data = self.data[:size], self.data[size:]
            return piece

        def close(self):
            pass

    monkeypatch.setattr(online, "HTTPSConnection", Response)
    ids = ["https://doi.org/10.5555/ABC%28123%29", IDENTIFIER]
    assert preview_dois(ids) == preview_dois(ids, source="crossref")
    view = preview_dois(ids, source="openalex")
    assert view["dois"] == [IDENTIFIER] and view["sources"] == view["upstreams"] == ["openalex"]
    assert view["queries"][0]["url"] == "https://api.openalex.org/works/doi:10.5555/abc%28123%29"
    for consent in (None, False, 1, "yes"):
        with pytest.raises(ValueError):
            lookup_dois(PROJECT, PLAN, source="openalex", dois=ids, online=consent)
    for bad in ("10.5555/Users/a/private.xyz", "10.5555/test?key=123", "https://evil.invalid/"):
        with pytest.raises(ValueError):
            run([*ids, bad])
    assert not calls
    rows = run(ids)
    assert calls == [q["endpoint"] for q in view["queries"]]
    (provider,) = rows.search_info["providers"]
    assert provider["source"] == provider["upstream"] == "openalex"
    assert provider["doi"] == IDENTIFIER and provider["status"] == expected
    assert "private-" not in str([rows, rows.search_info, rows.warnings])
    if expected == "ok":
        (ref,) = rows
        assert ref["authors"] == ["甲 测试", "测试 乙"]
        assert "署名" in ref["author_note"] and ref["author_note"] in provider["message"]
        assert ref["source_records"][0]["metadata_url"] == calls[0]
        assert ref["bibliography_exportable"] and ref["candidate_exportable"] and not ref["verified"]
        assert ref["scie"] and not any(ref["eligible"].values())
    else:
        assert not rows


def test_openalex_per_doi_failures_do_not_use_crossref(monkeypatch):
    ids = [f"10.5555/test{i}" for i in range(8)]
    called = []

    def request(identifier, deadline):
        called.append(identifier)
        index = ids.index(identifier)
        if index == 0:
            return alex(identifier, publication_date="2026-01-01")
        if index == 1:
            return alex(identifier, ids={"doi": "10.5555/mismatch"})
        if index == 2:
            return alex(identifier, doi=None)
        if index == 3:
            return alex(identifier, is_retracted=True)
        if index == 4:
            raise TimeoutError("private-error")
        if index == 5:
            return alex(identifier, authorships=[])
        raise online._RateLimited

    monkeypatch.setattr(doi, "_request_openalex_doi", request)
    monkeypatch.setattr(doi, "_request_doi", lambda *_: pytest.fail("silent fallback"))
    rows = run(ids)
    assert called == ids[:-1]
    assert [r["status"] for r in rows.search_info["providers"]] == [
        "ok",
        "mismatch",
        "mismatch",
        "unsupported",
        "timeout",
        "partial",
        "rate_limited",
        "skipped",
    ]
    assert len(rows) == 2 and rows[0]["date"] == "2026" and not rows[0]["in_window"]
    assert rows[1]["metadata_incomplete"] and not rows[1]["bibliography_exportable"]
    assert "private-" not in str(rows.search_info)


@pytest.mark.parametrize(
    "fields",
    [
        {"type": "withdrawal"},
        {"type": "preprint"},
        {"type": "dataset"},
        {"title": "撤稿声明"},
        {"title": "Correction: this is a notice"},
        {"primary_location": {"source": {"is_suspected_hijacked": True}}},
        {"publication_year": 2023},
        {"publication_date": "2026-02-29"},
        {"publication_date": "", "publication_year": None},
    ],
)
def test_reject_openalex_notices_and_date_conflicts(monkeypatch, fields):
    monkeypatch.setattr(doi, "_request_openalex_doi", lambda identifier, _: alex(identifier, **fields))
    assert not run()


def test_unsafe_or_incomplete_byline_does_not_silently_shorten_citation(monkeypatch):
    authors = [
        {"author": {"display_name": "作者甲"}},
        {"raw_author_name": "private-contact@example.invalid", "author": {"display_name": "作者乙"}},
        {"raw_author_name": "https://private-profile.invalid"},
    ]
    monkeypatch.setattr(
        doi, "_request_openalex_doi", lambda identifier, _: alex(identifier, authorships=authors)
    )
    rows = run()
    (ref,) = rows
    assert ref["authors"] == ["作者甲"] and not ref["bibliography_exportable"]
    assert "private-" not in str(rows) and rows.search_info["providers"][0]["status"] == "partial"


def test_truncated_byline_cannot_be_exported_even_if_some_authors_remain(monkeypatch):
    monkeypatch.setattr(
        doi, "_request_openalex_doi", lambda identifier, _: alex(identifier, is_authors_truncated=True)
    )
    rows = run()
    assert rows[0]["authors"] and not rows[0]["bibliography_exportable"]
    assert rows[0]["metadata_incomplete"] and rows.search_info["providers"][0]["status"] == "partial"


def test_repeated_import_preserves_tags_and_reports_new_values():
    first = original(keywords=["首个关键词"], classifications=["A"])
    other = original(keywords=["另一关键词"], classifications=["B"], language="zh")
    (merged,) = merge_references([first, other])
    assert (
        merged["keywords"] == first["keywords"]
        and merged["classifications"] == first["classifications"]
    )
    assert merged["language"] == first["language"]
    assert set(merged["metadata_differences"]) == {"keywords", "classifications", "language"}


def test_changed_doi_byline_revokes_review_without_transferring_approval(monkeypatch):
    monkeypatch.setattr(doi, "_request_openalex_doi", lambda identifier, _: alex(identifier))
    initial = run()[0]
    checked = review_reference(
        initial,
        PLAN,
        {
            "reference_id": initial["id"],
            "plan_id": PLAN["id"],
            "doi": IDENTIFIER,
            "confirmed": True,
            "source_url": initial["url"],
            "locator": "Figure 3",
            "method": "Test method",
            "basis": "Test basis",
            "relevance": "模拟用户核实的方案说明",
        },
        as_of=DAY,
    )
    assert checked["verified"]
    monkeypatch.setattr(
        doi,
        "_request_openalex_doi",
        lambda identifier, _: alex(identifier, authorships=[{"raw_author_name": "另一作者"}]),
    )
    (changed,) = apply_rankings(merge_references([checked, run()[0]]), {}, as_of=DAY)
    assert not changed.get("user_review") and not changed["verified"] and not changed["method_verified"]
    assert changed["authors"] == initial["authors"]
    assert changed["relevance"] == initial["relevance"] and "用户核实" not in changed["evidence"]
    assert changed["metadata_differences"] == ["authors"]


@pytest.mark.parametrize("reverse", [False, True])
def test_same_doi_never_overwrites_core_fields_and_preserves_independent_sources(monkeypatch, reverse):
    monkeypatch.setattr(doi, "_request_openalex_doi", lambda identifier, _: alex(identifier))
    first, second = original(), run()[0]
    if reverse:
        first, second = second, first
    prior = deepcopy([first, second])
    (merged,) = apply_rankings(merge_references([first, second, second]), {}, as_of=DAY)
    assert not merged["verified"] and not merged["metadata_verified"]
    assert merged["bibliography_exportable"] is reverse
    assert not any(merged["eligible"].values())
    assert len(merged["source_records"]) == 2
    assert set(merged["metadata_differences"]) == {
        "authors",
        "title",
        "language",
        "date",
        "volume",
        "issue",
        "pages",
    }
    assert "有差异" in merged["evidence"]
    for field in merged["metadata_differences"]:
        assert merged.get(field, "") == first.get(field, "")
        assert merged["source_records"][0][field] == first.get(field, "")
        assert merged["source_records"][1][field] == second.get(field, "")
    merged["source_records"][0]["authors"].append("变更")
    merged["source_records"][1]["authors"].append("变更")
    assert [first, second] == prior


def test_same_source_changed_byline_is_a_new_snapshot_and_v03_fields_stay_absent(monkeypatch):
    monkeypatch.setattr(doi, "_request_openalex_doi", lambda identifier, _: alex(identifier))
    ref = run()[0]
    monkeypatch.setattr(
        doi,
        "_request_openalex_doi",
        lambda identifier, _: alex(identifier, authorships=[{"raw_author_name": "乙 测试"}]),
    )
    new = run()[0]
    (merged,) = merge_references([ref, new, new])
    assert merged["authors"] == ref["authors"] and merged["metadata_differences"] == ["authors"]
    assert (
        len(merged["source_records"]) == 2 and merged["source_records"][1]["authors"] == new["authors"]
    )
    legacy = deepcopy(ref)
    for key in ("authors", "volume", "title", "issue", "language", "keywords"):
        legacy["source_records"][0].pop(key)
    (revisited,) = apply_rankings(merge_references([legacy, new]), {}, as_of=DAY)
    assert "authors" not in revisited["source_records"][0]
    assert "authors" not in revisited["metadata_differences"]


@pytest.mark.parametrize(
    "kind,label", [("manual", "人工新建"), ("corrected", "人工校补"), ("reused", "跨项目复用")]
)
def test_curated_copy_is_ordinary_only_and_audit_is_local(monkeypatch, kind, label, tmp_path):
    monkeypatch.setattr(doi, "_request_openalex_doi", lambda identifier, _: alex(identifier))
    ref = run()[0]
    copy = {
        **ref,
        "id": "bib-" + "a" * 20,
        "sources": ["openalex", "reuse" if kind == "reused" else "manual"],
        "curation": {"kind": kind, "basis": "private-basis", "original": {"title": "private-source"}},
        "search_terms": ["private-search"],
        "evidence": "private-evidence",
    }
    if kind == "corrected":
        copy["curation"]["options"] = [
            {"source": "crossref", "record": {"title": "private-alternative"}},
            {"source": "openalex", "record": None},
        ]
    for action in (
        lambda: apply_rankings([copy], {}),
        lambda: merge_references([copy, ref]),
        lambda: review_reference(copy, PLAN, {"confirmed": True}),
    ):
        with pytest.raises(ValueError, match="普通书目"):
            action()
    assert not export_candidates([copy], tmp_path)["files"]
    stale = {
        **copy,
        "verified": True,
        "metadata_verified": True,
        "method_verified": True,
        "eligible": {"jcr": True, "cas": True},
    }
    assert not filter_references([stale], strict=True, as_of=DAY)
    assert not export_endnote([stale], tmp_path)["files"]
    assert len(export_bibliography([copy], tmp_path)["files"]) == 2
    for suffix, tag in [("ris", "AU  - "), ("enw", "%A ")]:
        text = (tmp_path / f"bibliography.{suffix}").read_text(encoding="utf-8")
        assert label in text and "未核实" in text and "private-" not in text
        if kind == "corrected":
            assert "比对来源 Crossref" in text and "OpenAlex" not in text
        assert text.index(tag + "甲 测试") < text.index(tag + "测试 乙")
