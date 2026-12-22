"""Real article cases with deterministic dates. Tests never need network access."""

import json
from copy import deepcopy
from datetime import date, timedelta

import pytest

from molweave.literature import apply_rankings, online, preview_search, search_literature
from molweave.literature.search import _catalog, window_start

TODAY = date(2026, 12, 21)
HB = {
    "id": "binding-wb97xd",
    "method": "wB97XD",
    "basis": "6-31++G(d,p)",
    "keywords": ["hydrogen bond", "noncovalent interaction"],
}


def find_result(refs, doi):
    return next(r for r in refs if r["doi"] == doi)


@pytest.mark.parametrize("extra", [[], ["polyether", "lithium ion"]])
def test_ion_coordination_does_not_claim_transition_metal_or_system_evidence(extra):
    keywords = ["ion solvation", "coordination chemistry", *extra]
    plan = {"id": "xtb-gfn2", "method": "GFN2-xTB", "keywords": keywords}
    assert preview_search({}, plan, as_of=TODAY)["terms"][:2] == keywords[:2]
    refs = search_literature({}, plan, as_of=TODAY)
    ref = find_result(refs, "10.1038/s41597-025-04720-7")
    assert [r for r in refs if r["method_verified"]] == [ref]
    assert ref["coverage"] == "method" and ref["matched_topics"] == ["singlepoint", "forces"]
    assert "本条未核实 " + "、".join(keywords) + "。" in ref["relevance"]
    assert all("transition metal" not in r["relevance"] for r in refs)


def test_only_explicit_transition_metal_plans_match_metal_evidence():
    generic = {"method": "PBE0", "keywords": ["coordination chemistry", "spin state"]}
    refs = search_literature({}, generic, as_of=TODAY)
    assert refs and not any(r["method_verified"] for r in refs)
    specific = {"method": "PBE0", "keywords": ["transition metal", "spin state"]}
    copper = {**generic, "keywords": ["transition metal", *generic["keywords"]]}
    matches = search_literature({}, copper, as_of=TODAY)
    assert matches == search_literature({}, specific, as_of=TODAY)
    ref = find_result(matches, "10.1038/s41467-026-72230-0")
    assert ref["verified"] and ref["matched_topics"] == ["metal", "spin"]


def test_real_hbond_and_independent_evidence(monkeypatch):
    monkeypatch.setattr(online, "_request", lambda _: pytest.fail("不应联网"))
    p = deepcopy(HB)
    refs = search_literature({}, p, as_of=TODAY)
    assert p == HB
    r = find_result(refs, "10.3390/molecules30234525")
    assert r["date"] == "2025-11-23"
    assert r["coverage"] == "method_basis"
    assert r["authors"][1] == "Bąkowicz, Julia"
    assert r["scie"] and r["issn"] == "1420-3049"
    assert r["eligible"] == {"jcr": True, "cas": False}
    assert r["rankings"]["cas"][0]["rank"] == "3"
    assert all(row["rank"] == "Q2" and row["jif"] == "5.1" for row in r["rankings"]["jcr"])
    assert "PMC12692938" in r["evidence"] and "2025" in r["quartile_source"]
    cas = find_result(refs, "10.1038/s41467-025-58313-4")
    assert cas["eligible"]["cas"] and cas["coverage"] == "method"
    assert cas["cited_basis"] != p["basis"] and "部分覆盖" in cas["relevance"]
    assert len({r["id"] for r in refs}) == len({r["doi"] for r in refs}) == len(refs)
    assert not refs[-1]["verified"]
    json.dumps(refs, allow_nan=False)
    r["authors"].clear()
    assert find_result(search_literature({}, p, as_of=TODAY), r["doi"])["authors"]


def test_teaching_reference_never_certifies_water_interaction():
    plan = {**HB, "method": "HF", "basis": "STO-3G", "task": "cp", "id": "hf-sto3g"}
    refs = search_literature({}, plan, as_of=TODAY)
    assert refs and refs.warnings
    assert all(not r["verified"] for r in refs)
    assert "起始几何" in find_result(refs, "10.3390/molecules30153147")["relevance"]


@pytest.mark.parametrize(
    ("method", "keywords", "expected"),
    [
        ("wB97XD", ["transition state", "intrinsic reaction coordinate"], "wB97XD"),
        ("MP2", ["noncovalent interaction", "counterpoise"], "MP2"),
        ("PBE0", ["hydrogen bond", "noncovalent interaction", "BSSE"], "PBE0-D3(BJ)"),
        ("PBE1PBE", ["Raman spectroscopy"], "PBE0-D3(BJ)"),
        ("B3LYP", ["infrared spectroscopy"], "B3LYP"),
        ("B3LYP", ["NMR"], "B3LYP"),
        ("B3LYP", ["UV-Vis", "TD-DFT"], "TD-B3LYP"),
        ("wB97XD", ["conformational analysis"], "wB97XD"),
        ("PBE-D3", ["periodic DFT", "adsorption"], "PBE-D3"),
        ("SA-CASSCF / NEVPT2", ["transition metal", "spin state"], "SA-CASSCF/NEVPT2"),
        ("wB97XD", ["radical"], "wB97XD"),
        ("MD", ["polymer", "molecular dynamics", "glass transition"], "MD"),
        ("MD", ["contact angle", "molecular dynamics"], "MD"),
        ("MD", ["molecular dynamics", "radial distribution function"], "MD"),
        ("MD", ["ion transport", "molecular dynamics", "ionic conductivity"], "MD"),
        ("几何统计", ["radius of gyration"], "Rg"),
        ("静电嵌入 QM/MM", ["polymer", "QM/MM"], "QM/MM"),
        ("B3LYP", ["NBO", "electronic structure"], "B3LYP"),
        ("wB97XD", ["QTAIM", "electronic structure"], "wB97XD"),
        ("wB97XD", ["NCI", "noncovalent interaction"], "RDG"),
        ("GW / BSE", ["exciton", "UV-Vis"], "GW/BSE"),
        ("ETKDGv3 + MMFF94s", ["ETKDGv3", "conformational analysis"], "ETKDGv3 + MMFF94s"),
        ("PBE1PBE", ["reaction kinetics", "kinetic isotope effect"], "TST"),
    ],
)
def test_supported_method_steps(method, keywords, expected):
    refs = search_literature({}, {"method": method, "keywords": keywords}, as_of=TODAY)
    assert any(r["verified"] and r["cited_method"] == expected for r in refs)
    assert all(r["verified"] == any(r["eligible"].values()) for r in refs)
    assert all("https://" in r["evidence"] and "SCIE" in r["evidence"] for r in refs)


def test_catalog_has_unique_article_ids_and_evidence():
    papers = _catalog()
    assert len({p["doi"] for p in papers}) == len({p["pmcid"] for p in papers}) == len(papers)
    for p in papers:
        assert online.doi_key(p["doi"]) == p["doi"]
        assert p["authors"] and p["title"] and p["volume"] and p["issue"] and p["article_number"]
        assert date.fromisoformat(p["date"]) <= TODAY
        assert all(set(s["topics"]) <= online.TOPICS.keys() for s in p["support"])


def test_expiration_and_leap_boundaries():
    assert window_start(date(2028, 2, 29)) == date(2026, 2, 28)
    assert window_start(date(2026, 3, 1)) == date(2024, 3, 1)
    refs = search_literature({}, HB, as_of=TODAY)
    ref = find_result(refs, "10.3390/molecules30234525")
    end = date(2027, 11, 23)
    assert apply_rankings([ref], {}, as_of=end)[0]["verified"]
    assert not apply_rankings([ref], {}, as_of=end + timedelta(days=1))[0]["verified"]
    assert not apply_rankings([ref], {}, as_of=date(2025, 11, 22))[0]["in_window"]
    assert apply_rankings([ref], {}, as_of=date(2025, 11, 23))[0]["in_window"]
    assert ref["verified"]
    assert not search_literature({}, HB, as_of=date(2030, 3, 1))


def _crossref_item(doi="10.5555/example", day=(2026, 12, 21)):
    return {
        "DOI": doi,
        "type": "journal-article",
        "title": ["<i>fixture</i> &amp; title"],
        "container-title": ["Nature Communications"],
        "ISSN": ["2041-1723"],
        "author": [{"family": "Fixture", "given": "Name"}],
        "published-online": {"date-parts": [list(day)]},
    }


def test_online_fixed_public_query_and_no_auto_promotion(monkeypatch):
    calls = []

    def fetch(params):
        calls.append(params)
        return [
            _crossref_item(),
            _crossref_item("https://doi.org/10.5555/EXAMPLE"),
            _crossref_item("doi:10.3390/MOLECULES30234525"),
            _crossref_item("10.5555/old", (2024, 12, 20)),
            _crossref_item("10.5555/start", (2024, 12, 21)),
            _crossref_item("10.5555/future", (2026, 12, 22)),
            _crossref_item("10.5555/month", (2026, 1)),
            _crossref_item("10.5555/invalid", (2026, 2, 30)),
            None,
            {"DOI": "bad"},
            {**_crossref_item("10.5555/print"), "published-print": {"date-parts": [[2023, 1, 1]]}},
            {**_crossref_item("10.5555/retraction"), "update-to": [{}]},
        ]

    monkeypatch.setattr(online, "_request", fetch)
    project = {
        "name": "private name",
        "systems": [{"text": "private SMILES"}],
        "direction": "private topic",
    }
    plan = {**HB, "keywords": [*HB["keywords"], "private keyword"], "basis": "private basis"}
    refs = search_literature(project, plan, online=True, as_of=TODAY)
    assert len(calls) == 1 and "private" not in json.dumps(calls)
    assert calls[0]["query.bibliographic"] == "hydrogen bond noncovalent interaction wB97XD"
    assert "from-pub-date:2024-12-21" in calls[0]["filter"]
    online_refs = [r for r in refs if not r["metadata_verified"]]
    assert sorted(r["doi"] for r in online_refs) == [
        "10.5555/example",
        "10.5555/month",
        "10.5555/start",
    ]
    assert all(not r["verified"] and r["scie"] for r in online_refs)
    assert find_result(refs, "10.3390/molecules30234525")["metadata_verified"]
    assert "日期不完整" in find_result(refs, "10.5555/month")["evidence"]
    assert find_result(refs, "10.5555/example")["title"] == "fixture & title"


def test_explicit_consent_and_outage(monkeypatch):
    def failed(_):
        raise TimeoutError("private")

    monkeypatch.setattr(online, "_request", failed)
    refs = search_literature({}, HB, online=True, as_of=TODAY)
    assert refs == search_literature({}, HB, as_of=TODAY)
    assert "Crossref" in refs.warnings[0] and "private" not in str(refs.warnings)
    with pytest.raises(ValueError):
        search_literature({}, HB, online="yes")
    assert not search_literature({}, {"keywords": ["unauthorized"]}, online=True, as_of=TODAY)


def test_pbe0_dimer_single_point_is_distinct_from_counterpoise():
    plan = {
        "id": "pbe0-svp",
        "method": "PBE0",
        "basis": "def2-SVP",
        "keywords": ["hydrogen bond", "noncovalent interaction", "counterpoise"],
    }
    refs = search_literature({}, plan, as_of=TODAY)
    ref = find_result(refs, "10.1038/s41467-025-65637-8")
    assert ref["verified"] and ref["eligible"]["cas"]
    assert ref["coverage"] == "method" and "部分覆盖" in ref["relevance"]
    assert "反平衡" in ref["relevance"] and "cp" not in ref["matched_topics"]
    assert any(r["verified"] and "cp" in r["matched_topics"] for r in refs)
    orbitals = search_literature({}, dict(plan, keywords=["electronic structure"]), as_of=TODAY)
    assert find_result(orbitals, ref["doi"])["coverage"] == "method_basis"
    td = search_literature({}, dict(plan, id="td-pbe0", keywords=["UV-Vis"]), as_of=TODAY)
    assert find_result(td, ref["doi"])["cited_method"] == "TD-PBE0"


def test_iper_supports_relative_pka_not_absolute_cycle():
    plan = {"id": "pka-relative", "method": "B3LYP", "keywords": ["pKa"]}
    doi = "10.1038/s41467-025-58622-8"
    ref = find_result(search_literature({}, plan, as_of=TODAY), doi)
    assert ref["eligible"]["cas"] and ref["coverage"] == "analysis"
    assert "IPER" in ref["relevance"] and "甲酸" in ref["relevance"]
    plan["id"] = "pka-cycle"
    assert not find_result(search_literature({}, plan, as_of=TODAY), doi)["verified"]


@pytest.mark.parametrize(
    "terms",
    [
        ["radial distribution function", "liquid structure"],
        ["wettability", "contact angle", "adsorption"],
        ["ion transport", "diffusion", "radial distribution function"],
    ],
)
def test_aimd_samples_are_distinguished_from_classical_md(terms):
    keywords = ["ab initio molecular dynamics", "molecular dynamics", *terms]
    refs = search_literature({}, {"method": "PBE-D3", "keywords": keywords}, as_of=TODAY)
    qualified = [r for r in refs if r["verified"]]
    assert qualified and all("aimd" in r["matched_topics"] for r in qualified)


@pytest.mark.parametrize(
    ("method", "keywords", "topic"),
    [
        ("等权 Kabsch 对齐与 RMSD", ["RMSD", "conformational analysis"], "rmsd"),
        ("几何统计", ["radius of gyration", "conformational analysis"], "shape"),
        ("GCMC", ["grand canonical Monte Carlo", "adsorption"], "gcmc"),
        ("PBE", ["periodic DFT", "defect formation energy"], "defect"),
    ],
)
def test_specialized_steps_are_kept_separate(method, keywords, topic):
    refs = search_literature({}, {"method": method, "keywords": keywords}, as_of=TODAY)
    qualified = [r for r in refs if r["verified"]]
    assert qualified and all(topic in r["matched_topics"] for r in qualified)
    if topic == "gcmc":
        assert all(r["cited_method"] == "GCMC" for r in qualified)
