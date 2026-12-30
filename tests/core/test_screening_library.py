"""Real local decisions, library and delivery. Only the upstream journal pages are synthetic."""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest
from fastapi.testclient import TestClient

from molweave import bibliography, curation
from molweave import screening_library as library
from molweave.consent import Previews
from molweave.literature import online
from molweave.server import create_app
from molweave.storage import encode
from tests.core import test_report_check as receiver
from tests.core import test_screening as s
from tests.core.test_search_returns import DOI, JOURNAL, SECRET, article, europe, request, search

desk = s.desk
pair = s.pair
PREVIEW, ADD = library.ACTIONS


def keep(d, q, *indices):
    view = s.review(d, q)
    for n in indices:
        view = d.send(s.SAVE, s.mark(view, n))
    return view


def preview(d, v, *draft):
    return d.send(PREVIEW, dict(s.action(v), draft_ids=list(draft)))


def confirm(v, *numbers):
    return dict(
        s.action(v),
        draft_ids=v["draft_ids"],
        library_preview_id=v["library_preview_id"],
        row_numbers=list(numbers),
        confirm_add=True,
    )


def codes(v):
    return [r["code"] for r in v["rows"]]


def choose(d, p, *ids):
    return d.send("/bibliography", dict(d.plan, ids=list(ids), updated_at=p["updated_at"]))


def test_from_positions_to_recipient_with_deliberate_unsaved_changes(desk, tmp_path, monkeypatch):
    d = desk
    partial = article(DOI + "-partial", "缺作者的水簇模型")
    partial["author"].append({"name": "省略的合成署名"})
    articles = [article(DOI + f"-{n}", f"合成水二聚体模型 {n}") for n in range(6)]
    monkeypatch.setattr(online, "_request", lambda _: [*articles, partial])
    search(d)
    p = search(d, page=2)
    ids = [r["bibliography_id"] for r in d.send(s.summary.PREVIEW, request(p, 1, 0))["rows"]]
    p = choose(d, p, ids[0], ids[1])
    path = tmp_path / p["id"] / "project.json"
    path.write_bytes(encode(dict(json.loads(path.read_bytes()), version="0.81.0")))
    before = path.read_bytes()
    query = request(p, 1, 0)
    visible = d.send(s.summary.PREVIEW, query)
    v = d.send(s.OPEN, s.base(visible))
    for n in (7, 5, 4, 3, 2, 1):
        v = d.send(s.SAVE, s.mark(v, n))
    v = d.send(s.SAVE, s.mark(v, 6, "exclude", "system"))
    private = s.private_path(tmp_path)
    snapshot = private.read_bytes()
    draft = [ids[2], ids[1]]
    shown = preview(d, v, *draft)
    assert codes(shown) == ["removed", "checked", "checked", "available", "available", "incomplete"]
    assert shown["counts"] == {
        "keep": 6,
        "removed": 1,
        "checked": 2,
        "available": 2,
        "incomplete": 1,
        "conflict": 0,
        "duplicate": 0,
        "ambiguous": 0,
        "unmatched": 0,
    }
    assert shown["limit"] == 5000 and shown["remaining"] == 4998
    assert [r["saved"] for r in shown["rows"]] == [True, True, False, False, False, False]
    assert [r["row_number"] for r in shown["rows"]] == [1, 2, 3, 4, 5, 7]
    for row in shown["rows"]:
        i = row["row_number"] - 1
        assert row["row_key"] == v["entries"][i]["row_key"]
        assert row["bibliography_id"] == row["reference_id"] == ids[i]
    assert "reason" not in str(shown) and SECRET not in str(shown)
    for forbidden in (1, 2, 3, 6, 7, 8):
        d.send(ADD, confirm(preview(d, v, *draft), forbidden), 409)
    body = confirm(shown, 5)
    result = d.send(ADD, body)
    assert result == {
        k: v
        for k, v in dict(body, project_id=p["id"], added_ids=[ids[4]]).items()
        if k != "confirm_add"
    }
    d.send(ADD, body, 409)
    assert path.read_bytes() == before and private.read_bytes() == snapshot
    # Neither read-only request spends an independent public or private export ticket.
    public = s.summary.package(d, visible)
    private_zip = s.private_zip(d, v)
    assert "screening.csv" in private_zip and "screening.csv" not in public
    saved = [*draft, *result["added_ids"]]
    updated = choose(d, p, *saved)
    assert updated["selected_bibliography_ids"] == saved
    assert updated["selected_literature_ids"] == p["selected_literature_ids"]
    assert json.loads(d.read())["selected_bibliography_ids"] == saved
    again = s.review(d, request(updated, 0, 1))
    assert again["entries"] == v["entries"]
    assert codes(preview(d, again, *saved)) == [
        "available",
        "checked",
        "checked",
        "available",
        "checked",
        "incomplete",
    ]
    files = {ext: d.read("/bibliography." + ext) for ext in ("enw", "ris", "csl.json")}
    expected = [articles[n]["DOI"] for n in (2, 1, 4)]
    for ext, prefix in [("enw", "%R "), ("ris", "DO  - ")]:
        assert [
            line.removeprefix(prefix)
            for line in files[ext].decode("utf-8-sig").splitlines()
            if line.startswith(prefix)
        ] == expected
    assert [r["DOI"] for r in json.loads(files["csl.json"])] == expected
    for data in files.values():
        restored = bibliography.parse(bibliography.decode_text(data))["records"]
        assert [row["doi"] for row in restored] == expected
        assert [row["title"] for row in restored] == [articles[n]["title"][0] for n in (2, 1, 4)]
    raw = d.client.get(d.send("/export", {})["url"]).content
    archive = receiver.unpack(raw)
    report = receiver.inspect(d.client, raw, **{receiver.SHA: receiver.digest(raw)})
    assert report["counts"]["bibliography"] == 3 and report["counts"]["references"] == 0
    for ext, content in files.items():
        assert archive["bibliography/bibliography." + ext] == content
    for blob in [b"".join(archive.values()), b"".join(public.values()), path.read_bytes()]:
        for token in (
            "拟保留",
            "体系不同",
            "screening",
            v["entries"][0]["row_key"],
            v["revision"],
            shown["library_preview_id"],
            SECRET,
        ):
            assert token.encode() not in blob
    assert private.read_bytes() == snapshot


def test_no_doi_exact_source_positions_duplicates_and_no_title_fallback(desk, monkeypatch, tmp_path):
    d = desk
    monkeypatch.setattr(online, "_request_europe_pmc", lambda _: [europe(""), europe("")])
    search(d, sources=["europe_pmc"])
    p = search(d, sources=["europe_pmc"], terms=["water dimer"])
    q = request(p, 0, 1)
    v = keep(d, q, 2, 3, 4)
    shown = preview(d, v)
    assert codes(shown) == ["available", "duplicate", "duplicate"]
    assert [r["duplicate_of"] for r in shown["rows"]] == [None, 2, 2]
    d.send(ADD, confirm(preview(d, v), 2, 3), 409)
    additions = d.send(ADD, confirm(shown, 2))["added_ids"]
    assert len(additions) == 1 and codes(preview(d, v, *additions)) == ["checked"] * 3
    path = tmp_path / p["id"] / "project.json"
    project = json.loads(path.read_bytes())
    ref = next(r for r in project["literature"] if r["id"] == additions[0])
    original = ref["authors"]
    ref["authors"] = ["同题但署名不同"]
    path.write_bytes(encode(project))
    assert codes(preview(d, s.review(d, q))) == ["conflict"] * 3
    ref["authors"] = original
    ref["source_records"].append(dict(ref["source_records"][0], source_id="different"))
    path.write_bytes(encode(project))
    assert codes(preview(d, s.review(d, q))) == ["ambiguous"] * 3
    for source in ref["source_records"]:
        source["source_id"] = "other-record"
    path.write_bytes(encode(project))
    stale = preview(d, s.review(d, q))
    assert codes(stale) == ["unmatched"] * 3
    d.send(ADD, confirm(stale, 2), 409)


def test_correction_is_a_copy_and_conflicting_sources_stay_separate(desk, monkeypatch):
    d = desk
    incomplete = article(DOI + "-bad", "合成的原题名")
    incomplete["author"].append({"name": "合成机构"})
    monkeypatch.setattr(online, "_request", lambda _: [article(), incomplete])
    a = search(d)
    monkeypatch.setattr(online, "_request", lambda _: [article(DOI.upper(), "不同的原题名")])
    p = search(d, page=2)
    v = keep(d, request(p, 0, 1), 1, 2)
    before = preview(d, v)
    assert codes(before) == ["conflict", "incomplete"]
    original = before["rows"][1]["reference_id"]
    form = dict(
        d.plan,
        reference_id=original,
        fields={
            "title": "校补后题名",
            "authors": ["合成署名"],
            "journal": JOURNAL,
            "date": "2025-05-12",
            "doi": incomplete["DOI"],
        },
        basis=SECRET,
    )
    ticket = d.send("/curation/preview", form)
    updated = d.send("/curation/save", dict(form, confirmed=True, preview_id=ticket["preview_id"]))
    d.send(ADD, confirm(before, 2), 409)
    shown = preview(d, s.review(d, request(updated, 0, 1)))
    assert codes(shown) == ["conflict", "available"] and SECRET not in str(shown)
    copy_id = updated["curated"][0]["id"]
    assert shown["rows"][1]["curated"] and shown["rows"][1]["reference_id"] == original
    assert d.send(ADD, confirm(shown, 2))["added_ids"] == [copy_id]
    result = choose(d, updated, copy_id)
    assert result["selected_literature_ids"] == a["selected_literature_ids"]
    assert "校补后题名" in d.read("/bibliography.enw").decode() and SECRET.encode() not in d.read(
        "/bibliography.ris"
    )


def test_only_confirmed_keep_rows_with_current_draft_and_no_extra_fields(pair):
    d, p, q = pair
    blank = s.review(d, q)
    shown = preview(d, blank)
    assert not shown["rows"] and not any(shown["counts"].values())
    d.send(ADD, confirm(shown, 1), 409)
    v = d.send(s.SAVE, s.mark(blank))
    body = dict(s.action(v), draft_ids=[])
    for draft in (
        [True],
        [""],
        [SECRET, SECRET],
        ["../secret"],
        ["x" * 129],
        list(map(str, range(5001))),
    ):
        assert SECRET not in str(d.send(PREVIEW, dict(body, draft_ids=draft), 422))
    assert SECRET not in str(d.send(PREVIEW, dict(body, draft_ids=[SECRET]), 409))
    checked = preview(d, v)
    payload = confirm(checked, 1)
    for route, data in ((PREVIEW, body), (ADD, payload)):
        path = d.base + route
        response = d.client.post(path, json=data)
        assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
        for header, status in (("X-MolWeave-Token", 403), ("Authorization", 422), ("X-Api-Key", 422)):
            r = d.client.post(path, json=data, headers={header: SECRET})
            assert r.status_code == status and SECRET not in r.text
        for extra in (
            {"titles": [SECRET]},
            {"status": "keep"},
            {"reason": "method"},
            {"added_ids": [SECRET]},
        ):
            assert SECRET not in str(d.send(route, {**data, **extra}, 422))
        assert d.client.post(path + "?draft=x", json=data).status_code == 422
        for raw, status in [
            ('{"revision":"x",' + json.dumps(data)[1:], 422),
            (" " * (library.MAX_BYTES + 1), 413),
        ]:
            assert (
                d.client.post(
                    path, content=raw, headers={"Content-Type": "application/json"}
                ).status_code
                == status
            )
    for rows in ([], [0], [1.0], [True], [2, 1], [1, 1], [4201], list(range(1, 4202))):
        d.send(ADD, dict(payload, row_numbers=rows), 422)
    for bad in (False, 0, 1, "true", None):
        d.send(ADD, dict(payload, confirm_add=bad), 422)
    # Draft membership, order, project, screening ticket, revision and batch all matter.
    old = [
        r["id"] for r in p["literature"] if r["bibliography_exportable"] and "builtin" in r["sources"]
    ][:2]
    assert len(old) == 2
    other = s.review(d, q)
    for delta in (
        {"draft_ids": old[::-1]},
        {"draft_ids": []},
        {"preview_id": other["preview_id"]},
        {"revision": "0" * 64},
        {"summary_sha256": "1" * 64},
        {"return_ids": q["return_ids"][::-1]},
        {"plan_id": "hf-sto3g"},
    ):
        fresh = confirm(preview(d, v, *old), 1)
        d.send(ADD, {**fresh, **delta}, 409)
        d.send(ADD, fresh, 409)
    assert codes(preview(d, v, *old)) == ["available"]


def test_changed_screening_forces_new_review_even_after_reversal(pair, tmp_path):
    d, p, q = pair
    v = keep(d, q, 1)
    shown = preview(d, v)
    separate = s.review(d, q)
    undone = d.send(s.SAVE, s.mark(separate, 1, "unread", ""))
    d.send(ADD, confirm(shown, 1), 409)
    d.send(PREVIEW, dict(s.action(v), draft_ids=[]), 409)
    assert preview(d, undone)["rows"] == []
    new = d.send(s.SAVE, s.mark(undone))
    assert new["entries"] == v["entries"] and new["revision"] != v["revision"]
    d.send(ADD, confirm(shown, 1), 409)
    add = confirm(preview(d, new), 1)
    # The current decision cannot be transferred to another plan, even without a change of name.
    path = tmp_path / p["id"] / "project.json"
    before = path.read_bytes()
    change = {"plan_id": "hf-sto3g"}
    auth = d.send("/select/preview", change)
    d.send("/select", dict(change, preview_id=auth["preview_id"], confirmed=True))
    assert path.read_bytes() != before
    d.send(ADD, add, 409)


def test_tickets_expiry_cancel_restart_and_independent_windows(pair, tmp_path, service, monkeypatch):
    d, p, q = pair
    v = keep(d, q, 1)
    with monkeypatch.context() as patch:
        patch.setattr(Previews, "TTL", 0)
        expired = preview(d, v)
    d.send(ADD, confirm(expired, 1), 409)
    a, b = preview(d, v), preview(d, v)
    other = s.Desk(service)
    other.send(s.REVOKE, {"preview_id": b["library_preview_id"]}, 409)
    other.send(ADD, confirm(b, 1), 409)
    d.send(s.REVOKE, {"preview_id": a["library_preview_id"]})
    d.send(ADD, confirm(a, 1), 409)
    assert d.send(ADD, confirm(b, 1))["added_ids"] == [b["rows"][0]["bibliography_id"]]
    old = confirm(preview(d, v), 1)
    with TestClient(
        create_app(tmp_path), base_url="http://127.0.0.1:8766", client=("127.0.0.1", 4071)
    ) as fresh:
        fresh.headers["X-MolWeave-Token"] = fresh.get("/api/bootstrap").json()["token"]
        assert fresh.post(d.base + ADD, json=old).status_code == 409
        assert fresh.post(d.base + PREVIEW, json=dict(s.action(v), draft_ids=[])).status_code == 409
        resumed = fresh.post(d.base + s.OPEN, json=s.base(v)).json()
        assert resumed["entries"] == v["entries"]
        new = fresh.post(d.base + PREVIEW, json=dict(s.action(resumed), draft_ids=[])).json()
        assert codes(new) == ["available"]
        assert fresh.post(d.base + ADD, json=confirm(new, 1)).status_code == 200
    path = tmp_path / p["id"] / "project.json"
    assert not json.loads(path.read_bytes())["selected_bibliography_ids"]


@pytest.mark.parametrize("change", ["project", "screening", "parent", "child"])
def test_recheck_during_confirmation(pair, tmp_path, monkeypatch, change):
    d, p, q = pair
    v = keep(d, q, 1)
    form = confirm(preview(d, v), 1)
    before = library.review
    path = tmp_path / p["id"] / "project.json"

    def changed(*args):
        result = before(*args)
        if change == "project":
            path.write_bytes(path.read_bytes() + b" ")
        elif change == "screening":
            s.private_path(tmp_path).unlink()
        else:
            key = "preview_id" if change == "parent" else "library_preview_id"
            d.send(s.REVOKE, {"preview_id": form[key]})
        return result

    monkeypatch.setattr(library, "review", changed)
    res = d.send(ADD, form, 409)
    assert set(res) == {"error"}
    assert not json.loads(path.read_bytes())["selected_bibliography_ids"]


def test_parallel_confirm_does_not_spend_the_winning_ticket(pair, monkeypatch):
    d, p, q = pair
    v = keep(d, q, 1)
    form = confirm(preview(d, v), 1)
    checking, release = Event(), Event()
    before = library.review

    def wait(*args):
        checking.set()
        assert release.wait(8)
        return before(*args)

    monkeypatch.setattr(library, "review", wait)
    with ThreadPoolExecutor(max_workers=1) as worker:
        result = worker.submit(d.client.post, d.base + ADD, json=form)
        assert checking.wait(8)
        try:
            d.send(ADD, form, 409)
            d.send("/bibliography", dict(d.plan, ids=[], updated_at=p["updated_at"]), 409)
        finally:
            release.set()
        assert result.result(8).status_code == 200
    d.send(ADD, form, 409)


def test_remaining_capacity_does_not_truncate_a_request(pair, tmp_path):
    d, p, q = pair
    path = tmp_path / p["id"] / "project.json"
    project = json.loads(path.read_bytes())
    # Actual 5,000 item request. Keep the synthetic manual copies outside the
    # receipts, just as they would be in a long-lived project.
    project["curated"] = [
        curation.make_record(
            {"authors": ["合成署名"], "title": f"模拟水簇 {n}", "journal": JOURNAL, "date": "2025"},
            basis="容量测试",
            plan_id=p["selected_plan_id"],
        )
        for n in range(5000)
    ]
    path.write_bytes(encode(project))
    existing = [r["id"] for r in project["curated"]]
    v = keep(d, q, 1)
    full = preview(d, v, *existing)
    assert full["remaining"] == 0 and codes(full) == ["available"]
    assert "最多" in d.send(ADD, confirm(full, 1), 409)["error"]
    under = preview(d, v, *existing[:-1])
    assert under["remaining"] == 1
    assert d.send(ADD, confirm(under, 1))["added_ids"] == [full["rows"][0]["bibliography_id"]]


def test_same_timestamp_edit_and_non_unique_records(pair, tmp_path):
    d, p, q = pair
    v = keep(d, q, 1)
    shown = preview(d, v)
    path = tmp_path / p["id"] / "project.json"
    old = json.loads(path.read_bytes())
    ref = next(r for r in old["literature"] if r["doi"] == DOI)
    path.write_bytes(encode(dict(old, literature=[*old["literature"], dict(ref, id="another-ref")])))
    d.send(ADD, confirm(shown, 1), 409)
    again = preview(d, s.review(d, q))
    assert codes(again) == ["ambiguous"] and again["rows"][0]["reference_id"] is None
    d.send(ADD, confirm(again, 1), 409)
    ref["authors"] = []
    ref["bibliography_exportable"] = True
    path.write_bytes(encode(old))
    shown = preview(d, s.review(d, q))
    assert codes(shown) == ["incomplete"]
    d.send(ADD, confirm(shown, 1), 409)


def test_repeated_12_rounds_64_positions_55_dois_do_not_sweep_the_library(desk, monkeypatch):
    # Match a representative workload with invented metadata only.
    d = desk
    positions = iter(range(64))
    for i in range(12):
        papers = [
            article(DOI + f"-{n % 55}", f"配位体系计算示例 {n % 55}")
            for n in (next(positions) for _ in range(6 if i < 4 else 5))
        ]
        monkeypatch.setattr(online, "_request", lambda _, rows=papers: rows)
        p = search(d, terms=["polyether", "lithium ion"])
    q = request(p, *reversed(range(12)))
    summary = d.send(s.summary.PREVIEW, q)
    assert summary["counts"]["doi_count"] == 55 and summary["counts"]["occurrences"] == 64
    v = keep(d, q, 55, 1, 9, 25)
    checked = preview(d, v)
    assert [r["row_number"] for r in checked["rows"]] == [1, 9, 25, 55]
    assert codes(checked) == ["available"] * 4
    partial = d.send(ADD, confirm(checked, 9, 55))
    assert partial["added_ids"] == [summary["rows"][i]["bibliography_id"] for i in (8, 54)]
    assert not json.loads(d.read())["selected_bibliography_ids"]
    assert not preview(d, s.review(d, request(p, 0, 1)))["rows"]


def test_wrong_original_source_or_changed_copy_is_not_a_success(desk, monkeypatch, tmp_path):
    d = desk
    monkeypatch.setattr(online, "_request", lambda _: [article()])
    search(d)
    p = search(d, page=2)
    q = request(p, 0, 1)
    v = keep(d, q, 1)
    shown = preview(d, v)
    form = dict(
        d.plan,
        reference_id=shown["rows"][0]["reference_id"],
        fields={
            "authors": ["合成署名"],
            "title": "校补备选题名",
            "journal": JOURNAL,
            "date": "2025-05-12",
            "doi": DOI,
        },
        basis=SECRET,
    )
    ticket = d.send("/curation/preview", form)
    updated = d.send("/curation/save", dict(form, confirmed=True, preview_id=ticket["preview_id"]))
    path = tmp_path / p["id"] / "project.json"
    old = json.loads(path.read_bytes())
    query = request(updated, 0, 1)
    old["curated"][0]["doi"] = DOI + "-other"
    path.write_bytes(encode(old))
    checked = preview(d, s.review(d, query))
    assert codes(checked) == ["conflict"]
    d.send(ADD, confirm(checked, 1), 409)
    old["curated"][0]["doi"] = DOI
    ref = next(r for r in old["literature"] if r["doi"] == DOI)
    for source in ref["source_records"]:
        source["source"] = "openalex"
    path.write_bytes(encode(old))
    assert codes(preview(d, s.review(d, query))) == ["unmatched"]
