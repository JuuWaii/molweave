"""Synthetic Crossref payloads exercise attestation without claiming real paper review."""

from copy import deepcopy
from datetime import date

import pytest

from molweave.literature import (
    apply_rankings,
    export_endnote,
    import_rankings,
    online,
    review_reference,
    search_literature,
)

TODAY = date(2026, 12, 21)
PLAN = {"id": "binding-wb97xd", "keywords": ["hydrogen bond"], "method": "wB97XD"}
ROW = "journal,issn,year,category,rank,source"
TABLE = ROW + ",index,index_source,jif\nFixture Journal,,2025,Fixture,Q2,fixture,SCIE,fixture-index,"


def candidate(monkeypatch, **fields):
    payload = {
        "type": "journal-article",
        "DOI": "10.5555/fixture",
        "title": ["Test case"],
        "volume": "31",
        "article-number": "42",
        "author": [{"family": "Fixture", "given": "A"}],
        "container-title": ["Fixture Journal"],
        "published-online": {"date-parts": [[2025, 5, 5]]},
        **fields,
    }
    monkeypatch.setattr(online, "_request", lambda _: [payload])
    refs = search_literature({}, PLAN, online=True, as_of=TODAY)
    return next(r for r in refs if r["doi"] == payload["DOI"])


def evidence(ref):
    return {
        "reference_id": ref["id"],
        "plan_id": PLAN["id"],
        "doi": ref["doi"],
        "source_url": "https://doi.org/" + ref["doi"],
        "method": "wB97XD",
        "basis": "6-31++G(d,p)",
        "locator": "测试章节 2.1",
        "relevance": "仅为测试，示例方法相同，体系及基组适用性仍需核实。",
        "confirmed": True,
    }


def test_user_review_and_user_table_are_separate(monkeypatch, tmp_path):
    ref = candidate(monkeypatch)
    monkeypatch.setattr(online, "_request", lambda _: pytest.fail("核对不应联网"))
    old = deepcopy(ref)
    review = evidence(ref)
    checked = review_reference(ref, PLAN, review, as_of=TODAY)
    assert ref == old and checked["coverage"] == "user_review"
    assert checked["original_match"]["article_evidence"] == old["article_evidence"]
    assert checked["metadata_verified"] and checked["method_verified"]
    assert not checked["verified"] and not checked["scie"]
    assert not export_endnote([checked], tmp_path)["files"]
    assert checked["user_review"]["locator"] == review["locator"]
    assert checked["user_review"]["date"] == TODAY.isoformat()
    with pytest.raises(ValueError):
        review_reference(checked, PLAN, review, as_of=TODAY)
    no_index = import_rankings(ROW + "\nFixture Journal,,2025,Fixture,Q1,test", scheme="jcr")
    assert not apply_rankings([checked], {"jcr": no_index}, as_of=TODAY)[0]["verified"]
    for idx in ("ESCI", "SSCI", "SCIE"):
        rankings = {"jcr": import_rankings(TABLE.replace("SCIE", idx), scheme="jcr")}
        result = apply_rankings([checked], rankings, as_of=TODAY)[0]
        assert result["eligible"] == {"jcr": idx == "SCIE", "cas": False}
    assert "用户受信表" in result["evidence"] and "用户核对原文" in result["evidence"]
    before = apply_rankings([ref], rankings, as_of=TODAY)[0]
    assert not before["verified"]
    assert review_reference(before, PLAN, review, as_of=TODAY) == result
    assert not apply_rankings([result], {}, as_of=TODAY)[0]["verified"]
    assert apply_rankings([result], rankings, as_of=date(2027, 5, 5))[0]["verified"]
    assert not apply_rankings([result], rankings, as_of=date(2027, 5, 6))[0]["verified"]
    export_endnote([result], tmp_path)
    for suffix in ("ris", "enw"):
        raw = (tmp_path / f"references.{suffix}").read_text(encoding="utf-8")
        assert all(review[k] in raw for k in ("locator", "source_url", "method", "basis", "relevance"))
        assert "用户核对原文" in raw and "用户受信表" in raw


def test_conflicting_journal_title_cannot_inherit_public_evidence(monkeypatch):
    wrong = candidate(monkeypatch, ISSN=["2041-1723"])
    reviewed = review_reference(wrong, PLAN, evidence(wrong), as_of=TODAY)
    assert not reviewed["scie"] and not reviewed["verified"]
    assert not reviewed["rankings"]["jcr"] and "不一致" in reviewed["evidence"]
    good = candidate(monkeypatch, ISSN=["2041-1723"], **{"container-title": ["Nature Communications"]})
    assert not good["verified"] and good["scie"]
    updated = review_reference(good, PLAN, evidence(good), as_of=TODAY)
    assert updated["eligible"] == {"jcr": True, "cas": True}


def test_preserve_curated_methods():
    refs = search_literature({}, PLAN, as_of=TODAY)
    ref = next(r for r in refs if r["method_verified"])
    with pytest.raises(ValueError):
        review_reference(ref, PLAN, evidence(ref), as_of=TODAY)
    candidate_ref = next(r for r in refs if not r["method_verified"])
    original = deepcopy(candidate_ref)
    updated = review_reference(candidate_ref, PLAN, evidence(candidate_ref), as_of=TODAY)
    assert candidate_ref == original
    assert updated["original_match"]["relevance"] == candidate_ref["relevance"]
    assert updated["original_match"]["cited_method"] == candidate_ref["cited_method"]


@pytest.mark.parametrize(
    "changes",
    [
        {"confirmed": False},
        {"confirmed": 1},
        {"confirmed": "true"},
        {"reference_id": "other"},
        {"plan_id": "other"},
        {"doi": "10.5555/other"},
        {"source_url": "https://doi.org/10.5555/other"},
        {"source_url": "http://example.org/article"},
        {"source_url": "https://example.org/"},
        {"source_url": "https://localhost/a"},
        {"source_url": "https://127.0.0.1/a"},
        {"source_url": "https://user:pass@example.org/a"},
        {"source_url": "https://example.org/a?token=private"},
        {"source_url": "https://example.org/a%0a"},
        {"source_url": "javascript:alert(1)"},
        {"source_url": "file:///private/doc"},
        {"method": "<b>PBE</b>"},
        {"method": "未知"},
        {"basis": "无"},
        {"locator": ""},
        {"locator": "全文"},
        {"relevance": "确认"},
        {"relevance": "已核对\n%0 Book"},
        {"relevance": "看过了"},
        {"relevance": "a" * 60},
    ],
)
def test_reject_invalid_review(monkeypatch, changes):
    ref = candidate(monkeypatch)
    with pytest.raises(ValueError):
        review_reference(ref, PLAN, {**evidence(ref), **changes}, as_of=TODAY)


@pytest.mark.parametrize(
    "changes",
    [
        {"date": "2024-12-20", "year": 2024},
        {"date": "2026-12-22", "year": 2026},
        {"date": "2025-05"},
        {"date": "2025-02-30"},
        {"year": 2024},
        {"title": ""},
        {"journal": ""},
        {"volume": ""},
        {"article_number": ""},
        {"authors": []},
        {"doi": ""},
        {"doi": "10.5555/.."},
        {"plan_id": "other"},
    ],
)
def test_incomplete_or_expired_article(monkeypatch, changes):
    ref = {**candidate(monkeypatch), **changes}
    with pytest.raises(ValueError):
        review_reference(ref, PLAN, evidence(ref), as_of=TODAY)


@pytest.mark.parametrize(
    "data",
    [
        {"title": ["too long" * 101]},
        {"author": [{"family": "Fixture"}] * 101},
        {"author": [{"family": "Fixture"}, {}]},
    ],
)
def test_never_approve_truncated_metadata(monkeypatch, data):
    ref = candidate(monkeypatch, **data)
    assert ref["metadata_incomplete"]
    with pytest.raises(ValueError):
        review_reference(ref, PLAN, evidence(ref), as_of=TODAY)


def test_lithium_step_needs_separate_attestation_and_exact_level(monkeypatch):
    plan = {
        "id": "li-pbe0-svp",
        "method": "PBE0",
        "basis": "def2-SVP",
        "keywords": ["single point energy"],
    }
    builtin = search_literature({}, plan, online=False, as_of=TODAY)
    assert builtin and all(r["coverage"] == "candidate" and not r["verified"] for r in builtin)
    ref = dict(candidate(monkeypatch), plan_id=plan["id"])
    checked = dict(
        evidence(ref), plan_id=plan["id"], method="RKS PBE0", basis="def2-SVP", li_gas_single_point=True
    )
    for changes in ({"li_gas_single_point": False}, {"basis": "def2-SVPD"}, {"method": "PBE0-D3"}):
        with pytest.raises(ValueError, match="单锂"):
            review_reference(ref, plan, checked | changes, as_of=TODAY)
    reviewed = review_reference(ref, plan, checked, as_of=TODAY)
    assert reviewed["user_review"]["li_gas_single_point"] and not reviewed["verified"]
    assert not any(reviewed["eligible"].values())
    item = builtin[0]
    with pytest.raises(ValueError, match="内置"):
        review_reference(
            item,
            plan,
            dict(
                checked,
                doi=item["doi"],
                reference_id=item["id"],
                source_url="https://doi.org/" + item["doi"],
            ),
            as_of=TODAY,
        )


def test_li_cp_requires_own_attestation_and_proof_after_rank_changes(monkeypatch):
    plan = {
        "id": "li-cp-pbe0-svp",
        "method": "PBE0",
        "basis": "def2-SVP",
        "keywords": ["counterpoise correction"],
    }
    methods = search_literature({}, plan, online=False, as_of=TODAY)
    assert methods and all(
        r["coverage"] == "candidate" and not r["verified"] and "未核实" in r["relevance"]
        for r in methods
    )
    tables = {"jcr": import_rankings(TABLE, scheme="jcr"), "cas": []}
    item = dict(candidate(monkeypatch), plan_id=plan["id"])
    body = dict(
        evidence(item), plan_id=plan["id"], method="RKS PBE0", basis="def2-SVP", li_counterpoise=True
    )
    for bad in (
        {"li_counterpoise": False},
        {"li_gas_single_point": True},
        {"method": "PBE0"},
        {"basis": "def2-TZVP"},
    ):
        with pytest.raises(ValueError):
            review_reference(item, plan, body | bad, as_of=TODAY)
    with pytest.raises(ValueError, match="内置"):
        r = methods[0]
        review_reference(
            r,
            plan,
            dict(body, doi=r["doi"], reference_id=r["id"], source_url="https://doi.org/" + r["doi"]),
            as_of=TODAY,
        )
    checked = review_reference(item, plan, body, as_of=TODAY)
    assert checked["method_verified"] and not checked["verified"]
    assert "差分密度须另核" in checked["relevance"]
    (accepted,) = apply_rankings([checked], tables, as_of=TODAY)
    assert accepted["verified"] and accepted["eligible"] == {"jcr": True, "cas": False}
    for edit in (
        {"li_counterpoise": 1},
        {"confirmed": False},
        {"reference_id": "wrong"},
        {"doi": "10.5555/wrong"},
        {"plan_id": "li-pbe0-svp"},
        {"method": "RKS B3LYP"},
        {"li_gas_single_point": True},
    ):
        changed = deepcopy(accepted)
        changed["user_review"].update(edit)
        (rejected,) = apply_rankings([changed], tables, as_of=TODAY)
        assert not (
            rejected["verified"] or rejected["method_verified"] or any(rejected["eligible"].values())
        )
    other = dict(candidate(monkeypatch))
    with pytest.raises(ValueError, match="单锂反平衡"):
        review_reference(other, PLAN, dict(evidence(other), li_counterpoise=True), as_of=TODAY)
