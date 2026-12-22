"""Three real single points for the packaged water dimer. No external inputs."""

import math
from hashlib import sha256

import xtb_batch

PLAN = "xtb-gfn2"
SCAN = {"anchor_a": 1, "anchor_b": 4, "start_angstrom": 2.6, "stop_angstrom": 3.2, "count": 3}
# O–O distance (Å), total energy (Eh) and max force (Eh/bohr).
# Independent direct tblite 0.8.0 single points, accuracy 1e-4. See README.
REFERENCE = (
    (2.6, -10.144397249711, 0.015659609930),
    (2.9, -10.147310982003, 0.008886925883),
    (3.2, -10.146535965506, 0.008344909303),
)


def check_geometry(view, original):
    """This example has O1 at the origin and O4 on the positive x-axis."""
    (atoms,) = xtb_batch.coordinates(original)
    assert [a[0] for a in atoms] == ["O", "H", "H"] * 2
    assert atoms[0][1:] == (0, 0, 0) and atoms[3][1:] == (2.9, 0, 0)
    assert view["scan"] == SCAN and abs(view["initial_distance_angstrom"] - 2.9) < 1e-9
    frames = view["preview_frames"]
    assert view["source_sha256"] == sha256(original.encode()).hexdigest()
    assert view["sha256"] == sha256("".join(frames).encode()).hexdigest()
    for text, measured, (target, _, _) in zip(
        frames, view["distances_angstrom"], REFERENCE, strict=True
    ):
        (frame,) = xtb_batch.coordinates(text)
        distance = math.dist(frame[0][1:], frame[3][1:])
        assert abs(distance - target) < 1e-9 and abs(distance - measured) < 1e-9
        for i, (point, (element, x, y, z)) in enumerate(zip(frame, atoms, strict=True)):
            delta = 0 if i < 3 else target - 2.9
            assert point[0] == element and math.dist(point[1:], (x + delta, y, z)) < 1e-9


def check_points(batch):
    assert batch["complete"] and batch["status"] == "success"
    assert batch["frame_count"] == batch["success_count"] == 3 and batch["lowest_frame"] == 2
    minimum = min(e for _, e, _ in REFERENCE)
    for point, distance, (target, energy, force) in zip(
        batch["frames"], batch["distances_angstrom"], REFERENCE, strict=True
    ):
        assert abs(point["distance_angstrom"] - target) < 1e-9
        assert point["distance_angstrom"] == distance
        assert abs(point["energy_eh"] - energy) < 1e-6
        assert abs(point["max_force_eh_bohr"] - force) < 1e-5
        delta = (energy - minimum) * xtb_batch.KJ_PER_MOL_PER_EH
        assert abs(point["relative_kj_mol"] - delta) < 0.006
    print(
        "Water dimer O-O (A), relative total energies (kJ/mol):",
        [(p["distance_angstrom"], round(p["relative_kj_mol"], 6)) for p in batch["frames"]],
    )


def exercise(client, wait_job):
    request = client.request
    example = next(ex for ex in client.state["examples"] if ex["name"] == "水二聚体距离序列")
    assert example["systems"][0]["text"] == client.state["examples"][0]["systems"][0]["text"]
    project = request(
        "/api/projects", {k: example[k] for k in ("name", "direction", "solvent", "systems")}
    )
    path = "/api/projects/" + project["id"]
    selected = request(path + "/select", {"plan_id": PLAN})
    (system,) = selected["systems"]
    assert system["fragments"] == [[1, 2, 3], [4, 5, 6]]
    preview, run = path + "/xtb/preview", path + "/xtb/run"
    args = {"plan_id": PLAN, "source": "distance", "scan": SCAN}
    for change in ({"anchor_a": 4, "anchor_b": 1}, {"start_angstrom": 1.0}, {"count": 9}):
        request(preview, dict(args, scan={**SCAN, **change}), expected=422)
    request(preview, dict(args, text=system["text"]), expected=422)
    request(preview, dict(args, fragments=system["fragments"]), expected=422)
    request(preview, dict(args, source="xyz", text=system["text"]), expected=422)
    view = request(preview, args)
    assert view["fragments"] == system["fragments"]
    assert view["plan_id"] == PLAN and view["source"] == "distance" and view["source_run_id"] is None
    assert view["ready"] is client.state["capabilities"]["xtb"]["available"]
    assert view["atom_count"] == 6 and view["total_atoms"] == 18
    assert view["available_count"] == view["frame_count"] == 3 and view["indices"] == [1, 2, 3]
    assert view["charge"] == 0 and view["multiplicity"] == 1 and view["timeout"] == 600
    assert view["method"] == "GFN2-xTB" and view["assumptions"]
    check_geometry(view, system["text"])
    request(run, dict(args, preview_id=view["preview_id"], consent=False), expected=403)
    journal = request(
        path + "/literature/preview",
        {"plan_id": PLAN, "sources": ["crossref"], "terms": ["water"], "journal_issn": "2041-1723"},
    )
    request(run, dict(args, preview_id=journal["preview_id"], consent=True), expected=409)
    changed = dict(args, scan=dict(SCAN, stop_angstrom=3.4))
    request(
        run, dict(changed, preview_id=request(preview, args)["preview_id"], consent=True), expected=409
    )
    assert request(path) == selected
    approved = dict(args, preview_id=request(preview, args)["preview_id"], consent=True)
    if not view["ready"]:
        request(run, approved, expected=409)
        assert request(path) == selected
        print("Distance preview, rigid translation, changed range and disabled engine gates OK")
        return selected, view
    result = wait_job(client, selected, "xtb-batch", request(run, approved))
    request(run, approved, expected=409)
    assert request(path) == result
    for key in ("systems", "structures", "plans", "selected_plan_id", "literature", "search_history"):
        assert result[key] == selected[key]
    (batch,) = result["results"]
    assert batch["engine"] == batch["source"] == "xtb-batch" and batch["batch_source"] == "distance"
    assert batch["plan_id"] == batch["calculation_plan_id"] == PLAN and batch["source_run_id"] is None
    assert batch["atom_count"] == 6 and batch["charge"] == 0 and batch["multiplicity"] == 1
    assert batch["input_sha256"] == view["sha256"] and batch["indices"] == view["indices"]
    check_points(batch)
    return result, view


def restored(client, sampled, archive_for):
    project, view = sampled
    path = "/api/projects/" + project["id"]
    assert client.request(path) == project and not client.state["capabilities"]["xtb"]["available"]
    if not view["ready"]:
        assert not project["results"]
        return
    (batch,) = project["results"]
    with archive_for(client, project) as archive:
        xtb_batch.check_archive(client, archive, project, distance_preview=view)
        assert archive.read("source/s1.xyz").decode() == project["systems"][0]["text"]
        for name in ("report.md", "report.html"):
            report = archive.read(name).decode()
            assert "距离" in report and "片段" in report
    # Reconstruct the selected frame from persisted scan inputs without launching an engine.
    args = {"plan_id": PLAN, "source": "batch", "source_run_id": batch["run_id"], "frame_index": 3}
    start = client.request(path + "/xtb/relax/preview", args)
    assert not start["ready"] and start["xyz"] == view["preview_frames"][2]
    assert start["sha256"] == batch["frames"][2]["frame_sha256"]
    assert start["source_sha256"] == view["sha256"] and start["source_run_id"] == batch["run_id"]
    assert client.request(path) == project
    print("Distance batch provenance, full archive and relaxation preview after restart OK")
