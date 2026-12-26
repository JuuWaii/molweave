"""An exact computed frame, a separate authorization and a recoverable report."""

from __future__ import annotations

import hashlib
import io
import json
import os
import time
from copy import deepcopy

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from molweave import consent, visual
from molweave.ensemble import _conformers
from molweave.server import create_app
from molweave.storage import Store
from tests.core.test_relaxation import RELAX, Desk, requires_xtb
from tests.core.test_workbench import archive, reset_plan

BASE = "/geometry"
PREVIEW = BASE + "/preview"
DRAW = BASE + "/run"


@pytest.fixture
def sampled(service, monkeypatch):
    for engine in ["PYMOL_PYTHON", "VMD_EXE"]:
        monkeypatch.delenv("MOLWEAVE_" + engine, raising=False)
    desk = Desk(service, "丁烷")
    p = desk.job("/run", {"engine": "rdkit", "plan_id": desk.plan, "consent": True})
    (row,) = p["results"]
    assert row["representative_count"] >= 2
    return (
        desk,
        p,
        {
            "plan_id": desk.plan,
            "source": "rdkit",
            "source_run_id": row["run_id"],
            "rank": 2,
            "renderer": "local",
        },
    )


def ticket(desk, choice):
    view = desk.post(PREVIEW, choice)
    assert view["expires_in"] == 600 and view["renderer"] == choice["renderer"]
    return {**choice, "consent": True, "preview_id": view["preview_id"]}, view


def save(desk, choice):
    req, view = ticket(desk, choice)
    job = desk.post(DRAW, req)
    end = time.monotonic() + 60
    while job["status"] in {"queued", "running"} and time.monotonic() < end:
        time.sleep(0.05)
        job = desk.c.get("/api/jobs/" + job["id"]).json()
    assert job["status"] == "success", job
    updated = desk.read()
    row = updated["geometry_views"][-1]
    assert row["run_id"] == job["geometry_id"] != choice["source_run_id"]
    assert row["geometry"] == view["geometry"] and row["renderer"] == choice["renderer"]
    assert row["analysis"] and row["warnings"]
    desk.post(DRAW, req, 409)
    return updated, view


def test_specific_run_and_rank_survive_new_results_and_restart(sampled, tmp_path):
    d, p, req = sampled
    (original,) = p["results"]
    new = d.job("/run", {"engine": "rdkit", "plan_id": d.plan, "consent": True})
    assert new["results"][-1]["run_id"] != original["run_id"]
    before = d.post(PREVIEW, req)
    assert d.read() == new
    source = next(f for f in p["files"] if f["path"].endswith("/s1-conformers.xyz"))
    frames = d.c.get(source["url"]).content.splitlines(keepends=True)
    width = int(frames[0]) + 2
    assert before["xyz"].encode() == b"".join(frames[width : width * 2])
    assert before["xyz"] != p["structures"][0]["xyz"]
    g = before["geometry"]
    assert g["source_run_id"] == original["run_id"] and g["rank"] == 2
    assert g["atom_count"] == len(before["atoms"]) == 14 and g["energy_unit"] == "kcal/mol"
    assert g["relative_kcal_mol"] == original["values"][-2]["value"]
    assert g["xyz_sha256"] == hashlib.sha256(before["xyz"].encode()).hexdigest()
    first, _ = save(d, req)
    last, one = save(d, dict(req, rank=1, source_run_id=new["results"][-1]["run_id"]))
    assert first["geometry_views"] == last["geometry_views"][:-1]
    assert one["xyz"] != before["xyz"]
    for key in ("results", "systems", "structures", "literature", "selected_plan_id"):
        assert new[key] == last[key]
    with TestClient(
        create_app(tmp_path), base_url="http://127.0.0.1:8765", client=("127.0.0.1", 5001)
    ) as c:
        c.headers["X-MolWeave-Token"] = c.get("/api/bootstrap").json()["token"]
        assert c.get(d.url).json() == last
        assert (
            c.post(
                d.url + DRAW, json={**req, "preview_id": before["preview_id"], "consent": True}
            ).status_code
            == 409
        )
        exported = archive(c, d.url)
    assert json.loads(exported["manifest.json"])["geometry_view_count"] == 2
    assert json.loads(exported["metadata/project.json"])["geometry_views"] == last["geometry_views"]
    for view, raw in zip(last["geometry_views"], [before, one], strict=True):
        rid = view["run_id"]
        prefix = f"results/{rid}/geometry/"
        urls = {f["path"]: f["url"] for f in last["files"] if f.get("run_id") == rid}
        assert len(urls) == 6
        for path, url in urls.items():
            assert d.c.get(url).content == exported[path]
        data = exported[prefix + "geometry.xyz"]
        assert data == raw["xyz"].encode() and data.hex().encode() in exported[prefix + "view.tcl"]
        assert b"dihedral" in exported[prefix + "measurements.csv"]
        record = exported[prefix + "evidence.json"]
        assert hashlib.sha256(record).hexdigest() == view["evidence_sha256"]
        assert json.loads(record)["record"]["geometry"] == raw["geometry"]
        for name in ("report.html", "report.md"):
            text = exported[name].decode()
            assert rid in text and raw["geometry"]["source_run_id"] in text
            assert prefix + "geometry.xyz" in text and prefix + "view.tcl" in text
        for key in ("a", "b"):
            with Image.open(io.BytesIO(exported[prefix + "geometry-" + key + ".png"])) as img:
                assert img.info["XYZ SHA256"] == hashlib.sha256(data).hexdigest()
                assert img.info["Description"] == view["analysis"]
    other = next(x["id"] for x in p["plans"] if x["id"] != d.plan)
    reset = reset_plan(d.c, d.url, other)
    assert not reset.get("geometry_views") and d.read() == reset
    assert not any(f.get("geometry_source") for f in reset["files"] + reset["figures"])
    assert d.c.get(next(iter(urls.values()))).status_code == 404


def test_approval_change_replay_wrong_project_and_no_grid(sampled, service, monkeypatch):
    d, p, choice = sampled
    second = Desk(service, "丁烷")
    for field, values in {
        "rank": [True, None, 0, 1.0, "1", 25],
        "renderer": ["", "gaussian", "vmd --startup"],
        "source": ["import", "xtb", "pyscf", "xtb-relax"],
        "source_run_id": ["../bad", "unknown"],
        "path": ["file.xyz"],
        "fields": [{}],
        "script": ["view.tcl"],
        "xyz": ["not accepted"],
        "executable": ["bad"],
        "preview_id": ["a" * 32],
        "consent": [True],
        "system_id": ["s1"],
    }.items():
        for value in values:
            d.post(PREVIEW, {**choice, field: value}, 422)
    duplicate = json.dumps(choice)[:-1] + ',"rank": 1}'
    r = d.c.post(d.url + PREVIEW, content=duplicate, headers={"Content-Type": "application/json"})
    assert r.status_code == 422
    d.post(PREVIEW + "?secret=forbidden", choice, 422)
    assert "not echoed" not in str(d.post(PREVIEW, dict(choice, extra="not echoed"), 422))
    d.post(PREVIEW, dict(choice, extra="a" * 2049), 413)
    d.post(PREVIEW, dict(choice, rank=24), 409)
    second.post(PREVIEW, choice, 409)
    req, _ = ticket(d, choice)
    d.post(DRAW, dict(req, consent=False), 403)
    d.post(DRAW, req, 409)
    for mutation in ({"rank": 1}, {"source_run_id": "b" * 12}, {"renderer": "vmd"}):
        req, _ = ticket(d, choice)
        d.post(DRAW, dict(req, **mutation), 409)
        d.post(DRAW, req, 409)
    req, _ = ticket(d, choice)
    second.post(DRAW, req, 409)
    d.post(DRAW, req, 409)
    for renderer in ("vmd", "pymol"):
        req, v = ticket(d, dict(choice, renderer=renderer))
        assert not v["ready"] and "未配置" in v["detail"]
        d.post(DRAW, req, 409)
    assert d.read() == p
    monkeypatch.setattr(consent.Previews, "TTL", 0)
    v = d.post(PREVIEW, choice)
    d.post(DRAW, dict(choice, consent=True, preview_id=v["preview_id"]), 409)


def test_legacy_and_cross_file_checks(sampled, tmp_path):
    d, p, choice = sampled
    store = Store(tmp_path)
    project = store.load(p["id"])
    project["version"] = "0.28.0"
    project["events"][-1].pop("source_digest")
    project["results"][0].pop("representative_count")
    store.save(project)
    v = d.post(PREVIEW, choice)
    assert v["geometry"]["rank"] == 2
    assert "representative_count" not in d.read()["results"][0]
    # Even replacing the per-file SHA in a legacy catalog cannot swap a representative.
    for suffix, change in (
        ("-conformers.xyz", lambda s: s.replace("Representative 2", "Representative 1")),
        ("-conformers.sdf", lambda s: s.replace("representative 2", "representative 3")),
        ("-conformers.csv", lambda s: s.replace("\n2,", "\n1,")),
        ("-audit.csv", lambda s: s.replace(",2,False,", ",2,True,")),
        ("-lowest.xyz", lambda s: s.replace("Representative 1", "Representative 2")),
    ):
        dirty = deepcopy(project)
        (item,) = [f for f in dirty["files"] if f["path"].endswith(suffix)]
        path = store.file(project, item)
        original = path.read_bytes()
        altered = change(original.decode()).encode()
        assert altered != original
        path.write_bytes(altered)
        item.update(size=len(altered), sha256=hashlib.sha256(altered).hexdigest())
        store.save(dirty)
        d.post(PREVIEW, choice, 409)
        path.write_bytes(original)
        store.save(project)
    save(d, choice)


def test_saved_view_rejects_stale_or_misassociated_files(sampled, tmp_path):
    d, p, choice = sampled
    project, _ = save(d, choice)
    png = next(f for f in project["files"] if f["path"].endswith("geometry-a.png"))
    key = p["id"]
    store = Store(tmp_path)
    source = store.load(key)

    def blocked():
        for url in (d.url, png["url"]):
            assert d.c.get(url).status_code == 409
        d.post("/export", {}, 409)

    for name in (
        "geometry.xyz",
        "measurements.csv",
        "view.tcl",
        "geometry-a.png",
        "evidence.json",
        "s1-conformers.xyz",
    ):
        (path,) = tmp_path.rglob(name)
        data = path.read_bytes()
        path.write_bytes(data[:-1] + bytes([data[-1] ^ 1]))
        blocked()
        path.write_bytes(data)
    for change in (
        lambda q: q.pop("geometry_views"),
        lambda q: q["geometry_views"][0]["geometry"].update(rank=1),
        lambda q: q["figures"][-1].update(source_run_id="a" * 12),
        lambda q: q["geometry_views"][0].update(analysis="other"),
        lambda q: q["events"].pop(),
        lambda q: q["files"].pop(),
        lambda q: q["results"][0].update(status="failed"),
        lambda q: q["systems"][0].update(text="C"),
        lambda q: q["results"].append(q["results"][0]),
    ):
        q = deepcopy(source)
        change(q)
        store.save(q)
        blocked()
    store.save(source)
    assert d.read()["geometry_views"] == project["geometry_views"]


def test_single_surviving_partial_representative(service, monkeypatch):
    worker = _conformers._worker

    def one(*a, **kw):
        samples = worker(*a, **kw)
        return samples[:1]

    monkeypatch.setattr(_conformers, "_worker", one)
    d = Desk(service, "丁烷")
    p = d.job("/run", {"engine": "rdkit", "plan_id": d.plan, "consent": True}, "failed")
    (row,) = p["results"]
    assert row["status"] == "partial" and row["representative_count"] == 1
    choice = {
        "source": "rdkit",
        "plan_id": d.plan,
        "source_run_id": row["run_id"],
        "rank": 1,
        "renderer": "local",
    }
    result, view = save(d, choice)
    assert view["geometry"]["partial"] and any("部分" in note for note in view["warnings"])
    assert result["results"] == p["results"]
    d.post(PREVIEW, dict(choice, rank=2), 409)
    d.post("/xtb/preview", {"plan_id": d.plan, "source": "rdkit", "source_run_id": row["run_id"]}, 409)


def test_external_no_fallback_or_shared_consent(sampled, tmp_path, monkeypatch):
    d, p, choice = sampled
    calls = []
    from molweave import rendering

    target = tmp_path / "renderer"
    target.write_bytes(b"first test marker")
    monkeypatch.setattr(rendering, "executable", lambda _engine: target)

    def refuse(xyz, folder, *, geometry, renderer, executable, timeout):
        assert renderer == "pymol" and executable == target and timeout == 120
        calls.append((xyz, geometry))
        (folder / "geometry.xyz").write_bytes(xyz.encode())
        raise RuntimeError("模拟外部渲染器未完成")

    monkeypatch.setattr(visual, "render_geometry", refuse)
    req, v = ticket(d, dict(choice, renderer="pymol"))
    assert v["ready"] and str(target) not in json.dumps(v, ensure_ascii=False) and not calls
    target.write_bytes(b"different test marker")
    d.post(DRAW, req, 409)
    req, v = ticket(d, dict(choice, renderer="pymol"))
    d.post(DRAW, dict(req, renderer="vmd"), 409)
    assert not calls
    req, v = ticket(d, dict(choice, renderer="pymol"))
    result = d.job(DRAW, req, "failed")
    assert result == p and calls == [(v["xyz"], v["geometry"])]
    assert not list(tmp_path.rglob("geometry.xyz"))
    d.post(DRAW, req, 409)


def test_explicit_selected_output_required_during_render(sampled, tmp_path, monkeypatch):
    d, p, choice = sampled
    render = visual.render_geometry
    (source,) = tmp_path.rglob("s1-conformers.xyz")
    before = source.read_bytes()

    def adulterate(xyz, folder, **kw):
        result = render(xyz, folder, **kw)
        if stale == "source":
            source.write_bytes(before + b"\n")
        elif stale == "table":
            (folder / "measurements.csv").write_bytes(b"stale measurements")
        else:
            (folder / "view.tcl").write_bytes(b"# wrong script for geometry.xyz")
        return result

    monkeypatch.setattr(visual, "render_geometry", adulterate)
    for stale in ("script", "table", "source"):
        req, _ = ticket(d, choice)
        assert d.job(DRAW, req, "failed") == p
        assert not list(tmp_path.rglob("view.tcl"))
        source.write_bytes(before)
        d.post(DRAW, req, 409)


@requires_xtb
@pytest.mark.parametrize("from_rdkit", [False, True])
def test_real_converged_frame_with_either_parent(service, from_rdkit, tmp_path, monkeypatch):
    d = Desk(service, "丁烷" if from_rdkit else "线性二氧化碳")
    if from_rdkit:
        result = d.job("/run", {"engine": "rdkit", "consent": True, "plan_id": d.plan})
        batch, _ = d.approve(
            "/xtb", source="rdkit", indices=[2, 1], source_run_id=result["results"][0]["run_id"]
        )
        parent = d.job("/xtb/run", batch)["results"][-1]
        origin = {"source": "batch", "frame_index": 1, "source_run_id": parent["run_id"]}
    else:
        origin = {"source": "structure"}
    geometry = {"source": "xtb-relax", "plan_id": d.plan, "renderer": "local"}
    if not from_rdkit:
        req, _ = d.approve(RELAX, max_steps=1, **origin)
        failed = d.job(RELAX + "/run", req, "failed")["results"][-1]
        d.post(PREVIEW, dict(geometry, source_run_id=failed["run_id"]), 409)
    for precision in ("standard", "tight"):
        req, _ = d.approve(RELAX, **origin, precision=precision)
        row = d.job(RELAX + "/run", req)["results"][-1]
        rid = row["run_id"]
        choice = dict(geometry, source_run_id=rid)
        d.post(PREVIEW, dict(choice, rank=1), 422)
        project, v = save(d, choice)
        g = v["geometry"]
        assert g["step"] == row["steps"] and g["precision"] == precision
        assert g["max_force_eh_bohr"] == row["max_force_eh_bohr"] and g["energy_unit"] == "Eh"
        assert g["energy"] == row["final_energy_eh"] and g["xyz_sha256"] == row["relaxed_sha256"]
        if from_rdkit:
            assert any("#2" in warning for warning in v["warnings"])
        z = d.archive()
        drawing = project["geometry_views"][-1]["run_id"]
        xyz = z[f"results/{drawing}/geometry/geometry.xyz"]
        assert xyz == z[f"results/{rid}/xtb-relax/analysis/relaxed.xyz"] == v["xyz"].encode()
        origin = {"source": "relaxed", "source_run_id": rid}
    monkeypatch.delenv("MOLWEAVE_XTB_PYTHON")
    assert d.read() == project and d.post(PREVIEW, choice)["xyz"] == v["xyz"]
    if from_rdkit:
        (audit,) = tmp_path.rglob("s1-conformers-audit.csv")
        audit.unlink()
    else:
        (log,) = tmp_path.rglob(rid + "/xtb-relax/output/s1-xtb-relax.out")
        log.unlink()
    d.post(PREVIEW, choice, 409)
    assert d.c.get(d.url).status_code == 409


@pytest.mark.skipif(os.getenv("MOLWEAVE_TEST_PYMOL") != "1", reason="需显式启用本机 PyMOL")
def test_pymol_never_substitutes_input_for_selected(service, monkeypatch):
    d = Desk(service, "丁烷")
    row = d.job("/run", {"engine": "rdkit", "plan_id": d.plan, "consent": True})["results"][0]
    p, v = save(
        d,
        {
            "plan_id": d.plan,
            "source": "rdkit",
            "source_run_id": row["run_id"],
            "rank": 2,
            "renderer": "pymol",
        },
    )
    monkeypatch.delenv("MOLWEAVE_PYMOL_PYTHON")
    assert p == d.read()
    rec = p["geometry_views"][0]
    folder = f"results/{rec['run_id']}/geometry/"
    files = d.archive()
    assert files[folder + "geometry.xyz"] == v["xyz"].encode()
    for name in ("pymol-a.png", "pymol-b.png"):
        with Image.open(io.BytesIO(files[folder + name])) as img:
            assert img.info["XYZ SHA256"] == v["geometry"]["xyz_sha256"]
    assert not any(n.endswith(".cube") for n in files)
