"""Authenticated frame calculations. Offline tests replay real archived tblite outputs."""

import copy
import json
import math
import os
import sys
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace

import pytest

from molweave import chemistry, compute, ensemble, visual
from molweave.compute import _run
from molweave.compute._common import EH_KJ
from molweave.examples import EXAMPLES

ARCHIVE = Path(__file__).parent / "evidence" / "xtb-gfn2" / "batch"
LIVE = pytest.mark.skipif(
    os.getenv("MOLWEAVE_TEST_XTB") != "1", reason="需单独授权隔离环境的真实批次复算"
)


def example(rdkit=False):
    name = "丁烷" if rdkit else "二甘醇二甲醚与锂离子"
    p = copy.deepcopy(next(ex for ex in EXAMPLES if ex["name"] == name))
    p["systems"][0].update(id="s1", fragments=[])
    p.update(
        version="0.2.0",
        selected_plan_id="rdkit-conformers" if rdkit else "xtb-gfn2",
        structures=[visual.prepare_structure(p["systems"][0])],
    )
    p["plans"] = chemistry.propose_plans(p)
    return p


@pytest.fixture
def glyme():
    p = example()
    frames = ensemble.prepare_xtb_frames(p, text=chemistry.xtb_batch_example())["frames"]
    return p, chemistry.batch_xtb_plan(p), frames


def record(number, suffix):
    return (ARCHIVE / f"s1-xtb-f{number:02d}{suffix}").read_bytes().replace(b"\r\n", b"\n")


def replay(engine, exe, work, deadline):
    payload = (work / "job.json").read_bytes()
    i = json.loads(payload)["frame_index"]
    assert engine == "xtb" and payload == record(i, "-job.json")
    (work / "done.json").write_bytes(record(i, "-raw.json"))
    return record(i, ".out"), b"", ""


def check_glyme(out, info, frames):
    assert not info["warnings"]
    results = info["results"]
    assert len(results) == 3
    assert len({r["input_sha256"] for r in results}) == 3
    assert len({r["output_sha256"] for r in results}) == 3
    assert len({r["raw_sha256"] for r in results}) == 3
    for i, r in enumerate(results, 1):
        assert r["frame_index"] == i and r["engine"] == "xtb" and r["status"] == "success"
        assert r["charge"] == 1 and r["multiplicity"] == 1 and r["atom_count"] == 24
        assert abs(math.fsum(r["atomic_charges_e"]) - 1) < 1e-5
        assert r["xyz"] == frames[i - 1]
        assert r["frame_sha256"] == r["xyz_sha256"] == sha256(frames[i - 1].encode()).hexdigest()
        stem = f"s1-xtb-f{i:02d}"
        assert r["job_label"] == stem
        assert json.loads((out / (stem + "-result.json")).read_bytes()) == r
        assert (out / (stem + "-job.json")).read_bytes() == record(i, "-job.json")
        raw = json.loads((out / (stem + "-raw.json")).read_bytes())
        assert raw["input_sha256"] == r["input_sha256"]
        assert raw["energy_eh"] == r["energy_eh"]
        assert [[-v for v in row] for row in raw["gradient_eh_bohr"]] == r["force_vectors_au"]
        for suffix, key in [
            ("-job.json", "input"),
            ("-raw.json", "raw"),
            (".out", "output"),
            (".xyz", "xyz"),
        ]:
            data = (out / (stem + suffix)).read_bytes()
            assert sha256(data).hexdigest() == r[key + "_sha256"]
    assert {f["path"] for f in info["files"]} == {p.name for p in out.iterdir()}
    for f in info["files"]:
        assert f["sha256"] == sha256((out / f["path"]).read_bytes()).hexdigest()
        assert f["path"].startswith(f"s1-xtb-f{f['frame_index']:02d}")
    energies = [r["energy_eh"] for r in results]
    assert energies == pytest.approx([-32.12154977918, -32.11953819213, -32.11499923092], abs=1e-6)
    assert [(e - min(energies)) * EH_KJ for e in energies] == pytest.approx(
        [0, 5.281421, 17.198462], abs=0.005
    )


def test_replay_and_provenance(glyme, monkeypatch, tmp_path):
    p, plan, frames = glyme
    original = copy.deepcopy(glyme)
    folders, deadlines = [], []

    def execute(engine, exe, work, deadline):
        assert not any(d.exists() for d in folders)
        folders.append(work)
        deadlines.append(deadline)
        return replay(engine, exe, work, deadline)

    monkeypatch.setenv("MOLWEAVE_XTB_PYTHON", sys.executable)
    monkeypatch.setattr(_run, "execute", execute)
    info = compute.run_xtb_batch(p, plan, tmp_path, frames=frames)
    assert len(set(folders)) == 3 and len(set(deadlines)) == 1 and not any(d.exists() for d in folders)
    assert original == glyme
    check_glyme(tmp_path, info, frames)


@pytest.mark.parametrize(
    "case",
    [
        "one",
        "nine",
        "total",
        "old_selection",
        "tampered_plan",
        "solvent",
        "unknown_charge",
        "multiplicity",
        "charge",
        "periodic",
        "nan",
        "short",
        "reorder",
        "close",
        "wrong_type",
    ],
)
def test_all_inputs_checked_before_first_child(glyme, case, monkeypatch, tmp_path):
    p, plan, frames = glyme
    lines = frames[2].splitlines()
    if case == "one":
        frames = frames[:1]
    elif case == "nine":
        frames *= 3
    elif case == "total":
        # 130 H atoms per nonperiodic input, eight frames exceed the 1024-position budget.
        p["name"] = "有限簇"
        p["direction"] = "GFN2-xTB 单点"
        st = p["systems"][0]
        st.update(
            name=p["name"], charge=0, text="130\nTest\n" + "".join(f"H {i} 0 0\n" for i in range(130))
        )
        p.update(structures=[visual.prepare_structure(st)])
        p["plans"] = chemistry.propose_plans(p)
        plan = chemistry.batch_xtb_plan(p)
        frames = [st["text"]] * 8
    elif case == "old_selection":
        p["selected_plan_id"] = "hf-sto3g"
    elif case == "tampered_plan":
        plan["method"] = "GFN1-xTB"
    elif case == "solvent":
        p["solvent"] = "水"
    elif case == "unknown_charge":
        p["systems"][0]["charge"] = None
    else:
        if case == "multiplicity":
            lines[1] = lines[1].replace("multiplicity=1", "multiplicity=3")
        elif case == "charge":
            lines[1] = lines[1].replace("charge=1", "charge=-1")
        elif case == "periodic":
            lines[1] += ' pbc="T T T"'
        elif case == "nan":
            lines[-1] = "Li nan 0 0"
        elif case == "short":
            lines.pop()
        elif case == "reorder":
            lines[2], lines[3] = lines[3], lines[2]
        elif case == "close":
            x, y, z = map(float, lines[2].split()[1:])
            lines[-1] = f"Li {x + 0.45} {y} {z}"
        frames[-1] = Path("input.xyz") if case == "wrong_type" else "\n".join(lines) + "\n"

    monkeypatch.setattr(_run, "executable", lambda *_: pytest.fail("invalid batch reached engine"))
    with pytest.raises(ValueError, match="1024" if case == "total" else None):
        compute.run_xtb_batch(p, plan, tmp_path, frames=frames)
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("timeout", [0, 601, True, 0.5])
def test_budget(glyme, timeout, tmp_path):
    p, plan, frames = glyme
    with pytest.raises(ValueError, match="600"):
        compute.run_xtb_batch(p, plan, tmp_path, frames=frames, timeout=timeout)
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("case", ["stale_raw", "stale_log", "scc", "launch", "late"])
def test_failed_frame_preserves_other_records(glyme, tmp_path, monkeypatch, case):
    p, plan, frames = glyme
    now = [53.0]
    calls = []

    def execute(engine, exe, work, deadline):
        assert deadline == 54.0
        calls.append(json.loads((work / "job.json").read_bytes())["frame_index"])
        if calls[-1] != 2:
            return replay(engine, exe, work, deadline)
        if case == "launch":
            raise RuntimeError("do not include raw exceptions")
        if case == "scc":
            return b"unfinished", b"XTB_SCC_NOT_CONVERGED\n", "电荷自洽未收敛。"
        if case == "late":
            now[0] = deadline + 0.001
        log, diag, reason = replay(engine, exe, work, deadline)
        if case == "stale_log":
            log = record(1, ".out")
        if case == "stale_raw":
            (work / "done.json").write_bytes(record(1, "-raw.json"))
        return log, diag, reason

    monkeypatch.setattr(_run, "time", SimpleNamespace(monotonic=lambda: now[0]))
    monkeypatch.setattr(_run, "execute", execute)
    monkeypatch.setenv("MOLWEAVE_XTB_PYTHON", sys.executable)
    info = compute.run_xtb_batch(p, plan, tmp_path, frames=frames, timeout=1)
    first, failed, last = info["results"]
    assert first["status"] == "success" and first["frame_index"] == 1
    assert failed["status"] == "failed" and failed["frame_index"] == 2 and not failed["values"]
    assert "energy_eh" not in failed and "raw_sha256" not in failed
    assert info["warnings"] and "raw exceptions" not in str(info)
    assert not (tmp_path / "s1-xtb-f02-raw.json").exists()
    assert (tmp_path / "s1-xtb-f02-job.json").exists() and (tmp_path / "s1-xtb-f02.xyz").exists()
    assert last["frame_index"] == 3
    if case == "late":
        assert calls == [1, 2] and last["status"] == "failed" and "未启动" in last["summary"]
        assert "energy_eh" not in last and "output_sha256" not in last
        assert not (tmp_path / "s1-xtb-f03.out").exists()
    else:
        assert calls == [1, 2, 3] and last["status"] == "success"
    assert all("relative_kj_mol" not in r and "lowest_frame" not in r for r in info["results"])
    comparison = tmp_path / "comparison"
    comparison.mkdir()
    [summary] = ensemble.compare_xtb(
        p, plan, comparison, frames=frames, indices=[1, 2, 3], source="xyz", results=info["results"]
    )["results"]
    assert not summary["complete"] and summary["status"] == "failed"
    assert summary["lowest_frame"] is summary["spread_kj_mol"] is None
    assert all(row["relative_kj_mol"] is None for row in summary["frames"])
    assert not list(comparison.glob("*lowest*"))


def test_disappeared_engine_keeps_reproduction_files(glyme, tmp_path, monkeypatch):
    p, plan, frames = glyme
    monkeypatch.delenv("MOLWEAVE_XTB_PYTHON", raising=False)
    info = compute.run_xtb_batch(p, plan, tmp_path, frames=frames)
    assert all(r["status"] == "failed" and "未启动" in r["summary"] for r in info["results"])
    assert len(list(tmp_path.glob("*-job.json"))) == len(frames) == len(info["results"])


@LIVE
def test_real_three_glyme_frames(glyme, tmp_path):
    p, plan, frames = glyme
    info = compute.run_xtb_batch(p, plan, tmp_path, frames=frames)
    check_glyme(tmp_path, info, frames)


@LIVE
@pytest.mark.parametrize("version", ["0.1.0", "0.2.0"])
def test_real_rdkit_representatives(tmp_path, version):
    p = example(rdkit=True)
    p["version"] = version
    if version == "0.1.0":
        # The 0.1 schema predates the recipe marker.
        for pl in p["plans"]:
            pl.pop("recipe_version", None)
    selected = next(pl for pl in p["plans"] if pl["id"] == "rdkit-conformers")
    source = tmp_path / "rdkit"
    source.mkdir()
    data = ensemble.run_calculation(p, selected, source, engine="rdkit", inputs=[])
    p["results"] = data["results"]
    original = copy.deepcopy(p)
    frames = ensemble.prepare_xtb_frames(
        p,
        text=(source / "s1-conformers.xyz").read_text(encoding="utf8"),
        source="rdkit",
        indices=[2, 1],
    )
    assert frames["indices"] == [2, 1]
    plan = chemistry.batch_xtb_plan(p)
    info = compute.run_xtb_batch(p, plan, tmp_path, frames=frames["frames"])
    assert p == original and not info["warnings"]
    a, b = info["results"]
    assert [r["xyz"] for r in (a, b)] == frames["frames"]
    assert [a["frame_index"], b["frame_index"]] == [1, 2]
    assert a["engine"] == b["engine"] == "xtb" and a["method"] == b["method"] == "GFN2-xTB"
    assert (a["energy_eh"] - b["energy_eh"]) * EH_KJ == pytest.approx(2.486, abs=0.05)


@LIVE
def test_repeated_geometry_separate_processes_and_fragment_charges(glyme, tmp_path, monkeypatch):
    p, _, frames = glyme
    groups = [list(range(1, 24)), [24]]
    p["systems"][0]["fragments"] = groups
    p["structures"][0]["fragments"] = groups
    p["plans"] = chemistry.propose_plans(p)
    plan = chemistry.batch_xtb_plan(p)
    execute = _run.execute
    folders = []

    def observe(engine, exe, work, deadline):
        folders.append(work)
        return execute(engine, exe, work, deadline)

    monkeypatch.setattr(_run, "execute", observe)
    info = compute.run_xtb_batch(p, plan, tmp_path, frames=[frames[0], frames[0]])
    a, b = info["results"]
    assert len(set(folders)) == len(folders) == 2
    assert a["input_sha256"] != b["input_sha256"] and a["frame_sha256"] == b["frame_sha256"]
    assert a["energy_eh"] == pytest.approx(b["energy_eh"], abs=1e-8)
    for r in (a, b):
        assert r["fragments"] == groups and r["fragment_charges_e"] == pytest.approx(
            [0.32333419, 0.67666581], abs=1e-5
        )


@LIVE
def test_real_middle_nonconvergence(glyme, tmp_path, monkeypatch):
    p, plan, frames = glyme
    build = _run._xtb.frame_jobs

    def one_cycle_in_middle(*args):
        jobs = build(*args)
        # Test-only fault injection. Users cannot change the worker's iteration limit.
        jobs[1]["max_iter"] = 1
        return jobs

    monkeypatch.setattr(_run._xtb, "frame_jobs", one_cycle_in_middle)
    info = compute.run_xtb_batch(p, plan, tmp_path, frames=frames)
    first, middle, last = info["results"]
    assert first["status"] == last["status"] == "success"
    assert middle["status"] == "failed" and "未收敛" in middle["summary"]
    assert "energy_eh" not in middle and "relative_kj_mol" not in first
    assert (tmp_path / "s1-xtb-f02-stderr.txt").read_bytes().strip() == b"XTB_SCC_NOT_CONVERGED"
    assert not (tmp_path / "s1-xtb-f02-raw.json").exists()
