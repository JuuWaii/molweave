"""Bounded presets, source-specific grants and two independent local path stages."""

import csv
import io
import json
import math
import os
import sys
from itertools import combinations
from zipfile import ZipFile

import pytest

from molweave import path_geometry
from molweave.compute import _process
from tests.compute.path_alkane import starting_pair
from tests.core import test_path_curvature as pc
from tests.core import test_path_neb as pn
from tests.core import test_path_seed as ps

model = pc.model


def molecule(c, carbons, images):
    a, b = starting_pair(carbons)
    q = ps.prepare(c, {"kind": "xyz", "a": a.replace("Initial alkane", "LOCAL-PRIVATE"), "b": b})
    return dict(q, images=images, atoms=[1, 2, 3, 4])


def butane(c):
    q = ps.prepare(c, {"kind": "butane"})
    v = ps.call(c, "inspect", {"source": q["source"]})
    assert v["suggestion"] == {
        "method": "arc",
        "images": 7,
        "atoms": [1, 2, 3, 4],
        "direction": "positive",
    }
    assert v["formula"] == "C4H10" and v["atoms_count"] == 14
    return {**q, **v["suggestion"]}


def test_example_is_only_geometry_and_uses_the_normal_checks(service, monkeypatch):
    c = service[0]
    monkeypatch.delenv("MOLWEAVE_XTB_PYTHON", raising=False)
    monkeypatch.setattr(_process, "execute", lambda *a, **kw: pytest.fail("preview executed"))
    q = butane(c)
    a, b = path_geometry.BUTANE
    other = dict(ps.prepare(c, {"kind": "xyz", "a": a, "b": b}), atoms=q["atoms"])
    assert q["source_digest"] != other["source_digest"]
    v, dl = ps.reviewed(c, q)
    same, _ = ps.reviewed(c, other)
    assert v["frames"] == same["frames"] and 90 < v["turn_deg"] < 130
    p = pn.post(c, "prepare", {"input": q})
    assert not p["runnable"] and p["preview_id"] is None
    cost = p["budget"]
    assert cost == v["budget"] == same["budget"]
    assert not cost["engine_available"] and "tblite" in cost["reason"]
    assert cost["spatial_orbitals"] == 26 and cost["allowed_images"] == [5, 7, 9]
    assert "energy_eh" not in v["frames"][0]
    for flag in ("state_confirmed", "mapping_confirmed"):
        ps.call(c, "preview", {**q, flag: False}, 403)
    ps.call(c, "preview", dict(q, source_digest=other["source_digest"]), 409)
    ps.call(c, "inspect", {"source": {"kind": "butane", "a": a}}, 422)
    # The geometry ticket never authorizes execution. Its proof is independent of engine availability.
    pn.post(c, "start", dl, 409)
    monkeypatch.setenv("MOLWEAVE_XTB_PYTHON", sys.executable)
    blob = ps.call(c, "download", dl)
    with ZipFile(io.BytesIO(blob)) as z:
        assert "正丁烷".encode() in b"".join(z.read(k) for k in z.namelist())
    ps.call(c, "download", dl, 409)
    example = ps.call(c, "inspect", {"source": {"kind": "example"}})
    assert example["suggestion"]["atoms"] == [4, 1, 3, 5]
    assert example["budget"]["engine_available"]
    risk = ps.call(c, "preview", dict(ps.prepare(c), method="linear", direction=None))
    assert not risk["ready"] and "风险" in risk["budget"]["reason"]


@pytest.mark.parametrize(("n", "images", "allowed"), [(6, 9, [5, 7]), (8, 7, [5]), (10, 9, [5])])
def test_over_budget_never_spends_or_forges_a_grant_and_still_exports_geometry(
    service, model, n, images, allowed
):
    c = service[0]
    q = molecule(c, n, images)
    v, dl = ps.reviewed(c, q)
    cost = v["budget"]
    assert cost["allowed_images"] == allowed and "改用" in cost["reason"]
    assert cost["atoms_count"] == 3 * n + 2 and cost["engine_available"]
    assert "改用" in pn.post(c, "prepare", {"input": q}, 422)["error"]
    with ZipFile(io.BytesIO(ps.call(c, "download", dl))) as z:
        assert z.testzip() is None
        assert not any(b"LOCAL-PRIVATE" in z.read(k) for k in z.namelist())
        assert json.loads(z.read("review.json"))["frames"] == v["frames"]
        xyz = z.read("path.xyz").decode()
        assert xyz == "".join(path_geometry.coordinates(f["atoms"]) for f in v["frames"])
        rows = csv.DictReader(io.StringIO(z.read("frames.csv").decode("utf-8-sig")))
        for row, frame in zip(rows, v["frames"], strict=True):
            points = [[a[k] for k in "xyz"] for a in frame["atoms"]]
            assert int(row["image"]) == frame["index"]
            # Here C3-C4 is distinct from the closest contact (unlike the acid exercise).
            assert float(row["kl_Angstrom"]) == pytest.approx(math.dist(points[2], points[3]))
            nearest = min(math.dist(a, b) for a, b in combinations(points, 2))
            assert float(row["nearest_Angstrom"]) == pytest.approx(nearest)
            assert nearest < float(row["kl_Angstrom"])
    offered = dict(q, images=max(allowed))
    v, _ = ps.reviewed(c, offered)
    p = pn.post(c, "prepare", {"input": offered})
    assert p["runnable"] and v["budget"] == p["budget"] and not p["budget"]["reason"]
    assert p["config"]["max_evaluations"] == next(
        r["max_evaluations"] for r in cost["options"] if r["images"] == max(allowed)
    )
    grant = {"input": offered, "confirmed": True, "preview_id": p["preview_id"]}
    pn.post(c, "start", dict(grant, input=q), 422)
    pn.post(c, "start", grant, 409)
    for key, value in (
        ("budget", cost),
        ("max_evaluations", 9000),
        ("log_bytes", None),
        ("allowed_images", [9]),
    ):
        pn.post(c, "prepare", {"input": {**offered, key: value}}, 422)
    assert not model


def check_artifacts(c, q):
    v, _ = ps.reviewed(c, q)
    cost = v["budget"]
    neb, save = pn.run(c, q)
    assert neb["converged"] and neb["peak_index"] == neb["climb_index"]
    request = {"input": q, "neb_task_id": save["task_id"]}
    _, r, d = pc.run(c, request)
    assert r["evaluations"] == cost["curvature"]["max_evaluations"]
    assert len(r["modes"]) == 3 * v["atoms_count"] - 6
    path_blob = pn.post(c, "download", save)
    peak_blob = pc.post(c, "download", d)
    first = pn.unpack(path_blob, neb, save)
    second = pc.check_zip(peak_blob, r, neb, d)
    for doc in (first, second):
        assert {**doc["budget"], "engine_available": True, "reason": ""} == cost
        assert doc["source"]["kind"] == q["source"]["kind"]
    with ZipFile(io.BytesIO(peak_blob)) as z:
        raw = len(z.read("neb/events.jsonl"))
        assert raw == first["raw_log_bytes"] == second["neb_log_bytes"]
        assert raw <= next(t["log_bytes"] for t in cost["options"] if t["images"] == q["images"])
        size = len(z.read("events.jsonl")) + len(z.read("probes.jsonl"))
        assert size == second["raw_log_bytes"] <= cost["curvature"]["log_bytes"]
    pc.post(c, "download", d, 409)
    pn.post(c, "download", save, 409)
    return r


def test_synthetic_larger_stages_replay_without_other_approvals(service, model):
    c = service[0]
    q = molecule(c, 6, 7)
    permit = pn.grant(c, q)
    pn.post(c, "start", dict(permit, input=butane(c)), 409)
    pn.post(c, "start", permit, 409)
    assert not model
    check_artifacts(c, q)
    assert model == ["xtb-neb", "xtb-frequencies", "xtb-peak"]


@pytest.mark.skipif(os.getenv("MOLWEAVE_TEST_XTB") != "1", reason="正丁烷双阶段实算需明确授权")
def test_real_butane_and_unrelaxed_endpoint(service):
    c = service[0]
    r = check_artifacts(c, butane(c))
    assert r["negative_counts"] == [1, 1] and all(s["delta_kj_mol"] < 0 for s in r["sides"])
    assert r["candidate"] is False and r["reasons"]
    raw = molecule(c, 4, 7)
    t = pn.post(c, "start", pn.grant(c, raw))
    tid = {"task_id": t["task_id"]}
    bad = pn.wait(c, tid)
    assert bad["status"] == "failed" and "起点 A" in bad["message"]
    pn.post(c, "review", dict(tid, input=raw), 409)
