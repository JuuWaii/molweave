"""Offline, user-selected geometry measurements via the workbench and exported snapshot."""

from __future__ import annotations

import csv
import io
import json
from hashlib import sha256

import pytest
from fastapi.testclient import TestClient

from molweave import ensemble
from molweave.server import create_app
from tests.core.test_workbench import archive, start, submit


def water(service):
    client, base, project = start(service, "xyz", "pbe0-svp")
    example = service[1]["trajectory_example"]
    assert example["system_id"] == "s1"
    assert [m["atoms"] for m in example["measurements"]] == [[1, 4], [2, 1, 3], [3, 1, 4, 5]]
    data = {k: example[k] for k in ("system_id", "text", "measurements")}
    return client, base, project, data


def test_measurement_export_roundtrip_with_and_without_selection(service, tmp_path):
    c, base, original, data = water(service)
    route = base + "/trajectory"
    old = submit(c, route, **dict(data, measurements=[]))
    assert "measurements" not in old["results"][0]
    assert not any("measurements" in f["path"] for f in old["files"])
    data["measurements"].append({"atoms": [1, 2, 4, 5]})
    data["text"] = data["text"].replace("\n", "\r\n")
    updated = submit(c, route, plan_id=original["selected_plan_id"], **data)
    first, row = updated["results"]
    assert first == old["results"][0] and first["run_id"] != row["run_id"]
    assert row["source"] == row["engine"] == "trajectory" and row["status"] == "success"
    assert row["plan_id"] == "pbe0-svp" and row["frame_count"] == 4
    assert row["trajectory_sha256"] == sha256(data["text"].encode()).hexdigest()
    assert any("手工位移" in w for w in row["warnings"])
    dist, angle, planar, missing = row["measurements"]
    assert dist["series"] == pytest.approx([2.90, 2.98, 3.10, 3.22])
    assert dist["unit"] == "Å" and dist["mean"] == pytest.approx(3.05)
    assert angle["unit"] == "°" and angle["series"] == pytest.approx([104.4572081772] * 4)
    assert planar["series"] == [0.0] * 4 and planar["mean"] is None
    assert missing["series"] == [None] * 4 and missing["undefined_count"] == 4
    assert missing["minimum"] is missing["mean"] is missing["maximum"] is None
    prefix = f"results/{row['run_id']}/trajectory/"
    table = prefix + "s1-trajectory-measurements.csv"
    with TestClient(
        create_app(tmp_path), base_url="http://127.0.0.1:8765", client=("127.0.0.1", 4387)
    ) as reopened:
        reopened.headers["X-MolWeave-Token"] = reopened.get("/api/bootstrap").json()["token"]
        assert reopened.get(base).json()["results"] == updated["results"]
        files = archive(reopened, base)
    state = json.loads(files["metadata/project.json"])
    assert state["results"] == updated["results"]
    manifest = json.loads(files["manifest.json"])
    assert manifest["trajectory_count"] == 2 and manifest["trajectory_measurement_count"] == 4
    assert files["report.html"].count(b'class="scroll readings" tabindex="0"') == 2
    assert files[prefix + "trajectory.xyz"] == data["text"].encode()
    artifact = next(f for f in updated["files"] if f["path"] == table)
    assert files[table] == c.get(artifact["url"]).content
    records = list(csv.DictReader(io.StringIO(files[table].decode("utf-8-sig"))))
    assert len(records) == 16
    for i, item in enumerate(records):
        frame, col = divmod(i, 4)
        assert (int(item["frame"]), int(item["measurement"])) == (frame + 1, col + 1)
        if col == 3:
            assert item["value"] == "" and item["defined"] == "0"
        else:
            assert item["defined"] == "1"
            assert float(item["value"]) == row["measurements"][col]["series"][frame]
    for name in ("report.html", "report.md"):
        doc = files[name].decode()
        for text in (
            "O1–O4",
            "H2–O1–H3",
            "全未定义",
            "手工位移",
            "二面角",
            table,
            prefix + "trajectory.xyz",
        ):
            assert text in doc
        for suffix in ("", "-2"):
            fig = prefix + "s1-trajectory-measurements" + suffix
            assert files[fig + ".png"].startswith(b"\x89PNG") and b"<svg" in files[fig + ".svg"]
            assert (
                sum(
                    fig + ".png" in line and line.startswith(("<figure><img", "!["))
                    for line in doc.splitlines()
                )
                == 1
            )


def test_signed_projection_and_undefined_gap_on_user_input(service):
    c, base, _, data = water(service)
    # B→C points along +x. BA points along +y, CD alternates between +z, collinear, −z.
    data["text"] = "".join(
        f"6\nTEST <script>ignored()</script>\nO 0 0 0\nH 0.5 0 0\nH 0 1 0\nO 1 0 0\nH {end}\nH 2 3 1\n"
        for end in ("1 0 1", "2 0 0", "1 0 -1")
    )
    data["measurements"] = [{"atoms": [3, 1, 4, 5]}]
    result = submit(c, base + "/trajectory", **data)["results"][0]
    (torsion,) = result["measurements"]
    assert torsion["series"] == [90.0, None, -90.0]
    assert (torsion["valid_count"], torsion["undefined_count"]) == (2, 1)
    assert torsion["minimum"] is torsion["maximum"] is torsion["mean"] is None
    files = archive(c, base)
    assert b"<script>" not in files["report.html"]
    assert "手工位移" not in files["report.html"].decode()


def test_bad_payloads_do_not_start_an_analysis_or_modify_existing_results(service, monkeypatch):
    c, base, _, data = water(service)
    route = base + "/trajectory"
    before = submit(c, route, **data)
    monkeypatch.setattr(
        ensemble, "analyze_trajectory", lambda *a, **kw: pytest.fail("invalid selection")
    )
    for atoms in (
        [],
        [1],
        [0, 1],
        [-1, 3],
        [1, 7],
        [1, 1],
        [1, 2, 3, 1],
        [1, 2, 3, 4, 5],
        [1, True],
        [False, 2],
        [1, "4"],
        [1.0, 4],
        [None, 4],
        [[1], 4],
        "1 4",
        None,
    ):
        assert c.post(route, json=dict(data, measurements=[{"atoms": atoms}])).status_code == 422
    for value in (
        None,
        "1 4",
        {},
        [[1, 4]],
        [None],
        [{"atoms": [1, 4], "kind": "angle"}],
        [{"atoms": [1, 4], "label": "=invalid"}],
        [{"atoms": [1, 4]}, {"atoms": [1, 4]}],
        [{"atoms": [1, 2, 3]}, {"atoms": [3, 2, 1]}],
        [{"atoms": [1, 2, 3, 4]}, {"atoms": [4, 3, 2, 1]}],
        [{"atoms": [1, 2]}] * 7,
    ):
        assert c.post(route, json=dict(data, measurements=value)).status_code == 422
    for extra in ({"path": "../etc"}, {"consent": True}, {"engine": "xtb"}, {"output": "x.csv"}):
        assert c.post(route, json=data | extra).status_code == 422
    assert c.post(route, json=dict(data, plan_id="xtb-gfn2")).status_code == 409
    assert c.post(route, json=dict(data, system_id="s2")).status_code == 404
    assert c.get(base).json() == before


def test_reject_malformed_trajectory_and_partial_writer(service, monkeypatch, tmp_path):
    c, base, p, data = water(service)
    route = base + "/trajectory"
    for text in (
        data["text"].replace("O ", "N ", 1),
        data["text"].replace("Illustrative", "pbc=true", 1),
    ):
        assert c.post(route, json=dict(data, text=text)).status_code == 422
    analyze = ensemble.analyze_trajectory

    def dropped(*args, **kwargs):
        kwargs.pop("measurements")
        return analyze(*args, **kwargs)

    monkeypatch.setattr(ensemble, "analyze_trajectory", dropped)
    assert c.post(route, json=data).status_code == 503
    assert c.get(base).json() == p
    assert not list(tmp_path.rglob("trajectory.xyz")) and not list(tmp_path.rglob(".work-*"))


def test_export_rechecks_original_coordinates_selection_and_csv(service, tmp_path):
    c, base, p, data = water(service)
    submit(c, base + "/trajectory", **data)
    root = tmp_path / p["id"]
    saved = root / "project.json"
    raw = saved.read_bytes()

    def rejected():
        assert c.post(base + "/export", json={}).status_code == 409
        assert not list(root.rglob("*.zip"))

    for key, suffix in (("figures", ".png"), ("files", ".svg")):
        state = json.loads(raw)
        state[key] = [f for f in state[key] if not f["path"].endswith("-measurements" + suffix)]
        saved.write_text(json.dumps(state), encoding="utf-8")
        rejected()
    for key, value in (
        ("plan_id", "other"),
        ("frame_count", 5),
        ("trajectory_sha256", "0" * 64),
        ("measurements", []),
    ):
        state = json.loads(raw)
        state["results"][0][key] = value
        saved.write_text(json.dumps(state), encoding="utf-8")
        rejected()
    for key, value in (
        ("valid_count", 1),
        ("atoms", [1, 3]),
        ("label", "forged"),
        ("series", [2.9] * 4),
        ("mean", 9),
        ("unit", "nm"),
    ):
        state = json.loads(raw)
        state["results"][0]["measurements"][0][key] = value
        saved.write_text(json.dumps(state), encoding="utf-8")
        rejected()
    state = json.loads(raw)
    source = next(f for f in state["files"] if f["path"].endswith("/trajectory.xyz"))
    table = next(f for f in state["files"] if f["path"].endswith("-measurements.csv"))
    for item, old, new in ((source, b"2.900000", b"2.700000"), (table, b",2.9,", b",2.7,")):
        path = root / "files" / item["bundle"] / item["path"]
        original = path.read_bytes()
        altered = original.replace(old, new, 1)
        assert altered != original
        path.write_bytes(altered)
        saved.write_bytes(raw)
        rejected()
        # Even a fresh file checksum cannot make an inconsistent series true.
        item["sha256"] = sha256(altered).hexdigest()
        if item is source:
            state["results"][0]["trajectory_sha256"] = item["sha256"]
        saved.write_text(json.dumps(state), encoding="utf-8")
        rejected()
        path.write_bytes(original)
        item["sha256"] = sha256(original).hexdigest()
        state["results"][0]["trajectory_sha256"] = source["sha256"]
    saved.write_bytes(raw)
    assert "report.html" in archive(c, base)
