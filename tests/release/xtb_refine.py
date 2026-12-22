"""v0.6 portable release checks for precision, continuation and reusing verified results."""

import csv
import json
import math
from hashlib import sha256

import xtb_frequencies as frequencies
from xtb_batch import coordinates
from xtb_relax import PLAN, verify_trajectory

# (electronic accuracy, maximum force in Eh/bohr, default accepted-step budget)
STANDARD = (0.1, 5e-4, 80)
TIGHT = (1e-4, 1e-5, 200)


def profile(record, precision, *, legacy=False):
    assert precision in ("standard", "tight")
    accuracy, threshold, steps = STANDARD if precision == "standard" else TIGHT
    if legacy:
        assert precision == "standard" and "precision" not in record and "accuracy" not in record
    else:
        assert record["precision"] == precision and record["accuracy"] == accuracy
    assert record["force_threshold_eh_bohr"] == threshold
    assert record["max_steps"] == steps and record["max_evaluations"] == 2 * steps + 1


def continued(row):
    return {"plan_id": PLAN, "source": "relaxed", "source_run_id": row["run_id"], "precision": "tight"}


def check_preview(client, project):
    path = "/api/projects/" + project["id"]
    preview, run = path + "/xtb/relax/preview", path + "/xtb/relax/run"
    request = client.request
    args = {"plan_id": PLAN, "source": "structure"}
    standard = request(preview, args)
    profile(standard, "standard")
    tight = dict(args, precision="tight")
    view = request(preview, tight)
    profile(view, "tight")
    assert view["xyz"] == standard["xyz"] and view["sha256"] == standard["sha256"]
    assert view["ready"] is client.state["capabilities"]["xtb"]["available"]
    assert request(preview, dict(tight, max_steps=240))["max_evaluations"] == 481
    for extra in (
        {"max_steps": 241},
        {"accuracy": 0.1},
        {"force_threshold_eh_bohr": 0.1},
        {"max_evaluations": 1},
        {"precision": "other"},
    ):
        request(preview, {**tight, **extra}, expected=422)
    request(run, dict(tight, preview_id=view["preview_id"], consent=False), expected=403)
    # Same structure and budget, different precision: a fresh authorization is required.
    changed = dict(tight, max_steps=80, preview_id=standard["preview_id"], consent=True)
    request(run, changed, expected=409)
    if view["ready"]:
        failed = project["results"][-1]
        assert failed["termination"] == "step_limit" and not failed["geometry_converged"]
        request(preview, continued(failed), expected=409)
    else:
        request(
            run,
            dict(tight, preview_id=request(preview, tight)["preview_id"], consent=True),
            expected=409,
        )
    assert request(path) == project
    print("Tight defaults, precision binding, bounds and failed-source or missing-engine gates OK")


def exercise(client, project, wait_job):
    """Continue the CO2 standard geometry even though its frequency calculation is more recent."""
    path = "/api/projects/" + project["id"]
    preview, run = path + "/xtb/relax/preview", path + "/xtb/relax/run"
    request = client.request
    parent, spectrum = project["results"]
    assert parent["atom_count"] == 3 and spectrum["linear"] and parent["geometry_converged"]
    assert spectrum["source_run_id"] == parent["run_id"]
    args = continued(parent)
    request(preview, dict(args, precision="standard"), expected=422)
    request(preview, dict(args, frame_index=1), expected=422)
    request(preview, continued(spectrum), expected=409)
    view = request(preview, args)
    profile(view, "tight")
    assert view["source_run_id"] == parent["run_id"] and view["source"] == "relaxed"
    assert view["source_index"] is view["frame_index"] is None and view["ready"]
    assert view["sha256"] == view["source_sha256"] == parent["relaxed_sha256"]
    assert sha256(view["xyz"].encode()).hexdigest() == view["sha256"]
    request(run, dict(args, max_steps=199, preview_id=view["preview_id"], consent=True), expected=409)
    assert request(path) == project
    approved = dict(args, preview_id=request(preview, args)["preview_id"], consent=True)
    updated = wait_job(client, project, "xtb-relax", request(run, approved))
    request(run, approved, expected=409)
    for field in (
        "systems",
        "structures",
        "plans",
        "selected_plan_id",
        "literature",
        "search_history",
        "curated",
        "selected_bibliography_ids",
        "selected_literature_ids",
    ):
        assert updated[field] == project[field]
    assert updated["results"][:-1] == project["results"]
    assert all(f in updated["files"] for f in project["files"])
    row = updated["results"][-1]
    profile(row, "tight")
    assert row["start_source"] == "relaxed" and row["source_run_id"] == parent["run_id"]
    assert row["source_sha256"] == row["start_sha256"] == parent["relaxed_sha256"]
    assert row["max_force_eh_bohr"] <= TIGHT[1] < parent["max_force_eh_bohr"] <= STANDARD[1]
    request(preview, continued(row), expected=409)
    assert request(path) == updated
    return frequencies.run(client, updated, row, wait_job)


def trajectory(archive, row, precision, *, legacy=False):
    rid = row["run_id"]

    def read(name):
        return archive.read(f"results/{rid}/xtb-relax/{name}")

    snapshot = json.loads(read("input/snapshot.json"))
    view = snapshot["preview"]
    raw = json.loads(read("records/relaxation.json"))
    for record in (view, row, raw):
        profile(record, precision, legacy=legacy)
    assert snapshot["run_id"] == rid and "preview_id" not in view
    assert row["start_source"] == view["source"] and row["source_run_id"] == view["source_run_id"]
    assert row["source_sha256"] == view["source_sha256"]
    assert row["source_index"] is row["frame_index"] is None
    start = read("input/start.xyz")
    assert start.decode() == view["xyz"] == raw["trajectory"][0]["xyz"]
    assert start == read("analysis/initial.xyz")
    data = read("output/s1-xtb-relax-job.json")
    job = json.loads(data)
    log = read("output/s1-xtb-relax.out")
    events = [json.loads(line) for line in log.splitlines()]
    assert events[0]["input_sha256"] == sha256(data).hexdigest() == raw["input_sha256"]
    assert sha256(log).hexdigest() == raw["output_sha256"]
    assert events[0]["versions"]["tblite"] == "0.8.0"
    if precision == "tight":
        profile(events[0], precision)
    assert job["accuracy"] == (STANDARD[0] if legacy else row["accuracy"])
    assert job.get("precision", "standard") == precision
    assert job["optimizer"]["max_force_eh_bohr"] == row["force_threshold_eh_bohr"]
    assert job["max_steps"] == row["max_steps"] and job["max_evaluations"] == row["max_evaluations"]
    assert job["timeout_s"] == row["timeout"] == view["timeout"] == 600
    assert job["charge"] == row["charge"] == 0 and job["multiplicity"] == row["multiplicity"] == 1
    assert job["start_sha256"] == row["start_sha256"] == view["sha256"] == sha256(start).hexdigest()
    (initial,) = coordinates(start.decode())
    assert initial == [(s, *v) for s, v in zip(job["elements"], job["positions_angstrom"], strict=True)]
    assert job["elements"] == ["O", "C", "O"] and job["medium"] == "gas"
    verify_trajectory(row, raw, events, initial, True, row["force_threshold_eh_bohr"])
    table = csv.DictReader(read("analysis/trajectory.csv").decode("utf-8-sig").splitlines())
    for item, point in zip(table, raw["trajectory"], strict=True):
        assert int(item["step"]) == point["step"]
        assert float(item["max_force_eh_bohr"]) == point["max_force_eh_bohr"]
        assert item["xyz_sha256"] == sha256(point["xyz"].encode()).hexdigest()
        if not legacy:
            assert item["precision"] == precision
            for key in (
                "accuracy",
                "force_threshold_eh_bohr",
                "max_steps",
                "max_evaluations",
                "evaluations",
            ):
                assert float(item[key]) == row[key]
    last = read("analysis/relaxed.xyz")
    assert last.decode() == raw["trajectory"][-1]["xyz"]
    assert sha256(last).hexdigest() == row["relaxed_sha256"]
    return start, last


def restored(client, project, archive_for, recompute, *, legacy=False):
    path = "/api/projects/" + project["id"]
    assert client.request(path) == project and not client.state["capabilities"]["xtb"]["available"]
    parent, first, child, second = project["results"]
    assert len({r["run_id"] for r in project["results"]}) == 4
    with archive_for(client, project) as archive:
        manifest = json.loads(archive.read("manifest.json"))
        assert manifest["xtb_relax_count"] == 2
        assert manifest["xtb_tight_count"] == manifest["xtb_refinement_count"] == 1
        start, midpoint = trajectory(archive, parent, "standard", legacy=legacy)
        refined, last = trajectory(archive, child, "tight")
        original = archive.read("source/s1.xyz")
        assert original.decode() == project["systems"][0]["text"]
        assert parent["start_source"] == "structure" and parent["source_run_id"] is None
        assert sha256(original).hexdigest() == parent["source_sha256"]
        assert coordinates(original.decode()) == coordinates(start.decode())
        assert midpoint == refined and last != midpoint
        # Independent symmetric stretch scan with tblite 0.8.0, GFN2-xTB (see README).
        (frame,) = coordinates(last.decode())
        for oxygen in (frame[0], frame[2]):
            assert abs(math.dist(oxygen[1:], frame[1][1:]) - 1.14365132) < 2e-5
        for source, spectrum, xyz in ((parent, first, midpoint), (child, second, last)):
            assert spectrum["source_run_id"] == source["run_id"]
            assert spectrum["geometry_sha256"] == source["relaxed_sha256"]
            if not legacy or source is child:
                assert spectrum["source_precision"] == source["precision"]
                assert spectrum["source_force_threshold_eh_bohr"] == source["force_threshold_eh_bohr"]
                assert spectrum["force_threshold_eh_bohr"] == STANDARD[1]
            args = {"plan_id": PLAN, "run_id": source["run_id"]}
            draft = client.request(path + "/xtb/relax/structure", args)
            assert draft["xyz"].encode() == xyz and draft["sha256"] == spectrum["geometry_sha256"]
        for name in ("report.md", "report.html"):
            text = archive.read(name).decode()
            for row in (parent, child):
                assert f"{row['steps']} / {row['max_steps']}" in text
                assert f"{row['evaluations']} / {row['max_evaluations']}" in text
                assert f"{row['force_threshold_eh_bohr']:.5f} Eh/bohr" in text
            assert "标准" in text and "精细" in text
        frequencies.check_spectra(client, project, archive, recompute, [first, second])
    preview = path + "/xtb/relax/preview"
    assert not client.request(preview, continued(parent))["ready"]
    client.request(preview, continued(child), expected=409)
    print("CO2 standard and tight trajectories, single-level continuation and both spectra restored")
