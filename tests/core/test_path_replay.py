"""No engine required. Build the sender with synthetic gradients and the real ZIP writer."""

import io
import json
import re
import threading
from concurrent.futures import ThreadPoolExecutor
from itertools import pairwise
from xml.etree import ElementTree
from zipfile import ZIP_DEFLATED, ZipFile

import pytest
from fastapi.testclient import TestClient

from molweave import __version__, _report_zip
from molweave import path_replay as api
from molweave import path_replay_audit as audit
from molweave._report_zip import digest
from molweave.compute import _process
from molweave.consent import Previews
from molweave.path_neb_runner import encode_job
from molweave.server import create_app
from molweave.storage import encode
from tests.compute.test_descent import reseal
from tests.core import test_path_descent as sender

model, engine, projects = sender.model, sender.engine, sender.projects
HEADERS = {"Content-Type": "application/zip", "X-MolWeave-Check": "confirm"}
SHA = "X-MolWeave-SHA256"
PRIVATE = "LOCAL-PRIVATE"


def send(c, raw, status=200, url=api.ROUTE, **headers):
    r = c.post(url, headers=HEADERS | headers, content=raw)
    assert r.status_code == status, r.text[:160]
    assert r.headers["cache-control"] == "no-store"
    assert PRIVATE not in r.text
    if status != 200:
        assert set(r.json()) == {"error"}
    return r.json()


def export(c, source):
    q, peak, *_ = sender.prepare(c, source)
    _, result, save = sender.run(c, q)
    assert not result["matched"] and result["reasons"] and peak["candidate"]
    return sender.post(c, "download", save)


def unpack(blob):
    with ZipFile(io.BytesIO(blob)) as z:
        return {k: z.read(k) for k in z.namelist()}


def pack(files, *, update=True):
    out = io.BytesIO()
    parts = files.copy()
    if update:
        parts["SHA256SUMS"] = "".join(
            f"{digest(body)}  {k}\n" for k, body in sorted(parts.items()) if k != "SHA256SUMS"
        ).encode()
    with ZipFile(out, "w", compression=ZIP_DEFLATED) as z:
        for k, body in parts.items():
            z.writestr(k, body)
    return out.getvalue()


@pytest.fixture(scope="module")
def bundle():
    return api.path_descent_report.archive(*release_pair(reject_positive=True))


def release_pair(*, reject_positive, seed=None):
    # The writer is exercised over HTTP below as well. Use it directly here
    # to amortize the synthetic job across tamper tests.
    from types import SimpleNamespace

    from molweave import path_curvature_runner as curvature
    from molweave import path_descent_runner as descent
    from molweave import path_neb_runner as band
    from tests.compute.test_curvature import synthetic
    from tests.compute.test_descent import synthetic_release
    from tests.compute.test_neb import demo, fake_rows, stream

    if seed is None:
        seed = dict(demo(), kind="example")
    parent = band.build(seed)
    raw = stream(parent, *fake_rows(parent))
    neb, _ = band.replay(parent, seed, raw, lambda: False)
    stencil = curvature.build(parent, neb)
    log = synthetic(stencil)
    probe = curvature._analyze(stencil, neb, log)[2]
    logs = [log, synthetic(probe)]
    peak, *_ = curvature.replay(stencil, neb, logs)
    plan = descent.build(parent, neb, peak, seed)
    branches = [
        synthetic_release(job, reject_all=reject_positive and job["sign"] > 0) for job in plan[1]
    ]
    r = descent.replay(plan, neb, peak, branches)
    src = SimpleNamespace(
        seed=seed,
        parent=parent,
        raw=raw,
        neb=neb,
        stencil=stencil,
        probe=probe,
        peak=peak,
        logs=logs,
        plan=plan,
    )
    return src, r, branches


def test_real_writer_originals_reopen_without_provider_or_source(
    projects, engine, monkeypatch, tmp_path, caplog
):
    pair, source = projects
    blob = export(pair.c, source)
    independent = export(pair.c, sender.ps.XYZ)
    monkeypatch.delenv("MOLWEAVE_XTB_PYTHON", raising=False)
    root = tmp_path / "receiver"
    with TestClient(
        create_app(root), base_url="http://127.0.0.1:8765", client=("127.0.0.1", 4122)
    ) as c:
        boot = c.get("/api/bootstrap").json()
        assert boot["projects"] == []
        c.headers["X-MolWeave-Token"] = boot["token"]

        def forbidden(*a, **k):
            pytest.fail("review cannot execute, extract or issue tickets")

        for obj, name in (
            (_process, "execute"),
            (_process, "executable"),
            (Previews, "issue"),
            (ZipFile, "extract"),
            (ZipFile, "extractall"),
        ):
            monkeypatch.setattr(obj, name, forbidden)
        before = list(root.rglob("*"))
        v = send(c, blob, **{SHA: digest(blob).upper()})
        assert v["compared"] and v["sha256"] == digest(blob) and v["bytes"] == len(blob)
        assert v["version"] == v["package_version"] == __version__
        assert v["file_count"] == 25 and v["kind"] == "path-descent"
        assert v["seed"]["kind"] == "xtb" and "原项目" in v["limits"][-1]
        assert v["peak"]["candidate"] and v["neb"]["converged"]
        assert v["result"]["assignment"] is None and v["result"]["reasons"]
        assert v["result"]["sides"][0]["trajectory"][1]["evaluation"] == 3
        assert all(
            x not in str(v)
            for x in (pair.a.name, pair.b.name, "preview_id", "task_id", "<html", "events.jsonl")
        )
        other = send(c, independent)
        assert other["seed"]["kind"] == "xyz" and "archive_sha256" not in other["seed"]
        assert not other["compared"] and other["sha256"] != v["sha256"]
        assert c.get("/api/bootstrap").json()["projects"] == [] and list(root.rglob("*")) == before
        changed = unpack(blob)
        receipt = json.loads(changed["review.json"])
        receipt["source"]["archive_sha256"]["b"]["geometry_sha256"] = "1" * 64
        changed["review.json"] = encode(receipt)
        assert "端点" in send(c, pack(changed), 422)["error"]
    assert PRIVATE not in caplog.text


@pytest.mark.parametrize(
    "version", ["0.122.0", "0.123.0", "0.124.0", "0.125.0", "0.126.0", "0.127.0", "0.128.0", "0.129.0"]
)
def test_legacy_offline_and_illustration(bundle, service, version):
    c = service[0]
    files = unpack(bundle)
    m = json.loads(files["manifest.json"])
    files["manifest.json"] = encode(dict(m, commit="b" * 40))
    legacy = pack(
        {
            name: body.replace(__version__.encode(), version.encode()).replace(
                __version__.replace(".", "_").encode(), version.replace(".", "_").encode()
            )
            if name.startswith("software/") or name in ("review.json", "manifest.json", "report.html")
            else body
            for name, body in files.items()
        }
    )
    old = send(c, legacy)
    assert old["package_version"] == version and old["version"] == __version__
    assert old["result"] == send(c, bundle)["result"]
    assert not old["result"]["matched"] and not old["result"]["sides"][1]["converged"]
    assert old["result"]["sides"][1]["steps"] == 0
    assert old["result"]["sides"][1]["stop_reason"] == "no_descent"
    svg = old["figure_svg"]
    assert not re.search(
        r"href|script|url\(|@import|javascript:|<!|onload|foreignObject", svg, re.IGNORECASE
    )
    tree = ElementTree.fromstring(svg)
    assert all(
        node.tag.split("}")[-1]
        in {"svg", "g", "text", "title", "desc", "rect", "line", "circle", "polyline"}
        for node in tree.iter()
    )
    for word in (
        digest(legacy),
        "峰顶",
        "接受步",
        "kJ/mol",
        "Eh",
        "未收敛",
        "未做 IRC",
        "GFN2-xTB",
        version,
        "MolWeave",
    ):
        assert word in svg
    assert len(tree.findall(".//{*}polyline")) == 2
    assert len(tree.findall(".//{*}circle")) >= 3 * 5 + 7 + 3
    assert "未重算" in old["limits"][0]


def test_svg_energy_axes_share_the_recomputed_center(bundle):
    # Read the first plot's labelled scale and verify every point in both
    # polylines against the log. The other side has one point and no segment.
    files = unpack(bundle)
    plot = ElementTree.fromstring(api.check(io.BytesIO(bundle))["figure_svg"])
    ticks = [
        (float(node.attrib["y"]), float(node.text))
        for node in plot.findall(".//{*}text")
        if node.attrib.get("text-anchor") == "end" and node.attrib["font-size"] == "16"
    ]
    assert len(ticks) >= 4 and ticks[::2] == ticks[1::2]
    (bottom, low), (top, high) = ticks[0], ticks[-1]
    assert low <= 0 <= high and low < high and bottom > top
    # Text baseline is 6 SVG units below the grid line.
    center = json.loads(files["curvature/events.jsonl"].splitlines()[2])["energy_eh"]
    factor = json.loads(files["review.json"])["result"]["config"]["eh_kj_mol"]
    points = {}
    for line in files["neb/events.jsonl"].splitlines():
        row = json.loads(line)
        if row["event"] == "point":
            points[row["index"]] = row["energy_eh"]
    curve = [points[i] for i in sorted(points)]
    trial = [json.loads(line) for line in files["negative/events.jsonl"].splitlines()]
    accepted = [r["energy_eh"] for r in trial if r["event"] == "step"]
    assert any(r["event"] == "reject" for r in trial)
    for polyline, series in zip(plot.findall(".//{*}polyline"), (curve, accepted), strict=True):
        xy = [tuple(map(float, pair.split(","))) for pair in polyline.attrib["points"].split()]
        assert all(x1 < x2 for (x1, _), (x2, _) in pairwise(xy))
        for (_, y), energy in zip(xy, series, strict=True):
            relative = (energy - center) * factor
            assert low <= relative <= high
            assert y == pytest.approx(
                bottom - 6 + (top - bottom) * (relative - low) / (high - low), abs=0.000501
            )


def test_untrusted_summary_cannot_set_csv_column_order(bundle):
    files = unpack(bundle)
    doc = json.loads(files["review.json"])
    for side in doc["result"]["sides"]:
        side["comparisons"] = [dict(reversed(row.items())) for row in side["comparisons"]]
    files["review.json"] = encode(doc)
    logs = [files[k + "/events.jsonl"] for k in ("negative", "positive")]
    tables = api.path_descent_report.tables(doc["result"], logs)
    assert files["comparisons.csv"] != tables["comparisons.csv"]
    with pytest.raises(_report_zip.Invalid):
        api.check(io.BytesIO(pack(files | tables)))


def test_only_one_local_upload_after_explicit_consent(service, bundle, monkeypatch):
    c = service[0]
    monkeypatch.setattr(_report_zip, "_block", lambda *a: pytest.fail("early denial"))
    for h, status in [
        ({"Origin": "https://example.org"}, 403),
        ({"X-MolWeave-Token": "wrong"}, 403),
        ({"Content-Type": "application/json"}, 415),
        ({"Content-Disposition": "attachment"}, 422),
        ({"X-MolWeave-Check": "no"}, 422),
        ({"X-MolWeave-Other": "abc"}, 422),
        ({"Authorization": "ignored"}, 422),
        ({"X-API-Key": "ignored"}, 422),
        ({"Content-Length": str(api.MAX_UPLOAD + 1)}, 413),
        ({"Content-Length": "2"}, 400),
        ({SHA: "1" * 64}, 409),
        ({SHA: "?" * 64}, 422),
    ]:
        send(c, bundle, status, **h)
    assert (
        c.post(api.ROUTE, headers={"content-type": "application/zip"}, content=bundle).status_code
        == 422
    )
    send(c, bundle, 422, url=api.ROUTE + "?extra=1")


def test_reject_bad_layout_before_inflation_and_bytes_after(service, bundle, monkeypatch):
    c = service[0]
    files = unpack(bundle)
    with monkeypatch.context() as early:
        early.setattr(_report_zip, "_block", lambda *a: pytest.fail("no inflate"))
        for extra in (
            "script.js",
            "../private",
            "Report.html",
            "negative/events.json",
            "nested/report.html",
        ):
            send(c, pack(files | {extra: b"bad"}), 422)
        send(c, pack({k: v for k, v in files.items() if k != "positive/job.json"}), 422)
        send(c, pack(files | {"report.html": b"a" * 65537}), 413)
        for data in (b"bad", bundle + b"bad", bundle[:-1]):
            send(c, data, 422)
        duplicate = io.BytesIO(bundle)
        with (
            pytest.warns(UserWarning, match="Duplicate"),
            ZipFile(duplicate, "a", compression=ZIP_DEFLATED) as z,
        ):
            z.writestr("report.html", b"other")
        send(c, duplicate.getvalue(), 422)
        early.setattr(api, "MAX_TOTAL", len(bundle))
        send(c, bundle, 413)
    send(c, pack(files | {"report.html": b"script"}, update=False), 422)
    assert send(c, bundle)["sha256"] == digest(bundle)


def _alter(blob, name, keys, value):
    files = unpack(blob)
    obj = parent = json.loads(files[name])
    for k in keys[:-1]:
        parent = parent[k]
    parent[keys[-1]] = value
    files[name] = (encode_job if name.endswith(("/job.json", "/probes.json")) else encode)(obj)
    return pack(files)


@pytest.mark.parametrize(
    "key,value",
    [
        (("schema",), "molweave.path-descent/2"),
        (("coordinate_unit",), "bohr"),
        (("source", "kind"), "butane"),
        (("source", "method"), "linear"),
        (("source", "direction"), "negative"),
        (("source", "atoms", 0), True),
        (("source", "a", "atoms", 2, "x"), 0.789),
        (("source", "b", "atoms", 2, "element"), "Br"),
        (("source", "b", "geometry_sha256"), "f" * 64),
        (("source", "a", "comment"), PRIVATE),
        (("peak", "candidate"), 1),
        (("peak", "modes", 0, "coarse_vector", 0, 0), 0.09),
        (("peak", "modes", 0, "frequency_cm1"), -123.0),
        (("peak", "sides", 1, "energy_eh"), -16.0),
        (("peak", "sides", 0, "outward_slope_eh_angstrom"), 1.2),
        (("result", "config", "angle_limit_deg"), 180.0),
        (("result", "config", "max_force_eh_bohr"), 1e-5 + 1e-15),
        (("result", "assignment"), "BA"),
        (("result", "references", 1, "energy_eh"), -2.2),
        (("result", "pairings", 0, "matched"), True),
        (("result", "sides", 0, "comparisons", 1, "rmsd_angstrom"), 0.0),
        (("result", "sides", 1, "trajectory", 0, "delta_kj_mol"), -0.123),
        (("result", "sides", 0, "trajectory", 1, "evaluation"), 2),
        (("result", "sides", 0, "trajectory", 1, "atoms", 0, "index"), True),
        (("result", "verdict"), "<script>" + PRIVATE + "</script>"),
    ],
)
def test_untrusted_summary_is_not_evidence_even_after_new_checksums(bundle, key, value):
    with pytest.raises(_report_zip.Invalid):
        api.check(io.BytesIO(_alter(bundle, "review.json", key, value)))


@pytest.mark.parametrize(
    "name,keys,value",
    [
        ("manifest.json", ("version",), "0.121.0"),
        ("manifest.json", ("version",), "0.123.1"),
        ("manifest.json", ("version",), "0.124.1"),
        ("manifest.json", ("version",), "0.125.1"),
        ("manifest.json", ("version",), "0.126.1"),
        ("manifest.json", ("version",), "0.127.1"),
        ("manifest.json", ("version",), "0.128.1"),
        ("manifest.json", ("version",), "0.129.1"),
        ("manifest.json", ("version",), "0.130.1"),
        ("manifest.json", ("kind",), "path-curvature"),
        ("manifest.json", ("commit",), PRIVATE),
        ("manifest.json", ("matched",), 0),
        ("neb/job.json", ("config", "max_steps"), 3000),
        ("neb/job.json", ("path_angstrom", 1, 1, 1), 1.0),
        ("curvature/job.json", ("tangent", 0, 0), 99.0),
        ("curvature/job.json", ("masses_amu", 1), 50.0),
        ("curvature/probes.json", ("direction", 0, 0), 1.0),
        ("negative/job.json", ("sign",), 1),
        ("positive/job.json", ("probe_energy_eh",), -3.0),
    ],
)
def test_settings_sign_and_layout_are_derived_from_originals(bundle, name, keys, value):
    with pytest.raises(_report_zip.Invalid):
        api.check(io.BytesIO(_alter(bundle, name, keys, value)))


@pytest.mark.parametrize(
    "name",
    [
        "energies.csv",
        "comparisons.csv",
        "positive/trajectory.xyz",
        "negative/trajectory.xyz",
        "report.html",
        "software/MolWeave.bib",
        "software/CITATION.cff",
        "NOTICE",
    ],
)
def test_no_script_or_foreign_text_even_with_a_replaced_contents_list(bundle, name):
    files = unpack(bundle)
    files[name] += b"<script>LOCAL-PRIVATE</script>"
    with pytest.raises(_report_zip.Invalid) as exc:
        api.check(io.BytesIO(pack(files)))
    assert PRIVATE not in str(exc.value)


def test_consistent_relabeling_of_both_tables_and_summary_cannot_change_verdict(bundle, service):
    c = service[0]
    files = unpack(bundle)
    doc = json.loads(files["review.json"])
    result = doc["result"]
    result.update(matched=True, assignment="AB", verdict="LOCAL-PRIVATE", reasons=[])
    result["pairings"][0]["matched"] = True
    result["sides"][0]["comparisons"][0]["rmsd_angstrom"] = 0.0
    files["review.json"] = encode(doc)
    files["manifest.json"] = encode(dict(json.loads(files["manifest.json"]), matched=True))
    logs = [files[k + "/events.jsonl"] for k in ("negative", "positive")]
    files.update(api.path_descent_report.tables(result, logs))
    files["report.html"] = api.path_descent_report._html(result, api.path_report._SOURCES["example"])
    assert "配对" in send(c, pack(files), 422)["error"]
    assert send(c, bundle)["result"]["assignment"] is None


@pytest.mark.parametrize("folder", ["neb", "curvature", "probe", "negative", "positive"])
def test_raw_replay_detects_displaced_points_with_resealed_hashes(bundle, folder):
    files = unpack(bundle)
    manifest = json.loads(files["manifest.json"])
    name = "curvature/probes.jsonl" if folder == "probe" else f"{folder}/events.jsonl"
    rows = [json.loads(line) for line in files[name].splitlines()]
    # In the release streams touch a rejected trial that never appears in the accepted XYZ.
    event = {"neb": "point", "curvature": "gradient", "probe": "gradient"}.get(folder, "reject")
    row = next(x for x in rows if x["event"] == event)
    row["positions_angstrom"][0][0] += 0.0001
    if folder in ("negative", "positive"):
        files[name] = reseal(json.loads(files[f"{folder}/job.json"]), rows)
        manifest["descent_log_sha256"][int(folder == "positive")] = digest(files[name])
        reason = audit.RELEASE
    elif folder == "neb":
        from tests.compute.test_neb import stream

        files[name] = stream(json.loads(files["neb/job.json"]), rows[:-1], rows[-1]["reason"])
        manifest["neb_log_sha256"] = digest(files[name])
        reason = audit.BAND
    else:
        from molweave.compute._freq_worker import point_digest

        del row["point_sha256"]
        row["point_sha256"] = point_digest(rows[0]["input_sha256"], row)
        files[name] = b"".join((json.dumps(x, separators=(",", ":")) + "\n").encode() for x in rows)
        if folder == "curvature":
            manifest["curvature_log_sha256"] = digest(files[name])
        reason = audit.STENCIL
    files["manifest.json"] = encode(manifest)
    with pytest.raises(_report_zip.Invalid, match=reason):
        api.check(io.BytesIO(pack(files)))


def test_other_machine_final_digits_sealed_against_original_inputs(bundle, monkeypatch):
    original = audit.curvature._analyze

    def last_bit(*args):
        analysis, proof, probe, e, g = original(*args)
        for mode in analysis["modes"]:
            mode["frequency_cm1"] += 1e-10
        probe["direction"][0][0] += 1e-14
        return analysis, proof, probe, e, g

    monkeypatch.setattr(audit.curvature, "_analyze", last_bit)
    # The displacement is bound to the sender's logged input, the recomputed
    # spectrum is returned rather than copying the sender's summary.
    received = api.check(io.BytesIO(bundle))
    a = received["peak"]["modes"][0]["frequency_cm1"]
    b = json.loads(unpack(bundle)["review.json"])["peak"]["modes"][0]["frequency_cm1"]
    assert a != b and abs(a - b) < 1e-9


def test_busy_rejection_retry_and_no_cache(service, bundle, monkeypatch):
    c = service[0]
    entered, release = threading.Event(), threading.Event()
    real = api.check

    def hold(*args):
        entered.set()
        assert release.wait(10)
        return real(*args)

    monkeypatch.setattr(api, "check", hold)
    with ThreadPoolExecutor(max_workers=1) as pool:
        running = pool.submit(send, c, bundle)
        try:
            assert entered.wait(5)
            assert "正在核对" in send(c, bundle, 409)["error"]
            assert c.get("/api/bootstrap").status_code == 200
        finally:
            release.set()
        assert running.result()["sha256"] == digest(bundle)
    send(c, bundle + b"$", 422)
    assert send(c, bundle)["sha256"] == digest(bundle)
