"""Two-method replay from full reports. All SCF outputs here are invented fixtures."""

import csv
import io
import json
import threading
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from http.client import HTTPConnection

from molweave import __version__, site_methods, site_receive
from molweave.consent import Previews
from molweave.storage import encode
from tests.core import test_site_energy as site
from tests.core import test_site_receive as reader
from tests.core.test_frame_project import snapshot, url
from tests.core.test_instances import request, server
from tests.core.test_report_check import SNAPSHOT, digest, inspect, original, pack, unpack
from tests.core.test_workbench import submit

calculate = site.calculate
PREPARE, CHECK, REVOKE = site_receive.ROUTES
METHODS = {"X-MolWeave-Check": "methods"}
D3 = "cp2k-pbe-d3"
# Same rounded energy for A and B. A large common shift must not enter the contrast.
PRINTED = ("-101.330000000000003", "-101.330000000000000", "-71.00", "-30.2501", "-30.21")


def _issue(calculate, monkeypatch, edit=None):
    c, p = calculate()
    with monkeypatch.context() as m:
        m.setattr(site, "PRINTED", PRINTED)
        _, d = calculate(D3, edit=edit)
    return c, (p, d), (original(c, url(p)), original(c, url(d)))


def _scope(projects, blobs, order="12345", other=None):
    return {
        "consent": True,
        "reports": [
            reader._info(raw, i == 0) | reader._choose(p, seq) | {"plan_id": p["selected_plan_id"]}
            for i, (raw, p, seq) in enumerate(
                zip(blobs, projects, (order, other or order), strict=True)
            )
        ],
    }


def _compare(c, projects, blobs, order="12345", other=None, code=200):
    key = submit(c, PREPARE, **_scope(projects, blobs, order, other))["preview_id"]
    return reader._send(c, key, b"".join(blobs), code, **METHODS)


def _energy(value, n):
    assert Decimal(value["exact_eh"]) == n
    assert value["eh"] == float(n)
    assert value["kj_mol"] == float(n * Decimal("2625.49964"))
    assert value["ev"] == float(n * Decimal("27.211386245981"))


def test_contrasts_keep_printed_digits_across_upload_orders_roles_and_receipts(
    calculate, monkeypatch, tmp_path
):
    c, ps, blobs = _issue(calculate, monkeypatch)
    before = snapshot(tmp_path)
    for seq in ("12", "123", "12345", "21354"):
        sign = 1 if seq[0] == "1" else -1
        v = _compare(c, ps, blobs, seq)
        reverse = _compare(c, ps[::-1], blobs[::-1], seq)
        assert (
            v["version"] == __version__ and v["mode"] == "methods" and v["expires_in"] == Previews.TTL
        )
        assert reverse["change"] == v["change"] and reverse["csv"] == v["csv"]
        assert [d["index"] for d in reverse["reports"]] == [2, 1]
        change = v["change"]
        _energy(change["delta"], sign * Decimal("2E-15"))
        if len(seq) == 5:
            f = change["frozen"]
            _energy(f["guest_delta"], sign * Decimal("0.0201"))
            _energy(f["delta"], sign * (Decimal("2E-15") - Decimal("0.0201")))
            a, b = Decimal("0.000099999999998"), Decimal("-0.02")
            _energy(f["a"], a if sign > 0 else b)
            _energy(f["b"], b if sign > 0 else a)
        else:
            assert change["frozen"] is None
        assert not any(p["id"] in str(v) for p in ps)
        assert not any(
            s in str(v) for s in ["private-marker", "position_angstrom", "coordinates", "preview_id"]
        )
        assert v["csv"].startswith("\ufeff")
        table = list(csv.DictReader(io.StringIO(v["csv"][1:])))
        assert len(table) == 2 * len(seq) + (15 if len(seq) == 5 else 3)
        assert all(None not in r and None not in r.values() for r in table)
        assert table[0]["方法或方向"] == "PBE-D3 − PBE" and table[0]["角色或差值"] == "B − A"
        assert table[0]["每胞 Eh"] == change["delta"]["exact_eh"]
        assert "每摩尔计算胞" in v["receipt"] and "PBE-D3 − PBE" in v["receipt"]
        for i, (p, blob, side, other) in enumerate(
            zip(ps, blobs, v["reports"], reverse["reports"], strict=True)
        ):
            direct = reader._check(c, blob, choose=reader._choose(p, seq))
            assert side["locations"] == other["locations"] == direct["locations"]
            assert side["result"] == other["result"] == direct["result"]
            info = side["report"]
            assert info == {
                "sha256": digest(blob),
                "version": __version__,
                "bytes": len(blob),
                "compared": i == 0,
            }
            assert info["sha256"] in v["receipt"]
            result = side["result"]
            _energy(result["delta"], sign * Decimal(("1E-15", "3E-15")[i]))
            assert bool(result["substrate"]) == (len(seq) > 2)
            rows = [r for r in table if r["方法或方向"] == result["method"] and r["体系"]]
            for point, loc, row in zip(result["records"], side["locations"], rows, strict=True):
                assert row["体系"] == point["system_id"]
                assert row["每胞 Eh"] == point["energy_printed"]
                assert row["原精度文本"] == "Eh " + point["energy_printed"]
                assert int(row["能量行"]) == point["evidence_lines"]["energy"]
                assert row["输出位置"] == loc["output"] and row["输入位置"] == loc["input"]
                assert row["输出 SHA-256"] == point["output_sha256"]
                assert row["登记 SHA-256"] == result["registration_sha256"]
                assert row["整包 SHA-256"] == digest(blob)
                assert point["output_sha256"] in v["receipt"]
    assert snapshot(tmp_path) == before


def test_legacy_new_export_and_different_system_ids_not_name_matching(calculate, tmp_path):
    def permutation(s):
        site._swap(s, 0, 5, 9)
        s[0], s[1] = s[1], s[0]
        s[3], s[4] = s[4], s[3]

    c, p = calculate()
    _, q = calculate(D3, edit=permutation)
    doc = tmp_path / p["id"] / "project.json"
    old = json.loads(doc.read_bytes())
    old["version"] = "0.91.0"
    site._bind(doc, old)
    a, b = original(c, url(p)), original(c, url(q))
    for version in (
        "0.91.0",
        "0.92.0",
        "0.93.0",
        "0.94.0",
        "0.95.0",
        "0.96.0",
        "0.97.0",
        "0.98.0",
        "0.99.0",
        "0.100.0",
        "0.101.0",
        "0.102.0",
        "0.103.0",
        "0.104.0",
        "0.105.0",
        "0.106.0",
        "0.107.0",
        "0.108.0",
        "0.109.0",
        "0.110.0",
        "0.111.0",
        "0.112.0",
        "0.113.0",
        "0.114.0",
        "0.115.0",
        "0.116.0",
        "0.117.0",
        "0.118.0",
        "0.119.0",
        "0.120.0",
        "0.121.0",
        "0.122.0",
        "0.123.0",
        "0.124.0",
        "0.125.0",
        "0.126.0",
        "0.127.0",
        "0.128.0",
        "0.129.0",
        __version__,
    ):
        received = reader._stamp(unpack(a), version)
        v = _compare(c, (p, q), (received, b), "12345", "21354")
        first, second = v["reports"]
        assert first["report"]["version"] == version and first["result"]["project_version"] == "0.91.0"
        assert first["result"]["substrate"]["a"] != second["result"]["substrate"]["a"]
        assert second["result"]["records"][0]["system_id"] == "s2"
        _energy(v["change"]["delta"], Decimal("-2e-15"))
    assert "方向相反" in _compare(c, (p, q), (a, b), code=422)["error"]
    _compare(c, (p, q), (reader._stamp(unpack(a), "0.90.0"), b), "12", "21", 422)


def test_exact_roles_and_conditions_no_auto_flip_or_coordinate_tolerance(calculate, monkeypatch):
    c, ps, blobs = _issue(calculate, monkeypatch)
    for wrong, why in (("21354", "方向相反"), ("12354", "A′"), ("12346", "同次")):
        assert why in _compare(c, ps, blobs, other=wrong, code=422)["error"]

    def move(s):
        for i in (0, 3):
            s[i]["text"] = s[i]["text"].replace("14.5600000000", "14.560000000001", 1)

    def stretch(s):
        for system in s:
            system["text"] = system["text"].replace("4.24 0 0", "4.240000000001 0 0", 1)

    for edit, why in ((move, "坐标"), (stretch, "晶格"), (None, "版本")):
        with monkeypatch.context() as m:
            if edit is None:
                output = site.TEST_OUTPUT
                m.setattr(
                    site,
                    "TEST_OUTPUT",
                    lambda x, output=output: output(x).replace(
                        b"CP2K version 2025.1", b"CP2K version 2025.2"
                    ),
                )
            _, d = calculate(D3, edit=edit)
        b = original(c, url(d))
        # Both would pass on their own.
        assert reader._check(c, b, choose=reader._choose(d, "12345"))["result"]["frozen"]
        err = _compare(c, (ps[0], d), (blobs[0], b), code=422)["error"]
        assert why in err
    assert _compare(c, ps, blobs)["change"]["frozen"]


def test_rehash_does_not_authorize_conflicting_raw_evidence_or_derived_values(calculate, monkeypatch):
    c, ps, blobs = _issue(calculate, monkeypatch)
    files = unpack(blobs[1])
    log = next(k for k in files if k.endswith("/s1-cp2k-pbe-d3.out"))
    result = log.removesuffix(".out") + "-result.json"
    for old, new in [
        (b"DFT-D3", b"DFT-D2"),
        (b"Density cutoff [a.u.]: 250.0", b"Density cutoff [a.u.]: 251.0"),
        (b"FORCES| 1 ", b"FORCES| 2 "),
        (b"SCF run converged", b"SCF run NOT converged"),
        (b"eps_scf: 1.00E-07", b"eps_scf: 1.00E-06"),
        (b"K-Point grid 5 5 1", b"K-Point grid 5 5 2"),
        (b"Orbital Basis Set DZVP", b"Orbital Basis Set TZVP"),
        (b"GTH Potential information for GTH-PBE", b"GTH Potential information for GTH-BLYP"),
        (None, None),
    ]:
        bad = files.copy()
        p = json.loads(files[SNAPSHOT])
        record = json.loads(files[result])
        row = p["results"][0]
        if old:
            changed = files[log].replace(old, new, 1)
            assert changed != files[log]
            reader._change_file(bad, p, log, changed)
            row["output_sha256"] = record["output_sha256"] = digest(changed)
        else:
            row["energy_eh"] = record["energy_eh"] = -1.2
        reader._change_file(bad, p, result, encode(record) + b"\n")
        bad[SNAPSHOT] = encode(p)
        tampered = pack(bad)
        assert inspect(c, tampered)["site_runs"]
        assert "第 2 份" in _compare(c, ps, (blobs[0], tampered), code=422)["error"]
    for bad in (blobs[1][:-1], pack({**files, "../private-marker": b""}), reader._site(c, ps[1])):
        _compare(c, ps, (blobs[0], bad), code=422)
    assert _compare(c, ps, blobs)["change"]["frozen"]


def test_confirm_scope_spent_stale_busy_distinct_from_single_report(calculate, monkeypatch):
    c, ps, blobs = _issue(calculate, monkeypatch)
    args = _scope(ps, blobs)
    raw = b"".join(blobs)
    a, b = args["reports"]
    for bad, code in [
        ({"consent": False}, 422),
        ({"consent": 1}, 422),
        ({"report": a}, 422),
        ({"reports": [a]}, 422),
        ({"reports": [a, b, b]}, 422),
        ({"reports": [a, dict(b, bytes=268435456)]}, 413),
        ({"reports": [a, dict(b, bytes=True)]}, 422),
        ({"reports": [a, dict(b, expected="f" * 64)]}, 409),
        ({"reports": [a, dict(b, plan_id=a["plan_id"])]}, 422),
        ({"reports": [a, dict(b, sha256=a["sha256"])]}, 422),
        ({"reports": [a, dict(b, systems=["s1", "s2"])]}, 422),
        ({"reports": [a, dict(b, systems=["s1"] * 5)]}, 422),
        ({"reports": [a, dict(b, energy_eh=-1)]}, 422),
        ({"reports": [a, dict(b, run_id="private-marker")]}, 422),
        (_scope(ps, blobs, "1234"), 422),
    ]:
        resp = c.post(PREPARE, json=args | bad)
        assert resp.status_code == code and "private-marker" not in resp.text
    _, pbe = calculate()
    other = original(c, url(pbe))
    assert "方法" in _compare(c, ps, (blobs[0], other), code=422)["error"]
    assert "方法" in _compare(c, ps, blobs[::-1], code=422)["error"]

    def prepare():
        return submit(c, PREPARE, **args)["preview_id"]

    def send(key, code=409, body=raw, **extra):
        return reader._send(c, key, body, code, **(METHODS | extra))

    for code, extra in (
        (413, {"Content-Length": str(256 * 1024**2 + 1)}),
        (422, {"X-MolWeave-SHA256": digest(raw)}),
        (415, {"Content-Type": "application/zip"}),
        (422, {"X-MolWeave-Check": "other"}),
    ):
        key = prepare()
        send(key, code, **extra)
        send(key)
    for changed in (raw[:-1], raw[::-1], blobs[1] + blobs[0], blobs[0] + blobs[1][::-1]):
        key = prepare()
        send(key, body=changed)
        send(key)
    key = prepare()
    reader._send(c, key, raw, 409)
    send(key)
    single = submit(c, PREPARE, **reader._request(blobs[0], None, reader._choose(ps[0], "12")))[
        "preview_id"
    ]
    send(single, body=blobs[0])
    reader._send(c, single, blobs[0], 409)
    key = prepare()
    submit(c, REVOKE, preview_id=key)
    send(key)
    with monkeypatch.context() as m:
        m.setattr(Previews, "TTL", 0)
        send(prepare())
    entered, release = threading.Event(), threading.Event()
    real = site_methods.compare

    def hold(requests, buffers):
        # Both ZIPs share one upload buffer, with boundaries fixed by the grant.
        assert buffers[0].obj is buffers[1].obj
        assert [v.nbytes for v in buffers] == [q.bytes for q in requests]
        entered.set()
        assert release.wait(15)
        return real(requests, buffers)

    monkeypatch.setattr(site_methods, "compare", hold)
    key, other = prepare(), prepare()
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(send, key, 200)
        try:
            assert entered.wait(15)
            send(other)
        finally:
            release.set()
        assert first.result()["mode"] == "methods"
    send(key)
    send(other)


def test_http_reopen_without_engine_project_or_cached_authority(calculate, monkeypatch, tmp_path):
    _, ps, blobs = _issue(calculate, monkeypatch)
    auth = _scope(ps, blobs, "21354")
    empty = tmp_path / "empty"
    empty.mkdir()

    def post(key, code):
        conn = HTTPConnection("127.0.0.1", port, timeout=15)
        try:
            headers = {**reader.BINARY, **METHODS, reader.TICKET: key, "X-MolWeave-Token": token}
            conn.request("POST", CHECK, b"".join(blobs), headers)
            r = conn.getresponse()
            body = r.read()
            assert r.status == code and r.getheader("cache-control") == "no-store"
            assert all(
                x.encode() not in body for x in (key, token, "private-marker", ps[0]["id"], ps[1]["id"])
            )
            return json.loads(body)
        finally:
            conn.close()

    with server(empty, tmp_path / "first.log") as (_, port):
        token = request(port, "/api/bootstrap")["token"]
        grant = request(port, PREPARE, auth, token)["preview_id"]
        old = request(port, PREPARE, auth, token)["preview_id"]
        v = post(grant, 200)
        assert v["change"]["delta"]["exact_eh"] == "-2E-15"
        post(grant, 409)
    with server(empty, tmp_path / "next.log") as (_, port):
        token = request(port, "/api/bootstrap")["token"]
        post(old, 409)
        assert post(request(port, PREPARE, auth, token)["preview_id"], 200) == v
    assert not list(empty.rglob("*.zip")) and not list(empty.rglob("project.json"))
    for log in ("first.log", "next.log"):
        assert "private-marker" not in (tmp_path / log).read_text(encoding="utf-8")
