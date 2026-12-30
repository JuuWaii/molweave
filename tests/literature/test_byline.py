"""Synthetic deposits only. An omission position is not an author identity."""

from copy import deepcopy
from datetime import date

import pytest

from molweave import literature
from molweave.cnjournals import _online as domestic
from molweave.literature import byline, doi, online, records

DAY = date(2026, 11, 26)
DOI = "10.5555/mw-byline-test"
PLAN = {"id": "xtb-gfn2", "method": "GFN2-xTB"}
SECRET = "OMITTED-CANARY"
FIRST = {"family": "合成甲", "affiliation": [{"name": SECRET}]}
SECOND = {"family": "Test-B", "given": "Ü."}
SKIP = {"name": SECRET, "sequence": "additional"}
AUTHORS = ["合成甲", "Test-B, Ü."]


def deposit(**fields):
    # An existing catalogue title and ISSN exercise the domestic title gate.
    return {
        "DOI": DOI,
        "type": "journal-article",
        "title": ["Synthetic silicon surface fixture"],
        "container-title": ["Acta Physica Sinica"],
        "ISSN": ["1000-3290"],
        "published": {"date-parts": [[2025, 6, 1]]},
        "author": [FIRST, SKIP, SECOND],
        "page": "007123",
        **fields,
    }


def test_same_review_in_domestic_global_and_doi_lookup(monkeypatch):
    item = deposit()
    monkeypatch.setattr(domestic, "_request_crossref", lambda _: [item])
    monkeypatch.setattr(online, "_request", lambda _: [item])
    monkeypatch.setattr(doi, "_request_doi", lambda *_: {"status": "ok", "message": item})
    found = literature.search_literature(
        {},
        PLAN,
        online=True,
        terms=["silicon"],
        sources=["cn_crossref", "crossref"],
        date_from="2025-01-01",
        date_to="2025-12-31",
        as_of=DAY,
    )
    direct = literature.lookup_dois({}, PLAN, online=True, dois=[DOI], as_of=DAY)
    assert direct.search_info["providers"][0]["status"] == "partial"
    assert "byline_review" not in str(found.search_info) + str(direct.search_info)
    (ref,) = [r for r in found if r["doi"] == DOI]
    assert ref["sources"] == ["cn_crossref", "crossref"]
    assert direct[0]["source_records"][0]["mode"] == "doi"
    hint = {
        "total": 3,
        "kept": 2,
        "status": "partial",
        "issues": [{"position": 2, "reason": "name_only"}],
    }
    for row in [ref, direct[0]]:
        assert row["byline_review"] == hint and row["authors"] == AUTHORS
        assert row["metadata_incomplete"] and not row["bibliography_exportable"]
        assert not row["method_verified"] and not row["candidate_exportable"]
        assert SECRET not in str(row)
        for source in row["source_records"]:
            assert (
                source["byline_review"] == hint and source["byline_review"] is not row["byline_review"]
            )
            assert source["authors"] == AUTHORS
            legacy = source.copy()
            legacy.pop("byline_review")
            assert records.source_fingerprint(source) == records.source_fingerprint(legacy)
        clean = deepcopy(row)
        byline.check_reference(clean)
        assert clean == row


def test_notices_are_per_source_and_do_not_promote_or_demote_the_winning_record(monkeypatch):
    def fetch(authors):
        monkeypatch.setattr(
            doi, "_request_doi", lambda *_: {"status": "ok", "message": deposit(author=authors)}
        )
        return literature.lookup_dois({}, PLAN, online=True, dois=[DOI], as_of=DAY)[0]

    # Avoid network waits in a replay of successive deposits.
    monkeypatch.setattr(online, "_wait_until", lambda *_: None)
    complete = fetch([FIRST, SECOND])
    middle = fetch([FIRST, SKIP, SECOND])
    end = fetch([FIRST, SECOND, SKIP])
    assert complete["bibliography_exportable"] and "byline_review" not in complete
    for current in [complete, middle]:
        (row,) = literature.merge_references([current, complete, middle, end, end])
        assert row.get("byline_review") == current.get("byline_review")
        assert row["bibliography_exportable"] == current["bibliography_exportable"]
        assert sorted(
            s["byline_review"]["issues"][0]["position"]
            for s in row["source_records"]
            if "byline_review" in s
        ) == [2, 3]
        assert len(row["source_records"]) == 3
    # The public import normalizer never accepts a self-asserted diagnostic.
    for source in ("import", "openalex", "cn_crossref"):
        assert "byline_review" not in records.normalize_paper(middle, source)
    assert "byline_review" not in records.source_snapshot(dict(middle, sources=["openalex"]))


def test_ordered_reasons_are_closed_and_raw_text_is_discarded():
    drops = [
        (SKIP, "name_only"),
        (None, "empty"),
        ({}, "empty"),
        ({"family": "  "}, "empty"),
        ({"given": SECRET}, "missing_family"),
        ({"family": "X" * 201}, "too_long"),
        ({"given": "Y" * 4097}, "too_long"),
        ({"family": 12}, "invalid"),
        ({"family": "甲", "given": [SECRET]}, "invalid"),
        ({"name": 42}, "invalid"),
        ({"family": SECRET + "@test.invalid"}, "unsafe"),
        ({"family": SECRET + "\u202e"}, "unsafe"),
        ({"family": "&lt;b&gt;" + SECRET}, "unsafe"),
        ({"family": SECRET + "\nAU  - x"}, "unsafe"),
        ({"family": SECRET, "given": "https://example.invalid"}, "unsafe"),
        (SECRET, "invalid"),
    ]
    rows = [{"family": "示例", "given": "甲"}, *(x for x, _ in drops), SECOND]
    partial = online._parse(deposit(author=rows))
    assert partial["authors"] == ["示例甲", AUTHORS[1]]
    assert partial["byline_review"]["issues"] == [
        {"position": at, "reason": why} for at, (_, why) in enumerate(drops, 2)
    ]
    assert SECRET not in str(partial)
    assert partial["metadata_incomplete"]
    # Non-byline truncation is a different reason to withhold a citation.
    other = online._parse(deposit(author=[FIRST], title=["T" * 601]))
    assert other["metadata_incomplete"] and "byline_review" not in other


def test_absent_empty_malformed_and_capped_deposits_are_distinct():
    base = deposit()
    del base["author"]
    for raw, status in (
        (base, "missing"),
        (deposit(author=None), "missing"),
        (deposit(author=[]), "missing"),
        (deposit(author=SKIP), "invalid"),
        (deposit(author=SECRET), "invalid"),
    ):
        out = online._parse(raw)
        assert out["metadata_incomplete"] and out["authors"] == []
        assert out["byline_review"] == {"status": status, "total": 0, "kept": 0, "issues": []}
        assert SECRET not in str(out)
    assert byline.crossref_byline([FIRST] * 100) == {"authors": [AUTHORS[0]] * 100}
    for total in (101, 10_000):
        rows = [FIRST] * 99 + [SKIP] + [SECOND] * (total - 100)
        result = byline.crossref_byline(rows)
        assert result["authors"] == [AUTHORS[0]] * 99
        assert result["byline_review"] == {
            "status": "partial",
            "total": total,
            "kept": 99,
            "issues": [{"position": 100, "reason": "name_only"}],
        }
        assert byline.valid_review(result["byline_review"], result["authors"])
    assert byline.crossref_byline([FIRST] * 101)["byline_review"]["issues"] == []
    with pytest.raises(ValueError, match="上限"):
        byline.crossref_byline([SKIP] * 10_001)


def test_forged_counts_indexes_and_payloads_do_not_pass():
    issues = [{"position": 1, "reason": "empty"}, {"position": 3, "reason": "invalid"}]
    valid = {"status": "partial", "total": 4, "kept": 2, "issues": issues}
    assert byline.valid_review(valid, AUTHORS)
    invalid = [
        {},
        None,
        True,
        dict(valid, kept=True),
        dict(valid, total=4.0),
        dict(valid, total=10_001),
        dict(valid, raw=SECRET),
        dict(valid, status="missing"),
        dict(valid, issues=issues * 101),
        dict(valid, issues=issues[::-1]),
        dict(valid, issues=[issues[0]] * 2),
        dict(valid, issues=[issues[0], dict(issues[1], name=SECRET)]),
        dict(valid, issues=[issues[0], dict(issues[1], reason=SECRET)]),
        dict(valid, issues=[issues[0], dict(issues[1], reason=[SECRET])]),
        *[
            dict(valid, issues=[dict(issues[0], position=n), issues[1]])
            for n in (True, 1.0, 0, -1, 5, 101, 10**90)
        ],
    ]
    for changed in invalid:
        assert not byline.valid_review(changed, AUTHORS)
    assert not byline.valid_review(valid, AUTHORS[:1])
    assert not byline.valid_review(
        dict(valid, total=101, kept=98, issues=[issues[0], dict(issues[1], position=101)]), ["甲"] * 98
    )
