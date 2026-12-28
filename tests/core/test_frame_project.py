"""One explicitly selected original frame, including pre-measurement and geometry-only imports."""

from __future__ import annotations

import io
import json
from copy import deepcopy
from hashlib import sha256
from types import SimpleNamespace
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient

from molweave import workflow
from molweave.consent import Previews
from molweave.server import create_app
from molweave.storage import Store
from tests.core.test_batches import BatchDesk, requires_xtb
from tests.core.test_sdf_group import PLAN, PROJECT, analyze, checked, selected
from tests.core.test_trajectory import water
from tests.core.test_workbench import archive, reset_plan, submit
from tests.release import trajectory

PREVIEW = "/frame/preview"
CREATE = "/frame/project"


def url(p):
    return "/api/projects/" + p["id"]


def query(p, frame=2, row=None):
    body = {"frame": frame, "updated_at": p["updated_at"], "plan_id": p["selected_plan_id"]}
    if row is None:
        return dict(body, source="sdf", system_id="s1", group_sha256=p["sdf_group"]["group_sha256"])
    return dict(body, source="trajectory", system_id=row["system_id"], source_run_id=row["run_id"])


def preview(c, p, frame=2, row=None):
    body = query(p, frame, row)
    v = submit(c, url(p) + PREVIEW, **body)
    assert v["expires_in"] == Previews.TTL
    assert v["origin"]["xyz_sha256"] == sha256(v["xyz"].encode("ascii")).hexdigest()
    return v, dict(
        body,
        name="独立构型",
        direction=p["direction"],
        charge=0,
        multiplicity=1,
        confirmed=True,
        preview_id=v["preview_id"],
        xyz_sha256=v["origin"]["xyz_sha256"],
    )


def create(c, parent, payload):
    child = submit(c, url(parent) + CREATE, **payload)
    assert child["id"] != parent["id"] and not child["selected_plan_id"]
    assert child["version"] == c.get("/api/bootstrap").json()["version"]
    assert not child["results"] and not child["literature"] and not child["solvent"]
    assert not child["selected_literature_ids"] and not child["selected_bibliography_ids"]
    assert [event["action"] for event in child["events"]] == ["create"]
    assert not any(f["scope"] != "structure" for f in child["files"])
    assert c.get(url(parent)).json() == parent and c.get(url(child)).json() == child
    return child


def reject(c, route, body, code=409):
    r = c.post(route, json=body)
    assert r.status_code == code, (r.status_code, r.text[:130])
    assert "private-marker" not in r.text


def snapshot(root):
    return {
        str(f.relative_to(root)): sha256(f.read_bytes()).digest()
        for f in root.rglob("*")
        if f.is_file()
    }


def test_select_sdf_before_plan_survives_restart_parent_removal_and_plan_changes(service, tmp_path):
    c, _ = service
    _, g, args = checked(c)
    p = submit(c, PROJECT, **args)
    parent = tmp_path / p["id"]
    before = snapshot(parent)
    v, payload = preview(c, p)
    sdf = v["origin"]["sdf"]
    assert (sdf["group_frame"], sdf["position"]) == (2, 1)
    assert sdf["graph"] == g["receipt"]["graph"]
    assert sdf["record_sha256"] == g["receipt"]["frames"][1]["record_sha256"]
    assert v["xyz"] == g["frames"][1]["xyz"] and v["xyz"] != g["frames"][0]["xyz"]
    child = create(c, p, dict(payload, name="第二帧改名"))
    assert child["name"] == "第二帧改名" and "sdf_group" not in child
    assert child["systems"][0]["text"] == v["xyz"]
    assert before == snapshot(parent)
    parent.rename(tmp_path / ".archived")
    with TestClient(
        create_app(tmp_path), base_url="http://127.0.0.1:8765", client=("127.0.0.1", 4070)
    ) as fresh:
        fresh.headers["X-MolWeave-Token"] = fresh.get("/api/bootstrap").json()["token"]
        uri = url(child)
        assert fresh.get(uri).json() == child
        for plan in ("xtb-gfn2", "screen-wb97xd"):
            saved = submit(fresh, uri + "/select", plan_id=plan)
            assert saved["frame_origin"] == child["frame_origin"]
        files = archive(fresh, uri)
    assert files["structures/frame/selected.xyz"] == files["source/s1.xyz"] == v["xyz"].encode()
    origin = json.loads(files["structures/frame/origin.json"])
    assert origin == child["frame_origin"] == json.loads(files["metadata/project.json"])["frame_origin"]
    assert json.loads(files["manifest.json"])["frame_origin_sha256"] == origin["origin_sha256"]
    assert not any(k.startswith("structures/sdf/") for k in files)
    for name in ("report.html", "report.md"):
        doc = files[name].decode()
        assert "SDF 原条号 1" in doc and "不重新读取父项目" in doc
        assert all(sdf[k + "_sha256"] in doc for k in ("file", "graph", "record", "group"))
    assert before == snapshot(tmp_path / ".archived")


def test_trajectory_identical_coordinate_text_does_not_assign_sdf_identity(service):
    c, _ = service
    base, p = selected(c)
    raw = c.get(next(f["url"] for f in p["files"] if f["path"] == "structures/sdf/frames.xyz")).text
    linked = submit(c, base + "/trajectory/sdf", **analyze(p, False))
    saved = submit(c, base + "/trajectory", text=raw, system_id="s1")
    for i in (1, 0):
        row = saved["results"][i]
        v, payload = preview(c, saved, 3, row)
        child = create(c, saved, payload)
        origin = child["frame_origin"]
        assert origin["frame"] == 3 and origin["source_run_id"] == row["run_id"]
        assert origin["source_sha256"] == linked["sdf_group"]["xyz_sha256"]
        if i:
            assert origin["sdf"] is None
        else:
            assert origin["sdf"]["position"] == 2 and origin["sdf"]["group_frame"] == 3
        assert v["xyz"] == child["systems"][0]["text"]


@pytest.mark.parametrize("measured", [False, True])
def test_exact_unaligned_frame_strips_private_title_and_preserves_number_tokens(service, measured):
    c, base, _, data = water(service)
    lines = data["text"].strip().splitlines()
    lines[-7] = "private-marker /home/example/test.xyz charge=0 mult=1"
    lines[-6] = "O  -0.0000  +0.000000D-2 0"
    lines[-3] = "O +3.220000000000001D+00  0   0"
    data["text"] = "\ufeff\r\n" + "\r\n".join(lines)
    if not measured:
        data.pop("measurements")
    p = submit(c, base + "/trajectory", **data)
    v, payload = preview(c, p, 4, p["results"][0])
    assert v["origin"]["source_sha256"] == sha256(data["text"].encode()).hexdigest()
    assert v["xyz"].splitlines()[2] == "O -0.0000 +0.000000D-2 0"
    assert v["xyz"].splitlines()[5] == "O +3.220000000000001D+00 0 0"
    child = create(c, p, dict(payload, name="新题目", direction="水二聚体氢键作用能"))
    assert child["systems"][0]["fragments"] == [[1, 2, 3], [4, 5, 6]]
    assert child["structures"][0]["atoms"][3]["x"] == float("3.220000000000001")
    submit(c, url(child) + "/select", plan_id="binding-wb97xd")
    files = archive(c, url(child))
    (gjf,) = [v.decode() for k, v in files.items() if k.endswith(".gjf")]
    atoms = gjf.split("\n0 1\n")[1].strip().splitlines()
    assert [a.split()[0] for a in atoms] == list("OHHOHH")
    assert float(atoms[3].split()[1]) == 3.22 and "Opt=Tight" in gjf
    assert json.loads(files["metadata/project.json"])["frame_origin"]["fragments"] == [
        [1, 2, 3],
        [4, 5, 6],
    ]
    assert "private-marker" not in json.dumps([child, v]) and all(
        b"private-marker" not in x for x in files.values()
    )
    assert files["source/s1.xyz"] == v["xyz"].encode()


def test_native_release_on_real_api(service):
    c, state = service

    def request(path, payload=None, expected=200):
        r = c.get(path) if payload is None else c.post(path, json=payload)
        assert r.status_code == expected, r.text[:150]
        return r.json()

    def bundle(client, p):
        return ZipFile(io.BytesIO(c.get(client.request(url(p) + "/export", {})["url"]).content))

    client = SimpleNamespace(request=request, state=state)
    original = trajectory.exercise(client)
    child = trajectory.frame_child(client, original)
    trajectory.check_frame_child(client, child, bundle)


def geometry_only(c, *, q=0, m=1, solvent="", sid="s1", pair=False, measured=False, count=3):
    def block(x):
        if m == 3:
            return f"2\nOxygen\nO 0 0 0\nO 0 0 {x:.6f}\n"
        return f"3\nWater\nO 0 0 0\nH {x:.6f} 0 0\nH -0.23 0.91 0\n"

    x0 = 1.21 if m == 3 else 0.96
    s = {"name": "教学", "format": "xyz", "text": block(x0), "charge": q, "multiplicity": m}
    systems = [dict(s, role="reactant"), dict(s, role="product")] if pair else [s]
    p = submit(c, "/api/projects", name="单点", direction="GFN2-xTB", solvent=solvent, systems=systems)
    plan = next(t for t in p["plans"] if t["id"] == "xtb-gfn2")
    assert plan["ready"] is False and plan["blockers"]
    submit(c, url(p) + "/select", **PLAN)
    text = "".join(
        block(x) for x in ([1.21, 1.25, 1.32] if m == 3 else (x0 + i * 0.00001 for i in range(count)))
    )
    return submit(
        c,
        url(p) + "/trajectory",
        system_id=sid,
        text=text,
        measurements=[{"atoms": [1, 2]}] if measured else [],
    )


@pytest.mark.parametrize(
    "args",
    [
        {"m": 3},
        {"q": None},
        {"m": None},
        {"q": None, "m": None},
        {"solvent": "water"},
        {"pair": True},
        {"pair": True, "sid": "s2"},
        {"measured": True, "m": 3},
    ],
)
def test_unready_xtb_plan_only_allows_geometry(service, args):
    c, _ = service
    p = geometry_only(c, **args)
    (row,) = p["results"]
    assert not any(f["scope"] == "plan" for f in p["files"])
    v, payload = preview(c, p, 3, row)
    origin = v["origin"]
    assert origin["charge"] == args.get("q", 0) and origin["multiplicity"] == args.get("m", 1)
    assert origin["system_id"] == args.get("sid", "s1")
    if origin["multiplicity"] == 3:
        assert "O 0 0 1.320000" in v["xyz"]
        reject(c, url(p) + CREATE, payload)
        v, payload = preview(c, p, 3, row)
        payload["multiplicity"] = 3
    if None in (origin["charge"], origin["multiplicity"]):
        assert any("手填" in w for w in origin["warnings"])
        reject(c, url(p) + CREATE, dict(payload, charge=None), 422)
        wrong = {"charge": 1} if origin["charge"] is None else {"multiplicity": 2}
        reject(c, url(p) + CREATE, dict(payload, **wrong), 422)
        v, payload = preview(c, p, 3, row)
    child = create(c, p, payload)
    (system,) = child["systems"]
    assert system["id"] == "s1" and system["multiplicity"] == payload["multiplicity"]
    if args.get("pair"):
        assert origin["system_count"] == 2 and system["role"] == "primary"
    r = c.post(
        url(p) + "/xtb/preview",
        json=dict(PLAN, source="trajectory", source_run_id=row["run_id"], indices=[1, 2]),
    )
    assert r.status_code in (409, 422)


def test_last_of_two_thousand_frames(service):
    c, _ = service
    p = geometry_only(c, q=None, count=2000)
    v, _ = preview(c, p, 2000, p["results"][0])
    assert v["origin"]["frame_count"] == 2000
    assert "H 0.979990 0 0" in v["xyz"]


def test_no_implicit_downgrade_on_missing_prepared_file(service, tmp_path):
    c, _ = service
    path, p = selected(c)
    p = submit(c, path + "/trajectory/sdf", **analyze(p))
    _v, args = preview(c, p, 3, p["results"][0])
    store = Store(tmp_path)
    doc = tmp_path / p["id"] / "project.json"
    private = store.load(p["id"])
    item = next(f for f in private["files"] if f["path"] == "inputs/xtb/s1-xtb-job.json")
    store.file(private, item).unlink()
    reject(c, path + CREATE, args)
    private["files"].remove(item)
    doc.write_text(json.dumps(private), encoding="utf-8")
    q = query(p, 3, p["results"][0])
    reject(c, path + PREVIEW, q)
    plan = next(t for t in private["plans"] if t["id"] == "xtb-gfn2")
    plan.update(ready=False, blockers=["spoof"])
    doc.write_text(json.dumps(private), encoding="utf-8")
    reject(c, path + PREVIEW, q)


@pytest.mark.parametrize(
    "path",
    [
        "source.json",
        "s1-trajectory.csv",
        "trajectory.xyz",
        "s1-original.xyz",
        "s1.xyz",
        "s1-trajectory-measurements.csv",
    ],
)
def test_unready_origin_replay_still_requires_the_real_files(service, tmp_path, path):
    c, _ = service
    p = geometry_only(c, m=3, measured=True)
    store = Store(tmp_path)
    raw = store.load(p["id"])
    item = next(f for f in raw["files"] if f["path"].endswith("/" + path))
    _, payload = preview(c, p, 3, p["results"][0])
    f = store.file(raw, item)
    data = f.read_bytes()
    f.write_bytes(b"x" + data[1:])
    reject(c, url(p) + CREATE, payload)
    reject(c, url(p) + PREVIEW, query(p, 3, p["results"][0]))
    f.write_bytes(data)
    reject(c, url(p) + CREATE, payload)


@pytest.mark.parametrize(
    "header",
    [
        "charge=1",
        "M=3",
        "0 3",
        "units=picometer",
        "triplet",
        "双重态",
        "Frame 2 aligned to frame 1 (angstrom)",
    ],
)
def test_do_not_propagate_untrusted_state_or_alignment(service, header):
    c, base, _, data = water(service)
    lines = data["text"].strip().splitlines()
    lines[-7] = header
    p = submit(c, base + "/trajectory", text="\n".join(lines), system_id="s1")
    reject(c, base + PREVIEW, query(p, 4, p["results"][0]), 422)


def test_strict_request_scope_revision_replay_and_no_side_effects(service, tmp_path, monkeypatch):
    c, base, _, data = water(service)
    p = submit(c, base + "/trajectory", **data)
    (row,) = p["results"]
    q = query(p, 2, row)
    path = base + PREVIEW
    before = snapshot(tmp_path)
    for extra in (
        {"frame": 0},
        {"frame": 4.0},
        {"frame": "2"},
        {"frame": True},
        {"frame": 2001},
        {"frame": 5},
        {"xyz": "private-marker"},
        {"group_sha256": None},
        {"batch_index": 2},
        {"source_run_id": None},
        {"source": "sdf"},
        {"source": "xtb-batch"},
        {"system_id": "s01"},
        {"path": "private-marker"},
    ):
        reject(c, path, dict(q, **extra), 422)
    for extra in (
        {"source_run_id": "1" * 12},
        {"system_id": "s2"},
        {"plan_id": "binding-wb97xd"},
        {"updated_at": "old"},
    ):
        reject(c, path, dict(q, **extra))
    reject(c, path + "?unused=value", q, 422)
    duplicate = json.dumps(q)[:-1] + ', "frame": 2}'
    assert (
        c.post(path, content=duplicate, headers={"content-type": "application/json"}).status_code == 422
    )
    assert c.post(path, json=q, headers={"X-Api-Key": "private-marker"}).status_code == 422
    assert c.post(path, json={"unused": "x" * 16400}).status_code == 413
    assert c.post(path, json=q, headers={"Origin": "null"}).status_code == 403
    _, old = preview(c, p, 1, row)
    _, current = preview(c, p, 2, row)
    reject(c, base + CREATE, old)
    reject(c, base + CREATE, dict(current, confirmed=False), 403)
    reject(c, base + CREATE, current)
    for wrong in ({"frame": 1}, {"charge": 2}, {"xyz_sha256": "0" * 64}):
        _, payload = preview(c, p, 2, row)
        reject(c, base + CREATE, dict(payload, **wrong))
        reject(c, base + CREATE, payload)
    with monkeypatch.context() as mp:
        mp.setattr(Previews, "TTL", 0)
        _, payload = preview(c, p, 2, row)
        reject(c, base + CREATE, payload)
    assert before == snapshot(tmp_path)
    _, payload = preview(c, p, 2, row)
    _, other, _, _ = water(service)
    second = submit(c, other + "/trajectory", **data)
    reject(c, other + CREATE, dict(payload, **query(second, 2, second["results"][0])))
    _, payload = preview(c, p, 2, row)
    reset_plan(c, base, "hf-sto3g")
    reject(c, base + CREATE, payload)


def test_source_changes_while_staging_are_not_published(service, tmp_path, monkeypatch):
    c, base, _, data = water(service)
    p = submit(c, base + "/trajectory", **data)
    _, payload = preview(c, p, 2, p["results"][0])
    original = workflow.save_new
    doc = tmp_path / p["id"] / "project.json"

    def replace(store, project):
        original(store, project)
        parent = json.loads(doc.read_bytes())
        parent["name"] = "changed"
        doc.write_text(json.dumps(parent), encoding="utf-8")

    monkeypatch.setattr(workflow, "save_new", replace)
    reject(c, base + CREATE, payload)
    assert {x.name for x in tmp_path.iterdir()} == {p["id"]}


def test_independent_project_detects_lost_or_replaced_evidence(service, tmp_path):
    c, _ = service
    _, _, req = checked(c)
    p = submit(c, PROJECT, **req)
    child = create(c, p, preview(c, p)[1])
    store = Store(tmp_path)
    doc = tmp_path / child["id"] / "project.json"
    raw = store.load(child["id"])
    direct = next(f for f in raw["files"] if f["path"] == "structures/frame/selected.xyz")

    def blocked():
        assert c.get(url(child)).status_code == c.get(direct["url"]).status_code == 409
        reject(c, url(child) + "/select", PLAN)
        reject(c, url(child) + "/export", {})

    for mutate in (
        lambda x: x["frame_origin"].update(frame=1),
        lambda x: x["frame_origin"]["sdf"].update(position=3),
        lambda x: x["frame_origin"]["sdf"]["graph"]["bonds"][0].update(order=3),
        lambda x: x["systems"][0].update(multiplicity=3),
        lambda x: x["structures"][0]["atoms"][0].update(x=2),
        lambda x: x.pop("frame_origin"),
        lambda x: x["events"][0].pop("frame_origin_sha256"),
    ):
        changed = deepcopy(raw)
        mutate(changed)
        doc.write_text(json.dumps(changed), encoding="utf-8")
        blocked()
    doc.write_text(json.dumps(raw), encoding="utf-8")
    for item in raw["files"]:
        if item["path"] in {
            "structures/frame/selected.xyz",
            "structures/frame/origin.json",
            "structures/s1/s1-original.xyz",
            "structures/s1/s1.xyz",
        }:
            f = store.file(raw, item)
            initial = f.read_bytes()
            f.write_bytes(b" " + initial[1:])
            blocked()
            f.write_bytes(initial)
    assert c.get(url(child)).json() == child


@requires_xtb
def test_real_xtb_single_point_from_nonfirst_sdf_frame(service, tmp_path, monkeypatch):
    c, _ = service
    base, p = selected(c)
    p = submit(c, base + "/trajectory/sdf", **analyze(p, False))
    v, payload = preview(c, p, 3, p["results"][0])
    child = create(c, p, payload)
    uri = url(child)
    ready = submit(c, uri + "/select", **PLAN)
    assert not ready["results"] and ready["frame_origin"]["sdf"]["position"] == 2
    request = dict(PLAN, engine="xtb", consent=True)
    after = BatchDesk.job(
        SimpleNamespace(c=c, url=uri, post=lambda path, body: submit(c, uri + path, **body)),
        "/run",
        request,
    )
    (row,) = after["results"]
    assert row["engine"] == "xtb" and row["method"] == "GFN2-xTB"
    assert row["atom_count"] == v["origin"]["atom_count"] and row["energy_eh"] < 0
    assert c.get(base).json() == p
    monkeypatch.delenv("MOLWEAVE_XTB_PYTHON")
    with TestClient(
        create_app(tmp_path), base_url="http://127.0.0.1:8765", client=("127.0.0.1", 4070)
    ) as fresh:
        fresh.headers["X-MolWeave-Token"] = fresh.get("/api/bootstrap").json()["token"]
        assert fresh.get(uri).json() == after
        bundle = archive(fresh, uri)
    assert bundle["structures/frame/selected.xyz"] == v["xyz"].encode()
    task = json.loads(bundle["inputs/xtb/s1-xtb-job.json"])
    points = [line.split() for line in v["xyz"].splitlines()[2:]]
    assert task["positions_angstrom"] == [list(map(float, line[1:])) for line in points]
    assert task["elements"] == [line[0] for line in points]
    assert task["positions_angstrom"] != [[a[k] for k in "xyz"] for a in p["structures"][0]["atoms"]]
    assert json.loads(bundle["metadata/project.json"])["results"][0]["energy_eh"] == row["energy_eh"]


@pytest.mark.parametrize("smiles", ["CCCC", "CCO", "c1ccccc1", "O.O"])
def test_smiles_trajectory_does_not_request_a_nonexistent_original_xyz(
    service, smiles, monkeypatch, tmp_path
):
    from rdkit.Chem import rdDistGeom

    c, _ = service
    p = submit(
        c,
        "/api/projects",
        name="样本",
        direction="GFN2-xTB",
        systems=[{"name": "样本", "format": "smiles", "text": smiles, "charge": 0, "multiplicity": 1}],
    )
    p = submit(c, url(p) + "/select", **PLAN)
    st = p["structures"][0]
    xyz = st["xyz"]
    lines = xyz.splitlines()
    fields = lines[2].split()
    moved = float(fields[1]) + 0.02
    lines[2] = " ".join([fields[0], str(moved), *fields[2:]])
    p = submit(c, url(p) + "/trajectory", system_id="s1", text=xyz + "\n".join(lines))
    monkeypatch.setattr(rdDistGeom, "EmbedMolecule", lambda *_: pytest.fail("Unexpected re-embedding"))
    v, request = preview(c, p, 2, p["results"][0])
    assert v["origin"]["sdf"] is None and v["xyz"].splitlines()[2] == lines[2]
    child = create(c, p, request)
    assert child["structures"][0]["atoms"][0]["x"] == moved
    if st.get("sdf"):
        store = Store(tmp_path)
        raw = store.load(p["id"])
        f = next(f for f in raw["files"] if f["path"].endswith("/s1.sdf"))
        store.file(raw, f).unlink()
        reject(c, url(p) + PREVIEW, query(p, 2, p["results"][0]))


def test_receipt_replayed_even_on_earlier_unready_plans(service, tmp_path):
    c, _ = service
    p = geometry_only(c, m=3)
    doc = tmp_path / p["id"] / "project.json"
    data = json.loads(doc.read_bytes())
    data["version"] = "0.43.0"
    data["events"][-1].pop("trajectory_binding")
    doc.write_text(json.dumps(data), encoding="utf-8")
    q = query(p, 2, p["results"][0])
    v = submit(c, url(p) + PREVIEW, **q)
    assert v["origin"]["source_version"] == "0.43.0"
    for mutate in (
        lambda x: x["results"][0].pop("origin_sha256"),
        lambda x: x["results"][0].update(origin_sha256="0" * 64),
        lambda x: x["events"][-1].update(plan_id="other"),
        lambda x: x["files"].remove(next(f for f in x["files"] if f["path"].endswith("/source.json"))),
        lambda x: [x[key][0].update(multiplicity=5) for key in ("systems", "structures")],
    ):
        dirty = deepcopy(data)
        mutate(dirty)
        doc.write_text(json.dumps(dirty), encoding="utf-8")
        reject(c, url(p) + PREVIEW, q)


@pytest.mark.parametrize("direct", [False, True])
def test_duplicate_submit_cannot_retire_the_lock_holders_ticket(service, tmp_path, monkeypatch, direct):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    from molweave import frame_project

    c, _ = service
    if direct:
        p = submit(c, PROJECT, **checked(c)[2])
        _, payload = preview(c, p)
    else:
        c, base, _, data = water(service)
        p = submit(c, base + "/trajectory", **data)
        _, payload = preview(c, p, 4, p["results"][0])
    before = snapshot(tmp_path / p["id"])
    inside, release = Event(), Event()
    original = frame_project.proposal

    def pause(*args):
        # Deterministically interleave the duplicate before the first consumes the ticket.
        if not inside.is_set():
            inside.set()
            assert release.wait(10)
        return original(*args)

    monkeypatch.setattr(frame_project, "proposal", pause)
    dest = url(p) + CREATE
    with ThreadPoolExecutor(max_workers=1) as pool:
        active = pool.submit(c.post, dest, json=payload)
        try:
            assert inside.wait(10)
            busy = c.post(dest, json=payload)
            assert busy.status_code == 409 and "正执行任务" in busy.text
        finally:
            release.set()
        first = active.result(timeout=20)
    assert first.status_code == 200, first.text[:130]
    reject(c, dest, payload)
    assert {x.name for x in tmp_path.iterdir()} == {p["id"], first.json()["id"]}
    assert before == snapshot(tmp_path / p["id"])


def test_pdb_parent_uses_xyz_positions_not_pdb_serials_or_metadata(service):
    from tests.visual.test_structure import PDB

    c, _ = service
    parent = submit(
        c,
        "/api/projects",
        name="水",
        direction="GFN2-xTB",
        systems=[
            {
                "name": "水",
                "format": "pdb",
                "text": "REMARK private-marker\n" + PDB,
                "charge": 0,
                "multiplicity": 1,
            }
        ],
    )
    planned = submit(c, url(parent) + "/select", **PLAN)
    st = planned["structures"][0]
    assert [a["serial"] for a in st["atoms"]] == [15, 22, 33]
    moved = "3\nprivate-marker\nO 1.3 0 0\nH 2.251 0 0\nH 1.061 0.935 0\n"
    p = submit(c, url(parent) + "/trajectory", system_id="s1", text=st["xyz"] + moved)
    v, payload = preview(c, p, 2, p["results"][0])
    child = create(c, p, payload)
    assert child["structures"][0]["atoms"][0]["x"] == 1.3
    assert "private-marker" not in json.dumps([v, child])
    assert all("serial" not in a for a in child["structures"][0]["atoms"])
