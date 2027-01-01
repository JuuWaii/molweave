"""Receive actual application ZIPs made from synthetic searches without contacting a provider."""

from __future__ import annotations

import io
import json
from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest
from fastapi.testclient import TestClient

from molweave import __version__, _report_zip, cnjournals
from molweave import screening_receive as reader
from molweave.server import create_app
from molweave.storage import encode
from tests.core import test_screening as screening
from tests.core import test_search_summary as summary
from tests.core.test_discovery import Desk
from tests.core.test_report_check import HEADERS, SHA, digest, pack, unpack
from tests.core.test_search_returns import (
    DOI,
    SECRET,
    article,
    domestic,
    europe,
    online,
    request,
    search,
)

desk = summary.desk
wire = summary.wire
PRIVATE = {"X-MolWeave-Private": "confirm"}
COMPARE = "X-MolWeave-Summary"


def receive(client, data, code=200, **headers):
    res = client.post(reader.ROUTE, headers={**HEADERS, **headers}, content=data)
    assert res.status_code == code, res.text[:230]
    assert res.headers["cache-control"] == "no-store"
    assert "content-disposition" not in res.headers
    assert SECRET not in res.text
    value = res.json()
    if code != 200:
        assert set(value) == {"error"} and value["error"]
    return value


def export(d, path, form):
    res = d.client.post(d.base + path, json=form)
    assert res.status_code == 200, res.content[:200]
    return res.content


def private(d, view):
    return export(d, screening.DOWNLOAD, dict(screening.action(view), confirm_private=True))


def public(d, q):
    return export(d, summary.DOWNLOAD, summary.confirm(d.send(summary.PREVIEW, q)))


@pytest.fixture
def packages(desk, monkeypatch):
    d = desk
    monkeypatch.setattr(online, "_request", lambda _: [article(title="=1+1"), article(DOI + "-a")])
    monkeypatch.setattr(
        online,
        "_request_europe_pmc",
        lambda _: [europe(DOI.upper(), "水二聚体"), europe(""), europe("")],
    )
    search(d, sources=["crossref", "europe_pmc"])
    search(d, terms=["not in selection"])
    p = search(d, sources=["europe_pmc"], terms=["water dimer"])
    q = request(p, 2, 0)
    original = public(d, q)
    left = d.send(screening.SAVE, screening.mark(screening.review(d, q), 3, "exclude", "system"))
    a = private(d, left)
    right = d.send(screening.SAVE, screening.mark(screening.review(d, q), 3, "exclude", "goal"))
    right = d.send(screening.SAVE, screening.mark(right, 4, "keep", ""))
    b = private(d, right)
    return original, a, b


def test_open_public_and_compare_private_on_empty_machine(packages, tmp_path, caplog, monkeypatch):
    original, a, b = packages
    root = tmp_path / "receiver"
    with TestClient(
        create_app(root), base_url="http://127.0.0.1:8765", client=("127.0.0.1", 4100)
    ) as client:
        boot = client.get("/api/bootstrap").json()
        assert boot["projects"] == []
        client.headers["X-MolWeave-Token"] = boot["token"]
        before = list(root.rglob("*"))
        with monkeypatch.context() as isolated:
            isolated.setattr(
                _report_zip, "_block", lambda *a: pytest.fail("no decompression without permission")
            )
            assert "许可" in receive(client, a, 422)["error"]
            receive(client, b, 409, **PRIVATE, **{SHA: "0" * 64})
        first = receive(client, original)
        assert first["kind"] == "summary" and first["screening"] is None and not first["compared"]
        assert first["package_version"] == first["version"] == __version__
        assert first["file_count"] == 14 and first["bytes"] == len(original)
        data = first["summary"]
        assert [r["history_number"] for r in data["rounds"]] == [1, 3]
        assert [r["new_dois"] for r in data["rounds"]] == [2, 0]
        assert data["counts"]["uncertain"] == 4 and data["counts"]["title_conflicts"] == 1
        assert [o["title"] for o in data["rows"][0]["occurrences"]] == ["=1+1", "水二聚体", "水二聚体"]
        assert "status_labels" in data and "screening.json" not in str(data)
        left = receive(client, a, **PRIVATE, **{SHA: digest(a).upper()})
        assert left["file_count"] == 16 and left["compared"] and left["sha256"] == digest(a)
        assert left["summary"] == first["summary"] and left["summary_sha256"] == first["summary_sha256"]
        assert left["kind"] == "screening" and left["screening"]["counts"] == {
            "unread": 5,
            "exclude": 1,
            "keep": 0,
            "review": 0,
        }
        right = receive(client, b, **PRIVATE, **{COMPARE: left["summary_sha256"]})
        assert right["summary"] == data and not right["compared"]
        assert [r["doi"] for r in data["rows"][2:]] == [""] * 4
        assert left["screening"]["entries"][2:4] == [
            {"row_number": 3, "status": "exclude", "reason": "system"},
            {"row_number": 4, "status": "unread", "reason": ""},
        ]
        assert right["screening"]["entries"][2:4] == [
            {"row_number": 3, "status": "exclude", "reason": "goal"},
            {"row_number": 4, "status": "keep", "reason": ""},
        ]
        for key in (
            "project_id",
            "reference_id",
            "row_key",
            "source_sha256",
            "revision",
            "return_id",
            "preview_id",
            boot["token"],
        ):
            assert key not in str(right)
        assert list(root.rglob("*")) == before
        assert client.get("/api/bootstrap").json()["projects"] == []
    assert "水二聚体" not in caplog.text and "system" not in caplog.text


def test_partial_same_upstream_distinct_routes_and_nonmonotone_positions(desk, monkeypatch):
    monkeypatch.setattr(online, "_request", lambda _: [article(), article(DOI + "-b"), article()])
    monkeypatch.setattr(
        cnjournals,
        "search_crossref",
        lambda *a, **kw: [
            dict(domestic(DOI, "水二聚体", 2026), position=6),
            dict(domestic(DOI + "-b", "相同入口不同篇"), position=2),
        ],
    )
    search(
        desk,
        terms=["物理学报", "水模型"],
        sources=["crossref", "cn_crossref"],
        page=2,
        include_partial_dates=True,
    )
    p = search(desk)
    doc = receive(desk.client, public(desk, request(p, 0, 1)))["summary"]
    page = doc["rounds"][0]
    assert page["page"] == 2 and page["providers"][1]["topics"] == ["水模型"]
    assert page["providers"][1]["status"] == "partial"
    assert len(doc["sources"]) == 2 and len(doc["upstreams"]) == 1
    assert [o["position"] for o in doc["rows"][0]["occurrences"]] == [1, 3, 6, 1, 3]
    assert doc["rows"][0]["occurrences"][2]["partial_date"]


def test_all_sources_empty_or_not_sent_are_not_absences(service, wire):
    d = Desk(service)
    search(d, sources=list(online.UPSTREAMS), terms=["water dimer"])
    wire.code = 429
    search(d, sources=["crossref", "cn_crossref"], terms=["water dimer"])
    wire.code = 401
    p = search(
        d, sources=["openalex"], openalex_journals_only=True, journal_issn="0253-2786", wait_seconds=30
    )
    calls = len(wire.calls)
    data = receive(d.client, public(d, request(p, 0, 1, 2)))["summary"]
    assert len(data["sources"]) == 7 and len(data["upstreams"]) == 4
    assert [r["status"] for r in data["rounds"][1]["providers"]] == ["rate_limited", "skipped"]
    assert data["rounds"][2]["providers"][0]["status"] == "auth_error"
    assert data["rounds"][2]["journal_issn"] == "0253-2786"
    assert len(wire.calls) == calls


def test_zero_rows_and_failed_routes(desk, monkeypatch):
    def timeout(_):
        raise TimeoutError(SECRET)

    monkeypatch.setattr(online, "_request", timeout)
    monkeypatch.setattr(online, "_request_europe_pmc", lambda _: [])
    search(desk, sources=["crossref", "europe_pmc"])
    p = search(desk, sources=["europe_pmc"])
    answer = receive(desk.client, public(desk, request(p, 0, 1)))
    assert answer["screening"] is None
    assert answer["summary"]["rows"] == []
    assert [p["statuses"] for p in answer["summary"]["sources"]] == [{"timeout": 1}, {"empty": 2}]


def test_request_permissions_and_second_copy_binding(packages, desk):
    original, a, b = packages
    c = desk.client
    for headers, expected in [
        ({"Content-Type": "application/zip", **PRIVATE}, 422),
        ({**HEADERS, "X-MolWeave-Check": "yes"}, 422),
        ({**HEADERS, "X-MolWeave-Private": "true"}, 422),
        ({**HEADERS, "Content-Type": "application/json"}, 415),
        ({**HEADERS, "Authorization": SECRET}, 422),
        ({**HEADERS, "X-API-Key": SECRET}, 422),
        ({**HEADERS, "Content-Disposition": SECRET}, 422),
        ({**HEADERS, "Content-Encoding": "gzip"}, 400),
        ({**HEADERS, "X-MolWeave-Token": SECRET}, 403),
        ({**HEADERS, "Origin": "https://example.invalid"}, 403),
        ({**HEADERS, "Content-Length": str(reader.MAX_UPLOAD + 1)}, 413),
        ({**HEADERS, "Content-Length": str(len(a) + 1)}, 400),
        ({**HEADERS, "Content-Length": "42"}, 400),
        ({**HEADERS, SHA: "z" * 64}, 422),
        ({**HEADERS, **PRIVATE, COMPARE: "x" * 64}, 422),
        ([*HEADERS.items(), (SHA, digest(a)), (SHA, digest(a))], 422),
        ([*HEADERS.items(), *PRIVATE.items(), *PRIVATE.items()], 422),
        ([*HEADERS.items(), *PRIVATE.items(), (COMPARE, digest(a)), (COMPARE, digest(a))], 422),
    ]:
        res = c.post(reader.ROUTE, headers=headers, content=a)
        assert res.status_code == expected and SECRET not in res.text
    assert c.post(reader.ROUTE + "?x=1", headers=HEADERS, content=a).status_code == 422
    sha = receive(c, a, **PRIVATE)["summary_sha256"]
    receive(c, b, 422, **{COMPARE: sha})
    receive(c, original, 409, **PRIVATE, **{COMPARE: sha})
    receive(c, a, 409, **PRIVATE, **{COMPARE: digest(a)})
    assert receive(c, b, **PRIVATE, **{COMPARE: sha.upper()})["summary_sha256"] == sha
    # Neither a previous decision nor a previous independent checksum authorizes reuse.
    receive(c, b, 422)
    assert not receive(c, original, **PRIVATE)["compared"]


def test_same_terms_and_doi_but_different_history_are_not_comparable(desk, monkeypatch):
    monkeypatch.setattr("molweave.records.timestamp", lambda: "2026-12-21T00:00:00.000+00:00")
    monkeypatch.setattr(online, "_request", lambda _: [article()])
    search(desk)
    search(desk)
    p = search(desk)

    def package(i):
        v = screening.review(desk, request(p, 0, i))
        return private(desk, desk.send(screening.SAVE, screening.mark(v)))

    a, b = package(1), package(2)
    left = receive(desk.client, a, **PRIVATE)
    right = receive(desk.client, b, **PRIVATE)
    assert left["summary"]["rows"][0]["doi"] == right["summary"]["rows"][0]["doi"]
    assert left["summary_sha256"] != right["summary_sha256"]
    receive(desk.client, b, 409, **PRIVATE, **{COMPARE: left["summary_sha256"]})


def change_version(data, version):
    # Replay the native v1 layout. The only version-bearing entries are
    # the manifest, software notices and documents (including their cross-link).
    files = unpack(data)
    old = digest(files["summary.json"])
    for name, payload in files.items():
        files[name] = payload.replace(__version__.encode(), version.encode()).replace(
            __version__.replace(".", "_").encode(), version.replace(".", "_").encode()
        )
    new = digest(files["summary.json"])
    return pack({k: v.replace(old.encode(), new.encode()) for k, v in files.items()})


def test_exact_version_ranges_and_cross_version_comparison(desk, packages):
    public_zip, private_zip, _ = packages
    assert reader.PUBLIC == (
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
    )
    assert reader.PRIVATE == reader.PUBLIC[1:]
    for version in (
        "0.79.0",
        *reader.PUBLIC,
        "0.83.1",
        "0.84.1",
        "0.85.1",
        "0.86.1",
        "0.87.1",
        "0.88.1",
        "0.89.1",
        "0.90.1",
        "0.91.1",
        "0.92.1",
        "0.93.1",
        "0.94.1",
        "0.95.1",
        "0.96.1",
        "0.97.1",
        "0.98.1",
        "0.99.1",
        "0.100.1",
        "0.101.1",
        "0.102.1",
        "0.103.1",
        "0.104.1",
        "0.105.1",
        "0.106.1",
        "0.107.1",
        "0.108.1",
        "0.109.1",
        "0.110.1",
        "0.111.1",
        "0.112.1",
        "0.113.1",
        "0.114.1",
        "0.115.1",
        "0.116.1",
        "0.117.1",
        "0.118.1",
        "0.119.1",
        "0.120.1",
        "0.121.1",
        "0.122.1",
        "0.123.1",
        "0.124.1",
        "0.125.1",
        "0.126.1",
        "0.127.1",
        "0.128.1",
        "0.129.1",
        "0.130.1",
        "0.131.0",
        "1.0.0",
    ):
        for package, supported in ((public_zip, reader.PUBLIC), (private_zip, reader.PRIVATE)):
            raw = change_version(package, version)
            if version not in supported:
                receive(desk.client, raw, 422, **PRIVATE)
                continue
            value = receive(desk.client, raw, **PRIVATE)
            assert value["package_version"] == version and value["version"] == __version__
    first = receive(desk.client, private_zip, **PRIVATE)
    receive(
        desk.client,
        change_version(private_zip, "0.81.0"),
        409,
        **PRIVATE,
        **{COMPARE: first["summary_sha256"]},
    )


def mutate(data, path, value):
    *keys, last = path
    for k in keys:
        data = data[k]
    data[last] = value


def test_forged_counts_labels_and_public_rows_even_with_updated_index_and_csv(packages, desk):
    from molweave import search_summary_export

    files = unpack(packages[0])
    m = json.loads(files["manifest.json"])
    for path, value in [
        (("software", "name"), SECRET),
        (("source_labels", "crossref"), "DOAJ"),
        (("status_labels", "partial"), "已核"),
        (("warnings", 0), SECRET),
        (("counts", "unique_dois"), 3),
        (("counts", "shared_dois"), True),
        (("sources", 0, "statuses", "ok"), 2),
        (("upstreams", 0, "doi_count"), 42),
        (("rounds", 0, "cumulative_dois"), 99),
        (("rounds", 0, "new_dois"), 0),
        (("rounds", 1, "history_number"), 1),
        (("rounds", 0, "occurrences"), 4),
        (("rounds", 0, "terms"), ["PBE0"]),
        (("rounds", 0, "time"), "2025-05-12"),
        (("rounds", 0, "page"), 2),
        (("rounds", 0, "limit"), 1),
        (("rounds", 0, "include_partial_dates"), True),
        (("rounds", 0, "wait_seconds"), 30),
        (("rounds", 0, "providers", 0, "count"), 1),
        (("rounds", 0, "providers", 0, "topics"), ["水二聚体"]),
        (("rounds", 0, "providers", 0, "status"), "empty"),
        (("rounds", 0, "providers", 0, "upstream"), "openalex"),
        (("rows", 0, "title_conflict"), False),
        (("rows", 0, "doi"), DOI.upper()),
        (("rows", 1, "doi"), DOI),
        (("rows", 0, "history_numbers"), [1]),
        (("rows", 0, "occurrences", 0, "year"), 2023),
        (("rows", 0, "occurrences", 0, "position"), False),
        (("rows", 0, "occurrences", 0, "position"), 2),
        (("rows", 0, "occurrences", 0, "date"), "2025-02-31"),
        (("rows", 0, "occurrences", 0, "partial_date"), True),
        (("rows", 0, "occurrences", 0, "history_number"), 2),
        (("rows", 0, "occurrences", 0, "title"), "<script>" + SECRET + "</script>"),
        (("rows", 0, "occurrences", 0, "journal"), "https://example.invalid/" + SECRET),
        (("rows", 0, "occurrences", 0, "metadata_conflict"), 0),
        (
            ("rows", 0, "occurrences", 0, "metadata_conflict"),
            not json.loads(files["summary.json"])["rows"][0]["occurrences"][1]["metadata_conflict"],
        ),
        (("rows", 2, "occurrences", 0, "metadata_conflict"), True),
        (("rows", 0, "source_sha256"), SECRET),
        (("rows", 2, "identity"), "doi"),
        (("rows", 2, "occurrences"), []),
    ]:
        body = json.loads(files["summary.json"])
        mutate(body, path, value)
        raw = encode(body)
        tampered = search_summary_export.files_for_review(body, raw)
        manifest = encode({**m, "counts": body["counts"], "summary_sha256": digest(raw)})
        receive(desk.client, pack({**files, **tampered, "manifest.json": manifest}), 422)
    for name in (
        "rounds.csv",
        "sources.csv",
        "occurrences.csv",
        "README.txt",
        "LICENSE",
        "NOTICE",
        "software/MolWeave.enw",
    ):
        receive(desk.client, pack({**files, name: files[name] + SECRET.encode()}), 422)
    header = files["summary.json"].replace(b"{", b'{"version":"0.82.0",', 1)
    receive(
        desk.client,
        pack(
            {
                **files,
                "summary.json": header,
                "manifest.json": encode({**m, "summary_sha256": digest(header)}),
            }
        ),
        422,
    )


def test_private_requires_matching_public_content_every_row_and_every_format(packages, desk):
    raw = packages[1]
    files = unpack(raw)
    for path, value in [
        (("format",), "molweave.search-summary.v1"),
        (("search_counts", "occurrences"), 0),
        (("summary_sha256",), "0" * 64),
        (("rounds", 0, "page"), 2),
        (("counts", "unread"), 7),
        (("reason_labels", "system"), SECRET),
        (("rows", 1, "row_number"), 1),
        (("rows", 2, "reason"), ""),
        (("rows", 2, "status"), SECRET),
        (("rows", 0, "reason"), "goal"),
        (("rows", 0, "occurrences", 0, "position"), None),
        (("rows", 0, "occurrences", 0, "title"), SECRET),
        (("rows", 0, "private_note"), SECRET),
    ]:
        obj = json.loads(files["screening.json"])
        mutate(obj, path, value)
        receive(desk.client, pack({**files, "screening.json": encode(obj)}), 422, **PRIVATE)
    for key in ("screening.csv", "README.txt", "screening.json"):
        other = unpack(packages[2])
        receive(desk.client, pack({**files, key: other[key]}), 422, **PRIVATE)
    m = json.loads(files["manifest.json"])
    for k, v in (
        ("kind", "molweave.search-summary.v1"),
        ("counts", {}),
        ("files", []),
        ("version", "0.81.0"),
        ("summary_sha256", "4" * 64),
        ("extra", SECRET),
    ):
        receive(desk.client, pack({**files, "manifest.json": encode({**m, k: v})}), 422, **PRIVATE)
    # The original exporter never offers a private ZIP without at least one saved decision.
    from molweave import screening_export

    public_data = json.loads(files["summary.json"])
    entries = [{"status": "unread", "reason": ""}] * len(public_data["rows"])
    counts = dict.fromkeys(screening_export.STATES, 0)
    counts["unread"] = len(entries)
    receive(
        desk.client,
        screening_export.download(public_data, files["summary.json"], entries, counts),
        422,
        **PRIVATE,
    )

    # Regenerating every table and the manifest cannot legitimize a missing reason.
    entries[0] = {"status": "exclude", "reason": ""}
    counts.update(unread=len(entries) - 1, exclude=1)
    receive(
        desk.client,
        screening_export.download(public_data, files["summary.json"], entries, counts),
        422,
        **PRIVATE,
    )


def test_zip_layout_integrity_limits_and_early_filter(packages, desk, monkeypatch):
    from zipfile import ZIP_STORED, ZipFile

    raw = packages[1]
    f = unpack(raw)
    bad = io.BytesIO(raw)
    with pytest.warns(UserWarning, match="Duplicate"), ZipFile(bad, "a") as z:
        z.writestr("screening.json", b"{}")
    with monkeypatch.context() as blocked:
        blocked.setattr(_report_zip, "_block", lambda *a: pytest.fail("invalid directory inflated"))
        for data in [
            raw[:-5],
            b"not a zip",
            raw + b"extra",
            bad.getvalue(),
            pack(f, compression=ZIP_STORED),
            pack({k: v for k, v in f.items() if k != "screening.csv"}),
            pack({**f, "../demo.txt": b""}),
            pack({**f, "script.html": SECRET.encode()}),
            pack({**f, "SuMmary.json": b""}),
        ]:
            receive(desk.client, data, 422, **PRIVATE)
        receive(desk.client, pack({**f, "README.txt": b"." * 65537}), 413, **PRIVATE)
        # A mix of report headers and private members may not bypass the
        # directory gate via the older complete-report endpoint either.
        extra = dict.fromkeys(
            ["report.md", "report.html", "metadata/project.json", "metadata/evidence.json"], b"{}"
        )
        mixed = pack({**f, **extra})
        receive(desk.client, mixed, 422)
        for data in (mixed, raw):
            res = desk.client.post("/api/report/check", content=data, headers=HEADERS)
            assert res.status_code == 422
        blocked.setattr(reader, "MAX_TOTAL", sum(map(len, f.values())) - 1)
        receive(desk.client, raw, 413, **PRIVATE)
    receive(desk.client, pack({**f, "README.txt": b"tamper"}, rehash=False), 422, **PRIVATE)
    receive(desk.client, pack({**f, "SHA256SUMS": b""}, rehash=False), 422, **PRIVATE)
    flipped = bytearray(raw)
    with ZipFile(io.BytesIO(raw)) as z:
        info = z.getinfo("occurrences.csv")
        flipped[info.header_offset + len(info.FileHeader()) + info.compress_size // 2] ^= 2
    receive(desk.client, bytes(flipped), 422, **PRIVATE)
    assert receive(desk.client, raw, **PRIVATE)["file_count"] == 16


def test_receive_exclusive_but_no_application_or_project_lock(packages, desk, monkeypatch):
    c = desk.client
    entered, go = Event(), Event()
    original = reader.check

    def wait(*args, **kw):
        entered.set()
        assert go.wait(10)
        return original(*args, **kw)

    monkeypatch.setattr(reader, "check", wait)
    with ThreadPoolExecutor(1) as pool:
        pending = pool.submit(receive, c, packages[1], **PRIVATE)
        try:
            assert entered.wait(10)
            receive(c, packages[0], 409)
            assert c.get("/api/bootstrap").status_code == 200
            assert c.get(desk.base).status_code == 200
        finally:
            go.set()
        assert pending.result(timeout=10)["kind"] == "screening"
    assert receive(c, packages[0])["kind"] == "summary"
