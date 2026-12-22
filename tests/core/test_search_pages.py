"""Only the requested page may be sent, even when the selected providers share an upstream."""

import json
from urllib.parse import parse_qs, urlsplit

from molweave.literature import online
from tests.core.test_discovery import Desk

ROUTE = "/literature"


def test_exact_page_preview_and_excluded_flows(service, monkeypatch):
    d = Desk(service)
    calls = []
    monkeypatch.setattr(online, "_request", lambda params: calls.append(params) or [])
    sources = ["doaj", "openalex", "crossref", "cn_doaj", "cn_crossref", "cnjournals"]
    options = {**d.plan, "terms": ["水模型"], "limit": 50, "sources": sources, "page": 10}
    preview = ROUTE + "/preview"
    view = d.send(preview, options)
    assert view["page"] == 10 and view["limit"] == 50
    assert len(view["queries"]) == 6
    for q in view["queries"]:
        params = parse_qs(urlsplit(q["url"]).query)
        assert q["page"] == 10 and q["limit"] == 50
        if q["upstream"] == "crossref":
            assert params["offset"] == ["450"] and params["rows"] == ["50"]
        else:
            assert params["page"] == ["10"]
            assert params["pageSize" if q["upstream"] == "doaj" else "per_page"] == ["50"]
    failure = d.send(preview, {**options, "sources": [*sources, "europe_pmc"]}, 422)
    assert "Europe PMC" in str(failure) and "重新预览" in str(failure)
    for bad in (0, 11, False, True, None, 1.5, "2"):
        d.send(preview, {**options, "page": bad}, 422)
    d.send(ROUTE, {"consent": True, "online": True, "page": 2}, 403)
    d.send(ROUTE + "/doi/preview", {**d.plan, "dois": ["10.0000/synthetic.fixture"], "page": 1}, 422)
    assert not calls
    assert not json.loads(d.read())["search_history"]


def test_page_consent_replay_and_merging_with_separate_exports(service, monkeypatch):
    d = Desk(service)
    doi = "10.0000/synthetic.pages"
    calls = []

    def request(params):
        offset = params.get("offset", 0)
        calls.append(offset)
        assert params["rows"] == 3
        if offset == 27:
            return []
        return [
            {
                "DOI": doi,
                "title": ["水模型跨页题录"],
                "type": "journal-article",
                "container-title": ["合成测试刊"],
                "author": [{"family": "测试甲"}],
                "published": {"date-parts": [[2014, 5, 12]]},
            }
        ]

    monkeypatch.setattr(online, "_request", request)
    options = {"terms": ["水模型"], "sources": ["crossref"], "limit": 3, "date_from": "1000-01-01"}
    body = d.query(**options, page=3)
    d.send(ROUTE, {**body, "page": 2}, 409)
    d.send(ROUTE, body, 409)
    body = d.query(**options, page=3)
    d.send(ROUTE, {k: v for k, v in body.items() if k != "page"}, 409)
    d.send(ROUTE, {**body, "consent": False}, 403)
    assert calls == []
    selected = next(r["id"] for r in d.project["literature"] if r["eligible"]["jcr"])
    d.send("/references", {"ids": [selected]})
    first = d.query(**options)
    assert first.pop("page") == 1
    p = d.send(ROUTE, first)
    candidate = next(r for r in p["literature"] if r.get("doi") == doi)
    d.send("/bibliography", {**d.plan, "ids": [candidate["id"]]})
    for page in (3, 10):
        approved = d.query(**options, page=page)
        p = d.send(ROUTE, approved)
        d.send(ROUTE, approved, 409)
        assert p["selected_bibliography_ids"] == [candidate["id"]]
        assert p["selected_literature_ids"] == [selected]
    assert calls == [0, 6, 27]
    (merged,) = [r for r in p["literature"] if r.get("doi") == doi]
    assert not merged["verified"] and {r["page"] for r in merged["source_records"]} == {1, 3}
    events = p["search_history"]
    assert all(h["plan_id"] == d.plan["plan_id"] for h in events)
    assert [(h["page"], h["returned"], h["added"]) for h in events] == [
        (1, 1, 1),
        (3, 1, 0),
        (10, 0, 0),
    ]
    assert "现有记录合并" in str(events[1]["warnings"])
    assert "没有可加入" in str(events[2]["warnings"])
    z = d.archive()
    assert json.loads(z["metadata/searches.json"]) == events
    for report in ("report.html", "report.md"):
        text = z[report].decode()
        assert all(s in text for s in ("第 3 页", "第 10 页", "每来源至多 3 条", "本页无可加入"))
    for fmt in ("ris", "enw"):
        assert doi not in z[f"references/references.{fmt}"].decode()
        assert doi in z[f"bibliography/bibliography.{fmt}"].decode()
    assert calls == [0, 6, 27]
