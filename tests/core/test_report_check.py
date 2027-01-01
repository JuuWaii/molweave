"""Read the same artifact a recipient would receive. No external engines or network."""

from __future__ import annotations

import hashlib
import io
import json
import stat
import struct
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile, ZipInfo

import pytest

from molweave import __version__, _report_zip, report_check
from molweave.storage import encode
from tests.core.test_library import FORM, Books
from tests.core.test_search_returns import Desk, article, online, search
from tests.core.test_workbench import start, submit

URL = "/api/report/check"
HEADERS = {"Content-Type": "application/zip", "X-MolWeave-Check": "confirm"}
SHA = "X-MolWeave-SHA256"
SNAPSHOT = "metadata/project.json"
MANIFEST = "manifest.json"
SUMS = "SHA256SUMS"


def digest(data):
    return hashlib.sha256(data).hexdigest()


def inspect(c, raw, code=200, **extra):
    response = c.post(URL, headers={**HEADERS, **extra}, content=raw)
    assert response.status_code == code, response.text[:200]
    assert response.headers["cache-control"] == "no-store"
    result = response.json()
    if code != 200:
        assert set(result) == {"error"} and result["error"]
        assert "PrivateDemo" not in result["error"]
    return result


def original(c, base):
    return c.get(submit(c, base + "/export")["url"]).content


def unpack(data):
    with ZipFile(io.BytesIO(data)) as z:
        return {k: z.read(k) for k in z.namelist()}


def pack(files, *, rehash=True, compression=ZIP_DEFLATED):
    out = io.BytesIO()
    with ZipFile(out, "w", compression) as z:
        for key, data in files.items():
            if key != SUMS or not rehash:
                z.writestr(key, data)
        if rehash:
            z.writestr(SUMS, "".join(f"{digest(files[k])}  {k}\n" for k in sorted(files) if k != SUMS))
    return out.getvalue()


@pytest.fixture
def report(service):
    c, base, _ = start(service, "description")
    return c, original(c, base)


def test_read_only_receipt_distinguishes_three_collections(service, tmp_path):
    desk = Books(service, "PrivateDemo-研究设计")
    (entry,) = desk.save(FORM)["curated"]
    desk.post("/bibliography", {"ids": [entry["id"]]})
    ref = next(r for r in desk.before["literature"] if r["eligible"]["cas"])
    desk.post("/references", {"ids": [ref["id"]], "scheme": "cas", "ranks": ["1", "2"]})
    raw = original(desk.client, desk.path)
    files = unpack(raw)

    def snapshot():
        return {
            p: (digest(p.read_bytes()), p.stat().st_mtime_ns)
            for p in tmp_path.rglob("*")
            if p.is_file()
        }

    before = snapshot()
    v = inspect(desk.client, raw, **{SHA: digest(raw).upper()})
    assert v["compared"] and v["sha256"] == digest(raw)
    assert v["version"] == v["report_version"] == __version__
    assert v["plan"]["id"] == "binding-wb97xd"
    assert v["ranking"] == {"scheme": "cas", "ranks": ["1", "2"]}
    assert v["counts"]["references"] == v["counts"]["bibliography"] == 1
    assert v["counts"]["candidates"] == len(json.loads(files["candidates/candidates.json"])) > 0
    assert v["csl_counts"]["references"] == 1
    assert v["systems"][0]["atoms"] == 6
    assert v["bytes"] == len(raw) and v["expanded_bytes"] == sum(map(len, files.values()))
    assert v["checked_count"] + 1 == v["file_count"] == len(files)
    assert {f["path"]: f["sha256"] for f in v["files"]} == {k: digest(b) for k, b in files.items()}
    assert {f["path"] for f in v["suggestions"]} <= files.keys()
    assert all(
        t not in json.dumps(v, ensure_ascii=False)
        for t in (
            "PrivateDemo",
            desk.id,
            entry["title"],
            FORM["basis"],
            ref["doi"],
            service[1]["token"],
        )
    )
    assert v["sha256"] in v["receipt"]
    assert all(t not in v["receipt"] for t in ("metadata/", v["plan"]["id"], "source/s1"))
    assert snapshot() == before
    for name in (
        "bibliography/bibliography.enw",
        "references/references.ris",
        "candidates/candidates.csv",
        "references/references.csl.json",
        "metadata/evidence.json",
    ):
        inspect(desk.client, pack({**files, name: files[name] + b"PrivateDemo"}), 422)


@pytest.mark.parametrize(
    "version",
    (
        "0.76.0",
        "0.77.0",
        "0.78.0",
        "0.79.0",
        "0.80.0",
        "0.81.0",
        "0.82.0",
        "0.83.0",
        "0.84.0",
        "0.85.0",
        "0.86.0",
        "0.87.0",
        "0.88.0",
        "0.89.0",
        "0.90.0",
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
    ),
)
def test_report_checks_exact_library_tag_format_for_its_version(service, version):
    # Older imports copied list markers into keywords. The legacy exporter repeated
    # them verbatim. A current export of that same project must strip both markers.
    desk = Books(service)
    (entry,) = desk.save(FORM)["curated"]
    desk.post("/bibliography", {"ids": [entry["id"]]})
    files = {
        k: data.replace(__version__.encode(), version.encode()).replace(
            __version__.replace(".", "_").encode(), version.replace(".", "_").encode()
        )
        for k, data in desk.archive().items()
    }
    name = "bibliography/records.json"
    rows = json.loads(files[name])
    labels = ["MolWeave 普通书目", "MolWeave 待核实候选"]
    assert rows[0]["keywords"] == ["离子配位", "物理化学"]
    rows[0]["keywords"] = [labels[0], "离子配位", labels[1], "物理化学"]
    files[name] = encode(rows)
    files["bibliography/bibliography.csl.json"] = report_check.literature.export_csl(
        rows, kind="bibliography"
    )
    old = dict(files)
    for ext, prefix in (("ris", "KW  - "), ("enw", "%K ")):
        path = f"bibliography/bibliography.{ext}"
        terms = "".join(prefix + t + "\r\n" for t in ("离子配位", "物理化学")).encode()
        full = "".join(prefix + t + "\r\n" for t in rows[0]["keywords"]).encode()
        assert files[path].count(terms) == 1
        old[path] = files[path].replace(terms, full)
    correct, wrong = (old, files) if version in ("0.76.0", "0.77.0") else (files, old)
    value = inspect(desk.client, pack(correct))
    assert value["report_version"] == version
    assert value["counts"]["bibliography"] == 1 and value["counts"]["references"] == 0
    for ext in ("ris", "enw"):
        path = f"bibliography/bibliography.{ext}"
        # Even an internally rehashed archive cannot swap either representation.
        assert "普通书目" in inspect(desk.client, pack({**correct, path: wrong[path]}), 422)["error"]
        edited = correct[path].replace("离子配位".encode(), "虚构主题".encode())
        inspect(desk.client, pack({**correct, path: edited}), 422)


def test_planning_and_prior_export_version(report):
    c, raw = report
    v = inspect(c, raw)
    assert not v["compared"] and not v["plan"]["ready"] and not v["results"]
    assert v["systems"] == [{"id": "s1", "format": "description", "atoms": 0, "periodic": False}]
    assert v["counts"]["local_success"] == v["counts"]["bibliography"] == v["counts"]["references"] == 0
    assert not any(row["path"].endswith(".ris") for row in v["suggestions"])
    # Exercise the previous version branch with an explicitly simulated version stamp.
    prior = "0.76.0"
    files = {
        k: data.replace(__version__.encode(), prior.encode()).replace(
            __version__.replace(".", "_").encode(), prior.replace(".", "_").encode()
        )
        for k, data in unpack(raw).items()
    }
    assert inspect(c, pack(files))["report_version"] == prior
    m = json.loads(files[MANIFEST])
    for previous in (
        "0.77.0",
        "0.78.0",
        "0.79.0",
        "0.80.0",
        "0.81.0",
        "0.82.0",
        "0.83.0",
        "0.84.0",
        "0.85.0",
        "0.86.0",
        "0.87.0",
        "0.88.0",
        "0.89.0",
        "0.90.0",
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
    ):
        middle = {
            k: data.replace(b"0.76.0", previous.encode()).replace(
                b"0_76_0", previous.replace(".", "_").encode()
            )
            for k, data in files.items()
        }
        assert inspect(c, pack(middle))["report_version"] == previous
    m["version"] = "0.75.0"
    assert "0.76.0" in inspect(c, pack({**files, MANIFEST: encode(m)}), 422)["error"]


def test_import_and_trajectory_not_local_calculations(service):
    c, base, _ = start(service, "xyz", "binding-wb97xd")
    e = service[1]["trajectory_example"]
    submit(c, base + "/trajectory", system_id=e["system_id"], text=e["text"])
    v = inspect(c, original(c, base))
    assert v["results"][0]["kind"] == "trajectory" and v["counts"]["local_success"] == 0
    assert any("多帧统计" in s for s in v["highlights"])
    files = unpack(original(c, base))
    p = json.loads(files[SNAPSHOT])
    detached = json.loads(files[SNAPSHOT])
    detached["results"][0]["trajectory_sha256"] = "0" * 64
    inspect(c, pack({**files, SNAPSHOT: encode(detached)}), 422)
    p["results"][0]["source"] = "xtb"
    inspect(c, pack({**files, SNAPSHOT: encode(p)}), 422)
    c, base, _ = start(service, "poscar", "cp2k-pbe")

    text = (Path(__file__).parents[1] / "solid" / "crystal-b-pbe.txt").read_text(encoding="utf8")
    submit(c, base + "/import", system_id="s1", engine="cp2k", text=text)
    v = inspect(c, original(c, base))
    assert v["counts"]["imported"] == 1 and v["counts"]["local_success"] == 0
    assert v["results"][0]["kind"] == "imported" and v["systems"][0]["periodic"]


def test_explicit_upload_scope_and_independent_hash(report):
    c, raw = report
    for headers, expected in [
        ({"Content-Type": "application/zip"}, 422),
        ({**HEADERS, "X-MolWeave-Check": "yes"}, 422),
        ({**HEADERS, "Content-Type": "application/json"}, 415),
        ({**HEADERS, "Content-Encoding": "gzip"}, 400),
        ({**HEADERS, "X-MolWeave-Token": "PrivateDemo"}, 403),
        ({**HEADERS, "Authorization": "PrivateDemo"}, 422),
        ({**HEADERS, "Content-Disposition": "PrivateDemo"}, 422),
        ({**HEADERS, "Origin": "https://example.invalid"}, 403),
        ({**HEADERS, "Content-Length": str(256 * 1024**2 + 1)}, 413),
        ({**HEADERS, "Content-Length": "042"}, 400),
        ({**HEADERS, "Content-Length": str(len(raw) + 1)}, 400),
        ([*HEADERS.items(), (SHA, digest(raw)), (SHA, digest(raw))], 422),
    ]:
        assert c.post(URL, headers=headers, content=raw).status_code == expected
    assert c.post(URL + "?cmd=PrivateDemo", headers=HEADERS, content=raw).status_code == 422
    inspect(c, raw, 422, **{SHA: "x" * 64})
    inspect(c, raw, 409, **{SHA: "a" * 64})
    assert inspect(c, raw)["sha256"] == digest(raw)


def test_one_check_in_memory_no_global_lock_or_cached_result(report, monkeypatch):
    c, raw = report
    go, ready = threading.Event(), threading.Event()
    actual = report_check.check

    def delayed(*args):
        ready.set()
        assert go.wait(10)
        return actual(*args)

    monkeypatch.setattr(report_check, "check", delayed)
    with ThreadPoolExecutor(1) as pool:
        pending = pool.submit(inspect, c, raw)
        try:
            assert ready.wait(10)
            inspect(c, b"PrivateDemo", 409)
            assert c.get("/api/bootstrap").status_code == 200
        finally:
            go.set()
        assert pending.result(timeout=10)["sha256"] == digest(raw)
    inspect(c, b"PrivateDemo", 422)
    assert inspect(c, raw)["sha256"] == digest(raw)


def test_container_and_file_boundaries(report, monkeypatch):
    c, raw = report
    files = unpack(raw)
    damaged = bytearray(raw)
    damaged[raw.index(b"PK\x03\x04") + 30] ^= 1
    flipped = bytearray(raw)
    with ZipFile(io.BytesIO(raw)) as z:
        info = z.getinfo("report.md")
        flipped[info.header_offset + len(info.FileHeader()) + info.compress_size // 2] ^= 2
    for invalid in (
        b"",
        raw[:-1],
        raw + b"\0",
        b"PrivateDemo" + raw,
        raw + raw,
        damaged,
        flipped,
        pack({"README.txt": b"PrivateDemo"}),
        pack(files, compression=ZIP_STORED),
        pack({**files, SUMS: files[SUMS] + files[SUMS][:73]}, rehash=False),
    ):
        inspect(c, bytes(invalid), 422)
    for name in (
        "../PrivateDemo",
        "bad\\path",
        "CON.txt",
        "REPORT.md",
        "report.md/child",
        "Metadata/file",
        "new/",
        "dupe.",
        "bad\nline",
        "/etc/PrivateDemo",
        "new/PrivateDemo.exe",
    ):
        inspect(c, pack({**files, name: b"x"}), 422)
    link = ZipInfo("PrivateDemo")
    link.external_attr = (stat.S_IFLNK | 0o777) << 16
    link.compress_type = ZIP_DEFLATED
    inspect(c, pack({**files, link: b"other"}, rehash=False), 422)
    duplicate = io.BytesIO(raw)
    with ZipFile(duplicate, "a", ZIP_DEFLATED) as z, pytest.warns(UserWarning, match="Duplicate name"):
        z.writestr("report.md", b"other")
    inspect(c, duplicate.getvalue(), 422)
    # Underdeclared length in *both* headers must not turn decompression into a prefix read.
    truncated = bytearray(raw)
    struct.pack_into("<I", truncated, 22, 1)
    struct.pack_into("<I", truncated, raw.index(b"PK\x01\x02") + 24, 1)
    inspect(c, bytes(truncated), 422)
    with monkeypatch.context() as m:
        m.setattr(_report_zip, "MAX_FILES", len(files) - 1)
        inspect(c, raw, 413)
    with monkeypatch.context() as m:
        m.setattr(_report_zip, "MAX_TOTAL", sum(map(len, files.values())) - 1)
        inspect(c, raw, 413)
    assert inspect(c, raw)["file_count"] == len(files)


def test_report_json_depth_has_stable_limit_across_decoders(service):
    c, base, _ = start(service, "xyz", "binding-wb97xd")
    files = unpack(original(c, base))
    for depth in (64, 65, 1200, 3000):
        data = b"[" * depth + b"0" + b"]" * depth
        # At the exact boundary this is a parseable array but an invalid manifest.
        raw = pack({**files, MANIFEST: data})
        error = inspect(c, raw, 422 if depth == 64 else 413)["error"]
        assert ("JSON 层级过深" in error) == (depth > 64)


def test_rehash_not_enough_to_pass_metadata_checks(service):
    c, base, _ = start(service, "xyz", "binding-wb97xd")
    files = unpack(original(c, base))
    manifest = json.loads(files[MANIFEST])
    project = json.loads(files[SNAPSHOT])

    def changed(name, value):
        inspect(c, pack({**files, name: value}), 422)

    changed(MANIFEST, b'{"version":"0.77.0",' + files[MANIFEST][1:])
    changed(MANIFEST, b'{"version":NaN}')
    changed(MANIFEST, b'{"version":1e999}')
    changed(MANIFEST, b'{"version":')
    for key, value in (
        ("result_count", False),
        ("search_count", 1),
        ("candidate_count", 0),
        ("ranking_filter", {}),
        ("plan_id", "pbe0-svp"),
        ("files", list(reversed(manifest["files"]))),
        ("csl_counts", {}),
        ("project_id", "4" * 32),
        ("xtb_frame_count", 999),
    ):
        changed(MANIFEST, encode({**manifest, key: value}))
    for key, value in (
        ("selected_plan_id", "hf-sto3g"),
        ("selected_literature_ids", ["x"]),
        ("selected_bibliography_ids", ["x"]),
        ("candidate_count", 1),
        ("search_history", [{}]),
        ("exported_by_version", "0.76.0"),
        ("id", "4" * 32),
        ("figures", project["figures"] * 2),
    ):
        changed(SNAPSHOT, encode({**project, key: value}))
    for k in (
        "source/s1.xyz",
        project["files"][0]["path"],
        "software/CITATION.cff",
        "report.html",
        "report.md",
    ):
        changed(k, b"PrivateDemo")
    for field, value in (
        ("basis", "another basis"),
        ("method", "PrivateDemo"),
        ("ready", True),
        ("title", "<script>PrivateDemo</script>"),
    ):
        p = json.loads(files[SNAPSHOT])
        plan = next(row for row in p["plans"] if row["id"] == p["selected_plan_id"])
        plan[field] = not plan[field] if field == "ready" else value
        changed(SNAPSHOT, encode(p))
    records = json.loads(files["candidates/candidates.json"])
    records[0]["authors"] = "PrivateDemo"
    changed("candidates/candidates.json", encode(records))
    extra = {**files, "arbitrary.sh": b"PrivateDemo"}
    extra[MANIFEST] = encode({**manifest, "files": sorted(extra)})
    inspect(c, pack(extra), 422)
    bad = pack({**files, "report.md": b"PrivateDemo"}, rehash=False)
    assert "SHA256SUMS" in inspect(c, bad, 422)["error"]
    assert inspect(c, pack(files))["plan"]["id"] == "binding-wb97xd"


def test_rehashed_search_ledger_still_has_to_match_provider_counts_and_positions(service, monkeypatch):
    monkeypatch.setattr(online, "_wait_until", lambda *_: None)
    monkeypatch.setattr(online, "HTTPSConnection", lambda *_a, **_k: pytest.fail("No network"))
    monkeypatch.setattr(online, "_request", lambda _: [article(), article()])
    d = Desk(service)
    search(d)
    data = original(d.client, d.base)
    assert inspect(d.client, data)["counts"]["searches"] == 1
    files = unpack(data)
    name = "literature/search-returns.json"
    for field, key, value in (
        ("providers", "count", 0),
        ("providers", "status", "error"),
        ("occurrences", "position", 0),
        ("occurrences", "identity", "uncertain"),
        ("occurrences", "doi", "10.0000/other"),
    ):
        ledger = json.loads(files[name])
        ledger["searches"][0][field][0][key] = value
        inspect(d.client, pack({**files, name: encode(ledger)}), 422)
