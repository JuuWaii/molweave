"""Offline local project/ZIP checks. Synthetic f0 values test the protocol, not Gemmi physics."""

import csv
import io
import json
import math
import sys
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from threading import Event
from xml.etree import ElementTree
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient

from molweave import __version__, powder, storage
from molweave.compute import _it92, _process
from molweave.compute._it92_worker import encode
from molweave.consent import Previews
from molweave.geometry_source import fingerprint
from molweave.server import create_app
from molweave.visual import formats
from tests.core.test_frame_project import reject, snapshot
from tests.core.test_periodic_neighbors import XYZ, _create
from tests.core.test_powder import SALT, WAVE
from tests.core.test_workbench import submit
from tests.visual.test_structure import CIF, DIMER, POSCAR

CRYSTAL = ("poscar", POSCAR.replace("Silicon", "private-marker"), "bulk")
OTHER = (
    "xyz",
    '2\nLattice="4 0 0 0 4 0 0 0 4" pbc="T T T" private-marker\nNa 0 0 0\nCl 2 2 2',
    "primary",
)
DEFAULT = {"wavelength": WAVE, "two_theta_min": 10.0, "two_theta_max": 90.0}
# Synthetic sites. The second x coordinate depends directly on the b vector.
HEXAGONAL = (
    CIF.replace("5.43", "3.21")
    .replace("_cell_length_c 3.21", "_cell_length_c 5.21")
    .replace("gamma 90", "gamma 120")
    .replace("Si", "Mg")
    .replace(".25 .25 .25", "0 .5 0")
)
COS_120 = (-0.49999999999999983, -0.4999999999999998)


def context(p, sid="s1"):
    return {"system_id": sid, "plan_id": p["selected_plan_id"], "updated_at": p["updated_at"]}


def query(p, sid="s1", **settings):
    return {**context(p, sid), **DEFAULT, **settings}


def confirm(view, mode="geometry"):
    return {
        **{k: view[k] for k in ("system_id", "plan_id", "updated_at", *DEFAULT, "preview_id")},
        "consent": True,
        "mode": mode,
    }


def download(view):
    return {
        k: view[k]
        for k in ("system_id", "plan_id", "updated_at", *DEFAULT, "run_id", "mode", "preview_id")
    }


def unpack(c, base, view):
    resp = c.post(base + "/xrd/download", json=download(view))
    assert resp.status_code == 200, resp.text[:120]
    assert resp.headers["content-disposition"] == 'attachment; filename="MolWeave-xrd.zip"'
    with ZipFile(io.BytesIO(resp.content)) as z:
        assert len(set(z.namelist())) == len(z.namelist())
        files = {k: z.read(k) for k in z.namelist()}
    manifest = json.loads(files["manifest.json"])
    assert set(manifest["files"]) == set(files) and manifest["kind"] == "xrd"
    assert sorted(files["SHA256SUMS"].decode().splitlines()) == sorted(
        f"{sha256(v).hexdigest()}  {k}" for k, v in files.items() if k != "SHA256SUMS"
    )
    assert any(name.startswith("software/") for name in files)
    assert sha256(files["input.json"]).hexdigest() == view["input_sha256"]
    assert sha256(files["cell.xyz"]).hexdigest() == view["structure_sha256"]
    pattern = json.loads(files["pattern.json"])
    assert all(view[k] == v for k, v in pattern.items())
    assert "plan_id" not in pattern and "preview_id" not in pattern and "updated_at" not in pattern
    for secret in (
        "private-marker",
        base.split("/")[-1],
        view["preview_id"],
        c.headers["X-MolWeave-Token"],
    ):
        assert all(secret.encode() not in raw for raw in files.values())
    for name, count in [
        ("peaks", view["peak_count"]),
        ("reflections", view["reflection_count"]),
        ("phases", view["reflection_count"] * len(view["elements"])),
    ]:
        csv_rows = list(csv.DictReader(io.StringIO(files[name + ".csv"].decode("utf-8-sig"))))
        assert len(csv_rows) == count
        if name == "reflections":
            for row, r in zip(csv_rows, view["reflections"], strict=True):
                assert [int(row[k]) for k in "hkl"] == r["hkl"]
                assert float(row["d_A"]) == r["d"]
                assert row["F2_e2"] == ("" if r["f2"] is None else str(r["f2"]))
    svg = files["powder.svg"]
    assert ElementTree.fromstring(svg).tag == "{http://www.w3.org/2000/svg}svg"
    assert not any(s in svg for s in (b"script", b"href", b"file:", b"foreignObject"))
    return files


@pytest.fixture
def synthetic(monkeypatch):
    calls = []
    monkeypatch.setenv(_it92.ENV, sys.executable)

    def substitute(job, target):
        calls.append(job)
        assert job.keys() == {"elements", "s2", "input_sha256", "run_id"}
        assert job["s2"] == sorted(set(job["s2"]))
        assert target == _it92.target()
        return encode(
            {
                "job_sha256": sha256(encode(job)).hexdigest(),
                "gemmi_version": "0.7.5",
                "f0": [[8.0 + i for i, _ in enumerate(job["elements"])] for _ in job["s2"]],
            }
        )

    monkeypatch.setattr(_it92, "calculate", substitute)
    return calls


@pytest.mark.parametrize("crystal", [CRYSTAL, OTHER, ("cif", CIF, "bulk")])
def test_no_engine_geometry_archive_old_project_before_plan(service, crystal, monkeypatch, tmp_path):
    monkeypatch.delenv(_it92.ENV, raising=False)
    c, base, p = _create(service, crystal)
    path = tmp_path / p["id"] / "project.json"
    data = json.loads(path.read_bytes())
    data["version"] = "0.58.0"
    path.write_bytes(storage.encode(data))
    before = snapshot(tmp_path)
    v = submit(c, base + "/xrd/preview", **query(p))
    assert not v["available"] and v["can_save"] and v["producer_version"] == __version__
    assert bool(v["warnings"]) == (crystal[0] == "cif")
    files = unpack(c, base, v)
    assert not {"it92-request.json", "factors.json"} & files.keys()
    assert all(b"private-marker" not in value for value in files.values())
    reject(c, base + "/xrd/save", confirm(v, "it92"))
    assert before == snapshot(tmp_path)
    v = submit(c, base + "/xrd/preview", **query(p))
    result = submit(c, base + "/xrd/save", **confirm(v))
    p = result["project"]
    assert not p["results"] and not p["selected_plan_id"] and p["version"] == "0.58.0"
    assert p == c.get(base).json()
    run = p["xrd_runs"][0]
    assert run["mode"] == "geometry" and "bundle" not in run
    selected = submit(c, base + "/select", plan_id="cp2k-pbe")
    reject(c, base + "/xrd/download", download(result["view"]))
    assert selected["xrd_runs"] == [run]
    new = submit(c, base + "/xrd/result", **context(selected), run_id=run["run_id"])
    assert new["reflections"] == v["reflections"] and not new["can_save"]
    assert unpack(c, base, new)["input.json"] == files["input.json"]


def test_factor_order_archive_no_probe_and_engine_free_restart(
    service, synthetic, monkeypatch, tmp_path
):
    c, base, p = _create(service, CRYSTAL, ("poscar", SALT, "bulk"))
    v = submit(c, base + "/xrd/preview", **query(p, "s2"))
    assert not synthetic and v["available"] and v["elements"] == ["Na", "Cl"]
    payload = confirm(v, "it92")
    saved = submit(c, base + "/xrd/save", **payload)
    p = saved["project"]
    v = saved["view"]
    before = snapshot(tmp_path)
    reject(c, base + "/xrd/save", payload)
    assert len(synthetic) == 1 and v["mode"] == "it92"
    files = unpack(c, base, v)
    assert json.loads(files["it92-request.json"]) == synthetic[0]
    assert (
        json.loads(files["factors.json"])["job_sha256"]
        == sha256(files["it92-request.json"]).hexdigest()
    )
    assert all(r["f0"] == [8.0, 9.0] for r in v["reflections"])
    assert next(r["f2"] for r in v["reflections"] if r["hkl"] == [1, 1, 1]) == 16
    rid = v["run_id"]
    reject(c, base + "/xrd/result", {**context(p), "run_id": rid})
    monkeypatch.delenv(_it92.ENV)
    with TestClient(
        create_app(tmp_path), base_url="http://127.0.0.1:8765", client=("127.0.0.1", 3070)
    ) as other:
        other.headers["X-MolWeave-Token"] = other.get("/api/bootstrap").json()["token"]
        reject(other, base + "/xrd/download", download(v))
        got = submit(other, base + "/xrd/result", **context(p, "s2"), run_id=rid)
        assert not got["available"] and got["peaks"] == v["peaks"]
        assert unpack(other, base, got) == files
    assert len(synthetic) == 1 and snapshot(tmp_path) == before


@pytest.mark.parametrize("origin", [0, 1])
def test_cif_libm_replay_preserves_archived_basis_and_signed_job(
    service, synthetic, monkeypatch, tmp_path, origin
):
    cosine = math.cos

    def host(index):
        monkeypatch.setattr(
            math, "cos", lambda x: COS_120[index] if x == math.radians(120) else cosine(x)
        )

    host(origin)
    c, base, p = _create(service, ("cif", HEXAGONAL, "bulk"))
    path = tmp_path / p["id"] / "project.json"
    doc = json.loads(path.read_bytes())
    doc["version"] = "0.58.0"
    path.write_bytes(storage.encode(doc))
    preview = submit(c, base + "/xrd/preview", **query(p))
    saved = submit(c, base + "/xrd/save", **confirm(preview, "it92"))
    view = saved["view"]
    files = unpack(c, base, view)
    before = snapshot(tmp_path)

    host(1 - origin)
    local = formats.read_cif(HEXAGONAL)
    assert local.cell[1][0] != view["cell"][1][0]
    assert local.atoms[1]["x"] != view["atoms"][1]["xyz"][0]
    other = powder.geometry(local.cell, local.atoms, **DEFAULT)
    assert {tuple(r["hkl"]): r["d"] for r in other["reflections"]} != {
        tuple(r["hkl"]): r["d"] for r in view["reflections"]
    }
    monkeypatch.delenv(_it92.ENV)
    with TestClient(
        create_app(tmp_path), base_url="http://127.0.0.1:8765", client=("127.0.0.1", 3070)
    ) as fresh:
        fresh.headers["X-MolWeave-Token"] = fresh.get("/api/bootstrap").json()["token"]
        p = fresh.get(base).json()
        data = submit(fresh, base + "/xrd/result", **context(p), run_id=view["run_id"])
        assert not data["available"] and data["reflections"] == view["reflections"]
        assert unpack(fresh, base, data) == files
        assert submit(fresh, base + "/xrd/preview", **query(p))["cell"] == view["cell"]
        assert snapshot(tmp_path) == before and len(synthetic) == 1

        for suffix in ("-original.cif", ".xyz", "-atoms.csv"):
            f = next(row for row in p["files"] if row["path"].endswith(suffix))
            file = path.parent / "files" / f["bundle"] / f["path"]
            raw = file.read_bytes()
            file.write_bytes(b"!" + raw[1:])
            reject(fresh, base + "/xrd/result", {**context(p), "run_id": view["run_id"]})
            file.write_bytes(raw)

        # Re-hashing a different source does not allow even a last-bit change
        # to the projected sites. Check preview independently of the run digest.
        doc = json.loads(path.read_bytes())
        st = doc["structures"][0]
        changed = st["original"].replace("0 .5 0", "0 .5000000000000001 0")
        assert formats.read_cif(changed, archived_cell=st["cell"]).atoms != st["atoms"]
        st["original"] = doc["systems"][0]["text"] = changed
        item = next(row for row in doc["files"] if row["path"].endswith("-original.cif"))
        content = changed.encode()
        (path.parent / "files" / item["bundle"] / item["path"]).write_bytes(content)
        item.update(size=len(content), sha256=sha256(content).hexdigest())
        path.write_bytes(storage.encode(doc))
        reject(fresh, base + "/xrd/preview", query(p))


def test_cif_replay_requires_one_consistent_cell_reconstruction(monkeypatch):
    archived = formats.read_cif(HEXAGONAL)
    bad = [row.copy() for row in archived.cell]
    bad[0][0] = math.nextafter(bad[0][0], math.inf)
    with pytest.raises(ValueError, match="存档晶胞"):
        formats.read_cif(HEXAGONAL, archived_cell=bad)
    # Neither an impossible projection nor a two-step libm change is allowed.
    bad = [row.copy() for row in archived.cell]
    bad[2][1] = 0.0
    with pytest.raises(ValueError, match="存档晶胞"):
        formats.read_cif(HEXAGONAL, archived_cell=bad)
    cosine = math.cos
    changed = math.nextafter(math.nextafter(cosine(math.radians(120)), 0.0), 0.0)
    monkeypatch.setattr(math, "cos", lambda x: changed if x == math.radians(120) else cosine(x))
    with pytest.raises(ValueError, match="存档晶胞"):
        formats.read_cif(HEXAGONAL, archived_cell=archived.cell)


@pytest.mark.parametrize(
    "item",
    [
        ("poscar", POSCAR, "surface"),
        ("poscar", POSCAR, "adsorbate"),
        ("xyz", DIMER, "primary"),
        ("poscar", POSCAR.replace("Silicon", "Slab"), "primary"),
        ("xyz", XYZ, "bulk"),
        ("xyz", OTHER[1].replace("T T T", "T T F"), "primary"),
    ],
)
def test_non_bulk(service, item):
    c, b, p = _create(service, item)
    reject(c, b + "/xrd/preview", query(p), 422)


def test_empty_window_and_quota(service, synthetic, tmp_path, monkeypatch):
    c, base, p = _create(service, CRYSTAL)
    api = base + "/xrd/"
    before = snapshot(tmp_path)
    v = submit(c, api + "preview", **query(p, two_theta_min=0, two_theta_max=1))
    assert not v["available"] and not v["peaks"] and v["warnings"]
    unpack(c, base, v)
    reject(c, api + "save", confirm(v, "it92"))
    with monkeypatch.context() as m:
        m.setattr(storage, "MAX_FILES", len(p["files"]) + 1)
        v = submit(c, api + "preview", **query(p))
        assert not v["can_save"]
        reject(c, api + "save", confirm(v))
    assert snapshot(tmp_path) == before
    for _ in range(8):
        v = submit(c, api + "preview", **query(p, two_theta_max=18))
        p = submit(c, api + "save", **confirm(v))["project"]
    v = submit(c, api + "preview", **query(p))
    assert not v["can_save"] and "8" in v["detail"]
    reject(c, api + "save", confirm(v, "it92"))
    assert not synthetic and len(c.get(base).json()["xrd_runs"]) == 8


def test_payload_guards(service):
    c, base, p = _create(service, CRYSTAL)
    url = base + "/xrd/preview"
    q = query(p)
    for field, values in {
        "wavelength": [False, None, "1", 0, 0.499, 3.001],
        "two_theta_min": [-1, 90, 91],
        "two_theta_max": [False, 10, 166],
        "plan_id": [1],
        "system_id": ["../s1", 0],
        "gemmi": ["private-marker"],
    }.items():
        for value in values:
            reject(c, url, {**q, field: value}, 422)
    for key in q:
        reject(c, url, {k: v for k, v in q.items() if key != k}, 422)
    for raw in (
        json.dumps(q)[:-1] + ',"wavelength":1.2}',
        json.dumps(q).replace("1.540598", "1e500"),
        "{",
    ):
        assert c.post(url, content=raw, headers={"Content-Type": "application/json"}).status_code == 422
    reject(c, url + "?foo=1", q, 422)
    reject(c, url, {**q, "x": "a" * 4000}, 413)
    for header, code in [
        ("Origin", 403),
        ("X-MolWeave-Token", 403),
        ("Authorization", 422),
        ("X-API-Key", 422),
    ]:
        assert c.post(url, json=q, headers={header: "private-marker"}).status_code == code


def test_approval_binding_and_expiry(service, synthetic, monkeypatch, tmp_path):
    c, base, p = _create(service, CRYSTAL, CRYSTAL)
    _, other, p2 = _create(service, CRYSTAL, CRYSTAL)
    api = base + "/xrd/"
    before = snapshot(tmp_path)

    def view():
        return submit(c, api + "preview", **query(p))

    v = view()
    reject(c, other + "/xrd/save", {**confirm(v, "it92"), **context(p2)})
    reject(c, api + "save", confirm(v, "it92"))
    for changes, code in [
        ({"wavelength": 1.6}, 409),
        ({"system_id": "s2"}, 409),
        ({"plan_id": "cp2k-pbe"}, 409),
        ({"consent": False}, 403),
        ({"updated_at": "older"}, 409),
    ]:
        payload = confirm(view(), "it92")
        reject(c, api + "save", {**payload, **changes}, code)
        reject(c, api + "save", payload)
    v = view()
    reject(c, api + "save", {**confirm(v), "consent": 1}, 422)
    reject(c, api + "save", {**confirm(v), "script": "private-marker"}, 422)
    reject(c, api + "download", {**download(v), "mode": "it92"})
    reject(c, api + "download", {**download(v), "two_theta_max": 80})
    view()
    reject(c, api + "download", download(v))
    with monkeypatch.context() as m:
        m.setattr(Previews, "TTL", -1)
        expired = view()
        reject(c, api + "save", confirm(expired))
        reject(c, api + "download", download(expired))
    v = view()
    monkeypatch.delenv(_it92.ENV)
    reject(c, api + "save", confirm(v, "it92"))
    assert not synthetic and before == snapshot(tmp_path)


def test_failed_external_or_changed_project_is_never_saved(service, synthetic, monkeypatch, tmp_path):
    c, base, p = _create(service, CRYSTAL)
    api = base + "/xrd/"
    before = snapshot(tmp_path)
    real = _it92.calculate
    for raw in [b"private-marker", b"{}", b"null", b'{"f0":[[9]]}', b"0" * (_it92.MAX_OUTPUT + 1)]:
        monkeypatch.setattr(_it92, "calculate", lambda job, target, raw=raw: raw)
        payload = confirm(submit(c, api + "preview", **query(p)), "it92")
        reject(c, api + "save", payload)
        reject(c, api + "save", payload)
    assert before == snapshot(tmp_path)
    doc = tmp_path / p["id"] / "project.json"

    def changed(job, target):
        doc.write_bytes(storage.encode({**json.loads(doc.read_bytes()), "name": "newer"}))
        return real(job, target)

    monkeypatch.setattr(_it92, "calculate", changed)
    reject(c, api + "save", confirm(submit(c, api + "preview", **query(p)), "it92"))
    assert c.get(base).json() == {**p, "name": "newer"} and len(synthetic) == 1


def test_double_submit_only_once(service, synthetic, monkeypatch):
    c, base, p = _create(service, CRYSTAL)
    entered, proceed = Event(), Event()
    execute = _it92.calculate

    def gate(job, target):
        entered.set()
        assert proceed.wait(6)
        return execute(job, target)

    monkeypatch.setattr(_it92, "calculate", gate)
    payload = confirm(submit(c, base + "/xrd/preview", **query(p)), "it92")
    with ThreadPoolExecutor(max_workers=1) as pool:
        first = pool.submit(c.post, base + "/xrd/save", json=payload)
        try:
            assert entered.wait(5)
            reject(c, base + "/xrd/save", payload)
        finally:
            proceed.set()
        assert first.result().status_code == 200
    assert len(synthetic) == len(c.get(base).json()["xrd_runs"]) == 1


@pytest.mark.parametrize(
    "changed",
    [
        "input.json",
        "pattern.json",
        "factors.json",
        "source",
        "header",
        "files",
        "phase",
        "d",
        "f0",
        "job",
        "event",
    ],
)
def test_history_corruption_fails_closed(service, synthetic, tmp_path, changed):
    c, base, p = _create(service, CRYSTAL)
    api = base + "/xrd/"
    result = submit(c, api + "save", **confirm(submit(c, api + "preview", **query(p)), "it92"))
    p, v = result["project"], result["view"]
    root = tmp_path / p["id"]
    path = root / "project.json"
    raw = json.loads(path.read_bytes())
    index = raw["xrd_runs"][0]
    directory = root / "files" / index["bundle"]
    if changed == "source":
        f = next(f for f in p["files"] if f["path"].endswith(".xyz"))
        (root / "files" / f["bundle"] / f["path"]).write_bytes(b"changed")
    elif changed == "header":
        index["header"]["wavelength"] = 1.0
    elif changed == "event":
        raw["events"].pop()
    elif changed == "files":
        (directory / "factors.json").unlink()
    elif changed in ("phase", "d", "f0", "job"):
        name = "factors.json" if changed == "job" else "pattern.json"
        f = directory / name
        blob = json.loads(f.read_bytes())
        if changed == "phase":
            blob["reflections"][1]["phase"][0][0] = 0.5
        elif changed == "d":
            row = blob["reflections"][1]
            row["d"] = math.nextafter(row["d"], math.inf)
        elif changed == "f0":
            blob["reflections"][1]["f0"][0] += 2**-20  # one float32 step at 8
        else:
            blob["job_sha256"] = "0" * 64
        f.write_bytes(encode(blob))
        index["size"] = sum(entry.stat().st_size for entry in directory.iterdir())
        index["sha256"][name] = sha256(f.read_bytes()).hexdigest()
        raw["events"][-1]["index_sha256"] = fingerprint(index)
    else:
        (directory / changed).write_bytes(b"bad")
    path.write_bytes(storage.encode(raw))
    before = snapshot(tmp_path)
    reject(c, api + "result", {**context(p), "run_id": v["run_id"]})
    reject(c, api + "download", download(v))
    assert snapshot(tmp_path) == before and len(synthetic) == 1


def test_fixed_worker_version_timeout_and_redacted_errors(tmp_path, monkeypatch):
    monkeypatch.setenv(_it92.ENV, "relative/python")
    assert _it92.target() is None
    monkeypatch.setenv(_it92.ENV, sys.executable)
    home = tmp_path / "private-marker"
    home.mkdir()
    script = home / "_it92_worker.py"
    monkeypatch.setattr(_process, "__file__", str(home / "_process.py"))
    job = {"elements": ["Si"], "s2": [0.2], "run_id": "0" * 12, "input_sha256": "f" * 64}
    for line, reason in [
        ("raise SystemExit('IT92_VERSION')", "0.7.5"),
        ("raise SystemExit('IT92_ELEMENT')", "元素"),
        ("raise SystemExit('private-marker')", "未能完成"),
    ]:
        script.write_text(line, encoding="ascii")
        with pytest.raises(storage.Conflict, match=reason) as exc:
            _it92.calculate(job, _it92.target())
        assert "private-marker" not in str(exc.value)
    script.write_text("import time;time.sleep(15)", encoding="ascii")
    monkeypatch.setattr(_it92, "TIMEOUT", 0.2)
    with pytest.raises(storage.Conflict, match="超时"):
        _it92.calculate(job, _it92.target())
    assert _it92.capability(["Es"], _it92.target())[0] is False


@pytest.mark.parametrize("value", [False, 1, 1.1, 0.0, -1.0, 15.0, None, "9"])
def test_raw_it92_checks(value):
    job = {"elements": ["Si"], "s2": [0.2], "run_id": "0" * 12, "input_sha256": "f" * 64}
    response = {
        "gemmi_version": "0.7.5",
        "job_sha256": sha256(encode(job)).hexdigest(),
        "f0": [[value]],
    }
    with pytest.raises(ValueError):
        _it92.verify(job, encode(response))


def test_late_mutation_and_ordinary_report_independence(service, synthetic, tmp_path, monkeypatch):
    from molweave import report, xrd_export

    c, base, p = _create(service, CRYSTAL)
    p = submit(c, base + "/select", plan_id="cp2k-pbe")
    api = base + "/xrd/"
    saved = submit(c, api + "save", **confirm(submit(c, api + "preview", **query(p)), "it92"))
    path = tmp_path / p["id"]
    full = json.loads((path / "project.json").read_bytes())
    exported = report.snapshot(full, [], storage.timestamp())
    assert "xrd_runs" not in exported and exported["results"] == []
    assert saved["project"]["files"] == p["files"]
    bundle = path / "files" / full["xrd_runs"][0]["bundle"]
    original = xrd_export.archive

    def invalidate(pattern):
        raw = original(pattern)
        (bundle / "factors.json").unlink()
        return raw

    monkeypatch.setattr(xrd_export, "archive", invalidate)
    reject(c, api + "download", download(saved["view"]))
    assert len(synthetic) == 1


def test_same_inputs_do_not_authorize_a_transplanted_archive(service, tmp_path):
    from shutil import copytree

    c, b, p = _create(service, CRYSTAL)
    _, other, p2 = _create(service, CRYSTAL)
    api = b + "/xrd/"
    result = submit(c, api + "save", **confirm(submit(c, api + "preview", **query(p))))
    master = tmp_path / p["id"]
    second = tmp_path / p2["id"]
    a = json.loads((master / "project.json").read_bytes())
    doc = second / "project.json"
    raw = json.loads(doc.read_bytes())
    raw["xrd_runs"] = a["xrd_runs"]
    key = raw["xrd_runs"][0]["bundle"]
    copytree(master / "files" / key, second / "files" / key)
    raw["events"].append(a["events"][-1])
    doc.write_bytes(storage.encode(raw))
    reject(c, other + "/xrd/result", {**context(p2), "run_id": result["view"]["run_id"]})


def test_misconfigured_engine_and_unsupported_element_do_not_start(service, synthetic):
    c, b, p = _create(service, ("poscar", POSCAR.replace("\nSi\n", "\nEs\n"), "bulk"))
    view = submit(c, b + "/xrd/preview", **query(p))
    assert not view["available"] and view["elements"] == ["Es"] and "IT92" in view["detail"]
    reject(c, b + "/xrd/save", confirm(view, "it92"))
    assert not synthetic
