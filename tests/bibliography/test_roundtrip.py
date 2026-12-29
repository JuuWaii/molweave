"""Local interoperability with the downstream literature module."""

from copy import deepcopy

import pytest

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


@pytest.mark.parametrize(("ext", "key_tag"), (("enw", "%K "), ("ris", "KW  - ")))
@pytest.mark.parametrize("first", ["candidates", "bibliography"])
def test_export_labels_do_not_become_subject_terms_or_survive_a_library_change(
    tmp_path, ext, key_tag, first
):
    # Existing saved projects may include both legacy labels as subject terms.
    labels = {"bibliography": "MolWeave 普通书目", "candidates": "MolWeave 待核实候选"}
    functions = {
        "bibliography": literature.export_bibliography,
        "candidates": literature.export_candidates,
    }
    names = ["陈，果", "Institute of Materials and Chemistry"]
    topics = ["光谱", "MolWeave 普通书目研究", "oxygen"]
    article = {
        "title": "虚构题录，请勿引用",
        "journal": "测试刊物",
        "authors": names.copy(),
        "year": 2001,
        "keywords": [labels[first], *topics, "MolWeave  待核实候选", labels["bibliography"]],
        "verified": False,
    }
    saved = deepcopy(article)
    for i, kind in enumerate([first, "bibliography", "candidates", "bibliography"]):
        folder = tmp_path / str(i)
        folder.mkdir()
        assert len(functions[kind]([article], folder)["files"]) == 2
        if i == 0:
            assert article == saved
        blob = (folder / f"{kind}.{ext}").read_bytes()
        text = bibliography.decode_text(blob)
        fields = [line[len(key_tag) :] for line in text.splitlines() if line.startswith(key_tag)]
        assert fields == [labels[kind], *topics]
        # A release prior to 0.78 could repeat the label when re-exporting.
        old = text.replace(
            key_tag + labels[kind], (key_tag + labels[kind] + "\n") * 2 + key_tag + labels[kind]
        )
        batch = bibliography.parse(old)
        [row] = batch["records"]
        assert row["keywords"] == topics
        assert row["authors"] == names
        [article] = literature.normalize_references([row], {"id": "demo"}, source=batch["source"])
        assert not article["verified"] and not any(article["eligible"].values())
        assert not literature.export_endnote([article], folder)["files"]


@pytest.mark.parametrize(("tag", "ext"), (("%K ", "enw"), ("KW  - ", "ris")))
def test_reserved_tag_does_not_consume_one_of_the_hundred_subject_terms(tmp_path, tag, ext):
    topics = [f"topic-{i}" for i in range(100)]
    record = {"title": "虚构", "authors": ["甲"], "journal": "测试", "year": 2003, "keywords": topics}
    literature.export_bibliography([record], tmp_path)
    text = bibliography.decode_text((tmp_path / f"bibliography.{ext}").read_bytes())
    assert bibliography.parse(text)["records"][0]["keywords"] == topics
    too_many = text.replace(f"{tag}topic-0", f"{tag}extra\n{tag}topic-0")
    with pytest.raises(ValueError):
        bibliography.parse(too_many)


def test_marker_lookalikes_and_non_tagged_sources_remain_plain_metadata():
    raw = """RT Journal Article
A1 张甲;李乙
T1 模拟题录，不作引用
JF 测试期刊
YR 1994
K1 MolWeave 普通书目;MolWeave 待核实候选;keyword
"""
    [row] = bibliography.parse(raw)["records"]
    assert row["keywords"] == ["MolWeave 普通书目", "MolWeave 待核实候选", "keyword"]
    assert row["authors"] == ["张甲", "李乙"]
