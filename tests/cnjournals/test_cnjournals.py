"""Offline tests using small public metadata excerpts. No network, private keys or project data."""

import json
import re
from copy import deepcopy
from datetime import date
from email.message import Message
from io import BytesIO
from urllib.parse import urlsplit

import pytest

from molweave import cnjournals as cn
from molweave.cnjournals import _online

START, END = "1000-01-01", "2025-12-31"


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    def blocked(*args, **kwargs):
        pytest.fail("unexpected network call")

    monkeypatch.setattr(_online, "HTTPSConnection", blocked)


@pytest.fixture
def recent():
    # Selected fields, https://openalex.org/W7252940808 and the publisher link below.
    return {
        "id": "https://openalex.org/W7252940808",
        "title": "硅烯-二硫化锡复合材料表面锂/钠原子的吸附及迁移行为",
        "publication_date": "2025-08-09",
        "publication_year": 2025,
        "primary_location": {
            "source": {"issn": ["0251-0790"], "type": "journal"},
            "landing_page_url": "https://cjournal.hep.com.cn/0251-0790/CN/10.7503/cjcu20250054",
        },
        "doi": "https://doi.org/10.7503/cjcu20250054",
        "is_retracted": False,
        "type": "article",
        "language": "zh",
        "authorships": [
            {"raw_author_name": n}
            for n in ["卫诗倩", "李佳妮", "邱梅", "李纤", "陈茂霞", "范强", "唐凡", "范未峰", "胡育"]
        ],
        "biblio": {"volume": "46", "issue": "8"},
    }


@pytest.fixture
def archive():
    # Metadata without a DOI, https://openalex.org/W876428149.
    return {
        "id": "https://openalex.org/W876428149",
        "title": "新型锂离子电池阳极材料Li2.7Mg0.3N的研究",
        "publication_date": "2001-01-01",
        "publication_year": 2001,
        "primary_location": {"source": {"issn": ["0567-7351"], "type": "journal"}},
        "doi": None,
        "is_retracted": False,
        "type": "article",
        "language": "zh",
        "authorships": [
            {"raw_author_name": n} for n in ["闫俊美", "杨金贤", "贾永忠", "王政存", "景燕周圆"]
        ],
        "biblio": {"volume": "59", "issue": "12", "first_page": "2158", "last_page": "2161"},
    }


@pytest.fixture
def reply(monkeypatch):
    def make(rows=None, *, status=200, media="application/json", raw=None):
        calls = []

        class Connection:
            sock = None

            def __init__(self, host, timeout):
                assert host == "api.openalex.org" and 0 < timeout <= 10
                self.headers = Message()
                self.headers["Content-Type"] = media
                self.status = status
                self.read1 = BytesIO(
                    raw if raw is not None else json.dumps({"results": rows}).encode()
                ).read1
                self.closed = False

            def request(self, method, path, headers):
                assert method == "GET" and set(headers) == {"User-Agent", "Accept"}
                self.path = path
                calls.append(self)

            def getresponse(self):
                return self

            def close(self):
                self.closed = True

        monkeypatch.setattr(_online, "HTTPSConnection", Connection)
        return calls

    return make


def test_catalog_portals_offline():
    journals = cn.catalog()
    assert len(journals) >= 12 and len({j["issn"] for j in journals}) == len(journals)
    for j in journals:
        assert j["url"].startswith("https://") and j["english_name"] and j["category"]
        assert j["evidence_url"].endswith(j["issn"])
        assert re.fullmatch(r"\d{4}-\d{3}[0-9X]", j["issn"])
        raw = j["issn"].replace("-", "")
        assert sum((8 - i) * (10 if c == "X" else int(c)) for i, c in enumerate(raw)) % 11 == 0
        for alias in (j["name"], j["english_name"], j["issn"], raw, f"《{j['name']}》"):
            assert cn.preview([alias, "锂离子"], START, END)["issns"] == [j["issn"]]
    journals[0]["name"] = "modified"
    assert cn.catalog()[0]["name"] != "modified"
    assert {urlsplit(p["url"]).hostname for p in cn.portals()} == {
        "www.cnki.net",
        "www.wanfangdata.com.cn",
        "qikan.cqvip.com",
        "opaj.napstic.cn",
    }


def test_local_preview():
    q = cn.preview(["《物理化学学报》", "lithium ion", "DFT", "吸附"], START, END, 35)
    assert q["issns"] == ["1000-6818"] and q["source"] == "cnjournals"
    assert q["topics"] == ["lithium ion", "DFT", "吸附"]
    assert (
        q["params"]["search"] == '("lithium ion" OR "锂离子") AND ("DFT" OR "密度泛函理论" OR "吸附")'
    )
    assert all(
        word in q["query"]
        for word in [START, END, "api.openalex.org/works", "1000-6818", "锂离子", "35"]
    )
    assert q["params"]["per_page"] == 35
    assert "primary_location.source.issn:" in q["params"]["filter"]
    assert "language:zh|en" in q["params"]["filter"]
    assert cn.preview(["Acta Chimica Sinica", "ISSN 0567-7351"], START, END)["issns"] == ["0567-7351"]
    assert cn.preview(["化学学报"], START, END)["params"]["sort"] == "publication_date:desc"
    assert cn.preview(["物理化学学报", "物理学报"], START, END)["issns"] == ["1000-6818", "1000-3290"]


def test_public_system_translations_are_in_the_consent_preview():
    q = cn.preview(["diglyme", "lithium ion", "ion solvation"], START, END)
    assert q["params"]["search"] in q["query"]
    for phrase in ["二甘醇二甲醚", "二乙二醇二甲醚", "锂离子", "离子溶剂化"]:
        assert phrase in q["params"]["search"]
    zh = cn.preview(["锂离子", "聚醚"], START, END)
    assert zh["params"]["search"] == '("锂离子") AND ("聚醚")'


@pytest.mark.parametrize(
    "terms",
    [
        [],
        "锂",
        [""],
        [None],
        [1],
        ["a"] * 13,
        ["长" * 97],
        ["路径.xyz"],
        ["https://example.invalid"],
        [".."],
        ["q\ntext"],
        ["access_token"],
        ["O 0.1 0.2 0.3"],
        ["x＠example.org"],
        ["x\u200by"],
        ["0000-0000"],
        ["《未列入的刊名》"],
    ],
)
def test_invalid_terms(terms):
    with pytest.raises(ValueError):
        cn.search(terms, START, END, 5)


@pytest.mark.parametrize(
    "start,end,limit",
    [
        ("2021-02-29", END, 5),
        (START, "20250101", 1),
        (END, START, 3),
        ("0001-01-01", END, 1),
        (START, END, 0),
        (START, END, 51),
        (START, END, True),
        (START, END, 1.5),
    ],
)
def test_invalid_limits(start, end, limit):
    with pytest.raises(ValueError):
        cn.search(["氢键"], start, end, limit)


def test_recent_chinese_bibliography(reply, recent):
    terms = ["高等学校化学学报", "锂离子"]
    expected = cn.preview(terms, "2025-01-01", END, 5)
    calls = reply([recent])
    rows = cn.search(terms, "2025-01-01", END, 5)
    assert len(calls) == 1 and calls[0].closed
    assert "https://api.openalex.org" + calls[0].path == expected["url"]
    assert len(rows) == 1 and rows.status == "ok"
    row = rows[0]
    assert row["title"] == recent["title"] and row["authors"][:2] == ["卫诗倩", "李佳妮"]
    assert row["domestic"] and row["country"] == "CN" and row["source"] == "cnjournals"
    assert row["journal"] == "高等学校化学学报" and row["source_id"] == "W7252940808"
    assert row["source_url"] == recent["primary_location"]["landing_page_url"]
    assert row["doi"] == "10.7503/cjcu20250054" and row["date"] == "2025-08-09"
    assert row["title_hits"] == [] and row["pages"] == "" and "verified" not in row


def test_historical_no_doi_and_partial_dates(reply, archive):
    reply([archive])
    result = cn.search(["化学学报", "锂离子"], START, END)
    assert len(result) == 1 and result[0]["doi"] == ""
    assert result[0]["source_url"] == archive["id"]
    assert result[0]["date"] == "2001" and result[0]["pages"] == "2158-2161"
    assert result[0]["title_hits"] == ["锂离子"]
    assert not cn.search(["锂离子"], "2001-05-12", END)
    assert not cn.search(["锂离子"], START, "2001-05-12")


def test_filter_again_and_deduplicate(reply, recent, archive):
    foreign = deepcopy(recent)
    foreign["primary_location"]["source"]["issn"] = ["0028-0836"]
    foreign["authorships"][0]["countries"] = ["CN"]
    reply([foreign, archive, recent, recent])
    records = cn.search(["0251-0790", "硅烯"], START, END)
    assert len(records) == 1 and records.status == "partial"
    assert records[0]["title_hits"] == ["硅烯"]
    assert not cn.search(["高分子学报"], START, END)
    assert not cn.search(["锂离子"], "2020-01-01", "2024-12-31")


@pytest.mark.parametrize(
    "update",
    [
        {"is_retracted": True},
        {"language": "ja"},
        {"title": "撤稿声明"},
        {"title": "<script>text</script>"},
        {"title": "a\u200bb"},
        {"id": "https://example.invalid/W234"},
        {"doi": "10.9999/../outside"},
        {"primary_location": {"source": {"issn": ["0567-7351"], "type": "repository"}}},
        {"primary_location": {"source": {"issn": ["0567-7351", "1000-6818"], "type": "journal"}}},
        {"publication_year": 2024},
        {"type": "book"},
        {"authorships": [{"raw_author_name": "a@example.invalid"}]},
    ],
)
def test_skip_unsafe_or_unsupported(reply, recent, update):
    reply([dict(recent, **update)])
    rows = cn.search(["吸附"], START, END)
    assert not rows and rows.warnings


@pytest.mark.parametrize(
    "url",
    [
        "https://cjournal.hep.com.cn/0251-0790/CN/../oops",
        "https://example.invalid/",
        "https://cjournal.hep.com.cn/0251-0790/X?key=x",
        "http://127.0.0.1/",
        "https://cjournal.hep.com.cn/0251-0790/text.pdf",
    ],
)
def test_no_provider_url_requests(reply, recent, url):
    recent["primary_location"]["landing_page_url"] = url
    calls = reply([recent])
    rows = cn.search(["硅烯"], START, END)
    assert len(calls) == 1 and rows[0]["source_url"] == recent["id"]


@pytest.mark.parametrize(
    "settings",
    [
        {"status": 302},
        {"status": 429},
        {"status": 503},
        {"media": "text/html"},
        {"raw": b"not json"},
        {"raw": b"{}"},
        {"raw": b"x" * 2_500_001},
    ],
)
def test_failed_responses_are_not_candidates(reply, settings):
    calls = reply([], **settings)
    result = cn.search(["锂离子"], START, END)
    assert result.status == "error" and not result and result.warnings
    assert len(calls) == 1 and calls[0].closed


def test_timeout_and_zero_results(reply, monkeypatch):
    reply([])
    result = cn.search(["石墨烯"], START, END)
    assert not result and result.status == "empty" and not result.warnings

    def timeout(params):
        raise TimeoutError("not for display")

    monkeypatch.setattr(_online, "_request", timeout)
    result = cn.search(["石墨烯"], START, END)
    assert not result and result.status == "timeout" and "not for display" not in str(result.warnings)


def test_literature_bridge_preserves_unverified_records(tmp_path, reply, recent, archive):
    from molweave import literature

    calls = reply([recent, archive])
    p = {"systems": [], "structures": [], "direction": "吸附"}
    plan = {
        "id": "cp2k-pbe",
        "method": "PBE",
        "basis": "DZVP-MOLOPT-SR-GTH",
        "keywords": ["adsorption"],
    }
    options = {
        "sources": ["cnjournals"],
        "terms": ["锂离子"],
        "date_from": START,
        "date_to": END,
        "limit": 5,
        "as_of": date(2026, 12, 22),
    }
    preview = literature.preview_search(p, plan, **options)
    assert not calls and preview["queries"][0]["source"] == "cnjournals"
    results = literature.search_literature(p, plan, online=True, **options)
    assert (
        len(calls) == 1 and "https://api.openalex.org" + calls[0].path == preview["queries"][0]["url"]
    )
    actual = [r for r in results if "cnjournals" in r["sources"]]
    assert len(actual) == 2
    assert all(r["domestic"] and r["bibliography_exportable"] and not r["verified"] for r in actual)
    assert len({r["id"] for r in actual}) == 2
    files = literature.export_bibliography(actual, tmp_path)["files"]
    assert len(files) == 2
    for f in files:
        text = (tmp_path / f["path"]).read_text(encoding="utf-8-sig")
        assert all(r["title"] in text for r in actual)
        assert "10.7503/cjcu20250054" in text


def test_chemical_engineering_import():
    # RIS transcription of https://hgjz.cip.com.cn/CN/Y2019/V38/I07/3253
    from molweave import bibliography, literature

    text = """TY  - JOUR
TI  - 密度泛函理论在高电压电解液设计中的应用
AU  - 李南
AU  - 马国强
AU  - 车海英
AU  - 蒋志敏
AU  - 沈旻
AU  - 董经博
AU  - 陈慧闯
AU  - 马紫峰
JO  - 化工进展
SN  - 1000-6613
VL  - 38
IS  - 07
PY  - 2019
SP  - 3253
EP  - 3264
DO  - 10.16085/j.issn.1000-6613.2018-1808
ER  -
"""
    data = bibliography.parse(text, format="ris", source="import")
    refs = literature.normalize_references(
        data["records"], {"id": "test"}, source=data["source"], as_of=date(2026, 12, 22)
    )
    assert len(refs) == 1 and refs[0]["domestic"] is True
    assert "1000-6613" in refs[0]["domestic_evidence"]
    assert refs[0]["bibliography_exportable"] and not refs[0]["verified"]
    for alias in ("化工进展", "Chemical Industry and Engineering Progress", "1000-6613"):
        assert cn.preview([alias, "电解液"], START, END)["issns"] == ["1000-6613"]


def test_historical_canonical_issns():
    from molweave.cnjournals._catalog import edition_matches

    # OpenAlex may report both ISSNs in one source. Use the edition in force at publication.
    for year, expected in (
        (1995, []),
        (1996, ["1006-9240"]),
        (2009, ["1006-9240"]),
        (2010, ["1674-7224"]),
    ):
        assert [c for c in ("1006-9240", "1674-7224") if edition_matches(c, year)] == expected


def test_country_conflict_skipped(reply, recent):
    recent["primary_location"]["source"]["country_code"] = "US"
    reply([recent])
    assert not cn.search(["锂离子"], START, END)


def test_mismatched_article_url_uses_metadata_link(reply, recent):
    recent["primary_location"]["landing_page_url"] = (
        "https://cjournal.hep.com.cn/0251-0790/CN/10.7503/cjcu20250024"
    )
    reply([recent])
    assert cn.search(["硅烯"], START, END)[0]["source_url"] == recent["id"]
