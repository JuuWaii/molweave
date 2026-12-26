"""Provider fixtures do not contact an external API or imply verified publications."""

import json
from copy import deepcopy
from datetime import date, datetime

import pytest

from molweave import cnjournals
from molweave.literature import (
    online,
    preview_search,
    review_reference,
    search,
    search_literature,
)

TODAY = date(2026, 12, 22)
PROJECT = {
    "name": "internal private study",
    "direction": "聚醚对锂离子的配位 confidential",
    "systems": [
        {
            "id": "s1",
            "name": "二甘醇二甲醚与锂离子",
            "format": "xyz",
            "text": "4\nPRIVATE COORDINATES\n",
        }
    ],
}
PLAN = {
    "id": "xtb-gfn2",
    "method": "GFN2-xTB",
    "basis": "内置参数化原子轨道",
    "keywords": ["ion solvation", "lithium ion", "private keyword"],
}
SOURCES = ["crossref", "europe_pmc", "openalex", "cnjournals"]
DIGLYME = [
    "diglyme",
    "lithium ion",
    "GFN2-xTB",
    "polyether coordination",
    "ion solvation",
    "semiempirical tight binding",
]


def options(preview):
    return {k: preview[k] for k in ("terms", "sources", "date_from", "date_to", "limit")}


def crossref(doi="10.5555/test", title="Diglyme lithium ion"):
    return {
        "DOI": doi,
        "title": [title],
        "container-title": ["Fixture Journal"],
        "type": "journal-article",
        "author": [{"given": "B", "family": "Tester"}],
        "volume": "7",
        "page": "1-3",
        "published-online": {"date-parts": [[2026, 2, 4]]},
    }


def europe(doi="10.5555/test"):
    return {
        "doi": doi,
        "source": "MED",
        "id": "123",
        "pmcid": "PMC123",
        "title": "Diglyme lithium ion",
        "language": "eng",
        "pubTypeList": {"pubType": ["Journal Article"]},
        "journalInfo": {"journal": {"title": "Fixture Journal"}, "volume": "7", "issue": "2"},
        "authorList": {
            "author": [{"lastName": "Tester", "firstName": "B", "affiliation": "never retain"}]
        },
        "firstPublicationDate": "2026-02-04",
        "pageInfo": "1-3",
        "abstractText": "Simulated GFN2-xTB steps. Do not retain full abstract.",
        "fullTextUrlList": {"fullTextUrl": [{"url": "https://untrusted.example"}]},
    }


def alex(doi="10.5555/test"):
    return {
        "doi": doi,
        "id": "https://openalex.org/W123",
        "title": "Diglyme lithium ion",
        "publication_date": "2026-02-04",
        "language": "en",
        "type": "article",
        "is_retracted": False,
        "primary_location": {"source": {"display_name": "Fixture Journal", "type": "journal"}},
        "authorships": [{"author": {"display_name": "B Tester"}}],
        "biblio": {"volume": "7", "first_page": "1", "last_page": "3"},
    }


def domestic():
    return {
        "title": "测试用题录",
        "authors": ["测试作者"],
        "year": 2025,  # Only full years through 2025 fit the default domestic window.
        "journal": "示例刊物",
        "source": "cnjournals",
        "language": "zh",
        "country": "CN",
        "domestic": True,
    }


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("水二聚体", "water dimer"),
        ("二甘醇二甲醚与锂离子", "diglyme"),
        ("乙醇", "ethanol"),
        ("晶体硅", "silicon"),
        ("二氧化碳", "carbon dioxide"),
        ("甲基自由基", "methyl radical"),
        ("Cu(111)面", "Cu(111)"),
        ("MOF-5", "MOF-5"),
        ("聚甲基丙烯酸甲酯", "PMMA"),
        ("sodium ion", "sodium ion"),
        ("聚乙烯薄膜", "polyethylene"),
        ("氧化石墨烯", "graphene oxide"),
        ("Fe（Ⅱ） complexes", "iron(II)"),
        ("铁（Ⅲ）络合物", "iron(III)"),
        ("Cu(II)–Zn(II) dinuclear complex", "copper zinc"),
        ("LiCl in THF", "lithium chloride"),
        ("light-emitting conjugated polymers", "conjugated polymer"),
    ],
)
def test_safe_dictionary_disclosure(name, expected, monkeypatch):
    monkeypatch.setattr(online, "_json_request", lambda *_: pytest.fail("no preview network"))
    p = deepcopy(PROJECT)
    p["systems"][0]["name"] = name
    view = preview_search(p, PLAN, as_of=TODAY)
    assert view["terms"][0] == expected and view["sources"] == SOURCES[:2]
    assert view["date_from"] == "2024-12-22" and view["date_to"] == "2026-12-22"
    assert "GFN2-xTB" in view["terms"]
    assert "private" not in json.dumps(view).casefold() and "confidential" not in json.dumps(view)
    assert preview_search(p, PLAN, as_of=TODAY, **options(view)) == view


@pytest.mark.parametrize(
    ("name", "direction", "expected"),
    [
        ("铁(II)六配位络合物", "高自旋低自旋态能差", ["iron(II)", "six-coordinate", "spin state"]),
        (
            "铜锌双核配合物",
            "桥联配体改变磁交换耦合",
            ["copper zinc", "binuclear complex", "magnetic exchange"],
        ),
        (
            "四氢呋喃中的氯化锂",
            "显式离子对解离",
            ["lithium chloride", "tetrahydrofuran", "ion pair dissociation"],
        ),
        ("发光共轭高分子", "共轭长度对吸收的影响", ["conjugated polymer", "conjugation length"]),
        ("SiO2/水", "界面润湿", ["silica", "water", "wettability"]),
    ],
)
def test_system_and_mechanism_terms_are_suggestions_only(name, direction, expected):
    project = {"systems": [{"name": name + " 私有批号"}], "direction": direction}
    view = preview_search(project, PLAN, sources=SOURCES, as_of=TODAY)
    assert view["terms"][: len(expected)] == expected
    assert view["queries"][0]["params"]["query.title"] == expected[0]
    assert "私有批号" not in str(view) and name not in str(view)
    edited = preview_search(project, PLAN, terms=["polyether"], sources=SOURCES, as_of=TODAY)
    assert edited["terms"] == ["polyether"]
    assert expected[0] not in str(edited["queries"])


def test_mechanism_only_does_not_fabricate_system():
    project = {"systems": [{"name": "气相顺反异构化"}], "direction": "动力学同位素效应"}
    view = preview_search(project, PLAN, as_of=TODAY)
    assert not view["systems"] and view["warnings"]
    assert view["terms"][:2] == ["cis-trans isomerization", "kinetic isotope effect"]


def test_unrecognized_system_use_checked_formula_only():
    p = {"systems": [{"id": "s1", "name": "not-recognised", "text": "CCO", "format": "smiles"}]}
    view = preview_search(p, PLAN, as_of=TODAY)
    assert view["warnings"] and not view["systems"] and "CCO" not in str(view)
    assert preview_search(p, PLAN, as_of=TODAY, **options(view)) == view
    p["structures"] = [{"id": "s1", "formula": "C2H6O"}]
    assert preview_search(p, PLAN)["terms"][0] == "C2H6O"
    with pytest.raises(ValueError):
        preview_search(p, PLAN, terms=["CCO"])


@pytest.mark.parametrize(
    "invalid",
    [
        {"terms": []},
        {"terms": ["a"] * 13},
        {"terms": ["a" * 97]},
        {"terms": [" "]},
        {"terms": ["file:///data"]},
        {"terms": ["https://host.example"]},
        {"terms": ["credentials.pem"]},
        {"terms": ["token\n123"]},
        {"terms": ["C 0.0 0.0 0.0"]},
        {"terms": ["Bearer sample"]},
        {"terms": [None]},
        {"sources": ["raw"]},
        {"sources": ["crossref", "crossref"]},
        {"sources": []},
        {"date_from": "2025-12-32"},
        {"date_to": "2026-12-23"},
        {"date_to": "0001-01-01"},
        {"date_to": "2025-03-01", "date_from": "2025-03-02"},
        {"limit": True},
        {"limit": 0},
        {"limit": 51},
    ],
)
def test_invalid_preview(invalid):
    with pytest.raises(ValueError):
        preview_search(PROJECT, PLAN, as_of=TODAY, **invalid)


def test_permission_preserves_legacy_and_deleted_terms(monkeypatch):
    calls = []
    monkeypatch.setattr(online, "_request", lambda params: calls.append(params) or [])
    monkeypatch.setattr(online, "_request_europe_pmc", lambda _: pytest.fail("unexpected Europe PMC"))
    view = preview_search(
        PROJECT,
        PLAN,
        as_of=TODAY,
        terms=["ethanol", "infrared spectroscopy"],
        sources=["crossref"],
        limit=4,
    )
    assert not calls
    search_literature(PROJECT, PLAN, as_of=TODAY, **options(view))
    assert not calls
    with pytest.raises(ValueError):
        search_literature(PROJECT, PLAN, online=True, sources=["crossref"])
    search_literature(PROJECT, PLAN, as_of=TODAY, online=True, **options(view))
    assert calls == [view["queries"][0]["params"]]
    assert calls[0]["query.title"] == "ethanol"
    assert "diglyme" not in str(calls) and "GFN2-xTB" not in str(calls)
    search_literature(PROJECT, PLAN, as_of=TODAY, online=True)
    assert "query.title" not in calls[-1] and "diglyme" not in str(calls[-1])
    assert len(calls) == 2


def test_four_sources_deduplicate_keep_hits_and_inert_text(monkeypatch):
    calls = {}

    def fake(source, params):
        calls[source] = params
        if source == "crossref":
            return {"status": "ok", "message": {"items": [crossref("https://doi.org/10.5555/TEST")]}}
        if source == "openalex":
            return {"results": [alex(), alex(None), {**alex("10.5555/gone"), "is_retracted": True}]}
        return {"resultList": {"result": [europe()]}}

    monkeypatch.setattr(online, "_json_request", fake)

    def domestic_search(terms, start, end, limit):
        assert terms == DIGLYME and start == "1000-01-01" and end == "2026-12-22" and limit == 13
        return [domestic()]

    monkeypatch.setattr(cnjournals, "search", domestic_search)
    view = preview_search(
        PROJECT, PLAN, terms=DIGLYME, sources=SOURCES, limit=13, as_of=TODAY, date_from="1000-01-01"
    )
    assert "query.title=diglyme" in view["queries"][0]["query"]
    assert view["queries"][0]["params"]["query.bibliographic"] == " ".join(DIGLYME)
    assert not calls
    refs = search_literature(PROJECT, PLAN, online=True, as_of=TODAY, **options(view))
    assert all(calls[q["source"]] == q["params"] for q in view["queries"][:3])
    assert refs.search_info["returned"] == 2
    assert len(refs.search_info["providers"]) == 4
    online_refs = [r for r in refs if "builtin" not in r["sources"]]
    assert len(online_refs) == 2 and not any(r["verified"] for r in online_refs)
    duplicate = next(r for r in online_refs if r["doi"])
    assert duplicate["sources"] == SOURCES[:3] and len(duplicate["source_records"]) == 3
    assert duplicate["url"] == "https://doi.org/10.5555/test"
    assert "GFN2-xTB" in duplicate["matched_terms"] and "摘要命中" in duplicate["relevance"]
    assert datetime.fromisoformat(duplicate["searched_at"]).tzinfo
    assert (
        "never retain" not in str(refs)
        and "Do not retain" not in str(refs)
        and "untrusted.example" not in str(refs)
    )
    china = next(r for r in online_refs if not r["doi"])
    assert china["domestic"] and china["bibliography_exportable"] and not china["url"]


def test_partial_results_and_timeout_do_not_reveal_provider_errors(monkeypatch):
    def network(source, params):
        if source == "crossref":
            raise TimeoutError("SECRET")
        if source == "europe_pmc":
            return {"resultList": {"result": [{}, europe(None)]}}
        raise OSError("SECRET")

    monkeypatch.setattr(online, "_json_request", network)
    refs = search_literature(
        PROJECT, PLAN, online=True, terms=DIGLYME, sources=SOURCES[:3], as_of=TODAY
    )
    assert [s["status"] for s in refs.search_info["providers"]] == ["timeout", "partial", "error"]
    assert "SECRET" not in str(refs.search_info) + str(refs.warnings)
    assert any(r["sources"] == ["europe_pmc"] and not r["doi"] for r in refs)
    assert any(r["verified"] and r["sources"] == ["builtin"] for r in refs)


def test_artificial_day_precision_never_promotes_a_month_only_publication(monkeypatch):
    row = {**europe(), "firstPublicationDate": "2025-08-01"}
    row["journalInfo"]["dateOfPublication"] = "2025 Aug"
    monkeypatch.setattr(online, "_request_europe_pmc", lambda params: [row])
    refs = search_literature(
        PROJECT, PLAN, online=True, terms=DIGLYME, sources=["europe_pmc"], as_of=TODAY
    )
    r = next(r for r in refs if r["doi"] == row["doi"])
    assert r["date"] == "2025-08" and not r["in_window"] and r["bibliography_exportable"]
    with pytest.raises(ValueError):
        review_reference(
            r,
            PLAN,
            {"confirmed": True, "doi": r["doi"], "plan_id": PLAN["id"], "reference_id": r["id"]},
            as_of=TODAY,
        )


def test_history_search_does_not_widen_strict_window(monkeypatch):
    historical = {**crossref(), "published-online": {"date-parts": [[2010, 6, 13]]}}
    monkeypatch.setattr(online, "_request", lambda params: [historical, crossref("10.5555/outside")])
    refs = search_literature(
        PROJECT,
        PLAN,
        online=True,
        terms=DIGLYME,
        sources=["crossref"],
        date_from="2009-01-01",
        date_to="2010-06-13",
        as_of=TODAY,
    )
    fresh = [r for r in refs if "crossref" in r["sources"]]
    assert len(fresh) == 1 and fresh[0]["year"] == 2010 and not fresh[0]["in_window"]
    assert fresh[0]["bibliography_exportable"] and not fresh[0]["verified"]


def test_xtb_force_scope_and_ion_reference():
    refs = search_literature(PROJECT, PLAN, as_of=TODAY)
    qcml = next(r for r in refs if r["doi"] == "10.1038/s41597-025-04720-7")
    assert qcml["eligible"] == {"jcr": True, "cas": True} and "原子力" in qcml["relevance"]
    assert not next(r for r in refs if r["doi"] == "10.1038/s41467-025-59955-0")["verified"]
    for pid, method in [("cluster-wb97xd", "wB97XD"), ("ion-shell-md", "MD")]:
        refs = search_literature(PROJECT, {**PLAN, "id": pid, "method": method}, as_of=TODAY)
        assert next(r for r in refs if r["doi"] == "10.1038/s41467-026-76363-0")["verified"]


def test_continuum_evidence_is_explicit_for_each_catalog_step():
    papers = {paper["doi"]: paper["support"] for paper in search._catalog()}
    assert papers["10.1038/s41467-025-59955-0"][0]["model"] == "GBSA"
    assert all("model" not in step for step in papers["10.1038/s41467-026-76363-0"])
    for steps in papers.values():
        for step in steps:
            if "model" in step:
                assert step["model"] in step["description"]


def test_exact_formula_chinese_english_and_all_time_message():
    p = {"systems": [{"name": "Fe₂O₃", "format": "description"}], "direction": "表面吸附"}
    view = preview_search(p, PLAN, date_from="1000-01-01", as_of=TODAY)
    assert view["terms"][:2] == ["Fe2O3", "adsorption"]
    assert "普通书目" in str(view["warnings"]) and "严格参考文献" in str(view["warnings"])
    assert "普通书目并导出 RIS 或 ENW" in str(view["warnings"])
    assert "仅严格参考文献限定近两年" in str(view["warnings"])
    assert all(q["query"].startswith("GET https://") for q in view["queries"])
    assert "query.title=Fe2O3" in view["queries"][0]["query"]


def test_multiword_diglyme_title_and_other_matching_words_control_ranking(monkeypatch):
    rows = [
        crossref("10.5555/a", "Diglyme electrolyte"),
        crossref("10.5555/b", "Lithium cation with diglyme solvation shell"),
        crossref("10.5555/c", "Study of GFN2-xTB"),
    ]
    monkeypatch.setattr(online, "_request", lambda p: rows)
    result = search_literature(
        PROJECT, PLAN, online=True, terms=DIGLYME, sources=["crossref"], as_of=TODAY
    )
    (first, *_) = [r for r in result if "crossref" in r["sources"]]
    assert first["doi"] == "10.5555/b" and "solvation" in first["partial_title_hits"]
    assert "部分命中" in first["relevance"] and not first["verified"]


DEFECT_PLAN = {
    "id": "defect-hse06",
    "method": "HSE06",
    "basis": "平面波 / 含所需半芯态的 PAW 数据集",
    "keywords": [
        "defect formation energy",
        "periodic DFT",
        "electronic structure",
        "oxygen vacancy",
        "zinc oxide",
        "hybrid functional",
        "HSE06",
    ],
}


@pytest.mark.parametrize(
    ("name", "direction"),
    [
        ("铝掺杂氧化锌纳米薄膜", "氧空位电子结构与载流子浓度变化"),
        ("Al-doped ZnO", "oxygen vacancies and carrier density"),
        ("aluminium-doped zinc oxide", "oxygen vacancy and carrier concentration"),
    ],
)
def test_doped_oxide_query_discloses_known_terms_only(name, direction):
    project = {"systems": [{"name": name + " batch-private"}], "direction": direction}
    preview = preview_search(project, DEFECT_PLAN, sources=SOURCES, as_of=TODAY)
    assert preview["terms"][0] == "zinc oxide"
    assert {"oxygen vacancy", "carrier concentration", "aluminum doping", "HSE06"} <= set(
        preview["terms"]
    )
    assert preview["queries"][0]["params"]["query.title"] == "zinc oxide"
    assert "batch-private" not in str(preview)
    changed = preview_search(project, DEFECT_PLAN, terms=["ZnO"], sources=SOURCES, as_of=TODAY)
    assert "HSE06" not in str(changed["queries"]) and "doping" not in str(changed["queries"])


def test_hse_defect_step_is_not_a_claim_about_zno_charge_states_or_conductivity(tmp_path):
    from molweave.literature import apply_rankings, export_endnote

    rows = search_literature({}, DEFECT_PLAN, as_of=TODAY)
    items = {r["doi"]: r for r in rows}
    indium = items["10.1038/s41467-026-72876-w"]
    assert indium["eligible"] == {"jcr": True, "cas": True}
    assert indium["coverage"] == "method" and indium["scie"]
    assert indium["cited_method"] == "HSE06" and indium["cited_basis"] == "平面波 PAW"
    assert {"defect_states", "vacancy", "periodic"} <= set(indium["matched_topics"])
    assert {"zno", "defect", "carriers"}.isdisjoint(indium["matched_topics"])
    assert all(
        point in indium["relevance"] for point in ("图 7d", "In₂O₃", "未验证铝掺杂 ZnO", "载流子浓度")
    )
    assert items["10.1038/s41598-026-40769-z"]["eligible"] == {"jcr": True, "cas": False}
    for doi, caveat in [
        ("10.1038/s41467-025-58004-0", "28%"),
        ("10.1038/s41598-026-37977-y", "纯 ZnO"),
    ]:
        assert not items[doi]["verified"] and caveat in items[doi]["relevance"]
        assert items[doi]["coverage"] == "candidate"
    assert apply_rankings([indium], {}, as_of=date(2028, 5, 14))[0]["verified"]
    assert not apply_rankings([indium], {}, as_of=date(2028, 5, 15))[0]["verified"]
    export_endnote([indium], tmp_path)
    for ext in ("ris", "enw"):
        exported = (tmp_path / f"references.{ext}").read_text(encoding="utf-8")
        assert "未验证铝掺杂 ZnO" in exported and indium["doi"] in exported


@pytest.mark.parametrize(
    "patch",
    [
        {"keywords": ["periodic DFT", "oxygen vacancy", "defect formation energy"]},
        {"id": "defect-neutrality"},
        {"method": "HSE03"},
    ],
)
def test_no_automatic_transfer_to_other_defect_steps(patch):
    rows = search_literature({}, {**DEFECT_PLAN, **patch}, as_of=TODAY)
    assert not any(r["verified"] for r in rows if r["cited_method"].startswith("HSE06"))
