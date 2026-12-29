"""Second derivatives require their own explicit consent and a verified local minimum-force point."""

import base64
import hashlib
import io
import json
from zipfile import ZipFile

import pytest

from molweave import assistant
from tests.core.test_relaxation import RELAX, Desk, requires_xtb

FREQ = "/xtb/frequencies"
DISPLACE = FREQ + "/displace"


def test_only_a_selected_saved_relaxation_can_be_previewed(service):
    d = Desk(service, "线性二氧化碳")
    args = {"plan_id": d.plan, "source_run_id": "f" * 12}
    d.post(FREQ + "/preview", args, 409)
    d.post(FREQ + "/run", {**args, "consent": False, "preview_id": "none"}, 403)
    for extra in (
        {"source_run_id": "../outside"},
        {"xyz": d.original["systems"][0]["text"]},
        {"path": "file.xyz"},
        {"max_evaluations": 1},
        {"steps_angstrom": [0.1]},
        {"timeout": 10},
        {"charge": 2},
    ):
        d.post(FREQ + "/preview", {**args, **extra}, 422)
    mode = {"plan_id": d.plan, "run_id": "0" * 12, "mode_index": 1}
    for index in (0, -2, 92, True, "2", 2.1):
        d.post(FREQ + "/mode", {**mode, "mode_index": index}, 422)
    for sign in (True, 0, -2, 0.1, "+1"):
        d.post(DISPLACE + "/preview", {**mode, "sign": sign}, 422)
    for route in ("/download", "/mode"):
        d.post(FREQ + route, mode, 409)
    assert d.read() == d.original


def _relax(d):
    args, _ = d.approve(RELAX, source="structure")
    return d.job(RELAX + "/run", args)["results"][-1]


def _file(root, p, suffix):
    (f,) = [f for f in p["files"] if ("/" + f["path"]).endswith("/" + suffix)]
    return root / p["id"] / "files" / f["bundle"] / f["path"]


@requires_xtb
@pytest.mark.parametrize(
    ("name", "linear", "count"), [("四水合", False, 33), ("线性二氧化碳", True, 4)]
)
def test_replay_without_an_engine_and_extract_independent_modes(
    service, tmp_path, monkeypatch, name, linear, count
):
    d = Desk(service, name)
    previous = _relax(d)
    original = d.read()
    args, view = d.approve(FREQ, source_run_id=previous["run_id"])
    assert view["ready"] and view["max_evaluations"] == 12 * previous["atom_count"] + 1
    assert view["sha256"] == previous["relaxed_sha256"]
    assert view["infrared"] is True and "总偶极" in str(view["assumptions"])
    assert view["timeout"] == 600 and view["steps_angstrom"] == [0.005, 0.01]
    assert view["max_force_eh_bohr"] == previous["max_force_eh_bohr"]
    d.post(FREQ + "/run", {**args, "consent": False}, 403)
    assert d.read() == original
    p = d.job(FREQ + "/run", args)
    d.post(FREQ + "/run", args, 409)
    assert p["results"][:-1] == original["results"] and p["structures"] == original["structures"]
    assert p["files"][: len(original["files"])] == original["files"]
    row = p["results"][-1]
    assert row["source_run_id"] == previous["run_id"] and row["status"] == "success"
    assert row["engine"] == row["source"] == row["calculation_plan_id"] == "xtb-frequencies"
    assert row["linear"] is linear and row["rigid_modes"] == (5 if linear else 6)
    assert row["evaluations"] == view["max_evaluations"]
    assert row["geometry_sha256"] == view["sha256"]
    assert row["mode_count"] == len(row["modes"]) == count
    modes = row["modes"]
    assert row["negative_count"] == sum(m["frequency_cm1"] < 0 for m in modes)
    assert row["low_count"] == sum(abs(m["frequency_cm1"]) < 100 for m in modes)
    assert row["uncertain_count"] == sum(m["uncertain"] for m in modes)
    assert [m["index"] for m in modes] == list(range(1, count + 1))
    assert all("displacements" not in m for m in modes)
    monkeypatch.delenv("MOLWEAVE_XTB_PYTHON")
    unavailable, info = d.approve(FREQ, source_run_id=previous["run_id"])
    assert not info["ready"]
    d.post(FREQ + "/run", unavailable, 409)
    key = {"plan_id": d.plan, "run_id": row["run_id"]}
    d.post("/assistant/preview", {**key, "include_system": True}, 409)
    ai = d.post("/assistant/preview", key)
    assert ai["mode"] == "result" and ai["evidence_ids"] == []
    outbound = str(ai["messages"])
    for private in (
        "dipole_e_bohr",
        "strength_e2_u",
        "infrared",
        row["run_id"],
        row["source_run_id"],
        view["sha256"],
        name,
        str(modes[0]["frequency_cm1"]),
    ):
        assert private not in outbound
    z = d.archive()
    prefix = "results/" + row["run_id"] + "/xtb-frequencies/"
    assert json.loads(z["manifest.json"])["xtb_frequencies_count"] == 1
    assert z[prefix + "input/geometry.xyz"].decode() == view["xyz"]
    assert view["preview_id"].encode() not in z[prefix + "input/snapshot.json"]
    for filename in ("report.html", "report.md"):
        report = z[filename].decode()
        assert "气相谐振频率核验" in report and previous["run_id"] in report
        assert "步长敏感性" in report and "红外强度" in report
        for filename in ("modes.csv", "mode-vectors.csv"):
            path = prefix + "analysis/" + filename
            assert path in report and path in z
    mode = {**key, "mode_index": 1}
    d.post(FREQ + "/mode", {**mode, "mode_index": count + 1}, 422)
    result = d.post(FREQ + "/mode", mode)
    assert result["xyz"] == view["xyz"] and result["frequency_cm1"] == modes[0]["frequency_cm1"]
    image = base64.b64decode(result["image_base64"], validate=True)
    assert image.startswith(b"\x89PNG")
    response = d.c.post(d.url + FREQ + "/download", json=mode)
    assert response.headers["content-type"] == "application/zip"
    with ZipFile(io.BytesIO(response.content)) as archive:
        names = set(archive.namelist())
        assert {"mode.vmd", "NOTICE", "LICENSE", "mode.json", "mode.xyz", "geometry.xyz"} <= names
        assert not {"frequencies.json", "project.json"} & names
        assert archive.read("mode.xyz").decode() == result["trajectory_xyz"]
        assert archive.read("s1-mode.png") == image
        assert json.loads(archive.read("mode.json"))["geometry_sha256"] == view["sha256"]
        sums = archive.read("SHA256SUMS").decode().splitlines()
        assert sorted(sums) == sorted(
            f"{hashlib.sha256(archive.read(n)).hexdigest()}  {n}" for n in names - {"SHA256SUMS"}
        )
    plus = d.post(DISPLACE + "/preview", {**mode, "sign": 1})
    change = {**mode, "sign": -1, "confirmed": True, "preview_id": plus["preview_id"]}
    d.post(DISPLACE, change, 409)
    d.post(DISPLACE, {**change, "sign": 1}, 409)
    for sign in (1, -1):
        v = d.post(DISPLACE + "/preview", {**mode, "sign": sign})
        payload = {**mode, "sign": sign, "preview_id": v["preview_id"]}
        d.post(DISPLACE, {**payload, "confirmed": False}, 403)
        draft = d.post(DISPLACE, {**payload, "confirmed": True})
        d.post(DISPLACE, {**payload, "confirmed": True}, 409)
        assert v["max_displacement_angstrom"] == 0.1 and v["xyz"] != view["xyz"]
        assert v["xyz"] == draft["xyz"] == draft["project"]["systems"][0]["text"]
        assert (
            result["trajectory_xyz"].endswith(v["xyz"])
            if sign == 1
            else result["trajectory_xyz"].startswith(v["xyz"])
        )
        fresh = d.c.post("/api/projects", json=draft["project"]).json()
        assert not fresh["results"] and not fresh["selected_plan_id"] and fresh["id"] != p["id"]
        assert any(plan["id"] == "xtb-gfn2" for plan in fresh["plans"])
    assert p == d.read()
    monkeypatch.setattr(assistant, "advise", lambda *a, **kw: pytest.fail("勿发送损坏记录"))
    artifact = _file(tmp_path, p, "output/s1-xtb-frequencies.out")
    artifact.write_bytes(b"changed")
    d.post(FREQ + "/mode", mode, 409)
    d.post(FREQ + "/download", mode, 409)
    d.post("/assistant", {**key, "preview_id": ai["preview_id"], "consent": True}, 409)
    d.post("/export", {}, 409)
    assert p == d.read()


@requires_xtb
def test_origin_change_and_failed_second_job_do_not_replace_the_relaxation(
    service, tmp_path, monkeypatch
):
    d = Desk(service, "线性二氧化碳")
    first = _relax(d)
    args, _ = d.approve(FREQ, source_run_id=first["run_id"])
    p = d.read()
    for suffix in (
        "structures/s1/s1-original.xyz",
        "structures/s1/s1.xyz",
        "input/start.xyz",
        "analysis/relaxed.xyz",
        "records/relaxation.json",
        "input/snapshot.json",
    ):
        path = _file(tmp_path, p, suffix)
        original = path.read_bytes()
        path.write_bytes(original + b" ")
        d.post(FREQ + "/run", args, 409)
        path.write_bytes(original)
    assert d.read() == p
    # Simulate a worker timeout before the first electronic step. Never fabricate a partial mode.
    monkeypatch.setattr("molweave.compute._frequencies.execute", lambda *a: (b"", b"", "超时"))
    approval, _ = d.approve(FREQ, source_run_id=first["run_id"])
    p = d.job(FREQ + "/run", approval, "failed")
    a, failure = p["results"]
    assert a == first and failure["termination"] == "timeout" and failure["evaluations"] == 0
    assert not failure["modes"] and failure["negative_count"] is None
    mode = {"run_id": failure["run_id"], "plan_id": d.plan, "mode_index": 1}
    d.post(FREQ + "/mode", mode, 409)
    files = d.archive()
    assert not any(f.endswith("modes.csv") for f in files)
    assert "双步长核验未完成" in files["report.html"].decode()


@requires_xtb
@pytest.mark.parametrize("pathway", ["standard", "tight", "continuation"])
def test_rdkit_batch_relaxation_and_frequency_must_keep_the_same_chain(service, tmp_path, pathway):
    d = Desk(service, "丁烷")
    source = d.job("/run", {"engine": "rdkit", "plan_id": d.plan, "consent": True})
    sampling = source["results"][0]
    request, _ = d.approve("/xtb", source="rdkit", indices=[2, 1], source_run_id=sampling["run_id"])
    batch = d.job("/xtb/run", request)["results"][-1]
    for invalid in (batch, sampling):
        d.post(FREQ + "/preview", {"plan_id": d.plan, "source_run_id": invalid["run_id"]}, 409)
    start, _ = d.approve(
        RELAX,
        source="batch",
        frame_index=1,
        source_run_id=batch["run_id"],
        precision="tight" if pathway == "tight" else "standard",
    )
    first = d.job(RELAX + "/run", start)["results"][-1]
    assert first["start_sha256"] == batch["frames"][0]["frame_sha256"]
    assert first["source_index"] == 2
    relax = first
    if pathway == "continuation":
        refine, preview = d.approve(
            RELAX, source="relaxed", source_run_id=first["run_id"], precision="tight"
        )
        assert preview["sha256"] == first["relaxed_sha256"]
        relax = d.job(RELAX + "/run", refine)["results"][-1]
    request, _ = d.approve(FREQ, source_run_id=relax["run_id"])
    p = d.job(FREQ + "/run", request)
    row = p["results"][-1]
    assert row["plan_id"] == "rdkit-conformers" and row["mode_count"] == 36
    assert row["source_run_id"] == relax["run_id"] and row["geometry_sha256"] == relax["relaxed_sha256"]
    assert row["source_precision"] == ("standard" if pathway == "standard" else "tight")
    key = {"run_id": row["run_id"], "plan_id": d.plan}
    iso = {**key, "updated_at": p["updated_at"]}
    baseline = d.post("/xtb/isotopes/source", iso)
    choice = dict(
        iso, source_sha256=baseline["source_sha256"], a=[], b=[{"atom": 1, "isotope": "C-13"}]
    )
    check = d.post("/xtb/isotopes/compare", choice)
    assert check["source_run_id"] == relax["run_id"]
    assert check["source_precision"] == row["source_precision"] and len(check["b"]["modes"]) == 36
    assert not d.post("/assistant/preview", key)["evidence_ids"]
    args = {**key, "mode_index": 1}
    d.post(FREQ + "/mode", args)
    ledger = tmp_path / p["id"] / "project.json"
    original = ledger.read_bytes()
    changed = json.loads(original)
    changed["results"][-1]["modes"][0]["frequency_cm1"] += 0.1
    ledger.write_text(json.dumps(changed), encoding="utf-8")
    d.post(FREQ + "/mode", args, 409)
    d.post("/assistant/preview", key, 409)
    d.post("/export", {}, 409)
    ledger.write_bytes(original)
    # Replacing a representative after a successful calculation breaks downstream reuse.
    path = _file(tmp_path, p, "output/s1-conformers.xyz")
    path.write_bytes(path.read_bytes() + b" ")
    d.post("/xtb/isotopes/compare", choice, 409)
    d.post(FREQ + "/mode", args, 409)
    d.post(DISPLACE + "/preview", {**args, "sign": 1}, 409)
