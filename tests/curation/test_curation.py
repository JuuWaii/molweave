"""Pure ordinary bibliography editing. Test citations with 10.5555 below are synthetic."""

import json
import re
from copy import deepcopy
from hashlib import sha256
from socket import socket

import pytest

from molweave import curation, literature

PLAN = "cp2k-pbe"
BASIS = "对照原文首页第 1 页署名及卷期"
DOI = "10.5555/fixture.2020.004"
FIELDS = {
    "title",
    "authors",
    "journal",
    "date",
    "doi",
    "volume",
    "issue",
    "pages",
    "article_number",
    "issn",
    "document_type",
    "language",
    "keywords",
    "classifications",
}


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    monkeypatch.setattr(socket, "connect", lambda *_: pytest.fail("curation must be offline"))


@pytest.fixture
def citation():
    return {
        "title": "分子间氢键的计算示例",
        "authors": ["甲 某", "乙某", "Example, A."],
        "journal": "物理化学学报",
        "date": "2020-02",
        "volume": "36",
        "issue": "02",
        "pages": "1–8",
        "issn": "1000-6818",
        "doi": DOI,
        "keywords": ["氢键", "DFT"],
        "classifications": ["物理化学"],
        "language": "中文",
        "document_type": "journal-article",
    }


@pytest.fixture
def original(citation):
    return dict(
        citation,
        id="ref-abc",
        plan_id=PLAN,
        authors=[],
        metadata_incomplete=True,
        sources=["cn_crossref"],
        verified=False,
        method_verified=False,
        metadata_verified=False,
        eligible={"jcr": False, "cas": False},
        bibliography_exportable=False,
    )


def make(fields, **kwargs):
    return curation.make_record(fields, plan_id=PLAN, basis=BASIS, **kwargs)


def check_plain(r):
    assert all(
        r[k] is False
        for k in ("verified", "metadata_verified", "method_verified", "scie", "candidate_exportable")
    )
    assert r["rankings"] == {"jcr": [], "cas": []}
    assert r["eligible"] == {"jcr": False, "cas": False}
    assert r["bibliography_exportable"] and r["coverage"] == "candidate"
    assert re.fullmatch("bib-[0-9a-f]{20}", r["id"])
    assert r["id"] == "bib-" + sha256(literature.reference_key(r).encode()).hexdigest()[:20]
    assert not literature.filter_references([r], strict=True)


def test_manual_stable_canonical_doi(citation):
    fields = dict(citation, doi="https://doi.org/" + DOI.upper())
    before = deepcopy(fields)
    row = make(fields)
    assert fields == before
    assert row["doi"] == DOI and row["year"] == 2020 and row["date"] == "2020-02"
    assert row["language"] == "zh" and row["domestic"] is True
    assert row["curation"] == {
        "kind": "manual",
        "reference_id": None,
        "original": None,
        "options": [],
        "basis": BASIS,
    }
    assert row["sources"] == ["manual"]
    assert set(FIELDS) <= row.keys()
    assert row["id"] == make(dict(citation, title="另一题名"))["id"]
    assert row["id"] != make(dict(citation, doi="10.5555/other"))["id"]
    assert literature.filter_references([row], sources=["manual"], domestic=True, language="zh") == [
        row
    ]
    check_plain(row)
    row["authors"].clear()
    assert fields == before


def test_no_doi_stable_identity_and_no_automatic_name_reversal(citation, original):
    fields = dict(citation, doi="")
    row = make(fields)
    assert row["doi"] == "" and row["authors"] == fields["authors"]
    assert (
        make(dict(fields, title=" 分子间 氢键的计算示例 ", pages="2-4", date="2020"))["id"] == row["id"]
    )
    for diff in (
        {"title": "题名不同"},
        {"date": "2021"},
        {"journal": "另一刊"},
        {"authors": ["某 甲", "乙某"]},
    ):
        assert make(dict(fields, **diff))["id"] != row["id"]
    original["doi"] = ""
    assert make(fields, reference=original)["id"] == row["id"]
    assert make(citation, reference=original)["doi"] == DOI
    with pytest.raises(ValueError):
        curation.compare(original, options={})


def test_two_sources_preserve_order_and_conflicts(original, citation):
    a = dict(
        citation,
        sources=["crossref"],
        authors=[],
        pages="",
        source_records=[{"source": "crossref", "doi": DOI}],
    )
    b = dict(
        citation, sources=["openalex"], authors=["某 甲", "乙某"], date="2020", title="Hydrogen bonds"
    )
    b["retrieval_details"] = "not for export"
    before = deepcopy((original, a, b))
    result = curation.compare(original, options={"openalex": b, "crossref": a})
    assert result["original"]["authors"] == []
    assert [r["source"] for r in result["options"]] == ["crossref", "openalex"]
    assert set(result["differences"]) == {"authors", "pages", "date", "title"}
    assert result["warnings"] and result["options"][0]["warning"]
    assert result["options"][1]["record"]["authors"] == b["authors"]
    assert all(set(v["record"]) == FIELDS for v in result["options"])
    assert "retrieval_details" not in str(result)
    result["comparison_id"] = "session-only"
    row = make(citation, reference=original, comparison=result)
    check_plain(row)
    assert row["authors"] == citation["authors"]
    assert row["sources"] == ["cn_crossref", "manual"]
    assert row["curation"]["kind"] == "corrected" and row["curation"]["reference_id"] == original["id"]
    assert row["curation"]["original"] == result["original"]
    assert row["curation"]["options"] == result["options"]
    assert "session-only" not in str(row)
    result["options"][1]["record"]["authors"].clear()
    assert before == (original, a, b)
    assert row["curation"]["options"][1]["record"]["authors"] == b["authors"]


def test_no_automatic_substitution_when_data_missing(original, citation):
    option = dict(citation, source="openalex")
    cmp = curation.compare(original, options={"openalex": option, "crossref": None})
    assert cmp["options"][0]["record"] is None and cmp["options"][0]["warning"]
    assert cmp["options"][1]["record"]["title"] == option["title"]
    with pytest.raises(ValueError):
        make({"volume": "8"}, reference=original, comparison=cmp)
    assert make({"authors": ["某甲"]}, reference=original, comparison=cmp)["authors"] == ["某甲"]
    empty = curation.compare(original, options={})
    assert len(empty["warnings"]) == 2


@pytest.mark.parametrize(
    "change",
    [
        {"sources": ["openalex"]},
        {"sources": ["crossref", "openalex"]},
        {"sources": []},
        {"source_records": [{"source": "openalex"}]},
        {"source_records": [{"source": "crossref", "doi": "10.5555/different"}]},
        {"doi": ""},
        {"doi": "10.5555/different"},
        {"doi": "10.5555/a?data=x"},
        {"verified": True},
    ],
)
def test_no_mixed_provider_or_doi(original, citation, change):
    option = dict(citation, sources=["crossref"])
    option.update(change)
    with pytest.raises(ValueError):
        curation.compare(original, options={"crossref": option})


@pytest.mark.parametrize(
    "change",
    [
        {"verified": True},
        {"method_verified": True},
        {"user_review": {"method": "old"}},
        {"sources": ["builtin"]},
        {"source_records": [{"source": "builtin"}]},
        {"pmcid": "PMC789", "metadata_verified": True},
        {"builtin": True},
        {"curation": {"kind": "manual"}},
    ],
)
def test_protected_cannot_edit_or_compare(original, citation, change):
    original.update(change)
    with pytest.raises(ValueError):
        make(citation, reference=original)
    with pytest.raises(ValueError):
        curation.compare(original, options={})


@pytest.mark.parametrize("change", [{"doi": ""}, {"doi": "10.5555/different"}, {"doi": "bad"}])
def test_cannot_swap_or_erase_doi(original, citation, change):
    with pytest.raises(ValueError):
        make(dict(citation, **change), reference=original)


def test_no_stale_or_forged_comparison(original, citation):
    with pytest.raises(ValueError):
        make(citation, reference=dict(original, plan_id="other"))
    cmp = curation.compare(original, options={"openalex": dict(citation, source="openalex")})
    for malformed in (
        dict(cmp, original=citation),
        dict(cmp, options=[]),
        dict(cmp, options=list(reversed(cmp["options"]))),
    ):
        with pytest.raises(ValueError):
            make(citation, reference=original, comparison=malformed)
    with pytest.raises(ValueError):
        make(citation, comparison=cmp)
    cmp["options"][1]["record"]["verified"] = True
    with pytest.raises(ValueError):
        make(citation, reference=original, comparison=cmp)


@pytest.mark.parametrize(
    "invalid",
    [
        {"title": ""},
        {"authors": []},
        {"authors": "甲某"},
        {"authors": [""]},
        {"authors": ["甲某", "等"]},
        {"journal": " "},
        {"date": "2021-02-29"},
        {"date": "2023-13"},
        {"date": 2024},
        {"date": "2020-1"},
        {"date": "0999"},
        {"issn": "1000-6817"},
        {"issn": "0000-0000"},
        {"document_type": "builtin"},
        {"language": False},
        {"verified": True},
        {"sources": ["builtin"]},
        {"eligible": {"cas": True}},
        {"year": 2021},
        {"scie": True},
        {"rankings": {}},
        {"method_verified": True},
        {"source_records": []},
        {"curation": {"kind": "manual"}},
        {"doi": "10.5555/../../file"},
        {"doi": "https://example.invalid"},
        {"authors": ["甲"] * 201},
        {"authors": ["王" * 261]},
        {"keywords": ["a"] * 101},
        {"pages": "1" * 129},
    ],
)
def test_required_fields_and_controlled_metadata(citation, invalid):
    with pytest.raises(ValueError):
        make(dict(citation, **invalid))


@pytest.mark.parametrize(
    "word",
    [
        "A\nER  - ",
        "T\r%0 Journal Article",
        "T\tAU  - 一",
        "bad\vTY  - TEST",
        "bad\u2028%T Title",
        "A\u2029B",
        "A\u202eB",
        "A\x00B",
        "A\u200bB",
        "%A 其他作者",
        "％Ｔ 测试",
        "TY  - JOUR",
        "ER  -",
        "%0a%0 Journal Article",
        "https://example.invalid/path",
        "<script>abc</script>",
        "/Users/example/private",
        "目录：/tmp/hidden",
        "C:\\temp\\file",
        "test@example.invalid",
        "api_key=not-used",
        "Bearer placeholder",
        "0000-1111-2222-3333",
    ],
)
def test_injection_or_private_data_rejected_in_fields_and_notes(citation, word):
    for key in ("authors", "title", "volume", "keywords", "classifications"):
        value = [word] if key in ("authors", "keywords", "classifications") else word
        with pytest.raises(ValueError) as exc:
            make(dict(citation, **{key: value}))
        assert word not in str(exc.value)
    with pytest.raises(ValueError):
        curation.make_record(citation, plan_id=PLAN, basis=word)


@pytest.mark.parametrize("note", [None, "", "  ", "---", "a" * 1001])
def test_basis_mandatory(citation, note):
    with pytest.raises(ValueError):
        curation.make_record(citation, plan_id=PLAN, basis=note)


def test_reuse_legacy_public_metadata_only(citation):
    private = "OldPrivateMarker"
    reference = dict(
        citation,
        plan_id="old-plan",
        id="ref-secret",
        year=2020,
        sources=["builtin", "openalex", private, "manual", "reuse"],
        source_url="https://example.invalid/",
        metadata_url="https://example.invalid/",
        source_records=[{"metadata_url": private, "source": "openalex"}],
        project_id=private,
        search_history=[private],
        search_terms=[private],
        evidence=private,
        full_text_url=private,
        user_review={"notes": private},
        curation={"basis": private, "options": [private], "reference_id": "ref-secret"},
        metadata_verified=True,
        method_verified=True,
        verified=True,
        scie=True,
        eligible={"jcr": True, "cas": True},
        rankings={"jcr": [{"rank": "Q1", "source": private}]},
        selected=True,
        article_evidence=private,
        rank_source=private,
    )
    original = deepcopy(reference)
    r = curation.reuse_record(reference, plan_id=PLAN)
    assert reference == original and r["plan_id"] == PLAN
    assert r["sources"] == ["builtin", "openalex", "manual", "reuse"]
    assert r["curation"] == {"kind": "reused"}
    assert r["authors"] == citation["authors"] and r["classifications"] == citation["classifications"]
    assert r["domestic"] and r["keywords"] == citation["keywords"]
    check_plain(r)
    serialized = json.dumps(r, ensure_ascii=False)
    for token in (
        private,
        "ref-secret",
        "old-plan",
        "https://",
        "Q1",
        "selected",
        "user_review",
        "source_url",
        "search_terms",
    ):
        assert token not in serialized
    r["keywords"].clear()
    assert reference == original


def test_legacy_without_doi_and_without_derived_flags():
    reference = {
        "year": 2001,
        "title": "化学键示例",
        "journal": "示例期刊",
        "authors": ["甲某"],
        "volume": 9,
        "page": "45–47",
    }
    copy = curation.reuse_record(reference, plan_id=PLAN)
    assert (
        copy["doi"] == ""
        and copy["date"] == "2001"
        and copy["pages"] == "45–47"
        and copy["volume"] == "9"
    )
    assert copy["sources"] == ["reuse"] and copy["year"] == 2001
    check_plain(copy)


@pytest.mark.parametrize(
    "invalid",
    [
        {"metadata_conflict": True},
        {"metadata_incomplete": True},
        {"bibliography_exportable": False},
        {"year": 2019},
        {"date": "2020-02-31"},
        {"title": "T\n%U https://example.invalid"},
        {"authors": ["test@example.invalid"]},
        {"authors": []},
        {"keywords": ["/home/example/hidden"]},
        {"classifications": ["hidden\nvalidation"]},
        {"keywords": "hidden"},
    ],
)
def test_reuse_not_complete_or_safe(citation, invalid):
    with pytest.raises(ValueError):
        curation.reuse_record(dict(citation, **invalid), plan_id=PLAN)


def test_export_plain_only(tmp_path, citation, original):
    rows = [
        make(citation, reference=original),
        curation.reuse_record(
            dict(citation, doi="", title="无 DOI 的普通书目", authors=["测试甲"]), plan_id=PLAN
        ),
    ]
    info = literature.export_bibliography(rows, tmp_path)
    assert len(info["files"]) == 2
    for f in info["files"]:
        text = (tmp_path / f["path"]).read_text(encoding="utf-8-sig")
        assert DOI in text and citation["title"] in text and "无 DOI" in text
        assert "普通书目" in text and "人工校补" in text and "跨项目复用" in text
        assert "未核实" in text and BASIS not in text and original["id"] not in text
        assert text.index("甲 某") < text.index("乙某") < text.index("Example, A.")
        assert text.count("TY  - JOUR" if f["path"].endswith(".ris") else "%0 Journal Article") == 2
    assert not literature.export_candidates(rows, tmp_path)["files"]
    assert not literature.export_endnote(rows, tmp_path)["files"]


def test_catalog_reuse_retains_public_authorship_without_trust():
    # Exercise the packaged public citations in memory, without a live service or user project.
    from molweave.literature.search import _catalog

    rows = _catalog()
    assert rows
    for r in rows:
        old = dict(r, source_records=[{"source": "builtin"}], method_verified=True, verified=True)
        copy = curation.reuse_record(old, plan_id=PLAN)
        check_plain(copy)
        assert copy["sources"] == ["builtin", "reuse"]
        assert copy["authors"] == old["authors"]
        assert copy["title"] == old["title"]
        assert not {
            "support",
            "pmcid",
            "article_evidence",
            "metadata_url",
            "full_text_url",
        }.intersection(copy)


def test_reject_recursive_copy_and_malformed_flags(citation, original):
    for patch in ({"user_review": {}}, {"id": "bib-0123456789abcdefffff"}, {"sources": "builtin"}):
        with pytest.raises(ValueError):
            make(citation, reference=dict(original, **patch))
    with pytest.raises(ValueError):
        curation.reuse_record(dict(citation, bibliography_exportable="false"), plan_id=PLAN)
