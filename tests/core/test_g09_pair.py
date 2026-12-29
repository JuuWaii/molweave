"""Offline reader and both coordinate exports. All source texts are invented."""

import base64
import csv
import io
import json
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from threading import Event
from zipfile import ZipFile

import numpy as np
import pytest
from fastapi.testclient import TestClient

from molweave import __version__
from molweave import g09_pair as reader
from molweave.compute._g09_alignment import positions
from molweave.consent import Previews
from molweave.server import create_app
from tests.compute.test_g09_pair import DONE, FREQ, OPT, ROTATED, STOP

VIEW, PREPARE, DOWNLOAD = reader.ACTIONS


def _files(a=OPT, b=FREQ):
    q = {"opt_base64": base64.b64encode(a).decode()}
    if b is not None:
        q["freq_base64"] = base64.b64encode(b).decode()
    return q


def _view(c, data):
    r = c.post(VIEW, json=data)
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store", r.text[:200]
    v = r.json()
    assert v["version"] == __version__
    q = dict(
        data, preview_id=v["preview_id"], opt_sha256=v["opt"]["source_sha256"], confirm_coordinates=True
    )
    if v["freq"]:
        q["freq_sha256"] = v["freq"]["source_sha256"]
    return v, q


def _archive(c, v, q, private=()):
    r = c.post(DOWNLOAD, json=q)
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
    assert (
        r.headers["content-type"] == "application/zip"
        and r.headers["content-disposition"] == 'attachment; filename="MolWeave-G09-pair.zip"'
    )
    with ZipFile(io.BytesIO(r.content)) as z:
        assert z.testzip() is None
        names = set(z.namelist())
        assert len(z.namelist()) == len(names)
        assert names == {
            "LICENSE",
            "NOTICE",
            "README.txt",
            "SHA256SUMS",
            "manifest.json",
            "software/ATTRIBUTION.txt",
            "software/CITATION.cff",
            "software/MolWeave.enw",
            "software/MolWeave.ris",
            "software/MolWeave.bib",
            "pair.json",
            "original.xyz",
            "aligned.xyz",
            "atoms.csv",
            "modes.csv",
            "pair.svg",
        }
        manifest = json.loads(z.read("manifest.json"))
        assert manifest["files"] == sorted(names) and manifest["kind"] == reader.KIND
        for name in ("opt_sha256", "freq_sha256"):
            assert manifest[name] == q[name]
        checked = set()
        for line in z.read("SHA256SUMS").decode().splitlines():
            digest, name = line.split("  ")
            checked.add(name)
            data = z.read(name)
            assert sha256(data).hexdigest() == digest
            assert not any(
                s in data
                for s in (
                    *private,
                    q["preview_id"].encode(),
                    b"Entering Gaussian System",
                    b"base64",
                    b"TEST_PRIVATE",
                    b"preview_id",
                )
            )
        assert checked == names - {"SHA256SUMS"}
        doc = json.loads(z.read("pair.json"))
        assert not {"preview_id", "expires_in", "project_id"} & doc.keys()
        for key in v.keys() - {"preview_id", "expires_in"}:
            assert doc[key] == v[key]
        assert doc["sources"]["alignment"].startswith("https://www.nist.gov/")
        assert doc["units"]["ir"] == "km/mol"
        assert b"VMD" in z.read("README.txt")
        fig = ET.fromstring(z.read("pair.svg"))
        assert not any(t.tag.endswith(("script", "foreignObject", "image", "a")) for t in fig.iter())
        assert ("虚构" if v["synthetic"] else "外部") in "".join(fig.itertext())
        rows = list(csv.DictReader(z.read("atoms.csv").decode("utf-8-sig").splitlines()))
        for i, (row, atom) in enumerate(zip(rows, doc["geometry"]["atoms"], strict=True)):
            assert int(row["index"]) == atom["index"] == i + 1
            assert row["element"] == atom["element"]
            assert float(row["residual_a"]) == atom["residual_a"]
            for side in ("opt", "freq"):
                assert int(row[side + "_line"]) == doc[side]["first_atom_line"] + i
            for which in ("raw", "aligned"):
                assert [float(row[f"{which}_delta_{axis}_a"]) for axis in "xyz"] == atom[which + "_a"]
        modes = list(csv.DictReader(z.read("modes.csv").decode("utf-8-sig").splitlines()))
        for row, m in zip(modes, doc["vibrations"]["modes"], strict=True):
            for k, x in m.items():
                assert float(row[k]) == x
            assert (row["negative"] == "True") == (m["frequency_cm1"] < 0)
            assert (row["abs_below_100_cm1"] == "True") == (abs(m["frequency_cm1"]) < 100)
        for file, second in (
            ("original", doc["freq"]["xyz"]),
            ("aligned", doc["geometry"]["aligned_xyz"]),
        ):
            lines = z.read(file + ".xyz").decode("ascii").splitlines()
            n = len(rows) + 2
            assert len(lines) == 2 * n
            for j, wanted in enumerate((doc["opt"]["xyz"], second)):
                xyz = "\n".join(lines[j * n : (j + 1) * n])
                assert np.array_equal(positions(xyz), positions(wanted))
                assert ("SYNTHETIC" in xyz) == v["synthetic"]


def test_real_service_offline_both_examples(service):
    c, _ = service
    v, q = _view(c, {"example": "rotated"})
    assert v["status"] == "matched" and v["synthetic"]
    assert v["vibrations"]["negative_count"] == 1 and v["vibrations"]["low_count"] == 1
    assert v["expires_in"] == 600 and not v["can_prepare"]
    _archive(c, v, q)
    assert c.post(PREPARE, json=q).status_code == 422
    bad, r = _view(c, {"example": "different"})
    assert bad["status"] == "mismatch" and not bad["can_download"]
    assert bad["vibrations"] is None and "第 2 步" in "".join(bad["warnings"])
    assert c.post(DOWNLOAD, json=r).status_code == 422
    assert c.post(DOWNLOAD, json=q).status_code == 409


def test_handoffs_protected_and_readonly(service, tmp_path, monkeypatch):
    c, boot = service
    secret = (
        b"TASK_PRIVATE /local/opt/secret %chk=private.chk somebody@invalid.test =FORMULA() <script>"
    )
    opt = b"\xef\xbb\xbf" + OPT.replace(b"TEST_PRIVATE_OPT", secret).replace(b"\n", b"\r\n")
    freq = FREQ.replace(b"TEST_PRIVATE_FREQ", secret)
    sample = boot["examples"][0]
    proj = c.post("/api/projects", json={k: sample[k] for k in ("name", "direction", "systems")}).json()

    def state():
        return {p: sha256(p.read_bytes()).hexdigest() for p in tmp_path.rglob("*") if p.is_file()}

    before = state()
    monkeypatch.setattr("subprocess.Popen", lambda *a, **k: pytest.fail("unexpected execution"))
    monkeypatch.setattr("socket.create_connection", lambda *a, **k: pytest.fail("unexpected network"))
    private = (*secret.split(), boot["token"].encode(), proj["id"].encode())
    for action, source in ((PREPARE, _files(opt, None)), (DOWNLOAD, _files(opt, freq))):
        v, q = _view(c, source)
        assert v["example"] is None and not v["synthetic"]
        assert not any(p in json.dumps(v).encode() for p in private)
        assert q["opt_sha256"] == sha256(opt).hexdigest()
        for flag in (None, "true", 1, False):
            assert c.post(action, json=dict(q, confirm_coordinates=flag)).status_code == 422
        for key in q:
            assert c.post(action, json={k: y for k, y in q.items() if k != key}).status_code == 422
        for key in ("route", "xyz", "steps", "project_id", "method", "title", "filename"):
            assert c.post(action, json=dict(q, **{key: "spoof"})).status_code == 422
        if action == DOWNLOAD:
            assert q["freq_sha256"] == sha256(freq).hexdigest()
            _archive(c, v, q, private)
        else:
            r = c.post(action, json=q)
            assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
            assert (
                r.headers["content-disposition"] == 'attachment; filename="MolWeave-G09-frequency.gjf"'
            )
            assert r.content == reader.pair.gjf(v)
            assert q["opt_sha256"].encode() in r.content
            assert not any(s in r.content for s in (*private, q["preview_id"].encode()))
        assert before == state()
    assert (
        c.post(PREPARE, json={k: t for k, t in q.items() if not k.startswith("freq_")}).status_code
        == 409
    )


def test_no_synthetic_exhausted_or_conflicting_sources(service):
    c, _ = service
    for a in (
        DONE,
        STOP,
        STOP.replace(b"MOLWEAVE SYNTHETIC EXAMPLE", b"Private"),
        OPT.replace(b" (5D, 7F)", b""),
    ):
        v, q = _view(c, _files(a, None))
        assert not v["can_prepare"] and v["route"] is None
        assert c.post(PREPARE, json=q).status_code == 422
    for a, b in (
        (OPT, ROTATED),
        (DONE, FREQ),
        (STOP, ROTATED),
        (OPT, FREQ.replace(b"95928", b"95555")),
    ):
        v, q = _view(c, _files(a, b))
        assert v["status"] == "mismatch" and v["vibrations"] is None
        assert c.post(DOWNLOAD, json=q).status_code == 422


def test_request_limits_permissions_and_wrong_sides(service):
    c, _ = service
    for payload in (
        {},
        {"example": []},
        {"example": True},
        {"example": "private"},
        {"freq_base64": "AB=="},
        dict(_files(), example="rotated"),
        dict(_files(), path="/PRIVATE"),
        {"opt_base64": "eHh="},
        _files(b"\x00PRIVATE"),
        _files(OPT, b"PRIVATE"),
        _files(FREQ, OPT),
    ):
        r = c.post(VIEW, json=payload)
        assert r.status_code == 422 and b"private" not in r.content.lower()
    for raw in (b'{"example":"rotated","example":"different"}', b'{"example":NaN}'):
        assert (
            c.post(VIEW, content=raw, headers={"content-type": "application/json"}).status_code == 422
        )
    for path in reader.ACTIONS:
        for header, code in (
            ({"Origin": "https://invalid.test"}, 403),
            ({"X-MolWeave-Token": "wrong"}, 403),
            ({"Content-Encoding": "gzip"}, 400),
            ({"Authorization": "Bearer fake"}, 422),
        ):
            assert c.post(path, json=_files(), headers=header).status_code == code
        assert c.post(path + "?filename=private", json=_files()).status_code == 422
    big = b"X" * (reader.MAX_FILE + 1)
    for q in (_files(big, None), _files(OPT, big)):
        assert c.post(VIEW, json=q).status_code == 413
    assert (
        c.post(
            VIEW, content=b" " * (reader.MAX_BYTES + 1), headers={"content-type": "application/json"}
        ).status_code
        == 413
    )


@pytest.mark.parametrize(("path", "data"), [(PREPARE, _files(OPT, None)), (DOWNLOAD, _files())])
def test_bind_exact_bytes_expiry_reparse_and_restart(service, tmp_path, monkeypatch, path, data):
    c, _ = service
    _, q = _view(c, data)
    with TestClient(
        create_app(tmp_path / "new"), base_url="http://127.0.0.1:8881", client=("127.0.0.1", 12345)
    ) as other:
        other.headers["X-MolWeave-Token"] = other.get("/api/bootstrap").json()["token"]
        assert other.post(path, json=q).status_code == 409
    for side, raw in (("opt", OPT), ("freq", FREQ)):
        if side + "_base64" not in data:
            continue
        changed = raw.replace(b"PRIVATE", b"CHANGED")
        alt = dict(q, **{side + "_base64": base64.b64encode(changed).decode()})
        assert c.post(path, json=alt).status_code == 409
        alt[side + "_sha256"] = sha256(changed).hexdigest()
        assert c.post(path, json=alt).status_code == 409
    _, new = _view(c, data)
    assert c.post(path, json=q).status_code == 409
    assert c.post(VIEW, json={}).status_code == 422
    assert c.post(path, json=new).status_code == 409
    with monkeypatch.context() as m:
        m.setattr(Previews, "TTL", -1)
        _, expired = _view(c, data)
        assert c.post(path, json=expired).status_code == 409
    _, q = _view(c, data)
    with monkeypatch.context() as m:

        def reject(_):
            raise reader.pair.optimization.InvalidOptimization("失败")

        m.setattr(reader.pair.optimization, "parse", reject)
        assert c.post(path, json=q).status_code == 422
    orig = Previews.verify
    checks = []

    def verify(self, kind, project, payload, key):
        if checks:
            self.discard(key)
        checks.append(key)
        return orig(self, kind, project, payload, key)

    monkeypatch.setattr(Previews, "verify", verify)
    assert c.post(path, json=q).status_code == 409 and len(checks) == 2


def test_overlapping_calls_do_not_share_sources(service, monkeypatch):
    c, _ = service
    _, q = _view(c, _files())
    start, release = Event(), Event()
    inspect = reader.pair.inspect

    def blocked(*args):
        start.set()
        assert release.wait(10)
        return inspect(*args)

    monkeypatch.setattr(reader.pair, "inspect", blocked)
    with ThreadPoolExecutor(max_workers=1) as pool:
        try:
            work = pool.submit(c.post, DOWNLOAD, json=q)
            assert start.wait(5)
            for path in reader.ACTIONS:
                assert c.post(path, json={"example": "different"}).status_code == 409
        finally:
            release.set()
        assert work.result().status_code == 200
    _view(c, {"example": "different"})
    assert c.post(DOWNLOAD, json=q).status_code == 409
