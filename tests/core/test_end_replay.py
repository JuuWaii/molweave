"""Independent reader for the two endpoint spectra. No solver or shipped results."""

import io
import json
import re
import threading
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from xml.etree import ElementTree
from zipfile import ZIP_DEFLATED, ZipFile

import numpy as np
import pytest
from fastapi.testclient import TestClient

from molweave import __version__, _report_zip
from molweave import end_replay as api
from molweave import path_minima_report as writer
from molweave import path_minima_runner as runner
from molweave._report_zip import Invalid, digest
from molweave.compute import _minimum_modes, _process
from molweave.consent import Previews
from molweave.server import create_app
from molweave.storage import encode
from tests.compute.test_curvature import changed
from tests.compute.test_minima import quadratic_log
from tests.core import test_path_minima as live
from tests.core import test_path_replay as upstream
from tests.core.test_path_replay import PRIVATE, SHA, pack, unpack

model, engine, simulated = live.model, live.engine, live.simulated
SOURCE = "source/path-descent.zip"


def send(c, raw, status=200, **headers):
    return upstream.send(c, raw, status, api.ROUTE, **headers)


def synthetic(first=-220, second=350):
    parent, result, logs = upstream.release_pair(reject_positive=False)
    plan = runner.build(parent.parent, result, logs)
    src = SimpleNamespace(upstream=parent, result=result, data=[logs], plan=plan)
    events = [
        quadratic_log(plan[1][0], first=first, second=second),
        quadratic_log(plan[1][1], first=32),
    ]
    r, proofs = runner.replay(plan, result["versions"], events)
    return writer.archive(src, r, proofs, events)


@pytest.fixture(scope="module")
def pair():
    return unpack(synthetic())


def _change_source(files, raw):
    data = dict(files)
    data[SOURCE] = raw
    for key in ("manifest.json", "review.json"):
        data[key] = encode(dict(json.loads(data[key]), descent_zip_sha256=digest(raw)))
    return data


def _version(files, version):
    return {
        k: v.replace(__version__.encode(), version.encode()).replace(
            __version__.replace(".", "_").encode(), version.replace(".", "_").encode()
        )
        if k.startswith("software/") or k in ("manifest.json", "review.json", "report.html")
        else v
        for k, v in files.items()
    }


def test_fresh_writer_then_reopen_with_no_engine_or_permission(
    service, simulated, tmp_path, monkeypatch, caplog
):
    # Real endpoints and writer; synthetic gradients. Explicit opt-in live
    # runs in test_path_minima exercise this exact reader on both directions.
    q, descent, _ = live.prepare(service[0])
    query, result, save = live.run(service[0], q)
    blob = live.post(service[0], "download", save)
    monkeypatch.delenv("MOLWEAVE_XTB_PYTHON")
    root = tmp_path / "received"
    with TestClient(
        create_app(root), base_url="http://127.0.0.1:8765", client=("127.0.0.1", 4199)
    ) as c:
        boot = c.get("/api/bootstrap").json()
        assert boot["projects"] == []
        c.headers["X-MolWeave-Token"] = boot["token"]

        def forbidden(*args, **kwargs):
            pytest.fail("no computation, authorization or extraction")

        for obj, k in (
            (_process, "execute"),
            (_process, "executable"),
            (Previews, "issue"),
            (ZipFile, "extract"),
            (ZipFile, "extractall"),
        ):
            monkeypatch.setattr(obj, k, forbidden)
        before = list(root.rglob("*"))
        v = send(c, blob, **{SHA: digest(blob).upper()})
        assert v["result"] == result and v["descent"]["result"] == descent
        assert v["sha256"] == digest(blob) and v["compared"] and v["bytes"] == len(blob)
        assert v["version"] == v["package_version"] == __version__
        assert v["kind"] == "path-minima" and v["file_count"] == 22
        inner = unpack(blob)[SOURCE]
        assert v["descent"] == upstream.send(c, inner)
        assert not v["descent"]["compared"] and v["descent"]["sha256"] == digest(inner)
        assert not any(
            s in str(v)
            for s in (
                "preview_id",
                "task_id",
                "<html",
                "events.jsonl",
                str(root),
                save["task_id"],
                boot["token"],
            )
        )
        live.post(c, "review", query, 409)
        live.post(c, "download", save, 409)
        assert not c.get("/api/bootstrap").json()["projects"] and list(root.rglob("*")) == before
        assert simulated == [-1, 1]
        assert PRIVATE not in caplog.text


@pytest.mark.parametrize("legacy", ["0.124.0", "0.125.0", "0.126.0", "0.127.0", "0.128.0", "0.129.0"])
def test_original_version_namespace_and_each_negative_or_uncertain_result(service, pair, legacy):
    old = _change_source(_version(pair, legacy), pack(_version(unpack(pair[SOURCE]), legacy)))
    v = send(service[0], pack(old))
    assert v["package_version"] == v["descent"]["package_version"] == legacy
    assert v["result"] == send(service[0], pack(pair))["result"]
    assert not v["result"]["both_positive"] and v["result"]["assignment"] is None
    negative, soft = v["result"]["sides"]
    assert negative["negative_counts"] == [1, 1] and negative["status"] == "negative"
    assert soft["soft_counts"] == [1, 1] and soft["status"] == "uncertain"
    assert not v["compared"] and not v["descent"]["compared"]
    assert "松弛" in send(service[0], pair[SOURCE], 422)["error"]
    assert "末态频率" in upstream.send(service[0], pack(pair), 422)["error"]
    for version in (
        "0.123.0",
        "0.124.1",
        "0.125.1",
        "0.126.1",
        "0.127.1",
        "0.128.1",
        "0.129.1",
        "0.130.1",
        "0.131.0",
    ):
        send(service[0], pack(_version(pair, version)), 422)
    send(service[0], pack(_version(pair, "0.124.0")), 422)
    send(service[0], pack(_change_source(pair, pack(_version(unpack(pair[SOURCE]), "0.124.0")))), 422)


def test_stream_consent_size_and_headers_before_inflating(service, pair, monkeypatch):
    c = service[0]
    raw = pack(pair)
    monkeypatch.setattr(_report_zip, "_block", lambda *a: pytest.fail("must stop before inflation"))
    for headers, status in [
        ({"Origin": "https://example.org"}, 403),
        ({"X-MolWeave-Token": "invalid"}, 403),
        ({"X-MolWeave-Check": "no"}, 422),
        ({"X-MolWeave-Task": "start"}, 422),
        ({"Content-Type": "application/json"}, 415),
        ({"Content-Disposition": "attachment"}, 422),
        ({"Authorization": "Bearer test"}, 422),
        ({"Content-Length": str(api.MAX_UPLOAD + 1)}, 413),
        ({"Content-Length": "1"}, 400),
        ({SHA: "Z" * 64}, 422),
        ({SHA: digest(pair[SOURCE])}, 409),
    ]:
        send(c, raw, status, **headers)
    assert (
        c.post(api.ROUTE, headers={"Content-Type": "application/zip"}, content=raw).status_code == 422
    )
    upstream.send(c, raw, 422, api.ROUTE + "?input=0")
    send(c, pack(dict(pair, **{"../private": b"x"})), 422)
    send(c, pack(dict(pair, **{"source/second.zip": pair[SOURCE]})), 422)
    send(c, pack({k: v for k, v in pair.items() if k != "LICENSE"}), 422)
    dup = io.BytesIO(raw)
    with pytest.warns(UserWarning, match="Duplicate"), ZipFile(dup, "a", compression=ZIP_DEFLATED) as z:
        z.writestr("manifest.json", pair["manifest.json"])
    send(c, dup.getvalue(), 422)
    send(c, raw + b"hidden", 422)
    send(c, pack(dict(pair, **{"report.html": b"x" * (256 * 1024 + 1)})), 413)
    monkeypatch.setattr(api, "MAX_TOTAL", sum(map(len, pair.values())) - 1)
    send(c, raw, 413)


@pytest.mark.parametrize(
    "entry",
    [
        "report.html",
        "summary.csv",
        "modes.csv",
        "NOTICE",
        "LICENSE",
        "software/CITATION.cff",
        "negative/end.xyz",
        "positive/end.xyz",
        "negative/job.json",
        "positive/job.json",
        "negative/events.jsonl",
        "positive/events.jsonl",
    ],
)
def test_each_rendering_and_original_after_resealing(service, pair, entry):
    files = pair.copy()
    files[entry] += b"<script>LOCAL-PRIVATE</script>"
    send(service[0], pack(files), 422)


@pytest.mark.parametrize(
    ("file", "keys", "value"),
    [
        ("manifest.json", ("commit",), "c" * 40),
        ("manifest.json", ("log_sha256", 0), "f" * 64),
        ("manifest.json", ("kind",), "path-descent"),
        ("manifest.json", ("descent_zip_sha256",), "0" * 64),
        ("review.json", ("schema",), "molweave.path-minima/2"),
        ("review.json", ("result", "sides", 0, "step"), True),
        ("review.json", ("result", "sides", 1, "atoms", 1, "x"), 200.0),
        ("review.json", ("result", "sides", 0, "modes", 1, "coarse_vector", 1, 2), 0.73),
        ("review.json", ("result", "sides", 1, "modes", 0, "group", 1), 3),
        ("review.json", ("result", "sides", 0, "modes", 0, "overlap"), 0.99),
        ("review.json", ("result", "config", "soft_cm1"), 99.999999999),
        ("review.json", ("result", "versions", "tblite"), "0.9.0"),
        ("negative/hessian.json", ("projection", "rigid_modes"), 5),
        ("negative/hessian.json", ("projection", "mass_weighted_rigid_basis_columns", 1, 0), False),
        ("negative/hessian.json", ("masses_amu", 0), 13.0),
        ("negative/hessian.json", ("stencils", 1, "frequencies_cm1", 0), 220.0),
        ("negative/hessian.json", ("stencils", 0, "raw_hessian_eh_bohr2", 1, 0), 0.012),
        ("positive/hessian.json", ("stencils", 1, "symmetric_hessian_eh_bohr2", 1, 1), 0.1),
        ("positive/hessian.json", ("stencils", 0, "mass_normalized_cartesian_modes", 0, 0, 1), 0.0),
        ("positive/hessian.json", ("stencils", 0, "reduced_masses_amu", 1), 1.5),
        ("positive/hessian.json", ("stencils", 1, "step_angstrom"), 0.005),
        ("positive/hessian.json", ("stencils", 1, "other"), "LOCAL-PRIVATE"),
    ],
)
def test_forged_fields_after_resealing(pair, file, keys, value):
    files = pair.copy()
    node = body = json.loads(files[file])
    for key in keys[:-1]:
        node = node[key]
    node[keys[-1]] = value
    files[file] = encode(body)
    with pytest.raises(Invalid):
        api.check(io.BytesIO(pack(files)))


def test_coherent_lie_in_all_report_outputs_still_disagrees_with_raw_gradients(service, pair):
    data = pair.copy()
    review = json.loads(data["review.json"])
    r = review["result"]
    r["both_positive"] = True
    for side in r["sides"]:
        side.update(
            status="positive",
            verdict=_minimum_modes.VERDICTS["positive"],
            negative_counts=[0, 0],
            soft_counts=[0, 0],
        )
        for mode in side["modes"]:
            mode.update(stable=True, status="positive", reasons=[])
    data["manifest.json"] = encode(dict(json.loads(pair["manifest.json"]), both_positive=True))
    data["review.json"] = encode(review)
    data.update(writer.tables(r))
    data["report.html"] = writer._html(r)
    send(service[0], pack(data), 422)


@pytest.mark.parametrize("edit", ["gradient", "center", "reorder", "mix", "cut"])
def test_fresh_point_and_log_hashes_do_not_replace_evidence(service, pair, edit):
    data = pair.copy()
    log = data["negative/events.jsonl"]
    if edit == "gradient":
        arr = json.loads(log.splitlines()[4])["gradient_eh_bohr"]
        arr[0][0] += 0.1
        log = changed(log, 4, gradient_eh_bohr=arr)
    elif edit == "center":
        log = changed(log, 2, energy_eh=-123.0)
    elif edit == "reorder":
        log = changed(log, 4, evaluation=3)
    elif edit == "mix":
        log = data["positive/events.jsonl"]
    else:
        log = b"\n".join(log.splitlines()[:-2]) + b"\n"
    data["negative/events.jsonl"] = log
    for name in ("manifest.json", "review.json"):
        obj = json.loads(data[name])
        if name == "manifest.json":
            obj["log_sha256"][0] = digest(log)
        else:
            obj["result"]["sides"][0]["log_sha256"] = digest(log)
            data.update(writer.tables(obj["result"]))
        data[name] = encode(obj)
    assert "梯度" in send(service[0], pack(data), 422)["error"]


@pytest.mark.parametrize(
    "name",
    [
        "neb/events.jsonl",
        "curvature/probes.json",
        "positive/trajectory.xyz",
        "negative/job.json",
        "report.html",
        "missing.zip",
    ],
)
def test_nested_report_audited_even_if_both_checksums_and_links_reset(service, pair, name):
    inner = unpack(pair[SOURCE])
    inner[name] = inner.get(name, b"") + b"LOCAL-PRIVATE"
    send(service[0], pack(_change_source(pair, pack(inner))), 422)
    send(service[0], pack(_change_source(pair, pack(pair))), 422)


def transformed(files, transform):
    """Reseal all displays calculated from the sender's alternative eigenbasis."""
    files = files.copy()
    audit = json.loads(files["negative/hessian.json"])
    view = json.loads(files["review.json"])
    r = view["result"]
    transform(audit)
    r["sides"][0].update(_minimum_modes.diagnose(audit))
    files["negative/hessian.json"] = encode(audit)
    files["review.json"] = encode(view)
    files.update(writer.tables(r))
    files["report.html"] = writer._html(r)
    return pack(files)


def test_independent_phase_and_machine_roundoff_do_not_change_recomputed_view(pair):
    def reverse(data):
        data["projection"]["linearity_ratio"] += 1e-14
        for block in data["stencils"]:
            modes = block["mass_normalized_cartesian_modes"]
            modes[0] = (-np.array(modes[0])).tolist()

    new = transformed(pair, reverse)
    v = api.check(io.BytesIO(new))
    assert v["result"] == api.check(io.BytesIO(pack(pair)))["result"]
    assert (
        v["result"]["sides"][0]["modes"][0]["vector"]
        != json.loads(unpack(new)["review.json"])["result"]["sides"][0]["modes"][0]["vector"]
    )


def test_rotated_basis_of_repeated_eigenvalue_is_the_same_space():
    data = unpack(synthetic(first=250, second=250))

    def rotate(h):
        p = h["projection"]
        rigid = np.array(p["mass_weighted_rigid_basis_columns"])
        p["mass_weighted_rigid_basis_columns"] = rigid[:, ::-1].tolist()
        block = h["stencils"][1]
        v = np.array(block["mass_normalized_cartesian_modes"])
        a, b = v[:2].copy()
        v[0] = (a + b) / np.sqrt(2)
        v[1] = (a - b) / np.sqrt(2)
        block["mass_normalized_cartesian_modes"] = v.tolist()
        block["reduced_masses_amu"] = (1 / np.sum(v**2, axis=(1, 2))).tolist()

    v = api.check(io.BytesIO(transformed(data, rotate)))
    assert v["result"] == api.check(io.BytesIO(pack(data)))["result"]
    assert v["result"]["sides"][0]["modes"][0]["group"] == [1, 2]


def test_svg_both_branches_use_the_actual_common_axis_and_no_imports(pair):
    v = api.check(io.BytesIO(pack(pair)))
    svg = v["figure_svg"]
    assert all(
        x in svg
        for x in (
            v["sha256"],
            "cm⁻¹",
            "0.005",
            "0.010",
            "强度",
            "IRC",
            "气相",
            "GFN2-xTB",
            "负侧",
            "正侧",
        )
    )
    assert not re.search(
        r"script|href|url\(|on\w+=|style=|data:|<image|<html|\.zip|task_id|preview_id",
        svg,
        re.IGNORECASE,
    )
    root = ElementTree.fromstring(svg)
    assert {el.tag.split("}")[-1] for el in root.iter()} <= {
        "svg",
        "g",
        "title",
        "desc",
        "circle",
        "rect",
        "line",
        "text",
    }
    panels = root.findall(".//{*}g[@transform]")
    assert len(panels) == 2
    axes = []
    for panel, side in zip(panels, v["result"]["sides"], strict=True):
        ticks = [
            (int(t.text), float(t.get("x"))) for t in panel.findall("{*}text") if t.get("y") == "231"
        ]
        axes.append(ticks)
        (lo, x0), (hi, x1) = ticks[0], ticks[-1]
        assert lo < 0 < hi and (hi - lo) > 0 and 0 in dict(ticks)
        values = [m[key] for m in side["modes"] for key in ("frequency_cm1", "coarse_cm1")]
        for value, point in zip(values, panel.findall("{*}circle"), strict=True):
            assert lo <= value <= hi
            assert float(point.get("cx")) == pytest.approx(
                x0 + (x1 - x0) * (value - lo) / (hi - lo), abs=0.001
            )
            assert f"{value:.3f}" in svg
    assert axes[0] == axes[1]
    assert 0 in api.end_replay_figure._scale([0.0, 0.0])


def test_busy_then_retry_and_damaged_original_never_reuses_a_view(service, pair, monkeypatch):
    c = service[0]
    blob = pack(pair)
    entered, release = threading.Event(), threading.Event()
    original = api._inspect

    def hold(z):
        entered.set()
        assert release.wait(6)
        return original(z)

    monkeypatch.setattr(api, "_inspect", hold)
    with ThreadPoolExecutor(1) as pool:
        first = pool.submit(send, c, blob)
        try:
            assert entered.wait(4)
            send(c, blob, 409)
        finally:
            release.set()
        good = first.result(timeout=6)
    send(c, blob[:-2], 422)
    send(c, pack(dict(pair, SHA256SUMS=b"bad"), update=False), 422)
    assert good == send(c, blob)


def test_only_exact_early_0124_template_without_commit_is_also_readable(service, pair):
    def earlier(text):
        return text.replace("质量加权振型交叉重合矩阵".encode(), "质量加权子空间".encode()).replace(
            "由同批原件重新打包，含原路径、曲率与松弛证据，不含源项目目录。可用".encode(),
            "含完整上游原件，可用".encode(),
        )

    c = service[0]
    legacy = _change_source(_version(pair, "0.124.0"), pack(_version(unpack(pair[SOURCE]), "0.124.0")))
    legacy["report.html"] = earlier(legacy["report.html"])
    assert "含完整上游原件".encode() in legacy["report.html"]
    assert send(c, pack(legacy))["result"] == json.loads(pair["review.json"])["result"]
    for html in (
        legacy["report.html"] + b" ",
        legacy["report.html"].replace(
            "质量加权子空间的最小奇异值".encode(), "质量加权振型交叉重合矩阵的最小奇异值".encode()
        ),
    ):
        send(c, pack({**legacy, "report.html": html}), 422)
    send(c, pack({**pair, "report.html": earlier(pair["report.html"])}), 422)
    inner = unpack(legacy[SOURCE])
    for layer in (inner, legacy):
        layer["manifest.json"] = encode(dict(json.loads(layer["manifest.json"]), commit="f" * 40))
    send(c, pack(_change_source(legacy, pack(inner))), 422)
