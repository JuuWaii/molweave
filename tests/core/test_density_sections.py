"""Read-only, project-bound views of water CP jobs. Default tests do not launch PySCF."""

import csv
import io
import json
import os
import sys
import time
from copy import deepcopy
from hashlib import sha256

import numpy as np
import pytest
from PIL import Image

from molweave import difference, difference_plot, rendering
from molweave.compute import _run
from molweave.storage import Store
from tests.compute.test_difference import CUBE, JOB, LOG, RAW, RESULT
from tests.compute.test_difference import replay as replay  # noqa: PLC0414 - pytest fixture
from tests.core.test_workbench import archive, reset_plan, start, submit


def execute(c, base, plan):
    job = submit(c, base + "/run", engine="pyscf", consent=True, plan_id=plan)
    deadline = time.monotonic() + 310
    while job["status"] in {"queued", "running"} and time.monotonic() < deadline:
        time.sleep(0.05)
        job = c.get("/api/jobs/" + job["id"]).json()
    assert job["status"] == "success", job
    saved = c.get(base)
    assert saved.status_code == 200
    return saved.json()


@pytest.fixture()
def recorded(service, monkeypatch, replay):
    """Replay the compute test's archived SCFs. Verify and sample through the real parent."""
    c, base, p = start(service, "xyz", "hf-sto3g")
    calls = []

    def worker(engine, exe, work, deadline):
        calls.append(engine)
        assert engine == "pyscf" and (work / "job.json").read_bytes() == replay[JOB]
        data = json.loads(replay[RAW])["calculation"]
        data["density_difference"] = json.loads(replay[RESULT])["density_difference"]
        (work / "done.json").write_bytes(_run._json(data))
        (work / "difference.cube").write_bytes(replay[CUBE])
        (work / "difference.json").write_bytes(replay[RAW])
        return replay[LOG], b"", ""

    monkeypatch.setenv("MOLWEAVE_PYSCF_PYTHON", sys.executable)
    monkeypatch.setattr(_run, "execute", worker)
    assert (
        c.post(
            base + "/run", json={"engine": "pyscf", "consent": False, "plan_id": "hf-sto3g"}
        ).status_code
        == 403
    )
    saved = execute(c, base, p["selected_plan_id"])
    monkeypatch.delenv("MOLWEAVE_PYSCF_PYTHON")
    (r,) = saved["results"]
    query = {k: r[k] for k in ("plan_id", "run_id", "system_id")}
    assert r["density_difference"] and saved["events"][-1]["difference_sha256"]
    yield c, base, saved, query
    assert calls == ["pyscf"]  # selecting, reading and exporting cannot invoke a worker


def check_planes(c, base, q, files):
    url = base + difference.ACTION
    view = submit(c, url, **q)
    assert json.loads(files["manifest.json"])["pyscf_difference_count"] == 1
    assert (view["axis"], view["index"], view["coordinate_angstrom"]) == ("z", 33, 0)
    assert [a["index"] for a in difference.contact(view["atoms"])] == [1, 2, 4]
    path = f"results/{q['run_id']}/"
    blob = files[path + "output/" + CUBE]
    assert view["cube_sha256"] == sha256(blob).hexdigest()
    rows = blob.splitlines()
    full = np.fromstring(b" ".join(rows[12:]), sep=" ").reshape((65,) * 3)
    assert np.array_equal(full[:, :, 32].T, view["values"])
    origin = [float(s) for s in rows[2].split()[1:]]
    step = [float(rows[3 + k].split()[1 + k]) for k in range(3)]
    for i, axis in enumerate("xyz"):
        for n in (1, 30, 65):
            cut = submit(c, url, **q, axis=axis, index=n)
            assert cut["axes"] == list("xyz".replace(axis, ""))
            assert cut["coordinate_angstrom"] == pytest.approx(
                (origin[i] + step[i] * (n - 1)) * 0.52917721092
            )
            assert np.array_equal(full.take(n - 1, axis=i).T, cut["values"])
            assert cut["minimum"] == view["minimum"] and cut["maximum"] == view["maximum"]
    for key, expected in (("minimum", full.min()), ("maximum", full.max())):
        item = view[key]
        coords = tuple(n - 1 for n in item["indices"])
        assert item["value"] == full[coords] == expected
        assert item["xyz_angstrom"] == pytest.approx(
            (np.array(origin) + np.array(step) * coords) * 0.52917721092
        )
    fields = path + "fields/s1-difference/"
    info = json.loads(files[fields + "summary.json"])
    assert info["projection_indices"] == [1, 2, 4] and info["cube_sha256"] == view["cube_sha256"]
    nearby = info["nearest_plane_sample_to_ho_midpoint"]
    assert nearby["indices"] == [36, 32, 33] and nearby["value"] == full[35, 31, 32]
    assert info["symmetric_sqrt_limit"] == np.abs(full[:, :, 32]).max()
    png = Image.open(io.BytesIO(files[fields + "difference.png"]))
    assert png.size == (2880, 1680) and png.info["dpi"][0] == pytest.approx(300, abs=0.1)
    svg = files[fields + "difference.svg"].decode()
    assert view["cube_sha256"][:12] in svg and "<script" not in svg
    script = files[fields + "difference.vmd"].decode()
    level, neg = info["vmd_levels"]
    assert 0 < level == -neg <= 0.001 and f"{level} {neg}" in script and CUBE in script
    assert "exec " not in script and "/Users/" not in script
    table = list(csv.DictReader(io.StringIO(files[fields + "difference.csv"].decode())))
    assert len(table) == 65 * 65
    for off, row in enumerate(table):
        indices = tuple(int(row["i" + axis]) - 1 for axis in "xyz")
        assert indices == (off % 65, off // 65, 32)
        assert float(row["delta_rho_e_per_bohr3"]) == full[indices]
        assert row["cube_sha256"] == view["cube_sha256"]
        for i, axis in enumerate("xyz"):
            assert float(row[axis + "_angstrom"]) == pytest.approx(
                (origin[i] + step[i] * indices[i]) * 0.52917721092
            )
    for name in ["report.html", "report.md"]:
        text = files[name].decode()
        trace = "Tr(ΔD S)" if name.endswith(".html") else r"Tr\(ΔD S\)"
        assert view["cube_sha256"] in text and trace in text and "迁移路径" in text
        for f in (
            "difference.png",
            "difference.svg",
            "difference.csv",
            "summary.json",
            "difference.vmd",
        ):
            assert fields + f in text
        assert path + "output/" + CUBE in text and path + "output/" + RAW in text


def test_offline_view_and_reset(recorded, service, tmp_path):
    c, base, p, q = recorded
    files = archive(c, base)
    check_planes(c, base, q, files)
    url = base + difference.ACTION
    assert submit(c, url, **q, axis="z") == submit(c, url, **q)
    assert c.get(base).json() == p
    r = p["results"][0]
    assert rendering.grids(Store(tmp_path), p, "s1") == ({}, None)
    preview = submit(c, base + "/assistant/preview", plan_id=q["plan_id"], run_id=q["run_id"])
    assert preview["mode"] == "result"
    for value in (
        "density_difference",
        "trace_delta",
        "origin_bohr",
        r["density_difference"]["cube_sha256"],
    ):
        assert value not in json.dumps(preview)
    _, other, _ = start(service, "xyz", "hf-sto3g")
    assert c.post(other + difference.ACTION, json=q).status_code == 409
    for changes in ({"plan_id": "pbe0-svp"}, {"run_id": "000000000000"}):
        assert c.post(url, json=q | changes).status_code == 409
    new = reset_plan(c, base, "binding-wb97xd")
    assert not new["results"] and c.get(base).json() == new
    assert c.post(url, json=q).status_code == 409
    assert not any("s1-difference" in key for key in archive(c, base))


def test_protocol_and_legacy(service):
    c, base, _ = start(service, "xyz", "hf-sto3g")
    url = base + difference.ACTION
    q = {"plan_id": "hf-sto3g", "system_id": "s1", "run_id": "0123456789ab"}
    missing = c.post(url, json=q)
    assert missing.status_code == 409 and "另行授权" in missing.text
    assert c.get(url).status_code == 405
    for changes in [
        {"index": 1},
        {"axis": "x", "index": 0},
        {"axis": "z", "index": 66},
        {"axis": "y", "index": False},
        {"axis": "x", "index": 1.0},
        {"axis": "x", "index": "1"},
        {"axis": None},
        {"axis": "x", "index": None},
        {"axis": "Z"},
        {"axis": "xy"},
        {"path": "private-marker"},
        {"system_id": "s2"},
        {"run_id": "../000000000"},
        {"consent": True},
    ]:
        bad = c.post(url, json=q | changes)
        assert bad.status_code == 422 and "private-marker" not in bad.text
    for raw in (b"null", b"[]", b"\xff", b'{"axis":"x","axis":"z"}', b"[" * 2000):
        assert c.post(url, content=raw, headers={"Content-Type": "application/json"}).status_code == 422
    assert c.post(url, json=q | {"data": "x" * 4200}).status_code == 413
    assert c.post(url + "?index=23", json=q).status_code == 422
    assert c.post(url, json=q, headers={"X-API-Key": "test-only"}).status_code == 422
    assert c.post(url, json=q, headers={"X-MolWeave-Token": "stale"}).status_code == 403


def test_integrity_fails_closed(recorded, tmp_path):
    c, base, p, q = recorded
    store = Store(tmp_path)
    obj = store.load(p["id"])
    url = base + difference.ACTION
    for suffix in (
        CUBE,
        JOB,
        RAW,
        LOG,
        RESULT,
        "difference.csv",
        "difference.png",
        "difference.vmd",
        "s1-original.xyz",
    ):
        f = next(item for item in obj["files"] if item["path"].endswith(suffix))
        path = store.file(obj, f)
        data = path.read_bytes()
        path.write_bytes(data[:-1] + bytes([data[-1] ^ 1]))
        assert c.post(url, json=q).status_code == 409, suffix
        assert c.post(base + difference.LINE_ACTION, json=dict(q, a=2, b=4)).status_code == 409, suffix
        assert (
            c.get(base).status_code
            == c.get(
                next(item["url"] for item in obj["files"] if item["path"].endswith(CUBE))
            ).status_code
            == 409
        )
        assert c.post(base + "/export", json={}).status_code == 409
        old_hash = f["sha256"]
        f["sha256"] = sha256(path.read_bytes()).hexdigest()
        store.save(obj)
        assert c.post(url, json=q).status_code == 409
        f["sha256"] = old_hash
        path.write_bytes(data)
        store.save(obj)

    orphan = deepcopy(obj)
    lost = next(f for f in orphan["files"] if f["path"].endswith("difference.png"))
    lost.pop("run_id")
    store.save(orphan)
    assert c.get(lost["url"]).status_code == 409

    for change in [
        lambda p: p["events"][-1].pop("difference_sha256"),
        lambda p: p["events"][-1].update(statuses=["failed"]),
        lambda p: p["systems"][0].update(charge=1),
        lambda p: p["structures"][0]["atoms"][1].update(x=1.0),
        lambda p: p["structures"][0].update(fragments=[]),
        lambda p: p.update(solvent="water"),
        lambda p: p["results"][0].pop("density_difference"),
        lambda p: p["results"][0].update(status="partial"),
        lambda p: p["results"][0]["density_difference"].update(trace_delta=0.2),
        lambda p: p["figures"][-1].update(caption="replaced"),
        lambda p: p["files"].pop(),
        lambda p: p["results"].append(p["results"][0]),
    ]:
        dirty = deepcopy(obj)
        change(dirty)
        store.save(dirty)
        assert c.post(url, json=q).status_code == 409
        assert c.post(base + "/export", json={}).status_code == 409
        assert c.get(base).status_code == 409
    store.save(obj)
    assert submit(c, url, **q)["grid"] == 65


def test_bad_number_or_coordinates_never_render(recorded, monkeypatch):
    c, base, _, q = recorded
    original = difference.compute.verify_density_difference
    for fault in ("nan", "inf", "flat", "shape", "step", "outside", "factor"):

        def broken(*args, fault=fault, **kwargs):
            field = original(*args, **kwargs)
            if fault in ("nan", "inf"):
                field["values"][0, 0, 0] = float(fault)
            elif fault == "shape":
                field["values"] = field["values"][:, :, 0]
            elif fault == "flat":
                field["values"].fill(0)
            elif fault == "step":
                field["step_bohr"][0] = -1
            elif fault == "outside":
                field["origin_bohr"][0] = 1000
            else:
                field["bohr_angstrom"] = 1.0
            return field

        monkeypatch.setattr(difference.compute, "verify_density_difference", broken)
        assert c.post(base + difference.ACTION, json=q).status_code == 409


def test_symmetric_color_bar():
    assert difference_plot._color(0) == "#ffffff"
    assert difference_plot._color(1) == "#ae300c" and difference_plot._color(-1) == "#0e3c88"
    assert difference_plot._color(0.25) == "#fdab53" and difference_plot._color(-0.25) == "#64aee6"


@pytest.mark.skipif(os.getenv("MOLWEAVE_TEST_PYSCF") != "1", reason="本机 PySCF 需单独授权")
def test_full_hf_and_post_run_without_engine(service, tmp_path, monkeypatch):
    c, base, p = start(service, "xyz", "hf-sto3g")
    saved = execute(c, base, p["selected_plan_id"])
    row = saved["results"][0]
    assert len(row["steps"]) == 5 and abs(row["density_difference"]["trace_delta"]) < 1e-7
    monkeypatch.delenv("MOLWEAVE_PYSCF_PYTHON")
    fields, rid = rendering.grids(Store(tmp_path), saved, "s1")
    assert rid == row["run_id"] and set(fields) == {"density", "orbital"}
    assert all(len(file.read_bytes()) < 4 * 1024**2 for file in fields.values())
    query = {k: row[k] for k in ("plan_id", "run_id", "system_id")}
    check_planes(c, base, query, archive(c, base))
