"""Two independent local batches, backed solely by generated text. Never launch CP2K."""

import json
import threading
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal, localcontext
from hashlib import sha256
from xml.etree import ElementTree

import pytest

from molweave import __version__, site_energy, site_grid_compare_files
from molweave.consent import Previews
from molweave.sdf_group import fingerprint
from molweave.solid import _process
from tests.core import test_site_energy as site
from tests.core import test_site_grid as grid
from tests.core import test_site_grid_local as local
from tests.core.test_frame_project import reject, snapshot
from tests.core.test_instances import request, server
from tests.core.test_report_check import unpack
from tests.core.test_workbench import submit
from tests.solid.site_grid_fixture import ENERGIES

calculate = site.calculate
engine = local.engine
PBE, D3 = "cp2k-pbe", "cp2k-pbe-d3"
# Independent shifts in the second system: a tiny difference, both signs and zero.
SHIFT = {"a": "1e-16", "b": "-0.0004", "c": "0", "d": "0.0002"}


def _shift(folder, raw, cancelled):
    if folder.endswith("s2"):
        key = folder[1]
        original = ENERGIES[key][1]
        changed = Decimal(original) + Decimal(SHIFT[key])
        raw = raw.replace(original.encode(), str(changed).encode())
    return raw, b"", ""


def _projects(calculate, engine, order="12", *, edit=None, shifted=True):
    c, left = calculate(PBE)
    _, right = calculate(D3, edit=edit)
    _, q = local._run_local(c, left, order)
    engine.fault = _shift if shifted else None
    _, r = local._run_local(c, right, order)
    engine.fault = None
    return c, left, right, q, r


def _options(c, left, right, q):
    path = grid._route(left)
    result = submit(c, path + "result", **q)
    base = dict(q, other_project_id=right["id"], receipt_sha256=result["receipt_sha256"])
    options = submit(c, path + "compare-options", **base)
    assert set(options) == {"other_project_id", "plan_id", "revision_sha256", "batches"}
    assert options["other_project_id"] == right["id"]
    assert options["plan_id"] == right["selected_plan_id"]
    assert all(set(b) == {"created_at", "systems", "batch_sha256", "id"} for b in options["batches"])
    return base, options, result


def _query(c, left, right, q, r):
    base, options, _ = _options(c, left, right, q)
    assert any(b["id"] == r["site_grid_run_id"] for b in options["batches"])
    return dict(
        base, revision_sha256=options["revision_sha256"], other_grid_run_id=r["site_grid_run_id"]
    )


def _preview(c, path, q):
    data = submit(c, path + "compare", **q)
    assert data.pop("expires_in") == Previews.TTL
    ticket = dict(q, consent=True, preview_id=data.pop("preview_id"))
    assert data["receipt_sha256"] == fingerprint(
        {k: v for k, v in data.items() if k != "receipt_sha256"}
    )
    return data, ticket


def _check_values(data, sign):
    assert data["schema"] == "site-grid-compare-v1" and data["version"] == __version__
    assert list(data["methods"]) == ["pbe", "d3"]
    assert data["kj_mol_per_eh"] == "2625.49964"
    assert data["settings"]["k_mesh"] == [5, 5, 1]
    assert data["settings"]["cp2k_version"] == "2025.1"
    assert data["settings"]["controls"]["eps_scf"] == 1e-7
    assert data["settings"]["basis"] == "DZVP-MOLOPT-SR-GTH / GTH-PBE"
    for key, plan in (("pbe", PBE), ("d3", D3)):
        m = data["methods"][key]
        assert m["plan_id"] == plan and len(m["points"]) == 8
        assert m["systems"] == (["s1", "s2"] if sign > 0 else ["s2", "s1"])
    keys = [(r["key"], r["cutoff_ry"], r["rel_cutoff_ry"]) for r in data["rows"]]
    assert keys == [("a", 500, 60), ("b", 750, 60), ("c", 500, 85), ("d", 750, 85)]
    for r in data["rows"]:
        k = r["key"]
        x, y = map(Decimal, ENERGIES[k])
        pbe = sign * (y - x)
        delta = sign * Decimal(SHIFT[k])
        for field, expected in (
            ("pbe", pbe),
            ("d3", pbe + delta),
            ("delta", delta),
            ("vs_base", delta - sign * Decimal(SHIFT["a"])),
        ):
            assert Decimal(r[field]["exact_eh"]) == expected
            assert r[field]["kj_mol"] == float(expected * Decimal("2625.49964"))
    assert [(v["from"], v["to"]) for v in data["changes"]] == [
        ("a", "b"),
        ("a", "c"),
        ("b", "d"),
        ("c", "d"),
        ("a", "d"),
    ]
    for edge in data["changes"]:
        assert Decimal(edge["change"]["exact_eh"]) == sign * (
            Decimal(SHIFT[edge["to"]]) - Decimal(SHIFT[edge["from"]])
        )


def _archive(raw, data, *private):
    files = unpack(raw)
    assert all(
        s.encode() not in b"".join(files.values())
        for s in (*private, "private-marker", "preview_id", "BEGIN COORD", "&COORD", "ENERGY|")
    )
    assert {"LICENSE", "NOTICE", "software/CITATION.cff", "README.txt"} <= files.keys()
    assert json.loads(files["comparison.json"]) == data
    manifest = json.loads(files["manifest.json"])
    assert manifest["kind"] == "site-grid-compare" and manifest["files"] == sorted(files)
    assert manifest["receipt_sha256"] == data["receipt_sha256"]
    assert {k: sha256(v).hexdigest() for k, v in files.items() if k != "SHA256SUMS"} == {
        name: h for h, name in (line.split("  ") for line in files["SHA256SUMS"].decode().splitlines())
    }
    points = [p for m in data["methods"].values() for p in m["points"]]
    for row, point in zip(site._rows(files, "points.csv"), points, strict=True):
        assert row["folder"] == point["folder"] and row["role"] == point["role"]
        assert row["energy_Eh"] == point["energy_printed"]
        assert row["input_sha256"] == point["input_sha256"]
        assert row["output_sha256"] == point["output_sha256"]
        for k in ("energy", "forces", "scf"):
            assert int(row[k + "_line" if k != "scf" else "SCF_line"]) == point["evidence_lines"][k]
    for row, r in zip(site._rows(files, "levels.csv"), data["rows"], strict=True):
        assert row["grid"] == r["key"] and row["delta_Eh"] == r["delta"]["exact_eh"]
        assert Decimal(row["delta_kJ_mol"]) == Decimal(row["delta_Eh"]) * Decimal("2625.49964")
        assert row["delta_minus_a_Eh"] == r["vs_base"]["exact_eh"]
    for row, change in zip(site._rows(files, "changes.csv"), data["changes"], strict=True):
        assert row["change_Eh"] == change["change"]["exact_eh"]
    svg = files["comparison.svg"]
    assert all(
        marker not in svg for marker in (b"href", b"script", b"foreignObject", b"NaN", b"Infinity")
    )
    assert b"kJ/mol" in svg and data["receipt_sha256"].encode() in svg
    return [Decimal(n.get("cx")) for n in ElementTree.fromstring(svg).findall("{*}g/{*}circle")]


def test_signed_same_level_only_order_independent_exact_exports_and_no_engine(
    calculate, engine, tmp_path, monkeypatch
):
    c, p, d, q, r = _projects(calculate, engine)
    for name in ("configuration", "execute"):
        monkeypatch.setattr(_process, name, lambda *a, **kw: pytest.fail("offline reads only"))
    before = snapshot(tmp_path)
    path = grid._route(p)
    selection = _query(c, p, d, q, r)
    data, ticket = _preview(c, path, selection)
    _check_values(data, 1)
    other, _ = _preview(c, grid._route(d), _query(c, d, p, r, q))
    assert data == other
    response = c.post(path + "compare-download", json=ticket)
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert 'filename="MolWeave-site-grid-compare.zip"' in response.headers["content-disposition"]
    assert _archive(response.content, data, p["id"], d["id"], str(tmp_path)) == [
        624,
        189,
        624,
        Decimal("841.5"),
    ]
    reject(c, path + "compare-download", ticket)
    assert snapshot(tmp_path) == before and len(engine.folders) == 16


def test_reverse_both_or_refuse_one_and_keep_original_receipt(calculate, engine):
    c, p, d, q, r = _projects(calculate, engine, "21")
    path = grid._route(p)
    _, other = local._run_local(c, d, "12")
    base, options, result = _options(c, p, d, q)
    assert [v["id"] for v in options["batches"]] == [other["site_grid_run_id"], r["site_grid_run_id"]]
    sel = dict(
        base, revision_sha256=options["revision_sha256"], other_grid_run_id=r["site_grid_run_id"]
    )
    issue = c.post(path + "compare", json=dict(sel, other_grid_run_id=other["site_grid_run_id"]))
    assert issue.status_code == 409 and "方向相反" in issue.text
    data, ticket = _preview(c, path, sel)
    _check_values(data, -1)
    assert _archive(c.post(path + "compare-download", json=ticket).content, data) == [
        624,
        1059,
        624,
        Decimal("406.5"),
    ]
    # Independent single-method grant is neither consumed nor broadened by comparison.
    assert c.post(path + "review", json=local._ticket(q, result)).status_code == 200


def test_roles_follow_original_geometry_not_the_project_local_number(calculate, engine):
    def renumber(systems):
        systems[0], systems[1] = systems[1], systems[0]

    c, p = calculate()
    _, d = calculate(D3, edit=renumber)
    _, q = local._run_local(c, p)
    _, wrong = local._run_local(c, d)
    _, right = local._run_local(c, d, "21")
    path = grid._route(p)
    rejected = c.post(path + "compare", json=_query(c, p, d, q, wrong))
    assert rejected.status_code == 409 and "方向相反" in rejected.text
    view, _ = _preview(c, path, _query(c, p, d, q, right))
    assert view["methods"]["pbe"]["systems"] == ["s1", "s2"]
    assert view["methods"]["d3"]["systems"] == ["s2", "s1"]
    for row in view["rows"]:
        a, b = map(Decimal, ENERGIES[row["key"]])
        assert Decimal(row["delta"]["exact_eh"]) == 2 * (a - b)


def test_same_values_zero_span_and_tiny_negative_axis(calculate, engine):
    c, p, d, q, r = _projects(calculate, engine, shifted=False)
    path = grid._route(p)
    data, ticket = _preview(c, path, _query(c, p, d, q, r))
    assert all(Decimal(row["delta"]["exact_eh"]) == 0 for row in data["rows"])
    assert _archive(c.post(path + "compare-download", json=ticket).content, data) == [624] * 4
    with localcontext() as ctx:
        ctx.prec = site_energy.ENERGY_PRECISION
        for row in data["rows"]:
            row["delta"] = site_energy.energy_units(Decimal("-1e-306"))
        svg = site_grid_compare_files._svg(data)
    assert b"-2.62550E-303" in svg
    assert [Decimal(n.get("cx")) for n in ElementTree.fromstring(svg).findall("{*}g/{*}circle")] == [
        189
    ] * 4


def test_options_only_successful_opposite_batches_and_precise_failures(calculate, engine):
    c, p = calculate()
    _, d = calculate(D3)
    _, same = calculate(PBE)
    _, q = local._run_local(c, p)
    path = grid._route(p)
    base, options, _ = _options(c, p, d, q)
    assert not options["batches"]
    engine.fault = lambda folder, raw, cancelled: (raw if folder[1] == "a" else raw[:80], b"", "")
    _, failed = local._run_local(c, d, status="failed")
    missing = dict(
        base, revision_sha256=options["revision_sha256"], other_grid_run_id=failed["site_grid_run_id"]
    )
    reject(c, path + "compare", missing)
    current = submit(c, path + "compare-options", **base)
    assert current["batches"] == [] and current["revision_sha256"] != options["revision_sha256"]
    reject(c, path + "compare", dict(missing, revision_sha256=current["revision_sha256"]))
    for other in (p["id"], same["id"], "f" * 32):
        reject(c, path + "compare-options", dict(base, other_project_id=other))
    reject(c, path + "compare-options", dict(base, receipt_sha256="f" * 64))
    engine.fault = None
    _, success = local._run_local(c, d)
    new = _query(c, p, d, q, success)
    assert len(submit(c, path + "compare-options", **base)["batches"]) == 1
    for patch in (
        {"other_grid_run_id": failed["site_grid_run_id"]},
        {"revision_sha256": options["revision_sha256"]},
        {"run_id": "0" * 12},
        {"records": base["records"][::-1]},
        {"updated_at": "changed"},
    ):
        reject(c, path + "compare", dict(new, **patch))
    _preview(c, path, new)


@pytest.mark.parametrize("mismatch", ["cell", "position", "data", "mesh"])
def test_exact_cell_coordinates_data_and_logged_mesh_contract(calculate, engine, mismatch):
    def edit(systems):
        if mismatch == "cell":
            for s in systems:
                s["text"] = s["text"].replace("4.24 0 0", "4.240000000001 0 0", 1)
        if mismatch == "position":
            for i in (0, 3):
                systems[i]["text"] = systems[i]["text"].replace("14.5600000000", "14.560000000001", 1)

    c, p = calculate()
    _, d = calculate(D3, edit=edit)
    _, q = local._run_local(c, p)
    if mismatch == "data":
        (engine.data / "BASIS_MOLOPT").write_bytes(b"different-data")
    if mismatch == "mesh":
        engine.fault = lambda folder, raw, cancelled: (
            raw.replace(b" -40 39 Points: 80", b" -41 40 Points: 82"),
            b"",
            "",
        )
    _, r = local._run_local(c, d)
    selection = _query(c, p, d, q, r)
    issue = c.post(grid._route(p) + "compare", json=selection)
    assert issue.status_code == 409
    assert {"cell": "晶格", "position": "坐标", "data": "赝势", "mesh": "网格尺寸"}[
        mismatch
    ] in issue.text


def test_exact_permissions_revisions_and_multiple_tabs(calculate, engine, tmp_path, monkeypatch):
    c, p, d, q, r = _projects(calculate, engine)
    path = grid._route(p)
    base, idx, single = _options(c, p, d, q)
    sel = dict(base, revision_sha256=idx["revision_sha256"], other_grid_run_id=r["site_grid_run_id"])
    save = path + "compare-download"
    for bad in (
        {"other_project_id": "../"},
        {"other_grid_run_id": "abc"},
        {"records": [*q["records"]] * 2},
        {"energy": "fake"},
        {"command": "forbidden"},
        {"preview_id": single["preview_id"]},
    ):
        reject(c, path + "compare", dict(sel, **bad), 422)
    assert c.post(path + "compare", json=sel, headers={"X-MolWeave-Token": "bad"}).status_code == 403
    for hdr in (
        {"X-MolWeave-File": "xxx"},
        {"Content-Disposition": "attachment"},
        {"Authorization": "test"},
    ):
        assert c.post(path + "compare", json=sel, headers=hdr).status_code == 422
    reject(c, path + "compare?query=private-marker", sel, 422)
    reject(c, path + "compare", dict(sel, extra="x" * 4100), 413)
    reject(c, save, local._ticket(sel, single))
    _, early = _preview(c, path, sel)
    data, later = _preview(c, path, sel)
    revoke = {"preview_id": early["preview_id"]}
    reject(c, grid._route(d) + "compare-revoke", revoke)
    reject(c, path + "local-revoke", revoke)
    reject(c, path + "compare-revoke", dict(revoke, consent=True), 422)
    assert submit(c, path + "compare-revoke", **revoke) == {"revoked": True}
    reject(c, path + "compare-revoke", revoke)
    reject(c, save, early)
    _archive(c.post(save, json=later).content, data)
    # Scope is never borrowed from either original or portable preview.
    assert c.post(path + "review", json=local._ticket(q, single)).status_code == 200
    for patch, code in (
        ({"consent": False}, 403),
        ({"consent": 1}, 422),
        ({"other_grid_run_id": "f" * 12}, 409),
    ):
        _, ticket = _preview(c, path, sel)
        reject(c, save, dict(ticket, **patch), code)
        reject(c, save, ticket)
    for project in (d, p):
        _, ticket = _preview(c, path, sel)
        f = tmp_path / project["id"] / "project.json"
        raw = f.read_bytes()
        f.write_text(json.dumps(dict(project, updated_at="changed")))
        reject(c, save, ticket)
        f.write_bytes(raw)
        reject(c, save, ticket)
    monkeypatch.setattr(Previews, "TTL", 0)
    _, expired = _preview(c, path, sel)
    reject(c, save, expired)


def test_rebuild_peer_source_and_both_sets_of_raw_artifacts(calculate, engine, tmp_path):
    c, p, d, q, r = _projects(calculate, engine)
    path = grid._route(p)
    sel = _query(c, p, d, q, r)
    for project, batch in ((p, q), (d, r)):
        folder = local._folder(tmp_path, batch)
        for f in (
            folder / "record.json",
            folder / "7bs2" / "run.out",
            folder / "7cs1" / "input.inp",
            folder / "7ds2" / "stderr.txt",
            *(
                tmp_path / project["id"] / "files" / v["bundle"] / v["path"]
                for v in project["files"]
                if v["kind"] in ("inp", "log") and v.get("system_id") == "s1"
            ),
        ):
            raw = f.read_bytes()
            f.write_bytes(raw + b"private-marker")
            try:
                reject(c, path + "compare", sel)
            finally:
                f.write_bytes(raw)
    _preview(c, path, sel)
    # Make a different batch with the same role identities. A former selection is stale.
    _, fresh = local._run_local(c, d)
    reject(c, path + "compare", sel)
    fresh_sel = _query(c, p, d, q, fresh)
    _, ticket = _preview(c, path, fresh_sel)
    old = _query(c, p, d, q, r)
    reject(c, path + "compare-download", dict(ticket, other_grid_run_id=old["other_grid_run_id"]))
    reject(c, path + "compare-download", ticket)


def test_either_source_replaced_revocation_and_double_click_during_zip(
    calculate, engine, tmp_path, monkeypatch
):
    c, p, d, q, r = _projects(calculate, engine)
    path = grid._route(p)
    sel = _query(c, p, d, q, r)
    save = path + "compare-download"
    entered = threading.Event()
    release = threading.Event()
    make = site_grid_compare_files.archive

    def wait(data):
        result = make(data)
        entered.set()
        assert release.wait(8)
        return result

    monkeypatch.setattr(site_grid_compare_files, "archive", wait)
    with ThreadPoolExecutor(max_workers=1) as pool:
        for mode in ("left", "right", "cancel", "double"):
            f = local._folder(tmp_path, q if mode == "left" else r) / "7as1" / "run.out"
            raw = f.read_bytes()
            entered.clear()
            release.clear()
            _, ticket = _preview(c, path, sel)
            future = pool.submit(c.post, save, json=ticket)
            try:
                assert entered.wait(8)
                if mode == "cancel":
                    submit(c, path + "compare-revoke", preview_id=ticket["preview_id"])
                elif mode == "double":
                    reject(c, save, ticket)
                else:
                    f.write_bytes(raw + b"private-marker")
            finally:
                release.set()
            response = future.result(timeout=10)
            if mode in ("left", "right"):
                f.write_bytes(raw)
            assert response.status_code == (200 if mode == "double" else 409)
            reject(c, save, ticket)


def test_http_reopen_relocate_matching_source_and_download_without_solver(
    calculate, engine, tmp_path, monkeypatch
):
    from tests.core.test_frame_energies import _run_job

    c, p, d, q, r = _projects(calculate, engine)
    path = grid._route(p)
    for key in ("EXE", "DATA"):
        monkeypatch.delenv("MOLWEAVE_CP2K_" + key, raising=False)
    # A newer source run has matching A/B labels. Only the original registration may match.
    d = _run_job(c, d, "cp2k")
    assert d["results"][-1]["run_id"] != r["run_id"]
    sel = _query(c, p, d, q, r)
    data, ticket = _preview(c, path, sel)
    assert data["methods"]["d3"]["run_id"] == r["run_id"]
    with server(tmp_path, tmp_path / "check.log") as (_, port):
        token = request(port, "/api/bootstrap")["token"]
        site._post(port, token, path + "compare-download", ticket, 409)
        result = request(port, path + "result", q, token)
        base = dict(q, receipt_sha256=result["receipt_sha256"], other_project_id=d["id"])
        index = request(port, path + "compare-options", base, token)
        assert index["revision_sha256"] == sel["revision_sha256"]
        site._post(port, token, path + "compare", dict(sel, plan_id=D3), 409)
        proof = request(port, path + "compare", sel, token)
        assert proof["receipt_sha256"] == data["receipt_sha256"]
        new = dict(ticket, preview_id=proof["preview_id"])
        raw = site._post(port, token, path + "compare-download", new, 200)
        _archive(raw, data, p["id"], d["id"])
        site._post(port, token, path + "compare-download", new, 409)
    assert len(engine.folders) == 16
