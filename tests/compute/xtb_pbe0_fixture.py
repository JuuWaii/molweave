"""Synthetic RKS transcript for offline UI and protocol tests. Never shipped in the app."""

import json
import os
import time
from pathlib import Path

from molweave import xtb_pbe0
from molweave.compute import _conformer_worker as worker


def installation():
    return None, "synthetic-test-only"


def execute(data, exe, cancelled):
    assert exe is None
    raw = worker.encode(data)
    worker.validate_pair(raw)
    if os.environ.get("MW_FIXTURE_XTB_PBE0") == "1":
        hold = Path(os.environ["MOLWEAVE_HOME"]) / "hold-pbe0"
        deadline = time.monotonic() + 30
        while hold.is_file():
            if cancelled():
                return "cancelled", {}
            if time.monotonic() >= deadline:
                return "timeout", {}
            time.sleep(0.025)
    return transcript(data, -75.0 + data["atoms"][0][1][0] * 0.01)


def transcript(data, energy):
    raw = worker.encode(data)
    versions = {
        "pyscf": "2.15.0",
        "numpy": "1.synthetic",
        "scipy": "1.synthetic",
        "libxc": "1.synthetic",
    }
    meta = worker.metadata(data, raw, versions)
    summary = {
        "status": "success",
        "energy_eh": energy,
        "cycles": 1,
        "converged": True,
        "grid_points": 1200,
        "trace_ds": float(data["electrons"]),
    }
    native = f"""method = RKS
SCF conv_tol = 1e-10
SCF max_cycles = 80
direct_scf = True
XC library pyscf.dft.libxc version 1.synthetic
XC functionals = PBE0
init E= {energy}
cycle= 1 E= {energy} delta_E= 0 |g|= 1e-08 |ddm|= 1e-08
Extra cycle E= {energy} delta_E= 0 |g|= 1e-09 |ddm|= 1e-09
converged SCF energy = {energy}
"""
    result = worker.encode(
        dict(meta, **summary, scf_history_eh=[energy], scf_log_sha256=worker.digest(native.encode()))
    )
    log = f"{json.dumps(meta, sort_keys=True)}\n{native}{json.dumps(summary, sort_keys=True)}\nresult_sha256={worker.digest(result)}\n"
    return "success", {"result.json": result, "output.log": log.encode()}


def enable():
    xtb_pbe0.installation = installation
    xtb_pbe0.calc.execute = execute
