"""Only synthetic local examples. No imported field authorizes a source or programme."""

import json

import pytest

from molweave.bibliography import parse
from molweave.examples import CSL_EXAMPLE

ZH, EN = json.loads(CSL_EXAMPLE)


def _one(**fields):
    return parse(json.dumps([ZH | fields]))["records"][0]


def test_zotero_style_data_names_date_precision_and_metadata_allowlist():
    data = dict(
        ZH,
        id="https://example.invalid/PRIVATE-ITEM",
        language="zh-CN",
        ISSN="0253-3820",
        DOI="https://doi.org/10.99999/TEST-ONLY.04",
        volume=2,
        issue=1,
        number="e5",
        author=[
            {"literal": "示例甲"},
            {"family": "Example", "given": "A."},
            {"literal": "Group, A & B"},
        ],
        title='示例 "ΔE" < 1 & 2 [x] {y} \\ path',
        URL="file:///PRIVATE-ATTACHMENT",
        note="PRIVATE-NOTE",
        rankings={"jcr": ["PRIVATE-Q1"]},
        sources=["builtin"],
        verified=True,
        eligible={"cas": True},
        scie=True,
        custom={"file": "PRIVATE-PATH"},
        country="CN",
        pmcid="PMC0000000",
        author_note="PRIVATE",
    )
    out = parse("\ufeff  " + json.dumps([data, EN], ensure_ascii=False))
    assert out["source"] == "import" and out["format"] == "csl-json"
    assert out["warnings"] and "PRIVATE" not in str(out)
    a, b = out["records"]
    assert a["source"] == "import" and a["source_url"] == a["source_id"] == ""
    assert not any(k in a for k in ("verified", "eligible", "sources", "rankings", "pmcid", "scie"))
    assert a["domestic"] is None and a["country"] == "unknown" and a["language"] == "zh"
    assert a["csl_authors"] == data["author"] and a["authors"] == [
        "示例甲",
        "Example, A.",
        "Group, A & B",
    ]
    assert a["doi"] == "10.99999/test-only.04" and a["issn"] == "0253-3820"
    assert a["title"] == data["title"] and a["article_number"] == "e5" and a["pages"] == "4-9"
    assert a["date"] == "1998-05" and a["volume"] == "2" and a["issue"] == "1"
    assert b["date"] == "1999" and not b["doi"] and not b["pages"] and b["article_number"] == "e001"
    assert _one(issued={"date-parts": [["2000", "02", "29"]]}, id=0)["date"] == "2000-02-29"


@pytest.mark.parametrize(
    "type_name,kind",
    [
        ("article-journal", "journal-article"),
        ("paper-conference", "conference"),
        ("book", "book"),
        ("thesis", "thesis"),
        ("document", "other"),
    ],
)
def test_subset_names_and_containers(type_name, kind):
    r = _one(type=type_name, publisher="示例出版社")
    assert r["document_type"] == kind
    assert r["journal"] == ("示例出版社" if type_name in ("book", "thesis") else ZH["container-title"])


@pytest.mark.parametrize(
    "text",
    [
        "{}",
        json.dumps(ZH),
        '{"items":' + CSL_EXAMPLE + "}",
        "[]",
        "[null]",
        "[{},4]",
        "[[]]",
        "[{}]{}",
        CSL_EXAMPLE + "\nRT Journal Article",
        "\\uFEFF[{}]",
        '[{"id":"x","\\u0069d":"y"}]',
        '[{"author":[{"literal":"甲","literal":"乙"}]}]',
        '[{"ignored":{"x":1,"x":2}}]',
        "[" * 30 + "0" + "]" * 30,
        '[{"unknown":[' + "0," * 160_001 + "0]}]",
        '[{"x":NaN}]',
        '[{"x":1e999}]',
        "TY  - JOUR\nTI  - fake\nER  -\n",
        "[]".ljust(2_000_001),
    ],
)
def test_array_boundaries_and_structural_ambiguity(text):
    with pytest.raises(ValueError):
        parse(text, format="csl-json")


def test_limits_mixed_items_warnings_and_wrong_source():
    mixed = [{**ZH, "type": "software"}, EN, EN, {**ZH, "id": " ", "issued": {}}]
    report = parse(json.dumps(mixed), format="csl-json", source="import")
    assert (report["total"], report["skipped"], len(report["records"])) == (4, 2, 2)
    assert "id 重复" in str(report["warnings"]) and "跳过" in str(report["warnings"])
    assert parse(json.dumps([ZH] * 500))["total"] == 500
    with pytest.raises(ValueError, match="500"):
        parse(json.dumps([ZH] * 501))
    for wrong in [{"source": "cnki"}, {"format": "ris"}, {"format": "bibtex"}, {"source": "vip"}]:
        with pytest.raises(ValueError):
            parse(CSL_EXAMPLE, **wrong)
    for bad in [
        '"id": 1, "id": 2',
        '"foo":{"a":1,"a":1}',
        '"x": Infinity',
        '"x":' + "[" * 16 + "]" * 16,
    ]:
        with pytest.raises(ValueError):
            parse("[" + json.dumps(ZH) + ",{" + bad + "}]")


@pytest.mark.parametrize(
    "change",
    [
        {"id": None},
        {"id": True},
        {"id": ""},
        {"type": ""},
        {"type": "software"},
        {"issued": None},
        {"title": " "},
        {"title": "abc\ud800"},
        {"title": "x" * 601},
        {"title": "\u0000"},
        {"title": "<img src=x onerror=alert(1)>"},
        {"title": "[bad](file:///not-public)"},
        {"title": "https://example.invalid/secret"},
        {"container-title": ["text"]},
        {"page": True},
        {"author": "甲"},
        {"author": ["anonymous"]},
        {"author": [{"literal": "甲"}] * 501},
    ],
)
def test_unsupported_records_are_never_fabricated(change):
    with pytest.raises(ValueError):
        _one(**change)


@pytest.mark.parametrize(
    "parts",
    [
        [[2024, 2, 30]],
        [[2023, 2, 29]],
        [[2025, 0]],
        [[2025, 13]],
        [[2022, 1, 1, 3]],
        [[2020], [2021]],
        [[True]],
        [["1"]],
        [[1998, "May"]],
        [[2025.0]],
        [],
        [{}],
    ],
)
def test_date_validation(parts):
    with pytest.raises(ValueError, match="date-parts"):
        _one(issued={"date-parts": parts})


@pytest.mark.parametrize(
    "name",
    [
        {"literal": "甲", "family": "乙"},
        {"given": "A."},
        {"family": "B", "suffix": "III"},
        {"literal": "et al."},
    ],
)
def test_ambiguous_authors_do_not_produce_a_partial_byline(name):
    row = _one(
        author=[{"family": "Example"}, name], DOI="https://example.invalid/10.1000/X", ISSN="0253-3821"
    )
    assert row["metadata_incomplete"] and not row["authors"] and not row["csl_authors"]
    assert not row["doi"] and not row["issns"]


def test_review_article_round_trip_is_distinct_from_a_review_of_a_work():
    assert _one(genre="Review article")["document_type"] == "review"
    assert _one(genre="Interview")["document_type"] == "journal-article"
    with pytest.raises(ValueError, match="类型"):
        _one(type="review")
