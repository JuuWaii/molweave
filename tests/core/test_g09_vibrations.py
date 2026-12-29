"""Loopback, session and portable export checks on invented records only."""

import base64
import csv
import io
import json
import math
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from threading import Event
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient

from molweave import __version__
from molweave import g09_vibrations as g09
from molweave.consent import Previews
from molweave.server import create_app
from tests.compute.test_g09_vibrations import linear

VIEW, DOWNLOAD, VERIFY = g09.ACTIONS


def _file(data):
    return {"content_base64": base64.b64encode(data).decode()}


def _open(c, payload):
    r = c.post(VIEW, json=payload)
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
    v = r.json()
    return v, dict(payload, preview_id=v["preview_id"], source_sha256=v["source_sha256"], mode_index=1)


def _stamps(root):
    return {
        p.relative_to(root): sha256(p.read_bytes()).hexdigest() for p in root.rglob("*") if p.is_file()
    }


def test_local_standalone_never_saves_or_runs(service, tmp_path, monkeypatch):
    c, boot = service
    example = next(ex for ex in boot["examples"] if ex["name"] == "线性二氧化碳")
    old = c.post("/api/projects", json={k: example[k] for k in ("name", "direction", "systems")})
    assert old.status_code == 200
    pid = old.json()["id"]
    p = c.post("/api/projects/" + pid + "/select", json={"plan_id": "xtb-gfn2"}).json()
    before = _stamps(tmp_path)
    monkeypatch.setattr("subprocess.Popen", lambda *_a, **_kw: pytest.fail("external command"))
    monkeypatch.setattr("socket.create_connection", lambda *_a, **_kw: pytest.fail("network"))
    title = b"PRIVATE_TITLE =FORMULA() @secret <script>evil()</script> /private/role-secret user@invalid.test"
    data = linear().replace(b"SYNTHETIC STRUCTURE", title).replace(b"\n", b"\r\n")
    v, ticket = _open(c, _file(data))
    assert not v["example"] and v["source_sha256"] == sha256(data).hexdigest()
    assert v["version"] == __version__ and v["expires_in"] == 600
    forbidden = [
        b"PRIVATE_TITLE",
        b"@secret",
        b"<script>",
        b"/private/",
        b"@invalid.test",
        b"Entering Gaussian",
        pid.encode(),
        boot["token"].encode(),
    ]
    assert not any(x in json.dumps(v).encode() for x in forbidden)
    assert "project_id" not in v and "content_base64" not in v
    for index in (1, 3, 4):
        response = c.post(DOWNLOAD, json=dict(ticket, mode_index=index))
        assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
        assert response.headers["content-type"] == "application/zip"
        assert (
            response.headers["content-disposition"]
            == 'attachment; filename="MolWeave-G09-vibrations.zip"'
        )
        with ZipFile(io.BytesIO(response.content)) as z:
            names = z.namelist()
            assert len(names) == len(set(names)) and z.testzip() is None
            assert all(
                not name.endswith((".log", ".out", ".tcl", ".sh")) and ".." not in name
                for name in names
            )
            assert {"NOTICE", "LICENSE", "software/CITATION.cff", "software/ATTRIBUTION.txt"} <= set(
                names
            )
            meta = json.loads(z.read("manifest.json"))
            assert meta["files"] == sorted(names)
            assert (meta["kind"], meta["mode_index"], meta["example"]) == (
                "gaussian09-vibrations",
                index,
                False,
            )
            assert meta["source_sha256"] == sha256(data).hexdigest()
            checked = set()
            for line in z.read("SHA256SUMS").decode().splitlines():
                digest, name = line.split("  ")
                artifact = z.read(name)
                assert sha256(artifact).hexdigest() == digest
                assert not any(
                    t in artifact
                    for t in [*forbidden, v["preview_id"].encode(), ticket["content_base64"].encode()]
                )
                checked.add(name)
            assert checked == set(names) - {"SHA256SUMS"}
            rows = json.loads(z.read("vibrations.json"))
            assert rows["mode_index"] == index and rows["modes"] == v["modes"]
            assert (
                not {"preview_id", "expires_in", "project_id", "updated_at", "content_base64"}
                & rows.keys()
            )
            assert z.read("standard.xyz").decode() == v["xyz"]
            assert b"VMD" in z.read("README.txt")
            spec = ET.fromstring(z.read("spectrum.svg"))
            assert not any(
                t.tag.endswith(("script", "foreignObject", "image", "a")) for t in spec.iter()
            )
            modes = list(csv.DictReader(z.read("modes.csv").decode("utf-8-sig").splitlines()))
            assert len(modes) == 4 and [int(r["mode"]) for r in modes] == [1, 2, 3, 4]
            assert [float(r["ir_km_mol"]) for r in modes] == [5, 2, 0, 991]
            assert all(row["raman_a4_amu"] == "" for row in modes)
            points = list(csv.DictReader(z.read("displacements.csv").decode("utf-8-sig").splitlines()))
            assert len(points) == 12
            for j, row in enumerate(points):
                i, a = divmod(j, 3)
                m = v["modes"][i]
                assert (int(row["mode"]), int(row["atom"]), row["element"]) == (
                    i + 1,
                    a + 1,
                    v["elements"][a],
                )
                assert int(row["displacement_line"]) == m["first_atom_line"] + a
                assert [float(row[k]) for k in ("dx", "dy", "dz")] == m["displacements"][a]
            trajectory = z.read("mode.xyz").decode().splitlines()
            assert len(trajectory) == 24 * 5
            basis = v["modes"][index - 1]["displacements"]
            peak = max(math.hypot(*v) for v in basis)
            for k in range(24):
                assert trajectory[5 * k] == "3" and f"mode {index} " in trajectory[5 * k + 1]
                for j, row in enumerate(trajectory[k * 5 + 2 : k * 5 + 5]):
                    assert row.split()[0] == v["elements"][j]
                    vec = list(map(float, row.split()[1:]))
                    center = [0.0, 0.0, (j - 1) * 1.16]
                    wanted = [
                        x + math.sin(math.tau * k / 24) * 0.35 * u / peak
                        for x, u in zip(center, basis[j], strict=True)
                    ]
                    assert vec == pytest.approx(wanted, abs=5.1e-10)
    assert c.get("/api/projects/" + pid).json() == p
    assert _stamps(tmp_path) == before


def test_synthetic_label_and_zero_table(service):
    c, _ = service
    v, q = _open(c, {"example": True})
    assert v["example"] and v["has_raman"] and v["mode_count"] == 3
    assert [m["frequency_cm1"] for m in v["modes"]] == [1600, 3650, 3653]
    assert "合成" in v["warnings"][0]
    with ZipFile(io.BytesIO(c.post(DOWNLOAD, json=q).content)) as z:
        assert json.loads(z.read("manifest.json"))["example"]
        assert "合成" in z.read("README.txt").decode()
        assert "合成" in z.read("spectrum.svg").decode()
        assert "SYNTHETIC" in z.read("mode.xyz").decode()
        assert len(z.read("mode.xyz").splitlines()) == 120
    zero, ticket = _open(c, _file(linear(freq=(-30, 0, 2, 3), ir=(9, 10, 0, 0))))
    assert zero["negative_count"] == 1 and zero["low_count"] == 4
    with ZipFile(io.BytesIO(c.post(DOWNLOAD, json=ticket).content)) as z:
        svg = z.read("spectrum.svg").decode()
        assert "无正波数的非零打印值" in svg and "<circle" in svg
        assert "nan" not in svg.lower() and "IR 9.0000" in svg
        assert "-30.0" in z.read("modes.csv").decode()


def test_no_requests_with_extra_context_or_unauthorized_fields(service):
    c, boot = service
    doc = _file(linear())
    for payload in (
        None,
        False,
        [],
        {},
        {"example": False},
        {"example": 1},
        dict(doc, example=True),
        dict(doc, pid="private"),
        dict(doc, filename="my.log"),
        dict(doc, mode_index=2),
        dict(doc, token=boot["token"]),
        {"content_base64": 123},
        {"content_base64": ""},
        {"content_base64": "invalid//"},
        _file(b"\x00"),
        _file(b"CRASH /private/secret"),
    ):
        response = (
            c.post(VIEW, json=payload)
            if payload is not None
            else c.post(VIEW, content="null", headers={"Content-Type": "application/json"})
        )
        assert response.status_code == 422
        assert b"private" not in response.content
    for key, value in [("authorization", "Bearer FICTIONAL"), ("x-api-key", "never-used")]:
        assert c.post(VIEW, json=doc, headers={key: value}).status_code == 422
    assert c.post(VIEW + "?unsafe=1", json=doc).status_code == 422
    assert c.post(VIEW, json=doc, headers={"origin": "https://invalid.test"}).status_code == 403
    assert c.post(VIEW, json=doc, headers={"X-MolWeave-Token": "stale"}).status_code == 403
    assert c.post(VIEW, content=linear(), headers={"Content-Type": "text/plain"}).status_code == 415
    assert c.post(VIEW, json=doc, headers={"Content-Encoding": "gzip"}).status_code == 400
    for body in (
        b'{"example":true,"example":true}',
        b'{"example":NaN}',
        b"\xff",
        b"[" * 2000 + b"]" * 2000,
    ):
        assert (
            c.post(VIEW, content=body, headers={"Content-Type": "application/json"}).status_code == 422
        )
    assert c.post(VIEW, json=_file(b"x" * (g09.parser.MAX_FILE + 1))).status_code == 413
    assert (
        c.post(
            VIEW, content=b" " * (g09.MAX_BYTES + 1), headers={"Content-Type": "application/json"}
        ).status_code
        == 413
    )


def test_ir_verify_no_curve_no_download(service, tmp_path, monkeypatch):
    c, _ = service
    before = _stamps(tmp_path)
    monkeypatch.setattr(g09, "download", lambda *_: pytest.fail("created ZIP"))
    raw = linear()
    v, q = _open(c, _file(raw))
    example, demo = _open(c, {"example": True})
    for payload in (q, demo):
        assert c.post(VERIFY, json=payload).status_code == 422
        del payload["mode_index"]
        for _ in range(2):
            r = c.post(VERIFY, json=payload)
            assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
            assert r.json() == {
                "ok": True,
                "source_sha256": payload["source_sha256"],
                "preview_id": payload["preview_id"],
            }
        for field in ("curve", "marks", "filename", "y_unit", "project_id"):
            bad = c.post(VERIFY, json=dict(payload, **{field: "PRIVATE"}))
            assert bad.status_code == 422 and b"PRIVATE" not in bad.content
    for bad in (
        dict(q, preview_id=example["preview_id"]),
        dict(demo, source_sha256=v["source_sha256"]),
        dict(q, **_file(raw.replace(b"\n", b"\r\n"))),
    ):
        assert c.post(VERIFY, json=bad).status_code == 409
    assert c.post(VERIFY, json=q, headers={"authorization": "unsupported"}).status_code == 422
    assert c.post(VERIFY, json=q, headers={"X-MolWeave-Token": "bad"}).status_code == 403
    assert c.post(VERIFY + "?extra=1", json=q).status_code == 422
    assert c.post(VERIFY, json={"content_base64": "x" * (g09.MAX_BYTES + 1)}).status_code == 413
    monkeypatch.setattr(Previews, "TTL", -1)
    _, expired = _open(c, _file(raw))
    del expired["mode_index"]
    assert c.post(VERIFY, json=expired).status_code == 409
    monkeypatch.setattr(
        g09.parser, "parse", lambda _data: (_ for _ in ()).throw(ValueError("incomplete"))
    )
    assert c.post(VERIFY, json=q).status_code == 422
    assert _stamps(tmp_path) == before


def test_source_and_mode_expiry_cannot_swap(service, monkeypatch):
    c, _ = service
    raw = linear()
    v, q = _open(c, _file(raw))
    v2, _ = _open(c, _file(raw.replace(b"\n", b"\r\n")))
    v3, _ = _open(c, {"example": True})
    assert v2["source_sha256"] != v["source_sha256"]
    for bad in (0, 5, False, 1.0, "1", None, [1], {"mode": 1}):
        assert c.post(DOWNLOAD, json=dict(q, mode_index=bad)).status_code == 422
    for wrong in (
        dict(q, source_sha256=v2["source_sha256"]),
        dict(q, preview_id=v2["preview_id"]),
        dict(q, preview_id=v3["preview_id"]),
        dict(q, **_file(raw + b"\n")),
        dict(q, preview_id=1),
    ):
        assert c.post(DOWNLOAD, json=wrong).status_code == 409
    assert c.post(DOWNLOAD, json=dict(q, xyz=v["xyz"])).status_code == 422
    assert c.post(DOWNLOAD, json=dict(q, modes=v["modes"])).status_code == 422
    assert c.post(DOWNLOAD, json=dict(q, example=True)).status_code == 422
    assert c.post(DOWNLOAD, json=_file(raw)).status_code == 422
    assert c.post(DOWNLOAD, json=q).status_code == 200
    monkeypatch.setattr(Previews, "TTL", -1)
    _, expired = _open(c, _file(raw))
    assert c.post(DOWNLOAD, json=expired).status_code == 409
    monkeypatch.setattr(g09.parser, "parse", lambda _data: (_ for _ in ()).throw(ValueError("不完整")))
    assert c.post(DOWNLOAD, json=q).status_code == 422


def test_new_session_and_concurrent_read_limit(service, tmp_path, monkeypatch):
    c, _ = service
    _, q = _open(c, _file(linear()))
    with TestClient(
        create_app(tmp_path / "isolated"), base_url="http://127.0.0.1:8881", client=("127.0.0.1", 12345)
    ) as other:
        other.headers["X-MolWeave-Token"] = other.get("/api/bootstrap").json()["token"]
        assert other.post(DOWNLOAD, json=q).status_code == 409
    origin = g09.parser.parse
    events = [Event(), Event()]
    release = Event()

    def busy(data):
        events[int(data == g09._EXAMPLE)].set()
        assert release.wait(10)
        return origin(data)

    monkeypatch.setattr(g09.parser, "parse", busy)
    with ThreadPoolExecutor(max_workers=2) as pool:
        try:
            file = pool.submit(c.post, VIEW, json=_file(linear()))
            demo = pool.submit(c.post, VIEW, json={"example": True})
            assert all(e.wait(5) for e in events)
            assert c.post(VIEW, json={"example": True}).status_code == 409
        finally:
            release.set()
        assert file.result().json()["mode_count"] == 4 and demo.result().json()["mode_count"] == 3
    assert c.post(DOWNLOAD, json=q).status_code == 200
