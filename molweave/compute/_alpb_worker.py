"""One gas or ALPB calculation under python -I. No project imports or input-supplied code."""

import json
import math
import os
import re
import sys
from contextlib import nullcontext
from hashlib import sha256
from pathlib import Path

SOLVENTS = ("water", "acetonitrile", "methanol", "ethanol", "acetone", "dmso", "thf", "toluene")
KBT = 300 * 1.380649e-23 / 4.3597447222060e-18
SYMBOLS = {
    1: "H",
    3: "Li",
    4: "Be",
    5: "B",
    6: "C",
    7: "N",
    8: "O",
    9: "F",
    11: "Na",
    12: "Mg",
    13: "Al",
    14: "Si",
    15: "P",
    16: "S",
    17: "Cl",
    19: "K",
    20: "Ca",
    31: "Ga",
    32: "Ge",
    33: "As",
    34: "Se",
    35: "Br",
    53: "I",
}


def xyz(job):
    lines = [str(len(job["numbers"])), "MolWeave Angstrom"]
    for element, point in zip(job["elements"], job["positions_angstrom"], strict=True):
        lines.append(element + " " + " ".join(map(str, point)))
    return "\n".join(lines) + "\n"


def _series_solvent(job):
    """The single shared reference is position 1. Every later slot has a named model."""
    selected = job["solvents"]
    pos = job["position"]
    if (
        "pair_solvent" in job
        or not isinstance(selected, list)
        or not 2 <= len(selected) <= len(SOLVENTS)
        or any(s not in SOLVENTS for s in selected)
        or len(set(selected)) != len(selected)
        or job["point_count"] != len(selected) + 1
        or type(pos) is not int
        or not 1 <= pos <= job["point_count"]
        or job["medium"] != ("gas" if pos == 1 else "alpb")
        or not re.fullmatch("[a-f0-9]{32}", job["run_id"])
        or not re.fullmatch("[a-f0-9]{64}", job["source_binding"])
        or job["timeout_s"] != 600
    ):
        raise ValueError("INVALID_ALPB_SERIES")
    return None if pos == 1 else selected[pos - 2]


def validate(job):
    """Use exactly one explicit model. Never treat an unrecognized medium as gas."""
    if job["task"] == "xtb-media":
        solvent = _series_solvent(job)
    elif job["task"] == "xtb-alpb" and job["point_count"] == 2 and job["pair_solvent"] in SOLVENTS:
        solvent = job["pair_solvent"]
    else:
        raise ValueError("INVALID_ALPB_JOB")
    medium = job["medium"]
    if (
        medium not in ("gas", "alpb")
        or (medium == "gas" and ("solvent" in job or "convention" in job))
        or (medium == "alpb" and (job["solvent"] != solvent or job["convention"] != "gsolv"))
        or job["method"] != "GFN2-xTB"
        or job["tblite"] != "0.8.0"
        or type(job["charge"]) is not int
        or abs(job["charge"]) > 6
        or type(job["multiplicity"]) is not int
        or job["multiplicity"] != 1
        or type(job["uhf"]) is not int
        or job["uhf"] != 0
        or job["accuracy"] != 0.1
        or type(job["max_iter"]) is not int
        or job["max_iter"] != 250
        or job["bohr_angstrom"] != 0.529177210544
        or job["electronic_temperature_k"] != 300
        or job["electronic_kbt_eh"] != KBT
        or type(job["point_count"]) is not int
        or type(job["threads"]) is not int
        or job["threads"] != 1
        or type(job["timeout_s"]) is not int
        or not 1 <= job["timeout_s"] <= 600
        or not re.fullmatch("[a-f0-9]{64}", job["source_sha256"])
    ):
        raise ValueError("INVALID_ALPB_JOB")
    numbers = job["numbers"]
    pos = job["positions_angstrom"]
    if (
        not 2 <= len(numbers) <= 256
        or len(pos) != len(numbers)
        or any(type(z) is not int or z not in SYMBOLS for z in numbers)
        or sum(numbers) <= job["charge"]
        or (sum(numbers) - job["charge"]) % 2
        or job["elements"] != [SYMBOLS[z] for z in numbers]
        or any(
            len(row) != 3 or any(type(x) not in (int, float) or not -1e5 < x < 1e5 for x in row)
            for row in pos
        )
        or any(math.dist(a, b) < 0.50 for i, a in enumerate(pos) for b in pos[:i])
        or sha256(xyz(job).encode()).hexdigest() != job["geometry_sha256"]
    ):
        raise ValueError("INVALID_ALPB_GEOMETRY")


def settings(job):
    """Record effective numerical settings and the exact interaction added to this calculator."""
    fields = (
        "medium",
        "method",
        "charge",
        "uhf",
        "accuracy",
        "max_iter",
        "electronic_kbt_eh",
        "bohr_angstrom",
        "geometry_sha256",
        "threads",
    )
    if job["task"] == "xtb-media":
        fields += ("task", "run_id", "position", "point_count", "source_binding")
    return {
        **{k: job[k] for k in fields},
        "interaction": (
            ["alpb-solvation", job["solvent"], job["convention"]] if job["medium"] == "alpb" else []
        ),
    }


def calculate():
    import numpy as np
    from tblite import library
    from tblite.exceptions import TBLiteRuntimeError
    from tblite.interface import Calculator

    versions = {
        "tblite": ".".join(map(str, library.get_version())),
        "numpy": np.__version__,
        "python": sys.version.split()[0],
    }
    print(json.dumps(versions), flush=True)
    if versions["tblite"] != "0.8.0":
        raise SystemExit("TBLITE_VERSION_MISMATCH")
    payload = Path("job.json").read_bytes()
    digest = sha256(payload).hexdigest()
    job = json.loads(payload)
    validate(job)
    config = settings(job)
    print(f"input_sha256={digest}", flush=True)
    numbers = np.asarray(job["numbers"], dtype=np.int32)
    positions = np.asarray(job["positions_angstrom"], dtype=np.float64) / config["bohr_angstrom"]
    # Bind the native SCC transcript to done.json. Normalize line endings only
    # for this inner digest. The parent also hashes the exact stdout bytes.
    transcript = sha256()

    def logger(message):
        message = message.replace("\r\n", "\n").replace("\r", "\n")
        transcript.update((message + "\n").encode())
        print(message, flush=True)

    calc = Calculator(
        config["method"],
        numbers,
        positions,
        charge=float(config["charge"]),
        uhf=config["uhf"],
        color=False,
        logger=logger,
    )
    calc.set("max-iter", config["max_iter"])
    calc.set("accuracy", config["accuracy"])
    calc.set("temperature", config["electronic_kbt_eh"])
    calc.set("verbosity", 1)
    if config["medium"] == "alpb":
        try:
            calc.add(*config["interaction"])
        except (KeyError, RuntimeError, ValueError, TypeError):
            raise SystemExit("TBLITE_ALPB_ERROR") from None
    print(json.dumps(config), flush=True)
    try:
        point = calc.singlepoint()
    except TBLiteRuntimeError as exc:
        if "not converged" in str(exc).lower():
            raise SystemExit("XTB_SCC_NOT_CONVERGED") from None
        raise
    raw = {
        "method": config["method"],
        "input_sha256": digest,
        "settings": config,
        "scc_log_sha256": transcript.hexdigest(),
        "versions": versions,
        "converged": True,
        "energy_eh": float(point.get("energy")),
        "gradient_eh_bohr": point.get("gradient").tolist(),
        "atomic_charges_e": point.get("charges").tolist(),
        "orbital_occupations_e": point.get("orbital-occupations").tolist(),
    }
    data = (json.dumps(raw, indent=2, allow_nan=False) + "\n").encode()
    with Path("done.json").open("xb") as stream:
        stream.write(data)
    print(f"GFN2-xTB energy (Eh) = {raw['energy_eh']:.16g}", flush=True)
    print(f"raw_sha256={sha256(data).hexdigest()}", flush=True)


if __name__ == "__main__":
    # Keep manual replays under the same thread limits as the workbench.
    for variable in (
        "OMP_NUM_THREADS",
        "OMP_THREAD_LIMIT",
        "MKL_NUM_THREADS",
        "OPENBLAS_NUM_THREADS",
        "VECLIB_MAXIMUM_THREADS",
        "NUMEXPR_NUM_THREADS",
        "BLIS_NUM_THREADS",
    ):
        os.environ[variable] = "1"
    dlls = Path(sys.prefix) / "Library" / "bin"
    try:
        with os.add_dll_directory(dlls) if os.name == "nt" and dlls.is_dir() else nullcontext():
            calculate()
    except (ImportError, OSError):
        raise SystemExit("TBLITE_INSTALLATION_ERROR") from None
    except (KeyError, ValueError, RuntimeError, TypeError, ArithmeticError):
        raise SystemExit("TBLITE_CALCULATION_ERROR") from None
