"""Read-only MSD API. All inputs are invented, never external trajectory files."""

import csv
import io
import json
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from threading import Event
from types import SimpleNamespace
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient

from molweave import __version__, lammps_msd, msd_export
from molweave.ensemble import msd, rdf
from molweave.server import create_app

INSPECT, VIEW, DOWNLOAD = lammps_msd.ACTIONS
EDITOR = "ec" * 16
WALK = msd.EXAMPLES["walk"]
FILE = "\ufeff" + WALK.removeprefix("ITEM: UNITS\nmetal\n").replace(" 92 ", " 92461235 ").replace(
    "-3.5", "-3.54859207831"
).replace("\n", "\r\n")


def _inspect(client, editor=EDITOR, **source):
    query = {"editor": editor, **(source or {"text": FILE})}
    r = client.post(INSPECT, json=query)
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store", r.text[:200]
    s = r.json()
    assert s["editor"] == editor and s["version"] == __version__ and s["expires_in"] == 600
    assert "rows" not in s and "text" not in s
    return s, dict(
        query,
        source_sha256=s["source_sha256"],
        inspect_id=s["inspect_id"],
        confirmed=True,
        units="metal",
        timestep="0.002",
        first=1,
        last=4,
        atom_type=4,
    )


def _preview(client, q):
    r = client.post(VIEW, json=q)
    assert r.status_code == 200, r.text[:300]
    view = r.json()
    assert view["expires_in"] == 600 and view["editor"] == q["editor"]
    return view, dict(q, preview_id=view["preview_id"], confirm_export=True)


def _state(root):
    return {
        p.relative_to(root): sha256(p.read_bytes()).digest() for p in root.rglob("*") if p.is_file()
    }


def test_local_read_only_and_complete_export(service, tmp_path, monkeypatch):
    client, boot = service
    project = client.post(
        "/api/projects",
        json={
            "name": "private-draft-msd",
            "direction": "液相径向分布函数",
            "systems": [{"name": "惰性混合物", "format": "description"}],
        },
    ).json()
    for plan in project["plans"][:2]:
        assert "LAMMPS 均方位移" in str(plan["warnings"])
        assert not plan["ready"] and not plan["engines"]
    before = _state(tmp_path)
    monkeypatch.setattr("subprocess.Popen", lambda *_a, **_kw: pytest.fail("external process"))
    monkeypatch.setattr("socket.create_connection", lambda *_a, **_kw: pytest.fail("network"))
    s, q = _inspect(client)
    assert s["units"] is None and s["source_sha256"] == sha256(FILE.encode()).hexdigest()
    assert not s["example"] and s["steps"] == [100, 110, 120, 130]
    v, download = _preview(client, dict(q, units="real", timestep="2e0", first=2))
    assert v["declared_units"] is None and v["frame_ps"] == 0.02
    assert v["rows"][0]["step"] == 110 and len(v["rows"]) == 3 and v["rows"][-1]["step"] == 130
    r = client.post(DOWNLOAD, json=download)
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
    assert r.headers["content-disposition"] == 'attachment; filename="MolWeave-LAMMPS-MSD.zip"'
    with ZipFile(io.BytesIO(r.content)) as z:
        assert z.testzip() is None
        files = {name: z.read(name) for name in z.namelist()}
        assert len(z.namelist()) == len(files)
    sums = {
        name: digest
        for digest, name in (line.split("  ") for line in files.pop("SHA256SUMS").decode().splitlines())
    }
    assert sums == {k: sha256(b).hexdigest() for k, b in files.items()}
    manifest = json.loads(files["manifest.json"])
    assert manifest["kind"] == "lammps-msd" and not manifest["coordinates_included"]
    assert manifest["source_sha256"] == s["source_sha256"] and manifest["version"] == __version__
    assert set(manifest["files"]) == files.keys() | {"SHA256SUMS"}
    assert {"software/CITATION.cff", "NOTICE", "LICENSE", "README.txt"} <= files.keys()
    info = json.loads(files["msd.json"])
    assert info["rows"] == v["rows"] and info["quantities"]["timestep"] == "fs"
    assert info["references"] and not info["method"]["com_removed"]
    assert {"origin", "inspect_id", "preview_id", "editor", "text", "expires_in"}.isdisjoint(info)
    rows = list(csv.DictReader(io.StringIO(files["msd.csv"].decode("utf-8-sig"))))
    assert len(rows) == 3
    for i, row in enumerate(rows):
        expected = info["rows"][i]
        for field in ("lag", "delta_steps", "frame", "step", "pairs", "origins"):
            assert int(row[field]) == expected[field]
        assert float(row["time_ps"]) == expected["time_ps"]
        for key in ("single", "window"):
            for axis in ("x", "y", "z", "total"):
                assert float(row[f"{key}_{axis}_a2"]) == expected[key][axis]
    chart = ET.fromstring(files["msd.svg"])
    assert len(chart.findall(".//{*}polyline")) == 8
    assert len(chart.findall(".//{*}circle")) == 8 * len(rows)
    tick_text = {el.text for el in chart.findall(".//{*}text")}
    assert {"0", "0.02", "0.04"} <= tick_text and "0.01" not in tick_text
    for line in chart.findall(".//{*}polyline"):
        assert len(line.attrib["points"].split()) == len(rows)
    assert all(
        word in "".join(chart.itertext())
        for word in ("均方位移", "窗口", "首帧", "ps", "Å²", "110", "130")
    )
    assert "average yes" in files["README.txt"].decode()
    for marker in (
        "92461235",
        "-3.54859207831",
        "ITEM:",
        str(tmp_path),
        boot["token"],
        EDITOR,
        "private-draft-msd",
        project["id"],
        q["inspect_id"],
        download["preview_id"],
    ):
        assert not any(marker.encode() in b for b in files.values())
    assert _state(tmp_path) == before
    assert client.get("/api/projects/" + project["id"]).json() == project


def test_bind_source_editor_and_every_setting(service, tmp_path, monkeypatch):
    c, _ = service
    s, q = _inspect(c)
    _, ticket = _preview(c, q)
    _, q2 = _inspect(c, "ab" * 16)
    _, second = _preview(c, q2)
    changed = FILE.replace("92461235", "19107")
    for patch in (
        {"first": 2},
        {"last": 3},
        {"atom_type": 9},
        {"atom_type": None},
        {"units": "real"},
        {"timestep": "2e-3"},
        {"editor": q2["editor"]},
        {"inspect_id": q2["inspect_id"]},
        {"preview_id": second["preview_id"]},
        {"source_sha256": "0" * 64},
        {"text": changed},
        {"text": changed, "source_sha256": sha256(changed.encode()).hexdigest()},
    ):
        assert c.post(DOWNLOAD, json=ticket | patch).status_code == 409, patch.keys()
    assert c.post(VIEW, json=dict(q, editor=q2["editor"])).status_code == 409
    # Same bytes, source switch from internal lesson to file is not authorized.
    _, teaching = _inspect(c, "cf" * 16, example="walk")
    switched = {k: v for k, v in teaching.items() if k != "example"} | {"text": WALK}
    assert c.post(VIEW, json=switched).status_code == 409
    assert c.post(DOWNLOAD, json=ticket).status_code == 200
    original = msd.analyze

    def mismatch(*args, **kwargs):
        v = original(*args, **kwargs)
        v["rows"][1]["single"]["x"] += 0.01
        return v

    with monkeypatch.context() as m:
        m.setattr(msd, "analyze", mismatch)
        assert c.post(DOWNLOAD, json=ticket).status_code == 409
    _, new = _preview(c, dict(q, atom_type=9))
    assert c.post(DOWNLOAD, json=ticket).status_code == 409
    assert c.post(DOWNLOAD, json=new).status_code == 200
    assert c.post(INSPECT, json={"editor": EDITOR, "example": "wrapped"}).status_code == 422
    assert c.post(DOWNLOAD, json=new).status_code == 409
    assert c.post(VIEW, json=q).status_code == 409
    assert c.post(DOWNLOAD, json=second).status_code == 200
    with TestClient(
        create_app(tmp_path / "restart"), base_url="http://127.0.0.1:8513", client=("127.0.0.1", 8111)
    ) as fresh:
        fresh.headers["X-MolWeave-Token"] = fresh.get("/api/bootstrap").json()["token"]
        assert fresh.post(VIEW, json=q2).status_code == 409
        assert fresh.post(DOWNLOAD, json=second).status_code == 409
    assert s["source_sha256"] == q2["source_sha256"]


def test_expiry_during_work_and_during_download(service, monkeypatch):
    c, _ = service
    _, q = _inspect(c)
    real = msd.analyze

    def expire(*args, **kw):
        rows = real(*args, **kw)
        monkeypatch.setattr("molweave.consent.time", SimpleNamespace(monotonic=lambda: 1e11))
        return rows

    monkeypatch.setattr(msd, "analyze", expire)
    assert c.post(VIEW, json=q).status_code == 409
    monkeypatch.setattr(msd, "analyze", real)
    _, q = _inspect(c)
    _, ticket = _preview(c, q)
    original = msd_export.archive

    def late(*args, **kw):
        data = original(*args, **kw)
        monkeypatch.setattr("molweave.consent.time", SimpleNamespace(monotonic=lambda: 1e12))
        return data

    monkeypatch.setattr(msd_export, "archive", late)
    assert c.post(DOWNLOAD, json=ticket).status_code == 409
    assert c.post(VIEW, json=q).status_code == 409


def test_guard_limits_permissions_and_strict_payload(service, monkeypatch):
    c, _ = service
    source = {"editor": EDITOR, "example": "walk"}
    _, q = _inspect(c, example="walk")
    for path in lammps_msd.ACTIONS:
        for h, code in [
            ({"Origin": "https://other.invalid"}, 403),
            ({"X-MolWeave-Token": "invalid"}, 403),
            ({"Authorization": "dummy"}, 422),
            ({"X-API-Key": "dummy"}, 422),
            ({"Content-Length": str(lammps_msd.MAX_BYTES + 1)}, 413),
        ]:
            assert c.post(path, json=q, headers=h).status_code == code
        assert c.post(path + "?file=secret", json=q).status_code == 422
        assert c.post(path, content=b"{}", headers={"Content-Type": "text/plain"}).status_code == 415
        assert c.post(path, json=dict(q, path="PRIVATE_PATH")).status_code == 422
    for extra in (
        {"editor": True},
        {"example": False},
        {"text": FILE},
        {"editor": "invalid"},
        {"path": "PRIVATE_PATH"},
    ):
        fail = c.post(INSPECT, json=source | extra)
        assert fail.status_code == 422 and "PRIVATE_PATH" not in fail.text
    for data in (
        b"\xff",
        b"[" * 3000,
        b'{"text":NaN}',
        json.dumps(q).replace('"first": 1', '"first": 2, "first": 1').encode(),
    ):
        assert (
            c.post(VIEW, content=data, headers={"Content-Type": "application/json"}).status_code == 422
        )
    for k in q:
        assert c.post(VIEW, json={name: v for name, v in q.items() if name != k}).status_code == 422
    for change in (
        {"first": True},
        {"last": 4.0},
        {"confirmed": 1},
        {"confirmed": False},
        {"units": "real"},
        {"timestep": 0.002},
        {"atom_type": False},
        {"atom_type": 13},
    ):
        assert c.post(VIEW, json=q | change).status_code == 422
    with monkeypatch.context() as m:
        m.setattr(msd, "MAX_PAIRS", 5)
        fail = c.post(VIEW, json=q)
        assert fail.status_code == 409  # the summary changed along with the budget
        _, capped = _inspect(c, example="walk")
        assert c.post(VIEW, json=capped).status_code == 413
        assert c.post(VIEW, json=dict(capped, first=2)).status_code == 200
    _, q = _inspect(c, example="walk")
    _, ticket = _preview(c, q)
    for changes in (
        {"confirm_export": 1},
        {"confirm_export": False},
        {"confirmed": 0},
        {"include_coordinates": True},
    ):
        assert c.post(DOWNLOAD, json=ticket | changes).status_code == 422
    assert c.post(DOWNLOAD, json=ticket).status_code == 200
    with monkeypatch.context() as m:
        m.setattr(rdf, "MAX_BYTES", len(FILE.encode()) - 1)
        assert c.post(INSPECT, json={"editor": EDITOR, "text": FILE}).status_code == 413
    rejected = c.post(
        INSPECT, json={"editor": EDITOR, "text": FILE + "private@invalid.test /home/private <script>"}
    )
    assert rejected.status_code == 422 and "private" not in rejected.text
    assert c.post(INSPECT, json=source).status_code == 200


def test_bounded_memory_slot_does_not_lock_other_tools(service, monkeypatch):
    c, _ = service
    _, q = _inspect(c)
    entered, release = Event(), Event()
    original = msd.analyze

    def pause(*args, **kw):
        entered.set()
        assert release.wait(10)
        return original(*args, **kw)

    monkeypatch.setattr(msd, "analyze", pause)
    with ThreadPoolExecutor(max_workers=1) as pool:
        try:
            pending = pool.submit(c.post, VIEW, json=q)
            assert entered.wait(5)
            assert c.post(INSPECT, json={"editor": EDITOR, "example": "walk"}).status_code == 409
            assert c.get("/api/bootstrap").status_code == 200
        finally:
            release.set()
        assert pending.result().status_code == 200
    assert c.post(INSPECT, json={"editor": EDITOR, "example": "walk"}).status_code == 200
