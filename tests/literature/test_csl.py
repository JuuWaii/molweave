"""Portable CSL records, isolated from evidence, snapshots and local search data."""

import json
import re
from copy import deepcopy
from datetime import date

import pytest

from molweave import bibliography
from molweave.literature import (
    apply_rankings,
    export_bibliography,
    export_candidates,
    export_csl,
    export_endnote,
    merge_references,
    normalize_references,
    search_literature,
)

DAY = date(2026, 12, 22)
PLAN = {"id": "test-private-plan", "method": "wB97XD", "keywords": ["hydrogen bond"]}
KINDS = ("references", "bibliography", "candidates")
NAMES = [
    {"literal": "王小明"},
    {"given": "Mélanie", "family": "de Test"},
    {"family": "单名"},
    {"literal": "Example Group, Ltd."},
]
EXAMPLE = {
    "title": "虚构题录 α 与 β",
    "journal": "合成测试刊",
    "authors": ["王小明", "de Test, Mélanie", "单名", "Example Group, Ltd."],
    "year": 2024,
    "date": "2024-02-29",
    "volume": "007",
    "issue": "S1",
    "pages": "e12–e19",
    "article_number": "A-0042",
    "language": "zh",
    "source": "import",
    "import_format": "csl-json",
    "csl_authors": NAMES,
}
DOI = "10.5555/test-csl-example"


def normalize(*rows):
    return normalize_references(list(rows), PLAN, source="import", as_of=DAY)


def verified():
    return next(row for row in search_literature({}, PLAN, as_of=DAY) if row["verified"])


def export(*rows, kind="bibliography"):
    return json.loads(export_csl(list(rows), kind=kind))


@pytest.mark.parametrize("kind", KINDS)
def test_no_empty_shell_or_unqualified_record(kind):
    assert export_csl([], kind=kind) == b""
    assert export_csl([normalize({**EXAMPLE, "authors": []})[0]], kind=kind) == b""
    assert export_csl([{**verified(), "metadata_incomplete": True}], kind=kind) == b""
    with pytest.raises(ValueError):
        export_csl([None], kind=kind)


@pytest.mark.parametrize("kind", ["", None, "strict", "general", "candidates.csl.json", [], "software"])
def test_unknown_kind_never_defaults_to_another_library(kind):
    with pytest.raises(ValueError):
        export_csl([verified()], kind=kind)


def test_explicit_fields_utf8_no_doi_and_no_ancestor_approval():
    row = normalize(
        {
            **EXAMPLE,
            "id": "test-private-source",
            "source_id": "test-private-source",
            "source": "cnki",
            "source_url": "https://example.invalid/test-private-source",
            "metadata_url": "https://example.invalid/test-private-metadata",
            "domestic": True,
            "country": "CN",
            "verified": True,
            "method_verified": True,
            "scie": True,
            "eligible": {"jcr": True, "cas": True},
            "user_review": {"verified": True},
        }
    )[0]
    assert row["sources"] == ["import"] and not row["source_id"] and not row["source_url"]
    assert not row["metadata_url"] and row["domestic"] is None
    assert not row["verified"] and not row["method_verified"] and not row.get("user_review")
    assert row["csl_authors"] == row["source_records"][0]["csl_authors"] == NAMES
    assert export_csl([row], kind="references") == b""
    previous = deepcopy(row)
    raw = export_csl([row], kind="bibliography")
    assert raw.startswith(b"[") and "王小明" in raw.decode("utf-8") and row == previous
    (item,) = json.loads(raw)
    assert item == {
        "id": item["id"],
        "type": "article-journal",
        "title": EXAMPLE["title"],
        "container-title": EXAMPLE["journal"],
        "author": NAMES,
        "issued": {"date-parts": [[2024, 2, 29]]},
        "volume": "007",
        "issue": "S1",
        "page": "e12–e19",
        "number": "A-0042",
        "source": "本地导入",
        "language": "zh",
        "note": "MolWeave 普通书目。不作为严格引用。",
    }
    assert re.fullmatch("mw-[0-9a-f]{20}", item["id"]) and item["id"] != row["id"]
    assert "待核实候选" in export(row, kind="candidates")[0]["note"]


@pytest.mark.parametrize("kind", KINDS)
def test_no_queries_links_rankings_or_internal_notes_in_any_format(kind):
    row = normalize(EXAMPLE)[0] if kind == "candidates" else verified()
    row.update(
        id="ref-test-private",
        url="https://example.invalid/test-private",
        source_url="https://example.invalid/test-private",
        source_records=[{"note": "test-private"}],
        sources=["crossref", "test-private", "crossref", "openalex"],
        plan_id="test-private",
        search_terms=["test-private"],
        search_systems=["test-private"],
        search_mechanisms=["test-private"],
        keywords=["test-private"],
        relevance="test-private",
        evidence="test-private",
        user_review={"locator": "test-private"},
        rankings={"jcr": [{"source": "test-private"}]},
        note="test-private",
        custom={"private": "test-private"},
    )
    raw = export_csl([row], kind=kind)
    assert b"test-private" not in raw and b"https:" not in raw
    (item,) = json.loads(raw)
    assert item["source"] == "Crossref / OpenAlex"
    assert (
        not {"URL", "custom", "status", "categories", "keyword", "abstract", "eligible"} & item.keys()
    )
    label = {"references": "严格文献", "bibliography": "普通书目", "candidates": "待核实候选"}
    assert label[kind] in item["note"]


@pytest.mark.parametrize(
    "day, parts",
    [
        ("2024", [2024]),
        ("2024-02", [2024, 2]),
        ("2024-02-29", [2024, 2, 29]),
        ("2024-01-01", [2024, 1, 1]),
        ("2024-13", [2024]),
        ("2024-02-30", [2024]),
        ("2025-02-28", [2024]),
        (None, [2024]),
    ],
)
def test_legacy_year_and_known_date_precision(day, parts):
    (item,) = export({**EXAMPLE, "date": day})
    assert item["issued"] == {"date-parts": [parts]}


@pytest.mark.parametrize(
    "document, typ, container",
    [
        ("journal-article", "article-journal", "container-title"),
        ("review", "article-journal", "container-title"),
        ("conference", "paper-conference", "container-title"),
        ("book", "book", "publisher"),
        ("thesis", "thesis", "publisher"),
        ("other", "document", "container-title"),
    ],
)
def test_carrier_types_without_inferred_language_or_page(document, typ, container):
    row = {
        **EXAMPLE,
        "document_type": document,
        "language": "unknown",
        "issn": "0000-0000",
        "pages": "",
        "issue": "",
        "volume": None,
    }
    (item,) = export(row)
    assert item["type"] == typ and item[container] == row["journal"]
    assert item.get("genre") == ("Review article" if document == "review" else None)
    assert item["number"] == row["article_number"]
    assert not {"language", "page", "ISSN", "issue", "volume"} & item.keys()


@pytest.mark.parametrize(
    "names",
    [
        [{"family": "王", "given": "小明"}, *NAMES[1:]],
        [{"literal": "王小明", "private": "test-private"}, *NAMES[1:]],
        [{"literal": "王小明", "given": "小明"}, *NAMES[1:]],
        [{"family": []}, *NAMES[1:]],
        NAMES[::-1],
        NAMES[:-1],
        None,
        "test-private",
    ],
)
def test_no_guessing_or_partial_name_reconstruction(names):
    (row,) = normalize({**EXAMPLE, "csl_authors": names})
    assert "csl_authors" not in row
    (item,) = export(row)
    assert item["author"] == [{"literal": name} for name in EXAMPLE["authors"]]


def test_no_inference_for_legacy_and_no_stale_byline_after_correction():
    (legacy,) = normalize({**EXAMPLE, "import_format": "ris"})
    assert "csl_authors" not in legacy
    (imported,) = normalize(EXAMPLE)
    changed = {**imported, "authors": ["更正名", *imported["authors"][1:]]}
    copy = {**imported, "id": "bib-test", "curation": {"kind": "corrected"}}
    for row in (legacy, changed, copy):
        (item,) = export(row)
        assert item["author"] == [{"literal": name} for name in row["authors"]]
    assert export_csl([copy], kind="candidates") == b""
    assert export_csl([{**copy, "verified": True}], kind="references") == b""


def test_duplicate_snapshots_and_same_doi_do_not_change_the_winning_record():
    (a,) = normalize({**EXAMPLE, "doi": DOI})
    literals = [{"literal": name} for name in EXAMPLE["authors"]]
    (b,) = normalize({**EXAMPLE, "doi": DOI, "csl_authors": literals})
    merged = merge_references([a, b, a])[0]
    assert [r["csl_authors"] for r in merged["source_records"]] == [NAMES, literals]
    assert export(merged)[0]["author"] == NAMES
    assert export(merge_references([b, a])[0])[0]["author"] == literals
    (provider,) = normalize_references(
        [{**EXAMPLE, "authors": ["Test, Provider"], "doi": DOI}], PLAN, source="crossref", as_of=DAY
    )
    assert "csl_authors" not in provider
    (provider_merged,) = merge_references([provider, a])
    assert export(provider_merged)[0]["author"] == [{"literal": "Test, Provider"}]
    builtin = verified()
    (different,) = normalize({**EXAMPLE, "doi": builtin["doi"]})
    for pair in ([different, builtin], [builtin, different]):
        (safe,) = apply_rankings(merge_references(pair), {}, as_of=DAY)
        assert safe["verified"] and safe["title"] == builtin["title"]
        assert export(safe, kind="references")[0]["author"] == [
            {"literal": name} for name in builtin["authors"]
        ]


@pytest.mark.parametrize(
    "blocked",
    [
        {"method_verified": False},
        {"metadata_verified": False},
        {"in_window": False},
        {"scie": False},
        {"eligible": {"jcr": False, "cas": False}},
    ],
)
def test_stale_approval_is_not_sufficient(blocked):
    bad = {**verified(), **blocked}
    assert not export_csl([bad], kind="references")


def test_shared_selection_and_order_and_independent_endnote_downloads(tmp_path):
    strict = verified()
    no_doi = normalize(EXAMPLE)[0]
    with_doi = {
        **no_doi,
        "doi": DOI,
        "title": "Same DOI wins",
        "issn": "10006818",
        "article_number": "",
    }
    rows = [
        no_doi,
        {**no_doi, "title": "虚构题录α与β"},
        strict,
        {**strict, "doi": "https://doi.org/" + strict["doi"].upper()},
        with_doi,
        {**with_doi, "doi": "doi:" + DOI.upper(), "title": "Duplicate"},
        {**no_doi, "authors": []},
    ]
    expected = {
        "references": [strict],
        "bibliography": [no_doi, strict, with_doi],
        "candidates": [no_doi, with_doi],
    }
    for kind, tagged in zip(
        KINDS, (export_endnote, export_bibliography, export_candidates), strict=True
    ):
        info = tagged(rows, tmp_path)
        assert {f["kind"] for f in info["files"]} == {"ris", "enw"}
        previous = {p: p.read_bytes() for p in tmp_path.iterdir()}
        records = export(*rows, kind=kind)
        assert [item["title"] for item in records] == [r["title"] for r in expected[kind]]
        for ext, tag in (("ris", "TI  - "), ("enw", "%T ")):
            text = (tmp_path / f"{kind}.{ext}").read_text(encoding="utf-8")
            titles = [line[len(tag) :] for line in text.splitlines() if line.startswith(tag)]
            assert titles == [item["title"] for item in records]
        with pytest.raises(ValueError):
            export_csl([{**strict, "doi": ""}], kind="references")
        assert previous == {p: p.read_bytes() for p in tmp_path.iterdir()}
    first, checked, last = export(*rows)
    assert checked["DOI"] == strict["doi"] and checked["number"] == strict["article_number"]
    assert last["ISSN"] == "1000-6818" and "number" not in last
    assert first["id"] != last["id"] and last["DOI"] == DOI
    for row, item in zip(expected["bibliography"], [first, checked, last], strict=True):
        assert export({**row, "plan_id": "another", "id": "test-another"})[0]["id"] == item["id"]
        assert item["id"] == export(row, kind="references" if row is strict else "candidates")[0]["id"]


@pytest.mark.parametrize("kind", KINDS)
def test_importing_exported_csl_starts_as_unverified_local_metadata(kind):
    records = (
        [verified()]
        if kind == "references"
        else [
            normalize(EXAMPLE)[0],
            normalize({**EXAMPLE, "date": "2024-09", "title": "No corrections", "doi": DOI})[0],
        ]
    )
    data = export_csl(records, kind=kind)
    result = bibliography.parse(data.decode("utf-8"), format="csl-json")
    assert not result["skipped"] and result["source"] == "import"
    imported = normalize(*result["records"])
    assert not export_csl(imported, kind="references")
    assert all(
        row["sources"] == ["import"]
        and not row["source_id"]
        and not row["verified"]
        and not row["metadata_verified"]
        and not row["method_verified"]
        and not any(row["eligible"].values())
        for row in imported
    )

    def core(records):
        return {r["id"]: {k: v for k, v in r.items() if k not in {"note", "source"}} for r in records}

    assert core(export(*imported)) == core(json.loads(data))


def test_publisher_and_journal_types_survive_offline_reuse():
    rows = [
        {**EXAMPLE, "title": "测试题名 " + kind, "document_type": kind}
        for kind in ("journal-article", "review", "conference", "book", "thesis", "other")
    ]
    text = export_csl(rows, kind="bibliography").decode()
    imported = bibliography.parse(text)
    assert not imported["skipped"]
    for original, parsed in zip(rows, imported["records"], strict=True):
        assert parsed["document_type"] == original["document_type"]
        assert parsed["journal"] == original["journal"]
        assert parsed["csl_authors"] == NAMES


def test_full_batch_has_portable_stable_ids_with_and_without_dois():
    rows = [
        {
            **EXAMPLE,
            "doi": DOI + f"-{i}" if i % 2 else "",
            "title": f"合成批量导入测试 {i}",
        }
        for i in range(500)
    ]
    data = export_csl(rows, kind="bibliography")
    items = json.loads(data)
    keys = [item["id"] for item in items]
    assert len(set(keys)) == len(items) == 500
    assert [item["id"] for item in export(*reversed(rows))] == keys[::-1]
    imported = bibliography.parse(data.decode("utf-8"))
    assert imported["total"] == 500 and not imported["skipped"]
    assert len(imported["records"]) == 500
