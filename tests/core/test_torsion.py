"""Real RDKit representatives and the complete torsion API, offline and with an optional solver."""

import csv
import io
import json
import math
import os
import sys
import threading
import time
from hashlib import sha256
from xml.etree import ElementTree

import pytest
from fastapi.testclient import TestClient
from rdkit import Chem
from rdkit.Chem import rdMolTransforms

from molweave import compute, consent, storage, torsion_records
from molweave.compute import _process
from molweave.server import create_app
from tests.core.test_conformer_pbe0 import PLAN, sample, unpack, wait
from tests.core.test_relaxation import Desk
from tests.core.test_workbench import reset_plan

ENV = "MOLWEAVE_XTB_PYTHON"
BASE = "/torsion/"
OPT, PRE, INPUTS, RUN, CANCEL, RESULT, DOWNLOAD = (
    BASE + op for op in ("options", "preview", "inputs", "run", "cancel", "result", "download")
)


def butane(service):
    d, q = sample(service)
    return d, {"plan_id": PLAN, "source_run_id": q["source_run_id"], "rank": 2, "atoms": [1, 2, 3, 4]}


@pytest.fixture
def sampled(service, monkeypatch):
    monkeypatch.delenv(ENV, raising=False)
    return butane(service)


def proposal(d, q):
    return {**q, "preview_id": d.post(PRE, q)["preview_id"], "consent": True}


def get_result(d, p, n=-1):
    record = p["torsion_batches"][n]
    query = {"plan_id": PLAN, "run_id": record["run_id"]}
    result = d.post(RESULT, query)
    return dict(query, preview_id=result["preview_id"]), result


def source(q):
    return {k: v for k, v in q.items() if k != "atoms"}


def test_no_engine_original_rank_exact_geometry_and_inputs(sampled, monkeypatch):
    d, q = sampled
    before = d.read()
    monkeypatch.setattr(compute, "run_torsion_point", lambda *a, **kw: pytest.fail("implicit run"))
    opt = d.post(OPT, source(q))
    (axis,) = opt["axes"]
    assert axis["atoms"] == q["atoms"]
    left, right = axis["fixed_atoms"], axis["rotating_atoms"]
    assert 2 in left and 3 in right and sorted(left + right) == list(range(1, 15))
    view = d.post(PRE, q)
    assert not view["available"] and view["seconds_per_frame"] == 60 and view["timeout_seconds"] == 300
    req = dict(q, preview_id=view["preview_id"])
    package = unpack(d, INPUTS, req)
    assert not {"result.json", "scan.svg"} & set(package)
    assert f"初始角 {axis['initial_deg']:z.5f}°" in package["README.txt"].decode()
    assert (
        len(view["frames"])
        == len(list(csv.DictReader(io.StringIO(package["scan.csv"].decode("utf-8-sig")))))
        == 12
    )
    multi = next(f for f in before["files"] if f["path"].endswith("/s1-conformers.xyz"))
    original = b"".join(d.c.get(multi["url"]).content.splitlines(keepends=True)[16:32])
    assert original == package["representative.xyz"] == opt["source_xyz"].encode()
    assert view["source_xyz_sha256"] == sha256(original).hexdigest()
    assert package["scan.xyz"] == b"".join(f["xyz"].encode() for f in view["frames"])
    assert b"preview_id" not in b"".join(package.values())
    coords = Chem.MolFromXYZBlock(original.decode()).GetConformer().GetPositions()
    for i, row in enumerate(view["frames"], 1):
        path = f"frames/{i:02}/"
        assert row["position"] == i and row["target_deg"] == -180 + 30 * (i - 1)
        assert package[path + "geometry.xyz"] == row["xyz"].encode()
        assert package[path + "input.json"] == row["input_json"].encode()
        data = json.loads(row["input_json"])
        assert data["torsion_position"] == i and "frame_index" not in data
        assert data["rank"] == 2 and data["rdkit_id"] == opt["rdkit_id"]
        assert data["batch_source"] == "torsion" and data["source_run_id"] == q["source_run_id"]
        assert data["source_xyz_sha256"] == sha256(original).hexdigest()
        assert (
            data["method"] == "GFN2-xTB" and data["medium"] == "gas" and data["task"] == "singlepoint"
        )
        mol = Chem.MolFromXYZBlock(row["xyz"])
        actual = rdMolTransforms.GetDihedralDeg(mol.GetConformer(), 0, 1, 2, 3)
        assert abs(math.remainder(actual - row["target_deg"], 360)) < 1e-6
        assert abs(math.remainder(actual - row["actual_deg"], 360)) < 1e-6
        for j in [*left, 3]:
            assert data["positions_angstrom"][j - 1] == list(coords[j - 1])
    d.post(RUN, dict(req, consent=True), 409)
    assert d.read() == before


def test_strict_api_and_no_unapproved_payload(sampled):
    d, q = sampled
    for atoms in (
        None,
        [0, 2, 3, 4],
        [True, 2, 3, 4],
        [1.0, 2, 3, 4],
        [4, 3, 2, 1],
        [4, 2, 3, 1],
        [1, 2, 3, 3],
        [1, 2, 3, 5],
        [1, 2, 3, 25],
        [1, 2, 3],
        [1, 2, 3, 4, 5],
    ):
        d.post(PRE, dict(q, atoms=atoms), 422)
    for bad in (
        {"plan_id": "xtb-gfn2"},
        {"rank": True},
        {"rank": 0},
        {"rank": 25},
        {"xyz": "."},
        {"timeout": 120},
        {"source_run_id": ".."},
        {"path": "../"},
        {"consent": True},
        {"position": 1},
    ):
        d.post(PRE, dict(q, **bad), 422)
    d.post(PRE, dict(q, source_run_id="0" * 12), 409)
    d.post(PRE + "?key=unused", q, 422)
    d.post(PRE, dict(q, x="a" * 2050), 413)
    d.post(OPT, q, 422)
    body = json.dumps(q)[:-1] + ',"rank":1}'
    assert (
        d.c.post(d.url + PRE, content=body, headers={"content-type": "application/json"}).status_code
        == 422
    )


def _synthetic(work):
    """Simulate only the native subprocess. Real parser, audit and replay still apply."""
    raw = (work / "job.json").read_bytes()
    inp = json.loads(raw)
    key = sha256(raw).hexdigest()
    i, n = inp["torsion_position"], len(inp["elements"])
    versions = {"tblite": "0.8.0", "numpy": "1", "python": "3.11"}
    # Two equal minima, one tiny positive difference that should not be rounded to zero.
    e = -10.0 if i in (2, 8) else -10.0 + (1e-12 if i == 3 else i / 1000)
    occupied = inp["valence_electrons"] // 2
    result = {
        "method": "GFN2-xTB",
        "input_sha256": key,
        "versions": versions,
        "converged": True,
        "energy_eh": e,
        "gradient_eh_bohr": [[0.0] * 3] * n,
        "atomic_charges_e": [0.0] * n,
        "orbital_occupations_e": [2.0] * occupied + [0.0] * (inp["spatial_orbitals"] - occupied),
    }
    data = (json.dumps(result, indent=2) + "\n").encode()
    (work / "done.json").write_bytes(data)
    log = [
        json.dumps(versions),
        f"torsion_point={i} input_sha256={key}",
        "GFN2-xTB / gas / single point",
        f"atoms={n} charge=0 uhf=0 positions=bohr",
        "-" * 60,
        "cycle total energy energy error density error",
        "-" * 60,
        f"1 {e} 0.0 0.0",
        f"2 {e} 0.0 0.0",
        "-" * 60,
        "total: 0.01 sec",
        f"GFN2-xTB energy (Eh) = {e:.16g}",
        f"torsion_result_sha256={sha256(data).hexdigest()}",
    ]
    return ("\n".join(log) + "\n").encode(), b"", None


@pytest.fixture
def solver(sampled, monkeypatch):
    calls = []

    def execute(engine, unused, work, deadline, *, cancelled):
        assert engine == "xtb" and 0 < deadline - time.monotonic() <= 60 and not cancelled()
        calls.append(json.loads((work / "job.json").read_bytes())["torsion_position"])
        return _synthetic(work)

    monkeypatch.setenv(ENV, sys.executable)
    monkeypatch.setattr(_process, "execute", execute)
    return calls


def test_binding_expiry_engine_quota_and_repeat(sampled, solver, monkeypatch, service):
    d, q = sampled
    other = Desk(service, "丁烷")
    req = proposal(d, q)
    d.post(RUN, dict(req, consent=False), 403)
    d.post(RUN, req, 409)
    d.post(RUN, dict(proposal(d, q), rank=1), 409)
    stale = proposal(d, q)
    d.post(OPT, source(q))
    d.post(RUN, stale, 409)
    stale = proposal(d, q)
    req = proposal(d, q)
    d.post(RUN, stale, 409)
    other.post(RUN, req, 409)
    monkeypatch.delenv(ENV)
    d.post(RUN, req, 409)
    monkeypatch.setenv(ENV, sys.executable)
    monkeypatch.setattr(storage, "MAX_FILES", 54)
    view = d.post(PRE, q)
    assert not view["available"] and "配额" in view["detail"]
    d.post(RUN, dict(q, preview_id=view["preview_id"], consent=True), 409)
    monkeypatch.setattr(storage, "MAX_FILES", 500)
    monkeypatch.setattr(consent.Previews, "TTL", 0)
    d.post(RUN, proposal(d, q), 409)
    assert not solver and not d.read().get("torsion_batches")


def test_exact_ties_history_report_restart_and_reset(sampled, solver, tmp_path, monkeypatch):
    d, q = sampled
    original = d.read()
    req = proposal(d, q)
    p = d.job(RUN, req)
    d.post(RUN, req, 409)
    assert solver == list(range(1, 13))
    for k in ("results", "figures", "literature", "selected_plan_id", "selected_literature_ids"):
        assert p[k] == original[k]
    download, view = get_result(d, p)
    assert view["rank"] == 2 and view["minimum_positions"] == [2, 8]
    assert 0 < view["frames"][2]["relative_kj_mol"] < 1e-6
    assert view["frames"][0]["relative_kj_mol"] == pytest.approx(2.62549964)
    output = unpack(d, DOWNLOAD, download)
    assert json.loads(output["manifest.json"])["kind"] == "torsion-results"
    rows = list(csv.DictReader(io.StringIO(output["scan.csv"].decode("utf-8-sig"))))
    assert len(rows) == 12 and [float(r["energy_eh"]) for r in rows] == [
        f["energy_eh"] for f in view["frames"]
    ]
    xml = ElementTree.fromstring(output["scan.svg"])
    assert len(xml.findall(".//{*}circle")) == 14 and not xml.findall(".//{*}script")
    report = d.archive()
    assert json.loads(report["manifest.json"])["torsion_batch_count"] == 1
    prefix = f"torsion/{view['run_id']}/"
    for name in (
        "scan.svg",
        "scan.csv",
        "result.json",
        "source.json",
        "scan.xyz",
        "frames/01/output.log",
    ):
        assert report[prefix + name] == output[name]
    for f in ("report.md", "report.html"):
        assert (prefix + "scan.svg").encode() in report[f] and "刚性扭转扫描" in report[f].decode()
    later = d.job(RUN, proposal(d, dict(q, rank=1)))
    assert [b["rank"] for b in later["torsion_batches"]] == [2, 1]
    d.post(DOWNLOAD, download, 409)
    new, old_view = get_result(d, later, 0)
    assert unpack(d, DOWNLOAD, new) == output
    monkeypatch.delenv(ENV)
    with TestClient(create_app(tmp_path), base_url="http://127.0.0.1", client=("127.0.0.1", 4491)) as c:
        c.headers.update({"X-MolWeave-Token": c.get("/api/bootstrap").json()["token"]})
        assert c.get(d.url).json() == later
        assert c.post(d.url + DOWNLOAD, json=new).status_code == 409
        again = c.post(d.url + RESULT, json={"run_id": view["run_id"], "plan_id": PLAN}).json()
        assert again["frames"] == old_view["frames"]
    target = next(t["id"] for t in p["plans"] if t["id"] != PLAN)
    reset = reset_plan(d.c, d.url, target)
    assert "torsion_batches" not in reset and not any(f["scope"] == "torsion" for f in reset["files"])
    assert d.read() == reset


@pytest.mark.parametrize(
    ("problem", "reason"),
    [
        ("计算超时", "timeout"),
        ("SCC 未收敛", "convergence"),
        ("tblite 0.8.0", "version"),
        ("bad", "invalid"),
        ("private", "runtime"),
    ],
)
def test_first_failure_preserves_only_valid_points(sampled, solver, monkeypatch, problem, reason):
    d, q = sampled
    calculate = compute.run_torsion_point

    def fail(p, plan, frame, atoms, pos, **kw):
        if pos == 3:
            if problem == "bad":
                return {"result.json": b"{}", "output.log": b"invalid"}
            raise RuntimeError(problem + " /usr/private-test-do-not-echo")
        return calculate(p, plan, frame, atoms, pos, **kw)

    monkeypatch.setattr(compute, "run_torsion_point", fail)
    p = d.job(RUN, proposal(d, q), expected="failed")
    download, v = get_result(d, p)
    assert solver == [1, 2] and v["status"] == "failed" and v["minimum_positions"] == []
    assert [f["reason"] for f in v["frames"]] == ["success"] * 2 + [reason] + ["skipped"] * 9
    assert all(r["relative_kj_mol"] is None for r in v["frames"])
    d.post(
        BASE + "point/preview",
        {"plan_id": PLAN, "run_id": v["run_id"], "position": 1, "result_preview_id": v["preview_id"]},
        409,
    )
    files = unpack(d, DOWNLOAD, download)
    assert (
        "scan.svg" not in files
        and "frames/02/output.log" in files
        and "frames/03/output.log" not in files
    )
    assert not any(b"private-test-do-not-echo" in v for v in files.values())
    assert not any(name.endswith("/scan.svg") for name in d.archive())


def test_cancel_scoped_by_project_and_task(sampled, solver, monkeypatch, service):
    d, q = sampled
    other = Desk(service, "丁烷")
    started = threading.Event()
    calculate = compute.run_torsion_point

    def slow(p, plan, frame, atoms, pos, **kw):
        data = calculate(p, plan, frame, atoms, pos, **kw)
        if pos == 2:
            started.set()
            end = time.monotonic() + 8
            while not kw["cancelled"]() and time.monotonic() < end:
                time.sleep(0.01)
        return data

    monkeypatch.setattr(compute, "run_torsion_point", slow)
    job = d.post(RUN, proposal(d, q))
    assert started.wait(4)
    cancel = {"plan_id": PLAN, "job_id": job["id"]}
    assert "2/12" in d.c.get("/api/jobs/" + job["id"]).json()["message"]
    other.post(CANCEL, cancel, 409)
    d.post("/conformer-pbe0/cancel", cancel, 409)
    d.post(PRE, q, 409)
    d.post(CANCEL, cancel)
    assert wait(d, job)["status"] == "failed"
    d.post(CANCEL, cancel, 409)
    download, v = get_result(d, d.read())
    assert v["run_id"] == job["torsion_batch_id"] and v["status"] == "cancelled" and solver == [1, 2]
    assert not v["minimum_positions"] and "scan.svg" not in unpack(d, DOWNLOAD, download)
    d.post(
        BASE + "point/preview",
        {"plan_id": PLAN, "run_id": v["run_id"], "position": 1, "result_preview_id": v["preview_id"]},
        409,
    )
    assert [r["status"] for r in v["frames"]] == ["success", "cancelled"] + ["skipped"] * 10


def test_original_audit_is_required_and_source_mutation_writes_no_scan(
    sampled, solver, tmp_path, monkeypatch
):
    d, q = sampled
    store = storage.Store(tmp_path)
    pid = d.read()["id"]
    p = store.load(pid)
    snapshot = store.project_dir(pid) / "project.json"
    old = snapshot.read_bytes()
    # Pre-0.29 records can be read but cannot be used as an authenticated scan source.
    p["version"] = "0.28.0"
    for e in p["events"]:
        e.pop("source_digest", None)
    store.save(p)
    assert d.c.get(d.url).status_code == 200
    d.post(OPT, source(q), 409)
    snapshot.write_bytes(old)
    p = store.load(pid)
    assert not p.get("torsion_batches")
    sdf = store.file(p, next(f for f in p["files"] if f["path"].endswith("s1-conformers.sdf")))
    original = sdf.read_bytes()
    req = proposal(d, q)
    sdf.write_bytes(original[:-1])
    d.post(PRE, q, 409)
    d.post(RUN, req, 409)
    sdf.write_bytes(original)
    d.post(RUN, req, 409)
    assert not solver
    calc = compute.run_torsion_point

    def changed(*args, **kwargs):
        out = calc(*args, **kwargs)
        sdf.write_bytes(original[:-1])
        return out

    monkeypatch.setattr(compute, "run_torsion_point", changed)
    job = wait(d, d.post(RUN, proposal(d, q)))
    assert job["status"] == "failed" and solver == [1]
    assert snapshot.read_bytes() == old
    sdf.write_bytes(original)
    assert not any("torsion_batch_id" in f for f in d.read()["files"])


def test_replay_rebuilds_points_even_after_replacing_recorded_digests(sampled, solver, tmp_path):
    d, q = sampled
    p = d.job(RUN, proposal(d, q))
    ticket, view = get_result(d, p)
    store = storage.Store(tmp_path)
    rid, pid = view["run_id"], p["id"]
    prefix = f"torsion/{rid}/"
    request = {"plan_id": PLAN, "run_id": rid}
    disk = store.project_dir(pid) / "project.json"
    before = disk.read_bytes()
    for name in (
        "frames/01/input.json",
        "frames/01/output.log",
        "frames/01/result.json",
        "scan.csv",
        "scan.svg",
        "scan.xyz",
        "result.json",
    ):
        local = store.load(pid)
        files = {
            f["path"].removeprefix(prefix): f
            for f in local["files"]
            if f.get("torsion_batch_id") == rid
        }
        item = files[name]
        path = store.file(local, item)
        old = path.read_bytes()
        data = (
            store.file(local, files[name.replace("01/", "02/")]).read_bytes()
            if name.startswith("frames/")
            else old + b" "
        )
        path.write_bytes(data)
        item.update(size=len(data), sha256=sha256(data).hexdigest())
        event = next(e for e in local["events"] if e["action"] == "torsion")
        event["evidence_sha256"] = torsion_records._digest(
            local,
            local["torsion_batches"][0],
            {n: store.file(local, f).read_bytes() for n, f in files.items()},
        )
        disk.write_bytes(storage.encode(local))
        d.post(RESULT, request, 409)
        assert d.c.get(item["url"]).status_code == 409
        if name in ("frames/01/output.log", "scan.svg"):
            d.post(DOWNLOAD, ticket, 409)
            d.post("/export", {}, 409)
            assert d.c.get(d.url).status_code == 409
        path.write_bytes(old)
        disk.write_bytes(before)
    assert d.post(RESULT, request)["frames"] == view["frames"]
    for item in ("events", "files", "torsion_batches"):
        local = store.load(pid)
        if item == "torsion_batches":
            local[item].clear()
        else:
            local[item] = [r for r in local[item] if r.get("torsion_batch_id") != rid]
        disk.write_bytes(storage.encode(local))
        assert d.c.get(d.url).status_code == 409
        disk.write_bytes(before)


@pytest.mark.skipif(os.getenv("MOLWEAVE_TEST_XTB") != "1", reason="需启用独立 tblite 验收")
def test_real_butane_series_with_offline_download(service, monkeypatch):
    d, q = butane(service)
    q["rank"] = 1
    job = d.post(RUN, proposal(d, q))
    limit = time.monotonic() + 325
    while job["status"] in {"queued", "running"} and time.monotonic() < limit:
        time.sleep(0.1)
        job = d.c.get("/api/jobs/" + job["id"]).json()
    assert job["status"] == "success", job
    monkeypatch.delenv(ENV)
    download, series = get_result(d, d.read())
    output = unpack(d, DOWNLOAD, download)
    values = []
    for i in range(1, 13):
        name = f"frames/{i:02}/"
        raw = json.loads(output[name + "result.json"])
        assert raw["converged"] and raw["versions"]["tblite"] == "0.8.0"
        assert raw["input_sha256"] == sha256(output[name + "input.json"]).hexdigest()
        values.append(raw["energy_eh"])
    assert series["minimum_positions"] == [i for i, e in enumerate(values, 1) if e == min(values)]
    assert max(values) > min(values)
    for e, point in zip(values, series["frames"], strict=True):
        assert point["energy_eh"] == e
        assert point["relative_kj_mol"] == pytest.approx((e - min(values)) * 2625.49964)
    assert output["scan.csv"] == d.archive()[f"torsion/{series['run_id']}/scan.csv"]
