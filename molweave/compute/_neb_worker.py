"""Isolated tblite driver. Only import pinned sibling code, never the working directory."""

import hashlib
import json
import os
import sys
from contextlib import nullcontext
from pathlib import Path


def run(job, band, evaluate, emit):
    """The same ordered stream is replayed in the parent before it becomes a result."""
    n = len(band.x)
    while True:
        for i in ([0, n - 1] if not band.step else []) + list(range(1, n - 1)):
            x = band.x[i]
            energy, gradient, electronic = evaluate(x / job["bohr_angstrom"])
            band.point(i, energy, gradient)
            emit(
                event="point",
                step=band.step,
                index=i + 1,
                positions_angstrom=x.tolist(),
                energy_eh=energy,
                gradient_eh_bohr=gradient.tolist(),
                **electronic,
            )
        progress = band.resolve()
        emit(event="step", **progress)
        if band.reason:
            return band.reason
        band.advance()


def valid(job, neb):
    n, images = len(job["numbers"]), len(job["path_angstrom"])
    return (
        neb.budget.allowed(n, job["spatial_orbitals"], images)
        and job["task"] == "ci-neb"
        and job["config"] == neb.config(images, n)
        and all(
            job[k] == job["config"][k]
            for k in (
                "method",
                "medium",
                "charge",
                "multiplicity",
                "electronic_temperature_k",
                "max_iter",
                "accuracy",
                "bohr_angstrom",
            )
        )
        and job["uhf"] == 0
        and job["tblite"] == "0.8.0"
        and job["electronic_kbt_eh"] == 300 * 1.380649e-23 / 4.3597447222060e-18
        and all(type(z) is int and z in (1, 6, 7, 8, 9) for z in job["numbers"])
        and job["valence_electrons"] == sum(1 if z == 1 else z - 2 for z in job["numbers"])
        and job["valence_electrons"] % 2 == 0
        and job["spatial_orbitals"] == neb.budget.orbitals(job["numbers"])
        and len(job["pairs"]) == n * (n - 1) // 2
        and len(job["neighbors"]) == n
    )


def calculate():
    from importlib.util import module_from_spec, spec_from_file_location

    import numpy as np
    from tblite import library

    if tuple(library.get_version()) != (0, 8, 0):
        raise SystemExit("TBLITE_VERSION_MISMATCH")

    def trusted(name):
        spec = spec_from_file_location(name, Path(__file__).with_name(name + ".py"))
        module = module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    neb, opt = trusted("_neb"), trusted("_opt_worker")
    data = Path("job.json").read_bytes()
    job = json.loads(data)
    if not valid(job, neb) or np.shape(job["path_angstrom"]) != (
        job["config"]["images"],
        len(job["numbers"]),
        3,
    ):
        raise SystemExit("INVALID_XTB_JOB")
    evaluate = opt.evaluator(np, job, np.array(job["numbers"], dtype=np.int32))
    digest = hashlib.sha256(data)

    def emit(**event):
        digest.update(
            json.dumps(event, separators=(",", ":"), sort_keys=True, allow_nan=False).encode()
        )
        opt.emit(**event)

    emit(
        event="start",
        input_sha256=digest.hexdigest(),
        versions={"python": sys.version.split()[0], "numpy": np.__version__, "tblite": "0.8.0"},
    )
    diagnostic = {}
    try:
        band = neb.Band(job)
        reason = run(job, band, evaluate, emit)
    except (neb.Stop, opt.Stop) as exc:
        reason = str(exc)
        if reason in ("endpoint_a", "endpoint_b"):
            diagnostic["endpoint_force_ev_angstrom"] = neb.maximum(
                band.true[0 if reason == "endpoint_a" else -1]
            )
    opt.emit(event="end", reason=reason, evidence_sha256=digest.hexdigest(), **diagnostic)


if __name__ == "__main__":
    dlls = Path(sys.prefix) / "Library" / "bin"
    try:
        with os.add_dll_directory(dlls) if os.name == "nt" and dlls.is_dir() else nullcontext():
            calculate()
    except (ImportError, OSError):
        raise SystemExit("TBLITE_INSTALLATION_ERROR") from None
    except (ValueError, KeyError, TypeError, RuntimeError, ArithmeticError):
        raise SystemExit("TBLITE_CALCULATION_ERROR") from None
