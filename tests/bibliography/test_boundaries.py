"""Synthetic malformed, partial and untrusted records. No credentials or requests."""

import json

import pytest

from molweave.bibliography import parse

ONE = "RT Journal Article\nT1 示例题名\nJF 测试期刊\nYR 1985\nA1 甲某\n"


@pytest.mark.parametrize(
    "text",
    [
        "",
        None,
        b"file",
        "    \n",
        "没有字段的普通参考文献",
        "TY  - JOUR\nAU  - 甲\nER  -\n",
        "RT Journal Article\nJF 示例\nYR 2000",
        "RT Journal Article\nT1 示例\nYR 2000",
        ONE.replace("1985", "年代未知"),
        ONE + "YR 1986\n",
        ONE + "JF 另一刊名\n",
        ONE + "TY  - JOUR\n",
        ONE + "%0 Journal Article\n",
        ONE + "{Reference Type}: Journal Article",
        ONE + "@article{bad, title={abc}}",
        ONE + "A1 " + "甲;" * 501,
        ONE + "CL " + ";".join(str(i) for i in range(101)),
        ONE + " " + "x" * 17000,
        ONE + "A1 " + "x" * 17000,
        ONE + "K1 示例\n" * 2049,
        ONE + " " * 2_000_000,
        "题名,刊名,出版年\n测试,缺列",
        '题名,刊名,出版年\n"测试,引号不闭合,2000',
    ],
)
def test_invalid(text):
    with pytest.raises(ValueError):
        parse(text)


@pytest.mark.parametrize(
    "text",
    [
        "@preamble{hello}",
        "@string{demo = {example}}",
        "@comment{a}",
        "@article{test, title=month}",
        "@article{test, title={a} # {b}}",
        "@article{test, title={no close}",
        '@article(test, title="unclosed)',
        "@article{test, title={" + "{" * 33 + "x" + "}" * 35,
        "@article{test, title={" + "a" * 16_385 + "}}",
    ],
)
def test_bibtex_rejects_expansion_and_resource_excess(text):
    with pytest.raises(ValueError, match="BibTeX"):
        parse(text)


@pytest.mark.parametrize(
    "bad", ["\x00", "\x1b", "\x7f", "\u200b", "\u202e", "\u2066", chr(0xD800), "\ufffd"]
)
def test_invisible_or_illegal_controls(bad):
    with pytest.raises(ValueError, match="控制字符"):
        parse(ONE + bad)


def test_user_input_not_echoed_on_failure():
    private = "非公开草稿标记"
    for args in ({"source": private}, {"format": private}, {"format": "ris"}, {"source": "builtin"}):
        with pytest.raises(ValueError) as err:
            parse(ONE + private, **args)
        assert private not in str(err.value)
    with pytest.raises(ValueError) as err:
        parse("RT Journal Article\nT1 " + private)
    assert private not in str(err.value)


def test_limits_include_invalid_rows_and_group_repeated_warnings():
    result = parse(ONE * 500)
    assert len(result["records"]) == result["total"] == 500
    assert len(result["warnings"]) == 1 and "500" in result["warnings"][0]
    with pytest.raises(ValueError, match="500"):
        parse(ONE * 500 + "RT Journal Article\nT1 缺载体与年份")
    assert parse(ONE.ljust(2_000_000))["records"][0]["year"] == 1985


def test_partial_metadata_and_no_invented_day():
    records = [
        ONE,
        ONE.replace("1985", "1985-02-29").replace("A1 甲某", ""),
        ONE.replace("示例题名", "甲" * 601),
        ONE.replace("YR 1985", "YR 1985\nFD 1986/10/12"),
        ONE.replace("甲某", "甲某;乙某;等"),
        ONE.replace("T1 示例题名", "T1 上半行\n   下半行"),
    ]
    report = parse("".join(records))
    assert report["skipped"] == 1 and report["total"] == 6
    assert any("第 3 条已跳过" in n for n in report["warnings"])
    a, b, c, d, e = report["records"]
    assert a["date"] == b["date"] == c["date"] == "1985"
    assert b["authors"] == [] and b["metadata_incomplete"] and "date" in b["missing_fields"]
    assert d["metadata_incomplete"] and d["authors"] == ["甲某", "乙某"]
    assert "authors" in d["missing_fields"]
    assert e["title"] == "上半行 下半行"
    assert any("日期不完整" in n for n in report["warnings"])
    assert any("年份与日期不一致" in n for n in report["warnings"])


def test_issn_and_doi_are_checked_but_never_verified():
    # Parsed identifiers only, no lookup.
    batch = (
        ONE
        + "SN 0378-5955;0378-5956\nDO doi：10.7498/APS.74.20250277\nLK https://doi.org/10.7498/aps.74.20250277\n"
    )
    reports = parse(batch + ONE + "DO invalid\n" + batch + "DO 10.1000/182")
    a, b, c = reports["records"]
    assert a["doi"] == "10.7498/aps.74.20250277" and a["issns"] == ["0378-5955"]
    assert not b["doi"] and not c["doi"]
    warnings = " ".join(reports["warnings"])
    assert all(w in warnings for w in ("ISSN 校验位", "DOI 格式无效", "DOI 冲突"))


@pytest.mark.parametrize(
    "url",
    [
        "javascript:alert(test)",
        "file:///tmp/example",
        "https://user@kns.cnki.net/",
        "https://kns.cnki.net:8000/",
        "https://kns.cnki.net:/",
        "https://kns.cnki.net.invalid/",
        "https://x..cnki.net/",
        "https://%40.cnki.net/",
        "https://[unclosed",
        "https://untrusted.invalid/test",
    ],
)
def test_untrusted_url_does_not_identify_a_database(url):
    row = parse(ONE + "LK " + url)["records"][0]
    assert row["source"] == "import" and row["source_url"] == ""


def test_queries_unknown_tags_and_rank_claims_discarded():
    data = (
        ONE
        + """LK https://kns.cnki.net/test?private=placeholder
AB 数据不应作为元数据
AD 机构不应作为元数据
"""
    )
    result = parse(data)
    assert result["source"] == "cnki"
    assert not result["records"][0]["source_url"]
    output = json.dumps(result, ensure_ascii=False)
    assert "placeholder" not in output and "作为元数据" not in output
    row = parse("""{Reference Type}: Journal Article
{Title}: 测试
{Journal}: 演示
{Year}: 1980
{Author}: 甲某
{verified}: true
{SCIE}: true
{rank}: Q1
{JCR}: Q1
{attachment}: file:///tmp/example
{classification}: O6
""")["records"][0]
    assert row["classifications"] == ["O6"]
    assert (
        not {"verified", "eligible", "SCIE", "scie", "rank", "ranks", "attachment", "JCR"} & row.keys()
    )
    assert row["domestic"] is None and row["language"] == "unknown"


def test_mixed_platform_labels_not_silently_accepted():
    report = parse(ONE + "DS 知网\nLK https://d.wanfangdata.com.cn/test")
    assert report["source"] == "import" and report["records"][0]["source_url"] == ""
    assert "平台标记冲突" in report["warnings"][0]
