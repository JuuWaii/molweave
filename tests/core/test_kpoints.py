"""Offline k-space series, using deliberately synthetic silicon logs only."""

import csv
import json
import math
import runpy
import sys
import threading
import time
from hashlib import sha256
from pathlib import Path
from xml.etree import ElementTree as ET

import pytest

from molweave import __version__, grid, grid_import, solid
from molweave.solid import _process
from molweave.storage import Store, encode
from tests.core import test_grid as real_space
from tests.core.test_grid import ARGS, D3, PLAN, PREFIX, wait, zip_files
from tests.core.test_grid_import import connection, pack, setup, snapshot
from tests.core.test_workbench import archive, reset_plan, start, submit

K = "/cp2k/kpoints/"
OUTPUT = runpy.run_path(str(Path(__file__).parents[1] / "solid/kpoint_fixture.py"))["output"]


@pytest.fixture(autouse=True)
def disconnected(monkeypatch):
    for key in ("MOLWEAVE_CP2K_EXE", "MOLWEAVE_CP2K_DATA"):
        monkeypatch.delenv(key, raising=False)


@pytest.fixture
def engine(tmp_path, monkeypatch):
    data = tmp_path / "synthetic-data"
    data.mkdir()
    for name in ("BASIS_MOLOPT", "GTH_POTENTIALS", "dftd3.dat"):
        (data / name).write_bytes(b"SYNTHETIC TEST ONLY")
    monkeypatch.setenv("MOLWEAVE_CP2K_DATA", str(data.resolve()))
    monkeypatch.setenv("MOLWEAVE_CP2K_EXE", str(Path(sys.executable).resolve()))
    calls = []

    def execute(exe, data, work, deadline, *, cancelled):
        assert not cancelled()
        calls.append(work)
        raw = (work / "input.inp").read_bytes()
        factory = OUTPUT if b"_k_" in raw else real_space.TEST_OUTPUT
        return factory(raw), b"", ""

    monkeypatch.setattr(_process, "execute", execute)
    return calls


def ticket(c, base, plan=PLAN):
    return {"plan_id": plan, "preview_id": submit(c, base + K + "preview", plan_id=plan)["preview_id"]}


def execute(c, base, plan=PLAN):
    return submit(c, base + K + "run", **ticket(c, base, plan), consent=True)


def read(c, base, index=0):
    row = c.get(base).json()["kpoint_runs"][index]
    assert not {"bundle", "count", "size", "sha256"}.intersection(row)
    args = {"run_id": row["id"], "plan_id": row["plan_id"]}
    view = submit(c, base + K + "result", **args)
    assert view["run_id"] == row["id"] and view["status"] == row["status"]
    return view, {**args, "snapshot_id": view["snapshot_id"]}


def receive(c, base, raw, *, plan=PLAN, key=None, code=200, route=K):
    headers = {"Content-Type": "application/zip", "X-Grid-Plan": plan}
    if key:
        headers.update({"X-Grid-Preview": key, "X-Grid-Consent": "true"})
    r = c.post(base + route + "import/" + ("save" if key else "preview"), content=raw, headers=headers)
    assert r.status_code == code, r.content[:240]
    assert r.headers["cache-control"] == "no-store"
    assert b"PROGRAM STARTED" not in r.content
    return r.json()


@pytest.mark.parametrize("plan", [PLAN, D3])
def test_canonical_kpoint_inputs_without_installation(service, tmp_path, plan):
    c, base, p = start(service, "poscar", plan)
    before = snapshot(tmp_path / p["id"])
    view = submit(c, base + K + "preview", plan_id=plan)
    assert not view["ready"] and view["experiment"] == "kpoints"
    assert view["k_mesh"] == [4, 4, 4] and view["atom_count"] == 8
    assert [view["timeout"], view["point_timeout"]] == [900, 300]
    assert view["max_scf"] == 120 and view["eps_scf"] == 1e-7
    assert list(view["decks"]) == list("abc")
    assert "Γ" in "".join(view["warnings"])
    args = {"plan_id": plan, "preview_id": view["preview_id"]}
    resp = c.post(base + K + "inputs", json=args)
    assert "MolWeave-kpoints-inputs.zip" in resp.headers["content-disposition"]
    data = zip_files(resp)
    assert c.post(base + K + "inputs", json=args).content == resp.content
    meta = json.loads(data["manifest.json"])
    assert meta["kind"] == "cp2k-kpoints-inputs" and meta["status"] == "not_run"
    assert meta["source"]["points"] == view["points"] and "decks" not in meta["source"]
    assert "comparison.svg" not in data and "kpoints.json" not in data and "d/input.inp" not in data
    assert all(
        t in data["README.md"].decode()
        for t in ["KPOINTS.html", "未执行", "Å⁻¹", "Monkhorst", "非磁性"]
    )
    assert not any(p["id"].encode() in b or view["preview_id"].encode() in b for b in data.values())
    baseline = zip_files(c.post(base + PREFIX + "inputs", json=real_space.ticket(c, base, plan)))[
        "a/input.inp"
    ]
    for key, n, target, row in zip("abc", (3, 4, 5), (0.40, 0.32, 0.24), view["points"], strict=True):
        assert row["id"] == key and row["k_mesh"] == [n] * 3 and row["nominal_points"] == n**3
        assert row["target_spacing_inv_a"] == target
        assert row["spacing_inv_a"] == pytest.approx([2 * math.pi / 5.43 / n] * 3, abs=1e-12)
        assert all(x <= target for x in row["spacing_inv_a"])
        raw = data[f"{key}/input.inp"]
        assert raw == view["decks"][key].encode("ascii")
        assert sha256(raw).hexdigest() == view["inputs_sha256"][key]
        assert raw == baseline.replace(b"_a\n", f"_k_{key}\n".encode(), 1).replace(
            b"PACK 4 4 4", f"PACK {n} {n} {n}".encode()
        )
    assert c.post(base + K + "run", json=dict(args, consent=True)).status_code == 409
    receive(c, base, resp.content, plan=plan, code=409)
    assert snapshot(tmp_path / p["id"]) == before


@pytest.mark.parametrize("edge,why", [("10", "2×2×2"), ("3.2", "9×9×9")])
def test_refuse_repeats_and_oversize_without_altering_grid(service, edge, why):
    c, state = service
    item = next(x for x in state["examples"] if x["name"] == "晶体硅").copy()
    item.pop("description")
    s = item["systems"][0]
    s["text"] = s["text"].replace("5.43", edge)
    base = "/api/projects/" + submit(c, "/api/projects", **item)["id"]
    submit(c, base + "/select", **ARGS)
    r = c.post(base + K + "preview", json=ARGS)
    assert r.status_code == 409 and why in r.json()["error"]
    assert len(submit(c, base + PREFIX + "preview", **ARGS)["points"]) == 4


@pytest.mark.parametrize(
    "key",
    ["_scope", "scope", "experiment", "k_mesh", "spacing_inv_a", "timeout", "executable", "input"],
)
def test_route_is_the_only_selector_and_accepts_no_parameters(service, key):
    c, base, _ = start(service, "poscar", PLAN)
    for route in (PREFIX, K):
        assert c.post(base + route + "preview", json={**ARGS, key: "grid"}).status_code == 422


def test_consent_and_input_are_bound_per_experiment(service, engine, tmp_path, monkeypatch):
    c, base, _ = start(service, "poscar", PLAN)
    other = start(service, "poscar", PLAN)[1]
    args = ticket(c, base)
    assert c.post(base + K + "run", json=args).status_code == 403
    for endpoint, auth in [
        (other + K, args),
        (base + PREFIX, ticket(c, base)),
        (base + K, real_space.ticket(c, base)),
    ]:
        assert c.post(endpoint + "run", json=dict(auth, consent=True)).status_code == 409
    (tmp_path / "synthetic-data" / "GTH_POTENTIALS").write_bytes(b"CHANGED TEST DATA")
    assert c.post(base + K + "run", json=dict(args, consent=True)).status_code == 409
    original = solid.kpoint_inputs

    def altered(*params):
        decks = original(*params)
        decks["b"] = decks["b"].replace(b"CUTOFF 500", b"CUTOFF 650")
        return decks

    monkeypatch.setattr(solid, "kpoint_inputs", altered)
    assert c.post(base + K + "preview", json=ARGS).status_code == 409
    assert not engine


@pytest.mark.parametrize("plan", [PLAN, D3])
def test_success_both_routes_native_and_imported_offline(service, engine, tmp_path, monkeypatch, plan):
    c, base, p = start(service, "poscar", plan)
    wait(c, real_space.run(c, base, plan))
    args = ticket(c, base, plan)
    wait(c, submit(c, base + K + "run", **args, consent=True))
    assert c.post(base + K + "run", json=dict(args, consent=True)).status_code == 409
    assert len(engine) == 7 and all(not path.exists() for path in engine)
    updated = c.get(base).json()
    assert len(updated["grid_runs"]) == len(updated["kpoint_runs"]) == 1
    assert not updated["results"] and all(updated[k] == p[k] for k in p if k != "updated_at")
    view, params = read(c, base)
    assert "decks" not in view and view["experiment"] == "kpoints" and "origin" not in view
    assert [row["k_mesh"] for row in view["points"]] == [[3] * 3, [4] * 3, [5] * 3]
    assert [(row["from"], row["to"], row["parameter"]) for row in view["comparisons"]] == [
        ("a", "b", "KPOINTS"),
        ("b", "c", "KPOINTS"),
        ("a", "c", "KPOINTS"),
    ]
    assert all(math.isfinite(row["energy_eh"]) for row in view["points"])
    assert c.post(base + PREFIX + "download", json=params).status_code == 409
    resp = c.post(base + K + "download", json=params)
    assert "MolWeave-kpoints-results.zip" in resp.headers["content-disposition"]
    files = zip_files(resp)
    assert json.loads(files["manifest.json"])["kind"] == "cp2k-kpoints-results"
    assert json.loads(files["summary.json"]) == {k: v for k, v in view.items() if k != "snapshot_id"}
    assert "grid.json" not in files and "kpoints.json" in files
    assert "d/output.out" not in files and all(f"{key}/forces.csv" in files for key in "abc")
    svg = "".join(ET.fromstring(files["comparison.svg"]).itertext())
    assert all(k in svg for k in ("k 点采样", "3×3×3", "5×5×5", "eV/Å", "meV", "500 / 60", "MolWeave"))
    csv_rows = list(csv.DictReader(files["points.csv"].decode("utf-8-sig").splitlines()))
    assert [int(row["nominal_points"]) for row in csv_rows] == [27, 64, 125]
    instructions = files["README.md"].decode()
    assert "四点" not in instructions and instructions.count("| 原子号 | 元素 | Fx | Fy | Fz |") == 3
    for key in "abc":
        table = instructions.split("### " + key.upper() + " · ")[1].split("### ")[0]
        for line in files[key + "/forces.csv"].decode().splitlines()[1:]:
            assert "| " + " | ".join(line.split(",")) + " |" in table
    old = real_space.read(c, base)[1]
    raw_grid = c.post(base + PREFIX + "download", json=old).content
    assert c.post(base + K + "download", json=old).status_code == 409
    standard = archive(c, base)
    assert not {"kpoint_runs", "grid_runs"}.intersection(json.loads(standard["metadata/project.json"]))
    assert not any("kpoints" in name for name in standard)
    _, dest, q = start(service, "poscar", plan)
    _, wrong, _ = start(service, "poscar", PLAN if plan == D3 else D3)

    def blocked(*args, **kwargs):
        raise AssertionError("import, restart and readback must not require CP2K")

    for key in ("grid_capability", "run_kpoints", "run_grid", "run_calculation"):
        monkeypatch.setattr(solid, key, blocked)
    monkeypatch.setattr(_process, "execute", blocked)
    before = snapshot(tmp_path / q["id"])
    receive(c, dest, resp.content, plan=plan, route=PREFIX, code=409)
    receive(c, dest, raw_grid, plan=plan, code=409)
    receive(c, wrong, resp.content, plan=PLAN if plan == D3 else D3, code=409)
    receive(c, base, resp.content, plan=plan, code=409)
    check = receive(c, dest, resp.content, plan=plan)
    assert "decks" not in check and check["comparisons"] == view["comparisons"]
    assert check["origin"]["archive_sha256"] == sha256(resp.content).hexdigest()
    assert check["origin"]["run_id"] == view["run_id"]
    assert snapshot(tmp_path / q["id"]) == before
    key = check["preview_id"]
    receipt = receive(c, dest, resp.content, plan=plan, key=key)
    receive(c, dest, resp.content, plan=plan, key=key, code=409)
    receive(c, dest, resp.content, plan=plan, code=409)
    saved, dl = read(c, dest)
    assert saved["origin"] == receipt["origin"] and saved["run_id"] != view["run_id"]
    review = c.post(dest + K + "download", json=dl)
    assert "MolWeave-kpoints-review.zip" in review.headers["content-disposition"]
    review_data = zip_files(review)
    assert "外部导入" in review_data["README.md"].decode()
    assert "外部导入" in review_data["comparison.svg"].decode()
    assert json.loads(review_data["manifest.json"])["kind"] == "cp2k-kpoints-review"
    receive(c, base, review.content, plan=plan, code=409)
    with connection(tmp_path) as cold:
        setup(cold)
        for path, prior, raw in [(base, params, resp.content), (dest, dl, review.content)]:
            assert cold.post(path + K + "download", json=prior).status_code == 409
            again, fresh = read(cold, path)
            assert again["comparisons"] == view["comparisons"]
            assert cold.post(path + K + "download", json=fresh).content == raw
    assert p["id"] != q["id"]


@pytest.mark.parametrize("cancel", [False, True])
def test_stop_in_middle_returns_diagnostics_and_no_deltas(service, engine, monkeypatch, cancel):
    c, base, _ = start(service, "poscar", PLAN)
    started = threading.Event()
    real = _process.execute

    def intercept(exe, data, work, end, *, cancelled):
        if not engine:
            return real(exe, data, work, end, cancelled=cancelled)
        engine.append(work)
        started.set()
        if cancel:
            limit = time.monotonic() + 5
            while not cancelled() and time.monotonic() < limit:
                time.sleep(0.01)
            return b"SYNTHETIC INTERRUPTED", b"", "取消"
        return b"SYNTHETIC INCOMPLETE", b"", ""

    monkeypatch.setattr(_process, "execute", intercept)
    job = execute(c, base)
    assert started.wait(3)
    if cancel:
        args = dict(ARGS, job_id=job["id"])
        assert c.post(base + PREFIX + "cancel", json=args).status_code == 409
        assert c.post(base + K + "preview", json=ARGS).status_code == 409
        submit(c, base + K + "cancel", **args)
    wait(c, job, "failed")
    view, params = read(c, base)
    status = "cancelled" if cancel else "failed"
    assert view["status"] == status and not view["comparisons"]
    assert [r["status"] for r in view["points"]] == ["success", status, "skipped"]
    assert len(engine) == 2 and not any(w.exists() for w in engine)
    resp = c.post(base + K + "download", json=params)
    files = zip_files(resp)
    assert files["b/output.out"].startswith(b"SYNTHETIC")
    assert {"comparisons.csv", "comparison.svg", "force-deltas.csv"}.isdisjoint(files)
    assert "仅供诊断" in files["README.md"].decode()
    receive(c, base, resp.content, code=409)


def test_recomputed_checksums_do_not_authorize_altered_records(service, engine, tmp_path):
    c, base, _ = start(service, "poscar", PLAN)
    wait(c, execute(c, base))
    resp = c.post(base + K + "download", json=read(c, base)[1])
    original = zip_files(resp)
    _, dest, p = start(service, "poscar", PLAN)
    before = snapshot(tmp_path / p["id"])
    meta = json.loads(original["manifest.json"])
    last = int(__version__.split(".")[1])
    assert grid_import.KPOINT_VERSIONS == tuple(f"0.{minor}.0" for minor in range(27, last + 1))
    for change in (
        {"version": "0.26.0"},
        {"kind": "cp2k-grid-results"},
        {"source": dict(meta["source"], k_mesh=[5, 5, 5])},
    ):
        altered = pack({**original, "manifest.json": encode({**meta, **change})})
        receive(c, dest, altered, code=409)
    for field in (
        "b/input.inp",
        "a/output.out",
        "c/forces.csv",
        "summary.json",
        "points.csv",
        "force-deltas.csv",
        "comparison.svg",
        "kpoints.json",
        "grid.json",
        "d/input.inp",
        "../test",
    ):
        altered = pack({**original, field: b"untrusted"})
        receive(c, dest, altered, code=409)
    for route in (PREFIX, K):
        key = receive(c, dest, resp.content)["preview_id"]
        bad = resp.content if route == PREFIX else pack({**original, "comparison.svg": b"changed"})
        receive(c, dest, bad, code=409, key=key, route=route)
    assert snapshot(tmp_path / p["id"]) == before
    key = receive(c, dest, resp.content)["preview_id"]
    receive(c, dest, resp.content, key=key)
    record = Store(tmp_path).load(p["id"])["kpoint_runs"][0]
    folder = tmp_path / p["id"] / "files" / record["bundle"]
    view, dl = read(c, dest)
    assert view["origin"]["archive_sha256"] == sha256(resp.content).hexdigest()
    for target in [
        "receipt.json",
        "kpoints/a/input.inp",
        "kpoints/b/output.out",
        "kpoints/kpoints.json",
        "kpoints/comparisons.csv",
    ]:
        path = folder / target
        data = path.read_bytes()
        path.write_bytes(data + b"!")
        assert c.post(dest + K + "result", json=dict(ARGS, run_id=dl["run_id"])).status_code == 409
        assert c.post(dest + K + "download", json=dl).status_code == 409
        path.write_bytes(data)
    assert read(c, dest)[0]["comparisons"] == view["comparisons"]


def test_content_length_origin_and_parameter_boundaries(service):
    c, base, _ = start(service, "poscar", PLAN)
    for action in ("preview", "inputs", "run", "result", "download", "cancel"):
        url = base + K + action
        assert c.post(url + "?scope=grid", json=ARGS).status_code == 422
        assert c.post(url, json={**ARGS, "text": "x" * 4096}).status_code == 413
        headers = {"Content-Type": "application/json"}
        assert (
            c.post(
                url, content=b'{"plan_id":"cp2k-pbe","plan_id":"cp2k-pbe"}', headers=headers
            ).status_code
            == 422
        )
    url = base + K + "import/preview"
    assert c.post(url, json=ARGS).status_code == 415
    h = {"X-Grid-Plan": PLAN, "Content-Type": "application/zip"}
    for k, v, expected in [
        ("Origin", "null", 403),
        ("X-Grid-Key", "ignored", 422),
        ("Content-Length", str(grid.UPLOAD_LIMIT + 1), 413),
        ("X-Grid-Consent", "true", 422),
        ("X-Grid-Plan", "../../", 422),
    ]:
        assert c.post(url, content=b"bad", headers={**h, k: v}).status_code == expected


def test_reset_releases_just_the_selected_projects_bundles_and_stales_view(service, engine, tmp_path):
    c, base, p = start(service, "poscar", PLAN)
    wait(c, execute(c, base))
    _, stale = read(c, base)
    wait(c, real_space.run(c, base))
    assert c.post(base + K + "download", json=stale).status_code == 409
    before, params = read(c, base)
    assert before["run_id"] == stale["run_id"]
    fork = submit(c, base + "/fork", plan_id=D3)["project"]
    assert not {"grid_runs", "kpoint_runs"}.intersection(fork)
    plan = submit(c, base + "/select/preview", plan_id=D3)
    assert plan["counts"]["kpoint_runs"] == plan["counts"]["grid_runs"] == 1
    assert "网格" in "".join(plan["warnings"])
    project = Store(tmp_path).load(p["id"])
    roots = [
        tmp_path / p["id"] / "files" / project[k][0]["bundle"] for k in ("grid_runs", "kpoint_runs")
    ]
    assert all(r.is_dir() for r in roots)
    changed = reset_plan(c, base, D3)
    assert not {"grid_runs", "kpoint_runs"}.intersection(changed)
    assert not any(r.exists() for r in roots)
    assert c.post(base + K + "download", json=params).status_code == 409
