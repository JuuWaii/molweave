"""Offline Crossref checks. Public metadata excerpts are used only as parser fixtures."""

import json
from datetime import date
from email.message import Message
from io import BytesIO
from urllib.parse import parse_qs, urlsplit

import pytest

from molweave import cnjournals as cn
from molweave.cnjournals import _online

START, END = "2010-01-01", "2026-12-22"


@pytest.fixture
def chinese():
    # Selected metadata from https://doi.org/10.1360/zb2010-40-4-357
    return {
        "DOI": "10.1360/zb2010-40-4-357",
        "title": ["稀醋酸/水溶液中单个醋酸与水分子的氢键结构"],
        "container-title": ["SCIENTIA SINICA Chimica"],
        "ISSN": ["1674-7224"],
        "type": "journal-article",
        "published": {"date-parts": [[2010, 4, 1]]},
        "author": [
            {"family": "蒲", "given": "亮"},
            {"family": "张", "given": "志炳"},
            {"family": "孙", "given": "岳明"},
        ],
        "volume": "40",
        "issue": "4",
        "page": "357-363",
    }


@pytest.fixture
def english():
    # Selected metadata from https://doi.org/10.1016/j.jechem.2020.11.012
    return {
        "DOI": "10.1016/j.jechem.2020.11.012",
        "title": ["Progress in electrochemical lithium ion pumping for lithium recovery"],
        "container-title": ["Journal of Energy Chemistry"],
        "ISSN": ["2095-4956"],
        "type": "journal-article",
        "published": {"date-parts": [[2021, 8]]},
        "author": [
            {"family": family, "given": given}
            for family, given in (
                ("Zhou", "Guolang"),
                ("Chen", "Linlin"),
                ("Chao", "Yanhong"),
                ("Li", "Xiaowei"),
                ("Luo", "Guiling"),
                ("Zhu", "Wenshuai"),
            )
        ],
        "volume": "59",
        "page": "431-445",
    }


@pytest.fixture(autouse=True)
def transport(monkeypatch):
    calls = []
    settings = {"status": 200, "rows": []}

    class Connection:
        sock = None

        def __init__(self, host, timeout):
            assert host == "api.crossref.org" and 0 < timeout <= 10
            calls.append(self)
            self.closed = False

        def request(self, method, path, headers):
            assert method == "GET" and set(headers) == {"User-Agent", "Accept"}
            self.path = path

        def getresponse(self):
            self.status = settings["status"]
            self.headers = Message()
            self.headers["Content-Type"] = settings.get("media", "application/json; charset=UTF-8")
            data = {"status": "ok", "message": {"items": settings["rows"]}}
            self.read1 = BytesIO(settings.get("body", json.dumps(data).encode())).read1
            return self

        def close(self):
            self.closed = True

    monkeypatch.setattr(_online, "HTTPSConnection", Connection)
    return settings, calls


def test_catalog_single_scope_and_provider_preview(transport):
    _, calls = transport
    catalog = {j["issn"]: j for j in cn.catalog()}
    assert {
        "2095-4956",
        "1005-0302",
        "0256-7679",
        "0254-6108",
        "1001-0742",
        "1003-3726",
        "2095-4239",
        "1004-9541",
        "0438-1157",
        "1674-0068",
    } <= catalog.keys()
    for issn, j in catalog.items():
        opts = ([j["english_name"]], START, END, 3)
        preview = cn.preview_crossref(*opts)
        assert preview["source"] == "cn_crossref" and preview["upstream"] == "crossref"
        assert preview["issns"] == [issn] and preview["topics"] == []
        assert preview["params"]["filter"].endswith(",issn:" + issn)
        assert preview["params"]["sort"] == "published"
        assert cn.preview(*opts)["upstream"] == "openalex"
    q = cn.preview_crossref(["锂离子", "oxygen vacancy"], START, END, 7)
    assert q["params"]["query.title"] == "锂离子"
    assert q["params"]["query.bibliographic"] == "锂离子 oxygen vacancy"
    assert q["params"]["rows"] == 7 and q["title_phrase"] == "锂离子"
    assert "language" not in q["params"]["select"]
    assert {p[5:] for p in q["params"]["filter"].split(",") if p.startswith("issn:")} == set(catalog)
    assert "本地复核" in q["query"] and not calls


@pytest.mark.parametrize(
    "terms", [["http://example.invalid"], ["《未收录刊》"], ["O 1 2 3"], ["0000-0000"], ["x\n外部"]]
)
def test_bad_terms_fail_before_network(terms, transport):
    with pytest.raises(ValueError):
        cn.search_crossref(terms, START, END, 5)
    assert not transport[1]


def test_chinese_literal_and_one_exact_get(transport, chinese, english):
    settings, calls = transport
    settings["rows"] = [chinese, english]
    opts = (["氢键", "中国科学：化学", "Journal of Energy Chemistry"], START, END, 5)
    preview = cn.preview_crossref(*opts)
    assert not calls
    rows = cn.search_crossref(*opts)
    assert (
        len(calls) == 1
        and calls[0].closed
        and "https://api.crossref.org" + calls[0].path == preview["url"]
    )
    assert parse_qs(urlsplit(preview["url"]).query)["query.title"] == ["氢键"]
    assert len(rows) == 1 and rows.status == "ok"
    item = rows[0]
    assert item["authors"] == ["蒲亮", "张志炳", "孙岳明"]
    assert item["title_hits"] == ["氢键"] and item["date"] == "2010-04-01"
    assert item["language"] == "unknown" and item["domestic"]
    assert item["source"] == "cn_crossref" and item["upstream"] == "crossref"
    assert item["source_url"] == "https://doi.org/" + chinese["DOI"]
    assert item["metadata_url"] == "https://api.crossref.org/works/" + chinese["DOI"]
    assert "verified" not in item and "rankings" not in item
    settings["rows"] = [dict(chinese, title=["三维分级结构氢氧化钴的合成"])]
    assert cn.search_crossref(*opts).status == "empty"


def test_bound_limits_and_dates(transport, chinese, english):
    settings, _ = transport
    settings["rows"] = [english, chinese]
    one = cn.search_crossref(["lithium ion"], START, END, 1)
    assert len(one) == 1 and one[0]["date"] == "2021-08" and one[0]["authors"][0] == "Zhou, Guolang"
    assert one[0]["journal"] == "Journal of Energy Chemistry"
    assert not cn.search_crossref(["2095-4956"], "2021-08-03", END)
    assert not cn.search_crossref(["2095-4956"], START, "2021-08-30")
    assert len(cn.search_crossref(["2095-4956"], START, "2021-08-31")) == 1
    settings["rows"] = [english, english]
    rows = cn.search_crossref(["lithium ion"], START, END)
    assert len(rows) == 1 and rows.status == "partial"


@pytest.mark.parametrize(
    "difference",
    [
        {"ISSN": ["0028-0836"]},
        {"ISSN": ["1000-3290", "1674-7224"]},
        {"ISSN": ["invalid"]},
        {"container-title": ["Nature"]},
        {"container-title": ["SCIENTIA SINICA Chimica", "Nature"]},
        {"container-title": []},
        {"type": "book-chapter"},
        {"is-retracted": True},
        {"update-to": [{}]},
        {"title": ["撤稿声明"]},
        {"subtype": "correction"},
        {"title": ["<script>text</script>"]},
        {"published": {"date-parts": [[2010, 2, 29]]}},
        {"published-online": {"date-parts": [[2009, 12, 31]]}},
        {"published": {"date-parts": [[True]]}},
        {"DOI": "10.1234/../x"},
        {"DOI": "10.1234/x?other=value"},
        {"DOI": None},
    ],
)
def test_skip_untrusted_items(transport, chinese, difference):
    settings, _ = transport
    settings["rows"] = [dict(chinese, **difference)]
    result = cn.search_crossref(["1674-7224"], START, END)
    assert not result and result.warnings


def test_no_affiliation_or_links_in_authors(transport, chinese):
    settings, _ = transport
    chinese["author"].append({"name": "Institution lab, city 123456"})
    chinese["URL"] = "https://example.invalid/"
    settings["rows"] = [chinese]
    result = cn.search_crossref(["氢键"], START, END)
    assert len(result) == 1 and result[0]["metadata_incomplete"]
    assert "Institution" not in str(result) and "example.invalid" not in str(result)


@pytest.mark.parametrize(
    "scenario",
    [
        {"status": 302},
        {"status": 429},
        {"status": 503},
        {"media": "text/html"},
        {"body": b"[]"},
        {"body": b'{"status":"ok","message":null}'},
        {"body": b'{"status":"error","message":{"items":[]}}'},
        {"body": b"x" * 2_500_001},
    ],
)
def test_failure_never_switches_or_retries(transport, scenario):
    settings, calls = transport
    settings.update(scenario)
    result = cn.search_crossref(["氢键"], START, END)
    assert len(calls) == 1 and calls[0].closed
    assert not result and result.warnings
    assert result.rate_limited == (settings["status"] == 429)
    assert result.status == ("rate_limited" if result.rate_limited else "error")


def test_crossref_bridge_and_export(transport, chinese, english, tmp_path):
    from molweave import literature

    settings, calls = transport
    settings["rows"] = [chinese, english]
    project = {"systems": [], "direction": "氢键"}
    plan = {"id": "cp2k-pbe", "method": "PBE", "basis": "DZVP-MOLOPT-SR-GTH"}
    opts = {
        "terms": ["中国科学：化学", "2095-4956"],
        "sources": ["cn_crossref"],
        "date_from": START,
        "date_to": END,
        "limit": 5,
        "as_of": date(2026, 12, 22),
    }
    q = literature.preview_search(project, plan, **opts)
    assert not calls and q["queries"][0]["upstream"] == "crossref"
    data = literature.search_literature(project, plan, online=True, **opts)
    assert len(calls) == 1 and "https://api.crossref.org" + calls[0].path == q["queries"][0]["url"]
    refs = [r for r in data if "cn_crossref" in r["sources"]]
    assert len(refs) == 2 and all(
        r["domestic"] and not r["verified"] and r["bibliography_exportable"] for r in refs
    )
    assert all(r["language"] == "unknown" for r in refs)
    out = literature.export_bibliography(refs, tmp_path)
    assert len(out["files"]) == 2
    for f in out["files"]:
        text = (tmp_path / f["path"]).read_text(encoding="utf-8-sig")
        assert chinese["DOI"] in text and english["DOI"] in text
        assert chinese["title"][0] in text and english["title"][0] in text
        assert english["container-title"][0] in text


def test_deadline_closes_connection_before_read(monkeypatch, transport):
    _, calls = transport
    moments = iter([100, 111])
    monkeypatch.setattr(_online, "monotonic", lambda: next(moments))
    result = cn.search_crossref(["氢键"], START, END)
    assert len(calls) == 1 and calls[0].closed and result.status == "timeout"
    assert not result and not result.rate_limited


def test_shared_upstream_limit_suppresses_second_request(monkeypatch, transport):
    from molweave.literature import online

    settings, calls = transport
    settings["status"] = 429
    monkeypatch.setattr(
        online, "_request", lambda *args: pytest.fail("unexpected common Crossref call")
    )
    terms = ["氢键"]
    q = cn.preview_crossref(terms, START, END, 5)
    request = {
        "queries": [q, {"source": "crossref", "params": {}}],
        "terms": terms,
        "date_from": START,
        "date_to": END,
        "limit": 5,
    }
    outcome = online.retrieve(request)
    assert len(calls) == 1 and calls[0].closed
    assert [item[1]["status"] for item in outcome] == ["rate_limited", "skipped"]


def test_repeated_doi_does_not_duplicate_evidence(monkeypatch, transport, english):
    from molweave import literature
    from molweave.literature import online

    settings, calls = transport
    settings["rows"] = [english]
    monkeypatch.setattr(online, "_request", lambda params: [english])
    data = literature.search_literature(
        {"systems": [], "direction": "吸附"},
        {"id": "cp2k-pbe", "method": "PBE", "basis": "DZVP-MOLOPT-SR-GTH"},
        online=True,
        terms=["lithium ion"],
        sources=["crossref", "cn_crossref"],
        date_from=START,
        date_to=END,
        limit=5,
        as_of=date(2026, 12, 22),
    )
    refs = [r for r in data if r["doi"] == english["DOI"]]
    assert len(calls) == 1 and len(refs) == 1
    assert set(refs[0]["sources"]) == {"crossref", "cn_crossref"}
    assert refs[0]["domestic"] and not refs[0]["verified"]
    assert {p["upstream"] for p in data.search_info["providers"]} == {"crossref"}
