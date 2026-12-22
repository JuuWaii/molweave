"""End-to-end ALPB authorization, replay, attribution and failure handling."""

import csv
import json
from hashlib import sha256
from pathlib import Path

import pytest

from molweave import assistant, compute, solvation
from molweave.compute import _alpb
from molweave.models import AlpbPreview
from molweave.storage import Conflict, Store
from tests.core.test_frequencies import _file
from tests.core.test_relaxation import Desk, requires_xtb

ROUTE = "/xtb/alpb"
ARGS = {"plan_id": "xtb-alpb", "solvent": "acetonitrile"}
EXAMPLE = "聚醚锂与乙腈溶剂对照"
ARCHIVE = Path(__file__).parents[1] / "compute/evidence/xtb-alpb"


class PairDesk(Desk):
    def __init__(self, service, payload=None):
        self.c, self.boot = service
        self.url = "/api/projects"
        if payload is None:
            example = next(e for e in self.boot["examples"] if e["name"] == EXAMPLE)
            payload = {k: v for k, v in example.items() if k != "description"}
        self.url += "/" + self.post("", payload)["id"]
        self.plan = ARGS["plan_id"]
        self.original = self.post("/select", {"plan_id": self.plan})


def _simulator(monkeypatch, failure=None):
    """Replace only process execution, replay the public evidence for this exact input."""
    calls = []

    def execute(engine, exe, work, deadline):
        job = (work / "job.json").read_bytes()
        medium = json.loads(job)["medium"]
        calls.append(medium)
        if medium == failure:
            return b"test failure\n", b"diagnostic", "模拟电子未收敛"

        def archived(suffix):
            return (ARCHIVE / f"s1-xtb-{medium}{suffix}").read_bytes().replace(b"\r\n", b"\n")

        assert engine == "xtb-alpb" and archived("-job.json") == job
        (work / "done.json").write_bytes(archived("-raw.json"))
        return archived(".out"), b"", ""

    monkeypatch.setattr(compute, "capabilities", lambda: {"xtb": {"available": True}})
    monkeypatch.setattr(_alpb, "executable", lambda engine: "fixture")
    monkeypatch.setattr(_alpb, "execute", execute)
    return calls


def test_offline_preview_orientations_and_isolation(service, monkeypatch):
    monkeypatch.delenv("MOLWEAVE_XTB_PYTHON", raising=False)
    monkeypatch.setattr(_alpb, "execute", lambda *_: pytest.fail("unexpected process"))
    d = PairDesk(service)
    s = d.original["systems"][0]
    g = d.original["structures"][0]
    assert d.boot["examples"][14]["name"] == EXAMPLE
    assert d.boot["alpb_solvents"]["acetonitrile"] == "乙腈"
    body, v = d.approve(ROUTE, solvent=ARGS["solvent"])
    assert v["ready"] is False and v["media"] == ["gas", "alpb"]
    assert v["point_count"] == 2 and v["timeout"] == 600
    assert v["accuracy"] == 0.1 and v["max_iter"] == 250 and v["electronic_temperature_k"] == 300
    assert v["xyz"] == g["xyz"] and v["sha256"] == sha256(g["xyz"].encode()).hexdigest()
    assert v["source_sha256"] == sha256(s["text"].encode()).hexdigest()
    assert v["charge"] == 1 and v["multiplicity"] == 1 and v["atom_count"] == 24
    assert v["convention"] == "gsolv" and "整体取向" in "".join(v["warnings"])
    files = d.archive()
    for medium in v["media"]:
        raw = files[f"inputs/xtb-alpb/s1-xtb-{medium}-job.json"]
        assert sha256(raw).hexdigest() == v["input_sha256"][medium]
        job = json.loads(raw)
        assert job["medium"] == medium and job["geometry_sha256"] == v["sha256"]
        assert job.get("solvent") == ("acetonitrile" if medium == "alpb" else None)
    assert json.loads(files["manifest.json"])["xtb_alpb_count"] == 0
    d.post(ROUTE + "/run", body, 409)
    d.post(ROUTE + "/run", dict(body, consent=False), 403)
    for key, val in (
        ("solvent", ["water", "acetone"]),
        ("solvent", "乙腈"),
        ("solvent", ""),
        ("solvent", None),
        ("convention", "bar1mol"),
        ("engine", "xtb"),
        ("timeout", 601),
        ("accuracy", 1),
        ("point_count", 1),
        ("xyz", v["xyz"]),
        ("medium", "gas"),
        ("path", "li.xyz"),
        ("charge", 0),
        ("multiplicity", 3),
    ):
        d.post(ROUTE + "/preview", {**ARGS, key: val}, 422)
        d.post(ROUTE + "/run", {**body, key: val}, 422)
    for target in ("methanol", "unknown", "gas"):
        d.post(ROUTE + "/preview", dict(ARGS, solvent=target), 409)
        d.post(ROUTE + "/run", dict(body, solvent=target), 409)
    d.post("/run", {"plan_id": d.plan, "consent": True, "engine": d.plan}, 422)
    d.post("/run", {"plan_id": d.plan, "consent": True, "engine": "xtb"}, 409)
    d.post("/xtb/preview", {"plan_id": d.plan, "source": "xyz", "text": v["xyz"] * 2}, 409)
    d.post("/xtb/relax/preview", {"plan_id": d.plan, "source": "structure"}, 409)
    d.post("/xtb/frequencies/preview", {"plan_id": d.plan, "source_run_id": "a" * 12}, 409)
    for path in ("/trajectory", "/import", "/cube"):
        params = {"system_id": "s1", "text": "external"}
        if path == "/cube":
            params["quantity"] = "orbital"
        d.post(path, params, 409)
    assert d.read() == d.original
    other = Desk(service, "四水合")
    other.post(ROUTE + "/preview", {**ARGS, "plan_id": other.plan}, 409)


def test_pair_requires_unchanged_review_and_single_project(service, monkeypatch, tmp_path):
    calls = _simulator(monkeypatch)
    a, b = PairDesk(service), PairDesk(service)
    body, view = a.approve(ROUTE, solvent=ARGS["solvent"])
    b.post(ROUTE + "/run", body, 409)
    a.post(ROUTE + "/run", body, 409)
    fresh, _ = a.approve(ROUTE, solvent=ARGS["solvent"])
    a.post("/references", {"ids": []})
    a.post(ROUTE + "/run", fresh, 409)
    p = b.original
    store = Store(tmp_path)
    current = store.load(p["id"])
    pair = solvation.prepare(store, current, AlpbPreview(**ARGS))
    for suffix in ("s1-original.xyz", "s1.xyz", "s1-xtb-gas-job.json", "s1-xtb-alpb-job.json"):
        path = _file(tmp_path, p, suffix)
        saved = path.read_bytes()
        path.write_bytes(saved + b" ")
        with pytest.raises(Conflict):
            solvation.run(store, current, pair)
        b.post(ROUTE + "/preview", ARGS, 409)
        path.write_bytes(saved)
    assert view["ready"] and calls == [] and b.read() == p


@pytest.mark.parametrize("failure", ["gas", "alpb"])
def test_failed_single_point_blocks_delta_and_keeps_diagnostics(service, monkeypatch, failure):
    calls = _simulator(monkeypatch, failure)
    d = PairDesk(service)
    body, _ = d.approve(ROUTE, solvent=ARGS["solvent"])
    p = d.job(ROUTE + "/run", body, "failed")
    assert calls == (["gas"] if failure == "gas" else ["gas", "alpb"])
    (row,) = p["results"]
    assert row["status"] == "failed" and row["complete"] is False
    assert row["delta_kj_mol"] is row["delta_eh"] is None
    assert all("减气相" not in x["label"] for x in row["values"])
    assert row[failure]["energy_eh"] is None and "未收敛" in "".join(row["warnings"])
    assert not any(f["scope"] == "result" for f in p["figures"])
    files = d.archive()
    prefix = f"results/{row['run_id']}/xtb-alpb/"
    assert files[prefix + f"output/s1-xtb-{failure}-stderr.txt"] == b"diagnostic"
    assert json.loads(files["manifest.json"])["xtb_alpb_count"] == 1
    records = json.loads(files[prefix + "records/points.json"])
    assert len(records) == 2 and records[-1]["converged"] is False
    csv_data = files[prefix + "comparison/s1-xtb-alpb-comparison.csv"].decode("utf-8-sig")
    assert all(r["delta_eh"] == r["delta_kj_mol"] == "" for r in csv.DictReader(csv_data.splitlines()))
    assert "未计算差值" in files["report.html"].decode()
    d.post("/assistant/preview", {"plan_id": d.plan, "run_id": row["run_id"]}, 409)
    d.post(ROUTE + "/run", body, 409)


def test_archived_pair_offline_recheck_and_result_privacy(service, monkeypatch, tmp_path):
    calls = _simulator(monkeypatch)
    d = PairDesk(service)
    body, view = d.approve(ROUTE, solvent=ARGS["solvent"])
    p = d.job(ROUTE + "/run", body)
    d.post(ROUTE + "/run", body, 409)
    (row,) = p["results"]
    assert p["structures"] == d.original["structures"] and p["literature"] == d.original["literature"]
    assert row["complete"] and row["status"] == "success" and row["source"] == row["engine"] == d.plan
    assert row["delta_eh"] == row["alpb"]["energy_eh"] - row["gas"]["energy_eh"]
    assert row["delta_kj_mol"] == pytest.approx(-198.82835, abs=2e-4)
    assert row["geometry_sha256"] == view["sha256"] and row["source_sha256"] == view["source_sha256"]
    monkeypatch.setattr(compute, "capabilities", lambda: {"xtb": {"available": False}})
    files = d.archive()
    prefix = f"results/{row['run_id']}/xtb-alpb/"
    assert files[prefix + "input/geometry.xyz"] == view["xyz"].encode()
    assert body["preview_id"].encode() not in b"".join(files.values())
    assert json.loads(files[prefix + "records/comparison.json"]) == row
    report = files["report.html"].decode()
    # Whole numeric cells set the minimum column width; narrow tables already scroll.
    assert "td,th{overflow-wrap:break-word;" in report
    assert "整体取向" in report and "-198.8 kJ/mol" in report
    assert str(row["delta_kj_mol"]) not in report and "逐原子部分电荷范围" in report
    assert "gsolv" in files["report.md"].decode()
    assert json.loads(files["manifest.json"])["xtb_alpb_count"] == 1
    ids = {"plan_id": d.plan, "run_id": row["run_id"]}
    d.post("/assistant/preview", dict(ids, include_system=True), 409)
    preview = d.post("/assistant/preview", ids)
    assert (
        not preview["evidence_ids"] and preview["result_summary"]["delta_kj_mol"] == row["delta_kj_mol"]
    )
    assert all(
        str(x) not in str(preview["messages"])
        for x in (
            p["id"],
            row["run_id"],
            view["sha256"],
            view["system_name"],
            "atomic_charges_e",
            "geometry_sha256",
            "s1-xtb",
            str(row["gas"]["energy_eh"]),
            "MolWeave contributors",
        )
    )
    monkeypatch.setattr(
        assistant, "advise", lambda *_a, **_kw: pytest.fail("unverified outbound request")
    )
    for suffix in (
        "input/snapshot.json",
        "comparison/s1-xtb-alpb-atoms.csv",
        "comparison/s1-xtb-alpb-comparison.png",
        "input/geometry.xyz",
        "output/s1-xtb-gas-raw.json",
        "output/s1-xtb-alpb.out",
        "output/s1-xtb-alpb-job.json",
        "records/comparison.json",
        "records/points.json",
    ):
        path = _file(tmp_path, p, suffix)
        saved = path.read_bytes()
        path.write_bytes(saved + b" ")
        d.post("/export", {}, 409)
        d.post("/assistant/preview", ids, 409)
        d.post("/assistant", {**ids, "consent": True, "preview_id": preview["preview_id"]}, 409)
        path.write_bytes(saved)
    store = Store(tmp_path)
    for field, bad in (
        ("complete", 1),
        ("source", "xtb"),
        ("solvent", "water"),
        ("delta_eh", 0),
        ("status", "failed"),
    ):
        current = store.load(p["id"])
        copy = {**current["results"][0], field: bad}
        with pytest.raises(Conflict):
            solvation.verified(store, current, copy)
    assert calls == ["gas", "alpb"] and d.read() == p


@requires_xtb
@pytest.mark.parametrize("neutral", [False, True])
def test_two_live_solvent_pairs(service, neutral):
    payload = None
    if neutral:
        payload = {
            "name": "水分子的水介质对照",
            "direction": "GFN2-xTB ALPB 溶剂效应",
            "solvent": "水",
            "systems": [
                {
                    "name": "水",
                    "format": "xyz",
                    "text": "3\nGeometry\nO 0 0 0\nH 0.957 0 0\nH -0.239 0.927 0",
                    "charge": 0,
                    "multiplicity": 1,
                }
            ],
        }
    desk = PairDesk(service, payload)
    args, view = desk.approve(ROUTE, solvent="water" if neutral else "acetonitrile")
    assert view["ready"]
    p = desk.job(ROUTE + "/run", args)
    (row,) = p["results"]
    assert row["delta_kj_mol"] == pytest.approx(-37.97357 if neutral else -198.82835, abs=0.005)
    for medium in view["media"]:
        side = row[medium]
        assert sum(side["atomic_charges_e"]) == pytest.approx(view["charge"], abs=1e-5)
        assert len(side["force_vectors_au"]) == view["atom_count"]
    files = desk.archive()
    assert sum(k.endswith(".png") and "/comparison/" in k for k in files) == 2
    assert sum(k.endswith(".csv") and "/comparison/" in k for k in files) == 2
