from collections import defaultdict
from datetime import date

import pytest

from molweave.literature import export_endnote, search_literature


def parse_records(text, ris):
    records = []
    for block in text.strip().split("\n\n"):
        fields = defaultdict(list)
        for line in block.splitlines():
            if ris:
                assert line[2:5] == "  -"
                fields[line[:2]].append(line[5:].strip())
            else:
                assert line.startswith("%") and line[2] == " "
                fields[line[1]].append(line[3:])
        records.append(fields)
    return records


def references():
    plan = {"method": "wB97XD", "basis": "6-31++G(d,p)", "keywords": ["hydrogen bond"]}
    return [r for r in search_literature({}, plan, as_of=date(2026, 12, 21)) if r["verified"]]


def test_tagged_round_trip_full_article_metadata(tmp_path):
    refs = references()
    info = export_endnote(refs, tmp_path)
    assert {file["kind"] for file in info["files"]} == {"ris", "enw"} and not info["warnings"]
    ris = parse_records((tmp_path / "references.ris").read_text(encoding="utf-8"), True)
    enw = parse_records((tmp_path / "references.enw").read_text(encoding="utf-8"), False)
    for r, a, b in zip(refs, ris, enw, strict=True):
        assert a["TY"] == ["JOUR"] and a["ER"] == [""] and b["0"] == ["Journal Article"]
        assert a["AU"] == b["A"] == r["authors"]
        for k, i, j in [
            ("title", "TI", "T"),
            ("journal", "JF", "J"),
            ("volume", "VL", "V"),
            ("issue", "IS", "N"),
            ("article_number", "C7", "]"),
            ("doi", "DO", "R"),
            ("year", "PY", "D"),
            ("url", "UR", "U"),
        ]:
            assert a[i] == b[j] == [str(r[k])]
        assert a["N1"] == b["Z"] and r["relevance"] in a["N1"][0]
        assert "SCIE" in a["N1"][0] and "中科院" in a["N1"][0]


def test_pages_doi_alias_unicode_and_no_tag_injection(tmp_path):
    r = references()[0]
    # Field-level test only, no synthetic records stored as production literature.
    r.update(pages="e12–e25", article_number="", title="α\r\n%0 Book\nTY  - BOOK\u2028测试")
    info = export_endnote([r, {**r, "doi": "https://doi.org/" + r["doi"].upper()}], tmp_path)
    assert info["warnings"]
    (a,) = parse_records((tmp_path / "references.ris").read_text(encoding="utf-8"), True)
    (b,) = parse_records((tmp_path / "references.enw").read_text(encoding="utf-8"), False)
    assert a["SP"] == ["e12"] and a["EP"] == ["e25"] and b["P"] == ["e12–e25"]
    assert a["TY"] == ["JOUR"] and b["0"] == ["Journal Article"]
    assert a["TI"] == b["T"] and "测试" in a["TI"][0]


def test_unverified_empty_and_overwrite(tmp_path):
    assert not export_endnote([], tmp_path)["files"]
    assert not export_endnote([{"verified": False}], tmp_path)["files"]
    assert not list(tmp_path.iterdir())
    marker = tmp_path / "references.enw"
    marker.write_text("existing", encoding="utf-8")
    with pytest.raises(ValueError):
        export_endnote(references(), tmp_path)
    assert (
        marker.read_text(encoding="utf-8") == "existing" and not (tmp_path / "references.ris").exists()
    )


@pytest.mark.parametrize(
    "blocked",
    [
        {"scie": False},
        {"metadata_verified": False},
        {"metadata_incomplete": True},
        {"method_verified": False},
        {"in_window": False},
        {"eligible": {"jcr": False, "cas": False}},
    ],
)
def test_unverified_fields_do_not_export_even_with_stale_verified_flag(tmp_path, blocked):
    record = {**references()[0], **blocked}
    assert not export_endnote([record], tmp_path)["files"]
    assert not list(tmp_path.iterdir())
