"""Trusted, standalone tblite driver for a two-step Cartesian gradient stencil."""

import hashlib
import json
import math
import os
import sys
from contextlib import nullcontext
from pathlib import Path

BOHR = 0.529177210544
STEPS = (0.005, 0.010)  # angstrom
ACCURACY = 0.0001
FORCE_LIMIT = 0.0005
MIN_DISTANCE = 0.50
PROBE = 0.05
DIPOLE_SOURCE = "tblite-result-dipole-v1"


def point_digest(input_sha256, row):
    """Keep each moment bound to the same call's geometry, gradient and ordinal."""
    payload = json.dumps([input_sha256, row], allow_nan=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode()).hexdigest()


def stencil(size):
    """Zero-based flattened xyz components, in atom-major order."""
    yield -1, 0.0
    for h in STEPS:
        for index in range(3 * size):
            yield index, h
            yield index, -h


def geometry_ok(x):
    return all(math.isfinite(v) and abs(v) < 1e5 for row in x for v in row) and all(
        math.dist(a, b) >= MIN_DISTANCE for i, a in enumerate(x) for b in x[:i]
    )


def emit(**event):
    print(json.dumps(event, allow_nan=False, separators=(",", ":")), flush=True)


def probes():
    # Separate, opt-in second job. Never add points to an ordinary frequency record.
    return ((-2, -PROBE), (-2, PROBE))


def calculate(*, sides=False):
    import numpy as np
    from tblite import library
    from tblite.exceptions import TBLiteRuntimeError
    from tblite.interface import Calculator

    version = ".".join(map(str, library.get_version()))
    if version != "0.8.0":
        raise SystemExit("TBLITE_VERSION_MISMATCH")
    payload = Path("job.json").read_bytes()
    job = json.loads(payload)
    n = len(job["numbers"])
    minimum = not sides and job["task"] == "minimum-frequencies"
    if (
        (not minimum and job["task"] != ("peak-probes" if sides else "frequencies"))
        or job["dipole_source"] != DIPOLE_SOURCE
        or job["method"] != "GFN2-xTB"
        or job["tblite"] != version
        or job["medium"] != "gas"
        or job["multiplicity"] != 1
        or job["uhf"] != 0
        or type(job["charge"]) is not int
        or abs(job["charge"]) > 6
        or not 2 <= n <= 32
        or job["max_evaluations"] != (2 if sides else 12 * n + 1)
        or tuple(job["steps_angstrom"]) != STEPS
        or job["bohr_angstrom"] != BOHR
        or job["force_threshold_eh_bohr"] != (1e-5 if minimum else FORCE_LIMIT)
        or job["accuracy"] != ACCURACY
        or not 1 <= job["max_iter"] <= 250
        or job["electronic_kbt_eh"] != 300 * 1.380649e-23 / 4.3597447222060e-18
        or job["valence_electrons"] % 2
        or not 0 < job["valence_electrons"] <= 2 * job["spatial_orbitals"]
    ):
        raise SystemExit("INVALID_XTB_JOB")
    numbers = np.asarray(job["numbers"], dtype=np.int32)
    center = np.asarray(job["positions_angstrom"], dtype=np.float64)
    if (
        numbers.shape != (n,)
        or center.shape != (n, 3)
        or not geometry_ok(center)
        or not np.isin(
            numbers,
            [1, 3, 4, 5, 6, 7, 8, 9, 11, 12, 13, 14, 15, 16, 17, 19, 20, 31, 32, 33, 34, 35, 53],
        ).all()
    ):
        raise SystemExit("INVALID_XTB_GEOMETRY")
    if sides or minimum or "config" in job:
        # All path continuations share the original path budget, including the
        # selected number of images. Ordinary harmonic jobs have no config.
        from importlib.util import module_from_spec, spec_from_file_location

        spec = spec_from_file_location("_path_budget", Path(__file__).with_name("_path_budget.py"))
        budget = module_from_spec(spec)
        spec.loader.exec_module(budget)
        cfg = job["config"]
        if (
            not budget.allowed(n, job["spatial_orbitals"], cfg["images"])
            or job["spatial_orbitals"] != budget.orbitals(job["numbers"])
            or job["charge"] != 0
            or job["max_iter"] != 250
            or job["timeout_s"] != budget.PEAK_TIMEOUT
            or cfg["atoms_count"] != n
            or cfg["max_evaluations"] != (2 * (12 * n + 1) if minimum else 12 * n + 3)
            or cfg["timeout_s"] != (2 if minimum else 1) * job["timeout_s"]
            or not 1 < cfg["peak_index"] < cfg["images"]
        ):
            raise SystemExit("INVALID_XTB_JOB")
    if minimum and (
        type(job["sign"]) is not int
        or job["sign"] not in (-1, 1)
        or job["accepted_step"] != cfg["last_steps"][int(job["sign"] > 0)]
        or cfg["max_evaluations_per_side"] != job["max_evaluations"]
        or cfg["max_force_eh_bohr"] != 1e-5
        or cfg["center_energy_tolerance_eh"] != 1e-9
        or cfg["center_gradient_tolerance_eh_bohr"] != 1e-8
    ):
        raise SystemExit("INVALID_XTB_JOB")
    if sides:
        direction = np.asarray(job["direction"], dtype=float)
        if (
            direction.shape != center.shape
            or not np.isfinite(direction).all()
            or abs(np.linalg.norm(direction, axis=1).max() - 1) > 1e-10
        ):
            raise SystemExit("INVALID_XTB_JOB")
    input_sha256 = hashlib.sha256(payload).hexdigest()
    emit(
        event="start",
        input_sha256=input_sha256,
        versions={"tblite": version, "numpy": np.__version__, "python": sys.version.split()[0]},
    )
    evaluations = 0
    for index, h in probes() if sides else stencil(n):
        x = center.copy()
        if index >= 0:
            x.flat[index] += h
        elif sides:
            x += h * direction
        if not geometry_ok(x):
            emit(event="end", reason="geometry", evaluations=evaluations)
            return
        evaluations += 1
        emit(event="evaluate", evaluation=evaluations, coordinate=index, offset_angstrom=h)
        try:
            # Never recycle a displaced density or reuse symmetry-equivalent sites.
            calc = Calculator(
                "GFN2-xTB", numbers, x / BOHR, charge=float(job["charge"]), uhf=0, color=False
            )
            calc.set("accuracy", ACCURACY)
            calc.set("max-iter", job["max_iter"])
            calc.set("temperature", job["electronic_kbt_eh"])
            calc.set("verbosity", 0)
            result = calc.singlepoint()
            e = float(result.get("energy"))
            g = result.get("gradient")
            dipole = result.get("dipole")
            charges = result.get("charges")
            occ = result.get("orbital-occupations")
        except TBLiteRuntimeError as exc:
            reason = "scc" if "not converged" in str(exc).lower() else "electronic"
            emit(event="end", reason=reason, evaluations=evaluations)
            return
        if (
            not math.isfinite(e)
            or abs(e) >= 1e8
            or dipole.shape != (3,)
            or not np.isfinite(dipole).all()
            or np.max(np.abs(dipole)) >= 1e8
            or g.shape != (n, 3)
            or not np.isfinite(g).all()
            or np.max(np.abs(g)) >= 1e8
            or charges.shape != (n,)
            or not np.isfinite(charges).all()
            or abs(math.fsum(charges) - job["charge"]) > 1e-5
            or occ.shape != (job["spatial_orbitals"],)
            or not np.isfinite(occ).all()
            or np.any((occ < -1e-8) | (occ > 2 + 1e-8))
            or abs(math.fsum(occ) - job["valence_electrons"]) > 1e-5
        ):
            emit(event="end", reason="electronic", evaluations=evaluations)
            return
        point = {
            "event": "gradient",
            "evaluation": evaluations,
            "converged": True,
            "positions_angstrom": x.tolist(),
            "energy_eh": e,
            "gradient_eh_bohr": g.tolist(),
            "dipole_e_bohr": dipole.tolist(),
            "atomic_charges_e": charges.tolist(),
            "orbital_occupations_e": occ.tolist(),
        }
        emit(**point, point_sha256=point_digest(input_sha256, point))
        if (
            minimum
            and index == -1
            and (
                max(math.hypot(*v) for v in g) > cfg["max_force_eh_bohr"]
                or abs(e - job["source_energy_eh"]) > cfg["center_energy_tolerance_eh"]
                or np.max(np.abs(g - job["source_gradient_eh_bohr"]))
                > cfg["center_gradient_tolerance_eh_bohr"]
            )
        ):
            emit(event="end", reason="center_mismatch", evaluations=evaluations)
            return
        if index == -1 and max(math.hypot(*v) for v in g) > FORCE_LIMIT:
            emit(event="end", reason="force_limit", evaluations=evaluations)
            return
    emit(event="end", reason="completed", evaluations=evaluations)


if __name__ == "__main__":
    dlls = Path(sys.prefix) / "Library" / "bin"
    try:
        with os.add_dll_directory(dlls) if os.name == "nt" and dlls.is_dir() else nullcontext():
            calculate(sides=sys.argv[1:] == ["peak-probes"])
    except (ImportError, OSError):
        raise SystemExit("TBLITE_INSTALLATION_ERROR") from None
    except (ValueError, KeyError, TypeError, RuntimeError, ArithmeticError):
        raise SystemExit("TBLITE_CALCULATION_ERROR") from None
