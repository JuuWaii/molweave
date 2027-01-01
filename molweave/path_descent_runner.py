"""Release two live saddle probes independently. Reconstruct every trial on read."""

import math
import time
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

from . import path_geometry as geom
from .assistant._protocol import decode
from .compute import _curvature, _neb, _opt_worker, _optimize, _path_budget, _process, _xtb
from .compute._common import EH_KJ, MAX_LOG
from .compute._g09_alignment import _fit
from .compute._path_checks import DescentGuard
from .ensemble._measurements import _series
from .path_neb_runner import Failed, encode_job

INVALID = "两侧松弛输入、梯度或回溯记录不完整或不符，请重新核对峰顶和本机环境。"
LIMITS = [
    "负向、正向取决于振型符号。两次独立的无约束局部松弛没有跟踪内禀反应坐标（IRC）。",
    "按原编号等权叠合，只作平移与正旋转。阈值用于筛查相似性，不交换等价原子，不证明化学连接。",
    "能量为气相 GFN2-xTB 模型输出，300 K 只用于电子占据。未复核末态频率，不能确认极小值、过渡态、自由能、实验结果或唯一机理。",
]
STEPS = 240
EVALUATIONS = 2 * STEPS + 1
TIMEOUT = 600
RMSD, ANGLE, ENERGY = 0.10, 15.0, 1.0


def build(parent, neb, peak, seed):
    """Only the two original signed probes may supply starting positions."""
    top = _curvature.select(neb)
    sides = peak["sides"]
    if (
        peak["candidate"] is not True
        or peak["reasons"]
        or peak["mode_index"] != 1
        or peak["significant_counts"] != [1, 1]
        or peak["negative_counts"] != [1, 1]
        or [s["sign"] for s in sides] != [-1, 1]
        or not _curvature.judge(peak, peak["energy_eh"], sides)["candidate"]
    ):
        raise ValueError(
            "需要通过严格曲率判据的一阶鞍点候选，且两侧探针能量均降低、向外斜率均为负。请查看峰顶报告。"
        )
    c = peak["config"]
    n, orbitals = len(parent["numbers"]), _path_budget.orbitals(parent["numbers"])
    # An accepted step can also include a 3N L-BFGS displacement vector.
    log_limit = 2048 + EVALUATIONS * (_path_budget.point_bytes(n, orbitals) + 84 * n + 512)
    if not (
        c == _curvature.config(neb)
        and peak["atoms"] == top["atoms"]
        and neb["config"] == parent["config"] == _neb.config(seed["images"], n)
        and c["neb_input_sha256"] == sha256(encode_job(parent)).hexdigest()
        and peak["versions"] == neb["versions"]
        and peak["probe_log_sha256"]
        and peak["probe_input_sha256"]
        and orbitals == parent["spatial_orbitals"]
        and _path_budget.allowed(n, orbitals, seed["images"])
        and log_limit <= MAX_LOG
    ):
        raise ValueError(INVALID)
    cfg = {
        k: c[k]
        for k in (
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
            "max_iter",
            "bohr_angstrom",
            "eh_kj_mol",
            "neb_input_sha256",
            "neb_log_sha256",
            "displacement_angstrom",
            "center_energy_tolerance_eh",
            "center_gradient_tolerance_eh_bohr",
        )
    }
    cfg.update(
        _opt_worker.TIGHT_OPTIONS,
        max_steps_per_side=STEPS,
        max_evaluations_per_side=EVALUATIONS,
        max_evaluations=2 * EVALUATIONS,
        timeout_s=TIMEOUT,
        max_log_bytes_per_side=log_limit,
        rmsd_limit_angstrom=RMSD,
        angle_limit_deg=ANGLE,
        energy_limit_kj_mol=ENERGY,
        curvature_input_sha256=peak["input_sha256"],
        curvature_log_sha256=peak["log_sha256"],
        probe_input_sha256=peak["probe_input_sha256"],
        probe_log_sha256=peak["probe_log_sha256"],
        dihedral_atoms=seed["atoms"],
    )
    common = {k: v for k, v in parent.items() if k not in ("config", "path_angstrom")}
    common.update(
        task="path-descent",
        source_neb_config=parent["config"],
        peak_index=c["peak_index"],
        precision="tight",
        optimizer=_opt_worker.TIGHT_OPTIONS.copy(),
        max_steps=STEPS,
        max_evaluations=EVALUATIONS,
        timeout_s=TIMEOUT,
        probe_log_sha256=peak["probe_log_sha256"],
    )
    jobs = []
    direction = np.asarray(peak["modes"][0]["vector"])
    center = geom._points(top["atoms"])
    for s in sides:
        x = geom._points(s["atoms"])
        offset = s["sign"] * c["displacement_angstrom"]
        slope = float(s["sign"] * np.vdot(s["gradient_eh_bohr"], direction) / c["bohr_angstrom"])
        if (
            not np.array_equal(x, center + offset * direction)
            or slope >= 0
            or slope != s["outward_slope_eh_angstrom"]
        ):
            raise ValueError(INVALID)
        job = dict(
            common,
            sign=s["sign"],
            positions_angstrom=x.tolist(),
            probe_energy_eh=s["energy_eh"],
            probe_gradient_eh_bohr=s["gradient_eh_bohr"],
            start_sha256=sha256(geom.coordinates(s["atoms"]).encode()).hexdigest(),
        )
        if geom._atoms(job["elements"], x) != s["atoms"] or not DescentGuard(job)(x, x):
            raise ValueError(INVALID)
        jobs.append(job)
    return cfg, jobs


def _require(ok):
    if not ok:
        raise Failed(INVALID)


def _electronic(job, row):
    n = len(job["numbers"])
    charges, occ = row["atomic_charges_e"], row["orbital_occupations_e"]
    g = row["gradient_eh_bohr"]
    _require(
        _xtb._vector(charges, n)
        and abs(math.fsum(charges)) <= 1e-5
        and _xtb._vector(occ, job["spatial_orbitals"])
        and all(-1e-8 <= v <= 2 + 1e-8 for v in occ)
        and abs(math.fsum(occ) - job["valence_electrons"]) <= 1e-5
        and isinstance(g, list)
        and len(g) == n
        and all(_xtb._vector(v, 3) for v in g)
    )


def _evidence(job, cfg, log):
    """Require a complete sealed stream and guard all segments, including rejected trials."""
    _require(
        0 < len(log) <= cfg["max_log_bytes_per_side"]
        and log.endswith(b"\n")
        and log.count(b"\n") <= 2 * EVALUATIONS + 2
    )
    digest = sha256(encode_job(job))
    guard = DescentGuard(job)
    prev = guard.initial
    steps = []
    rejected = 0
    for line in log.splitlines():
        _require(len(line) < 32768)
        row = decode(line.decode())
        event = row["event"]
        if event == "end":
            checksum = row.pop("evidence_sha256")
            _require(set(row) == {"event", "reason", "steps", "evaluations"})
        elif event == "evaluate":
            _require(set(row) == {"event", "evaluation"})
        elif event in ("step", "reject"):
            keys = {
                "event",
                "evaluations",
                "positions_angstrom",
                "energy_eh",
                "gradient_eh_bohr",
                "atomic_charges_e",
                "orbital_occupations_e",
            }
            if event == "step":
                keys.update(("step", "max_force_eh_bohr", "rms_gradient_eh_bohr"))
                if steps:
                    keys.add("move_bohr")
            else:
                _electronic(job, row)
            _require(set(row) == keys)
            x = np.asarray(row["positions_angstrom"], dtype=float)
            _require(x.shape == prev.shape and np.isfinite(x).all() and guard(prev, x))
            if event == "step":
                prev = x
                steps.append(row)
                rejected = 0
            else:
                rejected += 1
        else:
            _require(event == "start")
        digest.update(encode_job(row))
    _require(event == "end" and checksum == digest.hexdigest())
    if row["reason"] == "no_descent":
        _require(rejected == job["optimizer"]["max_backtracks"] + 1)
    if row["reason"] == "probe_mismatch":
        raise Failed("首点能量或力与原探针不符，已停止。")
    return steps


def _side(job, cfg, log, probe, peak):
    try:
        rows = _evidence(job, cfg, log)
        raw = {"trajectory": [], "evaluations": 0, "input_sha256": sha256(encode_job(job)).hexdigest()}
        # The original tight auditor regenerates the L-BFGS history, Armijo
        # decisions and every trial halving from the previous accepted point.
        reason = _optimize._read(job, raw, log)
        _require(raw["versions"] == peak["versions"] and job["sign"] == probe["sign"])
        if reason in ("scc", "electronic", "geometry"):
            raise Failed(_optimize.REASONS[reason])
        start = rows[0]
        if not (
            start["positions_angstrom"] == geom._points(probe["atoms"]).tolist()
            and abs(start["energy_eh"] - probe["energy_eh"]) <= _curvature.CENTER_ENERGY
            and np.allclose(
                start["gradient_eh_bohr"],
                probe["gradient_eh_bohr"],
                rtol=0,
                atol=_curvature.CENTER_GRADIENT,
            )
        ):
            raise Failed("松弛首点的坐标、能量或梯度与原位移探针不符，请重新核对计算环境。")
        points = np.array([v["positions_angstrom"] for v in rows])
        indices = cfg["dihedral_atoms"]
        angles = _series(points, indices) if indices else [None] * len(points)
        frames = [
            {
                "step": step["step"],
                "evaluation": step["evaluations"],
                "atoms": geom._atoms(job["elements"], x),
                "energy_eh": step["energy_eh"],
                "delta_kj_mol": (step["energy_eh"] - peak["energy_eh"]) * EH_KJ,
                "max_force_eh_bohr": check["max_force_eh_bohr"],
                "dihedral_deg": angle,
            }
            for step, check, x, angle in zip(rows, raw["trajectory"], points, angles, strict=True)
        ]
        return {
            "sign": job["sign"],
            "converged": reason == "converged",
            "reason": _optimize.REASONS[reason],
            "stop_reason": reason,
            "steps": len(rows) - 1,
            "evaluations": raw["evaluations"],
            "input_sha256": raw["input_sha256"],
            "log_sha256": sha256(log).hexdigest(),
            "trajectory": frames,
        }
    except (
        TypeError,
        IndexError,
        ValueError,
        KeyError,
        ArithmeticError,
        RecursionError,
        np.linalg.LinAlgError,
    ):
        raise Failed(INVALID) from None


def _rmsd(a, b):
    ref = geom._points(a["atoms"])
    aligned = _fit(ref, geom._points(b["atoms"]))[0]
    return float(np.sqrt(np.mean(np.sum((aligned - ref) ** 2, axis=1))))


def _compare(last, ref, dihedral):
    rmsd = _rmsd(last, ref)
    x, y = last["dihedral_deg"], ref["dihedral_deg"]
    angle = None if x is None or y is None else (x - y + 180.0) % 360.0 - 180.0
    energy = (last["energy_eh"] - ref["energy_eh"]) * EH_KJ
    geometry = rmsd <= RMSD and (not dihedral or (angle is not None and abs(angle) <= ANGLE))
    return {
        "endpoint": ref["endpoint"],
        "rmsd_angstrom": rmsd,
        "energy_difference_kj_mol": energy,
        "dihedral_difference_deg": angle,
        "geometry_similar": geometry,
        "similar": geometry and abs(energy) <= ENERGY,
    }


def judge(sides, refs, indices):
    """Require a unique geometrical assignment before considering energy consistency."""
    a, b = refs
    first, last = [s["trajectory"][-1] for s in sides]
    distance = _rmsd(a, b)
    separation = _rmsd(first, last)
    problems = []
    for side, label in zip(sides, ("负向", "正向"), strict=True):
        end = side["trajectory"][-1]
        checks = [_compare(end, ref, bool(indices)) for ref in refs]
        side["comparisons"] = checks
        if not side["converged"]:
            problems.append(label + "未收敛。" + side["reason"])
        elif side["steps"] == 0:
            problems.append(label + "起点已满足力阈值，未形成独立下降步。")
        if indices and any(r["dihedral_difference_deg"] is None for r in checks):
            problems.append(label + "或参照二面角无定义，请核对四个原子是否近共线。")
        if not any(r["geometry_similar"] for r in checks):
            problems.append(label + "末帧与 A、B 的几何均未通过相似性筛查。")
        elif all(r["geometry_similar"] for r in checks):
            problems.append(label + "末帧与两端均相似，不按能量单独指派。")
        elif not any(r["similar"] for r in checks):
            problems.append(label + "与相近参照的电子能差超出核对范围。")
    if distance <= RMSD:
        problems.append("A、B 的同序叠合过近，参照可能相同，无法可靠区分。")
    if separation <= RMSD:
        problems.append("两侧落点同序叠合过近，可能回到同一构象。")
    pairings = []
    for assignment, order in (("AB", (0, 1)), ("BA", (1, 0))):
        ok = all(s["comparisons"][i]["similar"] for s, i in zip(sides, order, strict=True))
        pairings.append({"assignment": assignment, "matched": ok and not problems})
    if not problems and not any(p["matched"] for p in pairings):
        problems.append("两侧没有分别对应 A、B 的配对，可能落向同一端。")
    assignment = next((p["assignment"] for p in pairings if p["matched"]), None)
    verdict = (
        f"负向落点与 {assignment[0]} 相似，正向落点与 {assignment[1]} 相似"
        if assignment
        else "暂不能将两侧落点分别对应到 A 和 B"
    )
    return {
        "matched": bool(assignment),
        "assignment": assignment,
        "verdict": verdict,
        "reasons": problems,
        "reference_rmsd_angstrom": distance,
        "landing_rmsd_angstrom": separation,
        "pairings": pairings,
    }


def _result(cfg, neb, peak, sides):
    refs = [
        {
            "endpoint": label,
            "atoms": f["atoms"],
            "energy_eh": f["energy_eh"],
            "dihedral_deg": f["dihedral_deg"],
        }
        for label, f in zip("AB", (neb["frames"][0], neb["frames"][-1]), strict=True)
    ]
    return dict(
        config=cfg,
        versions=peak["versions"],
        peak_energy_eh=peak["energy_eh"],
        evaluations=sum(s["evaluations"] for s in sides),
        sides=sides,
        references=refs,
        limits=LIMITS,
        **judge(sides, refs, cfg["dihedral_atoms"]),
    )


def replay(plan, neb, peak, logs):
    cfg, jobs = plan
    _require(len(logs) == len(jobs) == len(peak["sides"]) == 2)
    sides = [
        _side(job, cfg, log, p, peak) for job, log, p in zip(jobs, logs, peak["sides"], strict=True)
    ]
    return _result(cfg, neb, peak, sides)


def run(plan, neb, peak, exe, progress, cancelled):
    cfg, jobs = plan
    deadline = time.monotonic() + cfg["timeout_s"]
    logs, sides = [], []

    def check():
        if cancelled() or time.monotonic() >= deadline:
            raise Failed("已取消、原路径或峰顶过期或超过时限，本次两侧结果未采纳。")

    for job, probe, phase in zip(jobs, peak["sides"], ("negative", "positive"), strict=True):
        check()
        count = sum(s["evaluations"] for s in sides)
        progress({"phase": phase, "evaluations": count, "step": 0, "max_force_eh_bohr": None})
        with TemporaryDirectory(prefix="mw-descent-") as folder:
            root = Path(folder)
            payload = encode_job(job)
            (root / "job.json").write_bytes(payload)
            stream = root / "stdout.txt"

            def observe(stream=stream, phase=phase, count=count):
                if cancelled():
                    return True
                if stream.is_file() and not stream.is_symlink():
                    with stream.open("rb") as f:
                        f.seek(max(0, stream.stat().st_size - 32768))
                        tail = f.read(32768)
                    for line in reversed(tail.splitlines()):
                        if line.startswith(b'{"event":"step",'):
                            try:
                                row = decode(line.decode())
                                i, n, force = row["step"], row["evaluations"], row["max_force_eh_bohr"]
                                if (
                                    type(i) is int
                                    and 0 <= i <= STEPS
                                    and type(n) is int
                                    and 1 <= n <= EVALUATIONS
                                    and _xtb._numeric(force)
                                    and force >= 0
                                ):
                                    progress(
                                        {
                                            "phase": phase,
                                            "step": i,
                                            "evaluations": count + n,
                                            "max_force_eh_bohr": force,
                                        }
                                    )
                            except (ValueError, TypeError, KeyError, ArithmeticError, RecursionError):
                                pass
                            break
                return False

            log, diag, failure = _process.execute("xtb-descent", exe, root, deadline, cancelled=observe)
            if failure:
                raise Failed(failure)
            if diag or _process._capture(root / "job.json", len(payload)) != payload:
                raise Failed(INVALID)
        check()
        try:
            side = _side(job, cfg, log, probe, peak)
        except Failed as exc:
            raise Failed(
                ("负向" if job["sign"] < 0 else "正向") + "松弛未通过核对。" + str(exc)
            ) from exc
        logs.append(log)
        sides.append(side)
    progress(
        {
            "phase": "audit",
            "evaluations": sum(s["evaluations"] for s in sides),
            "step": side["steps"],
            "max_force_eh_bohr": side["trajectory"][-1]["max_force_eh_bohr"],
        }
    )
    result = _result(cfg, neb, peak, sides)
    check()
    return result, tuple(logs)
