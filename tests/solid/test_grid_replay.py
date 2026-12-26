"""Untrusted scientific records, generated only from the local synthetic fixture."""

import builtins
import io
import json
import os
import runpy
import subprocess
from copy import deepcopy
from hashlib import sha256
from pathlib import Path

import pytest

from molweave import chemistry, solid, visual
from molweave.solid import _process

output = runpy.run_path(str(Path(__file__).with_name("grid_fixture.py")))["output"]


@pytest.fixture
def batch(project, configured, monkeypatch):
    """Build a native file set with the actual local worker and a non-executing test double."""

    def build(*, d3=False, diag=b"", timeout=1200, cancelled=False, change=None):
        p, plan, out, _ = project(d3=d3)

        def fake(exe, data, work, deadline, *, cancelled):
            log = output((work / "input.inp").read_bytes())
            return (change(log) if change else log), diag, ""

        monkeypatch.setattr(_process, "execute", fake)
        summary = solid.run_grid(p, plan, out, timeout=timeout, cancelled=lambda: cancelled)
        assert summary == solid.verify_grid(p, plan, out)
        files = {f.relative_to(out).as_posix(): f.read_bytes() for f in out.rglob("*") if f.is_file()}
        monkeypatch.delenv("MOLWEAVE_CP2K_DATA")
        monkeypatch.delenv("MOLWEAVE_CP2K_EXE")
        return p, plan, files, summary

    return build


def resign(files, doc):
    """Refresh even the inner receipt, so merely trusting that field would fail the tests."""
    doc.pop("record_sha256")
    raw = json.dumps(doc, sort_keys=True, separators=(",", ":")).encode()
    doc["record_sha256"] = sha256(raw).hexdigest()
    files["grid.json"] = (json.dumps(doc, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode()


def reject(p, plan, files):
    with pytest.raises(ValueError, match="核对晶胞") as exc:
        solid.replay_grid(p, plan, files)
    assert "private" not in str(exc.value)
    assert exc.value.__suppress_context__


@pytest.mark.parametrize("d3", [False, True])
def test_replay_is_in_memory_and_returns_fresh_canonical_bytes(batch, monkeypatch, d3):
    def windows(log):
        return log.replace(b"\n", b"\r\n")

    p, plan, files, summary = batch(d3=d3, diag=b"private test note\r\n", change=windows)
    # A new project can have a different source label, but the computed structure is identical.
    p["systems"][0]["text"] = p["systems"][0]["text"].replace("Si primitive cell", "Receiver")
    p["structures"] = [visual.prepare_structure(p["systems"][0])]
    p["plans"] = chemistry.propose_plans(p)
    plan = next(q for q in p["plans"] if q["id"] == p["selected_plan_id"])
    original = deepcopy((p, plan, files))

    def never(*args, **kwargs):
        pytest.fail("The replay must not open files, write, probe an engine or run a command")

    with monkeypatch.context() as m:
        for module, name in (
            (_process, "execute"),
            (_process, "configuration"),
            (subprocess, "Popen"),
            (io, "open"),
            (builtins, "open"),
            (os, "open"),
            (os, "mkdir"),
        ):
            m.setattr(module, name, never)
        result, checked = solid.replay_grid(p, plan, files)
    assert len(checked) == 20 and checked == files and checked is not files
    assert (p, plan, files) == original
    assert result == summary and result["status"] == "success"
    assert "private" not in str(result)
    assert all(row["scf_steps"] == 2 for row in result["points"])
    assert result["points"][1]["energy_eh_printed"] == "-8.000003"
    assert len(result["comparisons"]) == 4
    edge = result["comparisons"][0]
    assert edge["delta_mev_per_atom"] == pytest.approx(-0.027211386245981)
    assert edge["max_force_delta_ev_a"] == pytest.approx(1e-8 * 27.211386245981 / 0.529177210544)
    assert edge["atom"] == 1 and edge["element"] == "Si"
    assert checked["a/output.out"] == files["a/output.out"]
    result["points"].clear()
    checked["grid.json"] = b""
    assert solid.replay_grid(p, plan, files) == (summary, files)


def test_no_cross_method_geometry_cell_or_reordered_atoms(batch):
    p, plan, files, _ = batch()
    other = next(q for q in p["plans"] if q["id"] == "cp2k-pbe-d3")
    reject({**p, "selected_plan_id": other["id"]}, other, files)
    reject(p, {**plan, "basis": "private"}, files)
    for old, new in (
        ("0 0 0\n.25 .25 .25", ".25 .25 .25\n0 0 0"),
        ("0 0 0\n", ".000001 0 0\n"),
        ("2.715", "2.716"),
    ):
        q = deepcopy(p)
        q["systems"][0]["text"] = q["systems"][0]["text"].replace(old, new)
        q["structures"] = [visual.prepare_structure(q["systems"][0])]
        q["plans"] = chemistry.propose_plans(q)
        current = next(pl for pl in q["plans"] if pl["id"] == q["selected_plan_id"])
        assert solid.grid_inputs(q, current)["a"] != files["a/input.inp"]
        reject(q, current, files)


@pytest.mark.parametrize("case", ["short", "cancelled", "failed"])
def test_locally_replayable_is_not_sufficient_for_import(batch, case):
    settings = {
        "short": {"timeout": 1199},
        "cancelled": {"cancelled": True},
        "failed": {"change": lambda raw: raw.replace(b"run converged", b"run NOT converged")},
    }
    p, plan, files, result = batch(**settings[case])
    assert result["status"] == ("success" if case == "short" else case)
    reject(p, plan, files)


def test_exhaustive_scientific_files_and_allowlist(batch):
    p, plan, files, _ = batch()
    for name in files:
        without = files.copy()
        del without[name]
        reject(p, plan, without)
        reject(p, plan, {**files, name: files[name] + b" "})
    for name in (
        "a/../input.inp",
        "a\\output.out",
        "a/STDERR.TXT",
        "/grid.json",
        "a/output.out\0",
        "private",
        "summary.json",
        "comparison.svg",
        "manifest.json",
        "SHA256SUMS",
        42,
    ):
        reject(p, plan, {**files, name: b"private"})
    for value in (b"", "private", None, bytearray(files["grid.json"]), b"[" * 5000, b"\xff"):
        reject(p, plan, {**files, "grid.json": value})
    reject(p, plan, {**files, "grid.json": files["grid.json"].replace(b"{", b'{"charge": 0,', 1)})
    reject(p, plan, {**files, "b/output.out": files["a/output.out"]})
    reject(p, plan, {**files, "b/input.inp": files["a/input.inp"]})
    reject(p, plan, list(files.items()))


@pytest.mark.parametrize(
    "name,cap",
    [
        ("grid.json", 256 * 1024),
        ("b/stderr.txt", 1024**2),
        ("d/output.out", 10 * 1024**2),
    ],
)
def test_size_is_checked_before_rebuilding(batch, monkeypatch, name, cap):
    from molweave.solid import _grid

    p, plan, files, _ = batch()
    files[name] = b" " * (cap + 1)
    monkeypatch.setattr(_grid, "grid_inputs", lambda *args: pytest.fail("oversized"))
    reject(p, plan, files)


@pytest.mark.parametrize(
    "path,value",
    [
        (("timeout_s",), True),
        (("point_timeout_s",), 301),
        (("format",), "review"),
        (("basis",), "other"),
        (("system_id",), "s2"),
        (("method",), "PBE-D3"),
        (("engine_sha256", "executable"), "a" * 64),
        (("engine_sha256", "BASIS_MOLOPT"), None),
        (("engine_sha256", "dftd3.dat"), "1" * 64),
        (("fingerprint",), "f" * 64),
        (("points", 2, "id"), "d"),
        (("points", 3, "execution"), "cancelled"),
        (("points", 1, "status"), "failed"),
        (("points", 1, "energy_eh"), float("nan")),
        (("points", 1, "energy_eh_printed"), "-8.0000030"),
        (("points", 0, "scf_steps"), 1),
        (("points", 0, "normal_termination"), False),
        (("points", 1, "force_vectors_eh_per_bohr", 1, 0), 0),
        (("points", 1, "evidence_lines", "scf"), 555),
        (("comparisons", 3, "max_force_delta_ev_a"), float("inf")),
        (("comparisons", 0, "atom"), True),
        (("comparisons", 0, "delta_mev_per_atom"), 0.0),
        (("units", "ev_per_eh"), "20"),
        (("k_mesh", 0), 1),
        (("eps_scf",), 1e-2),
    ],
)
def test_recomputed_receipt_does_not_bypass_scientific_replay(batch, path, value):
    p, plan, files, _ = batch()
    doc = json.loads(files["grid.json"])
    node = doc
    for key in path[:-1]:
        node = node[key]
    node[path[-1]] = value
    resign(files, doc)
    reject(p, plan, files)


@pytest.mark.parametrize(
    "old,new",
    [
        (b"version 2025.1", b"version 2026.1"),
        (b"input.inp", b"private/other.inp"),
        (b"version 2025.1", b"version 2025.1-dev"),
        (b"mw_s1_pbe_b", b"mw_s1_pbe_a"),
        (b"00:00:00.500", b"00:00:00.100"),
        (b"00:00:01.000", b"00:05:01.000"),
        (b"2000-01-01", b"2000-01-02"),
        (b"cutoff [a.u.]: 325.0", b"cutoff [a.u.]: 250.0"),
        (b"cutoff [a.u.]: 30.0", b"cutoff [a.u.]: 40.0"),
        (b"K-Point grid ", b"K-Point grid 1 "),
        (b"RKS) calculation RKS", b"RKS) calculation UKS"),
        (b"FUNCTIONAL| PBE:", b"FUNCTIONAL| PBE0:"),
        (b"GTH-PBE-q4", b"GTH-PBE-q6"),
        (b"MOLOPT-SR", b"MOLOPT"),
        (b"DFT| Charge 0", b"DFT| Charge 1"),
        (b"Density guess: ATOMIC", b"Density guess: RESTART"),
        (b"eps_scf: 1.00E-07", b"eps_scf: 1.00E-05"),
        (b"0.00000008", b"0.00000800"),
        (b"SCF run converged", b"SCF run NOT converged"),
        (b"1 1 Si 14 0.000000", b"1 1 Si 14 0.001000"),
        (b"Vector a [angstrom]: 0.000", b"Vector a [angstrom]: 0.500"),
        (b"Total energy: -8.000003", b"Total energy: -8.000004"),
        (b"[hartree] -8.000003", b"[hartree] Inf"),
        (b"FORCES| 1 ", b"FORCES| 2 "),
        (b"FORCES| 1 -3.", b"FORCES| 1 -4."),
        (b"FORCES| Sum 0.", b"FORCES| Sum 1."),
        (b"** PROGRAM ENDED AT", b"** TRUNCATED AT"),
        (b"TEST ONLY", b"TEST ONLY\x00"),
        (b"TEST ONLY", b"TEST ONLY\x1b[31m"),
        (b"TEST ONLY", b"TEST ONLY\xff"),
        (b"TEST ONLY", b"TEST ONLY NaN"),
        (b"TEST ONLY", b"TEST\rONLY"),
    ],
)
def test_log_evidence_remains_mandatory_after_rehash(batch, old, new):
    p, plan, files, _ = batch()
    key = "b/output.out"
    assert old in files[key]
    files[key] = files[key].replace(old, new)
    doc = json.loads(files["grid.json"])
    doc["points"][1]["output_sha256"] = sha256(files[key]).hexdigest()
    resign(files, doc)
    reject(p, plan, files)


def test_consistent_host_and_independent_workdirs(batch):
    def banners(log):
        key = next(l.split()[-1] for l in log.splitlines() if l.startswith(b"GLOBAL| Project name"))
        prefix = b"** PROGRAM STARTED ON private-host\n** PROGRAM STARTED IN /private/" + key
        suffix = b"** PROGRAM RAN ON private-host\n** PROGRAM STOPPED IN /private/" + key
        return log.replace(b"SYNTHETIC TEST ONLY", prefix) + suffix + b"\n"

    p, plan, files, summary = batch(change=banners)
    assert solid.replay_grid(p, plan, files) == (summary, files)
    assert "private" not in str(summary)
    key = "c/output.out"
    original = files[key]
    for changed in (
        original.replace(b"private-host", b"other-host"),
        original.replace(b"private-host", b"other-host", 1),
        original.replace(b"IN /private/", b"IN /other/", 1),
        original.partition(b"** PROGRAM RAN ON")[0],
    ):
        files[key] = changed
        doc = json.loads(files["grid.json"])
        doc["points"][2]["output_sha256"] = sha256(changed).hexdigest()
        resign(files, doc)
        reject(p, plan, files)


def test_stderr_invalid_or_failed_despite_matching_digests(batch):
    p, plan, files, _ = batch(diag=b"note\n")
    for data in (
        b"ERROR STOP private",
        b"SCF NOT CONVERGED",
        b"\x00",
        b"\xff",
        b"x" * 16385,
        b"\n" * 250001,
        b"\xe2\x80\xae",
    ):
        files["a/stderr.txt"] = data
        doc = json.loads(files["grid.json"])
        doc["points"][0]["stderr_sha256"] = sha256(data).hexdigest()
        resign(files, doc)
        reject(p, plan, files)


@pytest.mark.parametrize(
    "echo",
    [
        b"GLOBAL| Basis set file name alternate",
        b"GLOBAL| Potential file name alternate",
        b"QS| Multi grid cutoff [a.u.]: 1) grid level 330.0",
        b"PW_GRID| Cutoff [a.u.] 250.0",
    ],
)
def test_conflicting_supplementary_echo_is_not_success_evidence(batch, echo):
    p, plan, files, _ = batch(change=lambda log: log.replace(b"SYNTHETIC TEST ONLY", echo))
    reject(p, plan, files)
