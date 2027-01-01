"""Isolated GFN2-xTB / Cartesian L-BFGS worker. No imports from the work directory."""

import hashlib
import json
import math
import os
import sys
from contextlib import nullcontext
from pathlib import Path

# Coordinates and the step bound are exchanged in angstrom. All internal
# displacements, gradients, energies and dot products use atomic units.
BOHR = 0.529177210544
OPTIONS = {
    "algorithm": "L-BFGS",
    "history_size": 16,
    "armijo": 1e-4,
    "max_backtracks": 10,
    "max_step_angstrom": 0.20,
    "min_distance_angstrom": 0.50,
    "max_force_eh_bohr": 0.0005,
}
TIGHT_OPTIONS = {**OPTIONS, "max_force_eh_bohr": 0.00001}


def settings(precision):
    """Fixed accuracy, step limit, atom limit and L-BFGS options."""
    if precision == "standard":
        return 0.1, 120, 96, OPTIONS
    if precision == "tight":
        return 0.0001, 240, 32, TIGHT_OPTIONS
    raise ValueError("松弛精度仅可选择 standard 或 tight。")


def profile(job):
    """Keep the original, untagged standard log format and input bytes."""
    if "precision" not in job:
        return {}
    return {
        "precision": job["precision"],
        "accuracy": job["accuracy"],
        "force_threshold_eh_bohr": job["optimizer"]["max_force_eh_bohr"],
        "max_steps": job["max_steps"],
        "max_evaluations": job["max_evaluations"],
    }


class Stop(RuntimeError):
    """Controlled failure code, never a backend exception message."""


def emit(**row):
    print(json.dumps(row, allow_nan=False, separators=(",", ":")), flush=True)


def direction(np, gradient, history):
    # L-BFGS two-loop recursion. Each stored pair has positive curvature.
    q = gradient.copy()
    weights = []
    for s, y, rho in reversed(history):
        weight = rho * np.sum(s * q)
        q -= weight * y
        weights.append(weight)
    if history:
        _, y, rho = history[-1]
        q *= np.clip(1.0 / rho / np.sum(y * y), 0.1, 100.0)
    for (s, y, rho), weight in zip(history, reversed(weights), strict=True):
        q += s * (weight - rho * np.sum(y * q))
    return -q


def allowed(np, x, pairs, opt):
    if not np.isfinite(x).all() or np.max(np.abs(x)) * BOHR >= 1e5:
        return False
    distances = np.linalg.norm(x[pairs[0]] - x[pairs[1]], axis=1)
    return bool(np.min(distances) * BOHR >= opt["min_distance_angstrom"])


def trials(np, x, g, history, pairs, opt):
    """Only geometrically valid backtracks reach the electronic solver."""
    d = direction(np, g, history)
    if not np.isfinite(d).all() or np.sum(d * g) >= 0:
        history.clear()
        d = -g
    d *= min(1.0, opt["max_step_angstrom"] / BOHR / np.max(np.linalg.norm(d, axis=1)))
    for backtrack in range(opt["max_backtracks"] + 1):
        s = d * (0.5**backtrack)
        trial = x + s
        if allowed(np, trial, pairs, opt):
            yield s, trial


def update_history(np, history, s, y, opt):
    sy = np.sum(s * y)
    if sy > 1e-12:
        history.append((s, y, 1.0 / sy))
        del history[: -opt["history_size"]]


def solve(np, job, evaluate, *, guard=None, output=None):
    write = output or emit
    opt = job["optimizer"]
    coords = np.asarray(job["positions_angstrom"], dtype=np.float64)
    n = len(job["numbers"])
    if coords.shape != (n, 3):
        raise Stop("geometry")
    pairs = np.triu_indices(n, k=1)

    x = coords / BOHR
    if not allowed(np, x, pairs, opt) or (guard and not guard(coords, coords)):
        raise Stop("geometry")
    tight = job.get("precision") == "tight"
    steps = evaluations = 0
    history = []
    try:
        evaluations += 1
        write(event="evaluate", evaluation=evaluations)
        energy, g, properties = evaluate(x)
        while True:
            peak = float(np.max(np.linalg.norm(g, axis=1)))
            rms = float(np.sqrt(np.mean(g * g)))
            write(
                event="step",
                step=steps,
                evaluations=evaluations,
                positions_angstrom=(coords if steps == 0 else x * BOHR).tolist(),
                energy_eh=energy,
                gradient_eh_bohr=g.tolist(),
                max_force_eh_bohr=peak,
                rms_gradient_eh_bohr=rms,
                **properties,
            )
            if peak <= opt["max_force_eh_bohr"]:
                reason = "converged"
                break
            if steps >= job["max_steps"]:
                reason = "step_limit"
                break

            rejected = "geometry"
            for s, trial in trials(np, x, g, history, pairs, opt):
                if evaluations >= job["max_evaluations"]:
                    raise Stop("evaluation_limit")
                if guard and not guard(x * BOHR, trial * BOHR):
                    raise Stop("geometry")
                evaluations += 1
                write(event="evaluate", evaluation=evaluations)
                trial_e, trial_g, trial_properties = evaluate(trial)
                if trial_e < energy and trial_e <= energy + opt["armijo"] * np.sum(s * g):
                    break
                if tight:
                    write(
                        event="reject",
                        evaluations=evaluations,
                        positions_angstrom=(trial * BOHR).tolist(),
                        energy_eh=trial_e,
                        **(dict(trial_properties, gradient_eh_bohr=trial_g.tolist()) if guard else {}),
                    )
                rejected = "no_descent"
            else:
                raise Stop(rejected)

            update_history(np, history, s, trial_g - g, opt)
            if tight:
                # Store the actual update in bohr to replay the history without
                # losing significant digits by subtracting large absolute positions.
                trial_properties["move_bohr"] = s.tolist()
            steps += 1
            x, energy, g, properties = trial, trial_e, trial_g, trial_properties
    except Stop as exc:
        reason = str(exc)
    write(event="end", reason=reason, steps=steps, evaluations=evaluations)


def calculate():
    import numpy as np
    from tblite import library

    version = ".".join(map(str, library.get_version()))
    if version != "0.8.0":
        raise SystemExit("TBLITE_VERSION_MISMATCH")
    payload = Path("job.json").read_bytes()
    job = json.loads(payload)
    accuracy, step_limit, atom_limit, options = settings(job.get("precision", "standard"))
    if (
        job["method"] != "GFN2-xTB"
        or job["task"] != "optimize"
        or job["tblite"] != version
        or job["medium"] != "gas"
        or job["multiplicity"] != 1
        or job["uhf"] != 0
        or type(job["charge"]) is not int
        or abs(job["charge"]) > 6
        or job["bohr_angstrom"] != BOHR
        or ("precision" in job and job["precision"] != "tight")
        or job["accuracy"] != accuracy
        or type(job["max_iter"]) is not int
        or not 1 <= job["max_iter"] <= 250
        or ("precision" in job and job["max_iter"] != 250)
        or job["electronic_temperature_k"] != 300
        or job["electronic_kbt_eh"] != 300 * 1.380649e-23 / 4.3597447222060e-18
        or type(job["max_steps"]) is not int
        or not 1 <= job["max_steps"] <= step_limit
        or type(job["max_evaluations"]) is not int
        or job["max_evaluations"] != 2 * job["max_steps"] + 1
        or type(job["timeout_s"]) is not int
        or not 1 <= job["timeout_s"] <= 600
        or not 2 <= len(job["numbers"]) <= atom_limit
        or job["optimizer"] != options
    ):
        raise SystemExit("INVALID_XTB_JOB")
    numbers = np.asarray(job["numbers"], dtype=np.int32)
    if (
        numbers.shape != (len(job["numbers"]),)
        or not np.isin(
            numbers,
            [1, 3, 4, 5, 6, 7, 8, 9, 11, 12, 13, 14, 15, 16, 17, 19, 20, 31, 32, 33, 34, 35, 53],
        ).all()
    ):
        raise SystemExit("INVALID_XTB_GEOMETRY")
    emit(
        event="start",
        input_sha256=hashlib.sha256(payload).hexdigest(),
        versions={"tblite": version, "numpy": np.__version__, "python": sys.version.split()[0]},
        **profile(job),
    )

    solve(np, job, evaluator(np, job, numbers))


def evaluator(np, job, numbers):
    """Independent, checked electronic solutions shared with the path worker."""
    from tblite.exceptions import TBLiteRuntimeError
    from tblite.interface import Calculator

    def evaluate(x):
        # A fresh electronic solution at each trial prevents a rejected trial's
        # density from becoming the next accepted point's electronic state.
        try:
            calc = Calculator("GFN2-xTB", numbers, x, charge=float(job["charge"]), uhf=0, color=False)
            calc.set("accuracy", job["accuracy"])
            calc.set("max-iter", job["max_iter"])
            calc.set("temperature", job["electronic_kbt_eh"])
            calc.set("verbosity", 0)
            result = calc.singlepoint()
            energy = float(result.get("energy"))
            gradient = result.get("gradient")
            charges = result.get("charges")
            occupations = result.get("orbital-occupations")
        except TBLiteRuntimeError as exc:
            reason = "scc" if "not converged" in str(exc).lower() else "electronic"
            raise Stop(reason) from None
        if (
            not math.isfinite(energy)
            or abs(energy) >= 1e8
            or gradient.shape != x.shape
            or not np.isfinite(gradient).all()
            or np.max(np.abs(gradient)) >= 1e8
            or charges.shape != (len(numbers),)
            or not np.isfinite(charges).all()
            or abs(math.fsum(charges) - job["charge"]) > 1e-5
            or occupations.shape != (job["spatial_orbitals"],)
            or not np.isfinite(occupations).all()
            or np.any((occupations < -1e-8) | (occupations > 2 + 1e-8))
            or abs(math.fsum(occupations) - job["valence_electrons"]) > 1e-5
        ):
            raise Stop("electronic")
        return (
            energy,
            gradient,
            {"atomic_charges_e": charges.tolist(), "orbital_occupations_e": occupations.tolist()},
        )

    return evaluate


if __name__ == "__main__":
    dlls = Path(sys.prefix) / "Library" / "bin"
    try:
        with os.add_dll_directory(dlls) if os.name == "nt" and dlls.is_dir() else nullcontext():
            calculate()
    except (ImportError, OSError):
        raise SystemExit("TBLITE_INSTALLATION_ERROR") from None
    except (ValueError, KeyError, TypeError, RuntimeError, ArithmeticError):
        raise SystemExit("TBLITE_CALCULATION_ERROR") from None
