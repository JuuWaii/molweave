"""Worker grammar, arithmetic and disposable child processes. No solver required."""

import sys
import time

import pytest

from molweave import path_pbe0_runner as calc
from molweave.compute import _conformer_worker as worker
from molweave.compute import _process, _xtb_pbe0
from tests.compute.xtb_pbe0_fixture import transcript


def sites(elements):
    # Artificial non-overlapping sites isolate the worker's budget checks.
    return [[e, [float(i), 0.0, 0.0]] for i, e in enumerate(elements)]


def job(elements="CHHOO"):
    return worker.path_job(sites(elements), "peak", "a" * 64, "b" * 64)


def test_worker_allowlist_and_capacity():
    for elements, ne, nao in (
        ("CHHOO", 24, 52),
        ("CHHOOO", 32, 66),
        ("CCHHHHHHOO", 34, 86),
        ("C" * 10, 60, 140),
    ):
        data = job(elements)
        raw = worker.encode(data)
        assert worker.validate_path(raw) == data
        assert (data["electrons"], data["basis_functions"]) == (ne, nao)
        for validate in worker.validate_pair, worker.validate:
            with pytest.raises((KeyError, ValueError)):
                validate(raw)
    for elements in ("OHH", "C" * 6 + "H" * 8, "F" * 8, "C" * 10 + "HH", "CNOF" + "H", "CHHS"):
        with pytest.raises(ValueError):
            job(elements)
    for key, value in (
        ("basis", "def2-SVP"),
        ("grid_level", 2),
        ("threads", 4),
        ("symmetry", True),
        ("charge", 0.0),
        ("cart", True),
        ("multiplicity", 3),
        ("role", "x"),
        ("command", "noop"),
        ("max_cycle", 400),
        ("pyscf_version", "2.9.0"),
        ("density_fitting", True),
        ("electrons", 22),
        ("basis_functions", 48),
        ("source_sha256", "bad"),
    ):
        with pytest.raises(ValueError):
            worker.validate_path(worker.encode(dict(job(), **{key: value})))
    for value in (0.2, float("nan"), float("inf"), True, 1, 1e10):
        atoms = sites("CHHOO")
        atoms[1][1][0] = value
        with pytest.raises(ValueError):
            worker.path_job(atoms, "peak", "a" * 64, "b" * 64)


def test_reverse_order_and_independent_zeros():
    points = [
        {"role": r, "energy_eh": x, "pbe0_eh": y}
        for r, x, y in zip(calc.ROLES, [-10.0, -9.95, -9.99], [-120.0, -119.95, -120.02], strict=True)
    ]
    view = calc.compare(points)
    assert view["pbe0_order"] == ["B", "A", "peak"] and view["xtb_order"] == ["A", "B", "peak"]
    assert not view["warnings"]
    assert points[0]["shift_kj_mol"] == points[1]["shift_kj_mol"] == 0
    assert points[2]["shift_kj_mol"] == pytest.approx(-0.03 * 2625.49963948)
    assert points[2]["pbe0_kj_mol"] < 0 < points[2]["xtb_kj_mol"]
    for point in points:
        point["pbe0_eh"] = -123.0
    assert calc.compare(points)["warnings"] and all(p["pbe0_kj_mol"] == 0 for p in points)


def test_raw_records_link_to_the_exact_request():
    data = job()
    raw = worker.encode(data)
    ok, files = transcript(data, -75.0)
    assert ok == "success" and calc._read(raw, files)["trace_ds"] == 24
    for log in (b"", b"private", files["output.log"].replace(b"max_cycles = 80", b"max_cycles = 81")):
        with pytest.raises(ValueError):
            calc._read(raw, files | {"output.log": log})
    for key, value in (("role", "A"), ("atoms", sites("OCHHO")), ("xyz_sha256", "f" * 64)):
        with pytest.raises(ValueError):
            calc._read(worker.encode(data | {key: value}), files)


def test_cancel_and_deadline_reap_isolated_worker(tmp_path, monkeypatch):
    script = tmp_path / "test_worker.py"
    monkeypatch.setitem(_process._WORKERS, "pyscf-path-pbe0", script.name)
    monkeypatch.setattr(_process, "__file__", str(script))
    monkeypatch.setattr("tempfile.tempdir", str(tmp_path))
    script.write_text("""import os,sys,time
from pathlib import Path
assert sys.argv[1:]==['path-pbe0']
assert sys.flags.isolated and sys.flags.dont_write_bytecode
assert os.environ['OMP_THREAD_LIMIT']==os.environ['OPENBLAS_NUM_THREADS']=='1'
assert os.environ['PYSCF_MAX_MEMORY']=='512' and 'PYTHONPATH' not in os.environ
Path('started').touch()
time.sleep(30)
""")

    def stopped():
        return any(tmp_path.glob("*/started"))

    def run(seconds, cancel):
        return _xtb_pbe0.execute_point(
            "pyscf-path-pbe0", worker.encode(job()), sys.executable, cancel, time.monotonic() + seconds
        )

    # Cancel only when the isolated child is known to have started.
    assert run(10, stopped) == ("cancelled", {})
    assert run(0.20, lambda: False) == ("timeout", {})
    script.write_text("raise RuntimeError('SCF_NOT_CONVERGED')\n")
    assert run(10, lambda: False) == ("scf", {})
    assert list(tmp_path.iterdir()) == [script]


def test_replaced_job_never_accepted(monkeypatch):
    def tamper(engine, exe, work, deadline, cancelled):
        (work / "job.json").write_bytes(b"{}")
        return b"fake", b"", ""

    monkeypatch.setattr(_process, "execute", tamper)
    assert _xtb_pbe0.execute_point(
        "pyscf-path-pbe0", worker.encode(job()), sys.executable, lambda: False, time.monotonic() + 1
    ) == ("invalid", {})
