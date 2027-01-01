"""Same-origin rehearsal, ephemeral grants and strictly replayed optional archives."""

import csv
import io
import json
import threading
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient
from rdkit import Chem

from molweave import __version__, path_report
from molweave.consent import Previews
from molweave.path_geometry import EXAMPLE
from molweave.path_seed import MAX_BYTES
from molweave.server import create_app
from molweave.storage import Store, encode
from tests.compute.xtb_thermo_fixture import seed
from tests.core.test_isotopes import _no_execution, _project_files
from tests.core.test_xtb_pair import Pair

ROOT = "/api/path-seed/"
XYZ = {"kind": "xyz", "a": EXAMPLE[0].replace("Formic acid A", "LOCAL-PRIVATE"), "b": EXAMPLE[1]}


def call(c, action, body, status=200):
    r = c.post(ROOT + action, json=body)
    assert r.status_code == status, r.text[:256]
    assert r.headers["cache-control"] == "no-store" and b"LOCAL-PRIVATE" not in r.content
    if status != 200:
        assert set(r.json()) == {"error"}
    if r.headers["content-type"] == "application/zip":
        assert r.headers["content-disposition"].endswith('filename="MolWeave-path-seed.zip"')
        return r.content
    return r.json()


def prepare(c, source=None):
    source = source or {"kind": "example"}
    v = call(c, "inspect", {"source": source})
    assert not v["blockers"] and "preview_id" not in v and v["kind"] == source["kind"]
    return {
        "source": source,
        "source_digest": v["source_digest"],
        "images": 7,
        "atoms": [4, 1, 3, 5],
        "direction": "positive",
        "method": "arc",
        "state_confirmed": True,
        "mapping_confirmed": True,
    }


def reviewed(c, q):
    path = call(c, "preview", q)
    assert path["ready"] and path["expires_in"] == 600
    return path, {"input": q, "preview_id": path["preview_id"], "confirmed": True}


def report(blob, view):
    with ZipFile(io.BytesIO(blob)) as z:
        data = {k: z.read(k) for k in z.namelist()}
    assert len(data) == len(z.namelist())
    assert json.loads(data["manifest.json"])["files"] == sorted(data)
    checksums = data.pop("SHA256SUMS")
    assert (
        checksums
        == "".join(f"{sha256(v).hexdigest()}  {k}\n" for k, v in sorted(data.items())).encode()
    )
    raw = b"".join(data.values())
    for name in (
        "LOCAL-PRIVATE",
        view["preview_id"],
        view["source_digest"],
        "preview_id",
        "updated_at",
        "project_id",
        "run_id",
    ):
        assert name.encode() not in raw
    doc = json.loads(data["review.json"])
    assert doc["schema"] == "molweave.path-seed/1" and doc["version"] == __version__
    for k in (
        "frames",
        "images",
        "method",
        "direction",
        "turn_deg",
        "moving",
        "alignment",
        "atoms",
        "bonds",
        "kind",
        "a",
        "b",
    ):
        assert doc[k] == view[k]
    for k in "ab":
        assert sha256(data[k.upper() + ".xyz"]).hexdigest() == doc[k]["geometry_sha256"]
    assert sha256(data["path.xyz"]).hexdigest() == doc["path_sha256"]
    lines = data["path.xyz"].decode().splitlines()
    rows = list(csv.DictReader(io.StringIO(data["frames.csv"].decode("utf-8-sig"))))
    assert len(lines) == len(rows) * (view["atoms_count"] + 2)
    for f, row in zip(view["frames"], rows, strict=True):
        assert int(row["image"]) == f["index"] and float(row["fraction"]) == f["t"]
        assert float(row["dihedral_deg"]) == f["dihedral_deg"]
        assert float(row["kl_Angstrom"]) == f["kl_angstrom"] == f["closest"]["distance"]
        assert float(row["nearest_Angstrom"]) == f["closest"]["distance"]
        block = "\n".join(lines[: view["atoms_count"] + 2]) + "\n"
        mol = Chem.MolFromXYZBlock(block)
        assert mol is not None and mol.GetNumAtoms() == view["atoms_count"]
        for idx, atom in enumerate(f["atoms"]):
            assert mol.GetAtomWithIdx(idx).GetSymbol() == atom["element"]
            assert list(mol.GetConformer().GetAtomPosition(idx)) == pytest.approx(
                [atom[k] for k in "xyz"], abs=1e-13, rel=0
            )
        assert int(lines.pop(0)) == view["atoms_count"]
        assert lines.pop(0) == "MolWeave Angstrom"
        for a in f["atoms"]:
            element, *xyz = lines.pop(0).split()
            assert element == a["element"] and list(map(float, xyz)) == [a[key] for key in "xyz"]
    return doc


def test_example_and_plain_are_independent_one_shot_without_writes(service, tmp_path, monkeypatch):
    c = service[0]
    _no_execution(monkeypatch)
    before = _project_files(tmp_path)
    demo = prepare(c)
    local = prepare(c, XYZ)
    assert demo["source_digest"] != local["source_digest"]
    for q in (demo, local):
        path, dl = reviewed(c, q)
        doc = report(call(c, "download", dl), path)
        assert "archive_sha256" not in doc and doc["charge"] == 0 and doc["multiplicity"] == 1
        call(c, "download", dl, 409)
        problem = call(c, "preview", dict(q, method="linear", direction=None))
        assert not problem["ready"] and problem["frames"][3]["risks"]
        assert problem["preview_id"] is None and problem["expires_in"] == 0
        call(c, "download", dict(dl, input=dict(q, method="linear", direction=None)), 409)
    assert _project_files(tmp_path) == before


def test_explicit_permissions_original_binding_and_expiry(service, tmp_path, monkeypatch):
    c = service[0]
    q = prepare(c, XYZ)
    for key in ("state_confirmed", "mapping_confirmed"):
        call(c, "preview", dict(q, **{key: False}), 403)
    rev = dict(XYZ, a=XYZ["a"] + "\n")
    assert prepare(c, rev)["source_digest"] != q["source_digest"]
    call(c, "preview", dict(q, source=rev), 409)
    for changes in ({"images": 5}, {"atoms": [2, 1, 3, 5]}, {"direction": "negative"}, {"source": rev}):
        _, dl = reviewed(c, q)
        call(c, "download", dict(dl, input=dict(q, **changes)), 409)
        call(c, "download", dl, 409)
    _, dl = reviewed(c, q)
    call(c, "download", dict(dl, confirmed=False), 403)
    call(c, "download", dl, 409)
    _, dl = reviewed(c, q)
    call(c, "download", dict(dl, frames=[]), 422)
    call(c, "download", dl, 409)
    _, dl = reviewed(c, q)
    with TestClient(
        create_app(tmp_path), base_url="http://127.0.0.1:8765", client=("127.0.0.1", 4071)
    ) as other:
        other.headers["X-MolWeave-Token"] = other.get("/api/bootstrap").json()["token"]
        call(other, "download", dl, 409)
    assert call(c, "revoke", {"preview_id": dl["preview_id"]}) == {"revoked": True}
    call(c, "download", dl, 409)
    call(c, "revoke", {"preview_id": dl["preview_id"]}, 409)
    monkeypatch.setattr(Previews, "TTL", 0)
    v = call(c, "preview", q)
    call(c, "download", dict(dl, preview_id=v["preview_id"]), 409)


def test_only_bounded_same_origin_local_json_and_strict_schema(service):
    c = service[0]
    q = prepare(c)
    for changes in (
        {"images": 7.0},
        {"images": "7"},
        {"atoms": [4, 1, 3, True]},
        {"mapping_confirmed": 1},
        {"archive_sha256": {}},
        {"frames": []},
        {"direction": "auto"},
        {"moving": [3, 5]},
        {"source": dict(XYZ, kind="xtb")},
        {"source": dict(XYZ, path="LOCAL-PRIVATE")},
        {"source": dict(XYZ, verified=True)},
    ):
        call(c, "preview", dict(q, **changes), 422)
    for header, status in (
        ({"X-MolWeave-Token": "bad"}, 403),
        ({"Origin": "https://other.invalid"}, 403),
        ({"Content-Type": "text/plain"}, 415),
        ({"X-MolWeave-XYZ": "bad"}, 422),
        ({"Authorization": "bad"}, 422),
        ({"X-API-Key": "bad"}, 422),
    ):
        assert c.post(ROOT + "preview", json=q, headers=header).status_code == status
    assert c.post(ROOT + "inspect?x=y", json={"source": XYZ}).status_code == 422
    for raw in (
        b'{"source":{"kind":"example","kind":"xtb"}}',
        b'{"source":NaN}',
        b"\xff",
        b'{"source":[]}',
        b'{"source":{"kind":"xyz","a":"\xed\xa0\x80"}}',
    ):
        assert (
            c.post(
                ROOT + "inspect", headers={"Content-Type": "application/json"}, content=raw
            ).status_code
            == 422
        )
    call(c, "inspect", {"source": dict(XYZ, a="x" * 32769)}, 413)
    call(c, "inspect", {"source": dict(XYZ, b="x" * MAX_BYTES)}, 413)
    call(c, "inspect", {"source": dict(XYZ, b=XYZ["b"] * 2)}, 422)


def test_simultaneous_download_and_revocation_during_generation(service, monkeypatch):
    c = service[0]
    q = prepare(c)
    _, dl = reviewed(c, q)
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(c.post, ROOT + "download", json=dl) for _ in range(2)]
        assert sorted(f.result(timeout=15).status_code for f in futures) == [200, 409]
    _, dl = reviewed(c, q)
    archive = path_report.archive
    ready, release = threading.Event(), threading.Event()

    def pause(v):
        blob = archive(v)
        ready.set()
        assert release.wait(10)
        return blob

    monkeypatch.setattr(path_report, "archive", pause)
    with ThreadPoolExecutor(max_workers=1) as pool:
        req = pool.submit(call, c, "download", dl, 409)
        try:
            assert ready.wait(10)
            call(c, "revoke", {"preview_id": dl["preview_id"]})
        finally:
            release.set()
        req.result(timeout=15)


@pytest.fixture
def projects(service, tmp_path, monkeypatch):
    store = Store(tmp_path)
    a, b = (tmp_path / seed(store, xyz=xyz)["id"] for xyz in EXAMPLE)
    _no_execution(monkeypatch)
    api = Pair(service[0], a, b)
    api.query.update(symmetry_number=1)
    api.query["other"].update(symmetry_number=1)
    return api, {"kind": "xtb", "project_id": a.name, "query": api.query}


def test_synthetic_tight_pair_reads_both_originals_and_isolates_consents(projects, tmp_path):
    api, source = projects
    c = api.c
    before = _project_files(tmp_path)
    old = api.grant()
    q = prepare(c, source)
    path, dl = reviewed(c, q)
    call(c, "revoke", {"preview_id": old["preview_id"]}, 409)
    api.call("revoke", {"preview_id": dl["preview_id"]}, 409)
    doc = report(call(c, "download", dl), path)
    assert doc["kind"] == "xtb"
    for key, directory in (("a", api.a), ("b", api.b)):
        p = json.loads((directory / "project.json").read_text(encoding="utf-8"))
        assert doc["archive_sha256"][key]["geometry_sha256"] == p["results"][-1]["geometry_sha256"]
        assert directory.name not in json.dumps(doc)
    assert api.call("download", old)
    assert _project_files(tmp_path) == before
    for path in (api.a / "project.json", api.b / "project.json"):
        _, dl = reviewed(c, q)
        original = path.read_bytes()
        path.write_bytes(encode(dict(json.loads(original), name="LOCAL-PRIVATE")))
        call(c, "download", dl, 409)
        path.write_bytes(original)
        call(c, "download", dl, 409)
    call(c, "inspect", {"source": dict(source, project_id=api.b.name)}, 409)
    call(
        c,
        "inspect",
        {
            "source": dict(
                source, query=dict(api.query, other=dict(api.other, geometry_sha256="0" * 64))
            )
        },
        409,
    )
    assert _project_files(tmp_path) == before


def test_archived_files_rechecked_including_after_zip_generation(projects, monkeypatch):
    api, source = projects
    q = prepare(api.c, source)
    archive = path_report.archive
    for root, name in ((api.a, "s1-xtb-frequencies-hessian.json"), (api.b, "relaxed.xyz")):
        file = next(root.rglob(name))
        original = file.read_bytes()
        _, dl = reviewed(api.c, q)

        def replace(v, path=file, data=original):
            blob = archive(v)
            path.write_bytes(data[:-1] + b"?")
            return blob

        monkeypatch.setattr(path_report, "archive", replace)
        call(api.c, "download", dl, 409)
        call(api.c, "preview", q, 409)
        file.unlink()
        call(api.c, "inspect", {"source": source}, 409)
        file.write_bytes(original)
        call(api.c, "download", dl, 409)
    assert call(api.c, "preview", q)["ready"]
