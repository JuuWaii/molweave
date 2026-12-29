"""No engine is run. Exercise consent, archived evidence replay, and exact file boundaries."""

import base64
import io
import json
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from zipfile import ZipFile

import numpy as np
from fastapi.testclient import TestClient

from molweave import mrc_handoff
from molweave.compute import _difference as audit
from molweave.compute import _run, _water
from molweave.consent import Previews
from molweave.mrc_handoff import DOWNLOAD, PREVIEW, example
from molweave.server import create_app
from molweave.storage import Store
from molweave.visual import mrc
from tests.compute import test_li_cp as evidence
from tests.compute.test_difference import CUBE, JOB, LOG, RAW, RESULT, reseal
from tests.core import test_li_cp as desk
from tests.core.test_workbench import archive, reset_plan, start, submit

DEMO = {"example": "signed", "confirm_local": True}
SECRET = b"/PRIVATE_INPUT_PATH/PRIVATE_USER.cube; remove all; quit"
INPUT = b"\xef\xbb\xbf" + SECRET + b"\r\n" + example().split(b"\n", 1)[1]


def external(data=INPUT):
    return {
        "content_base64": base64.b64encode(data).decode(),
        "quantity": "difference",
        "confirm_local": True,
    }


def project(p, f):
    return {
        "project_id": p["id"],
        "plan_id": p["selected_plan_id"],
        "updated_at": p["updated_at"],
        "file_id": f["id"],
        "file_sha256": f["sha256"],
        "confirm_local": True,
    }


def confirm(q, v):
    return dict(
        q, preview_id=v["preview_id"], source_sha256=v["source_sha256"], confirm_coordinates=True
    )


def download(c, q, v):
    response = c.post(DOWNLOAD, json=confirm(q, v))
    assert response.status_code == 200 and response.headers["content-type"] == "application/zip", (
        response.content[:160]
    )
    assert "MolWeave-PyMOL-MRC.zip" in response.headers["content-disposition"]
    with ZipFile(io.BytesIO(response.content)) as z:
        assert z.testzip() is None
        files = {k: z.read(k) for k in z.namelist()}
    assert set(v["files"]) <= files.keys()
    for row in files["SHA256SUMS"].decode().splitlines():
        digest, path = row.split("  ")
        assert digest == sha256(files[path]).hexdigest()
    assert sha256(files["field.mrc"]).hexdigest() == v["mrc_sha256"]
    info = json.loads(files["grid.json"])
    assert (
        info["source_sha256"]
        == json.loads(files["manifest.json"])["source_sha256"]
        == v["source_sha256"]
    )
    for k, h in info["numeric_sha256"].items():
        assert sha256(files[k]).hexdigest() == h
    assert v["preview_id"].encode() not in b"".join(files.values())
    assert not any(name.endswith((".pml", ".py", ".exe", ".sh")) for name in files)
    return files


def test_explicit_handoff_roundtrip_without_project(service, tmp_path):
    c, _ = service
    before = set(tmp_path.rglob("*"))
    for q in (external(), DEMO):
        v = submit(c, PREVIEW, **q)
        assert v["source"] == ("file" if "quantity" in q else "example")
        assert v["source_sha256"] == sha256(INPUT if "quantity" in q else example()).hexdigest()
        assert v["shape"] == [9, 7, 5] and v["points"] == 315 and v["atom_count"] == 2
        assert v["has_lithium"] and v["levels"] == [0.001, -0.001] and v["expires_in"] == 600
        commands = v["commands"].splitlines()
        assert commands[:4] == [
            "set normalize_ccp4_maps, 0",
            "load field.mrc, mw_map",
            "load structure.xyz, mw_atoms",
            "unbond (mw_atoms and elem Li), mw_atoms",
        ]
        assert all(
            x.startswith(
                ("set ", "load ", "unbond ", "hide ", "show ", "isosurface ", "color ", "zoom ")
            )
            for x in commands
        )
        files = download(c, q, v)
        assert files["pymol.txt"].decode().strip() == v["commands"]
        assert files["field.cube"].splitlines()[2:] == INPUT.splitlines()[2:]
        assert b"PRIVATE" not in b"".join(files.values()) + json.dumps(v).encode()
        assert c.post(DOWNLOAD, json=confirm(q, v)).status_code == 409
    assert set(tmp_path.rglob("*")) == before


def test_local_protocol_bounds_and_no_implicit_consent(service, monkeypatch):
    c, _ = service
    for headers in ({"X-MolWeave-Token": ""}, {"Origin": "https://untrusted.invalid"}):
        assert c.post(PREVIEW, json=DEMO, headers=headers).status_code == 403
    for request in (
        {},
        {"example": "signed"},
        dict(DEMO, confirm_local=1),
        dict(DEMO, confirm_local=False),
        dict(DEMO, quantity="orbital"),
        dict(DEMO, path=SECRET.decode()),
        dict(external(), quantity="esp"),
        dict(external(), content_base64="==="),
        external(b"\0"),
        external(INPUT + b" 0"),
        external(b"\xff\xfe"),
        external(b"!"),
        dict(external(), file_id="id"),
        dict(external(), example="signed"),
    ):
        r = c.post(PREVIEW, json=request)
        assert r.status_code == 422 and "PRIVATE" not in r.text
    dup = b'{"example":"signed","confirm_local":false,"confirm_local":true}'
    assert c.post(PREVIEW, content=dup, headers={"Content-Type": "application/json"}).status_code == 422
    v = submit(c, PREVIEW, **DEMO)
    assert c.post(DOWNLOAD, json=dict(confirm(DEMO, v), confirm_coordinates=1)).status_code == 422
    assert (
        c.post(
            PREVIEW, json=DEMO, headers={"Content-Length": str(mrc_handoff.MAX_BYTES + 1)}
        ).status_code
        == 413
    )
    monkeypatch.setattr(mrc, "MAX_FILE", 100)
    assert c.post(PREVIEW, json=external()).status_code == 413


def test_recheck_bytes_context_expiry_and_restart(service, tmp_path, monkeypatch):
    c, _ = service
    for changed in (external(INPUT + b"\n"), dict(external(), quantity="orbital"), DEMO):
        q = external()
        v = submit(c, PREVIEW, **q)
        assert c.post(DOWNLOAD, json=confirm(changed, v)).status_code == 409
        assert c.post(DOWNLOAD, json=confirm(q, v)).status_code == 409
    old = confirm(DEMO, submit(c, PREVIEW, **DEMO))
    fresh = confirm(DEMO, submit(c, PREVIEW, **DEMO))
    assert c.post(DOWNLOAD, json=old).status_code == 409
    with TestClient(
        create_app(tmp_path), base_url="http://127.0.0.1:8765", client=("127.0.0.1", 4070)
    ) as other:
        other.headers["X-MolWeave-Token"] = other.get("/api/bootstrap").json()["token"]
        assert other.post(DOWNLOAD, json=fresh).status_code == 409
    monkeypatch.setattr(Previews, "TTL", -1)
    expired = confirm(DEMO, submit(c, PREVIEW, **DEMO))
    assert c.post(DOWNLOAD, json=expired).status_code == 409


def test_parallel_download_cannot_reuse_or_discard_first_authorization(service, monkeypatch):
    c, _ = service
    request = confirm(DEMO, submit(c, PREVIEW, **DEMO))
    entered, release = threading.Event(), threading.Event()
    convert = mrc.convert

    def delayed(*args):
        entered.set()
        assert release.wait(5)
        return convert(*args)

    monkeypatch.setattr(mrc, "convert", delayed)
    with ThreadPoolExecutor(max_workers=1) as executor:
        first = executor.submit(c.post, DOWNLOAD, json=request)
        try:
            assert entered.wait(5)
            assert c.post(DOWNLOAD, json=request).status_code == 409
            assert c.post(PREVIEW, json=DEMO).status_code == 409
        finally:
            release.set()
        assert first.result().status_code == 200
    assert c.post(DOWNLOAD, json=request).status_code == 409


def test_imported_grid_rechecked_without_changing_report_or_project(service, tmp_path):
    c, base, _ = start(service, "description")
    raw = INPUT.decode("utf-8-sig")
    p = submit(c, base + "/cube", system_id="s1", quantity="orbital", text=raw, slice_index=1)
    (f,) = [x for x in p["files"] if x["kind"] == "cube"]
    q = project(p, f)
    v = submit(c, PREVIEW, **q)
    assert (v["source"], v["quantity"]) == ("imported", "orbital") and not p["results"]
    files = download(c, q, v)
    for private in (b"PRIVATE", p["id"].encode(), f["path"].encode()):
        assert private not in b"".join(files.values())
    assert c.get(base).json() == p
    for bad in (
        {"plan_id": "other"},
        {"updated_at": "changed"},
        {"file_sha256": "0" * 64},
        {"file_id": p["id"]},
    ):
        assert c.post(PREVIEW, json={**q, **bad}).status_code == 409
    ticket = confirm(q, submit(c, PREVIEW, **q))
    path = Store(tmp_path).file(p, f)
    path.write_bytes(raw.replace("PRIVATE", "ALTERED").encode())
    assert c.post(DOWNLOAD, json=ticket).status_code == 409
    path.write_bytes(raw.encode())
    assert c.post(DOWNLOAD, json=ticket).status_code == 409
    report = archive(c, base)
    assert report[f["path"]] == raw.encode() and not any(k.endswith(".mrc") for k in report)
    q = project(c.get(base).json(), f)
    ticket = confirm(q, submit(c, PREVIEW, **q))
    reset_plan(c, base, p["plans"][1]["id"])
    assert c.post(DOWNLOAD, json=ticket).status_code == 409


def _auxiliary(job, key):
    """Synthetic 49³ preview markers, not a reference for any electronic structure."""
    sites = np.array([pos for _, pos in job["atoms"]]) / _water.BOHR
    origin = sites.min(axis=0) - 3
    step = (sites.max(axis=0) + 3 - origin) / 48
    lines = [
        "Orbital synthetic" if key == "homo" else "Electron density synthetic",
        "PySCF Version: synthetic",
    ]
    lines.append(" ".join(map(str, [len(sites), *origin])))
    for axis in range(3):
        lines.append(" ".join(map(str, [49, *(step * np.eye(3)[axis])])))
    for (name, _), row in zip(job["atoms"], sites, strict=True):
        lines.append(" ".join(map(str, [_water.NUCLEAR_CHARGE[name], 0, *row])))
    return (
        ("\n".join(lines) + "\n").encode()
        + b"0.2 "
        + (b"-0.2 " if key == "homo" else b"0 ")
        + b"0 " * 5
        + b"\n"
        + b"0 0 0 0 0 0 0\n" * (49**3 // 7 - 1)
    )


def test_lithium_cp_same_run_all_three_fields_and_damaged_evidence(service, monkeypatch, tmp_path):
    # Reconstruct the signed field from the repository's archived Li⁺/water matrices.
    files = {k: evidence.archive(k) for k in (JOB, LOG, RAW, RESULT)}
    job = json.loads(files[JOB])
    e = json.loads(files[RAW])
    field = audit._reconstruct(job, e["shells"], audit._matrix(job, e))
    body = "\n".join(
        " ".join(f"{x:.16E}" for x in row[i : i + 6])
        for row in field.reshape(-1, 65)
        for i in range(0, 65, 6)
    )
    files[CUBE] = _water.header(job, e["input_sha256"]) + (body + "\n").encode()
    previews = {k: _auxiliary(job, k) for k in ("density", "homo")}
    e["preview_sha256"] = {k: sha256(v).hexdigest() for k, v in previews.items()}
    reseal(files, e)
    calls = []

    def worker(engine, exe, work, deadline):
        calls.append(engine)
        assert (work / "job.json").read_bytes() == files[JOB]
        data = json.loads(files[RAW])["calculation"]
        data["density_difference"] = json.loads(files[RESULT])["density_difference"]
        (work / "done.json").write_bytes((json.dumps(data, indent=2, allow_nan=False) + "\n").encode())
        (work / "difference.cube").write_bytes(files[CUBE])
        (work / "difference.json").write_bytes(files[RAW])
        for k, blob in previews.items():
            (work / (k + ".cube")).write_bytes(blob)
        return files[LOG], b"", ""

    monkeypatch.setenv("MOLWEAVE_PYSCF_PYTHON", sys.executable)
    monkeypatch.setattr(_run, "execute", worker)
    c, _ = service
    base, _ = desk.choose(c)
    _, body = desk.ticket(c, base)
    p = desk.run(c, base, body, "success")
    monkeypatch.delenv("MOLWEAVE_PYSCF_PYTHON")
    found = {f["quantity"]: f for f in p["files"] if f["kind"] == "cube"}
    assert set(found) == {"difference", "orbital", "density"}
    for quantity, f in found.items():
        q = project(p, f)
        v = submit(c, PREVIEW, **q)
        assert (v["source"], v["quantity"], v["has_lithium"]) == ("pyscf", quantity, True)
        assert v["source_sha256"] == f["sha256"]
        shown = submit(
            c,
            mrc_handoff.VIEW,
            **q,
            preview_id=v["preview_id"],
            source_sha256=v["source_sha256"],
            confirm_view=True,
        )
        out = download(c, q, v)
        assert shown["grid"] == json.loads(out["grid.json"])
        assert base64.b64decode(shown["mrc_base64"]) == out["field.mrc"]
        if quantity == "difference":
            assert "Li⁺" in v["notes"][0]
            assert out["field.cube"].splitlines()[2:] == files[CUBE].splitlines()[2:]
            grid = np.frombuffer(out["field.mrc"], dtype="<f4", offset=1024).reshape(
                field.shape, order="F"
            )
            assert np.array_equal(field.astype("<f4"), grid)
    assert c.get(base).json() == p and calls == ["pyscf"]
    q = project(p, found["difference"])
    ticket = confirm(q, submit(c, PREVIEW, **q))
    log = next(f for f in p["files"] if f["path"].endswith(LOG))
    Store(tmp_path).file(p, log).write_bytes(b"changed")
    assert c.post(DOWNLOAD, json=ticket).status_code == 409
    assert c.post(PREVIEW, json=q).status_code == 409
