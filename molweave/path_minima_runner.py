"""Rebuild two independent frequency stencils at the last accepted descent positions."""

import math
import time
from hashlib import sha256

import numpy as np

from . import path_curvature_runner as curvature
from . import path_geometry as geometry
from .assistant._protocol import decode
from .compute import _curvature, _freq_worker, _harmonic, _minimum_modes, _opt_worker, _path_budget
from .path_neb_runner import Failed, encode_job

INVALID = "末态原件、位移序号、梯度或计算环境与这次两侧松弛不一致。"
CENTER = "末态复算能量、梯度或残余力不符合已收敛的最后接受步，不能采用本次频率。"
LABELS = ("负侧", "正侧")
LIMITS = [
    "仅核对气相 GFN2-xTB 同一模型的局部曲率。300 K 用于电子占据，未加入零点能、热修正或溶剂。",
    "负侧与正侧指峰顶振型两种位移方向。负波数表示虚频。末态振型号向可以整体翻转。",
    "近简并或可能换序的组只比较排序波数和质量加权子空间，不指定单个振型对应。阈值是保守的数值筛查规则。",
    "正曲率只支持该松弛落点接近局部极小值，不证明全局稳定性或与 A、B 的连接。未做 IRC，不能推断自由能、活化能、速率或机理。",
]


def _config(result, n, orbitals):
    c = result["config"]
    cfg = {
        key: c[key]
        for key in (
            "method",
            "engine",
            "medium",
            "charge",
            "multiplicity",
            "threads",
            "atoms_count",
            "images",
            "peak_index",
            "accuracy",
            "electronic_temperature_k",
            "bohr_angstrom",
            "eh_kj_mol",
            "neb_input_sha256",
            "neb_log_sha256",
            "curvature_input_sha256",
            "curvature_log_sha256",
            "probe_input_sha256",
            "probe_log_sha256",
            "center_energy_tolerance_eh",
            "center_gradient_tolerance_eh_bohr",
            "max_force_eh_bohr",
        )
    }
    count = 12 * n + 1
    sides = result["sides"]
    cfg.update(
        descent_input_sha256=[s["input_sha256"] for s in sides],
        descent_log_sha256=[s["log_sha256"] for s in sides],
        last_steps=[s["steps"] for s in sides],
        assignment=result["assignment"],
        steps_angstrom=list(_freq_worker.STEPS),
        max_evaluations_per_side=count,
        max_evaluations=count * 2,
        timeout_s=2 * _path_budget.PEAK_TIMEOUT,
        max_log_bytes_per_side=_path_budget.peak_bytes(n, orbitals, count),
        soft_cm1=_minimum_modes.SOFT,
        min_overlap=_minimum_modes.OVERLAP,
        min_separation_cm1=_minimum_modes.SEPARATION,
        absolute_tolerance_cm1=_minimum_modes.ABSOLUTE,
        relative_tolerance=_minimum_modes.RELATIVE,
    )
    return cfg


def build(parent, result, logs):
    """Only after full descent replay. Read each original, unrounded gradient from its log."""
    n = len(parent["numbers"])
    orbitals = _path_budget.orbitals(parent["numbers"])
    cfg = _config(result, n, orbitals)
    if not (
        cfg["atoms_count"] == n
        and parent["spatial_orbitals"] == orbitals
        and _path_budget.allowed(n, orbitals, cfg["images"])
        and cfg["max_force_eh_bohr"] == _opt_worker.TIGHT_OPTIONS["max_force_eh_bohr"]
        and cfg["center_energy_tolerance_eh"] == _curvature.CENTER_ENERGY
        and cfg["center_gradient_tolerance_eh_bohr"] == _curvature.CENTER_GRADIENT
        and cfg["neb_input_sha256"] == sha256(encode_job(parent)).hexdigest()
        and cfg["assignment"] in ("AB", "BA", None)
        and result["matched"] is (cfg["assignment"] is not None)
    ):
        raise ValueError(INVALID)
    jobs = []
    for i, (label, side, log) in enumerate(zip(LABELS, result["sides"], logs, strict=True)):
        if side["converged"] is not True or side["stop_reason"] != "converged":
            raise ValueError(f"{label}松弛未收敛，请先检查两侧落点。原报告仍可单独下载。")
        last = side["trajectory"][-1]
        xyz = geometry._points(last["atoms"]).tolist()
        if sha256(log).hexdigest() != side["log_sha256"]:
            raise ValueError(INVALID)
        row = decode(log.rstrip(b"\r\n").rsplit(b"\n", 2)[-2].decode())
        g = row["gradient_eh_bohr"]
        if not (
            side["sign"] == (-1, 1)[i]
            and row["event"] == "step"
            and row["step"] == last["step"] == side["steps"]
            and row["evaluations"] == last["evaluation"] == side["evaluations"]
            and row["energy_eh"] == last["energy_eh"]
            and row["positions_angstrom"] == xyz
            and [a["element"] for a in last["atoms"]] == parent["elements"]
            and last["max_force_eh_bohr"] == max(math.hypot(*v) for v in g) <= cfg["max_force_eh_bohr"]
        ):
            raise ValueError(INVALID)
        masses = [_harmonic.MASS[x] for x in parent["elements"]]
        job = {k: v for k, v in parent.items() if k not in ("config", "path_angstrom")}
        job.update(
            task="minimum-frequencies",
            config=cfg,
            sign=side["sign"],
            accepted_step=side["steps"],
            positions_angstrom=xyz,
            source_energy_eh=last["energy_eh"],
            source_gradient_eh_bohr=g,
            masses_amu=masses,
            steps_angstrom=list(_freq_worker.STEPS),
            dipole_source=_freq_worker.DIPOLE_SOURCE,
            force_threshold_eh_bohr=cfg["max_force_eh_bohr"],
            max_evaluations=cfg["max_evaluations_per_side"],
            timeout_s=_path_budget.PEAK_TIMEOUT,
        )
        try:
            _harmonic.space(xyz, masses)
            curvature._guard(job, _freq_worker.stencil(n), "末态")
        except ValueError as exc:
            raise ValueError(label + " · " + str(exc)) from None
        jobs.append(job)
    return cfg, jobs


def _side(job, log, versions, reference):
    cfg = job["config"]
    if not isinstance(log, bytes) or len(log) > cfg["max_log_bytes_per_side"]:
        raise Failed(INVALID)
    if b'"reason":"center_mismatch"' in log:
        raise Failed(CENTER)
    energies, gradients = curvature._read(job, log, versions, False, INVALID)
    residual = max(math.hypot(*v) for v in gradients[0])
    diff = float(np.max(abs(np.asarray(gradients[0]) - job["source_gradient_eh_bohr"])))
    if (
        abs(energies[0] - job["source_energy_eh"]) > cfg["center_energy_tolerance_eh"]
        or diff > cfg["center_gradient_tolerance_eh_bohr"]
        or residual > cfg["max_force_eh_bohr"]
    ):
        raise Failed(CENTER)
    diagnosis, proof = _minimum_modes.analyze(job, gradients)
    side = dict(
        sign=job["sign"],
        step=job["accepted_step"],
        reference=reference,
        atoms=geometry._atoms(job["elements"], job["positions_angstrom"]),
        energy_eh=energies[0],
        source_energy_eh=job["source_energy_eh"],
        max_force_eh_bohr=residual,
        gradient_difference_eh_bohr=diff,
        input_sha256=sha256(encode_job(job)).hexdigest(),
        log_sha256=sha256(log).hexdigest(),
        evaluations=len(energies),
        **diagnosis,
    )
    return side, proof


def _checked_side(plan, versions, log, i):
    cfg, jobs = plan
    assignment = cfg["assignment"]
    try:
        return _side(jobs[i], log, versions, assignment[i] if assignment else None)
    except (Failed, _harmonic.InvalidHessian) as exc:
        raise Failed(f"{LABELS[i]} · {exc}") from None
    except (ValueError, ArithmeticError, TypeError, KeyError, IndexError, np.linalg.LinAlgError):
        raise Failed(f"{LABELS[i]} · {INVALID}") from None


def replay(plan, versions, logs):
    if len(logs) != 2 or len(plan[1]) != 2:
        raise Failed(INVALID)
    sides, proofs = zip(
        *(_checked_side(plan, versions, log, i) for i, log in enumerate(logs)), strict=True
    )
    return _result(plan, versions, list(sides)), list(proofs)


def _result(plan, versions, sides):
    cfg, jobs = plan
    assignment = cfg["assignment"]
    both = all(s["status"] == "positive" for s in sides)
    if both:
        verdict = "两侧均通过正曲率筛查，支持两个松弛落点各自接近局部极小值。"
    else:
        verdict = "两侧未全部通过正曲率筛查。请分侧核对虚频、软模或数值差异。"
    if not assignment:
        verdict += " 落点与 A、B 仍无唯一对应。"
    return {
        "config": cfg,
        "versions": versions,
        "assignment": assignment,
        "matched": assignment is not None,
        "evaluations": sum(s["evaluations"] for s in sides),
        "masses_amu": jobs[0]["masses_amu"],
        "both_positive": both,
        "verdict": verdict,
        "limits": LIMITS,
        "sides": sides,
    }


def run(plan, versions, exe, progress, cancelled):
    cfg, jobs = plan
    deadline = time.monotonic() + cfg["timeout_s"]
    logs, sides = [], []

    def check():
        if cancelled() or time.monotonic() >= deadline:
            raise Failed("已取消、原路径失效或运行超时，两侧末态结果均未采纳。")

    for i, job in enumerate(jobs):
        check()

        def update(event, index=i):
            n = event["evaluations"]
            progress(
                {
                    "phase": ("negative", "positive")[index],
                    "evaluations": index * cfg["max_evaluations_per_side"] + n,
                    "side_evaluations": n,
                }
            )

        update({"evaluations": 0})
        try:
            log = curvature.evaluate(
                job,
                False,
                exe,
                min(deadline, time.monotonic() + job["timeout_s"]),
                cancelled,
                update,
                INVALID,
            )
        except Failed as exc:
            raise Failed(f"{LABELS[i]} · {exc}") from None
        check()
        logs.append(log)
        # Stop at an unverifiable first record. Soft or negative modes are
        # valid observations and never suppress the second calculation.
        update({"evaluations": job["max_evaluations"]})
        if i == 1:
            progress({"phase": "audit", "evaluations": cfg["max_evaluations"], "side_evaluations": 0})
        side, _ = _checked_side(plan, versions, log, i)
        sides.append(side)
    check()
    return _result(plan, versions, sides), tuple(logs)
