"""Read verified legacy-compatible records, never a supplied matrix or a fresh engine."""

import csv
import io
import json
import math
from hashlib import sha256
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from molweave import difference, difference_line
from tests.compute.test_difference import replay as replay  # noqa: PLC0414 - pytest fixture
from tests.core.test_density_sections import recorded as recorded  # noqa: PLC0414 - pytest fixture
from tests.core.test_workbench import archive, reset_plan, start, submit


def test_only_recorded_same_project_line(recorded, service):
    c, base, p, q = recorded
    body = dict(q, a=2, b=4)
    _, unrelated, _ = start(service, "xyz", "hf-sto3g")
    assert c.post(unrelated + difference.LINE_ACTION, json=body).status_code == 409
    url = base + difference.LINE_ACTION
    for patch in ({"plan_id": "pbe0-svp"}, {"run_id": "000000000000"}):
        assert c.post(url, json=body | patch).status_code == 409
    assert c.post(url, json=dict(body, b=7)).status_code == 422
    for a, b in ((2, 4), (4, 2), (1, 2), (3, 6)):
        row = submit(c, url, **q, a=a, b=b)
        assert (row["a"], row["b"]) == (a, b)
        start_atom, end_atom = (row["atoms"][k - 1] for k in (a, b))
        assert row["points"][0]["xyz_angstrom"] == start_atom["xyz_angstrom"]
        assert row["points"][-1]["xyz_angstrom"] == end_atom["xyz_angstrom"]
    assert c.get(base).json() == p
    reset_plan(c, base, "binding-wb97xd")
    assert c.post(url, json=body).status_code == 409
    assert not any(key.startswith("derived/") for key in archive(c, base))


def test_strict_line_request_without_a_field(service):
    c, base, _ = start(service, "xyz", "hf-sto3g")
    url = base + difference.LINE_ACTION
    body = {"plan_id": "hf-sto3g", "run_id": "0123456789ab", "system_id": "s1", "a": 2, "b": 4}
    assert c.get(url).status_code == 405
    assert c.post(url, json=body).status_code == 409
    assert c.post(base + difference.ACTION, json=body).status_code == 422
    for k in body:
        assert c.post(url, json={f: v for f, v in body.items() if f != k}).status_code == 422
    for patch in [
        {"a": 0},
        {"b": 25},
        {"a": 4},
        {"b": None},
        {"b": "4"},
        {"a": True},
        {"a": 2.0},
        {"path": "private-marker"},
        {"axis": "x"},
        {"line_values": [0]},
        {"matrix": []},
        {"consent": True},
        {"run_id": "../malformed"},
        {"system_id": "s2"},
    ]:
        bad = c.post(url, json=body | patch)
        assert bad.status_code == 422 and "private-marker" not in bad.text
    for extra in ('"a":1', '"b":4', '"a":1e309'):
        forged = json.dumps(body)[:-1] + "," + extra + "}"
        assert (
            c.post(url, content=forged, headers={"Content-Type": "application/json"}).status_code == 422
        )
    assert c.post(url, json=dict(body, extra="x" * 4200)).status_code == 413
    assert c.post(url + "?b=1", json=body).status_code == 422
    assert c.post(url, json=body, headers={"Origin": "null"}).status_code == 403
    assert c.post(url, json=body, headers={"X-MolWeave-Token": "stale"}).status_code == 403
    assert c.post(url, json=body, headers={"Authorization": "test-only"}).status_code == 422


def test_direct_line_grid_and_report_are_traceable(recorded):
    c, base, p, q = recorded
    v = submit(c, base + difference.LINE_ACTION, **q, a=2, b=4)
    points = v["points"]
    assert len(points) == 201 and v["unit"] == "e/bohr^3"
    assert v["distance_angstrom"] == pytest.approx(1.9428)
    # Independent eval_rho on the archived original SCFs, not the application AO expansion.
    ref_file = Path(__file__).parents[1] / "compute/evidence/line-reference.json"
    ref = json.loads(ref_file.read_bytes())["water-difference/hf-sto3g-2"]
    expect = next(line["values"] for line in ref["lines"] if line["pair"] == [2, 4])
    np.testing.assert_allclose([pt["value"] for pt in points], expect, rtol=0, atol=1e-11)
    rev = submit(c, base + difference.LINE_ACTION, **q, a=4, b=2)
    np.testing.assert_allclose(
        [pt["value"] for pt in reversed(rev["points"])], expect, rtol=0, atol=1e-11
    )
    files = archive(c, base)
    assert c.get(base).json() == p
    rid = q["run_id"]
    prefix = f"results/{rid}/output/s1-pyscf-"
    grid = np.fromstring(
        b" ".join(files[prefix + "difference.cube"].splitlines()[12:]), sep=" "
    ).reshape(65, 65, 65)
    for i, pt in enumerate(points):
        assert pt["index"] == i + 1 and pt["distance_angstrom"] == pytest.approx(1.9428 * i / 200)
        assert pt["xyz_angstrom"] == pytest.approx([0.9572 + 1.9428 * i / 200, 0, 0])
        nearest = pt["nearest"]
        xyz = nearest["xyz_angstrom"]
        assert nearest["offset_angstrom"] == pytest.approx(math.dist(xyz, pt["xyz_angstrom"]))
        assert nearest["value"] == grid[tuple(k - 1 for k in nearest["indices"])]
        for j, n in enumerate(nearest["indices"]):
            axis = v["origin_angstrom"][j] + v["step_angstrom"][j] * np.arange(65)
            assert xyz[j] == axis[n - 1]
            assert abs(pt["xyz_angstrom"][j] - xyz[j]) == pytest.approx(
                abs(pt["xyz_angstrom"][j] - axis).min()
            )
    mid = points[100]
    assert mid["nearest"]["indices"] == [36, 32, 33]
    assert mid["nearest"]["offset_angstrom"] == pytest.approx(0.020463799)
    assert mid["value"] != mid["nearest"]["value"]
    path = f"derived/{rid}/density-line/line"
    expected = {path + ext for ext in (".csv", ".json", ".png", ".svg")}
    assert {key for key in files if key.startswith("derived/")} == expected
    manifest = json.loads(files["manifest.json"])
    assert manifest["pyscf_line_count"] == manifest["pyscf_difference_count"] == 1
    derived = json.loads(files[path + ".json"])
    assert derived["kind"] == "derived-density-line"
    # The replay fixture omits optional previews and reseals its own evidence.
    original = (
        (ref_file.parent / "water-difference/hf-sto3g-2/s1-pyscf-difference.json")
        .read_bytes()
        .replace(b"\r\n", b"\n")
    )
    assert ref["evidence_sha256"] == sha256(original).hexdigest()
    evidence = files[prefix + "difference.json"]
    assert json.loads(original)["matrices"] == json.loads(evidence)["matrices"]
    assert derived["evidence_sha256"] == sha256(evidence).hexdigest()
    assert all(derived[k] == v[k] for k in v)
    assert not any(
        x["path"].startswith("derived/") for x in json.loads(files["metadata/project.json"])["files"]
    )
    rows = list(csv.DictReader(io.StringIO(files[path + ".csv"].decode())))
    assert len(rows) == 201
    for pt, row in zip(points, rows):
        assert row["run_id"] == rid and row["atom_a"] == "H2" and row["atom_b"] == "O4"
        assert [float(row[i + "_angstrom"]) for i in "xyz"] == pt["xyz_angstrom"]
        assert [float(row["nearest_" + i + "_angstrom"]) for i in "xyz"] == pt["nearest"][
            "xyz_angstrom"
        ]
        assert float(row["delta_rho_e_per_bohr3"]) == pt["value"]
        assert float(row["nearest_delta_rho_e_per_bohr3"]) == pt["nearest"]["value"]
        assert float(row["offset_angstrom"]) == pt["nearest"]["offset_angstrom"]
        assert row["sampling"] == "direct_ao" and row["reference"] == "neutral_waters_full_basis"
        assert float(row["ab_angstrom"]) == v["distance_angstrom"]
    for key in ("report.md", "report.html"):
        assert all(f.encode() in files[key] for f in expected)
        assert "键级".encode() in files[key]
    img = Image.open(io.BytesIO(files[path + ".png"]))
    assert img.size == (2880, 1680) and img.info["dpi"][0] == pytest.approx(300, abs=0.1)
    svg = files[path + ".svg"].decode()
    assert all(
        value in svg
        for value in ("H2", "O4", "e/bohr^3", "STO-3G", "201", "Middle 50%", rid, "MolWeave")
    )
    assert "<script" not in svg
    # A zero or constant interval is still a valid subrange of a signed field.
    for pt in points:
        pt["value"] = 0.0
    assert b'="nan' not in difference_line._figure(v).svg().lower()


def test_malformed_curve_never_renders(recorded, monkeypatch):
    c, base, _, q = recorded
    original = difference.compute.verify_density_difference
    for bad in (
        np.full(201, np.nan),
        np.full(201, np.inf),
        np.zeros(201, dtype=np.float32),
        np.zeros((201, 1)),
        np.zeros(200),
        None,
    ):

        def broken(*args, bad=bad, **kwargs):
            return dict(original(*args, **kwargs), line_values=bad)

        monkeypatch.setattr(difference.compute, "verify_density_difference", broken)
        assert c.post(base + difference.LINE_ACTION, json=dict(q, a=2, b=4)).status_code == 409
    assert c.post(base + "/export", json={}).status_code == 409
