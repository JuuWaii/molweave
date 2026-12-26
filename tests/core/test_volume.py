"""Seven-point workflow. All output and all engine calls here are synthetic."""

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

import numpy as np
import pytest

from molweave import __version__, chemistry, grid, grid_import, solid
from molweave.examples import SILICON
from molweave.solid import _process
from molweave.storage import Store
from tests.core import test_grid as real_space
from tests.core import test_kpoints as kpoints
from tests.core.test_grid import ARGS, D3, PLAN, PREFIX, wait, zip_files
from tests.core.test_grid_import import connection, pack, setup, snapshot
from tests.core.test_workbench import archive, reset_plan, start, submit

V = "/cp2k/volume/"
OUTPUT = runpy.run_path(str(Path(__file__).parents[1] / "solid/volume_fixture.py"))["output"]


@pytest.fixture(autouse=True)
def disconnected(monkeypatch):
    for name in ("MOLWEAVE_CP2K_DATA", "MOLWEAVE_CP2K_EXE"):
        monkeypatch.delenv(name, raising=False)


def simulate(folder, patch, energies=None):
    """Stand in for just the external process. Exercise the real parsing and job layers."""
    data = folder / "synthetic-data"
    data.mkdir()
    for name in ("BASIS_MOLOPT", "GTH_POTENTIALS", "dftd3.dat"):
        (data / name).write_bytes(b"SYNTHETIC TEST ONLY")
    patch.setenv("MOLWEAVE_CP2K_DATA", str(data.resolve()))
    patch.setenv("MOLWEAVE_CP2K_EXE", str(Path(sys.executable).resolve()))
    calls = []

    def execute(exe, data, work, deadline, *, cancelled):
        assert not cancelled()
        energy = None if energies is None else energies[len(calls)]
        calls.append(work)
        return OUTPUT((work / "input.inp").read_bytes(), energy=energy), b"", ""

    patch.setattr(_process, "execute", execute)
    return calls


@pytest.fixture
def engine(tmp_path, monkeypatch):
    return simulate(tmp_path, monkeypatch)


def create(service, poscar):
    c, state = service
    item = next(x for x in state["examples"] if x["name"] == "晶体硅")
    project = {k: v for k, v in item.items() if k not in ("description", "systems")}
    p = submit(c, "/api/projects", **project, systems=[dict(item["systems"][0], text=poscar)])
    base = "/api/projects/" + p["id"]
    submit(c, base + "/select", **ARGS)
    return base


def ticket(c, base, plan=PLAN):
    return {"plan_id": plan, "preview_id": submit(c, base + V + "preview", plan_id=plan)["preview_id"]}


def run(c, base, plan=PLAN):
    return submit(c, base + V + "run", **ticket(c, base, plan), consent=True)


def receive(c, base, raw, **kwargs):
    return kpoints.receive(c, base, raw, route=V, **kwargs)


def read(c, base):
    row = c.get(base).json()["volume_runs"][0]
    assert not {"bundle", "count", "size", "sha256"}.intersection(row)
    args = {"plan_id": row["plan_id"], "run_id": row["id"]}
    view = submit(c, base + V + "result", **args)
    assert row["status"] == view["status"] and view["experiment"] == "volume"
    return view, {**args, "snapshot_id": view["snapshot_id"]}


def geometry(deck):
    def rows(block):
        part = deck.decode().split("&" + block + "\n", 1)[1].split("&END", 1)[0]
        return np.array(
            [list(map(float, line.split()[1:])) for line in part.splitlines() if len(line.split()) == 4]
        )

    return rows("CELL"), rows("COORD")


@pytest.mark.parametrize("plan", [PLAN, D3])
def test_input_preview_and_deterministic_zip(service, tmp_path, plan):
    c, base, p = start(service, "poscar", plan)
    before = snapshot(tmp_path / p["id"])
    view = submit(c, base + V + "preview", plan_id=plan)
    assert not view["ready"] and view["experiment"] == "volume"
    assert view["volume_a3"] == pytest.approx(5.43**3, abs=1e-12)
    assert (view["point_timeout"], view["timeout"]) == (300, 2100)
    assert (view["max_scf"], view["eps_scf"]) == (120, 1e-7)
    assert "七点体积扫描" in str(next(x for x in p["plans"] if x["id"] == plan)["steps"])
    previous = chemistry.propose_plans({**p, "version": "0.35.0"})
    assert "七点体积扫描" not in str(previous)
    assert "四点网格" in str(previous)
    args = {"plan_id": plan, "preview_id": view["preview_id"]}
    resp = c.post(base + V + "inputs", json=args)
    files = zip_files(resp)
    assert c.post(base + V + "inputs", json=args).content == resp.content
    assert "MolWeave-volume-inputs.zip" in resp.headers["content-disposition"]
    meta = json.loads(files["manifest.json"])
    assert meta["kind"] == "cp2k-volume-inputs" and meta["status"] == "not_run"
    assert meta["source"]["points"] == view["points"]
    assert not ({"report.html", "volume.svg", "volume.json", "summary.json"} & files.keys())
    assert not any(p["id"].encode() in b or view["preview_id"].encode() in b for b in files.values())
    center = files["d/input.inp"]
    assert center == zip_files(c.post(base + kpoints.K + "inputs", json=kpoints.ticket(c, base, plan)))[
        "b/input.inp"
    ].replace(b"_k_b\n", b"\n")
    ref, xyz = geometry(center)
    for i, (label, row) in enumerate(zip("abcdefg", view["points"], strict=True)):
        pct = 94 + 2 * i
        raw = files[label + "/input.inp"]
        assert raw == view["decks"][label].encode("ascii")
        assert sha256(raw).hexdigest() == view["inputs_sha256"][label]
        assert row["id"] == label and row["volume_percent"] == pct
        assert row["nominal_points"] == 64 and row["k_mesh"] == [4] * 3
        assert row["volume_a3"] == pytest.approx((5.43**3) * pct / 100, abs=2e-12)
        assert row["scale"] ** 3 == pytest.approx(pct / 100, abs=1e-14)
        cell, positions = geometry(raw)
        np.testing.assert_allclose(cell, ref * row["scale"], rtol=0, atol=1e-12)
        np.testing.assert_allclose(positions, xyz * row["scale"], rtol=0, atol=1e-12)
        assert row["spacing_inv_a"] == pytest.approx([2 * math.pi / cell[0, 0] / 4] * 3, abs=1e-12)
    assert c.post(base + V + "run", json=dict(args, consent=True)).status_code == 409
    receive(c, base, resp.content, plan=plan, code=409)
    assert snapshot(tmp_path / p["id"]) == before


@pytest.mark.parametrize("plan", [PLAN, D3])
def test_native_replay_transfer_and_engine_free_restart(service, tmp_path, engine, monkeypatch, plan):
    c, base, p = start(service, "poscar", plan)
    args = ticket(c, base, plan)
    job = submit(c, base + V + "run", **args, consent=True)
    wait(c, job)
    assert c.post(base + V + "run", json=dict(args, consent=True)).status_code == 409
    assert len(engine) == len(set(engine)) == 7 and not any(path.exists() for path in engine)
    project = c.get(base).json()
    assert not any(project.get(k) for k in ("results", "grid_runs", "kpoint_runs"))
    assert all(project[k] == p[k] for k in p if k not in ("updated_at", "volume_runs"))
    view, params = read(c, base)
    assert view["status"] == "success" and view["minimum_ids"] == ["d"]
    assert "origin" not in view and "comparisons" not in view
    for fit in (view["fit"], view["central_fit"]):
        assert fit["valid"] and fit["rms_mev_per_atom"] < 1e-9
        assert fit["volume0_a3"] == pytest.approx(5.43**3, abs=1e-8)
        # Fixture E = -8 + 4*x² + 2*x³. At x=0 E''=8 Eh.
        assert fit["bulk_modulus_gpa"] == pytest.approx(
            32 / 9 / (5.43**3) * 27.211386245981 * 160.2176634, rel=1e-9
        )
    resp = c.post(base + V + "download", json=params)
    data = zip_files(resp)
    assert "MolWeave-volume-results.zip" in resp.headers["content-disposition"]
    assert json.loads(data["manifest.json"])["kind"] == "cp2k-volume-results"
    assert json.loads(data["summary.json"]) == {k: v for k, v in view.items() if k != "snapshot_id"}
    assert {"volume.svg", "report.html", "volume.json", "points.csv"} <= data.keys()
    assert not ({"comparison.svg", "grid.json", "kpoints.json"} & data.keys())
    rows = list(csv.DictReader(data["points.csv"].decode("utf-8-sig").splitlines()))
    assert len(rows) == 7
    assert [int(row["volume_percent"]) for row in rows] == list(range(94, 107, 2))
    details = json.loads(data["volume.json"])
    for label, r, raw in zip("abcdefg", view["points"], details["points"], strict=True):
        assert label + "/output.out" in data and label + "/forces.csv" in data
        assert r["relative_mev_per_atom"] == pytest.approx(
            (float(r["energy_eh_printed"]) + 8) * 27211.386245981 / 8, abs=1e-10
        )
        assert r["max_force_ev_a"] == pytest.approx(
            max(math.hypot(*v) for v in raw["force_vectors_eh_per_bohr"])
            * 27.211386245981
            / 0.529177210544
        )
    body = data["report.html"].decode()
    assert all(
        part in body for part in ("100%", "GPa", "meV", "volume.svg", "MolWeave", "七点", "五点")
    )
    assert "<script" not in body and "file://" not in body and p["id"] not in body
    assert "MolWeave" in "".join(ET.fromstring(data["volume.svg"]).itertext())
    standard = archive(c, base)
    assert "volume_runs" not in json.loads(standard["metadata/project.json"])
    assert "volume.svg" not in standard
    _, dest, q = start(service, "poscar", plan)
    _, wrong, _ = start(service, "poscar", PLAN if plan == D3 else D3)

    def forbidden(*args, **kwargs):
        raise AssertionError("must read the evidence locally without an engine")

    monkeypatch.setattr(_process, "execute", forbidden)
    for fn in ("grid_capability", "run_volume", "run_grid", "run_kpoints", "run_calculation"):
        monkeypatch.setattr(solid, fn, forbidden)
    before = snapshot(tmp_path / q["id"])
    receive(c, wrong, resp.content, code=409, plan=PLAN if plan == D3 else D3)
    receive(c, base, resp.content, code=409, plan=plan)
    check = receive(c, dest, resp.content, plan=plan)
    assert check["origin"]["archive_sha256"] == sha256(resp.content).hexdigest()
    assert check["fit"] == view["fit"] and check["points"] == view["points"]
    assert snapshot(tmp_path / q["id"]) == before
    key = check["preview_id"]
    receipt = receive(c, dest, resp.content, plan=plan, key=key)
    receive(c, dest, resp.content, plan=plan, key=key, code=409)
    receive(c, dest, resp.content, plan=plan, code=409)
    saved, dl = read(c, dest)
    assert saved["origin"] == receipt["origin"] and saved["run_id"] != view["run_id"]
    review = c.post(dest + V + "download", json=dl)
    verify = zip_files(review)
    assert "MolWeave-volume-review.zip" in review.headers["content-disposition"]
    assert "外部" in verify["report.html"].decode()
    assert check["origin"]["archive_sha256"].encode() in verify["report.html"]
    assert json.loads(verify["manifest.json"])["kind"] == "cp2k-volume-review"
    receive(c, base, review.content, plan=plan, code=409)
    with connection(tmp_path) as cold:
        setup(cold)
        for path, prior, raw in [(base, params, resp.content), (dest, dl, review.content)]:
            assert cold.post(path + V + "download", json=prior).status_code == 409
            again, fresh = read(cold, path)
            assert again["points"] == view["points"] and again["fit"] == view["fit"]
            assert cold.post(path + V + "download", json=fresh).content == raw


@pytest.mark.parametrize("skew", [True, False])
def test_fixed_mesh_even_when_dynamic_rounding_would_jump(service, skew):
    c, _ = service
    source = SILICON.replace("5.43", "4.95")
    if skew:
        source = (
            source.replace("4.95 0 0", "4.95 0.73 0.12")
            .replace("0 4.95 0", "0.47 4.95 0.14")
            .replace("0 0 4.95", "1.17 0.22 4.95")
        )
    base = create(service, source)
    preview = submit(c, base + V + "preview", **ARGS)
    ref, xyz = geometry(preview["decks"]["d"].encode())
    if skew:
        assert abs(np.prod(np.diag(ref)) - np.linalg.det(ref)) > 1
    else:
        assert preview["k_mesh"] == [4] * 3
        assert preview["points"][0]["spacing_inv_a"][0] > 0.32
    for r in preview["points"]:
        cell, coords = geometry(preview["decks"][r["id"]].encode())
        np.testing.assert_allclose(
            coords @ np.linalg.inv(cell), xyz @ np.linalg.inv(ref), atol=1e-12, rtol=0
        )
        np.testing.assert_allclose(
            cell, ref * (r["volume_percent"] / 100) ** (1 / 3), atol=1e-12, rtol=0
        )
        np.testing.assert_allclose(
            r["spacing_inv_a"],
            np.linalg.norm(2 * math.pi * np.linalg.inv(cell).T, axis=1) / preview["k_mesh"],
            atol=1e-12,
            rtol=0,
        )
        assert r["k_mesh"] == preview["k_mesh"]
        assert abs(r["volume_a3"] - np.linalg.det(cell)) < 1e-10


@pytest.mark.parametrize(
    "source,diagnostic",
    [
        (SILICON.replace("5.43", "9.9"), "1000"),
        (SILICON.replace("5.43", "2.4"), "512"),
        (SILICON.replace("diamond structure", "cluster"), "三维"),
        (SILICON.replace("diamond structure", "二维层状晶格"), "三维"),
        (SILICON.replace("0 0 5.43", "0 0 14").split("\n8\n")[0] + "\n1\nDirect\n0 0 0", "6 Å"),
        (SILICON.replace("0 0.5 0.5\n", "0.065 0 0\n"), "94%"),
    ],
)
def test_any_ineligible_point_or_nonbulk_blocks_only_this_request(service, engine, source, diagnostic):
    c, _ = service
    base = create(service, source)
    response = c.post(base + V + "preview", json=ARGS)
    assert response.status_code == 409 and diagnostic in response.json()["error"], response.text[:180]
    assert not engine and not c.get(base).json().get("volume_runs")


def test_ticket_scope_input_recheck_and_post_limits(service, engine, tmp_path, monkeypatch):
    c, base, _ = start(service, "poscar", PLAN)
    other = start(service, "poscar", PLAN)[1]
    args = ticket(c, base)
    for extra in ("command", "scope", "ratios", "k_mesh", "timeout", "executable", "deck", "scale"):
        assert c.post(base + V + "preview", json={**ARGS, extra: "X"}).status_code == 422
    assert c.post(base + V + "run", json=args).status_code == 403
    for target, auth in [
        (other + V, args),
        (base + PREFIX, ticket(c, base)),
        (base + kpoints.K, ticket(c, base)),
        (base + V, kpoints.ticket(c, base)),
        (base + V, real_space.ticket(c, base)),
    ]:
        assert c.post(target + "run", json=dict(auth, consent=True)).status_code == 409
    fresh = ticket(c, base)
    (tmp_path / "synthetic-data" / "BASIS_MOLOPT").write_bytes(b"TEST CHANGED")
    assert c.post(base + V + "run", json=dict(fresh, consent=True)).status_code == 409
    original = solid.volume_inputs

    def altered(*params):
        raw = original(*params)
        raw["g"] = raw["g"].replace(b"PACK 4 4 4", b"PACK 5 5 5")
        return raw

    monkeypatch.setattr(solid, "volume_inputs", altered)
    assert c.post(base + V + "preview", json=ARGS).status_code == 409
    for path, limit in [(V, 80), (PREFIX, 48), (kpoints.K, 48)]:
        url = base + path + "import/preview"
        assert grid.upload_limit(url) == limit * 1024**2
        headers = {"X-Grid-Plan": PLAN, "Content-Type": "application/zip"}
        for key, value, code in [
            ("Content-Length", str(limit * 1024**2 + 1), 413),
            ("Origin", "null", 403),
            ("X-Grid-Consent", "true", 422),
        ]:
            assert c.post(url, content=b"bad", headers={**headers, key: value}).status_code == code
    assert not engine


@pytest.mark.parametrize("failure", ["not_converged", "timeout", "cancel"])
def test_stop_at_first_error_and_never_publish_a_minimum(service, engine, monkeypatch, failure):
    c, base, _ = start(service, "poscar", PLAN)
    real = _process.execute
    started = threading.Event()

    def intercept(*args, cancelled):
        log, _, _ = real(*args, cancelled=cancelled)
        if len(engine) != 4:
            return log, b"", ""
        started.set()
        if failure == "cancel":
            deadline = time.monotonic() + 6
            while not cancelled() and time.monotonic() < deadline:
                time.sleep(0.01)
            return b"SYNTHETIC STOP", b"", "取消"
        if failure == "timeout":
            return log, b"", "超时"
        assert b"SCF run converged" in log
        return log.replace(b"SCF run converged", b"SCF run NOT converged"), b"", ""

    monkeypatch.setattr(_process, "execute", intercept)
    job = run(c, base)
    assert started.wait(5)
    cancel = failure == "cancel"
    if cancel:
        req = {**ARGS, "job_id": job["id"]}
        for route in (kpoints.K, PREFIX):
            assert c.post(base + route + "cancel", json=req).status_code == 409
        assert c.post(base + V + "preview", json=ARGS).status_code == 409
        submit(c, base + V + "cancel", **req)
    wait(c, job, "failed")
    assert len(engine) == 4 and not any(path.exists() for path in engine)
    view, dl = read(c, base)
    assert view["status"] == ("cancelled" if cancel else "failed")
    assert [row["status"] for row in view["points"]] == ["success"] * 3 + [view["status"]] + [
        "skipped"
    ] * 3
    assert not view["minimum_ids"] and view["fit"] is view["central_fit"] is None
    assert all(row["relative_mev_per_atom"] is None for row in view["points"])
    resp = c.post(base + V + "download", json=dl)
    files = zip_files(resp)
    assert "d/output.out" in files
    assert not ({"volume.svg", "report.html", "e/output.out"} & files.keys())
    receive(c, base, resp.content, code=409)


@pytest.mark.parametrize("flat", [True, False])
def test_complete_points_but_no_interior_minimum(service, monkeypatch, tmp_path, flat):
    simulate(tmp_path, monkeypatch, [f"{-8 + i * (0 if flat else 0.001):.12f}" for i in range(7)])
    c, base, _ = start(service, "poscar", PLAN)
    wait(c, run(c, base))
    view, dl = read(c, base)
    assert view["minimum_ids"] == list("abcdefg" if flat else "a")
    for f in ("fit", "central_fit"):
        fit = view[f]
        assert (
            not fit["valid"] and fit["reason"] and fit["volume0_a3"] is fit["bulk_modulus_gpa"] is None
        )
    files = zip_files(c.post(base + V + "download", json=dl))
    assert "不报告 V₀ 或 B₀" in files["report.html"].decode()
    assert "volume.svg" in files and "拟合 V₀ ≈" not in files["README.md"].decode()
    _, dest, _ = start(service, "poscar", PLAN)
    assert not receive(c, dest, pack(files))["fit"]["valid"]


def test_changed_log_deck_plot_metadata_or_summary_rejected_even_with_checksums(
    service, engine, tmp_path
):
    c, base, _ = start(service, "poscar", PLAN)
    wait(c, run(c, base))
    _, dl = read(c, base)
    native = c.post(base + V + "download", json=dl)
    files = zip_files(native)
    _, dest, q = start(service, "poscar", PLAN)
    changed = create(service, SILICON.replace("5.43", "5.40"))
    receive(c, changed, native.content, code=409)
    for route in (PREFIX, kpoints.K):
        kpoints.receive(c, dest, native.content, route=route, code=409)
        assert c.post(base + route + "download", json=dl).status_code == 409
    before = snapshot(tmp_path / q["id"])
    altered = json.loads(files["summary.json"])
    altered["fit"]["bulk_modulus_gpa"] = 1
    meta = json.loads(files["manifest.json"])
    wrong = [
        {k: v for k, v in files.items() if k != "g/output.out"},
        {**files, "a/output.out": files["g/output.out"], "g/output.out": files["a/output.out"]},
        {**files, "g/input.inp": files["d/input.inp"]},
        {**files, "summary.json": json.dumps(altered).encode()},
        {**files, "manifest.json": json.dumps(dict(meta, version="0.35.0")).encode()},
        {**files, "manifest.json": json.dumps(dict(meta, kind="cp2k-grid-results")).encode()},
    ]
    for key in (
        "a/forces.csv",
        "points.csv",
        "volume.json",
        "volume.svg",
        "report.html",
        "comparison.svg",
        "../unsafe",
        "kpoints.json",
        "e/stderr.txt",
    ):
        wrong.append({**files, key: b"<script>TEST</script>"})
    for bad in wrong:
        receive(c, dest, pack(bad), code=409)
    key = receive(c, dest, native.content)["preview_id"]
    receive(c, dest, pack(wrong[3]), key=key, code=409)
    assert snapshot(tmp_path / q["id"]) == before
    key = receive(c, dest, native.content)["preview_id"]
    receive(c, dest, native.content, key=key)
    record = Store(tmp_path).load(q["id"])["volume_runs"][0]
    folder = tmp_path / q["id"] / "files" / record["bundle"]
    view, dl = read(c, dest)
    for member in (
        "receipt.json",
        "volume/a/input.inp",
        "volume/g/output.out",
        "volume/volume.json",
        "volume/points.csv",
        "volume/volume.svg",
    ):
        path = folder / member
        raw = path.read_bytes()
        path.write_bytes(raw + b"!")
        assert c.post(dest + V + "result", json=dict(ARGS, run_id=dl["run_id"])).status_code == 409
        assert c.post(dest + V + "download", json=dl).status_code == 409
        path.write_bytes(raw)
    assert read(c, dest)[0]["fit"] == view["fit"]


def test_protected_switch_and_stale_previous_download(service, engine, tmp_path):
    c, base, p = start(service, "poscar", PLAN)
    wait(c, run(c, base))
    _, stale = read(c, base)
    wait(c, run(c, base))
    assert c.post(base + V + "download", json=stale).status_code == 409
    current = Store(tmp_path).load(p["id"])
    bundles = [tmp_path / p["id"] / "files" / r["bundle"] for r in current["volume_runs"]]
    assert len(bundles) == 2 and all(path.is_dir() for path in bundles)
    fork = submit(c, base + "/fork", plan_id=D3)["project"]
    assert not fork.get("volume_runs")
    check = submit(c, base + "/select/preview", plan_id=D3)
    assert check["counts"]["volume_runs"] == 2 and "体积扫描" in str(check["warnings"])
    switched = reset_plan(c, base, D3)
    assert not switched.get("volume_runs") and not any(path.exists() for path in bundles)


def test_all_seven_diagnostics_and_version_fence(service, engine, monkeypatch, tmp_path):
    original = _process.execute

    def with_stderr(*args, **kwargs):
        out, _, state = original(*args, **kwargs)
        return out, b"SYNTHETIC ONLY\n", state

    monkeypatch.setattr(_process, "execute", with_stderr)
    c, base, p = start(service, "poscar", PLAN)
    wait(c, run(c, base))
    _, dl = read(c, base)
    resp = c.post(base + V + "download", json=dl)
    files = zip_files(resp)
    assert len(files) == 43 and all(f"{key}/stderr.txt" in files for key in "abcdefg")
    assert Store(tmp_path).load(p["id"])["volume_runs"][0]["count"] == 32
    _, dest, _ = start(service, "poscar", PLAN)
    check = receive(c, dest, pack(files, windows=True))
    assert check["origin"]["archive_version"] == __version__
    assert grid_import.VOLUME_VERSIONS == tuple(
        f"0.{i}.0" for i in range(36, int(__version__.split(".")[1]) + 1)
    )
    receive(c, dest, pack({**files, "extra.txt": b"unapproved"}), code=409)
