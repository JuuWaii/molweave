"""Geometry axes use independent, synthetic projects with replayable single-point files."""

import csv
import io
import json
import math
from decimal import Decimal
from hashlib import sha256
from itertools import permutations
from pathlib import Path
from xml.etree import ElementTree

import pytest

from molweave import __version__, workflow
from molweave import sibling_geometry as geo
from molweave.consent import Previews
from molweave.models import NewProject
from molweave.storage import Store
from tests.core.sibling_fixture import from_xyz, geometry_seed, point
from tests.core.test_frame_project import reject, snapshot
from tests.core.test_instances import request, server
from tests.core.test_report_check import unpack
from tests.core.test_sibling_energy import _grant, _index, _pick, _query, _route
from tests.core.test_site_energy import _post
from tests.core.test_workbench import submit

HEIGHT = {"kind": "height", "atoms": [1, 2, 3, 4]}


def _read(*frames, kind="height", ids=(1, 2, 3, 4)):
    models = [
        {"coordinates": xyz, "index": i, "original_sha256": str(i) * 64}
        for i, xyz in enumerate(frames, 1)
    ]
    metric = geo.Metric(kind=kind, atoms=list(ids))
    axis = geo.measure(metric, ["O", "H", "O", "H"], models)
    assert axis["unit"] == ("Å" if kind in ("height", "distance") else "°")
    assert all(bool(v["reason"]) == (v["value"] is None) for v in axis["values"])
    return [v["value"] for v in axis["values"]]


def test_signed_height_oblique_plane_orientation_and_rigid_motion():
    # Plane z=x+y. Use a cyclic permutation of Cartesian axes and a translation.
    xyz = [(0, 0, 1), (0, 0, 0), (1, 0, 1), (0, 1, 1)]
    translated = [(y + 83, z - 12, x + 34) for x, y, z in xyz]
    reflected = [(y, x, z) for x, y, z in xyz]
    plane = [(4, -2, 2), *xyz[1:]]
    for cycle in permutations((2, 3, 4)):
        sign = 1 if cycle in ((2, 3, 4), (3, 4, 2), (4, 2, 3)) else -1
        h = sign / math.sqrt(3)
        assert _read(xyz, translated, reflected, plane, ids=(1, *cycle)) == pytest.approx([h, h, -h, 0])
    assert _read([(0, 0, -1e-14), *xyz[1:]])[0] == pytest.approx(-1e-14 / math.sqrt(3), abs=1e-28)


def test_undefined_guards_preserve_sign_and_plane_permutation():
    x = (0, 1, -1)
    a, b = (0, 0, 0), (2, 0, 0)
    # A very long side also exercises the minimum-sine guard independently.
    for cycle in permutations((2, 3, 4)):
        assert (
            _read(
                *[[x, a, b, c] for c in (a, b, (1, 0, 0), (1, 1e-8, 0), (1000, 1e-6, 0))],
                ids=(1, *cycle),
            )
            == [None] * 5
        )
    assert _read([x, a, b, (1, 1.1e-8, 0)]) == [-1.0]


def test_missing_or_non_finite_coordinates_are_not_measurements():
    for wrong in ([], [(1, 2, 3)] * 3, [(1, 2, math.inf)] * 4, [(math.nan, 0, 0)] * 4):
        with pytest.raises(ValueError, match="模型坐标"):
            _read(wrong)


def test_angle_arms_distance_and_torsion_branch_cut():
    points = [(0, 1, 0), (0, 0, 0), (1, 0, 0)]
    xyz = [*points, (1, 0, 1)]
    assert _read(xyz, kind="distance", ids=(1, 4)) == pytest.approx([math.sqrt(3)])
    assert _read(xyz, kind="angle", ids=(1, 2, 3)) == [90]
    assert _read(xyz, kind="angle", ids=(2, 1, 3)) == [45]
    assert _read([*points, points[0]], kind="angle", ids=(4, 1, 2)) == [None]
    assert _read(
        xyz, [*points, (1, 0, -1)], [*points, (1, -1, 0)], [*points, (2, 0, 0)], kind="dihedral"
    ) == [90, -90, 180, None]
    left, right = _read(*[[*points, (1, -1, z)] for z in (-1e-10, 1e-10)], kind="dihedral")
    assert -180 < left < -179.99 < 179.99 < right < 180


def _archive(blob, view, private):
    files = unpack(blob)
    assert len(files) == 13
    assert {s[66:]: s[:64] for s in files["SHA256SUMS"].decode().splitlines()} == {
        k: sha256(b).hexdigest() for k, b in files.items() if k != "SHA256SUMS"
    }
    assert all(token.encode() not in b for token in private for b in files.values())
    data = json.loads(files["comparison.json"])
    axis = view["geometry"]
    assert data["version"] == __version__
    assert data["geometry"] == axis and data["reference"] == view["reference"]
    assert data["rows"] == [
        {k: v for k, v in r.items() if k not in ("project_id", "run_id")} for r in view["rows"]
    ]
    table = list(csv.DictReader(io.StringIO(files["energies.csv"].decode("utf-8-sig"))))
    for r, t, v in zip(data["rows"], table, axis["values"], strict=True):
        assert t == dict(
            {k: str(x) for k, x in r.items()},
            reference_index=str(view["reference"]),
            metric=axis["metric"]["kind"],
            atoms=" ".join(map(str, axis["metric"]["atoms"])),
            unit=axis["unit"],
            value="" if v["value"] is None else str(v["value"]),
            reason=v["reason"],
            original_sha256=v["original_sha256"],
        )
    svg = ElementTree.fromstring(files["energies.svg"])
    assert not any("href" in k or k.startswith("on") for node in svg.iter() for k in node.attrib)
    for tag in ("script", "image", "polyline", "foreignObject"):
        assert not svg.findall(".//{*}" + tag)
    assert axis["label"] in "".join(svg.itertext()) and axis["label"] in files["README.txt"].decode()
    glyphs = svg.findall(".//{*}circle[@data-index]")
    assert [int(p.attrib["data-index"]) for p in glyphs] == [
        v["index"] for v in axis["values"] if v["value"] is not None
    ]
    return {int(p.attrib["data-index"]): (float(p.attrib["cx"]), float(p.attrib["cy"])) for p in glyphs}


def test_http_original_atoms_manual_order_reference_and_restart(tmp_path):
    root = tmp_path / "projects"
    ids = geometry_seed(root)
    db = Store(root)
    before = snapshot(root)
    previous = ticket = None
    for trial in range(2):
        anchor = db.load(ids["parent"] if not trial else ids["children"][2])
        path = _route(anchor)
        with server(root, tmp_path / f"loop-{trial}.log") as (_, port):
            token = request(port, "/api/bootstrap")["token"]
            if trial:
                _post(port, token, previous + "export", ticket, 409)
            listing = request(port, path + "list", {"updated_at": anchor["updated_at"]}, token)
            byid = {m["project_id"]: m for m in listing["projects"]}
            order = (1, 3, 0, 5, 2, 4)
            q = _query(
                listing, *[_pick(byid[ids["children"][i]]) for i in order], ref=4 if trial else 3
            )
            a = request(port, path + "atoms", q, token)
            assert set(a) == {"elements", "models"} and a["elements"] == ["N", "H", "H", "H"]
            metric = HEIGHT if not trial else {"kind": "height", "atoms": [1, 2, 4, 3]}
            q["metric"] = metric
            v = request(port, path + "preview", q, token)
            g = v["geometry"]
            assert g["metric"] == metric and g["elements"] == a["elements"] and g["unit"] == "Å"
            expected = [-0.2, 0.3, 0.3, None, 0.0, 0.3]
            for i, (pick, m, row, r) in enumerate(
                zip(q["selections"], a["models"], v["rows"], g["values"], strict=True), 1
            ):
                assert m["index"] == r["index"] == row["index"] == i
                for name in ("project_id", "run_id"):
                    assert m[name] == pick[name] == row[name]
                xyz = db.load(m["project_id"])["systems"][0]["text"]
                assert m["coordinates"] == [
                    list(map(float, line.split()[1:])) for line in xyz.splitlines()[2:]
                ]
                assert m["original_sha256"] == r["original_sha256"] == sha256(xyz.encode()).hexdigest()
                assert m["xyz_sha256"] == row["xyz_sha256"] != r["original_sha256"]
                value = expected[i - 1]
                if value is None:
                    assert r["value"] is None and "共线" in r["reason"]
                else:
                    assert r["value"] == (-value if trial else value) and not r["reason"]
                e0 = Decimal(v["rows"][q["reference"] - 1]["energy_eh"])
                assert Decimal(row["relative_kj_mol"]) == (Decimal(row["energy_eh"]) - e0) * Decimal(
                    "2625.49964"
                )
            ticket = dict(q, preview_id=v["preview_id"], confirmed=True)
            blob = _post(port, token, path + "export", ticket, 200)
            _post(port, token, path + "export", ticket, 409)
            dots = _archive(
                blob,
                v,
                [
                    ids["parent"],
                    *ids["children"],
                    token,
                    v["preview_id"],
                    "Synthetic geometry",
                    "coordinates",
                    "合成四原子模型",
                    *[row["run_id"] for row in v["rows"]],
                ],
            )
            assert dots[2] == dots[3] and dots[3][0] == dots[6][0] and dots[3][1] < dots[6][1]
            assert (dots[5][0] - dots[1][0]) / (dots[2][0] - dots[1][0]) == pytest.approx(0.4)
            assert (dots[1][0] > dots[2][0]) == bool(trial)
            previous = path
            ticket = dict(ticket, preview_id=request(port, path + "preview", q, token)["preview_id"])
    assert {
        k: v for k, v in snapshot(root).items() if Path(k).parts[0] in [ids["parent"], *ids["children"]]
    } == before


@pytest.fixture
def family(service, tmp_path):
    c, _ = service
    db = Store(tmp_path)
    p = workflow.create(db, NewProject(name="示意分子", direction="气相基态单点能"))
    for h in (0.421234567891234, -0.2):
        model = from_xyz(db, p, f"4\nprivate-marker\nN 0 1 {h}\nH 1 0 0\nH 0 0 0\nH -1 0 0\n")
        point(db, model, -55.10)
    index = _index(c, p)
    return c, db, p, _query(index, *map(_pick, index["projects"]))


def test_only_server_can_measure_explicit_valid_atoms(family):
    c, _, p, q = family
    path = _route(p)
    assert c.post(path + "atoms", json=q, headers={"X-MolWeave-Token": "invalid"}).status_code == 403
    reject(c, path + "atoms", dict(q, metric=HEIGHT), 422)
    reject(c, path + "atoms", dict(q, coordinates=[]), 422)
    reject(c, path + "atoms", dict(q, updated_at="old"))
    reject(c, path + "preview", dict(q, geometry={"values": [2, 4]}), 422)
    for metric in (
        None,
        {},
        {"kind": "volume", "atoms": [1, 2, 3, 4]},
        {**HEIGHT, "value": 1},
        {**HEIGHT, "label": "private-marker"},
        {"kind": "distance", "atoms": [1, 2, 3]},
        {"kind": "angle", "atoms": [1, 2]},
        {"kind": "dihedral", "atoms": [1, 2, 3]},
        *[
            {"kind": "height", "atoms": a}
            for a in (
                [1, 2, 3, 4, 5],
                [1, 2, 3],
                [1, 2, 1, 4],
                [1, 2, 3, 5],
                [-1, 2, 3, 4],
                [0, 2, 3, 4],
                [True, 2, 3, 4],
                [1, 2, "3", 4],
                [1, 2, 3, 4.0],
            )
        ],
    ):
        reject(c, path + "preview", dict(q, metric=metric), 422)
    a = submit(c, path + "atoms", **q)
    assert "private-marker" not in str(a)
    assert {x["coordinates"][0][2] for x in a["models"]} == {0.421234567891234, -0.2}
    assert "geometry" not in submit(c, path + "preview", **q)


def test_axis_bound_to_one_consent_and_replayed_originals(family, monkeypatch):
    c, db, p, q = family
    path = _route(p)
    axis = dict(q, metric=HEIGHT)
    for change in (
        {"metric": {"kind": "dihedral", "atoms": HEIGHT["atoms"]}},
        {"metric": dict(HEIGHT, atoms=[1, 2, 4, 3])},
        {"selections": list(reversed(q["selections"]))},
        {"reference": 2},
    ):
        ticket = _grant(c, p, axis)
        reject(c, path + "export", {**ticket, **change})
        reject(c, path + "export", ticket)
    ticket = _grant(c, p, axis)
    reject(c, path + "export", {k: v for k, v in ticket.items() if k != "metric"})
    reject(c, path + "export", dict(_grant(c, p, q), metric=HEIGHT))
    reject(c, path + "export", dict(_grant(c, p, axis), confirmed=False), 403)
    revoked = _grant(c, p, axis)
    good = _grant(c, p, axis)
    submit(c, path + "revoke", preview_id=revoked["preview_id"])
    reject(c, path + "export", revoked)
    assert c.post(path + "export", json=good).status_code == 200
    model = db.load(q["selections"][0]["project_id"])
    for suffix in ("original.xyz", "s1-pyscf.out"):
        ticket = _grant(c, p, axis)
        src = db.file(model, next(f for f in model["files"] if f["path"].endswith(suffix)))
        saved = src.read_bytes()
        src.write_bytes(b"!" + saved[1:])
        reject(c, path + "atoms", q)
        reject(c, path + "preview", axis)
        reject(c, path + "export", ticket)
        src.write_bytes(saved)
        reject(c, path + "export", ticket)
    monkeypatch.setattr(Previews, "TTL", -1)
    reject(c, path + "export", _grant(c, p, axis))


def test_constant_axes_true_zero_and_all_undefined_are_distinct(family):
    c, _, p, q = family
    path = _route(p)
    for metric, expected in [
        ({"kind": "distance", "atoms": [2, 4]}, 2),
        ({"kind": "angle", "atoms": [2, 3, 4]}, 180),
        (dict(HEIGHT, atoms=[3, 2, 1, 4]), 0),
        (HEIGHT, None),
        ({"kind": "dihedral", "atoms": [1, 2, 3, 4]}, None),
    ]:
        view = submit(c, path + "preview", **q, metric=metric)
        v = view["geometry"]["values"]
        assert all(Decimal(r["relative_kj_mol"]) == 0 for r in view["rows"])
        if expected is not None:
            assert [r["value"] for r in v] == [expected] * 2
        else:
            assert all(r["value"] is None and "共线" in r["reason"] for r in v)
        ticket = dict(q, metric=metric, preview_id=view["preview_id"], confirmed=True)
        blob = c.post(path + "export", json=ticket)
        assert blob.status_code == 200
        dots = _archive(blob.content, view, ["private-marker"])
        if expected is not None:
            assert dots[1] == dots[2]
        else:
            assert dots == {}
            assert "所有模型的横坐标均未定义" in unpack(blob.content)["energies.svg"].decode()
