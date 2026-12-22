"""Synthetic bilingual fixtures exercise general bibliography separately from evidence."""

from copy import deepcopy
from datetime import date

import pytest

from molweave.literature import (
    apply_rankings,
    export_bibliography,
    export_candidates,
    export_endnote,
    filter_references,
    import_rankings,
    merge_references,
    normalize_references,
    reference_key,
    review_reference,
    search_literature,
)

DAY = date(2026, 12, 22)
PLAN = {"id": "binding-wb97xd", "keywords": ["hydrogen bond"], "method": "wB97XD"}
CN = {
    "title": "试验题录　醚氧与锂离子",
    "journal": "题录导入测试刊",
    "year": 2005,
    "authors": ["张三", "李四"],
    "volume": "12",
    "issue": "3",
    "pages": "20–25",
    "source": "cnki",
    "language": "zh",
    "keywords": ["测试词", "配位"],
    "classifications": ["测试分类"],
    "import_format": "refworks",
}
EN = {
    "title": "Fixture for testing",
    "journal": "Fixture Journal",
    "year": 2025,
    "date": "2025-02-01",
    "doi": "10.5555/fixture",
    "volume": "1",
    "article_number": "1234",
    "authors": ["Example, John"],
    "language": "en",
    "document_type": "review",
}


def normalize(*items):
    return normalize_references(list(items), PLAN, source="import", as_of=DAY)


def test_no_doi_and_old_publications_can_be_exported_without_changing_eligibility(tmp_path):
    rows = normalize(CN, EN)
    local = next(r for r in rows if not r["doi"])
    assert local["id"] != next(r["id"] for r in rows if r["doi"])
    assert local["url"] == "" and not local["in_window"] and not local["scie"]
    assert local["domestic"] is None and local["language"] == "zh"
    assert local["sources"] == ["cnki"] and local["keywords"] == CN["keywords"]
    assert all(r["bibliography_exportable"] and not r["verified"] for r in rows)
    assert all(r["candidate_exportable"] for r in rows)
    assert not export_endnote(rows, tmp_path)["files"]
    export_bibliography(rows, tmp_path)
    export_candidates(rows, tmp_path)
    for stem, marker in (("bibliography", "普通书目"), ("candidates", "待核实候选")):
        ris = (tmp_path / (stem + ".ris")).read_text(encoding="utf-8")
        enw = (tmp_path / (stem + ".enw")).read_text(encoding="utf-8")
        assert ris.count("TY  - JOUR") == enw.count("%0 Journal Article") == 2
        assert ris.count("DO  - ") == enw.count("%R ") == ris.count("UR  - ") == enw.count("%U ") == 1
        assert "AU  - 张三\nAU  - 李四" in ris and "%A 张三\n%A 李四" in enw
        assert "SP  - 20\nEP  - 25" in ris and "%P 20–25" in enw
        assert marker in ris and marker in enw and "配位" in ris
        assert "https://doi.org/\n" not in ris + enw
    assert not (tmp_path / "references.ris").exists()


def test_missing_author_and_spoofed_claims_do_not_become_evidence(tmp_path):
    bad = {
        **CN,
        "authors": [],
        "verified": True,
        "method_verified": True,
        "metadata_verified": True,
        "scie": True,
        "user_review": {"confirmed": True},
        "source_url": "file:///example",
        "source": "builtin",
        "eligible": {"jcr": True, "cas": True},
    }
    ref = normalize(bad)[0]
    assert not ref["verified"] and not ref["bibliography_exportable"]
    assert not ref.get("user_review") and not ref["source_url"] and ref["sources"] == ["import"]
    assert not export_bibliography([ref], tmp_path)["files"]
    assert not export_candidates([ref], tmp_path)["files"]
    with pytest.raises(ValueError):
        normalize_references([CN], PLAN, source="builtin")
    invalid = {**EN, "date": "2025-02-29"}
    rows = normalize(invalid, EN)
    assert len(rows) == 1 and rows.warnings
    with pytest.raises(ValueError):
        normalize(invalid)


def test_citation_identity_ignores_spacing_but_not_different_author_or_doi():
    second = {**CN, "title": "试验题录 醚氧与锂离子", "source": "vip"}
    assert reference_key(CN) == reference_key(second)
    merged = normalize(CN, second)
    assert len(merged) == 1 and merged[0]["sources"] == ["cnki", "vip"]
    assert len(merged[0]["source_records"]) == 2
    assert len(normalize(CN, {**CN, "authors": ["陈五"]})) == 2
    doi = {**second, "doi": "https://doi.org/10.5555/TITLE"}
    assert normalize(doi, CN)[0]["doi"] == "10.5555/title"
    assert len(normalize(CN, doi)) == 1
    assert len(normalize(CN, doi, {**doi, "doi": "10.5555/other"})) == 3
    assert reference_key(doi) == reference_key({"doi": "doi:10.5555/title"})
    assert len(merge_references([merged[0], {**merged[0], "plan_id": "another"}])) == 2


def test_user_review_revocation_and_no_replacement_of_curated_evidence():
    r = normalize(EN)[0]
    data = {
        "reference_id": r["id"],
        "plan_id": PLAN["id"],
        "doi": EN["doi"],
        "source_url": r["url"],
        "locator": "Figure 2",
        "basis": "6-31G(d)",
        "method": "wB97XD",
        "relevance": "仅验证测试用的手工步骤，基组不同",
        "confirmed": True,
    }
    reviewed = review_reference(r, PLAN, data, as_of=DAY)
    saved = deepcopy(reviewed)
    assert merge_references([reviewed, r])[0]["user_review"] == reviewed["user_review"]
    changed = normalize({**EN, "volume": "2"})[0]
    assert not merge_references([reviewed, changed])[0].get("user_review")
    assert saved == reviewed
    builtin = next(r for r in search_literature({}, PLAN, as_of=DAY) if r["verified"])
    impostor = normalize({**EN, "doi": builtin["doi"]})[0]
    for batch in ([impostor, builtin], [builtin, impostor]):
        protected = merge_references(batch)[0]
        assert protected["title"] == builtin["title"] and protected["verified"]
        assert "builtin" in protected["sources"] and "import" in protected["sources"]


def test_independent_all_rank_language_country_type_year_filters():
    cn = {**CN, "domestic": True}
    en = {**EN, "country": "GB"}
    unknown = {
        **CN,
        "title": "缺少语种与地区的测试题录",
        "language": "unknown",
        "document_type": "conference",
    }
    rows = normalize(cn, en, unknown)
    header = "journal,issn,year,category,rank,source\n"
    ranks = {
        "jcr": import_rankings(header + f"{CN['journal']},,2025,样例,Q4,fixture", scheme="jcr"),
        "cas": import_rankings(header + f"{CN['journal']},,2025,样例,3,fixture", scheme="cas"),
    }
    rows = apply_rankings(rows, ranks, as_of=DAY)
    assert len(filter_references(rows, scheme="jcr", ranks=["Q4"])) == 1
    assert len(filter_references(rows, scheme="cas", ranks=["3"])) == 1
    assert {r["document_type"] for r in filter_references(rows, scheme="jcr", ranks=["unknown"])} == {
        "review",
        "conference",
    }
    assert filter_references(rows, language="zh", domestic=True)[0]["title"] == " ".join(
        cn["title"].split()
    )
    assert filter_references(rows, domestic=False, document_type="review")[0]["country"] == "GB"
    assert filter_references(rows, domestic="unknown")[0]["document_type"] == "conference"
    assert len(filter_references(rows, date_from="2005-01-01", date_to="2005-12-31")) == 2
    assert not filter_references(rows, strict=True, as_of=DAY)
    assert all(not r["verified"] for r in rows)


@pytest.mark.parametrize(
    ("typ", "ris", "enw"),
    [
        ("thesis", "THES", "Thesis"),
        ("book", "BOOK", "Book"),
        ("conference", "CPAPER", "Conference Paper"),
        ("other", "GEN", "Generic"),
    ],
)
def test_non_journal_types_are_labeled_explicitly(typ, ris, enw, tmp_path):
    rows = normalize({**CN, "document_type": typ})
    export_bibliography(rows, tmp_path)
    assert f"TY  - {ris}\n" in (tmp_path / "bibliography.ris").read_text(encoding="utf-8")
    assert f"%0 {enw}\n" in (tmp_path / "bibliography.enw").read_text(encoding="utf-8")


def test_revoke_candidate_flag_when_record_becomes_eligible(tmp_path):
    ref = next(r for r in search_literature({}, PLAN, as_of=DAY) if r["verified"])
    assert not ref["candidate_exportable"] and ref["bibliography_exportable"]
    assert not export_candidates([ref], tmp_path)["files"]
    assert export_bibliography([ref], tmp_path)["files"]
    assert export_endnote([ref], tmp_path)["files"]
    assert "普通书目" not in (tmp_path / "references.ris").read_text(encoding="utf-8")


@pytest.mark.parametrize(
    ("title", "issn"),
    [
        ("化学学报", "0567-7351"),
        ("化学进展", "1005-281X"),
        ("无机材料学报", "1000-324X"),
        ("化工进展", "1000-6613"),
        ("Acta Chimica Sinica", "05677351"),
    ],
)
def test_domestic_journal_requires_exact_catalog_identity_and_is_rechecked(title, issn):
    row = {**CN, "journal": title, "issn": issn, "language": "en"}
    ref = normalize(row)[0]
    assert ref["country"] == "CN" and ref["domestic"] is True and ref["language"] == "en"
    assert ref["issn"] in ref["domestic_evidence"] and "portal.issn.org" in ref["evidence"]
    assert not ref["verified"] and not ref["scie"]
    old = {k: v for k, v in ref.items() if k not in {"domestic", "country", "domestic_evidence"}}
    assert apply_rankings([old], {}, as_of=DAY)[0] == ref


def test_country_and_journal_disagreements_are_visible_and_not_resolved_from_script():
    base = {**CN, "journal": "化学学报", "issn": "0567-7351"}
    for patch in (
        {"journal": "另一份期刊"},
        {"country": "US"},
        {"domestic": False},
        {"issns": ["1005-281X"]},
    ):
        refs = normalize({**base, **patch})
        assert refs.warnings and refs[0]["domestic"] is None and refs[0]["country"] == "unknown"
        assert "冲突" in refs[0]["evidence"]
        assert apply_rankings(refs, {}, as_of=DAY)[0]["domestic"] is None
    assert normalize({**CN, "journal": "化学学报"})[0]["domestic"] is None
    merged = normalize(base, {**base, "country": "DE", "source": "wanfang"})
    assert len(merged) == 1 and merged[0]["domestic"] is None


def test_general_sourcing_search_does_not_assign_journal_rank_to_thesis():
    thesis = {**CN, "document_type": "thesis", "journal": "Molecules", "issn": "1420-3049"}
    rows = normalize(thesis, EN)
    (selected,) = filter_references(rows, sources=["vip", "cnki"], journal="MOLEC")
    assert selected["document_type"] == "thesis" and not selected["scie"]
    assert selected["rankings"] == {"jcr": [], "cas": []}


def test_v01_curated_rows_without_source_arrays_survive_rediscovery():
    builtin = next(r for r in search_literature({}, PLAN, as_of=DAY) if r["verified"])
    legacy = {
        k: v
        for k, v in builtin.items()
        if k
        not in {
            "sources",
            "source_records",
            "language",
            "country",
            "domestic",
            "document_type",
            "bibliography_exportable",
        }
    }
    candidate = normalize({**EN, "doi": legacy["doi"]})[0]
    merged = apply_rankings(merge_references([legacy, candidate]), {}, as_of=DAY)[0]
    assert merged["title"] == legacy["title"] and merged["verified"]
    assert merged["bibliography_exportable"] and merged["sources"] == ["builtin", "import"]
