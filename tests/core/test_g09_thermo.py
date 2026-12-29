"""Local, temporary G09 thermochemistry. Files here are deliberately artificial."""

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

from molweave import __version__, g09_vibrations
from molweave import g09_thermo as reader
from molweave.consent import Previews
from molweave.server import create_app
from tests.compute.test_g09_thermo import LESSON, LINEAR

VIEW, DOWNLOAD = reader.ACTIONS
SECRET = b"DIAGNOSTIC_TITLE /private/xyz/g09-source.log %chk=test999.chk someone@invalid.test =TEST() <script>"
# Exercise the non-builtin branch without using any third party output.
FILE = LESSON.replace(b"MOLWEAVE SYNTHETIC EXAMPLE", SECRET).replace(b"\n", b"\r\n")


def _encoded(raw):
    return {"content_base64": base64.b64encode(raw).decode("ascii")}


def _open(c, data):
    res = c.post(VIEW, json=data)
    assert res.status_code == 200 and res.headers["cache-control"] == "no-store", res.text[:200]
    v = res.json()
    assert v["version"] == __version__ and v["expires_in"] == Previews.TTL
    return v, dict(
        data, preview_id=v["preview_id"], source_sha256=v["source_sha256"], confirm_export=True
    )


def _archive(c, v, q, private=()):
    r = c.post(DOWNLOAD, json=q)
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
    assert r.headers["content-type"] == "application/zip"
    assert r.headers["content-disposition"] == 'attachment; filename="MolWeave-G09-thermochemistry.zip"'
    with ZipFile(io.BytesIO(r.content)) as z:
        names = set(z.namelist())
        assert len(names) == len(z.namelist()) and z.testzip() is None
        assert names == {
            "README.txt",
            "LICENSE",
            "NOTICE",
            "manifest.json",
            "SHA256SUMS",
            "software/ATTRIBUTION.txt",
            "software/CITATION.cff",
            "software/MolWeave.enw",
            "software/MolWeave.ris",
            "software/MolWeave.bib",
            "thermochemistry.json",
            "thermochemistry.svg",
            "terms.csv",
            "components.csv",
            "checks.csv",
            "modes.csv",
        }
        manifest = json.loads(z.read("manifest.json"))
        assert manifest["kind"] == reader.KIND and manifest["files"] == sorted(names)
        assert manifest["source_sha256"] == v["source_sha256"]
        assert manifest["synthetic"] == v["synthetic"] and manifest["version"] == __version__
        checked = set()
        for row in z.read("SHA256SUMS").decode().splitlines():
            digest, name = row.split("  ")
            checked.add(name)
            b = z.read(name)
            assert sha256(b).hexdigest() == digest
            assert not any(
                x in b
                for x in (
                    *private,
                    v["preview_id"].encode(),
                    b"Standard orientation:",
                    b"Entering Gaussian System",
                    b"0.760000 0.000000",
                    b"Frequencies --",
                    b"not an actual calculation",
                )
            )
        assert checked == names - {"SHA256SUMS"}
        doc = json.loads(z.read("thermochemistry.json"))
        assert {
            "preview_id",
            "expires_in",
            "xyz",
            "coordinates",
            "elements",
            "title",
            "filename",
            "path",
            "content_base64",
        }.isdisjoint(doc)
        assert set(doc) == (v.keys() - {"preview_id", "expires_in"}) | {"units", "sources"}
        for k, x in v.items():
            if k in doc:
                assert x == doc[k]
        assert (
            doc["units"]["component_cv"] == "cal/(mol·K)"
            and doc["units"]["mode_entropy"] == "J/(mol·K)"
        )
        assert "thermo.pdf" in doc["sources"]["gaussian"] and "pyscf.org" in doc["sources"]["rrho"]

        def rows(name):
            data = list(csv.DictReader(io.StringIO(z.read(name + ".csv").decode("utf-8-sig"))))
            assert all(r["source_sha256"] == v["source_sha256"] for r in data)
            assert all(
                r["source_kind"] == ("synthetic" if v["synthetic"] else "external") for r in data
            )
            return data

        for t, row in zip(v["terms"], rows("terms"), strict=True):
            assert row["scf_eh"] == v["scf"]["printed"]
            for k in ("total", "correction"):
                assert row[k + "_eh"] == t[k]["printed"] and int(row[k + "_line"]) == t[k]["line"]
        for t, row in zip(v["components"], rows("components"), strict=True):
            assert row["key"] == t["key"]
            assert row["energy_kcal_mol"] == t["energy"]["printed"]
            assert row["cv_cal_mol_k"] == t["cv"]["printed"]
            assert row["entropy_cal_mol_k"] == t["entropy"]["printed"]
        for mode, row in zip(v["modes"], rows("modes"), strict=True):
            assert (
                row["frequency_cm1"] == mode["frequency_printed"] and int(row["line"]) == mode["line"]
            )
            assert float(row["entropy_j_mol_k"]) == mode["entropy_j_mol_k"]
        for check, row in zip(v["checks"] + v["supplemental"], rows("checks"), strict=True):
            assert row["key"] == check["key"] and row["unit"] == check["unit"]
            assert abs(float(row["left_minus_right"])) <= float(row["tolerance"])
            assert list(map(int, row["lines"].split())) == check["lines"]
        svg = z.read("thermochemistry.svg").decode()
        root = ET.fromstring(svg)
        labels = [t.text for t in root.findall(".//{*}title") if t.text.startswith("振型 ")]
        for t, m in zip(labels, v["modes"], strict=True):
            assert m["frequency_printed"] in t and f"{m['entropy_j_mol_k']:.8g}" in t
        assert all(t["total"]["printed"] in svg for t in v["terms"])
        assert ("虚构教学示例" in svg) is v["synthetic"]
        assert "<script" not in svg and "href=" not in svg and "kJ" in svg and "cm⁻¹" in svg
        assert "ZPE" in z.read("README.txt").decode()


def test_download_bytes_and_examples_never_change_project_or_echo_private_data(
    service, tmp_path, monkeypatch
):
    c, boot = service
    sample = boot["examples"][0]
    project = c.post(
        "/api/projects", json={k: sample[k] for k in ("name", "direction", "systems")}
    ).json()
    private = (*SECRET.split(), boot["token"].encode(), project["id"].encode())

    def state():
        return {p: sha256(p.read_bytes()).hexdigest() for p in tmp_path.rglob("*") if p.is_file()}

    before = state()
    monkeypatch.setattr("subprocess.Popen", lambda *a, **k: pytest.fail("unexpected execution"))
    monkeypatch.setattr("socket.create_connection", lambda *a, **k: pytest.fail("unexpected network"))
    for source, raw, synthetic in (
        ({"example": "lesson"}, LESSON, True),
        (_encoded(FILE), FILE, False),
        (_encoded(LINEAR), LINEAR, True),
    ):
        v, q = _open(c, source)
        assert v["synthetic"] is synthetic and v["source_sha256"] == sha256(raw).hexdigest()
        assert v["example"] == source.get("example")
        assert not any(x in json.dumps(v).encode() for x in private)
        _archive(c, v, q, private)
    assert before == state()


def test_conflict_prevents_preview_or_export_without_breaking_standalone_modes(service):
    c, _ = service
    r = c.post(VIEW, json={"example": "conflict"})
    assert r.status_code == 422 and set(r.json()) == {"error"}
    assert all(t in r.json()["error"] for t in ("第", "总量", "容许", "Eh", "ZPE"))
    for data in (g09_vibrations._EXAMPLE, reader._EXAMPLES["conflict"]):
        r = c.post(VIEW, json=_encoded(data))
        assert r.status_code == 422 and set(r.json()) == {"error"}
        assert c.post("/api/gaussian/vibrations/view", json=_encoded(data)).status_code == 200


def test_authorization_strict_request_types_and_budget(service):
    c, _ = service
    for bad in (
        {},
        {"example": "other"},
        {"example": []},
        {"example": True},
        {"content_base64": "AB=="},
        {"content_base64": None},
        _encoded(b"\0PRIVATE"),
        dict(_encoded(FILE), example="lesson"),
        dict(_encoded(FILE), temperature=333),
        dict(_encoded(FILE), path="PRIVATE"),
    ):
        r = c.post(VIEW, json=bad)
        assert r.status_code == 422 and b"PRIVATE" not in r.content
    for path in reader.ACTIONS:
        for header, code in (
            ({"Origin": "https://invalid.test"}, 403),
            ({"X-MolWeave-Token": "wrong"}, 403),
            ({"Content-Encoding": "gzip"}, 400),
            ({"Authorization": "Bearer fake"}, 422),
        ):
            assert c.post(path, json=_encoded(FILE), headers=header).status_code == code
        assert c.post(path + "?filename=private", json=_encoded(FILE)).status_code == 422
    for b, status in (
        (b'{"example":"lesson","example":"conflict"}', 422),
        (b'{"example":NaN}', 422),
        (b" " * (reader.MAX_BYTES + 1), 413),
    ):
        assert (
            c.post(VIEW, content=b, headers={"content-type": "application/json"}).status_code == status
        )
    assert c.post(VIEW, json=_encoded(b"x" * (reader.MAX_FILE + 1))).status_code == 413
    _, q = _open(c, _encoded(FILE))
    for flag in ("true", False, 1, None):
        assert c.post(DOWNLOAD, json=dict(q, confirm_export=flag)).status_code == 422
    for key in q:
        assert c.post(DOWNLOAD, json={k: v for k, v in q.items() if k != key}).status_code == 422
    for key in ("scf", "terms", "title", "filename", "method", "coordinates", "project_id", "url"):
        assert c.post(DOWNLOAD, json=dict(q, **{key: "spoof"})).status_code == 422


def test_byte_identity_document_replay_and_server_restart(service, monkeypatch, tmp_path):
    c, _ = service
    _, q = _open(c, _encoded(FILE))
    with TestClient(
        create_app(tmp_path / "restart"), base_url="http://127.0.0.1:8881", client=("127.0.0.1", 12345)
    ) as other:
        other.headers["X-MolWeave-Token"] = other.get("/api/bootstrap").json()["token"]
        assert other.post(DOWNLOAD, json=q).status_code == 409
    changed = FILE.replace(b"DIAGNOSTIC_TITLE", b"CHANGED")
    alt = dict(q, **_encoded(changed))
    assert c.post(DOWNLOAD, json=alt).status_code == 409
    alt["source_sha256"] = sha256(changed).hexdigest()
    assert c.post(DOWNLOAD, json=alt).status_code == 409
    with monkeypatch.context() as m:
        parse = reader.parser.parse

        def drift(data):
            report = parse(data)
            report["warnings"].append("changed")
            return report

        m.setattr(reader.parser, "parse", drift)
        assert c.post(DOWNLOAD, json=q).status_code == 409
    _, example = _open(c, {"example": "lesson"})
    assert c.post(DOWNLOAD, json=q).status_code == 409
    assert (
        c.post(
            DOWNLOAD, json={**_encoded(LESSON), **{k: v for k, v in example.items() if k != "example"}}
        ).status_code
        == 409
    )
    assert c.post(VIEW, json={"example": "conflict"}).status_code == 422
    assert c.post(DOWNLOAD, json=example).status_code == 409
    with monkeypatch.context() as m:
        m.setattr(Previews, "TTL", -1)
        _, old = _open(c, _encoded(FILE))
        assert c.post(DOWNLOAD, json=old).status_code == 409
    _, q = _open(c, _encoded(FILE))
    verify = Previews.verify
    checks = []

    def expire(self, kind, project, data, key):
        if checks:
            self.discard(key)
        checks.append(key)
        verify(self, kind, project, data, key)

    monkeypatch.setattr(Previews, "verify", expire)
    assert c.post(DOWNLOAD, json=q).status_code == 409 and len(checks) == 2


def test_block_competing_previews_during_recheck(service, monkeypatch):
    c, _ = service
    _, q = _open(c, _encoded(FILE))
    started, release = Event(), Event()
    parse = reader.parser.parse

    def blocked(data):
        started.set()
        assert release.wait(10)
        return parse(data)

    monkeypatch.setattr(reader.parser, "parse", blocked)
    with ThreadPoolExecutor(max_workers=1) as pool:
        try:
            response = pool.submit(c.post, DOWNLOAD, json=q)
            assert started.wait(5)
            for path in reader.ACTIONS:
                assert c.post(path, json={"example": "lesson"}).status_code == 409
        finally:
            release.set()
        assert response.result().status_code == 200
