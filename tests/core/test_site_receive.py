"""Receive synthetic fixed-cell CP2K artifacts via the loopback API. No solver or real data."""

import json
import threading
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from http.client import HTTPConnection

import pytest

from molweave import __version__, site_energy_export, site_receive, site_report
from molweave.consent import Previews
from molweave.storage import encode
from tests.core import test_site_energy as site
from tests.core.test_frame_project import snapshot, url
from tests.core.test_instances import request, server
from tests.core.test_library import FORM
from tests.core.test_report_check import SNAPSHOT, digest, inspect, original, pack, unpack
from tests.core.test_workbench import start, submit

calculate = site.calculate
PREPARE, CHECK, REVOKE = site_receive.ROUTES
BINARY = {"Content-Type": "application/octet-stream", "X-MolWeave-Check": "site"}
TICKET = "X-MolWeave-Preview"
META = "manifest.json"
DATA = "site-energy.json"


def _info(raw, independent=False):
    return {"bytes": len(raw), "sha256": digest(raw), "expected": digest(raw) if independent else None}


def _request(full, second, manual=None):
    return {
        "consent": True,
        "report": _info(full, True),
        "site": _info(second) if second else None,
        "selection": manual,
    }


def _send(c, key, body, code=200, **headers):
    response = c.post(CHECK, content=body, headers={**BINARY, TICKET: key, **headers})
    assert response.status_code == code, response.text[:200]
    assert response.headers["cache-control"] == "no-store"
    assert all(s not in response.text for s in ("private-marker", key))
    result = response.json()
    if code != 200:
        assert result.keys() == {"error"} and result["error"]
    return result


def _check(c, full, second=None, *, choose=None, code=200):
    grant = submit(c, PREPARE, **_request(full, second, choose))
    assert grant["expires_in"] == Previews.TTL
    return _send(c, grant["preview_id"], full + (second or b""), code)


def _choose(p, order):
    return {"run_id": p["results"][0]["run_id"], "systems": ["s" + i for i in order]}


def _site(c, p, order="12345"):
    data, query = site._preview(c, p, order)
    result = c.post(url(p) + site.DOWNLOAD, json=query)
    assert result.status_code == 200
    assert json.loads(unpack(result.content)[DATA]) == data
    return result.content


@pytest.mark.parametrize("plan", ["cp2k-pbe", "cp2k-pbe-d3"])
def test_two_archives_or_independent_report_without_project_changes(calculate, plan, tmp_path):
    c, p = calculate(plan)
    full = original(c, url(p))
    (run,) = inspect(c, full)["site_runs"]
    assert run["plan_id"] == plan
    assert [s["atom_count"] for s in run["systems"]] == [14, 14, 8, 6, 6]
    files = unpack(full)
    before = snapshot(tmp_path / p["id"])
    for order in ("12", "123", "12345", "21354"):
        second = _site(c, p, order)
        paired = _check(c, full, second)
        direct = _check(c, full, choose=_choose(p, order))
        assert direct["mode"] == "manual" and direct["site"] is None
        assert "未核对发件人" in direct["receipt"]
        assert paired["mode"] == "paired" and paired["site"]["version"] == __version__
        assert paired["report"]["compared"] and not paired["site"]["compared"]
        assert paired["site"]["sha256"] == digest(second)
        assert paired["report"]["sha256"] == digest(full)
        assert p["id"] not in str(paired)
        result = paired["result"]
        assert result == direct["result"] == json.loads(unpack(second)[DATA])
        assert len(result["registration_sha256"]) == 64
        assert paired["locations"] == direct["locations"]
        for r, f in zip(result["records"], paired["locations"], strict=True):
            assert r["system_id"] == f["system_id"]
            for k in ("source", "structure", "input", "output", "result"):
                assert r[k + "_sha256"] == digest(files[f[k]])
            assert (
                r["energy_printed"]
                in files[f["output"]].decode().splitlines()[r["evidence_lines"]["energy"] - 1]
            )
            assert r["max_atoms"] == [1, 2]
            assert r["output_sha256"] in paired["receipt"]
        assert all(
            k not in paired["receipt"]
            for k in ("structures/", "inputs/", "results/", "POSITION", "private-marker")
        )
        assert result["delta"]["exact_eh"] == ("-1E-15" if order[0] == "2" else "1E-15")
        if len(order) == 5:
            assert Decimal(result["frozen"]["delta"]["exact_eh"]) == Decimal("-0.019999999999999") * (
                1 if order[0] == "1" else -1
            )
        else:
            assert result["frozen"] is None
    assert snapshot(tmp_path / p["id"]) == before


def _stamp(files, version):
    """Simulate older exporters. Does not purport to run older binaries."""
    return pack(
        {
            k: v.replace(__version__.encode(), version.encode()).replace(
                __version__.replace(".", "_").encode(), version.replace(".", "_").encode()
            )
            for k, v in files.items()
        }
    )


def test_old_contract_current_export_and_unrelated_edits(calculate, tmp_path):
    c, p = calculate()
    doc = tmp_path / p["id"] / "project.json"
    p = json.loads(doc.read_bytes())
    p["version"] = "0.91.0"
    site._bind(doc, p)
    full, second = original(c, url(p)), _site(c, p)
    legacy = unpack(second)
    original_data = json.loads(legacy[DATA])
    original_data.pop("registration_sha256")
    legacy.update(site_energy_export.files(original_data, "0.94.0"))
    old = _stamp(legacy, "0.94.0")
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
        result = _check(c, _stamp(unpack(full), version), old)
        assert (
            result["report"]["version"] == version and result["result"]["project_version"] == "0.91.0"
        )
        assert "不能单独证明项目身份" in result["receipt"]
    assert _check(c, _stamp(unpack(full), "0.94.0"), second)["result"]["project_version"] == "0.91.0"
    previous = unpack(second)
    for version in (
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
    ):
        previous.update(site_energy_export.files(json.loads(previous[DATA]), version))
        assert _check(c, full, _stamp(previous, version))["site"]["version"] == version
    # A valid older general report remains readable outside this newer, narrower check.
    earlier = _stamp(unpack(full), "0.90.0")
    assert inspect(c, earlier)["site_runs"] == []
    _check(c, earlier, old, code=422)
    # Repack in a different order, same members. A new title or later literature
    # action is not a calculation edit.
    p["name"] = "另一份教学标题"
    doc.write_bytes(encode(p))
    form = dict(FORM, plan_id=p["selected_plan_id"])
    review = submit(c, url(p) + "/curation/preview", **form)
    saved = submit(
        c, url(p) + "/curation/save", **form, confirmed=True, preview_id=review["preview_id"]
    )
    submit(c, url(p) + "/bibliography", plan_id=p["selected_plan_id"], ids=[saved["curated"][0]["id"]])
    newer = original(c, url(p))
    assert inspect(c, newer)["counts"]["bibliography"] == 1
    assert FORM["fields"]["title"] not in str(_check(c, newer, second))
    assert digest(full) != digest(newer)
    assert (
        _check(c, newer, pack(dict(reversed(unpack(second).items()))))["result"]["project_version"]
        == "0.91.0"
    )
    for action in ("id", "file", "time", "binding"):
        files = unpack(newer)
        meta = json.loads(files[SNAPSHOT])
        if action == "id":
            meta["id"] = "a" * 32
            for name in (META, "report.html", "report.md"):
                files[name] = files[name].replace(p["id"].encode(), meta["id"].encode())
        elif action == "time":
            stamp = meta["results"][0]["recorded_at"]
            replacement = "2025-11-11T11:00:00+00:00"
            meta["results"][0]["recorded_at"] = replacement
            for name in ("report.html", "report.md"):
                files[name] = files[name].replace(
                    (stamp + " · " + meta["results"][0]["run_id"]).encode(),
                    (replacement + " · " + meta["results"][0]["run_id"]).encode(),
                    1,
                )
        elif action == "file":
            next(f for f in meta["files"] if f["path"].endswith(".out"))["id"] = "b" * 32
        else:
            next(e for e in meta["events"] if "force_bindings" in e)["force_bindings"]["s1"] = "d" * 64
        files[SNAPSHOT] = encode(meta)
        assert DATA in _check(c, pack(files), second, code=422)["error"]


def test_every_derived_member_cross_checked_even_with_new_checksums(calculate):
    c, p = calculate()
    full, second = original(c, url(p)), _site(c, p)
    files = unpack(second)
    for name in (DATA, "systems.csv", "mapping.csv", "comparison.svg", "differences.csv", "README.txt"):
        changed = files[name] + b" private-marker"
        if name == DATA:
            data = json.loads(files[name])
            data["delta"]["exact_eh"] = "0"
            changed = encode(data)
        assert name in _check(c, full, pack({**files, name: changed}), code=422)["error"]
    for change in (
        {"commit": "private-marker"},
        {"kind": "research"},
        {"plan_id": "cp2k-pbe-d3"},
        {"run_id": "a" * 12},
        {"version": "0.93.0"},
        {"files": sorted(files)[:-1]},
        {"secret": True},
    ):
        manifest = json.loads(files[META]) | change
        _check(c, full, pack({**files, META: encode(manifest)}), code=422)
    for name, content in (
        ("../private-marker", b""),
        ("other.txt", b""),
        ("LICENSE", b""),
        ("software/CITATION.cff", b""),
    ):
        _check(c, full, pack({**files, name: content}), code=422)
    _check(c, full, pack({k: v for k, v in files.items() if k != "mapping.csv"}), code=422)
    _check(c, full, pack({**files, DATA: b" " * 1_048_577}), code=413)
    _check(c, full, pack({**files, DATA: b"{}"}, rehash=False), code=422)
    _check(c, full, second[:-1], code=422)
    _check(c, second, full, code=422)
    # A syntactically valid build identifier is a claim, not a cryptographic signature.
    claim = {**json.loads(files[META]), "commit": "e" * 40}
    current = _check(c, full, pack({**files, META: encode(claim)}))
    assert current["site"]["commit"] == "e" * 40 and "自报提交" in current["receipt"]


def _change_file(files, p, name, data):
    info = next(f for f in p["files"] if f["path"] == name)
    files[name] = data
    info.update(size=len(data), sha256=digest(data))


def test_replay_requires_original_logs_structure_and_registration(calculate):
    c, p = calculate()
    full, second = original(c, url(p)), _site(c, p)
    evidence = unpack(full)
    log = next(n for n in evidence if n.endswith("/s1-cp2k-pbe.out"))
    result = log.removesuffix(".out") + "-result.json"
    # Even the broad report inventory, the output's file registration, the
    # result sidecar and the row's hash agree. The received log itself must pass.
    for a, b in (
        (b"SCF run converged", b"SCF run NOT converged"),
        (b"GLOBAL| Project name mw_s1_pbe", b"GLOBAL| Project name mw_s2_pbe"),
        (b"K-Point grid 5 5 1", b"K-Point grid 5 5 2"),
        (b"FORCES| 1 ", b"FORCES| 2 "),
        (b"-100.330000000000001", b"-100.730000000000001"),
    ):
        files = evidence.copy()
        meta = json.loads(files[SNAPSHOT])
        forged = files[log].replace(a, b, 1)
        assert forged != files[log]
        _change_file(files, meta, log, forged)
        meta["results"][0]["output_sha256"] = digest(forged)
        row = json.loads(files[result])
        row["output_sha256"] = digest(forged)
        _change_file(files, meta, result, encode(row) + b"\n")
        files[SNAPSHOT] = encode(meta)
        misleading = pack(files)
        assert inspect(c, misleading)["site_runs"]
        for kwargs in ({"choose": _choose(p, "12")}, {"second": second}):
            assert "A（s1）" in _check(c, misleading, code=422, **kwargs)["error"]
    for name in (
        "inputs/cp2k/s1-cp2k-pbe.inp",
        "structures/s1/s1.xyz",
        "structures/s1/s1-atoms.csv",
        result,
    ):
        files = evidence.copy()
        meta = json.loads(files[SNAPSHOT])
        _change_file(files, meta, name, files[name] + b"\n")
        files[SNAPSHOT] = encode(meta)
        _check(c, pack(files), choose=_choose(p, "12"), code=422)
    for key, value in (
        ("recipe_version", False),
        ("engines", ["xtb", "cp2k"]),
        ("task", "private-marker"),
    ):
        meta = json.loads(evidence[SNAPSHOT])
        next(r for r in meta["plans"] if r["id"] == meta["selected_plan_id"])[key] = value
        _check(c, pack({**evidence, SNAPSHOT: encode(meta)}), choose=_choose(p, "12"), code=422)
    files = evidence.copy()
    del files[log]
    _check(c, pack(files), second, code=422)
    meta = json.loads(evidence[SNAPSHOT])
    next(e for e in meta["events"] if "force_bindings" in e)["force_bindings"].pop("s1")
    _check(c, pack({**evidence, SNAPSHOT: encode(meta)}), second, code=422)
    assert _check(c, full, second)["mode"] == "paired"


def test_unrelated_runs_trajectory_and_wrong_references(calculate, service):
    c, p = calculate()
    raw = original(c, url(p))
    packet = _site(c, p)
    for plan in ("cp2k-pbe", "cp2k-pbe-d3"):
        _, other = calculate(plan)
        _check(c, raw, _site(c, other), code=422)
        _check(c, original(c, url(other)), packet, code=422)
    for order in ("13", "12354", "124", "16"):
        _check(c, raw, choose=_choose(p, order), code=422)
    c, path, _ = start(service, "xyz", "binding-wb97xd")
    sample = service[1]["trajectory_example"]
    submit(c, path + "/trajectory", system_id=sample["system_id"], text=sample["text"])
    trajectory = original(c, path)
    assert inspect(c, trajectory)["site_runs"] == []
    _check(c, trajectory, packet, code=422)
    _check(c, trajectory, choose=_choose(p, "12"), code=422)


def test_consent_quota_scope_expiry_busy_and_replay(calculate, monkeypatch):
    c, p = calculate()
    full, second = original(c, url(p)), _site(c, p)
    args = _request(full, second)
    raw = full + second
    for changes, code in (
        ({"consent": False}, 422),
        ({"consent": 1}, 422),
        ({"name": "private-marker"}, 422),
        ({"report": dict(args["report"], bytes=True)}, 422),
        ({"site": None}, 422),
        ({"selection": _choose(p, "12")}, 422),
        ({"site": dict(args["site"], bytes=2_097_153)}, 413),
        ({"report": dict(args["report"], bytes=268_435_457)}, 413),
        ({"report": dict(args["report"], expected="a" * 64)}, 409),
        ({"site": dict(args["site"], expected="a" * 64)}, 409),
    ):
        response = c.post(PREPARE, json=args | changes)
        assert response.status_code == code and "private-marker" not in response.text
    for order in ("11", "1234", "1", "12690"):
        assert c.post(PREPARE, json=_request(full, None, _choose(p, order))).status_code == 422
    for headers, code in (
        ({"Authorization": "private-marker"}, 422),
        ({"X-MolWeave-Token": "wrong"}, 403),
        ({"Content-Type": "application/zip"}, 415),
        ({"Content-Length": "300000000"}, 413),
        ({"X-MolWeave-Check": "confirm"}, 422),
        ({"X-MolWeave-SHA256": digest(full)}, 422),
    ):
        ticket = submit(c, PREPARE, **args)["preview_id"]
        _send(c, ticket, raw, code, **headers)
        if code != 403:
            _send(c, ticket, raw, 409)
    for changed in (raw[:-1], raw[::-1], full + second[::-1]):
        ticket = submit(c, PREPARE, **args)["preview_id"]
        _send(c, ticket, changed, 409)
        _send(c, ticket, raw, 409)
    key = submit(c, PREPARE, **args)["preview_id"]
    assert submit(c, REVOKE, preview_id=key) == {"revoked": True}
    _send(c, key, raw, 409)
    with monkeypatch.context() as m:
        m.setattr(Previews, "TTL", 0)
        _send(c, submit(c, PREPARE, **args)["preview_id"], raw, 409)
    with monkeypatch.context() as m:
        m.setattr(Previews, "CAPACITY", 1)
        key = submit(c, PREPARE, **args)["preview_id"]
        submit(c, PREPARE, **args)
        _send(c, key, raw, 409)
    key = submit(c, PREPARE, **args)["preview_id"]
    other = submit(c, PREPARE, **args)["preview_id"]
    entered, release = threading.Event(), threading.Event()
    real = site_report.replay

    def hold(*a):
        entered.set()
        assert release.wait(15)
        return real(*a)

    monkeypatch.setattr(site_report, "replay", hold)
    with ThreadPoolExecutor(max_workers=1) as pool:
        first = pool.submit(_send, c, key, raw)
        try:
            assert entered.wait(15)
            _send(c, key, raw, 409)
            _send(c, other, raw, 409)
        finally:
            release.set()
        assert first.result()["result"]["plan_id"] == "cp2k-pbe"
    _send(c, key, raw, 409)
    _send(c, other, raw, 409)


def test_http_empty_receiver_restart_and_no_private_files(calculate, tmp_path):
    c, p = calculate()
    f, s = original(c, url(p)), _site(c, p, "21354")
    empty = tmp_path / "receiver"
    empty.mkdir()
    auth = _request(f, s)
    auth["site"] = _info(s, True)

    def post(grant, code):
        conn = HTTPConnection("127.0.0.1", port, timeout=15)
        try:
            conn.request("POST", CHECK, f + s, {**BINARY, TICKET: grant, "X-MolWeave-Token": token})
            response = conn.getresponse()
            assert response.status == code
            data = response.read()
            assert not any(v.encode() in data for v in ("private-marker", p["id"], grant, token))
            return json.loads(data)
        finally:
            conn.close()

    with server(empty, tmp_path / "one.log") as (_, port):
        token = request(port, "/api/bootstrap")["token"]
        first = request(port, PREPARE, auth, token)
        earlier = request(port, PREPARE, auth, token)["preview_id"]
        view = post(first["preview_id"], 200)
        assert view["result"]["delta"]["exact_eh"] == "-1E-15"
        assert view["site"]["compared"] and view["report"]["compared"]
        post(first["preview_id"], 409)
    with server(empty, tmp_path / "two.log") as (_, port):
        token = request(port, "/api/bootstrap")["token"]
        post(earlier, 409)
        assert post(request(port, PREPARE, auth, token)["preview_id"], 200) == view
    assert not list(empty.rglob("project.json")) and not list(empty.rglob("*.zip"))
    for name in ("one.log", "two.log"):
        assert "private-marker" not in (tmp_path / name).read_text(encoding="utf-8")
