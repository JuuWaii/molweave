"""Standalone GFN2-xTB single point. Only the parent constructs job.json."""

import hashlib
import json
import os
import sys
from contextlib import nullcontext
from pathlib import Path


def calculate():
    import numpy as np
    from tblite import library
    from tblite.exceptions import TBLiteRuntimeError
    from tblite.interface import Calculator

    version = ".".join(map(str, library.get_version()))
    versions = {"tblite": version, "numpy": np.__version__, "python": sys.version.split()[0]}
    print(json.dumps(versions), flush=True)
    if version != "0.8.0":
        raise SystemExit("TBLITE_VERSION_MISMATCH")
    payload = Path("job.json").read_bytes()
    job = json.loads(payload)
    digest = hashlib.sha256(payload).hexdigest()
    if "frame_index" in job:
        index = job["frame_index"]
        if type(index) is not int or not 1 <= index <= 8:
            raise SystemExit("INVALID_XTB_JOB")
        print(f"frame={index} input_sha256={digest}", flush=True)
    if (
        job["method"] != "GFN2-xTB"
        or job["tblite"] != version
        or job["task"] != "singlepoint"
        or type(job["charge"]) is not int
        or abs(job["charge"]) > 6
        or job["uhf"] != 0
        or job["accuracy"] != 0.1
        or not 1 <= job["max_iter"] <= 250
        or job["bohr_angstrom"] != 0.529177210544
        or not 0.00094 < job["electronic_kbt_eh"] < 0.00096
        or job["multiplicity"] != 1
        or job["medium"] != "gas"
        or not 2 <= len(job["numbers"]) <= 256
    ):
        raise SystemExit("INVALID_XTB_JOB")
    # The API takes atomic units. A conversion also occurs in the finite-difference tests.
    numbers = np.asarray(job["numbers"], dtype=np.int32)
    positions = np.asarray(job["positions_angstrom"], dtype=np.float64) / job["bohr_angstrom"]
    n = len(numbers)
    if (
        numbers.shape != (n,)
        or positions.shape != (n, 3)
        or not np.isfinite(positions).all()
        or np.any(np.abs(positions) > 200000)
        or not np.isin(
            numbers,
            [1, 3, 4, 5, 6, 7, 8, 9, 11, 12, 13, 14, 15, 16, 17, 19, 20, 31, 32, 33, 34, 35, 53],
        ).all()
    ):
        raise SystemExit("INVALID_XTB_GEOMETRY")

    print("GFN2-xTB / gas / single point", flush=True)
    print(f"atoms={n} charge={job['charge']} uhf=0 positions=bohr", flush=True)
    calc = Calculator("GFN2-xTB", numbers, positions, charge=float(job["charge"]), uhf=0, color=False)
    calc.set("accuracy", job["accuracy"])
    calc.set("max-iter", job["max_iter"])
    calc.set("temperature", job["electronic_kbt_eh"])
    calc.set("verbosity", 1)
    # tblite raises on non-convergence. Never save intermediate iterations as a result.
    try:
        result = calc.singlepoint()
    except TBLiteRuntimeError as exc:
        if "not converged" in str(exc).lower():
            raise SystemExit("XTB_SCC_NOT_CONVERGED") from None
        raise
    output = {
        "method": "GFN2-xTB",
        "input_sha256": digest,
        "versions": versions,
        "converged": True,
        "energy_eh": float(result.get("energy")),
        "gradient_eh_bohr": result.get("gradient").tolist(),
        "atomic_charges_e": result.get("charges").tolist(),
        "orbital_occupations_e": result.get("orbital-occupations").tolist(),
    }
    data = (json.dumps(output, indent=2, allow_nan=False) + "\n").encode()
    with Path("done.json").open("xb") as stream:
        stream.write(data)
    print(f"GFN2-xTB energy (Eh) = {output['energy_eh']:.16g}", flush=True)


if __name__ == "__main__":
    # Native conda-forge libraries live next to the configured interpreter on Windows.
    dlls = Path(sys.prefix) / "Library" / "bin"
    try:
        with os.add_dll_directory(dlls) if os.name == "nt" and dlls.is_dir() else nullcontext():
            calculate()
    except (ImportError, OSError):
        raise SystemExit("TBLITE_INSTALLATION_ERROR") from None
    except (ValueError, KeyError, TypeError, RuntimeError, ArithmeticError):
        raise SystemExit("TBLITE_CALCULATION_ERROR") from None
