"""Synthetic monomers only. Exercise the loopback API without an engine or network."""

import csv
import hashlib
import io
import json
import math
import threading
from concurrent.futures import ThreadPoolExecutor
from itertools import combinations
from zipfile import ZipFile

import numpy as np
import pytest
from fastapi.testclient import TestClient

from molweave import assembly, consent
from molweave.assembly_geometry import inspect
from molweave.compute import _run, _water
from molweave.server import create_app
from molweave.visual.formats import read_xyz
from tests.core.test_workbench import submit

ROOT = "/api/assembly/"
A = "3\nWater A (Angstrom)\nO 0 0 0\nH 0.9572 0 0\nH -0.2390 0.9270 0\n"
B = "3\nWater B (Angstrom)\nO 0 0 0\nH 0.5860 0.7570 0\nH 0.5860 -0.7570 0\n"
ETHANOL = """9
Alcohol (Angstrom)
O 0 0 0
C 1.42 0 0
C 1.96 1.42 0
H -.32 .9 0
H 1.8 -.5 .89
H 1.8 -.5 -.89
H 1.6 1.94 .88
H 1.6 1.94 -.88
H 3.04 1.42 0
"""
# Hand-built, nonplanar 2-butanol. C2 has four different substituents.
ALCOHOL = """15
2-butanol
C -.9 -.9 -.9
C 0 0 0
O -.8 .8 .8
C .9 -.9 .9
C 1.8 -1.8 0
H -.3 -1.5 -1.5
H -1.5 -.3 -1.5
H -1.5 -1.5 -.3
H .6 .6 -.6
H -1.35 1.35 .25
H 1.5 -.3 1.5
H .3 -1.5 1.5
H 2.4 -1.2 -.6
H 2.4 -2.4 .6
H 1.2 -2.4 -.6
"""


def spec(a=A, b=B, **options):
    return {
        "a": {"xyz": a, "charge": 0, "multiplicity": 1, "confirmed": True},
        "b": {"xyz": b, "charge": 0, "multiplicity": 1, "confirmed": True},
        "anchor_a": 1,
        "anchor_b": 1,
        "distance": 2.9,
        "direction": "+x",
        "from_a": None,
        "align_b": None,
        "twist": 0,
    } | options


def model(**kw):
    return assembly._preview(assembly.Placement(**spec(**kw)))


def coordinates(text):
    return np.array([[a[k] for k in "xyz"] for a in read_xyz(text).atoms])


def sha(text):
    return hashlib.sha256(text.encode()).hexdigest()


def transfer(c, data):
    v = submit(c, ROOT + "preview", **data)
    t = {"input": data, "preview_id": v["preview_id"], "xyz_sha256": v["xyz_sha256"], "confirmed": True}
    return v, t


def test_water_order_and_nearest_are_not_the_anchor(service, tmp_path):
    c, _ = service
    original = {p: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()}
    a = "\ufeff" + A.replace("Water A (Angstrom)", "中文单体 单位=Å").replace(
        "0.9572", "9.57200D-1"
    ).replace("\n", "\r\n")
    b = B.replace(
        "Water B (Angstrom)", "PubChem CID 962 | 3D model | Angstrom | SDF SHA-256=" + "b" * 64
    )
    p = spec(a, b)
    r = c.post(ROOT + "inspect", json={"xyz": a})
    assert r.status_code == 200 and "no-store" in r.headers["cache-control"]
    v, t = transfer(c, p)
    assert v["a"] == r.json() and v["a"]["sha256"] == sha(a)
    assert v["a"]["formula"] == "H2O" and v["b"]["electrons"] == 10
    assert v["water_pair"] and v["fragments"] == [[1, 2, 3], [4, 5, 6]]
    assert v["expires_in"] == 600 and v["xyz_sha256"] == sha(v["xyz"])
    assert "9.57200E-1" in v["xyz"] and "中文单体" not in v["xyz"] and "CID" not in v["xyz"]
    assert v["anchor"] == {"a": 1, "b": 1, "global_a": 1, "global_b": 4, "distance": 2.9}
    assert v["nearest"] == {
        "a": 2,
        "b": 1,
        "global_a": 2,
        "global_b": 4,
        "distance": pytest.approx(1.9428),
    }
    result = c.post(ROOT + "download", json=t)
    assert result.status_code == 200 and "no-store" in result.headers["cache-control"]
    with ZipFile(io.BytesIO(result.content)) as z:
        assert z.read("A.xyz") == a.encode() and z.read("B.xyz") == b.encode()
        assert z.read("combined.xyz") == v["xyz"].encode()
        info = json.loads(z.read("assembly.json"))
        assert [s["sha256"] for s in info["sources"]] == [sha(a), sha(b)]
        assert [s["user_confirmed"] for s in info["sources"]] == [True, True]
        for k in ("parameters", "xyz_sha256", "fragments", "axis", "nearest", "anchor", "transform"):
            assert v[k] == info[k]
        rows = list(csv.DictReader(io.StringIO(z.read("atoms.csv").decode("utf-8-sig"))))
        assert [int(r["global_index"]) for r in rows] == list(range(1, 7))
        assert [(r["fragment"], int(r["local_index"])) for r in rows if r["anchor"] == "1"] == [
            ("A", 1),
            ("B", 1),
        ]
        np.testing.assert_array_equal(
            [[float(r[f"model_{k}_A"]) for k in "xyz"] for r in rows], coordinates(v["xyz"])
        )
        files = json.loads(z.read("manifest.json"))["files"]
        assert sorted(z.namelist()) == files and "README.txt" in files and "LICENSE" in files
        sums = {
            name: s
            for s, name in (row.split("  ") for row in z.read("SHA256SUMS").decode().splitlines())
        }
        assert set(sums) == set(files) - {"SHA256SUMS"}
        for name, digest in sums.items():
            content = z.read(name)
            assert hashlib.sha256(content).hexdigest() == digest
            assert t["preview_id"].encode() not in content and str(tmp_path).encode() not in content
    receipt = submit(c, ROOT + "apply", **t)
    assert receipt == {
        "xyz": v["xyz"],
        "xyz_sha256": sha(v["xyz"]),
        "format": "xyz",
        "role": "complex",
        "fragments": v["fragments"],
        "water_pair": True,
        "charge": 0,
        "multiplicity": 1,
    }
    for action in ("apply", "download"):
        assert c.post(ROOT + action, json=t).status_code == 409
    assert {p: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()} == original


@pytest.mark.parametrize(
    ("second", "plan", "direction"),
    [
        (B, "pbe0-svp", "氢键结合能与几何、频率"),
        (ETHANOL, "xtb-gfn2", "GFN2-xTB 刚性片段间距离序列"),
    ],
)
def test_independent_new_project_and_existing_plans(service, second, plan, direction):
    c, _ = service
    _, t = transfer(c, spec(b=second))
    draft = submit(c, ROOT + "apply", **t)
    assert draft["water_pair"] is (second == B)
    p = submit(
        c,
        "/api/projects",
        name="双片段初猜",
        direction=direction,
        solvent="",
        systems=[
            {
                "name": "复合物",
                "role": draft["role"],
                "format": draft["format"],
                "charge": draft["charge"],
                "multiplicity": draft["multiplicity"],
                "text": draft["xyz"],
                "fragments": draft["fragments"],
            }
        ],
    )
    assert not p["selected_plan_id"] and not p["results"]
    base = "/api/projects/" + p["id"]
    selected = submit(c, base + "/select", plan_id=plan)
    assert selected["selected_plan_id"] == plan and not selected["results"]
    assert (
        selected["systems"][0]["text"] == draft["xyz"]
        and selected["systems"][0]["fragments"] == draft["fragments"]
    )
    choice = next(x for x in selected["plans"] if x["id"] == plan)
    assert choice["ready"]
    if plan == "pbe0-svp":
        assert choice["method"] == "PBE0" and choice["basis"] == "def2-SVP"
        assert "反平衡" in choice["title"] and "pyscf" in choice["engines"]
        # Generate the real worker input without running it. The density job
        # binds the two fragment groups to the exact accepted model bytes.
        structures = _run._structures(selected, choice, "pyscf")
        [(sid, stem, data)] = _run._open_jobs(selected, choice, structures)
        assert (sid, stem) == ("s1", "s1-pyscf")
        job = json.loads(data)
        _water.validate_job(job)
        assert job["density_difference"]["source_sha256"] == draft["xyz_sha256"]
        assert job["fragments"] == draft["fragments"]
        assert job["grid_level"] == 3 and job["unit"] == "Angstrom"
        assert [key for key, _, _ in _water.steps(job)] == [
            "system",
            "fragment_1",
            "ghost_1",
            "fragment_2",
            "ghost_2",
        ]
    else:
        scan = submit(
            c,
            base + "/xtb/preview",
            plan_id=plan,
            source="distance",
            scan={
                "anchor_a": 1,
                "anchor_b": 4,
                "start_angstrom": 2.6,
                "stop_angstrom": 3.8,
                "count": 7,
            },
        )
        assert scan["distances_angstrom"] == pytest.approx([2.6, 2.8, 3, 3.2, 3.4, 3.6, 3.8])


@pytest.mark.parametrize("direction", ["+x", "-x", "+y", "-y", "+z", "-z", "atom"])
def test_right_handed_arbitrary_placement_and_inverse(direction):
    p = model(
        a=B,
        b=ALCOHOL,
        anchor_b=2,
        align_b=3,
        anchor_a=2,
        from_a=3 if direction == "atom" else None,
        direction=direction,
        distance=9.25,
        twist=-71.125,
    )
    xyz = coordinates(p["xyz"])
    a, b = coordinates(B), coordinates(ALCOHOL)
    np.testing.assert_array_equal(xyz[: len(a)], a)
    placed = xyz[len(a) :]
    axis = (
        a[1] - a[2]
        if direction == "atom"
        else np.eye(3)["xyz".index(direction[1])] * (-1 if direction[0] == "-" else 1)
    )
    axis /= np.linalg.norm(axis)
    target = a[1] + axis * 9.25
    np.testing.assert_allclose(placed[1], target, atol=1e-12, rtol=0)
    np.testing.assert_allclose(
        placed[2] - placed[1], axis * np.linalg.norm(b[2] - b[1]), atol=2e-12, rtol=0
    )
    m = p["transform"]
    r = np.array(m["rotation"])
    assert np.linalg.det(r) == pytest.approx(1, abs=1e-12)
    np.testing.assert_allclose((placed - m["target"]) @ r + m["pivot"], b, atol=2e-12, rtol=0)
    for i, j in combinations(range(len(b)), 2):
        assert math.dist(placed[i], placed[j]) == pytest.approx(math.dist(b[i], b[j]), abs=2e-12)

    def signed(q):
        return np.linalg.det(q[[0, 2, 3]] - q[1])

    assert abs(signed(b)) > 1 and signed(placed) == pytest.approx(signed(b), abs=1e-11)
    assert not p["water_pair"] and p["fragments"][1] == list(range(4, 19))
    assert p["anchor"]["global_b"] == 5 and p["anchor"]["b"] == 2


def test_parallel_antiparallel_twist_and_b_translation():
    for sign in (1, -1):
        p = model(b=A, align_b=2, twist=sign * 90)
        assert coordinates(p["xyz"])[-1] == pytest.approx([2.661, 0, sign * 0.927], abs=1e-12)
    for delta in ("1.0E-12", "-1.0E-16", "0"):
        anti = model(
            b=A.replace("0.9572 0 0", "0.9572 " + delta + " 0"), align_b=2, direction="-x", distance=5
        )
        assert coordinates(anti["xyz"])[4] == pytest.approx([-5.9572, 0, 0], abs=2e-12)
        assert anti["transform"]["determinant"] == pytest.approx(1)
    np.testing.assert_allclose(anti["transform"]["rotation"], np.diag([-1, -1, 1]), atol=1e-12)
    translated = (
        "3\nMoved\nO 9123.025 -9000 8111\nH 9123.611 -8999.243 8111\nH 9123.611 -9000.757 8111\n"
    )
    for align in (None, 3):
        args = {
            "direction": "atom",
            "from_a": 3,
            "anchor_b": 2,
            "align_b": align,
            "distance": 6,
            "twist": 127,
        }
        unshifted = model(**args)
        shifted = model(b=translated, **args)
        assert unshifted["xyz"] == shifted["xyz"]
        assert unshifted["b"]["sha256"] != shifted["b"]["sha256"]
    assert "近接触" in model(distance=2.2)["warnings"][0]
    with pytest.raises(ValueError, match="增大锚距"):
        model(distance=1.4)


def test_exact_translation_at_inspection_boundaries():
    # Synthetic H-H intervals at both geometric screening limits. Binary
    # subtraction of the raw positions alone would reject the shifted copies.
    def pair(x1, x2):
        return f"2\nhydrogen\nH {x1} 0 0\nH {x2} 0 0\n"

    for original, moved in (
        (pair("0", ".50"), pair("0.07", "0.57")),
        (pair("0", ".806"), pair("8999", "8999.806")),
    ):
        p = model(b=original, distance=5)
        shifted = model(b=moved, distance=5)
        assert p["xyz"] == shifted["xyz"]
        assert p["nearest"] == shifted["nearest"]
        assert p["warnings"] == shifted["warnings"]
    for invalid in (pair("0.07", "0.5699999"), pair("8999", "8999.8060001")):
        with pytest.raises(ValueError):
            model(b=invalid, distance=5)


def test_general_axis_and_explicit_twist_order():
    # A2 → A1 has nonzero x,y,z. B1 → B2 initially along +x.
    p = model(a=ALCOHOL, b=A, direction="atom", from_a=2, align_b=2, distance=6, twist=90)
    a, b = coordinates(ALCOHOL), coordinates(A)
    direction = a[0] - a[1]
    axis = direction / np.linalg.norm(direction)
    placed = coordinates(p["xyz"])[len(a) :]
    np.testing.assert_allclose(p["axis"], axis, atol=1e-12, rtol=0)
    # Independent construction: shortest rotation = two plane reflections, then
    # +90 degrees around the target by the vector triple product.
    u = np.array([1.0, 0.0, 0.0])
    normal = (u + axis) / np.linalg.norm(u + axis)
    align = (np.eye(3) - 2 * np.outer(normal, normal)) @ (np.eye(3) - 2 * np.outer(u, u))
    for source, final in zip(b, placed, strict=True):
        aligned = align @ source
        expected = a[0] + 6 * axis + np.cross(axis, aligned) + axis * np.dot(axis, aligned)
        assert final == pytest.approx(expected, abs=2e-12)
    assert p["nearest"]["global_a"] <= 15 < p["nearest"]["global_b"]


def test_limits_and_all_cross_contacts():
    # Exercise the exact maximum and the last possible atom index with a
    # synthetic regular ring of 21 CH2 groups and one O (64 atoms).
    coords = []
    for i in range(22):
        phi = i * math.pi / 11
        x, y = 5.2 * math.cos(phi), 5.2 * math.sin(phi)
        if i == 0:
            coords.append(f"O {x} {y} 0")
        else:
            coords.extend([f"C {x} {y} 0", f"H {x} {y} 1.09", f"H {x} {y} -1.09"])
    ring = "64\nsize fixture\n" + "\n".join(coords) + "\n"
    p = model(a=ring, b=ring, distance=20, anchor_a=64, anchor_b=64, direction="+z")
    assert p["fragments"] == [list(range(1, 65)), list(range(65, 129))]
    assert p["anchor"]["global_b"] == 128 and p["anchor"]["distance"] == 20
    assert p["nearest"]["distance"] == pytest.approx(17.82)
    with pytest.raises(ValueError):
        inspect(ring.replace("64\n", "65\n") + "H 0 0 0\n")
    h2 = "2\nhydrogen\nH 0 0 0\nH .74 0 0\n"
    assert model(a=h2, b=h2, distance=1, direction="+z", twist=-180)["nearest"]["a"] == 1


@pytest.mark.parametrize(
    "header",
    [
        "",
        "non-periodic Units=Angstrom",
        "unit=Å",
        "units: Angstroms",
        "Unit=Angstrom",
        "非周期 单位为埃",
        "water 0 1",
        "charge = 0 multiplicity=1",
        "水 电荷0 多重度1",
    ],
)
def test_neutral_annotations(header):
    assert inspect(A.replace("Water A (Angstrom)", header))["atom_count"] == 3


@pytest.mark.parametrize(
    "header",
    [
        "PBC=TTT",
        'Lattice="3 0 0 0 3 0 0 0 3"',
        "周期 xyz",
        "单位=nm",
        "Units=bohr",
        "au",
        "fractional coordinates",
        "Units=furlong",
        "Å / ps",
        "碳酸根",
        "zwitterionic",
        "Units=Å units=cm",
        "Properties=species:S:1:pos:R:3",
        "0 3",
        "water 1 1",
        "水 总电荷=-1",
        "spin=1",
        "open-shell",
        "OH⁻",
        "ammonium",
        "H2O +1",
        "cationic",
        "ionized",
        "H2O+",
        "multiplicity=3",
        "NH4+",
        "镁离子",
        "[O-]",
        "spin multiplicity 2",
        "https://example.invalid/test",
        "token=TEST",
        "/home/hidden/data.xyz",
        "D:\\draft\\molecule.xyz",
        "hidden\u202e",
        "control\x1d",
        "x" * 513,
    ],
)
def test_reject_conflicting_or_unsafe_annotations(header):
    with pytest.raises(ValueError):
        inspect(A.replace("Water A (Angstrom)", header))


@pytest.mark.parametrize(
    "text",
    [
        A + B,
        A.rstrip() + " extra\n",
        A.replace("3\n", "2\n"),
        A.replace("O 0", "Gh 0"),
        A.replace("0.9572", "1e-500"),
        A.replace("0.9572", "NaN"),
        A.replace("0.9572", "-inf"),
        A.replace("0.9572", "1e999"),
        A.replace("0.9572", "0.00001"),
        A.replace("0.9572", "0"),
        A.replace("0.9572", "10001"),
        A.replace("0.9572", "9999"),
        A.replace("0.9572", "0." + "9" * 48),
        "2\n\nO 0 0 0\nO 1.22 0 0",
        "2\n\nO 0 0 0\nH 1 0 0",
        "1\n\nHe 0 0 0",
        "2\n\nNa 0 0 0\nCl 2.3 0 0",
        "2\n\nH 0 0 0\nD .75 0 0",
    ],
)
def test_reject_unusable_geometry(text):
    with pytest.raises(ValueError):
        inspect(text)


def test_strict_api_limits_states_and_permissions(service):
    c, _ = service
    path = ROOT + "preview"
    p = spec()
    for patch in (
        {"anchor_a": False},
        {"anchor_b": "1"},
        {"anchor_a": 4},
        {"anchor_b": 0},
        {"twist": 181},
        {"twist": True},
        {"align_b": 1},
        {"align_b": 4},
        {"direction": "atom", "from_a": 1},
        {"direction": "atom"},
        {"from_a": 2},
        {"direction": "Y"},
        {"distance": 20.00001},
        {"distance": 0.9999},
        {"distance": 1.4},
        {"distance": True},
        {"project_id": "test"},
        {"b": p["b"] | {"charge": False}},
        {"b": p["b"] | {"multiplicity": 3}},
        {"a": p["a"] | {"charge": 1}},
        {"b": p["b"] | {"confirmed": 1}},
    ):
        assert c.post(path, json=p | patch).status_code == 422, patch
    for side in "ab":
        assert c.post(path, json=p | {side: p[side] | {"confirmed": False}}).status_code == 403
    for header in ({"authorization": "no"}, {"x-molweave-key": "no"}):
        assert c.post(path, json=p, headers=header).status_code == 422
    assert c.post(path + "?id=1", json=p).status_code == 422
    assert c.post(path, json=p, headers={"origin": "https://example.invalid"}).status_code == 403
    assert c.post(path, json=p, headers={"x-molweave-token": "bad"}).status_code == 403
    for xyz in ("0" * 32769, "水" * 11000):
        assert c.post(ROOT + "inspect", json={"xyz": xyz}).status_code == 413
    for body, status in (
        (b'{"xyz":"a","xyz":"b"}', 422),
        (b"\xff", 422),
        (b"[" * 3000, 422),
        (b'{"xyz":NaN}', 422),
        (b" " * 196609, 413),
    ):
        assert (
            c.post(
                ROOT + "inspect", content=body, headers={"Content-Type": "application/json"}
            ).status_code
            == status
        )
    secret = "ALocalOnlyMarker"
    r = c.post(path, json=p | {"a": p["a"] | {"xyz": A.replace("0.9572", secret)}})
    assert r.status_code == 422 and secret not in r.text


def test_original_bytes_authorization_and_staleness(service, monkeypatch, tmp_path):
    c, _ = service
    p = spec()
    altered = spec(a=A.replace("Water A", "Another name"))
    assert model()["xyz_sha256"] == model(a=altered["a"]["xyz"])["xyz_sha256"]
    for update, status in (
        ({"input": altered}, 409),
        ({"input": spec(twist=45)}, 409),
        ({"xyz_sha256": "0" * 64}, 409),
        ({"confirmed": False}, 403),
        ({"extra": True}, 422),
        ({"confirmed": "true"}, 422),
    ):
        _, body = transfer(c, p)
        assert c.post(ROOT + "download", json=body | update).status_code == status
        assert c.post(ROOT + "apply", json=body).status_code == 409
    _, first = transfer(c, p)
    _, second = transfer(c, p)
    submit(c, ROOT + "discard", preview_id=first["preview_id"])
    assert c.post(ROOT + "apply", json=first).status_code == 409
    with TestClient(
        create_app(tmp_path / "restart"), base_url="http://127.0.0.1:8765", client=("127.0.0.1", 4071)
    ) as alt:
        alt.headers["x-molweave-token"] = alt.get("/api/bootstrap").json()["token"]
        assert alt.post(ROOT + "download", json=second).status_code == 409
    assert c.post(ROOT + "download", json=second).status_code == 200
    clock = consent.time.monotonic() + 601
    monkeypatch.setattr(consent, "time", type("Clock", (), {"monotonic": lambda: clock}))
    assert c.post(ROOT + "apply", json=second).status_code == 409


def test_revocation_during_export_and_duplicate_apply(service, monkeypatch):
    c, _ = service
    _, t = transfer(c, spec())
    started, finish = threading.Event(), threading.Event()
    original = assembly.archive

    def blocked(p, v):
        content = original(p, v)
        started.set()
        assert finish.wait(10)
        return content

    monkeypatch.setattr(assembly, "archive", blocked)
    with ThreadPoolExecutor(2) as pool:
        pending = pool.submit(c.post, ROOT + "download", json=t)
        try:
            assert started.wait(10)
            submit(c, ROOT + "discard", preview_id=t["preview_id"])
        finally:
            finish.set()
        response = pending.result(10)
        assert response.status_code == 409 and b"PK\x03\x04" not in response.content
        _, new = transfer(c, spec())
        replies = [pool.submit(c.post, ROOT + "apply", json=new) for _ in range(2)]
        assert sorted(r.result(10).status_code for r in replies) == [200, 409]
