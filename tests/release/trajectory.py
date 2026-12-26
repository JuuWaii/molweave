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
