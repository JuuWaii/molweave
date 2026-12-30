"""HTTP and numerical checks using invented local CP2K-shaped records only."""

import base64
import csv
import io
import json
import struct
import threading
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from hashlib import sha256
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile, ZipInfo

import pytest

from molweave import __version__, site_grid, site_grid_files
from molweave.consent import Previews
from molweave.sdf_group import fingerprint
from molweave.solid import _grid_setup, _run, _site_grid
from tests.core import test_site_energy as site
from tests.core.test_frame_project import reject, snapshot, url
from tests.core.test_instances import request, server
from tests.core.test_report_check import unpack
from tests.core.test_workbench import submit
from tests.solid.site_grid_fixture import ENERGIES, returned

calculate = site.calculate
_query = site._query
ROOT = "/site-grid/"


def _route(p):
    return url(p) + ROOT


def _preview(c, p, order="12"):
    query = _query(p, order)
    data = submit(c, _route(p) + "preview", **query)
    return data, dict(query, preview_id=data["preview_id"], consent=True)


def _body(raw):
    return base64.b64encode(raw).decode("ascii")


def _zip(c, p, action, params):
    response = c.post(_route(p) + action, json=params)
    assert response.status_code == 200, response.text[:160]
    assert response.headers["content-type"] == "application/zip"
    kind = "inputs" if action == "inputs" else "review"
    assert response.headers["content-disposition"].endswith(f'"MolWeave-site-grid-{kind}.zip"')
    assert response.headers["cache-control"] == "no-store"
    files = unpack(response.content)
    manifest = json.loads(files["manifest.json"])
    assert manifest["kind"] == "site-grid-" + kind and manifest["version"] == __version__
    assert sorted(files) == manifest["files"]
    assert {name: sha256(raw).hexdigest() for name, raw in files.items() if name != "SHA256SUMS"} == {
        name: digest
        for digest, name in (line.split("  ") for line in files["SHA256SUMS"].decode().splitlines())
    }
    for private in (
        p["id"],
        "private-marker",
        c.headers["X-MolWeave-Token"],
        params["preview_id"],
        "SYNTHETIC TEST ONLY",
    ):
        assert private.encode() not in b"".join(files.values())
    return response.content


def _read(files, name):
    return list(csv.DictReader(io.StringIO(files[name].decode("utf-8-sig"))))


def _fixture(c, p):
    view, q = _preview(c, p)
    raw = _zip(c, p, "inputs", q)
    return view, q, raw, returned(raw)


@pytest.mark.parametrize("plan", ["cp2k-pbe", "cp2k-pbe-d3"])
def test_eight_tasks_signed_decimal_controls_no_engine_and_no_writes(
    calculate, plan, monkeypatch, tmp_path
):
    c, p = calculate(plan)
    monkeypatch.setattr(_run, "execute", lambda *a: pytest.fail("external execution forbidden"))
    monkeypatch.setattr(_run, "configuration", lambda **kw: pytest.fail("no engine required"))
    before = snapshot(tmp_path)
    view, q, inputs, archive = _fixture(c, p)
    assert view["source"]["k_mesh"] == [5, 5, 1] and view["source"]["controls"]["eps_scf"] == 1e-7
    assert view["source"]["version"] == "2025.1"
    assert view["source"]["delta"]["exact_eh"] == "1E-15"
    assert not {"rows", "changes", "receipt_sha256"} & view.keys()
    assert view["command"] == "cp2k -i deck.inp -o run.out"
    files = unpack(inputs)
    batch = json.loads(files["batch.json"])
    assert batch == {k: v for k, v in view.items() if k not in ("preview_id", "expires_in")}
    assert len(_read(files, "points.csv")) == 8
    assert not any(k.endswith((".out", ".sh", ".py", ".cmd")) for k in files)
    assert (
        "dftd3.dat" in files["README.txt"].decode()
        if plan.endswith("d3")
        else "dftd3.dat" not in files["README.txt"].decode()
    )
    for i, point in enumerate(view["points"]):
        k = "abcd"[i // 2]
        sid = "s" + str(1 + i % 2)
        cut, rel = [(500, 60), (750, 60), (500, 85), (750, 85)][i // 2]
        assert (point["key"], point["folder"], point["role"]) == (k, "7" + k + sid, "AB"[i % 2])
        raw = files[point["folder"] + "/deck.inp"]
        baseline = files[f"7a{sid}/deck.inp"]
        assert raw == baseline.replace(b"CUTOFF 500", f"CUTOFF {cut}".encode()).replace(
            b"REL_CUTOFF 60", f"REL_CUTOFF {rel}".encode()
        )
        assert sha256(baseline).hexdigest() == q["records"][i % 2]["input_sha256"]
        assert sha256(raw).hexdigest() == point["input_sha256"] and b"EPS_SCF 1.0E-7" in raw
    assert _grid_setup.POINTS == {"a": (500, 60), "b": (650, 60), "c": (500, 80), "d": (650, 80)}
    body = dict(q, archive=_body(archive))
    data = submit(c, _route(p) + "verify", **body)
    assert data["preview_id"] != q["preview_id"] and data["batch_sha256"] == view["batch_sha256"]
    assert data["archive_sha256"] == sha256(archive).hexdigest()
    expected = {k: Decimal(b) - Decimal(a) for k, (a, b) in ENERGIES.items()}
    expected["original"] = Decimal("1e-15")
    # A change below a float ULP in each total remains visible after subtraction.
    assert Decimal(data["rows"][3]["vs_base"]["exact_eh"]) == Decimal("-1e-15")
    for row in data["rows"]:
        n = expected[row["key"]]
        assert Decimal(row["delta"]["exact_eh"]) == n
        assert row["delta"]["kj_mol"] == float(n * Decimal("2625.49964"))
        assert Decimal(row["vs_base"]["exact_eh"]) == n - expected["a"]
    assert [(r["from"], r["to"]) for r in data["changes"]] == [
        ("a", "b"),
        ("a", "c"),
        ("b", "d"),
        ("c", "d"),
        ("a", "d"),
        ("original", "a"),
    ]
    for row in data["changes"]:
        n = expected[row["to"]] - expected[row["from"]]
        assert Decimal(row["change"]["exact_eh"]) == n
        assert row["change"]["kj_mol"] == float(n * Decimal("2625.49964"))
    for point in data["points"]:
        log = unpack(archive)[point["folder"] + "/run.out"]
        assert point["output_sha256"] == sha256(log).hexdigest()
        assert (
            point["energy_printed"] in log.decode().splitlines()[point["evidence_lines"]["energy"] - 1]
        )
        assert point["orbitals"]["electrons"] == 80 and point["orbitals"]["occupied"] == 40
        assert point["max_atoms"] == ([1, 2] if point["key"] != "d" else list(range(1, 15)))
    params = dict(body, preview_id=data["preview_id"])
    out = unpack(_zip(c, p, "download", params))
    receipt = json.loads(out["review.json"])
    assert receipt == {k: v for k, v in data.items() if k not in ("preview_id", "expires_in")}
    assert receipt.pop("receipt_sha256") == fingerprint(receipt)
    assert not any(k.endswith((".inp", ".out", ".xyz")) for k in out)
    assert len(_read(out, "points.csv")) == 8 and len(_read(out, "changes.csv")) == 6
    assert Decimal(_read(out, "differences.csv")[-1]["vs_a_Eh"]) == Decimal("-1e-15")
    reject(c, _route(p) + "download", params)
    reject(c, _route(p) + "verify", body)
    # The same sixteen files can be selected in the other direction without renaming.
    swapped, params = _preview(c, p, "21")
    assert swapped["batch_sha256"] != view["batch_sha256"]
    folder = {key: _body(value) for key, value in unpack(archive).items()}
    reverse = submit(c, _route(p) + "verify", **params, files=folder)
    assert reverse["archive_sha256"] is None
    for group, key in (("rows", "delta"), ("changes", "change")):
        for x, y in zip(data[group], reverse[group], strict=True):
            assert x[key]["kj_mol"] == -y[key]["kj_mol"]
            assert Decimal(x[key]["exact_eh"]) == -Decimal(y[key]["exact_eh"])
    assert snapshot(tmp_path) == before


def _rewrite(files, kind=ZIP_DEFLATED, *, dirs=False):
    stream = io.BytesIO()
    with ZipFile(stream, "w", kind) as z:
        if dirs:
            for folder in sorted({n.partition("/")[0] for n in files}):
                z.writestr(folder + "/", b"")
        for name, raw in files.items():
            z.writestr(name, raw)
    return stream.getvalue()


def test_refuse_mutated_point_evidence_at_each_layer_and_different_batches(calculate):
    c, p = calculate("cp2k-pbe-d3")
    view, _, inputs, returned_zip = _fixture(c, p)
    table = unpack(returned_zip)
    name = "7bs2/run.out"
    base = table[name]
    for left, right in (
        ("2025.1", "2026.1"),
        ("SCF run converged", "SCF run NOT converged"),
        ("PROGRAM ENDED AT", ""),
        ("PROGRAM STARTED AT", ""),
        ("max_scf: 120", "max_scf: 100"),
        ("eps_scf: 1.00E-07", "eps_scf: 1.00E-09"),
        ("SCF PARAMETERS Density guess: ATOMIC", "SCF PARAMETERS Density guess: RESTART"),
        ("Density cutoff [a.u.]: 375.0", "Density cutoff [a.u.]: 750.0"),
        ("Relative density cutoff [a.u.]: 30.0", "Relative density cutoff [a.u.]: 42.5"),
        ("PW_GRID| Cutoff [a.u.] 375.0", "PW_GRID| Cutoff [a.u.] 250.0"),
        ("BRILLOUIN| K-Point grid 5 5 1", "BRILLOUIN| K-Point grid 3 3 1"),
        ("BRILLOUIN| Number Weight X Y Z", ""),
        ("0.08000", "0.09000"),
        ("PW_GRID| Bounds 1 -40 40 Points: 81", "PW_GRID| Bounds 1 -40 39 Points: 81"),
        ("PW_GRID| Information for grid number 2", "PW_GRID| Information for grid number 1"),
        ("DFT| XC derivatives PW", "DFT| XC derivatives SPLINE"),
        ("Number of spherical basis functions: 14", "Number of spherical basis functions: 12"),
        ("- Spherical basis functions: 120", "- Spherical basis functions: 124"),
        ("- Cartesian basis functions: 120", "- Cartesian basis functions: 119"),
        ("occupied orbitals: 40", "occupied orbitals: 41"),
        ("molecular orbitals: 40", "molecular orbitals: 39"),
        ("independent orbital functions: 120", "independent orbital functions: 119"),
        ("Number of electrons: 80", "Number of electrons: 81"),
        ("5.00000000E-09", "6.00000000E-09"),
        ("FORCES| 4 ", "FORCES| 5 "),
        ("FORCES| Sum", "BROKEN| Sum"),
        ("s8 Scaling Factor: 0.7220", "s8 Scaling Factor: 0.7520"),
        ("Zero Damping", "Other"),
        ("DFT-D3", "DFT-D2"),
        ("FUNCTIONAL| PBE:", "FUNCTIONAL| PBE0:"),
        ("mw_s2_d3", "mw_s1_d3"),
        ("4.240", "4.241"),
        ("1.060000", "1.060002"),
        ("DIIS/Diag.", "Other/OT"),
        ("0.00000008", "0.00000011"),
        ("The number of warnings for this run is : 0", "The number of warnings for this run is : 1"),
        ("energy [hartree] -8.", "energy [hartree] -9."),
        ("energy [hartree] -8.", "energy [hartree] NaN"),
        ("GTH-PBE-q10", "GTH-PBE-q2"),
        ("DZVP-MOLOPT", "TZVP-MOLOPT"),
        ("PROGRAM ENDED", "ERROR: bad\nPROGRAM ENDED"),
    ):
        assert left.encode() in base, left
        changed = base.replace(left.encode(), right.encode(), 1)
        with pytest.raises(ValueError, match="7bs2"):
            _site_grid.inspect(view["points"][3], table["7bs2/deck.inp"], changed, view["source"])
    for bad in (base + base, base[: len(base) // 2], b"\0" + base, b"private-marker"):
        with pytest.raises(ValueError, match="7bs2"):
            _site_grid.inspect(view["points"][3], table["7bs2/deck.inp"], bad, view["source"])
    for bad in (
        returned(inputs, "swap"),
        _rewrite({**table, "7as1/deck.inp": table["7as1/deck.inp"].replace(b"1.0E-7", b"1.0E-9")}),
        _rewrite({**table, name: table["7bs1/run.out"]}),
        _rewrite({**table, name: table["7ds2/run.out"]}),
        _rewrite(
            {**table, name: base.replace(b"Bounds 1 -40 40 Points: 81", b"Bounds 1 -41 40 Points: 82")}
        ),
    ):
        _, q = _preview(c, p)
        reject(c, _route(p) + "verify", dict(q, archive=_body(bad)), 422)
        reject(c, _route(p) + "verify", dict(q, archive=_body(returned_zip)))
    assert not any(k.endswith("run.out") for k in unpack(inputs))
    _, retry = _preview(c, p)
    assert len(submit(c, _route(p) + "verify", **retry, archive=_body(returned_zip))["rows"]) == 4


def test_transport_member_set_headers_and_actual_inflate_bounds(calculate):
    c, p = calculate()
    _, q, inputs, archive = _fixture(c, p)
    expected = {k: v for k, v in unpack(inputs).items() if k.endswith("deck.inp")}
    rows = unpack(archive)
    for kind in (ZIP_STORED, ZIP_DEFLATED):
        out = _rewrite(rows, kind, dirs=True)
        upload = site_grid.Upload(**q, archive=_body(out))
        assert site_grid_files.read(upload, expected) == (rows, sha256(out).hexdigest())
    key = next(iter(rows))
    smaller = {n: data for n, data in rows.items() if n != key}

    def read(raw):
        return site_grid_files.read(site_grid.Upload(**q, archive=_body(raw)), expected)

    duplicate = io.BytesIO()
    with ZipFile(duplicate, "w") as z:
        for name, data in rows.items():
            z.writestr(name, data)
        with pytest.warns(UserWarning, match="Duplicate"):
            z.writestr(key, b"duplicate")
    symbol = io.BytesIO()
    with ZipFile(symbol, "w") as z:
        info = ZipInfo(key)
        info.external_attr = 0o120777 << 16
        z.writestr(info, b"private-marker")
        for name, data in smaller.items():
            z.writestr(name, data)
    # Forge both local and directory sizes. A truncated inflate prefix is not a valid member.
    altered = bytearray(archive)
    index = altered.index(b"PK\x01\x02")
    struct.pack_into("<I", altered, 22, 1)
    struct.pack_into("<I", altered, index + 24, 1)
    for raw in (
        archive + b"trailer",
        b"stub" + archive,
        inputs,
        archive[:-3],
        _rewrite(smaller),
        duplicate.getvalue(),
        symbol.getvalue(),
        bytes(altered),
        archive.replace(key.encode(), b"x" * len(key), 1),
        _rewrite({**rows, "extra": b"private-marker"}),
        _rewrite({**smaller, "../private-marker": b"private-marker"}),
        _rewrite({**smaller, key.upper(): b"private-marker"}),
        _rewrite({**rows, key: b""}),
    ):
        with pytest.raises(ValueError, match="8 个指定目录"):
            read(raw)
    with pytest.raises(site_grid_files.TooLarge):
        read(_rewrite({**rows, "7as1/run.out": b"x" * (site_grid_files.MAX_LOG + 1)}))
    # No hidden fallback to extra members, file names supplied as commands, or base64 with whitespace.
    for extra in (
        {"files": {"../private-marker": "YQ=="}},
        {"archive": "YQ=\n="},
        {"archive": _body(archive), "files": {}},
        {"archive": _body(archive), "private-marker": 1},
    ):
        _, fresh = _preview(c, p)
        reject(c, _route(p) + "verify", dict(fresh, **extra), 422)
    _, fresh = _preview(c, p)
    reject(
        c, _route(p) + "verify", dict(fresh, archive=_body(_rewrite({**rows, key: b"x" * 65537}))), 413
    )


def test_ticket_identity_current_project_inputs_and_original_log_replay(
    calculate, tmp_path, monkeypatch
):
    c, p = calculate()
    _, q, _, raw = _fixture(c, p)
    path = _route(p)

    def opened():
        return _preview(c, p)[1]

    def verify(ticket):
        body = dict(ticket, archive=_body(raw))
        view = submit(c, path + "verify", **body)
        return dict(body, preview_id=view["preview_id"])

    for count in ("1", "11", "123", "12345"):
        reject(c, path + "preview", _query(p, count), 422)
    for key, val in [("plan_id", "cp2k-pbe-d3"), ("run_id", "1" * 12), ("updated_at", "invalid")]:
        reject(c, path + "preview", dict(_query(p, "12"), **{key: val}))
    reject(c, path + "preview", dict(_query(p, "12"), energy=0), 422)
    reject(c, path + "inputs", q)
    reject(c, path + "inputs", dict(opened(), consent=False), 403)
    reject(c, path + "verify", dict(opened(), archive=_body(raw), consent=False), 403)
    reject(c, path + "download", dict(verify(opened()), consent=False), 403)
    _, other = calculate()
    reject(c, _route(other) + "inputs", dict(opened(), **_query(other, "12")))
    reject(c, path + "inputs", dict(opened(), **_query(p, "21")))
    unused = opened()
    assert submit(c, path + "revoke", preview_id=unused["preview_id"]) == {"revoked": True}
    reject(c, path + "inputs", unused)
    ticket = opened()
    revoked = verify(ticket)
    submit(c, path + "revoke", preview_id=ticket["preview_id"])
    reject(c, path + "download", revoked)
    obsolete = verify(opened())
    replacement = opened()
    reject(c, path + "download", obsolete)
    # Entry bytes are identical, but the reviewed file was changed after preview.
    result = verify(replacement)
    repacked = _rewrite(unpack(raw), ZIP_STORED)
    reject(c, path + "download", dict(result, archive=_body(repacked)))
    reject(c, path + "download", result)
    folder = tmp_path / p["id"]
    doc = folder / "project.json"
    project = json.loads(doc.read_bytes())
    entry = next(f for f in project["files"] if f["kind"] == "log" and f["system_id"] == "s1")
    log = folder / "files" / entry["bundle"] / entry["path"]
    original = log.read_bytes()
    reused = {**unpack(raw), "7as1/run.out": original}
    reject(c, path + "verify", dict(opened(), archive=_body(_rewrite(reused))), 422)
    fresh = verify(opened())
    log.write_bytes(original + b"\n")
    reject(c, path + "download", fresh)
    log.write_bytes(original)
    reject(c, path + "download", fresh)
    with monkeypatch.context() as patch:
        patch.setattr(Previews, "TTL", 0)
        reject(c, path + "inputs", opened())

    # Permission checks precede even the bounded ZIP reader.
    def fail(*args):
        pytest.fail("no file read without a matching ticket")

    monkeypatch.setattr(site_grid_files, "read", fail)
    reject(c, path + "download", dict(opened(), archive=_body(raw)))
    reject(c, path + "verify", dict(opened(), archive=_body(raw), **_query(p, "21")))
    assert (
        c.post(
            path + "preview", headers={"X-MolWeave-Token": "wrong"}, json=_query(p, "12")
        ).status_code
        == 403
    )
    for header in ("X-Api-Key", "Authorization", "Content-Disposition", "X-MolWeave-Scope"):
        response = c.post(path + "preview", headers={header: "private-marker"}, json=_query(p, "12"))
        assert response.status_code == 422 and "private-marker" not in response.text
    assert c.post(path + "preview", json={"x": "x" * 4096}).status_code == 413
    assert (
        c.post(
            path + "preview",
            content='{"records":[],"records":[]}',
            headers={"Content-Type": "application/json"},
        ).status_code
        == 422
    )


def test_pending_cancel_and_replay_restore(calculate, monkeypatch):
    c, p = calculate()
    _, q, _, raw = _fixture(c, p)
    body = dict(q, archive=_body(raw))
    path = _route(p)
    started, finish = threading.Event(), threading.Event()
    compute = site_grid.calculate

    def paused(*args):
        result = compute(*args)
        started.set()
        assert finish.wait(timeout=10)
        return result

    with ThreadPoolExecutor(max_workers=2) as pool, monkeypatch.context() as patch:
        patch.setattr(site_grid, "calculate", paused)
        task = pool.submit(c.post, path + "verify", json=body)
        try:
            assert started.wait(timeout=10)
            assert submit(c, path + "revoke", preview_id=q["preview_id"])["revoked"]
        finally:
            finish.set()
        assert task.result().status_code == 409
    _, ticket = _preview(c, p)
    verified = submit(c, path + "verify", **dict(ticket, archive=_body(raw)))
    body["preview_id"] = verified["preview_id"]
    with ThreadPoolExecutor(max_workers=2) as pool:
        codes = list(pool.map(lambda _: c.post(path + "download", json=body).status_code, range(2)))
    assert sorted(codes) == [200, 409]


def test_actual_http_restart_with_jobs_disabled_and_original_copy(calculate, tmp_path):
    from tests.core.test_site_energy import _bind, _post

    _, project = calculate()
    folder = tmp_path / project["id"]
    doc = folder / "project.json"
    p = json.loads(doc.read_bytes())
    p["version"] = "0.94.0"
    _bind(doc, p)
    before = snapshot(folder)
    route = _route(p)
    with server(tmp_path, tmp_path / "server1.log") as (_, port):
        token = request(port, "/api/bootstrap")["token"]
        q = _query(p, "12")
        data = request(port, route + "preview", q, token)
        assert data["source"]["project_version"] == "0.94.0"
        params = dict(q, preview_id=data["preview_id"], consent=True)
        package = _post(port, token, route + "inputs", params, 200)
        raw = returned(package)
        _post(
            port, token, route + "verify", dict(params, archive=_body(returned(package, "swap"))), 422
        )
        ticket = request(port, route + "preview", q, token)["preview_id"]
        params.update(preview_id=ticket, archive=_body(raw))
        checked = request(port, route + "verify", params, token)
        params["preview_id"] = checked["preview_id"]
    with server(tmp_path, tmp_path / "server2.log") as (_, port):
        token = request(port, "/api/bootstrap")["token"]
        _post(port, token, route + "download", params, 409)
        for order in ("21", "12"):
            q = _query(p, order)
            ticket = request(port, route + "preview", q, token)["preview_id"]
            data = dict(q, consent=True, preview_id=ticket, archive=_body(raw))
            result = request(port, route + "verify", data, token)
            assert result["rows"][0]["delta"]["eh"] == checked["rows"][0]["delta"]["eh"] * (
                1 if order == "12" else -1
            )
            data["preview_id"] = result["preview_id"]
            package = _post(port, token, route + "download", data, 200)
            assert (
                json.loads(unpack(package)["review.json"])["receipt_sha256"] == result["receipt_sha256"]
            )
    assert snapshot(folder) == before
