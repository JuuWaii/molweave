"""Receive a complete native CP2K archive without an engine. Only synthetic silicon data."""

import hashlib
import io
import json
import struct
import sys
import threading
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

import pytest
from fastapi.testclient import TestClient

from molweave import __version__, grid, grid_files, grid_import, solid
from molweave.consent import Previews
from molweave.server import create_app
from molweave.solid import _process
from molweave.storage import Store, encode
from tests.core.test_grid import D3, PLAN, PREFIX, TEST_OUTPUT, read, run, ticket, wait, zip_files
from tests.core.test_workbench import archive, reset_plan, start, submit

PREVIEW = PREFIX + "import/preview"
SAVE = PREFIX + "import/save"
HEADERS = {"Content-Type": "application/zip", "X-Grid-Plan": PLAN}


def send(client, base, raw, *, plan=PLAN, key=None, code=200):
    headers = {**HEADERS, "X-Grid-Plan": plan}
    if key is not None:
        headers.update({"X-Grid-Preview": key, "X-Grid-Consent": "true"})
    r = client.post(base + (SAVE if key is not None else PREVIEW), content=raw, headers=headers)
    assert r.status_code == code, r.content[:200]
    assert r.headers["cache-control"] == "no-store"
    assert b"TEST-ONLY" not in r.content and b"PROGRAM STARTED" not in r.content
    return r.json()


def pack(files, *, rehash=True, change=None, windows=False):
    entries = files.copy()
    if rehash:
        entries.pop("SHA256SUMS", None)
        entries["SHA256SUMS"] = grid_files.checksums(entries)
    buf = io.BytesIO()
    with ZipFile(buf, "w") as z:
        for n, data in sorted(entries.items()):
            info = ZipInfo(n)
            if windows:
                info.create_system = 0
            if change and n == "README.md":
                change(info)
            z.writestr(info, data, compress_type=ZIP_DEFLATED)
    return buf.getvalue()


def unpack(raw):
    with ZipFile(io.BytesIO(raw)) as z:
        return {k: z.read(k) for k in z.namelist()}


def connection(home):
    return TestClient(create_app(home), base_url="http://127.0.0.1:8765", client=("127.0.0.1", 4082))


def setup(c):
    state = c.get("/api/bootstrap").json()
    c.headers["X-MolWeave-Token"] = state["token"]
    return c, state


@pytest.fixture(scope="module")
def native(tmp_path_factory):
    """Produce fresh native-format records using the same API as the workbench."""
    folder = tmp_path_factory.mktemp("grid-sender")
    for name in ("BASIS_MOLOPT", "GTH_POTENTIALS", "dftd3.dat"):
        (folder / name).write_bytes(b"SYNTHETIC TEST-ONLY")

    def execute(exe, data, work, deadline, *, cancelled):
        return TEST_OUTPUT((work / "input.inp").read_bytes()), b"TEST-ONLY synthetic diagnostic\n", ""

    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("MOLWEAVE_CP2K_EXE", str(Path(sys.executable).resolve()))
        patch.setenv("MOLWEAVE_CP2K_DATA", str(folder))
        patch.setattr(_process, "execute", execute)
        with connection(folder / "original") as c:
            service = setup(c)
            samples = {}
            for plan in [PLAN, D3]:
                _, base, _ = start(service, "poscar", plan)
                wait(c, run(c, base, plan))
                _, args = read(c, base)
                response = c.post(base + PREFIX + "download", json=args)
                zip_files(response)
                samples[plan] = response.content
    return samples


def snapshot(folder):
    return {
        x.relative_to(folder): hashlib.sha256(x.read_bytes()).digest()
        for x in folder.rglob("*")
        if x.is_file()
    }


@pytest.fixture
def destination(service, monkeypatch, tmp_path):
    def blocked(*args, **kwargs):
        raise AssertionError("offline import called an execution or engine capability")

    c, base, p = start(service, "poscar", PLAN)
    for k in ("grid_capability", "run_grid", "run_calculation"):
        monkeypatch.setattr(solid, k, blocked)
    monkeypatch.setattr(_process, "execute", blocked)
    return c, base, p, tmp_path / p["id"]


def store_copy(c, base, raw, plan=PLAN):
    view = send(c, base, raw, plan=plan)
    saved = send(c, base, raw, plan=plan, key=view["preview_id"])
    assert set(saved) == {"plan_id", "run_id", "origin"} and saved["origin"] == view["origin"]
    return view, {"plan_id": plan, "run_id": saved["run_id"]}


def test_supported_grid_versions():
    for message, versions in (
        (grid_import.NATIVE, grid_import.VERSIONS),
        (grid_import.KPOINT_NATIVE, grid_import.KPOINT_VERSIONS),
    ):
        assert versions[-1] == __version__
        assert versions[0] in message and __version__ in message and len(message) <= 500
    for minor, version in enumerate(grid_import.VERSIONS, start=19):
        assert version == f"0.{minor}.0"


@pytest.mark.parametrize("plan", [PLAN, D3])
@pytest.mark.parametrize(
    "archive_version,run_version",
    [
        (archive, run)
        for index, archive in enumerate(grid_import.VERSIONS)
        for run in grid_import.VERSIONS[: index + 1]
    ],
)
def test_external_roundtrip(service, native, tmp_path, plan, archive_version, run_version):
    c, base, p = start(service, "poscar", plan)
    raw = native[plan]
    if (archive_version, run_version) != (__version__, __version__):
        f = unpack(raw)
        meta = json.loads(f["manifest.json"])
        meta["run"]["version"] = run_version
        data = {n: v for n, v in f.items() if grid_files.MEMBER.fullmatch(n)}
        raw = pack(
            grid_files.members(
                meta["source"],
                data,
                json.loads(f["summary.json"]),
                meta["run"],
                version=archive_version,
            )
        )
    original = unpack(raw)
    m = json.loads(original["manifest.json"])
    root = tmp_path / p["id"]
    before = snapshot(root)
    preview = send(c, base, raw, plan=plan)
    assert snapshot(root) == before and c.get(base).json() == p
    assert preview["atom_count"] == 8 and len(preview["cell"]) == 3
    assert preview["d3"] is (plan == D3) and preview["k_mesh"] == [4, 4, 4]
    assert preview["elements"] == ["Si"] * 8 and preview["status"] == "success"
    assert preview["comparisons"] == json.loads(original["grid.json"])["comparisons"]
    assert len(preview["points"]) == 4 and len(preview["comparisons"]) == 4
    assert "run_id" not in preview and "snapshot_id" not in preview
    origin = preview["origin"]
    assert origin == {
        "kind": "external",
        "archive_version": archive_version,
        "run_version": run_version,
        "run_id": m["run"]["run_id"],
        "created_at": m["run"]["created_at"],
        "cp2k_version": "2025.1",
        "archive_sha256": hashlib.sha256(raw).hexdigest(),
        "source_sha256": m["source"]["source_sha256"],
    }
    saved = send(c, base, raw, plan=plan, key=preview["preview_id"])
    assert saved["origin"] == origin and saved["run_id"] != origin["run_id"]
    new = c.get(base).json()
    assert len(new["grid_runs"]) == 1 and new["grid_runs"][0]["origin"] == origin
    assert set(new["grid_runs"][0]) == {"plan_id", "id", "origin", "created_at", "status"}
    for key in ("results", "files", "figures", "literature", "selected_literature_ids"):
        assert new[key] == p[key]
    record = Store(tmp_path).load(p["id"])["grid_runs"][0]
    folder = root / "files" / record["bundle"]
    assert {x.relative_to(folder).as_posix() for x in folder.rglob("*") if x.is_file()} == {
        "receipt.json",
        *("grid/" + n for n in original if grid_files.MEMBER.fullmatch(n)),
    }
    query = {"plan_id": plan, "run_id": saved["run_id"]}
    r = submit(c, base + PREFIX + "result", **query)
    assert r["origin"] == origin and r["points"] == preview["points"]
    args = {**query, "snapshot_id": r["snapshot_id"]}
    resp = c.post(base + PREFIX + "download", json=args)
    assert "MolWeave-grid-review.zip" in resp.headers["content-disposition"]
    files = zip_files(resp)
    for n in original:
        if grid_files.MEMBER.fullmatch(n):
            assert original[n] == files[n]
    manifest = json.loads(files["manifest.json"])
    assert manifest["kind"] == "cp2k-grid-review" and manifest["origin"] == origin
    assert manifest["run"]["run_id"] == saved["run_id"]
    assert json.loads(files["summary.json"])["origin"] == origin
    assert origin["archive_sha256"] in files["README.md"].decode()
    assert "外部导入" in files["comparison.svg"].decode()
    assert not any(k.lower().endswith(".zip") for k in files)
    assert all(preview["preview_id"].encode() not in v for v in files.values())
    send(c, base, raw, plan=plan, key=preview["preview_id"], code=409)
    assert "已有" in send(c, base, raw, plan=plan, code=409)["error"]
    _, other, _ = start(service, "poscar", plan)
    assert "外部复核包" in send(c, other, resp.content, plan=plan, code=409)["error"]
    report = archive(c, base)
    assert not any(origin["archive_sha256"].encode() in v or b"TEST-ONLY" in v for v in report.values())
    assert "grid_runs" not in json.loads(report["metadata/project.json"])
    with connection(tmp_path) as fresh:
        setup(fresh)
        assert fresh.post(base + PREFIX + "download", json=args).status_code == 409
        replay = submit(fresh, base + PREFIX + "result", **query)
        assert replay["origin"] == origin and replay["comparisons"] == preview["comparisons"]
        assert (
            fresh.post(
                base + PREFIX + "download", json={**query, "snapshot_id": replay["snapshot_id"]}
            ).content
            == resp.content
        )


@pytest.mark.parametrize("variant", ["windows", "title", "cell", "atom", "order", "d3"])
def test_physical_inputs_current(service, native, variant):
    c, state = service
    payload = next(x for x in state["examples"] if x["name"] == "晶体硅").copy()
    payload.pop("description")
    spec = payload["systems"][0]
    text = spec["text"]
    if variant == "title":
        spec["text"] = "same crystal\n" + text.split("\n", 1)[1]
    if variant == "cell":
        spec["text"] = text.replace("5.43", "5.44")
    if variant == "atom":
        spec["text"] = text.replace("0.25 0.25 0.25", "0.249999 0.25 0.25")
    if variant == "order":
        spec["text"] = text.replace("0 0.5 0.5\n0.5 0 0.5", "0.5 0 0.5\n0 0.5 0.5")
    p = submit(c, "/api/projects", **payload)
    base = "/api/projects/" + p["id"]
    submit(c, base + "/select", plan_id=PLAN)
    raw = native[D3 if variant == "d3" else PLAN]
    if variant == "windows":
        f = unpack(raw)
        for n in ("NOTICE", "LICENSE", "software/CITATION.cff"):
            f[n] = f[n].replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
        raw = pack(f, windows=True)
    if variant in ("title", "windows"):
        view, q = store_copy(c, base, raw)
        assert (view["source_sha256"] != view["origin"]["source_sha256"]) is (variant == "title")
        assert submit(c, base + PREFIX + "result", **q)["origin"] == view["origin"]
    else:
        error = send(c, base, raw, code=409)["error"]
        assert ("PBE-D3" if variant == "d3" else "晶胞") in error
        assert not c.get(base).json().get("grid_runs")


@pytest.mark.parametrize("path", [PREVIEW, SAVE])
def test_transfer_is_binary_and_loopback_only(destination, native, path):
    c, base, p, root = destination
    before = snapshot(root)
    raw = native[PLAN]
    headers = HEADERS.copy()
    if path == SAVE:
        headers.update({"X-Grid-Consent": "true", "X-Grid-Preview": "a" * 32})
    for extras, code in [
        ({"Origin": "null"}, 403),
        ({"X-MolWeave-Token": "TEST-ONLY"}, 403),
        ({"Sec-Fetch-Site": "cross-site"}, 403),
        ({"Authorization": "TEST-ONLY"}, 422),
        ({"X-Api-Key": "TEST-ONLY"}, 422),
        ({"X-Grid-Plan": "cp2k-pbe-d4"}, 422),
        ({"X-Grid-Command": "TEST-ONLY"}, 422),
        ({"Content-Disposition": "attachment; filename=TEST-ONLY"}, 422),
        ({"Content-Encoding": "gzip"}, 400),
        ({"Content-Length": str(48 * 1024**2 + 1)}, 413),
        ({"Content-Length": "1"}, 422),
        ({"Content-Type": "text/html"}, 415),
        ({"Content-Type": "application/json"}, 415),
    ]:
        r = c.post(base + path, headers={**headers, **extras}, content=raw)
        assert r.status_code == code and b"TEST-ONLY" not in r.content
    for extra in [("X-Grid-Plan", PLAN), ("Content-Type", "application/zip")]:
        assert c.post(base + path, headers=[*headers.items(), extra], content=raw).status_code in (
            422,
            415,
        )
    assert c.post(base + path + "?file=TEST-ONLY", headers=headers, content=raw).status_code == 422
    assert c.post(base + path, headers=headers, content=b"").status_code == 422
    assert c.post(base + PREFIX + "run", headers=headers, content=raw).status_code == 415
    if path == PREVIEW:
        for k in ("X-Grid-Consent", "X-Grid-Preview"):
            assert c.post(base + path, headers={**headers, k: "true"}, content=raw).status_code == 422
    else:
        for val in ("1", "True", "", "false"):
            assert (
                c.post(base + path, headers={**headers, "X-Grid-Consent": val}, content=raw).status_code
                == 403
            )
        assert c.post(base + path, headers=HEADERS, content=raw).status_code == 403
    assert snapshot(root) == before and c.get(base).json() == p


@pytest.mark.parametrize(
    "cause",
    ["wrong-zip", "other-project", "file-change", "project-change", "expired", "restart", "execution"],
)
def test_ticket_cannot_change_scope(service, native, tmp_path, cause, monkeypatch):
    c, base, p = start(service, "poscar", PLAN)
    raw = native[PLAN]
    v = send(c, base, raw)
    original = v["preview_id"]
    key = original
    target = base
    posted = raw
    if cause == "wrong-zip":
        posted = native[D3]
    elif cause == "other-project":
        _, target, _ = start(service, "poscar", PLAN)
    elif cause == "file-change":
        f = next(f for f in p["files"] if f["path"].endswith(".inp"))
        path = Store(tmp_path).file(Store(tmp_path).load(p["id"]), f)
        path.write_bytes(path.read_bytes() + b"\n")
    elif cause == "project-change":
        submit(c, base + "/references", ids=[])
    elif cause == "expired":
        monkeypatch.setattr(Previews, "TTL", -1)
        key = send(c, base, raw)["preview_id"]
    elif cause == "restart":
        with connection(tmp_path) as second:
            setup(second)
            send(second, base, raw, key=key, code=409)
        return
    else:
        key = ticket(c, base)["preview_id"]
        args = {"plan_id": PLAN, "preview_id": original, "consent": True}
        assert c.post(base + PREFIX + "run", json=args).status_code == 409
    send(c, target, posted, key=key, code=409)
    send(c, base, raw, key=key, code=409)
    assert not c.get(base).json().get("grid_runs")


@pytest.mark.parametrize(
    "field",
    [
        "script",
        "svg",
        "nested",
        "name",
        "traversal",
        "absolute",
        "dup",
        "manifest",
        "status",
        "run",
        "version",
        "run-version",
        "date",
        "clock",
        "digest",
        "run-match",
        "sha",
        "field",
        "boolean",
        "precision",
        "cassette",
        "grid.json",
        "a/output.out",
        "b/input.inp",
        "c/forces.csv",
        "points.csv",
        "force-deltas.csv",
        "comparisons.csv",
        "missing",
        "swapped",
        "omitted",
        "nonfinite",
        "duplicate-member",
        "diag",
        "software",
        "licence",
        "title",
        "pbe",
        "cell",
        "charge",
        "k_mesh",
        "inputs_sha256",
        "order",
        "project",
    ],
)
def test_outer_and_inner_tampering_rejected_even_after_rehash(destination, native, field):
    c, base, p, root = destination
    files = unpack(native[PLAN])
    before = snapshot(root)
    meta = json.loads(files["manifest.json"])
    source = meta["source"]
    run = meta["run"]
    summary = json.loads(files["summary.json"])
    if field == "script":
        files["README.md"] += b"<script>TEST-ONLY</script>"
    elif field == "svg":
        files["comparison.svg"] = b'<svg onload="TEST-ONLY"/>'
    elif field in ("nested", "name", "traversal", "absolute"):
        name = {
            "nested": "raw.zip",
            "name": "a\\input.inp",
            "traversal": "../TEST-ONLY",
            "absolute": "/TEST-ONLY",
        }[field]
        files.pop("d/stderr.txt")  # Stay within the member limit to test actual path validation.
        files[name] = b"TEST-ONLY"
    elif field == "dup":
        files["manifest.json"] = b'{"version":"0.19.0",' + files["manifest.json"][1:]
    elif field == "manifest":
        meta["files"].remove("summary.json")
    elif field == "status":
        meta["status"] = "cancelled"
    elif field == "run":
        run["run_id"] = "TEST-ONLY"
    elif field == "version":
        meta["version"] = "0.1.0"
    elif field == "run-version":
        run["version"] = "99.1.0"
    elif field == "date":
        run["created_at"] = summary["created_at"] = "2026-02-29T10:00:00.000+00:00"
    elif field == "clock":
        run["created_at"] = "2000-01-01T00:00:00.000+00:00"
    elif field == "digest":
        run["engine_fingerprint"] = "a" * 64
    elif field == "run-match":
        summary["run_id"] = "a" * 32
    elif field == "sha":
        files["SHA256SUMS"] += b"TEST-ONLY"
    elif field == "field":
        meta["foreign"] = "TEST-ONLY"
    elif field == "boolean":
        source["multiplicity"] = True
    elif field == "precision":
        summary["points"][1]["energy_eh_printed"] += "0"
    elif field == "cassette":
        files["manifest.json"] = b"[" * 1600 + b"]" * 1600
    elif field == "missing":
        del files["c/output.out"]
    elif field == "swapped":
        files["a/output.out"], files["b/output.out"] = files["b/output.out"], files["a/output.out"]
    elif field == "omitted":
        del files["d/input.inp"]
    elif field == "nonfinite":
        files["summary.json"] = files["summary.json"].replace(b"-8.000001", b"NaN", 1)
    elif field == "diag":
        files["a/stderr.txt"] += b"TEST-ONLY"
    elif field == "software":
        files["software/MolWeave.bib"] += b"TEST-ONLY"
    elif field == "licence":
        files["LICENSE"] = b"TEST-ONLY"
    elif field == "title":
        meta["software"]["name"] = "TEST-ONLY"
    elif field == "pbe":
        source["d3"] = True
    elif field == "cell":
        source["cell"][0][0] += 1e-10
    elif field == "charge":
        source["charge"] = 2
    elif field == "k_mesh":
        source["k_mesh"][0] += 1
    elif field == "inputs_sha256":
        source["inputs_sha256"]["c"] = "0" * 64
    elif field == "order":
        source["points"] = source["points"][::-1]
    elif field == "project":
        meta["kind"] = "cp2k-grid-review"
    elif field == "duplicate-member":
        files.pop("d/stderr.txt")
    else:
        files[field] += b"TEST-ONLY"
    if field not in ("dup", "cassette"):
        files["manifest.json"] = encode(meta)
    if field != "nonfinite":
        files["summary.json"] = encode(summary)
    raw = pack(files, rehash=field != "sha")
    if field == "duplicate-member":
        dest = io.BytesIO(raw)
        with ZipFile(dest, "a") as z, pytest.warns(UserWarning, match="Duplicate"):
            z.writestr(ZipInfo("a/input.inp"), files["a/input.inp"], compress_type=ZIP_DEFLATED)
        raw = dest.getvalue()
    send(c, base, raw, code=409)
    assert snapshot(root) == before and c.get(base).json() == p


@pytest.mark.parametrize(
    "variant",
    [
        "symlink",
        "executable",
        "attr",
        "comment",
        "extra",
        "trailer",
        "prefix",
        "count",
        "encrypted",
        "crc",
        "local-header",
        "bad-deflate",
        "truncated",
        "length",
        "empty",
        "central",
        "large",
        "zip64",
    ],
)
def test_envelope_limits(native, variant, monkeypatch):
    raw = native[PLAN]
    if variant in ("symlink", "executable", "attr", "comment", "extra"):

        def edit(info):
            if variant == "comment":
                info.comment = b"TEST-ONLY"
            elif variant == "extra":
                info.extra = b"\x01\x00\x00\x00"
            else:
                info.external_attr = {
                    "symlink": 0o120777 << 16,
                    "executable": 0o100755 << 16,
                    "attr": 0x400,
                }[variant]

        raw = pack(unpack(raw), change=edit)
    elif variant == "trailer":
        raw += b"TEST-ONLY"
    elif variant == "prefix":
        raw = b"TEST-ONLY" + raw
    elif variant == "truncated":
        raw = raw[:-1]
    elif variant == "large":
        f = unpack(raw)
        f["grid.json"] = b"a" * (256 * 1024 + 1)
        raw = pack(f)
    elif variant == "empty":
        raw = b""
    else:
        raw = bytearray(raw)
        cd = struct.unpack_from("<I", raw, len(raw) - 6)[0]
        if variant == "count":
            struct.pack_into("<HH", raw, len(raw) - 14, 65535, 65535)
        if variant == "central":
            struct.pack_into("<I", raw, len(raw) - 10, 9999999)
        if variant == "zip64":
            raw[-42:-38] = b"PK\x06\x07"
        if variant == "encrypted":
            raw[cd + 8] = 1
        if variant == "local-header":
            raw[30] = 0
        if variant == "crc":
            raw[14] ^= 2
            raw[cd + 16] ^= 2
        if variant == "bad-deflate":
            raw[39] ^= 6
        if variant == "length":
            struct.pack_into("<I", raw, 22, 16)
            struct.pack_into("<I", raw, cd + 24, 16)
    if variant in ("count", "central", "zip64"):
        monkeypatch.setattr(
            grid_import,
            "ZipFile",
            lambda *args: pytest.fail("central directory should be bounded first"),
        )
    with pytest.raises(grid_import.BAD):
        grid_import._unpack(raw)


@pytest.mark.parametrize("cause", ["quota", "count", "after-stage", "last-write", "same-snapshot"])
def test_full_commit_or_no_change(destination, native, monkeypatch, cause):
    c, base, p, root = destination
    before = snapshot(root)
    raw = native[PLAN]
    key = send(c, base, raw)["preview_id"]
    if cause == "quota":
        monkeypatch.setattr(grid, "MAX_TOTAL", 1024)
    elif cause == "count":
        monkeypatch.setattr(grid, "MAX_FILES", len(p["files"]))
    elif cause == "same-snapshot":

        def conflict(*args):
            raise grid.Conflict("project changed")

        monkeypatch.setattr(grid, "_check_current", conflict)
    else:

        def fail(*args):
            raise OSError("TEST-ONLY")

        if cause == "last-write":
            monkeypatch.setattr(Store, "save", fail)
        else:
            monkeypatch.setattr(grid_files, "capture", fail)
    send(c, base, raw, key=key, code=409)
    assert not any(x.name.startswith(".work-") for x in root.iterdir())
    assert snapshot(root) == before and c.get(base).json() == p


@pytest.mark.parametrize(
    "cause", ["input", "missing", "output", "source", "origin", "receipt", "csv", "extra", "strip"]
)
def test_saved_import_rechecked_on_download_and_read(destination, native, cause):
    c, base, _p, root = destination
    _, q = store_copy(c, base, native[PLAN])
    view = submit(c, base + PREFIX + "result", **q)
    path = root / "project.json"
    state = json.loads(path.read_bytes())
    record = state["grid_runs"][0]
    receipt = root / "files" / record["bundle"] / "receipt.json"
    data = receipt.parent / "grid"
    if cause == "origin":
        record["origin"]["archive_sha256"] = "0" * 64
        path.write_bytes(encode(state))
    elif cause == "strip":
        record.pop("origin")
        path.write_bytes(encode(state))
    elif cause == "receipt":
        receipt.write_bytes(receipt.read_bytes() + b" ")
    elif cause == "source":
        state["structures"][0]["cell"][1][1] += 0.1
        path.write_bytes(encode(state))
    elif cause == "extra":
        (data / "a" / "added.txt").write_bytes(b"TEST-ONLY")
    elif cause == "missing":
        (data / "a" / "output.out").unlink()
    else:
        f = data / {"input": "c/input.inp", "output": "b/output.out", "csv": "force-deltas.csv"}[cause]
        f.write_bytes(f.read_bytes() + b"TEST-ONLY")
    assert c.post(base + PREFIX + "result", json=q).status_code == 409
    assert (
        c.post(base + PREFIX + "download", json=dict(q, snapshot_id=view["snapshot_id"])).status_code
        == 409
    )


def test_saved_import_replays_even_when_receipt_hashes_are_refreshed(destination, native):
    c, base, _p, root = destination
    _, q = store_copy(c, base, native[PLAN])
    path = root / "project.json"
    state = json.loads(path.read_bytes())
    record = state["grid_runs"][0]
    receipt = root / "files" / record["bundle"] / "receipt.json"
    name = "a/output.out"
    output = receipt.parent / "grid" / name
    raw = output.read_bytes().replace(b"SCF run converged", b"SCF not converged")
    assert raw != output.read_bytes() and len(raw) == output.stat().st_size
    output.write_bytes(raw)
    data = json.loads(receipt.read_bytes())
    data["files"][name] = hashlib.sha256(raw).hexdigest()
    receipt.write_bytes(encode(data))
    record["sha256"] = hashlib.sha256(receipt.read_bytes()).hexdigest()
    path.write_bytes(encode(state))
    assert c.post(base + PREFIX + "result", json=q).status_code == 409


def test_explicit_reset_and_origin_isolation(service, native):
    c, base, _ = start(service, "poscar", PLAN)
    _, q = store_copy(c, base, native[PLAN])
    target = submit(c, base + "/select/preview", plan_id=D3)
    assert target["requires_confirmation"] and target["counts"]["grid_runs"] == 1
    assert len(c.get(base).json()["grid_runs"]) == 1
    changed = reset_plan(c, base, D3)
    assert not changed.get("grid_runs")
    assert c.post(base + PREFIX + "result", json=q).status_code == 409
    send(c, base, native[PLAN], plan=D3, code=409)
    store_copy(c, base, native[D3], D3)
    assert len(c.get(base).json()["grid_runs"]) == 1


def test_stored_native_and_external_records_remain_separate(service, native, monkeypatch, tmp_path):
    c, base, _ = start(service, "poscar", PLAN)
    for name in ("BASIS_MOLOPT", "GTH_POTENTIALS"):
        (tmp_path / name).write_bytes(b"Test-only mock")
    monkeypatch.setenv("MOLWEAVE_CP2K_EXE", str(Path(sys.executable).resolve()))
    monkeypatch.setenv("MOLWEAVE_CP2K_DATA", str(tmp_path))
    monkeypatch.setattr(
        _process,
        "execute",
        lambda exe, data, work, deadline, *, cancelled: (
            TEST_OUTPUT((work / "input.inp").read_bytes()),
            b"",
            "",
        ),
    )
    wait(c, run(c, base))
    old, args = read(c, base)
    original = c.post(base + PREFIX + "download", json=args).content
    assert "已有" in send(c, base, original, code=409)["error"]
    _, q = store_copy(c, base, native[PLAN])
    imported = submit(c, base + PREFIX + "result", **q)
    assert imported["origin"]["run_id"] != old["run_id"]
    items = c.get(base).json()["grid_runs"]
    assert len(items) == 2 and items[0]["origin"] == imported["origin"] and "origin" not in items[1]
    view = submit(
        c,
        base + "/research-doc/preview",
        title="",
        plan_id=PLAN,
        include_results=True,
        include_references=False,
        include_bibliography=False,
    )
    assert view["counts"]["results"] == 2
    rows = [s for section in view["sections"] for s in section["paragraphs"] if "实空间网格四点 ·" in s]
    assert len(rows) == 2
    assert "外部回读" in rows[0] and items[0]["id"][:12] in rows[0]
    assert "本机" in rows[1] and items[1]["id"][:12] in rows[1]
    assert c.post(base + PREFIX + "download", json=args).status_code == 409
    _, fresh = read(c, base, index=1)
    assert c.post(base + PREFIX + "download", json=fresh).content == original


def test_concurrent_import_and_project_write_refused(service, native, monkeypatch):
    c, base, _ = start(service, "poscar", PLAN)
    raw = native[PLAN]
    key = send(c, base, raw)["preview_id"]
    started, release = threading.Event(), threading.Event()
    replay = solid.replay_grid
    result = []

    def hold(*args):
        started.set()
        assert release.wait(timeout=10)
        return replay(*args)

    monkeypatch.setattr(solid, "replay_grid", hold)

    def first():
        result.append(send(c, base, raw, key=key))

    thread = threading.Thread(target=first)
    thread.start()
    try:
        assert started.wait(timeout=10)
        send(c, base, raw, key=key, code=409)
        assert c.post(base + "/references", json={"ids": []}).status_code == 409
        assert not c.get(base).json().get("grid_runs")
    finally:
        release.set()
        thread.join(timeout=10)
    assert len(result) == 1 and not thread.is_alive()
    assert len(c.get(base).json()["grid_runs"]) == 1


def test_preview_and_saved_replay_do_not_create_project_scratch(destination, native, monkeypatch):
    c, base, _, root = destination
    raw = native[PLAN]

    def forbid(*args, **kwargs):
        pytest.fail("import preview or replay tried to stage a file")

    with monkeypatch.context() as mp:
        mp.setattr(grid, "TemporaryDirectory", forbid)
        mp.setattr(Path, "write_bytes", forbid)
        mp.setattr(Path, "mkdir", forbid)
        v = send(c, base, raw)
    saved = send(c, base, raw, key=v["preview_id"])
    q = {"plan_id": PLAN, "run_id": saved["run_id"]}
    before = snapshot(root)
    with monkeypatch.context() as mp:
        mp.setattr(grid, "TemporaryDirectory", forbid)
        mp.setattr(Path, "write_bytes", forbid)
        mp.setattr(Path, "mkdir", forbid)
        review = submit(c, base + PREFIX + "result", **q)
        files = zip_files(
            c.post(base + PREFIX + "download", json=dict(q, snapshot_id=review["snapshot_id"]))
        )
        assert json.loads(files["manifest.json"])["kind"] == "cp2k-grid-review"
    assert before == snapshot(root)
