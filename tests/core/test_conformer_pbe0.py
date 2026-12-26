"""Real RDKit history, an explicit representative order and a separate local SCF queue."""

import csv
import io
import json
import os
import sys
import threading
import time
from hashlib import sha256
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient

from molweave import compute, conformer_records, consent
from molweave.compute import _conformer_worker as worker
from molweave.geometry_source import source_digest
from molweave.server import create_app
from molweave.storage import Store
from tests.core.test_relaxation import Desk
from tests.core.test_workbench import archive, reset_plan

BASE = "/conformer-pbe0"
RUN = BASE + "/run"
PREVIEW = BASE + "/preview"
RESULT = BASE + "/result"
INPUTS = BASE + "/inputs"
DOWNLOAD = BASE + "/download"
CANCEL = BASE + "/cancel"
PLAN = "rdkit-conformers"
ENV = "MOLWEAVE_PYSCF_PYTHON"


def sample(service):
    d = Desk(service, "丁烷")
    p = d.job("/run", {"engine": "rdkit", "plan_id": d.plan, "consent": True})
    (r,) = p["results"]
    assert r["representative_count"] >= 2
    return d, {"plan_id": PLAN, "source_run_id": r["run_id"], "ranks": [2, 1]}


@pytest.fixture
def sampled(service, monkeypatch):
    monkeypatch.delenv(ENV, raising=False)
    return sample(service)


def synthetic(p, plan, frame):
    """Simulate only the solver. The actual parser must revalidate every file on disk."""
    payload = compute.conformer_pbe0_input(p, plan, frame)
    data = json.loads(payload)
    meta = worker.metadata(data, payload, {"pyscf": "2.15.0", "numpy": "1", "scipy": "1", "libxc": "1"})
    energy = -100.0 - 0.001 * frame["rank"]
    summary = {
        "status": "success",
        "energy_eh": energy,
        "converged": True,
        "grid_points": 2000,
        "trace_ds": float(data["electrons"]),
        "cycles": 1,
    }
    native = (
        "method = RKS\nSCF conv_tol = 1e-10\nSCF max_cycles = 80\ndirect_scf = True\n"
        "XC library pyscf.dft.libxc version 1\nXC functionals = PBE0\n"
        f"init E= {energy}\ncycle= 1 E= {energy} delta_E= 0 |g|= 0 |ddm|= 0\n"
        f"Extra cycle E= {energy} delta_E= 0 |g|= 0 |ddm|= 0\nconverged SCF energy = {energy}\n"
    )
    raw = worker.encode(
        dict(**meta, **summary, scf_history_eh=[energy], scf_log_sha256=worker.digest(native.encode()))
    )
    log = (
        json.dumps(meta, sort_keys=True)
        + "\n"
        + native
        + json.dumps(summary, sort_keys=True)
        + "\nresult_sha256="
        + worker.digest(raw)
        + "\n"
    ).encode()
    return {"result.json": raw, "output.log": log}


@pytest.fixture
def solver(monkeypatch, sampled):
    calls = []

    def calculate(p, plan, frame, *, timeout, cancelled):
        assert 0 < timeout <= 300 and not cancelled()
        calls.append(frame.copy())
        return synthetic(p, plan, frame)

    monkeypatch.setenv(ENV, sys.executable)
    monkeypatch.setattr(compute, "run_conformer_pbe0", calculate)
    return calls


def unpack(d, path, body):
    response = d.c.post(d.url + path, json=body)
    assert response.status_code == 200 and response.headers["content-type"] == "application/zip"
    with ZipFile(io.BytesIO(response.content)) as z:
        assert not z.testzip()
        files = {n: z.read(n) for n in z.namelist()}
        assert len(files) == len(z.namelist())
    assert set(json.loads(files["manifest.json"])["files"]) == files.keys()
    assert set(files["SHA256SUMS"].decode().splitlines()) == {
        sha256(v).hexdigest() + "  " + k for k, v in files.items() if k != "SHA256SUMS"
    }
    assert {"LICENSE", "NOTICE", "software/CITATION.cff", "README.txt"} <= files.keys()
    return files


def ticket(d, q):
    view = d.post(PREVIEW, q)
    return dict(q, preview_id=view["preview_id"], consent=True)


def result(d, p, i=-1):
    info = p["conformer_batches"][i]
    req = {"plan_id": PLAN, "run_id": info["run_id"]}
    return req, d.post(RESULT, req)


def wait(d, job):
    limit = time.monotonic() + 30
    while job["status"] in ("queued", "running") and time.monotonic() < limit:
        time.sleep(0.02)
        job = d.c.get("/api/jobs/" + job["id"]).json()
    return job


def test_exact_input_and_history_without_interpreter(sampled, monkeypatch):
    d, q = sampled
    before = d.read()
    monkeypatch.setattr(compute, "run_conformer_pbe0", lambda *_a, **_kw: pytest.fail("implicit SCF"))
    view = d.post(PREVIEW, q)
    assert not view["available"] and view["timeout_seconds"] == 600 and view["electrons"] == 34
    assert view["atom_count"] == 14 and view["heavy_atom_count"] == 4
    assert view["ranks"] == [2, 1] and view["charge"] == 0 and view["multiplicity"] == 1
    body = dict(q, preview_id=view["preview_id"])
    files = unpack(d, INPUTS, body)
    assert not {"result.json", "comparison.csv", "comparison.svg"} & files.keys()
    source = json.loads(files["source.json"])
    assert source["source_digest"] == next(
        e["source_digest"] for e in before["events"] if e.get("run_id") == q["source_run_id"]
    )

    def read(suffix):
        ref = next(f for f in before["files"] if f["path"].endswith("/s1-conformers" + suffix))
        return d.c.get(ref["url"]).content

    lines = read(".xyz").splitlines(keepends=True)
    table = list(csv.DictReader(io.StringIO(read(".csv").decode("utf-8-sig"))))
    for pos, rank in enumerate(q["ranks"], 1):
        given = view["frames"][pos - 1]
        geom = files[f"frames/{pos:02}/geometry.xyz"]
        fixed = files[f"frames/{pos:02}/input.json"]
        assert geom == given["xyz"].encode() == b"".join(lines[(rank - 1) * 16 : rank * 16])
        assert fixed == given["input_json"].encode()
        payload = json.loads(fixed)
        assert payload["xyz_sha256"] == sha256(geom).hexdigest()
        assert payload["rank"] == rank and payload["position"] == pos
        assert payload["rdkit_id"] == int(table[rank - 1]["rdkit_id"])
        assert given["mmff_kcal_mol"] == float(table[rank - 1]["MMFF94s_kcal_mol"])
        assert (
            payload["reference"] == "RKS"
            and payload["method"] == "PBE0"
            and payload["basis"] == "def2-SVP"
        )
        assert (
            payload["grid_level"] == 3 and payload["conv_tol"] == 1e-10 and payload["max_cycle"] == 80
        )
        assert payload["threads"] == 1 and not payload["dispersion"]
    d.post(RUN, dict(body, consent=True), 409)
    assert d.read() == before


def test_bound_preview_rejects_mutations_and_replay(sampled, solver, monkeypatch, service):
    d, q = sampled
    other = Desk(service, "丁烷")
    first = ticket(d, q)
    d.post(RUN, dict(first, consent=False), 403)
    d.post(RUN, first, 409)
    for changed in ([1, 2], [2], [1]):
        req = ticket(d, q)
        d.post(RUN, dict(req, ranks=changed), 409)
        d.post(RUN, req, 409)
    req = ticket(d, q)
    other.post(RUN, req, 409)
    old = ticket(d, q)
    valid = ticket(d, q)
    d.post(RUN, old, 409)
    monkeypatch.delenv(ENV)
    d.post(RUN, valid, 409)
    monkeypatch.setenv(ENV, sys.executable)
    monkeypatch.setattr(consent.Previews, "TTL", 0)
    req = ticket(d, q)
    d.post(RUN, req, 409)
    assert not solver


def test_strict_json_and_no_paths(sampled):
    d, q = sampled
    for value in ([True], [1.0], [0], [1, 1], [], [1, 2, 3, 4, 5], [25], ["1"], None):
        d.post(PREVIEW, dict(q, ranks=value), 422)
    for changed in (
        {"path": "bad"},
        {"input_json": "xyz"},
        {"api_key": "test"},
        {"plan_id": "pbe0-svp"},
        {"source_run_id": ".."},
        {"threads": 2},
        {"consent": True},
        {"timeout": 900},
    ):
        d.post(PREVIEW, dict(q, **changed), 422)
    d.post(PREVIEW, dict(q, source_run_id="f" * 12), 409)
    d.post(PREVIEW + "?foo=bar", q, 422)
    d.post(PREVIEW, dict(q, x="a" * 2050), 413)
    d.post(RESULT, {"plan_id": PLAN, "run_id": q["source_run_id"]}, 409)
    raw = json.dumps(q)[:-1] + ',"ranks":[2]}'
    assert (
        d.c.post(d.url + PREVIEW, content=raw, headers={"content-type": "application/json"}).status_code
        == 422
    )


def test_two_zeros_can_differ_and_are_replayed_after_restart(sampled, solver, tmp_path, monkeypatch):
    d, q = sampled
    before = d.read()
    req = ticket(d, q)
    files = unpack(d, INPUTS, {k: v for k, v in req.items() if k != "consent"})
    p = d.job(RUN, req)
    d.post(RUN, req, 409)
    assert [f["rank"] for f in solver] == q["ranks"]
    for k in ("results", "figures", "selected_plan_id", "literature", "selected_literature_ids"):
        assert p[k] == before[k]
    hist, view = result(d, p)
    assert view["status"] == "success"
    first, second = view["frames"]
    assert first["rank"] == 2 and second["rank"] == 1
    assert first["pbe0_relative_kj_mol"] == second["mmff_relative_kj_mol"] == 0
    assert second["pbe0_relative_kj_mol"] == pytest.approx(0.001 * 2625.49964)
    assert first["mmff_relative_kj_mol"] == pytest.approx(
        (first["mmff_kcal_mol"] - second["mmff_kcal_mol"]) * 4.184
    )
    download = dict(hist, preview_id=view["preview_id"])
    out = unpack(d, DOWNLOAD, download)
    assert all(out[k] == v for k, v in files.items() if k.startswith("frames/") or k == "source.json")
    table = list(csv.DictReader(io.StringIO(out["comparison.csv"].decode("utf-8-sig"))))
    assert [int(r["rank"]) for r in table] == q["ranks"]
    assert float(table[1]["energy_eh"]) == second["energy_eh"]
    assert b"<svg" in out["comparison.svg"] and b"<script" not in out["comparison.svg"]
    assert not any(b"preview_id" in v for v in out.values())
    report = archive(d.c, d.url)
    assert json.loads(report["manifest.json"])["conformer_batch_count"] == 1
    prefix = f"conformer-pbe0/{hist['run_id']}/"
    for k in ("comparison.csv", "comparison.svg", "result.json", "frames/02/output.log", "source.json"):
        assert report[prefix + k] == out[k]
    for k in ("report.html", "report.md"):
        assert (
            "代表构象复算" in report[k].decode() and (prefix + "comparison.svg").encode() in report[k]
        )
    later = d.job(RUN, ticket(d, dict(q, ranks=[2])))
    d.post(DOWNLOAD, download, 409)
    single, one = result(d, later)
    assert single != hist and one["minima"] is None
    assert one["frames"][0]["mmff_relative_kj_mol"] is None
    assert "comparison.svg" not in unpack(d, DOWNLOAD, dict(single, preview_id=one["preview_id"]))
    assert result(d, later, 0)[1]["frames"] == view["frames"]
    monkeypatch.delenv(ENV)
    with TestClient(create_app(tmp_path), base_url="http://127.0.0.1", client=("127.0.0.1", 4490)) as c:
        c.headers.update({"X-MolWeave-Token": c.get("/api/bootstrap").json()["token"]})
        assert c.get(d.url).json() == later
        assert c.post(d.url + RESULT, json=hist).json()["frames"] == view["frames"]
        assert c.post(d.url + DOWNLOAD, json=download).status_code == 409
    target = next(plan["id"] for plan in p["plans"] if plan["id"] != PLAN)
    changed = reset_plan(d.c, d.url, target)
    assert "conformer_batches" not in changed and d.read() == changed
    assert not any(item.get("scope") == "conformer" for item in changed["files"])


@pytest.mark.parametrize(
    ("failure", "reason"),
    [
        ("SCF 未收敛", "convergence"),
        ("PySCF 2.15.0", "version"),
        ("超时", "timeout"),
        ("未知错误", "runtime"),
        ("corrupt", "invalid"),
        ("first", "invalid"),
    ],
)
def test_never_compare_an_incomplete_batch(sampled, solver, monkeypatch, failure, reason):
    d, q = sampled
    calculate = compute.run_conformer_pbe0
    outputs = []

    def interrupt(p, plan, f, **kwargs):
        if f["position"] == 1:
            outputs.append(calculate(p, plan, f, **kwargs))
            return outputs[0]
        if failure == "first":
            return outputs[0]
        if failure == "corrupt":
            return {"output.log": b"arbitrary", "result.json": b"{}"}
        raise RuntimeError(failure + " PRIVATE-TEST")

    monkeypatch.setattr(compute, "run_conformer_pbe0", interrupt)
    p = d.job(RUN, ticket(d, q), "failed")
    hist, view = result(d, p)
    assert len(solver) == 1 and view["status"] == "failed" and view["minima"] is None
    assert [r["status"] for r in view["frames"]] == ["success", "failed"]
    assert view["frames"][1]["reason"] == reason
    assert all(
        r["mmff_relative_kj_mol"] is None and r["pbe0_relative_kj_mol"] is None for r in view["frames"]
    )
    out = unpack(d, DOWNLOAD, dict(hist, preview_id=view["preview_id"]))
    assert not any(b"PRIVATE-TEST" in data for data in out.values())
    assert "comparison.svg" not in out and "frames/02/output.log" not in out
    assert "frames/01/output.log" in out and "frames/02/input.json" in out


def test_cancel_during_first_scf_only_owner_no_following_frames(sampled, solver, monkeypatch, service):
    d, q = sampled
    other = Desk(service, "丁烷")
    entered = threading.Event()

    def pending(p, plan, frame, *, timeout, cancelled):
        assert frame["position"] == 1
        entered.set()
        until = time.monotonic() + 8
        while not cancelled() and time.monotonic() < until:
            time.sleep(0.01)
        assert cancelled()
        # Even a valid response racing the cancel must be discarded.
        return synthetic(p, plan, frame)

    calculate = compute.run_conformer_pbe0
    monkeypatch.setattr(compute, "run_conformer_pbe0", pending)
    req = ticket(d, q)
    job = d.post(RUN, req)
    assert entered.wait(3)
    cancel = {"plan_id": PLAN, "job_id": job["id"]}
    other.post(CANCEL, cancel, 409)
    d.post(RUN, req, 409)
    d.post(PREVIEW, q, 409)
    d.post(CANCEL, cancel)
    assert wait(d, job)["status"] == "failed"
    d.post(CANCEL, cancel, 409)
    hist, view = result(d, d.read())
    assert hist["run_id"] == job["conformer_batch_id"]
    assert view["status"] == "cancelled" and view["minima"] is None
    assert [r["status"] for r in view["frames"]] == ["cancelled", "skipped"]
    assert not solver and all(r["energy_eh"] is None for r in view["frames"])
    d.post(RUN, req, 409)
    monkeypatch.setattr(compute, "run_conformer_pbe0", calculate)
    more = d.job(RUN, ticket(d, q))
    assert len(more["conformer_batches"]) == 2


def test_changed_or_missing_sampling_evidence_rejected(sampled, tmp_path):
    d, q = sampled
    store = Store(tmp_path)
    pid = d.read()["id"]
    original = store.load(pid)
    from copy import deepcopy

    for defect in ("no_version", "unbound", "ambiguous", "exchanged", "structure", "unknown"):
        p = deepcopy(original)
        row = p["results"][0]
        event = next(e for e in p["events"] if e.get("action") == "rdkit")
        if defect == "unbound":
            event.pop("source_digest")
            p["version"] = "0.28.0"
        elif defect == "ambiguous":
            p["results"].append(row)
        elif defect == "structure":
            p["structures"][0]["atoms"][0]["x"] += 0.01
        elif defect == "no_version":
            row["parameters"].pop("rdkit_version")
            event["source_digest"] = source_digest(p, row)
        elif defect == "exchanged":
            row["representative_count"] = 1
        else:
            row["parameters"]["rdkit_version"] = "arbitrary"
            event["source_digest"] = source_digest(p, row)
        store.save(p)
        d.post(PREVIEW, q, 409)
    original["version"] = "0.29.0"
    store.save(original)
    assert d.post(PREVIEW, q)["ranks"] == q["ranks"]
    for suffix in (
        "s1-conformers.xyz",
        "s1-conformers.sdf",
        "s1-conformers-audit.csv",
        "s1-conformers.csv",
    ):
        item = next(f for f in original["files"] if f["path"].endswith(suffix))
        path = store.file(original, item)
        data = path.read_bytes()
        path.write_bytes(data[:-1])
        d.post(PREVIEW, q, 409)
        path.write_bytes(data)
    assert d.post(PREVIEW, q)["ranks"] == q["ranks"]


def test_replay_detects_coordinated_table_or_output_swap(sampled, solver, tmp_path):
    d, q = sampled
    p = d.job(RUN, ticket(d, q))
    hist, view = result(d, p)
    store = Store(tmp_path)
    pid = p["id"]
    clean = store.load(pid)
    batch = view["run_id"]
    prefix = f"conformer-pbe0/{batch}/"

    def blocked():
        d.post(RESULT, hist, 409)
        d.post(DOWNLOAD, dict(hist, preview_id=view["preview_id"]), 409)
        d.post("/export", {}, 409)
        assert d.c.get(d.url).status_code == 409

    for name in (
        "result.json",
        "comparison.csv",
        "comparison.svg",
        "source.json",
        "frames/01/geometry.xyz",
        "frames/01/input.json",
        "frames/01/result.json",
        "frames/01/output.log",
    ):
        record = store.load(pid)
        files = {
            f["path"][len(prefix) :]: f for f in record["files"] if f.get("conformer_batch_id") == batch
        }
        f = files[name]
        source = store.file(record, f)
        before = source.read_bytes()
        data = (
            store.file(record, files[name.replace("01/", "02/")]).read_bytes()
            if name.startswith("frames/")
            else before + b" "
        )
        source.write_bytes(data)
        f["sha256"] = sha256(data).hexdigest()
        f["size"] = len(data)
        # Even rewriting all ordinary file digests and the index proof doesn't
        # replace the scientific binding to the original frame and its inputs.
        event = next(e for e in record["events"] if e["action"] == "conformer-pbe0")
        event["evidence_sha256"] = conformer_records._digest(
            record,
            record["conformer_batches"][0],
            {k: store.file(record, v).read_bytes() for k, v in files.items()},
        )
        store.save(record)
        blocked()
        assert d.c.get(f["url"]).status_code == 409
        source.write_bytes(before)
        store.save(clean)
    for key in ("events", "files", "conformer_batches"):
        record = store.load(pid)
        record[key].pop()
        store.save(record)
        blocked()
        store.save(clean)
    assert d.post(RESULT, hist)["frames"] == view["frames"]


def test_same_ranks_new_run_does_not_replace_the_previous_source(sampled, solver):
    d, q = sampled
    old = ticket(d, q)
    newer = d.job("/run", {"engine": "rdkit", "plan_id": d.plan, "consent": True})
    d.post(RUN, old, 409)
    first = ticket(d, q)
    other = dict(q, source_run_id=newer["results"][-1]["run_id"])
    assert q["source_run_id"] != other["source_run_id"]
    d.post(RUN, dict(first, **other), 409)
    p = d.job(RUN, ticket(d, q))
    assert all(f["source_run_id"] == q["source_run_id"] for f in solver)
    assert result(d, p)[1]["source_run_id"] == q["source_run_id"]


def test_source_files_changed_during_job_publish_nothing(sampled, solver, tmp_path, monkeypatch):
    d, q = sampled
    original = d.read()
    f = next(f for f in original["files"] if f["path"].endswith("s1-conformers.sdf"))
    path = Store(tmp_path).file(original, f)
    data = path.read_bytes()
    calculate = compute.run_conformer_pbe0

    def change(*args, **kwargs):
        files = calculate(*args, **kwargs)
        path.write_bytes(data[:-4])
        return files

    monkeypatch.setattr(compute, "run_conformer_pbe0", change)
    d.job(RUN, ticket(d, q), "failed")
    path.write_bytes(data)
    assert len(solver) == 1 and d.read() == original


def test_preserve_rdkit_range_for_larger_or_other_elements(service):
    client, state = service
    example = next(e for e in state["examples"] if "丁烷" in e["name"])
    for smiles in ("CCCl", "CCCCCCCC"):
        payload = {k: v for k, v in example.items() if k != "description"}
        payload["systems"] = [dict(payload["systems"][0], text=smiles)]
        reply = client.post("/api/projects", json=payload)
        assert reply.status_code == 200
        d = Desk.__new__(Desk)
        d.c, d.url, d.plan = client, "/api/projects/" + reply.json()["id"], PLAN
        d.post("/select", {"plan_id": PLAN})
        done = d.job("/run", {"plan_id": PLAN, "engine": "rdkit", "consent": True})
        req = {"plan_id": PLAN, "source_run_id": done["results"][0]["run_id"], "ranks": [1]}
        d.post(PREVIEW, req, 422)
        assert d.read() == done


@pytest.mark.skipif(os.getenv("MOLWEAVE_TEST_PYSCF") != "1", reason="需单独授权本机 PySCF 2.15.0")
def test_real_butane_two_single_points_and_offline_archive(service, monkeypatch):
    d, q = sample(service)
    req = ticket(d, q)
    job = d.post(RUN, req)
    limit = time.monotonic() + 640
    while job["status"] in ("running", "queued") and time.monotonic() < limit:
        time.sleep(0.1)
        job = d.c.get("/api/jobs/" + job["id"]).json()
    assert job["status"] == "success", job
    monkeypatch.delenv(ENV)
    hist, view = result(d, d.read())
    assert view["status"] == "success"
    assert [r["rank"] for r in view["frames"]] == [2, 1]
    assert all(r["energy_eh"] < 0 and r["cycles"] for r in view["frames"])
    raw = unpack(d, DOWNLOAD, dict(hist, preview_id=view["preview_id"]))
    assert all(b"converged SCF energy" in raw[f"frames/{i:02}/output.log"] for i in [1, 2])
    assert (
        archive(d.c, d.url)[f"conformer-pbe0/{hist['run_id']}/comparison.csv"] == raw["comparison.csv"]
    )


def test_partial_sampling_only_recomputes_a_valid_survivor(service, monkeypatch):
    from molweave.ensemble import _conformers

    worker = _conformers._worker
    monkeypatch.setattr(_conformers, "_worker", lambda *a, **kw: worker(*a, **kw)[:1])
    d = Desk(service, "丁烷")
    p = d.job("/run", {"engine": "rdkit", "plan_id": d.plan, "consent": True}, "failed")
    (row,) = p["results"]
    q = {"plan_id": PLAN, "source_run_id": row["run_id"], "ranks": [1]}
    view = d.post(PREVIEW, q)
    assert view["partial"] and view["representative_count"] == 1
    assert any("未成功" in w for w in view["warnings"])
    assert d.c.post(d.url + PREVIEW, json=dict(q, ranks=[1, 2])).status_code in (409, 422)
    assert d.read() == p


def test_nearly_equal_energies_keep_precision_without_visual_exaggeration():
    from xml.etree import ElementTree

    from molweave.conformer_report import _svg

    rows = [
        {"rank": 3, "rdkit_id": 12, "mmff_relative_kj_mol": 1e-9, "pbe0_relative_kj_mol": 0.0},
        {"rank": 2, "rdkit_id": 22, "mmff_relative_kj_mol": 0.0, "pbe0_relative_kj_mol": 1.03e-5},
    ]
    svg = ElementTree.fromstring(_svg({"frames": rows, "source_run_id": "a" * 12, "run_id": "b" * 12}))
    assert "1.03e-05" in "".join(svg.itertext())
    widths = [
        float(rect.get("width"))
        for rect in svg.findall("./{*}g/{*}rect")
        if rect.get("fill") in ("#087568", "#335bac")
    ]
    assert len(widths) == 4 and 0 < max(widths) < 0.01


def test_four_representatives_preserve_order_in_output(service, solver):
    client, state = service
    example = next(e for e in state["examples"] if "丁烷" in e["name"])
    payload = {k: v for k, v in example.items() if k != "description"}
    payload["systems"] = [dict(payload["systems"][0], text="CCCCCC")]
    reply = client.post("/api/projects", json=payload)
    assert reply.status_code == 200
    d = Desk.__new__(Desk)
    d.c, d.url, d.plan = client, "/api/projects/" + reply.json()["id"], PLAN
    d.post("/select", {"plan_id": PLAN})
    original = d.job("/run", {"plan_id": PLAN, "engine": "rdkit", "consent": True})
    ranks = [4, 2, 1, 3]
    q = {"plan_id": PLAN, "source_run_id": original["results"][0]["run_id"], "ranks": ranks}
    view = d.post(PREVIEW, q)
    assert view["timeout_seconds"] == 1200
    done = d.job(RUN, dict(q, preview_id=view["preview_id"], consent=True))
    _, record = result(d, done)
    assert [f["rank"] for f in record["frames"]] == [f["rank"] for f in solver] == ranks
    assert [f["xyz_sha256"] for f in record["frames"]] == [f["xyz_sha256"] for f in view["frames"]]
