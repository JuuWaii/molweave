"""Bound, run and audit a GFN2-xTB harmonic curvature check after relaxation."""

import json
import math
import re
import subprocess
import time
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

from . import _harmonic, _run, _xtb
from ._freq_worker import (
    ACCURACY,
    DIPOLE_SOURCE,
    FORCE_LIMIT,
    STEPS,
    geometry_ok,
    point_digest,
    probes,
    stencil,
)
from ._process import executable, execute

ENGINE = "xtb-frequencies"
STEM = "s1-xtb-frequencies"
WARNINGS = [
    "仅作气相 GFN2-xTB 局部谐振初筛。波数不表示强度。未计算拉曼强度、非谐修正、零点能和自由能。",
    "负波数表示虚频。低频、小负频及接近零的曲率受残余力和数值误差影响，不能据此确认极小值或过渡态。",
    "两步长的有符号波数按升序逐项比较。简并、近简并或换序时不保证振型对应，步长差不能用作统计置信区间。",
]
REASONS = {
    "completed": "两组中心差分与投影核验已完成。",
    "scc": "电子自洽迭代未收敛，未输出频率。",
    "electronic": "电子结构计算或电荷与占据检查失败。",
    "force_limit": "中心残余力超过 0.0005 Eh/bohr，请先复核并收紧几何优化。",
    "geometry": "位移几何超限或原子接触过近。",
    "timeout": "频率核验超过总时限，未输出频率。",
    "execution": "未能完成独立梯度计算，请检查本机 tblite 环境。",
    "invalid_output": "梯度或总偶极记录不完整或与预览不符，已拒绝使用。",
    "numerical": "投影或曲率数值校验失败，已拒绝使用。",
}


def _positions(job, index, offset):
    x = [row.copy() for row in job["positions_angstrom"]]
    if index == -2:
        return (np.asarray(x) + offset * np.asarray(job["direction"])).tolist()
    if index >= 0:
        atom, axis = divmod(index, 3)
        x[atom][axis] += offset
    return x


def _job(project, plan, xyz, max_evaluations, timeout):
    from molweave import chemistry

    if (
        not isinstance(project, dict)
        or project.get("selected_plan_id") not in ("xtb-gfn2", "rdkit-conformers")
        or not isinstance(plan, dict)
        or plan.get("id") != ENGINE
        or plan.get("task") != ENGINE
        or plan.get("engines") != ["xtb"]
        or plan.get("system_ids") != ["s1"]
        or plan.get("method") != _xtb.METHOD
        or plan.get("basis") != _xtb.BASIS
        or plan.get("solvent_model") != ""
        or plan.get("ready") is not True
        or chemistry.frequency_xtb_plan(project) != plan
    ):
        raise ValueError("请重新核对已选体系与谐振频率核验子方案。")
    structures = _run._structures(dict(project, selected_plan_id=ENGINE), plan, "xtb")
    base = _xtb.settings(project, structures)
    n = len(base["numbers"])
    if not 2 <= n <= 32 or any(e not in _harmonic.MASS for e in base["elements"]):
        raise ValueError("仅核验 2–32 个已支持元素的气相闭壳层原子体系。")
    if (
        type(max_evaluations) is not int
        or max_evaluations != 12 * n + 1
        or type(timeout) is not int
        or not 1 <= timeout <= 600
    ):
        raise ValueError("两组中心差分预算须为 12N+1，限时 1–600 秒。")
    center = _xtb.prepared_frame(project, base, xyz, 1)
    job = dict(
        base,
        task="frequencies",
        positions_angstrom=center["positions_angstrom"],
        geometry_sha256=center["frame_sha256"],
        masses_amu=[_harmonic.MASS[e] for e in base["elements"]],
        mass_source="CIAAW Abridged Standard Atomic Weights 2024",
        steps_angstrom=list(STEPS),
        max_evaluations=max_evaluations,
        timeout_s=timeout,
        accuracy=ACCURACY,
        force_threshold_eh_bohr=FORCE_LIMIT,
    )
    if not all(geometry_ok(_positions(job, i, h)) for i, h in stencil(n)):
        raise ValueError("两组坐标位移中有原子间距小于 0.50 Å 或坐标超限。")
    try:
        _harmonic.space(job["positions_angstrom"], job["masses_amu"])
    except np.linalg.LinAlgError as exc:
        raise ValueError("无法稳定确定平移及转动子空间。") from exc
    return job


def _current_job(*args):
    # Keep the exact original _job serializer available for 0.5–0.60 replay only.
    return dict(_job(*args), dipole_source=DIPOLE_SOURCE)


def _require(condition):
    if not condition:
        raise ValueError("中心差分记录不完整。")


def _gradient(job, row, number, index, offset):
    n = len(job["numbers"])
    g = row["gradient_eh_bohr"]
    x = row["positions_angstrom"]
    charges = row["atomic_charges_e"]
    occ = row["orbital_occupations_e"]
    _require(
        row["event"] == "gradient"
        and type(row["evaluation"]) is int
        and row["evaluation"] == number
        and row["converged"] is True
        and _xtb._numeric(row["energy_eh"])
        and _xtb._vector(charges, n)
        and abs(math.fsum(charges) - job["charge"]) <= 1e-5
        and _xtb._vector(occ, job["spatial_orbitals"])
        and all(-1e-8 <= v <= 2 + 1e-8 for v in occ)
        and abs(math.fsum(occ) - job["valence_electrons"]) <= 1e-5
    )
    for matrix in (x, g):
        _require(
            isinstance(matrix, list) and len(matrix) == n and all(_xtb._vector(r, 3) for r in matrix)
        )
    _require(x == _positions(job, index, offset) and geometry_ok(x))
    return g


def _read(job, raw, log, *, sides=False, energies=None):
    """Require one center and every +/- gradient in the prescribed order."""
    lines = iter(log.splitlines())
    infrared = "dipole_source" in job
    if infrared:
        _require(job["dipole_source"] == DIPOLE_SOURCE)

    def event():
        line = next(lines)
        row = json.loads(line)
        _require(isinstance(row, dict))
        if infrared:
            # The native worker emits one compact record. Reject duplicate keys or hidden text.
            _require(json.dumps(row, allow_nan=False, separators=(",", ":")).encode() == line)
        return row

    first = event()
    versions = first["versions"]
    _require(
        first["event"] == "start"
        and set(first) == {"event", "input_sha256", "versions"}
        and first["input_sha256"] == raw["input_sha256"]
        and isinstance(versions, dict)
        and set(versions) == {"tblite", "numpy", "python"}
        and versions["tblite"] == _xtb.VERSION
        and all(re.fullmatch(r"[0-9][a-zA-Z0-9.+_-]{0,31}", versions[k]) for k in ("python", "numpy"))
    )
    raw["versions"] = versions
    gradients = []
    dipoles = []
    sequence = probes() if sides else stencil(len(job["numbers"]))
    for number, (index, offset) in enumerate(sequence, 1):
        mark = event()
        _require(
            mark["event"] == "evaluate"
            and set(mark) == {"event", "evaluation", "coordinate", "offset_angstrom"}
            and type(mark["evaluation"]) is int
            and mark["evaluation"] == number <= job["max_evaluations"]
            and type(mark["coordinate"]) is int
            and mark["coordinate"] == index
            and _xtb._numeric(mark["offset_angstrom"])
            and mark["offset_angstrom"] == offset
        )
        raw["evaluations"] = number
        row = event()
        if row["event"] == "end":
            _require(row["reason"] in ("scc", "electronic"))
            end = row
            break
        g = _gradient(job, row, number, index, offset)
        if infrared:
            digest = row.pop("point_sha256")
            _require(
                digest == point_digest(raw["input_sha256"], row)
                and _xtb._vector(row["dipole_e_bohr"], 3)
            )
            dipoles.append(row.pop("dipole_e_bohr"))
        _require(
            set(row)
            == {
                "event",
                "evaluation",
                "converged",
                "positions_angstrom",
                "energy_eh",
                "gradient_eh_bohr",
                "atomic_charges_e",
                "orbital_occupations_e",
            }
        )
        gradients.append(g)
        if energies is not None:
            energies.append(row["energy_eh"])
        if not sides and number == 1:
            raw["energy_eh"] = row["energy_eh"]
            raw["max_force_eh_bohr"] = max(math.hypot(*v) for v in g)
            if raw["max_force_eh_bohr"] > FORCE_LIMIT:
                end = event()
                _require(end["reason"] == "force_limit")
                break
    else:
        end = event()
        _require(end["reason"] == "completed" and len(gradients) == job["max_evaluations"])
    _require(
        end["event"] == "end"
        and set(end) == {"event", "reason", "evaluations"}
        and type(end["evaluations"]) is int
        and end["evaluations"] == raw["evaluations"]
        and next(lines, None) is None
    )
    return end["reason"], gradients, dipoles


def _result(job, payload, log, failure, deadline):
    raw = {
        "engine": ENGINE,
        "system_id": "s1",
        "method": _xtb.METHOD,
        "basis": _xtb.BASIS,
        "charge": job["charge"],
        "multiplicity": 1,
        "atom_count": len(job["numbers"]),
        "medium": "gas",
        "electronic_temperature_k": 300,
        "geometry_sha256": job["geometry_sha256"],
        "masses_amu": job["masses_amu"],
        "steps_angstrom": list(STEPS),
        "max_evaluations": job["max_evaluations"],
        "evaluations": 0,
        "input_sha256": sha256(payload).hexdigest(),
        "output_sha256": sha256(log).hexdigest() if log else None,
        "max_force_eh_bohr": None,
        "energy_eh": None,
        "linear": None,
        "rigid_modes": None,
        "modes": [],
        "force_threshold_eh_bohr": FORCE_LIMIT,
        "warnings": WARNINGS.copy(),
    }
    evidence = None
    try:
        reason, gradients, dipoles = _read(job, raw, log)
    except (ValueError, KeyError, TypeError, OverflowError, RecursionError, StopIteration):
        reason = "invalid_output"
    if failure:
        raw["warnings"].append(failure)
        reason = "timeout" if "超时" in failure or "时限" in failure else "execution"
    if reason == "completed":
        try:
            modes, evidence = _harmonic.analyze(job, gradients)
        except _harmonic.InvalidHessian as exc:
            raw["warnings"].append(str(exc))
            reason = "numerical"
        except (np.linalg.LinAlgError, ArithmeticError, ValueError):
            reason = "numerical"
    if time.monotonic() > deadline:
        reason = "timeout"
    success = reason == "completed"
    if success:
        if dipoles:
            raw["infrared"] = True
            evidence.update(dipole_source=DIPOLE_SOURCE, dipoles_e_bohr=dipoles)
        p = evidence["projection"]
        raw.update(modes=modes, linear=p["linear"], rigid_modes=p["rigid_modes"])
        evidence.update(
            input_sha256=raw["input_sha256"],
            output_sha256=raw["output_sha256"],
            geometry_sha256=raw["geometry_sha256"],
            versions=raw["versions"],
            center_gradient_eh_bohr=gradients[0],
        )
    else:
        raw["warnings"].append(REASONS[reason])
        evidence = None
    termination = reason if reason in ("completed", "timeout", "force_limit") else "failed"
    if reason in ("scc", "electronic"):
        termination = "electronic_failure"
    raw.update(
        status="success" if success else "failed",
        termination=termination,
        stop_reason=reason,
        electronic_converged=reason in ("completed", "force_limit", "numerical"),
        summary=f"GFN2-xTB 已评估 {raw['evaluations']} 次。" + REASONS[reason],
    )
    return raw, evidence


def _instructions():
    return (
        "GFN2-xTB 谐振频率复算说明\n"
        "将 s1-xtb-frequencies-job.json 原样复制到新空目录的 job.json。核对摘要、几何、电荷和预算后，"
        "使用安装 tblite 0.8.0 的单线程独立 Python 加 -I -B -u，在该目录执行可信源码中的 "
        "molweave/compute/_freq_worker.py，另行执行输入中的总时限。标准输出为逐行 JSON。\n"
        "首行核对完整输入的 SHA-256。evaluate 中 coordinate=-1 是未位移中心，其他从 0 按原子逐个 x,y,z 排列。"
        "坐标和步长为 Å，能量 Eh，梯度 Eh/bohr。每列为两侧梯度之差除以两倍步长（先将步长换为 bohr）。"
        "各点 dipole_e_bohr 来自同一次 singlepoint 的 Result.get('dipole')，单位 e·bohr。"
        "只接受完整、正常结束且各点电子收敛的两组梯度和总分子偶极。\n"
        "用 MolWeave 的 molweave.compute._harmonic.analyze(job, gradients) 重算，其中 job 是输入 JSON 对象，"
        "gradients 是依次取每个 gradient 事件的 gradient_eh_bohr 数组组成的列表。"
        "数值检查、物理常数、刚体投影和两组未对称化及已对称化矩阵见 -hessian.json。"
        "质量反加权笛卡尔方向按最大原子模长归一为 1，相位任意。\n" + "\n".join(WARNINGS) + "\n"
    ).encode()


def run_xtb_frequencies(
    project: dict, plan: dict, out_dir: Path, *, xyz: str, max_evaluations: int, timeout: int = 600
) -> dict:
    """The host has authenticated the exact relaxation endpoint and this one-time consent."""
    _run._check_output(out_dir)
    if any(out_dir.iterdir()):
        raise ValueError("请为频率核验提供独立空目录。")
    job = _current_job(project, plan, xyz, max_evaluations, timeout)
    payload = _run._json(job)
    files = []

    def save(suffix, data, kind, label):
        files.append(_run._save(out_dir, "s1", STEM + suffix, data, kind, label))

    save("-job.json", payload, "json", "GFN2-xTB 谐振频率复算输入")
    save("-readme.txt", _instructions(), "txt", "频率复算步骤、单位和局限")
    deadline = time.monotonic() + timeout
    log = diag = b""
    try:
        exe = executable("xtb")
        with TemporaryDirectory(prefix="mw-freq-") as tmp:
            work = Path(tmp)
            (work / "job.json").write_bytes(payload)
            log, diag, failure = execute(ENGINE, exe, work, deadline)
    except (OSError, RuntimeError, subprocess.SubprocessError):
        failure = "未能完成计算，请核对 MOLWEAVE_XTB_PYTHON 与独立运行环境。"
    if log:
        save(".out", log, "log", "中心和两组位移的电子计算、原始解析梯度与总分子偶极")
    if diag:
        save("-stderr.txt", diag, "txt", "GFN2-xTB 频率诊断")
    raw, evidence = _result(job, payload, log, failure, deadline)
    if evidence is not None:
        data = _run._json(evidence)
        save("-hessian.json", data, "json", "两组 Hessian、刚体投影、质量和单位换算")
        raw["hessian_sha256"] = sha256(data).hexdigest()
    return {"results": [raw], "files": files, "warnings": raw["warnings"].copy()}


def verify_xtb_frequencies(
    project: dict, plan: dict, *, xyz: str, result: dict, job: str, log: str, hessian: str
) -> None:
    """Replay only a completed job from authenticated UTF-8 text. No I/O or backend calls."""
    replay(project, plan, xyz=xyz, result=result, job=job, log=log, hessian=hessian)


def replay(project, plan, *, xyz, result, job, log, hessian):
    """Return freshly reconstructed force constants only after checking the saved modes."""
    from ._common import MAX_LOG

    try:
        _require(all(isinstance(s, str) and 0 < len(s) <= MAX_LOG for s in (job, log, hessian)))
        _require(isinstance(result, dict) and result["status"] == "success")
        infrared = "infrared" in result
        builder = _current_job if infrared else _job
        params = builder(project, plan, xyz, result["max_evaluations"], json.loads(job)["timeout_s"])
        payload = _run._json(params)
        _require(
            job.encode() == payload and result["hessian_sha256"] == sha256(hessian.encode()).hexdigest()
        )
        checked, evidence = _result(params, payload, log.encode(), "", math.inf)
        _require(checked["status"] == "success")
        for key in checked.keys() - {"summary", "warnings", "modes", "max_force_eh_bohr"}:
            _require(type(result[key]) is type(checked[key]) and result[key] == checked[key])
        _require(math.isclose(result["max_force_eh_bohr"], checked["max_force_eh_bohr"], abs_tol=1e-14))
        saved = json.loads(hessian)
        if infrared:
            _require(set(saved) == set(evidence))
            _require(_run._json(saved) == hessian.encode())
            _require(_run._json(saved["dipoles_e_bohr"]) == _run._json(evidence["dipoles_e_bohr"]))
            _require(set(saved["projection"]) == set(evidence["projection"]))
            for block, ref, key in zip(
                saved["stencils"],
                evidence["stencils"],
                ("frequency_cm1", "check_frequency_cm1"),
                strict=True,
            ):
                _require(set(block) == set(ref))
                # The two producer files contain the very same serialized wave numbers.
                # Only the host's independent diagonalization can differ numerically.
                _require(
                    _run._json(block["frequencies_cm1"])
                    == _run._json([m[key] for m in result["modes"]])
                )
        else:
            _require(not {"dipole_source", "dipoles_e_bohr"}.intersection(saved))
        _harmonic.verify_evidence(saved, evidence, result["modes"])
        return evidence, saved
    except (
        ValueError,
        KeyError,
        IndexError,
        TypeError,
        ArithmeticError,
        RecursionError,
        np.linalg.LinAlgError,
    ) as exc:
        raise ValueError("完整梯度、双步长 Hessian 或归档振型未通过复核。") from exc
