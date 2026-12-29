"""Bounded real-frequency checks. All coordinates come from the trusted installed examples."""

import base64
import csv
import io
import json
import math
from hashlib import sha256
from pathlib import PurePosixPath
from zipfile import ZipFile

from xtb_batch import coordinates

ENGINE = "xtb-frequencies"
PLAN = "xtb-gfn2"
STEPS = [0.005, 0.010]
PNG = b"\x89PNG\r\n\x1a\n"


def reject_source(client, project, run):
    path = "/api/projects/" + project["id"]
    args = {"plan_id": project["selected_plan_id"], "source_run_id": run["run_id"]}
    client.request(path + "/xtb/frequencies/preview", args, expected=409)
    client.request(
        path + "/xtb/frequencies/run",
        dict(args, consent=True, preview_id="no-valid-source"),
        expected=409,
    )
    assert client.request(path) == project


def exercise(client, glyme, butane, wait_job):
    reject_source(client, butane, butane["results"][0])
    if not client.state["capabilities"]["xtb"]["available"]:
        print("Frequency checks: rejected non-relaxation input; no engine enabled")
        return []
    failed = glyme["results"][-1]
    assert failed["termination"] == "step_limit" and not failed["geometry_converged"]
    reject_source(client, glyme, failed)
    completed = []
    for name in ("四水合锂离子", "线性二氧化碳"):
        example = next(ex for ex in client.state["examples"] if ex["name"] == name)
        project = client.request(
            "/api/projects", {k: example[k] for k in ("name", "direction", "solvent", "systems")}
        )
        path = "/api/projects/" + project["id"]
        selected = client.request(path + "/select", {"plan_id": PLAN})
        args = {"plan_id": PLAN, "source": "structure", "max_steps": 80}
        preview = client.request(path + "/xtb/relax/preview", args)
        job = client.request(
            path + "/xtb/relax/run", dict(args, preview_id=preview["preview_id"], consent=True)
        )
        relaxed = wait_job(client, selected, "xtb-relax", job)
        (row,) = relaxed["results"]
        completed.append(run(client, relaxed, row, wait_job))
    return completed


def run(client, project, source, wait_job):
    path = "/api/projects/" + project["id"]
    endpoint = path + "/xtb/frequencies"
    request = client.request
    assert source["geometry_converged"] and source["electronic_converged"]
    rid = source["run_id"]
    args = {"plan_id": PLAN, "source_run_id": rid}
    (item,) = [
        f for f in project["files"] if f.get("run_id") == rid and f["path"].endswith("/relaxed.xyz")
    ]
    start = request(item["url"])
    n = source["atom_count"]
    request(endpoint + "/preview", dict(args, xyz=start.decode()), expected=422)
    request(endpoint + "/preview", dict(args, max_evaluations=1), expected=422)
    view = request(endpoint + "/preview", args)
    if tuple(map(int, client.state["version"].split(".")[:2])) >= (0, 61):
        assert view["infrared"] is True and "总偶极" in " ".join(view["assumptions"])
    assert view["source_run_id"] == rid and view["plan_id"] == PLAN and view["method"] == "GFN2-xTB"
    limits = " ".join(view["warnings"])
    assert all(word in limits for word in ("极小值", "过渡态", "强度", "自由能", "简并"))
    assert (
        view["max_evaluations"] == 12 * n + 1
        and view["timeout"] == 600
        and view["steps_angstrom"] == STEPS
    )
    assert (
        view["max_force_eh_bohr"]
        == source["max_force_eh_bohr"]
        <= view["force_threshold_eh_bohr"]
        == 0.0005
    )
    if not client.state["version"].startswith("0.5."):
        assert view["source_precision"] == source.get("precision", "standard")
        assert view["source_force_threshold_eh_bohr"] == source["force_threshold_eh_bohr"]
    assert view["atom_count"] == n and view["charge"] == source["charge"] and view["multiplicity"] == 1
    assert view["xyz"].encode() == start
    assert view["sha256"] == sha256(start).hexdigest() == source["relaxed_sha256"] == item["sha256"]
    assert (
        view["start_sha256"] == source["start_sha256"]
        and view["source_sha256"] == source["source_sha256"]
    )
    request(endpoint + "/run", dict(args, preview_id=view["preview_id"], consent=False), expected=403)
    assert request(path) == project
    approved = dict(args, preview_id=request(endpoint + "/preview", args)["preview_id"], consent=True)
    assert view["ready"] is client.state["capabilities"]["xtb"]["available"]
    if not view["ready"]:
        request(endpoint + "/run", approved, expected=409)
        assert request(path) == project
        return project
    job = request(endpoint + "/run", approved)
    result = wait_job(client, project, ENGINE, job)
    request(endpoint + "/run", approved, expected=409)
    assert request(path) == result
    for key in (
        "systems",
        "structures",
        "selected_plan_id",
        "plans",
        "literature",
        "curated",
        "selected_literature_ids",
        "selected_bibliography_ids",
        "search_history",
    ):
        assert result[key] == project[key]
    assert result["results"][:-1] == project["results"]
    assert all(f in result["files"] for f in project["files"])
    row = result["results"][-1]
    assert set(view["warnings"]).issubset(row["warnings"])
    if "source_precision" in view:
        for key in ("source_precision", "source_force_threshold_eh_bohr", "force_threshold_eh_bohr"):
            assert row[key] == view[key]
    assert row["source"] == row["engine"] == row["calculation_plan_id"] == ENGINE
    assert (
        row["plan_id"] == PLAN
        and row["source_run_id"] == rid
        and row["geometry_sha256"] == view["sha256"]
    )
    return result


def check_summary(row, raw):
    n = row["atom_count"]
    linear = n == 3
    assert n in (3, 13) and raw["linear"] is row["linear"] is linear
    assert row["rigid_modes"] == raw["rigid_modes"] == (5 if linear else 6)
    count = 3 * n - row["rigid_modes"]
    assert count == row["mode_count"] == len(row["modes"]) == len(raw["modes"])
    for record in (row, raw):
        assert record["status"] == "success" and record["termination"] == "completed"
        assert record["electronic_converged"] is True and record["method"] == "GFN2-xTB"
        assert record["steps_angstrom"] == STEPS and record["atom_count"] == n
        assert record["evaluations"] == record["max_evaluations"] == 12 * n + 1
        assert record["charge"] == (0 if linear else 1) and record["multiplicity"] == 1
    for key in ("energy_eh", "max_force_eh_bohr", "geometry_sha256"):
        assert row[key] == raw[key]
    primary = []
    control = []
    uncertain = 0
    for i, (summary, mode) in enumerate(zip(row["modes"], raw["modes"], strict=True), 1):
        assert summary == {k: v for k, v in mode.items() if k != "displacements"}
        assert mode["index"] == i
        f, g = mode["frequency_cm1"], mode["check_frequency_cm1"]
        assert math.isfinite(f) and math.isfinite(g)
        primary.append(f)
        control.append(g)
        d = abs(f - g)
        assert abs(mode["delta_cm1"] - d) < 1e-8
        sensitive = min(abs(f), abs(g)) < 100 or f * g <= 0 or d > max(5.0, 0.01 * abs(f))
        assert mode["uncertain"] is sensitive
        uncertain += int(sensitive)
    assert primary == sorted(primary) and control == sorted(control)
    assert row["negative_count"] == sum(f < 0 for f in primary)
    assert row["low_count"] == sum(abs(f) < 100 for f in primary)
    assert row["uncertain_count"] == uncertain
    if linear:
        assert abs(primary[0] - primary[1]) < 0.1
    print(
        f"GFN2-xTB {n} atoms, {count} modes, {row['evaluations']} evaluations, "
        f"{row['negative_count']} negative, {row['low_count']} low, {uncertain} uncertain"
    )


def verify_shift(frame, origin, mode, scale):
    for point, center, v in zip(frame, origin, mode["displacements"], strict=True):
        assert point[0] == center[0]
        assert math.dist(point[1:], [x + scale * t for x, t in zip(center[1:], v, strict=True)]) < 1e-7


def check_mode(client, project, row, raw, xyz):
    path = "/api/projects/" + project["id"]
    root = path + "/xtb/frequencies"
    # The highest mode avoids relying on the orientation of a degenerate CO2 bending pair.
    mode = raw["modes"][-1]
    args = {"plan_id": PLAN, "run_id": row["run_id"], "mode_index": mode["index"]}
    request = client.request
    request(root + "/mode", dict(args, mode_index=0), expected=422)
    request(root + "/displace/preview", dict(args, sign=0), expected=422)
    view = request(root + "/mode", args)
    assert view["frequency_cm1"] == mode["frequency_cm1"] and view["mode_index"] == mode["index"]
    image = base64.b64decode(view["image_base64"], validate=True)
    assert image.startswith(PNG) and view["caption"] and view["warnings"]
    (center,) = coordinates(xyz)
    assert coordinates(view["xyz"]) == [center]
    frames = coordinates(view["trajectory_xyz"])
    assert len(frames) == 21
    for i, scale in ((0, -0.1), (10, 0.0), (20, 0.1)):
        verify_shift(frames[i], center, mode, scale)
    with ZipFile(io.BytesIO(request(root + "/download", args))) as archive:
        names = {PurePosixPath(n).name: n for n in archive.namelist()}
        assert archive.testzip() is None and "LICENSE" in names and "NOTICE" in names
        assert len(names) == len(archive.namelist()) and not {
            "project.json",
            "frequencies.json",
        }.intersection(names)
        metadata = json.loads(archive.read(names["mode.json"]))
        for key in (
            "run_id",
            "source_run_id",
            "method",
            "charge",
            "multiplicity",
            "steps_angstrom",
            "geometry_sha256",
            "input_sha256",
            "output_sha256",
        ):
            assert metadata[key] == row[key]
        assert (
            metadata["mode_index"] == mode["index"]
            and metadata["frequency_cm1"] == mode["frequency_cm1"]
        )
        assert metadata["max_displacement_angstrom"] == 0.1
        assert archive.read(names["geometry.xyz"]).decode() == xyz
        sums = archive.read(names["SHA256SUMS"]).decode().splitlines()
        assert sorted(sums) == sorted(
            f"{sha256(archive.read(n)).hexdigest()}  {n}"
            for n in archive.namelist()
            if n != names["SHA256SUMS"]
        )
        assert archive.read(names["s1-mode.png"]) == image
        assert coordinates(archive.read(names["mode.xyz"]).decode()) == frames
        assert b"mode.xyz" in archive.read(names["mode.vmd"])
    for sign in (-1, 1):
        action = root + "/displace"
        params = dict(args, sign=sign)
        view = request(action + "/preview", params)
        assert view["sign"] == sign and view["max_displacement_angstrom"] == 0.1
        assert view["geometry_sha256"] == row["geometry_sha256"] and view["warnings"]
        assert view["uncertain"] is mode["uncertain"]
        assert view["frequency_cm1"] == mode["frequency_cm1"]
        (frame,) = coordinates(view["xyz"])
        verify_shift(frame, center, mode, sign * 0.1)
        assert frame == frames[0 if sign < 0 else -1]
        confirm = dict(params, preview_id=view["preview_id"], confirmed=True)
        request(action, dict(confirm, confirmed=False), expected=403)
        request(action, dict(confirm, sign=-sign), expected=409)
        confirm["preview_id"] = request(action + "/preview", params)["preview_id"]
        draft = request(action, confirm)
        assert (
            draft["xyz"] == view["xyz"]
            and draft["sha256"] == view["sha256"] == sha256(draft["xyz"].encode()).hexdigest()
        )
        (system,) = draft["project"]["systems"]
        assert system["format"] == "xyz" and coordinates(system["text"]) == [frame]
        assert system["charge"] == row["charge"] and system["multiplicity"] == 1
        request(action, confirm, expected=409)
    assert request(path) == project


def isotopes(client, project):
    """Read the installed project's original gradients after xTB has been disabled."""
    assert not client.state["capabilities"]["xtb"]["available"]
    path = "/api/projects/" + project["id"]
    api = path + "/xtb/isotopes/"
    for row in (r for r in project["results"] if r["engine"] == ENGINE):
        key = {"run_id": row["run_id"], "plan_id": PLAN, "updated_at": project["updated_at"]}
        view = client.request(api + "source", key)
        assert view["hessian_sha256"] == row["hessian_sha256"]
        assert view["geometry_sha256"] == row["geometry_sha256"]
        element, isotope, mass = (
            ("C", "C-13", 13.00335483507) if row["linear"] else ("H", "H-2", 2.01410177812)
        )
        changes = [
            {"atom": i, "isotope": isotope} for i, el in enumerate(view["elements"], 1) if el == element
        ]
        assert changes
        choice = dict(key, source_sha256=view["source_sha256"], a=[], b=changes)
        data = client.request(api + "compare", choice)
        assert data["a"] == data["baseline"] == view["baseline"]
        assert data["b"]["masses_amu"] == [
            mass if el == element else v
            for el, v in zip(view["elements"], row["masses_amu"], strict=True)
        ]
        assert len(data["b"]["modes"]) == row["mode_count"]
        end = data["b"]["modes"][-1]
        assert 0 < end["frequency_cm1"] < data["a"]["modes"][-1]["frequency_cm1"]
        mode = dict(choice, preview_id=data["preview_id"], side="b", mode_index=end["index"])
        frame = client.request(api + "mode", mode)
        assert frame["frequency_cm1"] == end["frequency_cm1"]
        payload = client.request(api + "download", mode, filename="MolWeave-isotopes.zip")
        with ZipFile(io.BytesIO(payload)) as archive:
            assert archive.testzip() is None
            summary = json.loads(archive.read("summary.json"))
            assert summary["b"] == data["b"] and "preview_id" not in summary
            assert sha256(archive.read("geometry.xyz")).hexdigest() == row["geometry_sha256"]
            assert archive.read("mode.png") == base64.b64decode(frame["image_base64"])
            assert len(json.loads(archive.read("hessian.json"))["stencils"]) == 2
            for line in archive.read("SHA256SUMS").decode().splitlines():
                digest, name = line.split("  ")
                assert sha256(archive.read(name)).hexdigest() == digest
        client.request(api + "mode", dict(mode, b=[]), expected=422)
        assert client.request(path) == project
        print("Verified isotope replay", isotope, len(changes), row["mode_count"], "modes")


def infrared(client, project):
    """Check both stencils from native bytes without importing production math or using xTB."""
    path = "/api/projects/" + project["id"]
    api = path + "/xtb/infrared/"
    for row in (r for r in project["results"] if r["engine"] == ENGINE):
        assert row["infrared"] is True and not client.state["capabilities"]["xtb"]["available"]
        key = {"run_id": row["run_id"], "plan_id": PLAN, "updated_at": project["updated_at"]}
        view = client.request(api + "view", key)
        ticket = dict(key, preview_id=view["preview_id"], source_sha256=view["source_sha256"])
        payload = client.request(api + "download", ticket, filename="MolWeave-infrared.zip")
        with ZipFile(io.BytesIO(payload)) as z:
            assert z.testzip() is None
            for line in z.read("SHA256SUMS").decode().splitlines():
                digest, name = line.split("  ")
                assert sha256(z.read(name)).hexdigest() == digest
            for name, k in (
                ("job.json", "input"),
                ("geometry.xyz", "geometry"),
                ("gradients.jsonl", "output"),
                ("hessian.json", "hessian"),
            ):
                assert sha256(z.read(name)).hexdigest() == row[k + "_sha256"]
            data = json.loads(z.read("infrared.json"))
            assert data["stencils"] == view["stencils"] and data["run_id"] == key["run_id"]
            assert not {"preview_id", "project_id", "updated_at"} & data.keys()
            events = [json.loads(line) for line in z.read("gradients.jsonl").splitlines()]
            mu = [e["dipole_e_bohr"] for e in events if e["event"] == "gradient"]
            proof = json.loads(z.read("hessian.json"))
            assert proof["dipoles_e_bohr"] == mu and len(mu) == row["evaluations"]
            assert data["center_dipole_e_bohr"] == mu[0]
            n = 3 * row["atom_count"]
            for j, (h, s) in enumerate(zip(STEPS, view["stencils"], strict=True)):
                assert h == s["step_angstrom"]
                vectors = proof["stencils"][j]["mass_normalized_cartesian_modes"]
                for m, c in zip(s["modes"], vectors, strict=True):
                    xyz = [x for a in c for x in a]
                    start = 1 + 2 * n * j
                    derivative = [
                        math.fsum(
                            x * (mu[start + 2 * i][a] - mu[start + 2 * i + 1][a])
                            for i, x in enumerate(xyz)
                        )
                        * 0.529177210544
                        / (2 * h)
                        for a in range(3)
                    ]
                    assert math.dist(derivative, m["derivative_e_sqrt_u"]) < 1e-10
                    assert math.isclose(
                        sum(v * v for v in derivative), m["strength_e2_u"], abs_tol=1e-12
                    )
                assert max(g["relative"] or 0 for g in s["groups"]) == 100
        assert client.request(path) == project
        print("Verified native dipoles and IR projections", row["evaluations"], "evaluations")


def restored(client, project, archive_for, recompute):
    path = "/api/projects/" + project["id"]
    assert client.request(path) == project and not client.state["capabilities"]["xtb"]["available"]
    with archive_for(client, project) as archive:
        check_spectra(client, project, archive, recompute, [project["results"][-1]])


def check_spectra(client, project, archive, recompute, rows):
    assert json.loads(archive.read("manifest.json"))["xtb_frequencies_count"] == len(rows)
    assert rows == [r for r in project["results"] if r["engine"] == ENGINE]
    for item in project["files"]:
        data = archive.read(item["path"])
        assert sha256(data).hexdigest() == item["sha256"]
        if any(item["path"].startswith(f"results/{r['run_id']}/{ENGINE}/") for r in rows):
            assert data == client.request(item["url"])
    for row in rows:
        (source,) = [r for r in project["results"] if r["run_id"] == row["source_run_id"]]
        assert source["engine"] == "xtb-relax" and source["geometry_converged"]
        start_path = f"results/{source['run_id']}/xtb-relax/analysis/relaxed.xyz"
        root = f"results/{row['run_id']}/{ENGINE}/"

        def read(name, root=root):
            return archive.read(root + name)

        start = read("input/geometry.xyz")
        assert start == archive.read(start_path)
        assert sha256(start).hexdigest() == source["relaxed_sha256"] == row["geometry_sha256"]
        preview = json.loads(read("input/snapshot.json"))["preview"]
        assert "preview_id" not in preview and preview["source_run_id"] == source["run_id"]
        assert start.decode() == preview["xyz"] and preview["sha256"] == row["geometry_sha256"]
        stored = read("records/frequencies.json")
        assert sha256(stored).hexdigest() == row["records_sha256"]
        raw = json.loads(stored)
        check_summary(row, raw)
        stem = "output/s1-xtb-frequencies"
        data = read(stem + "-job.json")
        job = json.loads(data)
        log = read(stem + ".out")
        events = [json.loads(line) for line in log.splitlines()]
        assert events[0]["versions"]["tblite"] == "0.8.0"
        assert events[0]["input_sha256"] == sha256(data).hexdigest() == raw["input_sha256"]
        assert sha256(log).hexdigest() == raw["output_sha256"]
        assert job["charge"] == row["charge"] and job["multiplicity"] == 1 and job["medium"] == "gas"
        assert coordinates(start.decode()) == [
            [(s, *v) for s, v in zip(job["elements"], job["positions_angstrom"], strict=True)]
        ]
        payload = read(stem + "-hessian.json")
        assert sha256(payload).hexdigest() == raw["hessian_sha256"]
        hessian = json.loads(payload)
        recompute(job=job, raw=raw, events=events, hessian=hessian)
        table = csv.DictReader(read("analysis/modes.csv").decode("utf-8-sig").splitlines())
        for item, mode in zip(table, raw["modes"], strict=True):
            for key in ("index", "frequency_cm1", "check_frequency_cm1", "delta_cm1"):
                assert abs(float(item[key]) - mode[key]) < 1e-6
            assert int(item["uncertain"]) == mode["uncertain"]
            assert int(item["negative"]) == (mode["frequency_cm1"] < 0)
            assert int(item["low_abs_lt_100"]) == (abs(mode["frequency_cm1"]) < 100)
            assert [float(item[k]) for k in ("step_angstrom", "check_step_angstrom")] == STEPS
        vectors = list(
            csv.DictReader(read("analysis/mode-vectors.csv").decode("utf-8-sig").splitlines())
        )
        assert len(vectors) == row["mode_count"] * row["atom_count"]
        for i, item in enumerate(vectors):
            m, a = divmod(i, row["atom_count"])
            assert int(item["index"]) == m + 1 and int(item["atom"]) == a + 1
            assert (
                item["element"] == job["elements"][a]
                and float(item["mass_amu"]) == raw["masses_amu"][a]
            )
            assert [float(item[f"direction_{k}"]) for k in "xyz"] == raw["modes"][m]["displacements"][a]
            assert [float(item[f"{k}_angstrom"]) for k in "xyz"] == job["positions_angstrom"][a]
        chart = "analysis/s1-frequencies"
        assert read(chart + ".png").startswith(PNG) and b"<svg" in read(chart + ".svg")
        assert any(f["path"] == root + chart + ".png" and f["analysis"] for f in project["figures"])
        for name in ("report.md", "report.html"):
            text = archive.read(name).decode()
            assert root + chart + ".png" in text and "频率" in text
            assert row["source_run_id"] in text and row["geometry_sha256"] in text
            assert all(word in text for word in ("cm⁻¹", "低频", "虚频", "简并", "过渡态", "强度"))
        check_mode(client, project, row, raw, start.decode())
        assert run(client, project, source, None) == project
        print(
            "Frequency provenance, archive, mode preview and both displacement signs OK without engine"
        )
