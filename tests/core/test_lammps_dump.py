"""Exercise actual loopback requests and files with invented, inert-atom data."""

import csv
import io
import json
import xml.etree.ElementTree as ET
from hashlib import sha256
from types import SimpleNamespace
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient

from molweave import __version__, periodic_rdf
from molweave.consent import Previews
from molweave.ensemble import lammps_dump as dump
from molweave.ensemble import rdf
from molweave.server import create_app

INSPECT, VIEW, DOWNLOAD = periodic_rdf.ACTIONS
EDITOR = "a7" * 16
TYPES = [{"type": 4, "symbol": "Ar"}, {"type": 9, "symbol": "Ne"}]
# An independent file without a units record. Every frame in the generated
# example is synthetic, as are these slightly perturbed Cartesian samples.
TEXT = "\ufeff" + "".join(
    f"""ITEM: TIMESTEP
{step}
ITEM: NUMBER OF ATOMS
3
ITEM: BOX BOUNDS pp pp pp
-4 3.9999999999999991
2 10
-1 7
ITEM: ATOMS type y z x id
9 3 1 {x} 154
9 3 1 -1 42
4 3 1 -3.5 17
"""
    for step, x in [(0, "2.952133355676668"), (10, "3.625"), (20, "-4.5"), (30, "2.75")]
).replace("\n", "\r\n")


def _body(**kw):
    return {
        "format": "lammps",
        "editor": EDITOR,
        "text": TEXT,
        "source_sha256": sha256(TEXT.encode()).hexdigest(),
        "source_type": "test",
        "units": "real",
        "mapping": TYPES,
        "first": 2,
        "last": 3,
        "center": "Ar",
        "neighbor": "Ne",
        "box": [8, 8, 8],
        "radius": 4,
        "bins": 4,
        "confirmed": True,
        **kw,
    }


def _preview(c, **kw):
    q = _body(**kw)
    response = c.post(VIEW, json=q)
    assert response.status_code == 200, response.text[:512]
    v = response.json()
    assert response.headers["Cache-Control"] == "no-store"
    return v, dict(q, preview_id=v["preview_id"], include_coordinates=True)


def _download(c, ticket):
    response = c.post(DOWNLOAD, json=ticket)
    assert response.status_code == 200, response.content[:300]
    assert response.headers["Content-Disposition"] == 'attachment; filename="MolWeave-periodic-rdf.zip"'
    assert response.headers["Cache-Control"] == "no-store"
    with ZipFile(io.BytesIO(response.content)) as z:
        assert not z.testzip()
        files = {key: z.read(key) for key in z.namelist()}
    hashes = {
        name: h for h, name in (row.split("  ") for row in files["SHA256SUMS"].decode().splitlines())
    }
    assert hashes == {k: sha256(v).hexdigest() for k, v in files.items() if k != "SHA256SUMS"}
    return files


def test_offline_origin_id_receipt_and_replay(service, tmp_path, monkeypatch):
    c, state = service

    def disk():
        return {p: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()}

    initial = disk()
    monkeypatch.setattr("subprocess.Popen", lambda *_a, **_kw: pytest.fail("process"))
    monkeypatch.setattr("socket.create_connection", lambda *_a, **_kw: pytest.fail("network"))
    r = c.post(INSPECT, json={"editor": EDITOR, "format": "lammps", "text": TEXT})
    assert r.status_code == 200 and r.headers["Cache-Control"] == "no-store"
    s = r.json()
    assert "text" not in s and s["units"] is None and not s["example"]
    assert s["source_sha256"] == sha256(TEXT.encode()).hexdigest()
    assert s["steps"] == [0, 10, 20, 30] and s["origin"] == [-4, 2, -1] and s["box"] == [8, 8, 8]
    assert s["rounded_box"] and s["rounded_coordinates"] == s["outside"] == 1
    assert s["frames"] == 4 and s["positions"] == 12 and s["pairs"] == 12
    v, q = _preview(c)
    assert v["frames"] == 2 and v["positions"] == 6 and v["pairs"] == 6
    assert v["dump"]["steps"] == s["steps"] and v["dump"]["first"] == 2 and v["dump"]["last"] == 3
    assert v["source_sha256"] == s["source_sha256"] and v["format"] == "lammps"
    assert [r["count"] for r in v["rows"]] == [1, 1, 2, 0]
    assert "舍入" in "".join(v["notes"])
    files = _download(c, q)
    manifest = json.loads(files["manifest.json"])
    assert manifest["kind"] == "periodic-rdf" and manifest["format"] == "lammps"
    assert set(files) == set(manifest["files"])
    assert manifest["version"] == __version__ and manifest["first"] == 2 and manifest["last"] == 3
    assert manifest["includes_coordinates"] and manifest["source_type"] == "test"
    data = json.loads(files["rdf.json"])
    d = json.loads(files["dump.json"])
    assert d["atoms_in_xyz_order"] == [
        {"row": 1, "id": 17, "type": 4},
        {"row": 2, "id": 42, "type": 9},
        {"row": 3, "id": 154, "type": 9},
    ]
    assert d["mapping"] == TYPES and d["declared_units"] is None and d["units"] == "real"
    assert d["columns"] == ["type", "y", "z", "x", "id"] and d["conversion"] == "x y z"
    assert d["bounds_as_printed"][0] == ["-4", "3.9999999999999991"] and d["rounded_box"]
    assert d["steps"] == [0, 10, 20, 30] and d["selected_steps"] == [10, 20]
    assert (
        d["source_sha256"] == manifest["source_sha256"] == data["source_sha256"] == s["source_sha256"]
    )
    assert all(d[k] == value for k, value in data["dump"].items())
    xyz = files["trajectory.xyz"]
    assert (
        d["xyz_sha256"]
        == manifest["snapshot_sha256"]
        == data["snapshot_sha256"]
        == sha256(xyz).hexdigest()
    )
    assert (
        xyz == b"3\n\nAr -3.5 3 1\nNe -1 3 1\nNe 3.625 3 1\n3\n\nAr -3.5 3 1\nNe -1 3 1\nNe -4.5 3 1\n"
    )
    rows = list(csv.DictReader(io.StringIO(files["shells.csv"].decode("utf-8-sig"))))
    assert len(rows) == 12 and [int(r["ordered_pairs"]) for r in rows[:4]] == [1, 1, 2, 0]
    assert [
        tuple(
            int(row[k]) for k in ("source_first_frame", "source_last_frame", "first_step", "last_step")
        )
        for row in rows[::4]
    ] == [(2, 3, 10, 20), (2, 2, 10, 10), (3, 3, 20, 20)]
    assert "原帧 2–3" in "".join(ET.fromstring(files["rdf.svg"]).itertext())
    readme = files["README.txt"].decode()
    assert "10–20" in readme and "4 → Ar" in readme and "dump.json" in readme
    for private in [
        str(tmp_path),
        state["token"],
        q["preview_id"],
        EDITOR,
        "2.952133355676668",
        "ITEM: TIMESTEP",
        "preview_id",
    ]:
        assert all(private.encode() not in value for value in files.values())
    xyz_body = {
        k: q[k]
        for k in ("editor", "source_type", "center", "neighbor", "box", "radius", "bins", "confirmed")
    }
    xyz_body.update(text=xyz.decode(), source_sha256=d["xyz_sha256"])
    replay = c.post(VIEW, json=xyz_body).json()
    assert replay["rows"] == v["rows"] == data["rows"]
    assert replay["blocks"] == v["blocks"] == data["blocks"]
    assert "dump" not in replay and "format" not in replay
    assert c.post(DOWNLOAD, json=q).status_code == 409
    assert initial == disk()


def test_scaled_example_skip_step_zero(service):
    c, _ = service
    s = c.post(INSPECT, json={"editor": EDITOR, "format": "lammps", "example": True}).json()
    assert s["text"] == dump.EXAMPLE and s["units"] == "metal" and s["steps"][0] == 0
    assert s["scaled"] and s["example"]
    options = {
        "text": s["text"],
        "source_type": "example",
        "source_sha256": s["source_sha256"],
        "units": "metal",
        "last": 4,
    }
    full, _ = _preview(c, first=1, **options)
    cut, q = _preview(c, first=2, **options)
    assert [r["count"] for r in full["rows"]] == [1, 2, 3, 1]
    assert [r["count"] for r in cut["rows"]] == [1, 1, 3, 0]
    files = _download(c, q)
    receipt = json.loads(files["dump.json"])
    assert receipt["declared_units"] == "metal" and receipt["units_header_frames"] == [1]
    assert receipt["conversion"] == "lo + scaled*(hi-lo)" and receipt["selected_steps"] == [
        100,
        200,
        300,
    ]
    assert len(rdf.parse(files["trajectory.xyz"].decode()).frames) == 3
    assert "手工教学" in files["README.txt"].decode()


def test_editor_and_selection_binding(service, tmp_path, monkeypatch):
    c, _ = service
    v, q = _preview(c)
    second = "f" * 32
    _, other = _preview(c, editor=second)
    changed = TEXT.replace("2.952133355676668", "2.987654321012345")
    for patch in [
        {"editor": second},
        {"preview_id": other["preview_id"]},
        {"first": 1},
        {"last": 4},
        {"units": "metal"},
        {"source_type": "md"},
        {"center": "Ne"},
        {"bins": 3},
        {"radius": 3},
        {"source_sha256": "a" * 64},
        {"text": changed},
        {"mapping": [{"type": 4, "symbol": "Ne"}, {"type": 9, "symbol": "Ar"}]},
        {"text": changed, "source_sha256": sha256(changed.encode()).hexdigest()},
    ]:
        assert c.post(DOWNLOAD, json=dict(q, **patch)).status_code == 409
    assert c.post(DOWNLOAD, json=q).status_code == 200
    with TestClient(
        create_app(tmp_path / "restart"), base_url="http://127.0.0.1:8871", client=("127.0.0.1", 7322)
    ) as other_service:
        other_service.headers["X-MolWeave-Token"] = other_service.get("/api/bootstrap").json()["token"]
        assert other_service.post(DOWNLOAD, json=q).status_code == 409
    original = dump.Dump.receipt
    monkeypatch.setattr(dump.Dump, "receipt", lambda obj: dict(original(obj), units_header_frames=[12]))
    assert c.post(DOWNLOAD, json=q).status_code == 409
    monkeypatch.setattr(dump.Dump, "receipt", original)
    _, new = _preview(c)
    assert c.post(DOWNLOAD, json=q).status_code == 409
    assert c.post(DOWNLOAD, json=other).status_code == 200
    invalid = c.post(
        INSPECT, json={"editor": EDITOR, "format": "lammps", "text": TEXT + "# PRIVATE_PATH"}
    )
    assert invalid.status_code == 422 and "PRIVATE_PATH" not in invalid.text
    assert c.post(DOWNLOAD, json=new).status_code == 409
    assert v["expires_in"] == 600
    monkeypatch.setattr(Previews, "TTL", -1)
    _, expired = _preview(c)
    assert c.post(DOWNLOAD, json=expired).status_code == 409


def test_no_credential_or_extra_fields_and_actions_are_explicit(service, monkeypatch):
    c, _ = service
    _, q = _preview(c)
    for key in [
        "format",
        "units",
        "first",
        "last",
        "mapping",
        "confirmed",
        "box",
        "preview_id",
        "include_coordinates",
    ]:
        assert c.post(DOWNLOAD, json={k: v for k, v in q.items() if k != key}).status_code == 422
    for patch in [
        {"format": "dump"},
        {"format": True},
        {"confirmed": 1},
        {"include_coordinates": False},
        {"include_coordinates": "true"},
        {"mapping": [dict(TYPES[0], note="PRIVATE_TEXT"), TYPES[1]]},
        {"path": "PRIVATE_PATH"},
        {"project_id": "other"},
        {"summary": {}},
        {"steps": [1, 2]},
        {"mapping": {}},
        {"first": True},
        {"last": 3.0},
        {"units": None},
        {"text": rdf.EXAMPLE},
        {"source_type": "example"},
        {"text": TEXT.replace("3.625", "2.875 PRIVATE_TEXT")},
        {"box": [8, 8, "8"]},
    ]:
        failure = c.post(DOWNLOAD, json=dict(q, **patch))
        assert failure.status_code == 422 and "PRIVATE" not in failure.text
    for h in [{"X-API-Key": "dummy"}, {"Authorization": "Test"}, {"Origin": "https://example.invalid"}]:
        assert c.post(DOWNLOAD, json=q, headers=h).status_code in (403, 422)
    duplicate = json.dumps(q).replace('"type": 4', '"type": 8, "type": 4')
    assert (
        c.post(DOWNLOAD, content=duplicate, headers={"content-type": "application/json"}).status_code
        == 422
    )
    monkeypatch.setattr(rdf, "MAX_BYTES", len(TEXT.encode()) - 1)
    assert c.post(INSPECT, json={"editor": EDITOR, "format": "lammps", "text": TEXT}).status_code == 413


def test_expiration_during_generation_refuses_file(service, monkeypatch):
    c, _ = service
    _, ticket = _preview(c)
    original = periodic_rdf.archive

    def expire(*args):
        content = original(*args)
        monkeypatch.setattr("molweave.consent.time", SimpleNamespace(monotonic=lambda: 1e12))
        return content

    monkeypatch.setattr(periodic_rdf, "archive", expire)
    assert c.post(DOWNLOAD, json=ticket).status_code == 409
