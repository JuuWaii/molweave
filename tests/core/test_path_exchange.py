"""Exercise native path writers and receivers with synthetic quadratic gradients."""

import csv
import io
import json
import re
import threading
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from zipfile import ZIP_DEFLATED, ZipFile

import pytest
from fastapi.testclient import TestClient

from molweave import (
    __version__,
    _report_zip,
    end_replay,
    path_descent_runner,
    path_geometry,
    path_minima_report,
)
from molweave import path_minima_runner as runner
from molweave._report_zip import digest
from molweave.compute import _g09_input, _process
from molweave.consent import Previews
from molweave.review_archive import review_zip
from molweave.server import create_app
from tests.compute.test_descent import synthetic_release
from tests.compute.test_minima import quadratic_log
from tests.compute.test_neb import demo
from tests.core import test_end_replay as replay
from tests.core.test_path_replay import HEADERS, SHA, pack, release_pair, unpack


def sample(order="BA", **settings):
    # A shorter arc lets the fabricated quadratic surfaces reach both
    # targets without crossing a contact guard. The endpoint inputs differ
    # from the two relaxed geometries and the probe displacement.
    points = demo()["frames"]
    pair = [path_geometry.coordinates(points[i]["atoms"]) for i in (2, 4)]
    seed = path_geometry.seed(path_geometry.inspect(*pair), "arc", 7, [4, 1, 3, 5], "positive")
    src, _, _ = release_pair(reject_positive=False, seed=dict(seed, kind="xyz"))
    path = src.neb
    _, jobs = src.plan
    logs = []
    for job, ref in zip(jobs, order, strict=True):
        original = path["frames"][0 if ref == "A" else -1]
        target = path_geometry._points(original["atoms"])
        target[1, 0] += 0.008
        logs.append(synthetic_release(job, target=(target, original["energy_eh"] - 0.0001)))
    landing = path_descent_runner.replay(src.plan, path, src.peak, logs)
    assert landing["assignment"] == (None if order == "AA" else order), landing["reasons"]
    plan = runner.build(src.parent, landing, logs)
    origin = SimpleNamespace(upstream=src, result=landing, data=[logs], plan=plan)
    events = [quadratic_log(plan[1][0], **settings), quadratic_log(plan[1][1])]
    result, proofs = runner.replay(plan, landing["versions"], events)
    return path_minima_report.archive(origin, result, proofs, events)


def exchange(c, blob, status=200, **headers):
    auth = HEADERS | {SHA: digest(blob), "X-MolWeave-Export": "confirm"}
    r = c.post(end_replay.EXCHANGE, headers=auth | headers, content=blob)
    assert r.status_code == status, r.content[:150]
    assert r.headers["cache-control"] == "no-store"
    if status == 200:
        assert r.headers["content-disposition"] == 'attachment; filename="MW-path.zip"'
        assert r.headers["content-type"] == "application/zip"
        assert int(r.headers["content-length"]) == len(r.content) <= 1024**2
        assert r.headers["x-molweave-source-sha256"] == digest(blob)
        assert r.headers["x-molweave-zip-sha256"] == digest(r.content)
        return r.content
    assert set(r.json()) == {"error"}
    return r.json()["error"]


def assert_package(blob, exported, view):
    original = unpack(blob)
    inner = unpack(original[replay.SOURCE])
    data = unpack(exported)
    manifest = json.loads(data["manifest.json"])
    record = json.loads(data["frames.json"])
    assert len(data) == 20
    assert manifest["kind"] == "path-exchange" and manifest["version"] == __version__
    assert manifest["files"] == sorted(data)
    assert (
        data["SHA256SUMS"]
        == "".join(
            f"{digest(raw)}  {name}\n" for name, raw in sorted(data.items()) if name != "SHA256SUMS"
        ).encode()
    )
    assert record["schema"] == "molweave.path-exchange/1"
    source = record["source"]
    assert manifest["minima_zip_sha256"] == source["minima_zip_sha256"] == digest(blob)
    assert (
        manifest["descent_zip_sha256"]
        == source["descent_zip_sha256"]
        == digest(original[replay.SOURCE])
    )
    assert source["package_version"] == view["package_version"]
    assert source["steps_angstrom"] == [0.005, 0.010]
    assert source["method"] == "GFN2-xTB" and source["engine"] == "tblite 0.8.0"
    assert source["neb_log_sha256"] == digest(inner["neb/events.jsonl"])
    assert source["curvature_log_sha256"] == digest(inner["curvature/events.jsonl"])
    assert source["probe_log_sha256"] == digest(inner["curvature/probes.jsonl"])
    order = source["assignment"]
    assert order in ("AB", "BA") and order == manifest["assignment"] == view["result"]["assignment"]
    assert view["exchange"]["available"] and not view["exchange"]["reasons"]
    assert (
        record["frame_index_base"] == 0 and record["image_index_base"] == record["atom_index_base"] == 1
    )
    rows = list(csv.DictReader(io.StringIO(data["frames.csv"].decode("utf-8-sig"))))
    expected = ("A", "peak", "B")
    route = "#P SP PBE1PBE/6-31G(d,p) SCF=Tight Int=UltraFine NoSymm 5D"
    assert record["gaussian"]["route"] == route
    assert data["path.xyz"] == b"".join(data[k + ".xyz"] for k in expected)
    assert data["view.tcl"].isascii() and b"[file dirname [info script]] path.xyz" in data["view.tcl"]
    script = data["view.tcl"].splitlines()
    assert script[0].startswith(b"# VMD") and [line.split()[0] for line in script[1:]] == [
        b"set",
        b"if",
        b"set",
        b"mol",
        b"mol",
        b"molinfo",
        b"display",
        b"unset",
    ]
    assert not re.search(rb"\b(exec|socket|open|source|eval|load|puts)\b", b"\n".join(script[1:]))
    for k, value in data.items():
        assert "/" not in k or k.startswith("software/")
        assert not k.endswith((".html", ".log", ".out", ".zip", ".jsonl"))
        for forbidden in (
            b"LOCAL-PRIVATE",
            b"<script",
            b"task_id",
            b"preview_id",
            b"/Users/",
            b"/home/",
        ):
            assert forbidden not in value
    for name in ("LICENSE", "NOTICE", "software/CITATION.cff"):
        assert data[name]
    for word in ("电子能", "猜测", "正曲率", "IRC", "Gaussian 09", "VMD", digest(blob)):
        assert word in data["README.txt"].decode()
    peak = json.loads(inner["curvature/job.json"])
    geom = []
    for frame, (name, row, j, shown) in enumerate(
        zip(expected, rows, record["frames"], view["exchange"]["frames"], strict=True)
    ):
        assert j["role"] == row["role"] == name and j["frame"] == int(row["frame"]) == frame
        assert {k: j[k] for k in shown} == shown
        assert float(row["energy_eh"]) == j["energy_eh"]
        gjf = data[name + ".gjf"]
        xyz = data[name + ".xyz"]
        assert xyz.isascii() and gjf.isascii() and b"\r" not in gjf
        assert digest(xyz) == j["xyz_sha256"] and digest(gjf) == j["gjf_sha256"]
        title = f"MW126-{frame}-{name}-{digest(blob)[:24]}-{digest(xyz)[:20]}"
        assert len(title) < 70 and title == row["title"] == j["title"]
        assert gjf == (route + "\n\n" + title + "\n\n0 1\n").encode() + xyz.split(b"\n", 2)[2] + b"\n"
        parsed = _g09_input.parse(gjf)
        assert parsed["charge"] == 0 and parsed["multiplicity"] == 1 and parsed["unit"] == "angstrom"
        assert parsed["electrons"] == 2 * record["gaussian"]["alpha"] == 2 * record["gaussian"]["beta"]
        assert [a["element"] for a in parsed["atoms"]] == record["elements"] == peak["elements"]
        assert [a["atomic_number"] for a in parsed["atoms"]] == record["gaussian"]["atomic_numbers"]
        positions = [[float(a[k]) for k in "xyz"] for a in parsed["atoms"]]
        geom.append(positions)
        evidence = j["evidence"]
        if name == "peak":
            assert j["image"] == source["peak_index"] == peak["config"]["peak_index"]
            assert j["step"] is None and j["sign"] == 0
            assert positions == peak["positions_angstrom"]
            assert j["energy_eh"] == json.loads(inner["review.json"])["peak"]["energy_eh"]
            assert evidence["candidate"] and max(evidence["negative_mode_cm1"]) < 0
        else:
            index = order.index(name)
            folder = ("negative", "positive")[index]
            assert j["sign"] == (-1, 1)[index] and j["image"] is None
            last = json.loads(inner[folder + "/events.jsonl"].splitlines()[-2])
            assert last["event"] == "step" and j["step"] == last["step"] > 0
            assert j["energy_eh"] == last["energy_eh"] and last["evaluations"] == evidence["evaluation"]
            assert xyz == original[folder + "/end.xyz"]
            assert evidence["frequency_log_sha256"] == digest(original[folder + "/events.jsonl"])
            assert evidence["descent_log_sha256"] == digest(inner[folder + "/events.jsonl"])
            assert positions == last["positions_angstrom"]
            assert (
                positions
                != path_geometry._points(
                    view["descent"]["result"]["references"][frame // 2]["atoms"]
                ).tolist()
            )
    assert len({str(p) for p in geom}) == 3


@pytest.mark.parametrize("order", ["AB", "BA"])
def test_positions(service, order):
    c = service[0]
    blob = sample(order)
    view = replay.send(c, blob)
    assert view["result"]["assignment"] == order
    assert_package(blob, exchange(c, blob, **{SHA: digest(blob).upper()}), view)


@pytest.fixture(scope="module")
def positive():
    return sample()


@pytest.mark.parametrize("legacy", ["0.124.0", "0.125.0", "0.126.0", "0.127.0", "0.128.0", "0.129.0"])
def test_old_receipt_works_after_restart_without_credentials_or_solver(
    legacy, positive, tmp_path, monkeypatch
):
    old = unpack(positive)
    original = replay._change_source(
        replay._version(old, legacy), pack(replay._version(unpack(old[replay.SOURCE]), legacy))
    )
    blob = pack(original)
    assert digest(blob) != digest(positive)

    def forbidden(*args, **kwargs):
        pytest.fail("handoff must not execute, extract, look up a solver or grant a ticket")

    monkeypatch.delenv("MOLWEAVE_XTB_PYTHON", raising=False)
    store = tmp_path / "empty"
    with TestClient(
        create_app(store), base_url="http://127.0.0.1:8765", client=("127.0.0.1", 4444)
    ) as c:
        boot = c.get("/api/bootstrap").json()
        assert boot["projects"] == []
        c.headers["X-MolWeave-Token"] = boot["token"]
        for obj, name in (
            (_process, "execute"),
            (_process, "executable"),
            (Previews, "issue"),
            (ZipFile, "extract"),
            (ZipFile, "extractall"),
        ):
            monkeypatch.setattr(obj, name, forbidden)
        before = list(store.rglob("*"))
        view = replay.send(c, blob)
        assert view["package_version"] == legacy
        assert_package(blob, exchange(c, blob), view)
        assert c.get("/api/bootstrap").json()["projects"] == [] and list(store.rglob("*")) == before


@pytest.mark.parametrize(
    ("order", "settings", "reason"),
    [
        ("BA", {"first": -225}, "负曲率"),
        ("BA", {"first": 45}, "软模"),
        ("AB", {"first": 225, "coarse": -225}, "符号不一致"),
        ("AB", {"first": 215, "coarse": 255}, "波数差超过"),
        ("BA", {"first": 180, "tilt": 0.50}, "换序或混合"),
        ("AA", {}, "唯一对应"),
    ],
)
def test_valid_original_but_blocked_exchange(service, order, settings, reason):
    c = service[0]
    blob = sample(order, **settings)
    v = replay.send(c, blob)
    assert v["figure_svg"] and v["descent"]["figure_svg"]
    assert not v["exchange"]["available"] and not v["exchange"]["frames"]
    assert reason in "".join(v["exchange"]["reasons"])
    if settings:
        assert "负侧" in v["exchange"]["reasons"][0] and "第 1 模" in v["exchange"]["reasons"][0]
    assert reason in exchange(c, blob, 422)


def test_confirm_hash_size_before_reading(service, positive, monkeypatch):
    c = service[0]

    def forbidden(*args, **kwargs):
        pytest.fail("must reject before inflation")

    monkeypatch.setattr(_report_zip, "_block", forbidden)
    export = "X-MolWeave-Export"
    base = HEADERS | {export: "confirm", SHA: digest(positive)}
    for k in (SHA, export, "X-MolWeave-Check"):
        assert (
            c.post(
                end_replay.EXCHANGE, headers={h: v for h, v in base.items() if h != k}, content=positive
            ).status_code
            == 422
        )
        assert (
            c.post(
                end_replay.EXCHANGE, headers=[*base.items(), (k, base[k])], content=positive
            ).status_code
            == 422
        )
    for headers, status in [
        ({"Origin": "https://example.org"}, 403),
        ({"X-MolWeave-Token": "untrusted"}, 403),
        ({"Content-Type": "application/json"}, 415),
        ({"Content-Disposition": "attachment"}, 422),
        ({"X-MolWeave-Route": "SP"}, 422),
        ({"Authorization": "untrusted"}, 422),
        ({"X-MolWeave-Check": "no"}, 422),
        ({export: "no"}, 422),
        ({SHA: "Z" * 64}, 422),
        ({SHA: digest(unpack(positive)[replay.SOURCE])}, 409),
        ({"Content-Length": str(end_replay.MAX_UPLOAD + 1)}, 413),
        ({"Content-Length": "10"}, 400),
    ]:
        exchange(c, positive, status, **headers)
    assert c.post(end_replay.EXCHANGE + "?role=B", headers=base, content=positive).status_code == 422
    replay.send(c, positive, 422, **{export: "confirm"})
    exchange(c, positive + b"x", 409, **{SHA: digest(positive)})


def test_reseal_and_replace(service, positive):
    c = service[0]
    view = replay.send(c, positive)
    original = unpack(positive)
    inner = unpack(original[replay.SOURCE])
    for filename in [
        "positive/end.xyz",
        "negative/events.jsonl",
        "positive/hessian.json",
        "review.json",
    ]:
        raw = pack({**original, filename: original[filename] + b" "})
        exchange(c, raw, 409, **{SHA: view["sha256"]})
        exchange(c, raw, 422)
    for filename in [
        "curvature/job.json",
        "neb/events.jsonl",
        "negative/trajectory.xyz",
        "positive/events.jsonl",
    ]:
        bad = pack({**inner, filename: inner[filename] + b" "})
        exchange(c, pack(replay._change_source(original, bad)), 422)
    exchange(c, original[replay.SOURCE], 422)
    for extra in ("path.xyz", "A.gjf", "view.tcl", "source/scripts.zip"):
        exchange(c, pack({**original, extra: b"LOCAL-PRIVATE"}), 422)
    # A new compression envelope can be a valid new original, but the
    # previously checked SHA must not authorize the changed bytes.
    changed = pack(original)
    assert digest(positive) != digest(changed)
    exchange(c, changed, 409, **{SHA: view["sha256"]})
    new = replay.send(c, changed)
    assert new["result"] == view["result"]
    assert exchange(c, changed) != exchange(c, positive)
    assert new["sha256"] == digest(changed)


def test_shared_busy_and_recheck_every_time(service, positive, monkeypatch):
    c = service[0]
    entered, release = threading.Event(), threading.Event()
    original = end_replay._inspect
    calls = []

    def wait(package):
        calls.append(package)
        entered.set()
        assert release.wait(6)
        return original(package)

    monkeypatch.setattr(end_replay, "_inspect", wait)
    with ThreadPoolExecutor(1) as pool:
        future = pool.submit(exchange, c, positive)
        try:
            assert entered.wait(4)
            exchange(c, positive, 409)
            replay.send(c, positive, 409)
        finally:
            release.set()
        a = future.result(timeout=6)
    assert a == exchange(c, positive) and len(calls) == 2
    assert calls[0] is not calls[1]


def fixed_envelope(blob):
    with ZipFile(io.BytesIO(blob)) as z:
        assert z.namelist() == sorted(z.namelist()) and not z.comment
        for info in z.infolist():
            assert info.date_time == (1980, 1, 1, 0, 0, 0)
            assert info.create_system == 3 and info.external_attr == 0o100644 << 16
            assert info.compress_type == ZIP_DEFLATED and not (info.comment or info.extra)


def test_only_path_archives_fixed_order_and_metadata(service, positive):
    fixed_envelope(positive)
    fixed_envelope(unpack(positive)[replay.SOURCE])
    fixed_envelope(exchange(service[0], positive))
    assert sample() == positive
    # Unrelated review packages retain the original order.
    with ZipFile(io.BytesIO(review_zip({"z.txt": b"a", "a.txt": b"b"}, "unrelated"))) as z:
        assert z.namelist()[:2] == ["z.txt", "a.txt"]
