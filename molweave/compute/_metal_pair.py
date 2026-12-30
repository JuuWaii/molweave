"""Bounded Fe(II) SCF execution and engine-independent replay of both native records."""

from __future__ import annotations

import base64
import json
import math
import re
import time
from itertools import combinations
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

from . import _metal_worker as worker
from . import _process
from ._common import EH_KJ
from ._li_pbe0 import _iteration
from ._metal_worker import digest, encode, require

LIMITS = {"job.json": 8192, "done.json": 1024 * 1024, "output.log": 64 * 1024}
REASONS = {
    "success": "两态运行完成。查看时将重新核对原件。",
    "cancelled": "已取消两态试算，未采纳能量。",
    "timeout": "两态合计超过 1800 秒，未采纳能量。",
    "scf": "SCF 未收敛，不能给出两态差。请核对模型与电子态。",
    "installation": "请检查独立 Python 中的 PySCF 2.15.0、依赖与运行权限。",
    "process": "本机程序未正常完成。请核对引擎环境和临时空间。",
    "invalid": "计算记录、收敛轨迹或电子态无法核对，未采纳能量。",
}


def _unpack(value, columns):
    require(isinstance(value, str) and len(value) <= 330000)
    raw = base64.b64decode(value, validate=True)
    require(len(raw) == 175 * columns * 8 and base64.b64encode(raw).decode("ascii") == value)
    matrix = np.frombuffer(raw, dtype="<f8").reshape(175, columns)
    require(np.isfinite(matrix).all() and np.max(abs(matrix)) < 1e5)
    return matrix


def _numeric(v):
    return type(v) is float and math.isfinite(v) and abs(v) < 1e6


def _spin(row, s):
    restricted = row["spin"] == 0
    counts = [42] if restricted else [44, 40]
    require(len(row["occupations"]) == len(row["occupied"]) == len(counts))
    orbitals = []
    for occ, packed, n in zip(row["occupations"], row["occupied"], counts, strict=True):
        weight = 2 if restricted else 1
        require(
            type(occ) is list and len(occ) == 175 and all(_numeric(x) and x in (0, weight) for x in occ)
        )
        require(sum(occ) == n * weight)
        c = _unpack(packed, n)
        require(np.max(abs(c.T @ s @ c - np.eye(n))) < 1e-7)
        require(abs(float(np.trace((c @ c.T) @ s)) - n) < 1e-7)
        orbitals.append(c)
    a, b = orbitals[0], orbitals[-1]
    # For a single determinant, spin contamination is N_beta minus the
    # squared overlaps of occupied alpha and beta spin orbitals.
    cross = a.T @ s @ b
    expected = row["target_s2"] + row["n_beta"] - float(np.sum(cross**2))
    s2 = row["s2"]
    require(
        _numeric(s2)
        and abs(s2 - expected) < 1e-7
        and row["target_s2"] - 1e-8 <= s2 <= row["target_s2"] + row["n_beta"] + 1e-8
    )
    require(not restricted or s2 == 0)


def _check_energy(data, row):
    parts = row["components"]
    require(parts.keys() == {"e1", "coul", "exc", "nuc"} and all(map(_numeric, parts.values())))
    nuc = math.fsum(
        worker.BOHR * worker.Z[e] * worker.Z[f] / math.dist(a, b)
        for (e, a), (f, b) in combinations(data["atoms"], 2)
    )
    require(
        parts["coul"] > 0 and parts["e1"] < 0 and parts["exc"] < 0 and abs(parts["nuc"] - nuc) < 1e-8
    )
    require(
        _numeric(row["energy_eh"])
        and row["energy_eh"] < 0
        and abs(math.fsum(parts.values()) - row["energy_eh"]) < 1e-8
    )


def _check_log(data, versions, row, log):
    require(re.fullmatch(rb"[\x20-\x7e\n]+", log) and digest(log) == row["scf_log_sha256"])
    settings = [
        "method = DF" + row["formalism"],
        "initial guess = atom",
        "SCF conv_tol = 1e-08",
        "SCF max_cycles = 90",
        "direct_scf = False",
        "XC library pyscf.dft.libxc version " + versions["libxc"],
        "XC functionals = " + data["settings"]["xc"],
    ]
    n = row["cycles"]
    trace = row["trace"]
    require(type(n) is int and type(trace) is list and 1 <= n == len(trace) <= 90)
    lines = log.decode("ascii").splitlines()
    k = len(settings)
    require(lines[:k] == settings and len(lines) == k + 3 + n)
    previous = trace[0]["previous_eh"]
    require(_numeric(previous) and lines[k] == f"init E= {previous:.15g}")
    for i, r in enumerate(trace, 1):
        require(
            r.keys() == {"cycle", "energy_eh", "previous_eh", "gradient", "ddm"}
            and type(r["cycle"]) is int
            and r["cycle"] == i
        )
        e, g, change = r["energy_eh"], r["gradient"], r["ddm"]
        require(
            all(map(_numeric, (e, g, change, r["previous_eh"])))
            and min(g, change) >= 0
            and previous == r["previous_eh"]
        )
        difference = e - previous
        require(
            lines[k + i]
            == f"cycle= {i} E= {e:.15g}  delta_E= {difference:4.3g}  |g|= {g:4.3g}  |ddm|= {change:4.3g}"
        )
        require((abs(difference) < 1e-8 and g < 1e-4) == (i == n))
        previous = e
    energy = row["energy_eh"]
    # PySCF does one further diagonalization. Its final test is disjunctive.
    delta, gradient = _iteration(lines[-2], None, energy, previous)
    require((delta <= 1e-7 or gradient <= 3e-4) and abs(energy - previous) < 1e-5)
    end = f"converged SCF energy = {energy:.15g}"
    if row["multiplicity"] == 5:
        end += f"  <S^2> = {row['s2']:.8g}  2S+1 = {math.sqrt(1 + 4 * row['s2']):.8g}"
    require(lines[-1] == end)


def record_log(stdout, diagnostics):
    # PySCF warnings can contain absolute paths. Keep only bounded, recognized observations.
    observations = {
        "occupation_warnings": sum(
            line.startswith(b"WARN: HOMO ") for line in diagnostics.splitlines()
        ),
        "no_openmp": b"OpenMP is not available" in diagnostics,
    }
    return stdout + b"observations=" + encode(observations) + b"\n"


def verify(data, files):
    """Return only derived public fields. Never use a saved gap or display rounding."""
    require(files.keys() == LIMITS.keys() and all(0 < len(files[k]) <= v for k, v in LIMITS.items()))
    require(files["job.json"] == encode(data))
    raw = files["done.json"]
    result = json.loads(raw)
    require(
        result.keys() == {"schema", "versions", "states", "overlap"}
        and result["schema"] == worker.SCHEMA
        and encode(result) == raw
    )
    versions = result["versions"]
    require(
        versions.keys() == {"pyscf", "libxc", "numpy", "scipy"}
        and versions["pyscf"] == "2.15.0"
        and all(re.fullmatch(r"\d{1,4}(?:\.\d{1,4}){1,3}", x) for x in versions.values())
    )
    s = _unpack(result["overlap"], 175)
    require(np.max(abs(s - s.T)) < 1e-9 and np.max(abs(np.diag(s) - 1)) < 1e-9)
    require(np.linalg.eigvalsh(s)[0] > 1e-10)
    states = []
    log = files["output.log"]
    require(type(result["states"]) is list and len(result["states"]) == 2)
    for m, row in zip((1, 5), result["states"], strict=True):
        assigned = worker.point(data, m)
        other = {
            "scf_log_sha256",
            "energy_eh",
            "s2",
            "converged",
            "cycles",
            "grid_points",
            "trace",
            "components",
            "occupations",
            "occupied",
        }
        require(
            row.keys() == assigned.keys() | other
            and encode({k: row[k] for k in assigned}) == encode(assigned)
        )
        require(
            row["converged"] is True
            and type(row["grid_points"]) is int
            and 10000 <= row["grid_points"] <= 2000000
        )
        start = f"M={m} input={assigned['input_sha256']}\n".encode()
        require(log.startswith(start))
        native, match, log = log[len(start) :].partition(
            b"state_sha256=" + digest(encode(row)).encode() + b"\n"
        )
        require(match)
        _spin(row, s)
        _check_energy(data, row)
        _check_log(data, versions, row, native)
        states.append(
            {
                **{
                    k: row[k]
                    for k in (
                        "multiplicity",
                        "formalism",
                        "spin",
                        "n_alpha",
                        "n_beta",
                        "target_s2",
                        "s2",
                        "cycles",
                        "grid_points",
                        "energy_eh",
                        "converged",
                    )
                },
                "s2_deviation": row["s2"] - row["target_s2"],
                "trace": [{"cycle": t["cycle"], "energy_eh": t["energy_eh"]} for t in row["trace"]],
            }
        )
    prefix = b"done_sha256=" + digest(raw).encode() + b"\nobservations="
    require(log.startswith(prefix))
    observations = json.loads(log[len(prefix) :])
    require(
        log == prefix + encode(observations) + b"\n"
        and observations.keys() == {"occupation_warnings", "no_openmp"}
        and type(observations["occupation_warnings"]) is int
        and 0 <= observations["occupation_warnings"] <= 10000
        and type(observations["no_openmp"]) is bool
    )
    delta = states[1]["energy_eh"] - states[0]["energy_eh"]
    return {
        "observations": observations,
        "states": states,
        "versions": versions,
        "delta_eh": delta,
        "delta_kj_mol": delta * EH_KJ,
    }


def execute(data, exe, cancelled, progress, deadline):
    """Never run an uploaded file. Only a newly encoded in-memory job enters this directory."""
    with TemporaryDirectory(prefix="mw-metal-") as tmp:
        path = Path(tmp)
        job = encode(data)
        (path / "job.json").write_bytes(job)

        def watch():
            if (path / "progress").exists():
                step = _process._capture(path / "progress", 1)
                if step in (b"1", b"5"):
                    progress(int(step))
            return cancelled()

        log, diag, failure = _process.execute("pyscf-metal-pair", exe, path, deadline, cancelled=watch)
        if cancelled():
            return "cancelled", {}
        if time.monotonic() >= deadline:
            return "timeout", {}
        if len(diag) > LIMITS["output.log"] or len(log) > LIMITS["output.log"]:
            return "process", {}
        if failure:
            # PySCF writes warnings before the final, controlled failure marker.
            reason = {
                b"METAL_INSTALL": "installation",
                b"METAL_PYSCF_VERSION": "installation",
                b"SCF_NOT_CONVERGED": "scf",
            }.get(diag.rstrip().rpartition(b"\n")[-1], "process")
            return reason, {}
        files = {
            "job.json": job,
            "output.log": record_log(log, diag),
            "done.json": _process._capture(path / "done.json", LIMITS["done.json"]),
        }
        require(_process._capture(path / "job.json", LIMITS["job.json"]) == job)
        verify(data, files)
        return "success", files
