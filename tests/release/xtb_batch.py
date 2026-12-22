"""v0.3 portable ZIP tests. Use only the bundled examples, never arbitrary inputs."""

import csv
import hashlib
import io
import json
import math
import re
import struct
from zipfile import ZipFile

# Independent tblite 0.8.0 single points, in example order. See README for reproduction.
GLYME = (
    (-32.121549779293, 0.017903709345),
    (-32.119538192195, 0.015706855558),
    (-32.114999231058, 0.016962081498),
)
KJ_PER_MOL_PER_EH = 2625.49963948
RD_INDICES = [2, 1]


def exercise(client, project, wait_job):
    path = "/api/projects/" + project["id"]
    request = client.request
    plan = project["selected_plan_id"]
    ready = client.state["capabilities"]["xtb"]["available"]
    if plan == "rdkit-conformers":
        payload = {
            "plan_id": plan,
            "source": "rdkit",
            "source_run_id": project["results"][0]["run_id"],
            "indices": RD_INDICES,
        }
        invalid = dict(payload, indices=[1, 1])
        changed = dict(payload, indices=[1, 2])
        indices, n, charge = RD_INDICES, 14, 0
    else:
        assert plan == "xtb-gfn2"
        text = client.state["xtb_batch_example"]
        payload = {"plan_id": plan, "source": "xyz", "text": text}
        invalid = dict(payload, text=text.replace("Li ", "Na ", 1))
        changed = dict(payload, text=text.replace("Li 0.25000000", "Li 0.24000000", 1))
        assert changed != payload and invalid != payload
        indices, n, charge = [1, 2, 3], 24, 1

    def preview():
        view = request(path + "/xtb/preview", payload)
        assert view["ready"] is ready and view["indices"] == indices
        assert view["atom_count"] == n and view["frame_count"] == len(indices)
        assert view["total_atoms"] == n * len(indices) and view["timeout"] == 600
        assert view["charge"] == charge and view["multiplicity"] == 1
        assert view["method"] == "GFN2-xTB" and view["plan_id"] == plan
        assert view["source"] == payload["source"] and view["assumptions"]
        assert view["source_run_id"] == payload.get("source_run_id")
        assert re.fullmatch("[0-9a-f]{64}", view["sha256"])
        return view["preview_id"]

    endpoint = path + "/xtb/run"
    request(path + "/xtb/preview", invalid, expected=422)
    request(endpoint, dict(payload, preview_id=preview(), consent=False), expected=403)
    if not ready:
        request(endpoint, dict(payload, preview_id=preview(), consent=True), expected=409)
        assert request(path) == project
        print(f"{plan}: offline batch preview and unavailable engine refusal OK")
        return project

    request(endpoint, dict(changed, preview_id=preview(), consent=True), expected=409)
    assert request(path) == project, "Rejected batch changed project"
    approved = dict(payload, preview_id=preview(), consent=True)
    job = request(endpoint, approved)
    updated = wait_job(client, project, "xtb-batch", job)
    request(endpoint, approved, expected=409)
    assert request(path) == updated
    for key in ("selected_plan_id", "literature", "selected_literature_ids", "plans", "systems"):
        assert updated[key] == project[key]
    assert updated["results"][:-1] == project["results"]
    batch = updated["results"][-1]
    assert batch["engine"] == batch["source"] == "xtb-batch"
    assert batch["calculation_plan_id"] == "xtb-gfn2" and batch["plan_id"] == plan
    assert batch["batch_source"] == payload["source"]
    if plan == "rdkit-conformers":
        assert batch["source_run_id"] == payload["source_run_id"]
    assert batch["status"] == "success" and batch["complete"] is True
    assert batch["frame_count"] == batch["success_count"] == len(indices)
    assert batch["atom_count"] == n and batch["charge"] == charge and batch["multiplicity"] == 1
    assert not updated.get("search_history")
    return updated


def coordinates(text):
    lines = text.strip().splitlines()
    frames = []
    while lines:
        count = int(lines[0])
        atoms = [row.split() for row in lines[2 : count + 2]]
        assert len(atoms) == count and all(len(row) == 4 for row in atoms)
        frames.append([(s, float(x), float(y), float(z)) for s, x, y, z in atoms])
        lines = lines[count + 2 :]
    return frames


def verify_numbers(batch, records):
    xyz = batch["batch_source"] == "xyz"
    indices = RD_INDICES if batch["batch_source"] == "rdkit" else [1, 2, 3]
    energies = [record["energy_eh"] for record in records]
    lowest = min(energies)
    assert batch["lowest_frame"] == energies.index(lowest) + 1
    assert abs(batch["spread_kj_mol"] - (max(energies) - lowest) * KJ_PER_MOL_PER_EH) < 1e-4
    for i, (row, record, source) in enumerate(zip(batch["frames"], records, indices, strict=True), 1):
        assert row["frame_index"] == record["frame_index"] == i and row["source_index"] == source
        assert row["status"] == record["status"] == "success" and record["converged"]
        assert record["method"] == "GFN2-xTB" and record["versions"]["tblite"] == "0.8.0"
        assert record["charge"] == batch["charge"] and record["multiplicity"] == 1
        energy = record["energy_eh"]
        assert row["energy_rank"] == sorted(energies).index(energy) + 1
        forces = record["force_vectors_au"]
        charges = record["atomic_charges_e"]
        assert len(forces) == len(charges) == record["atom_count"] == batch["atom_count"]
        assert all(len(v) == 3 and all(map(math.isfinite, v)) for v in forces)
        assert abs(math.fsum(charges) - batch["charge"]) < 1e-5
        assert all(abs(math.fsum(v)) < 1e-5 for v in zip(*forces))
        peak = max(math.hypot(*v) for v in forces)
        assert abs(row["energy_eh"] - energy) < 1e-9
        assert abs(row["max_force_eh_bohr"] - peak) < 1e-8
        assert abs(row["relative_kj_mol"] - (energy - lowest) * KJ_PER_MOL_PER_EH) < 1e-4
        if xyz:
            ref_energy, ref_peak = GLYME[i - 1]
            assert abs(energy - ref_energy) < 1e-6 and abs(peak - ref_peak) < 1e-5


def check_archive(client, archive, project, *, distance_preview=None):
    (batch,) = [r for r in project["results"] if r["engine"] == "xtb-batch"]
    prefix = f"results/{batch['run_id']}/xtb-batch/"
    files = [item for item in project["files"] if item.get("run_id") == batch["run_id"]]
    for item in files:
        assert item["path"].startswith(prefix)
        data = archive.read(item["path"])
        assert (
            hashlib.sha256(data).hexdigest() == item["sha256"] and client.request(item["url"]) == data
        )

    def read(name):
        return archive.read(prefix + name)

    manifest = json.loads(archive.read("manifest.json"))
    assert manifest["xtb_batch_count"] == 1 and manifest["xtb_frame_count"] == batch["frame_count"]
    snapshot = read("input/snapshot.json")
    assert b"preview_id" not in snapshot and b"xtb-gfn2" in snapshot
    records = json.loads(read("records/frames.json"))
    verify_numbers(batch, records)
    stored = json.loads(snapshot)
    view = stored["preview"]
    assert stored["run_id"] == batch["run_id"] and stored["plan"]["id"] == "xtb-gfn2"
    assert view["indices"] == batch["indices"] and view["source_run_id"] == batch["source_run_id"]
    frames = read("input/frames.xyz")
    assert hashlib.sha256(frames).hexdigest() == view["sha256"] == batch["input_sha256"]
    canonical = coordinates(frames.decode())
    if distance_preview is not None:
        assert batch["batch_source"] == "distance"
        assert manifest["xtb_distance_count"] == 1
        assert stored["plan"]["batch_source"] == "distance"
        assert view["fragments"] == distance_preview["fragments"]
        assert read("input/original.xyz") == project["systems"][0]["text"].encode()
        assert frames == "".join(distance_preview["preview_frames"]).encode()
        for key in ("scan", "initial_distance_angstrom", "distances_angstrom", "source_sha256"):
            assert view[key] == batch[key] == distance_preview[key]
    elif batch["batch_source"] == "xyz":
        original = read("input/original.xyz").decode()
        assert hashlib.sha256(original.encode()).hexdigest() == view["source_sha256"]
        assert original == client.state["xtb_batch_example"]
        assert canonical == coordinates(original)
    else:
        path = next(
            f["path"]
            for f in project["files"]
            if f.get("run_id") == batch["source_run_id"] and f["path"].endswith("/s1-conformers.xyz")
        )
        assert hashlib.sha256(archive.read(path)).hexdigest() == view["source_sha256"]
        source = coordinates(archive.read(path).decode())
        assert canonical == [source[i - 1] for i in RD_INDICES]

    for i, (frame, record) in enumerate(zip(canonical, records, strict=True), 1):
        stem = f"output/s1-xtb-f{i:02d}"
        job = read(stem + "-job.json")
        params = json.loads(job)
        assert params["frame_index"] == i
        assert record["frame_sha256"] == params["frame_sha256"]
        if distance_preview is not None:
            xyz = distance_preview["preview_frames"][i - 1].encode()
            assert hashlib.sha256(xyz).hexdigest() == record["frame_sha256"]
            assert read(stem + ".xyz") == xyz
            assert params["batch_source"] == "distance" and params["scan"] == view["scan"]
            assert params["source_sha256"] == view["source_sha256"]
            assert params["distance_angstrom"] == view["distances_angstrom"][i - 1]
            assert params["fragments"] == record["fragments"] == view["fragments"]
            assert record == json.loads(read(stem + "-result.json"))
            assert record["input_sha256"] == hashlib.sha256(job).hexdigest()
        assert record["xyz_sha256"] == hashlib.sha256(read(stem + ".xyz")).hexdigest()
        assert record["output_sha256"] == hashlib.sha256(read(stem + ".out")).hexdigest()
        assert frame == [
            (s, *pos) for s, pos in zip(params["elements"], params["positions_angstrom"], strict=True)
        ]
        data = read(stem + "-raw.json")
        assert hashlib.sha256(data).hexdigest() == record["raw_sha256"]
        raw = json.loads(data)
        assert raw["input_sha256"] == hashlib.sha256(job).hexdigest() and raw["converged"]
        assert (
            raw["energy_eh"] == record["energy_eh"]
            and raw["atomic_charges_e"] == record["atomic_charges_e"]
        )
        assert [[-value for value in v] for v in raw["gradient_eh_bohr"]] == record["force_vectors_au"]

    chart = "comparison/s1-xtb-batch"
    table = list(csv.DictReader(read(chart + ".csv").decode("utf-8-sig").splitlines()))
    for row, key in zip(table, batch["frames"], strict=True):
        assert row["source"] == batch["batch_source"] and row["method"] == "GFN2-xTB"
        assert row["status"] == "success"
        if distance_preview is not None:
            assert int(row["anchor_a"]) == view["scan"]["anchor_a"]
            assert int(row["anchor_b"]) == view["scan"]["anchor_b"]
            assert float(row["distance_angstrom"]) == key["distance_angstrom"]
        for field in (
            "frame_index",
            "source_index",
            "energy_rank",
            "energy_eh",
            "max_force_eh_bohr",
            "relative_kj_mol",
        ):
            assert float(row[field]) == key[field], field
    png = read(chart + ".png")
    assert png.startswith(b"\x89PNG\r\n\x1a\n") and min(struct.unpack(">II", png[16:24])) > 100
    assert b"<svg" in read(chart + ".svg")
    assert any(f["path"] == prefix + chart + ".png" and f["analysis"] for f in project["figures"])
    (best,) = coordinates(read(chart + "-lowest.xyz").decode())
    assert best == canonical[batch["lowest_frame"] - 1]
    for name in ("report.md", "report.html"):
        report = archive.read(name).decode()
        assert "GFN2" in report and "s1-xtb-batch.png" in report
        assert "kJ·mol⁻¹" in report and "Eh·Bohr⁻¹" in report
    print(
        f"{batch['batch_source']} batch restored: {len(records)} frames, lowest {batch['lowest_frame']}, "
        f"spread {batch['spread_kj_mol']:.6f} kJ/mol, raw outputs and figures OK"
    )


def verify_incomplete(batch, records):
    """Worker two was deliberately denied. No global comparison can be justified."""
    assert batch["status"] == "failed" and batch["complete"] is False
    assert batch["lowest_frame"] is None and batch["spread_kj_mol"] is None
    assert len(records) == batch["frame_count"] == 3
    assert records[0]["status"] == "success" and records[1]["status"] == "failed"
    assert batch["success_count"] == sum(r["status"] == "success" for r in records)
    for i, (record, row) in enumerate(zip(records, batch["frames"], strict=True)):
        assert row["status"] == record["status"] and row["relative_kj_mol"] is None
        if row["status"] == "success":
            assert abs(row["energy_eh"] - GLYME[i][0]) < 1e-6
        else:
            assert row["summary"] and row["energy_eh"] is row["max_force_eh_bohr"] is None
            assert record.get("energy_eh") is record.get("force_vectors_au") is None


def check_failure(client, original, wait_job):
    path = "/api/projects/" + original["id"]
    payload = {"plan_id": "xtb-gfn2", "source": "xyz", "text": client.state["xtb_batch_example"]}
    view = client.request(path + "/xtb/preview", payload)
    job = client.request(path + "/xtb/run", dict(payload, consent=True, preview_id=view["preview_id"]))
    project = wait_job(client, original, "xtb-batch", job, expected="failed")
    assert project["results"][:-1] == original["results"]
    batch = project["results"][-1]
    root = f"results/{batch['run_id']}/xtb-batch/"
    files = {f["path"]: f["url"] for f in project["files"] if f.get("run_id") == batch["run_id"]}
    records = client.request(files[root + "records/frames.json"])
    verify_incomplete(batch, json.loads(records) if isinstance(records, bytes) else records)
    comparison = [name for name in files if name.startswith(root + "comparison/")]
    assert comparison == [root + "comparison/s1-xtb-batch.csv"]
    rows = list(csv.DictReader(client.request(files[comparison[0]]).decode("utf-8-sig").splitlines()))
    assert len(rows) == 3 and all(not r["relative_kj_mol"] and not r["energy_rank"] for r in rows)
    assert not rows[1]["energy_eh"] and not rows[1]["max_force_eh_bohr"]
    assert root + "output/s1-xtb-f02-raw.json" not in files
    export = client.request(path + "/export", {})
    with ZipFile(io.BytesIO(client.request(export["url"]))) as archive:
        assert archive.testzip() is None
        verify_incomplete(batch, json.loads(archive.read(root + "records/frames.json")))
        assert [n for n in archive.namelist() if n.startswith(root + "comparison/")] == comparison
        for name in ("report.md", "report.html"):
            assert "不给出最低帧" in archive.read(name).decode()
    print("Deliberate frame 2 launch failure: successful records retained, no overall ranking")
    return project
