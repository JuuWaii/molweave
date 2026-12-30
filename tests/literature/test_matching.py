"""Synthetic phrases only. No provider calls or evidence judgements."""

import pytest

from molweave.literature import matching, reading
from molweave.literature.query import _systems, _validate_terms
from molweave.literature.search import local_candidate


@pytest.mark.parametrize(
    "query,yes,no",
    [
        (
            "CO",
            ["CO adsorption", "CO在铂表面", "ＣＯ / H₂O", "Co and CO"],
            [
                "Co",
                "co",
                "Co‐Adsorption",
                "co-adsorption",
                "Contrasting sites",
                "decomposition",
                "CO₂",
                "CO+",
                "CO⁻",
                "CO²⁺",
                "xCO",
                "CO_2",
                "C O",
                "C–O",
            ],
        ),
        (
            "Co",
            ["Co sites", "基底Co的吸附"],
            [
                "CO",
                "CO₂",
                "Co-adsorption",
                "Co‑Adsorption",
                "Co–deposition",
                "COATING",
                "Cobalt",
                "Co²⁺",
                "Co(II)",
                "CoO",
                "Co2",
                "CoCl₂",
            ],
        ),
        ("Li+", ["Li⁺迁移", "迁移：Li+"], ["Li", "Li₂", "Li+2", "Li++", "li+", "Li⁻"]),
        ("O₂⁻", ["O2−", "表面O₂⁻"], ["O2", "O²⁻", "O₂⁺", "O₂⁻⁻", "O20-"]),
        ("MoS₂", ["MoS2材料", "MoS₂"], ["MOS2", "MoS²", "MoS₂⁻", "MoS₂₀"]),
        ("Cl", ["Cl sites"], ["Cl⁻ions", "Cl−ions", "Cl⁻", "Cl2"]),
        ("TiO₂", ["TiO2.", "TiO₂ films"], ["TiO2.5", "TiO₂₁"]),
        ("CaCO3", ["CaCO₃(104)"], ["CaCo3", "CaCO₃₂", "CaCO₃⁺"]),
        (
            "Pt(111)",
            ["Pt (111)", "Pt（１ １ １）表面", "Pt(100), Pt(111)"],
            [
                "Pt(110)",
                "Pt(1110)",
                "Pt(100) and Pd(111)",
                "Pt and (111)",
                "Pt(111)2",
                "XPt(111)",
            ],
        ),
        ("Si (100)", ["Si(100)"], ["SiO₂(100)", "Si (101)", "SiO2 and (100)"]),
        (
            "CO adsorption",
            ["CO ADSORPTION", "对CO Adsorption的讨论"],
            [
                "Co adsorption",
                "CO₂ adsorption",
                "co-adsorption",
                "CO and adsorption",
            ],
        ),
        ("Pt(111) CO", ["Pt (111) CO"], ["Pt(111) Co", "Pt(100) CO on Pt(111)"]),
        ("IR", ["位点IR频移"], ["ir", "FIRE", "IRIS", "x_IR"]),
        (
            "adsorption",
            ["Adsorption", "ADSORPTION", "CO adsorption", "表面adsorption模型"],
            [
                "photoadsorption",
                "preAdsorption",
                "adsorptions",
                "site_adsorption",
            ],
        ),
        (
            "carbon monoxide",
            ["Carbon Monoxide", "CARBON-MONOXIDE"],
            [
                "carbons monoxide",
                "hydrocarbon monoxide",
                "carbon and monoxide",
            ],
        ),
        ("晶体硅", ["晶体硅的吸附"], ["晶体二氧化硅"]),
        ("水", ["水与氧化物"], ["water"]),
        ("CO.*", [], ["CO2", "CO"]),
        ("H", [], ["H", "CH", "H2"]),
        ("111", [], ["Pt(111)"]),
    ],
)
def test_same_literal_boundary_for_returned_title_and_unstored_abstract(query, yes, no):
    for positive, examples in ((True, yes), (False, no)):
        for sentence in examples:
            expected = [query] if positive else []
            assert matching.direct_hits(sentence, [query]) == expected, sentence
            assert reading.match_query_title(sentence, [query])[1] == expected, sentence


def test_fragments_are_real_words_and_never_reassemble_a_phrase():
    phrases = ["CO adsorption", "Pt (111)", "with Co", "MoS2 and surface", "CaCO3 powder"]
    title = "Co sites with photoadsorption and resurfaced MoS₂ / Pt(100) / CaCO₃"
    assert matching.partial_hits(title, phrases, []) == []
    assert matching.partial_hits("Adsorption and Surface", phrases, []) == ["adsorption", "surface"]
    assert matching.partial_hits("CO adsorption", phrases, ["CO adsorption"]) == []
    assert matching.partial_hits("Co adsorption", [*phrases, "adsorption"], ["adsorption"]) == []


def test_local_triage_and_explicit_query_have_distinct_short_term_policies():
    old = ["CO", "CO₂", "CO2", "Pt(111)", "Pt (111)", "hydrogen-bond", "hydrogen bond"]
    assert _validate_terms(old, {}, ["crossref"]) == old
    words = ["CO", "Co", "CO adsorption", "Co adsorption", "adsorption"]
    assert _validate_terms([*words, "Adsorption"], {}, ["crossref"]) == words
    result = reading.screen_titles({}, [{"id": "example", "title": "Co adsorption"}], ["CO", "Co"])
    assert result["terms"] == ["CO", "Co"] and "cobalt" in str(result["warnings"])
    row = result["rows"][0]
    assert row["status"] == "review" and not row["hits"] and "Co" in row["reason"]
    assert reading.match_query_title("Co adsorption", words)[1] == ["Co", "Co adsorption", "adsorption"]


def test_system_name_suggestions_do_not_expand_the_wrong_species():
    def names(value):
        return _systems({"systems": [{"name": value}]})

    assert names("CO₂") == ["carbon dioxide"]
    assert names("Co₂") == ["Co2"]
    assert "carbon dioxide" not in names("CO₂⁺")
    assert "carbon dioxide" not in names("CO²")
    assert names("CARBON DIOXIDE") == ["carbon dioxide"]


def test_import_claims_are_not_local_hits():
    claim = {
        "title": "Contrasting sites",
        "journal": "教学刊",
        "year": 2026,
        "authors": ["示例"],
        "title_hits": ["CO"],
        "abstract_hits": ["Co"],
        "equivalent_hits": ["一氧化碳"],
        "match_score": 99,
    }
    ref = local_candidate(claim, {"id": "example"}, "import")
    snap = ref["source_records"][0]
    assert not any(snap[key] for key in ("title_hits", "abstract_hits", "equivalent_hits"))
    assert ref["match_score"] == 0 and not ref["matched_terms"]
