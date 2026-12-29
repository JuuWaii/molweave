"""Local drill-down uses existing preview authority but has its own download."""

import csv
import io
import json
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from threading import Event
from types import SimpleNamespace
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient

from molweave import __version__, periodic_rdf
from molweave.consent import Previews
from molweave.ensemble import lammps_dump, rdf, rdf_neighbors
from molweave.server import create_app

INSPECT, VIEW, DOWNLOAD = periodic_rdf.ACTIONS
PRIVATE = "PRIVATE_USER /home/person/run.xyz </script> [exec hidden];=1+1"
TYPES = [{"type": 4, "symbol": "Ar"}, {"type": 9, "symbol": "Ne"}]
DATA = (
    f"6\n{PRIVATE}\nAr 0 0 0\nNe -0.123456789123 8 -8\nNe 6 0 0\nAr 0 2 1\nNe 3 0 0\nNe -4 0 0\n"
    f"6\n{PRIVATE}\nAr 5 0 0\nNe 3 0 0\nNe 6 0 0\nAr 0 2 1\nNe 3 1 0\nNe -4 0 0\n"
)


def _body(dump=False, editor="ce" * 16, **extra):
    text = lammps_dump.EXAMPLE if dump else DATA
    q = {
        "text": text,
        "editor": editor,
        "center": "Ar",
        "neighbor": "Ne",
        "box": [8, 8, 8],
        "radius": 4,
        "bins": 4,
        "source_type": "example" if dump else "test",
        "confirmed": True,
    }
    if dump:
        q.update(format="lammps", first=2, last=3, units="metal", mapping=TYPES)
    q.update(extra)
    return dict(q, source_sha256=sha256(q["text"].encode()).hexdigest())


def _open(c, **extra):
    body = _body(**extra)
    v = c.post(VIEW, json=body)
    assert v.status_code == 200, v.text[:200]
    return v.json(), dict(body, preview_id=v.json()["preview_id"])


def _resolve(c, body, frame=1, shell=3, **extra):
    requested = dict(frame=frame, shell=shell, **extra)
    response = c.post(VIEW, json=dict(body, detail=requested))
    assert response.status_code == 200, response.text[:200]
    assert response.headers["Cache-Control"] == "no-store"
    d = response.json()
    assert d["preview_id"] == body["preview_id"] != d["detail_id"]
    return d, dict(
        body,
        detail=dict(requested, center_row=d["center_row"]),
        detail_id=d["detail_id"],
        include_coordinates=True,
    )


def _files(c, ticket):
    response = c.post(DOWNLOAD, json=ticket)
    assert response.status_code == 200, response.content[:150]
    assert response.headers["Cache-Control"] == "no-store"
    assert (
        response.headers["Content-Disposition"] == 'attachment; filename="MolWeave-rdf-neighbors.zip"'
    )
    with ZipFile(io.BytesIO(response.content)) as z:
        assert z.testzip() is None
        files = {k: z.read(k) for k in z.namelist()}
    assert "trajectory.xyz" not in files and "rdf.json" not in files
    manifest = json.loads(files["manifest.json"])
    assert set(manifest["files"]) == files.keys()
    assert manifest["kind"] == "rdf-neighbors" and manifest["version"] == __version__
    assert manifest["source_sha256"] == ticket["source_sha256"]
    assert manifest["snapshot_sha256"] == sha256(files["neighbors.xyz"]).hexdigest()
    assert manifest["includes_coordinates"] is True
    assert {
        name: digest
        for digest, name in (s.split("  ") for s in files.pop("SHA256SUMS").decode().splitlines())
    } == {k: sha256(v).hexdigest() for k, v in files.items()}
    return files


def _csv(data):
    return list(csv.DictReader(io.StringIO(data.decode("utf-8-sig"))))


def test_pair_bytes_local_coordinates_projection_and_no_side_effects(service, tmp_path, monkeypatch):
    c, boot = service
    before = {
        f.relative_to(tmp_path): sha256(f.read_bytes()).digest()
        for f in tmp_path.rglob("*")
        if f.is_file()
    }
    monkeypatch.setattr("subprocess.Popen", lambda *_a, **_kw: pytest.fail("external program"))
    monkeypatch.setattr("socket.create_connection", lambda *_a, **_kw: pytest.fail("external network"))
    view, q = _open(c)
    d, ticket = _resolve(c, q)
    assert d["centers"] == [{"row": 1, "id": None}, {"row": 4, "id": None}]
    assert d["step"] is None and d["center_id"] is None
    assert d["count"] == 1 and d["cumulative"] == 2 and d["mean"] == view["rows"][2]["n"]
    assert [m["region"] for m in d["members"]] == ["inner", "shell", "outside", "outside"]
    assert [m["shift"] for m in d["members"]][:2] == [[0, -1, 1], [-1, 0, 0]]
    files = _files(c, ticket)
    assert "dump.json" not in files
    for token in (
        ticket["editor"],
        ticket["preview_id"],
        ticket["detail_id"],
        boot["token"],
        "PRIVATE_USER",
        "/home/person",
        "[exec hidden]",
        "</script>",
        "=1+1",
    ):
        assert not any(
            token.encode() in data for data in (*files.values(), json.dumps(d["members"]).encode())
        )
    data = json.loads(files["neighbors.json"])
    for k in d.keys() - {"detail_id", "preview_id", "expires_in"}:
        assert d[k] == data[k]
    assert data["rdf_row"] == view["rows"][2]
    xyz = files["neighbors.xyz"]
    assert data["snapshot_sha256"] == sha256(xyz).hexdigest()
    assert xyz.splitlines()[2:] == [b"Ar 0 0 0", b"Ne -0.123456789123 0 0", b"Ne -2 0 0"]
    table = _csv(files["neighbors.csv"])
    assert [r["row"] for r in table] == ["1", "2", "3", "5", "6"]
    assert [r["vmd_index"] for r in table] == ["0", "1", "2", "", ""]
    assert table[4]["half_x"] == "1" and table[4]["dx_A"] == "-4"
    assert all(None not in r and None not in r.values() for r in table)
    assert [int(r["cumulative"]) for r in _csv(files["frames.csv"])] == [
        f["cumulative"] for f in d["frames"]
    ]
    svg = ET.fromstring(files["neighbors.svg"])
    assert "本壳 1" in "".join(svg.itertext())
    assert not any(key.endswith("href") for node in svg.iter() for key in node.attrib)
    script = files["view.tcl"].decode("ascii")
    assert xyz.hex() in script and "autobonds off" in script and "molinfo list" in script
    for forbidden in (
        "exec ",
        "source $",
        "mol delete",
        "display ",
        "eval ",
        "socket ",
        "http:",
        "https:",
        "draw ",
        "top ",
    ):
        assert not any(forbidden in line for line in script.splitlines() if not line.startswith("#"))
    assert before == {
        f.relative_to(tmp_path): sha256(f.read_bytes()).digest()
        for f in tmp_path.rglob("*")
        if f.is_file()
    }


def test_dump_ordinal_id_step_zero_mapping_and_old_archive_independence(service):
    c, _ = service
    v, q = _open(c, dump=True, first=1, last=2)
    old = dict(q, include_coordinates=True)
    d, ticket = _resolve(c, q, frame=1, shell=2)
    assert d["frame"] == 1 and d["step"] == 0
    assert [m["id"] for m in d["members"]] == [23, 92]
    assert d["members"][0]["shift"] == [-1, 0, 0]
    files = _files(c, ticket)
    assert [r["id"] for r in _csv(files["neighbors.csv"])] == ["11", "23", "92"]
    assert _csv(files["frames.csv"])[0]["step"] == "0"
    receipt = json.loads(files["dump.json"])
    assert receipt["selected_steps"] == [0, 100] and receipt["mapping"] == TYPES
    assert receipt["bounds_as_printed"] == [["-4", "4"], ["2", "10"], ["-1", "7"]]
    assert receipt["xyz_sha256"] == v["dump"]["xyz_sha256"]
    assert [r["id"] for r in receipt["atoms_in_xyz_order"]] == [11, 23, 92]
    with ZipFile(io.BytesIO(c.post(DOWNLOAD, json=old).content)) as z:
        assert sha256(z.read("trajectory.xyz")).hexdigest() == receipt["xyz_sha256"]
        assert "neighbors.xyz" not in z.namelist() and "view.tcl" not in z.namelist()
    _files(c, ticket)
    e, empty = _resolve(c, q, frame=2, shell=1)
    assert e["count"] == e["cumulative"] == 0
    assert c.post(DOWNLOAD, json=ticket).status_code == 409
    assert _files(c, empty)["neighbors.xyz"].splitlines()[2:] == [b"Ar 0 0 0"]


def test_detail_changes_do_not_rebuild_the_histogram_and_download_does(service, monkeypatch):
    c, _ = service
    _, q = _open(c)
    original = rdf._histogram
    monkeypatch.setattr(rdf, "_histogram", lambda *_a: pytest.fail("unrelated centers"))
    _, ticket = _resolve(c, q, frame=2, shell=1, center_row=4)
    _, updated = _resolve(c, q, frame=2, shell=4, center_row=1)
    monkeypatch.setattr(rdf, "_histogram", original)
    assert c.post(DOWNLOAD, json=ticket).status_code == 409
    _files(c, updated)

    def drift(*args):
        original(*args)
        args[0][0] += 1

    monkeypatch.setattr(rdf, "_histogram", drift)
    assert c.post(DOWNLOAD, json=updated).status_code == 409
    monkeypatch.setattr(rdf, "_histogram", original)
    resolve = rdf_neighbors.resolve

    def drift_member(*args, **opts):
        data = resolve(*args, **opts)
        data["members"][0]["shift"][0] += 1
        return data

    monkeypatch.setattr(rdf_neighbors, "resolve", drift_member)
    assert c.post(DOWNLOAD, json=updated).status_code == 409


def test_detail_auth_and_invalid_shape_fail_closed(service):
    c, _ = service
    _, q = _open(c, dump=True)
    _, ticket = _resolve(c, q, frame=2)
    valid = ticket["detail"]
    for route, request in ((DOWNLOAD, ticket), (VIEW, dict(q, detail=valid))):
        for header, status in [
            ({"Origin": "https://example.invalid"}, 403),
            ({"X-MolWeave-Token": ""}, 403),
            ({"X-API-Key": "unused"}, 422),
            ({"Authorization": "fixture"}, 422),
        ]:
            assert c.post(route, json=request, headers=header).status_code == status
        assert c.post(route + "?bad=true", json=request).status_code == 422
        for invalid in [
            dict(request, **kw)
            for kw in (
                {"confirmed": 1},
                {"confirmed": False},
                {"xyz": DATA},
                {"path": "a.xyz"},
                {"source": "cache"},
            )
        ]:
            assert c.post(route, json=invalid).status_code == 422
        for detail in [
            True,
            None,
            [],
            {},
            {"shell": 1},
            {"frame": 1},
            dict(valid, offset=1),
            dict(valid, center_row=1.0),
            dict(valid, center_row=None),
            dict(valid, frame=True),
            dict(valid, shell="2"),
            dict(valid, center_row=2**80),
        ]:
            assert c.post(route, json=dict(request, detail=detail)).status_code == 422
        raw = json.dumps(request).replace('"shell": 3', '"shell": 1, "shell": 3')
        assert (
            c.post(route, content=raw, headers={"Content-Type": "application/json"}).status_code == 422
        )
    for kw in (
        {"include_coordinates": 1},
        {"include_coordinates": False},
        {"detail": {"shell": 3, "frame": 2}},
    ):
        assert c.post(DOWNLOAD, json=dict(ticket, **kw)).status_code == 422
    for kw in (
        {"center_row": 0},
        {"center_row": 11},
        {"center_row": 2},
        {"frame": 0},
        {"frame": 1},
        {"frame": 4},
        {"frame": 100},
        {"shell": 0},
        {"shell": 5},
    ):
        assert c.post(VIEW, json=dict(q, detail=dict(valid, **kw))).status_code == 422


def test_both_levels_rechecked_editor_source_mapping_new_file_and_restart(service, tmp_path):
    c, _ = service
    _, q = _open(c, dump=True)
    _, one = _resolve(c, q, frame=2)
    _, another = _open(c, dump=True, editor="18" * 16)
    _, two = _resolve(c, another, frame=2)
    altered = _body(dump=True, text=q["text"].replace("0.9375", "0.93"))
    for patch in (
        {"editor": another["editor"]},
        {"preview_id": another["preview_id"]},
        {"detail_id": two["detail_id"]},
        {"preview_id": one["detail_id"]},
        {"detail_id": one["preview_id"]},
        {"detail_id": 42},
        {"detail_id": " "},
        {"detail": dict(one["detail"], frame=3)},
        {"detail": dict(one["detail"], shell=4)},
        {"first": 1},
        {"last": 4},
        {"radius": 3.9},
        {"bins": 3},
        {"neighbor": "Ar", "center": "Ne"},
        {"source_sha256": "0" * 64},
        {"text": altered["text"]},
        dict(altered, source_type="test"),
    ):
        assert c.post(DOWNLOAD, json=dict(one, **patch)).status_code == 409
    with TestClient(
        create_app(tmp_path / "restart"), base_url="http://127.0.0.1:8922", client=("127.0.0.1", 2303)
    ) as other:
        other.headers["X-MolWeave-Token"] = other.get("/api/bootstrap").json()["token"]
        assert other.post(DOWNLOAD, json=one).status_code == 409
    _files(c, one)
    updated = _open(c, dump=True)[1]
    assert c.post(DOWNLOAD, json=one).status_code == 409
    _, third = _resolve(c, updated, frame=3)
    c.post(INSPECT, json={"editor": q["editor"], "text": DATA})
    assert c.post(DOWNLOAD, json=third).status_code == 409
    _files(c, two)
    _, q = _open(c)
    _, four = _resolve(c, q, center_row=1)
    assert (
        c.post(DOWNLOAD, json=dict(four, detail=dict(four["detail"], center_row=4))).status_code == 409
    )
    altered = _body(text=DATA.replace("PRIVATE_USER", "REMOVED"))
    assert c.post(DOWNLOAD, json=dict(four, **altered)).status_code == 409
    assert c.post(DOWNLOAD, json=dict(four, box=[9, 8, 8])).status_code == 409


def test_expiry_during_archive_and_parent_before_child(service, monkeypatch):
    c, _ = service
    clock = SimpleNamespace(t=10.0)
    monkeypatch.setattr("molweave.consent.time", SimpleNamespace(monotonic=lambda: clock.t))
    monkeypatch.setattr(periodic_rdf, "time", SimpleNamespace(monotonic=lambda: clock.t))
    _, q = _open(c)
    clock.t += 590
    detail, ticket = _resolve(c, q)
    assert detail["expires_in"] == 10
    clock.t += 11
    assert c.post(DOWNLOAD, json=ticket).status_code == 409
    _, q = _open(c)
    _, ticket = _resolve(c, q)
    original = periodic_rdf.neighbor_archive

    def delayed(*args):
        archive = original(*args)
        clock.t += Previews.TTL + 1
        return archive

    monkeypatch.setattr(periodic_rdf, "neighbor_archive", delayed)
    assert c.post(DOWNLOAD, json=ticket).status_code == 409


def test_no_slot_race_can_invalidate_inflight_choice(service, monkeypatch):
    c, _ = service
    _, q = _open(c)
    _, ticket = _resolve(c, q)
    active, release = Event(), Event()
    original = periodic_rdf.neighbor_archive

    def waiting(*args):
        active.set()
        assert release.wait(5)
        return original(*args)

    monkeypatch.setattr(periodic_rdf, "neighbor_archive", waiting)
    with ThreadPoolExecutor(max_workers=1) as pool:
        try:
            job = pool.submit(c.post, DOWNLOAD, json=ticket)
            assert active.wait(5)
            assert c.post(VIEW, json=dict(q, detail={"frame": 1, "shell": 2})).status_code == 409
            assert c.post(DOWNLOAD, json=ticket).status_code == 409
            assert c.get("/api/bootstrap").status_code == 200
        finally:
            release.set()
        assert job.result().status_code == 200
    _files(c, ticket)


def test_capacity_evicts_the_oldest_parent(service, monkeypatch):
    c, _ = service
    monkeypatch.setattr(Previews, "CAPACITY", 3)
    _, q = _open(c)
    _, old = _resolve(c, q)
    _, q = _open(c, editor="12" * 16)
    _, recent = _resolve(c, q)
    assert c.post(DOWNLOAD, json=old).status_code == 409
    _files(c, recent)


def test_conversion_evidence_binds_unresolved_type_identity_and_source_declaration(service):
    c, _ = service
    # A type contributing to neither A nor B still belongs to this exact
    # conversion, even though changing it cannot change any selected distance.
    text = "".join(
        f"""ITEM: TIMESTEP
{step}
ITEM: NUMBER OF ATOMS
4
ITEM: BOX BOUNDS pp pp pp
0 8
0 8
0 8
ITEM: ATOMS type id x y z
4 13 0 0 0
9 9007199254740991 7 0 0
9 9007199254740990 2 0 0
15 14 0 0 1
"""
        for step in (0, 1, 2)
    )
    v, q = _open(
        c, dump=True, text=text, source_type="test", mapping=[*TYPES, {"type": 15, "symbol": "He"}]
    )
    d, ticket = _resolve(c, q, frame=2)
    assert d["members"][0]["id"] == 2**53 - 1 and d["members"][0]["row"] == 4
    assert d["mean"] == 2 and d["count"] == 1 and d["cumulative"] == 2
    for change in [
        {"first": 1},
        {"units": "real"},
        {"source_type": "md"},
        {"mapping": [*TYPES, {"type": 15, "symbol": "Kr"}]},
        {"text": text + "\n", "source_sha256": v["source_sha256"]},
    ]:
        for endpoint, params in ((VIEW, dict(q, detail=ticket["detail"])), (DOWNLOAD, ticket)):
            assert c.post(endpoint, json=dict(params, **change)).status_code in (409, 422)
    files = _files(c, ticket)
    rows = _csv(files["neighbors.csv"])
    assert [(row["id"], row["row"]) for row in rows] == [
        ("13", "1"),
        (str(2**53 - 1), "4"),
        (str(2**53 - 2), "3"),
    ]
    assert "1 1 0 2 2 1" in files["view.tcl"].decode()
    assert "view.tcl" not in files["neighbors.xyz"].decode()


def test_maximum_target_count_and_all_pages_fit_the_separate_archive(service):
    c, _ = service
    text = ("2048\n\nAr 0 0 0\n" + "".join(f"Ne {i / 1000} 0 0\n" for i in range(1, 2048))) * 2
    _, q = _open(c, text=text, bins=500)
    d, ticket = _resolve(c, q, frame=2, shell=250)
    assert len(d["members"]) == 2047 and d["cumulative"] == 1999 and d["count"] == 8
    files = _files(c, ticket)
    assert len(_csv(files["neighbors.csv"])) == 2048
    assert len(files["neighbors.xyz"].splitlines()) == 2002
    assert files["neighbors.xyz"].splitlines()[-1] == b"Ne 1.999 0 0"
    svg = ET.fromstring(files["neighbors.svg"])
    assert len(svg.findall(".//{*}title")) == 2050  # plot title, both frames, all B
