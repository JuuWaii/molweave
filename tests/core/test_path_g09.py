"""Actual local ZIP replay with synthetic gradient and G09-format fixtures only."""

import csv
import io
import json
import threading
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from itertools import permutations
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient

from molweave import __version__, end_replay, path_g09_report, path_pbe0, path_seed
from molweave import path_g09 as api
from molweave._report_zip import digest
from molweave.compute import _process
from molweave.compute._common import EH_KJ
from molweave.consent import Previews
from molweave.server import create_app
from tests.compute.g09_synthetic import synthetic_log
from tests.core import test_end_replay as replay
from tests.core.test_path_exchange import exchange, fixed_envelope, sample
from tests.core.test_path_replay import SHA, pack, unpack

ROLES = ("A", "peak", "B")
SIZES = "X-MolWeave-Sizes"
KEY = "X-MolWeave-Preview"
PRIVATE = "private-file-marker"
HANDOFF = "X-MolWeave-Export"
REVOKE = api.ACTIONS[0]


@pytest.fixture(scope="module")
def original():
    return sample()


def parts(c, original):
    inputs = unpack(exchange(c, original))
    logs = []
    for role, e in zip(ROLES, (-200.004, -200.015, -200.01501), strict=True):
        raw = synthetic_log(inputs[role + ".gjf"], energy=e)
        logs.append(
            raw.replace(b"Link 0=TEST", f"Link 0=/temp/{PRIVATE}/a <script>未传送</script>".encode())
        )
    logs[1] = b"\xef\xbb\xbf" + logs[1].replace(b"\n", b"\r\n")
    return [original, *logs]


def headers(files, key=None):
    auth = {
        "Content-Type": "application/octet-stream",
        SHA: digest(files[0]),
        SIZES: ",".join(str(len(f)) for f in files),
        "X-MolWeave-Check": "confirm",
    }
    if key:
        auth.update({KEY: key, HANDOFF: "confirm"})
    return auth


def request(c, files, status=200, key=None, **custom):
    h = headers(files, key) | custom
    r = c.post(api.DOWNLOAD if key else api.PREVIEW, headers=h, content=b"".join(files))
    assert r.status_code == status, r.content[:250]
    assert r.headers["cache-control"] == "no-store" and PRIVATE.encode() not in r.content
    if status != 200:
        assert set(r.json()) == {"error"}
        return r.json()["error"]
    if key:
        assert r.headers["Content-Disposition"] == 'attachment; filename="MW-path-G09.zip"'
        assert r.headers["Content-Type"] == "application/zip"
        assert r.headers["X-MolWeave-Source-SHA256"] == digest(files[0])
        assert r.headers["X-MolWeave-Zip-SHA256"] == digest(r.content)
        assert len(r.content) == int(r.headers["Content-Length"]) <= 2 * 1024**2
        return r.content
    issued = r.json()
    assert set(issued) == {"preview_id", "result", "expires_in"} and len(issued["preview_id"]) == 32
    return issued


def assert_package(saved, original, files, view, boot):
    fixed_envelope(saved)
    data = unpack(saved)
    assert len(data) == 22
    combined = b"\n".join(data.values())
    for banned in (
        PRIVATE.encode(),
        boot["token"].encode(),
        view["preview_id"].encode(),
        b"log_index",
        b"Link 0=",
        b"<script",
        b"Entering Gaussian",
        b"task_id",
        b"SYNTHETIC TEST ONLY",
    ):
        assert banned not in combined
    expected = {k: digest(v) for k, v in data.items() if k != "SHA256SUMS"}
    assert {row[66:]: row[:64] for row in data["SHA256SUMS"].decode().splitlines()} == expected
    manifest = json.loads(data["manifest.json"])
    assert manifest["kind"] == "path-g09" and sorted(data) == manifest["files"]
    assert manifest["minima_zip_sha256"] == digest(files[0]) and manifest["synthetic"]
    record = json.loads(data["frames.json"])
    assert record["schema"] == "molweave.path-g09/1" and record["version"] == __version__
    assert record["source"] == json.loads(original["frames.json"])["source"]
    assert record["sha256"] == digest(files[0]) and record["relative_to"] == "A"
    html = data["report.html"].decode()
    assert "合成格式测试" in html and "无法认证" in html and "kJ/mol" in html
    assert "default-src 'none'" in html and "http" not in html.replace("http-equiv", "")
    csv_rows = list(csv.DictReader(io.StringIO(data["frames.csv"].decode("utf-8-sig"))))
    differences = list(csv.DictReader(io.StringIO(data["differences.csv"].decode("utf-8-sig"))))
    assert len(csv_rows) == len(differences) == 3
    for role, row, frame, shown in zip(
        ROLES, csv_rows, record["frames"], view["result"]["frames"], strict=True
    ):
        assert row["role"] == role and frame == {k: v for k, v in shown.items() if k != "log_index"}
        assert row["energy_printed_eh"] == frame["energy_printed_eh"]
        assert float(row["g09_eh"]) == frame["g09_eh"]
        assert frame["log_sha256"] == digest(files[shown["log_index"]])
        assert frame["title"] == original[role + ".gjf"].splitlines()[2].decode()
        assert data[role + "/geometry.xyz"] == original[role + ".xyz"]
        assert data[role + "/single.gjf"] == original[role + ".gjf"]
        proof = json.loads(data[role + "/evidence.json"])
        assert proof["synthetic"] and proof["role"] == role
        assert proof["source_sha256"] == record["sha256"]
        assert proof["gjf_sha256"] == digest(original[role + ".gjf"])
        assert proof["orientation"] == "Input" and proof["method"] == "RPBE1PBE"
        assert proof["iterations"] == frame["iterations"] and len(proof["iterations"]) == int(
            row["cycles"]
        )
        assert proof["energy_eh"] == frame["g09_eh"] and proof["max_error_angstrom"] <= 5.00001e-7
    by = {f["role"]: f for f in record["frames"]}
    for row in differences:
        a, b = by[row["left"]], by[row["right"]]
        for key, out in (("energy_eh", "xtb_kj_mol"), ("energy_printed_eh", "g09_kj_mol")):
            expected = (Decimal(str(a[key])) - Decimal(str(b[key]))) * Decimal(str(EH_KJ))
            assert float(expected) == float(row[out])
        assert float(row["shift_kj_mol"]) == pytest.approx(
            float(row["g09_kj_mol"]) - float(row["xtb_kj_mol"])
        )


@pytest.mark.parametrize("order", ["AB", "BA"])
def test_real_receivers_synthetic_return_reordered(
    service, original, order, tmp_path, monkeypatch, caplog
):
    c, boot = service
    blob = original if order == "BA" else sample(order)

    def never(*args, **kwargs):
        pytest.fail("no extraction or solver in this workflow")

    for obj, name in (
        (ZipFile, "extractall"),
        (ZipFile, "extract"),
        (_process, "execute"),
        (_process, "executable"),
    ):
        monkeypatch.setattr(obj, name, never)
    before = sorted(tmp_path.rglob("*"))
    files = parts(c, blob)
    old = unpack(exchange(c, blob))
    baseline = None
    for ids in ((3, 1, 2), (1, 2, 3)):
        selected = [files[0], *(files[i] for i in ids)]
        preview = request(c, selected)
        response = preview["result"]
        assert preview["expires_in"] == 600
        assert response["synthetic"] and response["assignment"] == order and response["warnings"]
        assert response["g09_order"] == ["B", "peak", "A"]
        assert [f["log_index"] for f in response["frames"]] == [ids.index(i) + 1 for i in (1, 2, 3)]
        assert response["frames"][0]["sign"] == (-1 if order == "AB" else 1)
        output = request(c, selected, key=preview["preview_id"])
        assert_package(output, old, selected, preview, boot)
        if baseline is not None:
            assert baseline == output
        baseline = output
        request(c, selected, 409, preview["preview_id"])
    assert sorted(tmp_path.rglob("*")) == before and PRIVATE not in caplog.text
    assert c.get("/api/bootstrap").json()["projects"] == []


@pytest.mark.parametrize("legacy", ["0.124.0", "0.125.0", "0.126.0", "0.127.0", "0.128.0", "0.129.0"])
def test_legacy_input_and_restart_with_all_permutations(tmp_path, monkeypatch, original, legacy):
    for name in ("MOLWEAVE_GAUSSIAN_EXE", "MOLWEAVE_PYSCF_PYTHON", "MOLWEAVE_XTB_PYTHON"):
        monkeypatch.delenv(name, raising=False)
    files = unpack(original)
    inner = pack(replay._version(unpack(files[replay.SOURCE]), legacy))
    blob = pack(replay._change_source(replay._version(files, legacy), inner))
    archives = set()
    stale = None
    for i in range(2):
        with TestClient(
            create_app(tmp_path), base_url="http://127.0.0.1:8765", client=("127.0.0.1", 4070)
        ) as c:
            c.headers["X-MolWeave-Token"] = c.get("/api/bootstrap").json()["token"]
            group = parts(c, blob)
            if stale:
                request(c, group, 409, stale)
            orders = list(permutations(group[1:]))[i::2] if legacy == "0.126.0" else [group[1:]]
            for selection in orders:
                batch = [blob, *selection]
                q = request(c, batch)
                assert q["result"]["package_version"] == legacy
                archives.add(request(c, batch, key=q["preview_id"]))
            stale = request(c, group)["preview_id"]
    assert len(archives) == 1


def test_no_shortcuts_and_wrong_source(service, original):
    c = service[0]
    batch = parts(c, original)
    assert "第 2 份" in request(c, [original, batch[1], batch[1], batch[3]], 422)
    assert "第 3 份" in request(c, [*batch[:3], batch[-1][:300]], 422)
    assert "第 1 份" in request(c, [original, batch[1].replace(b"5D", b"6D", 1), *batch[2:]], 422)
    request(c, batch, 409, **{SHA: "f" * 64})
    second = pack(unpack(original))
    assert digest(second) != digest(original)
    assert "题行" in request(c, [second, *batch[1:]], 422)
    request(c, [exchange(c, original), *batch[1:]], 422)
    old = unpack(original)
    old["positive/end.xyz"] += b" "
    request(c, [pack(old), *batch[1:]], 422)
    inner = unpack(old[replay.SOURCE])
    inner["curvature/job.json"] += b" "
    request(c, [pack(replay._change_source(unpack(original), pack(inner))), *batch[1:]], 422)
    for wrong in (sample("AA"), sample(first=45), sample(first=-225)):
        request(c, [wrong, *batch[1:]], 422)


def test_auth_exact_fields_and_scoped_tokens(service, original, monkeypatch):
    c, boot = service
    group = parts(c, original)
    a, b = [request(c, group)["preview_id"] for _ in range(2)]
    assert a != b
    revoke = {"preview_id": a}
    assert c.post(REVOKE, json={**revoke, "role": "A"}).status_code == 422
    assert c.post(REVOKE, json=revoke).json() == {"revoked": True}
    assert c.post(REVOKE, json=revoke).status_code == 409
    request(c, group, 409, a)
    assert c.post(path_pbe0.PREPARE, content=original, headers=headers(group)).status_code == 422
    request(c, group, key=b)
    # Raw log SHA binds even text that is not exported, including whitespace.
    for change in ([original, *group[1:][::-1]], [original, group[1] + b"\n", *group[2:]]):
        ticket = request(c, group)["preview_id"]
        request(c, change, 409, ticket)
        request(c, group, 409, ticket)
    foreign = Previews()
    # Deliberately use the same in-service registry, but a foreign grant kind and scope.
    actual = Previews.issue

    def capture(self, *args, **kwargs):
        nonlocal foreign
        foreign = self
        return actual(self, *args, **kwargs)

    monkeypatch.setattr(Previews, "issue", capture)
    request(c, group)
    wrong = foreign.issue("other", path_seed._LOCAL, {}, scope=("different",))["preview_id"]
    request(c, group, 409, wrong)
    assert c.post(REVOKE, json={"preview_id": wrong}).status_code == 409
    foreign.verify("other", path_seed._LOCAL, {}, wrong)
    monkeypatch.setattr(Previews, "TTL", 0)
    stale = request(c, group)["preview_id"]
    request(c, group, 409, stale)
    assert boot["token"]


def test_preflight_rejects_missing_auth_wrong_lengths_and_injected_headers(
    service, original, monkeypatch
):
    c = service[0]
    group = parts(c, original)

    def forbidden(*args):
        pytest.fail("invalid header opened ZIP")

    monkeypatch.setattr(end_replay, "check", forbidden)
    for status, k, v in (
        (403, "X-MolWeave-Token", "wrong"),
        (403, "Origin", "https://example.org"),
        (415, "Content-Type", "application/zip"),
        (422, "X-MolWeave-Check", "0"),
        (422, KEY, "x" * 32),
        (422, HANDOFF, "confirm"),
        (422, SHA, "X" * 64),
        (422, "X-MolWeave-Route", "SP"),
        (422, "X-MolWeave-Command", "file"),
        (422, "Content-Disposition", "filename=x"),
        (422, "Authorization", "Bearer bad"),
        (422, SIZES, "1,1,1,1"),
        (422, SIZES, "-1,0,0,0"),
        (422, SIZES, "1,2,3"),
        (413, SIZES, "50331649,1,1,1"),
        (413, SIZES, "1,1,2097153,1"),
        (413, "Content-Length", str(api.MAX_UPLOAD + 1)),
        (400, "Content-Encoding", "gzip"),
        (411, "Content-Length", "-1"),
    ):
        request(c, group, status, **{k: v})
    body = b"".join(group)
    assert c.post(api.PREVIEW + "?x", headers=headers(group), content=body).status_code == 422
    for k in (SHA, SIZES, "X-MolWeave-Check", HANDOFF, KEY):
        h = headers(group, "x" * 32)
        del h[k]
        assert c.post(api.DOWNLOAD, headers=h, content=body).status_code == 422
    for k in (SHA, SIZES, "X-MolWeave-Check", "Content-Type", "Content-Length"):
        h = headers(group)
        if k == "Content-Length":
            h[k] = str(len(body))
        r = c.post(api.PREVIEW, headers=[*h.items(), (k, h[k])], content=body)
        assert r.status_code == {"Content-Length": 411, "Content-Type": 415}.get(k, 422)
    assert (
        c.post(REVOKE, content=b" " * 1025, headers={"Content-Type": "application/json"}).status_code
        == 413
    )


def test_busy_active_download_can_be_revoked_and_reader_is_released(service, original, monkeypatch):
    c = service[0]
    group = parts(c, original)
    key = request(c, group)["preview_id"]
    entered, release = threading.Event(), threading.Event()
    actual = path_g09_report.archive

    def block(*args):
        entered.set()
        assert release.wait(8)
        return actual(*args)

    monkeypatch.setattr(path_g09_report, "archive", block)
    with ThreadPoolExecutor(1) as pool:
        f = pool.submit(request, c, group, 409, key)
        try:
            assert entered.wait(8)
            exchange(c, original, 409)
            request(c, group, 409)
            assert c.post(REVOKE, json={"preview_id": key}).status_code == 200
        finally:
            release.set()
        f.result(timeout=10)
    assert request(c, group)["result"]["sha256"] == digest(original)


def test_short_oversized_split_and_timeout_release_shared_slot(monkeypatch, tmp_path, original):
    import asyncio

    monkeypatch.setattr(api, "UPLOAD_SECONDS", 0.05)
    app = create_app(tmp_path)
    with TestClient(app, base_url="http://127.0.0.1:8765", client=("127.0.0.1", 4123)) as c:
        token = c.get("/api/bootstrap").json()["token"]
        c.headers["X-MolWeave-Token"] = token
        group = parts(c, original)
        h = headers(group) | {
            "Host": "127.0.0.1:8765",
            "X-MolWeave-Token": token,
            "Content-Length": str(sum(map(len, group))),
        }
        scope = {
            "type": "http",
            "method": "POST",
            "scheme": "http",
            "path": api.PREVIEW,
            "query_string": b"",
            "headers": [(k.lower().encode(), v.encode()) for k, v in h.items()],
            "client": ("127.0.0.1", 4123),
            "server": ("127.0.0.1", 8765),
            "http_version": "1.1",
            "asgi": {"spec_version": "2.4", "version": "3.0"},
        }

        async def send_parts(chunks, code):
            queue = iter(chunks)
            sent = []

            async def receive():
                value = next(queue, None)
                if value is None:
                    await asyncio.sleep(3)
                    pytest.fail("no upload deadline")
                return {"type": "http.request", "body": value, "more_body": value != b""}

            async def send(message):
                sent.append(message)

            await asyncio.wait_for(app(dict(scope), receive, send), timeout=6)
            assert sent[0]["status"] == code
            return json.loads(b"".join(x.get("body", b"") for x in sent))

        asyncio.run(send_parts([original, b""], 400))
        asyncio.run(send_parts([*group, b"extra"], 400))
        asyncio.run(send_parts([original], 408))
        response = asyncio.run(send_parts([original[:23], original[23:], *group[1:], b""], 200))
        assert response["result"]["sha256"] == digest(original)
        exchange(c, original)
