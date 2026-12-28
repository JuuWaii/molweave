"""Periodic images on the recorded input only. No CP2K, files from other users or network."""

import csv
import io
import json
import math
from hashlib import sha256
from itertools import product
from xml.etree import ElementTree
from zipfile import ZipFile

import numpy as np
import pytest

from molweave import __version__, attribution
from molweave.consent import Previews
from molweave.periodic_images import Unsupported, enumerate_images
from molweave.visual.formats import read_xyz
from tests.core.test_frame_project import reject, snapshot
from tests.core.test_workbench import start, submit
from tests.visual.test_structure import CIF, POSCAR

UNIT = [[1, 0, 0], [0, 1, 0], [0, 0, 1]]
ZERO = [0, 0, 0]
XYZ = """3
Lattice="3 0 0 0 3 0 0 0 18" pbc="T T T" private-marker
Si 6.25 0 0
O -2.75 0 17.5
O 11 0 0
"""


def test_all_images_far_layers_exact_boundary_and_same_atom():
    radii = [math.nextafter(1, 0), 1, 3]
    data = enumerate_images(UNIT, [ZERO], ["Si"], 1, "Si", radii)
    assert [s["count"] for s in data["shells"]] == [0, 6, 122]
    assert data["shells"][-1] == {
        "cutoff": 3,
        "count": 122,
        "atom_count": 1,
        "self_count": 122,
        "shifted_count": 122,
    }
    expected = sorted(
        (math.hypot(*shift), list(shift))
        for shift in product(range(-3, 4), repeat=3)
        if 0 < sum(s * s for s in shift) <= 9
    )
    assert [(r["distance"], r["shift"]) for r in data["images"]] == expected
    assert [r["id"] for r in data["images"]] == list(range(1, 123))


@pytest.mark.parametrize("handedness", [1, -1])
def test_skew_unwrapped_cell_matches_brute_force(handedness):
    cell = np.array([[2, 0, 0], [1.875, 0.3125, 0], [0.375, -0.125, handedness * 2.5]])
    coords = np.array([[9.125, -0.625, 2.875], [-4, 0.25, -6.125], [0.125, -0.5, 3.0]])
    elements = ["Si", "O", "Si"]
    data = enumerate_images(cell.tolist(), coords.tolist(), elements, 1, None, [0.75, 1, 2.125])
    # Independent search, much wider than required; all components are dyadic.
    shifts = np.array(list(product(range(-22, 23), range(-22, 23), range(-6, 7))))
    expected = []
    for i, point in enumerate(coords, 1):
        vec = point - coords[0] + shifts @ cell
        for j in np.flatnonzero(np.linalg.norm(vec, axis=1) <= 2.125):
            if i != 1 or np.any(shifts[j]):
                expected.append((math.hypot(*vec[j]), i, shifts[j].tolist(), vec[j].tolist()))
    actual = [(r["distance"], r["atom"], r["shift"], r["delta"]) for r in data["images"]]
    assert actual == sorted(expected)
    assert any(max(map(abs, r[2])) > 5 for r in expected)
    assert all(0 <= x < 1 for x in -np.array(data["origin"]) @ np.linalg.inv(cell))
    oxygen = enumerate_images(cell.tolist(), coords.tolist(), elements, 1, "O", [2.125])
    assert [r["shift"] for r in oxygen["images"]] == [r[2] for r in actual if r[1] == 2]


def test_rebase_only_changes_shift_reference_and_not_inclusion():
    cell = [[2, 0, 0], [0, 3, 0], [0, 0, 11]]
    coords = [[0.5, 0, 0], [0.5, 1, 0], [0.5, -1, 0]]
    offsets = [[45000, -1000, 1], [-10000, 700, -4], [0, 9, 5]]
    moved = (np.array(coords) + np.array(offsets) @ cell).tolist()
    a, b = [enumerate_images(cell, p, ["Si", "O", "O"], 1, "O", [1, 2, 4.5]) for p in (coords, moved)]
    assert a["origin"] == b["origin"] == [-0.5, 0, 0]
    assert a["shells"][0]["shifted_count"] == 0 and b["shells"][0]["shifted_count"] == 2
    for left, right in zip(a["images"], b["images"], strict=True):
        delta = np.subtract(offsets[0], offsets[left["atom"] - 1])
        assert dict(left, shift=(np.array(left["shift"]) + delta).tolist()) == right


def test_cutoff_is_not_a_tolerance_even_in_last_digit():
    positions = [ZERO, [2.1, 0, 0], [math.nextafter(2.1, math.inf), 0, 0], [-2.1, 0, 0]]
    data = enumerate_images((np.eye(3) * 8).tolist(), positions, ["Si", "O", "O", "O"], 1, "O", [2.1])
    assert [r["atom"] for r in data["images"]] == [2, 4]
    # An unwrapped position with a large cancelling fractional translation.
    data = enumerate_images(
        [[0.125, 0, 0], [0, 5, 0], [0, 0, 5]],
        [[0, 0, 0], [99999.9375, 0, 0]],
        ["Si", "O"],
        1,
        "O",
        [0.0625],
    )
    assert [r["shift"] for r in data["images"]] == [[-800000, 0, 0], [-799999, 0, 0]]


@pytest.mark.parametrize(
    ("cell", "positions", "cutoffs", "why"),
    [
        ([[1, 0, 0], [1, 1e-4, 0], [0, 0, 2]], [ZERO], [1], "退化"),
        ([[1, 0, 0], [1, 0, 0], [0, 0, 1]], [ZERO], [1], "退化"),
        ([[0.01, 0, 0], [0, 0.01, 0], [0, 0, 0.01]], [ZERO], [1], "退化"),
        ([[0.05, 0, 0], [0, 1, 0], [0, 0, 1]], [[99999, 0, 0]], [1], "平移"),
        ([[0.125, 0, 0], [0, 1, 0], [0, 0, 1]], [[90000, 0, 0], [-90000, 0, 0]], [1], "平移"),
        (UNIT, [ZERO], [35], "候选"),
        (UNIT, [ZERO], [10], "4096"),
        (UNIT, [ZERO, [1, 0, 0]], [1], "重合"),
        (UNIT, [ZERO] * 2001, [1], "2000"),
        (UNIT, [[100001, 0, 0]], [1], "有限"),
        (UNIT, [[1e-120, 0, 0]], [1], "过小"),
        (UNIT, [[math.inf, 0, 0]], [1], "有限"),
        (UNIT, [ZERO], [math.nan], "半径"),
        (UNIT, [ZERO], [1, True], "半径"),
    ],
)
def test_reject_instead_of_truncate(cell, positions, cutoffs, why):
    with pytest.raises(Unsupported, match=why):
        enumerate_images(cell, positions, ["Si"] * len(positions), 1, None, cutoffs)


def _create(service, *systems):
    client, _ = service
    p = submit(
        client,
        "/api/projects",
        name="private-marker",
        direction="晶体硅 电子结构",
        systems=[
            {"name": "private-marker", "format": fmt, "text": text, "role": role}
            for fmt, text, role in systems
        ],
    )
    return client, "/api/projects/" + p["id"], p


def _args(p, **extra):
    return {
        "plan_id": p["selected_plan_id"],
        "updated_at": p["updated_at"],
        "system_id": "s1",
        "center": 1,
        "element": None,
        "cutoffs": [2.3, 2.5, 4],
        **extra,
    }


def _view(c, base, p, **extra):
    args = _args(p, **extra)
    prefix = base + "/periodic-neighbors/"
    result = submit(c, prefix + "preview", **args)
    assert result.pop("expires_in") == 600
    return prefix + "download", dict(args, preview_id=result.pop("preview_id")), result


def _download(c, url, args):
    reply = c.post(url, json=args)
    assert reply.status_code == 200, reply.text[:100]
    assert reply.headers["content-type"] == "application/zip"
    assert '"MolWeave-periodic-neighbors.zip"' in reply.headers["content-disposition"]
    with ZipFile(io.BytesIO(reply.content)) as z:
        assert not z.testzip()
        return {name: z.read(name) for name in z.namelist()}


def _csv(raw):
    return list(csv.DictReader(io.StringIO(raw.decode("utf-8-sig"))))


@pytest.mark.parametrize("plan", [None, "cp2k-pbe", "cp2k-pbe-d3"])
def test_silicon_verified_and_exported_without_project_write(service, tmp_path, plan):
    c, base, p = _create(
        service, ("poscar", POSCAR.replace("Silicon", "private-marker /folder"), "bulk")
    )
    if plan:
        p = submit(c, base + "/select", plan_id=plan)
    before = snapshot(tmp_path)
    path, args, data = _view(c, base, p)
    assert [s["count"] for s in data["shells"]] == [0, 4, 16]
    assert [s["atom_count"] for s in data["shells"]] == [0, 4, 7]
    assert [s["shifted_count"] for s in data["shells"]] == [0, 3, 12]
    assert data["images"][0]["distance"] == pytest.approx(math.sqrt(3) * 5.43 / 4)
    assert data["images"][0]["atom"] == 5
    files = _download(c, path, args)
    assert snapshot(tmp_path) == before and c.get(base).json() == p
    assert not any(
        token.encode() in blob
        for blob in files.values()
        for token in ("private-marker", str(tmp_path), args["preview_id"], service[1]["token"], p["id"])
    )
    assert json.loads(files["neighbors.json"]) == data
    manifest = json.loads(files["manifest.json"])
    assert manifest["files"] == sorted(files)
    assert manifest["kind"] == "periodic-neighbors" and manifest["version"] == __version__
    assert manifest["source"] == data["source"]
    assert manifest["software"] == attribution.ATTRIBUTION
    assert set(attribution.notices()) <= files.keys()
    assert "software/CITATION.cff" in files
    assert manifest["source"]["structure_sha256"] == sha256(files["cell.xyz"]).hexdigest()
    assert manifest["source"]["source_sha256"] == sha256(p["systems"][0]["text"].encode()).hexdigest()
    assert files["SHA256SUMS"].decode().splitlines() == [
        sha256(blob).hexdigest() + "  " + n for n, blob in sorted(files.items()) if n != "SHA256SUMS"
    ]
    assert [int(s["count"]) for s in _csv(files["shells.csv"])] == [0, 4, 16]
    cell = read_xyz(files["cell.xyz"].decode())
    assert cell.cell == data["cell"] and cell.atoms == p["structures"][0]["atoms"]
    for row, item in zip(_csv(files["images.csv"]), data["images"], strict=True):
        assert int(row["id"]) == item["id"]
        v = np.array([cell.atoms[int(row["atom"]) - 1][k] for k in "xyz"])
        v += np.array([int(row[k]) for k in "hkl"]) @ cell.cell
        assert item["delta"] == [float(row["d" + k]) for k in "xyz"] == v.tolist()
        assert float(row["distance"]) == item["distance"] == math.hypot(*v)
    for i, n in enumerate([0, 4, 16], 1):
        local = read_xyz(files[f"shell-{i}.xyz"].decode())
        assert not any(local.pbc) and len(local.atoms) == n + 1
        assert [[a[k] for k in "xyz"] for a in local.atoms] == [ZERO] + [
            r["delta"] for r in data["images"][:n]
        ]
        svg = files[f"shell-{i}.svg"]
        assert ElementTree.fromstring(svg).tag.endswith("svg")
        assert not any(token in svg for token in (b"<script", b"href=", b"foreignObject", b"<!DOCTYPE"))
        assert manifest["source"]["structure_sha256"].encode() in svg


def test_multiple_systems_cif_and_vacuum_slab(service):
    c, base, p = _create(service, ("cif", CIF, "bulk"), ("xyz", XYZ, "surface"))
    url, args, view = _view(c, base, p, cutoffs=[2.5])
    assert [r["atom"] for r in view["images"]] == [2]
    assert any("CIF" in text for text in view["warnings"])
    reject(c, url, dict(args, system_id="s2"))
    url, args, view = _view(c, base, p, system_id="s2", cutoffs=[0.5, 1.5], element="O")
    assert view["origin"] == [-0.25, 0, 0]
    assert view["images"] == [
        {
            "id": 1,
            "atom": 2,
            "element": "O",
            "shift": [3, 0, -1],
            "delta": [0, 0, -0.5],
            "distance": 0.5,
        },
        {
            "id": 2,
            "atom": 3,
            "element": "O",
            "shift": [-2, 0, 0],
            "delta": [-1.25, 0, 0],
            "distance": 1.25,
        },
    ]
    assert any("真空" in text for text in view["warnings"])
    files = _download(c, url, args)
    assert not any(b"private-marker" in blob for blob in files.values())
    assert read_xyz(files["cell.xyz"].decode()).atoms == p["structures"][1]["atoms"]


def test_dense_view_omits_only_from_drawing(service):
    c, base, p = _create(service, ("xyz", '1\nLattice="1 0 0 0 1 0 0 0 1"\nSi 0 0 0', "bulk"))
    url, args, data = _view(c, base, p, element="Si", cutoffs=[3])
    assert len(data["images"]) == 122
    files = _download(c, url, args)
    assert "省略 26" in files["shell-1.svg"].decode()
    assert len(_csv(files["images.csv"])) == 122
    assert len(read_xyz(files["shell-1.xyz"].decode()).atoms) == 123
    reject(c, base + "/periodic-neighbors/preview", _args(p, cutoffs=[10]), 422)


@pytest.mark.parametrize(
    ("fmt", "text", "role"),
    [
        ("xyz", XYZ.replace("T T T", "T T F"), "surface"),
        ("xyz", "2\n\nSi 0 0 0\nO 1.5 0 0", "primary"),
        ("xyz", XYZ, "macromolecule"),
        ("smiles", "CC", "primary"),
    ],
)
def test_nonperiodic_and_unsupported_rejected(service, fmt, text, role):
    c, base, p = _create(service, (fmt, text, role))
    reject(c, base + "/periodic-neighbors/preview", _args(p), 422)


def test_request_guards_and_strict_numbers(service):
    c, base, p = start(service, "poscar")
    path = base + "/periodic-neighbors/preview"
    args = _args(p)
    for change in [
        {"center": True},
        {"center": 1.0},
        {"center": "1"},
        {"center": 0},
        {"center": 9},
        {"element": "O"},
        {"element": "si"},
        {"element": False},
        {"element": "Si2"},
        {"system_id": "../../private-marker"},
        {"plan_id": {}},
        {"updated_at": 1},
        {"file": "private-marker"},
        {"xyz": "private-marker"},
        {"preview_id": "0" * 32},
        *(
            {"cutoffs": v}
            for v in [
                [],
                [0],
                [1.1, 0.9],
                [1, 1],
                [1, 2, 3, 4],
                [None],
                [True],
                [1, False],
                [-0.5],
                [50.0001],
                ["2"],
                {"a": 1},
            ]
        ),
    ]:
        reject(c, path, args | change, 422)
    for key in args:
        reject(c, path, {k: v for k, v in args.items() if k != key}, 422)
    raw = json.dumps(args)
    for invalid in (
        raw[:-1] + ',"center":1}',
        "null",
        "[",
        "[" * 1500 + "1" + "]" * 1500,
        raw.replace("2.3", "NaN"),
        raw.replace("2.3", "1e600"),
    ):
        assert (
            c.post(path, content=invalid, headers={"content-type": "application/json"}).status_code
            == 422
        )
    reject(c, path + "?center=2", args, 422)
    reject(c, path, args | {"unknown": "x" * 5000}, 413)
    for key in ("authorization", "x-api-key"):
        assert c.post(path, json=args, headers={key: "private-marker"}).status_code == 422
    for key in ("X-MolWeave-Token", "Origin"):
        assert c.post(path, json=args, headers={key: "private-marker"}).status_code == 403


def test_ticket_scope_project_revision_and_ttl(service, monkeypatch):
    c, base, p = start(service, "poscar")
    path, args, _ = _view(c, base, p)
    for change in [
        {"center": 2},
        {"element": "Si"},
        {"cutoffs": [2.5, 4]},
        {"cutoffs": [2.2, 2.5, 4]},
        {"system_id": "s2"},
        {"plan_id": None},
        {"updated_at": "old"},
        {"preview_id": "a" * 32},
    ]:
        reject(c, path, args | change)
    _, other, p2 = start(service, "poscar")
    reject(c, other + "/periodic-neighbors/download", dict(_args(p2), preview_id=args["preview_id"]))
    grid = submit(c, base + "/cp2k/grid/preview", plan_id=p["selected_plan_id"])
    reject(c, path, dict(args, preview_id=grid["preview_id"]))
    reject(
        c,
        base + "/cp2k/grid/inputs",
        {"plan_id": p["selected_plan_id"], "preview_id": args["preview_id"]},
    )
    assert _download(c, path, args)
    monkeypatch.setattr(Previews, "TTL", 0)
    expired = submit(c, base + "/periodic-neighbors/preview", **_args(p))
    reject(c, path, dict(args, preview_id=expired["preview_id"]))


def test_plan_change_and_reopening_legacy_records(service, tmp_path):
    c, base, p = _create(service, ("poscar", POSCAR, "bulk"))
    path, args, _ = _view(c, base, p)
    current = submit(c, base + "/select", plan_id="cp2k-pbe")
    reject(c, path, args)
    reject(c, path, _args(current) | {"preview_id": args["preview_id"]})
    doc = tmp_path / p["id"] / "project.json"
    raw = json.loads(doc.read_bytes())
    raw["version"] = "0.47.0"
    doc.write_text(json.dumps(raw), encoding="utf-8")
    before = snapshot(tmp_path)
    url, args, data = _view(c, base, current)
    assert data["shells"][1]["count"] == 4
    files = _download(c, url, args)
    assert json.loads(files["manifest.json"])["project_version"] == "0.47.0"
    assert snapshot(tmp_path) == before


def test_download_rechecks_files_and_snapshot(service, tmp_path):
    c, base, p = start(service, "poscar")
    url, args, _ = _view(c, base, p)
    folder = tmp_path / p["id"]
    doc = folder / "project.json"
    initial = doc.read_bytes()
    project = json.loads(initial)
    artifacts = [
        f
        for f in project["files"]
        if f["path"].endswith(("-original.poscar", ".xyz", "-atoms.csv")) and f["scope"] == "structure"
    ]
    assert len(artifacts) == 3
    for item in artifacts:
        raw = folder / "files" / item["bundle"] / item["path"]
        data = raw.read_bytes()
        raw.unlink()
        reject(c, url, args)
        raw.write_bytes(b"x" + data[1:])
        reject(c, url, args)
        raw.write_bytes(data)
    for field, value in [
        ("scope", "input"),
        ("id", "a" * 32),
        ("kind", "out"),
        ("system_id", "s2"),
        ("run_id", "1" * 12),
        ("path", "structures/s1/private-marker"),
    ]:
        original = artifacts[0].copy()
        artifacts[0][field] = value
        doc.write_text(json.dumps(project), encoding="utf-8")
        reject(c, url, args)
        artifacts[0].clear()
        artifacts[0].update(original)
    for attr in (
        "atoms",
        "xyz",
        "cell",
        "original",
        "source",
        "system",
        "raw_plus_stored",
        "swap",
        "double",
    ):
        bad = json.loads(initial)
        st = bad["structures"][0]
        if attr == "atoms":
            st["atoms"][0]["x"] += 0.1
        elif attr == "cell":
            st["cell"][2][2] = 5.2
        elif attr == "system":
            bad["systems"][0]["text"] = "private-marker"
        elif attr == "swap":
            st["atoms"].reverse()
        elif attr == "double":
            bad["structures"].append(st)
        elif attr == "raw_plus_stored":
            bad["systems"][0]["text"] = st["original"] = POSCAR.replace("5.43", "5.42")
        else:
            st[attr] = "private-marker"
        doc.write_text(json.dumps(bad), encoding="utf-8")
        reject(c, url, args)
        reject(c, base + "/periodic-neighbors/preview", _args(p))
    doc.write_bytes(initial)
    assert _download(c, url, args)


def test_periodic_zip_does_not_use_changed_reissued_group(service, tmp_path):
    c, base, p = start(service, "poscar")
    url, args, _ = _view(c, base, p)
    # Replace saved manifest by another complete, individually valid structure
    # and matching files without changing the public revision marker.
    _, _, p2 = _create(service, ("poscar", POSCAR.replace("5.43", "5.50"), "bulk"))
    folder = tmp_path / p["id"]
    doc = folder / "project.json"
    other = tmp_path / p2["id"]
    project = json.loads(doc.read_bytes())
    replaced = json.loads((other / "project.json").read_bytes())
    (project["structures"], project["systems"]) = (replaced["structures"], replaced["systems"])
    project["files"] = replaced["files"]
    for group in (other / "files").iterdir():
        group.rename(folder / "files" / group.name)
    doc.write_text(json.dumps(project), encoding="utf-8")
    reject(c, url, args)
    assert _view(c, base, p)[2]["cell"][0][0] == 5.50
