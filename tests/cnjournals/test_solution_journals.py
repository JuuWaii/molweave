"""Publisher-directory checks, synthetic citations and strictly offline search previews."""

from datetime import date
from urllib.parse import urlsplit

import pytest

from molweave import bibliography, literature
from molweave import cnjournals as cn
from molweave.cnjournals import _online
from molweave.literature.journal import journal_code

# Primary ISSNs refer to distinct serials, even when the English titles differ by one word.
JOURNALS = (
    ("1008-858X", "盐湖研究", "Journal of Salt Lake Research", "zh"),
    ("0253-3820", "分析化学", "Chinese Journal of Analytical Chemistry", "zh"),
    ("0254-1793", "药物分析杂志", "Chinese Journal of Pharmaceutical Analysis", "zh"),
    ("2095-1779", "药物分析学报（英文）", "Journal of Pharmaceutical Analysis", "en"),
    ("1000-4343", "中国稀土学报", "Journal of the Chinese Society of Rare Earths", "zh"),
    ("1002-0721", "稀土学报（英文版）", "Journal of Rare Earths", "en"),
)
DATES = ("2000-01-01", "2026-12-22")


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def deny(*args, **kwargs):
        pytest.fail("The catalog and journal checks may not contact a provider")

    monkeypatch.setattr(_online, "HTTPSConnection", deny)


def test_append_only_catalog_and_manual_portal_hints():
    rows = cn.catalog()
    assert rows[57]["issn"] == "2666-9358"
    assert [r["issn"] for r in rows[58:64]] == [v[0] for v in JOURNALS]
    portals = cn.portals()
    assert len({p["detail"] for p in portals}) == 4
    for portal in portals:
        assert "不向该站发送检索词" in portal["detail"] and "授权" in portal["detail"]
        assert not urlsplit(portal["url"]).query


@pytest.mark.parametrize("code,name,english,language", JOURNALS)
def test_exact_scope_and_issuer_evidence(code, name, english, language):
    entry = cn.match_journal(name)
    assert entry["issn"] == journal_code(code)
    assert entry["languages"] == [language] and entry["english_name"] == english
    assert entry["evidence_url"] == "https://portal.issn.org/resource/ISSN/" + code
    assert entry["url"].startswith("https://") and entry["url"] != entry["evidence_url"]
    assert cn.match_journal(f"ISSN: {code.lower().replace('-', '')}") == entry
    assert cn.match_journal(english) == entry
    for preview in (cn.preview, cn.preview_crossref, cn.preview_doaj):
        q = preview([f"《{name}》", english, code, "溶剂效应"], *DATES)
        assert q["issns"] == [code] and q["topics"] == ["溶剂效应"]
        assert code in q["url"] and "journal_issn" not in q


@pytest.mark.parametrize(
    "term", ["Analytical Chemistry", "Journal of Pharmaceutical Sciences", "Rare Earths"]
)
def test_ambiguous_or_different_journals_never_become_aliases(term):
    assert cn.match_journal(term) is None
    with pytest.raises(ValueError, match="刊名"):
        cn.preview_crossref([f"《{term}》"], *DATES)


def test_original_romanized_titles_and_mixed_scope():
    q = cn.preview_doaj(["Fenxi huaxue", "Yaowu fenxi zazhi", "Zhongguo xitu xuebao", "配位"], *DATES)
    assert q["issns"] == ["0253-3820", "0254-1793", "1000-4343"]
    assert q["topics"] == ["配位"]
    assert "2095-1779" not in q["query"] and "1002-0721" not in q["query"]


def imported(code, journal):
    # Deliberately synthetic RIS, no invented DOI or full-text claims.
    text = (
        "TY  - JOUR\nTI  - 合成测试题录中的溶剂效应\nAU  - 测试甲\n"
        f"JO  - {journal}\nSN  - {code}\nPY  - 2025\nER  -\n"
    )
    data = bibliography.parse(text, format="ris", source="import")
    (ref,) = literature.normalize_references(
        data["records"], {"id": "test"}, source=data["source"], as_of=date(2026, 12, 22)
    )
    return ref


@pytest.mark.parametrize("code,name,english,language", JOURNALS)
def test_imported_issn_and_title_support_origin_only(code, name, english, language):
    ref = imported(code, english)
    assert ref["domestic"] is True and code in ref["domestic_evidence"]
    assert ref["language"] == "unknown" and ref["journal"] == english
    assert not ref["verified"] and not ref["scie"] and not any(ref["eligible"].values())


@pytest.mark.parametrize("left,right", [(2, 3), (3, 2), (4, 5), (5, 4)])
def test_crossed_title_and_number_are_conflicting_not_evidence(monkeypatch, left, right):
    code, name, _, _ = JOURNALS[left]
    other_code, _, other_title, _ = JOURNALS[right]
    assert other_code in cn.match_journal(name)["detail"]
    ref = imported(code, other_title)
    assert ref["domestic"] is None and ref["domestic_conflict"]
    assert not ref["verified"] and not ref["scie"] and not any(ref["eligible"].values())
    item = {
        "DOI": "10.5555/synthetic-edition",
        "type": "journal-article",
        "title": ["合成测试题录"],
        "ISSN": [code],
        "container-title": [other_title],
        "published": {"date-parts": [[2025]]},
    }
    monkeypatch.setattr(_online, "_request_crossref", lambda _: [item])
    assert not cn.search_crossref([name], *DATES)
