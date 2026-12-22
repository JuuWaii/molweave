"""Method and medium must be evidenced together. All calls are offline."""

from datetime import date

import pytest

from molweave.literature import (
    apply_rankings,
    export_endnote,
    normalize_references,
    preview_search,
    review_reference,
    search_literature,
)

TODAY = date(2026, 12, 22)
PLAN = {
    "id": "xtb-alpb",
    "method": "GFN2-xTB",
    "basis": "内置参数化原子轨道",
    "solvent": "acetonitrile",
    "solvent_model": "ALPB",
    "convention": "gsolv",
    "keywords": ["GFN2-xTB", "ALPB", "implicit solvation", "analytical linearized Poisson-Boltzmann"],
}
PAIRED = "10.3390/nano16201316"
PREOPT = "10.3390/molecules31193422"
OPTIMIZED = "10.1038/s41467-026-77857-7"
ALPB_ONLY = "10.1038/s42004-025-01881-9"


def test_public_alpb_terms_ignore_untrusted_solvent_and_manual_terms_win():
    project = {
        "name": "private-project",
        "systems": [{"name": "二甘醇二甲醚与锂离子", "format": "xyz", "text": "private-input"}],
    }
    view = preview_search(project, PLAN, as_of=TODAY)
    assert view["terms"][:2] == ["diglyme", "lithium ion"]
    assert {"GFN2-xTB", "ALPB", "acetonitrile", "implicit solvation"} <= set(view["terms"])
    assert "private-" not in str(view)
    private = {**PLAN, "solvent": "private-sample"}
    assert "private-" not in str(preview_search(project, private, as_of=TODAY))
    manual = preview_search(project, PLAN, as_of=TODAY, terms=["solvation"])
    assert manual["terms"] == ["solvation"] and all("ALPB" not in q["url"] for q in manual["queries"])


def test_alpb_only_direct_fixed_geometry_evidence_qualifies(tmp_path):
    rows = search_literature({}, PLAN, as_of=TODAY)
    refs = {r["doi"]: r for r in rows}
    assert set(refs) == {PAIRED, PREOPT, OPTIMIZED, ALPB_ONLY}
    direct = refs[PAIRED]
    assert direct["coverage"] == "method" and direct["method_verified"]
    assert direct["eligible"] == {"jcr": True, "cas": False}
    assert "同一几何" in direct["relevance"] and "未验证" in direct["relevance"]
    assert all(r["cited_method"] == "GFN2-xTB / ALPB" for r in rows)
    for doi in (PREOPT, OPTIMIZED, ALPB_ONLY):
        assert not refs[doi]["method_verified"] and not refs[doi]["verified"]
    assert not refs[ALPB_ONLY]["scie"]
    assert refs[OPTIMIZED]["rankings"]["cas"] and not refs[OPTIMIZED]["eligible"]["cas"]
    export_endnote(rows, tmp_path)
    for suffix in ("ris", "enw"):
        text = (tmp_path / ("references." + suffix)).read_text(encoding="utf-8")
        assert (
            PAIRED in text
            and "ALPB" in text
            and not any(doi in text for doi in (PREOPT, OPTIMIZED, ALPB_ONLY))
        )
    assert not apply_rankings([direct], {}, as_of=date(2028, 10, 19))[0]["verified"]


def test_no_cross_promotion_from_model_method_or_gas_substitution():
    for change in ({"method": "HF"}, {"solvent_model": "GBSA"}):
        refs = search_literature({}, {**PLAN, **change}, as_of=TODAY)
        assert refs and not any(r["method_verified"] for r in refs)
    gas = {"id": "xtb-gfn2", "method": "GFN2-xTB", "keywords": ["ion solvation"]}
    rows = search_literature({}, gas, as_of=TODAY)
    assert any(r["verified"] for r in rows) and not any("ALPB" in r["cited_method"] for r in rows)


def test_manual_attestation_cannot_substitute_gas_alone_for_alpb():
    row = {
        "title": "Fixture",
        "journal": "Synthetic Journal",
        "authors": ["Fixture"],
        "volume": "3",
        "pages": "1-2",
        "date": "2026-05-04",
        "doi": "10.5555/alpb-fixture",
    }
    (ref,) = normalize_references([row], PLAN, source="import", as_of=TODAY)
    attestation = {
        "plan_id": PLAN["id"],
        "reference_id": ref["id"],
        "doi": row["doi"],
        "confirmed": True,
        "source_url": "https://doi.org/" + row["doi"],
        "basis": PLAN["basis"],
        "locator": "测试章节 2.1",
        "relevance": "测试用人工声明，同一构型的气相与介质单点能量对照。",
    }
    for method in ("GFN2-xTB", "GFN2-xTB / GBSA", "GFN1-xTB / ALPB", "ALPB"):
        with pytest.raises(ValueError, match="ALPB"):
            review_reference(ref, PLAN, {**attestation, "method": method}, as_of=TODAY)
    checked = review_reference(ref, PLAN, {**attestation, "method": "GFN2-xTB / ALPB"}, as_of=TODAY)
    assert (
        checked["method_verified"] and not checked["verified"] and checked["coverage"] == "user_review"
    )
