"""Local, public fixtures and synthetic records. No network or user projects."""

import csv
import io
import json
import unicodedata
from collections import Counter
from copy import deepcopy
from datetime import date

import pytest

from molweave import __version__
from molweave.attribution import ATTRIBUTION
from molweave.literature import (
    apply_rankings,
    export_checklist,
    import_rankings,
    normalize_references,
    reference_checklist,
    review_reference,
    search_literature,
)

AS_OF = date(2026, 12, 21)
PLAN = {
    "id": "binding-wb97xd",
    "method": "wB97XD",
    "basis": "6-31++G(d,p)",
    "keywords": ["hydrogen bond", "noncovalent interaction"],
    "direction": "TEST-PRIVATE-DIRECTION",
    "title": "TEST-PRIVATE-PLAN",
}
CREDIT = {"version": __version__, **ATTRIBUTION}
FILTER = {"scheme": "jcr", "ranks": ["Q1", "Q2"]}
HB = "10.3390/molecules30234525"


def _view(refs, *, plan=PLAN, saved=FILTER, selected=(), as_of=AS_OF, decisions=None):
    if decisions is None:
        scheme = saved["scheme"]
        decisions = {
            r["id"]: {
                **r.get("eligible", {}),
                "saved": bool(r.get("eligible", {}).get(scheme))
                and any(t["rank"] in saved["ranks"] for t in r["rankings"][scheme]),
            }
            for r in refs
        }
    return reference_checklist(
        plan,
        refs,
        as_of=as_of.isoformat(),
        saved_filter=saved,
        selected_ids=list(selected),
        eligible=decisions,
        software=CREDIT,
    )


def _paper(**updates):
    item = {
        "title": "合成化学题录",
        "journal": "示例物化期刊",
        "authors": ["测试作者"],
        "doi": "10.5555/synthetic",
        "date": "2025-09-08",
        "volume": "5",
        "pages": "12–15",
        **updates,
    }
    return normalize_references([item], PLAN, source="import", as_of=AS_OF)[0]


def _reviewed():
    paper = _paper()
    proof = {
        "confirmed": True,
        "reference_id": paper["id"],
        "plan_id": PLAN["id"],
        "doi": paper["doi"],
        "locator": "TEST-PRIVATE-LOCATOR Methods 2",
        "method": "TEST-PRIVATE-METHOD",
        "basis": "TEST-PRIVATE-BASIS",
        "source_url": "https://example.org/TEST-PRIVATE-URL",
        "relevance": "TEST-PRIVATE-ANALYSIS 仅为合成测试，未声称真实验证。",
    }
    return review_reference(paper, PLAN, proof, as_of=AS_OF)


def _tables(index="SCIE"):
    header = "journal,issn,year,category,rank,source,index,index_source,jif\n"
    jcr = header + (
        "示例物化期刊,,2024,早期分类,Q1,TEST-PRIVATE-SOURCE,SCIE,TEST-PRIVATE-INDEX,2.1\n"
        "示例物化期刊,,2025,物化甲,Q2,TEST-PRIVATE-SOURCE,SCIE,TEST-PRIVATE-INDEX,3.2\n"
        "示例物化期刊,,2025,材料乙,Q3,TEST-PRIVATE-SOURCE,SCIE,TEST-PRIVATE-INDEX,3.2\n"
        "其它期刊,,2025,TEST-PRIVATE-UNRELATED,Q1,TEST-PRIVATE-SOURCE,SCIE,TEST-PRIVATE-INDEX,3.1\n"
    )
    cas = header + f"示例物化期刊,,2023,化学,1,TEST-PRIVATE-CAS,{index},TEST-PRIVATE-INDEX,"
    return {"jcr": import_rankings(jcr, scheme="jcr"), "cas": import_rankings(cas, scheme="cas")}


def _codes(row):
    codes = [i["code"] for i in row["issues"]]
    assert len(set(codes)) == len(codes)
    assert all(
        i["action"] and i["label"] and i["scope"] in ("common", "jcr", "cas", "saved")
        for i in row["issues"]
    )
    return set(codes)


def _exports(view):
    before = deepcopy(view)
    raw = export_checklist(view, format="json")
    csv_raw = export_checklist(view, format="csv")
    assert before == view
    assert csv_raw.startswith(b"\xef\xbb\xbf")
    for data in (raw, csv_raw):
        text = data.decode("utf-8-sig")
        assert all(s in text for s in CREDIT.values())
        assert "TEST-PRIVATE" not in text
        assert all(r["id"] not in text for r in view["rows"])
    out = json.loads(raw)
    assert out["summary"] == view["summary"]
    assert out["software"] == CREDIT
    assert len(out["rows"]) == len(view["rows"])
    assert all("id" not in r for r in out["rows"])
    rows = list(csv.DictReader(io.StringIO(csv_raw.decode("utf-8-sig"), newline="")))
    assert len(rows) == len(view["rows"])
    assert all(None not in r and None not in r.values() for r in rows)
    return out["rows"], rows


def test_offline_hydrogen_bond_and_same_paper_multiple_disciplines():
    refs = search_literature({}, PLAN, as_of=AS_OF)
    before = deepcopy(refs)
    hb = next(r for r in refs if r["doi"] == HB)
    saved = {"scheme": "jcr", "ranks": ["Q1"]}
    view = _view(refs, selected=[hb["id"]], saved=saved)
    assert refs == before and "TEST-PRIVATE" not in str(view)
    assert [r["id"] for r in refs] == [r["id"] for r in view["rows"]]
    counts = view["summary"]
    assert (counts["total"], counts["jcr"], counts["cas"], counts["both"]) == (21, 3, 1, 1)
    assert counts["selected_invalid"] == 1 and counts["selected_valid"] == 0
    (row,) = [r for r in view["rows"] if r["selected"]]
    assert row["locator"] == "PMC12692938" and row["method_verified"]
    assert row["evidence_type"] == "builtin" and row["coverage"] == "method_basis"
    assert row["cited_method"] == PLAN["method"] and row["cited_basis"] == PLAN["basis"]
    assert _codes(row) == {"saved_rank", "cas_outside"}
    assert "极小点" in row["relevance"]
    assert row["eligible"] == {"jcr": True, "cas": False, "saved": False}
    for r in view["rows"]:
        assert r["eligible"]["jcr"] == next(t for t in refs if t["id"] == r["id"])["eligible"]["jcr"]
    totals = Counter(c for r in view["rows"] for c in _codes(r))
    assert {i["code"]: i["count"] for i in counts["issues"]} == totals
    assert sum(totals.values()) > counts["total"]
    data, csv_rows = _exports(view)
    public = next(r for r in data if r["doi"] == HB)
    assert public["issns"] == ["1420-3049"]
    assert len(public["rankings"]["jcr"]) == 2
    assert public["rankings"]["cas"][0]["rank"] == "3"
    assert all(
        t["year"] == 2025
        and t["release_year"] == 2026
        and t["jif"] == "5.1"
        and t["rank_match"]
        and not t["saved_match"]
        and t["jif_source"].startswith("https://")
        for t in public["rankings"]["jcr"]
    )
    assert "极小点" in public["relevance"] and public["locator"] == "PMC12692938"
    assert public["scie_source"].startswith("https://")
    both = next(r for r in data if r["eligible"]["cas"])
    assert both["rankings"]["jcr"][0]["position"] == "8/140"
    assert both["coverage"] == "method" and both["cited_basis"] != PLAN["basis"]
    assert not both["selected"] and not both["issues"]
    line = next(r for r in csv_rows if r["DOI"] == HB)
    assert line["ISSN"] == "1420-3049"
    assert "已勾选但失效" == line["勾选状态"] and "中科院大类未达" in line["待补项"]
    assert all(t["category"] in line["JCR JIF 各学科"] for t in public["rankings"]["jcr"])


def test_user_review_private_fields_and_user_table_not_in_portable_files():
    ref = apply_rankings([_reviewed()], _tables(), as_of=AS_OF)[0]
    view = _view([ref], selected=[ref["id"]])
    row = view["rows"][0]
    assert row["evidence_type"] == "user" and "TEST-PRIVATE-LOCATOR" in row["locator"]
    assert row["cited_method"] == "TEST-PRIVATE-METHOD" and row["cited_basis"] == "TEST-PRIVATE-BASIS"
    assert row["method_verified"] and row["metadata_verified"] and row["scie"]
    assert row["scie_source"] == "TEST-PRIVATE-INDEX"
    assert all(row["eligible"].values()) and not _codes(row)
    assert row["rankings"]["jcr"][0]["source"] == "TEST-PRIVATE-SOURCE"
    assert [x["rank_match"] for x in row["rankings"]["jcr"]] == [True, False]
    assert "早期分类" not in str(view) and "TEST-PRIVATE-UNRELATED" not in str(view)
    view["snapshot_id"] = "TEST-PRIVATE-SNAPSHOT"
    view["software"]["credentials"] = "TEST-PRIVATE-KEY"
    view["plan"]["structure"] = "TEST-PRIVATE-COORDS"
    view["notes"].append("TEST-PRIVATE-NOTE")
    row["search_terms"] = ["TEST-PRIVATE-QUERY"]
    row["rankings"]["jcr"][0]["url"] = "https://example.org/TEST-PRIVATE"
    rows, text = _exports(view)
    shared = rows[0]
    assert shared["evidence_type"] == "user" and shared["method_verified"]
    assert shared["cited_method"] == shared["cited_basis"] == shared["locator"] == "仅本机显示"
    assert "用户受信表" in shared["scie_source"]
    assert [(g["year"], g["rank"], g["jif"]) for g in shared["rankings"]["jcr"]] == [
        (2025, "Q2", "3.2"),
        (2025, "Q3", "3.2"),
    ]
    assert [(g["year"], g["category"]) for g in shared["rankings"]["cas"]] == [(2023, "化学")]
    assert "2023" not in text[0]["JCR JIF 各学科"] and "2025" not in text[0]["中科院大类"]
    assert "Q3" in text[0]["JCR JIF 各学科"] and text[0]["勾选状态"] == "已勾选且合格"


@pytest.mark.parametrize("single,code", [(True, "scie_other"), (False, "scie_conflict")])
def test_non_scie_or_conflict_cannot_be_rescued_by_rank(single, code):
    tables = _tables(index="ESCI")
    if single:
        tables.pop("jcr")
    refs = apply_rankings([_reviewed()], tables, as_of=AS_OF)
    view = _view(refs, saved={"scheme": "cas", "ranks": ["1"]})
    row = view["rows"][0]
    assert not row["scie"] and code in _codes(row) and not any(row["eligible"].values())
    assert row["rankings"]["cas"][0]["saved_match"]
    assert "ESCI" in _exports(view)[0][0]["scie_evidence"]


def test_title_cannot_prove_method_and_doi_absence_does_not_hide_domestic_records():
    ref = _paper(doi="", authors=[], title="wB97XD 6-31++G(d,p) 氢键", date="2023", pages="", volume="")
    ref.update(
        search_terms=["TEST-PRIVATE-TERMS"],
        relevance="TEST-PRIVATE-QUERY",
        cited_method="TEST-PRIVATE-METHOD",
        cited_basis="TEST-PRIVATE-BASIS",
    )
    view = _view([ref])
    row = view["rows"][0]
    assert row["date_precision"] == "year" and not row["in_window"]
    assert not row["metadata_verified"] and not row["method_verified"]
    assert row["metadata_missing"] == ["卷", "作者", "页码或文章号"]
    assert row["cited_method"] == row["cited_basis"] == row["locator"] == ""
    assert _codes(row) == {
        "date_incomplete",
        "date_expired",
        "missing_doi",
        "metadata_unverified",
        "metadata_incomplete",
        "method_unverified",
        "scie_missing",
        "jcr_missing",
        "cas_missing",
    }
    assert all(item["count"] == 1 for item in view["summary"]["issues"])
    rows, lines = _exports(view)
    assert rows[0]["title"] == ref["title"] and not lines[0]["DOI"]


@pytest.mark.parametrize(
    "raw,precision,missing",
    [
        ("2026-02-27", "day", {"date_expired"}),
        ("2026-02-28", "day", set()),
        ("2028-02-29", "day", set()),
        ("2028-03-01", "day", {"date_future"}),
        ("2026-02", "month", {"date_incomplete"}),
        ("2026-01", "month", {"date_incomplete", "date_expired"}),
        ("2027", "year", {"date_incomplete"}),
        ("2029", "year", {"date_incomplete", "date_future"}),
    ],
)
def test_leap_date_window_and_partial_dates(raw, precision, missing):
    today = date(2028, 2, 29)
    view = _view(apply_rankings([_paper(date=raw)], {}, as_of=today), as_of=today)
    assert view["window_start"] == "2026-02-28"
    row = view["rows"][0]
    assert row["date"] == raw and row["date_precision"] == precision
    assert row["in_window"] == (not missing)
    assert {c for c in _codes(row) if c.startswith("date_")} == missing
    assert _exports(view)[0][0]["date"] == raw


def test_only_existing_gates_decide_eligibility_and_credit_is_not_a_suggestion():
    ref = next(r for r in search_literature({}, PLAN, as_of=AS_OF) if r["doi"] == HB)
    rejected = {ref["id"]: {"jcr": False, "cas": False, "saved": False}}
    view = _view([ref], decisions=rejected)
    assert view["rows"][0]["eligible"] == rejected[ref["id"]]
    assert "strict_gate" in _codes(view["rows"][0])
    assert view["summary"]["jcr"] == 0
    with pytest.raises(ValueError, match="当前方案"):
        _view([dict(ref, plan_id="other")])
    with pytest.raises(ValueError, match="档位"):
        _view([ref], saved={"scheme": "cas", "ranks": ["Q1"]})


def test_only_curated_rows_can_never_borrow_any_verification():
    raw = deepcopy(search_literature({}, PLAN, as_of=AS_OF)[0])
    raw.update(
        id="bib-TEST-PRIVATE-REF",
        curation={"kind": "reused", "notes": "TEST-PRIVATE-ORIGIN"},
        user_review={"locator": "TEST-PRIVATE-LOCATION"},
    )
    view = _view([raw], decisions={raw["id"]: {"jcr": True, "cas": True, "saved": True}})
    row = view["rows"][0]
    assert _codes(row) == {"ordinary_only"}
    assert row["ordinary_only"] and row["sources"] == ["reuse"]
    assert row["evidence_type"] == "unverified"
    assert not any(row["eligible"].values()) and not any(row["rankings"].values())
    assert all(
        not row[k]
        for k in ("scie", "metadata_verified", "method_verified", "cited_method", "locator", "coverage")
    )
    assert _exports(view)[1][0]["仅普通书目"] == "是"


def test_no_ids_or_pending_attachments_when_empty():
    empty = _view([])
    assert empty["rows"] == [] and empty["summary"]["issues"] == []
    assert not any(empty["summary"].values())
    for fmt in ("csv", "json"):
        assert export_checklist(empty, format=fmt) == b""
    with pytest.raises(ValueError, match="CSV"):
        export_checklist(empty, format="other")


def test_legacy_sources_rebuilt_only_by_rechecking_rankings():
    ref = next(r for r in search_literature({}, PLAN, as_of=AS_OF) if r["doi"] == HB)
    for k in ("sources", "source_records", "document_type", "rankings", "scie_evidence"):
        ref.pop(k, None)
    source = deepcopy(ref)
    live = apply_rankings([ref], {}, as_of=AS_OF)
    assert _view(live)["rows"][0]["evidence_type"] == "builtin"
    later = date(2027, 11, 24)
    stale = _view(apply_rankings([ref], {}, as_of=later), as_of=later, selected=[ref["id"]])
    assert stale["summary"]["selected_invalid"] == 1 and stale["summary"]["saved"] == 0
    assert "date_expired" in _codes(stale["rows"][0])
    assert not _exports(stale)[0][0]["eligible"]["jcr"]
    assert ref == source


@pytest.mark.parametrize(
    "plan,reason",
    [
        (
            {
                "id": "li-pbe0-svp",
                "method": "PBE0",
                "basis": "def2-SVP",
                "keywords": ["single point energy"],
            },
            "单锂",
        ),
        (
            {"id": "hf-sto3g", "method": "HF", "basis": "STO-3G", "keywords": ["hydrogen bond"]},
            "起始几何",
        ),
    ],
)
def test_method_lookalike_does_not_support_whole_plan(plan, reason):
    refs = search_literature({}, plan, as_of=AS_OF)
    assert refs
    view = _view(refs, plan=plan)
    assert not any(r["method_verified"] for r in view["rows"])
    assert all("method_unverified" in _codes(row) for row in view["rows"])
    if plan["id"] == "li-pbe0-svp":
        assert all("plan_gate" in _codes(row) for row in view["rows"])
    assert not view["summary"]["jcr"] and not view["summary"]["cas"]
    assert any(reason in r["relevance"] for r in _exports(view)[0])


@pytest.mark.parametrize(
    "plan,method,note",
    [
        (PLAN, "GFN2-xTB", "模型内置参数化轨道"),
        (
            {"id": "rate", "method": "TST", "basis": "", "keywords": ["transition state theory"]},
            "TST",
            "底层电子结构计算另核",
        ),
    ],
)
def test_model_notes_do_not_assign_a_basis_to_another_step(plan, method, note):
    refs = search_literature({}, plan, as_of=AS_OF)
    ref = next(r for r in refs if r["cited_method"] == method and not r["cited_basis"])
    view = _view([ref], plan=plan)
    shared, _ = _exports(view)
    for row in (view["rows"][0], shared[0]):
        assert note in row["cited_basis"]
        assert row["method_verified"] == ref["method_verified"]
        assert row["coverage"] == ref["coverage"]
    assert not ref["cited_basis"]


def test_force_field_sampling_has_no_orbital_basis():
    plan = {
        "id": "rdkit-conformers",
        "method": "ETKDGv3 + MMFF94s",
        "basis": "分子力场，无轨道基组",
        "keywords": ["ETKDGv3", "conformational analysis"],
    }
    refs = search_literature({}, plan, as_of=AS_OF)
    view = _view(refs, plan=plan)
    rows, _ = _exports(view)
    for group in (view["rows"], rows):
        hit = next(r for r in group if r["coverage"] == "sampling")
        assert "不适用" in hit["cited_basis"] and "预筛" in hit["relevance"]
        assert "热力学布居" in hit["relevance"]


@pytest.mark.parametrize(
    "supplied,expected",
    [
        ({"document_type": "conference"}, {"non_journal"}),
        (
            {"issns": ["2041-1723"]},
            {"identity_conflict", "scie_missing", "jcr_missing", "cas_missing"},
        ),
        ({"metadata_incomplete": True}, {"metadata_incomplete"}),
    ],
)
def test_classification_blockers_are_specific(supplied, expected):
    row = _view([_paper(**supplied)])["rows"][0]
    assert expected <= _codes(row)
    assert not any(row["eligible"].values())


def test_unverified_scientific_detail_cannot_leak_from_an_unknown_builtin_step():
    ref = next(r for r in search_literature({}, PLAN, as_of=AS_OF) if r["doi"] == HB)
    ref.update(
        cited_method="TEST-PRIVATE-METHOD", relevance="TEST-PRIVATE-OLD-NOTE", pmcid="TEST-PRIVATE-PMC"
    )
    ref["rankings"]["cas"][0]["source"] = "https://example.org/TEST-PRIVATE-TABLE"
    ref["rankings"]["jcr"][0]["jif_source"] = "https://example.org/TEST-PRIVATE-LINK"
    ref["scie_source"] = "https://example.org/TEST-PRIVATE-INDEX"
    obj, _ = _exports(_view([ref]))
    assert not obj[0]["cited_method"] and not obj[0]["locator"]
    assert "本机" in obj[0]["relevance"]


def test_all_cells_formula_safe_and_embedded_controls_do_not_split_rows():
    bad = [
        "=",
        "+",
        "-",
        "@",
        "＝",
        "＋",
        "－",
        "＠",
        "−",
        "\t",
        "\n",
        "\r",
        "\ufeff",
        "\u200b",
        "\u00a0",
    ]
    # The import adapter rejects format-control characters. Insert them into
    # a legacy-style snapshot to exercise the independent file boundary.
    refs = []
    for n, char in enumerate(bad):
        fragment = char + '=SUM(1,2)"\n@third'
        ref = _paper(doi=f"10.5555/test-{n}")
        ref.update(title=fragment, journal=fragment, volume=fragment, article_number=fragment)
        refs.append(ref)
    _, lines = _exports(_view(refs))
    for line in lines:
        assert all(line[k].startswith("'") for k in ("题名", "刊名或载体", "卷", "文章号"))
        for value in line.values():
            assert (
                not unicodedata.normalize("NFKC", value).lstrip().startswith(("=", "+", "-", "@", "−"))
            )
            assert not any(c in value for c in ("\n", "\r", "\t", "\x00", "\ufeff"))


@pytest.mark.parametrize(
    "private",
    [
        "https://example.org/TEST-PRIVATE-PATH",
        "刊名https://example.org/TEST-PRIVATE-PATH",
        "出处／Users／TEST-PRIVATE／foo",
        "/tmp/TEST-PRIVATE-PATH",
        "TEST-PRIVATE@sample.invalid",
        "C:\\TEST-PRIVATE\\file.txt",
        "file:///TEST-PRIVATE",
        "Authorization: Bearer TEST-PRIVATE",
        "api_key=TEST-PRIVATE",
        "example ~/TEST-PRIVATE",
    ],
)
def test_privacy_screened_fields_do_not_bypass_source_whitelist(private):
    ref = _paper(title=private, journal=private, issue=private, pages=private)
    ref.update(source_url=private, notes=private, search_terms=[private])
    plan = {**PLAN, "method": "SA-CASSCF / NEVPT2", "basis": "def2-SVP / SDD", "keywords": [private]}
    data, lines = _exports(_view([ref], plan=plan))
    assert data[0]["title"] == lines[0]["刊名或载体"] == "仅本机显示"
    assert lines[0]["方案方法"] == plan["method"] and lines[0]["方案基组或表示"] == plan["basis"]


def test_large_import_preserves_order_and_counts_each_paper_once():
    batch = [{"title": f"合成题录 {i}", "journal": "示例期刊", "date": "2026-05"} for i in range(500)]
    rows = normalize_references(batch, PLAN, source="import", as_of=AS_OF)
    view = _view(rows)
    assert view["summary"]["total"] == len(batch) and not view["summary"]["both"]
    assert all(d["count"] == len(batch) for d in view["summary"]["issues"])
    data, lines = _exports(view)
    assert [r["title"] for r in data] == [r["题名"] for r in lines] == [r["title"] for r in rows]
