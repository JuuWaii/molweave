"""End-to-end scope, consent and project isolation for Li⁺ counterpoise calculations."""

import csv
import io
import json
import math
import os
import sys
import time
from copy import deepcopy
from hashlib import sha256

import numpy as np
import pytest

from molweave import difference, lithium
from molweave.compute import _run
from molweave.storage import Store
from tests.core.test_lithium import SMALL
from tests.core.test_workbench import archive, submit

PLAN = {"plan_id": lithium.CP}
TASK = f"inputs/{lithium.CP}/s1-pyscf-job.json"
PREVIEW = "/pyscf/li-cp/preview"
RUN = "/pyscf/li-cp/run"


def payload():
    example = deepcopy(SMALL)
    example["direction"] = "Li⁺ 水合固定几何相互作用能与差分电子密度"
    example["systems"][0]["text"] = (
        "4\nsynthetic\nO 0 0 0\nLi 0 -1.95 0\nH 0.757 0.586 0\nH -0.757 0.586 0\n"
    )
    return example


def choose(c, data=None):
    p = submit(c, "/api/projects", **(data or payload()))
    base = "/api/projects/" + p["id"]
    return base, submit(c, base + "/select", **PLAN)


def ticket(c, base):
    view = submit(c, base + PREVIEW, **PLAN)
    return view, dict(PLAN, preview_id=view["preview_id"], confirm_fragments=True, consent=True)


def run(c, base, body, expected):
    job = submit(c, base + RUN, **body)
    end = time.monotonic() + 610
    while job["status"] in {"queued", "running"} and time.monotonic() < end:
        time.sleep(0.04)
        job = c.get("/api/jobs/" + job["id"]).json()
    assert job["status"] == expected, job
    p = c.get(base)
    assert p.status_code == 200, p.text[:200]
    assert c.post(base + RUN, json=body).status_code == 409
    return p.json()


def test_independent_ether_option_without_engine(service, monkeypatch):
    monkeypatch.delenv("MOLWEAVE_PYSCF_PYTHON", raising=False)
    c, boot = service
    example = next(x for x in boot["examples"] if "二甘醇二甲醚" in x["name"])
    base, p = choose(c, {k: v for k, v in example.items() if k != "description"})
    assert p["plans"][0]["id"] == "xtb-gfn2" and p["systems"][0]["fragments"] == []
    assert {lithium.CP, lithium.PLAN} <= {x["id"] for x in p["plans"]}
    assert p["literature"] and not any(x["method_verified"] or x["verified"] for x in p["literature"])
    view, body = ticket(c, base)
    assert not view["ready"] and view["scf_count"] == 5 and view["timeout"] == 600
    assert (
        view["atom_count"] == 24
        and view["electrons"] == 76
        and view["charge"] == view["multiplicity"] == 1
    )
    assert view["reference"] == "RKS" and view["grid_level"] == 3 and not view["density_fitting"]
    assert view["conv_tol"] == 1e-10 and view["max_cycle"] == 80 and view["threads"] == 1
    assert view["cp_fragments"] == [
        {"label": "Li⁺", "atoms": [24], "charge": 1, "multiplicity": 1, "electrons": 2},
        {
            "label": "其余全部",
            "atoms": list(range(1, 24)),
            "charge": 0,
            "multiplicity": 1,
            "electrons": 74,
        },
    ]
    first = c.post(base + RUN, json=body)
    assert first.status_code == 409 and "配置" in first.text
    assert "已失效" in c.post(base + RUN, json=body).text
    assert c.get(base).json() == p
    preview = submit(c, base + "/literature/preview", **PLAN)
    assert "counterpoise correction" in preview["terms"]
    assert c.post(base + "/references", json={"ids": [p["literature"][0]["id"]]}).status_code == 422
    files = archive(c, base)
    assert sha256(files[TASK]).hexdigest() == view["input_sha256"]
    assert json.loads(files[TASK])["cp_fragments"] == view["cp_fragments"]
    assert not json.loads(files["metadata/evidence.json"])
    assert view["preview_id"].encode() not in b"".join(files.values())
    for name in ("report.md", "report.html"):
        report = files[name].decode()
        assert "10.1080/00268977000101561" in report and "10.1039/B508541A" in report
        assert "Li⁺" in report and "5 次" in report and "600 秒" in report


def test_reject_ambiguous_confirmations_and_extra_data(service):
    c, _ = service
    base, p = choose(c)
    _, body = ticket(c, base)
    headers = {"Content-Type": "application/json"}
    for path, query in ((PREVIEW, PLAN), (RUN, body)):
        url = base + path
        assert c.post(url + "?consent=true", json=query).status_code == 422
        assert c.post(url, json=query, headers={"X-Api-Key": "test-only"}).status_code == 422
        raw = json.dumps(query).encode("ascii")
        assert c.post(url, content=b" " * 4096 + raw, headers=headers).status_code == 413
        for prefix in (
            b'{"plan_id":"test-only",',
            b'{"consent":false,',
            b'{"confirm_fragments":false,',
        ):
            r = c.post(url, content=prefix + raw[1:], headers=headers)
            assert r.status_code == 422 and "test-only" not in r.text
    assert c.get(base).json() == p


@pytest.mark.parametrize("conflict", ["M06-2X/6-31G(d) 方法", "water oxidation", "solid phase"])
def test_no_cp_preview_when_explicit_goal_conflicts(service, conflict):
    c, _ = service
    data = payload()
    data["direction"] = "Li+ 固定几何相互作用能，用于 " + conflict
    p = submit(c, "/api/projects", **data)
    assert p["li_cp_reason"] and not any(plan["id"] == lithium.CP for plan in p["plans"])
    base = "/api/projects/" + p["id"]
    assert c.post(base + PREVIEW, json=PLAN).status_code == 409


def test_separate_gates_bound_to_original_and_plan(service, monkeypatch):
    c, _ = service
    monkeypatch.setenv("MOLWEAVE_PYSCF_PYTHON", sys.executable)
    monkeypatch.setattr(_run, "execute", lambda *_: pytest.fail("unexpected execution"))
    base, p = choose(c)
    assert p["plans"][0]["id"] == lithium.CP
    other, _ = choose(c)
    view, body = ticket(c, base)
    assert view["ready"] and view["cp_fragments"][0]["atoms"] == [2]
    for path, change, expected in (
        (PREVIEW, {**PLAN, "charge": 1}, 422),
        (PREVIEW, {"plan_id": lithium.PLAN}, 409),
        ("/pyscf/li/preview", PLAN, 409),
        (RUN, {k: v for k, v in body.items() if k != "confirm_fragments"}, 422),
        (RUN, dict(body, confirm_fragments=False), 403),
        (RUN, dict(body, consent=False), 403),
        (RUN, dict(body, consent=1), 422),
        (RUN, dict(body, confirm_fragments=1), 422),
        (RUN, dict(body, plan_id=lithium.PLAN), 409),
        (RUN, dict(body, timeout=1200), 422),
        (RUN, dict(body, cp_fragments=view["cp_fragments"]), 422),
        ("/pyscf/li/run", {k: v for k, v in body.items() if k != "confirm_fragments"}, 409),
        ("/run", dict(PLAN, engine="pyscf", consent=True), 409),
        ("/run", {"engine": "pyscf", "consent": True}, 409),
        ("/import", {"system_id": "s1", "text": "test"}, 409),
        ("/trajectory", {"system_id": "s1", "text": "test"}, 409),
        ("/cube", {"system_id": "s1", "text": "test", "quantity": "density"}, 409),
    ):
        r = c.post(base + path, json=change)
        assert r.status_code == expected, (path, r.text)
    assert c.get(base).json() == p
    assert c.post(other + RUN, json=body).status_code == 409
    assert c.post(base + RUN, json=body).status_code == 409
    _, old = ticket(c, base)
    submit(c, base + "/references", ids=[])
    assert c.post(base + RUN, json=old).status_code == 409
    _, old = ticket(c, base)
    submit(c, base + "/select", plan_id="xtb-gfn2")
    submit(c, base + "/select", **PLAN)
    assert c.post(base + RUN, json=old).status_code == 409


@pytest.mark.parametrize("target", ["xyz", "input", "cp", "source", "charge", "coord"])
def test_prepared_input_or_origin_altered(service, tmp_path, target):
    c, _ = service
    base, p = choose(c)
    _, body = ticket(c, base)
    store = Store(tmp_path)
    q = store.load(p["id"])
    if target in ("xyz", "input", "source"):
        name = {
            "xyz": "structures/s1/s1.xyz",
            "source": "structures/s1/s1-original.xyz",
            "input": TASK,
        }[target]
        item = next(x for x in q["files"] if x["path"] == name)
        path = store.file(q, item)
        raw = path.read_bytes()
        forged = raw.replace(b"PBE0", b"TEST") if target == "input" else raw.replace(b"0.757", b"0.758")
        assert raw != forged
        path.write_bytes(forged)
        item["sha256"] = sha256(forged).hexdigest()
    elif target == "cp":
        q["plans"][0]["cp_fragments"].reverse()
    elif target == "charge":
        q["systems"][0]["charge"] = 0
    else:
        q["structures"][0]["atoms"][0]["x"] = 0.01
    store.save(q)
    assert c.get(base).status_code == 409
    for path, data in ((PREVIEW, PLAN), (RUN, body), ("/export", {})):
        assert c.post(base + path, json=data).status_code == 409


def test_unavailable_scf_gets_diagnostic_only(service, monkeypatch):
    c, _ = service
    monkeypatch.setenv("MOLWEAVE_PYSCF_PYTHON", sys.executable)
    calls = []

    def failure(engine, exe, work, deadline):
        calls.append((engine, deadline - time.monotonic()))
        return b"", b"fixture", "synthetic timeout"

    monkeypatch.setattr(_run, "execute", failure)
    base, _ = choose(c)
    view, body = ticket(c, base)
    assert view["timeout"] == 600
    p = run(c, base, body, "failed")
    assert len(calls) == 1 and calls[0][0] == "pyscf" and 590 < calls[0][1] <= 600
    (row,) = p["results"]
    assert row["status"] == "failed" and not row["values"]
    assert not {"energy_eh", "interaction_cp_kj_mol", "density_difference"}.intersection(row)
    files = archive(c, base)
    assert not any(f.endswith(".cube") or "/fields/" in f for f in files)
    assert "不能给出可信的相互作用能" in files["report.md"].decode()
    assert (
        c.post(
            base + difference.ACTION, json=dict(PLAN, system_id="s1", run_id=row["run_id"])
        ).status_code
        == 409
    )


@pytest.mark.skipif(os.getenv("MOLWEAVE_TEST_PYSCF") != "1", reason="需单独授权本机 PySCF")
def test_live_li_cp_offline_replay_and_tamper(service, tmp_path, monkeypatch):
    c, _ = service
    base, _ = choose(c)
    preview, body = ticket(c, base)
    p = run(c, base, body, "success")
    monkeypatch.delenv("MOLWEAVE_PYSCF_PYTHON")
    (r,) = p["results"]
    assert r["cp_fragments"] == p["events"][-1]["confirmed_fragments"] == preview["cp_fragments"]
    assert [x["electrons"] for x in r["steps"]] == [12, 2, 2, 10, 10]
    e = [x["energy_eh"] for x in r["steps"]]
    k = r["eh_to_kj_mol"]
    assert math.fsum((e[0], -e[1], -e[3])) * k == pytest.approx(r["interaction_kj_mol"])
    assert math.fsum((e[0], -e[2], -e[4])) * k == pytest.approx(r["interaction_cp_kj_mol"])
    assert r["bsse_kj_mol"] == pytest.approx(17.2098274, abs=1e-4)
    rid = r["run_id"]
    args = dict(PLAN, run_id=rid, system_id="s1")
    v = submit(c, base + difference.ACTION, **args)
    assert v["cp_fragments"] == preview["cp_fragments"]
    assert [a["fragment"] for a in v["atoms"]] == [2, 1, 2, 2]
    assert [a["index"] for a in difference.contact(v["atoms"])] == [2, 1]
    assert c.post(base + "/assistant/preview", json=dict(PLAN, run_id=rid)).status_code == 409
    assert c.post(base + difference.ACTION, json=dict(args, plan_id="pbe0-svp")).status_code == 409
    files = archive(c, base)
    prefix = f"results/{rid}/"
    grid = np.fromstring(
        b" ".join(files[prefix + "output/s1-pyscf-difference.cube"].splitlines()[10:]), sep=" "
    ).reshape((65,) * 3)
    line = submit(c, base + difference.LINE_ACTION, **args, a=2, b=1)
    assert line["cp_fragments"] == preview["cp_fragments"]
    derived = f"derived/{rid}/density-line/line.json"
    data = json.loads(files[derived])
    assert all(line[k] == data[k] for k in line)
    assert data["selection"] == "nearest Li to O" and b"water" not in files[derived].lower()
    assert b"Li2" in files["report.html"]
    folder = prefix + "fields/s1-difference/"
    for n, axis in enumerate("xyz"):
        view = submit(c, base + difference.ACTION, **args, axis=axis, index=27)
        np.testing.assert_array_equal(np.array(view["values"]), grid.take(26, axis=n).T)
    steps = list(csv.DictReader(io.StringIO(files[folder + "cp-energies.csv"].decode("utf-8-sig"))))
    assert [float(row["energy_Eh"]) for row in steps] == e
    assert [x["basis_on"] for x in steps] == ["AB", "A", "AB", "B", "AB"]
    summary = json.loads(files[folder + "summary.json"])
    assert summary["interaction"]["bsse_kj_mol"] == r["bsse_kj_mol"]
    assert summary["projection_indices"] == [2, 1]
    assert all(
        b"water" not in files[folder + n].lower()
        for n in ("difference.svg", "difference.vmd", "summary.json")
    )
    assert "每片水" not in files["report.html"].decode()
    assert "ghost_1" in files["report.html"].decode()
    assert preview["preview_id"].encode() not in b"".join(files.values())
    store = Store(tmp_path)
    original = store.load(p["id"])
    for edit in ("fragments", "value", "event", "file"):
        q = deepcopy(original)
        if edit == "fragments":
            q["results"][0]["cp_fragments"][0]["charge"] = 0
        elif edit == "value":
            q["results"][0]["interaction_kj_mol"] += 2
        elif edit == "event":
            q["events"][-1].pop("confirmed_fragments")
        else:
            item = next(f for f in q["files"] if f["path"] == folder + "cp-energies.csv")
            store.file(q, item).write_bytes(b"corrupt")
        store.save(q)
        assert c.get(base).status_code == 409
        assert c.post(base + difference.ACTION, json=args).status_code == 409
        assert c.post(base + difference.LINE_ACTION, json=dict(args, a=2, b=1)).status_code == 409
        assert c.post(base + "/export", json={}).status_code == 409
