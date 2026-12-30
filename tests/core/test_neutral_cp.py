"""Two explicit neutral references. Offline protocol tests use invented SCF traces only."""

import csv
import io
import json
import math
import sys
import threading
from copy import deepcopy
from hashlib import sha256
from xml.etree import ElementTree

import pytest
from fastapi.testclient import TestClient

from molweave import chemistry, consent, workflow
from molweave import neutral_cp as api
from molweave.chemistry import neutral_cp as scheme
from molweave.compute import _neutral as calc
from molweave.compute import _neutral_worker as worker
from molweave.compute._common import EH_KJ
from molweave.models import NewProject
from molweave.server import create_app
from molweave.storage import Store, encode
from tests.compute.li_basis_packet import _originals
from tests.core import test_research_doc as research
from tests.core.test_assembly import ALCOHOL, ETHANOL, ROOT, A, B, model, spec, transfer
from tests.core.test_frontier import ENV, wait
from tests.core.test_report_check import SNAPSHOT, inspect, original, pack, unpack
from tests.core.test_workbench import submit

PLAN = {"plan_id": scheme.PLAN}
PREFIX = "/pyscf/neutral-cp/"
METHANE = "5\nMethane\nC 0 0 0\nH .62 .62 .62\nH .62 -.62 -.62\nH -.62 .62 -.62\nH -.62 -.62 .62"
METHANOL = "6\nMethanol\nO 0 0 0\nC 1.42 0 0\nH -.32 .9 0\nH 1.8 1 0\nH 1.8 -.5 .89\nH 1.8 -.5 -.89"
ENERGIES = (-231.01, -76.0, -76.001, -155.0, -155.002)


def synthetic(data, rid, task=None, deadline=None, *, change=None):
    """One cycle and artificial energies, not a chemistry reference or calculation."""
    points = list(worker.points(data, rid))
    rows, logs = [], []
    for point, energy in zip(points, ENERGIES, strict=True):
        text = f"{energy:.15g}"
        log = (
            "method = RKS\nSCF conv_tol = 1e-10\nSCF max_cycles = 80\ndirect_scf = True\n"
            "XC library pyscf.dft.libxc version 7.1.2\nXC functionals = PBE0\n"
            f"init E= {text}\ncycle= 1 E= {text}  delta_E= 0  |g|= 0  |ddm|= 0\n"
            f"Extra cycle  E= {text}  delta_E= 0  |g|= 0  |ddm|= 0\nconverged SCF energy = {text}\n"
        ).encode()
        logs.append(log)
        rows.append(
            dict(
                deepcopy(point),
                versions={"pyscf": "2.15.0", "numpy": "2.4.6", "scipy": "1.17.1", "libxc": "7.1.2"},
                scf_history_eh=[energy],
                converged=True,
                cycles=1,
                energy_eh=energy,
                trace_ds=float(point["electrons"]),
                grid_points=300,
                scf_log_sha256=worker.digest(log),
            )
        )
    if change:
        change(rows)
    return _originals(data, rid, points, rows, logs)


def prepared(**kwargs):
    return workflow.prepare(
        NewProject(name="水与醇", **scheme.draft(model(**({"b": ETHANOL} | kwargs))))
    )


def start(c):
    v, t = transfer(c, spec(b=ETHANOL))
    assert v["neutral_cp"]["available"]
    applied = submit(c, ROOT + "neutral", **t)
    assert c.post(ROOT + "apply", json=t).status_code == 409
    p = submit(
        c,
        "/api/projects",
        name="教学 · 中性模型",
        direction=applied["direction"],
        systems=applied["systems"],
    )
    assert p["selected_plan_id"] is None and p["results"] == []
    base = "/api/projects/" + p["id"]
    return base, submit(c, base + "/select", **PLAN)


def ticket(c, base):
    v = submit(c, base + PREFIX + "preview", **PLAN)
    return v, dict(PLAN, preview_id=v["preview_id"], consent=True, confirm_a=True, confirm_b=True)


@pytest.fixture
def offline(service, monkeypatch):
    monkeypatch.setenv(ENV, sys.executable)
    monkeypatch.setattr(calc, "execute", synthetic)
    c, _ = service
    return (c, *start(c))


def run(c, base, status="success"):
    v, q = ticket(c, base)
    assert v["ready"]
    job = wait(c, submit(c, base + PREFIX + "run", **q), status)
    assert c.post(base + PREFIX + "run", json=q).status_code == 409
    p = c.get(base)
    assert p.status_code == 200, p.text[:150]
    row = p.json()["results"][-1]
    assert row["run_id"] == job["neutral_cp_run_id"] and row["status"] == status
    return row


def test_transfer_retains_references_and_explicit_goal(service, monkeypatch):
    monkeypatch.delenv(ENV, raising=False)
    c, _ = service
    base, p = start(c)
    (plan,) = p["plans"]
    assert plan["id"] == scheme.PLAN and plan["engines"] == ["pyscf"]
    ab, a, b = p["systems"]
    assert ab["fragments"] == [[1, 2, 3], list(range(4, 13))]
    assert ab["text"].splitlines()[2:] == a["text"].splitlines()[2:] + b["text"].splitlines()[2:]
    assert b["text"].splitlines()[2].split()[1] == "2.900000000000"
    v, q = ticket(c, base)
    assert v["expires_in"] == consent.Previews.TTL
    assert not v["ready"] and v["atom_count"] == 12 and v["electrons"] == 36
    assert v["cp_fragments"] == plan["cp_fragments"] and v["name"] == ab["name"]
    assert v["timeout"] == 600 and v["threads"] == 1 and v["scf_count"] == 5
    assert v["geometry_sha256"] == worker.digest(p["structures"][0]["xyz"].encode())
    assert v["source_sha256"] == worker.digest(ab["text"].encode())
    assert v["reference_sha256"] == [worker.digest(x["text"].encode()) for x in (a, b)]
    (item,) = [f for f in p["files"] if f["path"] == api.INPUT]
    raw = c.get(item["url"]).content
    assert sha256(raw).hexdigest() == v["input_sha256"] == item["sha256"]
    data = json.loads(raw)
    assert data["geometry_sha256"] == v["calculation_xyz_sha256"]
    assert data["grid_level"] == 3 and data["medium"] == "gas"
    assert data["atoms"][3] == ["O", [2.9, 0.0, 0.0]]
    points = list(worker.points(data, "b" * 12))
    assert [r["electrons"] for r in points] == [36, 10, 10, 26, 26]
    assert [r["basis_functions"] for r in points] == [96, 24, 96, 72, 96]
    assert [r["ghost"] for r in points] == [[], [], ab["fragments"][1], [], ab["fragments"][0]]
    assert c.post(base + PREFIX + "run", json=q).status_code == 409
    assert c.get(base).json() == p
    assert inspect(c, original(c, base))["counts"]["local_success"] == 0
    preview, body = transfer(c, spec(b=B))
    assert preview["water_pair"] and not preview["neutral_cp"]["available"]
    assert c.post(ROOT + "neutral", json=body).status_code == 422
    v, t = transfer(c, spec(b=ETHANOL))
    t["input"]["twist"] = 80
    assert c.post(ROOT + "neutral", json=t).status_code == 409


def test_opt_in_scope_state_and_mapping():
    for a, b in ((A, ETHANOL), (ETHANOL, A), (A, METHANE), (METHANOL, ETHANOL)):
        p = prepared(a=a, b=b, distance=6, twist=36)
        assert chemistry.project_plans(p)[0]["id"] == api.PLAN
    assert model(a=ALCOHOL, b=ETHANOL, distance=10)["neutral_cp"]["available"]
    assert not model(a=ALCOHOL, b=ALCOHOL, distance=10)["neutral_cp"]["available"]
    p = prepared()
    for version in ("0.87.0", "0.88.0"):
        assert all(r["id"] != api.PLAN for r in chemistry.project_plans(dict(p, version=version)))
    assert all(
        r["id"] != api.PLAN for r in chemistry.project_plans(dict(p, direction="片段间相互作用"))
    )
    for bad in ({"solvent": "water"}, {"name": "离子模型"}, {"systems": p["systems"][:2]}):
        with pytest.raises(ValueError):
            scheme.plan(p | bad)
    for i in range(3):
        for change in (
            {"charge": None},
            {"multiplicity": None},
            {"charge": 1},
            {"multiplicity": 3},
            {"charge": False},
            {"role": "primary"},
            {"format": "description"},
        ):
            wrong = deepcopy(p)
            wrong["systems"][i].update(change)
            with pytest.raises(ValueError):
                scheme.plan(wrong)
    src = scheme.draft(model(b=ETHANOL))
    for modify in (
        lambda s: s[0]["fragments"][0].pop(),
        lambda s: s[0]["fragments"][1].reverse(),
        lambda s: s[2].update(text=ETHANOL),
        lambda s: s[1].update(text=B),
        lambda s: s.reverse(),
        lambda s: s[1].update(text=A.replace("0.9572", "0.9572000000000000001")),
        lambda s: s[2].update(text=s[2]["text"].replace("charge=0", "charge=1")),
        lambda s: s[0].update(text=s[0]["text"].replace("Angstrom", "Bohr")),
        lambda s: s[2].update(fragments=[[1], [*range(2, 10)]]),
        lambda s: s[0]["fragments"][0].append(s[0]["fragments"][1].pop(0)),
    ):
        data = deepcopy(src)
        modify(data["systems"])
        with pytest.raises(ValueError):
            chemistry.project_plans(workflow.prepare(NewProject(name="模型", **data)))
    # The assembly itself tolerates additional chemistries. These must not enable CP.
    for b in (
        "2\nN2\nN 0 0 0\nN 1.10 0 0",
        ETHANOL.replace("9\n", "7\n").rsplit("\n", 3)[0],
        "3\nCO2\nO 0 0 0\nC 1.16 0 0\nO 2.32 0 0",
    ):
        assert not model(b=b, distance=5)["neutral_cp"]["available"]


def test_grants_expiry_other_projects_and_replay(offline, monkeypatch):
    c, base, p = offline
    url = base + PREFIX
    for flag in ("confirm_a", "confirm_b", "consent"):
        _, q = ticket(c, base)
        assert c.post(url + "run", json=q | {flag: False}).status_code == 403
        assert c.post(url + "run", json=q).status_code == 409
    for invalid in (
        {"consent": 1},
        {"confirm_a": 1},
        {"confirm_b": None},
        {"basis": "other"},
        {"threads": 2},
    ):
        _, q = ticket(c, base)
        assert c.post(url + "run", json=q | invalid).status_code == 422
    for r in (
        c.post(url + "preview?key=x", json=PLAN),
        c.post(url + "preview", json=PLAN, headers={"x-api-key": "test-only"}),
        c.post(
            url + "preview",
            content=b'{"plan_id":"x","plan_id":"y"}',
            headers={"content-type": "application/json"},
        ),
    ):
        assert r.status_code == 422 and "test-only" not in r.text
    assert c.post(url + "preview", json=PLAN | {"extra": "x" * 4100}).status_code == 413
    _, q = ticket(c, base)
    submit(c, url + "discard", preview_id=q["preview_id"])
    assert c.post(url + "run", json=q).status_code == 409
    _, q = ticket(c, base)
    other, _ = start(c)
    assert c.post(other + PREFIX + "run", json=q).status_code == 409
    assert c.post(url + "run", json=q).status_code == 409
    monkeypatch.setattr(consent.Previews, "TTL", 0)
    _, q = ticket(c, base)
    assert c.post(url + "run", json=q).status_code == 409
    for path, body in (
        ("/run", dict(PLAN, consent=True, engine="pyscf")),
        ("/pyscf/li-cp/preview", PLAN),
        ("/pyscf/li/preview", PLAN),
        ("/pyscf/neutral-cp/preview", {"plan_id": "pbe0-svp"}),
    ):
        assert c.post(base + path, json=body).status_code == 409
    assert c.get(base).json() == p


def test_all_steps_report_and_restart_without_engine(offline, tmp_path, monkeypatch):
    c, base, _p = offline
    row = run(c, base)
    assert row["interaction_eh"] == math.fsum([ENERGIES[0], -ENERGIES[1], -ENERGIES[3]])
    assert row["interaction_cp_eh"] == math.fsum([ENERGIES[0], -ENERGIES[2], -ENERGIES[4]])
    assert row["bsse_eh"] == row["interaction_cp_eh"] - row["interaction_eh"]
    assert row["bsse_kj_mol"] == row["bsse_eh"] * EH_KJ
    assert not any(k in row for k in ("density_difference", "orbital", "homo_eh"))
    _, q = ticket(c, base)
    monkeypatch.delenv(ENV)
    with TestClient(
        create_app(tmp_path), base_url="http://127.0.0.1:8765", client=("127.0.0.1", 4070)
    ) as fresh:
        fresh.headers["X-MolWeave-Token"] = fresh.get("/api/bootstrap").json()["token"]
        assert fresh.get(base).json()["results"] == [row]
        assert fresh.post(base + PREFIX + "run", json=q).status_code == 409
        doc = research.preview(fresh, base, **PLAN)
        assert doc["counts"]["results"] == 1
        research.download(fresh, base, doc, **PLAN)
        raw = original(fresh, base)
        checked = inspect(fresh, raw)
        assert checked["counts"]["local_success"] == 1 and any(
            "5 次" in k for k in checked["highlights"]
        )
        files = unpack(raw)
        root = f"results/{row['run_id']}/output/"
        assert q["preview_id"].encode() not in b"".join(files.values())
        assert root.encode() + b"neutral-cp.svg" in files["report.html"]
        assert files[root + api.JOB] == files[api.INPUT]
        assert json.loads(files[root + api.RESULT]) == row
        assert row["output_sha256"] == worker.digest(files[root + api.LOG])
        table = list(csv.reader(io.StringIO(files[root + "neutral-cp.csv"].decode("utf-8-sig"))))
        assert [float(r[2]) for r in table[1:6]] == list(ENERGIES)
        assert [float(r[3]) for r in table[6:]] == [row[k + "_kj_mol"] for k, _ in calc.QUANTITIES]
        assert ElementTree.fromstring(files[root + "neutral-cp.svg"]).tag.endswith("svg")
        assert not any(name.endswith(".cube") for name in files)
        # Rehash both outer inventories. Wrong derived data still cannot pass.
        path = root + "neutral-cp.csv"
        files[path] = files[path].replace(b"-231.01", b"-232.01")
        snap = json.loads(files[SNAPSHOT])
        next(i for i in snap["files"] if i["path"] == path)["sha256"] = worker.digest(files[path])
        files[SNAPSHOT] = encode(snap)
        inspect(fresh, pack(files), 422)


def test_every_center_basis_log_and_receipt_are_bound():
    p = prepared()
    p.update(selected_plan_id=api.PLAN, plans=chemistry.project_plans(p))
    data = calc.prepare(p)
    rid = "a" * 12
    assert calc.replay(data, rid, synthetic(data, rid))["status"] == "success"
    for mutate in (
        lambda r: r.pop(),
        lambda r: r.reverse(),
        lambda r: r[2].update(ghost=r[4]["ghost"]),
        lambda r: r[2].update(active=r[4]["active"]),
        lambda r: r[4].update(electrons=1),
        lambda r: r[0].update(basis_functions=1),
        lambda r: r[1].update(charge=False),
        lambda r: r[0].update(energy_eh=-232.0),
        lambda r: r[0].update(converged=False),
        lambda r: r[3].update(trace_ds=10.0),
        lambda r: r[3].update(grid_points=0),
        lambda r: r[3]["versions"].update(pyscf="2.14.0"),
        lambda r: r[0].update(shell_sha256=[]),
    ):
        with pytest.raises(ValueError):
            calc.replay(data, rid, synthetic(data, rid, change=mutate))
    for key in calc.LIMITS:
        files = synthetic(data, rid)
        files[key] += b"x"
        with pytest.raises(ValueError):
            calc.replay(data, rid, files)
    for change in (
        lambda q: q["plans"][0].update(ready=False),
        lambda q: q["plans"][0]["cp_fragments"][0].update(charge=False),
        lambda q: q["structures"][0]["atoms"][1].update(x=0.96),
        lambda q: q["structures"][1].update(cell=[[3, 0, 0]]),
        lambda q: q["systems"][2].update(periodic=True),
        lambda q: q.update(version="0.88.0"),
    ):
        other = deepcopy(p)
        change(other)
        with pytest.raises(ValueError):
            calc.prepare(other)


def test_retained_history_cancel_timeout_corruption_then_retry(offline, monkeypatch):
    c, base, p = offline
    first = run(c, base)
    entered = threading.Event()

    def block(data, rid, task, deadline):
        task.progress(2)
        entered.set()
        assert task._stop.wait(5)
        return synthetic(data, rid)

    monkeypatch.setattr(calc, "execute", block)
    url = base + PREFIX
    _, q = ticket(c, base)
    job = submit(c, url + "run", **q)
    assert entered.wait(4)
    assert "2/5" in c.get("/api/jobs/" + job["id"]).json()["message"]
    assert c.post(url + "run", json=q).status_code == 409
    assert c.post(url + "preview", json=PLAN).status_code == 409
    assert c.post(base + "/export", json={}).status_code == 409
    assert (
        c.post(url + "cancel", json={"plan_id": "li-cp-pbe0-svp", "job_id": job["id"]}).status_code
        == 409
    )
    assert submit(c, url + "cancel", **PLAN, job_id=job["id"])["cancelled"]
    wait(c, job, "failed")
    assert c.post(url + "cancel", json=dict(PLAN, job_id=job["id"])).status_code == 409
    for message, code in (
        ("执行超时", "timeout"),
        ("SCF 未收敛", "scf"),
        ("出错", "engine"),
        (None, "invalid"),
    ):

        def fail(*args, message=message):
            if message:
                raise RuntimeError(message)
            return {}

        monkeypatch.setattr(calc, "execute", fail)
        r = run(c, base, "failed")
        assert r["error"] == code and not r["values"] and "interaction_eh" not in r
    monkeypatch.setattr(calc, "execute", synthetic)
    last = run(c, base)
    p = c.get(base).json()
    assert p["results"][0] == first and p["results"][-1] == last and first["run_id"] != last["run_id"]
    assert p["results"][1]["error"] == "cancelled" and "energy_eh" not in p["results"][1]
    assert inspect(c, original(c, base))["counts"]["local_success"] == 2


def test_store_and_forged_result_refused(offline, tmp_path):
    c, base, p = offline
    row = run(c, base)
    store = Store(tmp_path)
    saved = store.load(p["id"])
    for path in (
        "structures/s3/s3-original.xyz",
        "structures/s1/s1.xyz",
        api.INPUT,
        *[
            f"results/{row['run_id']}/output/" + k
            for k in (api.LOG, "neutral-cp.csv", "done.json", "neutral-cp.svg")
        ],
    ):
        item = next(i for i in saved["files"] if i["path"] == path)
        f = store.file(saved, item)
        raw = f.read_bytes()
        f.write_bytes(raw + b"\n")
        assert c.get(base).status_code == 409
        assert c.get(item["url"]).status_code == 409
        assert c.post(base + PREFIX + "preview", json=PLAN).status_code == 409
        assert c.post(base + "/export", json={}).status_code == 409
        f.write_bytes(raw)
    changed = deepcopy(saved)
    changed["events"].reverse()
    store.save(changed)
    assert c.get(base).status_code == 409
    changed = deepcopy(saved)
    changed["selected_plan_id"] = changed["results"][0]["plan_id"] = "pbe0-svp"
    store.save(changed)
    assert c.get(base).status_code == 409
    changed = deepcopy(saved)
    changed["results"][0]["bsse_eh"] = 0
    store.save(changed)
    assert c.get(base).status_code == 409
    assert c.post(base + "/export", json={}).status_code == 409
    store.save(saved)
    assert c.get(base).json()["results"] == [row]


def test_changed_during_execution_never_overwrites(offline, tmp_path, monkeypatch):
    c, base, p = offline
    store = Store(tmp_path)

    def modified(data, rid, task, deadline):
        other = store.load(p["id"])
        other["name"] = "另一个窗口"
        store.save(other)
        return synthetic(data, rid)

    monkeypatch.setattr(calc, "execute", modified)
    _, q = ticket(c, base)
    wait(c, submit(c, base + PREFIX + "run", **q), "failed")
    current = c.get(base).json()
    assert current["name"] == "另一个窗口" and not current["results"]
    assert not any(item["scope"] == "result" for item in current["files"])


def test_damaged_reference_blocks_input_before_selection(service, tmp_path):
    c, _ = service
    p = submit(c, "/api/projects", name="水与醇", **scheme.draft(model(b=ETHANOL)))
    store = Store(tmp_path)
    before = store.load(p["id"])
    item = next(f for f in before["files"] if f["path"] == "structures/s2/s2-original.xyz")
    first = deepcopy(before)
    first["plans"][0]["ready"] = False
    store.save(first)
    assert c.post("/api/projects/" + p["id"] + "/select", json=PLAN).status_code == 409
    store.save(before)
    store.file(before, item).write_bytes(b"not the same structure")
    assert c.post("/api/projects/" + p["id"] + "/select", json=PLAN).status_code == 409
    assert store.load(p["id"]) == before


def test_isolated_dispatch_and_changed_worker_input(service, monkeypatch):
    """Exercise the real dispatch and file checks, substituting only the subprocess."""
    c, _ = service
    monkeypatch.setenv(ENV, sys.executable)
    base, _ = start(c)
    tamper = False

    def execute(engine, python, directory, deadline, *, cancelled):
        assert engine == "pyscf-neutral-cp" and str(python) == sys.executable and not cancelled()
        job = (directory / "job.json").read_bytes()
        rid = (directory / "run.txt").read_text()
        results = synthetic(json.loads(job), rid)
        for name in ("job.json", "run.txt", "geometry.xyz"):
            assert (directory / name).read_bytes() == results[name]
        (directory / "done.json").write_bytes(results["done.json"])
        if tamper:
            (directory / "geometry.xyz").write_bytes(results["geometry.xyz"] + b"\n")
        return results["output.log"], b"", ""

    monkeypatch.setattr(api._process, "execute", execute)
    assert run(c, base)["energy_eh"] == ENERGIES[0]
    tamper = True
    failed = run(c, base, status="failed")
    assert failed["steps"] == [] and "energy_eh" not in failed
