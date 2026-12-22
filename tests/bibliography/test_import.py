"""Offline synthetic fixtures, except for a cited publisher metadata transcription."""

import codecs

import pytest

from molweave.bibliography import decode_text, parse

REFWORKS = """RT Journal Article
SR 1
A1张甲,李乙；王丙;
A1 Smith, Jane
T1 题录测试甲
JF 演示刊物
YR 1997
FD 1997年2月1日
VO 4
IS 02
OP 14-18+20
K1 材料;分子;材料;
CL O6；TQ
LA 中文
DS 中国知网
LK https://kns.cnki.net/test
"""

NOTE = """{Reference Type}: Journal Article
{Author}: 陈甲;刘乙;
{Title}: 题录测试乙
{Journal}: 示例期刊
{Year}: 2008
{Volume}: 12
{Issue}: 1
{Pages}: 102–113
{Keywords}: 结构；光谱
{Database Provider}: 万方数据
{Language}: Chinese
{Country of Publication}: 中国
{URL}: https://d.wanfangdata.com.cn/test
"""

RIS = """TY  - JOUR
AU  - 陈甲
AU  - 刘乙
TI  - 题录测试丙
JO  - 示例期刊缩写
JF  - 示例期刊
PY  - 2012
Y1  - 2012/03/02/
SP  - 13
EP  - 24
DB  - CQVIP
KW  - 关键词甲
KW  - 关键词乙
AN  - 1234
ER  -
"""

ENDNOTE = """%0 Journal Article
%A 沈甲
%T 题录测试丁
%J 演示刊物
%D 1995
%8 1995年3月
%V 10
%N 06
%P 10—14
%G 英语
%~ CNKI
"""

BIB = r"""% This is a comment
@article{Demo,
  author = {张甲 and Doe, Jane},
  title = "示例 {ABC} \& 结构",
  journal = {演示期刊},
  number = {02}, pages = "1--9",
  year = 1987, langid = {zh},
  url = {https://qikan.cqvip.com/test},
}
"""


@pytest.mark.parametrize("enc", ["gb18030", "utf-8", "utf-8-sig", "utf-16"])
@pytest.mark.parametrize("newline", ["\r\n", "\r", "\n"])
def test_encoding_and_newlines(enc, newline):
    text = REFWORKS.replace("张甲", "𠮷甲")
    raw = text.replace("\n", newline).encode(enc)
    assert decode_text(raw, encoding=enc) == decode_text(raw) == text
    report = parse(decode_text(raw))
    assert report["source"] == "cnki"
    assert report["format"] == "refworks"
    assert report["total"] == 1 and report["skipped"] == 0
    r = report["records"][0]
    assert r["authors"] == ["𠮷甲", "李乙", "王丙", "Smith, Jane"]
    assert (r["volume"], r["issue"], r["pages"]) == ("4", "02", "14-18+20")
    assert r["date"] == "1997-02-01"
    assert r["source_url"] == "https://kns.cnki.net/test"
    assert r["keywords"] == ["材料", "分子"]
    assert r["classifications"] == ["O6", "TQ"]
    assert r["domestic"] is None and r["country"] == "unknown"
    assert r["language"] == "zh" and r["document_type"] == "journal-article"
    assert r["doi"] == "" and {"issn", "doi"} <= set(r["missing_fields"])
    assert any("无 DOI" in s for s in report["warnings"])


def test_noteexpress_with_thesis_and_source_override():
    text = (
        NOTE
        + """{Reference Type}: Thesis
{Author}: 甲、乙
{Title}: 模拟学位论文
{University}: 示例学校
{Year}: 1990
{Database}: WanfangData
"""
    )
    report = parse(text)
    assert report["format"] == "noteexpress" and report["source"] == "wanfang"
    article, thesis = report["records"]
    assert article["domestic"] is True and article["country"] == "CN"
    assert article["authors"] == ["陈甲", "刘乙"]
    assert article["pages"] == "102-113" and article["keywords"] == ["结构", "光谱"]
    assert thesis["document_type"] == "thesis" and thesis["journal"] == "示例学校"
    assert thesis["authors"] == ["甲", "乙"] and thesis["date"] == "1990"
    override = parse(NOTE, source="vip", format="noteexpress")
    assert override["source"] == override["records"][0]["source"] == "vip"
    assert override["records"][0]["source_url"] == ""
    assert "冲突" in override["warnings"][0]


def test_ris_batch_and_non_journal():
    text = (
        RIS
        + """TY  - CPAPER
A1  - 示例甲
T1  - 会议测试
T2  - 示例会议名称
DA  - ２０００-０９-０１ 00:00:00
UR  - https://d.wanfangdata.com.cn/test
ER  -
"""
    )
    report = parse(text)
    assert report["format"] == "ris" and report["source"] == "import"
    article, conference = report["records"]
    assert article["source"] == "vip" and article["source_id"] == "1234"
    assert article["authors"] == ["陈甲", "刘乙"] and article["journal"] == "示例期刊"
    assert article["pages"] == "13-24" and article["date"] == "2012-03-02"
    assert article["keywords"] == ["关键词甲", "关键词乙"]
    assert conference["document_type"] == "conference"
    assert conference["date"] == "2000-09-01" and conference["source"] == "wanfang"


def test_endnote_bom_and_repeated_author():
    text = ENDNOTE.replace("%A 沈甲", "%A 沈甲\n%A 李乙") + "\n\ufeff" + ENDNOTE
    report = parse(text)
    assert report["format"] == "endnote"
    a, b = report["records"]
    assert a["authors"] == ["沈甲", "李乙"] and b["authors"] == ["沈甲"]
    assert a["language"] == "en" and a["date"] == "1995-03" and a["pages"] == "10-14"
    assert a["source"] == "cnki" and a["domestic"] is None


def test_bibtex_literal_fields_and_comments():
    report = parse(BIB + '@book(B, title={测试书}, publisher="示例出版社", year = 1988)')
    assert report["format"] == "bibtex"
    a, b = report["records"]
    assert a["title"] == "示例 ABC & 结构"
    assert a["source"] == "vip" and a["language"] == "zh"
    assert a["authors"] == ["张甲", "Doe, Jane"]
    assert a["pages"] == "1-9" and a["issue"] == "02"
    assert b["document_type"] == "book" and b["journal"] == "示例出版社"
    assert b["metadata_incomplete"] and "authors" in b["missing_fields"]


def test_chinese_bilingual_fields_table_and_blocks():
    text = """SrcDatabase-来源库: 期刊
Title-题名：演示
Author-作者: 甲、乙
Source-文献来源: 示例期刊
Keyword-关键词: 聚合物;化学
PubTime-发表时间: 1998-04-08
Year-年: 1998
CLC-中图分类号: O6;TQ
出版国: US
"""
    item = parse(text)["records"][0]
    assert item["classifications"] == ["O6", "TQ"] and item["keywords"] == ["聚合物", "化学"]
    assert item["domestic"] is False and item["country"] == "US"
    assert item["source"] == "import" and item["language"] == "unknown"
    csv = '题名,作者,期刊名称,出版年,出版日期,数据库\n"演示,甲",甲,示例期刊,2010,2010年2月,维普\n演示乙,乙,示例期刊,2010,,维普\n'
    report = parse(csv)
    assert report["source"] == "vip"
    assert report["records"][0]["title"] == "演示,甲"
    assert report["records"][0]["date"] == "2010-02"
    assert report["records"][1]["date"] == "2010"
    tsv = "Title-题名\tAuthor-作者\tSource-文献来源\tYear-年\n演示\t甲\t示例期刊\t2010"
    assert parse(tsv)["records"][0]["authors"] == ["甲"]


def test_public_metadata_transcribed_to_noteexpress():
    # Transcribed from the publisher, not an export file from a third-party database.
    # https://wulixb.iphy.ac.cn/article/doi/10.7498/aps.74.20250277
    text = """{Reference Type}: Journal Article
{Author}: 李丽丽;韩爽;王玉龙;刘统江;李育哲;高俊国
{Title}: 氢键对聚丙烯复合材料分子结构与电荷输运特性的影响
{Journal}: 物理学报
{Year}: 2025
{Volume}: 74
{Issue}: 12
{Article Number}: 127702
{DOI}: https://doi.org/10.7498/aps.74.20250277
"""
    r = parse(text)["records"][0]
    assert len(r["authors"]) == 6 and r["authors"][0] == "李丽丽" and r["authors"][-1] == "高俊国"
    assert (r["year"], r["volume"], r["issue"], r["article_number"]) == (2025, "74", "12", "127702")
    assert r["pages"] == "" and "pages" not in r["missing_fields"]
    assert r["doi"] == "10.7498/aps.74.20250277" and r["source"] == "import"
    assert r["domestic"] is None and "verified" not in r and "eligible" not in r


@pytest.mark.parametrize(
    "encoding,data",
    [
        ("auto", b""),
        ("auto", codecs.BOM_UTF8 + b"\xff"),
        ("utf-16", b"abcde"),
        ("utf-8", b"\xff"),
        ("ascii", b"abcde"),
        ("auto", b"a" * 8_000_001),
        ("auto", None),
    ],
)
def test_reject_bad_encodings(encoding, data):
    with pytest.raises(ValueError):
        decode_text(data, encoding=encoding)


def test_custom_author_first_and_type_after_title():
    batches = """作者: 甲
题名: 第一篇
刊名: 演示期刊
年份: 1999

作者: 乙
题名: 第二篇
刊名: 演示期刊
年份: 2000
"""
    a, b = parse(batches)["records"]
    assert a["authors"] == ["甲"] and b["authors"] == ["乙"]
    report = parse(
        "题名: 示例\n文献类型: 综述\n刊名: 示例刊物\n年份: 1995\n数据库: 北京万方数据股份有限公司\n语种: Chinese;"
    )
    assert report["total"] == 1
    row = report["records"][0]
    assert (row["document_type"], row["language"], row["source"]) == ("review", "zh", "wanfang")


def test_refworks_thesis_and_issue_preserved():
    text = """RT Dissertation/Thesis
SR 1
A1赵甲
A3 指导教师
PB 示例大学
T1 学位论文模拟题录
CL 硕士
YR 1999
IS 06
K1 物理;化学
DS CNKI
"""
    r = parse(text)["records"][0]
    assert r["document_type"] == "thesis" and r["journal"] == "示例大学"
    assert r["authors"] == ["赵甲"] and r["classifications"] == ["硕士"]


def test_endnote_nonclass_label_is_ignored():
    row = parse(ENDNOTE + "%L 自用标签\n")["records"][0]
    assert row["classifications"] == []


def test_avoid_duplicate_page_prefix():
    row = parse(REFWORKS.replace("OP 14-18+20", "SP 14\nOP 14 – 18+20"))["records"][0]
    assert row["pages"] == "14-18+20"
