"""Loopback, no backend. Replay the archived relaxation and actual native CO2 dipole log."""

import csv
import io
import json
import sys
import xml.etree.ElementTree as ET
from hashlib import sha256
from zipfile import ZipFile

import pytest

from molweave import __version__, geometry_source, infrared
from molweave.compute import _frequencies, _optimize
from molweave.consent import Previews
from tests.compute.test_frequencies import recorded
from tests.core.test_frequencies import FREQ, _file
from tests.core.test_isotopes import _job, _no_execution, _project_files
from tests.core.test_relaxation import Desk

API = "/xtb/infrared/"
VIEW = API + "view"
DOWNLOAD = API + "download"
VERIFY = API + "verify"


@pytest.fixture
def saved(service, monkeypatch):
    calls = []

    def replay(engine, _exe, folder, _deadline):
        calls.append(engine)
        data = recorded("s1-xtb-relax.out" if engine == "xtb-relax" else "co2-infrared.out")
        assert (
            sha256((folder / "job.json").read_bytes()).hexdigest()
            == json.loads(data.splitlines()[0])["input_sha256"]
        )
        return data, b"", ""

    monkeypatch.setenv("MOLWEAVE_XTB_PYTHON", sys.executable)
    for module in (_optimize, _frequencies):
        monkeypatch.setattr(module, "execute", replay)
    d = Desk(service, "线性二氧化碳")
    p, q = _job(d)
    assert calls == ["xtb-relax", "xtb-frequencies"]
    assert p["results"][-1]["infrared"] is True
    _no_execution(monkeypatch)
    return d, p, q


def _open(d, q):
    v = d.post(VIEW, q)
    return v, dict(q, source_sha256=v["source_sha256"], preview_id=v["preview_id"])


def test_curve_module_local_only(service, tmp_path):
    c, _ = service
    before = _project_files(tmp_path)
    result = c.get("/assets/ir-compare.mjs")
    assert result.status_code == 200 and result.content == infrared.CURVE_MODULE.read_bytes()
    assert result.headers["content-type"].startswith("text/javascript")
    assert "no-store" in result.headers["cache-control"]
    for forbidden in (
        "fetch(",
        "XMLHttpRequest",
        "sessionStorage",
        "localStorage",
        "indexedDB",
        "document.",
        "navigator.",
        "console.",
        "eval(",
        "import(",
        "WebSocket",
        "sendBeacon",
        "postMessage",
    ):
        assert forbidden not in result.text
    assert _project_files(tmp_path) == before


def test_ir_only_source_receipt(saved, tmp_path, monkeypatch):
    d, p, q = saved
    root = tmp_path / p["id"]
    before = _project_files(root)
    v, ticket = _open(d, q)
    monkeypatch.setattr(infrared.infrared_export, "download", lambda *_: pytest.fail("created ZIP"))
    expected = {"ok": True, "source_sha256": v["source_sha256"], "preview_id": v["preview_id"]}
    for _ in range(2):
        assert d.post(VERIFY, ticket) == expected
    for key in ("curve", "file", "marks", "side", "y_unit", "content_base64"):
        assert "PRIVATE" not in str(d.post(VERIFY, dict(ticket, **{key: "PRIVATE"}), 422))
    assert d.c.post(d.url + VERIFY + "?private", json=ticket).status_code == 422
    assert d.c.post(d.url + VERIFY, json={"file": "x" * 1050}).status_code == 413
    assert d.c.post(d.url + VERIFY, json=ticket, headers={"X-MolWeave-Token": "bad"}).status_code == 403
    d.post(VERIFY, q, 422)
    d.post(VERIFY, dict(ticket, updated_at="stale"), 409)
    d.post(VERIFY, dict(ticket, source_sha256="0" * 64), 409)
    other = Desk((d.c, d.boot), "线性二氧化碳")
    other.post(VERIFY, dict(ticket, updated_at=other.original["updated_at"]), 409)
    _open(d, q)
    d.post(VERIFY, ticket, 409)
    monkeypatch.setattr(Previews, "TTL", -1)
    _, expired = _open(d, q)
    d.post(VERIFY, expired, 409)
    assert d.read() == p and _project_files(root) == before


def test_ir_export_and_reproduction_without_engine(saved, tmp_path):
    d, p, q = saved
    root = tmp_path / p["id"]
    before = _project_files(root)
    v, ticket = _open(d, q)
    r = p["results"][-1]
    assert v["linear"] and v["mode_count"] == 4 and v["evaluations"] == 37
    assert v["version"] == __version__ == v["source_version"]
    assert v["rigid_modes"] == 5 and v["elements"] == ["O", "C", "O"]
    assert v["project_id"] == p["id"] and v["source_run_id"] == p["results"][0]["run_id"]
    assert v["expires_in"] == Previews.TTL
    assert v["signal_floor_e2_u"] == 1e-8 and not v["normalization_blocked"]
    response = d.c.post(d.url + DOWNLOAD, json=ticket)
    assert (
        response.status_code == 200
        and response.headers["content-disposition"] == 'attachment; filename="MolWeave-infrared.zip"'
    )
    with ZipFile(io.BytesIO(response.content)) as z:
        assert z.testzip() is None
        files = {name: z.read(name) for name in z.namelist()}
        assert len(files) == len(z.namelist())
    manifest = json.loads(files["manifest.json"])
    assert manifest["kind"] == "xtb-infrared" and set(manifest["files"]) == set(files)
    assert manifest["source_sha256"] == v["source_sha256"]
    assert {"LICENSE", "NOTICE", "software/CITATION.cff", "README.txt"} <= files.keys()
    assert set(files["SHA256SUMS"].decode().splitlines()) == {
        f"{sha256(data).hexdigest()}  {name}" for name, data in files.items() if name != "SHA256SUMS"
    }
    for name, field in (
        ("job.json", "input"),
        ("geometry.xyz", "geometry"),
        ("gradients.jsonl", "output"),
        ("hessian.json", "hessian"),
    ):
        assert sha256(files[name]).hexdigest() == r[field + "_sha256"]
    assert files["gradients.jsonl"] == recorded("co2-infrared.out")
    assert json.loads(files["infrared.json"]) == {
        k: a for k, a in v.items() if k not in ("project_id", "updated_at", "expires_in", "preview_id")
    }
    for value in (
        p["id"],
        p["name"],
        p["direction"],
        ticket["preview_id"],
        str(tmp_path),
        d.c.headers["X-MolWeave-Token"],
    ):
        assert value.encode() not in b"".join(files.values())
    svg = ET.fromstring(files["infrared.svg"])
    assert svg.tag.endswith("svg") and len(svg.findall(".//{*}circle")) == 2
    assert not any(x in files["infrared.svg"] for x in (b"href=", b"<script"))

    def table(name):
        return list(csv.DictReader(files[name + ".csv"].decode("utf-8-sig").splitlines()))

    assert len(table("dipoles")) == 37 and len(table("cartesian")) == 18
    assert len(table("modes")) == 8
    groups = [g for s in v["stencils"] for g in s["groups"]]
    for item, g in zip(table("groups"), groups, strict=True):
        assert float(item["sum_e2_u"]) == g["strength_e2_u"]
        assert (float(item["relative_100"]) if item["relative_100"] else None) == g["relative"]
    assert d.read() == p and _project_files(root) == before
    report = d.archive()
    assert "红外棒谱" in report["report.md"].decode()
    assert "没有计算红外强度" not in report["report.html"].decode()
    assert (
        report[f"results/{r['run_id']}/xtb-frequencies/output/s1-xtb-frequencies.out"]
        == files["gradients.jsonl"]
    )
    # Original modes and independent isotope re-projection remain available.
    source = d.post("/xtb/isotopes/source", q)
    assert "dipoles_e_bohr" not in str(source)
    d.post(
        "/xtb/isotopes/compare",
        dict(q, a=[], b=[{"atom": 2, "isotope": "C-13"}], source_sha256=source["source_sha256"]),
    )
    assert (
        d.post(FREQ + "/mode", {"plan_id": d.plan, "run_id": q["run_id"], "mode_index": 3})["xyz"]
        == v["xyz"]
    )


def test_ir_rejects_stale_project_ticket_and_unsanctioned_input(saved, monkeypatch):
    d, p, q = saved
    _, stale = _open(d, q)
    _, current = _open(d, q)
    d.post(DOWNLOAD, stale, 409)
    d.post(DOWNLOAD, dict(current, source_sha256="0" * 64), 409)
    d.post(DOWNLOAD, dict(current, updated_at="old"), 409)
    d.post(VIEW, dict(q, updated_at="old"), 409)
    d.post(VIEW, dict(q, plan_id="pbe0-svp"), 409)
    d.post(VIEW, dict(q, run_id=p["results"][0]["run_id"]), 409)
    d.post(VIEW, dict(q, run_id="0" * 12), 409)
    d.post(VIEW, dict(q, run_id=True), 422)
    d.post(DOWNLOAD, q, 422)
    other = Desk((d.c, d.boot), "线性二氧化碳")
    other.post(DOWNLOAD, dict(current, updated_at=other.original["updated_at"]), 409)
    url = d.url + VIEW
    for secret in ("geometry", "dipole_e_bohr", "data", "method", "preview_id"):
        assert "private_field" not in str(d.post(VIEW, dict(q, **{secret: "private_field"}), 422))
    for header, code in (("x-molweave-token", 403), ("authorization", 422), ("x-api-key", 422)):
        assert d.c.post(url, json=q, headers={header: "invalid"}).status_code == code
    assert d.c.post(url + "?forbidden", json=q).status_code == 422
    assert d.c.post(url, json={"data": "x" * 1100}).status_code == 413
    body = json.dumps(q)[:-1] + ',"run_id":"000000000000"}'
    assert d.c.post(url, content=body, headers={"content-type": "application/json"}).status_code == 422
    monkeypatch.setattr(Previews, "TTL", -1)
    _, expired = _open(d, q)
    d.post(DOWNLOAD, expired, 409)
    assert d.read() == p


def test_each_link_is_required_again_at_download(saved, tmp_path):
    d, p, q = saved
    _, ticket = _open(d, q)
    for suffix in (
        "xtb-relax/analysis/relaxed.xyz",
        "xtb-frequencies/input/snapshot.json",
        "xtb-frequencies/input/geometry.xyz",
        "s1-xtb-frequencies-job.json",
        "s1-xtb-frequencies.out",
        "s1-xtb-frequencies-hessian.json",
        "xtb-frequencies/records/frequencies.json",
    ):
        path = _file(tmp_path, p, suffix)
        original = path.read_bytes()
        path.write_bytes(original[:-1] + b"!")
        d.post(VIEW, q, 409)
        d.post(VERIFY, ticket, 409)
        d.post(DOWNLOAD, ticket, 409)
        path.unlink()
        d.post(VERIFY, ticket, 409)
        d.post(DOWNLOAD, ticket, 409)
        path.write_bytes(original)
    project = tmp_path / p["id"] / "project.json"
    old = project.read_bytes()
    for field in ("infrared", "source_run_id", "hessian_sha256"):
        corrupt = json.loads(old)
        del corrupt["results"][-1][field]
        project.write_text(json.dumps(corrupt), "utf-8")
        d.post(DOWNLOAD, ticket, 409)
        d.post(VERIFY, ticket, 409)
    project.write_bytes(old)
    assert d.c.post(d.url + DOWNLOAD, json=ticket).status_code == 200


def test_new_run_in_legacy_project_still_needs_digest_and_consistent_version(saved, tmp_path):
    d, p, q = saved
    project = tmp_path / p["id"] / "project.json"
    p["version"] = "0.52.0"
    project.write_text(json.dumps(p), "utf-8")
    _open(d, q)
    del p["events"][-1]["source_digest"]
    project.write_text(json.dumps(p), "utf-8")
    d.post(VIEW, q, 409)
    snap = _file(tmp_path, p, "xtb-frequencies/input/snapshot.json")
    content = json.loads(snap.read_bytes())
    content["version"] = "0.60.0"
    data = json.dumps(content).encode()
    snap.write_bytes(data)
    next(f for f in p["files"] if f["path"].endswith("xtb-frequencies/input/snapshot.json")).update(
        size=len(data), sha256=sha256(data).hexdigest()
    )
    p["events"][-1]["source_digest"] = geometry_source.source_digest(p, p["results"][-1])
    project.write_text(json.dumps(p), "utf-8")
    d.post(VIEW, q, 409)
    d.post("/xtb/isotopes/source", q, 409)
    d.post("/export", {}, 409)
