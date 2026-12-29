"""Rebuild an archived CO2 run without a backend. Opt in separately to real tblite checks."""

import base64
import csv
import io
import json
import math
import sys
import xml.etree.ElementTree as ET
from hashlib import sha256
from pathlib import Path
from zipfile import ZipFile

import numpy as np
import pytest

from molweave import __version__, frequencies, isotopes
from molweave.compute import _frequencies, _harmonic, _optimize
from molweave.consent import Previews
from tests.core.test_frequencies import FREQ, _file, _relax
from tests.core.test_relaxation import Desk, requires_xtb

API = "/xtb/isotopes/"
CARBON = {"atom": 2, "isotope": "C-13"}
OXYGEN = {"atom": 1, "isotope": "O-18"}
FIXTURES = Path(__file__).parents[1] / "compute/evidence/xtb-frequencies"


def _job(d):
    prev = _relax(d)
    args, _ = d.approve(FREQ, source_run_id=prev["run_id"])
    project = d.job(FREQ + "/run", args)
    row = project["results"][-1]
    q = {"plan_id": d.plan, "run_id": row["run_id"], "updated_at": project["updated_at"]}
    return project, q


def _no_execution(monkeypatch):
    monkeypatch.delenv("MOLWEAVE_XTB_PYTHON", raising=False)
    for module in (_optimize, _frequencies):
        monkeypatch.setattr(module, "execute", lambda *_args, **_kwargs: pytest.fail("restarted xTB"))


@pytest.fixture
def co2(service, monkeypatch):
    def replay(engine, _exe, work, _deadline):
        # Recorded from the built-in example. Both jobs must be byte-identical.
        assert engine in {"xtb-relax", "xtb-frequencies"}
        log = (FIXTURES / f"s1-{engine}.out").read_bytes().replace(b"\r\n", b"\n")
        assert (
            sha256((work / "job.json").read_bytes()).hexdigest()
            == json.loads(log.splitlines()[0])["input_sha256"]
        )
        return log, b"", ""

    monkeypatch.setenv("MOLWEAVE_XTB_PYTHON", sys.executable)
    for module in (_optimize, _frequencies):
        monkeypatch.setattr(module, "execute", replay)
    d = Desk(service, "线性二氧化碳")
    # Recreate the gradient-only 0.60 snapshot. Restore the current reader before use.
    prepare = frequencies.prepare

    def legacy(*args):
        task = prepare(*args)
        task.view.pop("infrared")
        return task

    with monkeypatch.context() as old:
        old.setattr(_frequencies, "_current_job", _frequencies._job)
        old.setattr(frequencies, "__version__", "0.60.0")
        old.setattr(frequencies, "prepare", legacy)
        p, q = _job(d)
    _no_execution(monkeypatch)
    return d, p, q


def test_gradient_only_archive_is_readable_but_has_no_ir(co2):
    d, p, q = co2
    assert "infrared" not in p["results"][-1]
    assert "旧频率记录" in d.post("/xtb/infrared/view", q, 409)["error"]
    assert d.post("/xtb/isotopes/source", q)["source_version"] == "0.60.0"
    d.post("/xtb/frequencies/mode", {"plan_id": d.plan, "run_id": q["run_id"], "mode_index": 1})
    assert "没有计算红外强度" in d.archive()["report.md"].decode()


def _comparison(d, q, *, a=None, b=None):
    source = d.post(API + "source", q)
    args = dict(q, source_sha256=source["source_sha256"], a=a or [], b=b or [CARBON])
    view = d.post(API + "compare", args)
    assert view["expires_in"] == Previews.TTL
    assert {k: view[k] for k in source} == source
    mode = dict(args, preview_id=view["preview_id"], side="b", mode_index=source["mode_count"])
    return view, mode


def _project_files(root):
    return {
        f.relative_to(root): sha256(f.read_bytes()).digest() for f in root.rglob("*") if f.is_file()
    }


def _archive(d, mode, view):
    r = d.c.post(d.url + API + "download", json=mode)
    assert (
        r.status_code == 200
        and r.headers["content-disposition"] == 'attachment; filename="MolWeave-isotopes.zip"'
    )
    with ZipFile(io.BytesIO(r.content)) as z:
        assert z.testzip() is None
        files = {k: z.read(k) for k in z.namelist()}
        assert len(files) == len(z.namelist())
    sums = {
        line.split("  ")[1]: line.split("  ")[0] for line in files["SHA256SUMS"].decode().splitlines()
    }
    assert sums == {k: sha256(v).hexdigest() for k, v in files.items() if k != "SHA256SUMS"}
    summary = json.loads(files["summary.json"])
    assert {k: summary[k] for k in ("a", "b", "baseline")} == {
        k: view[k] for k in ("a", "b", "baseline")
    }
    assert summary["geometry_sha256"] == sha256(files["geometry.xyz"]).hexdigest()
    assert summary["run_id"] == mode["run_id"] and summary["selection"]["side"] == mode["side"]
    assert (
        summary["version"] == __version__
        and "MolWeave contributors" in summary["software"]["copyright"]
    )
    assert "project_id" not in summary and "preview_id" not in summary
    manifest = json.loads(files["manifest.json"])
    assert manifest["source_sha256"] == view["source_sha256"] and manifest["kind"] == "xtb-isotopes"
    assert {"NOTICE", "LICENSE", "README.txt", "mode.csv", "mode.vmd"} <= files.keys()
    assert any(k.startswith("software/") and k.endswith(".cff") for k in files)
    assert b"mode.xyz" in files["mode.vmd"]
    for key in [
        mode["preview_id"],
        view["project_id"],
        "线性二氧化碳",
        "四水合锂离子",
        "/Users/",
        "/api/projects/",
    ]:
        assert all(key.encode() not in content for content in files.values())
    svg = ET.fromstring(files["spectrum.svg"])
    assert len(svg.findall(".//{*}circle")) == 2 * view["mode_count"] + 1
    assert not svg.findall(".//{*}script")
    assert not any("href" in k for node in svg.iter() for k in node.attrib)
    return files


def _check_numerics(files):
    """Independent null space from the joint constraints (no code from the product solver)."""
    proof = json.loads(files["hessian.json"])
    summary = json.loads(files["summary.json"])
    coords = np.array(
        [row.split()[1:] for row in files["geometry.xyz"].decode().splitlines()[2:]], float
    )
    for label in ("a", "b", "baseline"):
        group = summary[label]
        m = np.array(group["masses_amu"])
        center = np.average(coords, axis=0, weights=m)
        np.testing.assert_allclose(center, group["center_of_mass_angstrom"], atol=1e-12)
        root = np.sqrt(np.repeat(m, 3))
        constraints = (
            np.vstack(
                [
                    np.tile(np.eye(3), (1, len(m))),
                    [np.cross(coords - center, axis).ravel() for axis in np.eye(3)],
                ]
            )
            * root
        )
        _, s, vt = np.linalg.svd(constraints, full_matrices=True)
        rigid = int(sum(s > 1e-7))
        assert rigid == summary["rigid_modes"]
        q = vt[rigid:].T
        for i, step in enumerate((0.005, 0.010)):
            raw = proof["stencils"][i]
            assert raw["step_angstrom"] == step
            h = np.array(raw["raw_hessian_eh_bohr2"])
            d = (h + h.T) / (2 * np.outer(root, root))
            block = q.T @ d @ q
            eig = np.linalg.eigvalsh(block)
            wavenumbers = np.sign(eig) * np.sqrt(abs(eig)) * 5140.48714361156
            key = "frequency_cm1" if not i else "check_frequency_cm1"
            f = [mode[key] for mode in group["modes"]]
            np.testing.assert_allclose(wavenumbers, f, atol=1e-5, rtol=1e-8)
            out = proof["groups"][label]["stencils"][i]
            np.testing.assert_allclose(out["frequencies_cm1"], f, atol=1e-8)
            directions = np.asarray(out["mass_normalized_cartesian_modes"])
            if not i:
                peak = np.max(np.linalg.norm(directions, axis=2), axis=1)
                np.testing.assert_allclose(
                    directions / peak[:, None, None],
                    [mode["displacements"] for mode in group["modes"]],
                    atol=1e-9,
                )
            weighted = directions.reshape(len(f), -1) * root
            np.testing.assert_allclose(constraints @ weighted.T, 0, atol=1e-8)
            np.testing.assert_allclose(weighted @ weighted.T, np.eye(len(f)), atol=1e-8)
            np.testing.assert_allclose(weighted @ d @ weighted.T, np.diag(eig), atol=1e-9)


def test_existing_co2_degenerate_spaces_and_offline_replay(co2, tmp_path):
    d, p, q = co2
    before = _project_files(tmp_path)
    view, mode = _comparison(d, q)
    assert view["a"] == view["baseline"] and view["linear"]
    assert view["rigid_modes"] == 5 and view["mode_count"] == 4
    assert view["a"]["masses_amu"] == [15.999, 12.011, 15.999]
    assert view["b"]["masses_amu"] == [15.999, 13.00335483507, 15.999]
    assert view["a"]["modes"][0]["nearby"] == [2]
    assert view["b"]["modes"][1]["nearby"] == [1]
    assert view["b"]["modes"][0]["frequency_cm1"] == pytest.approx(584.19, abs=0.01)
    assert view["b"]["modes"][-1]["frequency_cm1"] == pytest.approx(2519.09, abs=0.01)
    for label in ("a", "b"):
        for m in view[label]["modes"]:
            detail = d.post(API + "mode", dict(mode, side=label, mode_index=m["index"]))
            assert detail["frequency_cm1"] == m["frequency_cm1"] and detail["side"] == label
            assert detail["xyz"] == view["xyz"] and detail["run_id"] == q["run_id"]
    files = _archive(d, mode, view)
    _check_numerics(files)
    assert files["mode.png"] == base64.b64decode(detail["image_base64"])
    assert files["mode.xyz"].decode() == detail["trajectory_xyz"]
    assert len(files["mode.xyz"].splitlines()) == 21 * 5
    assert len(files["modes.csv"].splitlines()) == 1 + 3 * 4
    assert len(files["vectors.csv"].splitlines()) == 1 + 3 * 4 * 3
    masses = list(csv.DictReader(io.StringIO(files["masses.csv"].decode("utf-8-sig"))))
    assert masses[1]["isotope_b"] == "C-13" and float(masses[1]["b_u"]) == 13.00335483507
    assert d.read() == p and _project_files(tmp_path) == before
    archive = d.archive()
    assert not any("isotope" in k.lower() for k in archive)


def test_no_untrusted_mass_or_number_and_stale_preview(co2, monkeypatch):
    d, p, q = co2
    source = d.post(API + "source", q)
    args = dict(q, source_sha256=source["source_sha256"], a=[], b=[CARBON])
    for invalid in [
        [],
        [OXYGEN, OXYGEN],
        [CARBON, OXYGEN],
        [dict(CARBON, atom=1)],
        [dict(CARBON, isotope="C-14")],
        [dict(CARBON, isotope="c-13")],
        [dict(CARBON, isotope="13C")],
        [dict(CARBON, mass=13)],
        [dict(CARBON, atom=4)],
        [CARBON] * 33,
        [{}],
        None,
        *([dict(OXYGEN, atom=i)] for i in (0, -1, False, True, 1.0, 1.1, "1", 33)),
    ]:
        d.post(API + "compare", dict(args, b=invalid), 422)
    d.post(API + "compare", dict(args, a=[CARBON]), 422)
    d.post(API + "compare", dict(args, masses_amu=[16, 13, 16]), 422)
    d.post(API + "compare", dict(args, source_sha256="f" * 64), 409)
    d.post(API + "source", dict(q, run_id=p["results"][0]["run_id"]), 409)
    d.post(API + "source", dict(q, plan_id="other"), 409)
    d.post(API + "source", dict(q, updated_at="old"), 409)
    _, mode = _comparison(d, q)
    for index in (5, False, 0, 1.0, 92):
        d.post(API + "mode", dict(mode, mode_index=index), 422)
    for k, v in (("side", "baseline"), ("xyz", "bad"), ("preview_id", "bad")):
        d.post(API + "download", dict(mode, **{k: v}), 422)
    d.post(API + "download", dict(mode, b=[OXYGEN]), 409)
    d.post(API + "mode", dict(mode, source_sha256="0" * 64), 409)
    second, new = _comparison(d, q, a=[CARBON], b=[OXYGEN])
    assert second["b"]["masses_amu"][1] == 12.011
    d.post(API + "mode", mode, 409)
    d.post(API + "mode", new)
    monkeypatch.setattr(Previews, "TTL", 0)
    _, expired = _comparison(d, q)
    d.post(API + "download", expired, 409)
    assert d.read() == p


def test_bounded_and_local_requests(co2):
    d, _, q = co2
    path = d.url + API + "source"
    private = "must-never-echo-secret"
    for extra in ({"path": private}, {"script": private}, {"atoms": []}, {"isotope": "O-18"}):
        assert private not in str(d.post(API + "source", dict(q, **extra), 422))
    d.post(API + "source?x=1", q, 422)
    d.post(API + "source", dict(q, long="s" * 8192), 413)
    assert d.c.post(path, json=q, headers={"Authorization": "Bearer " + private}).status_code == 422
    assert d.c.post(path, json=q, headers={"Origin": "https://external.invalid"}).status_code == 403
    duplicate = json.dumps(q)[:-1] + ',"run_id":"' + q["run_id"] + '"}'
    for bad in [duplicate, '{"key":NaN}', '{"key":Infinity}', "[" * 2002 + "]" * 2002]:
        resp = d.c.post(path, content=bad.encode(), headers={"content-type": "application/json"})
        assert resp.status_code == 422


def test_tampering_at_every_stage_fails_closed(co2, tmp_path):
    d, p, q = co2
    _, mode = _comparison(d, q)
    for suffix in [
        "xtb-relax/analysis/relaxed.xyz",
        "xtb-relax/input/start.xyz",
        "xtb-relax/output/s1-xtb-relax.out",
        "xtb-frequencies/input/geometry.xyz",
        "xtb-frequencies/input/snapshot.json",
        "xtb-frequencies/output/s1-xtb-frequencies-job.json",
        "xtb-frequencies/output/s1-xtb-frequencies.out",
        "xtb-frequencies/output/s1-xtb-frequencies-hessian.json",
        "xtb-frequencies/records/frequencies.json",
    ]:
        path = _file(tmp_path, p, suffix)
        orig = path.read_bytes()
        path.write_bytes(orig[:-1] + b"x")
        d.post(API + "source", q, 409)
        d.post(API + "download", mode, 409)
        path.unlink()
        d.post(API + "mode", mode, 409)
        path.write_bytes(orig)
    manifest = tmp_path / p["id"] / "project.json"
    original = manifest.read_bytes()
    for change in (
        {"association": True},
        {"status": "failed"},
        {"electronic_converged": False},
        {"charge": 1},
        {"hessian_sha256": "a" * 64},
        {"source_run_id": q["run_id"]},
        {"geometry_sha256": "0" * 64},
        {"masses_amu": [15.999, 13.00335483507, 15.999]},
        {"plan_id": "rdkit-conformers"},
        {"steps_angstrom": [0.01, 0.005]},
        {"mode_count": 2},
        {"recorded_at": "broken"},
    ):
        data = json.loads(original)
        data["results"][-1].update(change)
        manifest.write_text(json.dumps(data), "utf-8")
        d.post(API + "source", q, 409)
        d.post(API + "download", mode, 409)
    data = json.loads(original)
    data["events"][-1].pop("source_digest")
    manifest.write_text(json.dumps(data), "utf-8")
    d.post(API + "source", q, 409)
    manifest.write_bytes(original)
    d.post(API + "mode", mode)


def test_old_job_without_new_digest_and_untrusted_repacked_matrices(co2, tmp_path):
    d, p, q = co2
    _, ticket = _comparison(d, q)
    manifest = tmp_path / p["id"] / "project.json"
    old = json.loads(manifest.read_bytes())
    old["version"] = "0.52.0"
    old["events"][-1].pop("source_digest")

    def update(suffix, mutate):
        path = _file(tmp_path, p, suffix)
        item = next(f for f in old["files"] if f["path"].endswith(suffix))
        saved = json.loads(path.read_bytes())
        mutate(saved)
        blob = json.dumps(saved, ensure_ascii=False, indent=2).encode()
        path.write_bytes(blob)
        digest = sha256(blob).hexdigest()
        item.update(size=len(blob), sha256=digest)
        return digest

    update("xtb-frequencies/input/snapshot.json", lambda s: s.update(version="0.52.0"))
    manifest.write_text(json.dumps(old), "utf-8")
    d.post(API + "download", ticket, 409)
    valid, mode = _comparison(d, q)
    assert valid["source_version"] == "0.52.0"
    d.post(API + "mode", mode)

    def alter(h):
        h["stencils"][1]["raw_hessian_eh_bohr2"][0][0] += 0.001

    sha = update("s1-xtb-frequencies-hessian.json", alter)
    full = update("xtb-frequencies/records/frequencies.json", lambda s: s.update(hessian_sha256=sha))
    old["results"][-1].update(hessian_sha256=sha, records_sha256=full)
    manifest.write_text(json.dumps(old), "utf-8")
    d.post(API + "source", q, 409)
    d.post(API + "download", mode, 409)


def test_different_projects_and_past_tickets(co2, service):
    d, p, q = co2
    view, ticket = _comparison(d, q)
    d2 = Desk(service, "线性二氧化碳")
    d2.post(API + "source", dict(q, updated_at=d2.original["updated_at"]), 409)
    d2.post(API + "download", dict(ticket, updated_at=d2.original["updated_at"]), 409)
    assert d2.read() == d2.original
    d.post(API + "mode", ticket)
    assert d.read() == p and view["run_id"] == q["run_id"]


def test_mass_tables_and_signed_analytic_two_body_oscillator():
    assert isotopes.MASSES == {
        "H": {"H-1": 1.00782503223, "H-2": 2.01410177812},
        "C": {"C-12": 12.0, "C-13": 13.00335483507},
        "N": {"N-14": 14.00307400443, "N-15": 15.00010889888},
        "O": {"O-16": 15.99491461957, "O-17": 16.99913175650, "O-18": 17.99915961286},
        "Li": {"Li-6": 6.0151228874, "Li-7": 7.0160034366},
    }
    # A synthetic spring, not a quantum calculation. Only the axial motion is internal.
    m = [isotopes.MASSES["H"]["H-2"], isotopes.MASSES["H"]["H-1"]]
    axis = np.array([0, 0, 1, 0, 0, -1])
    K = np.outer(axis, axis)
    rows, evidence = _harmonic.solve([[0.1, 2, 0], [0.1, 2, 1]], m, [-0.25 * K, 0.25 * K], "test")
    assert evidence["projection"]["rigid_modes"] == 5
    (row,) = rows
    w = math.sqrt(0.25 * (1 / m[0] + 1 / m[1])) * _harmonic.CM1
    assert row["frequency_cm1"] == pytest.approx(-w)
    assert row["check_frequency_cm1"] == pytest.approx(w)
    assert row["uncertain"] and row["delta_cm1"] == pytest.approx(2 * w)
    assert evidence["projection"]["center_of_mass_angstrom"] == pytest.approx([0.1, 2, m[1] / sum(m)])
    np.testing.assert_allclose(np.array(m) @ np.array(row["displacements"]), 0, atol=1e-12)


def test_maximum_linear_size_and_exactly_degenerate_modes():
    # Synthetic matrix for 32 collinear sites, exercising all 91 internal coordinates.
    n = 32
    xyz = np.column_stack([np.arange(n), np.zeros((n, 2))])
    m = np.array([isotopes.MASSES["N"]["N-15"]] * n)
    h = np.eye(n * 3)
    modes, evidence = _harmonic.solve(xyz, m, [h, h], "test")
    assert evidence["projection"]["linear"] and len(modes) == 91
    assert all(
        mode["frequency_cm1"] == pytest.approx(_harmonic.CM1 / math.sqrt(m[0])) for mode in modes
    )
    # Both compositions may specify every site without exceeding the request cap.
    query = {
        "plan_id": "xtb-gfn2",
        "run_id": "a" * 12,
        "updated_at": "2026-12-28T00:00:00.000+00:00",
        "source_sha256": "0" * 64,
        "preview_id": "a" * 32,
        "side": "b",
        "mode_index": 91,
        "a": [{"atom": i, "isotope": "N-14"} for i in range(1, n + 1)],
        "b": [{"atom": i, "isotope": "N-15"} for i in range(1, n + 1)],
    }
    assert len(json.dumps(query)) < isotopes.MAX_BYTES and isotopes.Detail.model_validate(query)
    with pytest.raises(ValueError):
        _harmonic.solve(np.vstack([xyz, [n, 0, 0]]), np.append(m, m[0]), [h, h], "test")


@requires_xtb
@pytest.mark.parametrize("name", ["线性二氧化碳", "四水合"])
def test_real_electronic_jobs_then_offline_mass_only(service, name, monkeypatch, tmp_path):
    d = Desk(service, name)
    p, q = _job(d)
    _no_execution(monkeypatch)
    s = d.post(API + "source", q)
    linear = name == "线性二氧化碳"
    assert s["mode_count"] == (4 if linear else 33) and s["linear"] is linear
    before = _project_files(tmp_path)

    def replace(changes):
        return [
            {"atom": i, "isotope": changes[el]}
            for i, el in enumerate(s["elements"], 1)
            if el in changes
        ]

    a = replace({"C": "C-12", "H": "H-1", "Li": "Li-7"})
    b = replace({"C": "C-13", "H": "H-2", "Li": "Li-6", "O": "O-17"})
    view, mode = _comparison(d, q, a=a, b=b)
    assert view["a"]["masses_amu"] != s["masses_amu"] != view["b"]["masses_amu"]
    assert view["b"]["modes"][-1]["frequency_cm1"] < view["a"]["modes"][-1]["frequency_cm1"]
    for side in ("a", "b"):
        assert view[side]["negative_count"] == sum(m["frequency_cm1"] < 0 for m in view[side]["modes"])
        assert view[side]["uncertain_count"] == sum(m["uncertain"] for m in view[side]["modes"])
        d.post(API + "mode", dict(mode, side=side, mode_index=1))
    _check_numerics(_archive(d, mode, view))
    assert d.read() == p and _project_files(tmp_path) == before
