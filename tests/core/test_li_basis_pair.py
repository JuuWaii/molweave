"""Only local test records. Altered geometries use invented arithmetic, never a solver."""

import csv
import io
import json
import math
import threading
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from fractions import Fraction
from xml.etree.ElementTree import fromstring

import pytest
from fastapi.testclient import TestClient

from molweave import __version__, li_basis_pair, li_pair_review
from molweave import li_basis_receive as reader
from molweave._report_zip import Invalid, digest
from molweave.compute import _li_basis as calc
from molweave.compute._common import EH_KJ
from molweave.consent import Previews
from molweave.server import create_app
from tests.compute.li_basis_packet import job, packet, synthetic
from tests.core.test_li_basis_receive import (
    EXPORT,
    OXYGEN,
    SHA,
    TICKET,
    VIEW,
    _historical,
    check,
    download,
)
from tests.core.test_report_check import pack, unpack

LEFT = "X-MolWeave-A-Preview"
RIGHT = "X-MolWeave-B-Preview"
SIZE = "X-MolWeave-A-Bytes"
MAPPING = "X-MolWeave-Mapping"
ASH = "X-MolWeave-A-SHA256"
BSH = "X-MolWeave-B-SHA256"


def moved():
    atoms = job()["atoms"]
    atoms[1][1][1] = -2.35
    return synthetic(atoms, offsets=(0.002, 0.001))


def sides(c, a, b, *, supplied=False):
    h = {
        "Content-Type": "application/octet-stream",
        "X-MolWeave-Check": "confirm",
        MAPPING: "confirm",
        SIZE: str(len(a)),
    }
    for name, key, blob in ((LEFT, ASH, a), (RIGHT, BSH, b)):
        if supplied:
            h[key] = digest(blob).upper()
        h[name] = check(c, blob, **({SHA: h[key]} if supplied else {}))["preview_id"]
    return h


def request(c, body, h, code=200, *, export=False):
    response = c.post(reader.PAIR_DOWNLOAD if export else reader.PAIR, content=body, headers=h)
    assert response.status_code == code, response.content[:180]
    assert response.headers["cache-control"] == "no-store"
    if code != 200:
        assert set(response.json()) == {"error"} and "content-disposition" not in response.headers
        assert "PrivateDemo" not in response.text
        return response.json()["error"]
    if not export:
        return response.json()
    assert response.headers["content-type"] == "application/zip"
    assert (
        response.headers["content-disposition"] == 'attachment; filename="MolWeave-li-basis-pair.zip"'
    )
    return unpack(response.content)


def export_headers(h, summary, oxygen=1, plane="xy"):
    return {**h, TICKET: summary["preview_id"], EXPORT: "confirm", OXYGEN: str(oxygen), VIEW: plane}


def _reference(raw):
    points = json.loads(unpack(raw)["done.json"])["points"]
    values = []
    for pos in (0, 5):
        ab, a, b, ag, bg = [Fraction(p["energy_eh"]) for p in points[pos : pos + 5]]
        raw_energy = ab - a - b
        cp = ab - ag - bg
        values.append((raw_energy, cp, cp - raw_energy))
    return values


def subtract(y, x):
    return [v - u for v, u in zip(y, x, strict=True)]


def test_cross_version_unrounded_arithmetic_and_reverse(service, monkeypatch, tmp_path):
    c, _ = service
    monkeypatch.setattr(calc, "execute", lambda *args, **kwargs: pytest.fail("no SCF"))

    def snapshot():
        return {
            p: (p.stat().st_mtime_ns, digest(p.read_bytes()))
            for p in tmp_path.rglob("*")
            if p.is_file()
        }

    before = snapshot()
    a = _historical(packet())
    b = _historical(moved(), version="0.85.0")
    ab = request(c, a + b, sides(c, a, b, supplied=True))
    ba = request(c, b + a, sides(c, b, a))
    assert ab["kind"] == "li_basis_pair" and ab["version"] == __version__
    assert ab["mapping_confirmed"] and ab["geometry_status"] == "different"
    assert ab["a_sha256"] == ba["b_sha256"] == digest(a)
    assert ab["b_sha256"] == ba["a_sha256"] == digest(b)
    sa, ta = _reference(a)
    sb, tb = _reference(b)
    svp, tzvp = subtract(sb, sa), subtract(tb, ta)
    for key, ref in (
        ("svp", svp),
        ("tzvp", tzvp),
        ("a_delta", subtract(ta, sa)),
        ("b_delta", subtract(tb, sb)),
        ("contrast", subtract(tzvp, svp)),
    ):
        for name, x in zip(("raw", "cp", "bsse"), ref, strict=True):
            assert ab[key][name + "_eh"] == float(x)
            assert ab[key][name + "_kj_mol"] == float(x) * EH_KJ
        if key in ("contrast", "svp", "tzvp"):
            assert ab[key] == {k: -v for k, v in ba[key].items()}
    assert ab["a_delta"] == ba["b_delta"] and ab["b_delta"] == ba["a_delta"]
    assert ab["contrast"]["cp_eh"] < 0 < ab["tzvp"]["cp_eh"] < ab["svp"]["cp_eh"]
    assert ab["distances"][0]["delta_angstrom"] == 2.35 - 1.95 == -ba["distances"][0]["delta_angstrom"]
    assert snapshot() == before


def test_small_difference_survives_identical_display_and_duplicate_semantics(service):
    c, _ = service
    atoms = job()["atoms"]
    a = synthetic(atoms)
    same = request(c, a + a, sides(c, a, a))
    assert same["geometry_status"] == "same_file" and "重复" in same["warnings"][0]
    assert all(x == 0 for k in ("svp", "tzvp", "contrast") for x in same[k].values())
    eps = math.ulp(-83.05)
    b = synthetic(atoms, rid="f00000000001", offsets=(0, eps))
    first, second = check(c, a), check(c, b)
    assert round(first["result"]["tzvp_cp_kj_mol"], 5) == round(second["result"]["tzvp_cp_kj_mol"], 5)
    near = request(c, a + b, sides(c, a, b))
    assert near["geometry_status"] == "same_coordinates"
    assert near["contrast"]["cp_eh"] == eps
    assert near["contrast"]["cp_kj_mol"] == eps * EH_KJ
    rotated = synthetic([[e, [-y + 2, x, z - 1]] for e, (x, y, z) in atoms])
    v = request(c, a + rotated, sides(c, a, rotated))
    assert v["geometry_status"] == "same_distances" and v["max_pair_distance_change_angstrom"] <= 1e-10


def two_waters():
    return [
        ["Li", [0.0, 0.0, 0.0]],
        ["O", [2.0, 0.0, 0.0]],
        ["H", [2.5, 0.8, 0.0]],
        ["H", [2.5, -0.8, 0.0]],
        ["O", [-2.1, 0.0, 0.0]],
        ["H", [-2.6, 0.8, 0.0]],
        ["H", [-2.6, -0.8, 0.0]],
    ]


def test_numbered_distances_export_rebuilt_twice_with_identical_axes(service, monkeypatch):
    c, boot = service
    atoms = two_waters()
    a = synthetic(atoms)
    atoms[0][1][0] = -0.2
    b = synthetic(atoms, rid="dead00000001")
    assert check(c, b)["distances"][0]["oxygen"] == 5
    h = sides(c, a, b, supplied=True)
    inspected = []
    original = reader._inspect

    def record(z):
        inspected.append(z.hashes["geometry.xyz"])
        return original(z)

    monkeypatch.setattr(reader, "_inspect", record)
    view = request(c, a + b, h)
    assert [i["oxygen"] for i in view["distances"]] == [2, 5]
    assert [i["delta_angstrom"] for i in view["distances"]] == pytest.approx([0.2, -0.2])
    for oxygen, plane in ((2, "xy"), (5, "yz"), (5, "xz")):
        files = request(c, a + b, export_headers(h, view, oxygen, plane), export=True)
        checks = files.pop("SHA256SUMS")
        assert checks == "".join(f"{digest(v)}  {k}\n" for k, v in sorted(files.items())).encode()
        m = json.loads(files["manifest.json"])
        assert set(m["files"]) == files.keys() | {"SHA256SUMS"}
        assert m["a_sha256"] == digest(a) and m["b_sha256"] == digest(b)
        report = json.loads(files["pair.json"])
        assert report["selection"]["projection"] == plane and report["selection"]["oxygen"] == oxygen
        assert report["coordinate_export_confirmed"] and report["mapping_confirmed"]
        for prefix, raw in (("A", a), ("B", b)):
            assert report[prefix.lower()]["sha256"] == digest(raw)
            assert report[prefix.lower()]["compared"]
            for name in ("geometry.xyz", "points.csv"):
                assert files[prefix + "/" + name] == unpack(raw)[name]

        def rows(name, files=files):
            return list(csv.DictReader(io.StringIO(files[name].decode("utf-8-sig"))))

        assert [int(r["oxygen"]) for r in rows("distances.csv") if r["selected"] == "True"] == [oxygen]
        assert len(rows("comparison.csv")) == 9
        assert float(rows("comparison.csv")[-1]["cp_eh"]) == view["contrast"]["cp_eh"]
        svg = fromstring(files["pair.svg"])
        assert len(svg.findall(".//{*}line")) == 2 and f"O{oxygen}" in "".join(svg.itertext())
        assert not any(k.endswith((".tcl", ".log", ".html", "job.json", "done.json")) for k in files)
        for secret in (h[LEFT], h[RIGHT], view["preview_id"], boot["token"], "preview_id"):
            assert all(secret.encode() not in content for content in files.values())
    assert inspected == [digest(unpack(k)["geometry.xyz"]) for k in (a, b)] * 4


def test_reject_same_composition_wrong_numbering_and_environment(service):
    c, _ = service
    atoms = two_waters()
    a = synthetic(atoms)
    b = synthetic(job()["atoms"])
    assert "原子数" in request(c, a + b, sides(c, a, b), 422)
    reordered = synthetic([atoms[1], atoms[0], *atoms[2:]])
    assert "元素顺序" in request(c, a + reordered, sides(c, a, reordered), 422)
    atoms[2], atoms[5] = atoms[5], atoms[2]
    swapped = synthetic(atoms)
    assert "邻接" in request(c, a + swapped, sides(c, a, swapped), 422)
    v = check(c, a)
    for lib in ("libxc", "scipy", "numpy"):
        altered = synthetic(two_waters(), versions={**v["result"]["versions"], lib: "99.0"})
        assert "版本" in request(c, a + altered, sides(c, a, altered), 422)
    # Each single ZIP is already validated. Check the cross-side invariants independently as well.
    for k, x in (
        ("cp_fragments", []),
        ("charge", 0),
        ("electrons", 0),
        ("density_fitting", True),
        ("medium", "water"),
        ("grid_level", 4),
        ("conv_tol", 1e-6),
        ("bases", ["fake"]),
    ):
        other = deepcopy(v)
        other["result"][k] = x
        with pytest.raises(Invalid):
            li_basis_pair.compare(v, other)
    other = deepcopy(v)
    other["result"]["levels"][0]["points"][3]["ghost"] = []
    with pytest.raises(Invalid):
        li_basis_pair.compare(v, other)


def test_only_the_two_current_originals_and_consent(service):
    c, _ = service
    a, b = packet(), moved()
    h = sides(c, a, b, supplied=True)
    for changes, status in (
        ({"Content-Type": "application/zip"}, 415),
        ({LEFT: h[RIGHT]}, 422),
        ({RIGHT: ""}, 422),
        ({SIZE: "0"}, 422),
        ({SIZE: "01"}, 422),
        ({SIZE: str(len(a) + len(b))}, 422),
        ({SIZE: str(reader.MAX_UPLOAD + 1)}, 413),
        ({"X-MolWeave-Check": "0"}, 422),
        ({MAPPING: "false"}, 422),
        ({EXPORT: "confirm"}, 422),
        ({ASH: "invalid"}, 422),
        ({BSH: "0" * 64}, 409),
        ({LEFT: h[RIGHT], RIGHT: h[LEFT]}, 409),
        ({SHA: digest(a)}, 422),
        ({"X-MolWeave-Token": "bad"}, 403),
        ({"Origin": "https://example.invalid"}, 403),
        ({"Content-Disposition": "PrivateDemo"}, 422),
        ({"X-Api-Key": "PrivateDemo"}, 422),
    ):
        request(c, a + b, h | changes, status)
    assert (
        c.post(reader.PAIR, content=a + b, headers=[*h.items(), (RIGHT, h[RIGHT])]).status_code == 422
    )
    assert c.post(reader.PAIR + "?x=PrivateDemo", content=a + b, headers=h).status_code == 422
    for key in (ASH, BSH):
        request(c, a + b, {k: v for k, v in h.items() if k != key}, 409)
    request(c, a + b"0" * (reader.MAX_UPLOAD + 1), h, 413)
    request(c, a + a, h, 409)
    request(c, a + b[:-1], h, 409)
    files = unpack(b)
    files.pop("points.csv")
    request(c, a + pack(files), h, 409)
    check(c, pack(files), 422)
    result = request(c, a + b, h)
    export = export_headers(h, result)
    for field in (MAPPING, EXPORT, VIEW, OXYGEN):
        temporary = export_headers(h, request(c, a + b, h))
        request(c, a + b, {k: v for k, v in temporary.items() if k != field}, 422, export=True)
        request(c, a + b, temporary, 409, export=True)
    request(c, a + b, export | {OXYGEN: "2"}, 422, export=True)
    request(c, a + b, export, 409, export=True)


def test_origin_order_session_revocation_and_expiry(service, tmp_path, monkeypatch):
    c, _ = service
    a, b = packet(), moved()
    h = sides(c, a, b)
    first = request(c, a + b, h)
    export = export_headers(h, first)
    reversed_h = h | {LEFT: h[RIGHT], RIGHT: h[LEFT], SIZE: str(len(b))}
    request(c, b + a, export_headers(reversed_h, first), 409, export=True)
    request(c, a + b, export, 409, export=True)
    now = export_headers(h, request(c, a + b, h))
    second = sides(c, a, b)
    request(c, a + b, now | {RIGHT: second[RIGHT]}, 409, export=True)
    current = export_headers(h, request(c, a + b, h))
    with TestClient(
        create_app(tmp_path / "empty"), base_url="http://127.0.0.1:8765", client=("127.0.0.1", 4070)
    ) as other:
        other.headers["X-MolWeave-Token"] = other.get("/api/bootstrap").json()["token"]
        request(other, a + b, current, 409, export=True)
    assert c.post(reader.DISCARD, json={"preview_id": h[RIGHT]}).status_code == 200
    request(c, a + b, current, 409, export=True)
    second_export = export_headers(second, request(c, a + b, second))
    request(c, a + b, second_export, export=True)
    assert c.post(reader.DISCARD, json={"preview_id": second_export[TICKET]}).status_code == 200
    request(c, a + b, second_export, 409, export=True)
    monkeypatch.setattr(Previews, "TTL", 0)
    expired = check(c, a)
    monkeypatch.setattr(Previews, "TTL", 600)
    request(c, a + b, second | {LEFT: expired["preview_id"]}, 409)
    monkeypatch.setattr(Previews, "TTL", 0)
    request(c, a + b, second, 409)


def test_discard_either_side_during_export_and_concurrent_click(service, monkeypatch):
    c, _ = service
    a, b = packet(), moved()
    h = sides(c, a, b)
    headers = export_headers(h, request(c, a + b, h))
    arrived, resume = threading.Event(), threading.Event()
    original = li_pair_review.archive

    def wait(*args):
        response = original(*args)
        arrived.set()
        assert resume.wait(8)
        return response

    monkeypatch.setattr(li_pair_review, "archive", wait)
    with ThreadPoolExecutor(max_workers=1) as pool:
        for cancel in (False, True):
            arrived.clear()
            resume.clear()
            late = pool.submit(request, c, a + b, headers, 409 if cancel else 200, export=True)
            try:
                assert arrived.wait(8)
                request(c, a + b, headers, 409, export=True)
                if cancel:
                    assert c.post(reader.DISCARD, json={"preview_id": h[LEFT]}).status_code == 200
            finally:
                resume.set()
            late.result()


def test_single_and_pair_tickets_are_not_interchangeable(service):
    c, _ = service
    a, b = packet(), moved()
    h = sides(c, a, b)
    p = request(c, a + b, h)
    authorized = export_headers(h, p)
    request(c, a + b, authorized | {TICKET: h[LEFT]}, 409, export=True)
    download(c, a, p, 409)
    # Neither invalid request can cancel the valid grant for the other purpose.
    download(c, a, {"preview_id": h[LEFT]})
    request(c, a + b, authorized, export=True)
    request(c, a + b, authorized | {OXYGEN: "0", TICKET: h[RIGHT]}, 422, export=True)
    download(c, a, p, 422, **{VIEW: "wrong"})
    request(c, a + b, authorized, export=True)
