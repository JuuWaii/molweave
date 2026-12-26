"""Public vocabulary only. All checks are offline, including provider previews."""

import json
import re
from copy import deepcopy
from datetime import date

import pytest

from molweave import cnjournals, literature
from molweave.literature import online, query, suggest_terms, term_catalog
from molweave.literature._terms_data import GROUPS, PAIRS

ZH_PAIR = "羰基 氧化加成"
EN_PAIR = "carbonyl oxidative addition"


def options(word):
    return suggest_terms([word])["rows"][0]["suggestions"]


def test_every_catalog_entry_and_alias_is_unambiguous_and_reproducible():
    data = term_catalog()
    assert set(data) == {"version", "entries", "warnings"} and data["version"] == "1"
    assert data["warnings"] and len(data["entries"]) == sum(map(len, GROUPS.values()))
    index = {e["id"]: e for e in data["entries"]}
    assert len(index) == len(data["entries"])
    spellings = set()
    for key, entry in index.items():
        assert re.fullmatch("[a-z][a-z0-9_-]{0,63}", key)
        assert set(entry) == {"id", "zh", "en", "group", "aliases"}
        assert entry["group"] in GROUPS and re.search("[一-鿿]", entry["group"])
        assert re.search("[一-鿿]", entry["zh"]) and entry["en"].isascii()
        for term in [entry["zh"], entry["en"], *entry["aliases"]]:
            assert term.casefold() not in spellings
            spellings.add(term.casefold())
            assert not cnjournals.match_journal(term)
            assert query._validate_terms([term], {}, []) == [term]
            target = "en" if re.search("[一-鿿]", term) else "zh"
            choices = options(term)
            assert 1 <= len(choices) <= 6
            assert choices[0] == {"text": entry[target], "ids": [key], "kind": "equivalent"}
            assert len({choice["text"] for choice in choices}) == len(choices)
            for choice in choices:
                assert set(choice) == {"text", "kind", "ids"}
                assert choice["text"] == " ".join(index[i][target] for i in choice["ids"])
                assert 1 <= len(choice["text"]) <= 96
            assert all(c["kind"] == "related" and key not in c["ids"] for c in choices[1:])


@pytest.mark.parametrize(
    "term, translated",
    [
        ("水二聚体", "water dimer"),
        ("WATER   DIMER", "水二聚体"),
        ("锂离子", "lithium ion"),
        ("lithium-ion", "锂离子"),
        ("二甘醇二甲醚", "diglyme"),
        ("二乙二醇二甲醚", "diglyme"),
        ("Diethylene Glycol Dimethyl Ether", "二甘醇二甲醚"),
        ("DIGLYME", "二甘醇二甲醚"),
        ("乙二醇二甲醚", "1,2-dimethoxyethane"),
        ("聚醚", "polyether"),
        ("聚醚配位", "polyether coordination"),
        ("电解液", "electrolyte solution"),
        ("electrolyte", "电解质"),
        ("分子动力学", "molecular dynamics"),
        ("从头算分子动力学", "ab initio molecular dynamics"),
        ("氢键", "hydrogen bond"),
        ("Hydrogen Bond Donor", "氢键给体"),
        ("氧化加成", "oxidative addition"),
        ("羰基", "carbonyl"),
        ("铁(II)六配位络合物", "six-coordinate iron(II) complex"),
        ("copper-zinc binuclear complex", "铜锌双核配合物"),
        ("transition state theory", "过渡态理论"),
        ("反应势垒", "reaction barrier"),
        ("离子簇", "ion cluster"),
        ("配体", "ligand"),
        ("水溶液", "aqueous solution"),
        ("非共价相互作用", "noncovalent interaction"),
        ("吸附", "adsorption"),
        ("化学吸附", "chemisorption"),
        ("红外光谱", "infrared spectroscopy"),
        ("Raman Spectroscopy", "拉曼光谱"),
        ("荧光", "fluorescence"),
        ("发光", "luminescence"),
        ("ZnO", "氧化锌"),
        ("氧空位", "oxygen vacancy"),
        ("氧化石墨烯", "graphene oxide"),
        ("聚乙二醇", "polyethylene glycol"),
        ("Li⁺", "锂离子"),
        ("CO₂", "二氧化碳"),
        ("SiO2", "二氧化硅"),
        ("电子结构", "electronic structure"),
        ("构象", "conformation"),
    ],
)
def test_exact_expressions_and_longer_overlapping_terms(term, translated):
    first, *others = options(term)
    assert first["kind"] == "equivalent" and first["text"] == translated
    assert all(item["kind"] == "related" for item in others)


@pytest.mark.parametrize(
    "source, expansion",
    [
        ("氢键", "hydrogen bond donor"),
        ("氢键", "hydrogen bond acceptor"),
        ("水二聚体", "water cluster"),
        ("氧化加成", "reductive elimination"),
        ("电解液", "electrolyte"),
        ("electrolyte", "电解液"),
        ("离子输运", "ionic conductivity"),
        ("transition state", "反应势垒"),
        ("同位素效应", "kinetic isotope effect"),
        ("发光", "fluorescence"),
    ],
)
def test_related_terms_are_never_presented_as_translations(source, expansion):
    assert [c["kind"] for c in options(source) if c["text"] == expansion] == ["related"]


def test_all_supported_pairs_keep_both_parts_in_order_with_no_extra_expansion():
    by_english = {entry["en"]: entry for entry in term_catalog()["entries"]}
    assert ("carbonyl", "oxidative addition") in PAIRS
    for a, b in PAIRS:
        for left, right in ((a, b), (b, a)):
            first, second = by_english[left], by_english[right]
            for source, target in (("zh", "en"), ("en", "zh")):
                entered = "  " + first[source] + "　 " + second[source] + " "
                output = first[target] + " " + second[target]
                assert options(entered) == [
                    {"text": output, "kind": "equivalent", "ids": [first["id"], second["id"]]}
                ]
                query._validate_terms([output], {}, ["cn_crossref"])
    assert options(EN_PAIR.upper())[0]["text"] == ZH_PAIR
    assert options(ZH_PAIR)[0]["text"] == EN_PAIR


@pytest.mark.parametrize(
    "word",
    [
        "C",
        "C++",
        "C/C++",
        "NO",
        "No",
        "no",
        "CO",
        "Co",
        "co",
        "CO/Co",
        "NO/No",
        "Co2",
        "co₂",
        "LI+",
        "nacl",
        "lICl",
        "NaCL",
        "zno",
        "SiO²",
        "FE(II)",
        "MD",
        "DFT",
        "HF",
        "IR",
        "TS",
        "PCA",
        "EC",
        "PC",
        "RDF",
        "氢键作用力分析",
        "乙二醇二甲醚新样品",
        "未知 羰基",
        "羰基氧化加成",
        "羰基 oxidative addition",
        "羰基 氧化 加成",
        "carbonyl oxidative",
        "carbonyl oxidative addition extra",
        "water dimer novel",
        "notwater dimer",
        "polyethylene oxide-beta",
        "private-diglyme",
        "氢键-013",
        "ZnO CO",
        "王某 private fixture",
        "我的私有实验 氢键",
        "氧化加成 有机化学",
        "ISSN 0253-2786 氧化加成",
        "0253-2786",
        "0000-0000",
        "ISSN 2041-1723",
        "未知学报",
        "《水二聚体》",
        "《氢键与机理》",
    ],
)
def test_unsupported_whole_lines_are_explained_without_partial_guesses(word):
    row = suggest_terms([word])["rows"][0]
    assert row["index"] == 0 and row["reason"] and not row["suggestions"]


def test_every_local_journal_and_print_or_electronic_issn_is_protected():
    for journal in cnjournals.catalog():
        names = [journal["name"], journal["english_name"], *journal["aliases"], *journal["issns"]]
        for name in names:
            row = suggest_terms([name])["rows"][0]
            assert "期刊" in row["reason"] and not row["suggestions"]
    for title in [
        "《有机化学》",
        "ISSN:0253-2786",
        "02532786",
        "1005-829x",
        "Chinese Journal of Organic Chemistry",
    ]:
        assert not options(title)


def test_positions_are_not_reordered_collapsed_or_echoed():
    phrases = ["有机化学", "CO", "Co", "二乙二醇二甲醚", "羰基", "羰基", "TEST-NO-ECHO 氢键", ZH_PAIR]
    before = deepcopy(phrases)
    response = suggest_terms(phrases)
    assert set(response) == {"version", "rows", "warnings"} and response["version"] == "1"
    assert phrases == before
    rows = response["rows"]
    assert [r["index"] for r in rows] == list(range(len(phrases)))
    assert all(set(r) == {"index", "reason", "suggestions"} for r in rows)
    assert rows[4]["suggestions"] == rows[5]["suggestions"]
    assert not rows[6]["suggestions"] and "TEST-NO-ECHO" not in json.dumps(response)
    assert rows[-1]["suggestions"][0]["text"] == EN_PAIR
    assert len(suggest_terms(["氢键"] * 12)["rows"]) == 12
    assert not options("a" * 96)


@pytest.mark.parametrize(
    "bad",
    [
        None,
        {},
        "氢键",
        [],
        ["a"] * 13,
        [None],
        [False],
        [42],
        [["氢键"]],
        [{"term": "氢键"}],
        [""],
        ["   "],
        ["a" * 97],
        ["water\x00"],
        ["水\u2028二聚体"],
        ["水\t二聚体"],
        ["氢\u200b键"],
        ["O 0.0 1.0 2.0"],
        ["SMILES O"],
        ["InChI text"],
        ["TEST-NO-ECHO.xyz"],
        ["https://example.invalid/TEST-NO-ECHO"],
        ["/tmp/TEST-NO-ECHO"],
        ["TEST-NO-ECHO@example.invalid"],
        ["api_key TEST-NO-ECHO"],
        ["Bearer TEST-NO-ECHO"],
        ["'a' & a"],
        ["水", "<script>TEST-NO-ECHO"],
    ],
)
def test_invalid_batch_rejected_before_per_line_matching(bad, monkeypatch):
    from molweave.literature import terms

    monkeypatch.setattr(terms, "_row", lambda *_: pytest.fail("unsafe batch reached matching"))
    with pytest.raises(ValueError) as err:
        suggest_terms(bad)
    assert "TEST-NO-ECHO" not in str(err.value)


def test_local_only_fresh_results_without_projects_or_providers(monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("lookup crossed the local term boundary")

    for module, name in (
        (query, "_systems"),
        (query, "_names"),
        (query, "build_preview"),
        (online, "retrieve"),
        (online, "HTTPSConnection"),
        (literature, "search_literature"),
        (literature, "preview_search"),
    ):
        monkeypatch.setattr(module, name, forbidden)
    first = term_catalog()
    pristine = deepcopy(first)
    first["entries"][0]["aliases"].append("TEST-PRIVATE")
    first["entries"][1].clear()
    first["warnings"].clear()
    assert term_catalog() == pristine
    modified = options("氢键")
    original = deepcopy(modified)
    modified[0]["ids"].clear()
    modified[1]["text"] = "TEST-PRIVATE"
    assert options("氢键") == original


@pytest.mark.parametrize("scope", ["《有机化学》", "0253-2786"])
def test_only_explicit_local_choice_changes_the_preview(scope):
    settings = {
        "sources": ["cn_crossref"],
        "page": 2,
        "limit": 9,
        "include_partial_dates": True,
        "date_from": "2025-01-01",
        "date_to": "2026-12-24",
        "as_of": date(2026, 12, 24),
    }
    entered = [scope, ZH_PAIR]
    preview = literature.preview_search({}, {}, terms=entered, **settings)
    untouched, proposed = suggest_terms(entered)["rows"]
    assert not untouched["suggestions"] and preview["terms"] == entered == [scope, ZH_PAIR]
    chosen = [scope, proposed["suggestions"][0]["text"]]
    after = literature.preview_search({}, {}, terms=chosen, **settings)
    old = preview["queries"][0]["params"]
    new = after["queries"][0]["params"]
    assert old["query.title"] == ZH_PAIR and new == {**old, "query.title": EN_PAIR}
    assert "issn:0253-2786" in old["filter"]
    for key in ("sources", "date_from", "date_to", "page", "limit", "include_partial_dates"):
        assert preview[key] == after[key] == settings[key]
