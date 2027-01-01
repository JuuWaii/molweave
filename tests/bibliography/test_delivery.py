"""The return reader preserves bad positions and never heals or merges a copy."""

import json

import pytest

from molweave.bib_return import compare
from molweave.bibliography import decode_text, delivery, parse_items

DOI = "10.5555/synthetic-order"
TAGGED = f"""%0 Journal Article
%A 周一
%A 山与河材料组
%A Keller, A.
%A Materials and Light,\x20
%T CO 的光谱
%J 示例刊
%D 2012
%8 2012-02-29
%V 4
%N 9
%P 0199-0204
%] 004001
%@ 2041-1723
%R {DOI}
%U https://doi.org/{DOI}
"""
RIS = f"""TY  - JOUR
TI  - CO 的光谱
AU  - 赵甲
JF  - 合成期刊
PY  - 2021
DO  - {DOI}
ER  -
"""
CSL = {
    "id": "manual-1",
    "type": "article-journal",
    "title": "双片段结构练习",
    "author": [{"literal": "材料与光小组"}, {"family": "Ríos", "given": "A."}],
    "container-title": "合成期刊",
    "issued": {"date-parts": [[2019, 4]]},
    "number": "0007",
    "DOI": DOI,
}


def items(text):
    return delivery.read(text)[1]


def pair(first, second):
    return compare(items(first), items(second))[1]


def test_each_tag_means_one_author_even_if_library_keyword_or_header_is_lost():
    base = TAGGED.replace("Light, \n", "Light,\n")
    for encoded in (base.encode("gb18030"), base.encode("utf-16"), base.encode("utf-8-sig")):
        raw = decode_text(encoded)
        fields = items(raw)[0].fields
        assert fields["authors"] == ["周一", "山与河材料组", "Keller, A.", "Materials and Light,"]
        copy = raw.replace("%A 周一\n%A 山与河材料组", "%A 山与河材料组\n%A 周一")
        (row,) = pair(base, copy)
        assert row["changes"] == ["authors"] and "次序" in str(row["notes"])
        (single,) = pair(base, raw.replace("%A 周一\n%A 山与河材料组", "%A 周一；山与河材料组"))
        assert single["changes"] == ["authors"] and "4 变为 3" in str(single["notes"])


def test_tag_values_precise_dates_short_pages_subscripts_and_zeros():
    (row,) = pair(
        TAGGED,
        TAGGED.replace("CO 的", "Co 的")
        .replace("示例刊", "另一刊")
        .replace("%8 2012-02-29\n", "")
        .replace("%V 4", "%V 04")
        .replace("%N 9", "%N 10")
        .replace("0199-0204", "0199-04")
        .replace("004001", "4001")
        .replace("2041-1723", "1234-5679"),
    )
    assert row["status"] == "changed"
    assert row["changes"] == [
        "title",
        "journal",
        "date",
        "volume",
        "issue",
        "pages",
        "article_number",
        "issn",
    ]
    assert row["received"][0]["fields"]["date"] == "2012"
    assert all(s in str(row["notes"]) for s in ("精度", "起止页", "前导零"))
    (moved,) = pair(TAGGED, TAGGED.replace("%P 0199-0204\n%] 004001", "%P 004001"))
    assert moved["changes"] == ["pages", "article_number"] and "页码栏" in str(moved["notes"])
    (changed,) = pair(
        TAGGED,
        TAGGED.replace("%R " + DOI, "%R https://doi.org/" + DOI.upper())
        .replace("0199-0204", "0199 – 0204")
        .replace("2041-1723", "20411723"),
    )
    assert changed["status"] == "matched"


def test_no_doi_even_with_url_or_identical_title_and_no_match_by_changed_doi():
    no_id = TAGGED.replace("%R " + DOI + "\n", "")
    rows = pair(TAGGED, no_id + no_id + TAGGED.replace(DOI, "10.5555/other"))
    assert [r["status"] for r in rows] == ["missing", "unresolved", "unresolved", "extra"]
    assert [r["received"][0]["index"] for r in rows[1:]] == [1, 2, 3]
    assert all(not r["doi"] for r in rows[1:3])
    assert [r["status"] for r in pair(no_id, no_id)] == ["unresolved", "unresolved"]
    for copy in (
        TAGGED.replace("%R " + DOI, "%R bad"),
        TAGGED + "%R 10.5555/different",
        TAGGED.replace("org/" + DOI, "org/10.5555/conflict"),
    ):
        assert [r["status"] for r in pair(TAGGED, copy)] == ["missing", "unresolved"]


def test_numbered_positions_include_unsupported_malformed_truncated_and_duplicate_records():
    text = (
        "\n"
        + RIS
        + "dirty without a tag\n"
        + RIS.replace("JOUR", "DATA")
        + RIS.replace("CO", "Co")
        + RIS.replace("JF  - 合成期刊\n", "")
        + RIS.removesuffix("ER  -\n")
    )
    fmt, received = delivery.read(text.replace("\n", "\r\n"))
    assert fmt == "ris"
    assert [(e.index, e.start, e.end) for e in received] == [
        (1, 2, 8),
        (2, 9, 9),
        (3, 10, 16),
        (4, 17, 23),
        (5, 24, 29),
        (6, 30, 35),
    ]
    counts, rows = compare(items(RIS), received)
    assert counts["received"] == 6 and counts["duplicate"] == 1 and counts["skipped"] == 4
    assert counts["matched"] == 0 and rows[0]["changes"] == ["title"]
    assert [item["index"] for item in rows[0]["received"]] == [1, 4]
    assert "冲突" in str(rows[0]["notes"])
    assert all(r["received"][0]["fields"] is None for r in rows[1:])
    assert sorted(it["index"] for r in rows for it in r["received"]) == list(range(1, 7))
    assert "ER" in str(rows[-1]["notes"]) and "dirty" not in str(rows)


def test_duplicate_groups_not_reduced_or_assigned_to_best_match():
    extra = RIS.replace(DOI, "10.5555/extra")
    counts, rows = compare(items(RIS), items(extra + RIS + extra + RIS))
    assert counts["duplicate"] == 2 and len(rows) == 2 and counts["received"] == 4
    assert [[v["index"] for v in row["received"]] for row in rows] == [[2, 4], [1, 3]]
    assert all(not r["changes"] for r in rows)


@pytest.mark.parametrize(
    "changes",
    [
        {"%8 2012-02-29": "%8 2012-02-30"},
        {"%8 2012-02-29": "%8 2011-02-28"},
        {"%8 2012-02-29": "%8 2012-02-29\n%8 other"},
        {"2041-1723": "2041-1723\n%@ 1234-5678"},
        {"2041-1723": "2041-1723\n%@ ???"},
        {"%A 周一": "%A 未提供\n%A 周一"},
        {"%A Materials and Light, ": "%A …"},
        {"%V 4": "%V 4\n%V 5"},
        {"%T CO 的光谱": "%T CO 的光谱\n%T 另一题"},
        {"%0 Journal Article": "%0 Conference Paper"},
        {"%A 周一": "%A 周一\nunparsed"},
    ],
)
def test_unusable_and_conflicting_fields_never_pass(changes):
    key, new = next(iter(changes.items()))
    assert all(r["status"] != "matched" for r in pair(TAGGED, TAGGED.replace(key, new)))


def test_only_supported_structured_csl_data_leave_the_reader():
    secret = "do-not-expose"
    good = {
        **CSL,
        "note": secret,
        "abstract": secret,
        "URL": "https://example.org/" + secret,
        "attachment": ["/private/" + secret],
        "author": [{**CSL["author"][0], "address": secret}, CSL["author"][1]],
    }
    obj = [
        good,
        {**CSL, "title": "<a>" + secret + "</a>"},
        {**CSL, "type": "webpage"},
        {**CSL, "issued": {"date-parts": [[2019, 2, 29]]}},
        {**CSL, "number": "07"},
    ]
    compared = pair(json.dumps([CSL]), json.dumps(obj, indent=2))
    assert secret not in str(compared)
    assert [r["status"] for r in compared] == ["duplicate", "skipped", "skipped", "skipped"]
    duplicate = compared[0]
    assert duplicate["changes"] == ["article_number"]
    assert [i["index"] for i in duplicate["received"]] == [1, 5]
    assert duplicate["received"][0]["start_line"] == 2
    assert duplicate["received"][0]["fields"]["authors"] == ["材料与光小组", "Ríos, A."]
    assert duplicate["received"][0]["fields"]["date"] == "2019-04"
    literal = {**CSL, "author": [CSL["author"][0], {"literal": "Ríos, A."}]}
    (row,) = pair(json.dumps([CSL]), json.dumps([literal]))
    assert row["changes"] == ["authors"] and "整名" in str(row["notes"])


@pytest.mark.parametrize(
    "value",
    [
        "file:///private/example",
        "a@example.invalid",
        "key token=hidden",
        "C:\\private\\hidden",
        "<img src=x>",
        "javascript:bad",
    ],
)
def test_unsafe_content_not_reflected_in_diagnostics(value):
    result = pair(RIS, RIS.replace("CO 的光谱", value))
    assert result[-1]["status"] == "skipped" and value not in str(result)


def test_limits_syntax_independent_order_and_original_import_behavior():
    for text in (
        RIS + TAGGED,
        RIS + "%0 Book",
        RIS * 501,
        "x" * 2_000_001,
        '["x"]',
        '[{"id":1,"id":2}]',
        "",
        "@book{local}",
        "[]",
        "\x00",
        RIS.replace("CO", "A" * 60100),
        RIS + "\u202e",
    ):
        with pytest.raises(ValueError):
            items(text)
    with pytest.raises(ValueError):
        delivery.read(RIS, "endnote")
    rows = pair(RIS, RIS * 500)
    assert rows[0]["status"] == "duplicate" and rows[0]["received"][-1]["index"] == 500
    # A pre-existing import can salvage records that delivery checking must not mark equal.
    incomplete = RIS.rsplit("ER", 1)[0]
    assert parse_items(incomplete)["total"] == 1 and items(incomplete)[0].fields is None


def test_ignored_lines_under_a_title_do_not_become_an_author_or_title_continuation():
    block = RIS.replace(
        "CO 的光谱", "CO 的光谱\n  address: private-value\n  邮箱：private-box\n  private-note"
    )
    (row,) = pair(RIS, block)
    assert row["status"] == "matched" and "private-" not in str(row)
    b = TAGGED.replace("%P 0199-0204\n%] 004001", "%P 4001")
    (row,) = pair(TAGGED, b)
    assert "前导零" in str(row["notes"]) and "错栏" in str(row["notes"])
