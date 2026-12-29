"""Single-file, local-only Gaussian bridge with invented, purpose-labeled data."""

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
from molweave import g09_combined as api
from molweave.consent import Previews
from molweave.server import create_app

VIEW, DOWNLOAD = api.ACTIONS
SAMPLE = api._EXAMPLES["matched"]
MARKER = b"MOLWEAVE SYNTHETIC EXAMPLE"
PRIVATE = b"SECRET_TITLE /private/mock.g09 user@invalid.test <script> confidential_key"
FILE = SAMPLE.replace(MARKER, PRIVATE).replace(b": teaching", b": /private/checkpoint.chk")
LESSON = {"example": "matched"}


def _file(data):
    return {"content_base64": base64.b64encode(data).decode()}


def _view(c, source):
    response = c.post(VIEW, json=source)
    assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
    v = response.json()
    for obj in (v["opt"], v["freq"]):
        for key in ("example", "synthetic", "source_sha256", "version", "preview_id", "expires_in"):
            assert obj[key] == v[key]
    assert v["version"] == __version__ and v["expires_in"] == Previews.TTL
    return v, dict(
        source,
        preview_id=v["preview_id"],
        source_sha256=v["source_sha256"],
        confirm_coordinates=True,
        mode_index=2,
    )


def _verify(z, v, private):
    names = set(z.namelist())
    assert z.testzip() is None and len(names) == len(z.namelist())
    manifest = json.loads(z.read("manifest.json"))
    assert manifest["kind"] == api.KIND and manifest["files"] == sorted(names)
    assert manifest["mode_index"] == 2 and manifest["source_sha256"] == v["source_sha256"]
    assert {"LICENSE", "NOTICE", "software/CITATION.cff", "software/MolWeave.ris"} <= names
    hashes = {}
    for line in z.read("SHA256SUMS").decode().splitlines():
        digest, name = line.split("  ")
        row = z.read(name)
        assert not any(t in row for t in private)
        assert not any(
            t in row
            for t in [
                b"Entering Gaussian",
                b"preview_id",
                b"content_base64",
                b"SCF Done:",
                b"Link1:",
                b"%chk",
                b"#P Geom",
            ]
        )
        assert digest == sha256(row).hexdigest()
        hashes[name] = digest
    assert hashes.keys() == names - {"SHA256SUMS"}
    d = json.loads(z.read("combined.json"))
    for key in ("opt", "freq"):
        assert d[key] == {k: val for k, val in v[key].items() if k not in ("preview_id", "expires_in")}
    assert d["checks"] == v["checks"] and d["thermo"] == v["thermo"]
    assert d["source_sha256"] == v["source_sha256"] and d["mode_index"] == 2
    steps, modes = v["opt"]["steps"], v["freq"]["modes"]

    def rows(k):
        return list(csv.DictReader(io.StringIO(z.read(k + ".csv").decode("utf-8-sig"))))

    assert [r["energy_eh"] for r in rows("steps")] == [s["energy_printed"] for s in steps]
    assert [int(r["frequency_line"]) for r in rows("modes")] == [m["line"] for m in modes]
    for j, row in enumerate(rows("displacements")):
        m = modes[j // 3]
        assert [float(row[k]) for k in ["dx", "dy", "dz"]] == m["displacements"][j % 3]
        assert int(row["displacement_line"]) == m["first_atom_line"] + j % 3
    assert z.read("optimization.xyz").decode() == "".join(s["xyz"] for s in steps)
    assert z.read("standard.xyz").decode() == v["freq"]["xyz"]
    frames = z.read("mode.xyz").decode().splitlines()
    assert len(frames) == 24 * 5 and d["frames"] == 24
    peak = max(math.hypot(*r) for r in modes[1]["displacements"])
    for frame in (0, 6, 18):
        for j, atom in enumerate(v["freq"]["xyz"].splitlines()[2:]):
            symbol, *values = frames[frame * 5 + j + 2].split()
            original = atom.split()
            assert original[0] == symbol
            expected = [
                float(x) + 0.35 * math.sin(math.tau * frame / 24) * y / peak
                for x, y in zip(original[1:], modes[1]["displacements"][j], strict=True)
            ]
            assert list(map(float, values)) == pytest.approx(expected, abs=5.1e-10)
    for k in ("optimization.svg", "spectrum.svg"):
        raw = z.read(k).decode()
        assert (
            ET.fromstring(raw).tag.endswith("svg")
            and "href=" not in raw
            and "script" not in raw.lower()
        )
        assert ("示例" in raw) == v["synthetic"]
    notes = z.read("README.txt").decode()
    assert v["source_sha256"] in notes and "VMD" in notes and "频率段" in notes


def test_inspect_and_explicit_export_from_pristine_bytes_without_writes(service, tmp_path, monkeypatch):
    c, boot = service
    sample = boot["examples"][0]
    p = c.post("/api/projects", json={k: sample[k] for k in ("name", "direction", "systems")}).json()

    def files():
        return {f: sha256(f.read_bytes()).digest() for f in tmp_path.rglob("*") if f.is_file()}

    before = files()
    monkeypatch.setattr("subprocess.Popen", lambda *_a, **_k: pytest.fail("no execution"))
    monkeypatch.setattr("socket.create_connection", lambda *_a, **_k: pytest.fail("no network"))
    for source, b, synthetic in [
        (LESSON, SAMPLE, True),
        (_file(FILE), FILE, False),
        (_file(SAMPLE), SAMPLE, True),
    ]:
        v, q = _view(c, source)
        assert v["synthetic"] == synthetic and v["example"] == ("example" in source)
        assert v["source_sha256"] == sha256(b).hexdigest()
        private = (
            *PRIVATE.split(),
            b"/private/checkpoint.chk",
            p["id"].encode(),
            boot["token"].encode(),
        )
        assert not any(t in json.dumps(v).encode() for t in private)
        for patch in [
            {"mode_index": 0},
            {"mode_index": 4},
            {"mode_index": True},
            {"mode_index": 2.0},
            {"confirm_coordinates": False},
            {"confirm_coordinates": 1},
            {"step_index": 1},
        ]:
            assert c.post(DOWNLOAD, json=q | patch).status_code == 422
        res = c.post(DOWNLOAD, json=q)
        assert res.status_code == 200 and res.headers["cache-control"] == "no-store"
        assert res.headers["content-disposition"] == 'attachment; filename="MolWeave-G09-combined.zip"'
        with ZipFile(io.BytesIO(res.content)) as z:
            _verify(z, v, (*private, v["preview_id"].encode()))
    assert files() == before


def test_reopen_after_error_request_types_and_legacy_entry_points(service):
    c, _ = service
    for q in [
        {},
        {"example": []},
        {"example": True},
        {"example": "conflict"},
        _file(b""),
        _file(b"\x00PRIVATE"),
        {"content_base64": "AB=="},
        _file(SAMPLE) | LESSON,
        LESSON | {"path": "/PRIVATE"},
        LESSON | {"project_id": "PRIVATE"},
    ]:
        r = c.post(VIEW, json=q)
        assert r.status_code == 422 and set(r.json()) == {"error"} and b"PRIVATE" not in r.content
    for path in api.ACTIONS:
        for header, code in [
            ({"Origin": "https://invalid.test"}, 403),
            ({"Authorization": "none"}, 422),
            ({"X-API-Key": "none"}, 422),
            ({"X-MolWeave-Token": "wrong"}, 403),
        ]:
            assert c.post(path, json=LESSON, headers=header).status_code == code
        assert c.post(path + "?x=1", json=LESSON).status_code == 422
    assert (
        c.post(
            VIEW,
            content=b'{"example":"conflict","example":"matched"}',
            headers={"content-type": "application/json"},
        ).status_code
        == 422
    )
    assert c.post(VIEW, json=_file(b"x" * (api.MAX_FILE + 1))).status_code == 413
    assert (
        c.post(
            VIEW, content=b"x" * (api.MAX_BYTES + 1), headers={"content-type": "application/json"}
        ).status_code
        == 413
    )
    for route in ("vibrations", "optimization", "thermo"):
        assert c.post(f"/api/gaussian/{route}/view", json=_file(SAMPLE)).status_code == 422
    _, q = _view(c, LESSON)
    assert c.post("/api/gaussian/vibrations/view", json={"example": True}).status_code == 200
    assert c.post(DOWNLOAD, json=q).status_code == 200


def test_revalidate_origin_bytes_preview_replacement_report_and_ttl(service, tmp_path, monkeypatch):
    c, _ = service
    _, q = _view(c, _file(FILE))
    with TestClient(
        create_app(tmp_path / "new"), base_url="http://127.0.0.1:8768", client=("127.0.0.1", 1200)
    ) as new:
        new.headers["X-MolWeave-Token"] = new.get("/api/bootstrap").json()["token"]
        assert new.post(DOWNLOAD, json=q).status_code == 409
    alternate = FILE.replace(b"SECRET_TITLE", b"different")
    changed = q | _file(alternate)
    assert c.post(DOWNLOAD, json=changed).status_code == 409
    assert (
        c.post(DOWNLOAD, json=changed | {"source_sha256": sha256(alternate).hexdigest()}).status_code
        == 409
    )
    parse = api.parser.parse
    with monkeypatch.context() as m:

        def drift(raw):
            v = parse(raw)
            v["freq"]["modes"][1]["ir_km_mol"] += 1
            return v

        m.setattr(api.parser, "parse", drift)
        assert c.post(DOWNLOAD, json=q).status_code == 409
    _, q2 = _view(c, LESSON)
    assert c.post(DOWNLOAD, json=q).status_code == 409
    assert (
        c.post(
            DOWNLOAD, json=_file(SAMPLE) | {k: v for k, v in q2.items() if k != "example"}
        ).status_code
        == 409
    )
    assert c.post(VIEW, json={"example": "conflict"}).status_code == 422
    assert c.post(DOWNLOAD, json=q2).status_code == 409
    with monkeypatch.context() as m:
        m.setattr(Previews, "TTL", -1)
        _, q = _view(c, LESSON)
        assert c.post(DOWNLOAD, json=q).status_code == 409
    _, q = _view(c, LESSON)
    checks = []
    verify = Previews.verify

    def expire(self, kind, project, data, key):
        if checks:
            self.discard(key)
        checks.append(key)
        verify(self, kind, project, data, key)

    monkeypatch.setattr(Previews, "verify", expire)
    assert c.post(DOWNLOAD, json=q).status_code == 409 and len(checks) == 2


def test_competing_view_cannot_steal_a_pending_download(service, monkeypatch):
    c, _ = service
    _, q = _view(c, LESSON)
    entered, finish = Event(), Event()
    download = api.download

    def pause(v, mode):
        entered.set()
        assert finish.wait(10)
        return download(v, mode)

    monkeypatch.setattr(api, "download", pause)
    with ThreadPoolExecutor(max_workers=1) as pool:
        active = pool.submit(c.post, DOWNLOAD, json=q)
        try:
            assert entered.wait(10)
            assert c.post(VIEW, json={"example": "conflict"}).status_code == 409
            assert c.post(DOWNLOAD, json=q).status_code == 409
        finally:
            finish.set()
        assert active.result().status_code == 200
