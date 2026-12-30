"""Exit notifications are scoped to a preview, never to a tab, job or project."""

import json
from threading import Event

import pytest

from molweave.consent import Previews
from tests.core import test_doi_file as files
from tests.core import test_doi_finder as finder
from tests.core import test_site_energy as site
from tests.core import test_site_grid as portable
from tests.core import test_site_grid_local as local
from tests.core.test_frame_project import reject, snapshot, url
from tests.core.test_instances import request, server
from tests.core.test_library import Books
from tests.core.test_report_check import unpack
from tests.core.test_workbench import submit

calculate = site.calculate
engine = local.engine
wire = finder.wire


@pytest.mark.parametrize(("source", "revoke"), [("preview", "revoke"), ("local", "local-revoke")])
def test_malformed_or_foreign_exit_cannot_retire_a_grid_permission(
    calculate, source, revoke, monkeypatch
):
    c, p = calculate()
    path = portable._route(p)
    ticket = submit(c, path + source, **site._query(p, "12"))["preview_id"]
    payload = {"preview_id": ticket}
    other = "revoke" if revoke == "local-revoke" else "local-revoke"
    reject(c, path + other, payload)
    reject(c, path.replace(p["id"], "0" * 32) + revoke, payload)
    for headers in (
        {"X-MolWeave-Token": "stale"},
        {"Origin": "null"},
        {"Origin": "https://other.invalid"},
        {"Sec-Fetch-Site": "cross-site"},
    ):
        assert c.post(path + revoke, json=payload, headers=headers).status_code == 403
    reject(c, path + revoke, dict(payload, consent=True), 422)
    assert submit(c, path + revoke, **payload) == {"revoked": True}
    reject(c, path + revoke, payload)
    monkeypatch.setattr(Previews, "TTL", 0)
    expired = submit(c, path + source, **site._query(p, "12"))
    reject(c, path + revoke, {"preview_id": expired["preview_id"]})


def test_leave_after_replay_and_late_exit_do_not_touch_fresh_review(
    calculate, engine, tmp_path, monkeypatch
):
    c, p = calculate()
    path = portable._route(p)
    _, query = local._run_local(c, p)
    before = snapshot(tmp_path / p["id"])
    for key in ("EXE", "DATA"):
        monkeypatch.delenv("MOLWEAVE_CP2K_" + key, raising=False)
    with server(tmp_path, tmp_path / "lifecycle.log") as (_, port):
        token = request(port, "/api/bootstrap")["token"]

        def post(action, data, status=200):
            return site._post(port, token, path + action, data, status)

        base = site._query(p, "12")
        parent = request(port, url(p) + site.VIEW, base, token)
        external = request(port, path + "preview", base, token)
        old = request(port, path + "result", query, token)
        leave = {"preview_id": old["preview_id"]}
        assert json.loads(post("local-revoke", leave)) == {"revoked": True}
        post("review", local._ticket(query, old), 409)
        # A newer tab reopens the very same batch while the previous tab is leaving.
        previous = request(port, path + "result", query, token)
        fresh = request(port, path + "result", query, token)
        post("local-revoke", {"preview_id": previous["preview_id"]}, 409)
        post("local-revoke", leave, 409)
        post("review", local._ticket(query, previous), 409)
        body = local._ticket(query, fresh)
        receipt = unpack(post("review", body))
        assert json.loads(receipt["review.json"])["points"] == old["points"]
        post("review", body, 409)
        # Neither the parent selection nor portable export was cancelled by a local exit.
        assert request(port, url(p) + site.REVOKE, {"preview_id": parent["preview_id"]}, token) == {
            "revoked": True
        }
        assert json.loads(post("revoke", {"preview_id": external["preview_id"]})) == {"revoked": True}
    assert len(engine.folders) == 8
    assert before == snapshot(tmp_path / p["id"])


def test_exit_retires_the_view_not_the_running_job(calculate, engine):
    c, p = calculate()
    path = portable._route(p)
    entered, release = Event(), Event()

    def hold_first_point(folder, raw, cancelled):
        if folder == "7as1":
            entered.set()
            assert release.wait(15) and not cancelled()
        return raw, b"", ""

    engine.fault = hold_first_point
    _, body = local._preview(c, p)
    job = submit(c, path + "run", **body)
    try:
        assert entered.wait(10)
        reject(c, path + "local-revoke", {"preview_id": body["preview_id"]})
        view, _ = local._preview(c, p)
        assert view["local"]["active"]["id"] == job["id"]
        assert submit(c, path + "local-revoke", preview_id=view["preview_id"]) == {"revoked": True}
    finally:
        release.set()
    assert local._wait(c, job)["completed"] == len(engine.folders) == 8
    history = local._preview(c, p)[0]["local"]["history"]
    assert history[0]["id"] == job["site_grid_run_id"]


def test_doi_exit_for_previous_source_does_not_consume_current_file_choice(service, wire):
    d = Books(service)
    ref = finder.imported(d)
    original = d.project()
    base = files.context(d, ref)
    body = finder.target(d, ref)
    pending = finder.confirm(d, body)
    offered = d.post(finder.SEARCH, pending)
    current = files.preview(d, base, files.ris())
    for key in (pending["preview_id"], offered["result_id"]):
        reject(d.client, d.path + finder.REVOKE, {"preview_id": key})
    d.post(finder.APPLY, finder.pick(body, offered), 409)
    ticket = files.choice(base, current)
    reject(d.client, d.path + finder.REVOKE, {"preview_id": current["result_id"], "text": ""}, 422)
    assert d.post(files.APPLY, ticket)["doi"] == files.DOI
    d.post(files.APPLY, ticket, 409)
    latest = files.preview(d, base, files.ris())
    assert submit(d.client, d.path + finder.REVOKE, preview_id=latest["result_id"]) == {"revoked": True}
    d.post(files.APPLY, files.choice(base, latest), 409)
    assert d.project() == original
    assert len(wire.calls) == 1
