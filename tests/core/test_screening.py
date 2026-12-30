"""Manual reading decisions on synthetic local receipts. All upstream calls are disabled."""

import io
import json
import os
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from threading import Event
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient

from molweave import cnjournals, screening, screening_export, screening_store, search_returns
from molweave.consent import Previews
from molweave.literature import online
from molweave.server import create_app
from molweave.storage import encode
from tests.core import test_search_summary as summary
from tests.core.test_discovery import Desk
from tests.core.test_search_returns import (
    DOI,
    SAMPLE,
    SECRET,
    article,
    domestic,
    europe,
    request,
    search,
)

desk = summary.desk
pair = summary.pair
OPEN, SAVE, CLEAR, DOWNLOAD, REVOKE = screening.ACTIONS


def base(view):
    return {k: view[k] for k in ("return_ids", "plan_id", "updated_at", "summary_sha256")}


def action(view):
    return dict(base(view), preview_id=view["preview_id"], revision=view["revision"])


def mark(view, n=1, status="keep", reason="method"):
    line = view["entries"][n - 1]
    return dict(
        action(view),
        row_number=n,
        row_key=line["row_key"],
        status=status,
        reason=reason,
        confirm_reset=status == "unread",
    )


def review(d, q):
    public = d.send(summary.PREVIEW, q)
    return d.send(OPEN, base(public))


def private_path(root):
    (file,) = root.glob("screening-*.json")
    return file


def private_zip(d, view):
    payload = dict(action(view), confirm_private=True)
    res = d.client.post(d.base + DOWNLOAD, json=payload)
    assert res.status_code == 200, res.content[:100]
    d.send(DOWNLOAD, payload, 409)
    assert res.headers["content-disposition"].endswith('"MolWeave-Screening.zip"')
    with ZipFile(io.BytesIO(res.content)) as z:
        assert not z.testzip()
        files = {k: z.read(k) for k in z.namelist()}
    manifest = json.loads(files["manifest.json"])
    assert manifest["kind"] == "molweave.screening.v1"
    assert manifest["counts"] == view["counts"]
    assert set(manifest["files"]) == files.keys()
    assert {"LICENSE", "NOTICE", "screening.csv", "summary.json"} <= files.keys()
    lines = files.pop("SHA256SUMS").decode().splitlines()
    assert lines == [sha256(files[k]).hexdigest() + "  " + k for k in sorted(files)]
    return files


def test_resume_same_doi_distinct_positions_ordinary_report_and_private_zip(
    desk, monkeypatch, tmp_path
):
    d = desk
    title = "=1+1"
    monkeypatch.setattr(online, "_request", lambda _: [article(title=title)])
    monkeypatch.setattr(
        online,
        "_request_europe_pmc",
        lambda _: [europe(DOI.upper(), "水二聚体"), europe(""), europe("")],
    )
    search(d, sources=["crossref", "europe_pmc"])
    p = search(d, sources=["europe_pmc"], terms=["water dimer"])
    q = request(p, 1, 0)
    path = tmp_path / p["id"] / "project.json"
    raw = path.read_bytes()
    public = d.send(summary.PREVIEW, q)
    assert public["counts"]["uncertain"] == 4
    first = d.send(OPEN, base(public))
    assert not list(tmp_path.glob("screening-*"))
    assert first["expires_in"] == 600 and first["counts"]["unread"] == 5
    assert len({row["row_key"] for row in first["entries"]}) == 5
    assert first["return_ids"] == request(p, 0, 1)["return_ids"]
    kept = d.send(SAVE, mark(first))
    wait = d.send(SAVE, mark(kept, 2, "review", "metadata"))
    final = d.send(SAVE, mark(wait, 5, "exclude", "goal"))
    assert final["counts"] == {"review": 1, "exclude": 1, "unread": 2, "keep": 1}
    assert [row["row_number"] for row in final["entries"]] == [1, 2, 3, 4, 5]
    assert path.read_bytes() == raw
    local = private_path(tmp_path).read_text()
    for text in (DOI, SECRET, SAMPLE, p["id"], p["name"], *q["return_ids"], "PBE0", "水二聚体"):
        assert text not in local
    if os.name != "nt":
        assert private_path(tmp_path).stat().st_mode & 0o077 == 0

    # A fresh service has the same saved decisions, never the old authorization.
    with TestClient(
        create_app(tmp_path), base_url="http://127.0.0.1:8777", client=("127.0.0.1", 4071)
    ) as c:
        c.headers["X-MolWeave-Token"] = c.get("/api/bootstrap").json()["token"]
        assert c.post(d.base + SAVE, json=mark(final, 3)).status_code == 409
        resumed = c.post(d.base + OPEN, json=base(public)).json()
        assert resumed["entries"] == final["entries"]
        assert resumed["revision"] == final["revision"]
        assert resumed["preview_id"] != final["preview_id"]

    private = private_zip(d, final)
    # The public ticket remains usable. A navigation handle never enters either archive.
    ordinary = summary.package(d, public)
    for name in ("summary.json", "occurrences.csv", "sources.csv", "rounds.csv"):
        assert ordinary[name] == private[name]
    data = json.loads(private["screening.json"])
    assert data["summary_sha256"] == sha256(ordinary["summary.json"]).hexdigest()
    assert data["counts"] == final["counts"]
    assert len(data["rounds"]) == 2 and len(data["rows"][0]["occurrences"]) == 3
    assert data["rows"][0]["title_conflict"] and data["rows"][0]["doi"] == DOI
    assert [r["status"] for r in data["rows"]] == ["keep", "review", "unread", "unread", "exclude"]
    assert [r["reason"] for r in data["rows"]] == ["method", "metadata", "", "", "goal"]
    table = summary.table(private, "screening")
    assert table[0]["首次原题名"] == "'" + title and table[4]["理由"] == "目标不符"
    assert len(summary.table(private, "occurrences")) == 7
    assert "未处理 2" in private["README.txt"].decode()
    for forbidden in (
        SECRET,
        p["id"],
        p["name"],
        *q["return_ids"],
        final["preview_id"],
        final["revision"],
        first["entries"][0]["row_key"],
        str(tmp_path),
        "合成署名甲",
        "bibliography_id",
        "reference_id",
    ):
        assert forbidden.encode() not in b"".join(private.values())
    assert path.read_bytes() == raw
    for files in (ordinary, d.archive()):
        assert not any("screening" in key for key in files)
        assert "本机筛读".encode() not in b"".join(files.values())
        assert first["entries"][0]["row_key"].encode() not in b"".join(files.values())


def test_batch_isolation_reopen_clear_and_old_revision(pair, tmp_path):
    d, p, q = pair
    path = tmp_path / p["id"] / "project.json"
    old = json.loads(path.read_bytes())
    path.write_bytes(encode(dict(old, version="0.80.0")))
    original = review(d, q)
    stale = review(d, q)
    marked = d.send(SAVE, mark(original))
    d.send(SAVE, mark(original), 409)
    d.send(SAVE, mark(stale, 1, "review", ""), 409)
    p = search(d, page=3)
    d.send(CLEAR, dict(action(marked), confirm_clear=True), 409)
    q = request(p, 1, 0)
    resumed = review(d, q)
    assert resumed["entries"] == marked["entries"]
    other = request(p, 0, 1, 2)
    blank = review(d, other)
    assert blank["counts"]["unread"] == 1
    assert blank["entries"][0]["row_key"] != resumed["entries"][0]["row_key"]
    excluded = d.send(SAVE, mark(blank, 1, "exclude", "system"))
    d.send(DOWNLOAD, dict(action(resumed), confirm_private=True), 409)
    reset = d.send(SAVE, mark(excluded, 1, "unread", ""))
    assert reset["entries"] == blank["entries"] and reset["revision"] != blank["revision"]
    assert review(d, q)["counts"]["keep"] == 1
    marked = d.send(SAVE, mark(reset, 1, "review", "fulltext"))
    cleared = d.send(CLEAR, dict(action(marked), confirm_clear=True))
    assert cleared["entries"] == blank["entries"]
    assert review(d, q)["counts"]["keep"] == 1
    assert review(d, other)["counts"]["unread"] == 1
    assert len(json.loads(private_path(tmp_path).read_bytes())["batches"]) == 1


def test_guarded_payloads_disallow_notes_wrong_row_and_unconfirmed_resets(pair, tmp_path):
    d, p, q = pair
    view = review(d, q)
    url = d.base + SAVE
    form = mark(view)
    for header, status in (("X-MolWeave-Token", 403), ("Authorization", 422), ("X-Api-Key", 422)):
        response = d.client.post(url, json=form, headers={header: SECRET})
        assert response.status_code == status and SECRET not in response.text
    assert d.client.post(url + "?raw=1", json=form).status_code == 422
    for raw, status in [('{"row_number":1,' + json.dumps(form)[1:], 422), (" " * 4097, 413)]:
        res = d.client.post(url, content=raw, headers={"Content-Type": "application/json"})
        assert res.status_code == status
    for delta in (
        {"note": SECRET},
        {"reason": SECRET},
        {"status": "verified"},
        {"status": "exclude", "reason": ""},
        {"status": "unread"},
        {"confirm_reset": True},
        {"confirm_reset": 0},
        {"row_number": True},
        {"row_number": 1.0},
        {"row_number": 0},
        {"row_number": 4201},
        {"row_key": "../"},
        {"status": "unread", "reason": "", "confirm_reset": False},
    ):
        assert SECRET not in str(d.send(SAVE, {**form, **delta}, 422))
    d.send(OPEN, dict(base(view), **request(p, 0, 0)), 422)
    d.send(OPEN, dict(base(view), **request(p, 1, 0)), 409)
    d.send(OPEN, dict(base(view), **request(p, 0)), 422)
    for delta in (
        {"revision": "1" * 64},
        {"row_number": 2},
        {"row_key": "2" * 64},
        {"summary_sha256": "1" * 64},
        {"return_ids": q["return_ids"][::-1]},
    ):
        v = d.send(OPEN, base(view))
        d.send(SAVE, {**mark(v), **delta}, 409)
        d.send(SAVE, mark(v), 409)
    d.send(DOWNLOAD, dict(action(view), confirm_private=True), 409)
    assert not list(tmp_path.glob("screening-*"))
    saved = d.send(SAVE, mark(review(d, q)))
    d.send(SAVE, mark(saved), 409)
    for path, flag in ((CLEAR, "confirm_clear"), (DOWNLOAD, "confirm_private")):
        for value in (False, "true", 1, None):
            v = review(d, q)
            d.send(path, dict(action(v), **{flag: value}), 422)
        d.send(path, action(v), 422)
    assert review(d, q)["entries"] == saved["entries"]


def test_project_plan_and_ticket_isolation(pair, service, tmp_path, monkeypatch):
    d, p, q = pair
    view = review(d, q)
    saved = d.send(SAVE, mark(view))
    other = Desk(service)
    search(other)
    p2 = search(other, page=2)
    q2 = request(p2, 0, 1)
    assert review(other, q2)["counts"]["unread"] == 1
    other.send(REVOKE, {"preview_id": saved["preview_id"]}, 409)
    other.send(CLEAR, dict(action(saved), confirm_clear=True), 409)
    d.send(REVOKE, {"preview_id": saved["preview_id"]})
    d.send(DOWNLOAD, dict(action(saved), confirm_private=True), 409)
    # A public summary ticket is not an authorization to save or release private decisions.
    visible = d.send(summary.PREVIEW, q)
    fresh = d.send(OPEN, base(visible))
    d.send(SAVE, dict(mark(fresh, 1, "exclude", "other"), preview_id=visible["preview_id"]), 409)
    summary.package(d, visible)
    with monkeypatch.context() as patch:
        patch.setattr(Previews, "TTL", 0)
        expired = d.send(OPEN, base(fresh))
    d.send(CLEAR, dict(action(expired), confirm_clear=True), 409)
    change = {"plan_id": "hf-sto3g"}
    ticket = d.send("/select/preview", change)
    d.send("/select", dict(change, preview_id=ticket["preview_id"], confirmed=True))
    d.send(DOWNLOAD, dict(action(fresh), confirm_private=True), 409)
    d.send(OPEN, base(saved), 409)
    # Even a valid file placed under another project's local filename is rejected.
    local = private_path(tmp_path)
    target = screening_store.PrivateFile(tmp_path, tmp_path.stat(), p2["id"]).path
    target.write_bytes(local.read_bytes())
    other.send(OPEN, base(other.send(summary.PREVIEW, q2)), 503)
    assert local.read_bytes() == target.read_bytes() and p["id"] != p2["id"]


def test_receipt_changed_even_when_public_rows_are_identical(pair, tmp_path):
    d, p, q = pair
    path = tmp_path / p["id"] / "project.json"
    before = path.read_bytes()
    saved = d.send(SAVE, mark(review(d, q)))
    project = json.loads(before)
    receipt = project["search_returns"][q["return_ids"][0]]
    receipt["items"][0]["previous_sources"] = ["doaj"]
    path.write_bytes(encode(project))
    d.send(OPEN, base(saved), 409)
    receipt["sha256"] = search_returns._digest(
        project, 0, project["search_history"][0], receipt["items"]
    )
    path.write_bytes(encode(project))
    # This hidden receipt field does not change the shareable projection.
    assert base(d.send(summary.PREVIEW, q)) == base(saved)
    d.send(OPEN, base(saved), 409)
    d.send(SAVE, mark(saved, 1, "review", "other"), 409)
    path.write_bytes(before)
    assert review(d, q)["entries"] == saved["entries"]


def test_empty_selection_unavailable(desk, monkeypatch):
    monkeypatch.setattr(online, "_request", lambda _: [])
    search(desk)
    p = search(desk, page=2)
    view = desk.send(summary.PREVIEW, request(p, 0, 1))
    assert not view["rows"] and "没有保留" in str(desk.send(OPEN, base(view), 409))
    summary.package(desk, view)


def test_sidecar_quota_failed_atomic_write_and_preservation(pair, tmp_path, monkeypatch):
    d, p, q = pair
    first = review(d, q)
    with monkeypatch.context() as m:
        m.setattr(screening_store, "MAX_RECORDS", 0)
        d.send(SAVE, mark(first), 409)
    assert not list(tmp_path.glob("screening-*"))
    saved = d.send(SAVE, mark(review(d, q)))
    file = private_path(tmp_path)
    clean = file.read_bytes()
    with monkeypatch.context() as m:

        def fail(*args):
            raise OSError(SECRET)

        m.setattr(os, "replace", fail)
        response = d.send(CLEAR, dict(action(saved), confirm_clear=True), 503)
        assert SECRET not in str(response) and not list(tmp_path.glob(".screening-*"))
    assert file.read_bytes() == clean
    d.send(CLEAR, dict(action(saved), confirm_clear=True), 409)
    p = search(d, page=3)
    second = review(d, request(p, 0, 2))
    with monkeypatch.context() as m:
        m.setattr(screening_store, "MAX_BATCHES", 1)
        d.send(SAVE, mark(second), 409)
    assert file.read_bytes() == clean
    assert review(d, request(p, 0, 1))["entries"] == saved["entries"]


def test_broken_private_data_never_overwritten_or_disclosed(pair, tmp_path, monkeypatch):
    d, _, q = pair
    saved = d.send(SAVE, mark(review(d, q)))
    file = private_path(tmp_path)
    original = file.read_bytes()
    malformed = [
        b"",
        b"\xff",
        original[:-12],
        original + b" ",
        original.replace(b"keep", b"review"),
        b'{"schema_version":1,' + original[1:],
    ]
    for defect in ("unknown", "status", "key", "note"):
        record = json.loads(original)
        record.pop("sha256")
        decisions = next(iter(record["batches"].values()))["decisions"]
        if defect == "unknown":
            record["schema_version"] = 2
        elif defect == "key":
            decisions["1" * 64] = decisions.pop(next(iter(decisions)))
        elif defect == "status":
            decisions[next(iter(decisions))] = {"status": "exclude", "reason": ""}
        else:
            decisions[next(iter(decisions))]["raw"] = SECRET
        updated = encode({**record, "sha256": screening_store.fingerprint(record)})
        if defect == "key":
            file.write_bytes(updated)
            d.send(OPEN, base(saved), 409)
            assert file.read_bytes() == updated
        else:
            malformed.append(updated)
    for invalid in malformed:
        file.write_bytes(invalid)
        response = d.send(OPEN, base(saved), 503)
        assert SECRET not in str(response) and file.read_bytes() == invalid
    d.send(CLEAR, dict(action(saved), confirm_clear=True), 503)
    summary.package(d, d.send(summary.PREVIEW, q))
    file.write_bytes(original)
    with monkeypatch.context() as m:
        m.setattr(screening_store, "MAX_BYTES", len(original) - 1)
        d.send(OPEN, base(saved), 503)
    assert file.read_bytes() == original


def test_reject_unsafe_private_files(pair, tmp_path):
    d, _, q = pair
    saved = d.send(SAVE, mark(review(d, q)))
    file = private_path(tmp_path)
    outside = tmp_path / "unrelated"
    file.rename(outside)
    original = outside.read_bytes()
    file.mkdir()
    d.send(OPEN, base(saved), 503)
    file.rmdir()
    os.link(outside, file)
    d.send(OPEN, base(saved), 503)
    file.unlink()
    if os.name != "nt":
        file.symlink_to(outside)
        d.send(OPEN, base(saved), 503)
        d.send(CLEAR, dict(action(saved), confirm_clear=True), 503)
        assert file.is_symlink()
    assert outside.read_bytes() == original


@pytest.mark.parametrize("change", ["double", "cancel", "project", "private"])
def test_edit_final_gate_and_double_click(pair, tmp_path, monkeypatch, change):
    d, p, q = pair
    first = d.send(SAVE, mark(review(d, q)))
    payload = mark(first, 1, "exclude", "system")
    path = tmp_path / p["id"] / "project.json"
    file = private_path(tmp_path)
    before = file.read_bytes()
    entered, finish = Event(), Event()
    original = screening_store.PrivateFile.replace

    def paused(*args):
        entered.set()
        assert finish.wait(8)
        return original(*args)

    monkeypatch.setattr(screening_store.PrivateFile, "replace", paused)
    with ThreadPoolExecutor(max_workers=1) as worker:
        future = worker.submit(d.client.post, d.base + SAVE, json=payload)
        assert entered.wait(8)
        try:
            if change == "double":
                d.send(SAVE, payload, 409)
            elif change == "project":
                path.write_bytes(path.read_bytes() + b" ")
            elif change == "cancel":
                d.send(REVOKE, {"preview_id": first["preview_id"]})
            else:
                file.write_bytes(b"damaged")
        finally:
            finish.set()
        response = future.result(8)
    assert response.status_code == {"double": 200, "private": 503}.get(change, 409)
    assert not list(tmp_path.glob(".screening-*"))
    if change == "double":
        assert review(d, q)["counts"]["exclude"] == 1
    else:
        assert file.read_bytes() == (b"damaged" if change == "private" else before)
    d.send(SAVE, payload, 409)


@pytest.mark.parametrize("change", ["private", "project", "cancel"])
def test_recheck_authorization_project_and_revision_after_build(pair, tmp_path, monkeypatch, change):
    d, p, q = pair
    saved = d.send(SAVE, mark(review(d, q)))
    download = screening_export.download
    path = tmp_path / p["id"] / "project.json"
    local = private_path(tmp_path)

    def changed(*args):
        result = download(*args)
        if change == "private":
            local.unlink()
        elif change == "project":
            path.write_bytes(path.read_bytes() + b" ")
        else:
            d.send(REVOKE, {"preview_id": saved["preview_id"]})
        return result

    monkeypatch.setattr(screening_export, "download", changed)
    result = d.send(DOWNLOAD, dict(action(saved), confirm_private=True), 409)
    assert set(result) == {"error"}


def test_two_independent_windows_lose_no_update(pair, tmp_path, monkeypatch):
    d, _, q = pair
    view = review(d, q)
    barrier = Event()
    release = Event()
    original = screening_store.PrivateFile.replace

    def paused(*args):
        if not barrier.is_set():
            barrier.set()
            assert release.wait(8)
        return original(*args)

    monkeypatch.setattr(screening_store.PrivateFile, "replace", paused)
    with TestClient(
        create_app(tmp_path), base_url="http://127.0.0.1:8766", client=("127.0.0.1", 4071)
    ) as second:
        second.headers["X-MolWeave-Token"] = second.get("/api/bootstrap").json()["token"]
        other = second.post(d.base + OPEN, json=base(view)).json()
        with ThreadPoolExecutor(max_workers=1) as worker:
            future = worker.submit(d.client.post, d.base + SAVE, json=mark(view))
            assert barrier.wait(8)
            try:
                response = second.post(d.base + SAVE, json=mark(other, 1, "review", "fulltext"))
                assert response.status_code == 200
            finally:
                release.set()
            assert future.result(8).status_code == 409
    assert review(d, q)["entries"] == response.json()["entries"]
    assert not list(tmp_path.glob(".screening-*"))


def test_final_check_detects_temporary_same_size_change(pair, tmp_path, monkeypatch):
    d, _, q = pair
    saved = d.send(SAVE, mark(review(d, q)))
    file = private_path(tmp_path)
    original = file.read_bytes()
    verify = screening.project_indexes.recheck

    def change_temp(*args):
        verify(*args)
        (temp,) = tmp_path.glob(".screening-*.tmp")
        raw = temp.read_bytes()
        assert b"system" in raw
        temp.write_bytes(raw.replace(b"system", b"method"))

    monkeypatch.setattr(screening.project_indexes, "recheck", change_temp)
    d.send(SAVE, mark(saved, 1, "exclude", "system"), 503)
    assert file.read_bytes() == original and not list(tmp_path.glob(".screening-*"))


def test_replaced_home_refuses_access(tmp_path):
    home = tmp_path / "isolated"
    home.mkdir()
    file = screening_store.PrivateFile(home, home.stat(), "1" * 32)
    home.rename(tmp_path / "original")
    home.mkdir()
    with pytest.raises(RuntimeError, match="保留原件"):
        file.read()
    assert not list(home.iterdir())


def test_seven_rounds_keep_missing_metadata_separate_from_manual_endnote_selection(
    desk, monkeypatch, tmp_path
):
    d = desk
    partial = article(DOI + "-partial", "Lithium ion in a polyether complex")
    partial["author"].append({"name": "合成机构字段"})
    monkeypatch.setattr(online, "_request", lambda _: [partial, article(DOI, "Ion coordination")])
    for page in (1, 2, 3):
        search(d, terms=["polyether", "lithium ion"], page=page)
    monkeypatch.setattr(
        cnjournals,
        "search_crossref",
        lambda *a, **kw: [dict(domestic(DOI + "-cn", "聚醚和锂离子（合成题录）", 2026), position=1)],
    )
    for page in (1, 2):
        search(
            d, sources=["cn_crossref"], terms=["聚醚", "配位"], page=page, include_partial_dates=True
        )
    monkeypatch.setattr(online, "_request_europe_pmc", lambda _: [europe("", "Ion coordination")])
    search(d, terms=["lithium ion"], sources=["europe_pmc"])
    monkeypatch.setattr(online, "_request", lambda _: [])
    p = search(d, terms=["polyether"], page=4)
    view = d.send(summary.PREVIEW, request(p, *range(7)))
    assert len(view["rows"]) == 4 and not view["rows"][0]["exportable"]
    assert view["rows"][2]["occurrences"][0]["partial_date"]
    assert not view["rows"][3]["doi"]
    private = d.send(OPEN, base(view))
    private = d.send(SAVE, mark(private, 1, "review", "metadata"))
    private = d.send(SAVE, mark(private, 2, "exclude", "goal"))
    private = d.send(SAVE, mark(private, 3, "review", "fulltext"))
    assert not p["selected_bibliography_ids"]
    # Explicitly choose a book even though the screening decision for this batch
    # says exclude. Only the ordinary bibliography selection controls these files.
    book = view["rows"][1]["bibliography_id"]
    updated = d.send("/bibliography", dict(d.plan, ids=[book], updated_at=p["updated_at"]))
    d.send(DOWNLOAD, dict(action(private), confirm_private=True), 409)
    resume = review(d, request(updated, *range(6, -1, -1)))
    assert resume["entries"] == private["entries"]
    path = tmp_path / p["id"] / "project.json"
    before = path.read_bytes()
    files = private_zip(d, resume)
    assert len(summary.table(files, "rounds")) == 7
    assert len(summary.table(files, "occurrences")) == 9
    assert json.loads(files["screening.json"])["rows"][0]["occurrences"][0]["metadata_incomplete"]
    for name in ("enw", "ris"):
        downloaded = d.read("/bibliography." + name)
        assert DOI.encode() in downloaded and partial["DOI"].encode() not in downloaded
        assert "拟保留".encode() not in downloaded and "目标不符".encode() not in downloaded
    assert path.read_bytes() == before
