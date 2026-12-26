"""The local term helper has no access to project state, credentials, or search consent."""

import json
from copy import deepcopy

import pytest

from molweave import assistant, literature, term_helper
from molweave.cnjournals import _online as domestic
from molweave.consent import Previews
from molweave.literature import online
from molweave.storage import Store
from tests.core.test_discovery import Desk
from tests.core.test_partial_dates import SETTINGS, item

CATALOG = "/api/terms"
SUGGEST = CATALOG + "/suggest"
HIDDEN = "PRIVATE-TEST-PHRASE"
EN = "carbonyl oxidative addition"
ZH = "羰基 氧化加成"


def suggest(client, terms):
    response = client.post(SUGGEST, json={"terms": terms})
    assert response.status_code == 200, response.text[:200]
    assert response.headers["cache-control"] == "no-store"
    data = response.json()
    assert set(data) == {"version", "rows", "warnings"} and data["version"] == "1"
    assert [r["index"] for r in data["rows"]] == list(range(len(terms)))
    return data["rows"]


def test_public_vocabulary_is_independent_of_project_and_model(service, monkeypatch, tmp_path):
    c, boot = service
    assert "term_catalog" not in boot
    before = list(tmp_path.iterdir())

    def forbidden(*args, **kwargs):
        pytest.fail("Term lookup accessed a project, assistant, consent or provider")

    for module, names in [
        (Store, ("load", "summaries", "save", "file")),
        (Previews, ("issue", "consume")),
        (assistant, ("preview", "advise")),
        (literature, ("preview_search", "search_literature")),
        (domestic, ("_read_json",)),
    ]:
        for name in names:
            monkeypatch.setattr(module, name, forbidden)
    response = c.get(CATALOG)
    assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
    data = response.json()
    assert set(data) == {"version", "entries", "warnings"} and data["version"] == "1"
    lookup = {e["id"]: e for e in data["entries"]}
    assert len(lookup) == len(data["entries"]) and all(e["group"] for e in lookup.values())
    terms = [
        "水二聚体",
        "二乙二醇二甲醚",
        ZH,
        EN,
        "氢键",
        "锂离子",
        "聚醚",
        "分子动力学",
        "氧化加成",
        "羰基",
        "二甘醇二甲醚",
        "电解液",
    ]
    expected = [
        "water dimer",
        "diglyme",
        EN,
        ZH,
        "hydrogen bond",
        "lithium ion",
        "polyether",
        "molecular dynamics",
        "oxidative addition",
        "carbonyl",
        "diglyme",
        "electrolyte solution",
    ]
    rows = suggest(c, terms)
    for row, expected_word in zip(rows, expected, strict=True):
        assert any(s["kind"] == "equivalent" and s["text"] == expected_word for s in row["suggestions"])
        for choice in row["suggestions"]:
            assert choice["kind"] in ("equivalent", "related")
            assert choice["text"] in {
                " ".join(lookup[i][lang] for i in choice["ids"]) for lang in ("zh", "en")
            }
    assert any(s["kind"] == "related" and s["text"] == "water cluster" for s in rows[0]["suggestions"])
    assert any(s["kind"] == "related" and s["text"] == "electrolyte" for s in rows[-1]["suggestions"])
    assert c.get(CATALOG).json() == data
    assert list(tmp_path.iterdir()) == before


def test_conservative_boundaries_and_no_echo(service):
    c, _ = service
    terms = [
        "CO",
        "Co",
        "NO",
        "No",
        "C",
        "C++",
        "0253-2786",
        "有机化学",
        "《有机化学》",
        "MD",
        HIDDEN,
        HIDDEN + " 氢键",
    ]
    rows = suggest(c, terms)
    assert all(r["reason"].strip() and not r["suggestions"] for r in rows)
    assert HIDDEN not in str(rows)
    rows = suggest(c, ["羰基", "carbonyl", "羰基"])
    assert rows[0]["suggestions"] == rows[2]["suggestions"]


@pytest.mark.parametrize(
    "terms",
    [
        None,
        False,
        [],
        "氢键",
        [""],
        [" "],
        ["氢键"] * 13,
        [False],
        [1],
        [None],
        [{"text": "water"}],
        [["羰基"]],
        ["x" * 97],
        ["O 0.0 1 2"],
        ["SMILES CCO"],
        ["water\nCO"],
        ["test.xyz"],
        ["/tmp/test"],
        ["https://invalid.example"],
        ["private@example.invalid"],
        ["api_key TEST"],
        ["abc\u200bdef"],
        ["\u2028"],
    ],
)
def test_rejects_non_public_or_invalid_input_without_echo(service, terms):
    c, _ = service
    response = c.post(SUGGEST, json={"terms": terms})
    assert response.status_code == 422 and response.json() == {"error": term_helper.INVALID}


def test_only_bounded_json_and_same_origin(service):
    c, _ = service
    payload = {"terms": ["氢键"]}
    for url in (CATALOG, SUGGEST):
        send = c.get if url == CATALOG else c.post
        assert send(url, headers={"Origin": "null"}).status_code == 403
        assert send(url, headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403
        for headers in ({"Authorization": HIDDEN}, {"X-API-Key": HIDDEN}):
            response = send(url, headers=headers)
            assert response.status_code == 422 and HIDDEN not in response.text
        assert send(url + "?terms=" + HIDDEN).status_code == 422
    assert c.request("GET", CATALOG, content=b"abc").status_code == 422
    assert c.get(SUGGEST).status_code == 405
    assert c.post(CATALOG, json=payload).status_code == 405
    assert c.post(SUGGEST, json=payload, headers={"X-MolWeave-Token": "TEST"}).status_code == 403
    assert c.post(SUGGEST, content=b"text").status_code == 415
    content = {"Content-Type": "application/json"}
    assert c.post(SUGGEST, headers=content, content=b" " * 16385).status_code == 413
    for raw in (
        b"{}",
        b"null",
        b"[]",
        b"\xff",
        b"{",
        b'{"terms":["first"],"terms":["second"]}',
        b'{"terms":["\\ud800"]}',
        b"[" * 1100 + b"]" * 1100,
    ):
        response = c.post(SUGGEST, headers=content, content=raw)
        assert response.status_code == 422 and response.json() == {"error": term_helper.INVALID}
    for extra in (
        "project_id",
        "systems",
        "text",
        "use_openalex_key",
        "openalex_api_key",
        "consent",
        "preview_id",
        "sources",
        HIDDEN,
    ):
        response = c.post(SUGGEST, json={**payload, extra: HIDDEN})
        assert response.status_code == 422 and HIDDEN not in response.text


def test_corrupt_dictionary_or_untraceable_suggestion_is_not_returned(service, monkeypatch):
    c, _ = service
    catalog = c.get(CATALOG).json()
    good = c.post(SUGGEST, json={"terms": [ZH]}).json()
    for change in [
        {"ids": ["unlisted"]},
        {"text": HIDDEN},
        {"kind": "approved"},
        {"ref": HIDDEN},
    ]:
        response = deepcopy(good)
        response["rows"][0]["suggestions"][0].update(change)
        monkeypatch.setattr(literature, "suggest_terms", lambda _, output=response: output)
        rejected = c.post(SUGGEST, json={"terms": [ZH]})
        assert rejected.status_code == 503 and HIDDEN not in rejected.text
    catalog["entries"].append(catalog["entries"][0])
    monkeypatch.setattr(literature, "term_catalog", lambda: catalog)
    assert c.get(CATALOG).status_code == 503

    def unavailable(*args):
        raise RuntimeError(HIDDEN)

    monkeypatch.setattr(literature, "term_catalog", unavailable)
    monkeypatch.setattr(literature, "suggest_terms", unavailable)
    for reply in [c.get(CATALOG), c.post(SUGGEST, json={"terms": [ZH]})]:
        assert reply.status_code == 503 and HIDDEN not in reply.text


def test_equivalent_edits_preserve_single_journal_and_multi_source_page(service, monkeypatch):
    d = Desk(service)
    before = d.read()

    def unexpected(*args):
        pytest.fail("Preview contacted a provider")

    monkeypatch.setattr(online, "_read_json", unexpected)
    args = {
        **d.plan,
        "terms": ["锂离子", "溶剂化"],
        "sources": ["crossref", "doaj"],
        "journal_issn": "1050124x",
        "limit": 11,
        "page": 3,
    }
    old = d.send("/literature/preview", args)
    options = suggest(d.client, args["terms"])[1]["suggestions"]
    replacement = next(s["text"] for s in options if s["kind"] == "equivalent")
    edited = dict(args, terms=["锂离子", replacement])
    fresh = d.send("/literature/preview", edited)
    assert old["preview_id"] != fresh["preview_id"]
    assert fresh["terms"] == ["锂离子", "solvation"]
    assert old["sources"] == fresh["sources"] == args["sources"]
    assert all(fresh[k] == old[k] for k in ("date_from", "date_to", "limit", "page", "journal_issn"))
    assert len(fresh["queries"]) == 2
    assert all(q["journal_issn"] == "1050-124X" and q["page"] == 3 for q in fresh["queries"])
    d.send("/literature", dict(edited, online=True, consent=True, preview_id=old["preview_id"]), 409)
    assert before == d.read()


def test_edited_terms_need_new_preview_no_extra_calls_or_evidence(service, monkeypatch, tmp_path):
    d = Desk(service)
    calls = []

    def response(host, params):
        assert host == domestic.CROSSREF_HOST
        calls.append(dict(params))
        return {"status": "ok", "message": {"items": [item([2026])]}}

    monkeypatch.setattr(domestic, "_read_json", response)
    monkeypatch.setattr(online, "_wait_until", lambda *_: None)
    strict = next(r["id"] for r in d.project["literature"] if r["eligible"]["jcr"])
    d.send("/references", {"ids": [strict]})
    unchanged = d.read()
    previous = {
        **d.plan,
        **SETTINGS,
        "terms": ["有机化学", ZH],
        "page": 2,
        "include_partial_dates": True,
    }
    old = d.send("/literature/preview", previous)
    title, phrase = suggest(d.client, previous["terms"])
    assert not title["suggestions"]
    choice = next(s for s in phrase["suggestions"] if s["kind"] == "equivalent")
    edited = dict(previous, terms=["有机化学", choice["text"]])
    fresh = d.send("/literature/preview", edited)
    assert old["terms"] == previous["terms"] and fresh["terms"] == ["有机化学", EN]
    assert old["preview_id"] != fresh["preview_id"]
    assert len(old["queries"]) == len(fresh["queries"]) == 1
    params = fresh["queries"][0]["params"]
    assert params == {**old["queries"][0]["params"], "query.title": EN}
    assert "issn:0253-2786" in params["filter"] and int(params["offset"]) == 6
    pending = dict(edited, consent=True, online=True, preview_id=fresh["preview_id"])
    d.send("/literature", dict(pending, preview_id=old["preview_id"]), 409)
    d.send("/literature", dict(pending, consent=False), 403)
    assert d.read() == unchanged and not calls
    saved = d.send("/literature", pending)
    d.send("/literature", pending, 409)
    assert calls == [params]
    assert saved["selected_literature_ids"] == [strict] and not saved["selected_bibliography_ids"]
    (history,) = saved["search_history"]
    assert (
        history["terms"] == edited["terms"]
        and history["page"] == 2
        and history["include_partial_dates"]
    )
    raw = next(r for r in saved["literature"] if "cn_crossref" in r["sources"])
    assert (
        not raw["verified"]
        and not raw["method_verified"]
        and raw["eligible"] == {"jcr": False, "cas": False}
    )
    assert raw["source_records"][0]["date_match"]["partial"]
    assert Store(tmp_path).load(saved["id"])["search_history"] == [history]
    files = d.archive()
    assert json.loads(files["metadata/searches.json"]) == [history]
    assert (
        ZH.encode() not in files["metadata/searches.json"]
        and b'"suggestions"' not in files["metadata/searches.json"]
    )
    assert EN in json.dumps(history)
