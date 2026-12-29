"""Offline v0.9 measurements in a shipped build, using the four manually displaced frames."""

import csv
import io
import json
import math
from hashlib import sha256


def exercise(client):
    example = next(x for x in client.state["examples"] if x["name"] == "水二聚体")
    sample = client.state["trajectory_example"]
    measurements = sample["measurements"]
    assert [x["atoms"] for x in measurements] == [[1, 4], [2, 1, 3], [3, 1, 4, 5]]
    payload = {k: example[k] for k in ("name", "direction", "solvent", "systems")}
    request = client.request
    project = request("/api/projects", payload)
    path = "/api/projects/" + project["id"]
    plan = request(path + "/select", {"plan_id": "pbe0-svp"})
    route = path + "/trajectory"
    body = {"text": sample["text"], "system_id": sample["system_id"]}
    old = request(route, body)
    assert "measurements" not in old["results"][0]
    body["measurements"] = [*measurements, {"atoms": [1, 2, 4, 5]}]
    request(route, dict(body, plan_id="xtb-gfn2"), expected=409)
    request(route, dict(body, measurements=[{"atoms": [0, 4]}]), expected=422)
    assert request(path) == old
    updated = request(route, dict(body, plan_id=plan["selected_plan_id"]))
    first, measured = updated["results"]
    assert first == old["results"][0] and measured["run_id"] != first["run_id"]
    assert measured["engine"] == measured["source"] == "trajectory"
    assert measured["status"] == "success" and measured["frame_count"] == 4
    distance, angle, planar, undefined = measured["measurements"]
    assert distance["label"] == "O1–O4" and distance["unit"] == "Å"
    for value, expected in zip(distance["series"], [2.90, 2.98, 3.10, 3.22], strict=True):
        assert math.isclose(value, expected, abs_tol=1e-10)
    assert all(math.isclose(v, 104.45720818, abs_tol=1e-7) for v in angle["series"])
    assert angle["unit"] == planar["unit"] == "°"
    assert planar["series"] == [0.0] * 4 and planar["mean"] is None
    assert undefined["undefined_count"] == 4 and undefined["series"] == [None] * 4
    return updated


def restored(client, project, archive_for):
    assert client.request("/api/projects/" + project["id"]) == project
    row = project["results"][1]
    folder = f"results/{row['run_id']}/trajectory/"
    stem = folder + "s1-trajectory-measurements"
    with archive_for(client, project) as z:
        raw = z.read(folder + "trajectory.xyz")
        assert raw == client.state["trajectory_example"]["text"].encode()
        assert row["trajectory_sha256"] == sha256(raw).hexdigest()
        manifest = json.loads(z.read("manifest.json"))
        assert manifest["trajectory_count"] == 2 and manifest["trajectory_measurement_count"] == 4
        table = list(csv.DictReader(io.StringIO(z.read(stem + ".csv").decode("utf-8-sig"))))
        assert len(table) == 16
        for i, cell in enumerate(table):
            frame, index = divmod(i, 4)
            value = row["measurements"][index]["series"][frame]
            assert (int(cell["frame"]), int(cell["measurement"])) == (frame + 1, index + 1)
            if value is None:
                assert cell["value"] == "" and cell["defined"] == "0"
            else:
                assert float(cell["value"]) == value and cell["defined"] == "1"
        for prefix in (stem, stem + "-2"):
            assert z.read(prefix + ".png").startswith(b"\x89PNG")
            assert b"<svg" in z.read(prefix + ".svg")
        for name in ("report.html", "report.md"):
            doc = z.read(name).decode()
            assert all(t in doc for t in ["O1–O4", "全未定义", stem + ".csv", stem + ".png"])
    print("Offline XYZ measurement selection, undefined torsion, restart and export OK")


def sample(client, wait_job):
    """v0.10 retains the old demo and selects raw, non-aligned frames from a separate run."""
    example = next(p for p in client.state["examples"] if p["name"] == "二甘醇二甲醚与锂离子")
    request = client.request
    p = request("/api/projects", {k: example[k] for k in ("name", "direction", "solvent", "systems")})
    path = "/api/projects/" + p["id"]
    plan = {"plan_id": "xtb-gfn2"}
    request(path + "/select", plan)
    demo = client.state["xtb_trajectory_example"]
    assert demo["text"] == client.state["xtb_batch_example"]
    p = request(path + "/trajectory", {k: demo[k] for k in ("text", "measurements", "system_id")})
    (source,) = p["results"]
    indices = [3, 1, 2]
    args = dict(plan, source="trajectory", source_run_id=source["run_id"], indices=indices)
    preview = path + "/xtb/preview"
    request(preview, dict(args, text=demo["text"]), expected=422)
    request(preview, dict(args, indices=[2, 2]), expected=422)
    view = request(preview, args)
    assert view["indices"] == indices and view["source_run_id"] == source["run_id"]
    assert view["source_sha256"] == sha256(demo["text"].encode()).hexdigest()
    assert view["origin_sha256"] == source["origin_sha256"]
    assert view["sha256"] == sha256("".join(view["preview_frames"]).encode()).hexdigest()
    assert view["total_atoms"] == 72 and view["timeout"] == 600
    assert view["ready"] is client.state["capabilities"]["xtb"]["available"]
    assert [m["atoms"] for m in view["selected_measurements"]] == [[24, 2], [24, 5], [24, 8]]
    raw = demo["text"].splitlines()
    for j, original in enumerate(indices):
        xyz = view["preview_frames"][j].splitlines()
        assert len(xyz) == 26
        points = []
        for i, line in enumerate(xyz[2:]):
            atom = raw[(original - 1) * 26 + 2 + i].split()
            points.append(list(map(float, atom[1:])))
            assert line.split()[0] == atom[0] and list(map(float, line.split()[1:])) == points[-1]
        for m in view["selected_measurements"]:
            assert math.isclose(
                m["series"][j], math.dist(points[23], points[m["atoms"][1] - 1]), abs_tol=1e-10
            )
    run = path + "/xtb/run"
    request(run, dict(args, preview_id=view["preview_id"], consent=False), expected=403)
    request(
        run,
        dict(args, preview_id=request(preview, args)["preview_id"], consent=True, indices=[1, 2, 3]),
        expected=409,
    )
    ticket = dict(args, preview_id=request(preview, args)["preview_id"], consent=True)
    if not view["ready"]:
        request(run, ticket, expected=409)
        assert request(path) == p
        print("Original trajectory order, preview and absent-engine guard OK")
        return p
    result = wait_job(client, p, "xtb-batch", request(run, ticket))
    request(run, ticket, expected=409)
    first, batch = result["results"]
    assert first == source and batch["complete"] and batch["lowest_frame"] == 2
    assert (
        batch["batch_source"] == "trajectory"
        and batch["selected_measurements"] == view["selected_measurements"]
    )
    from xtb_batch import GLYME

    for frame, idx in zip(batch["frames"], indices, strict=True):
        assert frame["source_index"] == idx
        assert math.isclose(frame["energy_eh"], GLYME[idx - 1][0], rel_tol=0, abs_tol=5e-6)
        assert math.isclose(frame["max_force_eh_bohr"], GLYME[idx - 1][1], rel_tol=0, abs_tol=5e-6)
    print("Real three-frame xTB in original trajectory order 3,1,2 OK")
    return result


def check_sample(client, p, archive_for):
    path = "/api/projects/" + p["id"]
    request = client.request
    assert request(path) == p
    with archive_for(client, p) as z:
        source = p["results"][0]
        assert (
            z.read(f"results/{source['run_id']}/trajectory/trajectory.xyz")
            == client.state["xtb_batch_example"].encode()
        )
        if len(p["results"]) == 1:
            return
        batch = p["results"][1]
        name = f"results/{batch['run_id']}/xtb-batch/records/trajectory-comparison.csv"
        rows = list(csv.DictReader(io.StringIO(z.read(name).decode())))
        assert [r["source_index"] for r in rows] == ["3", "1", "2"]
        for i, r in enumerate(rows):
            assert r["source_run_id"] == source["run_id"] and int(r["frame_index"]) == i + 1
            assert (
                float(r["m1_distance_Li24-O2_A"])
                == source["measurements"][0]["series"][int(r["source_index"]) - 1]
            )
            assert float(r["relative_kj_mol"]) == batch["frames"][i]["relative_kj_mol"]
        assert name.encode() in z.read("report.html") and name.encode() in z.read("report.md")
    args = {
        "plan_id": "xtb-gfn2",
        "source": "batch",
        "source_run_id": batch["run_id"],
        "frame_index": 2,
        "max_steps": 1,
    }
    start = request(path + "/xtb/relax/preview", args)
    assert start["source_index"] == 1 and start["ready"] is False
    message = request(path + "/assistant/preview", {"plan_id": "xtb-gfn2", "run_id": batch["run_id"]})
    summary = message["result_summary"]
    assert summary["batch_source"] == "trajectory" and message["evidence_ids"] == []
    assert not set(summary) & {"frames", "source_run_id", "indices", "selected_measurements", "xyz"}
    assert request(path) == p
    print(
        "Replayed raw trajectory source, CSV, summary-only preview and relaxation origin without engine"
    )


def check_li_draft(client, p):
    """Replay the installed build's trajectory after restart, without either CPU engine."""
    request = client.request
    path = "/api/projects/" + p["id"]
    prefix = path + "/xtb/li/"
    source = p["results"][0]
    args = {"plan_id": "xtb-gfn2", "run_id": source["run_id"]}
    request(prefix + "draft", dict(args, source_index=3), expected=409)
    request(prefix + "draft", dict(args, frame_index=1), expected=422)
    request(prefix + "preview", dict(args, pairs=[]), expected=422)
    if len(p["results"]) == 1:
        assert request(path) == p
        print("Li comparison refuses uncomputed trajectory and implicit frame selection OK")
        return
    batch = p["results"][1]
    args["run_id"] = batch["run_id"]
    for original, order in ((3, 1), (1, 2), (2, 3)):
        draft = request(prefix + "draft", dict(args, source_index=original))
        assert draft["source_run_id"] == source["run_id"]
        assert (draft["source_index"], draft["frame_index"]) == (original, order)
        assert draft["plan_id"] == "li-pbe0-svp"
        assert sha256(draft["xyz"].encode()).hexdigest() == batch["frames"][order - 1]["frame_sha256"]
        assert draft["project"]["systems"][0]["text"] == draft["xyz"]
    fresh = request("/api/projects", draft["project"])
    assert fresh["id"] != p["id"] and not fresh["selected_plan_id"]
    assert not fresh["results"] and not fresh["literature"]
    target = "/api/projects/" + fresh["id"]
    plan = {"plan_id": draft["plan_id"]}
    request(target + "/select", plan)
    preview = request(target + "/pyscf/li/preview", plan)
    assert preview["source_sha256"] == draft["sha256"] and not preview["ready"]
    request(prefix + "runs", dict(args, project_id=fresh["id"]), expected=409)
    assert request(path) == p
    print(
        "Original Li frame drafts 3,1,2 without engines, unchanged source and no inherited results OK"
    )


def check_neighbors(client, p):
    """v0.16 uses the original three synthetic frames even when a later batch exists."""
    from zipfile import ZipFile

    request = client.request
    path = "/api/projects/" + p["id"]
    base = path + "/neighbors/"
    demo = client.state["xtb_trajectory_example"]
    source = p["results"][0]
    selection = demo["neighbors"]
    assert selection == {
        "trajectory_sha256": sha256(demo["text"].encode()).hexdigest(),
        "center": 24,
        "element": "O",
        "cutoffs": [2.1, 2.3, 2.5],
    }
    args = {
        **selection,
        "run_id": source["run_id"],
        "system_id": "s1",
        "plan_id": p["selected_plan_id"],
    }
    request(base + "preview", dict(args, text=demo["text"]), expected=422)
    request(base + "preview", dict(args, cutoffs=[2.3, 2.1]), expected=422)
    request(base + "preview", dict(args, trajectory_sha256="a" * 64), expected=409)
    v = request(base + "preview", args)
    h = dict(args, preview_id=v["preview_id"])
    assert v["candidate_count"] == 3 and "_details" not in v
    assert [r["counts"] for r in v["frames"]] == [[2, 3, 3], [2, 2, 3], [0, 2, 3]]
    assert [r["nearest_atom"] for r in v["frames"]] == [8, 2, 8]
    assert [r["same_count_changes"] for r in v["summaries"]] == [1, 1, 0]
    a = request(base + "page", dict(h, section="atoms", offset=0))
    assert [r["occurrences"][0] for r in a["rows"]] == [2, 1, 1]
    f = request(base + "page", dict(h, section="frame", frame=1, offset=0))
    assert [r["atom"] for r in f["rows"]] == [8, 2, 5]
    assert f["rows"][1]["distance"] < 2.1 < f["rows"][2]["distance"]
    request(base + "download", dict(h, cutoffs=[2.3]), expected=409)
    raw = request(base + "download", h, filename="neighbors.zip")
    with ZipFile(io.BytesIO(raw)) as z:
        report = json.loads(z.read("neighbors.json"))
        assert report["frames"] == v["frames"] and report["summaries"] == v["summaries"]
        assert json.loads(z.read("source.json"))["trajectory_sha256"] == source["trajectory_sha256"]
        manifest = json.loads(z.read("manifest.json"))
        assert manifest["kind"] == "neighbors" and manifest["version"] == client.state["version"]
        assert sorted(manifest["files"]) == sorted(z.namelist())
        checks = z.read("SHA256SUMS").decode().splitlines()
        assert sorted(checks) == sorted(
            f"{sha256(z.read(n)).hexdigest()}  {n}" for n in z.namelist() if n != "SHA256SUMS"
        )
        for name in (
            "LICENSE",
            "NOTICE",
            "software/CITATION.cff",
            "software/MolWeave.ris",
            "software/MolWeave.enw",
        ):
            assert z.read(name)
        assert not any(n.endswith(".xyz") for n in z.namelist())
        assert all(v["preview_id"].encode() not in z.read(n) for n in z.namelist())
        rows = list(csv.DictReader(io.StringIO(z.read("members.csv").decode("utf-8-sig"))))
        assert len(rows) == 9
        assert [(r["frame"], r["atom"]) for r in rows if r["inside_1"] == "1"] == [
            ("1", "2"),
            ("1", "8"),
            ("2", "2"),
            ("2", "5"),
        ]
    assert request(path) == p
    print("Read-only distance neighbors, unrounded cutoffs, changed membership and ZIP checks OK")


def check_neighbor_structure(client, p):
    """Use only the original coordinates. Recheck on export without writing any project files."""
    path = "/api/projects/" + p["id"]
    base = path + "/neighbors/"
    route = base + "structure"
    demo = client.state["xtb_trajectory_example"]
    source = p["results"][0]
    request = client.request
    q = {
        **demo["neighbors"],
        "plan_id": p["selected_plan_id"],
        "system_id": source["system_id"],
        "run_id": source["run_id"],
    }
    h = dict(q, preview_id=request(base + "preview", q)["preview_id"])
    args = dict(h, cutoff_index=1, frame=2, focus_atom=5)
    before = request(base + "download", h, filename="neighbors.zip")
    request(route, dict(args, xyz=demo["text"]), expected=422)
    request(route, dict(args, frame=0), expected=422)
    request(route, dict(args, focus_atom=24), expected=422)
    request(route, dict(args, cutoff_index=4), expected=422)
    request(route, dict(args, cutoffs=[2.2]), expected=409)
    request(route, dict(args, trajectory_sha256="a" * 64), expected=409)
    raw = demo["text"].splitlines()

    def coordinates(frame, i):
        return [float(x) for x in raw[26 * (frame - 1) + 1 + i].split()[1:]]

    for n, statuses in enumerate(
        (
            {2: "initial", 5: "outside", 8: "initial"},
            {2: "retained", 5: "entered", 8: "left"},
            {2: "left", 5: "left", 8: "outside"},
        ),
        1,
    ):
        selected = dict(args, frame=n)
        view = request(route, selected)
        assert all(view[k] == value for k, value in selected.items())
        assert view == request(route, selected)
        assert view["center_xyz"] == coordinates(n, 24)
        assert view["count"] == (2 if n < 3 else 0) and view["omitted"] == 0
        assert {a["atom"]: a["status"] for a in view["atoms"]} == statuses
        if n == 1:
            assert view["previous_frame"] is view["entered"] is view["left"] is None
        for row in view["atoms"]:
            i = row["atom"]
            assert set(row) == {"atom", "xyz", "distance", "previous_distance", "status"}
            assert row["xyz"] == coordinates(n, i) and "previous_xyz" not in row
            expected = None if n == 1 else math.dist(coordinates(n - 1, 24), coordinates(n - 1, i))
            assert row["previous_distance"] == expected
            assert row["distance"] == math.dist(view["center_xyz"], row["xyz"])
    large = request(route, dict(args, cutoff_index=3))
    assert large["retained"] == 3 and large["left"] == large["entered"] == 0
    assert request(base + "download", h, filename="neighbors.zip") == before
    assert request(path) == p
    print("Original-frame neighbor structures, identity change, export recheck and unchanged ZIP OK")


def frame_child(client, project):
    """The unmeasured import, not the newer measured trajectory or a calculation."""
    request = client.request
    base = "/api/projects/" + project["id"]
    args = {
        "source": "trajectory",
        "system_id": "s1",
        "updated_at": project["updated_at"],
        "plan_id": project["selected_plan_id"],
        "source_run_id": project["results"][0]["run_id"],
        "frame": 4,
    }
    preview = request(base + "/frame/preview", args)
    assert preview["origin"]["sdf"] is None
    assert float(preview["xyz"].splitlines()[5].split()[1]) == 3.22
    assert request(base) == project
    payload = dict(
        args,
        name="水二聚体 · 原帧四",
        direction="氢键相互作用能",
        charge=0,
        multiplicity=1,
        xyz_sha256=sha256(preview["xyz"].encode("ascii")).hexdigest(),
        preview_id=preview["preview_id"],
        confirmed=True,
    )
    child = request(base + "/frame/project", payload)
    request(base + "/frame/project", payload, expected=409)
    assert not child["results"] and not child["selected_plan_id"] and not child["literature"]
    assert child["systems"][0]["text"] == preview["xyz"]
    assert child["frame_origin"]["source_run_id"] == args["source_run_id"]
    assert child["frame_origin"]["frame"] == 4
    path = "/api/projects/" + child["id"]
    selected = request(path + "/select", {"plan_id": "binding-wb97xd"})
    assert request(base) == project
    return selected


def check_frame_child(client, project, archive_for):
    assert client.request("/api/projects/" + project["id"]) == project
    origin = project["frame_origin"]
    with archive_for(client, project) as z:
        raw = z.read("structures/frame/selected.xyz")
        assert sha256(raw).hexdigest() == origin["xyz_sha256"]
        assert raw == z.read("source/s1.xyz")
        assert json.loads(z.read("structures/frame/origin.json")) == origin
        assert json.loads(z.read("manifest.json"))["frame_origin_sha256"] == origin["origin_sha256"]
        (job,) = [name for name in z.namelist() if name.endswith(".gjf")]
        assert b"3.220000" in z.read(job)
        assert all(
            origin["source_run_id"].encode() in z.read("report." + kind) for kind in ("html", "md")
        )
    print("Original XYZ frame 4, separate project, Gaussian input, receipt and restart OK")


def original_points(client, parent, run_job):
    """Only the explicit xTB release gate computes. Use two independent, identically named children."""
    request = client.request
    base = "/api/projects/" + parent["id"]
    source = {
        "source": "trajectory",
        "source_run_id": parent["results"][0]["run_id"],
        "system_id": "s1",
        "plan_id": parent["selected_plan_id"],
        "updated_at": parent["updated_at"],
    }
    assert request(base + "/frame/energies/list", source)["candidates"] == []
    points = {}
    if client.state["capabilities"]["xtb"]["available"]:
        for frame in (4, 2):
            q = dict(source, frame=frame)
            v = request(base + "/frame/preview", q)
            child = request(
                base + "/frame/project",
                dict(
                    q,
                    name="水二聚体 · 单点",
                    direction="GFN2-xTB 气相固定几何单点能",
                    charge=0,
                    multiplicity=1,
                    confirmed=True,
                    preview_id=v["preview_id"],
                    xyz_sha256=v["origin"]["xyz_sha256"],
                ),
            )
            plan = request("/api/projects/" + child["id"] + "/select", {"plan_id": "xtb-gfn2"})
            (r,) = run_job(client, plan, "xtb")["results"]
            points[frame] = (child["id"], r["run_id"], r["energy_eh"])
    return source, points


def check_points(client, parent, saved):
    """Fresh, unconfigured workbench. No dependency on an xTB batch or the original port."""
    from zipfile import ZipFile

    source, points = saved
    request = client.request
    base = "/api/projects/" + parent["id"]
    prefix = base + "/frame/energies/"
    assert request(base) == parent
    # Same physical points, different trajectory measurement run.
    other = dict(source, source_run_id=parent["results"][1]["run_id"])
    assert request(prefix + "list", other)["candidates"] == []
    candidates = request(prefix + "list", source)["candidates"]
    assert [c["frame"] for c in candidates] == sorted(points)
    if not points:
        print("Offline original-frame lookup with no computed children OK")
        return
    for c in candidates:
        assert (c["project_id"], c["run_id"]) == points[c["frame"]][:2]
        assert c["method"] == "xtb" and c["position"] is None
    picks = [{k: c[k] for k in ("project_id", "run_id", "sha256")} for c in candidates]
    request(prefix + "preview", dict(other, selections=picks), expected=409)
    q = dict(source, selections=picks)
    v = request(prefix + "preview", q)
    assert [r["frame"] for r in v["rows"]] == [2, 4]
    low = min(e[2] for e in points.values())
    for row in v["rows"]:
        value = points[row["frame"]][2]
        assert row["pbe0"] is None and row["xtb"]["energy_eh"] == value
        assert row["xtb"]["relative_kj_mol"] == (value - low) * 2625.49964
    body = dict(q, preview_id=v["preview_id"])
    request(prefix + "download", dict(body, selections=picks[:1]), expected=409)
    data = request(prefix + "download", body, filename="MolWeave-frame-energies.zip")
    with ZipFile(io.BytesIO(data)) as z:
        assert json.loads(z.read("energies.json"))["rows"] == v["rows"]
        assert len(z.read("energies.csv").decode("utf-8-sig").splitlines()) == 3
        for line in z.read("SHA256SUMS").decode().splitlines():
            digest, name = line.split("  ")
            assert sha256(z.read(name)).hexdigest() == digest
    if tuple(map(int, client.state["version"].split(".")[:2])) >= (0, 47):
        _check_point_geometry(client, prefix, body, v)
    assert request(base) == parent
    print("Two real xTB children, original-run isolation, engine-free restart and energy ZIP OK")


def _check_point_geometry(client, prefix, body, energy):
    """One selection, engine removed. Derive values only from frames 2 and 4."""
    from zipfile import ZipFile

    request = client.request
    path = prefix + "geometry"
    distances = request(path, dict(body, metric={"atoms": [1, 4]}))
    assert [r["values"] for r in distances["rows"]] == [[2.98], [3.22]]
    metric = {"center": 1, "element": "O", "cutoffs": [2.98, 3.22]}
    args = dict(body, metric=metric)
    view = request(path, args)
    assert view.pop("preview_id") == body["preview_id"]
    assert view.pop("expires_in") == 600
    download = dict(args, geometry_id=view.pop("geometry_id"))
    a, b = view["rows"]
    assert a["frame"] == 2 and a["values"] == [1, 1, 2.98]
    assert b["frame"] == 4 and b["values"] == [0, 1, 3.22]
    assert b["reference_frame"] == 2 and b["shells"][0]["left"] == [4]
    request(path + "/download", dict(download, metric={"atoms": [1, 4]}), expected=409)
    raw = request(path + "/download", download, filename="MolWeave-frame-geometry.zip")
    image = request(path + "/svg", dict(download, axis=2), filename="MolWeave-frame-geometry.svg")
    with ZipFile(io.BytesIO(raw)) as z:
        assert image == z.read("axis-2.svg") and image.startswith(b"<svg")
        assert json.loads(z.read("energies.json"))["rows"] == energy["rows"]
        assert json.loads(z.read("geometry.json")) == view
        assert len(z.read("geometry.csv").decode("utf-8-sig").splitlines()) == 7
        for line in z.read("SHA256SUMS").decode().splitlines():
            digest, name = line.split("  ")
            assert sha256(z.read(name)).hexdigest() == digest
    print("Original distances, inclusive cutoffs, selected-frame changes and geometry archive OK")


def periodic_rdf(client):
    """Exercise the standalone periodic analysis, including its actual download."""
    from zipfile import ZipFile

    prefix = "/api/periodic-rdf/"
    editor = "0a" * 16
    sample = client.request(prefix + "inspect", {"editor": editor, "example": True})
    assert sample["example"] and sample["source_sha256"] == sha256(sample["text"].encode()).hexdigest()
    body = {
        "editor": editor,
        "text": sample["text"],
        "source_sha256": sample["source_sha256"],
        "source_type": "example",
        "box": [8, 8, 8],
        "center": "Ar",
        "neighbor": "Ne",
        "radius": 4,
        "bins": 4,
        "confirmed": True,
    }
    view = client.request(prefix + "view", body)
    assert [r["count"] for r in view["rows"]] == [1, 2, 3, 1]
    assert [r["n"] for r in view["rows"]] == [0.25, 0.75, 1.5, 1.75]
    request = dict(body, preview_id=view["preview_id"], include_coordinates=True)
    client.request(prefix + "download", dict(request, bins=5), expected=409)
    data = client.request(prefix + "download", request, filename="MolWeave-periodic-rdf.zip")
    with ZipFile(io.BytesIO(data)) as z:
        result = json.loads(z.read("rdf.json"))
        assert result["rows"] == view["rows"] and result["blocks"] == view["blocks"]
        assert result["snapshot_sha256"] == sha256(z.read("trajectory.xyz")).hexdigest()
        assert b"preview_id" not in z.read("rdf.json") and z.read("rdf.svg").startswith(b"<svg")
        for row in z.read("SHA256SUMS").decode().splitlines():
            digest, name = row.split("  ")
            assert digest == sha256(z.read(name)).hexdigest()
    return request


def lammps_dump(client):
    """Offline cross-format replay using the shipped hand-built dump."""
    from zipfile import ZipFile

    prefix = "/api/periodic-rdf/"
    source = {"editor": "b5" * 16, "format": "lammps"}
    sample = client.request(prefix + "inspect", dict(source, example=True))
    assert sample["example"] and sample["units"] == "metal" and sample["scaled"]
    assert sample["steps"] == [0, 100, 200, 300] and sample["origin"] == [-4, 2, -1]
    assert sample["source_sha256"] == sha256(sample["text"].encode()).hexdigest()
    client.request(
        prefix + "inspect",
        dict(source, text=sample["text"].replace("pp pp pp", "pp pp ff")),
        expected=422,
    )
    params = {
        "source_type": "example",
        "box": [8, 8, 8],
        "center": "Ar",
        "neighbor": "Ne",
        "radius": 4,
        "bins": 4,
        "confirmed": True,
    }
    body = dict(
        source,
        **params,
        text=sample["text"],
        source_sha256=sample["source_sha256"],
        units="metal",
        first=2,
        last=4,
        mapping=[{"type": 4, "symbol": "Ar"}, {"type": 9, "symbol": "Ne"}],
    )
    client.request(prefix + "view", dict(body, units="real"), expected=422)
    view = client.request(prefix + "view", body)
    assert [row["count"] for row in view["rows"]] == [1, 1, 3, 0]
    assert view["rows"][-1]["n"] == 5 / 3
    request = dict(body, preview_id=view["preview_id"], include_coordinates=True)
    client.request(prefix + "download", dict(request, first=1), expected=409)
    client.request(prefix + "download", dict(request, include_coordinates=False), expected=422)
    data = client.request(prefix + "download", request, filename="MolWeave-periodic-rdf.zip")
    with ZipFile(io.BytesIO(data)) as z:
        receipt = json.loads(z.read("dump.json"))
        assert receipt["selected_steps"] == [100, 200, 300] and receipt["mapping"] == body["mapping"]
        assert [atom["id"] for atom in receipt["atoms_in_xyz_order"]] == [11, 23, 92]
        assert receipt["source_sha256"] == sample["source_sha256"]
        for row in z.read("SHA256SUMS").decode().splitlines():
            digest, name = row.split("  ")
            assert digest == sha256(z.read(name)).hexdigest()
        xyz = z.read("trajectory.xyz")
        assert sha256(xyz).hexdigest() == receipt["xyz_sha256"] == view["dump"]["xyz_sha256"]
        assert b"ITEM:" not in xyz and xyz.startswith(b"3\n\nAr -3.5 3 1\nNe 2.5 3 1\n")
        replay = client.request(
            prefix + "view",
            dict(
                params,
                editor="c6" * 16,
                text=xyz.decode(),
                source_sha256=receipt["xyz_sha256"],
                source_type="test",
            ),
        )
        assert replay["rows"] == view["rows"] and replay["blocks"] == view["blocks"]
    return request


def rdf_neighbors(client, rdf_request, dump_request):
    """Independent editor scopes, a translated image and a half-box tie."""
    from zipfile import ZipFile

    prefix = "/api/periodic-rdf/"
    for original in (rdf_request, dump_request):
        body = {k: v for k, v in original.items() if k != "include_coordinates"}
        body["detail"] = {"frame": 2, "shell": 3}
        v = client.request(prefix + "view", body)
        dump = "format" in body
        assert v["step"] == (100 if dump else None)
        assert v["center_row"] == 1 and v["center_id"] == (11 if dump else None)
        assert v["count"] == v["cumulative"] == 1
        assert v["mean"] == (5 / 3 if dump else 1.5)
        near, far = v["members"]
        assert near["shift"] == [-1, 0, 0] and near["delta"] == [-2, 0, 0]
        assert far["distance"] == 4 and far["half"][0] and far["local_row"] is None
        request = dict(
            body,
            include_coordinates=True,
            detail_id=v["detail_id"],
            detail=dict(body["detail"], center_row=1),
        )
        client.request(prefix + "download", dict(request, include_coordinates=False), expected=422)
        client.request(
            prefix + "download", dict(request, detail=dict(request["detail"], shell=4)), expected=409
        )
        data = client.request(prefix + "download", request, filename="MolWeave-rdf-neighbors.zip")
        with ZipFile(io.BytesIO(data)) as z:
            assert "trajectory.xyz" not in z.namelist()
            snapshot = z.read("neighbors.xyz")
            result = json.loads(z.read("neighbors.json"))
            assert snapshot.splitlines()[2:] == [b"Ar 0 0 0", b"Ne -2 0 0"]
            assert snapshot.hex().encode() in z.read("view.tcl")
            assert sha256(snapshot).hexdigest() == result["snapshot_sha256"]
            assert (
                result["members"] == v["members"]
                and result["source_sha256"] == original["source_sha256"]
            )
            if dump:
                assert json.loads(z.read("dump.json"))["selected_steps"] == [100, 200, 300]
            for line in z.read("SHA256SUMS").decode().splitlines():
                digest, name = line.split("  ")
                assert digest == sha256(z.read(name)).hexdigest()
    return request
