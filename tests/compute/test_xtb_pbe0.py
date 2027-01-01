"""Check both worker grammars, raw precision and substitution of the electronic term."""

import json
from decimal import Decimal

import pytest

from molweave.compute import _conformer_worker as worker
from molweave.compute import _process, _rrho_pair
from molweave.compute import _xtb_pbe0 as calc
from tests.compute.test_xtb_pair import reviewed
from tests.compute.xtb_pbe0_fixture import execute


def identity():
    return {
        "batch_id": "a" * 12,
        "side": "A",
        "source_run_id": "f" * 12,
        "source_sha256": "e" * 64,
        "geometry_sha256": "0" * 64,
        "pair_sha256": "a" * 64,
    }


def water(basis="def2-SVP"):
    return worker.pair_job(
        [
            ["H", [0.9999999999998742, 0.0, 0.0]],
            ["H", [0.0, -0.95, 0.0]],
            ["O", [0.0, 0.0, 0.0]],
        ],
        basis,
        identity(),
    )


@pytest.mark.parametrize(("basis", "nao"), [("def2-SVP", 24), ("def2-TZVP", 43)])
def test_locked_input_and_replay(basis, nao):
    job = water(basis)
    raw = worker.encode(job)
    assert worker.validate_pair(raw) == job
    with pytest.raises(ValueError):
        worker.validate(raw)
    assert (job["basis_functions"], job["electrons"]) == (nao, 10)
    assert job["atoms"][0][1][0] == 0.9999999999998742
    assert job["unit"] == "Angstrom" and job["grid_level"] == 3
    for k, v in {
        "charge": 1,
        "basis": "cc-pVTZ",
        "reference": "UKS",
        "method": "PBE",
        "dispersion": True,
        "threads": 2,
        "grid_level": 2,
        "max_seconds": 301,
        "electrons": 8,
        "command": "X",
        "side": "a",
        "unit": "Bohr",
        "density_fitting": True,
        "source_run_id": "../outside",
    }.items():
        with pytest.raises(ValueError):
            worker.validate_pair(worker.encode({**job, k: v}))
    _, files = execute(job, None, lambda: False)
    point = calc.read_point(job, files)
    assert point["converged"] and point["input_sha256"] == worker.digest(raw)
    with pytest.raises(ValueError):
        calc.read_point(job | {"side": "B"}, files)
    for field, bad in (
        ("converged", False),
        ("energy_eh", -72.0),
        ("grid_points", 0),
        ("cycles", True),
        ("trace_ds", 9.0),
    ):
        raw = worker.encode({**json.loads(files["result.json"]), field: bad})
        with pytest.raises(ValueError):
            calc.read_point(job, {**files, "result.json": raw})


def test_geometry_budget_and_independent_basis_limit():
    def line(symbols):
        return [[e, [float(i), 0.0, 0.0]] for i, e in enumerate(symbols)]

    assert worker.pair_job(line("C" * 10), "def2-SVP", identity())["electrons"] == 60
    for atoms, basis in (
        (line("C" * 10), "def2-TZVP"),
        (line("H" * 14), "def2-SVP"),
        (line("O" * 8), "def2-SVP"),
        (line("CCH"), "def2-SVP"),
        (line(["Cl", "Cl"]), "def2-SVP"),
        (line("O"), "def2-SVP"),
    ):
        with pytest.raises(ValueError):
            worker.pair_job(atoms, basis, identity())
    for x in (0.4999, float("nan"), float("inf"), 1e5):
        atoms = line("HH")
        atoms[1][1][0] = x
        with pytest.raises(ValueError):
            worker.pair_job(atoms, "def2-SVP", identity())


def test_b_minus_a_retains_tiny_differences_and_one_zpe():
    a = reviewed("a" * 12, energy=-10.0, sigma=1)
    b = reviewed("b" * 12, energy=-9.99999999999998, sigma=2, length=1.12, wave=1340)

    def read(x, y, m, n):
        pair = _rrho_pair.compare(x, y)
        points = [{"energy_eh": m}, {"energy_eh": n}]
        return {r["key"]: r["delta"] for r in calc.rows(pair, points)}

    m, n = -172.00000000000003, -172.00000000000006
    v = read(a, b, m, n)
    assert v["pbe0_eh"] == -3e-14 and v["xtb_eh"] == 2e-14
    assert v["shift"] == float(Decimal("-5e-14") * Decimal("2625.49964"))
    assert v["pbe0"] == float(Decimal("-3e-14") * Decimal("2625.49964"))
    assert v["pbe0_zpe"] == pytest.approx(v["pbe0"] + v["zpe"], abs=1e-14)
    assert v["pbe0_g"] == pytest.approx(v["pbe0"] + v["g"], abs=1e-14)
    assert v["zpe"] != 0 and v["g"] != 0
    assert read(b, a, n, m) == {k: -value for k, value in v.items()}
    for side in (a, b):
        side["source"].update(source_sha256="1" * 64, geometry_sha256="2" * 64)
        for atom in side["atoms"]:
            atom["xyz_angstrom"] = list(map(float, atom["xyz_angstrom"]))
    pair = _rrho_pair.compare(a, b)
    for k, val in (("charge", -1), ("multiplicity", 3), ("medium", "water")):
        old = b["source"][k]
        b["source"][k] = val
        with pytest.raises(_rrho_pair.Incompatible):
            calc.inputs(pair, "def2-SVP", "a" * 12, "f" * 64)
        b["source"][k] = old
    with pytest.raises(_rrho_pair.Incompatible):
        calc.inputs(dict(pair, ready=False), "def2-SVP", "a" * 12, "f" * 64)


def test_executor_never_takes_partial_output_or_caller_arguments(monkeypatch):
    data = water()

    def fake(engine, exe, work, deadline, *, cancelled):
        assert engine == "pyscf-xtb-pbe0" and exe == "test" and deadline > 0
        assert worker.validate_pair((work / "job.json").read_bytes()) == data
        return b"", b"PRIVATE", failure

    monkeypatch.setattr(_process, "execute", fake)
    for failure, reason in (("SCF 未收敛", "scf"), ("任务运行超时", "timeout"), ("PRIVATE", "engine")):
        assert calc.execute(data, "test", lambda: False) == (reason, {})
        assert calc.execute(data, "test", lambda: True) == ("cancelled", {})
