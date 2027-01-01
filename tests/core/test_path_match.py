"""Native receipt writers and genuine HTTP handlers. All electronic outputs here are synthetic."""

import csv
import io
import json
import threading
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from xml.etree import ElementTree
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

import pytest
from fastapi.testclient import TestClient

from molweave import (
    end_replay,
    path_exchange,
    path_g09,
    path_g09_report,
    path_pbe0_report,
)
from molweave import path_match as api
from molweave import path_match_report as match
from molweave import path_pbe0_runner as calc
from molweave._report_zip import MIB, Invalid, Limit, digest
from molweave.compute import _process
from molweave.compute._common import EH_KJ
from molweave.consent import Previews
from molweave.server import create_app
from molweave.storage import encode
from tests.compute.g09_synthetic import synthetic_log
from tests.compute.xtb_pbe0_fixture import transcript
from tests.core import test_end_replay as replay
from tests.core.test_path_exchange import fixed_envelope, sample
from tests.core.test_path_g09 import HANDOFF, KEY, PRIVATE, SIZES, headers
from tests.core.test_path_replay import SHA, pack, unpack

REVOKE = api.ACTIONS[0]


def make(source):
    original = end_replay.check(io.BytesIO(source))
    jobs = path_exchange.inputs(original)
    logs = [
        synthetic_log(gjf, energy=energy).replace(b"Link 0=TEST", PRIVATE.encode())
        for (*_, gjf), energy in zip(jobs, (-75.002, -75.0, -75.003), strict=True)
    ]
    gaussian = path_g09_report.archive(*path_g09_report.review(original, logs[::-1]))
    plan, problem = calc.plan(original)
    assert not problem
    receipts = tuple(
        transcript(json.loads(raw), e)[1]
        for raw, e in zip(plan.inputs, (-75.1, -75.10000000001, -75.0), strict=True)
    )
    pyscf = path_pbe0_report.archive(plan, receipts, calc.audit(plan, receipts))
    return original, pyscf, gaussian


@pytest.fixture(scope="module")
def group():
    raw = sample()
    return raw, *make(raw)


def post(c, files, status=200, key=None, **custom):
    h = headers(files, key) | custom
    r = c.post(api.DOWNLOAD if key else api.PREVIEW, content=b"".join(files), headers=h)
    assert r.status_code == status, r.content[:180]
    assert r.headers["cache-control"] == "no-store" and PRIVATE.encode() not in r.content
    if status != 200:
        assert set(r.json()) == {"error"}
        return r.json()["error"]
    if not key:
        data = r.json()
        assert set(data) == {"result", "expires_in", "preview_id"}
        assert len(data["preview_id"]) == 32
        return data
    assert r.headers["content-disposition"] == 'attachment; filename="MW-path-match.zip"'
    assert r.headers["x-molweave-source-sha256"] == digest(files[0])
    assert r.headers["x-molweave-zip-sha256"] == digest(r.content)
    assert len(r.content) <= 2 * MIB
    return r.content


def validate(blob, item, methods, files):
    fixed_envelope(blob)
    entries = unpack(blob)
    assert len(entries) == 14
    assert (
        entries["SHA256SUMS"]
        == "".join(
            f"{digest(value)}  {k}\n" for k, value in entries.items() if k != "SHA256SUMS"
        ).encode()
    )
    assert set(json.loads(entries["manifest.json"])["files"]) == set(entries)
    doc = json.loads(entries["comparison.json"])
    assert doc["schema"] == "molweave.path-match/1" and doc["synthetic"]
    assert doc["sha256"] == digest(files[0])
    assert doc["frames"] == item["frames"]
    assert doc["source"]["descent_zip_sha256"] == item["descent_zip_sha256"]
    assert doc["reports"] == [
        {k: v for k, v in info.items() if k != "index"} for info in item["reports"]
    ]
    assert [r["method"] for r in doc["reports"]] == methods[1:]
    html, svg = entries["report.html"], entries["comparison.svg"]
    assert svg in html and "合成格式测试".encode() in svg
    assert b"<script" not in html and b"href=" not in html and b"<foreignObject" not in svg
    for bad in (PRIVATE.encode(), b"Entering Gaussian System", b"preview_id", b"SCF Done:", b"init E="):
        assert all(bad not in value for value in entries.values())
    csv_rows = list(csv.DictReader(io.StringIO(entries["frames.csv"].decode("utf-8-sig"))))
    assert len(csv_rows) == 3 * len(methods)
    assert [r["energy_eh"] for r in csv_rows] == [
        row["eh"][k] for row in doc["frames"] for k in methods
    ]
    by = {r["role"]: r for r in doc["frames"]}
    assert list(by) == ["A", "peak", "B"]
    for i, row in enumerate(by.values()):
        assert row["frame"] == i and list(row["eh"]) == methods
        assert row["energy_eh"] == float(row["eh"]["xtb"])
        for k in methods:
            de = Decimal(row["eh"][k]) - Decimal(by["A"]["eh"][k])
            assert row["relative"][k] == float(de * Decimal(str(EH_KJ)))
    lines = list(csv.DictReader(io.StringIO(entries["differences.csv"].decode("utf-8-sig"))))
    assert [(d["left"], d["right"]) for d in lines] == [("B", "A"), ("peak", "A"), ("peak", "B")]
    for gap, line in zip(doc["differences"], lines, strict=True):
        a, b = by[gap["left"]]["eh"], by[gap["right"]]["eh"]
        values = {k: (Decimal(a[k]) - Decimal(b[k])) * Decimal(str(EH_KJ)) for k in methods}
        for k, val in values.items():
            assert gap["values"][k] == float(val) == float(line[k + "_kj_mol"])
            if k != "xtb":
                assert gap["shifts"][k] == float(val - values["xtb"])
        if len(values) == 3:
            assert gap["g09_minus_pyscf"] == float(values["g09"] - values["pyscf"])
        else:
            assert gap["g09_minus_pyscf"] is None and line["g09_minus_pyscf_kj_mol"] == ""
    assert doc["warnings"] and len(doc["limits"]) >= 3


@pytest.mark.parametrize("assignment", ["AB", "BA"])
def test_single_and_pair_replay_without_engine(
    service, assignment, group, monkeypatch, tmp_path, caplog
):
    if assignment == "BA":
        source, original, p, g = group
    else:
        source = sample(assignment)
        original, p, g = make(source)

    def never(*a, **kw):
        pytest.fail("no computation, environment probing or external execution")

    for obj, name in ((calc, "run"), (_process, "execute"), (_process, "executable")):
        monkeypatch.setattr(obj, name, never)
    c, boot = service
    before = sorted(tmp_path.rglob("*"))
    pair = set()
    for files, methods in (
        ([source, p], ["xtb", "pyscf"]),
        ([source, g], ["xtb", "g09"]),
        ([source, g, p], ["xtb", "pyscf", "g09"]),
        ([source, p, g], ["xtb", "pyscf", "g09"]),
    ):
        view = post(c, files)
        result = view["result"]
        assert result["assignment"] == assignment
        assert result["frames"][0]["sign"] == (-1 if assignment == "AB" else 1)
        assert result["frames"][1]["image"] == original["exchange"]["frames"][1]["image"]
        assert view["expires_in"] == 600 and result["synthetic"]
        for info in result["reports"]:
            assert info["sha256"] == digest(files[info["index"]])
        if len(methods) == 3:
            assert result["order_changed"]
            assert result["orders"]["pyscf"] == ["peak", "A", "B"]
            assert result["orders"]["g09"] == ["B", "A", "peak"]
        receipt = post(c, files, key=view["preview_id"])
        validate(receipt, result, methods, files)
        if len(methods) == 3:
            pair.add(receipt)
        post(c, files, 409, view["preview_id"])
    assert len(pair) == 1 and PRIVATE not in caplog.text
    assert boot["token"].encode() not in next(iter(pair))
    assert sorted(tmp_path.rglob("*")) == before and c.get("/api/bootstrap").json()["projects"] == []


def seal(entries, *, mode=0o100644, order=True, year=1980, level=6):
    """Reseal all hashes and retain the actual writer's metadata for semantic negatives."""
    parts = entries.copy()
    parts["SHA256SUMS"] = "".join(
        f"{digest(value)}  {k}\n" for k, value in sorted(parts.items()) if k != "SHA256SUMS"
    ).encode()
    out = io.BytesIO()
    with ZipFile(out, "w") as z:
        for name in sorted(parts, reverse=not order):
            info = ZipInfo(name, (year, 1, 1, 0, 0, 0))
            info.create_system = 3
            info.external_attr = mode << 16
            z.writestr(info, parts[name], compress_type=ZIP_DEFLATED, compresslevel=level)
    return out.getvalue()


def historic(blob, version):
    records = replay._version(unpack(blob), version)
    frames = json.loads(records["frames.json"])
    frames["version"] = version
    records["frames.json"] = encode(frames)
    return seal(records)


@pytest.mark.parametrize("version", ["0.124.0", "0.125.0", "0.126.0", "0.127.0", "0.128.0", "0.129.0"])
def test_compatible_legacy_dialects(group, version):
    files = unpack(group[0])
    inner = pack(replay._version(unpack(files[replay.SOURCE]), version))
    source = pack(replay._change_source(replay._version(files, version), inner))
    doc, now_p, now_g = make(source)
    ep = version if version in ("0.128.0", "0.129.0") else "0.127.0"
    eg = "0.129.0" if version == "0.129.0" else "0.128.0"
    p = historic(now_p, ep)
    g = historic(now_g, eg)
    data = match.review(doc, [p, g])[0]
    assert [v["version"] for v in data["reports"]] == [ep, eg]
    assert data["package_version"] == version
    with pytest.raises(Invalid, match="版本"):
        match.review(doc, [historic(now_p, "0.126.0")])
    with pytest.raises(Invalid, match="版本"):
        match.review(doc, [historic(now_g, "0.127.0")])


@pytest.mark.parametrize("idx", [2, 3])
def test_archive_and_metadata_boundaries(group, idx):
    doc, blob = group[1], group[idx]
    parts = unpack(blob)
    assert match.review(doc, [seal(parts)])
    for bad in (
        pack(parts),
        seal(parts, order=False),
        seal(parts, year=2027),
        seal(parts, mode=0o100755),
        seal(parts, mode=0o120777),
        seal(dict(parts, **{"../index": b"extra"})),
        seal(dict(parts, **{"run.js": b"1"})),
        seal(dict(parts, **{"Frames.json": b"duplicate"})),
        seal(dict(parts, **{"source/other.zip": blob})),
        seal({k: v for k, v in parts.items() if k != "B/geometry.xyz"}),
        blob[:-5],
        blob + b"extra",
        b"prefix" + blob,
        blob[:88] + bytes([blob[88] ^ 1]) + blob[89:],
    ):
        with pytest.raises(Invalid):
            match.review(doc, [bad])
    with pytest.raises(Limit):
        match.review(doc, [seal({**parts, "report.html": b"x" * (256 * 1024 + 1)})])
    for key in ("report.html", "frames.csv", "A/geometry.xyz", "software/CITATION.cff", "LICENSE"):
        with pytest.raises(Invalid):
            match.review(doc, [seal({**parts, key: parts[key] + b"<script>alert(1)</script>"})])
    for name, field, value in (
        ("manifest.json", "version", "0.131.0"),
        ("manifest.json", "commit", "unknown"),
        ("manifest.json", "descent_zip_sha256", "1" * 64),
        ("manifest.json", "minima_zip_sha256", "a" * 64),
        ("manifest.json", "extra", PRIVATE),
        ("frames.json", "schema", "fake"),
        ("frames.json", "warnings", ["invented"]),
        ("frames.json", "assignment", "AB"),
        ("frames.json", "relative_to", "B"),
    ):
        with pytest.raises(Invalid):
            match.review(
                doc, [seal({**parts, name: encode(dict(json.loads(parts[name]), **{field: value}))})]
            )


@pytest.mark.parametrize(
    "name,field,bad",
    [
        ("A/evidence.json", "title", "MW126-other"),
        ("peak/evidence.json", "charge", 1),
        ("B/evidence.json", "role", "A"),
        ("A/evidence.json", "synthetic", False),
        ("A/evidence.json", "revision", "A.02"),
        ("A/evidence.json", "energy_printed_eh", "-75.002"),
        ("B/evidence.json", "cycles", 8),
        ("peak/evidence.json", "max_error_angstrom", 1.0),
        ("A/evidence.json", "archive_line", 3),
        ("A/evidence.json", "orientation_line", False),
        ("peak/evidence.json", "title_line", 10**12),
        ("A/evidence.json", "log_sha256", PRIVATE),
        ("peak/evidence.json", "tight_energy_eh", 2e-6),
        ("B/evidence.json", "iterations", [[1, -75.0, 1e-10, 1e-8]]),
        ("A/evidence.json", "extra", PRIVATE),
        ("A/evidence.json", "archive_energy_eh", -1.0),
        ("A/evidence.json", "source_sha256", "a" * 64),
        ("A/evidence.json", "orientation_angstrom", []),
    ],
)
def test_g09_reconstructs_each_print_evidence(group, name, field, bad):
    _, doc, p, g = group
    parts = unpack(g)
    saved = json.loads(parts[name])
    assert saved.get(field) != bad
    parts[name] = encode(dict(saved, **{field: bad}))
    with pytest.raises(Invalid, match="第 2 份"):
        match.review(doc, [p, seal(parts)])


def test_even_coordinated_edits_of_g09_derived_files_must_pass_original_validator(group):
    _, doc, _, g = group
    parts = unpack(g)
    # Regenerate an otherwise coherent family of digests, HTML, CSV and
    # frames using an edited printed observation, not just a single wrong SHA.
    inputs = path_exchange.inputs(doc)
    parsed = []
    for role in calc.ROLES:
        obj = json.loads(parts[f"{role}/evidence.json"])
        for k in (
            "synthetic",
            "source_sha256",
            "role",
            "iteration_columns",
            "tight_rms",
            "tight_max",
            "tight_energy_eh",
            "max_cycles",
        ):
            obj.pop(k)
        obj["log_index"] = obj["position"]
        parsed.append(obj)

    def rewrite():
        view = path_g09_report.projection(doc, inputs, parsed, True)
        return path_g09_report.archive(view, inputs, parsed)

    assert rewrite() == g
    for field, value in (
        ("archive_rmsd", 1.0),
        ("conv", 0.002),
        ("scf_line", 1000000),
        ("revision", "D.09"),
        ("log_sha256", parsed[1]["log_sha256"]),
        ("energy_printed_eh", "-75.002000001"),
    ):
        good = parsed[0][field]
        parsed[0][field] = value
        with pytest.raises(Invalid, match="迭代证据"):
            match.review(doc, [rewrite()])
        parsed[0][field] = good
    parsed[1]["iterations"][-1][1] += 0.1
    with pytest.raises(Invalid, match="迭代证据"):
        match.review(doc, [rewrite()])


@pytest.mark.parametrize(
    "idx,member",
    [(2, "job.json"), (2, "output.log"), (2, "result.json"), (3, "single.gjf"), (3, "evidence.json")],
)
def test_role_swap_with_valid_hashes(group, idx, member):
    parts = unpack(group[idx])
    x, y = "peak/" + member, "B/" + member
    parts[x], parts[y] = parts[y], parts[x]
    with pytest.raises(Invalid):
        match.review(group[1], [seal(parts)])


def test_pyscf_damaged_or_unconverged_even_with_new_hashes(group):
    _, doc, p, g = group
    parts = unpack(p)
    for key, value in (
        ("cycles", 0),
        ("converged", False),
        ("grid_points", 0),
        ("trace_ds", 1e-9),
        ("energy_eh", -1111.0),
        ("scf_history_eh", []),
        ("source_sha256", "0" * 64),
    ):
        result = json.loads(parts["A/result.json"])
        result[key] = value
        changed = (json.dumps(result, sort_keys=True, allow_nan=False, indent=2) + "\n").encode()
        log = parts["A/output.log"].replace(
            digest(parts["A/result.json"]).encode(), digest(changed).encode()
        )
        with pytest.raises(Invalid, match="原生输出"):
            match.review(doc, [g, seal({**parts, "A/result.json": changed, "A/output.log": log})])
    receipt = json.loads(parts["frames.json"])
    receipt["frames"][0]["pbe0_eh"] += 1e-6
    with pytest.raises(Invalid, match="frames.json"):
        match.review(doc, [seal({**parts, "frames.json": encode(receipt)})])


def test_scope_expiry_source_binding_and_cleanup(group, service, monkeypatch):
    c = service[0]
    raw, _, p, g = group
    batch = [raw, p, g]
    # Same coordinates and same member bytes, new container identity.
    other = seal(unpack(raw), level=1)
    assert raw != other
    assert end_replay.check(io.BytesIO(other))["exchange"]["available"]
    assert "摘要" in post(c, [other, p], 422)
    post(c, [other, p, g], 409, **{SHA: digest(raw)})
    post(c, [raw, p, p], 422)
    post(c, [raw, g, g], 422)
    post(c, [raw, raw], 422)
    v = post(c, batch)["preview_id"]
    assert c.post(path_g09.ACTIONS[0], json={"preview_id": v}).status_code == 409
    post(c, batch, key=v)
    v = post(c, batch)["preview_id"]
    assert c.post(REVOKE, json={"preview_id": v}).json() == {"revoked": True}
    assert c.post(REVOKE, json={"preview_id": v}).status_code == 409
    post(c, batch, 409, v)
    for change in ([raw, p], [raw, g, p], [raw, seal(unpack(p), level=1), g]):
        v = post(c, batch)["preview_id"]
        post(c, change, 409, v)
        post(c, batch, 409, v)
    corrupt = unpack(g)
    corrupt["report.html"] += PRIVATE.encode()
    v = post(c, batch)["preview_id"]
    post(c, [raw, p, seal(corrupt)], 422, v)
    post(c, batch, 409, v)
    monkeypatch.setattr(Previews, "TTL", 0)
    v = post(c, batch)["preview_id"]
    post(c, batch, 409, v)


def test_restart_new_order_deterministic(group, tmp_path):
    raw, _, p, g = group
    stale = None
    saved = set()
    for files in ([raw, p, g], [raw, g, p]):
        with TestClient(
            create_app(tmp_path), base_url="http://127.0.0.1:8765", client=("127.0.0.1", 2973)
        ) as c:
            c.headers["X-MolWeave-Token"] = c.get("/api/bootstrap").json()["token"]
            if stale:
                post(c, [raw, p, g], 409, stale)
            saved.add(post(c, files, key=post(c, files)["preview_id"]))
            stale = post(c, files)["preview_id"]
    assert len(saved) == 1


def test_headers_only_and_no_loose_inputs(group, service, monkeypatch):
    c = service[0]
    raw, _, p, g = group

    def forbidden(*args):
        pytest.fail("invalid framing reached the ZIP reader")

    monkeypatch.setattr(end_replay, "check", forbidden)
    group = [raw, p, g]
    for status, k, v in (
        (415, "content-type", "application/zip"),
        (422, "X-MolWeave-Check", "no"),
        (422, SHA, "V" * 64),
        (422, KEY, "a" * 32),
        (422, "X-MolWeave-Prepare", "confirm"),
        (422, SIZES, "1,1,1"),
        (422, SIZES, "3,1,1,2"),
        (422, SIZES, "1, 1"),
        (422, SIZES, "123,0"),
        (422, SIZES, "010,1"),
        (422, "Content-Disposition", PRIVATE),
        (422, HANDOFF, "confirm"),
        (413, SIZES, f"{48 * MIB + 1},2,3"),
        (413, SIZES, f"1,{2 * MIB + 1}"),
        (400, "Content-Encoding", "gzip"),
        (411, "Content-Length", "?"),
        (403, "X-MolWeave-Token", "x" * 32),
        (403, "Origin", "https://example.org"),
    ):
        post(c, group, status, **{k: v})
    for req in (headers(group), headers(group, "a" * 32)):
        route = api.DOWNLOAD if KEY in req else api.PREVIEW
        for key in req:
            r = c.post(route, headers=[*req.items(), (key, req[key])], content=b"".join(group))
            assert r.status_code in (415, 422)
    post(c, group, 422, "a" * 32, **{HANDOFF: "no"})
    post(c, group, 422, "!" * 32)
    post(c, [raw], 422)
    post(c, [raw, p, g, p], 422)


def test_cancel_while_rendering_and_recover(group, service, monkeypatch):
    c = service[0]
    raw, _, p, g = group
    files = [raw, g, p]
    key = post(c, files)["preview_id"]
    rendering, release = threading.Event(), threading.Event()
    actual = match.archive

    def blocked(*args):
        rendering.set()
        assert release.wait(8)
        return actual(*args)

    monkeypatch.setattr(match, "archive", blocked)
    with ThreadPoolExecutor(1) as pool:
        f = pool.submit(post, c, files, 409, key)
        try:
            assert rendering.wait(8)
            post(c, files, 409)
            assert c.post(REVOKE, json={"preview_id": key}).status_code == 200
        finally:
            release.set()
        f.result(8)
    fresh = post(c, files)
    post(c, files, key=fresh["preview_id"])


@pytest.mark.parametrize("delta", ["0", "0.00000000000001", "-0.000002", "0.1"])
def test_geometry_of_figure_and_no_rounding_before_subtraction(delta):
    rows = []
    for i, k in enumerate(calc.ROLES):
        vals = {
            "xtb": str(Decimal(-75) + Decimal(delta) * i),
            "pyscf": str(Decimal(-175) - Decimal(delta) * i),
            "g09": str(Decimal(-176) + Decimal(delta) * i),
        }
        rows.append({"role": k, "eh": vals})
    result = match.compare(rows)
    assert result["order_changed"] == (Decimal(delta) != 0)
    assert result["differences"][0]["g09_minus_pyscf"] == float(
        4 * Decimal(delta) * Decimal(str(EH_KJ))
    )
    svg = match.figure(dict(result, sha256="1" * 64, synthetic=False))
    root = ElementTree.fromstring(svg)
    assert "max-width:" in root.get("style") and "height:auto" in root.get("style")
    points = root.findall(".//{*}circle")
    bars = root.findall(".//{*}line")
    assert len(points) == len(bars) == 9
    for dot, bar in zip(points, bars, strict=True):
        a, b = float(bar.get("x1")), float(dot.get("cx"))
        assert b == float(bar.get("x2")) and 110 <= b <= 256
        value = float(dot[0].text.split(" · ")[2].split()[0])
        assert (b > a) - (b < a) == (value > 0) - (value < 0)


def test_tied_printed_values_and_no_spurious_ranking(group):
    _, report, _, _ = group
    logs = [
        synthetic_log(gjf, energy=e)
        for (*_, gjf), e in zip(path_exchange.inputs(report), (-75.0, -74.99, -75.0), strict=True)
    ]
    gaussian = path_g09_report.archive(*path_g09_report.review(report, logs))
    result, src = match.review(report, [gaussian])
    assert result["differences"][0]["values"]["g09"] == 0
    assert result["orders"]["g09"] == ["A", "B", "peak"]
    assert "A = B → 峰帧" in unpack(match.archive(result, src))["report.html"].decode()
