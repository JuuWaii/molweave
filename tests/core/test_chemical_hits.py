"""Synthetic local chemistry pages, real workbench, receipts and export. No online calls."""

import json
from copy import deepcopy

import pytest

from molweave import search_returns
from molweave.cnjournals import _online as domestic
from molweave.literature import doi, online
from molweave.storage import Conflict, encode
from tests.core import test_screening as screening
from tests.core import test_search_returns as pages
from tests.core.test_byline_review import deposit
from tests.core.test_instances import request, server
from tests.core.test_report_check import inspect, original, unpack

desk = pages.desk
TITLES = [
    "Contrasting sites on Pt(111)",
    "CO adsorption on Pt (111)",
    "co-adsorption models",
    "Co‐Adsorption at a terrace",
    "Decomposition on Pt (100)",
    "表面CO的振动",
    "Co sites on Pt(111)",
    "CO₂ and adsorbates",
]


def lookup(project, doi_value=pages.DOI):
    return next(r for r in project["literature"] if r.get("doi") == doi_value)


def test_two_identical_pages_second_query_refreshes_score_but_never_the_first_receipt(
    desk, monkeypatch
):
    calls = []

    def respond(params):
        calls.append(params["query.bibliographic"])
        return [pages.article(pages.DOI + str(i), title) for i, title in enumerate(TITLES)]

    monkeypatch.setattr(online, "_request", respond)
    a, b = (["Pt(111)", mark, "adsorption"] for mark in ("CO", "Co"))
    consent = desk.query(terms=a, sources=["crossref"])
    desk.send("/literature", dict(consent, terms=b), 409)
    assert not calls
    first = pages.search(desk, terms=a)
    old = pages.compare(desk, first, 0)
    orig = [row["a"][0] for row in old["rows"]]
    assert [item["position"] for item in orig if "CO" in item["hits"]] == [2, 6]
    ranked = [ref for ref in first["literature"] if ref["doi"].startswith(pages.DOI)]
    assert ranked[0]["title"] == TITLES[1] and ranked[0]["match_score"] == 6
    assert ranked[-1]["match_score"] == 0
    second = pages.search(desk, terms=b)
    assert calls == [" ".join(a), " ".join(b)]
    assert not second["search_history"][1]["added"]
    assert pages.compare(desk, second, 0) == dict(old, updated_at=second["updated_at"])
    both = pages.compare(desk, second, 0, 1)
    assert [r["b"][0]["position"] for r in both["rows"] if "Co" in r["b"][0]["hits"]] == [7]
    assert [r["b"][0]["title"] for r in both["rows"]] == TITLES
    assert all(r["side"] == "both" and r["b"][0]["abstract_hits"] is None for r in both["rows"])
    for i, row in enumerate(both["rows"]):
        current = lookup(second, pages.DOI + str(i))
        assert current["search_terms"] == b and current["matched_terms"] == row["b"][0]["hits"]
        assert current["match_score"] == len(current["matched_terms"]) * 2
        assert not any(current[k] for k in ("verified", "method_verified", "metadata_verified"))
    assert "cobalt" in str(first["search_history"][0]["warnings"])


def test_different_title_and_unstored_abstract_stay_with_their_position(desk, monkeypatch, tmp_path):
    title = "Co sites on Pt (111)"
    alt = "CO in a pore"
    terms = ["CO", "Co", "Pt(111)", "adsorption", "water layer"]
    monkeypatch.setattr(
        online,
        "_request",
        lambda _: [dict(pages.article(), type="erratum"), pages.article(title=title)],
    )
    monkeypatch.setattr(
        online,
        "_request_europe_pmc",
        lambda _: [
            dict(
                pages.europe(pages.DOI.upper(), alt),
                abstractText=pages.SECRET + " CO adsorption, Co‐adsorption",
            ),
            dict(pages.europe(pages.DOI + "-fragment", "Water near Co‐deposition"), abstractText="CO₂"),
            dict(
                pages.europe(pages.DOI + "-cut", "Contrasting sites"), abstractText="x" * 23997 + " CO2"
            ),
        ],
    )
    p = pages.search(desk, terms=terms, sources=("crossref", "europe_pmc"))
    result = pages.compare(desk, p, 0)
    first, fragment, cut = result["rows"]
    left, right = first["a"]
    assert (left["source"], left["position"], left["hits"]) == ("crossref", 2, ["Co", "Pt(111)"])
    assert left["abstract_hits"] is None
    assert (right["source"], right["position"], right["hits"]) == ("europe_pmc", 1, ["CO"])
    assert right["abstract_hits"] == ["adsorption"]
    assert fragment["a"][0]["partial_title_hits"] == ["water"]
    assert fragment["a"][0]["abstract_hits"] == [] and not fragment["a"][0]["hits"]
    assert cut["a"][0]["abstract_hits"] is None and not cut["a"][0]["hits"]
    r = lookup(p)
    assert r["matched_terms"] == left["hits"] and "不同题名" in r["relevance"]
    assert r["match_score"] == 4 and r["bibliography_exportable"]
    saved = desk.send("/bibliography", dict(desk.plan, ids=[r["id"]]))
    raw = original(desk.client, desk.base)
    assert inspect(desk.client, raw)["counts"]["bibliography"] == 1
    entries = unpack(raw)
    assert pages.SECRET.encode() not in b"".join(entries.values())
    for ext in ("enw", "ris", "csl.json"):
        data = entries["bibliography/bibliography." + ext]
        assert title.encode() in data and alt.encode() not in data and b"abstract_hits" not in data
    ledger = json.loads(entries[search_returns.FILE])
    assert [row["abstract_hits"] for row in ledger["searches"][0]["occurrences"]] == [
        None,
        ["adsorption"],
        [],
        None,
    ]
    path = tmp_path / p["id"] / "project.json"
    before = path.read_bytes()
    assert pages.SECRET.encode() not in before
    with server(tmp_path, tmp_path / "loopback.log") as (_, port):
        token = request(port, "/api/bootstrap")["token"]
        project = request(port, desk.base)
        assert project["search_history"] == saved["search_history"]
        view = request(port, desk.base + pages.COMPARE, pages.request(project, 0), token)
        assert view["rows"] == result["rows"] and path.read_bytes() == before
    stored = json.loads(before)
    for value in (["CO", "Co", "CO"], ["Co", "CO"], ["private"], "CO", 1):
        changed = deepcopy(stored)
        hit = changed["search_history"][0]
        batch = changed["search_returns"][hit["return_id"]]
        batch["items"][1]["abstract_hits"] = value
        batch["sha256"] = search_returns._digest(changed, 0, hit, batch["items"])
        with pytest.raises(Conflict):
            search_returns.verified(changed, 0)


def test_domestic_uses_real_topics_only_and_preserves_original_position(desk, monkeypatch):
    def receive(_params):
        return [
            dict(
                deposit(),
                DOI=pages.DOI + "-out",
                **{"published-print": {"date-parts": [[2010]]}},
            ),
            dict(deposit(), DOI=pages.DOI, title=["物理学报 Co‐Adsorption 和 CO₂"]),
            dict(deposit(), DOI=pages.DOI + "-2", title=["Pt (111)表面的CO"]),
        ]

    monkeypatch.setattr(domestic, "_request_crossref", receive)
    p = pages.search(desk, terms=["物理学报", "Pt(111)", "Co", "CO"], sources=("cn_crossref",), page=2)
    results = pages.compare(desk, p, 0)
    by_position = {row["a"][0]["position"]: row["a"][0] for row in results["rows"]}
    assert set(by_position) == {2, 3}
    assert by_position[2]["hits"] == [] and by_position[3]["hits"] == ["Pt(111)", "CO"]
    assert lookup(p)["matched_terms"] == [] and lookup(p)["match_score"] == 0
    assert lookup(p, pages.DOI + "-2")["match_score"] == 4


def test_exact_doi_and_changed_return_never_lend_chemistry_to_original_title(desk, monkeypatch):
    title = "Decomposition model"
    monkeypatch.setattr(
        doi, "_request_doi", lambda *_: {"status": "ok", "message": pages.article(title=title)}
    )
    endpoint = "/literature/doi"
    body = dict(desk.plan, dois=[pages.DOI], source="crossref")
    ticket = desk.send(endpoint + "/preview", body)
    imported = desk.send(endpoint, dict(body, consent=True, preview_id=ticket["preview_id"]))
    assert not lookup(imported)["matched_terms"]
    monkeypatch.setattr(online, "_request", lambda _: [pages.article(title="CO adsorption")])
    new = pages.search(desk, terms=["CO"])
    item = lookup(new)
    assert item["title"] == title and not item["match_score"] and not item["matched_terms"]
    assert "不同" in item["relevance"] and [r["mode"] for r in item["source_records"]] == [
        "doi",
        "keyword",
    ]
    assert pages.compare(desk, new, 1)["rows"][0]["a"][0]["hits"] == ["CO"]


def test_legacy_score_and_review_are_read_only_across_new_queries(desk, monkeypatch, tmp_path):
    monkeypatch.setattr(online, "_request", lambda _: [pages.article(title="Contrasting steps")])
    previous = ["CO", "CO₂", "CO2", "Pt (111)", "Pt(111)"]
    pages.search(desk, terms=previous)
    p = pages.search(desk, terms=["Pt(111)", "Co"])
    path = tmp_path / p["id"] / "project.json"
    stored = json.loads(path.read_bytes())
    stored["version"] = "0.92.0"
    old = lookup(stored)
    old.update(matched_terms=["Co"], match_score=2, relevance="旧版合成说明")
    old["source_records"][0]["title_hits"] = ["CO"]
    for index, hit in enumerate(stored["search_history"]):
        hit["warnings"] = []
        receipt = stored["search_returns"][hit["return_id"]]
        assert "abstract_hits" not in receipt["items"][0]
        receipt["sha256"] = search_returns._digest(stored, index, hit, receipt["items"])
    path.write_bytes(encode(stored))
    baseline = path.read_bytes()
    request = pages.request(p, 0, 1)
    result = screening.review(desk, request)
    kept = desk.send(screening.SAVE, screening.mark(result))
    reloaded = json.loads(desk.read())
    assert lookup(reloaded)["match_score"] == 2
    assert reloaded["search_history"] == stored["search_history"]
    view = pages.compare(desk, reloaded, 0, 1)
    assert all(not view["rows"][0][side][0]["hits"] for side in ("a", "b"))
    assert baseline == path.read_bytes()
    now = pages.search(desk, terms=["CO"])
    assert lookup(now)["match_score"] == 0
    assert json.loads(path.read_bytes())["search_returns"].items() >= stored["search_returns"].items()
    restored = screening.review(desk, pages.request(now, 0, 1))
    assert restored["entries"] == kept["entries"] and restored["counts"]["keep"] == 1


def test_bounded_abstract_and_clipped_formula_never_manufacture_a_hit(desk, monkeypatch):
    clipped = "x" * 597 + " CO₂"
    exponent = "SO<sub>4</sub><sup>2−</sup>"
    monkeypatch.setattr(
        online,
        "_request",
        lambda _: [
            pages.article(title=clipped),
            pages.article(pages.DOI + "-charge", exponent),
            pages.article(pages.DOI + "-tag", "CO<sub>2</sub> and MoS<sup>2</sup>"),
        ],
    )
    p = pages.search(desk, terms=["CO", "CO2", "SO4", "SO42-", "SO₄²⁻", "MoS2"])
    cut, charge, mixed = [row["a"][0] for row in pages.compare(desk, p, 0)["rows"]]
    assert cut["status"] == "review" and cut["metadata_incomplete"] and not cut["hits"]
    assert lookup(p)["match_score"] == 0
    assert charge["hits"] == ["SO₄²⁻"]
    assert mixed["hits"] == ["CO2"]
