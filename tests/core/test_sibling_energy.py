"""Synthetic single points only. Exercise the real storage, replay and HTTP boundaries."""

import csv
import io
import json
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from threading import Event
from xml.etree import ElementTree

import pytest

from molweave import __version__, complete_model, sibling_energy_files, workflow
from molweave.consent import Previews
from molweave.models import NewProject
from molweave.storage import Store, encode
from tests.core.sibling_fixture import VERSIONS, child, point, seed
from tests.core.test_frame_project import reject, snapshot, url
from tests.core.test_instances import request, server
from tests.core.test_report_check import original, unpack
from tests.core.test_site_energy import _post
from tests.core.test_workbench import submit


def _route(project):
    return url(project) + "/sibling-energy/"


def _index(c, p):
    return submit(c, _route(p) + "list", updated_at=p["updated_at"])


def _pick(project, number=0):
    run = project["runs"][number]
    return {"project_id": project["project_id"], "run_id": run["run_id"], "sha256": run["sha256"]}


def _query(index, *picks, ref=1):
    return {"updated_at": index["updated_at"], "reference": ref, "selections": list(picks)}


def _grant(c, p, q):
    v = submit(c, _route(p) + "preview", **q)
    return dict(q, confirmed=True, preview_id=v["preview_id"])


@pytest.fixture
def family(service, tmp_path):
    c, _ = service
    store = Store(tmp_path)
    ids = seed(tmp_path)
    parent = store.load(ids["parent"])
    models = [store.load(pid) for pid in ids["children"]]
    return c, store, parent, models


def _check_archive(raw, view, private):
    files = unpack(raw)
    checks = {s[66:]: s[:64] for s in files["SHA256SUMS"].decode().splitlines()}
    assert checks == {k: sha256(b).hexdigest() for k, b in files.items() if k != "SHA256SUMS"}
    assert json.loads(files["manifest.json"])["kind"] == "sibling-energy"
    assert not any(name.encode() in content for name in private for content in files.values())
    data = json.loads(files["comparison.json"])
    assert data["version"] == __version__
    assert data["versions"] == view["versions"] and data["reference"] == view["reference"]
    assert data["rows"] == [
        {k: v for k, v in row.items() if k not in ("project_id", "run_id")} for row in view["rows"]
    ]
    table = list(csv.DictReader(io.StringIO(files["energies.csv"].decode("utf-8-sig"))))
    assert len(table) == len(view["rows"])
    for r, t in zip(data["rows"], table, strict=True):
        assert t == dict({k: str(v) for k, v in r.items()}, reference_index=str(view["reference"]))
    svg = ElementTree.fromstring(files["energies.svg"])
    assert not any("href" in k or k.startswith("on") for node in svg.iter() for k in node.attrib)
    assert not svg.findall(".//{*}script")
    assert len(svg.findall(".//{*}circle")) + 1 == len(table)
    assert "kJ/mol" in "".join(svg.itertext())


def test_http_reopen_real_service_two_runs_signed_order_and_no_writes(tmp_path):
    root = tmp_path / "records"
    ids = seed(root)
    store = Store(root)
    p = store.load(ids["parent"])
    route = _route(p)
    before = snapshot(root)
    grant = None
    for trial in range(2):
        with server(root, tmp_path / f"cli-{trial}.txt") as (_, port):
            token = request(port, "/api/bootstrap")["token"]
            if trial:
                _post(port, token, route + "export", grant, 409)
            index = request(port, route + "list", {"updated_at": p["updated_at"]}, token)
            models = index["projects"]
            assert [m["project_id"] for m in models] == ids["children"]
            assert [len(m["runs"]) for m in models] == [2, 1, 1, 0, 0]
            assert "选择" in models[3]["reason"] and "尚无" in models[4]["reason"]
            assert all(
                word not in str(index)
                for word in ("合成水模型", "Synthetic water", "energy_eh", "versions", "files/")
            )
            q = _query(index, _pick(models[1]), _pick(models[0], trial), _pick(models[2]), ref=2)
            v = request(port, route + "preview", q, token)
            assert v["reference"] == 2 and v["versions"] == VERSIONS and v["factor"] == 2625.49964
            assert [r["project_id"] for r in v["rows"]] == [r["project_id"] for r in q["selections"]]
            assert [r["energy_eh"] for r in v["rows"]] == [
                "-75.003",
                ["-75.001", "-75.0010000000001"][trial],
                "-74.997",
            ]
            relative = [Decimal(r["relative_kj_mol"]) for r in v["rows"]]
            assert relative[0] < 0 == relative[1] < relative[2]
            assert relative == [
                (Decimal(r["energy_eh"]) - Decimal(v["rows"][1]["energy_eh"])) * Decimal("2625.49964")
                for r in v["rows"]
            ]
            grant = dict(q, confirmed=True, preview_id=v["preview_id"])
            if trial:
                raw = _post(port, token, route + "export", grant, 200)
                _post(port, token, route + "export", grant, 409)
                _check_archive(
                    raw,
                    v,
                    [
                        "合成水模型",
                        "Synthetic water",
                        p["id"],
                        *ids["children"],
                        v["preview_id"],
                        token,
                        *[r["run_id"] for r in v["rows"]],
                    ],
                )
    after = snapshot(root)
    assert {
        k: v for k, v in after.items() if Path(k).parts[0] in [ids["parent"], *ids["children"]]
    } == before


def test_many_choices_zero_span_and_same_energy_is_not_a_duplicate(family):
    c, store, parent, models = family
    for i in range(10):
        point(store, child(store, parent, 0.97 + i / 100), -75.001)
    extra = child(store, parent, 1.09)
    point(store, extra, -75.0010000000001)
    items = _index(c, models[3])
    assert items["parent_id"] == parent["id"]
    rows = items["projects"]
    q = _query(items, _pick(rows[0]), *map(_pick, rows[5:]), ref=12)
    link = _route(models[3])
    v = submit(c, link + "preview", **q)
    assert all(Decimal(r["relative_kj_mol"]) == Decimal("2.62549964e-10") for r in v["rows"][:-1])
    assert v["rows"][-1]["relative_kj_mol"] == "0"
    q["selections"][0] = _pick(rows[0], 1)
    q["selections"] = q["selections"][:1] + q["selections"][-1:]
    q["reference"] = 1
    v = submit(c, link + "preview", **q)
    assert [r["relative_kj_mol"] for r in v["rows"]] == ["0", "0"]
    data = c.post(link + "export", json=dict(q, confirmed=True, preview_id=v["preview_id"])).content
    _check_archive(data, v, [parent["id"], extra["id"]])
    svg = unpack(data)["energies.svg"]
    assert b'cy="255.000"' in svg and b"NaN" not in svg


def test_incompatible_or_foreign_points_are_not_series(family):
    c, store, p, models = family
    other = workflow.create(store, NewProject(name=p["name"], direction=p["direction"]))
    alt = child(store, other, 0.988)
    point(store, alt, -75.1)
    duplicate = child(store, p, 0.93)
    point(store, duplicate, -75.1)
    changed = child(store, p, 0.993, order=(1, 0, 2))
    point(store, changed, -75.2)
    libs = child(store, p, 0.99)
    point(store, libs, -75.1, versions={**VERSIONS, "numpy": "2.3.1"})
    unknown = child(store, p, 1.021, charge=None, mult=None, select=False)
    items = _index(c, p)
    byid = {m["project_id"]: m for m in items["projects"]}
    assert alt["id"] not in byid
    assert "单重态" in byid[unknown["id"]]["reason"]
    base = _pick(byid[models[0]["id"]])
    link = _route(p) + "preview"
    foreign = _pick(_index(c, other)["projects"][0])
    reject(c, link, _query(items, base, foreign))
    reject(c, link, _query(items, base, _pick(byid[models[0]["id"]], 1)), 422)
    for peer, reason in ((duplicate, "重复"), (changed, "元素顺序"), (libs, "版本")):
        response = c.post(link, json=_query(items, base, _pick(byid[peer["id"]])))
        assert response.status_code == 422 and reason in response.json()["error"]


def test_revision_origin_control_and_source_files_are_independent(family):
    c, store, p, models = family
    a, b = models[:2]
    entries = _index(c, p)
    q = _query(entries, *map(_pick, entries["projects"][:2]))
    path = _route(p)
    ticket = _grant(c, p, q)
    manifest = store.project_dir(a["id"]) / "project.json"
    backup = manifest.read_bytes()
    for change in (
        lambda project: project.pop("model_question_sha256"),
        lambda project: project["model_origin"].update(source_project_id=b["id"]),
        lambda project: project["structures"][0]["atoms"][0].update(y=0.8),
        lambda project: project["systems"][0].update(multiplicity=3),
        lambda project: project["results"][0].update(energy_eh=-123.0),
        lambda project: project["results"][0].update(grid_level=4),
        lambda project: project["results"][0].update(status="failed"),
        lambda project: project["events"][2].pop("model_point_sha256"),
        lambda project: project["events"][2].update(statuses=["failed"]),
        lambda project: workflow.selected(project).update(basis="def2-TZVP"),
        lambda project: project.update(solvent="water"),
        lambda project: project.update(updated_at="2025-01-01T00:00:00.000+00:00"),
    ):
        damaged = json.loads(backup)
        change(damaged)
        manifest.write_bytes(encode(damaged))
        reject(c, path + "preview", q)
    manifest.write_bytes(backup)
    evidence = store.project_dir(p["id"]) / "project.json"
    original_bytes = evidence.read_bytes()
    p["systems"][0]["text"] = "private-marker"
    evidence.write_bytes(encode(p))
    reject(c, path + "export", ticket)
    missing = _index(c, p)
    assert (
        not missing["projects"]
        and "来源" in str(missing["warnings"])
        and "private-marker" not in str(missing)
    )
    evidence.write_bytes(original_bytes)
    reject(c, path + "export", ticket)
    ticket = _grant(c, p, q)
    src = next(f for f in b["files"] if f["path"].endswith("original.xyz"))
    store.file(b, src).unlink()
    assert "结构" in _index(c, p)["projects"][1]["reason"]
    reject(c, path + "export", ticket)


def test_legacy_replay_requires_actual_files_even_if_manifest_is_reissued(family):
    c, store, p, models = family
    a, b = models[:2]
    for model, version in zip((a, b), ("0.103.0", "0.104.0"), strict=True):
        model["version"] = version
        model.pop("model_question_sha256")
        model["events"][0]["model_origin_sha256"] = complete_model.binding(model)
        for event in model["events"]:
            event.pop("model_point_sha256", None)
        store.save(model)
    index = _index(c, p)
    q = _query(index, *map(_pick, index["projects"][:2]))
    route = _route(p)
    assert "旧模型" in str(submit(c, route + "preview", **q)["warnings"])
    manifest = store.project_dir(a["id"]) / "project.json"
    backup = manifest.read_bytes()
    log = next(
        f
        for f in a["files"]
        if f.get("run_id") == a["results"][0]["run_id"] and f["path"].endswith(".out")
    )
    logfile = store.file(a, log)
    original_bytes = logfile.read_bytes()
    # Change the SCF convergence setting, then update both the table and the JSON
    # checksums. Only replay, not any of those checksums, can catch this one.
    altered = original_bytes.replace(b"conv_tol = 1e-10", b"conv_tol = 1e-08")
    assert altered != original_bytes
    logfile.write_bytes(altered)
    reject(c, route + "preview", q)
    log["sha256"] = sha256(altered).hexdigest()
    row = a["results"][0]
    row["output_sha256"] = log["sha256"]
    descriptor = next(
        f for f in a["files"] if f.get("run_id") == row["run_id"] and f["path"].endswith("result.json")
    )
    result = store.file(a, descriptor)
    previous = result.read_bytes()
    current = encode(dict(json.loads(previous), output_sha256=log["sha256"])) + b"\n"
    result.write_bytes(current)
    descriptor["sha256"] = sha256(current).hexdigest()
    descriptor["size"] = len(current)
    store.save(a)
    view = _index(c, p)
    first, second = view["projects"][:2]
    assert not first["runs"][0]["reason"]
    reject(c, route + "preview", _query(view, _pick(first), _pick(second)))
    submit(c, route + "preview", **_query(view, _pick(first, 1), _pick(second)))
    manifest.write_bytes(backup)
    logfile.write_bytes(original_bytes)
    result.write_bytes(previous)
    ticket = _grant(c, p, q)
    field = next(f for f in a["files"] if f.get("run_id") == row["run_id"] and f["kind"] == "cube")
    store.file(a, field).unlink()
    assert _index(c, p)["projects"][0]["runs"][0]["reason"]
    reject(c, route + "export", ticket)
    # Damage to that run cannot hide the other independently verifiable run.
    submit(c, route + "preview", **_query(index, _pick(index["projects"][0], 1), _pick(second)))


def test_only_specific_grant_can_export_no_private_fields_or_network(family, monkeypatch):
    c, _, p, models = family
    monkeypatch.setattr(
        "socket.create_connection", lambda *_a, **_k: pytest.fail("unexpected connection")
    )
    path = _route(p)
    view = _index(c, p)
    a, b = map(_pick, view["projects"][:2])
    q = _query(view, a, b)
    reject(c, path + "list", {}, 422)
    reject(c, path + "preview", dict(q, coordinates="private-marker"), 422)
    reject(c, path + "preview", dict(q, updated_at="stale"))
    for query in (
        _query(view, a),
        _query(view, a, b, ref=True),
        _query(view, a, b, ref=3),
        _query(view, a, {**b, "run_id": "../bad"}),
        _query(view, a, {**b, "sha256": "Z" * 64}),
        _query(view, *([a] * 13)),
    ):
        reject(c, path + "preview", query, 422)
    assert c.post(path + "preview", json=q, headers={"X-MolWeave-Token": "invalid"}).status_code == 403
    assert c.post(path + "list", json=q, headers={"Authorization": "private-marker"}).status_code == 422
    assert c.post(path + "list?method=pyscf", json=q).status_code == 422
    assert c.post(path + "list", json={"text": "s" * (24 * 1024)}).status_code == 413
    assert (
        c.post(
            path + "list",
            content=b'{"updated_at":"1","updated_at":"2"}',
            headers={"Content-Type": "application/json"},
        ).status_code
        == 422
    )
    for change, status in (
        ({"confirmed": False}, 403),
        ({"updated_at": "stale"}, 409),
        ({"reference": 2}, 409),
        ({"selections": [b, a]}, 409),
    ):
        grant = _grant(c, p, q)
        reject(c, path + "export", {**grant, **change}, status)
        reject(c, path + "export", grant)
    one, two = (_grant(c, p, q) for _ in range(2))
    key = {"preview_id": one["preview_id"]}
    reject(c, _route(models[0]) + "revoke", key)
    assert submit(c, path + "revoke", **key) == {"revoked": True}
    reject(c, path + "export", one)
    assert c.post(path + "export", json=two).status_code == 200
    monkeypatch.setattr(Previews, "TTL", -1)
    reject(c, path + "export", _grant(c, p, q))


def test_cancel_or_replace_during_archive_and_ordinary_report(family, monkeypatch):
    c, store, p, models = family
    path = _route(p)
    view = _index(c, p)
    q = _query(view, *map(_pick, view["projects"][:2]))
    created, go = Event(), Event()
    write = sibling_energy_files.archive

    def delayed(data):
        package = write(data)
        created.set()
        assert go.wait(10)
        return package

    monkeypatch.setattr(sibling_energy_files, "archive", delayed)
    with ThreadPoolExecutor(max_workers=1) as pool:
        for cancel in (True, False):
            created.clear()
            go.clear()
            grant = _grant(c, p, q)
            future = pool.submit(c.post, path + "export", json=grant)
            assert created.wait(10)
            try:
                reject(c, path + "export", grant)
                if cancel:
                    submit(c, path + "revoke", preview_id=grant["preview_id"])
                else:
                    row = models[0]["results"][0]
                    log = next(
                        f
                        for f in models[0]["files"]
                        if f.get("run_id") == row["run_id"] and f["path"].endswith(".out")
                    )
                    target = store.file(models[0], log)
                    target.write_bytes(b"X" * log["size"])
            finally:
                go.set()
            assert future.result(timeout=10).status_code == 409
    data = unpack(original(c, url(models[1])))["metadata/project.json"]
    for needle in (p["id"], "model_question_sha256", "model_point_sha256", "model_origin"):
        assert needle.encode() not in data


def test_no_engine_empty_origin_explicit_gas_and_failed_sibling(service, tmp_path, monkeypatch):
    c, _ = service
    store = Store(tmp_path)
    parent = workflow.create(
        store, NewProject(name="教学模型", direction="固定几何电子能", solvent="气相")
    )
    assert _index(c, parent)["projects"] == []
    first = child(store, parent, 0.951)
    point(store, first, -75.1)
    point(store, first, -75.0)
    first["results"][0].update(status="failed")
    store.save(first)
    second = child(store, parent, 0.953)
    point(store, second, -75.09)
    malformed = child(store, parent, 0.956)
    malformed["structures"][0]["formula"] = "PrivateText"
    malformed["events"][0]["model_origin_sha256"] = complete_model.binding(malformed)
    store.save(malformed)
    with monkeypatch.context() as m:
        m.setattr(
            "molweave.frame_energies.replay_point", lambda *_: pytest.fail("no replay during discovery")
        )
        view = _index(c, parent)
    assert len(view["projects"]) == 2 and "PrivateText" not in str(view)
    a, b = view["projects"]
    assert a["runs"][0]["reason"] and not a["runs"][1]["reason"]
    route = _route(parent) + "preview"
    reject(c, route, _query(view, _pick(a), _pick(b)))
    submit(c, route, **_query(view, _pick(a, 1), _pick(b)))
    # Missing question and orphaned child are never silently merged by name.
    (store.project_dir(parent["id"]) / "project.json").unlink()
    reject(c, _route(second) + "list", {"updated_at": second["updated_at"]})
    assert c.get(url(second)).status_code == 200
