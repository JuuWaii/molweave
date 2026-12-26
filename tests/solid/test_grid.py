"""Offline CP2K grid experiment, with synthetic output and a test-only Python process."""

import csv
import json
import math
import os
import runpy
import subprocess
import sys
import threading
import time
from copy import deepcopy
from hashlib import sha256
from pathlib import Path

import pytest

from molweave import solid
from molweave.solid import _process, _run

FIXTURE = Path(__file__).with_name("grid_fixture.py").resolve()
output = runpy.run_path(str(FIXTURE))["output"]
EV = 27.211386245981
BOHR = 0.529177210544


def never(*args, **kwargs):
    pytest.fail("Unexpected attempt to execute a calculation")


def rows(path):
    with path.open(encoding="utf-8", newline="") as file:
        return list(csv.DictReader(file))


@pytest.fixture
def local(configured, monkeypatch):
    calls = []

    def invoke(exe, data, work, deadline, *, cancelled):
        payload = (work / "input.inp").read_bytes()
        calls.append((work, payload, deadline))
        return output(payload), b"", ""

    monkeypatch.setattr(_process, "execute", invoke)
    return calls


def run(p, plan, out, **kw):
    kw.setdefault("cancelled", lambda: False)
    return solid.run_grid(p, plan, out, **kw)


@pytest.mark.parametrize("d3", [False, True])
def test_offline_generation_matches_single_deck_except_name_and_two_values(project, monkeypatch, d3):
    p, plan, out, inputs = project(d3)
    monkeypatch.setattr(subprocess, "Popen", never)
    assert not solid.grid_capability(d3=d3)["available"]
    original = inputs[0].read_bytes()
    decks = solid.grid_inputs(p, plan)
    assert list(decks) == list("abcd") and len(set(decks.values())) == 4
    for (letter, actual), (cut, rel) in zip(
        decks.items(), [(500, 60), (650, 60), (500, 80), (650, 80)], strict=True
    ):
        name = b"mw_s1_d3" if d3 else b"mw_s1_pbe"
        expected = original.replace(name, name + b"_" + letter.encode())
        expected = expected.replace(b"CUTOFF 500\n", f"CUTOFF {cut}\n".encode())
        expected = expected.replace(b"REL_CUTOFF 60\n", f"REL_CUTOFF {rel}\n".encode())
        assert actual == expected and b"RUN_TYPE ENERGY_FORCE" in actual
    with pytest.raises(RuntimeError):
        run(p, plan, out)
    assert list(out.iterdir()) == [] and inputs[0].read_bytes() == original


def test_stale_installed_data_block_launch(configured, monkeypatch, project):
    monkeypatch.setattr(subprocess, "Popen", never)
    p, plan, out, _ = project(d3=True)
    cap = solid.grid_capability(d3=True)
    assert cap["available"] and str(configured) not in str(cap)
    unchanged = solid.grid_capability(d3=False)
    (configured / "dftd3.dat").write_bytes(b"changed")
    assert unchanged == solid.grid_capability(d3=False)
    with pytest.raises(ValueError, match="重新预览"):
        run(p, plan, out, fingerprint=cap["fingerprint"])
    (configured / "dftd3.dat").unlink()
    assert not solid.grid_capability(d3=True)["available"]
    monkeypatch.delenv("MOLWEAVE_CP2K_DATA")
    assert (
        not solid.grid_capability(d3=False)["available"] and solid.capabilities()["cp2k"]["available"]
    )
    assert not list(out.iterdir())


def test_grid_has_separate_scope_shared_gate_and_no_custom_inputs(project, local):
    p, plan, out, _ = project()
    with _run._GATE, pytest.raises(RuntimeError, match="批次"):
        run(p, plan, out)
    for timeout in (True, 0, 1201, 1.0):
        with pytest.raises(ValueError):
            run(p, plan, out, timeout=timeout)
    for altered in ({"ready": False}, {"basis": "unverified"}, {"system_ids": ["s1", "s2"]}):
        with pytest.raises(ValueError):
            run(p, {**plan, **altered}, out)
    for change in (
        {"pbc": [True, True, False]},
        {"periodic": False},
        {"atoms": p["structures"][0]["atoms"] * 17},
    ):
        with pytest.raises(ValueError):
            run({**p, "structures": [{**p["structures"][0], **change}]}, plan, out)
    with pytest.raises(TypeError):
        run(p, plan, out, inputs=[])
    with pytest.raises(ValueError):
        run(p, plan, Path("relative"))
    (out / "existing").write_bytes(b"keep")
    with pytest.raises(ValueError):
        run(p, plan, out)
    assert not local and (out / "existing").read_bytes() == b"keep"


@pytest.mark.parametrize("d3", [True, False])
def test_success_atomwise_differences_and_replay_without_engine(project, local, d3, monkeypatch):
    p, plan, out, _ = project(d3)
    decks = solid.grid_inputs(p, plan)
    before = deepcopy(p)
    started = time.monotonic()
    summary = run(p, plan, out, fingerprint=solid.grid_capability(d3=d3)["fingerprint"])
    assert p == before and summary["status"] == "success"
    assert [payload for _, payload, _ in local] == list(decks.values())
    assert len({w for w, _, _ in local}) == 4
    assert all(not w.exists() and started < t <= time.monotonic() + 300 for w, _, t in local)
    assert [r["id"] for r in summary["points"]] == list("abcd")
    assert [r["energy_eh"] for r in summary["points"]] == [-8.000001, -8.000003, -8.0, -8.000004]
    assert "SYNTHETIC" not in str(summary) and str(out) not in str(summary)
    receipt = json.loads((out / "grid.json").read_bytes())
    assert receipt["method"] == plan["method"] and receipt["basis"] == plan["basis"]
    assert receipt["fingerprint"] == solid.grid_capability(d3=d3)["fingerprint"]
    for point, raw in zip(receipt["points"], decks.values(), strict=True):
        folder = out / point["id"]
        assert (folder / "input.inp").read_bytes() == raw
        assert (folder / "output.out").read_bytes() == output(raw)
        assert point["output_sha256"] == sha256(output(raw)).hexdigest()
        assert point["input_sha256"] == sha256(raw).hexdigest()
        assert point["version"] == "2025.1" and point["scf_steps"] == 2
        assert len(rows(folder / "forces.csv")) == 2
    pairs = summary["comparisons"]
    assert [c["from"] + c["to"] for c in pairs] == ["ab", "cd", "ac", "bd"]
    assert [c["parameter"] for c in pairs] == ["CUTOFF"] * 2 + ["REL_CUTOFF"] * 2
    for entry, delta, force in zip(pairs, [-2, -4, 1, -1], [10, 5, math.sqrt(2), 5], strict=True):
        assert entry["delta_mev_per_atom"] == pytest.approx(delta * 1e-6 * EV * 1000 / 2, abs=1e-16)
        assert entry["max_force_delta_ev_a"] == pytest.approx(force * 1e-9 * EV / BOHR, abs=1e-21)
        assert entry["atom"] == 1 and entry["element"] == "Si"
    diff = rows(out / "force-deltas.csv")
    assert len(diff) == 8 and float(diff[0]["dfx_ev_a"]) == pytest.approx(-6e-9 * EV / BOHR, abs=1e-21)
    assert float(diff[1]["dfy_ev_a"]) == pytest.approx(8e-9 * EV / BOHR, abs=1e-21)
    assert len(rows(out / "points.csv")) == 4 and len(rows(out / "comparisons.csv")) == 4
    monkeypatch.delenv("MOLWEAVE_CP2K_EXE")
    monkeypatch.delenv("MOLWEAVE_CP2K_DATA")
    monkeypatch.setattr(_process, "configuration", never)
    assert solid.verify_grid(p, plan, out) == summary


@pytest.mark.parametrize(
    "before,after",
    [
        (b"mw_s1_pbe_b", b"mw_s1_pbe_a"),
        (b"cutoff [a.u.]: 325.0", b"cutoff [a.u.]: 250.0"),
        (b"cutoff [a.u.]: 30.0", b"cutoff [a.u.]: 40.0"),
        (b"cutoff [a.u.]", b"cutoff [Ry]"),
        (b"CP2K version 2025.1", b"CP2K version 2024.2"),
        (b"SCF run converged", b"SCF run NOT converged"),
        (b"PROGRAM ENDED AT", b"truncated"),
        (b"2 DIIS/Diag.", b"3 DIIS/Diag."),
        (b"0.00000008", b"0.00080000"),
        (b"PROGRAM ENDED AT 2000-01-01 00:00:01.000", b"PROGRAM ENDED AT"),
        (b"eps_scf: 1.00E-07", b"eps_scf: 1.00E-03"),
        (b"max_scf: 120", b"max_scf: 80"),
        (b"FUNCTIONAL| PBE:", b"FUNCTIONAL| BLYP:"),
        (b"FUNCTIONAL| PBE:", b"FUNCTIONAL| PBE:\nvdW POTENTIAL| DFT-D3 (Version 3.1)"),
        (b"DZVP-MOLOPT-SR-GTH-q4", b"TZVP-MOLOPT-SR-GTH-q4"),
        (b"GTH-PBE-q4", b"GTH-PBE-q6"),
        (b"DFT| Charge 0", b"DFT| Charge 1"),
        (b"DFT| Multiplicity 1", b"DFT| Multiplicity 3"),
        (b"K-Point grid ", b"K-Point grid 1 "),
        (b"Vector a [angstrom]: 0.000", b"Vector a [angstrom]: 0.100"),
        (b"2 1 Si 14", b"2 1 Ge 32"),
        (b"1 1 Si 14 0.000000", b"1 1 Si 14 0.000500"),
        (b"[hartree] -8.000003", b"[hartree] -8.000002"),
        (b"[hartree] -8.000003", b"[hartree] NaN"),
        (b"[hartree/bohr]", b"[eV/angstrom]"),
        (b"FORCES| 2 ", b"FORCES| 1 "),
        (b"FORCES| 2 ", b"missing atom "),
        (b"FORCES| Sum 0.", b"FORCES| Sum 1."),
        (b"FORCES| Total atomic force 0.", b"FORCES| Total atomic force 1."),
        (b"warnings for this run is : 0", b"warnings for this run is : 1"),
    ],
)
def test_reject_inconsistent_second_log_and_stop(project, configured, monkeypatch, before, after):
    p, plan, out, _ = project()
    seen = []

    def fake(exe, data, work, deadline, *, cancelled):
        log = output((work / "input.inp").read_bytes())
        seen.append(work)
        if len(seen) == 2:
            assert before in log
            log = log.replace(before, after)
        return log, b"", ""

    monkeypatch.setattr(_process, "execute", fake)
    result = run(p, plan, out)
    assert len(seen) == 2 and all(not w.exists() for w in seen)
    assert result["status"] == "failed" and result["comparisons"] == []
    assert [r["status"] for r in result["points"]] == ["success", "failed", "skipped", "skipped"]
    assert all(r["energy_eh"] is None for r in result["points"][1:])
    assert (out / "b/output.out").is_file() and not (out / "b/forces.csv").exists()
    assert (out / "d/input.inp").is_file() and not (out / "d/output.out").exists()
    assert not (out / "comparisons.csv").exists() and not (out / "force-deltas.csv").exists()
    assert solid.verify_grid(p, plan, out) == result


@pytest.mark.parametrize(
    "fault", ["d3", "diag", "changed", "input", "process", "limit", "timeout", "cancelled"]
)
def test_failed_process_cannot_report_apparent_values(project, configured, monkeypatch, fault):
    p, plan, out, _ = project(True)
    stop = threading.Event()

    def fake(exe, data, work, deadline, *, cancelled):
        path = work / "input.inp"
        log = output(path.read_bytes())
        diag = b""
        failure = ""
        if fault == "d3":
            log = log.replace(b"DFT-D3", b"DFT-D3(BJ)")
        if fault == "changed":
            (configured / "BASIS_MOLOPT").write_bytes(b"other")
        if fault == "input":
            path.write_bytes(b"changed")
        if fault == "diag":
            diag = b"[ABORT] private-error"
        if fault == "process":
            failure = "private-error"
        if fault == "limit":
            failure = "CP2K 输出超限"
        if fault == "timeout":
            failure = "CP2K 运行超时"
        if fault == "cancelled":
            stop.set()
        return log, diag, failure

    monkeypatch.setattr(_process, "execute", fake)
    summary = run(p, plan, out, cancelled=stop.is_set)
    assert summary["status"] == ("cancelled" if fault == "cancelled" else "failed")
    assert not summary["comparisons"] and all(pt["energy_eh"] is None for pt in summary["points"])
    assert "private-error" not in str(summary)
    assert solid.verify_grid(p, plan, out) == summary


def test_grid_tampering_each_file_and_project(project, local):
    p, plan, out, _ = project()
    expected = run(p, plan, out)
    for path in out.rglob("*"):
        if path.is_file():
            raw = path.read_bytes()
            path.write_bytes(raw + b" ")
            with pytest.raises(ValueError):
                solid.verify_grid(p, plan, out)
            path.write_bytes(raw)
    assert solid.verify_grid(p, plan, out) == expected
    p["structures"][0]["atoms"][0]["z"] += 0.15
    with pytest.raises(ValueError):
        solid.verify_grid(p, plan, out)
    p["structures"][0]["atoms"][0]["z"] -= 0.15
    other = out / "b/output.out"
    other.write_bytes((out / "a/output.out").read_bytes())
    with pytest.raises(ValueError):
        solid.verify_grid(p, plan, out)


@pytest.mark.parametrize(
    "change", ["missing", "unexpected", "hardlink", "summary", "raw_vectors", "execution", "timeout"]
)
def test_replay_rejects_untrusted_evidence(project, local, change, tmp_path):
    p, plan, out, _ = project()
    run(p, plan, out)
    path = out / "c/output.out"
    if change == "missing":
        path.unlink()
    elif change == "unexpected":
        (out / "d/other").write_bytes(b"extra")
    elif change == "hardlink":
        os.link(path, tmp_path / "copy")
    else:
        file = out / "grid.json"
        doc = json.loads(file.read_bytes())
        if change == "summary":
            doc["comparisons"][0]["atom"] = True
        if change == "raw_vectors":
            doc["points"][2]["force_vectors_eh_per_bohr"][1][0] = "0"
        if change == "execution":
            doc["points"][0]["execution"] = "skipped"
        if change == "timeout":
            doc["timeout_s"] = 1199
        file.write_text(
            json.dumps(doc, indent=2, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8"
        )
    with pytest.raises(ValueError):
        solid.verify_grid(p, plan, out)


@pytest.mark.parametrize("mode", ["complete", "cancel", "timeout", "cancel_before"])
def test_real_isolated_children_reaped_and_serial(monkeypatch, project, configured, mode):
    p, plan, out, _ = project()
    popen = subprocess.Popen
    stop = threading.Event()
    children = []
    workdirs = []
    monkeypatch.setenv("TEST_PRIVATE_GRID", "must-not-pass")

    def child(command, **kw):
        if command[0].lower().endswith("taskkill.exe"):
            return popen(command, **kw)
        assert command == [str(Path(sys.executable).resolve()), "-i", "input.inp"]
        assert all(proc.poll() is not None for proc in children)
        assert not kw["shell"] and "TEST_PRIVATE_GRID" not in kw["env"]
        workdirs.append(kw["cwd"])
        script = (
            [str(FIXTURE), *command[1:]] if mode == "complete" else ["-c", "import time;time.sleep(20)"]
        )
        proc = popen([sys.executable, "-B", "-I", *script], **kw)
        children.append(proc)
        if mode == "cancel":
            stop.set()
        return proc

    monkeypatch.setattr(subprocess, "Popen", child)
    if mode == "cancel_before":
        stop.set()
    summary = run(p, plan, out, timeout=1 if mode == "timeout" else 30, cancelled=stop.is_set)
    assert all(not w.exists() for w in workdirs)
    assert all(proc.poll() is not None for proc in children)
    if mode == "complete":
        assert len(children) == 4 and summary["status"] == "success"
    else:
        assert summary["status"] == ("failed" if mode == "timeout" else "cancelled")
        assert not summary["comparisons"] and len(children) == (0 if mode == "cancel_before" else 1)
    assert solid.verify_grid(p, plan, out) == summary


def test_mixed_elements_and_nonleading_maximum(configured, tmp_path, monkeypatch):
    from molweave import chemistry, visual

    source = {
        "id": "s1",
        "name": "合成氧化硅",
        "format": "poscar",
        "role": "bulk",
        "text": "Synthetic test\n1\n6 0 0\n0 6 0\n0 0 6\nSi O\n1 2\nDirect\n0 0 0\n0.25 0 0\n0 0.25 0",
        "charge": 0,
        "multiplicity": 1,
        "fragments": [],
    }
    p = {
        "direction": "体相晶胞单点",
        "systems": [source],
        "selected_plan_id": "cp2k-pbe",
        "structures": [visual.prepare_structure(source)],
    }
    p["plans"] = chemistry.propose_plans(p)
    plan = next(pl for pl in p["plans"] if pl["id"] == p["selected_plan_id"])

    def fake(exe, data, work, deadline, *, cancelled):
        log = output((work / "input.inp").read_bytes()).decode().splitlines()
        start = log.index("FORCES| Atom x y z |f|")
        change = (1, -4, 3) if any(s.endswith("mw_s1_pbe_b") for s in log) else (0, 0, 0)
        for index, k in enumerate(change, 1):
            log[start + index] = f"FORCES| {index} {k * 1e-6:.8E} 0.0 0.0 {abs(k) * 1e-6:.8E}"
        return "\n".join(log).encode() + b"\n", b"", ""

    monkeypatch.setattr(_process, "execute", fake)
    out = tmp_path / "mixed"
    out.mkdir()
    summary = run(p, plan, out)
    assert summary["status"] == "success"
    edge = summary["comparisons"][0]
    assert edge["atom"] == 2 and edge["element"] == "O"
    assert edge["max_force_delta_ev_a"] == pytest.approx(4e-6 * EV / BOHR, abs=1e-18)
    assert [row["element"] for row in rows(out / "a/forces.csv")] == ["Si", "O", "O"]
    assert summary["comparisons"][1]["max_force_delta_ev_a"] == 0


def test_subtract_before_rounding_and_check_all_diagnostics(project, configured, monkeypatch):
    p, plan, out, _ = project()

    def fake(exe, data, work, deadline, *, cancelled):
        log = output((work / "input.inp").read_bytes())
        log = log.replace(b"-8.000001", b"-80.000000000000001").replace(
            b"-8.000003", b"-80.000000000000002"
        )
        return log, b"synthetic stderr note\n", ""

    monkeypatch.setattr(_process, "execute", fake)
    summary = run(p, plan, out)
    assert summary["points"][0]["energy_eh"] == summary["points"][1]["energy_eh"] == -80.0
    assert [p["energy_eh_printed"] for p in summary["points"][:2]] == [
        "-80.000000000000001",
        "-80.000000000000002",
    ]
    assert all(p["scf_steps"] == 2 for p in summary["points"])
    assert summary["comparisons"][0]["delta_mev_per_atom"] == pytest.approx(
        -1e-15 * EV * 1000 / 2, abs=1e-26
    )
    assert rows(out / "points.csv")[0]["energy_eh"] == "-80.000000000000001"
    assert "synthetic stderr note" not in str(summary)
    (out / "d/stderr.txt").write_bytes(b"changed")
    with pytest.raises(ValueError):
        solid.verify_grid(p, plan, out)


def test_interrupted_save_rolls_back_and_releases_gate(project, local, monkeypatch):
    from molweave.solid import _grid

    p, plan, out, _ = project()

    def broken(*args):
        raise OSError("test write failure")

    with monkeypatch.context() as patch:
        patch.setattr(_grid, "report", broken)
        with pytest.raises(RuntimeError):
            run(p, plan, out)
    assert not list(out.iterdir())
    assert run(p, plan, out)["status"] == "success"


def test_concurrent_deck_change_is_rejected_by_readback(project, configured, monkeypatch):
    p, plan, out, _ = project()

    def fake(exe, data, work, deadline, *, cancelled):
        payload = (work / "input.inp").read_bytes()
        if b"mw_s1_pbe_d" in payload:
            (out / "b/input.inp").write_bytes(b"unexpected")
        return output(payload), b"", ""

    monkeypatch.setattr(_process, "execute", fake)
    with pytest.raises(ValueError):
        run(p, plan, out)
    assert not list(out.iterdir())
