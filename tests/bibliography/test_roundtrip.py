"""Local interoperability with the downstream literature module."""

from molweave import bibliography, literature


def test_unverified_batch_to_general_bibliography_only(tmp_path):
    article = """RT Journal Article
A1 张甲;李乙
T1 模拟题录，不作引用
JF 测试期刊
YR 1994
VO 25
IS 03
OP 10-11
CL O6
DS 维普
"""
    batch = bibliography.parse(
        article
        + article.replace("维普", "万方")
        + article.replace("A1 张甲;李乙\n", "").replace("模拟题录", "作者缺失")
    )
    assert len(batch["records"]) == 3
    refs = literature.normalize_references(batch["records"], {"id": "demo"}, source=batch["source"])
    assert len(refs) == 2 and all(not r["verified"] and not any(r["eligible"].values()) for r in refs)
    assert all(not r["doi"] and not r["url"] and r["import_format"] == "refworks" for r in refs)
    ref = next(r for r in refs if r["bibliography_exportable"])
    assert set(ref["sources"]) == {"vip", "wanfang"}
    assert ref["classifications"] == ["O6"] and "doi" in ref["missing_fields"]
    assert not next(r for r in refs if not r["authors"])["bibliography_exportable"]
    report = literature.export_bibliography([ref], tmp_path)
    assert len(report["files"]) == 2 and not report["warnings"]
    for ext in ("ris", "enw"):
        blob = (tmp_path / ("bibliography." + ext)).read_bytes()
        assert "普通书目" in blob.decode("utf-8")
        parsed = bibliography.parse(bibliography.decode_text(blob))["records"]
        assert len(parsed) == 1
        for key in (
            "title",
            "authors",
            "journal",
            "year",
            "doi",
            "volume",
            "issue",
            "pages",
            "document_type",
        ):
            assert parsed[0][key] == ref[key]
