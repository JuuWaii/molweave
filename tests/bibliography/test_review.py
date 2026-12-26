"""Synthetic, offline import review. Original positions survive gaps and subset selection."""

import json
from copy import deepcopy

import pytest

from molweave import literature
from molweave.bibliography import decode_text, parse, parse_items, select_items

ENTRY = {"index", "number", "start_line", "end_line", "accepted", "warnings"}
BATCH = {"records", "entries", "total", "skipped", "source", "format", "warnings"}
DOI = "10.99999/materials.example"
RIS = """TY  - JOUR
TI  - 层状材料（虚构）
AU  - 宁 魏
JF  - 教学示例
PY  - 2025
SP  - 010301
DO  - 10.99999/materials.example
DB  - CNKI
ER  -
"""
ENW = "%0 Journal Article\n%T 薄膜\n%A 宁 魏\n%J 教学示例\n%D 2025\n%P 010301\n%~ 万方\n"
REFWORKS = "RT Journal Article\nT1 薄膜\nA1 宁 魏\nJF 教学示例\nYR 2025\nOP 010301\nDS CQVIP\n"
NOTE = "{Reference Type}: Journal Article\n{Title}: 薄膜\n{Author}: 宁 魏\n{Journal}: 教学示例\n{Year}: 2025\n{Pages}: 010301\n"
BIB = "@article{sample, title={薄膜},\n author={宁 魏}, journal={教学示例},\n year=2025, pages={010301}}\n"
CSL = {
    "id": "item",
    "type": "article-journal",
    "title": "薄膜",
    "container-title": "教学示例",
    "issued": {"date-parts": [[2025, 4]]},
    "author": [{"literal": "宁 魏"}],
    "page": "010301",
}
GB = "[008] 宁 魏. 薄膜[J].\n教学示例, 2025, 2(1): 010301.\n"


def array(*records):
    return json.dumps(records, ensure_ascii=False)


CASES = [
    ("ris", RIS, "TY  - JOUR\nTI  - 未填写年份\nER  -\n", 9, 3, "cnki"),
    ("endnote", ENW, "%0 Journal Article\n%T 未填写年份\n", 7, 2, "wanfang"),
    ("refworks", REFWORKS, "RT Journal Article\nT1 未填写年份\n", 7, 2, "vip"),
    ("noteexpress", NOTE, "{Reference Type}: Journal Article\n{Title}: 未填写年份\n", 6, 2, "import"),
    ("bibtex", BIB, "@article{bad, title={未填写年份}}\n", 3, 1, "import"),
    ("gb-journal", GB, "[31] 示例. 教学手册[M]. 示例, 2025.\n", 2, 1, "import"),
    ("csl-json", array(CSL), array({"id": "bad"}), 1, 1, "import"),
]


def sample(fmt, good, bad):
    if fmt == "csl-json":
        return "\n[\n" + ",\n\n".join([s[1:-1] for s in (good, bad, good)]) + "\n]"
    return f"\n\n{good}\n{bad}\n{good}"


@pytest.mark.parametrize(("fmt", "good", "bad", "n", "m", "source"), CASES)
@pytest.mark.parametrize("encoding", ["utf-8-sig", "gb18030"])
@pytest.mark.parametrize("explicit", [True, False])
def test_all_formats_map_physical_lines_and_keep_input_order(
    fmt, good, bad, n, m, source, encoding, explicit
):
    text = decode_text(sample(fmt, good, bad).replace("\n", "\r\n").encode(encoding))
    batch = parse_items(text, format=fmt if explicit else "auto")
    assert batch.keys() == BATCH and batch["source"] == source and batch["format"] == fmt
    assert batch["total"] == 3 and batch["skipped"] == 1 and len(batch["records"]) == 2
    assert all(e.keys() == ENTRY for e in batch["entries"])
    assert [(e["index"], e["start_line"], e["end_line"], e["accepted"]) for e in batch["entries"]] == [
        (1, 3, 2 + n, True),
        (2, 4 + n, 3 + n + m, False),
        (3, 5 + n + m, 4 + 2 * n + m, True),
    ]
    first, skipped, last = batch["entries"]
    assert first["number"] == last["number"] == ("008" if fmt == "gb-journal" else "")
    assert skipped["warnings"] and all("中文姓名" in str(e["warnings"]) for e in (first, last))
    assert all("文章号" in str(e["warnings"]) for e in (first, last))
    legacy = parse(text)
    assert [dict(r, source_id="", source_url="") for r in legacy["records"]] == batch["records"]
    assert ("entries" in legacy) == (fmt == "gb-journal")
    assert all(r["authors"] == ["宁 魏"] and not r["article_number"] for r in batch["records"])
    assert all(r["pages"] == ("" if fmt == "gb-journal" else "010301") for r in batch["records"])
    before = deepcopy(batch)
    chosen = select_items(batch, [3, 1])
    assert before == batch
    assert chosen.keys() == BATCH and chosen["source"] == source
    assert chosen["total"] == 2 and chosen["skipped"] == 0
    assert [item["index"] for item in chosen["entries"]] == [1, 3]
    assert chosen["records"] == batch["records"] and "已跳过" not in str(chosen["warnings"])
    assert "010301" not in str(chosen["warnings"])
    chosen["entries"][0]["warnings"].append("do not copy")
    chosen["records"][0]["authors"].clear()
    assert batch == before
    with pytest.raises(ValueError):
        select_items(batch, [1, 2])


@pytest.mark.parametrize(("fmt", "good", "bad", "_n", "_m", "_source"), CASES)
def test_all_skipped_is_read_only_and_legacy_behaviour_is_unchanged(fmt, good, bad, _n, _m, _source):
    batch = parse_items(bad, format=fmt)
    assert not batch["records"] and batch["total"] == batch["skipped"] == 1
    assert not batch["entries"][0]["accepted"] and batch["entries"][0]["warnings"]
    with pytest.raises(ValueError):
        select_items(batch, [1])
    if fmt != "gb-journal":
        with pytest.raises(ValueError):
            parse(bad, format=fmt)


@pytest.mark.parametrize(
    "value",
    [
        None,
        (),
        True,
        False,
        "1",
        1,
        [],
        [True],
        [False],
        [1, True],
        [1.0],
        ["1"],
        [None],
        [0],
        [-1],
        [3],
        [1, 1],
        [2, 2],
        [{}],
        [[]],
        {1},
        [1] * 501,
    ],
)
def test_selection_ids_are_strict_not_line_numbers_or_coercions(value):
    batch = parse_items(GB + GB)
    with pytest.raises(ValueError):
        select_items(batch, value)


def test_protected_skip_excludes_the_matching_original_not_the_next_accepted_row():
    batch = parse_items(GB + GB.replace("薄膜", "另一个材料").replace("010301", "52-58"))
    # In the service this is done by prepare_journal_import before a choice.
    batch["entries"][0].update(accepted=False, warnings=["与受保护题录重复"])
    batch["records"].pop(0)
    batch["skipped"] += 1
    with pytest.raises(ValueError):
        select_items(batch, [1])
    chosen = select_items(batch, [2])
    assert chosen["records"][0]["title"] == "另一个材料"
    assert chosen["entries"][0]["index"] == 2 and "010301" not in str(chosen)


def test_csl_escaped_structure_same_line_and_nested_ignored_objects():
    obj = CSL | {
        "id": "hidden-id",
        "title": 'Surface {A}, "B" and ]} { " [',
        "note": {"hidden": ['{"a":true}']},
    }
    text = "\n[\n" + json.dumps(obj, ensure_ascii=False, indent=2) + ",\n" + array(CSL, CSL)[1:-1] + "]"
    batch = parse_items(text)
    first, second, third = batch["entries"]
    line = text.count("\n") + 1
    assert first["start_line"] == 3 and first["end_line"] == line - 1
    assert (
        second["start_line"] == second["end_line"] == third["start_line"] == third["end_line"] == line
    )
    assert batch["records"][0]["title"] == obj["title"]
    assert "id 重复" in str(third) and "hidden" not in str(batch)
    assert "id 重复" not in str(select_items(batch, [3]))


@pytest.mark.parametrize("sep", [",", "\t"])
def test_table_rows_not_newlines_and_preceding_empty_lines(sep):
    text = '\n \n题名,作者,期刊,年份,备注\n"薄膜\n材料",张甲,教学示例,2025,PRIVATE\n\n,乙某,教学示例,2025,IGNORE\n晶体,丙某,另一刊物,2024,\n'
    batch = parse_items(text.replace(",", sep))
    assert [(r["start_line"], r["end_line"]) for r in batch["entries"]] == [(4, 5), (7, 7), (8, 8)]
    assert batch["format"] == "noteexpress" and batch["records"][0]["title"] == "薄膜 材料"
    assert "缺少题名" in str(batch["entries"][1]) and "缺少期刊" not in str(batch["entries"][1])
    assert all(s not in str(batch) for s in ("PRIVATE", "IGNORE"))
    assert select_items(batch, [3])["records"][0]["title"] == "晶体"


def test_tagged_continuations_and_incomplete_first_byline_never_spill_to_other_entry():
    text = "作者: 示例甲\n题名: 年份缺失\n刊名: 演示刊\n\n作者: 示例乙\n题名: 第二篇\n  续行\n刊名: 演示刊\n年份: 2000"
    batch = parse_items(text)
    assert [(e["start_line"], e["end_line"], e["accepted"]) for e in batch["entries"]] == [
        (1, 3, False),
        (5, 9, True),
    ]
    assert (
        batch["records"][0]["authors"] == ["示例乙"] and batch["records"][0]["title"] == "第二篇 续行"
    )
    assert "年份" in str(batch["entries"][0]) and "期刊" not in str(batch["entries"][0])


def test_bibtex_comments_and_multiple_records_per_line():
    first = BIB.strip().replace("\n", " ")
    b = parse_items("\n% ignored\n" + first + " " + first + "\n% ignored\n\n" + BIB)
    assert [(e["start_line"], e["end_line"]) for e in b["entries"]] == [(3, 3), (3, 3), (6, 8)]


def test_ordered_subset_recomputes_provider_no_attachment_or_cross_record_notes():
    other = (
        RIS.replace("CNKI", "WanfangData")
        .replace("层状材料", "石墨合成")
        .replace("宁 魏", "示例乙")
        .replace("010301", "2-4")
    )
    text = (
        RIS
        + "TY  - JOUR\nTI  - 缺字段\nER  -\n"
        + other.replace("ER  -", "N1  - PRIVATE\nL1  - file:///PRIVATE\nER  -")
    )
    all_rows = parse_items(text)
    assert all_rows["source"] == "import"
    all_rows["entries"][2]["warnings"].append("与第 1 行重复。PRIVATE")
    chosen = select_items(all_rows, [3])
    assert chosen["source"] == "wanfang" and len(chosen["records"]) == 1
    assert chosen["records"][0]["authors"] == ["示例乙"]
    assert chosen["records"][0]["title"] == "石墨合成（虚构）" and not chosen["warnings"]
    assert all(marker not in str(chosen) for marker in ("PRIVATE", "宁 魏", "010301", "缺字段", "cnki"))
    both = select_items(all_rows, [3, 1])
    assert both["total"] == 2 and both["source"] == "import"
    assert [r["source"] for r in both["records"]] == ["cnki", "wanfang"]
    assert [r["doi"] for r in both["records"]] == [DOI] * 2
    assert not any(
        any(r.get(k) for k in ("eligible", "verified", "scie", "reviewed")) for r in both["records"]
    )


@pytest.mark.parametrize("name", ["甲 乙", "宁 魏", "陈 某某", "胡, 甲", "示例乙;宁 魏", "𠮷 甲"])
def test_split_name_is_only_a_warning_no_reversal(name):
    text = RIS.replace("宁 魏", name)
    batch = parse_items(text)
    assert "拆分" in str(batch["entries"][0])
    assert batch["records"] == parse(text)["records"]
    assert not batch["records"][0]["metadata_incomplete"]


@pytest.mark.parametrize("name", ["示例甲", "甲乙;丙丁", "Example, A", "Example, Demo", "陈甲;李乙"])
def test_no_inference_merely_from_script_or_commas(name):
    batch = parse_items(RIS.replace("宁 魏", name))
    assert "拆分" not in str(batch["entries"][0])
    assert "已核实" not in str(batch["entries"][0])


def test_csl_han_fields_remain_structured_and_no_author_or_truncation_cannot_be_certified(tmp_path):
    authors = [{"family": "宁", "given": "魏"}]
    batch = parse_items(
        array(
            CSL | {"author": authors},
            CSL | {"author": []},
            CSL | {"author": [{"literal": "示例甲 et al."}]},
        )
    )
    assert batch["records"][0]["csl_authors"] == authors and batch["records"][0]["authors"] == [
        "宁, 魏"
    ]
    assert all(r["metadata_incomplete"] for r in batch["records"][1:])
    assert all("缺少作者" in str(entry) for entry in batch["entries"][1:])
    subset = select_items(batch, [1])
    refs = literature.normalize_references(subset["records"], {"id": "demo"}, source=subset["source"])
    assert not refs[0]["verified"] and not any(refs[0]["eligible"].values())
    assert not literature.export_endnote(refs, tmp_path)["files"]
    assert json.loads(literature.export_csl(refs, kind="bibliography"))[0]["author"] == authors


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ("SP  - 010301", "SP  - 123\nEP  - 125"),
        ("SP  - 010301", "C7  - 010301"),
        ("SP  - 010301", "SP  - 4\nC7  - 010301"),
    ],
)
def test_distinguish_page_range_or_explicit_article_field(before, after):
    batch = parse_items(RIS.replace(before, after))
    assert "单个数字" not in str(batch["entries"])
    assert batch["records"] == parse(RIS.replace(before, after))["records"]


@pytest.mark.parametrize(
    "marker",
    [
        "C:\\Users\\PRIVATE",
        "/tmp/PRIVATE",
        "https://example.invalid/PRIVATE",
        "file:///PRIVATE",
        "token=PRIVATE",
        "api_key: PRIVATE",
        "Bearer PRIVATE",
        "a@PRIVATE.test",
        "<img src=PRIVATE>",
    ],
)
def test_sensitive_fields_skipped_without_repeating_content(marker):
    batch = parse_items(RIS.replace("层状材料", marker) + RIS)
    assert batch["skipped"] == 1 and "PRIVATE" not in str(batch)
    assert select_items(batch, [2])["records"][0]["title"] == "层状材料（虚构）"


@pytest.mark.parametrize(
    "bad",
    [
        '[{"id":1,"id":2}]',
        '[{"type":"article-journal"}',
        "[{},2]",
        "[null]",
        '{ "items": [] }',
        RIS + "@article{a,title={bad}}\n",
        RIS + array(CSL),
        RIS + "\nRT Journal Article\n",
        "[{}]\n" + RIS,
        "@string{x={bad}}",
        "@article{a,title={bad}",
        "题名,期刊,年份\n题名,字段不足",
        "任意段落",
        "",
        "  \n",
        RIS + "\u202e",
    ],
)
def test_unsafe_or_structurally_broken_batch_fails_as_a_whole(bad):
    with pytest.raises(ValueError):
        parse_items(bad)


def test_line_limit_choice_ceiling_and_skipped_entry_accounting():
    b = parse_items(RIS * 500)
    picked = select_items(b, list(range(500, 0, -1)))
    assert picked["total"] == 500 and picked["entries"][-1]["index"] == 500
    assert len(picked["warnings"]) == 2 and all("共 500 条" in x for x in picked["warnings"])
    with pytest.raises(ValueError, match="500"):
        parse_items(RIS * 500 + "TY  - JOUR\nER  -\n")
    with pytest.raises(ValueError, match="200 万"):
        parse_items(RIS.ljust(2_000_001))
    assert parse_items(RIS.ljust(2_000_000))["total"] == 1


def test_locators_warnings_retained_without_literal_or_cross_row_references():
    batch = parse_items(GB.replace("008", "402") + GB)
    batch["entries"][1]["warnings"].append("与第 1 行重复，PRIVATE")
    chosen = select_items(batch, [2])
    assert "文章号" in str(chosen["warnings"]) and "010301" not in str(chosen)
    assert "第 2 条" not in str(chosen["warnings"]) and "PRIVATE" not in str(chosen)
    other = RIS.replace("PY  - 2025", "PY  - 2025\nDA  - 2024/05/31/")
    selected = select_items(parse_items(RIS + other), [2])
    assert "年份与日期不一致" in str(selected["warnings"])
    assert selected["records"][0]["date"] == "2025"


@pytest.mark.parametrize("label", ["备注", "附件", "Abstract", "Note", "Path"])
def test_indented_notes_do_not_become_title_continuations(label):
    text = RIS.replace("AU  -", f"    {label}: PRIVATE\n    MORE-PRIVATE\nAU  -")
    batch = parse_items(text)
    assert "PRIVATE" not in str(batch)
    assert batch["records"][0]["title"] == "层状材料（虚构）"


def test_provider_but_no_local_key_attachment_or_private_path_in_review():
    text = RIS.replace("ER  -", "AN  - PRIVATE-ITEM\nUR  - https://kns.cnki.net/PRIVATE\nER  -")
    old = parse(text)
    batch = parse_items(text)
    assert old["records"][0]["source_id"] == "PRIVATE-ITEM"
    assert old["records"][0]["source_url"] == "https://kns.cnki.net/PRIVATE"
    assert batch["records"][0]["source"] == batch["source"] == "cnki"
    assert "PRIVATE" not in str(batch) and "PRIVATE" not in str(select_items(batch, [1]))


def test_skipped_empty_typed_record_still_occupies_its_position():
    batch = parse_items("TY  - \nER  -\n" + RIS)
    assert batch["total"] == 2 and batch["skipped"] == 1
    assert batch["entries"][0]["start_line"] == 1 and batch["entries"][0]["end_line"] == 2
    assert select_items(batch, [2])["records"] == parse(RIS)["records"]


@pytest.mark.parametrize("extra", [GB, GB.replace("[008]", "［０９］").replace("[J]", "［Ｊ］")])
def test_do_not_silently_ignore_different_citation_format_appended_to_ris(extra):
    with pytest.raises(ValueError):
        parse_items(RIS + extra)


def test_empty_author_incomplete_and_date_ambiguity_do_not_correct_or_invent_data():
    batch = parse_items(ENW.replace("宁 魏", "示例甲; 等").replace("2025", "2025-02-31"))
    item = batch["records"][0]
    assert item["authors"] == ["示例甲"] and item["metadata_incomplete"]
    assert item["date"] == "2025" and item["pages"] == "010301"
    assert all(key in str(batch["entries"][0]["warnings"]) for key in ("日期", "署名", "单页"))
    assert "日期" in str(select_items(batch, [1])["warnings"])
