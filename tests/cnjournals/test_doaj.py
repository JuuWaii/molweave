"""Offline domestic DOAJ checks with abbreviated public metadata and synthetic failure cases."""

import json
from copy import deepcopy
from datetime import date
from email.message import Message
from io import BytesIO
from urllib.parse import unquote, urlsplit

import pytest

from molweave import cnjournals as cn
from molweave.cnjournals import _online

START, END = "1000-01-01", "2026-12-22"


@pytest.fixture
def energy():
    # Metadata subset from https://doaj.org/article/9b28d0ab5e6845a6a23107de46e2e817
    return {
        "id": "9b28d0ab5e6845a6a23107de46e2e817",
        "bibjson": {
            "title": "并联锂离子电池组建模及不均衡电流分析",
            "year": "2023",
            "month": "3",
            "identifier": [{"type": "doi", "id": "10.19705/j.cnki.issn2096-5125.2023.02.008"}],
            "journal": {
                "title": "全球能源互联网",
                "issns": ["2096-5125"],
                "country": "CN",
                "language": ["ZH"],
            },
        },
    }


@pytest.fixture
def water():
    # Metadata subset from https://doaj.org/article/b605375d596b4496ba0f6cadf2bf3699
    return {
        "id": "b605375d596b4496ba0f6cadf2bf3699",
        "bibjson": {
            "title": "锂离子电池生产废水处理与回用技术研究进展",
            "year": "2026",
            "month": "10",
            "journal": {
                "title": "Gongye shui chuli",
                "issns": ["1005-829X"],
                "country": "CN",
                "language": ["ZH"],
            },
        },
    }


@pytest.fixture(autouse=True)
def server(monkeypatch):
    settings = {"calls": [], "rows": [], "status": 200}

    class Connection:
        sock = None

        def __init__(self, host, timeout):
            assert host == "doaj.org" and 0 < timeout <= 10

        def request(self, method, path, headers):
            assert method == "GET" and set(headers) == {"User-Agent", "Accept"}
            settings["calls"].append("https://doaj.org" + path)

        def getresponse(self):
            if settings["status"] == "timeout":
                raise TimeoutError
            self.status = settings["status"]
            self.headers = Message()
            self.headers["Content-Type"] = settings.get("type", "application/json")
            raw = settings.get("body", json.dumps({"results": settings["rows"]}).encode())
            self.read1 = BytesIO(raw).read1
            return self

        def close(self):
            settings["closed"] = True

    monkeypatch.setattr(_online, "HTTPSConnection", Connection)
    return settings


def test_catalog_legacy_order_and_lookup(server):
    old = (
        "1000-6818 0567-7351 0253-2786 0251-0790 1005-281X 1000-6613 0253-9837 1000-3304 "
        "1000-324X 1005-3093 0412-1961 1000-3290 1001-8417 1674-7224 1006-9240 0438-1157 "
        "1004-9541 2095-4239 2095-4956 1003-3726 0256-7679 1005-0302 0254-6108 1001-0742 1674-0068"
    )
    journals = cn.catalog()
    assert len(journals) >= 50 and [row["issn"] for row in journals[:25]] == old.split()
    for row in journals:
        assert row["issns"][0] == row["issn"]
        assert set(row["languages"]) <= {"zh", "en"}
        assert row["evidence_url"] == "https://portal.issn.org/resource/ISSN/" + row["issn"]
        for term in (row["name"], row["english_name"], *row["aliases"], *row["issns"]):
            assert cn.match_journal(term) == row
        for key in ("aliases", "languages", "issns"):
            row[key].append("modified")
            assert "modified" not in cn.match_journal(row["issn"])[key]
    assert not server["calls"]


@pytest.mark.parametrize("preview", [cn.preview, cn.preview_crossref, cn.preview_doaj])
def test_same_alias_resolution_for_all_scoped_sources(preview):
    terms = ["《工业水处理》", "Gongye shui chuli", "pISSN：1005829x", "锂离子"]
    q = preview(terms, START, END)
    assert q["issns"] == ["1005-829X"] and q["topics"] == ["锂离子"]
    assert preview(["Green Energy and Environment"], START, END)["issns"] == ["2468-0257"]
    assert preview(["《计算物理》"], START, END)["issns"] == ["1001-246X"]
    assert not cn.match_journal("应用化学方法")
    assert not cn.match_journal("含有中文姓名与汉字的外刊")


def test_preview_encodes_actual_articles_only(server):
    terms = ["eISSN: 2790-8119", "Nano Research Energy", "lithium ion", "氢键"]
    query = cn.preview_doaj(terms, START, END, 5)
    assert not server["calls"] and query["issns"] == ["2791-0091"]
    assert query["source"] == "cn_doaj" and query["upstream"] == "doaj"
    assert query["endpoint"] == "https://doaj.org/api/search/articles/"
    url = urlsplit(query["url"])
    assert url.query == "pageSize=5" and url.hostname == "doaj.org"
    expression = unquote(url.path.removeprefix("/api/search/articles/"))
    assert expression == query["params"]["expression"]
    assert expression == (
        'bibjson.journal.issns:("2791-0091" OR "2790-8119") AND bibjson.title:"lithium ion" '
        'AND (bibjson.title:"氢键" OR bibjson.abstract:"氢键") AND bibjson.year:[1000 TO 2026]'
    )
    assert expression in query["query"] and END in query["query"]
    assert cn.search_doaj(terms, START, END, 5).status == "empty"
    assert server["closed"] and server["calls"] == [query["url"]]


def test_supplementary_identifiers_match_without_inventing_a_print_issn(monkeypatch):
    electronic = ["2790-8119"]
    crossref = {
        "DOI": "10.5555/synthetic",
        "title": ["Synthetic article"],
        "container-title": ["Nano Research Energy"],
        "ISSN": electronic,
        "type": "journal-article",
        "published": {"date-parts": [[2023]]},
    }
    openalex = {
        "id": "https://openalex.org/W1",
        "type": "article",
        "language": "en",
        "is_retracted": False,
        "title": "Synthetic article",
        "publication_year": 2023,
        "primary_location": {"source": {"type": "journal", "issn": electronic}},
    }
    monkeypatch.setattr(_online, "_request_crossref", lambda _: [crossref])
    monkeypatch.setattr(_online, "_request", lambda _: [openalex])
    for search in (cn.search_crossref, cn.search):
        (row,) = search(["Nano Research Energy"], START, END)
        assert row["issns"] == electronic and row["issn"] == electronic[0]


@pytest.mark.parametrize(
    "term",
    [
        "《未知期刊》",
        "ISSN: 1234-5678",
        "0000-0000",
        "1005-829X\n",
        '" OR *',
        "abc~",
        "https://example.org",
    ],
)
def test_never_broaden_bad_scope_or_send_query_syntax(server, term):
    with pytest.raises(ValueError):
        cn.search_doaj([term], START, END)
    assert not server["calls"]


def test_public_articles_keep_both_language_fields_ids_and_publication_precision(server, energy, water):
    server["rows"] = [energy, water, energy]
    query = cn.preview_doaj(["锂离子"], START, END)
    assert query["issns"] == [row["issn"] for row in cn.catalog()]
    for journal in cn.catalog():
        for code in journal["issns"]:
            assert f'"{code}"' in query["params"]["expression"]
    rows = cn.search_doaj(["锂离子"], START, END)
    assert rows.status == "partial" and server["calls"] == [query["url"]]
    first, second = rows
    assert first["date"] == "2023-03" and first["doi"] == "10.19705/j.cnki.issn2096-5125.2023.02.008"
    assert second["date"] == "2026-10" and not second["doi"]
    assert second["metadata_url"] == "https://doaj.org/article/" + water["id"]
    assert second["journal"] == "Gongye shui chuli" and second["journal_name_zh"] == "工业水处理"
    for row in rows:
        assert row["source"] == "cn_doaj" and row["upstream"] == "doaj"
        assert row["language"] == "unknown" and row["journal_languages"] == ["zh"]
        assert row["domestic"] and row["title_hits"] == ["锂离子"]
        assert row["journal_evidence"].endswith(row["issn"]) and row["metadata_incomplete"]
        assert not row.get("verified") and not row.get("scie")


def test_known_interval_must_fit_and_selected_journal_wins(server, energy, water):
    year = deepcopy(water)
    year["id"] = "32aadf0e98ba43fdad93a7240656e24c"
    del year["bibjson"]["month"]
    year["created_date"] = "2026-10-03"
    server["rows"] = [year, water, energy]
    rows = cn.search_doaj(["工业水处理"], START, END)
    assert len(rows) == 1 and rows[0]["source_id"] == water["id"]
    assert "1 条发表日期" in rows.warnings[0]
    assert not cn.search_doaj(["工业水处理"], "2026-10-02", END)
    assert not cn.search_doaj(["工业水处理"], START, "2026-10-30")
    server["rows"] = [year]
    outside = cn.search_doaj(["工业水处理"], START, END)
    assert not outside and outside.status == "empty" and "精度不足" in outside.warnings[0]
    assert cn.search_doaj(["工业水处理"], START, "2026-12-31")[0]["date"] == "2026"


def test_missing_journal_country_and_language_are_not_filled_from_catalog(server, water):
    bib = water["bibjson"]
    del bib["journal"]["country"], bib["journal"]["language"]
    bib["author"] = [{"name": "测试甲"}, {}, {"name": "测试乙"}]
    server["rows"] = [water]
    (row,) = cn.search_doaj(["工业水处理"], START, END)
    assert row["domestic"] and row["country"] == "unknown"
    assert row["journal_languages"] == [] and row["language"] == "unknown"
    assert row["authors"] == ["测试甲", "测试乙"] and row["metadata_incomplete"]


def test_historical_edition_checks_use_the_article_year(server, energy):
    # Synthetic historical edition and article type. One valid code but no valid modern edition.
    bib = energy["bibjson"]
    bib["journal"].update(title="中国科学B辑：化学", issns=["1006-9240"])
    server["rows"] = [energy]
    assert not cn.search_doaj(["中国科学B辑：化学"], START, END)


@pytest.mark.parametrize(
    "journal",
    [
        {"title": "外刊"},
        {"country": "US"},
        {"country": ["CN"]},
        {"issns": []},
        {"issns": ["0028-0836"]},
        {"issns": ["2096-5125", "1005-829X"]},
        {"title": "中国科学B辑：化学", "issns": ["1006-9240"]},
    ],
)
def test_reject_journal_conflicts_even_with_chinese_author_and_matching_article_issn(
    server, energy, journal
):
    bib = energy["bibjson"]
    bib["author"] = [{"name": "合成测试甲"}]
    bib["identifier"].append({"type": "pissn", "id": "2096-5125"})
    bib["journal"].update(journal)
    server["rows"] = [energy]
    rows = cn.search_doaj(["锂离子"], START, END)
    assert not rows and rows.status == "error" and rows.warnings


def test_journal_only_retracted_invalid_and_untraceable_items_do_not_become_articles(server, energy):
    bib = energy["bibjson"]
    server["rows"] = [
        {"id": energy["id"], "bibjson": {"pissn": "2096-5125", "title": "全球能源互联网"}},
        {**energy, "is_retracted": True},
        {**energy, "bibjson": {**bib, "month": "13"}},
        {"bibjson": bib},
        {**energy, "id": "../article"},
        None,
    ]
    assert not cn.search_doaj(["全球能源互联网"], START, END)


def test_electronic_issn_does_not_duplicate_or_promote_a_journal(server, monkeypatch):
    from molweave import literature
    from molweave.literature import online

    # Synthetic authors and article. Scope uses a real paired ISSN.
    sample = {
        "id": "a" * 32,
        "bibjson": {
            "title": "Synthetic lithium ion example",
            "year": "2025",
            "author": [{"name": "测试甲"}, {"name": "测试乙"}],
            "journal": {
                "title": "Nano Research Energy",
                "issns": ["2790-8119", "2791-0091"],
                "language": ["EN"],
                "country": "CN",
            },
            "verified": True,
            "scie": True,
        },
    }
    server["rows"] = [sample]
    monkeypatch.setattr(online, "_request_doaj", lambda _: [sample])
    monkeypatch.setattr(online, "_next_doaj", 0.0)
    options = {"terms": ["lithium ion"], "sources": ["cn_doaj", "doaj"], "as_of": date(2026, 12, 22)}
    project, plan = {}, {"id": "synthetic"}
    view = literature.preview_search(project, plan, **options)
    assert not server["calls"]
    rows = literature.search_literature(project, plan, online=True, **options)
    assert server["calls"] == [view["queries"][0]["url"]]
    (ref,) = rows
    assert ref["domestic"] and ref["upstreams"] == ["doaj"]
    assert ref["sources"] == ["cn_doaj", "doaj"]
    assert ref["authors"] == ["测试甲", "测试乙"]
    assert not ref["verified"] and not ref.get("scie")
    assert all(r["journal_languages"] == ["en"] for r in ref["source_records"])


@pytest.mark.parametrize(
    "setup,status",
    [
        ({"status": 429}, "rate_limited"),
        ({"status": 302}, "error"),
        ({"status": "timeout"}, "timeout"),
        ({"type": "text/html"}, "error"),
        ({"body": b'{"results": null}'}, "error"),
        ({"body": b" " * 2_500_001}, "error"),
    ],
)
def test_failure_does_not_retry_or_switch(server, setup, status):
    server.update(setup)
    rows = cn.search_doaj(["锂离子"], START, END)
    assert not rows and rows.status == status and rows.warnings
    assert rows.rate_limited == (status == "rate_limited")
    assert server["closed"] and len(server["calls"]) == 1
