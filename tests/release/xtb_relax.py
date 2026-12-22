"""Native v0.4 release checks using the packaged 24-atom diglyme–Li(+) example."""

import csv
import json
import math
from hashlib import sha256

from xtb_batch import GLYME, KJ_PER_MOL_PER_EH, coordinates

LIMIT = 0.0005  # maximum atomic force norm, Eh/bohr
PLAN = "xtb-gfn2"


def reject_partial(client, failed):
    """A successful first point does not qualify a partially failed source batch."""
    path = "/api/projects/" + failed["id"]
    source = failed["results"][-1]
    assert not source["complete"] and source["frames"][0]["status"] == "success"
    args = {"plan_id": PLAN, "source": "batch", "source_run_id": source["run_id"], "frame_index": 1}
    client.request(path + "/xtb/relax/preview", args, expected=409)
    assert client.request(path) == failed
    print("Partial batch rejected as a relaxation source")


def exercise(client, project, wait_job):
    ready = client.state["capabilities"]["xtb"]["available"]
    path = "/api/projects/" + project["id"]
    endpoint = path + "/xtb/relax"
    request = client.request
    original = {"plan_id": PLAN, "source": "structure", "max_steps": 120}
    request(endpoint + "/preview", dict(original, max_steps=121), expected=422)
    request(endpoint + "/preview", dict(original, text="untrusted geometry"), expected=422)
    cases = [original]
    if ready:
        batch = project["results"][-1]
        cases.append(
            {
                "plan_id": PLAN,
                "source": "batch",
                "source_run_id": batch["run_id"],
                "frame_index": 2,
                "max_steps": 1,
            }
        )

    for args in cases:
        structure = args["source"] == "structure"
        start = project["systems"][0]["text"] if structure else client.state["xtb_batch_example"]
        source_hash = sha256(start.encode()).hexdigest() if structure else batch["input_sha256"]
        expected = coordinates(start)[args.get("frame_index", 1) - 1]

        def preview(args=args, source_hash=source_hash, expected=expected):
            view = request(endpoint + "/preview", args)
            assert view["ready"] is ready and view["method"] == "GFN2-xTB"
            assert all(view[k] == v for k, v in args.items())
            assert view["charge"] == view["multiplicity"] == 1 and view["atom_count"] == 24
            assert view["source_index"] == args.get("frame_index")
            assert view["force_threshold_eh_bohr"] == LIMIT and view["timeout"] == 600
            assert view["max_evaluations"] == args["max_steps"] * 2 + 1
            assert view["source_sha256"] == source_hash
            assert view["sha256"] == sha256(view["xyz"].encode()).hexdigest()
            assert coordinates(view["xyz"]) == [expected]
            return view

        run = endpoint + "/run"
        request(run, dict(args, preview_id=preview()["preview_id"], consent=False), expected=403)
        if not ready:
            request(run, dict(args, preview_id=preview()["preview_id"], consent=True), expected=409)
            assert request(path) == project
            print("Relaxation preview, consent and missing-engine gates OK")
            return project
        changed = dict(args, max_steps=80) if structure else dict(args, frame_index=1)
        request(run, dict(changed, preview_id=preview()["preview_id"], consent=True), expected=409)
        assert request(path) == project
        view = preview()
        approved = dict(args, preview_id=view["preview_id"], consent=True)
        job = request(run, approved)
        status = "success" if structure else "failed"
        updated = wait_job(client, project, "xtb-relax", job, expected=status)
        request(run, approved, expected=409)
        assert request(path) == updated
        for key in ("selected_plan_id", "plans", "literature", "systems", "structures"):
            assert updated[key] == project[key]
        assert updated["results"][:-1] == project["results"]
        assert all(item in updated["files"] for item in project["files"])
        row = updated["results"][-1]
        assert row["source"] == row["engine"] == row["calculation_plan_id"] == "xtb-relax"
        assert row["plan_id"] == PLAN and row["start_source"] == args["source"]
        for key in ("source_run_id", "frame_index", "source_index", "source_sha256", "max_steps"):
            assert row[key] == view[key]
        assert row["start_sha256"] == view["sha256"] and row["status"] == status
        project = updated
    return project


def verify_steps(result, raw, events, initial, converged):
    assert raw["atom_count"] == 24 and raw["charge"] == raw["multiplicity"] == 1
    assert raw["max_steps"] == (120 if converged else 1)
    delta = verify_trajectory(result, raw, events, initial, converged, LIMIT)
    first, last = raw["trajectory"][0], raw["trajectory"][-1]
    energy, peak = GLYME[0 if converged else 1]
    assert abs(first["energy_eh"] - energy) < 1e-6 and abs(first["max_force_eh_bohr"] - peak) < 1e-5
    if converged:
        assert -40 < delta < -30 and last["max_force_eh_bohr"] < first["max_force_eh_bohr"]


def verify_trajectory(result, raw, events, initial, converged, limit):
    """Compare the accepted steps and stopping condition with the worker's actual gradients."""
    for key in (
        "status",
        "method",
        "charge",
        "multiplicity",
        "atom_count",
        "optimizer",
        "termination",
        "steps",
        "evaluations",
        "max_steps",
        "max_evaluations",
        "geometry_converged",
        "electronic_converged",
        "force_threshold_eh_bohr",
    ):
        assert result[key] == raw[key], key
    assert raw["method"] == "GFN2-xTB" and raw["optimizer"] == "L-BFGS"
    assert raw["atom_count"] == len(initial)
    assert raw["force_threshold_eh_bohr"] == limit
    assert raw["geometry_converged"] is converged and raw["electronic_converged"] is True
    assert raw["status"] == ("success" if converged else "failed")
    assert raw["termination"] == events[-1]["reason"] == ("converged" if converged else "step_limit")
    assert raw["max_evaluations"] == 2 * raw["max_steps"] + 1
    points = raw["trajectory"]
    assert 1 <= raw["steps"] == len(points) - 1 == events[-1]["steps"] <= raw["max_steps"]
    assert len(points) <= raw["evaluations"] == events[-1]["evaluations"] <= raw["max_evaluations"]
    assert raw["evaluations"] == sum(e["event"] == "evaluate" for e in events)
    accepted = [e for e in events if e["event"] == "step"]
    for i, (point, history, event) in enumerate(zip(points, result["history"], accepted, strict=True)):
        assert point["step"] == history["step"] == event["step"] == i
        forces = point["force_vectors_au"]
        assert len(forces) == len(initial) and all(
            len(v) == 3 and all(map(math.isfinite, v)) for v in forces
        )
        assert forces == [[-x for x in v] for v in event["gradient_eh_bohr"]]
        peak = max(math.hypot(*v) for v in forces)
        assert abs(peak - point["max_force_eh_bohr"]) < 1e-10
        assert (peak <= limit) == (converged and i == raw["steps"])
        for key in ("energy_eh", "max_force_eh_bohr"):
            assert (
                math.isfinite(point[key])
                and point[key] == history[key]
                and abs(point[key] - event[key]) < 1e-12
            )
        if i:
            assert point["energy_eh"] < points[i - 1]["energy_eh"]
        (frame,) = coordinates(point["xyz"])
        for atom, source, xyz in zip(frame, initial, event["positions_angstrom"], strict=True):
            assert atom[0] == source[0] and math.dist(atom[1:], xyz) < 1e-7
    first, last = points[0], points[-1]
    assert result["initial_energy_eh"] == first["energy_eh"]
    assert result["initial_max_force_eh_bohr"] == first["max_force_eh_bohr"]
    assert result["final_energy_eh"] == last["energy_eh"]
    assert result["max_force_eh_bohr"] == last["max_force_eh_bohr"]
    delta = (last["energy_eh"] - first["energy_eh"]) * KJ_PER_MOL_PER_EH
    assert abs(result["delta_kj_mol"] - delta) < 1e-4
    print(
        f"Relaxation {raw['termination']}: {raw['steps']} steps / {raw['evaluations']} evaluations, "
        f"{first['energy_eh']:.10f} -> {last['energy_eh']:.10f} Eh ({delta:.6f} kJ/mol), "
        f"max force {first['max_force_eh_bohr']:.8f} -> {last['max_force_eh_bohr']:.8f} Eh/bohr"
    )
    return delta


def check_archive(client, archive, project):
    path = "/api/projects/" + project["id"]
    endpoint = path + "/xtb/relax/structure"
    original = project["systems"][0]["text"]
    assert archive.read("source/s1.xyz").decode() == original
    for converged, row in zip((True, False), project["results"][2:], strict=True):
        rid = row["run_id"]
        root = f"results/{rid}/xtb-relax/"
        files = [f for f in project["files"] if f.get("run_id") == rid]
        assert files and all(f["path"].startswith(root) for f in files)
        for item in files:
            data = archive.read(item["path"])
            assert sha256(data).hexdigest() == item["sha256"] and data == client.request(item["url"])

        def read(name, root=root):
            return archive.read(root + name)

        snapshot = json.loads(read("input/snapshot.json"))
        view = snapshot["preview"]
        assert snapshot["run_id"] == rid and snapshot["plan"]["id"] == "xtb-relax"
        assert "preview_id" not in view and view["source_sha256"] == row["source_sha256"]
        start = read("input/start.xyz")
        assert start.decode() == view["xyz"] and start == read("analysis/initial.xyz")
        assert sha256(start).hexdigest() == view["sha256"] == row["start_sha256"]
        (initial,) = coordinates(start.decode())
        if converged:
            assert initial == coordinates(original)[0]
        else:
            batch = project["results"][1]
            assert row["source_run_id"] == batch["run_id"]
            assert row["start_sha256"] == batch["frames"][1]["frame_sha256"]
        record = json.loads(read("records/relaxation.json"))
        job = read("output/s1-xtb-relax-job.json")
        params = json.loads(job)
        assert params["charge"] == params["multiplicity"] == 1 and params["medium"] == "gas"
        assert (
            params["max_steps"] == row["max_steps"]
            and params["max_evaluations"] == row["max_evaluations"]
        )
        assert initial == [
            (s, *xyz) for s, xyz in zip(params["elements"], params["positions_angstrom"], strict=True)
        ]
        log = read("output/s1-xtb-relax.out")
        events = [json.loads(line) for line in log.splitlines()]
        assert events[0]["versions"]["tblite"] == "0.8.0"
        assert events[0]["input_sha256"] == sha256(job).hexdigest() == record["input_sha256"]
        assert sha256(log).hexdigest() == record["output_sha256"]
        verify_steps(row, record, events, initial, converged)
        points = record["trajectory"]
        assert start.decode() == points[0]["xyz"]
        trajectory = coordinates(read("analysis/trajectory.xyz").decode())
        table = csv.DictReader(read("analysis/trajectory.csv").decode("utf-8-sig").splitlines())
        for xyz, values, point in zip(trajectory, table, points, strict=True):
            assert xyz == coordinates(point["xyz"])[0]
            for key in ("step", "energy_eh", "max_force_eh_bohr"):
                assert float(values[key]) == point[key]
            delta = (point["energy_eh"] - points[0]["energy_eh"]) * KJ_PER_MOL_PER_EH
            assert abs(float(values["delta_kj_mol"]) - delta) < 1e-4
            assert values["termination"] == row["termination"]
            assert values["run_status"] == row["status"]
            assert values["xyz_sha256"] == sha256(point["xyz"].encode()).hexdigest()
        for stem in ("s1-relaxation", "s1-relaxation-geometry"):
            chart = "analysis/" + stem
            assert read(chart + ".png").startswith(b"\x89PNG\r\n\x1a\n") and b"<svg" in read(
                chart + ".svg"
            )
            assert any(f["path"] == root + chart + ".png" and f["analysis"] for f in project["figures"])
        for name in ("report.html", "report.md"):
            text = archive.read(name).decode()
            assert "松弛" in text and "未收敛" in text and root + "analysis/s1-relaxation.png" in text

        args = {"plan_id": PLAN, "run_id": rid}
        last = points[-1]["xyz"]
        if converged:
            draft = client.request(endpoint, args)
            assert draft["xyz"] == last == read("analysis/relaxed.xyz").decode()
            assert draft["sha256"] == row["relaxed_sha256"] == sha256(last.encode()).hexdigest()
            (system,) = draft["project"]["systems"]
            assert system["charge"] == system["multiplicity"] == 1
            assert system["format"] == "xyz" and system["text"].strip() == last.strip()
        else:
            assert root + "analysis/relaxed.xyz" not in archive.namelist()
            assert not row.get("relaxed_sha256") and read("analysis/last.xyz").decode() == last
            client.request(endpoint, args, expected=409)
    assert client.request(path) == project
    print("Both trajectories, charts, retained original and converged-only reuse after restart OK")
