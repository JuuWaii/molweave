"""Offline cross-project RRHO replay, without an engine or any imported values."""

import csv
import io
import json
import shutil
import threading
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from hashlib import sha256
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient

from molweave import __version__, xtb_pair_export, xtb_pair_index
from molweave.consent import Previews
from molweave.server import create_app
from molweave.storage import Store, encode
from tests.compute.xtb_thermo_fixture import seed
from tests.compute.xtb_thermo_pair_fixture import examples
from tests.core.test_isotopes import _no_execution, _project_files

ROUTE = "/xtb/frequencies/thermo-pair/"
CONDITIONS = {"temperature_k": 298.15, "pressure_kpa": 101.325, "symmetry_number": 2}


@pytest.fixture(scope="module")
def homes(tmp_path_factory):
    home = tmp_path_factory.mktemp("conformers")
    store = Store(home)
    rows = examples(store)
    rows["twice"] = seed(store, repeat=True)
    return home, rows


class Pair:
    def __init__(self, c, a, b):
        self.c, self.a, self.b = c, a, b
        self.url = f"/api/projects/{a.name}{ROUTE}"
        self.left = self.fields(a)
        self.other = self.fields(b, peer=True, index=-2 if a == b else -1)
        self.query = self.left | CONDITIONS | {"other": self.other}

    @staticmethod
    def fields(path, *, peer=False, index=-1):
        p = json.loads((path / "project.json").read_bytes())
        row = p["results"][index]
        data = {
            "plan_id": p["selected_plan_id"],
            "updated_at": p["updated_at"],
            "run_id": row["run_id"],
        }
        if peer:
            data.update(project_id=p["id"], geometry_sha256=row["geometry_sha256"], symmetry_number=2)
        return data

    def call(self, action="preview", body=None, status=200):
        r = self.c.post(self.url + action, json=self.query if body is None else body)
        assert r.status_code == status, r.text[:190]
        assert r.headers["cache-control"] == "no-store"
        if status != 200:
            assert set(r.json()) == {"error"} and "PRIVATE" not in r.text
        if r.headers["content-type"] == "application/zip":
            assert r.headers["content-disposition"].endswith('filename="MolWeave-xtb-thermo-pair.zip"')
            return r.content
        return r.json()

    def grant(self, view=None):
        return dict(self.query, confirmed=True, preview_id=(view or self.call())["preview_id"])


@pytest.fixture
def desk(tmp_path, service, homes, monkeypatch):
    _no_execution(monkeypatch)
    home, rows = homes

    def copy(name):
        pid = rows[name]["id"]
        path = tmp_path / pid
        if not path.exists():
            shutil.copytree(home / pid, path)
        return path

    def open_case(a="a", b="b"):
        return Pair(service[0], copy(a), copy(b))

    return open_case


def test_bounded_catalogue_ties_no_private_values_or_duplicate_run_ids(desk, monkeypatch):
    api = desk()
    q = api.left
    manifest = json.loads((api.b / "project.json").read_bytes())
    manifest["results"] = manifest["results"][-1:]
    manifest["files"] = []
    for i in range(1, 34):
        pid = f"{i:032x}"
        target = api.a.parent / pid
        target.mkdir()
        item = deepcopy(manifest["results"][0])
        item["run_id"] = f"{i:012x}"
        rows = [item] * (2 if i == 32 else 1)
        # A damaged name that exceeds the browser's UTF-16 limit must not
        # make the entire page unusable. Run IDs must also be unique.
        name = "同名" if i != 33 else "同名" + "🧪" * 128
        (target / "project.json").write_bytes(encode(dict(manifest, id=pid, results=rows, name=name)))
    first = api.call("list", dict(q, keyword="同名"))
    last = api.call("list", dict(q, keyword="同名", offset=30))
    assert first["total"] == 31 and first["limit"] == 30 and first["skipped"] == 3
    assert len(last["items"]) == 1 and first["formula"] == "H2O"
    ordered = first["items"] + last["items"]
    assert [item["project_id"] for item in ordered] == [f"{i:032x}" for i in range(31, 0, -1)]
    assert "PRIVATE" not in str(ordered) and not any("energy" in str(item) for item in ordered)
    assert api.call("list", dict(q, keyword="not found"))["total"] == 0
    assert (
        api.call("list", dict(q, keyword=api.other["run_id"]))["items"][0]["project_id"] == api.b.name
    )
    for field in ("MAX_RECORDS", "MAX_BYTES", "MAX_PROJECTS"):
        with monkeypatch.context() as mp:
            mp.setattr(xtb_pair_index, field, 1)
            assert "较多" in api.call("list", q, 409)["error"]
    for field, value in (("keyword", "a" * 81), ("offset", True), ("offset", -1), ("other", api.other)):
        api.call("list", dict(q, **{field: value}), 422)


def test_same_project_distinct_runs_and_same_coordinates_never_infer_another_isomer(desk):
    twice = desk("twice", "twice")
    (item,) = twice.call("list", twice.left)["items"]
    assert item["run_id"] == twice.other["run_id"] != twice.left["run_id"]
    v = twice.call()
    assert v["ready"] and v["identical_geometry"] and "重复" in str(v["warnings"])
    assert all(r["delta"] == 0 for r in v["rows"])
    twice.call("download", twice.grant(v))
    api = desk("a", "same")
    v = api.call()
    assert v["identical_geometry"] and v["a"]["atoms"][0]["element"] != v["b"]["atoms"][0]["element"]
    same = Pair.fields(api.a, peer=True)
    api.call(body=dict(api.query, other=same), status=422)


def test_blocked_and_incompatible_records_show_reasons_without_a_pair_grant(desk):
    for b, reason in (("low", "低频"), ("negative", "虚频"), ("other", "元素")):
        api = desk("a", b)
        row = next(r for r in api.call("list", api.left)["items"] if r["project_id"] == api.b.name)
        assert reason in row["reason"]
        if b == "other":
            assert reason in api.call(status=422)["error"]
            assert (
                "线性"
                in api.call(body=dict(api.query, other=dict(api.other, symmetry_number=3)), status=422)[
                    "error"
                ]
            )
        else:
            for order, side in ((api, "b"), (desk(b, "a"), "a")):
                v = order.call()
                assert not v["ready"] and not v["rows"] and v["blockers"]
                assert v[side]["totals"] is None and "preview_id" not in v
                order.call("download", dict(order.query, confirmed=True, preview_id="0" * 32), 409)
    pair = desk()
    v = pair.call(body=dict(pair.query, temperature_k=1))
    assert not v["ready"] and not v["rows"] and "preview_id" not in v


def test_report_uses_the_replayed_coordinates_modes_and_full_precision_differences(desk):
    api = desk()
    before = _project_files(api.a.parent)
    v = api.call()
    assert v["ready"] and not v["identical_geometry"] and v["direction"] == "B-A"
    assert v["expires_in"] == 600 and v["formula"] == "H2O"
    assert v["rows"][0]["delta"] == 0.000375
    confirmed = api.grant(v)
    with ZipFile(io.BytesIO(api.call("download", confirmed))) as z:
        assert z.testzip() is None
        files = {name: z.read(name) for name in z.namelist()}
        assert len(files) == len(z.namelist())
    api.call("download", confirmed, 409)
    sums = files.pop("SHA256SUMS").decode().splitlines()
    assert sums == [f"{sha256(buf).hexdigest()}  {path}" for path, buf in sorted(files.items())]
    manifest = json.loads(files["manifest.json"])
    assert manifest["kind"] == "xtb-rrho-pair" and manifest["version"] == __version__
    data = json.loads(files["comparison.json"])
    assert all(data[k] == value for k, value in v.items() if k not in ("expires_in", "preview_id"))
    report = files["report.html"].decode()
    assert "<script" not in report and "href=" not in report and "src=" not in report
    assert all(
        word in report for word in ("B−A", "kJ/mol", "J/(mol·K)", "−TΔS", "101.325", "298.15", "<svg ")
    )
    for token in (
        "PRIVATE",
        "教学模拟",
        "合成夹具",
        v["preview_id"],
        api.a.name,
        api.b.name,
        str(api.a.parent),
    ):
        assert not any(token.encode() in raw for raw in files.values())

    def rows(name):
        return list(csv.DictReader(io.StringIO(files[name + ".csv"].decode("utf-8-sig"))))

    readings = rows("comparison")
    assert len(readings) == 12
    for original, exported in zip(v["rows"], readings, strict=True):
        assert original["key"] == exported["key"] and original["unit"] == exported["unit"]
        assert all(original[k] == float(exported[k]) for k in ("a", "b", "delta"))
    for side, path in (("a", api.a), ("b", api.b)):
        src = v[side]["source"]
        parent, row = json.loads((path / "project.json").read_bytes())["results"]
        assert src["energy_eh"] == row["energy_eh"] and src["source_run_id"] == parent["run_id"]
        assert src["run_id"] in report and src["geometry_sha256"] in report
        assert src["source_sha256"] == manifest["sources"][side] == readings[0]["source_sha256_" + side]
        assert all(src[k] == row[k] for k in ("input_sha256", "output_sha256", "hessian_sha256"))
        assert [float(m["frequency_cm1"]) for m in rows("modes") if m["side"] == side.upper()] == [
            m["frequency_cm1"] for m in row["modes"]
        ]
    assert _project_files(api.a.parent) == before


def test_only_references_and_explicit_conditions_in_same_origin_small_requests(desk):
    api = desk()
    for key, value in (
        ("symmetry_number", True),
        ("symmetry_number", 0),
        ("symmetry_number", None),
        ("energy_eh", -2),
        ("modes", []),
        ("pressure_kpa", 120.0),
        ("name", "PRIVATE"),
        ("masses_amu", [1]),
        ("project_id", "../PRIVATE"),
        ("geometry_sha256", None),
    ):
        api.call(body=dict(api.query, other=dict(api.other, **{key: value})), status=422)
    no_sigma = api.other.copy()
    del no_sigma["symmetry_number"]
    api.call(body=dict(api.query, other=no_sigma), status=422)
    for key, value in (
        ("temperature_k", False),
        ("temperature_k", 5001),
        ("pressure_kpa", 0),
        ("isotopes", {}),
        ("energy_eh", -4),
        ("symmetry_number", "1"),
    ):
        api.call(body=dict(api.query, **{key: value}), status=422)
    for key, value in (
        ("plan_id", "wrong"),
        ("updated_at", "expired"),
        ("run_id", "1" * 12),
        ("geometry_sha256", "f" * 64),
    ):
        api.call(body=dict(api.query, other=dict(api.other, **{key: value})), status=409)
    for key, value in (("plan_id", "wrong"), ("updated_at", "expired")):
        api.call(body=dict(api.query, **{key: value}), status=409)
    preview = api.url + "preview"
    for headers, code in (
        ({"X-MolWeave-Token": "bad"}, 403),
        ({"X-Api-Key": "PRIVATE"}, 422),
        ({"Origin": "https://invalid.example"}, 403),
    ):
        assert api.c.post(preview, json=api.query, headers=headers).status_code == code
    assert api.c.post(preview + "?PRIVATE", json=api.query).status_code == 422
    for body, code in ((" " * 1537, 413), ('{"symmetry_number":2,' + json.dumps(api.query)[1:], 422)):
        assert (
            api.c.post(preview, content=body, headers={"Content-Type": "application/json"}).status_code
            == code
        )
    assert api.call()["ready"]


def test_one_use_per_order_conditions_scope_restart_and_expiry(desk, monkeypatch):
    api, reverse = desk(), desk("b", "a")
    initial = api.grant()
    token = {"preview_id": initial["preview_id"]}
    reverse.call("revoke", token, 409)
    single = api.url.replace("thermo-pair/", "thermo/")
    assert api.c.post(single + "revoke", json=token).status_code == 409
    one = api.c.post(single + "preview", json=api.left | CONDITIONS).json()
    api.call("revoke", {"preview_id": one["preview_id"]}, 409)
    assert api.c.post(single + "revoke", json={"preview_id": one["preview_id"]}).status_code == 200
    reverse.call("download", dict(reverse.query, confirmed=True, **token), 409)
    assert api.call("revoke", token) == {"revoked": True}
    api.call("download", initial, 409)
    for changed, code in (
        ({"confirmed": False}, 403),
        ({"symmetry_number": 1}, 409),
        ({"temperature_k": 300}, 409),
        ({"pressure_kpa": 100}, 409),
        ({"other": dict(api.other, symmetry_number=1)}, 409),
        ({"other": desk("a", "same").other}, 409),
        ({"energy_eh": -4}, 422),
    ):
        grant = api.grant()
        api.call("download", grant | changed, code)
        api.call("download", grant, 409)
    ticket = api.grant()
    with TestClient(
        create_app(api.a.parent), base_url="http://127.0.0.1:8765", client=("127.0.0.1", 4070)
    ) as c:
        c.headers["X-MolWeave-Token"] = c.get("/api/bootstrap").json()["token"]
        reopened = Pair(c, api.a, api.b)
        reopened.call("download", ticket, 409)
        reopened.call("download", reopened.grant())
    monkeypatch.setattr(Previews, "TTL", -1)
    api.call("download", api.grant(), 409)


def _asset(path, suffix):
    project = json.loads((path / "project.json").read_bytes())
    (item,) = [f for f in project["files"] if f["path"].endswith(suffix)]
    return path / "files" / item["bundle"] / item["path"]


def test_both_projects_are_read_again_and_disappearance_is_recoverable(desk):
    api = desk()
    for root, suffix in (
        (api.a, "s1-xtb-frequencies.out"),
        (api.a, "xtb-relax/input/start.xyz"),
        (api.b, "s1-xtb-frequencies-hessian.json"),
        (api.b, "s1-xtb-relax.out"),
        (api.b, "analysis/relaxed.xyz"),
        (api.b, "inputs/xtb/s1-xtb-job.json"),
    ):
        file = _asset(root, suffix)
        original = file.read_bytes()
        grant = api.grant()
        file.write_bytes(original[:-1] + b"?")
        api.call("download", grant, 409)
        file.unlink()
        api.call(status=409)
        file.write_bytes(original)
        api.call("download", grant, 409)
    for path in (api.a / "project.json", api.b / "project.json"):
        original = path.read_bytes()
        for key, value in (
            ("energy_eh", -1),
            ("masses_amu", [16, 1, 1]),
            ("electronic_converged", False),
            ("method", "GFN1-xTB"),
        ):
            edit = json.loads(original)
            edit["results"][-1][key] = value
            path.write_bytes(encode(edit))
            api.call(status=409)
            path.write_bytes(original)
        grant = api.grant()
        # Even a same-revision title edit after preview invalidates the grant.
        path.write_bytes(encode(dict(json.loads(original), name="PRIVATE")))
        api.call("download", grant, 409)
        path.write_bytes(original)
    grant = api.grant()
    moved = api.b.rename(api.b.with_name("removed"))
    api.call("download", grant, 409)
    assert api.call("list", api.left)["total"] == 0
    moved.rename(api.b)
    api.call("download", grant, 409)
    assert api.call()["ready"]


def test_opposite_requests_in_parallel_and_only_one_consumer(desk):
    forward, reverse = desk(), desk("b", "a")
    with ThreadPoolExecutor(max_workers=2) as pool:
        left, right = pool.map(lambda api: api.call(), (forward, reverse))
        assert left["a"] == right["b"] and left["b"] == right["a"]
        assert all(a["delta"] == -b["delta"] for a, b in zip(left["rows"], right["rows"], strict=True))
        grant = forward.grant(left)

        def attempt(_):
            return forward.c.post(forward.url + "download", json=grant).status_code

        assert sorted(pool.map(attempt, range(2))) == [200, 409]
        reverse.call("download", reverse.grant(right))


def test_revoke_or_mutate_while_the_report_is_being_built(desk, monkeypatch):
    api = desk()
    archive = xtb_pair_export.archive
    started = threading.Event()
    release = threading.Event()

    def paused(view):
        result = archive(view)
        started.set()
        assert release.wait(timeout=15)
        return result

    monkeypatch.setattr(xtb_pair_export, "archive", paused)
    grant = api.grant()
    with ThreadPoolExecutor(max_workers=1) as pool:
        result = pool.submit(api.call, "download", grant, 409)
        try:
            assert started.wait(timeout=15)
            api.call("revoke", {"preview_id": grant["preview_id"]})
        finally:
            release.set()
        result.result(timeout=15)
    for path in (api.a / "project.json", api.b / "project.json", _asset(api.b, "analysis/modes.csv")):
        before = path.read_bytes()

        def replace(view, target=path, original=before):
            result = archive(view)
            target.write_bytes(original + b" ")
            return result

        monkeypatch.setattr(xtb_pair_export, "archive", replace)
        api.call("download", api.grant(), 409)
        path.write_bytes(before)
