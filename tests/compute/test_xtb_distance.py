"""Rigid two-fragment scans. Default tests replay three real water-dimer single points."""

import json
import math
import os
from copy import deepcopy
from hashlib import sha256
from itertools import combinations
from pathlib import Path
from types import SimpleNamespace

import pytest

from molweave import chemistry, compute, ensemble, visual
from molweave.compute import _run
from molweave.compute._common import EH_KJ
from molweave.examples import EXAMPLES

ARCHIVE = Path(__file__).parent / "evidence" / "xtb-gfn2" / "distance"


def case(lithium=False, count=3):
    if lithium:
        project = deepcopy(next(p for p in EXAMPLES if p["name"] == "二甘醇二甲醚与锂离子"))
        project["systems"][0]["fragments"] = [list(range(1, 24)), [24]]
        a, b, start, stop = 2, 24, 2.0, 2.6
    else:
        project = chemistry.xtb_distance_example()
        a, b, start, stop = 1, 4, 2.6, 3.8
    scan = {
        "anchor_a": a,
        "anchor_b": b,
        "start_angstrom": start,
        "stop_angstrom": stop,
        "count": count,
    }
    system = project["systems"][0]
    system["id"] = "s1"
    project.update(
        version="0.7.0", selected_plan_id="xtb-gfn2", structures=[visual.prepare_structure(system)]
    )
    project["plans"] = chemistry.propose_plans(project)
    frames = ensemble.prepare_distance_frames(project, scan=scan)["frames"]
    return project, chemistry.distance_xtb_plan(project), scan, frames


def archived(index, suffix):
    return (ARCHIVE / f"s1-xtb-f{index:02d}{suffix}").read_bytes().replace(b"\r\n", b"\n")


def replay(engine, exe, work, deadline):
    job = (work / "job.json").read_bytes()
    i = json.loads(job)["frame_index"]
    assert engine == "xtb" and job == archived(i, "-job.json")
    (work / "done.json").write_bytes(archived(i, "-raw.json"))
    return archived(i, ".out"), b"", ""


def evidence(folder, results):
    def texts(suffix):
        return [
            (folder / f"s1-xtb-f{i:02d}{suffix}").read_bytes().decode()
            for i in range(1, len(results) + 1)
        ]

    assert [json.loads(s) for s in texts("-result.json")] == results
    return {
        "results": results,
        "jobs": texts("-job.json"),
        "logs": texts(".out"),
        "raw_outputs": texts("-raw.json"),
    }


def compare(p, plan, folder, scan, frames, results):
    path = folder / "compare"
    path.mkdir()
    indices = list(range(1, len(frames) + 1))
    data = ensemble.compare_xtb(
        p, plan, path, source="distance", scan=scan, frames=frames, indices=indices, results=results
    )
    [row] = data["results"]
    row.update(
        source="xtb-batch",
        batch_source="distance",
        plan_id="xtb-gfn2",
        calculation_plan_id="xtb-gfn2",
        indices=indices,
        input_sha256=sha256("".join(frames).encode()).hexdigest(),
    )
    return row


@pytest.fixture
def water(tmp_path, monkeypatch):
    p, plan, scan, frames = case()
    monkeypatch.setattr(_run, "executable", lambda engine: None if engine != "xtb" else "offline")
    monkeypatch.setattr(_run, "execute", replay)
    data = compute.run_xtb_batch(p, plan, tmp_path, frames=frames, scan=scan)
    assert not data["warnings"]
    proof = evidence(tmp_path, data["results"])
    monkeypatch.setattr(_run, "executable", lambda *_: pytest.fail("回放不应探测进程"))
    return p, plan, scan, frames, proof


def test_offline_replay_and_frame_selection(water, tmp_path):
    p, plan, scan, frames, proof = water
    # Key order in JSON objects is immaterial. Job bytes remain canonical.
    compute.verify_xtb_distance(
        p, plan, frames=frames, scan=dict(reversed(list(scan.items()))), **proof
    )
    row = compare(p, plan, tmp_path, scan, frames, proof["results"])
    assert row["complete"] and row["lowest_frame"] == 2
    for i, text in enumerate(proof["jobs"]):
        job = json.loads(text)
        assert job["source_sha256"] == row["source_sha256"]
        assert job["scan"] == scan and job["batch_source"] == "distance"
        assert job["distance_angstrom"] == row["frames"][i]["distance_angstrom"]
        assert job["positions_angstrom"] == coords(frames[i])
    selected = ensemble.prepare_relaxation(
        p, source="batch", batch=row, text="".join(frames), frame_index=3
    )
    assert selected["source_index"] == 3 and selected["xyz"] == frames[2]
    row["frames"][0]["distance_angstrom"] += 0.01
    with pytest.raises(ValueError):
        ensemble.prepare_relaxation(p, source="batch", batch=row, text="".join(frames), frame_index=3)


@pytest.mark.parametrize("field", ["jobs", "logs", "raw_outputs", "results", "frames"])
def test_no_missing_or_swapped_evidence(water, field):
    p, plan, scan, frames, proof = water
    proof["frames"] = frames
    proof[field].reverse()
    with pytest.raises(ValueError):
        compute.verify_xtb_distance(p, plan, scan=scan, **proof)
    proof[field].reverse()
    proof[field].pop()
    with pytest.raises(ValueError):
        compute.verify_xtb_distance(p, plan, scan=scan, **proof)


def test_provenance_and_numerical_consistency(water):
    p, plan, scan, frames, proof = water
    for damage in (
        "source",
        "job",
        "charge",
        "converged",
        "force",
        "energy",
        "scf",
        "versions",
        "conflict",
        "raw",
        "duplicate",
    ):
        changed = deepcopy(proof)
        source = deepcopy(p)
        row = changed["results"][-1]
        if damage == "source":
            # Same atoms and anchors but a different original XYZ and SHA-256.
            source["systems"][0]["text"] += "\n"
            source["structures"] = [visual.prepare_structure(source["systems"][0])]
        elif damage == "job":
            job = json.loads(changed["jobs"][-1])
            job["distance_angstrom"] = 2.5
            changed["jobs"][-1] = _run._json(job).decode()
            row["input_sha256"] = sha256(changed["jobs"][-1].encode()).hexdigest()
        elif damage == "charge":
            row["charge"] = False
        elif damage == "converged":
            row["converged"] = 1
        elif damage == "force":
            row["force_vectors_au"][0][1] += 0.1
        elif damage == "energy":
            row["energy_eh"] = changed["results"][0]["energy_eh"]
        elif damage == "scf":
            row["scf_history_eh"][0] += 0.1
        elif damage in ("versions", "conflict"):
            log = changed["logs"][-1]
            changed["logs"][-1] = (
                log.replace("0.8.0", "0.8.1", 1)
                if damage == "versions"
                else log + "GFN2-xTB energy (Eh) = 0\n"
            )
            row["output_sha256"] = sha256(changed["logs"][-1].encode()).hexdigest()
        else:
            raw = json.loads(changed["raw_outputs"][-1])
            if damage == "raw":
                raw["gradient_eh_bohr"][0][0] += 1e-4
                changed["raw_outputs"][-1] = _run._json(raw).decode()
            else:
                changed["raw_outputs"][-1] = '{\n  "converged": false,' + changed["raw_outputs"][-1][1:]
            row["raw_sha256"] = sha256(changed["raw_outputs"][-1].encode()).hexdigest()
        with pytest.raises(ValueError):
            compute.verify_xtb_distance(source, plan, frames=frames, scan=scan, **changed)


def test_reject_before_first_child(tmp_path, monkeypatch):
    p, plan, scan, frames = case()
    monkeypatch.setattr(_run, "executable", lambda *_: pytest.fail("应在启动前拒绝"))
    # The second fragment's orientation is wrong, even though both anchor positions are exact.
    altered = frames[-1].splitlines()
    altered[-1], altered[-2] = altered[-2], altered[-1]
    for recipe, params, xyz in [
        (plan, None, frames),
        (chemistry.batch_xtb_plan(p), scan, frames),
        (dict(plan, method="GFN1-xTB"), scan, frames),
        (plan, dict(scan, extra=True), frames),
        (plan, dict(scan, anchor_a=True), frames),
        (plan, dict(scan, anchor_a=5), frames),
        (plan, dict(scan, count=2), frames[:2]),
        (plan, dict(scan, count=9), frames * 3),
        (plan, dict(scan, start_angstrom=2.7), frames),
        (plan, dict(scan, stop_angstrom=float("inf")), frames),
        (plan, scan, frames[::-1]),
        (plan, scan, [*frames[:2], "\n".join(altered) + "\n"]),
    ]:
        with pytest.raises(ValueError):
            compute.run_xtb_batch(p, recipe, tmp_path, frames=xyz, scan=params)
    assert not any(tmp_path.iterdir())


@pytest.mark.parametrize("fault", ["crash", "timeout", "truncated", "log", "scc"])
def test_failed_last_point_forbids_ranking_or_selection(tmp_path, monkeypatch, fault):
    p, plan, scan, frames = case()
    now = 0

    def child(engine, exe, work, deadline):
        nonlocal now
        assert deadline == 10
        log, diag, error = replay(engine, exe, work, deadline)
        if json.loads((work / "job.json").read_bytes())["frame_index"] == 3:
            if fault == "crash":
                raise OSError
            if fault == "timeout":
                now = 11
            if fault == "truncated":
                (work / "done.json").write_bytes(b"{")
            if fault == "log":
                log = log.rsplit(b"GFN2-xTB energy", 1)[0]
            if fault == "scc":
                log = b"\n".join(log.splitlines()[:4] + log.splitlines()[-1:]) + b"\n"
        return log, diag, error

    monkeypatch.setattr(_run, "time", SimpleNamespace(monotonic=lambda: now))
    monkeypatch.setattr(_run, "executable", lambda engine: "offline")
    monkeypatch.setattr(_run, "execute", child)
    data = compute.run_xtb_batch(p, plan, tmp_path, frames=frames, scan=scan, timeout=10)
    results = data["results"]
    assert [r["status"] for r in results] == ["success", "success", "failed"]
    assert "energy_eh" not in results[-1] and not (tmp_path / "s1-xtb-f03-raw.json").exists()
    row = compare(p, plan, tmp_path, scan, frames, results)
    assert not row["complete"] and row["lowest_frame"] is row["spread_kj_mol"] is None
    assert not any(r.get("relative_kj_mol") is not None for r in row["frames"])
    assert not list((tmp_path / "compare").glob("*.png"))
    with pytest.raises(ValueError):
        ensemble.prepare_relaxation(p, source="batch", batch=row, text="".join(frames), frame_index=1)


def coords(xyz):
    return [list(map(float, line.split()[1:])) for line in xyz.splitlines()[2:]]


def displaced(xyz, group, direction, h):
    rows = xyz.splitlines()
    for i in group:
        element, *point = rows[i + 1].split()
        rows[i + 1] = (
            element
            + " "
            + " ".join(str(float(x) + h * u) for x, u in zip(point, direction, strict=True))
        )
    return "\n".join(rows) + "\n"


@pytest.mark.skipif(os.getenv("MOLWEAVE_TEST_XTB") != "1", reason="须授权隔离环境的真实片段距离扫描")
@pytest.mark.parametrize("lithium", [False, True])
def test_real_rigid_scan_and_force_projection(tmp_path, lithium):
    p, plan, scan, frames = case(lithium, count=7)
    data = compute.run_xtb_batch(p, plan, tmp_path, frames=frames, scan=scan)
    results = data["results"]
    assert not data["warnings"] and len(results) == len(frames) == 7
    proof = evidence(tmp_path, results)
    compute.verify_xtb_distance(p, plan, frames=frames, scan=scan, **proof)
    batch = compare(p, plan, tmp_path, scan, frames, results)
    system = p["systems"][0]
    groups = system["fragments"]
    start = coords(system["text"])
    a, b = scan["anchor_a"] - 1, scan["anchor_b"] - 1
    length = math.dist(start[a], start[b])
    direction = [(v - u) / length for u, v in zip(start[a], start[b], strict=True)]
    energies = [r["energy_eh"] for r in results]
    assert len(set(energies)) == 7
    reference = (
        [0.0, 0.51753, 0.78784, 3.52738, 7.0242, 11.19017, 15.99327]
        if lithium
        else [7.35929, 0.32239, 0.0, 1.7441, 3.84729, 5.78747, 7.43511]
    )
    assert [(e - min(energies)) * EH_KJ for e in energies] == pytest.approx(reference, abs=0.005)
    for i, (r, row) in enumerate(zip(results, batch["frames"], strict=True)):
        assert r["xyz"] == frames[i]
        pos = coords(r["xyz"])
        target = scan["start_angstrom"] + (scan["stop_angstrom"] - scan["start_angstrom"]) * i / 6
        assert abs(math.dist(pos[b], pos[a]) - target) < 1e-12
        assert abs(row["distance_angstrom"] - target) < 1e-12
        assert row["max_force_eh_bohr"] == pytest.approx(
            max(math.hypot(*v) for v in r["force_vectors_au"])
        )
        assert row["relative_kj_mol"] == pytest.approx((r["energy_eh"] - min(energies)) * EH_KJ)
        assert all(pos[j - 1] == start[j - 1] for j in groups[0])
        for group in groups:
            for j, k in combinations(group, 2):
                assert (
                    abs(math.dist(pos[j - 1], pos[k - 1]) - math.dist(start[j - 1], start[k - 1]))
                    < 1e-12
                )
        for j in groups[1]:
            delta = [v - u for u, v in zip(start[j - 1], pos[j - 1], strict=True)]
            assert delta == pytest.approx([(target - length) * u for u in direction], abs=1e-12)
    # A rigid translation differentiates the total energy along the scan axis.
    # Force components use Eh/bohr, while the independent perturbation uses Å.
    h = 0.001
    perturbed = [displaced(frames[3], groups[1], direction, d) for d in (-h, h)]
    out = tmp_path / "perturbed"
    out.mkdir()
    points = compute.run_xtb_batch(p, chemistry.batch_xtb_plan(p), out, frames=perturbed)
    minus, plus = points["results"]
    slope = (plus["energy_eh"] - minus["energy_eh"]) / (2 * h)
    force = results[3]["force_vectors_au"]
    projected = math.fsum(force[j - 1][k] * direction[k] for j in groups[1] for k in range(3))
    assert slope == pytest.approx(-projected / 0.529177210544, abs=5e-6)


def test_replay_preserves_platform_line_endings(water):
    p, plan, scan, frames, proof = water
    # Simulated CRLF and deferred native stdout. Preserve the actual byte hash.
    lines = proof["logs"][0].splitlines()
    lines.insert(4, lines.pop())
    proof["logs"][0] = "\r\n".join(lines) + "\r\n"
    proof["results"][0]["output_sha256"] = sha256(proof["logs"][0].encode()).hexdigest()
    compute.verify_xtb_distance(p, plan, frames=frames, scan=scan, **proof)
    proof["logs"][0] = proof["logs"][0].replace("\r\n", "\n")
    with pytest.raises(ValueError):
        compute.verify_xtb_distance(p, plan, frames=frames, scan=scan, **proof)


def test_interrupted_result_write_does_not_return_a_batch(tmp_path, monkeypatch):
    p, plan, scan, frames = case()
    save = _run._save

    def interrupted(folder, sid, name, *args):
        if name == "s1-xtb-f03-result.json":
            raise OSError("模拟最后一帧写入中断")
        return save(folder, sid, name, *args)

    monkeypatch.setattr(_run, "executable", lambda engine: "offline")
    monkeypatch.setattr(_run, "execute", replay)
    monkeypatch.setattr(_run, "_save", interrupted)
    with pytest.raises(OSError, match="写入中断"):
        compute.run_xtb_batch(p, plan, tmp_path, frames=frames, scan=scan)
    assert len(list(tmp_path.glob("*-result.json"))) == 2


@pytest.mark.skipif(os.getenv("MOLWEAVE_TEST_XTB") != "1", reason="须授权隔离环境的真实不收敛测试")
def test_last_scc_failure_is_not_a_minimum(tmp_path, monkeypatch):
    p, plan, scan, frames = case()
    build = _run._xtb.frame_jobs

    def fail_last(*args):
        jobs = build(*args)
        # Only this test injects a one-cycle cutoff. No such user parameter exists.
        jobs[-1]["max_iter"] = 1
        return jobs

    monkeypatch.setattr(_run._xtb, "frame_jobs", fail_last)
    data = compute.run_xtb_batch(p, plan, tmp_path, frames=frames, scan=scan)
    results = data["results"]
    assert [r["status"] for r in results] == ["success", "success", "failed"]
    assert (tmp_path / "s1-xtb-f03-stderr.txt").read_bytes().strip() == b"XTB_SCC_NOT_CONVERGED"
    batch = compare(p, plan, tmp_path, scan, frames, results)
    assert not batch["complete"] and batch["lowest_frame"] is None
    assert all(row.get("relative_kj_mol") is None for row in batch["frames"])
