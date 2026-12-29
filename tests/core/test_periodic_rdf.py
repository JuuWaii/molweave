"""Loopback RDF API and portable replay. Only constructed inert test frames."""

import csv
import io
import json
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from threading import Event
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient

from molweave import __version__, periodic_rdf
from molweave.consent import Previews
from molweave.ensemble import rdf
from molweave.server import create_app

INSPECT, VIEW, DOWNLOAD = periodic_rdf.ACTIONS
EDITOR = "af" * 16
SECRET = "PRIVATE_XYZ_TEST user@invalid.test =1+1 <script> /home/private/out.log"
SAMPLE = "\ufeff" + (f"3\r\n{SECRET}\r\nAr 0 0 0\r\nNe -7.0D+0 0 0\r\nNe 0 0 .234567890123\r\n" * 3)


def _request(text=SAMPLE, editor=EDITOR):
    return {
        "editor": editor,
        "text": text,
        "source_sha256": sha256(text.encode()).hexdigest(),
        "source_type": "example" if text == rdf.EXAMPLE else "test",
        "center": "Ar",
        "neighbor": "Ne",
        "box": [8, 8, 8],
        "radius": 4,
        "bins": 4,
        "confirmed": True,
    }


def _open(c, body):
    response = c.post(VIEW, json=body)
    assert response.status_code == 200, response.text
    v = response.json()
    return v, dict(body, preview_id=v["preview_id"], include_coordinates=True)


def _stamps(root):
    return {
        p.relative_to(root): sha256(p.read_bytes()).digest() for p in root.rglob("*") if p.is_file()
    }


def test_local_full_replay_no_project_no_external_writes(service, tmp_path, monkeypatch):
    c, boot = service
    data = {
        "name": "PRIVATE_PLAN",
        "direction": "液相径向分布函数",
        "systems": [{"name": "惰性混合物", "format": "description"}],
    }
    project = c.post("/api/projects", json=data).json()
    assert [p["id"] for p in project["plans"]][:2] == ["md-liquid", "aimd-liquid"]
    for plan in project["plans"][:2]:
        assert not plan["ready"] and not plan["engines"]
        assert "周期径向分布" in str(plan["warnings"])
    old = c.post(f"/api/projects/{project['id']}/select", json={"plan_id": "md-liquid"})
    assert old.status_code == 200
    baseline = _stamps(tmp_path)
    monkeypatch.setattr("subprocess.Popen", lambda *_a, **_kw: pytest.fail("external command"))
    monkeypatch.setattr("socket.create_connection", lambda *_a, **_kw: pytest.fail("network"))
    inspect = c.post(INSPECT, json={"editor": EDITOR, "text": SAMPLE})
    assert inspect.headers["Cache-Control"] == "no-store"
    summary = inspect.json()
    assert summary == {
        "frames": 3,
        "atoms": 3,
        "positions": 9,
        "pairs": 9,
        "example": False,
        "source_sha256": sha256(SAMPLE.encode()).hexdigest(),
        "elements": [{"symbol": "Ar", "count": 1}, {"symbol": "Ne", "count": 2}],
    }
    view, ticket = _open(c, _request())
    assert view["expires_in"] == 600 and view["rows"][-1]["n"] == 2
    download = c.post(DOWNLOAD, json=ticket)
    assert download.headers["Cache-Control"] == "no-store"
    assert download.headers["Content-Type"] == "application/zip"
    assert download.headers["Content-Disposition"] == 'attachment; filename="MolWeave-periodic-rdf.zip"'
    with ZipFile(io.BytesIO(download.content)) as z:
        files = {name: z.read(name) for name in z.namelist()}
    assert {
        "trajectory.xyz",
        "rdf.json",
        "shells.csv",
        "rdf.svg",
        "README.txt",
        "manifest.json",
        "LICENSE",
        "NOTICE",
        "software/CITATION.cff",
    } <= files.keys()
    sums = {
        name: h
        for h, name in (row.split("  ") for row in files.pop("SHA256SUMS").decode().splitlines())
    }
    assert sums == {key: sha256(data).hexdigest() for key, data in files.items()}
    manifest = json.loads(files["manifest.json"])
    assert set(manifest["files"]) == files.keys() | {"SHA256SUMS"}
    assert manifest["version"] == __version__ and manifest["kind"] == "periodic-rdf"
    assert manifest["includes_coordinates"] is True
    assert manifest["snapshot_sha256"] == sums["trajectory.xyz"] != manifest["source_sha256"]
    assert manifest["source_sha256"] == summary["source_sha256"]
    result = json.loads(files["rdf.json"])
    assert result["snapshot_sha256"] == manifest["snapshot_sha256"]
    assert result["rows"] == view["rows"] and result["blocks"] == view["blocks"]
    assert result["method"]["shell"] == "[lo,hi)" and result["method"]["pbc"] == [True] * 3
    entries = list(csv.DictReader(io.StringIO(files["shells.csv"].decode("utf-8-sig"))))
    assert len(entries) == view["bins"] * 3
    for i, row in enumerate(entries):
        segment = (view, *view["blocks"])[i // 4]
        expected = segment["rows"][i % 4]
        assert (int(row["first_frame"]), int(row["last_frame"])) == ((1, 3), (1, 1), (2, 3))[i // 4]
        assert int(row["ordered_pairs"]) == expected["count"]
        assert float(row["g_AB"]) == expected["g"] and float(row["N_AB_lt_hi"]) == expected["n"]
    root = ET.fromstring(files["rdf.svg"])
    assert len(root.findall(".//{*}circle")) == view["bins"]
    assert "累计" in files["rdf.svg"].decode() and "分子内" in files["README.txt"].decode()
    assert b"-7.0e+0" in files["trajectory.xyz"] and b".234567890123" in files["trajectory.xyz"]
    assert all(view["preview_id"].encode() not in value for value in files.values())
    for marker in (
        EDITOR,
        "PRIVATE_XYZ_TEST",
        "@invalid.test",
        "=1+1",
        "<script>",
        "/home/private/",
        "PRIVATE_PLAN",
        project["id"],
        boot["token"],
    ):
        assert all(
            marker.encode() not in value for value in (*files.values(), json.dumps(view).encode())
        )
    replay, _ = _open(c, _request(files["trajectory.xyz"].decode()))
    assert replay["rows"] == view["rows"] and replay["blocks"] == view["blocks"]
    assert c.get("/api/projects/" + project["id"]).json() == old.json()
    assert baseline == _stamps(tmp_path)


def test_teaching_replay_and_zero_counts(service):
    c, _ = service
    s = c.post(INSPECT, json={"editor": EDITOR, "example": True}).json()
    assert (
        s["text"] == rdf.EXAMPLE
        and s["example"]
        and s["source_sha256"] == sha256(rdf.EXAMPLE.encode()).hexdigest()
    )
    body = _request(s["text"])
    v, q = _open(c, body)
    assert [r["count"] for r in v["rows"]] == [1, 2, 3, 1]
    assert c.post(VIEW, json=dict(body, source_type="md")).status_code == 422
    assert c.post(DOWNLOAD, json=q).status_code == 409
    zero, ticket = _open(c, dict(body, bins=500, radius=0.01))
    assert len(zero["rows"]) == 500 and not any(r["g"] or r["n"] for r in zero["rows"])
    with ZipFile(io.BytesIO(c.post(DOWNLOAD, json=ticket).content)) as z:
        assert "非实验" in z.read("rdf.svg").decode()
        assert "示例" in z.read("README.txt").decode() or "手工" in z.read("README.txt").decode()
        assert rdf.parse(z.read("trajectory.xyz").decode()).example
        assert len(ET.fromstring(z.read("rdf.svg")).findall(".//{*}circle")) == 500


def test_scope_and_unchanged_payload_expiry(service, monkeypatch):
    c, _ = service
    v, one = _open(c, _request())
    _, two = _open(c, _request(editor="b" * 32))
    changed = _request(SAMPLE.replace("PRIVATE", "REDACTED"))
    for bad in (
        dict(one, preview_id=two["preview_id"]),
        dict(one, editor="b" * 32),
        dict(one, preview_id=7),
        dict(one, box=[8, 9, 10]),
        dict(one, radius=3.99999999),
        dict(one, bins=5),
        dict(one, source_sha256="0" * 64),
        dict(one, text=changed["text"]),
        dict(one, **changed),
        dict(one, center="Ne"),
        dict(one, source_type="md"),
        dict(one, neighbor="Ar", center="Ne"),
    ):
        assert c.post(DOWNLOAD, json=bad).status_code == 409
    assert c.post(DOWNLOAD, json=one).status_code == 200
    for bad in (
        dict(one, confirmed=False),
        dict(one, include_coordinates=1),
        dict(one, include_coordinates=False),
        dict(one, rows=v["rows"]),
        dict(one, path="/tmp/secret"),
        _request(),
    ):
        assert c.post(DOWNLOAD, json=bad).status_code == 422
    _, new = _open(c, _request())
    assert c.post(DOWNLOAD, json=one).status_code == 409
    assert c.post(DOWNLOAD, json=two).status_code == 200
    assert c.post(INSPECT, json={"editor": EDITOR, "text": SAMPLE}).status_code == 200
    assert c.post(DOWNLOAD, json=new).status_code == 409
    monkeypatch.setattr(Previews, "TTL", -1)
    _, expired = _open(c, _request())
    assert c.post(DOWNLOAD, json=expired).status_code == 409


def test_recompute_guard_and_restarted_service(service, tmp_path, monkeypatch):
    c, _ = service
    _, ticket = _open(c, _request())
    with TestClient(
        create_app(tmp_path / "reopen"), base_url="http://127.0.0.1:8821", client=("127.0.0.1", 1892)
    ) as other:
        other.headers["X-MolWeave-Token"] = other.get("/api/bootstrap").json()["token"]
        assert other.post(DOWNLOAD, json=ticket).status_code == 409
    origin = rdf.analyze

    def changed(series, **kwargs):
        data = origin(series, **kwargs)
        data["blocks"][1]["rows"][0]["g"] += 1
        return data

    monkeypatch.setattr(rdf, "analyze", changed)
    assert c.post(DOWNLOAD, json=ticket).status_code == 409


def test_gate_and_strict_json(service):
    c, _ = service
    q = _request()
    for path in periodic_rdf.ACTIONS:
        for headers, status in [
            ({"Origin": "https://else.invalid"}, 403),
            ({"X-MolWeave-Token": ""}, 403),
            ({"Authorization": "Bearer fixture"}, 422),
            ({"X-API-Key": "testing"}, 422),
            ({"Content-Length": str(periodic_rdf.MAX_BYTES + 1)}, 413),
        ]:
            assert c.post(path, json=q, headers=headers).status_code == status
        assert c.post(path + "?x=1", json=q).status_code == 422
        assert c.post(path, content=b"{}", headers={"Content-Type": "text/plain"}).status_code == 415
    for changes in (
        {"id": "ignored"},
        {"confirmed": 1},
        {"confirmed": False},
        {"editor": "A" * 32},
        {"editor": ["abc"]},
        {"center": None},
        {"bins": True},
        {"radius": "1.3"},
        {"box": [1, 2, True]},
        {"bins": 1.0},
        {"example": True},
        {"source_type": "simulation"},
    ):
        assert c.post(VIEW, json=dict(q, **changes)).status_code == 422
    for payload in (
        {"editor": EDITOR, "example": 1},
        {"editor": EDITOR, "example": True, "text": SAMPLE},
        {"editor": EDITOR, "text": None},
        {"editor": EDITOR, "text": SAMPLE + "1"},
    ):
        assert c.post(INSPECT, json=payload).status_code == 422
    text = json.dumps(q)
    invalid = [
        b"{",
        b"\xff",
        b"null",
        b"[]" * 1024,
        b"[" * 20000 + b"]" * 20000,
        ('{"radius": 4,' + text[1:]).encode(),
        *(
            text.replace('"radius": 4', '"radius": ' + v).encode()
            for v in ("NaN", "Infinity", "4.00000000000000001", "1e99999", "2e-20000", "3" * 200)
        ),
    ]
    for raw in invalid:
        r = c.post(VIEW, content=raw, headers={"Content-Type": "application/json"})
        assert r.status_code == 422 and b"PRIVATE_XYZ_TEST" not in r.content
    r = c.post(INSPECT, json={"editor": EDITOR, "text": "a" * (rdf.MAX_BYTES + 1)})
    assert r.status_code == 413
    assert (
        c.post(INSPECT, json={"editor": EDITOR, "text": "测" * (rdf.MAX_BYTES // 3 + 1)}).status_code
        == 413
    )


def test_limit_serializes_large_work_without_blocking_other_routes(service, monkeypatch):
    c, _ = service
    started, release = Event(), Event()
    origin = rdf.analyze

    def waiting(series, **kwargs):
        started.set()
        assert release.wait(5)
        return origin(series, **kwargs)

    monkeypatch.setattr(rdf, "analyze", waiting)
    with ThreadPoolExecutor(max_workers=1) as pool:
        try:
            result = pool.submit(c.post, VIEW, json=_request())
            assert started.wait(5)
            assert c.post(INSPECT, json={"editor": "c" * 32, "text": SAMPLE}).status_code == 409
            assert c.get("/api/bootstrap").status_code == 200
        finally:
            release.set()
        assert result.result().status_code == 200
    assert c.post(INSPECT, json={"editor": EDITOR, "text": SAMPLE}).status_code == 200
