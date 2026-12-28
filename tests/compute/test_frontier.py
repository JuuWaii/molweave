"""Offline replay of the water fixture. PySCF is never imported by these tests.

frontier-water.json holds the SCF part of a PySCF 2.15.0 water RHF/STO-3G run.
Rebuild the s/p orbitals analytically here instead of committing 11 MB of grids.
Only these tests rebind the archived coefficients to a fresh test ID and input.
"""

import base64
import json
import math
from pathlib import Path

import numpy as np
import pytest

from molweave.compute import _frontier as calc
from molweave.compute import _frontier_worker as worker
from molweave.compute._frontier_worker import digest, encode

FIXTURE = Path(__file__).parent / "evidence" / "frontier-water.json"
RUN = "0123456789ab"


def _water_fields(data, record):
    assert data["basis"] == "STO-3G" and data["atom_count"] == 3
    centers = np.array([xyz for _, xyz in data["atoms"]]) / 0.52917721092
    coords = np.linspace(centers.min(0) - 4, centers.max(0) + 4, 49)
    points = np.moveaxis(np.meshgrid(*coords.T, indexing="ij"), 0, -1).reshape(-1, 3)
    ao = []
    for center, (element, _) in zip(centers, data["atoms"], strict=True):
        dr = points - center
        r2 = (dr * dr).sum(axis=1)
        for order, exps, coeffs in record["shells"][element]:
            radial = sum(c * np.exp(-a * r2) for c, a in zip(coeffs, exps, strict=True)) / math.sqrt(
                4 * math.pi
            )
            if order == 0:
                ao.append(radial)
            else:
                assert order == 1
                ao.extend(dr.T * math.sqrt(3) * radial)
    coeff = np.frombuffer(base64.b64decode(record["coefficients"]), "<f8").reshape(7, 7)
    return coeff.T @ np.array(ao)


def bind(files, record):
    record["cubes"] = {k: digest(v) for k, v in files.items() if k.endswith(".cube")}
    files["done.json"] = encode(record)
    transcript = files["output.log"].split(b"result_sha256=")[0]
    files["output.log"] = transcript + b"result_sha256=" + digest(files["done.json"]).encode() + b"\n"


def replay(data, rid, *, cancelled=None, deadline=None):
    fixture = json.loads(FIXTURE.read_bytes())
    assert data["atoms"] == fixture["atoms"] and data["charge"] == 0
    record = fixture["scf"]
    record.update(run_id=rid, input_sha256=digest(encode(data)))
    fields = _water_fields(data, record)
    files = {
        "job.json": encode(data),
        "geometry.xyz": worker.xyz(data["atoms"]),
        "run.txt": rid.encode(),
        "output.log": ("\n".join(fixture["transcript"]) + "\n").encode(),
    }
    for i, label, name in worker.indices(data):
        files[name] = worker.cube(data, i, label, digest(encode(record)), fields[i - 1])
    bind(files, record)
    return files


@pytest.fixture(scope="module")
def water():
    f = json.loads(FIXTURE.read_bytes())
    data = worker.job("hf-sto3g", f["atoms"], "0" * 64, "1" * 64, [])
    return data, replay(data, RUN)


def test_water_fixture_independent_sp_fields(water):
    data, files = water
    result = calc.verify(data, RUN, files)
    assert result["gap_ev"] == pytest.approx(27.13317675315)
    assert result["homo"] == 5 and result["lumo"] == 6
    assert [o["index"] for o in result["orbitals"]] == [4, 5, 6, 7]
    assert result["total_energy_eh"] == pytest.approx(-74.96294133683588)
    assert result["grid_points"] is None


@pytest.mark.parametrize(
    "issue",
    [
        "run",
        "input",
        "coords",
        "converged",
        "log",
        "settings",
        "scf",
        "history",
        "version",
        "unoccupied",
        "charge",
        "spin",
        "trace",
        "nan",
        "coeff",
        "energy",
        "shell",
        "F",
        "axis",
        "swap",
        "value",
        "truncated",
        "extra",
        "sign",
        "nonfinite",
    ],
)
def test_inconsistent_evidence_even_when_inner_hashes_renewed(water, issue):
    data, original = water
    files = dict(original)
    raw = json.loads(files["done.json"])
    cube = files["lumo.cube"]
    if issue == "run":
        raw["run_id"] = "b" * 12
    elif issue == "input":
        raw["input_sha256"] = "c" * 64
    elif issue == "coords":
        files["geometry.xyz"] += b"\n"
    elif issue == "converged":
        raw["converged"] = 1
    elif issue == "log":
        files["output.log"] = files["output.log"].replace(b"converged ", b"")
    elif issue == "settings":
        files["output.log"] = files["output.log"].replace(b"RHF", b"UHF")
        raw["scf_log_sha256"] = digest(files["output.log"].split(b"result_sha256=")[0])
    elif issue == "scf":
        raw["scf_history_eh"][1] -= 0.1
    elif issue == "history":
        raw["scf_history_eh"] = None
    elif issue == "version":
        raw["versions"]["pyscf"] = "2.14.0"
    elif issue == "unoccupied":
        raw["occupations"] = [2.0] * 7
    elif issue in ("charge", "spin"):
        files["job.json"] = encode({**data, issue: 1})
    elif issue == "trace":
        raw["trace_ds"] = 9.0
    elif issue == "nan":
        raw["coefficients"] = base64.b64encode(np.full((7, 7), np.nan, "<f8").tobytes()).decode()
    elif issue == "coeff":
        raw["coefficients"] = raw["fock"]
    elif issue == "energy":
        raw["orbital_eh"][5] += 0.0001
    elif issue == "shell":
        raw["shells"]["H"][0][1][0] *= 1.01
    elif issue == "F":
        raw["fock"] = raw["coefficients"]
    elif issue == "axis":
        files["lumo.cube"] = cube.replace(b"   49 ", b"   48 ", 1)
    elif issue == "swap":
        files["lumo.cube"] = files["homo.cube"]
    elif issue == "truncated":
        files["lumo.cube"] = cube[:-80]
    elif issue == "extra":
        files["lumo.cube"] += b"0\n"
    else:
        prefix = worker.header(
            data, 6, "LUMO", digest(encode({k: v for k, v in raw.items() if k != "cubes"}))
        )
        values = np.fromstring(cube[len(prefix) :], sep=" ")
        if issue == "sign":
            values *= -1
        elif issue == "value":
            values[60123] += 1e-6
        else:
            values[60123] = np.nan
        files["lumo.cube"] = prefix + worker.cube(data, 6, "LUMO", "d" * 64, values)[len(prefix) :]
    bind(files, raw)
    with pytest.raises(ValueError):
        calc.verify(data, RUN, files)


@pytest.mark.parametrize(
    "atoms",
    [
        [["H", [0.0, 0.0, 0.0]]],
        [["O", [0, 0, 0]], ["H", [0.97, 0, 0]]],
        [["H", [0, 0, 0]], ["H", [0, 0, float("inf")]]],
        [["C", [0, 0, 0]], ["C", [0, 0, 0.3]]],
        [["O", [0, 0, 0]], ["O", [0, 0, 21.0]]],
        [["Li", [0, 0, 0]], ["H", [1.0, 0, 0]]],
        [["F", [i, 0, 0]] for i in range(10)],
        [["H", [i, 0, 0]] for i in range(14)],
    ],
)
def test_worker_rejects_unsafe_geometries_and_shells(atoms):
    with pytest.raises(ValueError):
        worker.job("hf-sto3g", atoms, "a" * 64, "b" * 64, [])


def test_tiny_basis_and_frontier_indices():
    atoms = [["H", [0.0, 0.0, 0.0]], ["H", [0.74, 0.0, 0.0]]]
    job = worker.job("hf-sto3g", atoms, "a" * 64, "b" * 64, [])
    assert worker.indices(job) == [(1, "HOMO", "homo.cube"), (2, "LUMO", "lumo.cube")]
    pbe = worker.job("pbe0-svp", atoms, "a" * 64, "b" * 64, [])
    assert [i for i, _, _ in worker.indices(pbe)] == [1, 2, 3]
