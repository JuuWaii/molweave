"""Local transport checks. The DOAJ excerpts have public article IDs, other data is synthetic."""

import json
from copy import deepcopy
from datetime import date
from email.message import Message
from io import BytesIO
from urllib.parse import parse_qs, unquote, urlsplit

import pytest

from molweave import cnjournals as cn
from molweave.cnjournals import _online

DATES = ("1000-01-01", "2026-12-22")
TERMS = ["Gaoya dianqi", "《工业水处理》", "ISSN:1001-1609", "锂离子"]
SOURCES = [
    (cn.preview, cn.search, "api.openalex.org", "per_page"),
    (cn.preview_crossref, cn.search_crossref, "api.crossref.org", "rows"),
    (cn.preview_doaj, cn.search_doaj, "doaj.org", "pageSize"),
]


@pytest.fixture(autouse=True)
def server(monkeypatch):
    state = {"calls": [], "body": {}, "closed": 0}

    class LocalResponse:
        sock = None

        def __init__(self, host, timeout):
            assert 0 < timeout <= 10
            self.host = host

        def request(self, method, path, headers):
            assert method == "GET" and set(headers) == {"Accept", "User-Agent"}
            state["calls"].append(f"https://{self.host}{path}")

        def getresponse(self):
            self.status = state.get("status", 200)
            self.headers = Message()
            self.headers["Content-Type"] = "application/json"
            if "delay" in state:
                self.headers["Retry-After"] = state["delay"]
            self.read1 = BytesIO(json.dumps(state["body"]).encode()).read1
            return self

        def close(self):
            state["closed"] += 1

    monkeypatch.setattr(_online, "HTTPSConnection", LocalResponse)
    return state


def response(host, page, size):
    if host == "api.crossref.org":
        return {
            "status": "ok",
            "message": {
                "items": [],
                "query": {"start-index": (page - 1) * size},
                "items-per-page": size,
            },
        }
    if host == "api.openalex.org":
        return {"meta": {"page": page, "per_page": size}, "results": []}
    return {"page": page, "pageSize": size, "results": []}


@pytest.mark.parametrize("preview,search,host,size_key", SOURCES)
@pytest.mark.parametrize("page,limit", [(1, 15), (2, 3), (7, 1), (10, 50)])
def test_exact_preview_is_the_only_request(server, preview, search, host, size_key, page, limit):
    first = preview(TERMS, *DATES, limit)
    assert first == preview(TERMS, *DATES, limit, page=1)
    assert "page" not in first["params"] and "offset" not in first["params"]
    q = preview(TERMS, *DATES, limit, page=page)
    assert q["issns"] == ["1005-829X", "1001-1609"] and q["topics"] == ["锂离子"]
    assert q["page"] == page and q["limit"] == limit
    assert q["params"][size_key] == limit
    expected = first["params"].copy()
    if page != 1:
        if size_key == "rows":
            expected["offset"] = (page - 1) * limit
        else:
            expected["page"] = page
    assert q["params"] == expected
    url = urlsplit(q["url"])
    assert url.scheme == "https" and url.netloc == host and not url.fragment
    if host == "doaj.org":
        assert url.query == f"pageSize={limit}" + (f"&page={page}" if page > 1 else "")
        assert unquote(url.path.removeprefix("/api/search/articles/")) == expected["expression"]
        assert expected["expression"].startswith('bibjson.journal.issns:("1005-829X" OR "1001-1609")')
    else:
        assert url.path == "/works"
        assert parse_qs(url.query) == {k: [str(v)] for k, v in expected.items()}
        assert all(code in expected["filter"] for code in q["issns"])
    for key, value in expected.items():
        assert (str(value) if key == "expression" else f"{key}={value}") in q["query"]
    assert not server["calls"]
    server["body"] = response(host, page, limit)
    rows = search(TERMS, *DATES, limit, page=page)
    assert not rows and rows.status == "empty"
    assert server["calls"] == [q["url"]] and server["closed"] == 1


@pytest.mark.parametrize("preview,search,host,size_key", SOURCES)
def test_invalid_pages_and_sizes_are_never_sent(server, preview, search, host, size_key):
    for fn in (preview, search):
        for page in (0, 11, -1, True, 1.0, "2", None, [2]):
            with pytest.raises(ValueError):
                fn(TERMS, *DATES, 2, page=page)
        for limit in (0, 51, -1, False, 1.0, "3", None):
            with pytest.raises(ValueError):
                fn(TERMS, *DATES, limit, page=2)
        with pytest.raises(TypeError):
            fn(TERMS, *DATES, 2, 2)
    assert not server["calls"]


@pytest.mark.parametrize("preview,search,host,size_key", SOURCES)
@pytest.mark.parametrize("other_page,other_size", [(1, 3), (2, 4)])
def test_reject_mismatched_echo_without_retry(
    server, preview, search, host, size_key, other_page, other_size
):
    server["body"] = response(host, other_page, other_size)
    if size_key == "rows" and other_size != 3:
        # Isolate a wrong page size even when the offset itself is correct.
        server["body"]["message"]["query"]["start-index"] = 3
    rows = search(TERMS, *DATES, 3, page=2)
    assert not rows and rows.status == "error" and "分页" in rows.warnings[0]
    assert server["calls"] == [preview(TERMS, *DATES, 3, page=2)["url"]]


@pytest.mark.parametrize("delay,seconds", [("20732", 20732), ("0", 0), ("-1", None), ("bad", None)])
def test_429_informs_callers_without_sleeping_retrying_or_disclosing_headers(server, delay, seconds):
    server.update(status=429, delay=delay)
    rows = cn.search(TERMS, *DATES, 1, page=4)
    assert not rows and rows.rate_limited and rows.retry_after_seconds == seconds
    assert len(server["calls"]) == 1 and server["closed"] == 1


def test_key_is_rejected_before_dispatch_if_public_or_for_a_different_source(server):
    key = "TEST-OPENALEX-ONLY-0003"
    for preview in (cn.preview_crossref, cn.preview_doaj):
        query = preview(TERMS, *DATES)
        with pytest.raises(ValueError):
            _online.retrieve(query, *DATES, openalex_api_key=key)
    with pytest.raises(ValueError):
        cn.search([key.lower()], *DATES, openalex_api_key=key)
    with pytest.raises(ValueError):
        cn.search(TERMS, *DATES, openalex_api_key=" " + key)
    assert not server["calls"]


@pytest.mark.parametrize("code", [401, 403])
def test_anonymous_openalex_refusal_preserves_its_status_and_does_not_retry(server, code):
    server.update(status=code)
    rows = cn.search(TERMS, *DATES)
    assert not rows and rows.status == "auth_error" and str(code) in rows.warnings[0]
    assert rows.retry_at is None and not rows.rate_limited
    assert len(server["calls"]) == 1


@pytest.mark.parametrize(
    "alias,issn",
    [
        ("Gaoya dianqi", "1001-1609"),
        ("Liaoning Gongcheng Jishu Daxue Xuebao. Ziran Kexue Ban", "1008-0562"),
        ("四川大学学报. 自然科学版", "0490-6756"),
        ("Sichuan Daxue Xuebao, Ziran Kexue ban", "0490-6756"),
        ("Huagong jinzhan", "1000-6613"),
        ("Chuneng kexue yu jishu", "2095-4239"),
    ],
)
def test_scoped_aliases_only_match_the_complete_name(alias, issn):
    assert cn.match_journal(alias)["issn"] == issn
    assert not cn.match_journal("Topics in " + alias)
    assert cn.preview_doaj([alias, issn], *DATES, page=2)["issns"] == [issn]


def test_openalex_filter_and_local_ranking_do_not_reassign_page_positions(server):
    def work(index, title, issn):
        return {
            "id": f"https://openalex.org/W{index}",
            "title": title,
            "type": "article",
            "language": "zh",
            "is_retracted": False,
            "publication_year": 2020,
            "primary_location": {"source": {"type": "journal", "issn": [issn]}},
        }

    match = work(3, "锂离子合成测试题名", "1001-1609")
    server["body"] = response("api.openalex.org", 10, 4)
    server["body"]["results"] = [
        work(1, "未选中的期刊", "1008-0562"),
        work(2, "测试题名", "1005-829X"),
        match,
        match,
        work(5, "超出请求上限", "1005-829X"),
    ]
    rows = cn.search(TERMS, *DATES, 4, page=10)
    assert rows.status == "partial" and len(server["calls"]) == 1
    assert [(r["source_id"], r["page"], r["limit"], r["position"]) for r in rows] == [
        ("W3", 10, 4, 3),
        ("W2", 10, 4, 2),
    ]


def test_doaj_page_two_real_public_subset_survives_literature_merge(server, monkeypatch):
    from molweave import literature
    from molweave.literature import online

    # Public examples from /api/search/articles/ with 锂离子. Author fields omitted.
    def excerpt(code, journal, title, year, article_id):
        return {
            "id": article_id,
            "bibjson": {
                "journal": {"title": journal, "country": "CN", "issns": [code], "language": ["ZH"]},
                "title": title,
                "year": year,
            },
        }

    first = excerpt(
        "1001-1609",
        "Gaoya dianqi",
        "锂离子电池储能电站热失控预警与防护研究进展",
        "2024",
        "173a232b03084779abf0695c35d81609",
    )
    first["bibjson"]["month"] = "1"
    omitted = excerpt(
        "1005-829X",
        "Gongye shui chuli",
        "锂离子电池生产废水处理与回用技术研究进展",
        "2026",
        "32aadf0e98ba43fdad93a7240656e24c",
    )
    third = excerpt(
        "1001-1609",
        "Gaoya dianqi",
        "基于便携式锂离子电源真空开关真空度测量仪的研制",
        "2010",
        "472a30e627da46af82e23db521e24e5f",
    )
    server["body"] = {"page": 2, "pageSize": 3, "results": [first, omitted, third]}
    monkeypatch.setattr(online, "_next_doaj", 0.0)
    plan = {"id": "demo"}
    opts = {
        "terms": ["锂离子"],
        "sources": ["cn_doaj"],
        "as_of": date(2026, 12, 22),
        "date_from": DATES[0],
        "date_to": DATES[1],
        "page": 2,
        "limit": 3,
    }
    preview = literature.preview_search({}, plan, **opts)
    assert not server["calls"]
    refs = literature.search_literature({}, plan, online=True, **opts)
    assert server["calls"] == [preview["queries"][0]["url"]]
    assert refs.search_info["page"] == 2
    source = [r for ref in refs for r in ref["source_records"] if r["source"] == "cn_doaj"]
    assert {(r["source_id"], r["position"]) for r in source} == {(first["id"], 1), (third["id"], 3)}
    assert all(r["page"] == 2 and r["limit"] == 3 for r in source)
    assert all(ref["domestic"] is True and not ref["verified"] for ref in refs)
    # Synthetic contradictory variants must not be accepted even with Chinese titles.
    for field, bad_value in (("country", "US"), ("issns", ["1008-0562"]), ("title", "国内期刊")):
        bad = deepcopy(third)
        bad["bibjson"]["journal"][field] = bad_value
        server["body"]["results"] = [bad]
        assert not cn.search_doaj(["锂离子"], *DATES, 3, page=2)
