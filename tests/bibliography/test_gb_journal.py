"""Synthetic, inert citation text. No resolver, publication or download is consulted."""

import json

import pytest

from molweave import bibliography, literature
from molweave.bibliography import parse

EXAMPLE = """[2] 示例甲, 示例乙. 水二聚体的几何测量（虚构示例，请勿引用）[J].
示例学刊, 1997, 2(1): 4-9.
[5] 示例丙，等．锂离子与醚的相互作用（虚构示例，请勿引用）［J］．示例学刊，1998，3（2）：10-15．
[8] EXAMPLE A. Reading molecular geometries (synthetic example, do not cite)[J]. Synthetic Examples, 1999, 4(3): 21-25.
[9] 示例丁. 材料练习手册（虚构示例，请勿引用）[M]. 示例出版社, 2000."""
ONE = "示例甲. 虚构材料测试[J]. 示例学刊, 1997, 03(1): 4-9."
DOI = "10.99999/test.synthetic.41"
KIND = "gb-journal"


@pytest.mark.parametrize("fmt", ["auto", KIND])
@pytest.mark.parametrize("encoding", ["utf-8-sig", "gb18030"])
def test_demo_original_positions_truncation_and_untrusted_metadata(fmt, encoding):
    data = bibliography.decode_text(EXAMPLE.replace("\n", "\r\n").encode(encoding))
    result = parse(data, format=fmt)
    assert result["format"] == KIND and result["source"] == "import"
    assert (result["total"], result["skipped"]) == (4, 1)
    assert [
        (x["number"], x["start_line"], x["end_line"], x["accepted"]) for x in result["entries"]
    ] == [("2", 1, 2, True), ("5", 3, 3, True), ("8", 4, 4, True), ("9", 5, 5, False)]
    assert all(x["warnings"] for x in result["entries"])
    assert "省略" in str(result["entries"][1]) and "无 DOI" in str(result["entries"][0])
    assert "[9]" in str(result["warnings"]) and "跳过" in str(result["warnings"])
    a, b, c = result["records"]
    assert a["authors"] == ["示例甲", "示例乙"] and a["pages"] == "4-9"
    assert b["authors"] == ["示例丙"] and b["metadata_incomplete"] and "authors" in b["missing_fields"]
    assert c["authors"] == ["EXAMPLE A"] and c["year"] == 1999
    for row in (a, b, c):
        assert row["import_format"] == KIND and row["document_type"] == "journal-article"
        assert row["date"] == str(row["year"]) and row["domestic"] is None
        assert row["source"] == "import" and row["source_id"] == row["source_url"] == ""
        assert row["country"] == row["language"] == "unknown" and not row["classifications"]
        assert not {"eligible", "verified", "scie", "methods", "jcr", "cas", "rankings"} & row.keys()


def test_multiline_fullwidth_preserves_chemical_symbols_and_title_punctuation():
    title = "Li₀.₅CoO₂ 与 [Fe(CN)₆]³⁻. H₂O？结构（虚构）"
    result = parse(
        "\n［ ００７ ］ 示例甲、示例乙。Li₀.₅CoO₂ 与 [Fe(CN)₆]³⁻. H₂O？结\n"
        " 构（虚构）［Ｊ／ＯＬ］．\n 示例学刊， １９９９ ， ０７ （ ０１ ）： １１ – １３"
        "［２００２-０１-０１］．\n DOI： https://doi.org/10.99999/TEST.synthetic.41．\n"
    )
    assert result["total"] == 1
    entry = result["entries"][0]
    assert (entry["number"], entry["start_line"], entry["end_line"]) == ("007", 2, 5)
    a = result["records"][0]
    assert a["title"] == title and a["authors"] == ["示例甲", "示例乙"] and a["doi"] == DOI
    assert (a["year"], a["volume"], a["issue"], a["pages"]) == (1999, "07", "01", "11-13")
    assert "访问日期" in str(entry["warnings"])


def test_mixed_numbered_and_single_line_references_and_initials_in_title():
    a = "EXAMPLE A, SAMPLE B C. Does CO₂ bind? Part II. X.Y. structures[J]. J. Test. Chem., 1997, 3(4): e112."
    b = "示例丙. Zn0.5Cu0.5O 吸附实验（虚构）[J]. 示例期刊, 1998, (5): 19—21."
    report = parse("\n".join([a, b, "[33] " + ONE, a, "【５１】" + b]))
    assert [r["number"] for r in report["entries"]] == ["", "", "33", "", "51"]
    assert [r["start_line"] for r in report["entries"]] == [1, 2, 3, 4, 5]
    first, second = report["records"][:2]
    assert first["authors"] == ["EXAMPLE A", "SAMPLE B C"]
    assert first["title"] == "Does CO₂ bind? Part II. X.Y. structures"
    assert first["journal"] == "J. Test. Chem." and first["article_number"] == "e112"
    assert second["issue"] == "5" and second["volume"] == "" and second["pages"] == "19-21"


@pytest.mark.parametrize(
    "who,expected",
    [
        ("示例甲等", ["示例甲"]),
        ("示例甲，示例乙，等人", ["示例甲", "示例乙"]),
        ("示例甲，……", ["示例甲"]),
        ("EXAMPLE A, SAMPLE B, et al", ["EXAMPLE A", "SAMPLE B"]),
        ("Example A ET AL", ["Example A"]),
        ("Example A. et al", ["Example A."]),
        ("Example A., Sample B., et al", ["Example A.", "Sample B."]),
        ("等", []),
        ("et al", []),
    ],
)
def test_ellipsis_is_never_a_person_or_a_complete_byline(who, expected):
    report = parse(ONE.replace("示例甲", who))
    row = report["records"][0]
    assert row["metadata_incomplete"] and row["authors"] == expected
    assert "省略" in str(report["entries"][0]) and "authors" in row["missing_fields"]


@pytest.mark.parametrize(
    "byline,names",
    [
        ("Example, J", ["Example, J"]),
        ("Example, J., Sample, N", ["Example, J.", "Sample, N"]),
        ("EXAMPLE J. L., SAMPLE B", ["EXAMPLE J. L.", "SAMPLE B"]),
        ("J. Example", ["J. Example"]),
        ("J.P. Example", ["J.P. Example"]),
        ("J. Example, Z. Sample", ["J. Example", "Z. Sample"]),
        ("A. B. Example, M. P. Sample", ["A. B. Example", "M. P. Sample"]),
        ("示例甲; 示例乙", ["示例甲", "示例乙"]),
    ],
)
def test_name_order_and_unambiguous_initials(byline, names):
    text = f"{byline}. Title of a hypothetical study[J]. J. Example, 2000, 2(4): 1-5."
    row = parse(text)["records"][0]
    assert row["authors"] == names and row["title"] == "Title of a hypothetical study"


def test_missing_and_ambiguous_authors_allow_correction_but_not_export():
    report = parse(ONE.replace("示例甲. ", "") + "\n" + ONE.replace("示例甲", "Example, Alex"))
    assert len(report["records"]) == 2
    for row in report["records"]:
        assert row["metadata_incomplete"] and not row["authors"]
        assert row["title"] == "虚构材料测试"
    assert "缺少作者" in str(report["warnings"]) and "歧义" in str(report["warnings"])


@pytest.mark.parametrize(
    "suffix,expected",
    [
        (", 12(3): 1-4", ("12", "3", "1-4", "")),
        (", (3): 10--11", ("", "3", "10-11", "")),
        ("(6): E22-E26", ("", "6", "E22-E26", "")),
        (", 14(02): 文章号 006724", ("14", "02", "", "006724")),
        (", 2(1): Article No. 1122", ("2", "1", "", "1122")),
        (": e1234567", ("", "", "", "e1234567")),
        (": p. 22", ("", "", "22", "")),
        (", 23: 67", ("", "", "", "")),
        (", 13(2): 099931", ("13", "2", "", "")),
        ("", ("", "", "", "")),
    ],
)
def test_locators_and_ambiguous_numeric_values(suffix, expected):
    result = parse(ONE.split("1997")[0] + "1997" + suffix + ".")
    row = result["records"][0]
    assert tuple(row[k] for k in ("volume", "issue", "pages", "article_number")) == expected
    if not any(expected[2:]):
        assert "pages" in row["missing_fields"] and "页码" in str(result["entries"])


@pytest.mark.parametrize(
    "suffix",
    [
        "DOI：10.99999/TEST.SYNTHETIC.41。",
        "doi: " + DOI,
        " https://doi.org/" + DOI + ".",
        "DOI: http://dx.doi.org/" + DOI,
        DOI + ".",
    ],
)
def test_transferable_doi_always_passes_local_followup_policy(suffix):
    row = parse("[1]" + ONE + suffix)["records"][0]
    assert row["doi"] == DOI and row["source_url"] == ""
    assert literature.preview_dois([row["doi"]])["dois"] == [DOI]


@pytest.mark.parametrize(
    "tail",
    [
        "DOI:10.99999/one. DOI: 10.99999/two",
        "DOI: 10.99999/bad/../synthetic",
        "DOI: 10.99999/Users/SYNTHETIC",
        "DOI: 10.99999/bearer-SYNTHETIC",
        "DOI: https://doi.org/10.99999/SYNTHETIC?token=test",
        "https://example.invalid/?doi=10.99999/SYNTHETIC",
        "https://doi.org.invalid/10.99999/SYNTHETIC",
        "file:///SYNTHETIC/10.99999/example",
        "javascript:alert(SYNTHETIC)",
        "DOI:10.99999/test.10.99999/SYNTHETIC",
        "DOI: 10.99999/unterminated(SYNTHETIC.",
        "DOI: 10.99999/SYNTHETIC-\nwrapped",
        "SCIE=true JCR:Q1 CAS:1 verified=true SYNTHETIC",
    ],
)
def test_do_not_echo_or_forward_unknown_tail_fields(tail):
    result = parse("[3] " + ONE + " " + tail)
    assert len(result["records"]) == 1
    assert not result["records"][0]["doi"] and "SYNTHETIC" not in str(result)
    assert "无 DOI" in str(result["warnings"])


@pytest.mark.parametrize("tag", ["[M]", "[C]", "[C/OL]", "[J/XX]", "[N]", "[D]", "[EB/OL]", ""])
def test_non_journal_and_incomplete_numbered_items_do_not_bleed_into_good_ones(tag):
    report = parse(
        f"[10] 模拟甲. 不支持的条目{tag}. 示例, 1999.\n"
        "[12] 题录缺少年份[J]. 示例刊物\n" + ONE + "\n[93] 示例丙. 另一条[J]. 例刊, 1998."
    )
    assert report["total"] == 4 and report["skipped"] == 2
    assert [e["accepted"] for e in report["entries"]] == [False, False, True, True]
    assert [r["title"] for r in report["records"]] == ["虚构材料测试", "另一条"]


@pytest.mark.parametrize(
    "bad",
    [
        "甲. 专著[M]. 示例, 1980.",
        "甲. 冲突[M] 序言[J]. 示例, 1980.",
        "甲. 无刊名[J]. , 1980.",
        "甲. 无年份[J]. 期刊.",
        "甲. 冲突年份[J]. 期刊, 1999, 2000.",
        "甲. [J]. 示例, 1999.",
        "甲. <script>SYNTHETIC</script>[J]. 示例, 1999.",
        "甲. 测试[J]. https://example.invalid/SYNTHETIC, 1999.",
        "SYNTHETIC@example.invalid. 题名[J]. 示例, 1999.",
        "甲. 测试[J]. 示例, 1999. 乙. 另一篇[J]. 示例, 2000.",
        "甲. " + "长" * 601 + "[J]. 示例, 1999.",
        "甲. " + "9." * 7000 + "[J]. 示例, 1999.",
    ],
)
def test_zero_accepted_is_an_explained_preview_without_input_echo(bad):
    result = parse("[31] " + bad)
    assert result["skipped"] == result["total"] == 1 and not result["records"]
    assert result["entries"][0]["warnings"] and "SYNTHETIC" not in str(result)


@pytest.mark.parametrize("fmt", ["auto", KIND])
@pytest.mark.parametrize(
    "suspicious",
    [
        "[]",
        "[3]",
        "[3,2]",
        "[3, " + ONE,
        "[3]\n" + ONE,
        '[{"title":"' + ONE + '"}]',
        '[{"title":"' + ONE,
        '[3]{"title":"' + ONE,
        '[3] "title": "' + ONE,
        '{"title":"' + ONE,
        '["' + ONE + '"]',
        "[\n[3] " + ONE + "\n]",
        '[[{"title":"' + ONE,
        "[4] " + ONE + '\n{"id":true}',
    ],
)
def test_broken_or_non_csl_json_does_not_fall_back_to_citations(suspicious, fmt):
    with pytest.raises(ValueError):
        parse(suspicious, format=fmt)


def test_tagged_and_table_first_lines_stay_in_their_own_parser():
    assert parse("T1 期刊[J]测试\nJF 示例\nYR 1997")["format"] == "refworks"
    assert parse("题名: 期刊[J]测试\n期刊: 示例\n年份: 1996")["format"] == "noteexpress"
    assert parse("RT Journal Article\nT1 " + ONE + "\nJF 示例\nYR 1998")["format"] == "refworks"
    assert parse("TY  - JOUR\nTI  - " + ONE + "\nJF  - 示例\nPY  - 1999")["format"] == "ris"
    assert parse("题名,期刊,年份\n" + "示例[J],学刊,1999")["format"] == "noteexpress"
    with pytest.raises(ValueError, match="分开"):
        parse("[1] " + ONE + "\nTY  - JOUR\nPY  - 1999")
    with pytest.raises(ValueError):
        parse(ONE, format="csl-json")
    with pytest.raises(ValueError):
        parse("[1] " + ONE + "\nTY  - JOUR\nTI  - 混合\nJF  - 示例\nPY  - 1999", format="ris")
    with pytest.raises(ValueError):
        parse("普通无标记文字", format=KIND)
    for source in ("cnki", "vip", "wanfang"):
        with pytest.raises(ValueError, match="本地导入"):
            parse(ONE, source=source)


def test_batch_and_line_limits_include_skipped_rows():
    s = "\n".join(f"[{i}] " + ONE for i in range(1, 501))
    report = parse(s)
    assert report["total"] == len(report["records"]) == 500
    assert len(report["warnings"]) == 1 and "500" in report["warnings"][0]
    with pytest.raises(ValueError, match="500"):
        parse(s + "\n[501] 其他文献[M].")
    with pytest.raises(ValueError, match="200 万"):
        parse(s + "9" * 2_000_001)
    report = parse("[999] " + "x" * 1_990_000 + "\n" + ONE)
    assert report["skipped"] == 1 and report["entries"][1]["accepted"]
    assert len(str(report)) < 3000


def test_ordinary_roundtrip_only_and_no_silent_deduplication(tmp_path):
    result = parse(
        f"[17] {ONE} DOI: {DOI}.\n[31] {ONE} https://doi.org/{DOI}.\n"
        + EXAMPLE.splitlines()[2]
        + "\n"
        + EXAMPLE.splitlines()[3]
    )
    assert result["total"] == len(result["records"]) == 4
    rows = literature.normalize_references(result["records"], {"id": "fixture"}, source="import")
    assert len(rows) == 3 and all(not r["verified"] and not any(r["eligible"].values()) for r in rows)
    ordinary = [r for r in rows if r["bibliography_exportable"]]
    assert len(ordinary) == 2 and sum(not r["doi"] for r in ordinary) == 1
    assert not literature.export_csl(rows, kind="references")
    assert len(literature.export_bibliography(ordinary, tmp_path)["files"]) == 2
    csl = literature.export_csl(ordinary, kind="bibliography")
    assert all("literal" in article["author"][0] for article in json.loads(csl))
    for data in (
        csl,
        (tmp_path / "bibliography.ris").read_bytes(),
        (tmp_path / "bibliography.enw").read_bytes(),
    ):
        back = parse(bibliography.decode_text(data))["records"]
        for raw, reread in zip(
            sorted(ordinary, key=lambda v: v["year"]),
            sorted(back, key=lambda v: v["year"]),
            strict=True,
        ):
            for key in (
                "title",
                "journal",
                "year",
                "authors",
                "doi",
                "volume",
                "issue",
                "pages",
                "document_type",
            ):
                assert reread[key] == raw[key]


def test_authorless_english_sentences_do_not_create_an_unmarked_byline():
    report = parse(
        "[3] Experimental structures. Part I[J]. Synthetic Journal, 1995.\n"
        "[4] Example Author. Test design[J]. Synthetic Journal, 1996."
    )
    a, b = report["records"]
    assert (
        a["metadata_incomplete"]
        and not a["authors"]
        and a["title"] == "Experimental structures. Part I"
    )
    assert b["authors"] == ["Example Author"] and b["title"] == "Test design"
    assert all("分隔点" in str(e["warnings"]) for e in report["entries"])


@pytest.mark.parametrize("broken", ["示例丙. 专著, 1995", "不完整", "示例甲. 另一篇[C]. 论文集, 1998"])
def test_incomplete_predecessor_cannot_supply_an_author_to_a_fresh_title(broken):
    report = parse("[7] " + broken + "\n无署名的示例文章[J]. 示例, 1996.")
    assert len(report["entries"]) == 2 and report["skipped"] == 1
    item = report["records"][0]
    assert item["title"] == "无署名的示例文章" and not item["authors"]
    assert report["entries"][1]["number"] == ""


def test_wrapped_titles_and_mixed_author_names_keep_their_own_boundaries():
    report = parse(
        "[3] 示例甲. 规律与\n性质的\n举例[J]. 示例, 1998.\n"
        "[4] 示例乙. 未完成\n"
        "示例丙, Example A. 薄膜[J]. 示例, 1999.\n"
        "[6] 示例丁. 分子\n结构含 X. Y. 缩写[J]. 示例, 1990."
    )
    assert [r["title"] for r in report["records"]] == [
        "规律与性质的举例",
        "薄膜",
        "分子结构含 X. Y. 缩写",
    ]
    assert report["records"][1]["authors"] == ["示例丙", "Example A"]
    assert report["entries"][0]["end_line"] == 3 and not report["entries"][1]["accepted"]


def test_unmarked_trailing_book_cannot_swallow_an_explicit_doi():
    report = parse("[7] " + ONE + " DOI:" + DOI + ".\n示例乙. 无标志专著, 1995.")
    assert report["skipped"] == 1 and report["records"][0]["doi"] == DOI
    assert report["entries"][0]["end_line"] == 1


@pytest.mark.parametrize("value", ["010301", "０３３１０１", "123"])
def test_digits_prompt_for_either_locator_only_at_preview(value):
    text = ONE.replace("4-9.", value + ".")
    result = parse(text)
    number = "".join(str(int(c)) for c in value)
    (row,) = result["records"]
    assert row["pages"] == row["article_number"] == ""
    assert number not in str(result["warnings"])
    (entry,) = result["entries"]
    for label, field in [("页码", "pages"), ("文章号", "article_number")]:
        suggestion = label + " " + number
        assert suggestion in str(entry["warnings"])
        (fixed,) = parse(text.replace(value + ".", suggestion + "."))["records"]
        assert (
            fixed[field] == number
            and fixed["pages" if field == "article_number" else "article_number"] == ""
        )


def test_untrusted_or_oversized_locator_does_not_enter_correction_hint():
    for token in ("0123456789012", "123 /NOTE-TEST", "445TEST", "010301#X"):
        result = parse(ONE.replace("4-9.", token + "."))
        assert token not in str(result)
        assert "请核对原刊" not in str(result)
