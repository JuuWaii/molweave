"""Exercise the isolated reader through the real service with invented text."""

import base64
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

from molweave import __version__
from molweave import g09_optimization as reader
from molweave.consent import Previews
from molweave.server import create_app
from tests.compute.test_g09_optimization import DONE, job

VIEW, DOWNLOAD = reader.ACTIONS


def _file(data):
    return {"content_base64": base64.b64encode(data).decode("ascii")}


def _inspect(c, source):
    response = c.post(VIEW, json=source)
    assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
    v = response.json()
    assert v["version"] == __version__
    return v, dict(
        source,
        preview_id=v["preview_id"],
        source_sha256=v["source_sha256"],
        step_index=1,
        confirm_coordinates=True,
    )


def _verify_bundle(c, q, v, private=()):
    out = c.post(DOWNLOAD, json=q)
    assert out.status_code == 200 and out.headers["cache-control"] == "no-store"
    assert out.headers["content-type"] == "application/zip"
    assert out.headers["content-disposition"] == 'attachment; filename="MolWeave-G09-optimization.zip"'
    index = q["step_index"]
    with ZipFile(io.BytesIO(out.content)) as z:
        names = set(z.namelist())
        assert len(names) == len(z.namelist()) and z.testzip() is None
        assert all(
            not name.endswith((".log", ".out", ".tcl", ".sh")) and ".." not in name for name in names
        )
        assert {"LICENSE", "NOTICE", "software/CITATION.cff", "software/ATTRIBUTION.txt"} <= names
        meta = json.loads(z.read("manifest.json"))
        assert meta["files"] == sorted(names)
        assert meta["kind"] == reader.KIND and meta["selected_step"] == index
        for k in ("source_sha256", "synthetic", "example", "status"):
            assert meta[k] == v[k]
        checked = set()
        for line in z.read("SHA256SUMS").decode().splitlines():
            digest, name = line.split("  ")
            raw = z.read(name)
            assert sha256(raw).hexdigest() == digest
            assert not any(
                s in raw
                for s in (
                    *private,
                    q["preview_id"].encode(),
                    b"content_base64",
                    b"Entering Gaussian System",
                )
            )
            checked.add(name)
        assert checked == names - {"SHA256SUMS"}
        doc = json.loads(z.read("optimization.json"))
        assert doc["steps"] == v["steps"] and doc["selected_step"] == index
        assert doc["eh_to_kj_mol"] == 2625.499639479163
        assert not {"preview_id", "expires_in", "project_id"} & doc.keys()
        assert z.read("trajectory.xyz").decode() == "".join(s["xyz"] for s in v["steps"])
        assert z.read("selected.xyz").decode() == v["steps"][index - 1]["xyz"]
        assert b"VMD" in z.read("README.txt")
        fig = ET.fromstring(z.read("optimization.svg"))
        assert not any(t.tag.endswith(("script", "foreignObject", "image", "a")) for t in fig.iter())
        assert ("虚构教学示例" if v["synthetic"] else "外部日志") in "".join(fig.itertext())
        if v["status"] == "exhausted":
            assert "未收敛" in z.read("README.txt").decode()
        rows = list(csv.DictReader(z.read("steps.csv").decode("utf-8-sig").splitlines()))
        assert len(rows) == v["step_count"] and rows[0]["delta_previous_kj_mol"] == ""
        for row, st in zip(rows, v["steps"], strict=True):
            assert int(row["step"]) == st["index"] and row["energy_eh"] == st["energy_printed"]
            assert float(row["delta_first_kj_mol"]) == st["delta_first_kj_mol"]
            assert row["job_status"] == v["status"] and int(row["scf_line"]) == st["scf_line"]
            for criterion in st["criteria"]:
                key = criterion["key"] + "_"
                assert row[key + "flag"] == criterion["flag"]
                for suffix in ("value", "threshold", "ratio", "line"):
                    assert float(row[key + suffix]) == criterion[suffix]


def test_real_service_with_synthetic_inputs_and_coordinate_consent(service):
    c, _ = service
    for example in ("converged", "exhausted"):
        v, q = _inspect(c, {"example": example})
        assert v["example"] and v["synthetic"] and v["status"] == example
        assert "水分子" in v["warnings"][0]
        assert v["expires_in"] == 600
        for bad in (0, 4, False, True, "1", 1.0, None, [1]):
            assert c.post(DOWNLOAD, json=dict(q, step_index=bad)).status_code == 422
        for bad in (False, 1, "true", None):
            assert c.post(DOWNLOAD, json=dict(q, confirm_coordinates=bad)).status_code == 422
        for extra in ({"xyz": v["steps"][0]["xyz"]}, {"index": 1}, {"status": "converged"}):
            assert c.post(DOWNLOAD, json=dict(q, **extra)).status_code == 422
        for k in q:
            assert c.post(DOWNLOAD, json={x: y for x, y in q.items() if x != k}).status_code == 422
        for step in (1, 2, 3):
            _verify_bundle(c, dict(q, step_index=step), v)


@pytest.mark.parametrize("marker", [b"", b"MOLWEAVE SYNTHETIC EXAMPLE "])
def test_files_chemical_identity_privacy_no_side_effects(service, tmp_path, monkeypatch, marker):
    c, boot = service
    ex = boot["examples"][0]
    project = c.post("/api/projects", json={k: ex[k] for k in ("name", "direction", "systems")}).json()

    def state():
        return {p: sha256(p.read_bytes()).hexdigest() for p in tmp_path.rglob("*") if p.is_file()}

    before = state()
    monkeypatch.setattr("subprocess.Popen", lambda *_a, **_k: pytest.fail("unexpected command"))
    monkeypatch.setattr(
        "socket.create_connection", lambda *_a, **_k: pytest.fail("unexpected connection")
    )
    secret = b"PRIVATE_TITLE /secret/location test@invalid.test =FORMULA() <script>"
    raw = job().replace(b"PRIVATE TEST TITLE", marker + secret).replace(b"\n", b"\r\n")
    v, q = _inspect(c, _file(raw))
    assert not v["example"] and v["synthetic"] == bool(marker)
    assert v["elements"] == ["H", "H"] and "水分子" not in "".join(v["warnings"])
    assert ("虚构教学示例" in "".join(v["warnings"])) == bool(marker)
    assert ("SYNTHETIC" in v["steps"][0]["xyz"]) == bool(marker)
    assert v["source_sha256"] == sha256(raw).hexdigest()
    private = [
        *secret.split(),
        boot["token"].encode(),
        project["id"].encode(),
        q["content_base64"].encode(),
    ]
    assert not any(s in json.dumps(v).encode() for s in private)
    _verify_bundle(c, q, v, private)
    assert state() == before


def test_strict_request_boundary_and_no_reflection(service):
    c, _ = service
    data = _file(job())
    for doc in (
        None,
        False,
        [],
        {},
        {"example": True},
        {"example": []},
        {"example": "private"},
        {"content_base64": 1},
        {"content_base64": "eHh="},
        {"content_base64": "###"},
        dict(data, filename="private"),
        dict(data, example="converged"),
        dict(data, project_id="private"),
        _file(b"\0PRIVATE"),
        _file(b"private"),
    ):
        r = c.post(VIEW, content=json.dumps(doc), headers={"content-type": "application/json"})
        assert r.status_code == 422 and b"private" not in r.content.lower()
    assert (
        c.post(
            VIEW,
            content=b'{"example":"converged","example":"exhausted"}',
            headers={"content-type": "application/json"},
        ).status_code
        == 422
    )
    for path in reader.ACTIONS:
        for header, code in [
            ({"Origin": "https://invalid.test"}, 403),
            ({"X-MolWeave-Token": "old"}, 403),
            ({"Authorization": "Bearer unused"}, 422),
            ({"Content-Encoding": "gzip"}, 400),
        ]:
            assert c.post(path, json=data, headers=header).status_code == code
        assert c.post(path + "?private=1", json=data).status_code == 422
        assert c.post(path, json=_file(b"x" * (reader.MAX_BYTES))).status_code == 413
    assert c.post(VIEW, json=_file(b"x" * (reader.parser.MAX_FILE + 1))).status_code == 413


def test_source_is_bound_and_rechecked_even_for_same_summary(service, monkeypatch):
    c, _ = service
    raw = job()
    v, q = _inspect(c, _file(raw))
    for other in (
        dict(q, **_file(raw.replace(b"PRIVATE", b"CHANGED"))),
        dict(q, source_sha256="0" * 64),
        dict(q, preview_id=False),
        dict(q, preview_id="X" * 32),
    ):
        assert c.post(DOWNLOAD, json=other).status_code == 409
    v2, q2 = _inspect(c, _file(raw))
    assert v["source_sha256"] == v2["source_sha256"] and c.post(DOWNLOAD, json=q).status_code == 409
    assert c.post(VIEW, json={}).status_code == 422
    assert c.post(DOWNLOAD, json=q2).status_code == 409
    _, demo = _inspect(c, {"example": "converged"})
    assert c.post(DOWNLOAD, json=dict(demo, example="exhausted")).status_code == 409
    demo.pop("example")
    assert c.post(DOWNLOAD, json=dict(demo, **_file(DONE))).status_code == 409
    with monkeypatch.context() as m:
        m.setattr(Previews, "TTL", -1)
        _, expired = _inspect(c, _file(raw))
        assert c.post(DOWNLOAD, json=expired).status_code == 409
    _, q = _inspect(c, _file(raw))

    def fail(_data):
        raise reader.parser.InvalidOptimization("不完整")

    monkeypatch.setattr(reader.parser, "parse", fail)
    assert c.post(DOWNLOAD, json=q).status_code == 422


def test_separate_session_and_concurrent_inspection(service, tmp_path, monkeypatch):
    c, _ = service
    _, q = _inspect(c, _file(job()))
    with TestClient(
        create_app(tmp_path / "reopened"), base_url="http://127.0.0.1:8910", client=("127.0.0.1", 2345)
    ) as other:
        other.headers["X-MolWeave-Token"] = other.get("/api/bootstrap").json()["token"]
        assert other.post(DOWNLOAD, json=q).status_code == 409
    started, release = Event(), Event()
    parse = reader.parser.parse

    def blocked(data):
        started.set()
        assert release.wait(10)
        return parse(data)

    monkeypatch.setattr(reader.parser, "parse", blocked)
    with ThreadPoolExecutor(max_workers=1) as pool:
        try:
            work = pool.submit(c.post, DOWNLOAD, json=q)
            assert started.wait(5)
            assert c.post(VIEW, json={"example": "converged"}).status_code == 409
            assert c.post(DOWNLOAD, json=q).status_code == 409
        finally:
            release.set()
        assert work.result().status_code == 200
    _inspect(c, {"example": "exhausted"})
    assert c.post(DOWNLOAD, json=q).status_code == 409
