"""One archived job, one thermodynamic state and one confirmed offline delivery."""

import csv
import io
import json
import shutil
import xml.etree.ElementTree as ET
from copy import deepcopy
from hashlib import sha256
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient

from molweave import __version__, geometry_source, xtb_thermo_export
from molweave.consent import Previews
from molweave.server import create_app
from molweave.storage import Store, encode
from tests.compute.xtb_thermo_fixture import seed
from tests.core.test_isotopes import _no_execution, _project_files

PREFIX = "/xtb/frequencies/thermo/"


@pytest.fixture(scope="module")
def homes(tmp_path_factory):
    home = tmp_path_factory.mktemp("archive")
    store = Store(home)
    cases = {kind: seed(store, kind) for kind in ("water", "negative", "low")}
    cases["standard"] = seed(store, precision="standard")
    cases["linear"] = seed(store, xyz="2\nPRIVATE-XYZ\nN 0 0 0\nN 0 0 1.12\n")
    return home, cases


class Session:
    def __init__(self, c, pid, q):
        self.c = c
        self.url = f"/api/projects/{pid}{PREFIX}"
        self.query = q

    def call(self, action="preview", body=None, status=200):
        r = self.c.post(self.url + action, json=self.query if body is None else body)
        assert r.status_code == status, r.text[:180]
        assert r.headers["cache-control"] == "no-store"
        if status != 200:
            assert set(r.json()) == {"error"} and "PRIVATE" not in r.text
        if r.headers["content-type"] == "application/zip":
            assert r.headers["content-disposition"] == 'attachment; filename="MolWeave-xtb-thermo.zip"'
            return r.content
        return r.json()

    def confirmed(self, view=None):
        return {**self.query, "preview_id": (view or self.call())["preview_id"], "confirmed": True}


@pytest.fixture
def desk(tmp_path, service, homes, monkeypatch):
    _no_execution(monkeypatch)
    c, _ = service
    home, rows = homes

    def open_case(kind="water"):
        pid = rows[kind]["id"]
        target = tmp_path / pid
        if not target.exists():
            shutil.copytree(home / pid, target)
        p = c.get("/api/projects/" + pid).json()
        q = {
            "updated_at": p["updated_at"],
            "plan_id": p["selected_plan_id"],
            "run_id": rows[kind]["run_id"],
            "temperature_k": 298.15,
            "pressure_kpa": 101.325,
            "symmetry_number": 2,
        }
        return Session(c, pid, q), target

    return open_case


def test_replay_and_export_emit_only_the_reviewed_data(desk):
    api, root = desk()
    before = _project_files(root)
    original = json.loads((root / "project.json").read_bytes())
    parent, row = original["results"]
    v = api.call()
    assert v["ready"] and not v["linear"] and v["atom_count"] == 3
    assert v["source"]["source_run_id"] == parent["run_id"]
    assert v["source"]["recorded_at"] == row["recorded_at"]
    assert v["source"]["energy_eh"] == row["energy_eh"]
    assert v["source"]["source_sha256"] == geometry_source.fingerprint(
        [geometry_source.source_digest(original, r) for r in (row, parent)]
    )
    for key in ("geometry_sha256", "input_sha256", "output_sha256", "hessian_sha256", "records_sha256"):
        assert v["source"][key] == row[key]
    assert [a["mass_amu"] for a in v["atoms"]] == row["masses_amu"]
    assert v["atoms"][1]["xyz_angstrom"] == [0.957, 0.0, 0.0]
    assert [a["element"] for a in v["atoms"]] == ["O", "H", "H"]
    assert v["source"]["electronic_temperature_k"] == 300 and v["conditions"]["temperature_k"] == 298.15
    assert v["expires_in"] == 600
    grant = api.confirmed(v)
    with ZipFile(io.BytesIO(api.call("download", grant))) as z:
        assert z.testzip() is None
        files = {name: z.read(name) for name in z.namelist()}
    api.call("download", grant, 409)
    assert json.loads(files["manifest.json"])["version"] == __version__
    sums = files.pop("SHA256SUMS").decode().splitlines()
    assert sums == [f"{sha256(data).hexdigest()}  {name}" for name, data in sorted(files.items())]
    payload = json.loads(files["thermo.json"])
    assert v["totals"] == payload["totals"] and payload["version"] == __version__
    assert all(payload[k] == value for k, value in v.items() if k not in ("preview_id", "expires_in"))
    assert payload["constants"]["h_j_s"] == 6.62607015e-34
    report = files["report.html"].decode()
    assert all(
        x in report for x in ("H−U=RT", "G=H−TS", "J/(mol·K)", "kJ/mol", "0.005 Å", row["run_id"])
    )
    assert "<script" not in report and "href=" not in report
    assert report.count('role="region" tabindex="0"') == 2
    chart = ET.fromstring(report[report.index("<svg ") : report.index("</svg>") + 6])
    bars = chart.findall(".//rect")
    assert len(bars) == 3 and all(float(b.attrib["width"]) >= 0 for b in bars)
    assert float(bars[0].attrib["x"]) == 364 and float(bars[1].attrib["x"]) < 364
    assert v["totals"]["g_kj_mol"] < 0 and float(bars[2].attrib["x"]) < 364
    for body in files.values():
        for text in ("PRIVATE", "教学模拟", "合成夹具", v["preview_id"], str(root), root.name):
            assert text.encode() not in body
    parts = list(csv.DictReader(io.StringIO(files["components.csv"].decode("utf-8-sig"))))
    assert len(parts) == 5
    assert all(row["source_sha256"] == v["source"]["source_sha256"] for row in parts)
    assert all(float(row["pressure_kpa"]) == v["conditions"]["pressure_kpa"] for row in parts)
    assert float(parts[-1]["g_kj_mol"]) == v["totals"]["g_kj_mol"]
    modes = list(csv.DictReader(io.StringIO(files["modes.csv"].decode("utf-8-sig"))))
    assert [float(m["check_frequency_cm1"]) for m in modes] == [
        m["check_frequency_cm1"] for m in row["modes"]
    ]
    assert _project_files(root) == before


def test_ordinary_relaxation_low_positive_and_agreeing_negative_never_issue_grants(desk):
    standard, _ = desk("standard")
    assert "精细" in standard.call(status=409)["error"]
    for case, reason in (("low", "低正频"), ("negative", "虚频")):
        api, _ = desk(case)
        v = api.call()
        assert not v["ready"] and "preview_id" not in v and v["blockers"]
        assert v["totals"] is None and not v["components"]
        assert all(reason in str(m["issues"]) and m["s_j_mol_k"] is None for m in v["modes"])
        assert all(m["uncertain"] is (case == "low") for m in v["modes"])
        api.call("download", dict(api.query, confirmed=True, preview_id="a" * 32), 409)
    linear, _ = desk("linear")
    assert "线性" in linear.call(body=dict(linear.query, symmetry_number=3), status=422)["error"]
    assert linear.call()["ready"]


def test_no_arbitrary_numbers_client_models_or_ambiguous_payloads(desk):
    api, _ = desk()
    q = api.query
    no_sigma = {k: v for k, v in q.items() if k != "symmetry_number"}
    api.call(body=no_sigma, status=422)
    for key, value in (
        ("symmetry_number", None),
        ("symmetry_number", True),
        ("symmetry_number", "2"),
        ("symmetry_number", 2.5),
        ("symmetry_number", 0),
        ("symmetry_number", 121),
        ("temperature_k", -1),
        ("temperature_k", 5001),
        ("temperature_k", True),
        ("pressure_kpa", 0),
        ("pressure_kpa", "101"),
        ("pressure_kpa", 1e6),
        ("pressure_pa", 101325),
        ("masses_amu", [1]),
        ("energy_eh", -1),
        ("modes", []),
        ("xyz", "PRIVATE"),
        ("run_id", "../PRIVATE"),
        ("isotopes", {}),
        ("linear", True),
    ):
        api.call(body={**q, key: value}, status=422)
    headers = {"Content-Type": "application/json"}
    for data, code in (
        (" " * 1025, 413),
        ('{"symmetry_number":2,' + json.dumps(q)[1:], 422),
        (json.dumps(q).replace("298.15", "1e999"), 422),
        (b"\xff", 422),
    ):
        assert api.c.post(api.url + "preview", content=data, headers=headers).status_code == code
    assert (
        api.c.post(api.url + "preview", headers={"X-MolWeave-Token": "bad"}, json=q).status_code == 403
    )
    assert api.c.post(api.url + "preview?PRIVATE", json=q).status_code == 422
    assert api.c.post(api.url + "preview", headers={"X-Api-Key": "PRIVATE"}, json=q).status_code == 422
    for changed in ({"run_id": "b" * 12}, {"plan_id": "other"}, {"updated_at": "stale"}):
        api.call(body={**q, **changed}, status=409)
    assert api.call()["ready"]


def test_one_use_revoke_scope_revision_restart_and_changed_parameters(desk, monkeypatch):
    api, root = desk()
    other, _ = desk("linear")
    a, b = api.confirmed(), api.confirmed()
    key = {"preview_id": a["preview_id"]}
    other.call("revoke", key, 409)
    assert api.call("revoke", key) == {"revoked": True}
    api.call("download", a, 409)
    other.call("download", b, 409)
    assert api.call("download", b)
    for changed, code in (
        ({"confirmed": False}, 403),
        ({"symmetry_number": 3}, 409),
        ({"temperature_k": 293.15}, 409),
        ({"pressure_kpa": 100}, 409),
        ({"masses_amu": [2]}, 422),
    ):
        original = api.confirmed()
        api.call("download", dict(original, **changed), code)
        api.call("download", original, 409)
    ticket = api.confirmed()
    with TestClient(
        create_app(root.parent), base_url="http://127.0.0.1:8765", client=("127.0.0.1", 4033)
    ) as c:
        c.headers["X-MolWeave-Token"] = c.get("/api/bootstrap").json()["token"]
        again = Session(c, root.name, api.query)
        again.call("download", ticket, 409)
        assert again.call("download", again.confirmed())
    monkeypatch.setattr(Previews, "TTL", -1)
    api.call("download", api.confirmed(), 409)


def test_recheck_every_file_and_convergence_even_after_preview(desk):
    api, root = desk()
    path = root / "project.json"
    original = path.read_bytes()
    p = json.loads(original)
    for suffix in (
        "structures/s1/s1-original.xyz",
        "structures/s1/s1.xyz",
        "inputs/xtb/s1-xtb-job.json",
        "xtb-relax/input/start.xyz",
        "xtb-relax/records/relaxation.json",
        "xtb-relax/output/s1-xtb-relax.out",
        "xtb-relax/analysis/relaxed.xyz",
        "xtb-frequencies/input/geometry.xyz",
        "xtb-frequencies/input/snapshot.json",
        "s1-xtb-frequencies-job.json",
        "s1-xtb-frequencies.out",
        "s1-xtb-frequencies-hessian.json",
        "records/frequencies.json",
        "analysis/modes.csv",
    ):
        (entry,) = [f for f in p["files"] if f["path"].endswith(suffix)]
        asset = root / "files" / entry["bundle"] / entry["path"]
        data = asset.read_bytes()
        grant = api.confirmed()
        try:
            asset.write_bytes(data[:-1] + b"?")
            api.call("download", grant, 409)
            asset.unlink()
            api.call(status=409)
        finally:
            asset.write_bytes(data)
        api.call("download", grant, 409)
    for i, key, value in (
        (0, "status", "failed"),
        (0, "precision", "standard"),
        (0, "geometry_converged", False),
        (1, "source_run_id", "0" * 12),
        (1, "energy_eh", 0.01),
        (1, "linear", True),
        (1, "masses_amu", [1] * 3),
        (1, "mode_count", 2),
        (1, "negative_count", 1),
        (1, "source_precision", "standard"),
        (1, "recorded_at", "PRIVATE"),
        (1, "electronic_converged", False),
    ):
        edit = deepcopy(p)
        edit["results"][i][key] = value
        try:
            path.write_bytes(encode(edit))
            api.call(status=409)
        finally:
            path.write_bytes(original)
    assert api.call()["ready"]


def test_removed_registration_and_rehashed_initial_control_cannot_replace_input(desk):
    api, root = desk()
    path = root / "project.json"
    original = json.loads(path.read_bytes())
    (item,) = [f for f in original["files"] if f["path"] == "inputs/xtb/s1-xtb-job.json"]
    path.write_bytes(encode({**original, "files": [f for f in original["files"] if f != item]}))
    api.call(status=409)
    file = root / "files" / item["bundle"] / item["path"]
    file.write_bytes(file.read_bytes().replace(b'"method": "GFN2-xTB"', b'"method": "GFN1-xTB"'))
    item["size"] = file.stat().st_size
    item["sha256"] = sha256(file.read_bytes()).hexdigest()
    path.write_bytes(encode(original))
    api.call(status=409)


def test_rehashed_hessian_cannot_overrule_the_gradient_log(desk):
    api, root = desk()
    path = root / "project.json"
    p = json.loads(path.read_bytes())
    (entry,) = [f for f in p["files"] if f["path"].endswith("frequencies-hessian.json")]
    hessian = root / "files" / entry["bundle"] / entry["path"]
    doc = json.loads(hessian.read_bytes())
    doc["stencils"][0]["raw_hessian_eh_bohr2"][0][0] += 1
    hessian.write_bytes(encode(doc))
    row = p["results"][-1]
    row["hessian_sha256"] = entry["sha256"] = sha256(hessian.read_bytes()).hexdigest()
    entry["size"] = hessian.stat().st_size
    (data,) = [f for f in p["files"] if f["path"].endswith("records/frequencies.json")]
    raw = root / "files" / data["bundle"] / data["path"]
    raw.write_bytes(encode({**json.loads(raw.read_bytes()), "hessian_sha256": entry["sha256"]}))
    row["records_sha256"] = data["sha256"] = sha256(raw.read_bytes()).hexdigest()
    data["size"] = raw.stat().st_size
    p["events"][-1]["source_digest"] = geometry_source.source_digest(p, row)
    path.write_bytes(encode(p))
    api.call(status=409)


def test_change_during_packaging_stops_delivery(desk, monkeypatch):
    api, root = desk()
    path = root / "project.json"
    original = path.read_bytes()
    prepare = xtb_thermo_export.archive

    def mutate(view):
        result = prepare(view)
        path.write_bytes(encode({**json.loads(original), "updated_at": "changed"}))
        return result

    monkeypatch.setattr(xtb_thermo_export, "archive", mutate)
    grant = api.confirmed()
    api.call("download", grant, 409)
    path.write_bytes(original)
    api.call("download", grant, 409)
