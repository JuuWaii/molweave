"""Receive the standalone water-complex result. No engine, execution or project required."""

import csv
import json
import math
import threading
from concurrent.futures import ThreadPoolExecutor
from xml.etree.ElementTree import fromstring
from zipfile import ZIP_STORED

import pytest
from fastapi.testclient import TestClient

from molweave import (
    __version__,
    frontier_records,
    li_basis_export,
    li_basis_review,
    storage,
)
from molweave import li_basis_receive as reader
from molweave.compute import _li_basis as calc
from molweave.compute._common import EH_KJ
from molweave.compute._li_basis_worker import base, digest, encode
from molweave.consent import Previews
from molweave.examples import EXAMPLES
from molweave.server import create_app
from tests.compute.li_basis_packet import job, packet, replay
from tests.core import test_li_basis as sender
from tests.core.test_report_check import HEADERS, SHA, original, pack, unpack
from tests.core.test_workbench import start

OXYGEN = "X-MolWeave-Oxygen"
VIEW = "X-MolWeave-View"
TICKET = "X-MolWeave-Preview"
EXPORT = "X-MolWeave-Export"


def check(c, raw, code=200, **extra):
    r = c.post(reader.CHECK, content=raw, headers={**HEADERS, **extra})
    assert r.status_code == code, (r.status_code, r.text[:128])
    assert r.headers["cache-control"] == "no-store"
    if code != 200:
        assert set(r.json()) == {"error"} and "PrivateDemo" not in r.text
        return r.json()["error"]
    return r.json()


def download(c, raw, view, code=200, **extra):
    h = {**HEADERS, TICKET: view["preview_id"], VIEW: "xy", OXYGEN: "1", EXPORT: "confirm", **extra}
    r = c.post(reader.DOWNLOAD, content=raw, headers=h)
    assert r.status_code == code, (r.status_code, r.content[:100])
    assert r.headers["cache-control"] == "no-store"
    if code != 200:
        assert set(r.json()) == {"error"} and "content-disposition" not in r.headers
        return
    assert r.headers["content-type"] == "application/zip"
    assert r.headers["content-disposition"] == 'attachment; filename="MolWeave-li-basis-review.zip"'
    files = unpack(r.content)
    sums = files.pop("SHA256SUMS")
    assert sums == "".join(f"{digest(v)}  {k}\n" for k, v in sorted(files.items())).encode()
    assert set(json.loads(files["manifest.json"])["files"]) == files.keys() | {"SHA256SUMS"}
    return files


def _historical(raw, *, reexport=False, version="0.84.0"):
    files = unpack(raw)
    for k in files:
        if k in {"summary.json", "receipt.json"} or (
            not reexport and (k.startswith("software/") or k == "manifest.json")
        ):
            files[k] = (
                files[k]
                .replace(__version__.encode(), version.encode())
                .replace(__version__.replace(".", "_").encode(), version.replace(".", "_").encode())
            )
    return pack(files)


def test_receiver_rebuilds_signed_differences_and_handoff(service, tmp_path, monkeypatch):
    c, boot = service

    def no_engine(*args, **kwargs):
        pytest.fail("a reader must not execute a solver")

    monkeypatch.setattr(calc, "execute", no_engine)

    def snapshot():
        return {
            p: (p.stat().st_mtime_ns, digest(p.read_bytes()))
            for p in tmp_path.rglob("*")
            if p.is_file()
        }

    before = snapshot()
    current = packet()
    for raw, producer, version in (
        (current, __version__, __version__),
        (_historical(current), "0.84.0", "0.84.0"),
        (_historical(current, version="0.85.0"), "0.85.0", "0.85.0"),
        (_historical(current, version="0.86.0"), "0.86.0", "0.86.0"),
        (_historical(current, version="0.87.0"), "0.87.0", "0.87.0"),
        (_historical(current, version="0.88.0"), "0.88.0", "0.88.0"),
        (_historical(current, version="0.89.0"), "0.89.0", "0.89.0"),
        (_historical(current, version="0.90.0"), "0.90.0", "0.90.0"),
        (_historical(current, version="0.91.0"), "0.91.0", "0.91.0"),
        (_historical(current, version="0.92.0"), "0.92.0", "0.92.0"),
        (_historical(current, version="0.93.0"), "0.93.0", "0.93.0"),
        (_historical(current, version="0.94.0"), "0.94.0", "0.94.0"),
        (_historical(current, version="0.95.0"), "0.95.0", "0.95.0"),
        (_historical(current, version="0.96.0"), "0.96.0", "0.96.0"),
        (_historical(current, version="0.97.0"), "0.97.0", "0.97.0"),
        (_historical(current, version="0.98.0"), "0.98.0", "0.98.0"),
        (_historical(current, version="0.99.0"), "0.99.0", "0.99.0"),
        (_historical(current, version="0.100.0"), "0.100.0", "0.100.0"),
        (_historical(current, version="0.101.0"), "0.101.0", "0.101.0"),
        (_historical(current, version="0.102.0"), "0.102.0", "0.102.0"),
        (_historical(current, version="0.103.0"), "0.103.0", "0.103.0"),
        (_historical(current, version="0.104.0"), "0.104.0", "0.104.0"),
        (_historical(current, version="0.105.0"), "0.105.0", "0.105.0"),
        (_historical(current, version="0.106.0"), "0.106.0", "0.106.0"),
        (_historical(current, version="0.107.0"), "0.107.0", "0.107.0"),
        (_historical(current, version="0.108.0"), "0.108.0", "0.108.0"),
        (_historical(current, version="0.109.0"), "0.109.0", "0.109.0"),
        (_historical(current, version="0.110.0"), "0.110.0", "0.110.0"),
        (_historical(current, version="0.111.0"), "0.111.0", "0.111.0"),
        (_historical(current, version="0.112.0"), "0.112.0", "0.112.0"),
        (_historical(current, version="0.113.0"), "0.113.0", "0.113.0"),
        (_historical(current, version="0.114.0"), "0.114.0", "0.114.0"),
        (_historical(current, version="0.115.0"), "0.115.0", "0.115.0"),
        (_historical(current, version="0.116.0"), "0.116.0", "0.116.0"),
        (_historical(current, version="0.117.0"), "0.117.0", "0.117.0"),
        (_historical(current, version="0.118.0"), "0.118.0", "0.118.0"),
        (_historical(current, version="0.119.0"), "0.119.0", "0.119.0"),
        (_historical(current, version="0.120.0"), "0.120.0", "0.120.0"),
        (_historical(current, version="0.121.0"), "0.121.0", "0.121.0"),
        (_historical(current, version="0.122.0"), "0.122.0", "0.122.0"),
        (_historical(current, version="0.123.0"), "0.123.0", "0.123.0"),
        (_historical(current, version="0.124.0"), "0.124.0", "0.124.0"),
        (_historical(current, version="0.125.0"), "0.125.0", "0.125.0"),
        (_historical(current, version="0.126.0"), "0.126.0", "0.126.0"),
        (_historical(current, version="0.127.0"), "0.127.0", "0.127.0"),
        (_historical(current, version="0.128.0"), "0.128.0", "0.128.0"),
        (_historical(current, version="0.129.0"), "0.129.0", "0.129.0"),
        (_historical(current, reexport=True), "0.84.0", __version__),
    ):
        source = unpack(raw)
        v = check(c, raw, **{SHA: digest(raw).upper()})
        assert v["checked_count"] == 18 and v["file_count"] == 19
        assert v["hashes"] == {k: digest(b) for k, b in source.items() if k != "SHA256SUMS"}
        assert v["compared"] and v["sha256"] == digest(raw)
        assert v["version"] == __version__ and v["package_version"] == version
        assert v["lithium"] == 2 and v["distances"] == [{"oxygen": 1, "distance_angstrom": 1.95}]
        assert v["atoms"][1] == {"index": 2, "element": "Li", "x": 0, "y": -1.95, "z": 0}
        result = v["result"]
        assert result["producer_version"] == producer
        assert result == json.loads(source["summary.json"])
        rows = json.loads(source["done.json"])["points"]
        for i, level in enumerate(result["levels"]):
            ab, a, b, ag, bg = [p["energy_eh"] for p in rows[i * 5 : i * 5 + 5]]
            raw_eh = math.fsum((ab, -a, -b))
            cp_eh = math.fsum((ab, -ag, -bg))
            assert level["cp_eh"] == cp_eh and level["raw_eh"] == raw_eh
            assert abs(level["bsse_eh"] - (cp_eh - raw_eh)) < 1e-14
        small, large = result["levels"]
        assert result["delta_cp_kj_mol"] == (large["cp_eh"] - small["cp_eh"]) * EH_KJ
        assert result["delta_cp_kj_mol"] == pytest.approx(7.78919929, abs=1e-7)
        for plane in ("xz", "xy", "yz"):
            files = download(c, raw, v, **{VIEW: plane, SHA: digest(raw)})
            for k in ("geometry.xyz", "points.csv", "comparison.csv"):
                assert files[k] == source[k]
            assert files.keys().isdisjoint(
                {"job.json", "summary.json", "output.log", "done.json", "receipt.json"}
            )
            assert all(
                t.encode() not in b
                for b in files.values()
                for t in (v["preview_id"], boot["token"], str(tmp_path))
            )
            report = json.loads(files["review.json"])
            assert report["result"] == result and report["hashes"] == v["hashes"]
            assert report["coordinate_export_confirmed"] and report["selection"]["projection"] == plane
            assert report["selection"]["distance_angstrom"] == 1.95
            (distance,) = csv.DictReader(files["distances.csv"].decode("utf-8-sig").splitlines())
            assert [
                distance[k]
                for k in (
                    "lithium",
                    "oxygen",
                    "li_vmd_index",
                    "o_vmd_index",
                    "li_y_angstrom",
                    "distance_angstrom",
                )
            ] == ["2", "1", "1", "0", "-1.95", "1.95"]
            script = files["view.tcl"].decode("ascii")
            assert "autobonds off" in script and "measure bond {1 0}" in script
            assert "geometry.xyz" in script and source["geometry.xyz"].hex() in script
            assert all(x not in script for x in ("http", "exec ", "source $", "@"))
            text = "".join(fromstring(files["projection.svg"]).itertext())
            assert all(t in text for t in ("Li2", "O1", plane.upper(), v["sha256"], "1.95000000 Å"))
    assert snapshot() == before


def test_project_download_opens_on_an_empty_recipient(service, tmp_path, monkeypatch):
    # Replay the teaching fixture at the sender boundary only. No engine or source
    # project at the other endpoint. No assumptions about ZIP member order.
    import sys

    monkeypatch.setenv(sender.ENV, sys.executable)
    monkeypatch.setattr(calc, "execute", replay)
    client, base, project = sender.start(service)
    first = sender.save(client, base)
    source = client.get(base).json()
    preview = sender.submit(client, base + sender.SCOPE + "result", **first)
    q = dict(first, preview_id=preview["preview_id"])
    response = client.post(base + sender.SCOPE + "download", json=q)
    assert response.status_code == 200
    assert response.headers["content-disposition"] == 'attachment; filename="MolWeave-li_basis.zip"'
    monkeypatch.delenv(sender.ENV)
    with TestClient(
        create_app(tmp_path / "receiver"), base_url="http://127.0.0.1:8765", client=("127.0.0.1", 4071)
    ) as recipient:
        recipient.headers["X-MolWeave-Token"] = recipient.get("/api/bootstrap").json()["token"]
        raw = response.content
        receipt = check(recipient, raw)
        assert receipt["result"] == json.loads(unpack(raw)["summary.json"])
        assert receipt["result"]["run_id"] == first["run_id"]
        assert receipt["result"]["levels"] == preview["levels"]
        files = download(recipient, raw, receipt)
        assert all(project["id"].encode() not in b for b in files.values())
        assert check(recipient, raw)["preview_id"] != receipt["preview_id"]
    assert client.get(base).json() == source


def test_all_oxygen_sites_keep_original_indices_and_3d_distances():
    # Pure geometry only. Two identical radii, and a third that looks identical after rounding.
    atoms = [
        ["O", [0, 0, 2.0000000001]],
        ["H", [1, 2, 3]],
        ["O", [0, 2, 0]],
        ["Li", [0, 0, 0]],
        ["O", [2, 0, 0]],
    ]
    g = reader.geometry(atoms)
    assert [r["oxygen"] for r in g["distances"]] == [3, 5, 1]
    assert g["lithium"] == 4
    rows = list(li_basis_review._rows(g, 1))
    assert [r["selected"] for r in rows] == [False, False, True]
    assert rows[-1]["distance_angstrom"] == 2.0000000001
    assert rows[-1]["li_vmd_index"] == 3 and rows[-1]["o_vmd_index"] == 0


def test_diglyme_geometry_only_sorted_before_display_rounding():
    # Same 24-atom teaching geometry as the input preview. No simulated SCF.
    ether = next(p for p in EXAMPLES if p["name"] == "二甘醇二甲醚与锂离子")
    xyz = ether["systems"][0]["text"].splitlines()[2:]
    atoms = [[e, list(map(float, pos))] for e, *pos in map(str.split, xyz)]
    view = reader.geometry(atoms)
    assert len(view["atoms"]) == view["lithium"] == 24
    assert [p["oxygen"] for p in view["distances"]] == [8, 2, 5]
    distances = [p["distance_angstrom"] for p in view["distances"]]
    assert distances[0] < distances[1] < 2.1 < distances[2]
    assert {f"{x:.4f}" for x in distances} == {"2.1000"}
    for atom in (2, 5, 8):
        (row,) = [r for r in li_basis_review._rows(view, atom) if r["selected"]]
        assert row["li_vmd_index"] == 23 and row["o_vmd_index"] == atom - 1
        assert row["o_z_angstrom"] == atoms[atom - 1][1][2]
        expected = math.sqrt(
            sum((i - j) ** 2 for i, j in zip(atoms[23][1], atoms[atom - 1][1], strict=True))
        )
        assert math.isclose(row["distance_angstrom"], expected, rel_tol=1e-15)
        script = li_basis_review._vmd(base.xyz(atoms), 24, 24, atom)
        assert f"measure bond {{23 {atom - 1}}}".encode() in script


def test_input_report_unknown_and_hostile_envelopes(service):
    c, base, _ = start(service, "description")
    assert "输入包" in check(c, li_basis_export.inputs(job()).body, 422)
    assert "核对报告 ZIP" in check(c, original(c, base), 422)
    raw = packet()
    files = unpack(raw)
    for value in (
        raw[:-1],
        raw + b"PrivateDemo",
        raw + raw,
        b"PrivateDemo",
        pack(files, compression=ZIP_STORED),
        pack({**files, "../PrivateDemo": b"x"}),
        pack({**files, "view.tcl": b"exit"}),
        pack({**files, "JOB.json": files["job.json"]}),
        pack({k: v for k, v in files.items() if k != "done.json"}),
        pack({**files, "README.txt": b"PrivateDemo"}, rehash=False),
        pack({**files, "manifest.json": b'{"version":"0.84.0","version":"0.85.0"}'}),
        pack({**files, "job.json": b'{"atoms":[Infinity]}'}),
    ):
        check(c, value, 422)
    check(c, b"a" * (reader.MAX_UPLOAD + 1), 413)
    check(c, pack({**files, "output.log": b"L" * (262144 + 1)}), 413)


def test_only_the_declared_versions_and_complete_canonical_files(service):
    c, _ = service
    files = unpack(packet())
    for name in (
        "points.csv",
        "comparison.csv",
        "summary.json",
        "NOTICE",
        "README.txt",
        "software/MolWeave.ris",
    ):
        check(c, pack({**files, name: files[name] + b"PrivateDemo"}), 422)
    for field, value in (
        ("kind", "li_basis-inputs"),
        ("version", "0.83.0"),
        ("version", "0.85.1"),
        ("version", "0.86.1"),
        ("version", "0.87.1"),
        ("version", "0.88.1"),
        ("version", "0.89.1"),
        ("version", "0.90.1"),
        ("version", "0.91.1"),
        ("version", "0.92.1"),
        ("version", "0.93.1"),
        ("version", "0.94.1"),
        ("version", "0.95.1"),
        ("version", "0.96.1"),
        ("version", "0.97.1"),
        ("version", "0.98.1"),
        ("version", "0.99.1"),
        ("version", "0.100.1"),
        ("version", "0.101.1"),
        ("version", "0.102.1"),
        ("version", "0.103.1"),
        ("version", "0.104.1"),
        ("version", "0.105.1"),
        ("version", "0.106.1"),
        ("version", "0.107.1"),
        ("version", "0.108.1"),
        ("version", "0.109.1"),
        ("version", "0.110.1"),
        ("version", "0.111.1"),
        ("version", "0.112.1"),
        ("version", "0.113.1"),
        ("version", "0.114.1"),
        ("version", "0.115.1"),
        ("version", "0.116.1"),
        ("version", "0.117.1"),
        ("version", "0.118.1"),
        ("version", "0.119.1"),
        ("version", "0.120.1"),
        ("version", "0.121.1"),
        ("version", "0.122.1"),
        ("version", "0.123.1"),
        ("version", "0.124.1"),
        ("version", "0.125.1"),
        ("version", "0.126.1"),
        ("version", "0.127.1"),
        ("version", "0.128.1"),
        ("version", "0.129.1"),
        ("version", "0.130.1"),
        ("version", "0.131.0"),
        ("commit", "PrivateDemo"),
        ("plan_id", "pbe0"),
        ("run_id", "0" * 12),
        ("geometry_sha256", "0" * 64),
        ("input_sha256", "1" * 64),
        ("private", "PrivateDemo"),
    ):
        m = json.loads(files["manifest.json"])
        m[field] = value
        check(c, pack({**files, "manifest.json": storage.encode(m)}), 422)
    earlier = unpack(_historical(packet()))
    earlier["receipt.json"] = files["receipt.json"]
    assert "版本" in check(c, pack(earlier), 422)
    for field in ("delta_cp_kj_mol", "svp_cp_kj_mol", "tzvp_cp_kj_mol"):
        s = json.loads(files["summary.json"])
        s[field] += 1e-10
        assert "summary.json" in check(
            c,
            pack(
                {
                    **files,
                    "summary.json": json.dumps(
                        s, sort_keys=True, ensure_ascii=False, indent=2
                    ).encode(),
                }
            ),
            422,
        )


def test_repacked_originals_cannot_hide_bad_bindings_or_single_point(service):
    c, _ = service
    original_files = unpack(packet())

    def check_modified(changes):
        files = {**original_files, **changes}
        # Refresh all receipt and envelope hashes, as real corruption can include a remade manifest.
        hdr = json.loads(files["receipt.json"])["header"]
        files["receipt.json"] = frontier_records._receipt(
            hdr, __version__, {k: files[k] for k in calc.limits(None)}
        )
        assert "SCF" in check(c, pack(files), 422)

    for change in (
        lambda r, l: r[3].update(ghost=[2]),
        lambda r, l: r[4].update(active=[2]),
        lambda r, l: r.reverse(),
        lambda r, l: r.pop(),
        lambda r, l: r[0].update(charge=0),
        lambda r, l: r[6].update(converged=False),
        lambda r, l: r[1].update(energy_eh=r[1]["energy_eh"] + 0.00001),
        lambda r, l: r[1].update(energy_eh=r[1]["energy_eh"] + 1e-12),
        lambda r, l: r[8].update(basis_functions=33),
        lambda r, l: r[9].update(run_id="f" * 12),
        lambda r, l: r[7].update(trace_ds=1.0),
        lambda r, l: r[5].update(input_sha256="b" * 64),
        lambda r, l: l.reverse(),
    ):
        check_modified(replay(job(), change=change))
    for field, value in (
        ("grid_level", 4),
        ("charge", 0),
        ("multiplicity", 3),
        ("method", "PBE"),
        ("cp_fragments", []),
    ):
        check_modified({"job.json": encode({**job(), field: value})})
    data = job()
    data["atoms"][1][1][1] = -2.0
    changed = reader._FIELD.worker.job(data["atoms"], data["source_sha256"], data["origin_sha256"])
    xyz = reader._FIELD.worker.base.xyz(changed["atoms"])
    check_modified({"geometry.xyz": xyz})
    check_modified({"geometry.xyz": xyz, "job.json": encode(changed)})
    check_modified({"run.txt": b"a" * 12})


def test_headers_explicit_export_and_no_token_reuse_across_restarts(service, tmp_path):
    c, _ = service
    raw = packet()
    for bad, status in (
        ({"Content-Type": "text/plain"}, 415),
        ({"X-MolWeave-Check": ""}, 422),
        ({"X-MolWeave-Token": "other"}, 403),
        ({"X-Api-Key": "PrivateDemo"}, 422),
        ({"Content-Disposition": "attachment; filename=PrivateDemo.zip"}, 422),
        ({"Origin": "https://example.invalid"}, 403),
        ({EXPORT: "confirm"}, 422),
        ({SHA: "0" * 64}, 409),
        ({SHA: "invalid"}, 422),
    ):
        check(c, raw, status, **bad)
    assert c.post(reader.CHECK + "?q=PrivateDemo", content=raw, headers=HEADERS).status_code == 422
    assert (
        c.post(
            reader.CHECK,
            content=raw,
            headers=[*HEADERS.items(), (SHA, digest(raw)), (SHA, digest(raw))],
        ).status_code
        == 422
    )
    v = check(c, raw)
    assert not v["compared"]
    for bad in (
        {VIEW: "zx"},
        {OXYGEN: "01"},
        {OXYGEN: "0"},
        {OXYGEN: "25"},
        {EXPORT: "false"},
        {TICKET: ""},
    ):
        download(c, raw, v, 422, **bad)
        if TICKET not in bad:
            download(c, raw, v, 409)
            v = check(c, raw)
    for data in ({"preview_id": 1}, {"preview_id": v["preview_id"], "other": True}, {}):
        assert c.post(reader.DISCARD, json=data).status_code == 422
    with TestClient(
        create_app(tmp_path / "new"), base_url="http://127.0.0.1:8765", client=("127.0.0.1", 4070)
    ) as other:
        other.headers["X-MolWeave-Token"] = other.get("/api/bootstrap").json()["token"]
        download(other, raw, v, 409)


def test_changed_file_failed_delivery_expiry_and_other_window(service, monkeypatch):
    c, _ = service
    raw = packet()
    first = check(c, raw)
    second = check(c, raw)
    download(c, packet("012345abcdef"), first, 409)
    download(c, raw, first, 409)
    download(c, raw, second)
    download(c, raw, second, 422, **{OXYGEN: "3"})
    download(c, raw, second, 409)
    v = check(c, raw, **{SHA: digest(raw)})
    download(c, raw, v, 409, **{SHA: "0" * 64})
    download(c, raw, v, 409, **{SHA: digest(raw)})
    v = check(c, raw, **{SHA: digest(raw)})
    download(c, raw, v, 409)
    download(c, raw, v, 409, **{SHA: digest(raw)})
    v = check(c, raw)
    for _ in range(2):
        assert c.post(reader.DISCARD, json={"preview_id": v["preview_id"]}).json() == {
            "discarded": True
        }
    download(c, raw, v, 409)
    monkeypatch.setattr(Previews, "TTL", 0)
    download(c, raw, check(c, raw), 409)


def test_discard_during_regeneration_blocks_late_download(service, monkeypatch):
    c, _ = service
    raw = packet()
    v = check(c, raw)
    started = threading.Event()
    resume = threading.Event()
    build = li_basis_review.archive

    def delayed(*args):
        response = build(*args)
        started.set()
        assert resume.wait(8)
        return response

    monkeypatch.setattr(li_basis_review, "archive", delayed)
    with ThreadPoolExecutor(max_workers=1) as pool:
        late = pool.submit(download, c, raw, v, 409)
        try:
            assert started.wait(8)
            download(c, raw, v, 409)
            assert c.post(reader.DISCARD, json={"preview_id": v["preview_id"]}).status_code == 200
        finally:
            resume.set()
        late.result()
