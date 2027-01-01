"""Equal-weight molecular NEB in Å and eV, used for both execution and replay.

Each neighbouring displacement is fitted in the current image's frame. Endpoints
are never propagated. No third-party optimizer or path engine is used here.
"""

import numpy as np

if __package__:
    from . import _path_budget as budget
    from . import _path_checks as _checks
    from ._g09_alignment import _fit
else:
    # The isolated interpreter never adds the task directory to sys.path.
    from importlib.util import module_from_spec, spec_from_file_location
    from pathlib import Path

    def _load(name):
        spec = spec_from_file_location(name, Path(__file__).with_name(name + ".py"))
        module = module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    budget = _load("_path_budget")
    _fit = _load("_g09_alignment")._fit
    _checks = _load("_path_checks")

BOHR = 0.529177210544
EV_PER_EH = 27.211386245981
K = 0.28
ENDPOINT = 0.002
ORDINARY = 0.06
CLIMB = 0.002
MAX_STEP = 0.048
STEPS = budget.STEPS
DT, DT_MAX = 0.035, 0.12
MIN_SPACING = 1e-5


class Stop(RuntimeError):
    """Only fixed reason codes cross the worker boundary."""


def config(images, count):
    return {
        "method": "GFN2-xTB",
        "engine": "tblite 0.8.0",
        "images": images,
        "atoms_count": count,
        "spring_ev_angstrom2": K,
        "endpoint_ev_angstrom": ENDPOINT,
        "neb_ev_angstrom": ORDINARY,
        "ci_ev_angstrom": CLIMB,
        "max_step_angstrom": MAX_STEP,
        "max_steps": STEPS,
        "max_evaluations": budget.evaluations(images),
        "timeout_s": budget.TIMEOUT,
        "threads": 1,
        "optimizer": "FIRE",
        "dt_initial": DT,
        "dt_max": DT_MAX,
        "min_spacing_angstrom": MIN_SPACING,
        "tangent": "improved",
        "fixed_endpoints": True,
        "ev_per_eh": EV_PER_EH,
        "bohr_angstrom": BOHR,
        "electronic_temperature_k": 300,
        "charge": 0,
        "multiplicity": 1,
        "medium": "gas",
        "accuracy": 0.0001,
        "max_iter": 250,
    }


def maximum(v):
    return float(np.linalg.norm(v, axis=-1).max())


def internal(x, v):
    """Remove centroid velocity and infinitesimal rotation in the same metric."""
    r = x - x.mean(axis=0)
    y = v - v.mean(axis=0)
    inertia = np.sum(r * r) * np.eye(3) - r.T @ r
    if np.linalg.eigvalsh(inertia)[0] < 1e-10:
        raise Stop("degenerate")
    omega = np.linalg.solve(inertia, np.cross(r, y).sum(axis=0))
    return y - np.cross(omega, r)


def tangent(back, ahead, energies):
    """Both differences point towards B. Weight extrema towards the higher neighbour."""
    left, here, right = energies
    if left < here < right:
        t = ahead
    elif left > here > right:
        t = back
    elif right == left:
        t = back + ahead
    else:
        lo, hi = sorted((abs(right - here), abs(here - left)))
        f, b = (hi, lo) if right > left else (lo, hi)
        t = (f * ahead + b * back) / hi
    length = np.linalg.norm(t)
    if length < MIN_SPACING or not np.isfinite(length):
        raise Stop("degenerate")
    return t / length


def project(force, unit, imbalance, climbing):
    parallel = np.sum(force * unit)
    # A climbing image reverses its true tangential component; no spring.
    return force + (-2 * parallel if climbing else K * imbalance - parallel) * unit


def forces(x, energy, true, climb=None):
    band, tangents = [], []
    for i in range(1, len(x) - 1):
        here = x[i]
        back = here - _fit(here, x[i - 1])[0]
        ahead = _fit(here, x[i + 1])[0] - here
        minus, plus = np.linalg.norm(back), np.linalg.norm(ahead)
        if min(minus, plus) < MIN_SPACING:
            raise Stop("degenerate")
        unit = tangent(back, ahead, energy[i - 1 : i + 2])
        band.append(project(internal(here, true[i]), unit, plus - minus, i == climb))
        tangents.append(unit)
    return np.array(band), np.array(tangents)


class Fire:
    """Unit fictitious masses. A single global power and displacement cap for the band."""

    def __init__(self):
        self.velocity = None
        self.dt, self.mix, self.good = DT, 0.1, 0

    def move(self, x, force):
        v = self.velocity
        if v is None:
            v = np.zeros_like(force)
        elif np.sum(v * force) > 0:
            v = (1 - self.mix) * v + self.mix * np.linalg.norm(v) / np.linalg.norm(force) * force
            self.good += 1
            if self.good > 5:
                self.dt = min(self.dt * 1.1, DT_MAX)
                self.mix *= 0.99
        else:
            v.fill(0)
            self.dt *= 0.5
            self.good, self.mix = 0, 0.1
        if self.dt < 1e-9:
            raise Stop("stalled")
        v += self.dt * force
        v *= min(1.0, MAX_STEP / max(self.dt * maximum(v), 1e-30))
        new = x.copy()
        for k, old in enumerate(x[1:-1]):
            v[k] = internal(old, v[k])
            v[k] *= min(1.0, MAX_STEP / max(self.dt * maximum(v[k]), 1e-30))
            new[k + 1] = old + self.dt * v[k]
        self.velocity = v
        return new


class Band:
    """Consume endpoints once, then one complete set of interior evaluations per step."""

    def __init__(self, job):
        self.x = np.array(job["path_angstrom"], dtype=float)
        self.e = np.zeros(len(self.x))
        self.g = np.zeros_like(self.x)
        self.neighbors = {n: set(group) for n, group in enumerate(job["neighbors"], 1)}
        self.hands = _checks._handedness(self.x[0], self.neighbors)
        self.pairs = job["pairs"]
        self.clearance = _checks.PairClearance(self.pairs) if len(self.x[0]) > 12 else None
        self.fire = Fire()
        self.step, self.evaluations = 0, 0
        self.climb, self.switch_at, self.reason = None, None, None
        self.ordinary_max = None
        self.guard()

    def guard(self):
        if not np.isfinite(self.x).all():
            raise Stop("geometry")
        clear = self.clearance is not None and self.clearance.clear(self.x)
        prev = None
        for i, p in enumerate(self.x):
            if np.linalg.svd(p - p.mean(axis=0), compute_uv=False)[1] < 1e-6:
                raise Stop("degenerate")
            risks = (
                _checks.orientation_risks(p, self.hands, self.neighbors)
                if clear
                else _checks._check(
                    p, prev, self.pairs, i / (len(self.x) - 1), self.hands, self.neighbors
                )[2]
            )
            if risks:
                raise Stop("geometry")
            prev = p

    @property
    def true(self):
        return -self.g * (EV_PER_EH / BOHR)

    def point(self, i, energy, gradient):
        self.e[i], self.g[i] = energy, gradient
        self.evaluations += 1
        if i in (0, len(self.x) - 1) and maximum(self.true[i]) >= ENDPOINT:
            raise Stop("endpoint_a" if i == 0 else "endpoint_b")

    def resolve(self):
        highest = int(np.argmax(self.e[1:-1])) + 1
        if self.switch_at is None:
            self.band, self.units = forces(self.x, self.e, self.true)
            self.ordinary_max = maximum(self.band)
            if self.ordinary_max < ORDINARY:
                self.switch_at = self.step
        if self.switch_at is not None:
            if self.climb != highest:
                self.fire = Fire()
                self.climb = highest
            self.band, self.units = forces(self.x, self.e, self.true, self.climb)
        residual = maximum(self.band)
        if self.climb is not None and residual < CLIMB and maximum(self.true[self.climb]) < CLIMB:
            self.reason = "converged"
        elif self.step == STEPS:
            self.reason = "step_limit"
        return {
            "step": self.step,
            "evaluations": self.evaluations,
            "phase": "ci" if self.climb else "neb",
            "max_force_ev_angstrom": residual,
            "peak_index": highest + 1,
            "climb_index": self.climb + 1 if self.climb else None,
        }

    def advance(self):
        self.x = self.fire.move(self.x, self.band)
        self.step += 1
        self.guard()
