"""Offline site comparisons. The only CP2K outputs here are invented arithmetic fixtures."""

import csv
import io
import json
import math
import re
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from decimal import Decimal
from hashlib import sha256
from http.client import HTTPConnection
from xml.etree import ElementTree

import pytest

from molweave import __version__, force_records, workflow
from molweave.consent import Previews
from molweave.solid import _run
from molweave.storage import encode
from tests.core.test_forces import _reissue, _reissue_result
from tests.core.test_frame_energies import _run_job
from tests.core.test_frame_project import reject, snapshot, url
from tests.core.test_grid import TEST_OUTPUT
from tests.core.test_instances import request, server
from tests.core.test_report_check import inspect, original, unpack
from tests.core.test_workbench import submit
from tests.core.test_xrd import COS_120, HEXAGONAL

VIEW = "/site-energy/preview"
DOWNLOAD = "/site-energy/download"
REVOKE = "/site-energy/revoke"
# A and B have the same binary64 representation. Printed last digits must survive subtraction.
PRINTED = ("-100.330000000000001", "-100.330000000000000", "-70.00", "-30.25", "-30.23")


@pytest.fixture
def calculate(service, monkeypatch):
    c, boot = service
    source = next(e for e in boot["examples"] if e["name"] == "MgO(001) 与水的双面位点对照")
    assert not source.keys() & {"results", "selected_plan_id"}
    monkeypatch.setattr(workflow, "capabilities", lambda: {"cp2k": {"available": True}})
    monkeypatch.setattr(_run, "configuration", lambda **kw: (None, None))

    def execute(exe, data, work, deadline):
        payload = (work / "input.inp").read_bytes()
        name, sid = re.search(rb"PROJECT (mw_s(\d)_\w+)", payload).groups()
        raw = TEST_OUTPUT(payload.replace(name, name + b"a")).replace(name + b"a", name)
        return raw.replace(b"-8.000001", PRINTED[int(sid) - 1].encode()), b"", None

    monkeypatch.setattr(_run, "execute", execute)

    def run(plan="cp2k-pbe", edit=None):
        sample = deepcopy(source)
        sample.pop("description")
        sample["name"] += " private-marker"
        if edit:
            edit(sample["systems"])
        p = submit(c, "/api/projects", **sample)
        assert not p["results"] and not p["selected_plan_id"]
        p = submit(c, url(p) + "/select", plan_id=plan)
        assert not p["results"] and "surface_study" in next(x for x in p["plans"] if x["id"] == plan)
        return c, _run_job(c, p, "cp2k")

    return run


def _query(project, order="12345", offset=0):
    rows = project["results"][offset:]
    return {
        "updated_at": project["updated_at"],
        "plan_id": project["selected_plan_id"],
        "run_id": rows[0]["run_id"],
        "records": [
            {k: rows[int(i) - 1][k] for k in ("system_id", "input_sha256", "output_sha256")}
            for i in order
        ],
    }


def _preview(c, project, order="12345", offset=0):
    query = _query(project, order, offset)
    data = submit(c, url(project) + VIEW, **query)
    query["preview_id"] = data.pop("preview_id")
    assert data.pop("expires_in") == Previews.TTL
    return data, query


def _rows(files, name):
    return list(csv.DictReader(io.StringIO(files[name].decode("utf-8-sig"))))


def _archive(raw, view, *private):
    files = unpack(raw)
    assert all(word.encode() not in b"".join(files.values()) for word in private)
    assert all(key not in str(view) for key in ("coordinates", "xyz", "preview_id", "private-marker"))
    assert json.loads(files["site-energy.json"]) == view
    manifest = json.loads(files["manifest.json"])
    assert manifest["version"] == __version__ and manifest["kind"] == "site-energy"
    assert manifest["run_id"] == view["run_id"] and manifest["files"] == sorted(files)
    assert {"NOTICE", "LICENSE", "README.txt", "software/CITATION.cff"} <= files.keys()
    assert {f: sha256(data).hexdigest() for f, data in files.items() if f != "SHA256SUMS"} == {
        f: h for h, f in (line.split("  ") for line in files["SHA256SUMS"].decode().splitlines())
    }
    svg = files["comparison.svg"]
    ElementTree.fromstring(svg)
    assert b"kJ/mol" in svg and not any(w in svg for w in (b"<script", b"href=", b"foreignObject"))
    assert ("mapping.csv" in files) == bool(view["substrate"])
    if view["substrate"]:
        mapping = _rows(files, "mapping.csv")
        assert len(mapping) == 28
        for side in ("A", "B"):
            assert sorted(
                int(row["original_index_1based"]) for row in mapping if row["side"] == side
            ) == list(range(1, 15))
    for row, record in zip(_rows(files, "systems.csv"), view["records"], strict=True):
        assert row["energy_Eh"] == record["energy_printed"]
        assert row["output_sha256"] == record["output_sha256"]
        assert int(row["energy_line"]) == record["evidence_lines"]["energy"]
        assert row["max_atom_indices_1based"] == "1 2"
    rows = _rows(files, "differences.csv")
    assert rows[0]["per_cell_Eh"] == view["delta"]["exact_eh"]
    assert len(rows) == (5 if view["frozen"] else 1)
    if view["frozen"]:
        assert rows[-1]["per_cell_Eh"] == view["frozen"]["delta"]["exact_eh"]


@pytest.mark.parametrize("plan", ["cp2k-pbe", "cp2k-pbe-d3"])
def test_fixed_cell_from_example_signed_contrasts_and_independent_export(
    calculate, tmp_path, monkeypatch, plan
):
    c, p = calculate(plan)
    monkeypatch.setattr(_run, "execute", lambda *args: pytest.fail("review must not run an engine"))
    monkeypatch.setattr(
        _run, "configuration", lambda **kw: pytest.fail("review must not need an engine")
    )
    before = snapshot(tmp_path)
    for order in ("12", "123", "12345"):
        data, ticket = _preview(c, p, order)
        assert data["k_mesh"] == [5, 5, 1] and data["cell"] == [
            [4.24, 0, 0],
            [0, 4.24, 0],
            [0, 0, 22.4],
        ]
        assert data["cutoff_ry"] == 500 and data["rel_cutoff_ry"] == 60
        assert data["controls"] == {
            "run_type": "ENERGY_FORCE",
            "periodic": "XYZ",
            "qs": "GPW",
            "scheme": "MONKHORST-PACK",
            "eps_scf": 1e-7,
            "max_scf": 120,
            "algorithm": "STANDARD",
        }
        assert bool(data["dispersion"]) == plan.endswith("d3")
        assert data["method"] == ("PBE-D3" if plan.endswith("d3") else "PBE")
        assert [r["role"] for r in data["records"]] == ["A", "B", "S", "GA", "GB"][: len(order)]
        for i, r in enumerate(data["records"]):
            assert r["source_format"] == "poscar"
            assert r["source_sha256"] == sha256(p["systems"][i]["text"].encode()).hexdigest()
            assert r["energy_printed"] == PRINTED[i]
            assert r["max_force"] == 5e-9 and r["max_atoms"] == [1, 2]
            assert r["charge"] == 0 and r["multiplicity"] == 1 and r["scf_steps"] == 2
        assert data["records"][0]["energy_eh"] == data["records"][1]["energy_eh"]
        assert data["delta"] == {
            "eh": 1e-15,
            "exact_eh": "1E-15",
            "ev": 2.7211386245981e-14,
            "kj_mol": 2.62549964e-12,
        }
        assert bool(data["substrate"]) == (len(order) >= 3)
        assert bool(data["frozen"]) == (len(order) == 5)
        if data["substrate"]:
            assert data["substrate"]["atom_count"] == 8 and data["substrate"]["guest_count"] == 6
        if frozen := data["frozen"]:
            assert tuple(
                Decimal(frozen[k]["exact_eh"]) for k in ("a", "b", "guest_delta", "delta")
            ) == (
                Decimal("-0.080000000000001"),
                Decimal("-0.10"),
                Decimal("0.02"),
                Decimal("-0.019999999999999"),
            )
        response = c.post(url(p) + DOWNLOAD, json=ticket)
        assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
        assert response.headers["content-disposition"].endswith('"MolWeave-site-energy.zip"')
        _archive(
            response.content,
            data,
            p["id"],
            c.headers["X-MolWeave-Token"],
            ticket["preview_id"],
            "private-marker",
            "SYNTHETIC TEST ONLY",
            "Manual periodic example",
        )
        reject(c, url(p) + DOWNLOAD, ticket)
    other, _ = _preview(c, p, "21354")
    assert other["frozen"]["a"] == data["frozen"]["b"]
    for key in ("eh", "ev", "kj_mol"):
        assert other["delta"][key] == -data["delta"][key]
        for label in ("delta", "guest_delta"):
            assert other["frozen"][label][key] == -data["frozen"][label][key]
    assert snapshot(tmp_path) == before
    report = original(c, url(p))
    assert inspect(c, report)["counts"]["local_success"] == 5
    assert "site-energy" not in str(unpack(report).keys())


def _swap(s, index, i, j):
    lines = s[index]["text"].splitlines()
    lines[8 + i], lines[8 + j] = lines[8 + j], lines[8 + i]
    s[index]["text"] = "\n".join(lines) + "\n"


def test_reordered_identical_elements_use_matching_positions_not_original_row(calculate):
    def reorder(s):
        _swap(s, 0, 5, 9)  # oxide oxygen exchanged with the second water oxygen
        _swap(s, 4, 0, 1)

    c, p = calculate(edit=reorder)
    data, _ = _preview(c, p)
    assert data["substrate"]["a"] == {
        "substrate_indices": [1, 2, 3, 4, 5, 10, 7, 8],
        "guest_indices": [9, 6, 11, 12, 13, 14],
    }
    assert data["substrate"]["b"]["guest_indices"] == [10, 9, 11, 12, 13, 14]
    for order in ("12354", "124", "13", "451", "12314", "1234", "1"):
        reject(
            c,
            url(p) + VIEW,
            _query(p, order),
            422 if len(set(order)) != len(order) or len(order) in (1, 4) else 409,
        )


def test_precise_cell_and_guest_coordinates_even_if_log_would_round_equal(calculate):
    def change_guest(s):
        s[3]["text"] = s[3]["text"].replace("14.5600000000", "14.5600000001", 1)

    c, p = calculate(edit=change_guest)
    _preview(c, p, "123")
    reject(c, url(p) + VIEW, _query(p))

    def change_cell(s):
        s[1]["text"] = s[1]["text"].replace("4.24 0 0", "4.2400000001 0 0", 1)

    c, p = calculate(edit=change_cell)
    reject(c, url(p) + VIEW, _query(p, "12"))


def test_cross_project_run_and_one_time_consent(calculate, monkeypatch):
    c, p = calculate()
    _, q = _preview(c, p)
    _, foreign = calculate()
    reject(c, url(foreign) + DOWNLOAD, dict(_query(foreign), preview_id=q["preview_id"]))
    _, prior = _preview(c, p)
    now = _run_job(c, p, "cp2k")
    reject(c, url(now) + DOWNLOAD, prior)
    a, _ = _preview(c, now)
    b, _ = _preview(c, now, offset=5)
    assert a["run_id"] != b["run_id"]
    _, ticket = _preview(c, now)
    reject(c, url(now) + DOWNLOAD, dict(_query(now, "21354"), preview_id=ticket["preview_id"]))
    reject(c, url(now) + DOWNLOAD, ticket)
    _, expired = _preview(c, now)
    _, fresh = _preview(c, now)
    reject(c, url(now) + DOWNLOAD, expired)
    assert submit(c, url(now) + REVOKE, preview_id=fresh["preview_id"]) == {"revoked": True}
    reject(c, url(now) + DOWNLOAD, fresh)
    _, once = _preview(c, now)
    with ThreadPoolExecutor(max_workers=2) as pool:
        codes = list(pool.map(lambda _: c.post(url(now) + DOWNLOAD, json=once).status_code, range(2)))
    assert sorted(codes) == [200, 409]
    monkeypatch.setattr(Previews, "TTL", 0)
    _, old = _preview(c, now)
    reject(c, url(now) + DOWNLOAD, old)


def _bind(doc, p):
    plan = next(x for x in p["plans"] if x["id"] == p["selected_plan_id"])
    p["events"][-1]["force_bindings"] = {
        r["system_id"]: force_records.binding(p, plan, r) for r in p["results"]
    }
    doc.write_bytes(encode(p))


def _post(port, token, path, query, expected):
    conn = HTTPConnection("127.0.0.1", port, timeout=15)
    try:
        conn.request(
            "POST",
            path,
            json.dumps(query).encode(),
            {"Content-Type": "application/json", "X-MolWeave-Token": token},
        )
        response = conn.getresponse()
        assert response.status == expected
        return response.read()
    finally:
        conn.close()


def test_http_reopen_prior_project_and_revalidate_without_an_engine(calculate, tmp_path):
    _, project = calculate()
    folder = tmp_path / project["id"]
    doc = folder / "project.json"
    p = json.loads(doc.read_bytes())
    # Exercise old-schema binding with an explicitly synthetic result, never launch CP2K.
    p["version"] = "0.91.0"
    _bind(doc, p)
    before = snapshot(folder)
    view = url(p) + VIEW
    export = url(p) + DOWNLOAD
    with server(tmp_path, tmp_path / "first.log") as (_, port):
        token = request(port, "/api/bootstrap")["token"]
        q = _query(p)
        reverse = request(port, view, _query(p, "21354"), token)
        _post(port, token, view, _query(p, "12354"), 409)
        forward = request(port, view, q, token)
        assert forward["delta"]["eh"] == -reverse["delta"]["eh"]
        assert forward["project_version"] == "0.91.0"
        stale = forward.pop("preview_id")
    with server(tmp_path, tmp_path / "second.log") as (_, port):
        token = request(port, "/api/bootstrap")["token"]
        _post(port, token, export, dict(q, preview_id=stale), 409)
        again = request(port, view, q, token)
        ticket = again.pop("preview_id")
        assert again == forward
        again.pop("expires_in")
        _archive(
            _post(port, token, export, dict(q, preview_id=ticket), 200), again, ticket, token, p["id"]
        )
    assert snapshot(folder) == before


def test_reject_nonlocal_or_ambiguous_requests_and_unregistered_selections(calculate, tmp_path):
    c, p = calculate()
    path = url(p) + VIEW
    q = _query(p)
    for key, value in (("plan_id", "cp2k-pbe-d3"), ("run_id", "0" * 12), ("updated_at", "stale")):
        reject(c, path, dict(q, **{key: value}))
    for key, value, code in (
        ("input_sha256", "a" * 64, 409),
        ("output_sha256", "f" * 64, 409),
        ("system_id", "s0", 422),
        ("output_sha256", True, 422),
        ("energy_eh", 0, 422),
    ):
        other = deepcopy(q)
        other["records"][1][key] = value
        reject(c, path, other, code)
    reject(c, path, dict(q, text="x" * 5000), 413)
    reject(c, path + "?x=1", q, 422)
    assert (
        c.post(
            path,
            content='{"records":[],' + json.dumps(q)[1:],
            headers={"Content-Type": "application/json"},
        ).status_code
        == 422
    )
    for key, code in (("X-MolWeave-Token", 403), ("Origin", 403), ("Authorization", 422)):
        assert c.post(path, json=q, headers={key: "private-marker"}).status_code == code
    doc = tmp_path / p["id"] / "project.json"
    original = json.loads(doc.read_bytes())
    for change in (
        lambda p: p["events"][-1].pop("force_bindings"),
        lambda p: p["results"][0].update(status="failed"),
        lambda p: p["structures"][1].update(charge=1),
        lambda p: p["structures"][1].update(multiplicity=3),
        lambda p: p["structures"][0].update(pbc=[True, True, False]),
        lambda p: p["structures"][1]["atoms"].reverse(),
        lambda p: p["results"].reverse(),
        lambda p: p["files"].append(next(f for f in p["files"] if f["kind"] == "inp")),
        lambda p: next(f for f in p["files"] if f["kind"] == "log").update(bundle="0" * 12),
    ):
        altered = deepcopy(original)
        change(altered)
        doc.write_bytes(encode(altered))
        reject(c, path, q)


def test_changed_original_after_preview_and_rehashed_false_log_never_exported(calculate, tmp_path):
    c, project = calculate()
    folder = tmp_path / project["id"]
    doc = folder / "project.json"
    p = json.loads(doc.read_bytes())
    row = p["results"][0]
    name = row["job_label"] + ".out"
    entry = next(f for f in p["files"] if f["path"].endswith("/" + name))
    path = folder / "files" / entry["bundle"] / entry["path"]
    raw = path.read_bytes()
    _, ticket = _preview(c, p)
    path.write_bytes(raw + b"\n")
    reject(c, url(p) + DOWNLOAD, ticket)
    path.unlink()
    reject(c, url(p) + VIEW, _query(p))
    path.write_bytes(raw)
    reject(c, url(p) + DOWNLOAD, ticket)
    for needle, wrong in [
        (b"SCF run converged", b"SCF run NOT converged"),
        (b"GLOBAL| Project name mw_s1_pbe", b"GLOBAL| Project name mw_s2_pbe"),
        (b"K-Point grid 5 5 1", b"K-Point grid 5 5 2"),
        (b"Density cutoff [a.u.]: 250.0", b"Density cutoff [a.u.]: 240.0"),
        (b"eps_scf: 1.00E-07", b"eps_scf: 1.00E-04"),
        (b"FORCES| 1 ", b"FORCES| 2 "),
        (b"PBE:", b"BLYP:"),
        (b"-100.330000000000001", b"-123.400000000000001"),
    ]:
        assert needle in raw
        row["output_sha256"] = _reissue(folder, p, name, raw.replace(needle, wrong, 1))
        _reissue_result(folder, doc, p)
        _bind(doc, p)
        reject(c, url(p) + VIEW, _query(p))
    row["output_sha256"] = _reissue(folder, p, name, raw)
    original = row["energy_eh"]
    row["energy_eh"] = original + 1
    _reissue_result(folder, doc, p)
    _bind(doc, p)
    reject(c, url(p) + VIEW, _query(p))
    row["energy_eh"] = original
    _reissue_result(folder, doc, p)
    _bind(doc, p)
    _, fresh = _preview(c, p)
    row["output_sha256"] = _reissue(folder, p, name, raw + b"\n")
    _reissue_result(folder, doc, p)
    _bind(doc, p)
    reject(c, url(p) + DOWNLOAD, dict(_query(p), preview_id=fresh["preview_id"]))
    current, _ = _preview(c, p)
    assert current["delta"]["exact_eh"] == "1E-15"


def test_equivalent_positions_are_only_a_consistency_check(calculate):
    def identical(systems):
        systems[1]["text"] = systems[0]["text"]
        _swap(systems, 1, 1, 3)

    c, p = calculate(edit=identical)
    data, _ = _preview(c, p, "12")
    assert "元素与位置集合相同" in data["warnings"][0]
    assert data["delta"]["exact_eh"] == "1E-15"


def test_cif_replay_with_archived_trigonometric_basis(calculate, monkeypatch):
    # Different system math libraries may round cos(120°) to adjacent binary64 numbers.
    def two_cells(systems):
        del systems[2:]
        slab = HEXAGONAL.replace("5.21", "15.21").replace("Mg2", "O2")
        for i, system in enumerate(systems):
            water = f"O3 .5 .5 .{2 + i}0 1\nH1 .8 .5 .{2 + i}1 1\nH2 .5 .8 .{2 + i}1 1\n"
            system.update(name=f"模型 {i + 1}", format="cif", text=slab + water)

    cosine = math.cos

    def host(index):
        monkeypatch.setattr(
            math, "cos", lambda x: COS_120[index] if x == math.radians(120) else cosine(x)
        )

    host(0)
    c, p = calculate(edit=two_cells)
    data, ticket = _preview(c, p, "12")
    host(1)
    archive = c.post(url(p) + DOWNLOAD, json=ticket)
    assert archive.status_code == 200
    assert json.loads(unpack(archive.content)["site-energy.json"]) == data
    assert _preview(c, p, "12")[0] == data
