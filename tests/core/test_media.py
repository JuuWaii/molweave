"""Shared gas reference, consent and evidence. Only the opt-in final test runs tblite."""

import csv
import io
import json
import sys
import threading
import time
import xml.etree.ElementTree as xml
from hashlib import sha256
from pathlib import Path
from zipfile import ZipFile

import pytest

from molweave import __version__, chemistry, media, storage
from molweave.compute import _alpb, _alpb_worker, _media, _run
from molweave.consent import Previews
from molweave.distance import KJ_PER_MOL
from tests.core.test_alpb import PairDesk
from tests.core.test_relaxation import Desk, requires_xtb

ROUTE = "/xtb/media/"
RUN = ROUTE + "run"
ORDER = ["water", "acetonitrile"]
PRIVATE = "PRIVATE-DEMO-DO-NOT-SHARE"


def query(d, order=ORDER):
    return {"plan_id": d.plan, "updated_at": d.read()["updated_at"], "solvents": order}


def preview(d, order=ORDER):
    q = query(d, order)
    v = d.post(ROUTE + "preview", q)
    return dict(q, run_id=v["run_id"], preview_id=v["preview_id"]), v


def key(p, index=-1):
    return {
        "plan_id": "xtb-alpb",
        "updated_at": p["updated_at"],
        "run_id": p["media_runs"][index]["run_id"],
    }


def archive(d, route, data):
    r = d.c.post(d.url + ROUTE + route, json=data)
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
    with ZipFile(io.BytesIO(r.content)) as z:
        assert z.testzip() is None and len(set(z.namelist())) == len(z.namelist())
        files = {k: z.read(k) for k in z.namelist()}
    manifest = json.loads(files["manifest.json"])
    assert sorted(files) == manifest["files"] and manifest["version"] == __version__
    assert {"software/CITATION.cff", "NOTICE", "LICENSE", "README.txt"} < files.keys()
    assert files["SHA256SUMS"].decode().splitlines() == [
        f"{sha256(b).hexdigest()}  {k}" for k, b in sorted(files.items()) if k != "SHA256SUMS"
    ]
    return files


def test_inputs_are_read_only_bounded_and_never_trigger_a_solver(service, monkeypatch):
    monkeypatch.delenv("MOLWEAVE_XTB_PYTHON", raising=False)
    monkeypatch.setattr(_alpb, "execute", lambda *a, **kw: pytest.fail("unexpected launch"))
    d = PairDesk(service)
    order = list(reversed(d.boot["alpb_solvents"]))
    body, v = preview(d, order)
    assert not v["ready"] and v["point_count"] == 9 and v["timeout"] == 600
    assert v["media"] == ["gas", *order] and v["project_solvent"] == "acetonitrile"
    files = archive(d, "inputs", body)
    assert files["geometry.xyz"] == d.original["structures"][0]["xyz"].encode()
    assert sha256(files["geometry.xyz"]).hexdigest() == v["sha256"]
    assert "energies.csv" not in files and "comparison.svg" not in files
    assert json.loads(files["manifest.json"])["status"] == "inputs"
    jobs = []
    for i, code in enumerate(v["media"], 1):
        b = files[f"{i:02d}-{code}/job.json"]
        assert sha256(b).hexdigest() == v["input_sha256"][code]
        job = json.loads(b)
        _alpb_worker.validate(job)
        assert job["task"] == "xtb-media" and job["run_id"] == body["run_id"]
        assert job["position"] == i and job["point_count"] == 9 and job["solvents"] == order
        assert job.get("solvent", "gas") == code
        assert job.get("convention") == ("gsolv" if i > 1 else None)
        jobs.append(
            {k: x for k, x in job.items() if k not in ("position", "medium", "solvent", "convention")}
        )
    assert all(x == jobs[0] for x in jobs)
    d.post(RUN, dict(body, consent=True), 409)
    assert d.read() == d.original and not d.read().get("media_runs")


@pytest.mark.parametrize(
    "order",
    [
        None,
        [],
        ["water"],
        ["gas", "water"],
        ["water", "water"],
        ["water", "Water"],
        ["water", "水"],
        ["water", "../dmso"],
        ["water", True],
        list(_media.SOLVENTS) + ["dmso"],
    ],
)
def test_strict_media_selection(service, order):
    d = PairDesk(service)
    d.post(ROUTE + "preview", query(d, order), 422)


def test_wrong_plan_and_untrusted_request_fields(service):
    desk = Desk(service, "四水合")
    desk.post(ROUTE + "preview", dict(query(desk), plan_id="xtb-alpb"), 409)
    d = PairDesk(service)
    q = query(d)
    for extra in (
        {"solvent": "water"},
        {"xyz": "x"},
        {"timeout": 601},
        {"engine": "xtb"},
        {"method": "GFN1-xTB"},
        {"version": __version__},
        {"charge": 0},
        {"script": "no"},
        {"run_id": "a" * 32},
    ):
        d.post(ROUTE + "preview", dict(q, **extra), 422)
    path = d.url + ROUTE + "preview"
    d.post(ROUTE + "preview?extra=1", q, 422)
    text = json.dumps(q)
    for invalid in (text[:-1] + ',"solvents":["water","dmso"]}', text[:-1] + ',"x":NaN}'):
        assert (
            d.c.post(path, content=invalid, headers={"Content-Type": "application/json"}).status_code
            == 422
        )
    assert d.c.post(path, json=q, headers={"X-MolWeave-Token": "wrong"}).status_code == 403
    d.post("/run", {"engine": "xtb-media", "plan_id": d.plan, "consent": True}, 422)


def test_invalid_or_stale_authorization_never_launches(service, monkeypatch):
    monkeypatch.setenv("MOLWEAVE_XTB_PYTHON", sys.executable)
    monkeypatch.setattr(_alpb, "execute", lambda *a, **kw: pytest.fail("unexpected launch"))
    d = PairDesk(service)
    other = PairDesk(service)
    a, _ = preview(d)
    d.post(RUN, dict(a, consent=False), 403)
    d.post(RUN, dict(a, consent=True), 409)
    a, _ = preview(d)
    d.post(RUN, dict(a, solvents=ORDER[::-1], consent=True), 409)
    d.post(RUN, dict(a, consent=True), 409)
    a, _ = preview(d)
    other.post(RUN, dict(a, updated_at=other.original["updated_at"], consent=True), 409)
    a, _ = preview(d)
    d.post(RUN, dict(a, run_id="0" * 32, consent=True), 409)
    a, _ = preview(d)
    b, _ = preview(d)
    d.post(RUN, dict(a, consent=True), 409)
    d.post(ROUTE + "inputs", dict(b, solvents=ORDER[::-1]), 409)
    d.post(RUN, dict(b, updated_at="changed", consent=True), 409)
    a, _ = preview(d)
    monkeypatch.delenv("MOLWEAVE_XTB_PYTHON")
    d.post(RUN, dict(a, consent=True), 409)
    monkeypatch.setenv("MOLWEAVE_XTB_PYTHON", sys.executable)
    monkeypatch.setattr(Previews, "TTL", -1)
    a, _ = preview(d)
    d.post(RUN, dict(a, consent=True), 409)
    assert d.read() == d.original and other.read() == other.original


def _synthetic(payload, change=None):
    """Synthetic SCC protocol, no scientific reference numbers and no external program."""
    job = json.loads(payload)
    n = len(job["elements"])
    occupied, odd = divmod(job["valence_electrons"], 2)
    assert not odd
    e = {"gas": -30.0, "water": -30.02, "acetonitrile": -30.01, "thf": -29.99}.get(
        job.get("solvent", "gas"), -30.03
    )
    versions = {"tblite": "0.8.0", "numpy": "1.0", "python": "3.11"}
    config = _alpb_worker.settings(job)
    rule = "-" * 60
    table = f"{rule}\n cycle total energy energy error density error\n{rule}\n"
    table += f" 1 {e:.11f} -1.0e-12 1.0e-7\n{rule}\n\n total: 0.001 sec\n"
    raw = {
        "method": job["method"],
        "input_sha256": sha256(payload).hexdigest(),
        "settings": config,
        "versions": versions,
        "converged": True,
        "energy_eh": e,
        "gradient_eh_bohr": [[0.0, 0.001, 0.002]] * n,
        "atomic_charges_e": [job["charge"]] + [0.0] * (n - 1),
        "orbital_occupations_e": [2.0] * occupied + [0.0] * (job["spatial_orbitals"] - occupied),
    }
    if change:
        table = change(job, raw, table)
    raw["scc_log_sha256"] = sha256(table.encode()).hexdigest()
    data = _run._json(raw)
    log = (
        json.dumps(versions)
        + "\ninput_sha256="
        + sha256(payload).hexdigest()
        + "\n"
        + json.dumps(config)
        + "\n"
        + table
        + f"GFN2-xTB energy (Eh) = {e:.16g}\nraw_sha256="
        + sha256(data).hexdigest()
        + "\n"
    )
    return log.encode(), data


def stub(monkeypatch, failure=None, change=None):
    calls = []

    def child(engine, exe, work, deadline, *, cancelled):
        payload = (work / "job.json").read_bytes()
        job = json.loads(payload)
        assert engine == "xtb-alpb" and exe.is_absolute()
        assert not cancelled()
        calls.append((job["position"], job.get("solvent", "gas"), deadline))
        if failure and (problem := failure(job, cancelled)):
            return b"untrusted", PRIVATE.encode(), problem
        log, data = _synthetic(payload, change)
        (work / "done.json").write_bytes(data)
        return log, b"", ""

    monkeypatch.setenv("MOLWEAVE_XTB_PYTHON", sys.executable)
    monkeypatch.setattr(_alpb, "execute", child)
    return calls


def run(d, order=ORDER, expected="success"):
    body, _ = preview(d, order)
    p = d.job(RUN, dict(body, consent=True), expected)
    d.post(RUN, dict(body, consent=True), 409)
    return p


def test_short_write_retains_previous_history_without_publishing_a_partial_batch(service, monkeypatch):
    stub(monkeypatch)
    d = PairDesk(service)
    previous = run(d)
    original = Path.write_bytes

    def interrupted(path, data):
        if path.name == "receipt.json":
            return original(path, data[:-1])
        return original(path, data)

    monkeypatch.setattr(Path, "write_bytes", interrupted)
    assert run(d, ORDER[::-1], "failed") == previous
    assert d.post(ROUTE + "view", key(previous))["complete"]
    assert json.loads(d.archive()["manifest.json"])["xtb_media_count"] == 1


def test_series_does_not_replace_the_pair_and_replays_without_engine(service, monkeypatch):
    calls = stub(monkeypatch)
    example = chemistry.xtb_alpb_example()
    del example["description"]
    example["name"] = example["systems"][0]["name"] = PRIVATE
    example["systems"][0]["text"] = example["systems"][0]["text"].replace(
        example["systems"][0]["text"].splitlines()[1], PRIVATE
    )
    d = PairDesk(service, example)
    body, v = preview(d, [*ORDER, "thf"])
    inputs = archive(d, "inputs", body)
    d.job(RUN, dict(body, consent=True))
    p = run(d, ORDER[::-1])
    assert [x[1] for x in calls] == ["gas", *ORDER, "thf", "gas", *ORDER[::-1]]
    assert len({x[2] for x in calls}) == 2 and not p["results"]
    for field in ("structures", "systems", "plans", "files", "figures", "solvent", "literature"):
        assert p[field] == d.original[field]
    monkeypatch.delenv("MOLWEAVE_XTB_PYTHON")
    assert len(p["media_runs"]) == 2
    query0 = key(p, 0)
    data = d.post(ROUTE + "view", query0)
    assert data["complete"] and data["completed"] == 4 and data["media"] == v["media"]
    assert data["input_sha256"] == v["input_sha256"]
    assert d.post(ROUTE + "view", key(p))["media"] != data["media"]
    for i, pt in enumerate(data["points"]):
        delta = pt["energy_eh"] - data["points"][0]["energy_eh"]
        assert pt["delta_eh"] == delta and pt["delta_kj_mol"] == delta * KJ_PER_MOL
        assert pt["force_vectors_au"][0] == [0, -0.001, -0.002]
        assert pt["status"] == "success" and pt["scf_steps"] == 1
    d.post(ROUTE + "download", dict(query0, reference="ethanol"), 422)
    d.post(ROUTE + "view", dict(query0, updated_at=d.original["updated_at"]), 409)
    d.post(ROUTE + "view", dict(query0, run_id="0" * 32), 409)
    d.post(ROUTE + "view", dict(query0, reference="water"), 422)
    d.post(ROUTE + "download", dict(query0, reference=PRIVATE), 422)
    for ref in v["media"]:
        files = archive(d, "download", dict(query0, reference=ref))
        blob = b"".join(files.values())
        assert not any(s.encode() in blob for s in (PRIVATE, p["id"], body["preview_id"]))
        summary = json.loads(files["summary.json"])
        assert summary["reference"] == ref and summary["input_sha256"] == v["input_sha256"]
        assert summary["producer_version"] == json.loads(files["receipt.json"])["version"]
        svg = files["comparison.svg"]
        assert xml.fromstring(svg).tag.endswith("svg") and b"<script" not in svg and b"href=" not in svg
        csvrows = list(csv.DictReader(files["energies.csv"].decode("utf-8-sig").splitlines()))
        assert [r["medium"] for r in csvrows] == v["media"]
        zero = data["points"][v["media"].index(ref)]["energy_eh"]
        for i, (row, pt) in enumerate(zip(csvrows, data["points"], strict=True), 1):
            expected = (pt["energy_eh"] - zero) * KJ_PER_MOL
            assert float(row["delta_reference_kj_mol"]) == expected
            assert float(row["delta_gas_kj_mol"]) == pt["delta_kj_mol"]
            f = f"{i:02d}-{pt['medium']}/job.json"
            assert files[f] == inputs[f]
    assert d.read() == p
    report = d.archive()
    assert json.loads(report["manifest.json"])["xtb_media_count"] == 2
    assert json.loads(report["manifest.json"])["xtb_alpb_count"] == 0
    assert "尚无计算记录" not in report["report.html"].decode()
    for row in p["media_runs"]:
        path = f"media/{row['run_id']}/"
        assert json.loads(report[path + "summary.json"])["reference"] == "gas"
        assert (path + "comparison.svg").encode() in report["report.html"]
    assert len(calls) == 7


@pytest.mark.parametrize(
    ("fail", "message"), [(1, "超时"), (2, "未收敛"), (3, "无法启用"), (2, PRIVATE)]
)
def test_no_comparison_from_partial_series(service, monkeypatch, fail, message):
    calls = stub(monkeypatch, lambda j, _: message if j["position"] == fail else None)
    d = PairDesk(service)
    p = run(d, expected="failed")
    assert len(calls) == fail
    row = d.post(ROUTE + "view", key(p))
    assert not row["complete"] and row["completed"] == fail - 1
    points = row["points"]
    assert [x["status"] for x in points] == ["success"] * (fail - 1) + ["failed"] + ["skipped"] * (
        3 - fail
    )
    assert all(pt["delta_eh"] is None and pt["delta_kj_mol"] is None for pt in points)
    assert all(pt["energy_eh"] is None for pt in points[fail - 1 :])
    files = archive(d, "download", dict(key(p), reference="gas"))
    assert "comparison.svg" not in files and PRIVATE.encode() not in b"".join(files.values())
    assert ("atoms.csv" in files) == (fail > 1)
    rows = csv.DictReader(files["energies.csv"].decode("utf-8-sig").splitlines())
    assert all(not r["delta_gas_kj_mol"] and not r["delta_reference_kj_mol"] for r in rows)
    d.post(ROUTE + "download", dict(key(p), reference="water"), 422)
    report = d.archive()
    assert not any(f.startswith("media/") and f.endswith(".svg") for f in report)
    assert "本批不提供差值" in report["report.md"].decode()


@pytest.mark.parametrize(
    "fault", ["env", "settings", "charge", "versions", "nonfinite", "converged", "log", "extra"]
)
def test_rejects_inconsistent_raw_outputs_even_with_recomputed_inner_hashes(
    service, monkeypatch, fault
):
    def change(job, raw, table):
        if job["position"] == 2:
            if fault == "env":
                raw["versions"]["python"] = "3.12"
            if fault == "settings":
                raw["settings"]["interaction"][1] = "toluene"
            if fault == "charge":
                raw["atomic_charges_e"][0] += 0.4
            if fault == "versions":
                raw["versions"]["tblite"] = "0.7.0"
            if fault == "nonfinite":
                raw["energy_eh"] = 1e100
            if fault == "converged":
                raw["converged"] = False
            if fault == "log":
                table = table.replace("1.0e-7", "1.0e-1")
            if fault == "extra":
                table += PRIVATE + "\n"
        return table

    calls = stub(monkeypatch, change=change)
    d = PairDesk(service)
    p = run(d, expected="failed")
    assert len(calls) == 2 and p["media_runs"][0]["completed"] == 1
    assert PRIVATE not in str(d.post(ROUTE + "view", key(p)))


def test_cancellation_after_gas_and_duplicate_submission(service, monkeypatch):
    entered = threading.Event()

    def wait(job, cancelled):
        if job["position"] == 2:
            entered.set()
            end = time.monotonic() + 10
            while not cancelled() and time.monotonic() < end:
                time.sleep(0.01)
            return "cancelled"

    calls = stub(monkeypatch, wait)
    d, other = PairDesk(service), PairDesk(service)
    body, _ = preview(d)
    req = dict(body, consent=True)
    task = d.post(RUN, req)
    assert entered.wait(5) and task["media_run_id"] == body["run_id"]
    d.post(RUN, req, 409)
    d.post(ROUTE + "preview", query(d), 409)
    d.post("/export", {}, 409)
    jid = task["id"]
    cancel = {"plan_id": d.plan, "job_id": jid}
    other.post(ROUTE + "cancel", cancel, 409)
    d.post(ROUTE + "cancel", cancel)
    d.post(ROUTE + "cancel", cancel, 409)
    end = time.monotonic() + 8
    while time.monotonic() < end:
        task = d.c.get("/api/jobs/" + jid).json()
        if task["status"] == "failed":
            break
        time.sleep(0.025)
    assert "取消" in task["message"]
    p = d.read()
    assert len(p["media_runs"]) == 1 and len(calls) == 2
    result = d.post(ROUTE + "view", key(p))
    assert [x["status"] for x in result["points"]] == ["success", "cancelled", "skipped"]
    assert result["status"] == "cancelled" and not result["complete"]
    assert other.read() == other.original


def test_quota_and_authorization_expire_on_drift(service, monkeypatch, tmp_path):
    calls = stub(monkeypatch)
    d = PairDesk(service)
    body, _ = preview(d)
    with monkeypatch.context() as m:
        m.setattr(storage, "MAX_FILES", len(d.original["files"]) + 3)
        d.post(RUN, dict(body, consent=True), 409)
        again, view = preview(d)
        assert not view["ready"] and "配额" in view["warnings"][0]
        assert archive(d, "inputs", again)
    body, _ = preview(d)
    store = storage.Store(tmp_path)
    p = store.load(d.original["id"])
    with monkeypatch.context() as m:
        original = media._confirmed

        def altered(store, pid, batch):
            current = store.load(pid)
            current["name"] = "其他已写入的修改"
            store.save(current)
            return original(store, pid, batch)

        m.setattr(media, "_confirmed", altered)
        result = d.job(RUN, dict(body, consent=True), "failed")
    assert not result.get("media_runs") and not calls
    assert d.read()["name"] == "其他已写入的修改"
    assert d.read()["files"] == p["files"]


def test_tampered_originals_indexes_and_repacked_outputs_cannot_be_viewed_or_exported(
    service, monkeypatch, tmp_path
):
    stub(monkeypatch)
    d = PairDesk(service)
    run(d)
    p = run(d)
    store = storage.Store(tmp_path)
    root = store.project_dir(p["id"])
    q = key(p)

    def refused():
        d.post(ROUTE + "view", q, 409)
        d.post(ROUTE + "download", dict(q, reference="gas"), 409)
        d.post("/export", {}, 409)

    first, second = store.load(p["id"])["media_runs"]
    batch = root / "files" / second["bundle"]
    original = root / "project.json"
    manifest = original.read_bytes()
    # A previous run of the very same molecule and solvent is still not this run.
    for name in (
        "geometry.xyz",
        "receipt.json",
        "01-gas/job.json",
        "02-water/output.log",
        "03-acetonitrile/done.json",
    ):
        path = batch / name
        before = path.read_bytes()
        path.write_bytes(
            (root / "files" / first["bundle"] / name).read_bytes()
            if name.endswith(("json", "log"))
            else before + b" "
        )
        refused()
        path.write_bytes(before)
    for suffix in ("s1.xyz", "s1-original.xyz", "s1-xtb-gas-job.json", "s1-xtb-alpb-job.json"):
        (item,) = [f for f in p["files"] if f["path"].endswith("/" + suffix)]
        path = store.file(p, item)
        before = path.read_bytes()
        path.write_bytes(before + b" ")
        refused()
        path.write_bytes(before)
    for change in ("header", "index", "event", "version", "splice", "atom", "solvent"):
        current = json.loads(manifest)
        entries = current["media_runs"]
        if change == "header":
            entries[-1]["header"]["media"].reverse()
        if change == "index":
            entries[-1]["size"] += 1
        if change == "event":
            current["events"].pop()
        if change == "version":
            current["plans"][0]["method"] = "unknown"
        if change == "splice":
            entries[-1] = entries[0]
        if change == "atom":
            current["structures"][0]["atoms"][1]["x"] += 0.01
        if change == "solvent":
            current["solvent"] = "水"
        original.write_bytes(storage.encode(current))
        refused()
        original.write_bytes(manifest)
    # Even with matching outer file hashes and manifest, revalidate each raw worker transcript.
    receipt = batch / "receipt.json"
    obj = json.loads(receipt.read_bytes())
    name = "03-acetonitrile/done.json"
    current = json.loads(manifest)
    raw = json.loads((batch / name).read_bytes())
    raw["energy_eh"] = -31.01
    assert len(_run._json(raw)) == (batch / name).stat().st_size
    (batch / name).write_bytes(_run._json(raw))
    obj["sha256"][name] = storage.digest(batch / name)
    receipt.write_bytes(storage.encode(obj))
    index = current["media_runs"][-1]
    index["sha256"] = current["events"][-1]["receipt_sha256"] = storage.digest(receipt)
    current["events"][-1]["index_sha256"] = media.fingerprint(index)
    original.write_bytes(storage.encode(current))
    refused()
    assert d.post(ROUTE + "view", key(p, 0))["complete"]


def test_history_plan_boundary_and_reset(service, monkeypatch, tmp_path):
    stub(monkeypatch)
    d = PairDesk(service)
    p = run(d)
    other = PairDesk(service)
    other.post(ROUTE + "view", dict(key(p), updated_at=other.original["updated_at"]), 409)
    original = storage.Store(tmp_path).load(p["id"])["media_runs"][0]["bundle"]
    directory = tmp_path / p["id"] / "files" / original
    assert directory.is_dir()
    d.post("/select", {"plan_id": d.plan})
    assert d.read() == p
    alt = next({"plan_id": v["id"]} for v in p["plans"] if v["id"] != d.plan)
    d.post("/select", alt, 409)
    view = d.post("/select/preview", alt)
    assert view["counts"]["media_runs"] == 1 and view["requires_confirmation"]
    assert "多介质" in "".join(view["warnings"])
    switched = d.post("/select", dict(alt, preview_id=view["preview_id"], confirmed=True))
    assert not switched.get("media_runs") and not directory.exists()
    d.post(ROUTE + "view", key(p), 409)
    assert json.loads(d.archive()["manifest.json"])["xtb_media_count"] == 0


def test_series_worker_fails_closed_and_keeps_single_point_budget(service, monkeypatch):
    monkeypatch.delenv("MOLWEAVE_XTB_PYTHON", raising=False)
    d = PairDesk(service)
    body, _ = preview(d)
    files = archive(d, "inputs", body)
    job = json.loads(files["02-water/job.json"])
    for field, value in [
        ("point_count", 2),
        ("position", True),
        ("position", 1),
        ("position", 3),
        ("solvents", ["water", "water"]),
        ("solvents", ORDER[::-1]),
        ("source_binding", "?"),
        ("pair_solvent", "water"),
        ("timeout_s", 601),
        ("convention", "bar1mol"),
        ("solvent", "gas"),
        ("medium", "gas"),
        ("run_id", "a"),
        ("task", "xtb-alpb"),
    ]:
        with pytest.raises((ValueError, KeyError)):
            _alpb_worker.validate({**job, field: value})
    payload = files["01-gas/job.json"]
    assert _media.calculate(None, payload, 0, lambda: False) == ("timeout", {})
    assert _media.calculate(None, payload, 1e20, lambda: True) == ("cancelled", {})
    log, raw = _synthetic(payload)
    assert _media.verified(payload, log.replace(b"\n", b"\r\n"), raw)["energy_eh"] == -30


@requires_xtb
def test_real_order_reversal_and_original_pair_stay_independent(service, monkeypatch):
    d = PairDesk(service)
    single, _ = d.approve("/xtb/alpb", solvent="acetonitrile")
    old = d.job("/xtb/alpb/run", single)
    run(d, ORDER)
    p = run(d, ORDER[::-1])
    assert p["results"] == old["results"] and p["files"] == old["files"]
    monkeypatch.delenv("MOLWEAVE_XTB_PYTHON")
    a, b = (d.post(ROUTE + "view", key(p, i)) for i in (0, 1))
    assert a["media"] == ["gas", *ORDER] and b["media"] == ["gas", *ORDER[::-1]]
    assert a["input_sha256"]["gas"] != b["input_sha256"]["gas"]
    for i, j in ((0, 0), (1, 2), (2, 1)):
        x, y = a["points"][i], b["points"][j]
        assert x["energy_eh"] == pytest.approx(y["energy_eh"], abs=1e-10)
        assert sum(x["atomic_charges_e"]) == pytest.approx(1, abs=1e-5)
        assert x["delta_kj_mol"] == pytest.approx(y["delta_kj_mol"], abs=1e-7)
    assert a["points"][2]["energy_eh"] == pytest.approx(
        old["results"][0]["alpb"]["energy_eh"], abs=1e-10
    )
    assert a["points"][0]["energy_eh"] == pytest.approx(
        old["results"][0]["gas"]["energy_eh"], abs=1e-10
    )
    report = d.archive()
    manifest = json.loads(report["manifest.json"])
    assert manifest["xtb_media_count"] == 2 and manifest["xtb_alpb_count"] == 1
