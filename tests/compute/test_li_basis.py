"""A real PySCF 2.15.0 ten-point water complex, re-bound only inside offline tests.

The coordinates and path-free SCF records in li-basis-water.json come from
the built-in teaching guess. No calculation is substituted in the application.
"""

import json
import math
from pathlib import Path

import pytest

from molweave.compute import _li_basis as calc
from molweave.compute import _li_basis_worker as worker
from molweave.compute import _process
from molweave.compute._li_basis_worker import digest, encode

FIXTURE = Path(__file__).parent / "evidence" / "li-basis-water.json"
RID = "0123456789ab"


def job():
    return worker.job(json.loads(FIXTURE.read_bytes())["atoms"], "0" * 64, "b" * 64)


def replay(data, rid=RID, *, cancelled=None, deadline=None, progress=None, change=None):
    fixture = json.loads(FIXTURE.read_bytes())
    assert data["atoms"] == fixture["atoms"]
    points = list(worker.points(data, rid))
    logs, rows = [], []
    for point, record in zip(points, fixture["points"], strict=True):
        logs.append(("\n".join(record.pop("transcript")) + "\n").encode())
        assert record["basis"] == point["basis"] and record["key"] == point["key"]
        rows.append(dict(point, **record, converged=True))
    if change:
        change(rows, logs)
    # Re-pack modified data even in negative tests. Consistent hashes alone are insufficient.
    done = encode({"schema": data["schema"], "points": rows})
    log = b"".join(
        worker.heading(p) + body + b"result_sha256=" + digest(encode(r)).encode() + b"\n"
        for p, body, r in zip(points, logs, rows, strict=False)
    )
    return {
        "job.json": encode(data),
        "run.txt": rid.encode(),
        "geometry.xyz": worker.base.xyz(data["atoms"]),
        "output.log": log + b"done_sha256=" + digest(done).encode() + b"\n",
        "done.json": done,
    }


def test_energy_signs_and_ghost_basis():
    data = job()
    result = calc.verify(data, RID, replay(data))
    assert [l["basis"] for l in result["levels"]] == ["def2-SVP", "def2-TZVP"]
    for level, sizes, energy in zip(
        result["levels"],
        ([33, 9, 24, 33, 33], [57, 14, 43, 57, 57]),
        ((-173.239468619, -156.029641196, 17.209827423), (-150.154101448, -148.240441907, 1.913659541)),
        strict=True,
    ):
        points = level["points"]
        assert [p["electrons"] for p in points] == [12, 2, 10, 2, 10]
        assert [p["basis_functions"] for p in points] == sizes
        assert [p["charge"] for p in points] == [1, 1, 0, 1, 0]
        assert [p["active"] for p in points] == [[1, 2, 3, 4], [2], [1, 3, 4], [2], [1, 3, 4]]
        assert [p["ghost"] for p in points] == [[], [], [], [1, 3, 4], [2]]
        assert all(p["cycles"] > 0 and p["converged"] for p in points)
        for key, number in zip(("raw", "cp", "bsse"), energy, strict=True):
            assert level[key + "_kj_mol"] == pytest.approx(number, abs=1e-8)
            assert level[key + "_kj_mol"] == pytest.approx(level[key + "_eh"] * 2625.49963948, abs=1e-7)
        assert level["cp_eh"] == pytest.approx(level["raw_eh"] + level["bsse_eh"], abs=1e-12)
    assert result["delta_cp_kj_mol"] == pytest.approx(7.789199289, abs=1e-8)
    for key, value in result["delta"].items():
        small, large = result["levels"]
        assert value == pytest.approx(large[key] - small[key], abs=1e-12)


def test_repacked_partial_swapped_or_inconsistent_points():
    data = job()

    def swap(rows, logs):
        rows[2], rows[7] = rows[7], rows[2]
        logs[2], logs[7] = logs[7], logs[2]

    def change_native(rows, logs):
        logs[1] = logs[1].replace(b"XC functionals = PBE0", b"XC functionals = B3LYP")
        rows[1]["scf_log_sha256"] = digest(logs[1])

    for change in (
        swap,
        change_native,
        lambda r, l: r.pop(3),
        lambda r, l: r[8].update(ghost=[]),
        lambda r, l: r[4].update(multiplicity=True),
        lambda r, l: r[0].update(trace_ds=10.0),
        lambda r, l: r[8].update(electrons=3),
        lambda r, l: r[6].update(converged=False),
        lambda r, l: r[5].update(energy_eh=-100.0),
        lambda r, l: r[4].update(run_id="f" * 12),
        lambda r, l: r[1]["versions"].update(pyscf="2.14.0"),
        lambda r, l: r[4].update(input_sha256="a" * 64),
        lambda r, l: r[9].update(cycles=1),
        lambda r, l: r[6].update(basis_functions=9),
        lambda r, l: r[8]["shell_sha256"].reverse(),
    ):
        with pytest.raises(ValueError):
            calc.verify(data, RID, replay(data, change=change))


def test_rebuilt_job_and_byte_exact_files():
    data = job()
    files = replay(data)
    for name in files:
        with pytest.raises(ValueError):
            calc.verify(data, RID, {**files, name: files[name] + b" "})
    for change in (
        {"max_memory_mb": 2048},
        {"grid_level": 4},
        {"timeout_seconds": 600},
        {"charge": True},
        {"bases": ["def2-SVP"] * 2},
        {"medium": "water"},
        {"pyscf_version": "2.16.0"},
        {"density_fitting": True},
    ):
        wrong = dict(data, **change)
        with pytest.raises(ValueError):
            calc.verify(wrong, RID, replay(wrong))
    for location in ([math.inf, 0, 0], [0, 0, 0], [0, -4, 0]):
        atoms = job()["atoms"]
        atoms[1][1] = location
        with pytest.raises(ValueError):
            worker.job(atoms, "f" * 64, "e" * 64)
    with pytest.raises(ValueError):
        worker.job([data["atoms"][1]], "e" * 64, "f" * 64)


def test_process_bounds_and_diagnostics(tmp_path, monkeypatch):
    import sys
    import time

    script = tmp_path / "test_worker.py"
    monkeypatch.setitem(_process._WORKERS, "pyscf-li-basis", script.name)
    monkeypatch.setattr(_process, "__file__", str(script))
    for i, (diagnosis, text) in enumerate(
        (("SCF_NOT_CONVERGED", "未收敛"), ("LI_BASIS_PYSCF_VERSION", "2.15.0"))
    ):
        script.write_text(f"raise RuntimeError('{diagnosis}')\n")
        cwd = tmp_path / str(i)
        cwd.mkdir()
        _, _, error = _process.execute("pyscf-li-basis", sys.executable, cwd, time.monotonic() + 15)
        assert text in error
    # Give a disposable child a short deadline, never wait out a full 90-minute budget.
    script.write_text("import time\ntime.sleep(10)\n")
    cwd = tmp_path / "late"
    cwd.mkdir()
    _, _, error = _process.execute("pyscf-li-basis", sys.executable, cwd, time.monotonic() + 0.25)
    assert "超时" in error
    for key, mb in (("pyscf", "512"), ("pyscf-frontier", "512"), ("pyscf-li-basis", "1024")):
        env = _process._environment(tmp_path, key)
        assert env["PYSCF_MAX_MEMORY"] == mb and env["OMP_NUM_THREADS"] == "1"
