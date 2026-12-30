"""Offline title triage. Synthetic, deliberately conflicting chemistry labels only."""

from __future__ import annotations

import json

import pytest

from molweave import reading, search_returns
from molweave.assistant import _transport
from molweave.literature import online
from molweave.storage import Store, encode
from tests.core.test_discovery import Desk
from tests.core.test_instances import request, server
from tests.core.test_reading import ORDER, PREVIEW, SCREEN, TEST_VALUE, reply
from tests.core.test_reference_trace import disk
from tests.core.test_search_returns import DATE, JOURNAL, article, europe, search
from tests.core.test_site_energy import _post

LOCAL = "local-only-cue-104"
FIRST = ["氨", "ammonia", "NH3"]
ALSO = ["伞式", "隧穿", "umbrella", "tunneling"]
SIDE = ["emissions", "排放", LOCAL]
LABELS = (
    "氨分子的伞式运动对照",
    "Ammonia tunneling under a weak field",
    "NH₃ emissions and an umbrella model",
    "Ammonia emissions on a test grid",
    "Ammonia fuel model",
)
DOIS = [f"10.5555/focus-{i}" for i in range(len(LABELS))]
FOCUS = reading.FOCUS


def _article(i, title=None):
    return dict(article(DOIS[i], title or LABELS[i]), ISSN=[])


@pytest.fixture
def papers(service, monkeypatch):
    def offline(*args, **options):
        pytest.fail("The local review cannot contact a provider or AI service")

    monkeypatch.setattr(online, "_wait_until", lambda *_: None)
    monkeypatch.setattr(online, "HTTPSConnection", offline)
    monkeypatch.setattr(online, "_request", lambda _: [_article(i) for i in range(len(LABELS))])
    monkeypatch.setattr(_transport, "send", offline)
    return Desk(service)


def _form(p, index=None, **changes):
    return {
        "plan_id": p["selected_plan_id"],
        "updated_at": p["updated_at"],
        "terms": FIRST,
        "also": ALSO,
        "separate": SIDE,
        "return_id": None if index is None else p["search_history"][index]["return_id"],
        **changes,
    }


def _ids(p):
    by_doi = {r["doi"]: r["id"] for r in p["literature"] if r.get("doi") in DOIS}
    return [by_doi[t] for t in DOIS if t in by_doi]


def test_reading_order_gets_only_explicit_public_titles_and_no_local_filters(
    papers, monkeypatch, tmp_path
):
    d = papers
    p = search(d)
    ids = _ids(p)
    chosen = [ids[-1]]
    p = d.send("/bibliography", dict(d.plan, ids=chosen))
    before = disk(tmp_path)
    old = d.send(SCREEN, dict(d.plan, terms=FIRST))
    v = d.send(FOCUS, _form(p, 0))
    assert v["rows"] == old["rows"] and v["terms"] == old["terms"]
    assert v["snapshot_id"] != old["snapshot_id"]
    positions = v["focus"]["rows"]
    assert [r["title"] for r in positions] == list(LABELS)
    assert [r["status"] for r in positions] == ["matched", "matched", "conflict", "separate", "missed"]
    assert [r["bibliography_id"] for r in positions] == ids
    assert all(r["occurrence"]["abstract_hits"] is None for r in positions)
    target = {**d.plan, "snapshot_id": v["snapshot_id"], "reference_ids": ids[:2]}
    view = d.send(PREVIEW, target)
    assert [r["title"] for r in view["items"]] == list(LABELS[:2])
    assert LOCAL not in str(view) and "separate" not in str(view["messages"])
    order = dict(target, preview_id=view["preview_id"], consent=True, api_key=TEST_VALUE)
    d.send(ORDER, dict(order, also=ALSO), 422)
    # A new local screen invalidates the previous independent AI preview.
    full = d.send(FOCUS, _form(p, terms=FIRST + ["NH₃"], also=ALSO + ["UMBRELLA"], separate=[]))
    assert full["terms"] == FIRST and full["focus"]["also"] == ALSO
    assert all(r["occurrence"] is None for r in full["focus"]["rows"])
    assert [r["bibliography_id"] for r in full["focus"]["rows"]] == [
        r["reference_id"] for r in old["rows"]
    ]
    d.send(ORDER, order, 409)
    target["snapshot_id"] = full["snapshot_id"]
    proof = d.send(PREVIEW, target)
    calls = []

    def send(_target, body, _key, timeout):
        assert timeout == 45 and _key == TEST_VALUE
        calls.append(json.loads(body))
        return reply(["L2", "L1"])

    monkeypatch.setattr(_transport, "send", send)
    order.update(target, preview_id=proof["preview_id"])
    assert d.send(ORDER, order) == {"order": ["L2", "L1"]}
    d.send(ORDER, order, 409)
    (outgoing,) = calls
    assert LOCAL not in str(outgoing) and full["snapshot_id"] not in str(outgoing)
    assert outgoing["messages"] == proof["messages"]
    assert json.loads(outgoing["messages"][1]["content"])["titles"] == [
        {"label": "L1", "title": LABELS[0]},
        {"label": "L2", "title": LABELS[1]},
    ]
    assert disk(tmp_path) == before and json.loads(d.read()) == p
    # Only an ordinary library operation changes the saved selection.
    saved = d.send("/bibliography", dict(d.plan, ids=chosen + ids[:2]))
    assert set(saved["selected_bibliography_ids"]) == set(chosen + ids[:2])
    assert not saved["selected_literature_ids"] and saved["literature"] == p["literature"]
    for r in d.archive().values():
        assert all(
            k.encode() not in r for k in (LOCAL, TEST_VALUE, proof["preview_id"], full["snapshot_id"])
        )
    for ext in ("enw", "ris", "csl.json"):
        data = d.read("/bibliography." + ext)
        assert DOIS[0].encode() in data and DOIS[-1].encode() in data and DOIS[2].encode() not in data


def test_saved_provider_positions_not_a_join_on_title_doi_or_abstract(papers, monkeypatch, tmp_path):
    d = papers
    same = _article(1, LABELS[0])
    monkeypatch.setattr(
        online, "_request", lambda _: [_article(0), dict(same, type="erratum"), same, _article(0)]
    )
    other = europe(DOIS[0], "Ammonia emissions from an optical model")
    other["abstractText"] = "Ammonia tunneling umbrella"
    no_doi = europe("", "氨排放模型")
    monkeypatch.setattr(online, "_request_europe_pmc", lambda _: [other, no_doi, no_doi])
    p = search(d, sources=["crossref", "europe_pmc"], terms=["ammonia", "tunneling"])
    before = disk(tmp_path)
    v = d.send(FOCUS, _form(p, 0))["focus"]
    assert v["return_id"] == p["search_history"][0]["return_id"]
    rows = v["rows"]
    positions = [r["occurrence"] for r in rows]
    assert len(rows) == p["search_history"][0]["return_occurrences"] == 6
    assert [e["source"] for e in positions] == ["crossref"] * 3 + ["europe_pmc"] * 3
    assert [e["position"] for e in positions] == [1, 3, 4, 1, 2, 3]
    assert [e["doi"] for e in positions] == [DOIS[0], DOIS[1], DOIS[0], DOIS[0], "", ""]
    assert (
        rows[0]["title"] == rows[1]["title"]
        and rows[0]["bibliography_id"] != rows[1]["bibliography_id"]
    )
    assert (
        rows[0]["title"] != rows[3]["title"]
        and rows[0]["bibliography_id"] == rows[3]["bibliography_id"]
    )
    assert rows[0]["status"] == "matched" and rows[3]["status"] == "separate"
    assert "tunneling" in positions[3]["abstract_hits"] and not rows[3]["also"]["hits"]
    assert not any(k in str(v) for k in ("abstractText", "source_sha256", "合成署名甲"))
    assert disk(tmp_path) == before


def test_empty_timeout_missing_and_correction_links(papers, monkeypatch):
    d = papers

    def timeout(_):
        raise TimeoutError(LOCAL)

    monkeypatch.setattr(online, "_request", timeout)
    monkeypatch.setattr(online, "_request_europe_pmc", lambda _: [])
    p = search(d, sources=["crossref", "europe_pmc"])
    empty = d.send(FOCUS, _form(p, 0))
    assert not empty["focus"]["rows"] and "超时" in str(empty["warnings"])
    assert [e["status"] for e in p["search_history"][0]["providers"]] == ["timeout", "empty"]
    raw = _article(0)
    raw["author"].append({"name": "合成单位"})
    monkeypatch.setattr(online, "_request", lambda _: [raw])
    p = search(d)
    d.send(FOCUS, _form(p, return_id="0" * 32), 409)
    v = d.send(FOCUS, _form(p, 1))
    (row,) = v["focus"]["rows"]
    assert row["occurrence"]["metadata_incomplete"]
    old_id = row["bibliography_id"]
    d.send("/bibliography", dict(d.plan, ids=[old_id]), 409)
    form = {
        **d.plan,
        "reference_id": old_id,
        "basis": "本机合成样例核对",
        "fields": {
            "title": "校补后的教学题名",
            "authors": ["合成署名甲"],
            "journal": JOURNAL,
            "date": DATE,
            "doi": DOIS[0],
        },
    }
    ticket = d.send("/curation/preview", form)
    fixed = d.send("/curation/save", dict(form, confirmed=True, preview_id=ticket["preview_id"]))
    (old,) = d.send(FOCUS, _form(fixed, 1))["focus"]["rows"]
    assert old["occurrence"]["curated"] and old["bibliography_id"] == fixed["curated"][0]["id"]
    assert old["title"] == LABELS[0] and old["status"] == "matched"
    current = d.send(FOCUS, _form(fixed))["focus"]["rows"]
    assert (
        next(x for x in current if x["bibliography_id"] == old["bibliography_id"])["status"] == "missed"
    )
    assert not any(x["bibliography_id"] == old_id for x in current)
    assert not d.send(FOCUS, _form(fixed, 0))["focus"]["rows"]


def test_single_round_rechecked_before_public_order_and_stale_evidence_refused(
    papers, monkeypatch, tmp_path
):
    d = papers
    monkeypatch.setattr(online, "_request", lambda _: [_article(0), _article(1)])
    search(d)
    monkeypatch.setattr(online, "_request", lambda _: [_article(2)])
    p = search(d, page=2)
    query = _form(p, 0)
    v = d.send(FOCUS, query)
    ids = _ids(p)
    payload = {**d.plan, "snapshot_id": v["snapshot_id"], "reference_ids": ids[:2]}
    d.send(PREVIEW, dict(payload, reference_ids=[ids[0], ids[2]]), 422)
    proof = d.send(PREVIEW, payload)
    order = dict(payload, consent=True, preview_id=proof["preview_id"], api_key=TEST_VALUE)
    path = tmp_path / p["id"] / "project.json"
    raw = path.read_bytes()
    altered = json.loads(raw)
    key = query["return_id"]
    saved = altered["search_returns"][key]
    saved["items"][0]["title"] = "错位的题名"
    path.write_bytes(encode(altered))
    d.send(FOCUS, query, 409)
    d.send(PREVIEW, payload, 409)
    path.write_bytes(raw)
    proof = d.send(PREVIEW, payload)
    order["preview_id"] = proof["preview_id"]
    # Even another internally consistent receipt cannot replace the original
    # behind a still visible selection, including on a same-revision edit.
    saved["sha256"] = search_returns._digest(altered, 0, altered["search_history"][0], saved["items"])
    path.write_bytes(encode(altered))
    d.send(ORDER, order, 409)
    changed = d.send(FOCUS, query)
    d.send(PREVIEW, dict(payload, snapshot_id=changed["snapshot_id"]), 422)
    path.write_bytes(raw)
    d.send(ORDER, order, 409)
    full = d.send(FOCUS, _form(p))
    assert d.send(PREVIEW, dict(payload, snapshot_id=full["snapshot_id"], reference_ids=ids[1:]))[
        "items"
    ]
    assert path.read_bytes() == raw


def test_missing_later_identity_is_not_assigned_by_title(papers, monkeypatch, tmp_path):
    d = papers
    monkeypatch.setattr(
        online, "_request_europe_pmc", lambda _: [europe("", LABELS[0]), europe("", LABELS[0])]
    )
    search(d, sources=["europe_pmc"])
    p = search(d)
    rows = d.send(FOCUS, _form(p, 0))["focus"]["rows"]
    assert [r["title"] for r in rows] == [LABELS[0], LABELS[0]]
    assert all(r["bibliography_id"] is None and not r["occurrence"]["doi"] for r in rows)
    assert [r["occurrence"]["position"] for r in rows] == [1, 2]
    old = Store(tmp_path).load(p["id"])
    old.pop("search_returns")
    for e in old["search_history"]:
        for key in ("return_id", "return_occurrences", "return_count"):
            e.pop(key)
    old["version"] = "0.45.0"
    file = tmp_path / p["id"] / "project.json"
    raw = encode(old)
    file.write_bytes(raw)
    d.send(FOCUS, _form(p, 1), 409)
    assert d.send(FOCUS, _form(p))["focus"]["rows"]
    assert file.read_bytes() == raw


def test_strict_local_payload_and_recovery(papers, tmp_path):
    d = papers
    p = search(d)
    q = _form(p, 0)
    before = disk(tmp_path)
    for field in q:
        d.send(FOCUS, {k: v for k, v in q.items() if k != field}, 422)
    for field in ("terms", "also", "separate"):
        for arg in (
            [True],
            None,
            "NH3",
            [""],
            ["a"] * 9,
            [" "],
            ["a" * 65],
            ["x\u202e"],
            ["a\nb"],
            ["+++"],
        ):
            response = d.send(FOCUS, {**q, field: arg}, 422)
            assert LOCAL not in str(response)
    for extra in (
        {"return_id": ""},
        {"return_id": 0},
        {"api_key": TEST_VALUE},
        {"snapshot_id": LOCAL},
        {"consent": True},
        {"sources": ["crossref"]},
    ):
        assert TEST_VALUE not in str(d.send(FOCUS, {**q, **extra}, 422))
    for change in ({"updated_at": "stale"}, {"plan_id": "other"}, {"return_id": "f" * 32}):
        d.send(FOCUS, {**q, **change}, 409)
    for h, code in (
        ({"X-MolWeave-Token": "incorrect"}, 403),
        ({"Origin": "null"}, 403),
        ({"Authorization": "Bearer " + TEST_VALUE}, 422),
        ({"X-MolWeave-Extra": "y"}, 422),
        ({"Content-Disposition": "attachment"}, 422),
    ):
        response = d.client.post(d.base + FOCUS, json=q, headers=h)
        assert response.status_code == code and TEST_VALUE not in response.text
    raw = json.dumps(q).replace('"also":', '"also": [], "also":', 1).encode()
    for body, status in ((raw, 422), (b'{"also":NaN}', 422), (b" " * (reading.MAX_BYTES + 1), 413)):
        r = d.client.post(d.base + FOCUS, content=body, headers={"Content-Type": "application/json"})
        assert r.status_code == status and LOCAL not in r.text
    v = d.send(FOCUS, dict(q, also=[FIRST[0]], separate=["Co"]))
    assert "CO 与 Co" in str(v["warnings"]) and "相同写法" in str(v["warnings"])
    v = d.send(FOCUS, dict(q, terms=[], also=[], separate=[]))
    assert v["terms"] == v["suggestions"] and v["terms"]
    assert disk(tmp_path) == before


def test_real_http_restart_old_snapshot_and_new_explicit_selection(papers, tmp_path):
    d = papers
    p = search(d)
    home = tmp_path / p["id"]
    manifest = home / "project.json"
    old = json.loads(manifest.read_bytes())
    old["version"] = "0.103.0"
    manifest.write_bytes(encode(old))
    before = disk(home)
    form = _form(p, 0)
    with server(tmp_path, tmp_path / "first.log") as (_, port):
        t = request(port, "/api/bootstrap")["token"]
        assert request(port, d.base)["version"] == "0.103.0"
        first = request(port, d.base + FOCUS, form, t)
        picks = {**d.plan, "reference_ids": _ids(p)[:2], "snapshot_id": first["snapshot_id"]}
        proof = request(port, d.base + PREVIEW, picks, t)
        assert LOCAL not in str(proof)
        assert disk(home) == before
    with server(tmp_path, tmp_path / "second.log") as (_, port):
        token = request(port, "/api/bootstrap")["token"]
        _post(port, t, d.base + FOCUS, form, 403)
        _post(port, token, d.base + PREVIEW, picks, 409)
        second = request(port, d.base + FOCUS, form, token)
        assert second["snapshot_id"] != first["snapshot_id"] and second["focus"] == first["focus"]
        assert disk(home) == before
        selected = request(port, d.base + "/bibliography", {**d.plan, "ids": _ids(p)[:1]}, token)
        assert selected["selected_bibliography_ids"] == _ids(p)[:1]
        _post(port, token, d.base + FOCUS, form, 409)
        assert (
            request(port, d.base + FOCUS, _form(selected, 0), token)["focus"]["rows"]
            == first["focus"]["rows"]
        )
    for f in [manifest, tmp_path / "first.log", tmp_path / "second.log"]:
        assert all(
            w.encode() not in f.read_bytes()
            for w in (LOCAL, picks["snapshot_id"], proof["preview_id"], token)
        )


def test_resealed_invalid_position_fields_fail_closed_and_the_library_remains_available(
    papers, tmp_path
):
    p = search(papers)
    path = tmp_path / p["id"] / "project.json"
    raw = path.read_bytes()
    query = _form(p, 0)
    for key, unexpected in (
        ("metadata_incomplete", 1),
        ("metadata_conflict", "false"),
        ("position", True),
        ("date", "2026-02-30"),
        ("title", {}),
        ("journal", "api_key=" + LOCAL),
    ):
        altered = json.loads(raw)
        saved = altered["search_returns"][query["return_id"]]
        saved["items"][0][key] = unexpected
        saved["sha256"] = search_returns._digest(
            altered, 0, altered["search_history"][0], saved["items"]
        )
        path.write_bytes(encode(altered))
        assert LOCAL not in str(papers.send(FOCUS, query, 409))
        assert papers.send(FOCUS, _form(p))["focus"]["rows"]
    path.write_bytes(raw)
    assert papers.send(FOCUS, query)["focus"]["rows"]


def test_receipt_changed_while_waiting_for_order_drops_the_reply(papers, monkeypatch, tmp_path):
    """The local page is checked again even if the library and revision still look identical."""
    p = search(papers)
    query = _form(p, 0)
    screen = papers.send(FOCUS, query)
    picks = {**papers.plan, "snapshot_id": screen["snapshot_id"], "reference_ids": _ids(p)[:2]}
    proof = papers.send(PREVIEW, picks)
    order = dict(picks, consent=True, api_key=TEST_VALUE, preview_id=proof["preview_id"])
    path = tmp_path / p["id"] / "project.json"
    raw = path.read_bytes()
    calls = []

    def swapped(target, payload, key, timeout):
        calls.append(json.loads(payload))
        altered = json.loads(raw)
        receipt = altered["search_returns"][query["return_id"]]
        receipt["items"].reverse()
        receipt["sha256"] = search_returns._digest(
            altered, 0, altered["search_history"][0], receipt["items"]
        )
        path.write_bytes(encode(altered))
        return reply(["L2", "L1"])

    monkeypatch.setattr(_transport, "send", swapped)
    refused = papers.send(ORDER, order, 409)
    assert "order" not in refused and LOCAL not in str(refused)
    path.write_bytes(raw)
    papers.send(ORDER, order, 409)
    assert len(calls) == 1 and LOCAL not in str(calls)
    assert papers.send(FOCUS, query)["focus"] == screen["focus"]
