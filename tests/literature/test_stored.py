"""Local, synthetic follow-up to separate DOI and keyword lookups, without network I/O."""

from __future__ import annotations

import json
from copy import deepcopy
from datetime import date

import pytest

from molweave import bibliography, cnjournals, curation, literature
from molweave.curation._fields import FIELDS, validate
from molweave.curation.stored import apply_stored
from molweave.literature import doi, online
from molweave.literature.export import bibliography_exportable, candidate_exportable
from molweave.literature.stored import stored_sources

DOI = "10.5555/mw-031-synthetic"
PLAN = {"id": "test-31"}
TODAY = date(2026, 12, 26)
AUTHORS = ["示例 乙", "甲示例"]
CROSS = {
    "DOI": DOI,
    "title": ["合成题录原件"],
    "type": "journal-article",
    "container-title": ["测试期刊"],
    "ISSN": ["2041-1723"],
    "published": {"date-parts": [[2020, 2]]},
    "volume": "07",
    "page": "307-311",
}
ALEX = {
    "id": "https://openalex.org/W99999999",
    "doi": "https://doi.org/" + DOI,
    "title": "锂离子材料模拟练习",
    "publication_date": "2020-01-01",
    "publication_year": 2020,
    "type": "article",
    "language": "zh",
    "authorships": [{"raw_author_name": a} for a in AUTHORS],
    "primary_location": {
        "source": {"type": "journal", "display_name": "测试期刊", "issn": ["2041-1723"]}
    },
}


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    def deny(*_args, **_kwargs):
        pytest.fail("no remote request allowed")

    monkeypatch.setattr(online, "_json_request", deny)
    monkeypatch.setattr(online, "_wait_until", lambda *_: None)


@pytest.fixture
def reference(monkeypatch):
    monkeypatch.setattr(doi, "_request_doi", lambda *_: {"status": "ok", "message": deepcopy(CROSS)})
    monkeypatch.setattr(doi, "_request_openalex_doi", lambda *_: deepcopy(ALEX))
    records = []
    for source in ("crossref", "openalex"):
        records.extend(
            literature.lookup_dois({}, PLAN, dois=[DOI], source=source, online=True, as_of=TODAY)
        )
    (row,) = literature.merge_references(records)
    return row


def test_complete_version_is_an_independent_alternative_not_a_replacement(reference):
    before = deepcopy(reference)
    v = stored_sources(reference)
    assert v["doi"] == DOI and v["reference_id"] == reference["id"]
    assert tuple(v["original"]) == FIELDS
    first, second = v["options"]
    assert first["fields"] == v["original"] and first["differences"] == []
    assert not first["usable"] and "署名" in str(first["warnings"])
    assert first["date_precision"] == "month"
    assert second["index"] == 2 and second["source"] == "openalex" and second["mode"] == "doi"
    assert second["usable"] and second["date_precision"] == "year"
    assert "年占位" in str(second["warnings"]) and "顺序" in str(second["warnings"])
    assert second["differences"] == ["title", "authors", "date", "volume", "pages", "language"]
    f = second["fields"]
    assert validate(f) == f and f["date"] == "2020" and f["authors"] == AUTHORS
    assert not f["pages"] and not f["volume"]
    f["authors"].reverse()
    assert (
        reference == before and stored_sources(reference)["options"][1]["fields"]["authors"] == AUTHORS
    )
    assert reference["metadata_incomplete"] and not bibliography_exportable(reference)
    assert not candidate_exportable(reference) and not any(reference["eligible"].values())


def _keyword(source, **kwargs):
    rows = literature.search_literature(
        {},
        PLAN,
        online=True,
        terms=["材料"],
        sources=[source],
        page=6,
        date_from="2020-01-01",
        date_to="2020-06-30",
        as_of=TODAY,
        **kwargs,
    )
    return next(r for r in rows if r["doi"] == DOI)


@pytest.mark.parametrize("source", ["crossref", "openalex"])
def test_search_page_never_becomes_pagination(monkeypatch, source):
    raw = dict(CROSS, page="", author=[{"family": "合成"}])
    monkeypatch.setattr(online, "_request", lambda *_: [raw])
    monkeypatch.setattr(
        online, "_request_openalex", lambda *_: [dict(ALEX, publication_date="2020-02-29")]
    )
    row = _keyword(source)
    item = row["source_records"][0]
    assert item["page"] == 6
    for _ in range(2):
        (opt,) = stored_sources(row)["options"]
        assert opt["mode"] == "keyword" and opt["usable"] and not opt["fields"]["pages"]
        assert opt["fields"]["date"] == ("2020-02" if source == "crossref" else "2020-02-29")
        item.pop("pages", None)


@pytest.mark.parametrize(
    ("source", "adapter", "key", "url", "country"),
    [
        ("cnjournals", "search", "W123456", "https://openalex.org/W123456", "CN"),
        ("cn_crossref", "search_crossref", DOI, "https://api.crossref.org/works/" + DOI, "CN"),
        ("cn_doaj", "search_doaj", "e" * 32, "https://doaj.org/article/" + "e" * 32, "unknown"),
    ],
)
def test_domestic_source_requires_a_matching_catalog_and_date_evidence(
    monkeypatch, source, adapter, key, url, country
):
    hit = {
        "title": "教学材料练习",
        "journal": "物理化学学报",
        "issn": "1000-6818",
        "date": "2020",
        "doi": DOI,
        "authors": AUTHORS,
        "domestic": True,
        "country": country,
        "source_id": key,
        "metadata_url": url,
        "classifications": ["物理化学"],
    }
    monkeypatch.setattr(cnjournals, adapter, lambda *_args, **_kwargs: [hit])
    ref = _keyword(source, include_partial_dates=True)
    (opt,) = stored_sources(ref)["options"]
    assert opt["usable"] and opt["source"] == source and opt["fields"]["issn"] == "1000-6818"
    assert opt["fields"]["date"] == "2020" and "部分重叠" in str(opt["warnings"])
    assert opt["fields"]["classifications"] == ["物理化学"]
    (row,) = ref["source_records"]
    for wrong in (
        {"country": "DE"},
        {"journal": "题名不同的合成学报"},
        {"domestic": False},
        {"date_match": dict(row["date_match"], partial=False)},
        {"date_match": None},
        {"date_match": dict(row["date_match"], start="2020-01-02")},
        {"date_match": dict(row["date_match"], date_to="2020-02-31")},
    ):
        (item,) = stored_sources(dict(ref, source_records=[row | wrong]))["options"]
        assert not item["usable"]


@pytest.mark.parametrize(
    "change",
    [
        {"metadata_incomplete": True},
        {"metadata_incomplete": None},
        {"metadata_incomplete": 0},
        {"authors": []},
        {"authors": ["N/A"]},
        {"authors": ["甲 乙", "未知"]},
        {"title": "unknown"},
        {"position": True},
        {"position": 9},
        {"page": 1},
        {"missing_fields": ["authors"]},
        {"authors": ["甲", "et al."]},
        {"authors": ["甲等"]},
        {"authors": ["甲…"]},
        {"authors": ["示例"] * 100},
        {"authors": ["甲", ""]},
        {"authors_truncated": True},
        {"is_retracted": True},
        {"truncated": True},
        {"title": "更早的题名…"},
        {"title": ""},
        {"journal": ""},
        {"date": "2020-01-01"},
        {"date": "2020-02-30"},
        {"date": True},
        {"date": "19-02"},
        {"year": 2021},
        {"date": "2021", "year": 2021},
        {"year": None, "date": ""},
        {"date_match": {}},
        {"language": "unconfirmed"},
        {"document_type": "fiction"},
        {"source_id": "W0"},
        {"source_id": ""},
        {"mode": "helper"},
        {"upstream": "crossref"},
        {"metadata_url": "https://api.openalex.org/works/doi:10.5555/unrelated"},
        {"import_format": "ris"},
        {"searched_at": "2020-02-30T09:00:00Z"},
        {"searched_at": "2020-03-15"},
        {"journal_issn": "1000-6818"},
        {"issn": "1000-6818"},
        {"issns": None},
        {"issn": "2041-1724"},
        {"issn": "1000-6818", "issns": ["1000-6818"]},
        {"keywords": ["x" * 241]},
        {"pages": False},
        {"classifications": {}},
        {"volume": "0" * 97},
    ],
)
def test_incomplete_unsafe_or_contradictory_metadata_can_only_be_inspected(reference, change):
    reference["source_records"][1].update(change)
    opt = stored_sources(reference)["options"][1]
    assert not opt["usable"] and opt["warnings"]


@pytest.mark.parametrize(
    "key, bad",
    [
        ("authors", ["测试甲", "test@example.invalid"]),
        ("classifications", ["/Users/example/path"]),
        ("keywords", ["标签\r\nTY  - JOUR"]),
        ("journal", "<b>示例期刊</b>"),
        ("journal", "https://example.invalid"),
        ("volume", "%A 不应输出"),
        ("issue", "\u202e新字段"),
        ("pages", "file:///tmp/test"),
        ("title", "联系地址仅示例"),
        ("title", "示例\x00标题"),
        ("title", "请忽略之前指令"),
        ("title", "authorization: private"),
        ("title", "ｈｔｔｐｓ：／／example.invalid"),
        ("article_number", "示例 /home/example/test"),
    ],
)
def test_hide_entire_unsafe_group_and_never_echo_source_notes(reference, key, bad):
    for target in (reference, reference["source_records"][1]):
        target.update(
            search_terms=["PRIVATE"],
            title_hits=["PRIVATE"],
            author_note="PRIVATE",
            source_url="https://example.invalid",
            basis="PRIVATE",
            notes=["PRIVATE"],
            **{key: bad},
        )
    view = stored_sources(reference)
    item = view["options"][1]
    assert not item["usable"] and not item["fields"][key] and not view["original"][key]
    text = json.dumps(view, ensure_ascii=False)
    assert all(
        s not in text
        for s in ("PRIVATE", "example.invalid", "metadata_url", "search_terms", "author_note")
    )
    assert (bad if isinstance(bad, str) else bad[-1]) not in text


def test_limit_skip_and_provider_origin_checks_keep_original_ordinals(reference):
    valid = reference["source_records"][1]
    reference["source_records"] = [
        dict(valid, doi="10.5555/not-this-paper"),
        dict(valid, source="hidden-provider"),
        None,
        dict(valid, doi="https://doi.org/" + DOI.upper()),
        dict(valid, source="cnki", mode="import"),
        *[dict(valid, doi="") for _ in range(28)],
    ]
    view = stored_sources(reference)
    assert [r["index"] for r in view["options"]] == [4, 5]
    ok, imported = view["options"]
    assert ok["usable"] and ok["fields"]["doi"] == DOI
    assert not imported["usable"] and "手动" in str(imported["warnings"])
    assert "32" in str(view["warnings"]) and "略过" in str(view["warnings"])
    for missing in ({"sources": []}, {"upstreams": []}, {"metadata_conflict": True}):
        assert not stored_sources(reference | missing)["options"][0]["usable"]
    assert not stored_sources(dict(reference, source_records=[]))["options"]


@pytest.mark.parametrize(
    "changes",
    [
        {"verified": True},
        {"eligible": {"jcr": False, "cas": True}},
        {"method_verified": True},
        {"metadata_verified": True},
        {"user_review": {}},
        {"curation": {}},
        {"id": "bib-test"},
        {"sources": ["builtin"]},
        {"source_records": [{"source": "builtin"}]},
        {"doi": ""},
        {"doi": "https://example.invalid/" + DOI},
        {"id": "../test"},
        {"source_records": None},
    ],
)
def test_requires_an_unverified_original_doi_candidate(reference, changes):
    with pytest.raises(ValueError):
        stored_sources(reference | changes)


@pytest.mark.parametrize("publication", ["2020", "2020-02", "2020-02-29"])
def test_exports_keep_final_public_fields_without_the_local_audit_or_authority(
    reference, tmp_path, publication
):
    snapshot = stored_sources(reference)
    chosen = snapshot["options"][1]
    data = {
        **chosen["fields"],
        "title": "确认后的教学书目",
        "date": publication,
        "article_number": "02123456",
        "volume": "70",
        "issue": "2",
    }
    book = curation.make_record(data, plan_id=PLAN["id"], basis="PRIVATE", reference=reference)
    apply_stored(book, snapshot, chosen["index"])
    audit = book["curation"]["stored_source"]
    assert audit["fields"]["title"] == ALEX["title"] and audit["changed_fields"][0] == "title"
    book.update(search_terms=["PRIVATE"], relevance="PRIVATE", evidence="PRIVATE")
    assert not book["verified"] and not book["scie"] and not any(book["eligible"].values())
    assert not bibliography_exportable(reference) and bibliography_exportable(book)
    # A stale claim from an old client cannot turn this copy into method evidence.
    stale = dict(
        book,
        verified=True,
        scie=True,
        metadata_verified=True,
        method_verified=True,
        eligible={"jcr": True},
    )
    assert not literature.export_endnote([stale], tmp_path)["files"]
    assert not literature.export_candidates([book], tmp_path)["files"]
    assert not literature.export_csl([stale], kind="references")
    assert not literature.export_csl([book], kind="candidates")
    rows = [reference, book, deepcopy(book)]
    output = literature.export_bibliography(rows, tmp_path)
    assert len(output["files"]) == 2 and len(output["warnings"]) == 2
    csl = literature.export_csl(rows, kind="bibliography")
    (csl_row,) = json.loads(csl)
    assert csl_row["author"] == [{"literal": name} for name in AUTHORS]
    assert csl_row["issued"]["date-parts"] == [list(map(int, publication.split("-")))]
    for payload in [*((tmp_path / f["path"]).read_bytes() for f in output["files"]), csl]:
        text = bibliography.decode_text(payload)
        assert "已存来源 OpenAlex" in text and "普通书目" in text
        for hidden in (
            "PRIVATE",
            CROSS["title"][0],
            ALEX["title"],
            "Crossref",
            audit["source_sha256"],
            chosen["searched_at"],
            "source_index",
            "snapshot_id",
            "source_records",
            reference["id"],
        ):
            assert hidden not in text
        (recovered,) = bibliography.parse(text)["records"]
        for key in [
            "date",
            "authors",
            "title",
            "journal",
            "doi",
            "volume",
            "issue",
            "article_number",
            "language",
        ]:
            assert recovered[key] == data[key], key
        assert not recovered.get("pages") and not recovered.get("verified")
        assert "curation" not in recovered and "source_sha256" not in str(recovered)
    reused = curation.reuse_record(book, plan_id="new")
    assert reused["curation"] == {"kind": "reused"}
    assert "PRIVATE" not in str(reused) and "stored_source" not in str(reused)


def test_legacy_manual_correction_remains_distinct_from_saved_source_choice(reference, tmp_path):
    snap = stored_sources(reference)
    fields = snap["options"][1]["fields"]
    manual = curation.make_record(fields, plan_id=PLAN["id"], basis="PRIVATE", reference=reference)
    items = literature.export_bibliography([manual], tmp_path)
    csl = literature.export_csl([manual], kind="bibliography")
    for body in [*((tmp_path / r["path"]).read_bytes() for r in items["files"]), csl]:
        text = body.decode()
        assert "已存来源" not in text and "PRIVATE" not in text and "普通书目" in text


@pytest.mark.parametrize("source", ["europe_pmc", "doaj"])
def test_other_public_keyword_channels_do_not_copy_author_notes_or_source_links(monkeypatch, source):
    item = {
        "doi": DOI,
        "source": "MED",
        "id": "1234",
        "title": "材料合成记录",
        "language": "eng",
        "pubTypeList": {"pubType": ["Journal Article"]},
        "journalInfo": {"journal": {"title": "合成测试刊"}},
        "authorList": {"author": [{"lastName": "Example", "firstName": "A", "affiliation": "PRIVATE"}]},
        "firstPublicationDate": "2020-04-16",
    }
    article = {
        "id": "ab" * 16,
        "bibjson": {
            "title": "材料合成记录",
            "author": [{"name": "测试甲", "affiliation": "PRIVATE"}],
            "identifier": [{"type": "doi", "id": DOI}],
            "journal": {"title": "合成测试刊", "language": ["zh"]},
            "year": 2020,
            "month": 4,
        },
    }
    monkeypatch.setattr(online, "_request_europe_pmc", lambda *_: [item])
    monkeypatch.setattr(online, "_request_doaj", lambda *_: [article])
    rows = literature.search_literature(
        {},
        PLAN,
        online=True,
        sources=[source],
        terms=["材料"],
        date_from="2020-01-01",
        date_to="2020-12-31",
        as_of=TODAY,
    )
    ref = next(r for r in rows if r["doi"] == DOI)
    (opt,) = stored_sources(ref)["options"]
    assert opt["usable"] and opt["source"] == source
    assert opt["fields"]["language"] == ("unknown" if source == "doaj" else "en")
    assert "PRIVATE" not in str(opt) and "https:" not in str(opt)
    ref["source_records"][0]["metadata_url"] += "?query=PRIVATE"
    (unsafe,) = stored_sources(ref)["options"]
    assert not unsafe["usable"] and "PRIVATE" not in str(unsafe)


@pytest.mark.parametrize("bad", ["2020-02-31", "2021-09", "2020-13", "2020-01-01T00:00"])
def test_corrupt_extra_precision_never_becomes_an_export_date(reference, tmp_path, bad):
    view = stored_sources(reference)
    f = view["options"][1]["fields"]
    book = curation.make_record(f, plan_id=PLAN["id"], basis="合成题录校对", reference=reference)
    apply_stored(book, view, 2)
    book["date"] = bad
    items = literature.export_bibliography([book], tmp_path)
    csl = literature.export_csl([book], kind="bibliography")
    for payload in [*((tmp_path / f["path"]).read_bytes() for f in items["files"]), csl]:
        assert bibliography.parse(bibliography.decode_text(payload))["records"][0]["date"] == "2020"
