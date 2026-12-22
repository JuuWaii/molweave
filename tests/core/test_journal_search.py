"""Single-journal consent, actual article identifiers and preserved provider trails."""

import json

import pytest

from molweave.literature import online
from tests.core.test_discovery import Desk

CODE = "1050-124X"
DOI = "10.5555/test-journal-issn"
OPTIONS = {
    "terms": ["hydrogen bond"],
    "page": 2,
    "limit": 3,
    "sources": ["crossref", "doaj"],
    "journal_issn": "1050124x",
}


@pytest.fixture
def upstream(monkeypatch):
    """Replace both outgoing API clients at the HTTP boundary using synthetic records."""
    calls = []

    def response(host, path, deadline):
        calls.append(f"https://{host}{path}")
        if host == "api.crossref.org":
            item = {
                "type": "journal-article",
                "title": ["Hydrogen bond test"],
                "DOI": DOI,
                "author": [{"family": "Sample"}],
                "container-title": ["Test journal"],
                "published": {"date-parts": [[2026, 1, 1]]},
            }
            return {"status": "ok", "message": {"items": [item, {**item, "ISSN": ["0317-8471", CODE]}]}}
        assert host == "doaj.org"
        bib = {
            "title": "Hydrogen bond test",
            "identifier": [{"type": "doi", "id": DOI}],
            "author": [{"name": "Sample"}],
            "year": "2026",
            "month": "01",
            "day": "01",
        }
        return {
            "results": [
                {
                    "id": "f" * 32,
                    "bibjson": {**bib, "journal": {"title": "Test journal", "issns": codes}},
                }
                for codes in (["0317-8471"], ["0317-8471", CODE])
            ]
        }

    monkeypatch.setattr(online, "_read_json", response)
    monkeypatch.setattr(online, "_next_crossref", 0.0)
    monkeypatch.setattr(online, "_next_doaj", 0.0)
    return calls


def test_unsupported_issn_and_changed_ticket_have_no_external_effect(service, upstream):
    d = Desk(service)
    settings = {**d.plan, **OPTIONS}
    for code in ("", "0000-0000", "1050-1240", "1050-124X ", "105O124X", 10501240, ["1050-124X"]):
        d.send("/literature/preview", {**settings, "journal_issn": code}, 422)
    for other in ("cn_crossref", "cn_doaj", "cnjournals", "europe_pmc", "openalex"):
        d.send("/literature/preview", {**settings, "sources": [other, "crossref"], "page": 1}, 422)
    d.send("/literature/preview", {**d.plan, "journal_issn": CODE}, 422)
    for change in (
        {"journal_issn": "0317-8471"},
        {"journal_issn": None},
        {"page": 3},
        {"sources": ["crossref"]},
    ):
        view = d.send("/literature/preview", settings)
        request = {**settings, "preview_id": view["preview_id"], "consent": True, "online": True}
        d.send("/literature", {**request, "consent": False}, 403)
        d.send("/literature", {**request, **change}, 409)
        d.send("/literature", request, 409)
    assert not upstream and not json.loads(d.read()).get("search_history")


def test_matching_articles_only_and_repeated_page_evidence(service, upstream):
    d = Desk(service)
    settings = {**d.plan, **OPTIONS}
    first = d.send("/literature/preview", settings)
    assert not upstream and first["journal_issn"] == CODE
    for page in (2, 3):
        if page == 2:
            view = first
        else:
            fields = ("plan_id", "terms", "limit", "date_from", "date_to", "sources", "journal_issn")
            saved = json.loads(d.read())["search_history"][-1]
            settings = {**{k: saved[k] for k in fields}, "page": page}
            view = d.send("/literature/preview", settings)
        assert all(q["journal_issn"] == CODE for q in view["queries"])
        args = {**settings, "online": True, "consent": True, "preview_id": view["preview_id"]}
        p = d.send("/literature", args)
        d.send("/literature", args, 409)
        assert sorted(upstream[-2:]) == sorted(q["url"] for q in view["queries"])
        history = p["search_history"][-1]
        assert history["journal_issn"] == CODE and history["page"] == page
        assert history["added"] == int(page == 2) and history["returned"] == 1
        assert all(prov["rejected_issn"] == 1 for prov in history["providers"])
    assert len(upstream) == 4
    (found,) = [r for r in p["literature"] if r.get("doi") == DOI]
    assert not found["verified"] and not found["scie"] and not any(found["eligible"].values())
    assert not found["domestic"] and found["issn"] == "0317-8471"
    assert {r["page"] for r in found["source_records"]} == {2, 3}
    assert len(found["source_records"]) == 4 and all(
        r["journal_issn"] == CODE for r in found["source_records"]
    )
    d.send("/references", {"ids": [found["id"]]}, 422)
    d.send("/bibliography", {**d.plan, "ids": [found["id"]]})
    files = d.archive()
    assert json.loads(files["metadata/searches.json"]) == p["search_history"]
    assert not json.loads(files["metadata/evidence.json"])
    for suffix in ("ris", "enw"):
        assert any(
            k.startswith("bibliography/")
            and k.endswith("." + suffix)
            and CODE.encode() in b
            and DOI.encode() in b
            for k, b in files.items()
        )
    for name in ("report.md", "report.html"):
        assert f"单刊 ISSN {CODE}" in files[name].decode().replace(r"\-", "-")
    assert len(upstream) == 4
