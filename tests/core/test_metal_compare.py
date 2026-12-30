"""Offline handoff. Synthetic electronic evidence, real stored projects and loopback HTTP."""

import csv
import io
import json
import re
from hashlib import sha256
from xml.etree import ElementTree
from zipfile import ZipFile

import pytest

from molweave import (
    __version__,
    attribution,
    examples,
    metal_compare_files,
    metal_pair,
    metal_pair_store,
    storage,
)
from molweave.compute import _metal_pair as calc
from molweave.compute import _metal_worker as worker
from molweave.consent import Previews
from tests.compute import metal_fixture as fake
from tests.core.test_frame_project import reject, snapshot
from tests.core.test_instances import request, server
from tests.core.test_metal_pair import _batch, _folder, _project
from tests.core.test_metal_spin import IRON, OXYGENS, _base, _identity, _input
from tests.core.test_site_energy import _post
from tests.core.test_workbench import submit


@pytest.fixture
def review(service, tmp_path, monkeypatch):
    client, _ = service
    store = storage.Store(tmp_path)
    monkeypatch.setattr(metal_pair, "installation", fake.installation)
    monkeypatch.setattr(calc, "execute", lambda job, *args: ("success", fake.fixture(job)))
    return client, store, _project(store)


def _ids(c, p):
    a = _batch(c, p)["run_id"]
    alternate = dict(IRON, donors=OXYGENS[::-1], multiplicities=[5, 1])
    b = _batch(c, p, "pbe0", alternate)["run_id"]
    return a, b


def _query(p, *keys):
    return dict(_identity(p), run_ids=list(keys))


def _offer(c, p, *keys):
    q = _query(p, *keys)
    view = submit(c, _base(p) + "compare", **q)
    assert view["expires_in"] == 600 and view["files"] == list(metal_compare_files.FILES)
    return view, dict(q, preview_id=view["preview_id"], confirmed=True)


def _download(c, p, grant):
    response = c.post(_base(p) + "compare-export", json=grant)
    assert response.status_code == 200, response.text[:120]
    assert response.headers["content-type"] == "application/zip"
    assert "MolWeave-metal-review.zip" in response.headers["content-disposition"]
    assert "no-store" in response.headers["cache-control"]
    return response.content


def _unpack(blob):
    with ZipFile(io.BytesIO(blob)) as z:
        assert z.namelist() == list(metal_compare_files.FILES)
        assert z.testzip() is None
        assert all(x.date_time == (1980, 1, 1, 0, 0, 0) for x in z.infolist())
        files = {name: z.read(name) for name in z.namelist()}
    sums = files.pop("SHA256SUMS").decode()
    assert sums == "".join(f"{sha256(files[k]).hexdigest()}  {k}\n" for k in sorted(files))
    assert attribution.CREDIT.encode() in files["README.txt"]
    assert all(text in files["README.txt"] for text in attribution.notices().values())
    svg = files["comparison.svg"]
    assert svg in files["index.html"] and b"default-src 'none'" in files["index.html"]
    assert not re.search(
        rb"(?i)<script|(?:href|src)\s*=|<iframe|<object|javascript:", files["index.html"]
    )
    assert ElementTree.fromstring(svg).tag.endswith("}svg")
    doc = json.loads(files["review.json"])
    assert doc["kind"] == "metal-review" and doc["version"] == __version__
    assert doc["model"]["structure_file_sha256"] == sha256(files["structure.xyz"]).hexdigest()
    atoms = files["structure.xyz"].decode("ascii").splitlines()[2:]
    assert [[e, list(map(float, xyz))] for e, *xyz in (a.split() for a in atoms)] == doc["model"][
        "atoms"
    ]
    assert len(atoms) == 19 and doc["model"]["charge"] == 2
    return doc, files


def _csv(files, name):
    rows = list(csv.DictReader(io.StringIO(files[name].decode("utf-8-sig"))))
    for r in rows:
        for cell in r.values():
            assert not re.match(r"[\s=+@-]", cell) or re.fullmatch(r"-\d+(\.\d+)?([eE][-+]?\d+)?", cell)
    return rows


def test_method_order_and_full_precision_diagnostics_and_repeatable_bytes(review, monkeypatch):
    c, store, p = review
    a, b = _ids(c, p)
    monkeypatch.setattr(metal_pair, "installation", lambda: pytest.fail("review needs no engine"))
    before = snapshot(store.project_dir(p["id"]))
    view, grant = _offer(c, p, b, a)
    assert [r["run_id"] for r in view["records"]] == [a, b]
    gaps = [-1600.02 - (-1600.0), -1599.99 - (-1600.0)]
    assert view["change_eh"] == gaps[1] - gaps[0] != 0.03
    assert view["sign_changed"] is True
    assert view["change_kj_mol"] == view["change_eh"] * calc.EH_KJ
    blob = _download(c, p, grant)
    reject(c, _base(p) + "compare-export", grant)
    assert _download(c, p, _offer(c, p, a, b)[1]) == blob
    doc, files = _unpack(blob)
    assert doc["change_eh"] == view["change_eh"] and doc["sign_changed"]
    states = _csv(files, "states.csv")
    assert [float(row["energy_eh"]) for row in states] == [-1600, -1600.02, -1600, -1599.99]
    assert [float(row["value_eh"]) for row in _csv(files, "gaps.csv")] == gaps + [view["change_eh"]]
    traces = _csv(files, "scf.csv")
    assert len(traces) == 12
    for i, (rec, original) in enumerate(zip(doc["records"], view["records"], strict=True)):
        assert rec["delta_eh"] == gaps[i] and rec["delta_kj_mol"] == gaps[i] * calc.EH_KJ
        assert rec["selection"] == original["selection"]
        assert rec["occupations"] == [
            {"multiplicity": 1, "alpha": 42, "beta": 42, "orbitals": 175},
            {"multiplicity": 5, "alpha": 44, "beta": 40, "orbitals": 175},
        ]
        assert any("自旋污染" in line for line in rec["warnings"])
        folder = _folder(store, p, original["run_id"])
        assert rec["record_sha256"] == sha256((folder / "record.json").read_bytes()).hexdigest()
        assert rec["files_sha256"] == {
            f.name: sha256(f.read_bytes()).hexdigest()
            for f in folder.iterdir()
            if f.name != "record.json"
        }
        done = json.loads((folder / "done.json").read_bytes())
        for state, raw in zip(rec["states"], done["states"], strict=True):
            assert state["state_sha256"] == worker.digest(worker.encode(raw))
            assert state["s2"] == raw["s2"] and state["trace"] == raw["trace"]
            assert state["energy_eh"] != state["trace"][-1]["energy_eh"]
            assert (
                state["components"] == raw["components"] and state["occupations"] == raw["occupations"]
            )
    assert snapshot(store.project_dir(p["id"])) == before


def test_real_http_prior_producer_private_comment_single_then_mixed_restart(
    review, tmp_path, monkeypatch
):
    c, store, _ = review
    xyz = examples.AQUA_IRON.splitlines()
    xyz[1] = "private-marker <script>alert()</script> =secret /user/path"
    p = _project(store, _input("\r\n".join(xyz) + "\r\n", charge=2))
    p["version"] = "0.108.0"
    root = store.project_dir(p["id"])
    (root / "project.json").write_bytes(storage.encode(p))
    with monkeypatch.context() as patch:
        patch.setattr(metal_pair_store, "__version__", "0.108.0")
        old = _batch(c, p, "pbe0")["run_id"]
    new = _batch(c, p, "pbe")["run_id"]
    route = _base(p) + "compare"
    before = snapshot(root)
    old_grant = _offer(c, p, old, new)[1]
    monkeypatch.delenv("MOLWEAVE_PYSCF_PYTHON", raising=False)
    with server(tmp_path, tmp_path / "http.out") as (_, port):
        token = request(port, "/api/bootstrap")["token"]
        _post(port, token, route + "-export", old_grant, 409)
        for keys in [(old,), (old, new)]:
            q = _query(p, *keys)
            _post(port, "", route, q, 403)
            view = request(port, route, q, token)
            assert view["records"][-1]["producer_version"] == "0.108.0"
            grant = dict(q, confirmed=True, preview_id=view["preview_id"])
            blob = _post(port, token, route + "-export", grant, 200)
            _post(port, token, route + "-export", grant, 409)
            doc, files = _unpack(blob)
            if len(keys) == 1:
                assert all(
                    view[k] is doc[k] is None for k in ("change_eh", "change_kj_mol", "sign_changed")
                )
                assert len(_csv(files, "gaps.csv")) == 1 and len(_csv(files, "states.csv")) == 2
            else:
                assert doc["change_eh"] > 0 and doc["sign_changed"]
            for text in [
                p["id"],
                p["direction"],
                "private-marker",
                "secret",
                "/user/path",
                str(root),
                token,
                old,
                new,
                grant["preview_id"],
                "run_id",
                "created_at",
                '"occupied"',
            ]:
                assert text.encode() not in blob
    assert snapshot(root) == before


def test_caps_identity_scope_confirmation_and_tab_isolation(review, monkeypatch):
    c, store, p = review
    a, b = _ids(c, p)
    route = _base(p) + "compare"
    export = route + "-export"
    other = _project(store)
    other_id = _batch(c, other)["run_id"]
    repeat = _batch(c, p)["run_id"]
    for keys in [[], [True], [a, b, repeat], [a, a], ["../secret"], [0], ["A" * 12]]:
        reject(c, route, _query(p, *keys), 422)
    for keys in [[other_id], [a, other_id], [a, repeat], ["f" * 12]]:
        reject(c, route, _query(p, *keys))
    reject(c, route, dict(_query(p, a), change_eh=1), 422)
    reject(c, route, dict(_query(p, a), plan_id="metal-casscf"))
    reject(c, route, {"payload": "x" * 24576}, 413)
    for edit, code in [
        ({"confirmed": False}, 403),
        ({"confirmed": 1}, 422),
        ({"confirmed": "true"}, 422),
        ({"updated_at": "stale"}, 409),
        ({"run_ids": [a]}, 409),
        ({"run_ids": [b, a]}, 409),
        ({"run_ids": [b, repeat]}, 409),
        ({"delta_eh": 42}, 422),
        ({"record_sha256": "0" * 64}, 422),
    ]:
        _, grant = _offer(c, p, a, b)
        reject(c, export, dict(grant, **edit), code)
        reject(c, export, grant)
    _, first = _offer(c, p, a)
    _, second = _offer(c, p, a)
    ticket = {"preview_id": first["preview_id"]}
    reject(c, _base(other) + "compare-revoke", ticket)
    reject(c, _base(other) + "compare-export", dict(first, **_query(other, other_id)))
    for action in ("revoke", "run-revoke"):
        reject(c, _base(p) + action, ticket)
    assert submit(c, route + "-revoke", **ticket) == {"revoked": True}
    reject(c, export, first)
    _download(c, p, second)
    monkeypatch.setattr(Previews, "TTL", -1)
    expired = submit(c, route, **_query(p, a))
    reject(c, export, dict(first, preview_id=expired["preview_id"]))


def test_changed_evidence_and_same_revision_project_edit_block_delivery(review):
    c, store, p = review
    a, b = _ids(c, p)
    route = _base(p) + "compare"
    root = store.project_dir(p["id"])
    sources = [store.file(p, r) for r in p["files"] if r["path"].endswith(".xyz")]
    assert len(sources) == 2
    for f in [
        *sources,
        *sorted(_folder(store, p, a).iterdir()),
        _folder(store, p, b) / "done.json",
    ]:
        _, grant = _offer(c, p, a, b)
        old = f.read_bytes()
        f.write_bytes(old + b"private-marker")
        reject(c, route, _query(p, a, b))
        reject(c, route + "-export", grant)
        f.write_bytes(old)
        reject(c, route + "-export", grant)
    _, grant = _offer(c, p, a)
    project = root / "project.json"
    original = project.read_bytes()
    project.write_bytes(storage.encode(dict(p, name="另一名字")))
    reject(c, route + "-export", grant)
    project.write_bytes(original)
    reject(c, route + "-export", grant)
    # A missing partner does not block a verified independent record.
    (_folder(store, p, b) / "output.log").unlink()
    reject(c, route, _query(p, a, b))
    _download(c, p, _offer(c, p, a)[1])


def _revise(folder, edit):
    """Mutate a receipt *and* refresh every redundant digest on the way out."""
    path = folder / "done.json"
    log = (folder / "output.log").read_bytes()
    raw = path.read_bytes()
    result = json.loads(raw)
    before = [worker.digest(worker.encode(s)) for s in result["states"]]
    edit(result)
    for old, state in zip(before, result["states"], strict=True):
        log = log.replace(old.encode(), worker.digest(worker.encode(state)).encode())
    path.write_bytes(worker.encode(result))
    log = log.replace(worker.digest(raw).encode(), worker.digest(path.read_bytes()).encode())
    (folder / "output.log").write_bytes(log)
    header = folder / "record.json"
    row = json.loads(header.read_bytes())
    for k in row["files"]:
        row["files"][k] = worker.digest((folder / k).read_bytes())
    header.write_bytes(worker.encode(row))
    folder.rename(folder.with_name(row["run_id"] + "-" + worker.digest(header.read_bytes())))


@pytest.mark.parametrize(
    "field", ["version", "points", "overlap", "energy", "occupations", "converged", "s2"]
)
def test_incompatible_or_damaged_even_after_rehash(review, field):
    c, store, p = review
    a, b = _ids(c, p)
    route = _base(p) + "compare"
    _, grant = _offer(c, p, b)

    def edit(result):
        state = result["states"][1]
        if field == "version":
            result["versions"]["numpy"] = "2.4.0"
        elif field == "points":
            state["grid_points"] += 1
        elif field == "overlap":
            # Different matrix outside the occupied space, each replay still self-consistent.
            matrix = calc._unpack(result["overlap"], 175).copy()
            matrix[-2, -1] = matrix[-1, -2] = 0.001
            result["overlap"] = worker._pack(matrix)
        elif field == "energy":
            state["energy_eh"] += 1
        elif field == "occupations":
            state["occupations"][0][0] = 0.0
        elif field == "converged":
            state["converged"] = False
        else:
            state["s2"] = 6.0

    _revise(_folder(store, p, b), edit)
    reject(c, route + "-export", grant)
    reject(c, route, _query(p, a, b))
    if field in ("version", "points", "overlap"):
        # Incompatible pairs remain individually usable on a *new* preview.
        _download(c, p, _offer(c, p, b)[1])
    else:
        reject(c, route, _query(p, b))


def test_unfinished_records_never_join_or_replace_a_valid_result(review, monkeypatch):
    c, _, p = review
    a = _batch(c, p)["run_id"]
    for reason in ("scf", "timeout", "cancelled"):
        monkeypatch.setattr(calc, "execute", lambda *args, why=reason: (why, {}))
        failed = _batch(c, p, "pbe0", status="failed")["run_id"]
        for keys in [(failed,), (a, failed)]:
            reject(c, _base(p) + "compare", _query(p, *keys))
    _download(c, p, _offer(c, p, a)[1])


@pytest.mark.parametrize("during", ["revoke", "replace", "duplicate"])
def test_late_change_while_rendering(review, monkeypatch, during):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    c, store, p = review
    key = _batch(c, p)["run_id"]
    route = _base(p) + "compare"
    _, grant = _offer(c, p, key)
    ready, resume = Event(), Event()
    archive = metal_compare_files.archive

    def blocked(*args):
        blob = archive(*args)
        ready.set()
        assert resume.wait(15)
        return blob

    monkeypatch.setattr(metal_compare_files, "archive", blocked)
    with ThreadPoolExecutor(max_workers=1) as pool:
        pending = pool.submit(c.post, route + "-export", json=grant)
        try:
            assert ready.wait(15)
            if during == "duplicate":
                reject(c, route + "-export", grant)
            elif during == "revoke":
                submit(c, route + "-revoke", preview_id=grant["preview_id"])
            else:
                # Individually valid under the old replay, but no longer the same evidence.
                _revise(_folder(store, p, key), lambda obj: obj["versions"].update(numpy="2.4.1"))
        finally:
            resume.set()
        result = pending.result(timeout=20)
    assert result.status_code == (200 if during == "duplicate" else 409)
    reject(c, route + "-export", grant)


def test_standalone_signed_figure_has_a_common_zero_and_readable_small_values():
    from molweave.metal_compare_plot import plot

    for x, y, words in [
        (0, 0, "有 Δ 为零"),
        (0, -3.0, "有 Δ 为零"),
        (-7.0, -1.0, "同号"),
        (1e-9, 2e-9, "同号"),
        (3.0, -1.0, "异号"),
    ]:
        svg = plot(
            {
                "model": {"structure_file_sha256": "0" * 64},
                "version": __version__,
                "records": [
                    {"method": "pbe", "delta_eh": x, "delta_kj_mol": x * calc.EH_KJ},
                    {"method": "pbe0", "delta_eh": y, "delta_kj_mol": y * calc.EH_KJ},
                ],
                "change_eh": y - x,
                "change_kj_mol": (y - x) * calc.EH_KJ,
                "sign_changed": x * y < 0,
            }
        )
        assert words in svg and "NaN" not in svg and "Infinity" not in svg
        points = ElementTree.fromstring(svg).findall(".//{*}circle")
        assert len(points) == 2
        for pt, v in zip(points, (x, y), strict=True):
            offset = float(pt.attrib["cx"]) - 410
            assert offset == pytest.approx(268 * v / (max(abs(x), abs(y)) or 1))


def test_identical_model_from_another_project_cannot_supply_a_folder(review):
    import shutil

    c, store, p = review
    foreign = _project(store)
    here = _batch(c, p)["run_id"]
    there = _batch(c, foreign, "pbe0")["run_id"]
    folder = _folder(store, foreign, there)
    shutil.copytree(folder, _folder(store, p, here).parent / folder.name)
    for ids in [(there,), (here, there)]:
        reject(c, _base(p) + "compare", _query(p, *ids))
