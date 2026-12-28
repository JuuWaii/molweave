"""v0.8 fixed-geometry gas/ALPB pairs on isolated, explicitly enabled tblite."""

import csv
import json
import math
from hashlib import sha256

from xtb_batch import KJ_PER_MOL_PER_EH, coordinates

PLAN = "xtb-alpb"
MEDIA = ["gas", "alpb"]
SETTINGS = {"accuracy": 0.1, "max_iter": 250, "electronic_temperature_k": 300}
# Independent tblite 0.8.0 runs, accuracy 1e-6. (energy Eh, max force Eh/bohr)
REFERENCE = {
    "water": ((-5.070361164490, 0.005161302643), (-5.084824533478, 0.007089030926)),
    "acetonitrile": ((-32.121549779179, 0.017903709468), (-32.197279499581, 0.016143966278)),
}
# One diagnostic atomic charge per point (water O and glyme Li respectively).
CHARGE = {
    "water": (0, -0.563619589017, -0.718527320739),
    "acetonitrile": (-1, 0.676665511741, 0.672103546700),
}
WATER = """3
Fixed water geometry, angstrom
O 0 0 0
H 0.957 0 0
H -0.239 0.927 0"""


def check_settings(item):
    assert all(item[k] == value for k, value in SETTINGS.items())


def check_job(job, view, medium):
    check_settings(job)
    assert job["task"] == PLAN and job["pair_solvent"] == view["solvent"]
    assert job["threads"] == 1 and job["point_count"] == 2 and job["timeout_s"] == 600
    assert job["geometry_sha256"] == view["sha256"] and job["source_sha256"] == view["source_sha256"]
    assert job["medium"] == medium and job["method"] == "GFN2-xTB" and job["tblite"] == "0.8.0"
    assert job["basis"] == view["basis"] and job["bohr_angstrom"] == 0.529177210544
    assert abs(job["electronic_kbt_eh"] - 300 * 1.380649e-23 / 4.3597447222060e-18) < 1e-15
    assert job["uhf"] == 0 and job["charge"] == view["charge"] and job["multiplicity"] == 1
    if medium == "gas":
        assert "solvent" not in job and "convention" not in job
    else:
        assert job["solvent"] == view["solvent"] and job["convention"] == "gsolv"
    (frame,) = coordinates(view["xyz"])
    assert frame == [(s, *r) for s, r in zip(job["elements"], job["positions_angstrom"], strict=True)]


def check_difference(row):
    assert row["status"] == "success" and row["complete"] is True
    for medium, (energy, peak) in zip(MEDIA, REFERENCE[row["solvent"]], strict=True):
        side = row[medium]
        assert side["status"] == "success" and abs(side["energy_eh"] - energy) < 1e-6
        assert abs(side["max_force_eh_bohr"] - peak) < 1e-5
    difference = row["alpb"]["energy_eh"] - row["gas"]["energy_eh"]
    assert abs(row["delta_eh"] - difference) < 1e-11
    assert abs(row["delta_kj_mol"] - difference * KJ_PER_MOL_PER_EH) < 1e-5


def check_preview(client, project, solvent):
    path = "/api/projects/" + project["id"] + "/xtb/alpb/preview"
    view = client.request(path, {"plan_id": PLAN, "solvent": solvent})
    (system,) = project["systems"]
    (structure,) = project["structures"]
    assert view["xyz"] == structure["xyz"]
    assert view["sha256"] == sha256(view["xyz"].encode()).hexdigest()
    assert view["source_sha256"] == sha256(system["text"].encode()).hexdigest()
    assert view["plan_id"] == PLAN and view["method"] == "GFN2-xTB"
    assert view["point_count"] == 2 and view["media"] == MEDIA and view["timeout"] == 600
    assert view["convention"] == "gsolv" and view["solvent"] == solvent
    assert view["solvent_zh"] == client.state["alpb_solvents"][solvent]
    assert view["multiplicity"] == 1 and view["system_id"] == "s1"
    assert (view["atom_count"], view["charge"]) == ((3, 0) if solvent == "water" else (24, 1))
    assert view["assumptions"] and "整体取向" in "".join(view["warnings"])
    check_settings(view)
    for engine in (PLAN, "xtb"):
        assert view["ready"] is client.state["capabilities"][engine]["available"]
    return view


def exercise(client, wait_job):
    request = client.request
    examples = client.state["examples"]
    assert examples[13]["name"] == "水二聚体距离序列"
    built_in = examples[14]
    assert built_in["name"] == "聚醚锂与乙腈溶剂对照"
    assert built_in["systems"][0]["text"] == examples[10]["systems"][0]["text"]
    water = water_case()
    for bad in ("", "水和乙腈", "unknown"):
        invalid = request("/api/projects", dict(water, solvent=bad))
        assert not any(p["id"] == PLAN and p["ready"] for p in invalid["plans"])
    cases = []
    for solvent, example in (("water", water), ("acetonitrile", built_in)):
        project = request(
            "/api/projects", {k: example[k] for k in ("name", "direction", "solvent", "systems")}
        )
        path = "/api/projects/" + project["id"]
        selected = request(path + "/select", {"plan_id": PLAN})
        (plan,) = [p for p in selected["plans"] if p["id"] == PLAN]
        assert plan["ready"] and plan["engines"] == [PLAN] and plan["solvent"] == solvent
        assert plan["convention"] == "gsolv" and plan["solvent_model"] == "ALPB"
        assert not selected["results"]
        args = {"plan_id": PLAN, "solvent": solvent}
        preview, run = path + "/xtb/alpb/preview", path + "/xtb/alpb/run"
        view = check_preview(client, selected, solvent)
        for medium in MEDIA:
            name = f"inputs/{PLAN}/s1-xtb-{medium}-job.json"
            (item,) = [f for f in selected["files"] if f["path"] == name]
            assert item["sha256"] == view["input_sha256"][medium]
            data = request(item["url"])
            check_job(json.loads(data) if isinstance(data, bytes) else data, view, medium)
        request(preview, dict(args, xyz=view["xyz"]), expected=422)
        request(preview, dict(args, convention="bar1mol"), expected=422)
        request(preview, dict(args, solvent="methanol"), expected=409)
        request(path + "/run", {"plan_id": PLAN, "engine": "xtb", "consent": True}, expected=409)
        request(run, dict(args, consent=False, preview_id=view["preview_id"]), expected=403)
        assert request(path) == selected
        cases.append((selected, solvent, check_preview(client, selected, solvent)))
    results = []
    for i, (selected, solvent, view) in enumerate(cases):
        path = "/api/projects/" + selected["id"]
        run = path + "/xtb/alpb/run"
        args = {"plan_id": PLAN, "solvent": solvent, "consent": True}
        request(run, dict(args, preview_id=cases[1 - i][2]["preview_id"]), expected=409)
        assert request(path) == selected
        approved = dict(args, preview_id=check_preview(client, selected, solvent)["preview_id"])
        if not view["ready"]:
            request(run, approved, expected=409)
            assert request(path) == selected
            results.append((selected, view))
            continue
        completed = wait_job(client, selected, PLAN, request(run, approved))
        request(run, approved, expected=409)
        assert request(path) == completed
        for key in (
            "systems",
            "structures",
            "selected_plan_id",
            "plans",
            "literature",
            "search_history",
            "curated",
        ):
            assert completed[key] == selected[key]
        assert all(f in completed["files"] for f in selected["files"])
        (row,) = completed["results"]
        assert row["engine"] == row["source"] == row["plan_id"] == PLAN
        assert row["geometry_sha256"] == view["sha256"]
        for key in (
            "source_sha256",
            "solvent",
            "solvent_zh",
            "convention",
            "atom_count",
            "charge",
            "multiplicity",
            "method",
            "basis",
        ):
            assert row[key] == view[key]
        assert "整体取向" in "".join(row["warnings"])
        check_difference(row)
        results.append((completed, view))
    print("ALPB: explicit solvent, settings, project-bound consent and engine gates OK")
    return results


def check_point(row, medium, point, raw, view):
    check_settings(point)
    assert point["engine"] == "xtb" and point["system_id"] == "s1" and point["medium"] == medium
    assert point["job_label"] == "s1-xtb-" + medium and point["status"] == "success"
    assert point["converged"] and raw["converged"] and raw["versions"]["tblite"] == "0.8.0"
    assert (
        point["geometry_sha256"] == view["sha256"] and point["source_sha256"] == view["source_sha256"]
    )
    if medium == "alpb":
        assert point["solvent"] == row["solvent"] and point["convention"] == "gsolv"
    else:
        assert "solvent" not in point and "convention" not in point
    side = row[medium]
    for field in (
        "energy_eh",
        "atomic_charges_e",
        "force_vectors_au",
        "max_force_eh_bohr",
        "max_force_atom",
    ):
        assert side[field] == point[field]
    index, gas_q, alpb_q = CHARGE[row["solvent"]]
    assert abs(point["atomic_charges_e"][index] - (gas_q if medium == "gas" else alpb_q)) < 1e-5
    assert point["energy_eh"] == raw["energy_eh"]
    assert point["atomic_charges_e"] == raw["atomic_charges_e"]
    assert abs(math.fsum(point["atomic_charges_e"]) - row["charge"]) < 1e-5
    forces = point["force_vectors_au"]
    assert len(forces) == len(point["atomic_charges_e"]) == row["atom_count"]
    assert all(len(v) == 3 and all(map(math.isfinite, v)) for v in forces)
    assert forces == [[-g for g in v] for v in raw["gradient_eh_bohr"]]
    norms = [math.hypot(*v) for v in forces]
    assert max(norms) == norms[point["max_force_atom"] - 1] and 1 <= point["max_force_atom"] <= len(
        forces
    )
    assert abs(max(norms) - point["max_force_eh_bohr"]) < 1e-10


def check_tables(read, row, points, view):
    def table(name):
        stem = "comparison/s1-xtb-alpb-" + name
        assert read(stem + ".png").startswith(b"\x89PNG\r\n\x1a\n") and b"<svg" in read(stem + ".svg")
        return csv.DictReader(read(stem + ".csv").decode("utf-8-sig").splitlines())

    gas, alpb = table("comparison")
    for fields, point in zip((gas, alpb), points, strict=True):
        for name in ("medium", "status", "input_sha256", "geometry_sha256"):
            assert fields[name] == point[name]
        for name in ("energy_eh", "max_force_eh_bohr"):
            assert abs(float(fields[name]) - point[name]) < 1e-8
    for name in ("delta_eh", "delta_kj_mol"):
        assert gas[name] == "" and abs(float(alpb[name]) - row[name]) < 1e-8
    (atoms,) = coordinates(view["xyz"])
    for i, (fields, atom) in enumerate(zip(table("atoms"), atoms, strict=True)):
        assert int(fields["atom_index"]) == i + 1 and fields["element"] == atom[0]
        assert fields["solvent"] == row["solvent"] and fields["convention"] == "gsolv"
        for medium in MEDIA:
            side = row[medium]
            assert abs(float(fields[medium + "_charge_e"]) - side["atomic_charges_e"][i]) < 1e-8
            for axis, value in zip("xyz", side["force_vectors_au"][i], strict=True):
                assert abs(float(fields[f"{medium}_force_{axis}_eh_bohr"]) - value) < 1e-8
        delta = math.dist(row["gas"]["force_vectors_au"][i], row["alpb"]["force_vectors_au"][i])
        assert abs(float(fields["norm_delta_force_eh_bohr"]) - delta) < 1e-8


def check_archive(archive, project, view):
    assert archive.read("source/s1.xyz").decode() == project["systems"][0]["text"]
    assert json.loads(archive.read("manifest.json"))["xtb_alpb_count"] == int(view["ready"])
    if not view["ready"]:
        assert not project["results"]
        return
    (row,) = project["results"]
    check_difference(row)
    prefix = f"results/{row['run_id']}/{PLAN}/"

    def read(name):
        return archive.read(prefix + name)

    assert read("input/geometry.xyz").decode() == view["xyz"]
    saved = json.loads(read("input/snapshot.json"))
    assert saved["run_id"] == row["run_id"] and saved["plan"] == next(
        p for p in project["plans"] if p["id"] == PLAN
    )
    assert all(saved[name] == value for name, value in view.items() if name != "preview_id")
    assert "preview_id" not in saved
    assert json.loads(read("records/comparison.json")) == row
    points = json.loads(read("records/points.json"))
    for medium, point in zip(MEDIA, points, strict=True):
        stem = "s1-xtb-" + medium
        job = read("output/" + stem + "-job.json")
        assert job == archive.read("inputs/xtb-alpb/" + stem + "-job.json")
        params = json.loads(job)
        check_job(params, view, medium)
        assert point == json.loads(read("output/" + stem + "-result.json"))
        log = read("output/" + stem + ".out")
        data = read("output/" + stem + "-raw.json")
        raw = json.loads(data)
        assert (
            point["input_sha256"]
            == raw["input_sha256"]
            == view["input_sha256"][medium]
            == sha256(job).hexdigest()
        )
        assert point["output_sha256"] == sha256(log).hexdigest()
        assert point["raw_sha256"] == sha256(data).hexdigest()
        assert point["raw_sha256"].encode() in log
        assert raw["settings"]["interaction"] == (
            [] if medium == "gas" else ["alpb-solvation", view["solvent"], "gsolv"]
        )
        for key, value in raw["settings"].items():
            if key != "interaction":
                assert params[key] == value
        check_point(row, medium, point, raw, view)
    check_tables(read, row, points, view)
    for name in ("report.md", "report.html"):
        report = archive.read(name).decode()
        assert all(s in report for s in ("ALPB", "gsolv", "整体取向", "s1-xtb-alpb-comparison.png"))
    print(
        f"ALPB {row['solvent']} gsolv: gas {row['gas']['energy_eh']:.10f} Eh, "
        f"ALPB {row['alpb']['energy_eh']:.10f} Eh, delta {row['delta_kj_mol']:.6f} kJ/mol; provenance OK"
    )


def restored(client, pairs, archive_for):
    assert not client.state["capabilities"][PLAN]["available"]
    for project, view in pairs:
        path = "/api/projects/" + project["id"]
        assert client.request(path) == project
        current = check_preview(client, project, view["solvent"])
        for name in (
            "xyz",
            "sha256",
            "source_sha256",
            "input_sha256",
            "solvent",
            "convention",
            *SETTINGS,
        ):
            assert current[name] == view[name]
        client.request(
            path + "/xtb/alpb/run",
            {
                "plan_id": PLAN,
                "preview_id": current["preview_id"],
                "solvent": view["solvent"],
                "consent": True,
            },
            expected=409,
        )
        assert client.request(path) == project
        with archive_for(client, project) as archive:
            check_archive(archive, project, view)
    print("ALPB previews, restored inputs and ZIPs without an engine OK")


def water_case():
    return {
        "name": "水分子介质对照",
        "direction": "GFN2-xTB ALPB 溶剂效应",
        "solvent": "水",
        "systems": [{"name": "水分子", "format": "xyz", "text": WATER, "charge": 0, "multiplicity": 1}],
    }


def check_failure(client, wait_job, archive_for):
    project = client.request("/api/projects", water_case())
    path = "/api/projects/" + project["id"]
    selected = client.request(path + "/select", {"plan_id": PLAN})
    view = check_preview(client, selected, "water")
    job = client.request(
        path + "/xtb/alpb/run",
        {"plan_id": PLAN, "solvent": "water", "preview_id": view["preview_id"], "consent": True},
    )
    failed = wait_job(client, selected, PLAN, job, expected="failed")
    (row,) = failed["results"]
    assert row["status"] == "failed" and row["complete"] is False
    assert row["delta_eh"] is None and row["delta_kj_mol"] is None
    assert row["gas"]["status"] == "success" and row["alpb"]["status"] == "failed"
    assert abs(row["gas"]["energy_eh"] - REFERENCE["water"][0][0]) < 1e-6
    assert row["alpb"].get("energy_eh") is None and row["alpb"]["summary"]
    with archive_for(client, failed) as archive:
        assert json.loads(archive.read("manifest.json"))["xtb_alpb_count"] == 1
        prefix = f"results/{row['run_id']}/{PLAN}/"
        assert prefix + "output/s1-xtb-gas-raw.json" in archive.namelist()
        assert prefix + "output/s1-xtb-alpb-raw.json" not in archive.namelist()
        charts = prefix + "comparison/"
        assert {n for n in archive.namelist() if n.startswith(charts)} == {
            charts + "s1-xtb-alpb-" + name + ".csv" for name in ("comparison", "atoms")
        }
        text = archive.read(charts + "s1-xtb-alpb-comparison.csv").decode("utf-8-sig")
        gas, alpb = csv.DictReader(text.splitlines())
        assert gas["energy_eh"] and not alpb["energy_eh"]
        assert all(not line["delta_eh"] and not line["delta_kj_mol"] for line in (gas, alpb))
    print("Deliberate ALPB worker refusal: gas retained, no solvent energy, difference or chart")


def exercise_media(client, wait_job):
    """Exercise the shipping service, including the input-only path without an engine."""
    import io
    from zipfile import ZipFile

    request = client.request
    path = "/api/projects/" + request("/api/projects", water_case())["id"]
    project = request(path + "/select", {"plan_id": PLAN})
    route = path + "/xtb/media/"
    query = {
        "plan_id": PLAN,
        "updated_at": project["updated_at"],
        "solvents": ["acetonitrile", "water"],
    }
    view = request(route + "preview", query)
    assert view["media"] == ["gas", *query["solvents"]] and view["point_count"] == 3
    assert view["ready"] is client.state["capabilities"]["xtb"]["available"]
    bound = dict(query, preview_id=view["preview_id"], run_id=view["run_id"])
    data = request(route + "inputs", bound, filename="MolWeave-media-inputs.zip")
    with ZipFile(io.BytesIO(data)) as z:
        assert z.testzip() is None
        assert z.read("geometry.xyz") == view["xyz"].encode()
        for pos, code in enumerate(view["media"], 1):
            payload = z.read(f"{pos:02d}-{code}/job.json")
            assert sha256(payload).hexdigest() == view["input_sha256"][code]
            job = json.loads(payload)
            check_settings(job)
            assert job["position"] == pos and job["run_id"] == view["run_id"]
            assert job.get("solvent", "gas") == code and job["geometry_sha256"] == view["sha256"]
    approval = dict(bound, consent=True)
    if not view["ready"]:
        request(route + "run", approval, expected=409)
        assert request(path) == project
        return project
    result = wait_job(client, project, "xtb-media", request(route + "run", approval))
    request(route + "run", approval, expected=409)
    (header,) = result["media_runs"]
    assert header["complete"] and header["media"] == view["media"] and not result["results"]
    return result


def restored_media(client, project, archive_for):
    import io
    from zipfile import ZipFile

    path = "/api/projects/" + project["id"]
    assert client.request(path) == project
    if not project.get("media_runs"):
        return
    (header,) = project["media_runs"]
    route = path + "/xtb/media/"
    query = {"plan_id": PLAN, "updated_at": project["updated_at"], "run_id": header["run_id"]}
    result = client.request(route + "view", query)
    gas, acn, water = result["points"]
    for point, (energy, force) in zip((gas, water), REFERENCE["water"], strict=True):
        assert abs(point["energy_eh"] - energy) < 1e-7
        assert abs(point["max_force_eh_bohr"] - force) < 1e-5
    assert acn["medium"] == "acetonitrile" and result["versions"]["tblite"] == "0.8.0"
    data = client.request(
        route + "download", dict(query, reference="water"), filename="MolWeave-media-results.zip"
    )
    with ZipFile(io.BytesIO(data)) as z:
        summary = json.loads(z.read("summary.json"))
        assert summary["reference"] == "water" and z.testzip() is None
        assert summary["points"][2]["reference_delta_kj_mol"] == 0
        check = (acn["energy_eh"] - water["energy_eh"]) * KJ_PER_MOL_PER_EH
        assert abs(summary["points"][1]["reference_delta_kj_mol"] - check) < 1e-7
        with archive_for(client, project) as archive:
            assert json.loads(archive.read("manifest.json"))["xtb_media_count"] == 1
            prefix = "media/" + header["run_id"] + "/"
            assert json.loads(archive.read(prefix + "summary.json"))["reference"] == "gas"
            assert z.read("03-water/done.json") == archive.read(prefix + "03-water/done.json")
    print("Gas, acetonitrile and water batch recovered without an engine, both references checked")
