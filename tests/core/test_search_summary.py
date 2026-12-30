"""Offline end-to-end review of synthetic retained search pages, without upstream traffic."""

import csv
import io
import json
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from threading import Event
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient

from molweave import cnjournals, search_returns, search_summary, search_summary_export
from molweave.consent import Previews
from molweave.literature import online
from molweave.server import create_app
from molweave.storage import Store, encode
from tests.core import test_article_recovery, test_search_returns
from tests.core.test_discovery import Desk
from tests.core.test_search_returns import (
    DOI,
    JOURNAL,
    SAMPLE,
    SECRET,
    TOPIC,
    article,
    compare,
    domestic,
    europe,
    request,
    search,
)

# Reuse both offline fixtures, including their explicit network guard.
wire = test_article_recovery.wire
desk = test_search_returns.desk

PREVIEW, DOWNLOAD, REVOKE = search_summary.ACTIONS


def confirm(view):
    return {
        **{
            key: view[key]
            for key in ("return_ids", "plan_id", "updated_at", "preview_id", "summary_sha256")
        },
        "confirm_public": True,
    }


def package(d, view):
    response = d.client.post(d.base + DOWNLOAD, json=confirm(view))
    assert response.status_code == 200, response.content[:200]
    assert response.headers["content-disposition"].endswith('"MolWeave-Search-Summary.zip"')
    with ZipFile(io.BytesIO(response.content)) as z:
        files = {name: z.read(name) for name in z.namelist()}
    assert set(json.loads(files["manifest.json"])["files"]) == files.keys()
    assert {
        "LICENSE",
        "NOTICE",
        "README.txt",
        "rounds.csv",
        "sources.csv",
        "occurrences.csv",
    } <= files.keys()
    sums = files.pop("SHA256SUMS").decode().splitlines()
    assert sums == [sha256(files[k]).hexdigest() + "  " + k for k in sorted(files)]
    assert sha256(files["summary.json"]).hexdigest() == view["summary_sha256"]
    return files


def table(files, name):
    data = files[name + ".csv"]
    assert data.startswith(b"\xef\xbb\xbf")
    return list(csv.DictReader(io.StringIO(data.decode("utf-8-sig"))))


def test_same_instant_three_selected_rounds_two_routes_same_upstream(desk, monkeypatch, tmp_path):
    d = desk
    monkeypatch.setattr("molweave.records.timestamp", lambda: "2026-12-21T04:01:02.000+00:00")
    monkeypatch.setattr(online, "_request", lambda _: [article(), article(), article(DOI + "-a")])
    monkeypatch.setattr(online, "_request_europe_pmc", lambda _: [europe(""), europe(DOI.upper())])
    search(d, sources=["crossref", "europe_pmc"])
    monkeypatch.setattr(online, "_request", lambda _: [article(DOI + "-excluded", "not in selection")])
    search(d, terms=["excluded"])
    monkeypatch.setattr(
        online, "_request", lambda _: [article("https://doi.org/" + DOI.upper()), article(DOI + "-b")]
    )
    monkeypatch.setattr(
        cnjournals,
        "search_crossref",
        lambda *a, **kw: [
            dict(domestic(DOI, "水二聚体的教学样例", 2026), position=3),
            dict(domestic(DOI + "-b", SAMPLE), position=4),
        ],
    )
    search(
        d,
        terms=["物理学报", "水模型"],
        sources=["crossref", "cn_crossref"],
        page=2,
        include_partial_dates=True,
    )
    monkeypatch.setattr(online, "_request", lambda _: [article(), article(DOI + "-b")])
    p = search(d, sources=["europe_pmc", "crossref"], terms=TOPIC[::-1])
    path = tmp_path / p["id"] / "project.json"
    before = path.read_bytes()
    v = d.send(PREVIEW, request(p, 3, 2, 0))
    assert v["return_ids"] == request(p, 0, 2, 3)["return_ids"]
    assert v["counts"] == {
        "round_count": 3,
        "occurrences": 13,
        "doi_count": 3,
        "unique_dois": 1,
        "shared_dois": 2,
        "all_dois": 1,
        "uncertain": 2,
        "title_conflicts": 1,
    }
    assert [
        (r["history_number"], r["doi_count"], r["new_dois"], r["cumulative_dois"], r["unique_dois"])
        for r in v["rounds"]
    ] == [(1, 2, 2, 2, 1), (3, 2, 1, 3, 0), (4, 2, 0, 3, 0)]
    assert v["rounds"][1]["providers"][1]["topics"] == ["水模型"]
    assert v["rounds"][2]["terms"] == TOPIC[::-1]
    assert len(v["sources"]) == 3 and len(v["upstreams"]) == 2
    cross = v["upstreams"][0]
    assert cross["round_count"] == 3 and cross["occurrences"] == 9 and cross["doi_count"] == 3
    assert cross["sources"] == ["crossref", "cn_crossref"] and sum(cross["statuses"].values()) == 4
    common = v["rows"][0]
    assert common["doi"] == DOI and common["title_conflict"]
    assert common["history_numbers"] == [1, 3, 4] and common["round_count"] == 3
    assert [x["position"] for x in common["occurrences"]] == [1, 2, 2, 1, 3, 2, 1]
    cn = common["occurrences"][4]
    assert cn["title"] == "水二聚体的教学样例" and cn["partial_date"] and cn["year"] == 2026
    assert len([r for r in v["rows"] if r["identity"] == "uncertain" and r["round_count"] == 1]) == 2
    assert common["reference_id"] == compare(d, p, 0, 3)["rows"][0]["reference_id"]
    files = package(d, v)
    public = json.loads(files["summary.json"])
    assert public["counts"] == v["counts"] and public["rows"][0]["occurrences"] == common["occurrences"]
    assert len(table(files, "sources")) == 6 and len(table(files, "occurrences")) == 13
    assert [r["首次DOI"] for r in table(files, "rounds")] == ["2", "1", "0"]
    for private in (
        SECRET,
        "excluded",
        p["name"],
        p["id"],
        p["selected_plan_id"],
        str(tmp_path),
        v["preview_id"],
        *v["return_ids"],
        "reference_id",
        "bibliography_id",
        "source_sha256",
        "provider_message",
        "合成署名",
    ):
        assert private.encode() not in b"".join(files.values())
    d.send(DOWNLOAD, confirm(v), 409)
    assert path.read_bytes() == before
    new = next(r for r in v["rows"] if r["doi"] == DOI + "-a")
    assert new["exportable"] and not p["selected_bibliography_ids"]
    d.send("/bibliography", dict(d.plan, ids=[new["bibliography_id"]], updated_at=p["updated_at"]))
    assert (DOI + "-a").encode() in d.read("/bibliography.enw")
    assert "references/references.enw" not in d.archive()


def test_empty_timeout_and_absent_are_not_the_same(desk, monkeypatch):
    def timeout(_):
        raise TimeoutError(SECRET)

    monkeypatch.setattr(online, "_request", timeout)
    monkeypatch.setattr(online, "_request_europe_pmc", lambda _: [])
    search(desk, sources=["crossref", "europe_pmc"])
    p = search(desk, sources=["europe_pmc"], wait_seconds=30)
    v = desk.send(PREVIEW, request(p, 0, 1))
    assert v["rows"] == [] and v["counts"]["occurrences"] == v["counts"]["all_dois"] == 0
    assert v["sources"][0]["statuses"] == {"timeout": 1}
    assert v["sources"][1]["statuses"] == {"empty": 2}
    assert v["rounds"][1]["wait_seconds"] == 30 and "超时" in str(v["warnings"])
    files = package(desk, v)
    assert not table(files, "occurrences")
    assert [p["状态"] for p in table(files, "sources")] == ["超时", "本页无保留项", "本页无保留项"]


def test_seven_entries_one_database_per_upstream_and_no_retrieval(service, wire):
    d = Desk(service)
    search(d, sources=list(online.UPSTREAMS), terms=["water dimer"])
    wire.code = 429
    search(d, sources=["crossref", "cn_crossref"], terms=["water dimer"])
    wire.code = 401
    p = search(d, sources=["openalex"], openalex_journals_only=True, journal_issn="0253-2786")
    used = len(wire.calls)
    v = d.send(PREVIEW, request(p, 0, 1, 2))
    assert len(v["sources"]) == 7 and len(v["upstreams"]) == 4
    assert [x["status"] for x in v["rounds"][1]["providers"]] == ["rate_limited", "skipped"]
    last = v["rounds"][2]
    assert last["providers"][0]["status"] == "auth_error" and last["openalex_journals_only"]
    assert last["journal_issn"] == "0253-2786"
    assert len(table(package(d, v), "sources")) == 10 and len(wire.calls) == used


def test_public_snapshot_not_curation_or_import(desk, monkeypatch):
    d = desk
    imported = (
        f"TY  - JOUR\nAU  - 原署名\nTI  - 导入的题名\nJO  - {JOURNAL}\nPY  - 2025\nDO  - {DOI}\nER  -\n"
    )
    d.send("/literature/import", dict(d.plan, text=imported, source="cnki"))
    incomplete = article(DOI + "-short", "水模型的 PBE0 分析")
    incomplete["author"].append({"name": "省略的合成署名"})
    monkeypatch.setattr(online, "_request", lambda _: [incomplete, article()])
    search(d)
    p = search(d)
    v = d.send(PREVIEW, request(p, 1, 2))
    short = v["rows"][0]
    assert not short["exportable"] and v["rows"][1]["occurrences"][0]["title"] == SAMPLE
    payload = dict(
        d.plan,
        reference_id=short["reference_id"],
        fields={
            "title": "人工修订后的题目",
            "journal": JOURNAL,
            "date": "2025-05-12",
            "doi": incomplete["DOI"],
            "authors": ["核对后署名"],
        },
        basis="仅为测试的核对说明",
    )
    ticket = d.send("/curation/preview", payload)
    updated = d.send("/curation/save", dict(payload, confirmed=True, preview_id=ticket["preview_id"]))
    d.send(DOWNLOAD, confirm(v), 409)
    current = d.send(PREVIEW, request(updated, 1, 2))
    link = current["rows"][0]
    assert (
        link["curated"]
        and link["exportable"]
        and link["bibliography_id"] == updated["curated"][0]["id"]
    )
    assert link["occurrences"] == short["occurrences"] and link["history_numbers"] == [2, 3]
    assert current["summary_sha256"] == v["summary_sha256"]
    everything = b"".join(package(d, current).values()).decode()
    for text in ("导入的题名", "人工修订后的题目", "核对后署名", payload["basis"]):
        assert text not in everything


def test_csv_untrusted_text_is_data_and_json_exact(desk, monkeypatch):
    titles = ["=1+2", "＋123", "@SUM(1,2)", '-4, "quoted"', "+12", "MoS₂, 中文研究"]
    monkeypatch.setattr(
        online, "_request", lambda _: [article(f"{DOI}-{i}", t) for i, t in enumerate(titles)]
    )
    search(desk)
    p = search(desk)
    data = package(desk, desk.send(PREVIEW, request(p, 0, 1)))
    assert [r["occurrences"][0]["title"] for r in json.loads(data["summary.json"])["rows"]] == titles
    assert [r["原题名"] for r in table(data, "occurrences")][::2] == ["'" + t for t in titles[:-1]] + [
        titles[-1]
    ]


@pytest.fixture
def pair(desk, monkeypatch):
    monkeypatch.setattr(online, "_request", lambda _: [article()])
    search(desk)
    p = search(desk, page=2)
    return desk, p, request(p, 0, 1)


def test_contract_limits_and_forbidden_headers(pair):
    d, p, q = pair
    url = d.base + PREVIEW
    for body in [
        dict(q, return_ids=[]),
        request(p, 0),
        request(p, 0, 0),
        dict(q, return_ids=[1, True]),
        dict(q, return_ids=[f"{i:032x}" for i in range(13)]),
        dict(q, raw=SECRET),
    ]:
        assert SECRET not in str(d.send(PREVIEW, body, 422))
    for header, status in [("X-MolWeave-Token", 403), ("X-Api-Key", 422), ("Authorization", 422)]:
        resp = d.client.post(url, json=q, headers={header: SECRET})
        assert resp.status_code == status and SECRET not in resp.text
    assert d.client.post(url + "?secret=invalid", json=q).status_code == 422
    for raw, status in [('{"updated_at":"a",' + json.dumps(q)[1:], 422), (" " * 4097, 413)]:
        assert (
            d.client.post(url, content=raw, headers={"Content-Type": "application/json"}).status_code
            == status
        )
    v = d.send(PREVIEW, q)
    for invalid in [1, None, "true"]:
        d.send(DOWNLOAD, dict(confirm(v), confirm_public=invalid), 422)
    d.send(DOWNLOAD, dict(confirm(v), confirm_public=False), 422)
    d.send(DOWNLOAD, confirm(v), 409)


def test_twelve_round_limit_and_tamper_even_with_new_receipt(pair, tmp_path):
    d, p, q = pair
    for i in range(10):
        p = search(d, terms=["water", str(i + 1)])
    selection = request(p, *range(12))
    full = d.send(PREVIEW, selection)
    assert full["counts"]["round_count"] == 12 and full["counts"]["all_dois"] == 1
    assert len(table(package(d, full), "rounds")) == 12
    path = tmp_path / p["id"] / "project.json"
    raw = path.read_bytes()
    key = q["return_ids"][0]
    for name, value in [
        ("title", "<script>alert(1)</script>"),
        ("title", "&lt;img src=x&gt;"),
        ("journal", "/Users/private/no"),
        ("date", "2025-02-31"),
        ("position", True),
        ("metadata_conflict", 1),
    ]:
        project = json.loads(raw)
        receipt = project["search_returns"][key]
        receipt["items"][0][name] = value
        receipt["sha256"] = search_returns._digest(
            project, 0, project["search_history"][0], receipt["items"]
        )
        path.write_bytes(encode(project))
        msg = d.send(PREVIEW, selection, 409)
        assert str(value) not in str(msg) or type(value) is not str
    project = json.loads(raw)
    receipt = project["search_returns"][key]
    hit = project["search_history"][0]
    hit["queries"][0]["url"] = "https://example.invalid/" + SECRET
    receipt["sha256"] = search_returns._digest(project, 0, hit, receipt["items"])
    path.write_bytes(encode(project))
    assert SECRET not in str(d.send(PREVIEW, selection, 409))
    path.write_bytes(raw)


def test_scope_restart_old_archive_and_expiry(pair, tmp_path, service, monkeypatch):
    d, p, q = pair
    path = tmp_path / p["id"] / "project.json"
    raw = path.read_bytes()
    old = json.loads(raw)
    old["version"] = "0.51.0"
    path.write_bytes(encode(old))
    v = d.send(PREVIEW, q)
    with TestClient(
        create_app(tmp_path), base_url="http://127.0.0.1:8766", client=("127.0.0.1", 4071)
    ) as c:
        c.headers["X-MolWeave-Token"] = c.get("/api/bootstrap").json()["token"]
        assert c.post(d.base + DOWNLOAD, json=confirm(v)).status_code == 409
        assert c.post(d.base + PREVIEW, json=q).json()["summary_sha256"] == v["summary_sha256"]
    other = Desk(service)
    search(other)
    new = search(other, page=2)
    other.send(DOWNLOAD, {**confirm(v), **request(new, 0, 1)}, 409)
    other.send(REVOKE, {"preview_id": v["preview_id"]}, 409)
    path.write_bytes(raw)
    d.send(DOWNLOAD, confirm(v), 409)
    modified = json.loads(raw)
    saved = modified["search_returns"][q["return_ids"][0]]
    saved["items"][0]["title"] = "a different title"
    path.write_bytes(encode(modified))
    d.send(PREVIEW, q, 409)
    path.write_bytes(raw)
    old = d.send(PREVIEW, q)
    v = d.send(PREVIEW, q)
    d.send(DOWNLOAD, confirm(old), 409)
    assert d.send(REVOKE, {"preview_id": v["preview_id"]}) == {"revoked": True}
    d.send(DOWNLOAD, confirm(v), 409)
    monkeypatch.setattr(Previews, "TTL", 0)
    expired = d.send(PREVIEW, q)
    d.send(DOWNLOAD, confirm(expired), 409)


def test_wrong_selection_stale_conditions_and_legacy_history(pair, tmp_path):
    d, p, q = pair
    p = search(d, terms=["BSSE"])
    d.send(PREVIEW, q, 409)
    q = request(p, 0, 1)
    for bad in (
        request(p, 0, 2),
        request(p, 1, 0),
        {"summary_sha256": "a" * 64},
        {"plan_id": "hf-sto3g"},
    ):
        v = d.send(PREVIEW, q)
        d.send(DOWNLOAD, {**confirm(v), **bad}, 409)
        d.send(DOWNLOAD, confirm(v), 409)
    store = Store(tmp_path)
    old = store.load(p["id"])
    old["search_returns"].pop(q["return_ids"][0])
    for k in ("return_id", "return_count", "return_occurrences"):
        old["search_history"][0].pop(k)
    store.save(old)
    d.send(PREVIEW, dict(q, updated_at=old["updated_at"]), 409)
    v = d.send(PREVIEW, request(old, 1, 2))
    assert [r["history_number"] for r in v["rounds"]] == [2, 3]
    change = {"plan_id": "hf-sto3g"}
    ticket = d.send("/select/preview", change)
    d.send("/select", dict(change, preview_id=ticket["preview_id"], confirmed=True))
    d.send(DOWNLOAD, confirm(v), 409)


@pytest.mark.parametrize("action", ["double", "replace", "cancel"])
def test_recheck_before_returning_download(pair, tmp_path, monkeypatch, action):
    d, p, q = pair
    view = d.send(PREVIEW, q)
    payload = confirm(view)
    path = tmp_path / p["id"] / "project.json"
    entered, finish = Event(), Event()
    real = search_summary_export.download

    def paused(data, doc):
        result = real(data, doc)
        entered.set()
        assert finish.wait(8)
        return result

    monkeypatch.setattr(search_summary_export, "download", paused)
    with ThreadPoolExecutor(max_workers=1) as worker:
        t = worker.submit(d.client.post, d.base + DOWNLOAD, json=payload)
        assert entered.wait(8)
        try:
            if action == "double":
                d.send(DOWNLOAD, payload, 409)
            elif action == "replace":
                path.write_bytes(path.read_bytes() + b" ")
            else:
                d.send(REVOKE, {"preview_id": view["preview_id"]})
        finally:
            finish.set()
        response = t.result(8)
    assert response.status_code == (200 if action == "double" else 409)
    d.send(DOWNLOAD, payload, 409)


def test_boundaries_legacy_mixed_with_current_records_and_limits(pair, tmp_path, monkeypatch):
    d, p, q = pair
    path = tmp_path / p["id"] / "project.json"
    raw = path.read_bytes()
    # Reproduce old manifests without affecting dates, receipts or source metadata.
    for version in ("0.76.0", "0.77.0", "0.78.0", "0.79.0"):
        path.write_bytes(encode({**json.loads(raw), "version": version}))
        assert d.send(PREVIEW, q)["counts"]["all_dois"] == 1
    path.write_bytes(raw)
    v = d.send(PREVIEW, q)
    with monkeypatch.context() as m:
        m.setattr(search_summary_export, "MAX_DOCUMENT", 1)
        assert "16 MiB" in d.send(DOWNLOAD, confirm(v), 409)["error"]
        assert "16 MiB" in d.send(PREVIEW, q, 409)["error"]
    d.send(DOWNLOAD, confirm(v), 409)
    with monkeypatch.context() as m:
        m.setattr(search_summary.project_indexes, "MAX_PROJECT", len(raw) - 1)
        d.send(PREVIEW, q, 409)
    bad = json.loads(raw)
    ref = next(r for r in bad["literature"] if r.get("doi") == DOI)
    ref["id"] = "unsafe/" + SECRET
    path.write_bytes(encode(bad))
    assert SECRET not in str(d.send(PREVIEW, q, 409))
    path.write_bytes(raw.replace(b"{", b'{"id":"bad",', 1))
    d.send(PREVIEW, q, 409)
    path.write_bytes(raw)
    assert package(d, d.send(PREVIEW, q))
