"""Synthetic orbitals and energies for transport tests only. Never loaded by the application."""

from __future__ import annotations

import math
import time
from itertools import combinations
from pathlib import Path

import numpy as np

from molweave import metal_pair
from molweave.compute import _metal_pair as calc
from molweave.compute import _metal_worker as worker


def _state(data, m):
    state = worker.point(data, m)
    xyz = data["atoms"]
    nuclear = math.fsum(
        worker.BOHR * worker.Z[e] * worker.Z[f] / math.dist(a, b)
        for (e, a), (f, b) in combinations(xyz, 2)
    )
    restricted = m == 1
    final = -1600.0 if restricted else (-1600.02 if data["method"] == "pbe" else -1599.99)
    log = [
        f"method = DF{state['formalism']}",
        "initial guess = atom",
        "SCF conv_tol = 1e-08",
        "SCF max_cycles = 90",
        "direct_scf = False",
        "XC library pyscf.dft.libxc version 7.1.2",
        "XC functionals = " + data["settings"]["xc"],
    ]
    old = final + 0.45
    log.append(f"init E= {old:.15g}")
    trace = []
    for i, (d, g) in enumerate(((0.05, 0.02), (1e-9, 0.0002), (1e-11, 1e-6)), 1):
        e = final + d
        log.append(f"cycle= {i} E= {e:.15g}  delta_E= {e - old:4.3g}  |g|= {g:4.3g}  |ddm|= {g:4.3g}")
        trace.append({"cycle": i, "previous_eh": old, "energy_eh": e, "gradient": g, "ddm": g})
        old = e
    log.append(f"Extra cycle  E= {final:.15g}  delta_E= {final - old:4.3g}  |g|= 1e-06  |ddm|= 1e-07")
    log.append(f"converged SCF energy = {final:.15g}")
    if restricted:
        s2 = 0.0
        occ = [[2.0] * 42 + [0.0] * 133]
        coeff = [np.eye(175, 42)]
    else:
        s2 = 6.01
        occ = [[1.0] * n + [0.0] * (175 - n) for n in (44, 40)]
        coeff = [np.eye(175, 44), np.eye(175, 40)]
        coeff[1][39, 39] = math.sqrt(0.99)
        coeff[1][44, 39] = 0.1
        log[-1] += f"  <S^2> = {s2:.8g}  2S+1 = {math.sqrt(1 + 4 * s2):.8g}"
    log = "\n".join(log) + "\n"
    parts = {"coul": 1200.0, "exc": -120.0, "nuc": nuclear, "e1": final - 1080.0 - nuclear}
    state.update(
        energy_eh=final,
        components=parts,
        s2=s2,
        converged=True,
        grid_points=150000,
        cycles=len(trace),
        trace=trace,
        occupations=occ,
        occupied=[worker._pack(a) for a in coeff],
        scf_log_sha256=worker.digest(log.encode()),
    )
    return state, log


def fixture(data):
    states, logs = zip(*[_state(data, m) for m in (1, 5)], strict=True)
    versions = {"pyscf": "2.15.0", "libxc": "7.1.2", "numpy": "2.3.1", "scipy": "1.16.1"}
    raw = worker.encode(
        {
            "schema": worker.SCHEMA,
            "versions": versions,
            "states": states,
            "overlap": worker._pack(np.eye(175)),
        }
    )
    stdout = "".join(worker.transcript(s, l) for s, l in zip(states, logs, strict=True))
    stdout += "done_sha256=" + worker.digest(raw) + "\n"
    return {
        "output.log": calc.record_log(stdout.encode(), b""),
        "job.json": worker.encode(data),
        "done.json": raw,
    }


def simulate(data, exe, cancelled, progress, deadline):
    for m in (1, 5):
        progress(m)
        for _ in range(30):
            if cancelled():
                return "cancelled", {}
            time.sleep(0.02)
    return "success", fixture(data)


def installation():
    return Path("synthetic-never-execute"), "f" * 64


def install():
    metal_pair.installation = installation
    calc.execute = simulate
