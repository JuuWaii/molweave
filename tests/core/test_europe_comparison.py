"""Explicit DOI source choice, revocation and offline reuse. All metadata is synthetic."""

import json
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection
from threading import Event

import pytest

from molweave import bibliography, library
from molweave.consent import Previews
from molweave.literature import doi, online
from tests.core.test_byline_review import get_bytes
from tests.core.test_instances import request, server
from tests.core.test_library import DOI, PLAN, Books, lookup
from tests.core.test_report_check import inspect, original, unpack
from tests.literature.test_europe_doi import SOURCE, journal_record, page

DUAL = "/curation/compare"
BATCH = "/literature/doi"
PREVIEW = "/curation/preview"


@pytest.fixture
def local(service, monkeypatch):
    calls = []

    def crossref(identifier, _deadline):
        calls.append(("crossref", identifier))
        return {
            "status": "ok",
            "message": {
                "DOI": identifier,
                "type": "journal-article",
                "title": ["Sample Grid for a model oxide"],
                "container-title": ["Synthetic Surface Notes"],
                "author": [{"family": "Example", "given": "X"}],
                "published-print": {"date-parts": [[2008]]},
                "volume": "7",
                "article-number": "003712",
            },
        }

    def europe(identifier, _deadline):
        calls.append((SOURCE, identifier))
        return page(journal_record(identifier))

    monkeypatch.setattr(online, "HTTPSConnection", lambda *_a, **_k: pytest.fail("Unexpected network"))
    monkeypatch.setattr(doi, "_request_doi", crossref)
    monkeypatch.setattr(doi, "_request_europe_pmc_doi", europe)
    desk = Books(service)
    ref = next(r for r in lookup(desk, "crossref")["literature"] if r["doi"] == DOI)
    calls.clear()
    return desk, {"reference_id": ref["id"], "secondary_source": SOURCE}, calls


def consent(d, key, route=DUAL):
    return {**key, "preview_id": d.post(route + "/preview", key)["preview_id"], "consent": True}


def edit(key, result):
    return {
        "reference_id": key["reference_id"],
        "comparison_id": result["comparison_id"],
        "basis": "逐项核对原刊，仅采用第二来源题名",
        "fields": {**result["original"], "title": result["options"][1]["record"]["title"]},
    }


def test_one_changed_field_reopens_offline_and_never_changes_strict_references(local, tmp_path):
    d, key, calls = local
    project = d.project()
    manifest = tmp_path / d.id / "project.json"
    before = manifest.read_bytes()
    view = d.post(DUAL + "/preview", key)
    assert view["sources"] == ["crossref", SOURCE] and not view["openalex_sources"]
    assert [q["source"] for q in view["queries"]] == view["sources"]
    assert "当前本机用例" not in str(view) and "Sample Grid" not in str(view)
    src = view["queries"][1]
    assert (
        src["url"]
        == src["endpoint"]
        == (
            "https://www.ebi.ac.uk/europepmc/webservices/rest/search?"
            "query=DOI%3A%2210.5555%2Ffictional-2014%22&format=json&pageSize=4&resultType=core"
        )
    )
    post = {**key, "preview_id": view["preview_id"], "consent": True}
    d.post(DUAL, {**post, "consent": False}, 403)
    d.post(DUAL, {**post, "openalex_api_key": "NOT-FOR-THIS-SOURCE"}, 422)
    assert not calls
    c = d.post(DUAL, post)
    d.post(DUAL, post, 409)
    assert calls == [("crossref", DOI), (SOURCE, DOI)]
    assert c["source_status"] == {"crossref": "ok", SOURCE: "ok"}
    assert c["options"][1]["identity"] == "MED:82001"
    right = c["options"][1]["record"]
    assert len(right["authors"]) == 49 and right["date"] == "2008-04"
    assert right["pages"] == "003712" and not right["article_number"]
    assert {"title", "authors", "pages", "article_number", "date"} <= set(c["differences"])
    assert "pageInfo" in str(c["warnings"]) and "OMIT" not in str(c)
    dead = consent(d, key)
    draft = edit(key, c)
    d.post(PREVIEW, {**draft, "options": c["options"]}, 422)
    v = d.post(PREVIEW, draft)
    assert v["record"]["title"] == right["title"] and v["record"]["authors"] == c["original"]["authors"]
    assert manifest.read_bytes() == before
    payload = {**draft, "preview_id": v["preview_id"], "confirmed": True}
    saved = d.post("/curation/save", payload)
    d.post("/curation/save", payload, 409)
    (row,) = saved["curated"]
    assert row["article_number"] == "003712" and not row["pages"] and row["date"] == "2008"
    assert row["curation"]["original"] == c["original"]
    for k in ("options", "compared_at", "source_status"):
        assert row["curation"][k] == c[k]
    assert not any(row[k] for k in ("verified", "metadata_verified", "method_verified", "scie"))
    assert row["rankings"] == {"jcr": [], "cas": []} and not any(row["eligible"].values())
    assert (
        saved["literature"] == project["literature"]
        and saved["search_history"] == project["search_history"]
    )
    assert not saved["selected_bibliography_ids"] and not saved["selected_literature_ids"]
    d.post("/references", {"ids": [row["id"]]}, 404)
    d.post("/bibliography", {"ids": [row["id"]]})
    archive = original(d.client, d.path)
    assert inspect(d.client, archive)["counts"]["bibliography"] == 1
    docs = unpack(archive)
    assert json.loads(docs["bibliography/records.json"]) == [row]
    assert "Crossref / Europe PMC" in docs["report.html"].decode()
    for marker in (
        b"OMIT",
        b"NOT-FOR-THIS-SOURCE",
        c["comparison_id"].encode(),
        view["preview_id"].encode(),
    ):
        assert marker not in b"".join(docs.values()) + manifest.read_bytes()
    for ext in ("enw", "ris"):
        raw = docs["bibliography/bibliography." + ext].decode()
        assert "Europe PMC" in raw
        (item,) = bibliography.parse(raw)["records"]
        assert item["title"] == right["title"] and item["authors"] == row["authors"]
        assert not item.get("pages") and item["article_number"] == "003712"
    (csl,) = json.loads(docs["bibliography/bibliography.csl.json"])
    assert csl["title"] == right["title"] and csl["number"] == "003712" and "page" not in csl
    assert csl["issued"]["date-parts"] == [[2008]] and csl["DOI"] == DOI
    before = manifest.read_bytes()
    with server(tmp_path, tmp_path / "restart.log") as (_, port):
        assert request(port, d.path)["curated"] == [row]
        for ext in ("enw", "ris", "csl.json"):
            assert (
                get_bytes(port, d.path + "/bibliography." + ext)
                == docs["bibliography/bibliography." + ext]
            )
        assert before == manifest.read_bytes()
        token = request(port, "/api/bootstrap")["token"]
        # Revoking a pre-restart preview cannot contact either provider.
        conn = HTTPConnection("127.0.0.1", port, timeout=10)
        try:
            conn.request(
                "POST",
                d.path + DUAL + "/revoke",
                json.dumps({"plan_id": PLAN, "preview_id": dead["preview_id"]}),
                {"Content-Type": "application/json", "X-MolWeave-Token": token},
            )
            assert conn.getresponse().status == 409
        finally:
            conn.close()
        removed = request(
            port,
            d.path + "/curation/remove",
            {"plan_id": PLAN, "reference_id": row["id"], "confirmed": True},
            token,
        )
        assert not removed["curated"] and not removed["selected_bibliography_ids"]
        # A restarted service projects its own local date. Compare the entire persisted
        # set against the bytes from before withdrawal and check today's projection.
        assert removed["literature"] == request(port, d.path)["literature"]
        assert json.loads(manifest.read_bytes())["literature"] == json.loads(before)["literature"]
        assert removed["search_history"] == project["search_history"]
    assert calls == [("crossref", DOI), (SOURCE, DOI)]


def test_scope_and_revocation_do_not_cross_tabs_or_source_choices(local, service, monkeypatch):
    d, key, calls = local
    args = consent(d, key)
    d.post(DUAL + "/preview", {**key, "use_openalex_key": True}, 422)
    d.post(DUAL + "/preview", {**key, "secondary_source": "crossref"}, 422)
    d.post(DUAL, {k: v for k, v in args.items() if k != "secondary_source"}, 409)
    d.post(DUAL, args, 409)
    old = consent(d, {"reference_id": key["reference_id"]})
    d.post(DUAL, {**old, **key}, 409)
    fresh = consent(d, key)
    other = Books(service)
    revoke = {"preview_id": fresh["preview_id"]}
    other.post(DUAL + "/revoke", revoke, 409)
    d.post(BATCH + "/revoke", revoke, 409)
    d.post(DUAL + "/revoke", {**revoke, "plan_id": "binding-tz"}, 409)
    d.post(DUAL + "/revoke", {**revoke, "comparison_id": fresh["preview_id"]}, 422)
    with monkeypatch.context() as patch:
        patch.setattr(Previews, "TTL", -1)
        expired = consent(d, key)
    d.post(DUAL, expired, 409)
    assert not calls
    c = d.post(DUAL, fresh)
    draft = edit(key, c)
    v = d.post(PREVIEW, draft)
    result = {"comparison_id": c["comparison_id"]}
    other.post(DUAL + "/revoke", result, 409)
    assert d.post(DUAL + "/revoke", result) == {"revoked": True}
    d.post(PREVIEW, draft, 409)
    d.post("/curation/save", {**draft, "confirmed": True, "preview_id": v["preview_id"]}, 409)
    with monkeypatch.context() as patch:
        patch.setattr(library, "COMPARISON_TTL", -1)
        expired = d.post(DUAL, consent(d, key))
    d.post(PREVIEW, edit(key, expired), 409)
    assert not d.project()["curated"]


@pytest.mark.parametrize("delay", ["crossref", SOURCE])
def test_withdraw_while_provider_is_pending_drops_late_result(local, monkeypatch, delay):
    d, key, calls = local
    before = d.project()
    args = consent(d, key)
    entered, released = Event(), Event()
    target = "_request_doi" if delay == "crossref" else "_request_europe_pmc_doi"
    original = getattr(doi, target)

    def wait(*args):
        entered.set()
        assert released.wait(10)
        return original(*args)

    monkeypatch.setattr(doi, target, wait)
    with ThreadPoolExecutor(1) as pool:
        resp = pool.submit(d.post, DUAL, args, 409)
        try:
            assert entered.wait(10)
            assert d.post(DUAL + "/revoke", {"preview_id": args["preview_id"]}) == {"revoked": True}
        finally:
            released.set()
        resp.result()
    assert calls == [("crossref", DOI)] + ([] if delay == "crossref" else [(SOURCE, DOI)])
    assert d.project() == before
    assert d.post(DUAL, consent(d, key))["options"][1]["identity"] == "MED:82001"


def test_identical_timestamp_different_candidate_rejects_both_grants(local, tmp_path):
    d, key, calls = local
    c = d.post(DUAL, consent(d, key))
    queued = consent(d, key)
    path = tmp_path / d.id / "project.json"
    data = json.loads(path.read_bytes())
    ref = next(r for r in data["literature"] if r["id"] == key["reference_id"])
    ref["source_records"][0]["title"] = "Different metadata"
    path.write_text(json.dumps(data), encoding="utf-8")
    d.post(DUAL, queued, 409)
    d.post(PREVIEW, edit(key, c), 409)
    assert len(calls) == 2


def test_recover_single_source_or_fallback_to_manual_without_retry(local, monkeypatch):
    d, key, calls = local
    saved = d.project()
    monkeypatch.setattr(doi, "_request_europe_pmc_doi", lambda *_: page())
    result = d.post(DUAL, consent(d, key))
    assert result["source_status"] == {"crossref": "ok", SOURCE: "unavailable"}
    assert "0 条" in str(result["warnings"]) and result["options"][1]["record"] is None

    def timeout(*_):
        raise TimeoutError("OMIT")

    monkeypatch.setattr(doi, "_request_doi", timeout)
    result = d.post(DUAL, consent(d, key))
    assert set(result["source_status"].values()) == {"unavailable"}
    assert "超时" in str(result["warnings"]) and "OMIT" not in str(result)
    assert d.project() == saved and calls == [("crossref", DOI)]


def test_batch_revocation_and_offline_source_history(local, monkeypatch):
    d, key, calls = local
    args = {"source": SOURCE, "dois": [DOI, "10.5555/oxide-two"]}
    post = consent(d, args, BATCH)
    d.post(BATCH + "/revoke", {"preview_id": post["preview_id"]})
    d.post(BATCH, post, 409)
    post = consent(d, args, BATCH)
    d.post(BATCH, {**post, "openalex_api_key": "SECRET-OMIT"}, 422)
    assert not calls

    def batch(identifier, _deadline):
        calls.append(identifier)
        return page(journal_record(identifier, pageInfo="0007-0016")) if identifier == DOI else page()

    monkeypatch.setattr(doi, "_request_europe_pmc_doi", batch)
    p = d.post(BATCH, post)
    assert calls == args["dois"] and p["search_history"][-1]["sources"] == [SOURCE]
    d.post(BATCH, post, 409)
    stored = d.post("/curation/stored", {"reference_id": key["reference_id"]})
    match = next(o for o in stored["options"] if o["source"] == SOURCE)
    assert match["usable"] and match["fields"]["pages"] == "0007-0016"
    assert len(match["fields"]["authors"]) == 49
    assert "OMIT" not in str(p) and calls == args["dois"]


def test_partial_byline_before_and_after_correction_with_other_source_offline(local, monkeypatch):
    d, key, calls = local
    record = journal_record(DOI, pageInfo="0007-0016")
    record["authorList"]["author"].insert(1, {})

    def timeout(*_):
        calls.append("crossref")
        raise TimeoutError

    def europe(*_):
        calls.append(SOURCE)
        return page(record)

    monkeypatch.setattr(doi, "_request_doi", timeout)
    monkeypatch.setattr(doi, "_request_europe_pmc_doi", europe)
    result = d.post(DUAL, consent(d, key))
    assert calls == ["crossref", SOURCE]
    assert result["source_status"] == {"crossref": "unavailable", SOURCE: "partial"}
    assert result["options"][0]["record"] is None
    option = result["options"][1]
    assert "不完整" in option["warning"] and len(option["record"]["authors"]) == 49
    assert option["record"]["pages"] == "0007-0016"
    saved = d.save(edit(key, result))
    assert saved["curated"][0]["curation"]["options"] == result["options"]
    assert calls == ["crossref", SOURCE]
