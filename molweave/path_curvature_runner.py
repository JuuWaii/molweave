"""Recheck a CI-NEB maximum and authorize only the fixed stencil and its two probes."""

import re
import time
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

from . import path_geometry as geometry
from .compute import _curvature as peak
from .compute import _freq_worker as worker
from .compute import _frequencies as freq
from .compute import _harmonic, _path_budget, _process
from .compute._common import EH_KJ, MAX_LOG
from .compute._path_checks import PairClearance, _check, _handedness, orientation_risks
from .path_neb_runner import Failed, encode_job

INVALID = "峰顶、两组梯度或位移证据与本次路径不符，无法采纳。请返回能量路径重新核对。"
LIMITS = [
    "这是给定离散能量路径最高内点的局部曲率初筛。力小不证明端点为极小值。",
    "振型相位可整体反转。两侧是小位移单点，没有做 IRC 或松弛，不能证明连接到原端点。",
    "气相 GFN2-xTB，300 K 只用于电子占据。不含零点能、热修正或溶剂。不能确认过渡态、唯一机理、自由能或速率。",
]


def _guard(job, displacements, location="峰顶"):
    center = np.array(job["positions_angstrom"])
    neighbors = {i: set(g) for i, g in enumerate(job["neighbors"], 1)}
    before = _handedness(center, neighbors)
    config = job["config"]
    t = (config["peak_index"] - 1) / (config["images"] - 1)
    clearance = PairClearance(job["pairs"]) if len(center) > 12 else None
    for index, offset in displacements:
        x = freq._positions(job, index, offset)
        if worker.geometry_ok(x):
            trial = np.asarray(x)
            if clearance is not None and clearance.clear(np.stack((center, trial))):
                risks = orientation_risks(trial, before, neighbors)
            else:
                risks = _check(trial, center, job["pairs"], t, before, neighbors)[2]
            if not risks:
                continue
        raise ValueError(f"{location}附近位移出现过近接触、取向或键长风险，请核实几何与路径。")


def build(parent, neb):
    top = peak.select(neb)
    numbers = parent["numbers"]
    if not (
        neb["input_sha256"] == sha256(encode_job(parent)).hexdigest()
        and neb["config"] == parent["config"]
        and _path_budget.allowed(len(numbers), _path_budget.orbitals(numbers), neb["config"]["images"])
        and parent["spatial_orbitals"] == _path_budget.orbitals(numbers)
        and len(numbers) == neb["config"]["atoms_count"] == len(top["atoms"])
    ):
        raise ValueError(INVALID)
    masses = [_harmonic.MASS[e] for e in parent["elements"]]
    positions = geometry._points(top["atoms"]).tolist()
    _, info = _harmonic.space(positions, masses)
    if info["linear"]:
        raise ValueError("线性峰顶无法稳定核对本次路径的转动方向。")
    job = {k: v for k, v in parent.items() if k != "path_angstrom"}
    job.update(
        task="frequencies",
        config=peak.config(neb),
        positions_angstrom=positions,
        tangent=top["tangent"],
        masses_amu=masses,
        steps_angstrom=list(worker.STEPS),
        dipole_source=worker.DIPOLE_SOURCE,
        force_threshold_eh_bohr=worker.FORCE_LIMIT,
        max_evaluations=12 * len(masses) + 1,
        timeout_s=_path_budget.PEAK_TIMEOUT,
    )
    _guard(job, worker.stencil(len(masses)))
    return job


def _read(job, log, versions, sides, invalid=INVALID):
    """Use the original frequency verifier, including point digests and electronic data."""
    raw = {"input_sha256": sha256(encode_job(job)).hexdigest()}
    energies = []
    try:
        if not (
            0
            < len(log)
            <= min(
                MAX_LOG,
                _path_budget.peak_bytes(
                    len(job["numbers"]), job["spatial_orbitals"], job["max_evaluations"]
                ),
            )
            and log.endswith(b"\n")
            and log.count(b"\n") <= job["max_evaluations"] * 2 + 2
        ):
            raise Failed(invalid)
        reason, grads, _ = freq._read(job, raw, log, sides=sides, energies=energies)
        if reason != "completed":
            raise Failed(freq.REASONS[reason])
        if raw["versions"] != versions:
            raise Failed("本次解释器、数值库或 tblite 版本与能量路径不一致，请重新运行路径。")
    except (
        StopIteration,
        KeyError,
        IndexError,
        TypeError,
        ValueError,
        ArithmeticError,
        RecursionError,
    ):
        raise Failed(invalid) from None
    return energies, grads


def _analyze(job, neb, log):
    energies, gradients = _read(job, log, neb["versions"], False)
    top = peak.select(neb)
    peak.center_check(top, energies[0], gradients[0])
    analysis, evidence = peak.analyze(job, gradients)
    probe = None
    if analysis["mode_index"] is not None:
        probe = dict(
            job,
            task="peak-probes",
            max_evaluations=2,
            direction=analysis["modes"][0]["vector"],
            stencil_sha256=sha256(log).hexdigest(),
        )
        _guard(probe, worker.probes())
    return analysis, evidence, probe, energies[0], gradients[0]


def _sides(probe, log, versions, center):
    energies, gradients = _read(probe, log, versions, True)
    sides = []
    for (index, h), e, g in zip(worker.probes(), energies, gradients, strict=True):
        sign = -1 if h < 0 else 1
        x = freq._positions(probe, index, h)
        slope = float(sign * np.vdot(g, probe["direction"]) / worker.BOHR)
        sides.append(
            {
                "sign": sign,
                "atoms": geometry._atoms(probe["elements"], x),
                "energy_eh": e,
                "delta_kj_mol": (e - center) * EH_KJ,
                "gradient_eh_bohr": g,
                "true_max_ev_angstrom": peak.max_force(g),
                "outward_slope_eh_angstrom": slope,
            }
        )
    return sides


def _finish(job, neb, logs, analysis, evidence, probe, energy, gradient):
    if len(logs) != (2 if probe else 1):
        raise Failed(INVALID)
    sides = _sides(probe, logs[1], neb["versions"], energy) if probe else []
    top = peak.select(neb)
    verdict = peak.judge(analysis, energy, sides)
    result = dict(
        config=job["config"],
        versions=neb["versions"],
        masses_amu=job["masses_amu"],
        input_sha256=sha256(encode_job(job)).hexdigest(),
        log_sha256=sha256(logs[0]).hexdigest(),
        probe_input_sha256=sha256(encode_job(probe)).hexdigest() if probe else None,
        probe_log_sha256=sha256(logs[1]).hexdigest() if probe else None,
        evaluations=job["max_evaluations"] + len(sides),
        energy_eh=energy,
        gradient_eh_bohr=gradient,
        true_max_ev_angstrom=peak.max_force(gradient),
        atoms=top["atoms"],
        dihedral_deg=top["dihedral_deg"],
        neb_energy_eh=top["energy_eh"],
        neb_true_max_ev_angstrom=top["true_max_ev_angstrom"],
        neb_band_max_ev_angstrom=neb["max_force_ev_angstrom"],
        sides=sides,
        limits=LIMITS,
        **{**analysis, **verdict},
    )
    return result, evidence, probe


def replay(job, neb, logs):
    try:
        return _finish(job, neb, logs, *_analyze(job, neb, logs[0]))
    except (ValueError, IndexError, ArithmeticError, np.linalg.LinAlgError) as exc:
        raise Failed(INVALID) from exc


def evaluate(request, sides, exe, deadline, cancelled, observed, invalid=INVALID):
    """Capture exactly one isolated stencil or probe job. Progress is advisory."""
    engine = "xtb-peak" if sides else "xtb-frequencies"
    with TemporaryDirectory(prefix="mw-peak-") as folder:
        root = Path(folder)
        payload = encode_job(request)
        (root / "job.json").write_bytes(payload)
        stream = root / "stdout.txt"

        def observe():
            if cancelled():
                return True
            if not sides and stream.is_file() and not stream.is_symlink():
                with stream.open("rb") as f:
                    f.seek(max(0, stream.stat().st_size - 32768))
                    tail = f.read(32768)
                # Hints only. No progress message forms part of the accepted calculation.
                matches = re.findall(rb'\{"event":"gradient","evaluation":([0-9]{1,3}),', tail)
                if matches and 1 <= (n := int(matches[-1])) <= request["max_evaluations"]:
                    phase = "fine" if n <= 6 * len(request["numbers"]) + 1 else "coarse"
                    observed({"phase": phase, "evaluations": n})
            return False

        log, diag, failure = _process.execute(engine, exe, root, deadline, cancelled=observe)
        if failure:
            raise Failed(failure)
        if diag or _process._capture(root / "job.json", len(payload)) != payload:
            raise Failed(invalid)
    return log


def run(job, neb, exe, progress, cancelled):
    deadline = time.monotonic() + job["timeout_s"]

    def check():
        if cancelled() or time.monotonic() >= deadline:
            raise Failed("已取消、原路径失效或运行超时，未采纳本次结果。")

    def capture(request, sides):
        check()
        log = evaluate(request, sides, exe, deadline, cancelled, progress)
        check()
        return log

    logs = [capture(job, False)]
    try:
        analysis = _analyze(job, neb, logs[0])
        probe = analysis[2]
        n = job["max_evaluations"]
        if probe:
            progress({"phase": "sides", "evaluations": n})
            logs.append(capture(probe, True))
            n += 2
        progress({"phase": "audit", "evaluations": n})
        result, _, _ = _finish(job, neb, logs, *analysis)
        check()
        return result, tuple(logs)
    except _harmonic.InvalidHessian as exc:
        raise Failed(str(exc)) from None
    except ValueError as exc:
        # Only domain errors from the geometry and stationarity checks reach this point.
        raise Failed(str(exc)) from None
