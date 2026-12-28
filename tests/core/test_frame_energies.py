"""Rejoin only same-source archived children. All data are synthetic local classroom geometries."""

import csv
import io
import json
import math
import os
import sys
from copy import deepcopy
from hashlib import sha256
from types import SimpleNamespace
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient

from molweave import compute, frame_energies, lithium, workflow
from molweave.compute import _frame_point, _run, _xtb
from molweave.consent import Previews
from molweave.server import create_app
from molweave.storage import Store, encode
from tests.core import test_lithium as li
from tests.core.test_batches import BatchDesk, requires_xtb
from tests.core.test_frame_project import geometry_only, preview, query, reject, snapshot, url
from tests.core.test_sdf_group import PLAN, PROJECT, analyze, checked, selected
from tests.core.test_workbench import submit
from tests.release import trajectory

POINTS = "/frame/energies/"
PBE = "pbe0-svp"


def _query(parent, row=None):
    data = query(parent, row=row)
    del data["frame"]
    return data


def _search(c, parent, row=None):
    path = url(parent) + POINTS
    q = _query(parent, row)
    found = submit(c, path + "list", **q)
    assert "energy_eh" not in json.dumps(found)
    choices = found["candidates"]
    picks = [{k: r[k] for k in ("project_id", "run_id", "sha256")} for r in choices]
    return path, dict(q, selections=picks), choices


def _prepare(c, parent, frame, row=None, *, plan="xtb-gfn2", q=0):
    _, body = preview(c, parent, frame, row)
    child = submit(
        c,
        url(parent) + "/frame/project",
        **dict(
            body,
            name="同名 private-marker",
            charge=q,
            direction="气相固定几何 PBE0/def2-SVP 单点复算"
            if plan != PLAN["plan_id"]
            else "GFN2-xTB 气相固定几何单点",
        ),
    )
    return submit(c, url(child) + "/select", plan_id=plan)


def _run_job(c, p, engine="xtb"):
    uri = url(p)
    desk = SimpleNamespace(c=c, url=uri, post=lambda path, body: submit(c, uri + path, **body))
    return BatchDesk.job(
        desk, "/run", {"engine": engine, "plan_id": p["selected_plan_id"], "consent": True}
    )


@pytest.fixture
def simulated(monkeypatch):
    """Only replace the xTB process. The real workflow, job, indexing and replay run unchanged."""
    settings = {"numpy": "2.0.0", "energy": -10.0, "fail": False}

    def execute(engine, exe, work, deadline):
        assert engine == "xtb"
        if settings["fail"]:
            return b"", b"TEST", "synthetic failure"
        data = (work / "job.json").read_bytes()
        job = json.loads(data)
        n = len(job["numbers"])
        occ = job["valence_electrons"] // 2
        v = {"tblite": "0.8.0", "numpy": settings["numpy"], "python": "3.11"}
        e = settings["energy"]
        raw = {
            "method": "GFN2-xTB",
            "input_sha256": sha256(data).hexdigest(),
            "versions": v,
            "converged": True,
            "energy_eh": e,
            "gradient_eh_bohr": settings.get("gradient", [[0.0] * 3] * n),
            "atomic_charges_e": [float(job["charge"])] + [0.0] * (n - 1),
            "orbital_occupations_e": [2.0] * occ + [0.0] * (job["spatial_orbitals"] - occ),
        }
        (work / "done.json").write_bytes(encode(raw) + b"\n")
        log = [
            json.dumps(v),
            "GFN2-xTB / gas / single point",
            f"atoms={n} charge={job['charge']} uhf=0 positions=bohr",
            "-" * 60,
            "cycle total energy energy error density error",
            "-" * 60,
            f"1 {e} 0 0",
            f"2 {e} 0 0",
            "-" * 60,
            "total: 0.01 sec",
            f"GFN2-xTB energy (Eh) = {e:.16g}",
            "",
        ]
        return "\n".join(log).encode(), b"", None

    monkeypatch.setenv("MOLWEAVE_XTB_PYTHON", sys.executable)
    monkeypatch.setattr(_run, "execute", execute)
    return settings


def _download(c, path, q):
    v = submit(c, path + "preview", **q)
    body = dict(q, preview_id=v.pop("preview_id"))
    assert v.pop("expires_in") == 600
    response = c.post(path + "download", json=body)
    assert response.status_code == 200 and response.headers["content-type"] == "application/zip"
    with ZipFile(io.BytesIO(response.content)) as z:
        assert set(z.namelist()) == set(json.loads(z.read("manifest.json"))["files"])
        assert {"NOTICE", "LICENSE", "software/CITATION.cff"} <= set(z.namelist())
        assert json.loads(z.read("energies.json")) == v
        assert len(z.read("SHA256SUMS").splitlines()) == len(z.namelist()) - 1
        for line in z.read("SHA256SUMS").decode().splitlines():
            digest, name = line.split("  ")
            assert sha256(z.read(name)).hexdigest() == digest
        assert not any(b"private-marker" in z.read(k) for k in z.namelist())
        for k in (b'"xyz"', b'"atoms"', b'"name"', b'"path"', b"preview_id", b"selected_literature"):
            assert k not in z.read("energies.json")
        rows = list(csv.DictReader(io.StringIO(z.read("energies.csv").decode("utf-8-sig"))))
    return v, body, rows


def test_explicit_runs_coverage_ties_and_private_export(service, simulated, tmp_path, monkeypatch):
    c, _ = service
    _, _, args = checked(c)
    p = submit(c, PROJECT, **args)
    assert p["selected_plan_id"] is None and not _search(c, p)[2]
    a = _run_job(c, _prepare(c, p, 3))
    simulated["energy"] = -10.0 + 1e-12
    second = _run_job(c, a)
    simulated["energy"] = -10.0
    b = _run_job(c, _prepare(c, p, 1))
    a2 = _run_job(c, _prepare(c, p, 3))
    monkeypatch.delenv("MOLWEAVE_XTB_PYTHON")
    monkeypatch.setattr(compute, "run_calculation", lambda *a, **k: pytest.fail("No execution"))
    start = snapshot(tmp_path)
    path, q, items = _search(c, p)
    assert [(x["frame"], x["position"]) for x in items] == [(1, 3), (3, 2), (3, 2), (3, 2)]
    picks = {x["run_id"]: x for x in q["selections"]}
    first, r1, r2, r3 = [picks[x["results"][-1]["run_id"]] for x in (b, a, second, a2)]
    reject(c, path + "preview", dict(q, selections=[r1, r2]), 422)
    reject(c, path + "preview", dict(q, selections=[r2, r3]))
    q["selections"] = [r2, first]
    v, body, rows = _download(c, path, q)
    assert [r["frame"] for r in v["rows"]] == [1, 3]
    assert v["source"]["frame_count"] == 3 and v["methods"][0]["zero_frames"] == [1]
    assert 0 < float(rows[1]["xtb_relative_kj_mol"]) < 1e-6
    assert not rows[0]["pbe0_energy_eh"] and all(x["pbe0"] is None for x in v["rows"])
    assert r1["run_id"] not in str(v) and a2["id"] not in str(v)
    equal = submit(c, path + "preview", **dict(q, selections=[r1, first]))
    assert equal["methods"][0]["zero_frames"] == [1, 3]
    single, _, csv_rows = _download(c, path, dict(q, selections=[r3]))
    assert not single["methods"][0]["zero_frames"]
    assert (
        not csv_rows[0]["xtb_relative_kj_mol"] and single["rows"][0]["xtb"]["relative_kj_mol"] is None
    )
    for change in ([first, r2], [r1, first], [r2]):
        reject(c, path + "download", dict(body, selections=change))
    monkeypatch.setattr(Previews, "TTL", -1)
    expired = submit(c, path + "preview", **q)
    reject(c, path + "download", dict(q, preview_id=expired["preview_id"]))
    assert start == snapshot(tmp_path)


def test_identical_xyz_four_distinct_origins_and_state(service, simulated, tmp_path):
    c, _ = service
    base, p = selected(c)
    p = submit(c, base + "/trajectory/sdf", **analyze(p, False))
    text = tmp_path / p["id"] / "project.json"
    doc = json.loads(text.read_bytes())
    src = next(f for f in doc["files"] if f["path"].endswith("sdf/frames.xyz"))
    xyz = Store(tmp_path).file(doc, src).read_text()
    for _ in range(2):
        p = submit(c, base + "/trajectory", text=xyz, system_id="s1")
    unrelated = selected(c)[1]
    for row in [None, *p["results"]]:
        _run_job(c, _prepare(c, p, 2, row))
    checks = []
    for row in [None, *p["results"]]:
        path, q, items = _search(c, p, row)
        assert len(items) == 1
        view = submit(c, path + "preview", **q)
        assert view["rows"][0]["position"] == (1 if row in (None, p["results"][0]) else None)
        checks.append((q, view))
    assert len({v["source"]["source_sha256"] for q, v in checks}) == 1
    assert len({v["rows"][0]["xtb"]["xyz_sha256"] for q, v in checks}) == 1
    for i, (q, v) in enumerate(checks):
        reject(c, path + "preview", dict(q, selections=checks[i - 1][0]["selections"]))
        reject(c, path + "download", dict(q, preview_id=checks[i - 1][1]["preview_id"]))
    assert not _search(c, unrelated)[2]
    reject(
        c,
        url(unrelated) + POINTS + "preview",
        dict(_query(unrelated), selections=checks[0][0]["selections"]),
    )


def test_legacy_xyz_manual_charge_and_versions(service, simulated, monkeypatch):
    c, _ = service
    p = geometry_only(c, q=None)
    source = p["results"][0]
    monkeypatch.setattr(workflow, "__version__", "0.44.0")
    for frame, q, v in ((1, 0, "2.0"), (2, 2, "2.0"), (3, 0, "2.1")):
        simulated["numpy"] = v
        _run_job(c, _prepare(c, p, frame, source, q=q))
    path, query, items = _search(c, p, source)
    assert [x["charge"] for x in items] == [0, 2, 0]
    a, b, d = query["selections"]
    for pair in ([a, b], [a, d]):
        reject(c, path + "preview", dict(query, selections=pair))
    assert submit(c, path + "preview", **dict(query, selections=[a]))["methods"][0]["charge"] == 0


def test_strict_local_request_and_lightweight_history(service, simulated, tmp_path, monkeypatch):
    c, _ = service
    _, p = selected(c)
    child = _run_job(c, _prepare(c, p, 1))
    path, q, _items = _search(c, p)
    brief = q["selections"][0]
    for selections in (
        [],
        [brief] * 2,
        [dict(brief, project_id=f"{i:032x}") for i in range(65)],
        [dict(brief, run_id=1)],
        [dict(brief, project_id="../private-marker")],
        [dict(brief, frame=2)],
        [dict(brief, energy_eh=3)],
        [dict(brief, path="private-marker")],
    ):
        reject(c, path + "preview", dict(q, selections=selections), 422)
    reject(c, path + "list", q, 422)
    reject(c, path + "preview", dict(q, frame=1), 422)
    reject(c, path + "preview?x=a", q, 422)
    reject(c, path + "preview", dict(q, selections=[dict(brief, sha256="a" * 64)]))
    reject(c, path + "preview", dict(q, updated_at="2000"))
    reject(c, path + "preview", dict(q, plan_id=None))
    reject(c, path + "preview", dict(q, selections=[dict(brief, project_id=p["id"])]))
    reject(c, path + "preview", dict(q, group_sha256="0" * 64))
    reject(c, path + "preview", dict(q, secret="x" * 25000), 413)
    raw = json.dumps(q)[:-1] + ',"source":"sdf"}'
    assert (
        c.post(path + "preview", content=raw, headers={"content-type": "application/json"}).status_code
        == 422
    )
    assert c.post(path + "preview", json=q, headers={"X-API-Key": "test-only"}).status_code == 422
    for pid, invalid in (("a" * 32, b"{"), ("b" * 32, b"null")):
        directory = tmp_path / pid
        directory.mkdir()
        (directory / "project.json").write_bytes(invalid)
    monkeypatch.setattr(Store, "file", lambda *a: pytest.fail("History must not open artifacts"))
    entry = next(e for e in c.get("/api/bootstrap").json()["projects"] if e["id"] == child["id"])
    assert entry["method"] == "GFN2-xTB" and entry["frame_summary"]["position"] == 3
    assert "origin_sha256" not in str(entry) and "systems" not in entry


def test_partial_damage_does_not_block_unrelated_selections(service, tmp_path, simulated, monkeypatch):
    c, _ = service
    parent = selected(c)[1]
    good = _run_job(c, _prepare(c, parent, 1))
    later = _run_job(c, good)
    bad = _run_job(c, _prepare(c, parent, 2))
    other = _prepare(c, parent, 3)
    simulated["fail"] = True
    uri = url(other)
    BatchDesk.job(
        SimpleNamespace(c=c, url=uri, post=lambda path, body: submit(c, uri + path, **body)),
        "/run",
        dict(PLAN, engine="xtb", consent=True),
        expected="failed",
    )
    path, q, choices = _search(c, parent)
    assert len(choices) == 3 and {x["project_id"] for x in choices} == {good["id"], bad["id"]}
    picks = {r["run_id"]: r for r in q["selections"]}
    q["selections"] = [picks[good["results"][0]["run_id"]]]
    view, body, _ = _download(c, path, q)
    store = Store(tmp_path)

    def remove(p, rid):
        doc = store.load(p["id"])
        f = next(f for f in doc["files"] if f["path"].endswith(".out") and f["run_id"] == rid)
        store.file(doc, f).unlink()

    for record in (later, bad):
        rid = record["results"][-1]["run_id"]
        remove(record, rid)
        reject(c, path + "preview", dict(q, selections=[picks[rid]]))
    assert _download(c, path, q)[0] == view
    assert c.post(path + "download", json=body).status_code == 200
    damaged = tmp_path / bad["id"] / "project.json"
    damaged.write_bytes(b"{")
    assert len(_search(c, parent)[2]) == 2
    (tmp_path / good["id"]).rename(tmp_path / "archived")
    reject(c, path + "download", body)


def test_changes_to_parent_child_event_result_job_and_trace(service, tmp_path, simulated, monkeypatch):
    c, _ = service
    base, parent = selected(c)
    parent = submit(c, base + "/trajectory/sdf", **analyze(parent, False))
    row = parent["results"][0]
    child = _run_job(c, _prepare(c, parent, 2, row))
    path, q, _items = _search(c, parent, row)
    _, body, _ = _download(c, path, q)
    doc = tmp_path / child["id"] / "project.json"
    original = doc.read_bytes()
    data = json.loads(original)
    for change in [
        lambda p: p["results"][0].update(energy_eh=-1.0),
        lambda p: p["results"][0].update(status="failed"),
        lambda p: p["results"][0].update(source="import"),
        lambda p: p["results"][0].update(medium="solvent"),
        lambda p: p["events"][-1].update(statuses=["failed"]),
        lambda p: p["events"][-1].pop("point_binding"),
        lambda p: p["frame_origin"].update(frame=1),
        lambda p: p["frame_origin"]["sdf"].update(position=2),
        lambda p: p["frame_origin"].update(source_project_id="a" * 32),
        lambda p: p["frame_origin"].update(source_run_id="a" * 12),
        lambda p: p["frame_origin"].update(fragments=[[1], [2, 3]]),
        lambda p: p["systems"][0].update(charge=1),
        lambda p: p["structures"][0]["atoms"][0].update(x=0),
        lambda p: p.update(selected_plan_id="other"),
        lambda p: p.update(updated_at="2026-12-16T01:00:01.123+00:00"),
        lambda p: p.update(solvent="water"),
        lambda p: p["results"].append(deepcopy(p["results"][0])),
    ]:
        modified = deepcopy(data)
        change(modified)
        doc.write_bytes(encode(modified))
        reject(c, path + "download", body)
    doc.write_bytes(original)
    store = Store(tmp_path)
    for p, endings in [
        (parent, ("mapping.json", "frames.xyz", "-trajectory.csv")),
        (
            child,
            (
                "s1-xtb-job.json",
                "s1-xtb-result.json",
                "s1-xtb-raw.json",
                "s1-xtb.out",
                "s1-xtb-atoms.csv",
                "origin.json",
                "selected.xyz",
            ),
        ),
    ]:
        for item in store.load(p["id"])["files"]:
            if item["path"].endswith(endings):
                file = store.file(p, item)
                before = file.read_bytes()
                file.write_bytes(before + b" ")
                reject(c, path + "download", body)
                file.write_bytes(before)
    assert c.post(path + "download", json=body).status_code == 200


@pytest.mark.parametrize("legacy", [True, False])
def test_cross_platform_replay_bounds_only_derived_xtb_rms(
    service, simulated, tmp_path, monkeypatch, legacy
):
    """Replay on a host with different final rounding, keeping the actual archive unchanged."""
    c, _ = service
    p = geometry_only(c, q=None)
    source = p["results"][0]
    # The squared norms for this synthetic, zero-sum gradient can differ under
    # native pow(x, 2) vs x*x. Their RMS differs by one binary64 step on arm64 macOS.
    a, b = 0.006430437925478167, 0.0073857157711651545
    simulated["gradient"] = [[a, 0.0, 0.0], [0.0, b, 0.0], [-a, -b, 0.0]]
    if legacy:
        monkeypatch.setattr(workflow, "__version__", "0.44.0")
    child = _run_job(c, _prepare(c, p, 2, source))
    if legacy:
        doc = tmp_path / child["id"] / "project.json"
        old = json.loads(doc.read_bytes())
        old["events"][-1].pop("point_binding")
        doc.write_bytes(encode(old))
    path, q, _ = _search(c, p, source)
    original, body, _ = _download(c, path, q)
    before = snapshot(tmp_path)
    # Simulate libm rounding on the receiving machine only. The full check
    # still goes through the original job, raw data, log, JSON and result hashes.
    native = _xtb.result
    key = "rms_gradient_eh_bohr"
    point = child["results"][0]
    rms = point[key]
    assert rms > 0 and rms == point["values"][2]["value"]

    def change(replace):
        def replay(*args, **kwargs):
            data = native(*args, **kwargs)
            replace(data)
            return data

        monkeypatch.setattr(_xtb, "result", replay)

    def both(value):
        def alter(data):
            data[key] = data["values"][2]["value"] = value

        return alter

    for direction in (math.inf, -math.inf):
        adjacent = math.nextafter(rms, direction)
        change(both(adjacent))
        assert _download(c, path, q)[0] == original
        assert c.post(path + "download", json=body).status_code == 200
        change(both(math.nextafter(adjacent, direction)))
        reject(c, path + "preview", q)
        reject(c, path + "download", body)

    def alter_gradient(data):
        data["gradient_eh_bohr"][0][0] = math.nextafter(a, math.inf)

    for edit in (
        lambda data: data.update(rms_gradient_eh_bohr=math.nextafter(rms, math.inf)),
        lambda data: data["values"][2].update(value=math.nextafter(rms, math.inf)),
        lambda data: data.update(energy_eh=math.nextafter(point["energy_eh"], math.inf)),
        lambda data: data.update(
            max_force_eh_bohr=math.nextafter(point["max_force_eh_bohr"], math.inf)
        ),
        alter_gradient,
    ):
        change(edit)
        reject(c, path + "preview", q)
    assert before == snapshot(tmp_path)


def test_legacy_does_not_rely_on_latest_event_or_just_file_hashes(
    service, tmp_path, simulated, monkeypatch
):
    c, _ = service
    parent = selected(c)[1]
    monkeypatch.setattr(workflow, "__version__", "0.44.0")
    child = _run_job(c, _prepare(c, parent, 1))
    doc = tmp_path / child["id"] / "project.json"
    data = json.loads(doc.read_bytes())
    data["events"][-1].pop("point_binding")
    doc.write_bytes(encode(data))
    path, q, _items = _search(c, parent)
    assert submit(c, path + "preview", **q)["rows"][0]["xtb"]["project_version"] == "0.44.0"
    log = next(x for x in data["files"] if x["path"].endswith(".out"))
    out = next(x for x in data["files"] if x["path"].endswith("-result.json"))
    file = Store(tmp_path).file(data, log)
    copy = Store(tmp_path).file(data, out)
    orig = file.read_bytes()
    for text in (
        orig.replace(b"charge=0", b"charge=2"),
        orig.replace(b"gas", b"water"),
        orig.replace(b"0.8.0", b"0.7.0"),
        orig.replace(b"-10\n", b"-11\n"),
        orig.rstrip(),
        orig + b"SCC not converged\n",
        orig.replace(b"2 -10.0 0 0", b"2 -10.0 0 1"),
    ):
        assert orig != text
        file.write_bytes(text)
        data["results"][0]["output_sha256"] = log["sha256"] = sha256(text).hexdigest()
        log["size"] = len(text)
        r = json.loads(copy.read_bytes())
        r.update(output_sha256=log["sha256"])
        copy.write_bytes(encode(r) + b"\n")
        out["sha256"] = sha256(copy.read_bytes()).hexdigest()
        doc.write_bytes(encode(data))
        reject(c, path + "preview", _search(c, parent)[1])


def _browser(c, state):
    def request(path, payload=None, expected=200, *, filename=None):
        r = c.get(path) if payload is None else c.post(path, json=payload)
        assert r.status_code == expected, r.text[:180]
        if filename:
            assert filename in r.headers["Content-Disposition"]
            return r.content
        return r.json()

    return SimpleNamespace(request=request, state=state)


@requires_xtb
def test_release_gate_after_xtb_removed(service, tmp_path, monkeypatch):
    c, state = service
    client = _browser(c, state)
    parent = trajectory.exercise(client)
    saved = trajectory.original_points(client, parent, lambda client, p, e: _run_job(c, p, e))
    assert len(saved[1]) == 2
    monkeypatch.delenv("MOLWEAVE_XTB_PYTHON")
    with TestClient(
        create_app(tmp_path), base_url="http://127.0.0.1:8765", client=("127.0.0.1", 4011)
    ) as restarted:
        state = restarted.get("/api/bootstrap").json()
        restarted.headers["X-MolWeave-Token"] = state["token"]
        trajectory.check_points(_browser(restarted, state), parent, saved)


@pytest.mark.skipif(os.getenv("MOLWEAVE_TEST_PYSCF") != "1", reason="需授权本机 PySCF")
@pytest.mark.parametrize("mode", ["water", "lithium", "dimer"])
def test_actual_rks_neutral_li_and_full_water_energy(service, tmp_path, monkeypatch, mode):
    c, state = service
    li_ion = mode == "lithium"
    if mode == "dimer":
        parent = trajectory.exercise(_browser(c, state))
    elif li_ion:
        sm = deepcopy(li.SMALL)
        sm["direction"] = "GFN2-xTB"
        p = submit(c, "/api/projects", **sm)
        submit(c, url(p) + "/select", **PLAN)
        frame = sm["systems"][0]["text"]
        parent = submit(
            c, url(p) + "/trajectory", system_id="s1", text=frame + frame.replace("1.95", "1.99")
        )
    else:
        parent = geometry_only(c, q=None)
    src = parent["results"][0]
    plan = li.REQUEST["plan_id"] if li_ion else PBE
    child = _prepare(c, parent, 2, src, plan=plan, q=int(li_ion))
    if li_ion:
        _, args = li.preview(c, url(child))
        result = li.finish(c, url(child), args, "success")
    else:
        result = _run_job(c, child, "pyscf")["results"][0]
    monkeypatch.delenv("MOLWEAVE_PYSCF_PYTHON")
    path, q, _items = _search(c, parent, src)
    v, body, _ = _download(c, path, q)
    assert v["methods"][0]["settings"]["grid_level"] == 3
    assert v["rows"][0]["pbe0"]["energy_eh"] == result["steps"][0]["energy_eh"] < 0
    if li_ion:
        metric = {"center": 4, "element": "O", "cutoffs": [1.95, 1.99]}
        expected = [0, 1, 1.99]
    else:
        metric = {"atoms": [1, 4 if mode == "dimer" else 2]}
        expected = [2.98 if mode == "dimer" else 0.96001]
    g = submit(c, path + "geometry", **body, metric=metric)
    assert len(g["rows"]) == 1 and g["rows"][0]["values"] == expected
    assert v["rows"][0]["pbe0"]["relative_kj_mol"] is None
    if mode == "dimer":
        assert result["interaction_cp_kj_mol"] != v["rows"][0]["pbe0"]["energy_eh"]
    store = Store(tmp_path)
    doc = store.load(child["id"])
    if mode == "water":
        row = doc["results"][0]
        files = frame_energies._output_files(store, doc, row)
        params = next(t for t in doc["plans"] if t["id"] == plan)
        point = {k: v for k, v in row.items() if k not in lithium._METADATA}
        for old, new in [
            (b"SCF conv_tol = 1e-10", b"SCF conv_tol = 1e-06"),
            (b"XC functionals = PBE0", b"XC functionals = BLYP"),
            (b"converged SCF energy", b"not converged SCF energy"),
        ]:
            log = files["s1-pyscf.out"].replace(old, new)
            assert log != files["s1-pyscf.out"]
            # Replacing the corresponding hash does not override physical checks.
            with pytest.raises(ValueError):
                _frame_point.verify(
                    doc,
                    params,
                    {**files, "s1-pyscf.out": log},
                    dict(point, output_sha256=sha256(log).hexdigest()),
                )
        cube = "s1-pyscf-density.cube"
        lines = files[cube].splitlines()
        lines[6], lines[7] = lines[7], lines[6]
        for damaged in (b"\n".join(lines), files[cube][:-1024]):
            with pytest.raises(ValueError):
                _frame_point.verify(doc, params, {**files, cube: damaged}, point)
    for change in ("grid_level", "basis", "energy_eh", "threads"):
        changed = deepcopy(doc)
        changed["results"][0][change] = 4
        (tmp_path / child["id"] / "project.json").write_bytes(encode(changed))
        reject(c, path + "download", body)


def test_immutable_group_used_before_parent_first_selection(service, simulated):
    c, _ = service
    _, _, args = checked(c)
    root = submit(c, PROJECT, **args)
    _run_job(c, _prepare(c, root, 1))
    path, old, _ = _search(c, root)
    old_view = submit(c, path + "preview", **old)
    chosen = submit(c, url(root) + "/select", **PLAN)
    _run_job(c, _prepare(c, chosen, 2))
    reject(c, path + "download", dict(old, preview_id=old_view["preview_id"]))
    path, q, candidates = _search(c, chosen)
    assert [x["frame"] for x in candidates] == [1, 2]
    v, _, _ = _download(c, path, q)
    assert [x["xtb"]["source_plan_id"] for x in v["rows"]] == [None, "xtb-gfn2"]
    assert v["source"]["group_sha256"] == root["sdf_group"]["group_sha256"]


@requires_xtb
@pytest.mark.skipif(os.getenv("MOLWEAVE_TEST_PYSCF") != "1", reason="需授权本机 PySCF")
def test_real_same_xyz_two_methods_independent_subsets(service, monkeypatch):
    c, _ = service
    parent = geometry_only(c, q=None)
    source = parent["results"][0]
    energies = {}
    for method, engine, frames in ((PLAN["plan_id"], "xtb", [3, 1, 2]), (PBE, "pyscf", [3, 2])):
        samples = {}
        for i in frames:
            p = _prepare(c, parent, i, source, plan=method)
            samples[i] = _run_job(c, p, engine)["results"][0]["energy_eh"]
        energies["xtb" if engine == "xtb" else "pbe0"] = samples
    for key in ("MOLWEAVE_XTB_PYTHON", "MOLWEAVE_PYSCF_PYTHON"):
        monkeypatch.delenv(key)
    path, q, choices = _search(c, parent, source)
    assert len(choices) == 5
    for subset in ([1, 2, 3], [2, 3]):
        picks = [x for x, y in zip(q["selections"], choices, strict=True) if y["frame"] in subset]
        v, body, table = _download(c, path, dict(q, selections=picks[::-1]))
        assert [r["frame"] for r in v["rows"]] == subset
        request = dict(body, metric={"atoms": [1, 2]})
        g = submit(c, path + "geometry", **request)
        distances = {1: 0.96, 2: 0.96001, 3: 0.96002}
        assert [r["frame"] for r in g["rows"]] == subset
        assert [r["values"] for r in g["rows"]] == [[distances[i]] for i in subset]
        data = dict(request, geometry_id=g["geometry_id"])
        response = c.post(path + "geometry/download", json=data)
        assert response.status_code == 200
        with ZipFile(io.BytesIO(response.content)) as z:
            assert json.loads(z.read("energies.json")) == v
            assert json.loads(z.read("geometry.json"))["rows"] == g["rows"]
        for m in v["methods"]:
            key = m["id"]
            selected = {i: value for i, value in energies[key].items() if i in subset}
            low = min(selected.values())
            assert m["count"] == len(selected)
            assert m["zero_frames"] == sorted(i for i, val in selected.items() if val == low)
            for i, row in zip(subset, table, strict=True):
                if i not in selected:
                    assert not row[key + "_energy_eh"] and not row[key + "_relative_kj_mol"]
                else:
                    assert float(row[key + "_energy_eh"]) == selected[i]
                    assert float(row[key + "_relative_kj_mol"]) == (selected[i] - low) * 2625.49964
