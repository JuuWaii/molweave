"""Explicit frame-to-project matching. CPU tests use synthetic Li(H₂O)+ only."""

import csv
import io
import json
import os
import time
from copy import deepcopy
from hashlib import sha256
from zipfile import ZipFile

import pytest

from molweave import __version__, lithium
from molweave.storage import Store
from tests.core.test_batches import BatchDesk, requires_xtb
from tests.core.test_lithium import SMALL, choose, finish, preview
from tests.core.test_trajectory_batch import source
from tests.core.test_workbench import submit


def test_pair_payloads_reject_guesses_and_paths(service):
    d = BatchDesk(service)
    p = source(d)
    stem = "/xtb/li/"
    args = dict(d.plan, run_id=p["results"][0]["run_id"])
    pair = {"source_index": 1, "project_id": "a" * 32, "run_id": "a" * 12}
    second = {"source_index": 2, "project_id": "b" * 32, "run_id": "b" * 12}
    for value in [None, 0, 1.0, True, "1", 2001]:
        d.post(stem + "draft", dict(args, source_index=value), 422)
        d.post(stem + "preview", dict(args, pairs=[pair, dict(second, source_index=value)]), 422)
    for change in [
        {"frame_index": 1},
        {"path": "anything"},
        {"plan_id": "xtb-gfn2"},
        {"project_id": "../data"},
        {"run_id": "A" * 12},
        {"energy_eh": -10},
        *({k: v} for k, v in pair.items()),
    ]:
        d.post(stem + "preview", dict(args, pairs=[pair, second | change]), 422)
    for pairs in [[], [pair], [pair, second] * 5]:
        d.post(stem + "preview", dict(args, pairs=pairs), 422)
    d.post(stem + "draft", dict(args, source_index=1), 409)
    d.post(stem + "runs", dict(args, project_id=p["id"]), 409)
    data = dict(args, pairs=[pair, second], preview_id="invalid")
    d.post(stem + "download", data, 403)
    d.post(stem + "download", dict(data, confirmed=1), 422)
    d.post(stem + "preview", data, 422)
    assert d.c.get(d.url).json() == p


def test_unproven_source_never_reads_other_projects(service, monkeypatch):
    d = BatchDesk(service)
    p = source(d)
    _, target = choose(d.c)
    loaded = []
    load = Store.load

    def track(store, pid):
        loaded.append(pid)
        return load(store, pid)

    monkeypatch.setattr(Store, "load", track)
    monkeypatch.setattr(Store, "summaries", lambda *_: pytest.fail("no project scan"))
    args = dict(d.plan, run_id=p["results"][0]["run_id"])
    d.post("/xtb/li/runs", dict(args, project_id=target["id"]), 409)
    d.post("/xtb/li/draft", dict(args, run_id="e" * 12, source_index=2), 409)
    d.post("/xtb/li/draft", dict(args, plan_id=lithium.PLAN, source_index=2), 409)
    assert loaded == [p["id"]] * 3


def _batch(c):
    p = submit(c, "/api/projects", **SMALL)
    base = "/api/projects/" + p["id"]
    plan = {"plan_id": "xtb-gfn2"}
    submit(c, base + "/select", **plan)
    text = "".join(
        SMALL["systems"][0]["text"].replace("1.95", x).replace("synthetic", "TEST-COMMENT")
        for x in ("1.95", "2.10", "2.25")
    )
    p = submit(c, base + "/trajectory", **plan, system_id="s1", text=text)
    args = dict(plan, source="trajectory", source_run_id=p["results"][0]["run_id"], indices=[3, 1, 2])
    view = submit(c, base + "/xtb/preview", **args)
    job = submit(c, base + "/xtb/run", **args, preview_id=view["preview_id"], consent=True)
    deadline = time.monotonic() + 90
    while job["status"] in ("queued", "running") and time.monotonic() < deadline:
        time.sleep(0.05)
        job = c.get("/api/jobs/" + job["id"]).json()
    assert job["status"] == "success", job
    p = c.get(base).json()
    return p, base + "/xtb/li/", dict(plan, run_id=p["results"][-1]["run_id"])


@requires_xtb
def test_verified_draft_no_pyscf_or_implicit_selection(service, tmp_path, monkeypatch):
    c, _ = service
    p, api, args = _batch(c)
    monkeypatch.delenv("MOLWEAVE_XTB_PYTHON")
    monkeypatch.delenv("MOLWEAVE_PYSCF_PYTHON", raising=False)
    store = Store(tmp_path)
    old = store.load(p["id"])
    old["version"] = "0.10.0"
    old["plans"] = [q for q in old["plans"] if q["id"] != lithium.PLAN]
    store.save(old)
    path = tmp_path / p["id"] / "project.json"
    initial = path.read_bytes()
    for frame in p["results"][-1]["frames"]:
        draft = submit(c, api + "draft", **args, source_index=frame["source_index"])
        assert draft["frame_index"] == frame["frame_index"]
        assert draft["source_index"] == frame["source_index"]
        assert draft["sha256"] == frame["frame_sha256"] == sha256(draft["xyz"].encode()).hexdigest()
        assert set(draft["project"]) == {"name", "systems", "direction", "solvent"}
        assert "TEST-COMMENT" not in str(draft)
    assert len(store.summaries()) == 1
    fresh = submit(c, "/api/projects", **draft["project"])
    assert not fresh["selected_plan_id"] and not fresh["results"] and not fresh["literature"]
    assert fresh["id"] != p["id"] and fresh["plans"][-1]["id"] == lithium.PLAN
    base = "/api/projects/" + fresh["id"]
    submit(c, base + "/select", plan_id=lithium.PLAN)
    view, _ = preview(c, base)
    assert not view["ready"] and view["source_sha256"] == draft["sha256"]
    assert c.post(api + "runs", json=dict(args, project_id=fresh["id"])).status_code == 409
    assert c.post(api + "draft", json=dict(args, source_index=4)).status_code == 409
    assert path.read_bytes() == initial
    for change in ("state", "origin", "status", "frame", "event", "plan", "partial", "wrong_kind"):
        bad = deepcopy(old)
        origin, row = bad["results"]
        if change == "state":
            bad["systems"][0]["charge"] = 0
        elif change == "origin":
            origin.pop("origin_sha256")
        elif change == "status":
            row["status"] = "failed"
        elif change == "partial":
            row["frames"][1]["status"] = "failed"
        elif change == "event":
            bad["events"][-1]["statuses"] = ["failed"]
        elif change == "frame":
            row["frames"][1]["source_index"] = 2
        elif change == "plan":
            bad["plans"][0]["method"] = "PBE0"
        else:
            row["batch_source"] = "xyz"
        store.save(bad)
        assert c.post(api + "draft", json=dict(args, source_index=1)).status_code == 409, change


def _check_zip(response, view, requests):
    assert response.status_code == 200, response.text[:160]
    assert response.headers["content-type"] == "application/zip"
    with ZipFile(io.BytesIO(response.content)) as z:
        assert not z.testzip()
        files = {name: z.read(name) for name in z.namelist()}
    manifest = json.loads(files["manifest.json"])
    assert sorted(files) == manifest["files"] and manifest["version"] == __version__
    assert manifest["trajectory"]["indices"] == [3, 1, 2]
    assert manifest["trajectory"]["batch_version"] == __version__
    assert set(manifest["pbe0_versions"]) == {"numpy", "libxc", "pyscf", "scipy"}
    assert {"LICENSE", "NOTICE", "software/CITATION.cff", "README.txt"} <= files.keys()
    hashes = {k: sha256(v).hexdigest() for k, v in files.items() if k != "SHA256SUMS"}
    assert files["SHA256SUMS"].decode() == "".join(f"{hashes[k]}  {k}\n" for k in sorted(hashes))
    assert json.loads(files["comparison.json"]) == {
        k: v
        for k, v in view.items()
        if k not in ("project_id", "run_id", "source_run_id", "projects", "preview_id")
    }
    rows = list(csv.DictReader(io.StringIO(files["comparison.csv"].decode("utf-8-sig"))))
    assert [int(r["source_index"]) for r in rows] == [3, 2]
    assert [int(r["frame_index"]) for r in rows] == [1, 3]
    assert all(r["pbe0_run_id"] in {p["run_id"] for p in requests} for r in rows)
    for token in ["TEST-COMMENT", "TEST-PROJECT", view["preview_id"], '"atoms"', '"literature"']:
        assert token.encode() not in b"".join(files.values())


@requires_xtb
@pytest.mark.skipif(os.getenv("MOLWEAVE_TEST_PYSCF") != "1", reason="本机 PySCF 需单独授权")
def test_two_cpu_engines_then_read_only_subset_without_engines(service, tmp_path, monkeypatch):
    c, _ = service
    p, api, args = _batch(c)
    points = []
    for i in [2, 3]:
        draft = submit(c, api + "draft", **args, source_index=i)
        base, q = choose(c, dict(draft["project"], name=f"TEST-PROJECT {i}"))
        view, run = preview(c, base)
        row = finish(c, base, run, "success")
        assert row["source_sha256"] == view["source_sha256"] == draft["sha256"]
        points.append({"source_index": i, "project_id": q["id"], "run_id": row["run_id"]})
    monkeypatch.delenv("MOLWEAVE_PYSCF_PYTHON")
    monkeypatch.delenv("MOLWEAVE_XTB_PYTHON")
    store = Store(tmp_path)
    before = {f: f.read_bytes() for f in tmp_path.glob("*/project.json")}

    def reject(route, body):
        res = c.post(api + route, json=body)
        assert res.status_code == 409, res.text[:180]

    def ticket():
        v = submit(c, api + "preview", **args, pairs=points)
        return v, dict(args, pairs=points, confirmed=True, preview_id=v["preview_id"])

    for selected in points:
        v = submit(c, api + "runs", **args, project_id=selected["project_id"])
        assert set(v) == {"name", "project_id", "version", "run_id", "runs", "warnings"}
        assert [r["run_id"] for r in v["runs"]] == [selected["run_id"]]
        assert set(v["runs"][0]) == {"run_id", "energy_eh", "recorded_at", "source_sha256"}
    for altered in ({"source_index": 1}, {"project_id": p["id"]}, {"run_id": "c" * 12}):
        reject("preview", dict(args, pairs=[points[0] | altered, points[1]]))
    v, request = ticket()
    assert v["matched_count"] == 2 and v["frame_count"] == 3
    assert [r["source_index"] for r in v["rows"]] == [3, 2]
    for method in ("xtb", "pbe0"):
        zero = min(v["rows"], key=lambda r: r[method + "_energy_eh"])
        assert v[method + "_zero_source_index"] == zero["source_index"]
        for r in v["rows"]:
            assert r["max_delta_angstrom"] == 0
            assert (
                r[method + "_relative_kj_mol"]
                == (r[method + "_energy_eh"] - zero[method + "_energy_eh"]) * 2625.49964
            )
    assert c.post(api + "download", json=dict(request, confirmed=False)).status_code == 403
    _check_zip(c.post(api + "download", json=request), v, points)
    reject("download", request)
    _, changed = ticket()
    reject("download", dict(changed, pairs=points[::-1]))
    reject("download", changed)
    assert {f: f.read_bytes() for f in tmp_path.glob("*/project.json")} == before
    _, pending = ticket()
    target = store.load(points[0]["project_id"])
    target["name"] = "TEST-PROJECT renamed"
    store.save(target)
    reject("download", pending)
    for item, suffix in [(target, "s1-pyscf-raw.json"), (store.load(p["id"]), "s1-xtb-f01.out")]:
        _, pending = ticket()
        record = next(f for f in item["files"] if f["path"].endswith("/" + suffix))
        path = store.file(item, record)
        raw = path.read_bytes()
        try:
            path.write_bytes(raw + b" ")
            reject("download", pending)
            reject("preview", dict(args, pairs=points))
        finally:
            path.write_bytes(raw)
