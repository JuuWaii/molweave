"""Synthetic journal records only. No database sample, external library or standing trust."""

import pytest

from molweave.bibliography import decode_text, parse, parse_items, select_items

HEAD = "FN Clarivate Web of Science\nVR 1.0\n"
RECORD = """PT J
AU Zhang, Q
   Zhang, L
   Müller, A
AF Zhang, Qing
   Zhang, Lan
   Müller, Ana
TI 虚构示例：氩原子
   与晶体
SO Example Materials
   Journal
LA Chinese
DT Article
SN 1234-5679
EI 2049-3630
PD DEC 14
PY 2025
VL 08
IS 2
AR 010301
DI 10.5555/DEMO-ONLY-69-A
ER"""
REVIEW = """PT J
AU Díaz, R
TI Fictional study of
   α-Al₂O₃
SO Fictional Journal
DT Review
LA English
PY 2020
VL 07
BP S001
EP S009
ER"""
OTHER = "PT B\nTI OMIT-BOOK\nDT Book\nER"
PRIVATE = """AB THROW-ABSTRACT
   second paragraph THROW
C1 [Zhang, Qing] THROW-ADDRESS
   [Zhang, Lan] THROW-ADDRESS2
EM THROW@example.invalid
CR THROW, A, 2000, V10, DOI 10.5555/THROW
   THROW, B, FICTIONAL, DOI 10.5555/THROW-02
   AU another citation
   DI 10.5555/THROW-03
SC THROW-CLASS
WC THROW-CATEGORY
WE SCIE
DE THROW-KEYWORD
ID THROW-ID
UT WOS:THROW-UT
RP THROW-CORRESPONDENCE
OI THROW-ONLINE-ID
RI THROW-RESEARCHER
DA 2030-12-24
D2 10.5555/THROW-D2
PA THROW-PUBLISHER-ADDRESS
Z9 81234
TC 912347895642
N1 THROW-PRIVATE
L1 file:///THROW-PRIVATE
FX THROW-FUNDING
   /tmp/THROW
DB CNKI"""


def file(*records):
    return HEAD + "\n\n".join(records) + "\n\nEF\n"


def single(record):
    batch = parse_items(file(record))
    assert batch["total"] == 1 and not batch["skipped"]
    assert batch == parse(file(record), format="wos", source="import")
    return batch["records"][0], str(batch["entries"][0]["warnings"])


@pytest.mark.parametrize("newline", ["\r\n", "\n", "\r"])
@pytest.mark.parametrize("encoding", ["utf-8-sig", "utf-8", "utf-16", "gb18030"])
@pytest.mark.parametrize("mode", ["auto", "wos"])
def test_positions_byline_and_original_order(encoding, newline, mode):
    raw = file(RECORD, OTHER, REVIEW)
    text = decode_text(raw.replace("\n", newline).encode(encoding))
    batch = parse_items(text, format=mode)
    assert (batch["format"], batch["source"], batch["total"], batch["skipped"]) == (
        "wos",
        "import",
        3,
        1,
    )
    lines = raw.splitlines()
    assert [(r["index"], r["accepted"]) for r in batch["entries"]] == [(1, True), (2, False), (3, True)]
    for row in batch["entries"]:
        assert lines[row["start_line"] - 1].startswith("PT ")
        assert lines[row["end_line"] - 1] == "ER"
    assert "PT J" in batch["entries"][1]["warnings"][0]
    selected = select_items(batch, [3, 1])
    assert [row["index"] for row in selected["entries"]] == [1, 3]
    a, b = selected["records"]
    assert a["title"] == "虚构示例：氩原子与晶体" and a["journal"] == "Example Materials Journal"
    assert a["authors"] == ["Zhang, Qing", "Zhang, Lan", "Müller, Ana"]
    assert a["print_issn"] == "1234-5679" and a["electronic_issn"] == "2049-3630"
    assert a["issns"] == ["1234-5679", "2049-3630"] and a["language"] == "zh"
    assert a["volume"] == "08" and a["issue"] == "2" and a["date"] == "2025"
    assert a["article_number"] == "010301" and not a["pages"]
    assert a["doi"] == "10.5555/demo-only-69-a"
    assert b["authors"] == ["Díaz, R"] and not b["doi"]
    assert b["document_type"] == "review" and b["title"] == "Fictional study of α-Al₂O₃"
    assert b["pages"] == "S001-S009" and not b["issue"] and b["language"] == "en"
    assert "OMIT" not in str(batch)
    with pytest.raises(ValueError, match="跳过"):
        select_items(batch, [2])


@pytest.mark.parametrize(
    "header",
    [
        "Clarivate Web of Science",
        "Clarivate Analytics Web of Science",
        "Thomson Reuters Web of Science",
        "Thomson Reuters Web of Knowledge",
        "ISI Export Format",
        "Web of Science Core Collection",
    ],
)
def test_known_header_and_padding(header):
    text = "\ufeff\nFN " + header + " \r\nVR 1.0\r\n\r\n" + REVIEW + "  \nEF   "
    result = parse_items(text)
    assert result["entries"][0]["start_line"] == 5


def test_ignored_sections_do_not_contaminate_next_citation():
    one = RECORD.replace("SN ", PRIVATE + "\nSN ")
    raw = file(one, REVIEW.replace("AU Díaz, R", PRIVATE))
    view = parse_items(raw)
    assert "THROW" not in str(view) and "912347895642" not in str(view)
    a, b = view["records"]
    assert a["source"] == "import" and a["source_url"] == a["source_id"] == ""
    assert not a["classifications"] and not a["keywords"] and a["doi"].endswith("69-a")
    assert not b["authors"] and b["metadata_incomplete"] and not b["doi"]
    assert not ({"scie", "jcr", "cas", "method_verified", "abstract", "cited_references"} & a.keys())


@pytest.mark.parametrize(
    ("replace", "warning"),
    [
        ("PT J\n", "PT J"),
        ("TI OMIT\n", "TI"),
        ("SO OMIT\n", "SO"),
        ("DI 10.5555/OTHER\n", "DI"),
        ("PY 2000\n", "PY"),
        ("SN 2049-3630\n", "SN"),
        ("EI 1234-5679\n", "EI"),
        ("DT Review\n", "DT"),
        ("VL 20\n", "VL"),
        ("IS 01\n", "IS"),
        ("CA Team OMIT\n", "团体"),
        ("GP Institute OMIT\n", "机构"),
        ("CA\n   Contributors OMIT\n", "团体"),
        ("AU Example Materials Society\n", "机构"),
        ("CT OMIT\n", "会议"),
        ("MA OMIT\n", "会议"),
        ("AU Example Collaboration\n", "团体"),
        ("AU OMIT; Test, Two\n", "姓名"),
        ("AU Anonymous\n", "匿名"),
        ("AR 200\n", "AR"),
    ],
)
def test_conflicts_and_unsupported_are_not_imported(replace, warning):
    bad = RECORD.replace("ER", replace + "ER")
    if replace == "PT J\n":
        with pytest.raises(ValueError, match="行"):
            parse_items(file(REVIEW, bad))
        return
    b = parse_items(file(bad, REVIEW))
    assert b["skipped"] == 1 and warning in str(b["entries"][0]["warnings"])
    assert "OMIT" not in str(b)
    assert b["records"][0]["authors"] == ["Díaz, R"]


@pytest.mark.parametrize(
    ("before", "after", "reason"),
    [
        ("DT Review", "DT Article; Proceedings Paper", "会议"),
        ("DT Review", "DT Meeting Abstract", "DT"),
        ("DT Review", "DT Correction", "DT"),
        ("DT Review", "DT Retracted Publication", "DT"),
        ("DT Review", "DT Article; Book Chapter", "DT"),
        ("DT Review", "", "DT"),
        ("PY 2020", "EY 2020\nEA AUG 2021\nPD MAY\nDA 2022-08-09", "PY"),
        ("PY 2020", "PY 2020-02-04", "PY"),
        ("SO Fictional Journal", "JI Alt. Title", "载体"),
        ("TI Fictional study of\n   α-Al₂O₃", "AB abstract", "题名"),
    ],
)
def test_inapplicable_or_missing_can_be_inspected(before, after, reason):
    result = parse_items(file(REVIEW.replace(before, after)))
    assert not result["records"] and reason in str(result["entries"][0]["warnings"])


@pytest.mark.parametrize(
    "replacement",
    [
        "AF Zhang, Qing\n   Zhang, Lan",
        "AF Zhang, Lan\n   Zhang, Qing\n   Müller, Ana",
        "AF Zhang, Qing\n   Wang, Lan\n   Müller, Ana",
    ],
)
def test_missing_or_reordered_full_names_use_whole_au(replacement):
    a, warning = single(RECORD.replace("AF Zhang, Qing\n   Zhang, Lan\n   Müller, Ana", replacement))
    assert a["authors"] == ["Zhang, Q", "Zhang, L", "Müller, A"]
    assert "AF" in warning and "不拼接" in warning


def test_more_names_no_author_omission_and_same_surname():
    a, warning = single(RECORD.replace("   Müller, A\n", ""))
    assert a["metadata_incomplete"] and len(a["authors"]) == 2 and "AF" in warning
    a, warning = single(REVIEW.replace("AU Díaz, R", "AF Díaz, Raúl"))
    assert a["authors"] == ["Díaz, Raúl"] and "AF" in warning
    a, warning = single(REVIEW.replace("AU Díaz, R", "AU Díaz, R\n   et al."))
    assert a["metadata_incomplete"] and a["authors"] == ["Díaz, R"]
    a, warning = single(REVIEW.replace("AU Díaz, R", "AU 张, 伟\n   张, 伟"))
    assert a["authors"] == ["张, 伟", "张, 伟"] and "同名" in warning


def test_shared_initials_do_not_collapse_distinct_authors():
    text = RECORD.replace("Zhang, L\n", "Zhang, Q\n").replace("Zhang, Lan", "Zhang, Qiu")
    row, why = single(text)
    assert row["authors"] == ["Zhang, Qing", "Zhang, Qiu", "Müller, Ana"]
    assert "重复缩写" in why and not row["metadata_incomplete"]


def test_publication_year_early_access_locators_and_serials():
    a, why = single(
        RECORD.replace("DT Article", "DT Article; Early Access\nEA JAN 2022\nEY 2022\nDA 2026-03-14")
    )
    assert a["date"] == "2025" and a["year"] == 2025 and "Early Access" in why
    a, why = single(REVIEW.replace("BP S001\nEP S009", "BP 0003\nEP 0003"))
    assert a["pages"] == "0003" and "单页" in why and not a["article_number"]
    a, why = single(REVIEW.replace("BP S001\nEP S009", "BP 003\nEP 001"))
    assert not a["pages"] and "BP" in why
    a, why = single(REVIEW.replace("BP S001\n", ""))
    assert not a["pages"] and "EP" in why
    a, why = single(REVIEW.replace("BP S001", "BP S001-S005"))
    assert not a["pages"] and "BP" in why
    a, why = single(RECORD.replace("AR 010301", "AR UNKNOWNSTRING"))
    assert not a["article_number"] and "AR" in why
    a, why = single(RECORD.replace("EI 2049-3630", "EI 12345679"))
    assert a["issns"] == ["1234-5679"] and "同一刊号" in why
    a, why = single(RECORD.replace("SN 1234-5679", "SN 1004423x"))
    assert a["print_issn"] == "1004-423X" and a["issns"] == ["1004-423X", "2049-3630"]


@pytest.mark.parametrize(
    "code", ["0000-0000", "ISSN 1234-5679", "1234-5670", "1000-3290 #redacted", "12345679x"]
)
def test_invalid_issn_no_substring_recovery(code):
    a, why = single(RECORD.replace("1234-5679", code))
    assert not a["print_issn"] and a["issns"] == ["2049-3630"] and "SN" in why


@pytest.mark.parametrize(
    "fake",
    ["not a DOI", "file:///OMIT", "10.5555/OMIT?key=123", "10.5555/../OMIT", "10.5555/OMIT 10.5555/b"],
)
def test_bad_identifier_does_not_borrow_a_reference(fake):
    row, why = single(RECORD.replace("10.5555/DEMO-ONLY-69-A", fake).replace("AR ", PRIVATE + "\nAR "))
    assert not row["doi"] and "DOI" in why and "OMIT" not in str(row) + why


@pytest.mark.parametrize(
    "fake",
    [
        "https://example.invalid/OMIT",
        "OMIT@example.invalid",
        "file:///OMIT",
        "/tmp/OMIT",
        r"C:\OMIT",
        "<img src=OMIT>",
        "token=OMIT",
    ],
)
def test_unsafe_metadata_never_enter_even_the_direct_parser(fake):
    for parser in (parse, parse_items):
        view = parser(file(REVIEW.replace("Fictional study of", fake)))
        assert view["skipped"] == 1 and "OMIT" not in str(view)


@pytest.mark.parametrize(
    "bad",
    [
        HEAD,
        HEAD + "EF",
        HEAD + RECORD,
        HEAD + REVIEW[:-2] + "\nEF",
        HEAD + REVIEW + "\nER\nEF",
        HEAD + "   xyz\n" + RECORD + "\nEF",
        file(RECORD) + "\nEF\n",
        file(REVIEW) + file(RECORD),
        file(RECORD).replace("   Müller", "  Müller"),
        file(RECORD).replace("   Müller", "\tMüller"),
        file(RECORD).replace("   与晶体", "   CR leaked citation"),
        file(RECORD).replace("VR 1.0", "VR 2.0"),
        file(RECORD).replace("   与晶体", "   file:///OMIT"),
        file(RECORD).replace("   与晶体", "   路径: /tmp/DEMO"),
        file(RECORD).replace("PT J", "PT J\n   orphan"),
        file(RECORD).replace("TI ", "TI\t"),
        file(RECORD).replace("TI ", "TI  - "),
        file(RECORD).replace("   与晶体", "   N1 PRIVATE"),
        file(RECORD).replace("   与晶体", "   L1 ATTACHMENT"),
        file(RECORD).replace("SO ", " SO "),
        file(RECORD).replace("\nER", "\nER extra"),
        file(RECORD).replace("TI ", "TY  - JOUR\nTI "),
        file(REVIEW) + "TY  - JOUR\nTI  - more\n",
        file(REVIEW).replace("FN Clarivate Web of Science", "FN Invalid"),
        REVIEW + "\nEF",
        "PT\tAU\tTI\tSO\tPY\nJ\tDoe\tExample\tMaterial\t2019",
        "TS=(alumina) AND PY=2020",
        "VR 1.0\n" + RECORD + "\nEF",
    ],
)
@pytest.mark.parametrize("kind", ["wos", "auto"])
def test_malformed_files_never_salvage_prefix_or_fall_back(bad, kind):
    with pytest.raises(ValueError):
        parse_items(bad, format=kind)


@pytest.mark.parametrize(
    "kind", ["ris", "endnote", "refworks", "bibtex", "noteexpress", "gb-journal", "csl-json"]
)
def test_do_not_route_to_another_format(kind):
    with pytest.raises(ValueError):
        parse_items(file(RECORD), format=kind)


@pytest.mark.parametrize("source", ["wanfang", "vip", "cnki"])
def test_do_not_claim_domestic_source(source):
    with pytest.raises(ValueError):
        parse_items(file(RECORD), source=source)


def test_caps_and_long_discarded_fields():
    ignored = REVIEW.replace("SO ", "CR Unused\n" + "   DOI 10.5555/OMIT\n" * 12000 + "SO ")
    assert single(ignored)[0]["title"] == "Fictional study of α-Al₂O₃"
    raw = file(*([OTHER] * 499), REVIEW)
    b = parse_items(raw)
    assert b["total"] == 500 and b["skipped"] == 499
    assert select_items(b, [500])["records"][0]["title"] == "Fictional study of α-Al₂O₃"
    with pytest.raises(ValueError, match="500"):
        parse_items(file(*([OTHER] * 500), REVIEW))
    with pytest.raises(ValueError, match="2048|2,048"):
        parse_items(file(REVIEW.replace("   α-Al₂O₃", "   x\n" * 2048)))
    with pytest.raises(ValueError, match="200 万"):
        parse_items(file(REVIEW) + " " * 2_000_000)
    for bad in (
        REVIEW.replace("α-Al₂O₃", "x" * 601),
        REVIEW.replace("AU Díaz, R", "AU D, E\n" + "   C, H\n" * 500),
    ):
        assert parse_items(file(bad, REVIEW))["skipped"] == 1
