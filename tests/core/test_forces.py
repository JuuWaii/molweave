"""Single-point arrows use archived force components and matching input coordinates only."""

import csv
import io
import json
import math
import re
from copy import deepcopy
from hashlib import sha256
from xml.etree import ElementTree
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient

from molweave import __version__, workflow
from molweave.consent import Previews
from molweave.server import create_app
from molweave.solid import _run
from molweave.storage import encode
from molweave.visual.formats import read_xyz
from tests.core import test_frame_energies as points
from tests.core.test_batches import requires_xtb
from tests.core.test_frame_energies import _browser, _run_job
from tests.core.test_frame_project import reject, snapshot, url
from tests.core.test_grid import TEST_OUTPUT
from tests.core.test_sdf_group import selected as selected_group
from tests.core.test_workbench import glyme_project, start, submit
from tests.release.native import check_force_map
from tests.visual.test_structure import DIMER, PDB

simulated = points.simulated
VIEW = "/forces/preview"
DOWNLOAD = "/forces/download"
KEYS = ("engine", "run_id", "system_id", "plan_id", "input_sha256", "output_sha256")


def _args(p, i=0):
    return dict(updated_at=p["updated_at"], **{k: p["results"][i][k] for k in KEYS})


def _view(c, p, i=0):
    args = _args(p, i)
    view = submit(c, url(p) + VIEW, **args)
    assert view.pop("expires_in") == 600
    return view, dict(args, preview_id=view.pop("preview_id"))


def _package(c, p, i=0):
    data, args = _view(c, p, i)
    response = c.post(url(p) + DOWNLOAD, json=args)
    assert response.status_code == 200 and response.headers["Content-Disposition"].endswith(
        '"MolWeave-forces.zip"'
    )
    with ZipFile(io.BytesIO(response.content)) as z:
        assert z.testzip() is None
        files = {name: z.read(name) for name in z.namelist()}
    assert {
        "forces.json",
        "forces.csv",
        "structure.xyz",
        "README.txt",
        "forces.svg",
        "LICENSE",
        "NOTICE",
        "software/CITATION.cff",
    } <= files.keys()
    manifest = json.loads(files["manifest.json"])
    assert sorted(files) == manifest["files"]
    assert manifest["version"] == __version__ and manifest["kind"] == "atomic-forces"
    assert manifest["geometry_sha256"] == sha256(files["structure.xyz"]).hexdigest()
    assert manifest["source"] == data["source"]
    assert {k: sha256(v).hexdigest() for k, v in files.items() if k != "SHA256SUMS"} == {
        name: h for h, name in (line.split("  ") for line in files["SHA256SUMS"].decode().splitlines())
    }
    for secret in (
        args["preview_id"],
        p["id"],
        "private-marker",
        c.headers["X-MolWeave-Token"],
        "SYNTHETIC TEST ONLY",
    ):
        assert all(secret.encode() not in v for v in files.values())
    assert data == json.loads(files["forces.json"])
    frame = read_xyz(files["structure.xyz"].decode("ascii"))
    assert frame.cell == data["cell"] and frame.pbc == [data["periodic"]] * 3
    rows = csv.DictReader(io.StringIO(files["forces.csv"].decode("utf-8-sig")))
    assert rows.fieldnames == ["index", "element", "x", "y", "z", "fx", "fy", "fz", "norm"]
    for row, atom, site in zip(rows, data["atoms"], frame.atoms, strict=True):
        assert row["element"] == atom["element"] == site["element"]
        assert atom["index"] == int(row["index"])
        assert [float(row[k]) for k in "xyz"] == atom["xyz"] == [site[k] for k in "xyz"]
        assert [float(row["f" + k]) for k in "xyz"] == atom["force"]
        assert float(row["norm"]) == math.hypot(*atom["force"]) == atom["norm"]
    svg = files["forces.svg"]
    assert all(token not in svg for token in (b"href=", b"<script", b"<!DOCTYPE", b"foreignObject"))
    assert args["output_sha256"].encode() in svg
    image = ElementTree.fromstring(svg)
    assert len(image.findall(".//*[@data-atom]")) == 4 * len(data["atoms"])
    return data, image


@pytest.fixture
def crystal(monkeypatch):
    """Only substitute the CP2K process. Start from the real single-point deck."""
    monkeypatch.setattr(workflow, "capabilities", lambda: {"cp2k": {"available": True}})
    monkeypatch.setattr(_run, "configuration", lambda **kw: (None, None))

    def execute(exe, data, work, deadline):
        payload = (work / "input.inp").read_bytes()
        name = re.search(rb"PROJECT (\w+)", payload)[1]
        result = TEST_OUTPUT(payload.replace(name, name + b"a")).replace(name + b"a", name)
        return result, b"", None

    monkeypatch.setattr(_run, "execute", execute)


def _silicon(service, plan="cp2k-pbe"):
    c, _, p = start(service, "poscar", plan)
    return c, _run_job(c, p, "cp2k")


@pytest.mark.parametrize("plan", ["cp2k-pbe", "cp2k-pbe-d3"])
def test_periodic_result_units_ties_and_read_only(service, crystal, tmp_path, plan):
    c, p = _silicon(service, plan)
    before = snapshot(tmp_path)
    view, image = _package(c, p)
    assert snapshot(tmp_path) == before
    assert view["max_atoms"] == [1, 2] and view["max_force"] == 5e-9
    assert view["net_force"] == [0.0] * 3 and view["net_norm"] == 0.0
    assert view["atoms"][0]["force"] == [3e-9, 4e-9, 0]
    assert view["atoms"][1]["force"] == [-3e-9, -4e-9, 0]
    assert view["periodic"] and view["cell"] == p["structures"][0]["cell"]
    assert view["source"]["version"] == "2025.1" and view["source"]["plan_id"] == plan
    assert view["source"]["method"] == p["results"][0]["method"]
    assert [a["index"] for a in view["atoms"]] == list(range(1, 9))
    assert not image.findall(".//*[@data-arrow='1']")  # tiny values retained only as numbers


def test_same_run_two_systems_no_interchange_or_combined_disclosure(service, crystal):
    c, state = service
    example = next(e for e in state["examples"] if e["systems"][0]["format"] == "poscar")
    s = example["systems"][0]
    altered = s["text"].replace("5.43", "5.47")
    assert s["text"] != altered
    p = submit(
        c,
        "/api/projects",
        name="private-marker",
        direction=example["direction"],
        systems=[s, dict(s, text="private-marker\n" + altered.split("\n", 1)[1])],
    )
    p = submit(c, url(p) + "/select", plan_id="cp2k-pbe")
    p = _run_job(c, p, "cp2k")
    a, b = p["results"]
    assert a["run_id"] == b["run_id"] and a["input_sha256"] != b["input_sha256"]
    for i in (0, 1):
        view, _ = _package(c, p, i)
        assert view["source"]["system_id"] == "s" + str(i + 1)
        assert view["cell"] == p["structures"][i]["cell"]
    _, q = _view(c, p)
    reject(c, url(p) + VIEW, dict(_args(p), system_id="s2"))
    reject(c, url(p) + DOWNLOAD, dict(_args(p, 1), preview_id=q["preview_id"]))


def test_xtb_negative_gradient_linear_map_and_read_only(service, simulated, tmp_path):
    c, _, p = glyme_project(service)
    # Sign, direction, invisible axial component, non-zero resultant, and scale.
    simulated["gradient"] = [[-0.03, 0.04, 0], [-0.015, 0.02, 0], [0, 0, -0.02]] + [[0.0] * 3] * 21
    p = _run_job(c, p)
    before = snapshot(tmp_path)
    data, image = _package(c, p)
    assert snapshot(tmp_path) == before
    assert data["max_atoms"] == [1] and data["max_force"] == 0.05
    assert data["net_force"] == [0.045, -0.06, 0.02]
    assert data["net_norm"] == math.hypot(0.045, -0.06, 0.02)
    assert not data["periodic"] and data["cell"] == []
    assert data["atoms"][0]["force"] == [0.03, -0.04, 0.0]
    assert data["source"]["raw_sha256"] == p["results"][0]["raw_sha256"]
    xy, xz, yz, oblique = image.findall("./{*}g[@transform]")

    def delta(group, i):
        arrow = group.find(f".//*[@data-arrow='{i}']")
        tail = arrow.find("{*}line")
        head = arrow.find("{*}polygon").get("points").split()[0].split(",")
        return [float(x) - float(tail.get(k)) for x, k in zip(head, ("x1", "y1"), strict=True)]

    assert delta(xy, 1) == pytest.approx([32.4, 43.2], abs=1e-6)
    assert delta(xy, 2) == pytest.approx([16.2, 21.6], abs=1e-6)
    assert xy.find(".//*[@data-arrow='3']") is None
    assert delta(xz, 3) == pytest.approx([0, -21.6], abs=1e-6)
    assert delta(yz, 1) == pytest.approx([-43.2, 0], abs=1e-6)
    assert delta(oblique, 1) == pytest.approx(
        [0.07 * 1080 / math.sqrt(2), 0.01 * 1080 / math.sqrt(6)], abs=1.1e-6
    )


@pytest.mark.parametrize("smiles", ["CCCC", "CCO"])
def test_stored_smiles_no_new_coordinate_generation(service, simulated, smiles, monkeypatch):
    from molweave.visual import prepare

    c, _ = service
    p = submit(
        c,
        "/api/projects",
        name="private-marker",
        direction="气相 GFN2-xTB 单点",
        systems=[
            {
                "name": "private-marker",
                "format": "smiles",
                "text": smiles,
                "charge": 0,
                "multiplicity": 1,
            }
        ],
    )
    p = submit(c, url(p) + "/select", plan_id="xtb-gfn2")
    p = _run_job(c, p)
    monkeypatch.setattr(prepare, "_smiles", lambda *args: pytest.fail("no new embedding"))
    view, _ = _package(c, p)
    assert view["max_force"] == 0 and view["max_atoms"] == list(range(1, len(view["atoms"]) + 1))


def test_scope_request_revision_and_expiry(service, crystal, monkeypatch):
    c, p = _silicon(service)
    _, q = _view(c, p)
    for key, value in [
        ("system_id", "s2"),
        ("updated_at", "old"),
        ("run_id", "1" * 12),
        ("plan_id", "cp2k-pbe-d3"),
        ("engine", "xtb"),
        ("input_sha256", "2" * 64),
        ("output_sha256", "0" * 64),
    ]:
        reject(c, url(p) + DOWNLOAD, q | {key: value})
    for key, value in [
        ("run_id", True),
        ("path", "private-marker"),
        ("xyz", []),
        ("force", []),
        ("engine", "import"),
        ("plan_id", "xtb-alpb"),
        ("system_id", "../s1"),
    ]:
        reject(c, url(p) + VIEW, _args(p) | {key: value}, 422)
    reject(c, url(p) + VIEW, {"x": "x" * 5000}, 413)
    reject(c, url(p) + VIEW + "?xyz=1", _args(p), 422)
    raw = json.dumps(_args(p))
    assert (
        c.post(
            url(p) + VIEW,
            content='{"engine":"xtb",' + raw[1:],
            headers={"Content-Type": "application/json"},
        ).status_code
        == 422
    )
    for k, status in (("X-MolWeave-Token", 403), ("Origin", 403), ("Authorization", 422)):
        assert c.post(url(p) + VIEW, json=_args(p), headers={k: "private-marker"}).status_code == status
    _, other = _silicon(service)
    reject(c, url(other) + DOWNLOAD, dict(_args(other), preview_id=q["preview_id"]))
    p2 = _run_job(c, p, "cp2k")
    reject(c, url(p) + DOWNLOAD, q)
    _, first = _view(c, p2)
    reject(c, url(p) + DOWNLOAD, dict(_args(p2, 1), preview_id=first["preview_id"]))
    monkeypatch.setattr(Previews, "TTL", 0)
    _, expired = _view_allow_zero(c, p2)
    reject(c, url(p) + DOWNLOAD, expired)


def _view_allow_zero(c, p):
    args = _args(p)
    result = submit(c, url(p) + VIEW, **args)
    return result, dict(args, preview_id=result["preview_id"])


@pytest.mark.parametrize("engine", ["xtb", "cp2k"])
def test_missing_files_wrong_order_wrong_status_and_old_manifests(
    service, simulated, crystal, tmp_path, engine, monkeypatch
):
    monkeypatch.setattr(workflow, "capabilities", lambda: {engine: {"available": True}})
    if engine == "xtb":
        c, _, selected = glyme_project(service)
        p = _run_job(c, selected)
    else:
        c, p = _silicon(service)
    folder = tmp_path / p["id"]
    doc = folder / "project.json"
    finished = json.loads(doc.read_bytes())
    data, q = _view(c, p)
    # v0.49 materializes an additional local receipt. Removal cannot downgrade a current project.
    older = deepcopy(finished)
    older["events"][-1].pop("force_bindings")
    doc.write_bytes(encode(older))
    reject(c, url(p) + VIEW, _args(p))
    doc.write_bytes(encode(dict(older, version="0.999.0")))
    reject(c, url(p) + VIEW, _args(p))
    older["version"] = "0.48.0"
    doc.write_bytes(encode(older))
    legacy, legacy_args = _view(c, p)
    assert data["atoms"] == legacy["atoms"] and legacy["source"]["project_version"] == "0.48.0"
    reject(c, url(p) + DOWNLOAD, q)
    for f in older["files"]:
        if not (
            "/output/" in f["path"]
            or f["path"].endswith((".inp", ".xyz", "-job.json", "-atoms.csv", "-original.poscar"))
        ):
            continue
        file = folder / "files" / f["bundle"] / f["path"]
        original = file.read_bytes()
        file.write_bytes(bytes([original[0] ^ 1]) + original[1:])
        reject(c, url(p) + DOWNLOAD, legacy_args)
        file.write_bytes(original)
    for section, k, v in [
        ("systems", "text", "private-marker"),
        ("structures", "charge", 4),
        ("structures", "multiplicity", 3),
        ("structures", "atoms", older["structures"][0]["atoms"][::-1]),
        ("results", "force_vectors_au", [[0.0] * 3]),
        ("results", "status", "failed"),
        ("results", "source", "import"),
        ("results", "engine", "xtb-relax"),
        ("results", "method", "private-marker"),
        ("events", "action", "import"),
        ("events", "statuses", ["partial"]),
    ]:
        bad = deepcopy(older)
        bad[section][-1][k] = v
        doc.write_bytes(encode(bad))
        reject(c, url(p) + DOWNLOAD, legacy_args)
    doc.write_bytes(encode(older))
    assert _package(c, p)[0] == legacy


@requires_xtb
@pytest.mark.parametrize(
    "fmt, text, fragments", [("xyz", DIMER, [[1, 2, 3], [4, 5, 6]]), ("pdb", PDB, [])]
)
def test_cluster_uses_row_order_even_when_serial_ids_have_gaps(service, fmt, text, fragments):
    c, _ = service
    system = {
        "format": fmt,
        "text": text,
        "name": "water",
        "charge": 0,
        "multiplicity": 1,
        "fragments": fragments,
    }
    p = submit(
        c,
        "/api/projects",
        name="private-marker",
        direction="气相 GFN2-xTB 单点",
        systems=[system],
    )
    p = _run_job(c, submit(c, url(p) + "/select", plan_id="xtb-gfn2"))
    view, _ = _package(c, p)
    coords = p["structures"][0]["atoms"]
    assert [a["index"] for a in view["atoms"]] == list(range(1, len(coords) + 1))
    assert [a["element"] for a in view["atoms"]] == ["O", "H", "H"] * (2 if fragments else 1)
    assert [a["xyz"] for a in view["atoms"]] == [[a[k] for k in "xyz"] for a in coords]
    assert [a["force"] for a in view["atoms"]] == [
        [-v for v in grad] for grad in p["results"][0]["gradient_eh_bohr"]
    ]


def test_original_frame_child_still_checks_its_point_receipt(service, simulated, tmp_path):
    c, _ = service
    _, parent = selected_group(c)
    child = _run_job(c, points._prepare(c, parent, 2))
    view, _ = _package(c, child)
    assert view["source"]["input_sha256"] == child["results"][0]["input_sha256"]
    doc = tmp_path / child["id"] / "project.json"
    altered = json.loads(doc.read_bytes())
    altered["events"][-1]["point_binding"] = "f" * 64
    doc.write_bytes(encode(altered))
    reject(c, url(child) + VIEW, _args(child))


@requires_xtb
def test_real_24_atom_force_check_and_restart_without_engine(service, tmp_path, monkeypatch):
    c, state = service
    c, _, selected = glyme_project(service)
    p = _run_job(c, selected)
    data = check_force_map(_browser(c, state), p)
    assert data["max_atoms"] == [2]
    monkeypatch.delenv("MOLWEAVE_XTB_PYTHON")
    with TestClient(
        create_app(tmp_path), base_url="http://127.0.0.1:8765", client=("127.0.0.1", 4011)
    ) as restarted:
        state = restarted.get("/api/bootstrap").json()
        assert not state["capabilities"]["xtb"]["available"]
        restarted.headers["X-MolWeave-Token"] = state["token"]
        assert check_force_map(_browser(restarted, state), p) == data


def _reissue(folder, p, name, content):
    (entry,) = (f for f in p["files"] if f["path"].endswith("/" + name))
    raw = folder / "files" / entry["bundle"] / entry["path"]
    raw.write_bytes(content)
    entry.update(sha256=sha256(content).hexdigest(), size=len(content))
    return entry["sha256"]


def _legacy(tmp_path, p):
    folder = tmp_path / p["id"]
    doc = folder / "project.json"
    old = json.loads(doc.read_bytes())
    old.update(version="0.48.0")
    del old["events"][-1]["force_bindings"]
    doc.write_bytes(encode(old))
    return folder, doc, old


def _reissue_result(folder, doc, p):
    row = p["results"][0]
    record = {k: v for k, v in row.items() if k not in {"source", "run_id", "recorded_at", "plan_id"}}
    _reissue(folder, p, row["job_label"] + "-result.json", encode(record) + b"\n")
    doc.write_bytes(encode(p))


def test_crystal_reconstructs_from_coordinates_and_controls_even_when_rehashed(
    service, crystal, tmp_path
):
    c, p = _silicon(service)
    folder, doc, p = _legacy(tmp_path, p)
    _, ticket = _view(c, p)
    row = p["results"][0]
    log_name = row["job_label"] + ".out"
    entry = next(f for f in p["files"] if f["path"].endswith("/" + log_name))
    log = (folder / "files" / entry["bundle"] / entry["path"]).read_bytes()
    for needle, wrong in [
        (b"1 1 Si 14 0.000000", b"1 1 Si 14 0.010000"),
        (b"1 1 Si 14 ", b"1 1 C 6 "),
        (b"5.430 0.000 0.000", b"5.431 0.000 0.000"),
        (b"SCF run converged", b"SCF run NOT converged"),
        (b"GLOBAL| Project name mw_s1_pbe", b"GLOBAL| Project name mw_s2_pbe"),
        (b"K-Point grid 4 4 4", b"K-Point grid 4 4 5"),
        (b"eps_scf: 1.00E-07", b"eps_scf: 1.00E-04"),
        (b"FORCES| 1 ", b"FORCES| 2 "),
        (b"3.00000000E-09", b"-3.00000000E-09"),
        (b"PBE:", b"BLYP:"),
        (b"FORCES| Sum 0.00000000E+00", b"FORCES| Sum 0.04000000E+00"),
    ]:
        assert needle in log
        row["output_sha256"] = _reissue(folder, p, log_name, log.replace(needle, wrong, 1))
        _reissue_result(folder, doc, p)
        reject(c, url(p) + VIEW, _args(p))
    # Complete consistent replacement, same user-visible date. Old ticket must fail.
    row["output_sha256"] = _reissue(
        folder, p, log_name, log.replace(b"SYNTHETIC TEST ONLY", b"private-marker")
    )
    _reissue_result(folder, doc, p)
    reject(c, url(p) + DOWNLOAD, dict(_args(p), preview_id=ticket["preview_id"]))
    _package(c, p)


def test_xtb_raw_sign_and_atomic_order_rechecked_even_if_result_matches_manifest(
    service, simulated, tmp_path
):
    c, _, selected = glyme_project(service)
    simulated["gradient"] = [[0.001, -0.02, 0.03]] + [[0.0] * 3] * 23
    p = _run_job(c, selected)
    folder, doc, old = _legacy(tmp_path, p)
    view, _ = _view(c, old)
    for key, value in [
        ("force_vectors_au", simulated["gradient"]),
        ("gradient_eh_bohr", simulated["gradient"][::-1]),
        ("medium", "water"),
        ("converged", False),
        ("charge", 0),
        ("frame_index", 1),
        ("energy_eh", math.nextafter(view["energy_eh"], 0)),
    ]:
        bad = deepcopy(old)
        result = bad["results"][0]
        result[key] = value
        _reissue_result(folder, doc, bad)
        reject(c, url(p) + VIEW, _args(p))


def test_script_is_a_constant_data_only_reader(service, simulated, crystal, monkeypatch):
    c, p = _silicon(service)

    def script(p):
        _, q = _view(c, p)
        with ZipFile(io.BytesIO(c.post(url(p) + DOWNLOAD, json=q).content)) as z:
            return z.read("view-forces.tcl")

    content = script(p)
    monkeypatch.setattr(workflow, "capabilities", lambda: {"xtb": {"available": True}})
    assert content == script(_run_job(c, glyme_project(service)[2]))
    assert content.isascii() and b"forces.csv" in content and b"[open $path rb]" in content
    assert not re.search(rb"\b(eval|exec|source|subst|socket|load|package|fileevent|puts)\b", content)
