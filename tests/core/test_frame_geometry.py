"""Verified frames only. Numerical expectations independent of the production measurement path."""

import csv
import io
import json
import math
from copy import deepcopy
from hashlib import sha256
from xml.etree import ElementTree
from zipfile import ZipFile

import pytest
from rdkit import Chem
from rdkit.Chem.rdMolTransforms import GetDihedralDeg

from molweave import __version__, compute, frame_geometry, frame_geometry_export, workflow
from molweave.consent import Previews
from molweave.storage import Conflict, Store
from tests.core import test_frame_energies as points
from tests.core.test_frame_energies import (
    _browser,
    _prepare,
    _run_job,
    _search,
)
from tests.core.test_frame_project import reject, snapshot, url
from tests.core.test_sdf_group import EXAMPLE, PROJECT, SEP, analyze, checked, selected
from tests.core.test_workbench import submit
from tests.release import trajectory

simulated = points.simulated
NS = "{http://www.w3.org/2000/svg}"
SHELL = {"center": 1, "element": "H", "cutoffs": [0.93, 0.96, 1]}


def _open(c, p, row=None):
    path, q, _ = _search(c, p, row)
    q["selections"].reverse()
    energy = submit(c, path + "preview", **q)
    old = dict(q, preview_id=energy.pop("preview_id"))
    assert energy.pop("expires_in") == 600
    return path + "geometry", old, energy


def _view(c, path, base, metric):
    args = dict(base, metric=metric)
    g = submit(c, path, **args)
    assert g.pop("preview_id") == args["preview_id"] and g.pop("expires_in") == 600
    return g, dict(args, geometry_id=g.pop("geometry_id"))


def _download(c, path, query, geometry, energy):
    r = c.post(path + "/download", json=query)
    assert r.status_code == 200 and r.headers["content-type"] == "application/zip"
    assert "MolWeave-frame-geometry.zip" in r.headers["content-disposition"]
    with ZipFile(io.BytesIO(r.content)) as z:
        assert z.testzip() is None
        files = {n: z.read(n) for n in z.namelist()}
    manifest = json.loads(files["manifest.json"])
    assert manifest["kind"] == "original-frame-geometry" and manifest["version"] == __version__
    assert manifest["source_sha256"] == energy["source"]["source_sha256"]
    assert manifest["files"] == sorted(files)
    assert "MolWeave contributors" in manifest["software"]["copyright"]
    assert {"LICENSE", "NOTICE", "software/CITATION.cff", "software/MolWeave.ris"} <= files.keys()
    assert json.loads(files["energies.json"]) == energy
    assert json.loads(files["geometry.json"]) == geometry
    assert (
        files["SHA256SUMS"]
        == "".join(
            f"{sha256(files[k]).hexdigest()}  {k}\n" for k in sorted(files) if k != "SHA256SUMS"
        ).encode()
    )
    for key in ("energies", "geometry"):
        assert manifest[key + "_sha256"] == sha256(files[key + ".json"]).hexdigest()
    contents = b"".join(files.values())
    for hidden in (
        b"private-marker",
        b"preview_id",
        b"geometry_id",
        b'"xyz"',
        b'"path"',
        b"/Users/",
        b"api/projects/",
        query["preview_id"].encode(),
        query["geometry_id"].encode(),
    ):
        assert hidden not in contents
    for i in range(len(geometry["axes"])):
        s = c.post(path + "/svg", json=dict(query, axis=i))
        assert s.status_code == 200 and s.headers["content-type"].startswith("image/svg+xml")
        assert "MolWeave-frame-geometry.svg" in s.headers["content-disposition"]
        assert s.content == files[f"axis-{i}.svg"]
        chart = ElementTree.fromstring(s.content)
        assert chart.tag == NS + "svg" and chart.get("role") == "img"
        for tag in chart.iter():
            assert tag.tag in {
                NS + x for x in ("svg", "g", "path", "circle", "text", "desc", "title", "rect")
            }
            assert not any("href" in k or k.startswith("on") for k in tag.attrib)
    return files


def _csv(files, name="geometry"):
    return list(csv.DictReader(io.StringIO(files[name + ".csv"].decode("utf-8-sig"))))


def _markers(data):
    root = ElementTree.fromstring(data)
    return [node for node in root.iter() if "data-frame" in node.attrib]


@pytest.mark.parametrize("mapped", [True, False])
def test_origin_record_order_and_rdkit_dihedral(service, simulated, tmp_path, monkeypatch, mapped):
    c, _ = service
    records = EXAMPLE.split(SEP)[:-1]
    _, _, args = checked(c, b"private-marker\n" + SEP + EXAMPLE, [4, 2, 3])
    p = submit(c, PROJECT, **args)
    if mapped:
        submit(c, url(p) + "/select", plan_id="xtb-gfn2")
        p = c.get(url(p)).json()
        p = submit(c, url(p) + "/trajectory/sdf", **analyze(p, False))
    row = p["results"][0] if mapped else None
    for frame in (3, 1):
        simulated["energy"] = -10 + (frame - 1) * 1e-12
        _run_job(c, _prepare(c, p, frame, row))
    monkeypatch.delenv("MOLWEAVE_XTB_PYTHON")
    monkeypatch.setattr(compute, "run_calculation", lambda *a: pytest.fail("No new calculation"))
    before = snapshot(tmp_path)
    path, base, energy = _open(c, p, row)
    geometry, req = _view(c, path, base, {"atoms": [1, 2, 3, 9]})
    assert geometry["elements"] == ["C", "C", "O"] + ["H"] * 6
    assert geometry["axes"] == [{"kind": "dihedral", "unit": "°", "label": "C1–C2–O3–H9"}]
    assert [(r["frame"], r["position"]) for r in geometry["rows"]] == [(1, 4), (3, 3)]
    for point in geometry["rows"]:
        mol = Chem.MolFromMolBlock(records[point["position"] - 2].decode(), removeHs=False)
        expected = GetDihedralDeg(mol.GetConformer(), 0, 1, 2, 8)
        assert math.isclose(expected, point["values"][0], abs_tol=1e-10)
    files = _download(c, path, req, geometry, energy)
    assert "members.csv" not in files and b"-0.9730" not in files["geometry.json"]
    rows = _csv(files)
    assert [(r["sdf_position"], r["frame"]) for r in rows] == [("4", "1"), ("3", "3")]
    assert rows[0]["xtb_relative_kj_mol"] == "0.0" and rows[0]["pbe0_status"] == "not_selected"
    assert 0 < float(rows[1]["xtb_relative_kj_mol"]) < 1e-6
    markers = _markers(files["axis-0.svg"])
    for tag, r in zip(markers, rows, strict=True):
        circle = tag.find(NS + "circle")
        assert float(circle.get("cx")) == pytest.approx(112 + (float(r["value"]) + 180) / 360 * 938)
    assert float(markers[0].find(NS + "circle").get("cy")) > float(
        markers[1].find(NS + "circle").get("cy")
    )
    assert before == snapshot(tmp_path)


def test_water_shells_same_count_exchange_equal_cutoff_and_unaligned_positions(
    service, simulated, monkeypatch, tmp_path
):
    c, _ = service
    a = "3\nprivate-marker\nO 0 0 0\nH 0.96D0 0 0\nH 0 1.0 0\n"
    b = "3\nprivate-marker\nO 1 1 1\nH 2 1 1\nH 1 1 0.04\n"
    name = "private-marker"
    p = submit(
        c,
        "/api/projects",
        name=name,
        direction="GFN2-xTB",
        systems=[{"name": name, "format": "xyz", "text": a, "charge": None, "multiplicity": 1}],
    )
    submit(c, url(p) + "/select", plan_id="xtb-gfn2")
    p = submit(c, url(p) + "/trajectory", system_id="s1", text=a + a + b)
    row = p["results"][0]
    assert "measurements" not in row
    monkeypatch.setattr(workflow, "__version__", "0.44.0")
    for i in (1, 3):
        _run_job(c, _prepare(c, p, i, row))
    path, base, v = _open(c, p, row)
    assert v["methods"][0]["zero_frames"] == [1, 3]
    view, args = _view(c, path, base, SHELL)
    assert [axis["kind"] for axis in view["axes"]] == ["count"] * 3 + ["nearest"]
    first, last = view["rows"]
    assert first["position"] is last["position"] is None
    assert first["reference_frame"] is None and last["reference_frame"] == 1
    assert first["values"] == last["values"] == [0, 1, 2, 0.96]
    assert first["nearest_atom"] == 2 and last["nearest_atom"] == 3
    assert first["shells"][0] == {"members": [], "entered": None, "left": None}
    assert last["shells"][1] == {
        "members": [{"atom": 3, "distance": 0.96}],
        "entered": [3],
        "left": [2],
    }
    assert last["shells"][2]["left"] == []
    files = _download(c, path, args, view, v)
    assert len(_csv(files)) == 8 and len(_csv(files, "members")) == 6
    assert [float(row["distance_angstrom"]) for row in _csv(files, "candidates")] == [
        0.96,
        1.0,
        1.0,
        0.96,
    ]
    assert _csv(files)[5]["left"] == "2"
    assert _csv(files, "members")[3]["entered"] == "1"
    dots = _markers(files["axis-1.svg"])
    assert len(dots) == 2 and dots[0].find(NS + "circle").attrib == dots[1].find(NS + "circle").attrib
    angle, _ = _view(c, path, base, {"atoms": [2, 1, 3]})
    assert [r["values"] for r in angle["rows"]] == [[90.0], [90.0]]
    distance, _ = _view(c, path, base, {"atoms": [1, 3]})
    assert [r["values"] for r in distance["rows"]] == [[1.0], [0.96]]
    same, _ = _view(c, path, base, {"center": 2, "element": "H", "cutoffs": [2]})
    assert same["rows"][0]["nearest_atom"] == 3 and same["rows"][0]["values"][0] == 1
    assert Store(tmp_path).load(p["id"])["results"][0]["run_id"] == row["run_id"]


def test_singleton_and_undefined_are_not_zero(service, simulated):
    c, state = service
    p = trajectory.exercise(_browser(c, state))
    source = p["results"][0]
    _run_job(c, _prepare(c, p, 4, source))
    path, base, energy = _open(c, p, source)
    v, q = _view(c, path, base, {"atoms": [1, 2, 4, 5]})
    files = _download(c, path, q, v, energy)
    (only,) = _csv(files)
    assert only["value"] == only["xtb_relative_kj_mol"] == ""
    assert only["defined"] == "0" and only["xtb_status"] == "total_only"
    assert only["xtb_energy_eh"] and not _markers(files["axis-0.svg"])
    assert "没有可绘" in files["axis-0.svg"].decode()
    assert v["rows"][0]["values"] == [None]
    assert "未定义" in str(v["warnings"]) or "无法定义" in str(v["warnings"])


def test_absent_original_and_changed_receipts_cannot_export(service, simulated, tmp_path, monkeypatch):
    c, _ = service
    p = selected(c)[1]
    child = _run_job(c, _prepare(c, p, 2))
    path, base, energy = _open(c, p)
    metric = {"atoms": [1, 2]}
    v, q = _view(c, path, base, metric)
    second, other, _ = _open(c, p)
    assert second == path and other["preview_id"] != base["preview_id"]
    _, extra = _view(c, path, other, metric)
    for suffix in ("/download", "/svg"):
        args = q if suffix == "/download" else dict(q, axis=0)
        for altered in (
            {"metric": {"atoms": [2, 1]}},
            {"preview_id": other["preview_id"]},
            {"geometry_id": extra["geometry_id"]},
            {"updated_at": "changed"},
            {"group_sha256": "0" * 64},
        ):
            reject(c, path + suffix, args | altered)
    reject(c, path + "/svg", dict(q, axis=1), 422)
    reject(c, path + "/download", dict(q, axis=0), 422)
    for key in ("axis", "geometry_id"):
        reject(c, path + "/svg", dict(q, axis=0) | {key: False}, 422)
    store = Store(tmp_path)
    for project, ending in ((p, "frames.xyz"), (child, "s1-xtb.out")):
        f = next(f for f in project["files"] if f["path"].endswith(ending))
        true = store.file(project, f)
        data = true.read_bytes()
        true.write_bytes(data[:-1] + b"?")
        reject(c, path, dict(base, metric=metric))
        reject(c, path + "/download", q)
        reject(c, path + "/svg", dict(q, axis=0))
        true.write_bytes(data)
    _download(c, path, q, v, energy)
    monkeypatch.setattr(Previews, "TTL", 0)
    expired = submit(c, path, **base, metric=metric)
    reject(c, path + "/download", dict(q, geometry_id=expired["geometry_id"]))
    reject(c, path + "/svg", dict(q, geometry_id=expired["geometry_id"], axis=0))
    gone = submit(
        c,
        path.removesuffix("geometry") + "preview",
        **{k: v for k, v in base.items() if k != "preview_id"},
    )
    reject(c, path, dict(base, metric=metric, preview_id=gone["preview_id"]))


def test_only_bounded_typed_conditions_no_client_data(service, simulated):
    c, _ = service
    p = selected(c)[1]
    _run_job(c, _prepare(c, p, 2))
    path, base, _ = _open(c, p)
    for invalid in [
        {"atoms": [1]},
        {"atoms": [True, 2]},
        {"atoms": [1.0, 2]},
        {"atoms": [1, 1]},
        {"atoms": [0, 1]},
        {"atoms": [1, 2, 3, 4, 5]},
        {"atoms": [1, 10]},
        {"atoms": [1, 2], "frame": 1},
        {"atoms": [1, 2], **SHELL},
        {**SHELL, "center": False},
        {**SHELL, "center": 10},
        {**SHELL, "element": "O", "center": 3},
        {**SHELL, "element": "h"},
        {**SHELL, "element": "Li"},
        *[
            {**SHELL, "cutoffs": cs}
            for cs in ([], [0], [True], [-1.0], ["1.0"], [1, 1], [2, 1], [1, 2, 3, 4], [1000001])
        ],
    ]:
        reject(c, path, dict(base, metric=invalid), 422)
    good = dict(base, metric=SHELL)
    for key in ("frame", "position", "value", "xyz", "energy_eh", "system_id_extra", "path"):
        reject(c, path, good | {key: "private-marker"}, 422)
    raw = json.dumps(good)
    headers = {"Content-Type": "application/json"}
    for bad in [raw[:-1] + ',"metric":{}}', raw.replace("0.96", "NaN"), raw.replace("0.96", "1e500")]:
        assert c.post(path, content=bad, headers=headers).status_code == 422
    reject(c, path + "?q=1", good, 422)
    reject(c, path, dict(good, extra="x" * 25000), 413)
    assert c.post(path, json=good, headers={"authorization": "no-auth"}).status_code == 422
    assert c.post(path, json=good, headers={"Origin": "null"}).status_code == 403


def _fixture(elements, blocks, xtb, pbe0=None):
    # Private pure-function fixtures. Only the API tests above can authorize downloads.
    rows, views = [], {}
    methods = []
    for key, series in (("xtb", xtb), ("pbe0", pbe0)):
        if series is not None:
            methods.append(
                {
                    "id": key,
                    "label": key,
                    "version": "synthetic",
                    "zero_frames": [j for j, v in enumerate(series, 1) if v == 0],
                    "count": sum(v is not None for v in series),
                }
            )
    for i, block in enumerate(blocks, 1):
        xyz = f"{len(elements)}\nsynthetic\n" + "".join(
            f"{s} {x} {y} {z}\n" for s, (x, y, z) in zip(elements, block, strict=True)
        )
        digest = sha256(xyz.encode()).hexdigest()
        views[i] = {"origin": {"frame": i, "xyz_sha256": digest}, "xyz": xyz}
        row = {"frame": i, "position": None}
        for key, series in (("xtb", xtb), ("pbe0", pbe0)):
            row[key] = (
                None
                if series is None or series[i - 1] is None
                else {
                    "xyz_sha256": digest,
                    "relative_kj_mol": series[i - 1],
                    "energy_eh": series[i - 1] / 2625.49964,
                }
            )
        rows.append(row)
    p = {"structures": [{"id": "s1", "atoms": [{"element": e} for e in elements]}]}
    data = {
        "rows": rows,
        "warnings": [],
        "source": {
            "atom_count": len(elements),
            "system_id": "s1",
            "source": "trajectory",
            "source_run_id": "c" * 12,
            "source_sha256": "d" * 64,
        },
        "methods": methods,
    }
    return p, data, views


def test_both_sides_of_printed_boundary_and_tie_by_atom_number():
    near, far = 2.099999998, 2.100000002
    assert f"{near:.4f}" == f"{far:.4f}" == "2.1000"
    blocks = [
        [(0, 0, 0), (x, 0, 0), (0, y, 0), (0, 0, z)]
        for x, y, z in ((near, far, near), (far, near, near), (2.1, far, 2.1))
    ]
    p, data, views = _fixture(["Li", "O", "O", "O"], blocks, [1, 0, 0])
    geometry = frame_geometry.analyze(
        p, data, views, frame_geometry.Neighbors(center=1, element="O", cutoffs=[2.09, 2.1, 2.11])
    )
    a, b, c = geometry["rows"]
    assert [a["nearest_atom"], b["nearest_atom"], c["nearest_atom"]] == [2, 3, 2]
    assert all(r["values"][:3] == [0, 2, 3] for r in (a, b, c))
    assert [m["atom"] for m in a["shells"][1]["members"]] == [2, 4]
    assert [m["atom"] for m in b["shells"][1]["members"]] == [3, 4]
    assert b["shells"][1]["entered"] == [3] and b["shells"][1]["left"] == [2]
    assert [i["distance"] for i in a["candidates"]] == [near, far, near]
    assert "未舍入" in str(geometry["warnings"])
    assert [m["distance"] for m in c["shells"][1]["members"]] == [2.1, 2.1]
    files, _ = frame_geometry_export.archive(data, geometry)
    assert json.loads(files["geometry.json"])["rows"] == [a, b, c]
    assert [float(x["distance_angstrom"]) for x in _csv(files, "candidates")][:3] == [near, far, near]
    assert [float(x["distance_angstrom"]) for x in _csv(files, "members")][:2] == [near, near]
    assert [r["members"] for r in _csv(files) if r["axis"] == "1"] == ["2 4", "3 4", "2 4"]


def test_branch_cut_coincident_points_and_undefined_baseline():
    xyz = [
        [(x, 0, 0), (0, 0, 0), (0, 0, 1), (-1, y, 1)]
        for x, y in [(1, 1e-9), (1, -1e-12), (1, 0), (0, 0)]
    ]
    xyz[-1][0] = (0, 0, -1)
    p, data, views = _fixture(["C"] * 4, xyz, [1.2, 1.2, 2.4, 0], [1.2, 0, None, 2])
    result = frame_geometry.analyze(p, data, views, frame_geometry.Measurement(atoms=[1, 2, 3, 4]))
    a, b, c, d = [r["values"][0] for r in result["rows"]]
    assert 179.999 < a < 180 and -180 < b < -179.999 and c == 180 and d is None
    svg = frame_geometry_export.svg(data, result, 0)
    assert str(b) in [node.text for node in ElementTree.fromstring(svg).iter(NS + "text")]
    dots = _markers(svg)
    assert [x.get("data-frame") for x in dots] == ["1", "1", "2", "2", "3"]
    circles = [x.find(NS + "circle") for x in dots if x.get("data-method") == "xtb"]
    assert float(circles[0].get("cx")) > 1049 and float(circles[1].get("cx")) < 113
    assert float(circles[0].get("cy")) == float(circles[1].get("cy")) == 325
    assert data["rows"][3]["xtb"]["relative_kj_mol"] == 0
    assert "左右两端" in svg.decode()
    bad = deepcopy(views)
    bad[2]["xyz"] = bad[1]["xyz"]
    with pytest.raises(Conflict):
        frame_geometry.analyze(p, data, bad, frame_geometry.Measurement(atoms=[1, 2]))


def test_many_frames_preserve_exact_positions_and_small_energy_differences():
    blocks = [[(0, 0, 0), (1 + i * 1e-14, 0, 0)] for i in range(64)]
    p, data, views = _fixture(["H", "H"], blocks, [i * 1e-14 for i in range(64)])
    result = frame_geometry.analyze(p, data, views, frame_geometry.Measurement(atoms=[1, 2]))
    svg = frame_geometry_export.svg(data, result, 0)
    dots = _markers(svg)
    assert len(dots) == 64
    for i, node in enumerate(dots):
        marker = node.find(NS + "circle")
        assert math.isclose(float(marker.get("cy")), 492 - 334 * i / 63, abs_tol=1e-6)
        assert math.isclose(
            float(marker.get("cx")),
            112 + 938 * (blocks[i][1][0] - 1) / (blocks[-1][1][0] - 1),
            abs_tol=1e-6,
        )


def test_only_bounded_package_commit_is_reported(tmp_path, monkeypatch):
    module = frame_geometry_export
    monkeypatch.setattr(module.attribution, "ROOT", tmp_path)
    path = tmp_path / "BUILD.json"
    assert module._commit() is None
    valid = {"commit": "a" * 40, "version": __version__, "source": module.attribution.SOURCE}
    path.write_text(json.dumps(valid))
    assert module._commit() == valid["commit"]
    for bad in ({"commit": "../private-marker"}, {"version": "0.1.0"}, {"source": "private-marker"}):
        path.write_text(json.dumps(valid | bad))
        assert module._commit() is None
    path.write_bytes(b"x" * 66000)
    assert module._commit() is None
