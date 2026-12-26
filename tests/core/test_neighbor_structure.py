"""A bounded, read-only overlay drawn from an explicitly selected original XYZ frame."""

import json
import math

import pytest
from fastapi.testclient import TestClient

from molweave import assistant, ensemble, neighbors
from molweave.jobs import Jobs
from molweave.server import create_app
from molweave.storage import Store, encode
from tests.core.test_frequencies import _file
from tests.core.test_neighbors import DOWNLOAD, MARKER, PAGE, PREVIEW, ROUTE, query, tree
from tests.core.test_trajectory import water
from tests.core.test_trajectory_batch import BatchDesk, source
from tests.core.test_workbench import submit

VIEW = ROUTE + "/structure"


def choose(desk, project, *, frame=2, cutoff_index=1, focus_atom=5):
    args = query(project)
    return dict(
        args,
        preview_id=desk.post(PREVIEW, args)["preview_id"],
        frame=frame,
        cutoff_index=cutoff_index,
        focus_atom=focus_atom,
    )


def test_original_points_only_when_requested_and_export_can_verify_again(
    service, tmp_path, monkeypatch
):
    d = BatchDesk(service)
    p = source(d)
    before = tree(tmp_path)
    args = query(p)
    raw = d.state["xtb_trajectory_example"]["text"].splitlines()

    def forbidden(*args, **kwargs):
        pytest.fail("Unexpected file write, job, model request or structure read")

    with monkeypatch.context() as guard:
        guard.setattr(ensemble, "neighbor_structure", forbidden)
        preview = d.post(PREVIEW, args)
        h = dict(args, preview_id=preview["preview_id"])
        page = d.post(PAGE, dict(h, section="frame", frame=2, offset=0))
        assert "xyz" not in json.dumps([page, preview])
        saved = d.c.post(d.url + DOWNLOAD, json=h).content
        assert saved.startswith(b"PK")

    for fn, name in (
        (Jobs, "submit"),
        (assistant, "advise"),
        (Store, "save"),
        (Store, "transaction"),
    ):
        monkeypatch.setattr(fn, name, forbidden)
    for frame in (2, 3, 1):
        request = dict(h, frame=frame, cutoff_index=1, focus_atom=5)
        response = d.c.post(d.url + VIEW, json=request)
        assert response.status_code == 200
        assert response.headers["cache-control"] == "no-store"
        data = response.json()
        assert d.post(VIEW, request) == data
        assert {key: data[key] for key in request} == request
        assert set(data) == set(request) | {
            "previous_frame",
            "cutoff",
            "center_element",
            "center_xyz",
            "candidate_count",
            "count",
            "previous_count",
            "entered",
            "left",
            "retained",
            "limit",
            "omitted",
            "atoms",
            "warnings",
        }
        assert data["cutoff"] == 2.1 and data["center_element"] == "Li"
        assert data["limit"] == 48 and data["omitted"] == 0
        assert [
            data[n]
            for n in ("previous_frame", "previous_count", "count", "entered", "left", "retained")
        ] == {
            1: [None, None, 2, None, None, None],
            2: [1, 2, 2, 1, 1, 1],
            3: [2, 2, 0, 0, 2, 0],
        }[frame]
        assert {a["atom"]: a["status"] for a in data["atoms"]} == {
            1: {2: "initial", 5: "outside", 8: "initial"},
            2: {2: "retained", 5: "entered", 8: "left"},
            3: {2: "left", 5: "left", 8: "outside"},
        }[frame]

        def point(number, atom):
            return [float(x) for x in raw[(number - 1) * 26 + 1 + atom].split()[1:]]

        assert data["center_xyz"] == point(frame, 24)
        for a in data["atoms"]:
            assert set(a) == {"atom", "xyz", "distance", "previous_distance", "status"}
            assert a["xyz"] == point(frame, a["atom"])
            assert a["distance"] == math.dist(a["xyz"], data["center_xyz"])
            prev = None if frame == 1 else math.dist(point(frame - 1, 24), point(frame - 1, a["atom"]))
            assert a["previous_distance"] == prev
    # At 2.3 Å O5 was already inside on frame 1, and O8 leaves. At 2.5 Å all stay.
    at_two = d.post(VIEW, dict(h, frame=2, cutoff_index=2))
    assert (at_two["focus_atom"], at_two["entered"], at_two["retained"], at_two["left"]) == (
        None,
        0,
        2,
        1,
    )
    at_three = d.post(VIEW, dict(h, frame=2, cutoff_index=3, focus_atom=None))
    assert [a["status"] for a in at_three["atoms"]] == ["retained"] * 3
    assert saved == d.c.post(d.url + DOWNLOAD, json=h).content
    assert d.c.get(d.url).json() == p and tree(tmp_path) == before


def test_boundary_translation_and_private_titles_without_saved_measurements(service):
    c, path, _, _ = water(service)
    text = "".join(
        f"6\r\n{MARKER} <script> /test/private.xyz\r\n"
        f"O {origin} 0 0\r\nH {origin} 1 0\r\nH {origin} -1 0\r\n"
        f"O {origin} 0 {z}\r\nH {origin} 1 {z}\r\nH {origin} -1 {z}\r\n"
        for origin, z in ((100, "2.000000000001"), (-35, "2"), (27, "1.999999999999"))
    )
    p = submit(c, path + "/trajectory", system_id="s1", text=text)
    q = query(p, 1, "O", [2])
    h = dict(q, preview_id=submit(c, path + PREVIEW, **q)["preview_id"], cutoff_index=1)
    for n, origin in enumerate((100, -35, 27), 1):
        v = submit(c, path + VIEW, **h, frame=n)
        assert v["center_xyz"] == [origin, 0, 0]
        assert len(v["atoms"]) == 1 and v["candidate_count"] == 1
        a = v["atoms"][0]
        assert a["atom"] == 4 and a["xyz"][0] == origin
        assert a["status"] == ["outside", "entered", "retained"][n - 1]
        assert a["distance"] == [2.000000000001, 2, 1.999999999999][n - 1]
        for hidden in (
            MARKER,
            "<script>",
            "private.xyz",
            p["id"],
            p["direction"],
            "previous_xyz",
            text,
        ):
            assert hidden not in json.dumps(v, ensure_ascii=False)


def test_one_view_requires_an_unambiguous_local_selection(service):
    d = BatchDesk(service)
    p = source(d)
    args = choose(d, p)
    for key, values in (
        ("frame", [False, True, None, "1", 0, 4, 1.0, 2001]),
        ("cutoff_index", [True, 0, "2", 1.0, None, 4, -1]),
        ("focus_atom", [False, True, 24, 1, 0, -1, 2.0, "5", 25, 20001]),
        ("preview_id", [None, MARKER]),
    ):
        for v in values:
            assert MARKER not in str(d.post(VIEW, {**args, key: v}, 422))
    for key in (
        "preview_id",
        "cutoff_index",
        "frame",
        "center",
        "system_id",
        "run_id",
        "trajectory_sha256",
    ):
        d.post(VIEW, {k: v for k, v in args.items() if k != key}, 422)
    for key in (
        "text",
        "xyz",
        "path",
        "cutoff",
        "coordinates",
        "view",
        "offset",
        "consent",
        "api_key",
        MARKER,
    ):
        assert MARKER not in str(d.post(VIEW, {**args, key: MARKER}, 422))
    for route in (PREVIEW, PAGE, DOWNLOAD):
        d.post(route, args, 422)
    url = d.url + VIEW
    assert d.c.get(url).status_code == 405
    assert d.c.post(url + "?frame=1", json=args).status_code == 422
    for headers, status in (
        ({"Authorization": MARKER}, 422),
        ({"X-API-Key": MARKER}, 422),
        ({"Origin": "null"}, 403),
        ({"Sec-Fetch-Site": "cross-site"}, 403),
        ({"X-MolWeave-Token": "TEST"}, 403),
    ):
        r = d.c.post(url, json=args, headers=headers)
        assert r.status_code == status and MARKER not in r.text
    assert d.c.post(url, json=args | {"title": MARKER * 250}).status_code == 413
    for raw in (
        '{"frame":3,' + json.dumps(args)[1:],
        '{"focus_atom":8,' + json.dumps(args)[1:],
        json.dumps(args).replace("[2.1,", "[NaN,"),
        "[" * 1600 + "]" * 1600,
        b"\xff",
    ):
        r = d.c.post(url, content=raw, headers={"Content-Type": "application/json"})
        assert r.status_code == 422 and MARKER not in r.text
    assert d.c.get(d.url).json() == p


def test_structure_cannot_cross_the_selected_trajectory_session_or_project(service, tmp_path):
    d = BatchDesk(service)
    former = source(d)
    p = source(d, measurements=False)
    args = choose(d, p)
    for changes in (
        {"system_id": "s2"},
        {"plan_id": "other"},
        {"run_id": query(former)["run_id"]},
        {"element": "C"},
        {"center": 2},
        {"cutoffs": [2.1]},
        {"trajectory_sha256": "0" * 64},
        {"preview_id": d.preview()["preview_id"]},
    ):
        d.post(VIEW, dict(args, **changes), 409)
    other = BatchDesk(service)
    second = source(other)
    other.post(VIEW, args, 409)
    other.post(VIEW, args | query(second), 409)
    assert d.post(VIEW, args)["frame"] == 2
    with TestClient(
        create_app(tmp_path), base_url="http://127.0.0.1:8765", client=("127.0.0.1", 4321)
    ) as new:
        new.headers["X-MolWeave-Token"] = new.get("/api/bootstrap").json()["token"]
        assert new.post(d.url + VIEW, json=args).status_code == 409
    source(d)
    d.post(VIEW, args, 409)


def test_each_export_rechecks_current_files_and_manifest(service, tmp_path):
    d = BatchDesk(service)
    p = source(d)
    args = choose(d, p)
    verified = d.post(VIEW, args)
    for item in (
        "trajectory/trajectory.xyz",
        "trajectory/source.json",
        "trajectory/s1-trajectory-measurements.csv",
        "structures/s1/s1-original.xyz",
        "inputs/xtb/s1-xtb-job.json",
    ):
        path = _file(tmp_path, p, item)
        saved = path.read_bytes()
        path.write_bytes(saved[:-1] + b"!")
        d.post(VIEW, args, 409)
        path.write_bytes(saved)
    assert verified == d.post(VIEW, args)
    current = tmp_path / p["id"] / "project.json"
    before = current.read_bytes()
    changed = json.loads(before)
    changed["results"][0]["status"] = "partial"
    current.write_bytes(encode(changed))
    d.post(VIEW, args, 409)
    current.write_bytes(before)
    assert verified == d.post(VIEW, args)


@pytest.mark.parametrize("stale", ["during_parse", "during_lookup", "original", "project"])
def test_stale_while_preparing_view_returns_no_points(service, tmp_path, monkeypatch, stale):
    d = BatchDesk(service)
    p = source(d)
    args = choose(d, p)
    method = ensemble.neighbor_structure
    called = 0

    def changed(*a, **kw):
        nonlocal called
        called += 1
        result = method(*a, **kw)
        if stale == "during_parse":
            monkeypatch.setattr(neighbors, "monotonic", lambda: 1e18)
        elif stale == "original":
            path = _file(tmp_path, p, "trajectory/trajectory.xyz")
            path.write_bytes(path.read_bytes().replace(b"Li 0.250", b"Li 0.254"))
        elif stale == "project":
            path = tmp_path / p["id"] / "project.json"
            tampered = json.loads(path.read_bytes())
            tampered["systems"][0]["charge"] = 0
            path.write_bytes(encode(tampered))
        return result

    monkeypatch.setattr(ensemble, "neighbor_structure", changed)
    if stale == "during_lookup":
        monkeypatch.setattr(neighbors, "monotonic", lambda: 1e18)
    response = d.post(VIEW, args, 409)
    assert set(response) == {"error"} and called == int(stale != "during_lookup")


def test_rejects_wrong_frame_or_unsafe_output_without_reflecting_it(service, monkeypatch):
    d = BatchDesk(service)
    args = choose(d, source(d))
    method = ensemble.neighbor_structure

    def forged(*a, **kw):
        return fake(method(*a, **kw))

    monkeypatch.setattr(ensemble, "neighbor_structure", forged)
    for fake in (
        lambda r: r | {"frame": 1},
        lambda r: r | {"focus_atom": 8},
        lambda r: r | {"cutoff": 2.100001},
        lambda r: r | {"center_xyz": [0.0, 0.0, 0.0]},
        lambda r: r | {"count": 3},
        lambda r: r | {"left": 0, "entered": 0, "retained": 2},
        lambda r: r | {"other_xyz": MARKER},
        lambda r: r | {"atoms": r["atoms"][::-1]},
        lambda r: r | {"atoms": [r["atoms"][0]] * 3},
        lambda r: r | {"atoms": [r["atoms"][0] | {"previous_xyz": MARKER}, *r["atoms"][1:]]},
        lambda r: r | {"atoms": [r["atoms"][0] | {"status": "entered"}, *r["atoms"][1:]]},
        lambda r: r | {"atoms": [r["atoms"][0] | {"distance": math.nan}, *r["atoms"][1:]]},
    ):
        r = d.post(VIEW, args, 409)
        assert set(r) == {"error"} and MARKER not in r["error"]


def test_sparse_and_dense_same_element_without_a_solver_or_a_full_payload(service, tmp_path):
    c, _ = service

    def frame(k):
        rows = [f"C {j + k} 0 0" for j in range(60)]
        return f"60\n{MARKER} {k}\n" + "\n".join(rows) + "\n"

    molecule = {
        "name": "合成片段",
        "role": "polymer",
        "format": "xyz",
        "text": frame(0),
        "charge": 0,
        "multiplicity": 1,
    }
    p = submit(c, "/api/projects", name=MARKER, direction="聚合物片段构象分析", systems=[molecule])
    url = "/api/projects/" + p["id"]
    submit(c, url + "/select", plan_id="ensemble-ff")
    p = submit(c, url + "/trajectory", system_id="s1", text=frame(0) + frame(20))
    before = tree(tmp_path)
    args = query(p, 1, "C", [0.5, 52])
    v = submit(c, url + PREVIEW, **args)
    handle = dict(args, preview_id=v["preview_id"], frame=2)
    near = submit(c, url + VIEW, **handle, cutoff_index=1)
    assert near["center_xyz"] == [20, 0, 0] and near["count"] == 0
    assert near["candidate_count"] == 59 and near["omitted"] == 11 and len(near["atoms"]) == 48
    assert [a["atom"] for a in near["atoms"]] == list(range(2, 50))
    focused = submit(c, url + VIEW, **handle, cutoff_index=2, focus_atom=60)
    assert len(focused["atoms"]) == 48 and focused["atoms"][0]["atom"] == 2
    assert focused["count"] == focused["retained"] == 52 and focused["omitted"] == 11
    assert focused["atoms"][-1] == {
        "atom": 60,
        "xyz": [79, 0, 0],
        "distance": 59,
        "previous_distance": 59,
        "status": "outside",
    }
    assert MARKER not in json.dumps(focused)
    full = submit(c, url + PAGE, **handle, section="frame", offset=50)
    assert len(full["rows"]) == 9 and full["rows"][0]["inside"] == [False, True]
    assert tree(tmp_path) == before
