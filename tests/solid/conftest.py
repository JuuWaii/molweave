"""Shared CP2K fixtures. The process tests use only the current Python as a test double."""

import sys
from pathlib import Path

import pytest

from molweave import chemistry, visual


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    monkeypatch.delenv("MOLWEAVE_CP2K_EXE", raising=False)
    monkeypatch.delenv("MOLWEAVE_CP2K_DATA", raising=False)


@pytest.fixture
def project(tmp_path):
    def build(d3=False, systems=1):
        text = """Si primitive cell
1.
0 2.715 2.715
2.715 0 2.715
2.715 2.715 0
Si
2
Direct
0 0 0
.25 .25 .25"""
        raw = [
            {
                "id": f"s{i + 1}",
                "name": "硅",
                "text": text,
                "format": "poscar",
                "charge": 0,
                "multiplicity": 1,
                "role": "bulk",
                "fragments": [],
            }
            for i in range(systems)
        ]
        data = {
            "systems": raw,
            "direction": "晶体硅周期单点",
            "solvent": "",
            "structures": [visual.prepare_structure(s) for s in raw],
        }
        data["plans"] = chemistry.propose_plans(data)
        data["selected_plan_id"] = "cp2k-pbe-d3" if d3 else "cp2k-pbe"
        plan = next(p for p in data["plans"] if p["id"] == data["selected_plan_id"])
        folder, out = tmp_path / "输入", tmp_path / "结果"
        folder.mkdir()
        out.mkdir()
        info = chemistry.write_periodic_inputs(data, plan, folder)
        return data, plan, out, [folder / f["path"] for f in info["files"] if f["kind"] == "inp"]

    return build


@pytest.fixture
def configured(monkeypatch, tmp_path):
    data = tmp_path / "cp2k data"
    data.mkdir()
    for name in ("BASIS_MOLOPT", "GTH_POTENTIALS", "dftd3.dat"):
        (data / name).write_bytes(b"stub")
    monkeypatch.setenv("MOLWEAVE_CP2K_EXE", str(Path(sys.executable).resolve()))
    monkeypatch.setenv("MOLWEAVE_CP2K_DATA", str(data))
    return data


@pytest.fixture
def modern():
    # Synthetic output to check parser fields, not physical data.
    return """CP2K| version string: CP2K version 2025.1
 GLOBAL| Run type                                                     ENERGY_FORCE
 - Atoms: 2
 SCF WAVEFUNCTION OPTIMIZATION
 Step     Update method      Time    Convergence         Total energy    Change
 -------------------------------------------------------------------------
 1 P_Mix/Diag. 0.40E+00 0.1 1.234   -8.521D+00 -8.52E+00
 2 DIIS/Diag.  0.11E-09 0.2 0.0     -8.000D+00  5.21E-01
 *** SCF run converged in     2 steps ***
 Total energy: -8.000
 ENERGY| Total FORCE_EVAL ( QS ) energy [hartree]    -8.100D+00
 FORCES| Atomic forces [hartree/bohr]
 FORCES|   Atom      x               y               z                |f|
 FORCES|      1  3.0E-03        -4.0E-03         0.0E+00           5.0E-03
 FORCES|      2 -3.0E-03         4.0E-03         0.0E+00           5.0E-03
 FORCES| Sum     0.0E+00         0.0E+00         0.0E+00
 FORCES| Total atomic force                                       0.0E+00
 **** **** ****** ** PROGRAM ENDED AT 2026-01-01 09:14:32.980
"""
