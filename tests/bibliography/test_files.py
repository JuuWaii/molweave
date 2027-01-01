"""Fictional libraries, no publisher data or external bibliography manager required."""

from __future__ import annotations

import json
from itertools import product

import pytest

from molweave import bib_files as files
from molweave.bibliography import decode_text, delivery

FORMATS = ("ris", "endnote", "csl-json")
DEMO = files.exercise()
ORIGINAL = DEMO["baseline"]
EDITED = DEMO["received"]


def check(left, right):
    return files.process(
        json.dumps(
            {
                "baseline": {"format": "auto", "text": left},
                "received": {"format": "auto", "text": right},
                "confirmed": True,
            },
            ensure_ascii=False,
        ).encode(),
        files.CHECK,
        b"test-process",
    )


def indexes(row, side):
    return [item["index"] for item in row[side]]


def positions(result):
    for side in ("baseline", "received"):
        flat = [item for row in result["rows"] for item in row[side]]
        assert sorted(item["index"] for item in flat) == list(range(1, 1 + result["counts"][side]))
        assert all(1 <= item["start_line"] <= item["end_line"] for item in flat)


@pytest.mark.parametrize(("base", "copy"), list(product(FORMATS, repeat=2)))
def test_all_pairs_and_reverse_preserve_positions_and_categories(base, copy):
    clean = check(ORIGINAL[base], ORIGINAL[copy])
    assert clean["counts"]["matched"] == 5
    assert clean["order"] == {"paired": 5, "changed": False}
    assert clean["baseline_format"] == base and clean["format"] == copy
    assert all(not row["changes"] for row in clean["rows"])
    positions(clean)
    result = check(ORIGINAL[base], EDITED[copy])
    positions(result)
    assert result["counts"] == {
        "baseline": 5,
        "received": 7,
        "matched": 1,
        "changed": 2,
        "missing": 1,
        "extra": 1,
        "duplicate": 1,
        "skipped": 0,
        "unresolved": 1,
    }
    assert result["order"] == {"paired": 3, "changed": True}
    first, short, unchanged, missing, multiple, extra, anonymous = result["rows"]
    assert indexes(first, "received") == [2]
    assert first["changes"] == ["authors", "date", "pages", "article_number"]
    assert "前导零" in str(first["notes"]) and "错栏" in str(first["notes"])
    a, b = (first[side][0]["fields"] for side in ("baseline", "received"))
    assert a["authors"] == ["示例甲", "虚构光谱组", "Example, B."]
    assert b["authors"] == [a["authors"][2], a["authors"][0]]
    assert a["date"] == "2012-02-29" and b["date"] == "2012"
    assert a["article_number"] == "000502" and b["pages"] == "502"
    assert short["changes"] == ["pages"] and "缩写" in str(short["notes"])
    assert indexes(unchanged, "received") == [1] and unchanged["status"] == "matched"
    assert missing["status"] == "missing" and extra["status"] == "extra"
    assert not anonymous["doi"] and anonymous["status"] == "unresolved"
    assert indexes(multiple, "received") == [4, 5] and multiple["changes"] == ["title"]
    assert "副本内重复" in str(multiple["notes"])
    reverse = check(EDITED[copy], ORIGINAL[base])
    positions(reverse)
    by_doi = {row["doi"]: row for row in reverse["rows"]}
    assert by_doi[extra["doi"]]["status"] == "missing"
    assert by_doi[missing["doi"]]["status"] == "extra"
    assert "基准内重复" in str(by_doi[multiple["doi"]]["notes"])
    assert reverse["order"] == result["order"]
    assert all(by_doi[row["doi"]]["changes"] == row["changes"] for row in result["rows"])


def test_relative_order_ignores_offset_from_insertions_and_skips():
    a, b, c, d, e = json.loads(ORIGINAL["csl-json"])
    left = json.dumps([a, b, c])
    check_offset = check(left, json.dumps([e, {}, a, d, c]))
    assert check_offset["order"] == {"paired": 2, "changed": False}
    assert check_offset["counts"]["matched"] == 2 and check_offset["counts"]["skipped"] == 1
    pure_move = check(left, json.dumps([b, c, a]))
    assert pure_move["order"] == {"paired": 3, "changed": True}
    assert pure_move["counts"]["matched"] == 3 and pure_move["counts"]["changed"] == 0
    ambiguous = check(left, json.dumps([c, c, a, b, b]))
    assert ambiguous["order"] == {"paired": 1, "changed": False}
    assert ambiguous["counts"]["duplicate"] == 2
    positions(ambiguous)


def test_both_duplicates_conflicting_and_multiple_unidentified_positions():
    a, b, c, d, _ = json.loads(ORIGINAL["csl-json"])
    no_id = {k: v for k, v in b.items() if k != "DOI"}
    left = [a, b, no_id, dict(a, number="1"), no_id, c, c]
    right = [dict(a, title="虚构练习 · 核对题名"), no_id, a, dict(b, DOI=""), d, d]
    result = check(json.dumps(left), json.dumps(right))
    positions(result)
    row = result["rows"][0]
    assert indexes(row, "baseline") == [1, 4] and indexes(row, "received") == [1, 3]
    assert row["changes"] == ["title", "article_number"]
    assert all(k in str(row["notes"]) for k in ("基准内重复", "副本内重复"))
    assert result["counts"]["unresolved"] == 4 and result["counts"]["duplicate"] == 3
    assert result["counts"]["missing"] == 1 and result["counts"]["matched"] == 0
    assert "基准中没有此 DOI" in str(result) and "副本中没有此 DOI" in str(result)


def test_physical_lines_including_skips_and_conflicting_doi_both_sides():
    single = ORIGINAL["ris"].split("\r\n\r\n")[0] + "\r\n"
    left = "\r\nstray-private\r\n" + single.replace("ER  -", "DO  - 10.5555/disagree\r\nER  -") + single
    right = "TY  - JOUR\nTI  - bad\nER  -\n" + single + "\nTY  - JOUR\n"
    result = check(left, right)
    positions(result)
    assert "stray-private" not in str(result)
    assert result["counts"]["skipped"] == 3 and result["counts"]["matched"] == 1
    assert result["rows"][0]["baseline"] == [
        {"index": 1, "start_line": 2, "end_line": 2, "fields": None}
    ]
    assert result["rows"][1]["status"] == "unresolved" and not result["rows"][1]["doi"]
    assert "基准 #2" in str(result["rows"][1]["notes"])
    assert "副本 #3" in str(result["rows"][-1]["notes"])
    assert result["rows"][2]["received"][0]["start_line"] == 4


def test_name_components_and_identifiers_without_guessing():
    row = json.loads(ORIGINAL["csl-json"])[1]
    original = json.dumps([row])
    row["author"][-1] = {"family": "Example", "given": "B."}
    row["page"] = "120 – 128"
    row["DOI"] = "https://doi.org/" + row["DOI"].upper()
    structured = json.dumps([row])
    assert check(original, structured)["rows"][0]["changes"] == ["authors"]
    across = check(ORIGINAL["endnote"], structured)
    assert across["rows"][1]["status"] == "matched" and "姓名拆分" in str(across["warnings"])
    row["author"].reverse()
    row.update(
        {
            "title": "Co",
            "volume": "07",
            "issue": "3",
            "container-title": "虚构例刊",
            "ISSN": "2041-1723",
        }
    )
    compared = check(original, json.dumps([row]))["rows"][0]
    assert compared["changes"] == ["title", "authors", "journal", "volume", "issue", "issn"]
    assert "署名次序" in str(compared["notes"])
    assert check(original, json.dumps([{**row, "DOI": "invalid"}]))["counts"]["matched"] == 0


def test_same_name_distinct_dois_and_encoding_boundaries():
    row = json.loads(ORIGINAL["csl-json"])[0]
    variants = [dict(row, DOI="10.5555/other"), dict(row, DOI="", URL="https://doi.org/" + row["DOI"])]
    result = check(json.dumps([row]), json.dumps(variants))
    assert [x["status"] for x in result["rows"]] == ["missing", "extra", "unresolved"]
    for charset in ("gb18030", "utf-16", "utf-8-sig"):
        a = decode_text(ORIGINAL["endnote"].encode(charset))
        b = decode_text(ORIGINAL["ris"].encode(charset))
        assert check(a, b)["counts"]["matched"] == 5


def test_large_lists_and_per_side_limits_are_not_truncated():
    single = ORIGINAL["endnote"].split("\r\n\r\n")[0] + "\n\n"
    result = check(single * 500, single * 500)
    positions(result)
    assert len(result["rows"]) == 1 and result["counts"]["duplicate"] == 1
    for bad, code in (
        (single * 501, "500"),
        (single + "%Z x\n" * 40001, "4 万行"),
        (single.replace("%A 示例甲", "%A 甲\n" * 499), "数量超限"),
    ):
        if code == "数量超限":
            assert check(bad, single)["counts"]["skipped"] == 1
        else:
            with pytest.raises(ValueError, match="基准.*" + code):
                check(bad, single)
    many = single.replace("%A 示例甲", "%A 甲\n" * 498)
    assert len(delivery.read(many)[1][0].fields["authors"]) == 500
    with pytest.raises(ValueError, match="副本.*2 万"):
        check(single, many * 41)


def test_csl_duplicate_structure_difference_survives_exchange_with_tagged():
    row = json.loads(ORIGINAL["csl-json"])[0]
    altered = {**row, "author": [*row["author"][:2], {"family": "Example", "given": "B."}]}
    other = json.dumps([row, altered])
    for a, b in ((ORIGINAL["endnote"], other), (other, ORIGINAL["endnote"])):
        first = check(a, b)["rows"][0]
        assert first["status"] == "duplicate" and first["changes"] == ["authors"]
        assert "冲突" in str(first["notes"])
    row["issued"]["circa"] = True
    result = check(json.dumps([row]), ORIGINAL["ris"])
    assert result["rows"][0]["status"] == "skipped"
    assert "推测日期" in str(result["rows"][0]["notes"])
    assert result["rows"][0]["baseline"][0]["fields"] is None
    assert result["counts"]["matched"] == 0 and result["order"]["paired"] == 0
