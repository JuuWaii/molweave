"""Only locally written teaching geometries and synthetic, inert header values."""

import base64
import io
import json
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from hashlib import sha256
from threading import Event
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient
from rdkit import Chem

from molweave import __version__
from molweave import g09_input as api
from molweave.consent import Previews
from molweave.server import create_app
from tests.core.test_workbench import archive, submit

VIEW, SELECT, DOWNLOAD = api.ACTIONS
RAW = (
    b"\xef\xbb\xbf"
    + b"""%chk=C:\\PrivateTest\\no-read.chk
%Mem=512MB
#p UHF/STO-3G
SP Units=Angstrom

DO_NOT_RETAIN user@private.invalid <script> unique_private_marker

+1 2
8 0 0 0
O 0.0000 0 1.210023456789D+00

""".replace(b"\n", b"\r\n")
)
EXAMPLE = {"example": "water"}
PRIVATE = (
    b"DO_NOT_RETAIN",
    b"PrivateTest",
    b"no-read.chk",
    b"unique_private_marker",
    b"user@private.invalid",
    b"UHF/STO-3G",
    b"%Mem",
)


def upload(data=RAW):
    return {"content_base64": base64.b64encode(data).decode("ascii")}


def review(c, source):
    r = c.post(VIEW, json=source)
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
    v = r.json()
    assert v["version"] == __version__ and v["expires_in"] == Previews.TTL
    assert sha256(v["xyz"].encode()).hexdigest() == v["xyz_sha256"]
    assert v["example"] == ("example" in source)
    return v, source | {k: v[k] for k in ("preview_id", "source_sha256", "xyz_sha256")}


def test_transient_view_no_input_leaks_or_side_effects(service, tmp_path, capfd, monkeypatch):
    c, boot = service
    before = sorted(tmp_path.rglob("*"))
    monkeypatch.setattr("subprocess.Popen", lambda *a, **kw: pytest.fail("external execution"))
    monkeypatch.setattr("socket.create_connection", lambda *a, **kw: pytest.fail("external connection"))
    for source, raw, synthetic in [
        (EXAMPLE, api._EXAMPLES["water"], True),
        (upload(api._EXAMPLES["water"]), api._EXAMPLES["water"], True),
        (upload(), RAW, False),
    ]:
        v, proof = review(c, source)
        assert v["source_bytes"] == len(raw) and sha256(raw).hexdigest() == v["source_sha256"]
        assert v["synthetic"] is synthetic
        for path, field in [(SELECT, "confirm_state"), (DOWNLOAD, "confirm_coordinates")]:
            for invalid in (None, False, 1, "true"):
                assert c.post(path, json=proof | {field: invalid}).status_code == 422
            assert c.post(path, json=proof).status_code == 422
        q = dict(proof, confirm_coordinates=True)
        draft = dict(proof, confirm_state=True)
        assert c.post(SELECT, json=q).status_code == c.post(DOWNLOAD, json=draft).status_code == 422
        r = c.post(DOWNLOAD, json=q)
        assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
        assert r.headers["content-disposition"] == 'attachment; filename="MolWeave-G09-input.zip"'
        assert r.headers["content-type"] == "application/zip"
        selected = submit(c, SELECT, **draft)
        assert selected == {
            k: v[k] for k in ("source_sha256", "xyz_sha256", "xyz", "charge", "multiplicity")
        }
        assert not any(key in json.dumps([v, selected]).encode() for key in PRIVATE)
        with ZipFile(io.BytesIO(r.content)) as z:
            assert z.testzip() is None
            assert not z.read("structure.xyz").startswith(b"\xef\xbb\xbf")
            assert z.read("structure.xyz") == selected["xyz"].encode("ascii")
            assert json.loads(z.read("source.json")) == {
                k: val for k, val in v.items() if k not in ("preview_id", "expires_in", "xyz")
            }
            assert v["source_sha256"] in z.read("README.txt").decode()
            manifest = json.loads(z.read("manifest.json"))
            decimal = z.read("decimal.xyz")
            assert manifest["decimal_xyz_sha256"] == sha256(decimal).hexdigest()
            assert manifest["decimal_xyz_sha256"] in z.read("README.txt").decode()
            assert decimal.splitlines()[:2] == z.read("structure.xyz").splitlines()[:2]
            mol = Chem.MolFromXYZBlock(decimal.decode("ascii"))
            assert mol is not None and mol.GetNumAtoms() == v["atom_count"]
            for atom, row in zip(v["atoms"], decimal.decode("ascii").splitlines()[2:], strict=True):
                index = atom["index"] - 1
                symbol, *coords = row.split()
                assert mol.GetAtomWithIdx(index).GetSymbol() == symbol == atom["element"]
                point = mol.GetConformer().GetAtomPosition(index)
                for axis, value, got in zip("xyz", coords, point, strict=True):
                    assert "e" not in value.lower() and Decimal(value) == Decimal(atom[axis])
                    assert got == pytest.approx(float(atom[axis]), rel=1e-14, abs=0)
            assert sorted(z.namelist()) == manifest["files"]
            assert manifest["kind"] == api.KIND and manifest["synthetic"] == synthetic
            assert (
                manifest["xyz_sha256"] == v["xyz_sha256"]
                and manifest["source_sha256"] == v["source_sha256"]
            )
            assert {"LICENSE", "NOTICE", "software/CITATION.cff", "software/MolWeave.ris"} <= set(
                z.namelist()
            )
            checked = set()
            for row in z.read("SHA256SUMS").decode().splitlines():
                h, name = row.split("  ")
                assert not name.startswith("/") and ".." not in name
                data = z.read(name)
                assert h == sha256(data).hexdigest()
                assert not any(
                    k in data
                    for k in (
                        *PRIVATE,
                        boot["token"].encode(),
                        v["preview_id"].encode(),
                        raw,
                        b"content_base64",
                    )
                )
                checked.add(name)
            assert checked == set(z.namelist()) - {"SHA256SUMS"}
    assert sorted(tmp_path.rglob("*")) == before
    assert c.get("/api/bootstrap").json()["projects"] == []
    out = "".join(capfd.readouterr()).encode()
    assert not any(k in out for k in PRIVATE)


def test_reuse_state_precision_reload_and_roundtrip_new_input(service, tmp_path):
    c, _ = service
    v, q = review(c, upload())
    assert (v["atom_count"], v["charge"], v["multiplicity"], v["electrons"]) == (2, 1, 2, 15)
    assert v["atoms"][-1]["z"] == "1.210023456789E+00"
    result = submit(c, SELECT, **q, confirm_state=True)
    p = submit(
        c,
        "/api/projects",
        name="电子态练习",
        direction="红外振动频率",
        systems=[
            {
                "name": v["formula"],
                "format": "xyz",
                "text": result["xyz"],
                "charge": result["charge"],
                "multiplicity": result["multiplicity"],
            }
        ],
    )
    assert p["selected_plan_id"] is None and not p["results"]
    url = "/api/projects/" + p["id"]
    p = submit(c, url + "/select", plan_id="vibration-b3lyp")
    assert p["systems"][0]["text"] == p["structures"][0]["original"] == v["xyz"]
    assert p["structures"][0]["atoms"][1]["z"] == 1.210023456789
    deck = next(f for f in p["files"] if f["kind"] == "gjf")
    data = c.get(deck["url"]).content
    assert b"UB3LYP/6-31G(d,p)" in data and b"\n1 2\n" in data and b"1.2100234568\n" in data
    assert not any(k in data or k in json.dumps(p).encode() for k in PRIVATE)
    probe = archive(c, url)
    assert data in probe.values()
    assert probe["source/s1.xyz"] == v["xyz"].encode("ascii")
    assert all(k not in item for k in PRIVATE for item in probe.values())
    with TestClient(
        create_app(tmp_path), base_url="http://127.0.0.1:8768", client=("127.0.0.1", 1701)
    ) as fresh:
        fresh.headers["X-MolWeave-Token"] = fresh.get("/api/bootstrap").json()["token"]
        assert fresh.get(url).json()["systems"][0]["text"] == v["xyz"]
        assert fresh.post(SELECT, json=dict(q, confirm_state=True)).status_code == 409
        assert fresh.post(DOWNLOAD, json=dict(q, confirm_coordinates=True)).status_code == 409
        reread, _ = review(fresh, upload(data))
        assert reread["charge"] == 1 and reread["multiplicity"] == 2 and reread["formula"] == "O2"
        assert (
            reread["source_sha256"] != v["source_sha256"] and reread["atoms"][1]["z"] == "1.2100234568"
        )


def test_strict_transport_size_and_local_authority(service):
    c, _ = service
    for path in api.ACTIONS:
        for name, val, code in [
            ("Origin", "https://invalid.test", 403),
            ("X-MolWeave-Token", "wrong", 403),
            ("X-API-Key", "fake", 422),
            ("Authorization", "none", 422),
        ]:
            assert c.post(path, json=EXAMPLE, headers={name: val}).status_code == code
        assert c.post(path + "?query=1", json=EXAMPLE).status_code == 422
    for req in [
        {},
        {"example": False},
        {"example": []},
        {"example": "missing"},
        {"content_base64": "AB=="},
        upload(b""),
        upload(b"MZ\x00private"),
        upload() | EXAMPLE,
        upload() | {"path": "/PrivateTest"},
        upload() | {"project_id": "DO_NOT_RETAIN"},
        upload(RAW + b"\n@DO_NOT_RETAIN"),
        upload(RAW.replace(b"SP", b"DO_NOT_RETAIN")),
    ]:
        r = c.post(VIEW, json=req)
        assert r.status_code == 422 and list(r.json()) == ["error"]
        assert not any(k in r.content for k in PRIVATE)
    assert "检查点" in c.post(VIEW, json={"example": "checkpoint"}).json()["error"]
    headers = {"Content-Type": "application/json"}
    assert (
        c.post(VIEW, content=b'{"example":"water","example":"checkpoint"}', headers=headers).status_code
        == 422
    )
    assert c.post(VIEW, content=b"0" * (api.MAX_BYTES + 1), headers=headers).status_code == 413
    assert c.post(VIEW, json=upload(b"0" * (api.parser.MAX_FILE + 1))).status_code == 413
    pad = api.parser.MAX_FILE - len(RAW)
    maximum = RAW + (b" " * 1023 + b"\n") * (pad // 1024) + b" " * (pad % 1024)
    v, q = review(c, upload(maximum))
    assert (
        v["source_bytes"] == api.parser.MAX_FILE
        and submit(c, SELECT, **q, confirm_state=True)["xyz"] == v["xyz"]
    )


def test_recheck_source_state_and_confirmation_at_each_boundary(service, monkeypatch):
    c, _ = service
    v, q = review(c, upload())
    changed = RAW.replace(b"private.invalid", b"different.invalid")
    other = api.parser.parse(changed)
    original = api.parser.parse
    for path, flag in [(SELECT, "confirm_state"), (DOWNLOAD, "confirm_coordinates")]:
        for change in (
            upload(changed),
            upload(changed) | {k: other[k] for k in ("source_sha256", "xyz_sha256")},
            {"xyz_sha256": "0" * 64},
            {"source_sha256": []},
            {"preview_id": ["bad"]},
        ):
            assert c.post(path, json=q | change | {flag: True}).status_code == 409
        assert c.post(path, json=q | {"charge": 0, flag: True}).status_code == 422
        assert c.post(path, json=q | {"xyz": v["xyz"], flag: True}).status_code == 422
        with monkeypatch.context() as m:
            m.setattr(api.parser, "parse", lambda raw: original(raw) | {"charge": 0})
            assert c.post(path, json=q | {flag: True}).status_code == 409
    assert c.post("/api/gaussian/combined/view", json={"example": "matched"}).status_code == 200
    assert c.post(SELECT, json=dict(q, confirm_state=True)).status_code == 200
    _, lesson = review(c, EXAMPLE)
    assert c.post(SELECT, json=dict(q, confirm_state=True)).status_code == 409
    real = upload(api._EXAMPLES["water"]) | {k: x for k, x in lesson.items() if k != "example"}
    assert c.post(SELECT, json=dict(real, confirm_state=True)).status_code == 409
    assert c.post(VIEW, json={"example": "checkpoint"}).status_code == 422
    assert c.post(SELECT, json=dict(lesson, confirm_state=True)).status_code == 409
    with monkeypatch.context() as m:
        m.setattr(Previews, "TTL", -1)
        _, expired = review(c, EXAMPLE)
        assert c.post(SELECT, json=dict(expired, confirm_state=True)).status_code == 409
    _, q = review(c, EXAMPLE)
    verify = Previews.verify
    checked = []

    def expire(self, kind, project, proof, key):
        if checked:
            self.discard(key)
        checked.append(key)
        verify(self, kind, project, proof, key)

    monkeypatch.setattr(Previews, "verify", expire)
    assert c.post(DOWNLOAD, json=dict(q, confirm_coordinates=True)).status_code == 409
    assert checked == [q["preview_id"]] * 2


def test_busy_cannot_revoke_active_preview(service, monkeypatch):
    c, _ = service
    _, q = review(c, EXAMPLE)
    started, finish = Event(), Event()
    original = api._download

    def wait(view):
        started.set()
        assert finish.wait(10)
        return original(view)

    monkeypatch.setattr(api, "_download", wait)
    with ThreadPoolExecutor(max_workers=1) as pool:
        response = pool.submit(c.post, DOWNLOAD, json=dict(q, confirm_coordinates=True))
        try:
            assert started.wait(10)
            assert c.post(VIEW, json={"example": "checkpoint"}).status_code == 409
            assert c.post(SELECT, json=dict(q, confirm_state=True)).status_code == 409
        finally:
            finish.set()
        assert response.result().status_code == 200
    assert c.post(SELECT, json=dict(q, confirm_state=True)).status_code == 200
