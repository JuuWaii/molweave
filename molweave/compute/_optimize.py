"""Run and independently audit the isolated experimental GFN2-xTB geometry worker."""

import json
import math
import re
import subprocess
import time
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from . import _opt_worker, _run, _xtb
from ._process import executable, execute

STEM = "s1-xtb-relax"
REASONS = {
    "converged": "最大原子力达到设定阈值。",
    "step_limit": "已达到接受步数上限，几何未收敛。",
    "evaluation_limit": "已达到电子计算次数上限，几何未收敛。",
    "scc": "电子自洽迭代未收敛，已停止几何松弛。",
    "electronic": "电子计算或电荷与占据检查失败。",
    "geometry": "试探坐标异常或原子间距过小，无法安全前进。",
    "no_descent": "回溯后仍未找到可接受的下降步。",
    "timeout": "超过本次松弛总时限，未确认收敛。",
    "invalid_output": "结果不完整或未通过一致性校验，请检查原始记录。",
    "execution": "未能完成独立计算，请检查本地 tblite 环境。",
}
LIMITS = "仅进行气相 GFN2-xTB 局部松弛，未计算振动频率。力收敛不能确认极小值，能量变化不代表自由能。"


def _job(project, plan, xyz, max_steps, max_evaluations, timeout, precision="standard"):
    from molweave import chemistry

    accuracy, step_limit, atom_limit, options = _opt_worker.settings(precision)
    if (
        type(max_steps) is not int
        or not 1 <= max_steps <= step_limit
        or type(max_evaluations) is not int
        or max_evaluations != 2 * max_steps + 1
        or type(timeout) is not int
        or not 1 <= timeout <= 600
    ):
        raise ValueError(
            f"当前松弛步数限 1–{step_limit}，电子计算次数须为步数的两倍加一，总时限为 1–600 秒。"
        )
    if (
        not isinstance(project, dict)
        or project.get("selected_plan_id") not in ("xtb-gfn2", "rdkit-conformers")
        or not isinstance(plan, dict)
        or plan.get("id") != "xtb-relax"
        or plan.get("task") != "xtb-relax"
        or plan.get("method") != _xtb.METHOD
        or plan.get("basis") != _xtb.BASIS
        or plan.get("solvent_model") != ""
        or plan.get("engines") != ["xtb"]
        or plan.get("system_ids") != ["s1"]
        or plan.get("ready") is not True
        or plan.get("precision", "standard") != precision
        or plan.get("accuracy", 0.1) != accuracy
        or chemistry.relax_xtb_plan(project, precision=precision) != plan
    ):
        raise ValueError("当前项目不匹配已预览的 GFN2-xTB 松弛子方案。")
    view = dict(project, selected_plan_id=plan["id"])
    structures = _run._structures(view, plan, "xtb")
    base = _xtb.settings(project, structures)
    if not 2 <= len(base["numbers"]) <= atom_limit:
        raise ValueError(f"当前 GFN2-xTB 几何松弛仅接受 2–{atom_limit} 个原子。")
    start = _xtb.prepared_frame(project, base, xyz, 1)
    if precision == "tight":
        base.update(precision=precision, accuracy=accuracy)
    return dict(
        base,
        task="optimize",
        positions_angstrom=start["positions_angstrom"],
        start_sha256=start["frame_sha256"],
        optimizer=options.copy(),
        max_steps=max_steps,
        max_evaluations=max_evaluations,
        timeout_s=timeout,
    )


def _instructions(job):
    tight = job.get("precision") == "tight"
    label = "精细" if tight else "标准"
    threshold = job["optimizer"]["max_force_eh_bohr"]
    trials = (
        "精细日志中 reject 是未接受的回溯试探，不计入轨迹。move_bohr 为实际接受的原子位移。\n"
        if tight
        else ""
    )
    return (
        "GFN2-xTB 实验性局部几何松弛复算说明\n"
        f"{label}松弛，accuracy={job['accuracy']}，最多 {job['max_steps']} 步、{job['max_evaluations']} 次电子计算。\n"
        "在新空目录将 s1-xtb-relax-job.json 原样复制为 job.json。核对输入坐标（Å）、电荷及多重度。"
        "使用安装 tblite 0.8.0 的独立 Python，设置 OpenMP 和 BLAS 为单线程。"
        "在该目录用 -I -B -u 参数运行可信 MolWeave 源码中的 molweave/compute/_opt_worker.py，"
        "另行限制总时间为输入中的 timeout_s。标准输出为逐行 JSON。\n"
        "start 记录输入摘要和环境。evaluate 计入每次电子计算，包括起点与被回退的试探。"
        "step 仅列出初始点和接受点，end 给出终止原因。缺失 end 或进程异常不能声称收敛。\n"
        f"{trials}"
        "坐标从 Å 除以 bohr_angstrom 转为 bohr。总能用 Eh，解析梯度用 Eh/bohr，力是负梯度。"
        "L-BFGS 每个原子单步位移不超过 0.20 Å，间距不得小于 0.50 Å。"
        f"仅在电子计算收敛且最大原子力向量范数不超过 {threshold:.5f} Eh/bohr 时报告力收敛。\n"
        + LIMITS
        + "\n"
    ).encode()


def _require(condition):
    if not condition:
        raise ValueError("松弛记录不完整或不自洽。")


def _point(job, row, step, evaluations, previous):
    n = len(job["numbers"])
    opt = job["optimizer"]
    positions = row["positions_angstrom"]
    gradient = row["gradient_eh_bohr"]
    charges = row["atomic_charges_e"]
    occupations = row["orbital_occupations_e"]
    energy = row["energy_eh"]
    _require(
        type(row["step"]) is int
        and row["step"] == step <= job["max_steps"]
        and type(row["evaluations"]) is int
        and row["evaluations"] == evaluations
        and _xtb._numeric(energy)
        and _xtb._vector(charges, n)
        and abs(math.fsum(charges) - job["charge"]) <= 1e-5
        and _xtb._vector(occupations, job["spatial_orbitals"])
        and all(-1e-8 <= v <= 2 + 1e-8 for v in occupations)
        and abs(math.fsum(occupations) - job["valence_electrons"]) <= 1e-5
    )
    for matrix in (positions, gradient):
        _require(
            isinstance(matrix, list) and len(matrix) == n and all(_xtb._vector(v, 3) for v in matrix)
        )
    _require(all(abs(v) < 1e5 for a in positions for v in a))
    _require(
        all(
            math.dist(a, b) >= opt["min_distance_angstrom"]
            for i, a in enumerate(positions)
            for b in positions[:i]
        )
    )
    if previous is None:
        _require(evaluations == 1 and positions == job["positions_angstrom"])
    else:
        prev = previous["positions_angstrom"]
        largest = max(math.dist(a, b) for a, b in zip(positions, prev, strict=True))
        slope = math.fsum(
            (v - u) * g / job["bohr_angstrom"]
            for a, b, grad in zip(positions, prev, previous["gradient_eh_bohr"], strict=True)
            for v, u, g in zip(a, b, grad, strict=True)
        )
        _require(
            previous["max_force_eh_bohr"] > opt["max_force_eh_bohr"]
            and 1 <= evaluations - previous["evaluations"] <= opt["max_backtracks"] + 1
            and 0 < largest <= opt["max_step_angstrom"] + 1e-10
            and slope < 0
            and energy < previous["energy_eh"]
            and energy <= previous["energy_eh"] + opt["armijo"] * slope + 1e-12
        )
    peak = max(math.hypot(*v) for v in gradient)
    _require(
        (peak <= opt["max_force_eh_bohr"]) == (row["max_force_eh_bohr"] <= opt["max_force_eh_bohr"])
    )
    rms = math.sqrt(math.fsum(v * v for row_g in gradient for v in row_g) / (3 * n))
    for key, expected in (("max_force_eh_bohr", peak), ("rms_gradient_eh_bohr", rms)):
        _require(
            _xtb._numeric(row[key])
            and row[key] >= 0
            and math.isclose(row[key], expected, rel_tol=1e-11, abs_tol=1e-14)
        )
    return {
        "step": step,
        "xyz": _xtb.xyz(dict(job, positions_angstrom=positions)),
        "energy_eh": energy,
        "max_force_eh_bohr": peak,
        "force_vectors_au": [[-v for v in g] for g in gradient],
    }


class _TightAudit:
    """Regenerate every tight proposal, including halvings, from the accepted gradients."""

    def __init__(self, job):
        import numpy as np

        self.opt = job["optimizer"]
        self.x = np.asarray(job["positions_angstrom"], dtype=float) / _opt_worker.BOHR
        self.pairs = np.triu_indices(len(self.x), k=1)
        self.history = []
        self.proposals = None

    def check(self, previous, row):
        import numpy as np

        rejected = row["event"] == "reject"
        if previous is None:
            _require(not rejected and "move_bohr" not in row)
            return
        gradient = np.asarray(previous["gradient_eh_bohr"], dtype=float)
        if self.proposals is None:
            self.proposals = _opt_worker.trials(
                np, self.x, gradient, self.history, self.pairs, self.opt
            )
        proposal = next(self.proposals, None)
        _require(proposal is not None)
        move, trial = proposal

        def matrix(name):
            values = row[name]
            _require(
                isinstance(values, list)
                and len(values) == len(self.x)
                and all(_xtb._vector(vec, 3) for vec in values)
            )
            return np.asarray(values, dtype=float)

        _require(
            np.allclose(matrix("positions_angstrom"), trial * _opt_worker.BOHR, rtol=0, atol=1e-10)
        )
        prev_e = previous["energy_eh"]
        energy = row["energy_eh"]
        _require(_xtb._numeric(energy))
        bound = prev_e + self.opt["armijo"] * np.sum(move * gradient)
        if rejected:
            _require("move_bohr" not in row and (energy >= prev_e or energy > bound))
            return
        recorded = matrix("move_bohr")
        _require(
            np.allclose(recorded, move, rtol=1e-10, atol=1e-13) and energy < prev_e and energy <= bound
        )
        change = np.asarray(row["gradient_eh_bohr"], dtype=float) - gradient
        _opt_worker.update_history(np, self.history, recorded, change, self.opt)
        self.x += recorded
        self.proposals = None


def _read(job, raw, log):
    """Consume only a contiguous verified prefix, including on timeout or process failure."""
    previous = None
    end = None
    audit = _TightAudit(job) if job.get("precision") == "tight" else None
    pending = False
    points = raw["trajectory"]
    for line in log.splitlines():
        row = json.loads(line)
        _require(isinstance(row, dict) and end is None)
        event = row["event"]
        if "versions" not in raw:
            _require(event == "start" and row["input_sha256"] == raw["input_sha256"])
            profile = _opt_worker.profile(job)
            _require(set(row) == {"event", "input_sha256", "versions", *profile})
            _require(all(type(row[k]) is type(v) and row[k] == v for k, v in profile.items()))
            versions = row["versions"]
            _require(
                isinstance(versions, dict)
                and set(versions) == {"tblite", "python", "numpy"}
                and versions["tblite"] == _xtb.VERSION
                and all(
                    re.fullmatch(r"[0-9][a-zA-Z0-9.+_-]{0,31}", versions[k])
                    for k in ("python", "numpy")
                )
            )
            raw["versions"] = versions
        elif event == "evaluate":
            _require(
                (not audit or not pending)
                and type(row["evaluation"]) is int
                and row["evaluation"] == raw["evaluations"] + 1 <= job["max_evaluations"]
            )
            raw["evaluations"] += 1
            pending = True
        elif event == "reject":
            _require(
                audit
                and pending
                and type(row["evaluations"]) is int
                and row["evaluations"] == raw["evaluations"]
            )
            audit.check(previous, row)
            pending = False
        elif event == "step":
            _require(pending)
            point = _point(job, row, len(points), raw["evaluations"], previous)
            if audit:
                audit.check(previous, row)
            points.append(point)
            previous = row
            pending = False
        else:
            _require(
                event == "end"
                and type(row["steps"]) is int
                and row["steps"] == max(0, len(points) - 1)
                and type(row["evaluations"]) is int
                and row["evaluations"] == raw["evaluations"]
            )
            end = row["reason"]
            _require(
                end
                in (
                    "converged",
                    "step_limit",
                    "evaluation_limit",
                    "scc",
                    "electronic",
                    "geometry",
                    "no_descent",
                )
            )
    _require(end is not None)
    if audit:
        _require(pending == (end in ("scc", "electronic")))
    if end in ("scc", "electronic"):
        _require(raw["evaluations"] > (previous["evaluations"] if previous else 0))
    else:
        _require(previous is not None)
        converged = points[-1]["max_force_eh_bohr"] <= job["optimizer"]["max_force_eh_bohr"]
        _require(converged == (end == "converged"))
        if end in ("converged", "step_limit"):
            _require(previous["evaluations"] == raw["evaluations"])
        if end == "step_limit":
            _require(len(points) == job["max_steps"] + 1)
        if end == "evaluation_limit":
            _require(raw["evaluations"] == job["max_evaluations"])
    return end


def _result(job, payload, log, failure):
    raw = {
        "engine": "xtb-relax",
        "system_id": "s1",
        "method": _xtb.METHOD,
        "basis": _xtb.BASIS,
        "charge": job["charge"],
        "multiplicity": job["multiplicity"],
        "atom_count": len(job["elements"]),
        "optimizer": job["optimizer"]["algorithm"],
        "precision": job.get("precision", "standard"),
        "accuracy": job["accuracy"],
        "force_threshold_eh_bohr": job["optimizer"]["max_force_eh_bohr"],
        "max_steps": job["max_steps"],
        "max_evaluations": job["max_evaluations"],
        "medium": "gas",
        "electronic_temperature_k": job["electronic_temperature_k"],
        "evaluations": 0,
        "trajectory": [],
        "input_sha256": sha256(payload).hexdigest(),
        "start_sha256": job["start_sha256"],
    }
    if log:
        raw["output_sha256"] = sha256(log).hexdigest()
    try:
        reason = _read(job, raw, log)
    except (ValueError, TypeError, KeyError, OverflowError, RecursionError):
        reason = "invalid_output"
    if failure:
        reason = "timeout" if "超时" in failure or "时限" in failure else "execution"
    success = reason == "converged"
    termination = reason
    if reason in ("scc", "electronic"):
        termination = "electronic_failure"
    elif reason not in ("converged", "step_limit", "evaluation_limit", "timeout"):
        termination = "failed"
    steps = max(len(raw["trajectory"]) - 1, 0)
    message = REASONS[reason]
    warnings = [LIMITS]
    if not success:
        warnings.append("未确认松弛收敛，已有轨迹仅供诊断。")
        if failure:
            warnings.append(failure)
    label = "精细" if raw["precision"] == "tight" else ""
    raw.update(
        status="success" if success else "failed",
        geometry_converged=success,
        electronic_converged=reason
        in ("converged", "step_limit", "evaluation_limit", "no_descent", "geometry"),
        termination=termination,
        stop_reason=reason,
        steps=steps,
        summary=f"GFN2-xTB {label}局部松弛接受 {steps} 步，电子计算 {raw['evaluations']} 次。"
        + message,
        warnings=warnings,
    )
    return raw


def run_xtb_relaxation(
    project: dict,
    plan: dict,
    out_dir: Path,
    *,
    xyz: str,
    max_steps: int = 80,
    max_evaluations: int = 161,
    timeout: int = 600,
    precision: str = "standard",
) -> dict:
    """The host has bound this explicit start and budget to a fresh local confirmation."""
    _run._check_output(out_dir)
    job = _job(project, plan, xyz, max_steps, max_evaluations, timeout, precision)
    payload = _run._json(job)
    files = []

    def save(suffix, data, kind, label):
        files.append(_run._save(out_dir, "s1", STEM + suffix, data, kind, label))

    save("-job.json", payload, "json", "GFN2-xTB 松弛复算输入")
    save("-readme.txt", _instructions(job), "txt", "松弛复算说明与单位")
    deadline = time.monotonic() + timeout
    log = diag = b""
    try:
        exe = executable("xtb")
        with TemporaryDirectory(prefix="mw-opt-") as tmp:
            work = Path(tmp)
            (work / "job.json").write_bytes(payload)
            log, diag, failure = execute("xtb-relax", exe, work, deadline)
            if not failure and time.monotonic() > deadline:
                failure = "本次几何松弛超时。"
    except (OSError, RuntimeError, subprocess.SubprocessError):
        failure = "未能完成计算，请核对 MOLWEAVE_XTB_PYTHON 与独立运行环境。"
    if log:
        save(".out", log, "log", "逐步电子计算与接受点原始记录")
    if diag:
        save("-stderr.txt", diag, "txt", "GFN2-xTB 松弛诊断")
    raw = _result(job, payload, log, failure)
    return {"results": [raw], "files": files, "warnings": raw["warnings"].copy()}


def verify_xtb_relaxation(
    project: dict, plan: dict, *, xyz: str, result: dict, job: str, log: str
) -> None:
    """Replay a completed 0.4+ relaxation from its original start, job and JSON Lines log."""
    from ._common import MAX_LOG

    try:
        _require(all(isinstance(s, str) and 0 < len(s) <= MAX_LOG for s in (job, log)))
        _require(isinstance(result, dict) and result["status"] == "success")
        precision = result.get("precision", "standard")
        _require(("precision" in result) == ("accuracy" in result))
        params = _job(
            project,
            plan,
            xyz,
            result["max_steps"],
            result["max_evaluations"],
            json.loads(job)["timeout_s"],
            precision,
        )
        payload = _run._json(params)
        _require(job.encode() == payload)
        checked = _result(params, payload, log.encode(), "")
        _require(checked["status"] == "success")
        # Ignore changes to explanatory prose. Recompute every accepted point and
        # require the recorded vectors to be the negatives of the actual gradients.
        skip = {"summary", "warnings", "trajectory"}
        if "precision" not in result:
            # The original 0.4/0.5 job bytes prove this is a standard calculation.
            skip.update(("precision", "accuracy"))
        for key in checked.keys() - skip:
            _require(type(result[key]) is type(checked[key]) and result[key] == checked[key])
        _require(isinstance(result["trajectory"], list))
        for saved, point in zip(result["trajectory"], checked["trajectory"], strict=True):
            _require(
                type(saved["step"]) is int
                and saved["step"] == point["step"]
                and saved["xyz"] == point["xyz"]
                and _xtb._numeric(saved["energy_eh"])
                and saved["energy_eh"] == point["energy_eh"]
                and _xtb._numeric(saved["max_force_eh_bohr"])
                and saved["max_force_eh_bohr"] >= 0
                and (saved["max_force_eh_bohr"] <= checked["force_threshold_eh_bohr"])
                == (point["max_force_eh_bohr"] <= checked["force_threshold_eh_bohr"])
                and math.isclose(
                    saved["max_force_eh_bohr"], point["max_force_eh_bohr"], rel_tol=1e-12, abs_tol=1e-14
                )
                and _run._json(saved["force_vectors_au"]) == _run._json(point["force_vectors_au"])
            )
    except (ValueError, KeyError, IndexError, TypeError, ArithmeticError, RecursionError) as exc:
        raise ValueError("归档的松弛输入、梯度或接受轨迹未通过复核。") from exc
