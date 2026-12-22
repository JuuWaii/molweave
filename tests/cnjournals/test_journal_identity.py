"""Identity checks across the local directory and the optional exact ISSN search."""

from datetime import date

import pytest

from molweave import cnjournals as cn
from molweave import literature
from molweave.cnjournals import _online
from molweave.literature import online
from molweave.literature.journal import journal_code

DATES = ("1000-01-01", "2026-12-22")
DAY = date(2026, 12, 22)
PLAN = {"id": "example"}
ANALYTICAL_ALIAS = "CHINESE JOURNAL OF ANALYTICAL CHEMISTRY (CHINESE VERSION)"


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    def block(*args, **kwargs):
        pytest.fail("Unexpected network request")

    for module in (online, _online):
        monkeypatch.setattr(module, "HTTPSConnection", block)
    monkeypatch.setattr(online, "_next_crossref", 0.0)
    monkeypatch.setattr(online, "_next_doaj", 0.0)


@pytest.mark.parametrize(
    "alias,primary",
    [
        ("《通信学报》", "1000-436X"),
        ("Tongxin xuebao", "1000-436X"),
        ("Journal on Communications", "1000-436X"),
        ("ISSN: 1000436x", "1000-436X"),
        ("eISSN：2097-5562", "1000-436X"),
        ("全球能源互联网", "2096-5125"),
        ("Journal of Global Energy Interconnection", "2096-5125"),
        ("全球能源互联网（英文）", "2096-5117"),
        ("Global Energy Interconnection", "2096-5117"),
        ("25900358", "2096-5117"),
        ("超分子材料", "2667-2405"),
        ("SUPMAT", "2667-2405"),
        ("Advanced Powder Materials", "2772-834X"),
        ("材料导报：能源", "2666-9358"),
        ("Materials Reports: Energy", "2666-9358"),
        ("Materials Reports. Energy", "2666-9358"),
    ],
)
def test_exact_titles_and_electronic_aliases_resolve_one_entry(alias, primary):
    row = cn.match_journal(alias)
    assert row["issn"] == primary
    assert row["issns"] == [journal_code(code) for code in row["issns"]]
    assert row["evidence_url"] == f"https://portal.issn.org/resource/ISSN/{primary}"
    for preview in (cn.preview, cn.preview_crossref, cn.preview_doaj):
        q = preview([alias, primary, "optics"], *DATES, page=2)
        assert q["issns"] == [primary] and q["topics"] == ["optics"]
        assert "journal_issn" not in q


@pytest.mark.parametrize(
    "term", ["通信技术学报", "Journal of Communications", "Materials Reports", "全球能源互联网技术"]
)
def test_near_titles_cannot_choose_an_edition(term):
    assert cn.match_journal(term) is None
    with pytest.raises(ValueError, match="刊名"):
        cn.search_doaj([f"《{term}》"], *DATES)


@pytest.mark.parametrize("search", [cn.search, cn.search_crossref, cn.search_doaj])
def test_unsupported_number_is_never_sent_as_a_domestic_topic(search):
    for invalid in (
        "00000000",
        "1000-4361",
        "ISSN: 1000-436X,2097-5562",
        "1000-436X、2097-5562",
        "2041–1723",
    ):
        with pytest.raises(ValueError, match="ISSN"):
            search([invalid, "光纤"], *DATES)
    with pytest.raises(ValueError, match="未列入国内期刊目录"):
        search(["ISSN: 2041-1723", "光纤"], *DATES)


def test_two_channels_do_not_silently_change_scope():
    terms = ["energy storage"]
    domestic = cn.preview_doaj(["25900358", *terms], *DATES)
    assert domestic["issns"] == ["2096-5117"]
    assert '("2096-5117" OR "2590-0358")' in domestic["params"]["expression"]
    assert "2096-5125" not in domestic["query"]
    exact = literature.preview_search(
        {}, PLAN, sources=["doaj"], terms=terms, journal_issn="25900358", as_of=DAY
    )
    assert exact["journal_issn"] == "2590-0358"
    assert 'bibjson.journal.issns:"2590-0358"' in exact["queries"][0]["params"]["expression"]
    assert "2096-5117" not in exact["queries"][0]["url"]
    for source in ("cnjournals", "cn_crossref", "cn_doaj"):
        with pytest.raises(ValueError, match="ISSN"):
            literature.preview_search(
                {}, PLAN, sources=["doaj", source], terms=terms, journal_issn="25900358", as_of=DAY
            )


def test_doaj_keeps_reported_romanization_and_article_id_but_does_not_invent_doi(monkeypatch):
    # Public subset from https://doaj.org/article/0049a8a509bb4a34a63ebcf75577ef6d
    raw = {
        "id": "0049a8a509bb4a34a63ebcf75577ef6d",
        "bibjson": {
            "journal": {
                "title": "Tongxin xuebao",
                "issns": ["1000-436X"],
                "country": "CN",
                "language": ["ZH"],
            },
            "title": "全光纤波分复用传输系统实验研究",
            "year": "2002",
        },
    }
    monkeypatch.setattr(_online, "_request_doaj", lambda _: [raw])
    (row,) = cn.search_doaj(["通信学报", "光纤"], *DATES)
    assert row["journal"] == "Tongxin xuebao" and row["journal_name_zh"] == "通信学报"
    assert not row["doi"] and row["metadata_url"] == "https://doaj.org/article/" + raw["id"]
    assert row["language"] == "unknown" and row["journal_languages"] == ["zh"]
    assert row["domestic"] and row["metadata_incomplete"]
    # Synthetic contradictions after the unmodified public example.
    raw["bibjson"]["identifier"] = [{"type": "pissn", "id": "2096-5125"}]
    assert not cn.search_doaj(["通信学报", "光纤"], *DATES)
    del raw["bibjson"]["identifier"]
    raw["bibjson"]["journal"]["issns"].append("0000-0000")
    assert not cn.search_doaj(["通信学报", "光纤"], *DATES)


def test_crossref_retains_real_returned_id_while_rejecting_edition_conflicts(monkeypatch):
    # Synthetic identity variants. Normalizing compact notation must never add the other ISSN.
    item = {
        "DOI": "10.5555/edition",
        "type": "journal-article",
        "title": ["储能测例"],
        "container-title": ["Global Energy Interconnection"],
        "ISSN": ["25900358"],
        "published": {"date-parts": [[2021]]},
    }
    monkeypatch.setattr(_online, "_request_crossref", lambda _: [item])
    (row,) = cn.search_crossref(["全球能源互联网（英文）"], *DATES)
    assert row["issns"] == ["2590-0358"] and row["issn"] == "2590-0358"
    assert not cn.search_crossref(["全球能源互联网"], *DATES)
    for codes in (
        ["2096-5125"],
        ["2096-5117", "2096-5125"],
        ["2590-0358", "0000-0000"],
        ["2590-0358", "2096-5110"],
    ):
        item["ISSN"] = codes
        assert not cn.search_crossref(["储能"], *DATES)


def test_synthetic_openalex_source_with_contradictory_title_or_id_is_not_domestic(monkeypatch):
    source = {"type": "journal", "issn": ["1000436x"], "display_name": "Tongxin xuebao"}
    record = {
        "id": "https://openalex.org/W1",
        "type": "article",
        "language": "zh",
        "is_retracted": False,
        "title": "通信学报中的光纤测例",
        "publication_year": 2021,
        "primary_location": {"source": source},
    }
    monkeypatch.setattr(_online, "_request", lambda _: [record])
    assert cn.search(["光纤"], *DATES)[0]["issns"] == ["1000-436X"]
    source["display_name"] = "Journal of Communications"
    assert not cn.search(["光纤"], *DATES)
    source.update(display_name="通信学报", issn=["1000-436X", "1000-4361"])
    assert not cn.search(["光纤"], *DATES)


def test_synthetic_combined_source_uses_edition_year_only_for_known_successors(monkeypatch):
    source = {
        "type": "journal",
        "issn": ["1006-9240", "1674-7224"],
        "display_name": "Scientia Sinica Chimica",
    }
    record = {
        "id": "https://openalex.org/W2",
        "type": "article",
        "language": "zh",
        "is_retracted": False,
        "title": "合成的历史题录",
        "publication_year": 2008,
        "primary_location": {"source": source},
    }
    monkeypatch.setattr(_online, "_request", lambda _: [record])
    (old,) = cn.search(["化学"], *DATES)
    assert old["issns"] == ["1006-9240"] and old["journal"] == "中国科学B辑：化学"
    record["publication_year"] = 2020
    assert cn.search(["化学"], *DATES)[0]["issns"] == ["1674-7224"]
    source["issn"] = ["1006-9240", "1000-436X"]
    source["display_name"] = "通信学报"
    assert not cn.search(["化学"], *DATES)


def test_non_catalog_issn_and_chinese_text_never_prove_domestic_origin(monkeypatch):
    item = {
        "DOI": "10.5555/not-domestic",
        "type": "journal-article",
        "title": ["光纤测试题名"],
        "container-title": ["通信学报"],
        "ISSN": ["2041-1723"],
        "author": [{"family": "合成", "given": "测例"}],
        "published": {"date-parts": [[2025, 6, 1]]},
    }
    monkeypatch.setattr(online, "_request", lambda _: [item])
    rows = literature.search_literature(
        {}, PLAN, online=True, terms=["光纤"], sources=["crossref"], journal_issn="20411723", as_of=DAY
    )
    (ref,) = rows
    assert ref["source_records"][0]["journal_issn"] == "2041-1723"
    assert ref["domestic"] is None and not ref["verified"] and not ref["scie"]
    assert not any(ref["eligible"].values())


@pytest.mark.parametrize(
    "code,title,accepted",
    [
        ("0253-3820", ANALYTICAL_ALIAS, True),
        ("0254-1793", ANALYTICAL_ALIAS, False),
        ("0253-3820", "Chinese Journal of Analytical Chemistry (English Version)", False),
        ("2095-1779", "Journal of Pharmaceutical Analysis (Chinese Version)", False),
    ],
)
def test_analytical_chemistry_alias_in_both_crossref_views(monkeypatch, code, title, accepted):
    # Synthetic citation, with the historical title as deposited in Crossref.
    item = {
        "DOI": "10.5555/synthetic-spectroscopy",
        "type": "journal-article",
        "title": ["Spectroscopy test record"],
        "container-title": [title],
        "ISSN": [code],
        "published": {"date-parts": [[2013, 7, 2]]},
    }
    monkeypatch.setattr(_online, "_request_crossref", lambda _: [item])
    monkeypatch.setattr(online, "_request", lambda _: [item])
    domestic = cn.search_crossref([code, "spectroscopy"], *DATES)
    (ref,) = literature.search_literature(
        {},
        PLAN,
        online=True,
        terms=["spectroscopy"],
        sources=["crossref"],
        journal_issn=code,
        date_from=DATES[0],
        date_to=DATES[1],
        as_of=DAY,
    )
    if accepted:
        assert cn.match_journal(title) == cn.match_journal(code)
        (row,) = domestic
        assert row["journal"] == title and row["language"] == "unknown"
        assert ref["domestic"] is True and code in ref["domestic_evidence"]
    else:
        assert not domestic
        assert ref["domestic"] is None and ref["domestic_conflict"]
    assert ref["journal"] == title and ref["language"] == "unknown"
    assert not ref["verified"] and not ref["scie"] and not any(ref["eligible"].values())


@pytest.mark.parametrize(
    "code,title", [("0253-3820", ANALYTICAL_ALIAS), ("2095-1779", "Journal of Pharmaceutical Analysis")]
)
def test_doaj_country_conflict_still_blocks_domestic_origin(monkeypatch, code, title):
    journal = {"issns": [code], "title": title, "country": "NL"}
    bib = {"title": "Synthetic spectroscopy record", "year": "2025", "journal": journal}
    item = {"id": "a" * 32, "bibjson": bib}
    monkeypatch.setattr(_online, "_request_doaj", lambda _: [item])
    monkeypatch.setattr(online, "_request_doaj", lambda _: [item])
    assert not cn.search_doaj([code], *DATES)
    (ref,) = literature.search_literature(
        {}, PLAN, online=True, terms=["spectroscopy"], sources=["doaj"], journal_issn=code, as_of=DAY
    )
    assert ref["source_records"][0]["country"] == "NL"
    assert ref["domestic_conflict"] and ref["domestic"] is None and ref["country"] == "unknown"
