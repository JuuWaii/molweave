"""Synthetic import rows exercise filtering. They are not bibliometric evidence."""

from copy import deepcopy
from datetime import date

import pytest

from molweave.literature import apply_rankings, import_rankings, search_literature

DAY = date(2026, 12, 21)
HEADER = "journal,issn,year,category,rank,source"
EXTRA = ",index,index_source,jif"
PLAN = {"method": "wB97XD", "keywords": ["hydrogen bond"]}


def article():
    return next(
        r for r in search_literature({}, PLAN, as_of=DAY) if r["doi"] == "10.3390/molecules30234525"
    )


def test_tables_are_independent_and_clearable():
    ref = article()
    original = deepcopy(ref)
    jcr = import_rankings(
        "\ufeff" + HEADER + '\r\nMolecules,14203049,2025,"test, subject",Q3,test1', scheme="jcr"
    )
    cas = import_rankings(HEADER + "\nMOLECULES,,2025,测试大类,2,test2", scheme="cas")
    assert jcr[0]["issn"] == "1420-3049" and jcr[0]["year"] == 2025
    updated = apply_rankings([ref], {"jcr": jcr, "cas": cas}, as_of=DAY)[0]
    assert updated["eligible"] == {"jcr": False, "cas": True} and updated["verified"]
    assert updated["quartile"] == "Q3" and "test, subject" in updated["evidence"]
    assert all("用户受信表" in updated[k] for k in ("evidence", "quartile_source"))
    assert ref == original
    assert apply_rankings([updated], {"jcr": [], "cas": []}, as_of=DAY)[0] == original
    assert import_rankings("", scheme="cas") == []


def test_latest_edition_all_categories_and_stale_rank_removal():
    records = import_rankings(
        HEADER + "\n,1420-3049,2023,A,Q1,test\n,1420-3049,2025,A,Q3,test\n,1420-3049,2025,B,Q4,test",
        scheme="jcr",
    )
    ref = apply_rankings([article()], {"jcr": records}, as_of=DAY)[0]
    assert [r["category"] for r in ref["rankings"]["jcr"]] == ["A", "B"]
    assert not ref["eligible"]["jcr"] and not ref["verified"]
    assert ref["scie"]


def test_scie_never_inferred_from_rank():
    r = article()
    r.update(issn="1111-1119", issns=["1111-1119"], journal="Fixture")
    jcr = import_rankings(HEADER + "\nFixture,,2025,A,Q1,test", scheme="jcr")
    assert not apply_rankings([r], {"jcr": jcr}, as_of=DAY)[0]["verified"]
    table = HEADER + EXTRA + "\nFixture,,2025,A,Q1,test,SCIE,test-index,1.0"
    for index, expected in (("SCIE", True), ("ESCI", False), ("SSCI", False)):
        rows = import_rankings(table.replace("SCIE", index), scheme="jcr")
        ref = apply_rankings([r], {"jcr": rows}, as_of=DAY)[0]
        assert ref["eligible"]["jcr"] == ref["scie"] == expected
        if expected:
            assert "test-index" in ref["evidence"] and "JIF 1.0" in ref["evidence"]


@pytest.mark.parametrize(
    ("scheme", "body"),
    [
        ("cas", ",,2025,A,1,x"),
        ("cas", ",1420-3049,2026,A,1,x"),
        ("cas", ",1420-3049,2024,A,1,x"),
        ("cas", ",1420-3049,2025,A,Q1,x"),
        ("cas", ",1420-3049,2025,小类,2,x"),
        ("cas", ",1420-3049,2025,B,1,新锐"),
        ("jcr", ",1420-3049,2025,A,2,x"),
        ("jcr", "Molecules,2041-1723,2025,A,Q1,x"),
        ("jcr", ",1420-3041,2025,A,Q1,x"),
        ("jcr", ",1420-3049,2025,,Q1,x"),
        ("jcr", ",1420-3049,2025,A,Q1,"),
        ("jcr", ",1420-3049,2025,A,Q2,SJR分区"),
        ("jcr", ",1420-3049,2025,A,Q2,CiteScore"),
        ("jcr", ",1420-3049,2025,A,Q1,ESCI"),
        ("jcr", ",1420-3049,2025,A,Q1,x\n,14203049,2025,A,Q3,x"),
        ("jcr", ",1420-3049,2025,A,Q1,x,too-many"),
        ("cas", '"bad row'),
        ("jcr", ",1420-3049,2025,A,Q1,\x00"),
        ("other", ""),
    ],
)
def test_reject_unsupported_editions_conflicts_and_malformed_tables(scheme, body):
    with pytest.raises(ValueError):
        import_rankings(HEADER + "\n" + body, scheme=scheme)


def test_import_does_not_override_method():
    unsupported = search_literature({}, {"method": "unknown", "keywords": ["hydrogen bond"]}, as_of=DAY)
    rows = import_rankings(HEADER + "\nMolecules,,2025,A,Q1,test", scheme="jcr")
    assert unsupported and not any(
        r["verified"] for r in apply_rankings(unsupported, {"jcr": rows}, as_of=DAY)
    )


def test_no_use_of_unreleased_jif_edition_in_historical_replay():
    table = import_rankings(HEADER + "\nMolecules,,2025,Fixture,Q2,fixture", scheme="jcr")
    source = article()
    for rankings in ({"jcr": table}, {}):
        early = apply_rankings([source], rankings, as_of=date(2026, 6, 16))[0]
        released = apply_rankings([source], rankings, as_of=date(2026, 6, 17))[0]
        assert early["in_window"] and not early["eligible"]["jcr"]
        assert released["eligible"]["jcr"]


@pytest.mark.parametrize("source", ["ESCI", "待核实", "unknown", "SCImago"])
def test_reject_invalid_scie_sources(source):
    row = "\nFixture,,2025,Testing,Q2,fixture,SCIE," + source + ","
    with pytest.raises(ValueError):
        import_rankings(HEADER + EXTRA + row, scheme="jcr")


@pytest.mark.parametrize(
    ("issn", "position", "jif", "cas"),
    [
        ("2041-1723", "9/141", "18.1", "1"),
        ("2052-4463", "17/141", "7.2", "2"),
        ("2045-2322", "21/141", "4.9", "3"),
    ],
)
def test_june_2026_three_journal_snapshot_retains_independent_cas(issn, position, jif, cas):
    from molweave.literature.rankings import _builtin

    assert not _builtin(issn, "jcr", date(2026, 6, 16))
    day = date(2026, 12, 29)
    (row,) = _builtin(issn, "jcr", day)
    assert (row["year"], row["release_year"], row["category"], row["rank"]) == (
        2025,
        2026,
        "Multidisciplinary Sciences",
        "Q1",
    )
    assert row["position"] == position and row["jif"] == jif
    assert "2026-12-29" in row["source"] and "ir.kmmu.edu.cn/Document/Detail/" in row["source"]
    (history,) = _builtin(issn, "cas", day)
    assert history["rank"] == cas and history["year"] == 2025 and "position" not in history
    assert all(
        not r["position"] and "2026-12-29" not in r["source"] for r in _builtin("1420-3049", "jcr", day)
    )


def test_indexed_journal_table_has_the_same_authority_and_order_as_direct_matches():
    from molweave.literature import rank_changes

    table = import_rankings(
        HEADER + "\nMolecules,,2025,A,Q3,local\n,1420-3049,2025,B,Q1,local", scheme="jcr"
    )
    ignored = import_rankings(
        HEADER + "\n" + "\n".join(f"Not used {i},,2025,T,Q1,local" for i in range(65)), scheme="jcr"
    )
    ref = article()
    expected = apply_rankings([ref], {"jcr": table}, as_of=DAY)
    indexed = [table[0], *ignored, table[1]]
    assert apply_rankings([ref], {"jcr": indexed}, as_of=DAY) == expected
    with pytest.raises(ValueError, match="组合过多"):
        rank_changes.check_volume([ref] * 2000, ([table[0]] * 51,))
    with pytest.raises(ValueError, match="10000"):
        rank_changes.check_volume([ref] * 10001, (table,))
