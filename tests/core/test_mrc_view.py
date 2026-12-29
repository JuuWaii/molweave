"""The optional local view binds the exact PyMOL artifacts without authorizing a download."""

import base64
import json
import struct
import threading
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256

import pytest
from fastapi.testclient import TestClient

from molweave import mrc_handoff
from molweave.consent import Previews
from molweave.mrc_handoff import DOWNLOAD, PREVIEW, REVOKE, VIEW
from molweave.server import create_app
from molweave.storage import Conflict, Store
from molweave.visual import mrc
from tests.core.test_mrc_handoff import DEMO, INPUT, confirm, download, external, project
from tests.core.test_workbench import start, submit


def view(q, v):
    return dict(q, preview_id=v["preview_id"], source_sha256=v["source_sha256"], confirm_view=True)


def constant():
    return b"\n".join(INPUT.splitlines()[:8] + [b"0 0 0 0 0"] * 63) + b"\n"


@pytest.mark.parametrize(
    "q",
    [
        DEMO,
        external(),
        dict(external(), quantity="orbital"),
        dict(external(constant()), quantity="density"),
    ],
)
def test_same_raster_for_view_and_confirmed_download(service, q):
    c, _ = service
    v = submit(c, PREVIEW, **q)
    response = c.post(VIEW, json=view(q, v))
    assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
    assert b"PRIVATE" not in response.content and "content-disposition" not in response.headers
    shown = response.json()
    assert set(shown) == {"mrc_base64", "xyz", "grid", "preview_id", "source_sha256"}
    assert shown["preview_id"] == v["preview_id"] and shown["source_sha256"] == v["source_sha256"]
    files = download(c, q, v)
    assert v["preview_id"].encode() not in b"".join(files.values())
    grid = shown["grid"]
    assert grid == json.loads(files["grid.json"])
    raster = base64.b64decode(shown["mrc_base64"], validate=True)
    assert raster == files["field.mrc"] and sha256(raster).hexdigest() == v["mrc_sha256"]
    assert shown["xyz"].encode("ascii") == files["structure.xyz"]
    assert sha256(files["structure.xyz"]).hexdigest() == v["xyz_sha256"]
    assert grid["shape"] == [9, 7, 5] and grid["index_base"] == 1
    assert grid["quantity"] == q.get("quantity", "difference")
    # Deliberately independent of the NumPy transposes in the converter.
    for x in range(9):
        for y in range(7):
            for z in range(5):
                expected = 0.0 if grid["quantity"] == "density" else (10 * x + 2 * y + z - 48) / 10000
                offset = 1024 + 4 * (x + 9 * (y + 7 * z))
                assert raster[offset : offset + 4] == struct.pack("<f", expected)
    assert c.post(DOWNLOAD, json=confirm(q, v)).status_code == 409
    assert c.post(VIEW, json=view(q, v)).status_code == 409


def test_view_rejects_changed_context_and_wrong_consent(service):
    c, _ = service
    q = external()
    assert c.post(PREVIEW, json=dict(q, quantity="density")).status_code == 422
    for change in ({"source_sha256": "0" * 64}, {"quantity": "orbital"}, external(INPUT + b" "), DEMO):
        v = submit(c, PREVIEW, **q)
        assert c.post(VIEW, json=view(q, v) | change).status_code == (422 if change == DEMO else 409)
        assert c.post(DOWNLOAD, json=confirm(q, v)).status_code == 409
    v = submit(c, PREVIEW, **q)
    request = view(q, v)
    for action, params in ((VIEW, request), (REVOKE, {"preview_id": v["preview_id"]})):
        for headers in ({"X-MolWeave-Token": ""}, {"Origin": "https://untrusted.invalid"}):
            assert c.post(action, json=params, headers=headers).status_code == 403
    for invalid in (
        dict(request, confirm_view=1),
        dict(request, confirm_local=False),
        confirm(q, v),
        dict(request, script="PRIVATE"),
        q,
    ):
        resp = c.post(VIEW, json=invalid)
        assert resp.status_code == 422 and "PRIVATE" not in resp.text
    assert c.post(DOWNLOAD, json=request).status_code == 422
    for invalid in ({"preview_id": True}, {"preview_id": v["preview_id"], "scope": "other"}):
        assert c.post(REVOKE, json=invalid).status_code == 422
    assert c.post(REVOKE, json={"preview_id": "x" * 129}).status_code == 413


def test_revoke_late_cancel_restart_and_replay(service, tmp_path):
    c, _ = service
    old = submit(c, PREVIEW, **DEMO)
    v = submit(c, PREVIEW, **DEMO)
    assert c.post(REVOKE, json={"preview_id": old["preview_id"]}).status_code == 409
    req = view(DEMO, v)
    with TestClient(
        create_app(tmp_path), base_url="http://127.0.0.1:8765", client=("127.0.0.1", 4070)
    ) as other:
        other.headers["X-MolWeave-Token"] = other.get("/api/bootstrap").json()["token"]
        assert other.post(VIEW, json=req).status_code == 409
    submit(c, VIEW, **req)
    assert c.post(VIEW, json=req).status_code == 409
    assert c.post(DOWNLOAD, json=confirm(DEMO, v)).status_code == 409
    v = submit(c, PREVIEW, **DEMO)
    submit(c, VIEW, **view(DEMO, v))
    assert submit(c, REVOKE, preview_id=v["preview_id"]) == {"revoked": True}
    assert c.post(DOWNLOAD, json=confirm(DEMO, v)).status_code == 409


def test_view_does_not_extend_permission_or_cancel_other_tools(monkeypatch):
    clock = [100.0]
    monkeypatch.setattr("molweave.consent.time", type("Clock", (), {"monotonic": lambda: clock[0]}))
    previews = Previews()
    p = {"id": "p", "selected_plan_id": "method", "updated_at": "revision"}
    ticket = previews.issue("kind", p, {}, scope=("first",))["preview_id"]
    previews.discard(ticket, scope=("unrelated",))
    clock[0] += previews.TTL - 1
    previews.use_view("kind", p, {}, ticket)
    previews.verify("kind", p, {}, ticket)
    clock[0] += 1

    with pytest.raises(Conflict):
        previews.consume("kind", p, {}, ticket)


def test_revocation_while_response_is_being_prepared(service, monkeypatch):
    c, _ = service
    v = submit(c, PREVIEW, **DEMO)
    request = view(DEMO, v)
    entered, release = threading.Event(), threading.Event()
    original = mrc_handoff._show

    def pause(*args):
        response = original(*args)
        entered.set()
        assert release.wait(5)
        return response

    monkeypatch.setattr(mrc_handoff, "_show", pause)
    with ThreadPoolExecutor(max_workers=1) as pool:
        first = pool.submit(c.post, VIEW, json=request)
        try:
            assert entered.wait(5)
            assert c.post(VIEW, json=request).status_code == 409
            assert c.post(DOWNLOAD, json=confirm(DEMO, v)).status_code == 409
            submit(c, REVOKE, preview_id=v["preview_id"])
        finally:
            release.set()
        response = first.result()
        assert response.status_code == 409 and "mrc_base64" not in response.text
    assert c.post(DOWNLOAD, json=confirm(DEMO, v)).status_code == 409


def test_imported_grid_rechecked_before_and_after_view(service, tmp_path):
    c, base, _ = start(service, "description")
    p = submit(
        c,
        base + "/cube",
        system_id="s1",
        quantity="orbital",
        text=INPUT.decode("utf-8-sig"),
        slice_index=1,
    )
    (f,) = [x for x in p["files"] if x["kind"] == "cube"]
    q = project(p, f)
    v = submit(c, PREVIEW, **q)
    path = Store(tmp_path).file(p, f)
    raw = path.read_bytes()
    path.write_bytes(raw + b" ")
    assert c.post(VIEW, json=view(q, v)).status_code == 409
    path.write_bytes(raw)
    assert c.post(VIEW, json=view(q, v)).status_code == 409
    v = submit(c, PREVIEW, **q)
    shown = submit(c, VIEW, **view(q, v))
    assert shown["grid"]["source"] == "imported" and c.get(base).json() == p
    for private in ("PRIVATE", p["id"], f["path"]):
        assert private not in json.dumps(shown)
    path.write_bytes(raw + b" ")
    assert c.post(DOWNLOAD, json=confirm(q, v)).status_code == 409


def test_inconsistent_raster_is_not_handed_off(monkeypatch):
    original = mrc._volume

    def swapped(*args):
        correct = original(*args)
        return correct[:1024] + correct[1028:1032] + correct[1024:1028] + correct[1032:]

    monkeypatch.setattr(mrc, "_volume", swapped)
    with pytest.raises(ValueError, match="样点顺序"):
        mrc.convert(INPUT, "difference")
