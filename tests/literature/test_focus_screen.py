"""Synthetic labels only. Every claimed match must be locatable in the unaltered title."""

from copy import deepcopy

import pytest

from molweave.focus_screen import assess
from molweave.literature import matching, reading

GROUPS = {
    "first": ["ammonia", "NH3", "氨"],
    "also": ["umbrella", "tunneling", "伞式", "隧穿"],
    "separate": ["emissions", "排放"],
}


def _hit(title, first, also=(), side=()):
    groups = {"first": first, "also": also, "separate": side}
    return assess({"title": title}, groups)


@pytest.mark.parametrize(
    ("title", "expected", "missing"),
    [
        ("Ammonia umbrella model for two paths", "matched", ""),
        ("单分子氨的伞式运动", "matched", ""),
        ("NH₃ 的隧穿", "matched", ""),
        ("NH3 EMISSIONS in an umbrella study", "conflict", ""),
        ("伞式运动与氨排放的词义对照", "conflict", ""),
        ("氨排放的分区反演", "separate", "第二组"),
        ("Ammonia fuel properties", "missed", "第二组"),
        ("伞式对称坐标", "missed", "首组"),
        ("A study of emissions", "separate", "首组、第二组"),
        ("Ammoniacal labels with umbrellaX", "missed", "首组、第二组"),
        ("A model of nh3 tunneling", "review", "首组"),
        ("未知", "review", ""),
        ("氨\u202e排放", "review", ""),
        (None, "review", ""),
    ],
)
def test_groups_require_each_positive_concept_but_do_not_discard_interference(title, expected, missing):
    rec = {"title": title, "abstract": "NH3 tunneling", "metadata_verified": True}
    old = deepcopy(rec)
    row = assess(rec, GROUPS)
    assert row["status"] == expected and row["reason"] and missing in row["reason"]
    assert row["title"] == (title or "") and old == rec
    assert "abstract" not in row and "metadata_verified" not in row
    for key, words in GROUPS.items():
        group = row[key]
        assert set(group) == {"hits", "doubtful"}
        for hit in group["hits"]:
            assert hit["term"] in words
            fragment = title[hit["start"] : hit["end"]]
            assert fragment and matching.key(fragment) == matching.key(hit["term"])


@pytest.mark.parametrize(
    ("title", "term", "fragment"),
    [
        ("🔎 氨的 ＮＨ₃ 与 NH3", "NH3", "ＮＨ₃"),
        ("試作：Pt ( 1 1 1 ) 表面", "Pt(111)", "Pt ( 1 1 1 )"),
        ("  氨 ：  Ammonia   umbrella    mode", "ammonia umbrella", "Ammonia   umbrella"),
        ("E\u0301thanol + ＮＨ３", "Éthanol", "E\u0301thanol"),
        ("模型 A\u0308 + 伞式", "伞式", "伞式"),
        ("Mix under UMBRELLA‐SAMPLING", "umbrella sampling", "UMBRELLA‐SAMPLING"),
        ("NH₄⁺ / NH₃", "NH4+", "NH₄⁺"),
        ("局域 Fe(III)/O 图", "Fe(III)/O", "Fe(III)/O"),
        ("CO₂ vs co and Co, then CO adsorption", "CO adsorption", "CO adsorption"),
        ("氨分子：C++ 图例", "C++", "C++"),
        ("界面 PBE-D3 计算", "PBE-D3", "PBE-D3"),
        ("<img onerror=bad> ammonia & umbrella", "ammonia", "ammonia"),
        ("氨(排放)或伞式", "氨(排放)", "氨(排放)"),
        ("计算 Li⁺ 位置", "Li+", "Li⁺"),
    ],
)
def test_one_original_codepoint_span_per_term(title, term, fragment):
    row = _hit(title, [term])
    start = title.index(fragment)
    assert row["status"] == "matched" and row["title"] == title
    assert row["first"]["hits"] == [{"term": term, "start": start, "end": start + len(fragment)}]


@pytest.mark.parametrize(
    ("title", "term", "status"),
    [
        ("CO absorption", "CO", "review"),
        ("Co occupancy", "CO", "missed"),
        ("CO on a slab", "Co", "missed"),
        ("Co‐Adsorption", "Co", "missed"),
        ("CO₂ and HCOOH", "CO", "missed"),
        ("NH3(2+) and NH₃⁺", "NH3", "missed"),
        ("NH₃₀ and NH³", "NH3", "missed"),
        ("NH3 and ammonia", "NH3/ammonia", "missed"),
        ("NH3 ammonia", "NH3+ammonia", "missed"),
        ("Ammonia", "-ammonia", "missed"),
        ("ammonia", "ammon.*", "missed"),
        ("Al-N", "al-n", "review"),
        ("charge at Li++ and Li+2", "Li+", "missed"),
        ("H atoms", "H", "review"),
        ("oxide model 20", "20", "review"),
        ("Tunneling", "tunnel", "missed"),
        ("NH3 derivative", "NH", "missed"),
        ("NH3", "氨", "missed"),
        ("伞式", "umbrella", "missed"),
        ("水 N2H3", "NH3", "missed"),
    ],
)
def test_complete_boundaries_and_no_query_language(title, term, status):
    result = _hit(title, [term])
    assert result["status"] == status and not result["first"]["hits"]
    assert result["first"]["doubtful"] == ([term] if status == "review" else [])


def test_terms_overlap_short_marks_and_legacy_limit():
    r = _hit("NH₃ tunneling", ["NH3", "NH3 tunneling"], ["tunneling"], ["NH3"])
    assert r["status"] == "conflict" and [h["start"] for h in r["first"]["hits"]] == [0, 0]
    assert r["also"]["hits"][0]["start"] == 4
    assert reading.title_terms([" NH₃ ", "NH3", "ammonia", "AMMONIA", "Co", "CO"]) == [
        "NH₃",
        "ammonia",
        "Co",
        "CO",
    ]
    assert (
        reading.screen_titles({}, [{"id": "row", "title": "氨"}], ["氨"])["rows"][0]["status"]
        == "review"
    )
    assert _hit("氨分子", ["氨"], [], ["Co"])["status"] == "matched"
    assert _hit("氨分子和 Co", ["氨"], [], ["Co"])["status"] == "review"
    t = "NH3 tunneling".ljust(600, "x")
    row = assess({"title": t, "metadata_incomplete": True}, GROUPS)
    assert row["status"] == "review" and not row["first"]["hits"]
    assert assess({"title": "NH3"}, dict(GROUPS, first=[]))["status"] == "review"
