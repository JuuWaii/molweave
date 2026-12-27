"""Read one verified point, create a standalone project and opt into each subsequent job."""

import copy
import json
import math
from hashlib import sha256

import numpy as np
import pytest
from rdkit import Chem
from rdkit.Chem import rdMolTransforms

from molweave import compute, consent, storage, torsion_followup, torsion_point, workflow
from molweave.geometry_source import source_digest
from tests.core import test_torsion as scan
from tests.core.test_relaxation import RELAX, Desk, requires_xtb

sampled = scan.sampled
solver = scan.solver
PRE, CREATE, CANCEL = (scan.BASE + "point/" + s for s in ("preview", "create", "cancel"))
FREQ = "/xtb/frequencies"


@pytest.fixture
def archived(sampled, solver, monkeypatch):
    d, q = sampled
    p = d.job(scan.RUN, scan.proposal(d, q))
    assert solver == list(range(1, 13))
    monkeypatch.delenv(scan.ENV)
    return d, scan.get_result(d, p)[1]


def _request(v, pos):
    return {"plan_id": v["plan_id"], "run_id": v["run_id"], "position": pos}


def _preview(d, v, pos=9):
    q = _request(v, pos)
    view = d.post(PRE, dict(q, result_preview_id=v["preview_id"]))
    return view, dict(q, preview_id=view["preview_id"])


def _choose(d, ch):
    child = copy.copy(d)
    child.url = "/api/projects/" + ch["id"]
    child.plan = "xtb-gfn2"
    assert child.read() == ch
    assert ch["selected_plan_id"] is None
    child.original = child.post("/select", {"plan_id": child.plan})
    return child


def _file(store, p, suffix):
    (item,) = (f for f in p["files"] if f["path"].endswith(suffix))
    return store.file(p, item)


def _original(tree):
    return {
        f.relative_to(tree): sha256(f.read_bytes()).digest() for f in tree.rglob("*") if f.is_file()
    }


def test_all_twelve_available_without_engine_and_no_state_is_inherited(archived, tmp_path):
    d, v = archived
    store = storage.Store(tmp_path)
    p = store.load(d.read()["id"])
    marker = "Parent-only 2026 marker"
    p["name"] = marker
    store.save(p)
    _, v = scan.get_result(d, p)
    before = _original(store.project_dir(p["id"]))
    for i, frame in enumerate(v["frames"], 1):
        view, _ = _preview(d, v, i)
        assert view["xyz"] == frame["xyz"]
        origin = view["origin"]
        assert origin["rank"] == 2 and origin["rdkit_id"] == v["rdkit_id"]
        assert origin["atoms"] == [1, 2, 3, 4] and origin["position"] == i
        for k in ("actual_deg", "target_deg", "relative_kj_mol", "energy_eh", "xyz_sha256"):
            assert origin[k] == frame[k]
    view, key = _preview(d, v)
    ch = d.post(CREATE, dict(key, confirmed=True))
    assert ch["id"] != p["id"] and ch["name"] == view["name"]
    assert ch["systems"][0]["text"] == view["xyz"]
    assert ch["structures"][0]["bonds"] == p["structures"][0]["bonds"]
    assert ch["torsion_origin"] == view["origin"]
    assert ch["torsion_origin"]["relative_kj_mol"] > 0
    assert not any(
        ch.get(k)
        for k in (
            "literature",
            "selected_literature_ids",
            "torsion_batches",
            "results",
            "search_history",
        )
    )
    assert len(ch["events"]) == 1
    d.post(CREATE, dict(key, confirmed=True), 409)
    child = _choose(d, ch)
    ticket, rel = child.approve(RELAX, source="structure", precision="tight")
    assert not rel["ready"] and rel["torsion_origin_sha256"] == torsion_point.binding(ch)
    assert rel["source_sha256"] == view["origin"]["xyz_sha256"]
    child.post(RELAX + "/run", ticket, 409)
    files = child.archive()
    assert json.loads(files[torsion_point.ORIGIN]) == view["origin"]
    assert files["structures/s1/s1-original.xyz"] == view["xyz"].encode()
    assert not any(n.startswith("torsion/") for n in files)
    manifest = json.loads(files["manifest.json"])
    assert manifest["torsion_point_count"] == 1
    assert manifest["torsion_batch_count"] == manifest["torsion_change_count"] == 0
    for s in (marker, p["id"], key["preview_id"], v["preview_id"]):
        assert s.encode() not in b"".join(files.values())
    for name in ("report.html", "report.md"):
        report = files[name].decode()
        assert v["run_id"] in report and "快照" in report and "初末对照" not in report
    assert before == _original(store.project_dir(p["id"]))


def test_reject_injection_stale_tickets_cross_project_and_double_use(archived, service, monkeypatch):
    d, v = archived
    other = Desk(service, "丁烷")
    before = d.read()
    req = dict(_request(v, 1), result_preview_id=v["preview_id"])
    for i in (0, 13, True, "1", 3.0, None):
        d.post(PRE, dict(req, position=i), 422)
    for k in ("xyz", "energy_eh", "path", "preview_id", "rank", "atoms", "origin", "name"):
        d.post(PRE, {**req, k: 1}, 422)
    d.post(PRE + "?name=sample", req, 422)
    d.post(PRE, dict(req, result_preview_id="a" * 32), 409)
    other.post(PRE, req, 409)
    _, key = _preview(d, v)
    for extra in (
        {"confirmed": 1},
        {"confirmed": "true"},
        {"xyz": "bad"},
        {"energy_eh": -1},
        {"plan_id": "xtb-gfn2"},
    ):
        d.post(CREATE, {**key, "confirmed": True, **extra}, 422)
    d.post(CREATE, dict(key, confirmed=False), 403)
    d.post(CREATE, dict(key, confirmed=True), 409)
    for changes in ({"position": 5}, {"run_id": "0" * 12}):
        _, key = _preview(d, v)
        d.post(CREATE, {**key, **changes, "confirmed": True}, 409)
        d.post(CREATE, dict(key, confirmed=True), 409)
    _, key = _preview(d, v)
    other.post(CREATE, dict(key, confirmed=True), 409)
    _, fresh = _preview(d, v, 1)
    _, new = _preview(d, v, 2)
    d.post(CREATE, dict(fresh, confirmed=True), 409)
    assert d.post(CANCEL, new) == {"cancelled": True}
    d.post(CANCEL, new, 409)
    d.post(CREATE, dict(new, confirmed=True), 409)
    _, key = _preview(d, v)
    scan.get_result(d, before)
    d.post(CREATE, dict(key, confirmed=True), 409)
    monkeypatch.setattr(consent.Previews, "TTL", 0)
    _, key = _preview(d, v)
    d.post(CREATE, dict(key, confirmed=True), 409)
    assert d.read() == before
    assert len(d.c.get("/api/bootstrap").json()["projects"]) == 2


def test_commit_revalidates_all_frames_and_representative_even_during_staging(
    archived, tmp_path, monkeypatch
):
    d, v = archived
    store = storage.Store(tmp_path)
    p = store.load(d.read()["id"])
    for suffix in ("s1-conformers.sdf", "scan.svg", "frames/12/output.log", "frames/09/geometry.xyz"):
        _, key = _preview(d, v)
        f = _file(store, p, suffix)
        original = f.read_bytes()
        f.write_bytes(original[:-1])
        d.post(CREATE, dict(key, confirmed=True), 409)
        f.write_bytes(original)
        d.post(CREATE, dict(key, confirmed=True), 409)
    _, key = _preview(d, v)
    save = workflow.save_new

    def late_edit(staged, ch):
        save(staged, ch)
        f.unlink()

    monkeypatch.setattr(workflow, "save_new", late_edit)
    d.post(CREATE, dict(key, confirmed=True), 409)
    assert [r["id"] for r in store.summaries()] == [p["id"]]
    assert not any(t.is_dir() and t.name != p["id"] for t in tmp_path.iterdir())


def test_standalone_snapshot_detects_file_and_metadata_changes_without_parent(archived, tmp_path):
    d, v = archived
    _, key = _preview(d, v)
    ch = d.post(CREATE, dict(key, confirmed=True))
    child = _choose(d, ch)
    store = storage.Store(tmp_path)
    store.project_dir(d.read()["id"]).rename(tmp_path / "offsite")
    p = store.load(ch["id"])
    for suffix in (torsion_point.ORIGIN, "s1-original.xyz", "/s1.xyz"):
        f = _file(store, p, suffix)
        raw = f.read_bytes()
        f.write_bytes(raw + b" ")
        assert child.c.get(child.url).status_code == 409
        child.post("/export", {}, 409)
        child.post(RELAX + "/preview", {"source": "structure", "plan_id": child.plan}, 409)
        f.write_bytes(raw)
    snapshot = store.project_dir(ch["id"]) / "project.json"
    old = snapshot.read_bytes()
    for field in ("position", "energy_eh", "atoms", "xyz_sha256", "scan_run_id", "graph_sha256"):
        wrong = copy.deepcopy(p)
        del wrong["torsion_origin"][field]
        store.save(wrong)
        assert child.c.get(child.url).status_code == 409
    # Even updating the local receipt does not make a different diagram match the saved XYZ.
    for field in ("bonds", "atoms"):
        changed = copy.deepcopy(p)
        st = changed["structures"][0]
        if field == "bonds":
            st["bonds"] = [b for b in st["bonds"] if sorted(b[:2]) != [2, 3]]
            changed["torsion_origin"]["graph_sha256"] = torsion_point.fingerprint(st["bonds"])
            f = _file(store, p, torsion_point.ORIGIN)
            raw = f.read_bytes()
            encoded = storage.encode(changed["torsion_origin"])
            f.write_bytes(encoded)
            item = next(f for f in changed["files"] if f["path"] == torsion_point.ORIGIN)
            item["sha256"] = sha256(encoded).hexdigest()
            item["size"] = len(encoded)
        else:
            st["atoms"][0]["x"] += 1e-5
        changed["events"][0]["torsion_origin_sha256"] = torsion_point.binding(changed)
        store.save(changed)
        assert child.c.get(child.url).status_code == 409
        if field == "bonds":
            f.write_bytes(raw)
    snapshot.write_bytes(old)
    assert child.read() == child.original


def _turn(a):
    return np.array(
        [
            [0.0, 1.0, 0.0],
            [0.0, 0.0, 0.0],
            [1.0, 0.0, 0.0],
            [1.0, math.cos(math.radians(a)), math.sin(math.radians(a))],
        ]
    )


@pytest.mark.parametrize(
    "start,end,expected",
    [(179, -179, 2), (-179, 179, -2), (180, -180, 0), (0, 180, -180), (-75, 120, -165)],
)
def test_shortest_signed_change(start, end, expected):
    a, b, d, notes = torsion_followup._angles(_turn(start), _turn(end), [1, 2, 3, 4])
    assert -180 <= a < 180 and -180 <= b < 180 and d == pytest.approx(expected)
    assert bool(notes) == (expected == -180)


def test_undefined_endpoint_and_distance_warning():
    last = _turn(65)
    last[3] = [2.5, 0.0, 0.0]
    a, b, d, notes = torsion_followup._angles(_turn(60), last, [1, 2, 3, 4])
    assert a == pytest.approx(60) and b is d is None
    assert "共线" in notes[0] and "3–4" in notes[1]


def _dihedral(xyz):
    mol = Chem.MolFromXYZBlock(xyz)
    return rdMolTransforms.GetDihedralDeg(mol.GetConformer(), 0, 1, 2, 3)


@requires_xtb
def test_real_butane_round_trip_recompute_change_after_restart(service, tmp_path, monkeypatch):
    d, q = scan.butane(service)
    q["rank"] = 1
    parent = d.job(scan.RUN, scan.proposal(d, q))
    _, v = scan.get_result(d, parent)
    _, key = _preview(d, v, 3)
    ch = d.post(CREATE, dict(key, confirmed=True))
    child = _choose(d, ch)
    # A changed starting file during worker execution must not publish a result.
    store = storage.Store(tmp_path)
    frame = _file(store, store.load(ch["id"]), "s1-original.xyz")
    original = frame.read_bytes()
    run = compute.run_xtb_relaxation

    def tampered(*args, **kwargs):
        completed = run(*args, **kwargs)
        frame.write_bytes(original[:-1])
        return completed

    with monkeypatch.context() as local:
        approval, _ = child.approve(RELAX, source="structure", max_steps=120)
        local.setattr(compute, "run_xtb_relaxation", tampered)
        try:
            child.job(RELAX + "/run", approval, "failed")
            assert frame.read_bytes() == original[:-1]
        finally:
            frame.write_bytes(original)
    assert child.read() == child.original
    failed = child.job(
        RELAX + "/run", child.approve(RELAX, source="structure", max_steps=1)[0], "failed"
    )
    (stopped,) = failed["results"]
    assert stopped["termination"] == "step_limit" and "torsion_change" not in stopped
    child.post(FREQ + "/preview", {"plan_id": child.plan, "source_run_id": stopped["run_id"]}, 409)
    approval, view = child.approve(RELAX, source="structure", max_steps=120)
    assert view["ready"]
    data = child.job(RELAX + "/run", approval)
    standard = data["results"][-1]
    summary = child.post("/assistant/preview", {"plan_id": child.plan, "run_id": standard["run_id"]})
    assert summary["mode"] == "result" and not summary["evidence_ids"]
    for hidden in (
        "torsion_origin",
        "torsion_change",
        v["run_id"],
        v["source_run_id"],
        ch["torsion_origin"]["xyz_sha256"],
    ):
        assert hidden not in str(summary)
    args = {
        "precision": "tight",
        "source": "relaxed",
        "source_run_id": standard["run_id"],
        "max_steps": 240,
    }
    ticket, view = child.approve(RELAX, **args)
    assert view["torsion_origin_sha256"] == torsion_point.binding(ch)
    final = child.job(RELAX + "/run", ticket)
    tight = final["results"][-1]
    assert tight["torsion_change"]["source_run_id"] == standard["run_id"]
    assert d.read() == parent
    store = storage.Store(tmp_path)
    store.project_dir(parent["id"]).rename(tmp_path / "detached")
    monkeypatch.delenv(scan.ENV)
    assert child.read() == final
    assert not child.approve(FREQ, source_run_id=tight["run_id"])[1]["ready"]
    files = child.archive()
    assert json.loads(files["manifest.json"])["torsion_change_count"] == 2
    for name in ("report.md", "report.html"):
        text = files[name].decode()
        assert "初末对照" in text and "最短变化" in text
    for row, precision in [(standard, "standard"), (tight, "tight")]:
        folder = f"results/{row['run_id']}/xtb-relax/"
        steps = json.loads(files[folder + "records/relaxation.json"])["trajectory"]
        a, b = steps[0], steps[-1]
        c = row["torsion_change"]
        assert c == json.loads(files[folder + "torsion/change.json"])
        assert c["start_deg"] == pytest.approx(_dihedral(a["xyz"]), abs=1e-7)
        assert c["end_deg"] == pytest.approx(_dihedral(b["xyz"]), abs=1e-7)
        assert c["delta_deg"] == pytest.approx(
            math.remainder(_dihedral(b["xyz"]) - _dihedral(a["xyz"]), 360), abs=1e-7
        )
        assert c["start_energy_eh"] == a["energy_eh"] and c["end_energy_eh"] == b["energy_eh"]
        assert c["delta_kj_mol"] == pytest.approx((b["energy_eh"] - a["energy_eh"]) * 2625.49964)
        assert c["precision"] == precision and c["xtb_version"] == "0.8.0" and c["medium"] == "gas"
        assert c["atoms"] == v["atoms"] and c["position"] == 3 and c["scan_run_id"] == v["run_id"]
    assert tight["torsion_change"]["start_deg"] == standard["torsion_change"]["end_deg"]
    # Rewriting both the summary and event still cannot change a measured endpoint.
    raw = store.load(ch["id"])
    edited = raw["results"][-1]
    edited["torsion_change"]["end_deg"] += 1
    event = next(e for e in raw["events"] if e.get("run_id") == edited["run_id"])
    event["source_digest"] = source_digest(raw, edited)
    store.save(raw)
    assert child.c.get(child.url).status_code == 409
    child.post("/export", {}, 409)
    child.post(FREQ + "/preview", {"plan_id": child.plan, "source_run_id": tight["run_id"]}, 409)


@requires_xtb
def test_unrelated_batch_does_not_claim_selected_point(service):
    d, q = scan.butane(service)
    _, v = scan.get_result(d, d.job(scan.RUN, scan.proposal(d, q)))
    _, key = _preview(d, v, 10)
    child = _choose(d, d.post(CREATE, dict(key, confirmed=True)))
    # This is a separate manual batch, even if an individual frame happens to be identical.
    text = v["frames"][9]["xyz"] + v["frames"][2]["xyz"]
    batch = child.job("/xtb/run", child.approve("/xtb", source="xyz", text=text)[0])["results"][-1]
    req, view = child.approve(RELAX, source="batch", frame_index=1, source_run_id=batch["run_id"])
    assert "torsion_origin_sha256" not in view
    row = child.job(RELAX + "/run", req)["results"][-1]
    assert "torsion_change" not in row
    _, view = child.approve(RELAX, source="relaxed", source_run_id=row["run_id"], precision="tight")
    assert "torsion_origin_sha256" not in view
    assert json.loads(child.archive()["manifest.json"])["torsion_change_count"] == 0
    direct, _ = child.approve(RELAX, source="structure", precision="tight", max_steps=240)
    row = child.job(RELAX + "/run", direct)["results"][-1]
    assert row["torsion_change"]["source"] == "structure"
    assert row["torsion_change"]["precision"] == "tight"
    assert row["torsion_change"]["position"] == 10
    assert json.loads(child.archive()["manifest.json"])["torsion_change_count"] == 1
    # Resetting the selected plan drops old derived results but preserves the starting frame.
    switched = scan.reset_plan(child.c, child.url, "screen-wb97xd")
    assert not switched["results"] and switched["torsion_origin"] == child.original["torsion_origin"]
    assert child.read() == switched
    assert json.loads(child.archive()["manifest.json"])["torsion_change_count"] == 0
