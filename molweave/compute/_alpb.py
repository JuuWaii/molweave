"""A single authorized gas/ALPB pair. Never pass solvent text to the ordinary xTB routes."""

import json
import subprocess
import time
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from . import _alpb_worker as worker
from . import _run, _xtb
from ._process import executable, execute

ENGINE = "xtb-alpb"
NOTES = [
    "两次独立自洽使用同一固定几何、总电荷及单重态。300 K 为电子占据温度。",
    "ALPB 采用指定介质的内置参数及 gsolv 约定。差值仅用于模型对照，不能直接作为实验溶剂化自由能。",
]
_INVALID = (
    ValueError,
    TypeError,
    KeyError,
    IndexError,
    ArithmeticError,
    RecursionError,
    AttributeError,
)


def _jobs(project, plan, timeout):
    from molweave import chemistry

    if (
        type(timeout) is not int
        or not 1 <= timeout <= 600
        or not isinstance(project, dict)
        or project.get("selected_plan_id") != ENGINE
        or not isinstance(plan, dict)
        or plan.get("ready") is not True
        or plan.get("id") != ENGINE
        or plan.get("task") != ENGINE
        or plan.get("system_ids") != ["s1"]
        or plan.get("engines") != [ENGINE]
        or plan.get("method") != _xtb.METHOD
        or plan.get("basis") != _xtb.BASIS
        or plan.get("solvent_model") != "ALPB"
        or plan.get("solvent") not in worker.SOLVENTS
        or plan.get("convention") != "gsolv"
        or plan != chemistry.alpb_xtb_plan(project)
    ):
        raise ValueError("请核对本次选择的 GFN2-xTB 配对方案、指定介质和 1–600 秒总时限。")
    if any(
        not isinstance(project.get(key), list) or len(project[key]) != 1
        for key in ("systems", "structures")
    ):
        raise ValueError("气相与 ALPB 对照需要单一已准备的 s1 结构。")
    # Reuse the underlying xTB geometry and electron-count checks only after
    # verifying the dedicated ALPB plan. The plan itself cannot select /run.
    structures = _run._structures(project, dict(plan, engines=["xtb"]), "xtb")
    settings = _xtb.settings(project, structures)
    st = project["structures"][0]
    text = project["systems"][0]["text"]
    if (
        not isinstance(text, str)
        or not text.strip()
        or st.get("original", text) != text
        or st.get("xyz") != worker.xyz(settings)
        or st.get("periodic") is not False
        or st.get("pbc") != [False, False, False]
    ):
        raise ValueError("原始体系、已准备 XYZ 或非周期边界不一致，请重新准备。")
    gas = dict(
        settings,
        task=ENGINE,
        pair_solvent=plan["solvent"],
        point_count=2,
        threads=1,
        timeout_s=timeout,
        geometry_sha256=sha256(st["xyz"].encode()).hexdigest(),
        source_sha256=sha256(text.encode()).hexdigest(),
    )
    alpb = dict(gas, medium="alpb", solvent=plan["solvent"], convention="gsolv")
    for point in (gas, alpb):
        try:
            worker.validate(point)
        except _INVALID as exc:
            raise ValueError("配对输入无效，请核对坐标、介质及 0.50 Å 最小原子间距。") from exc
    return gas, alpb


def _stem(point):
    return "s1-xtb-" + point["medium"]


def _check_output(folder):
    _run._check_output(folder)
    if any(path.name.lower().startswith(("s1-xtb-gas", "s1-xtb-alpb")) for path in folder.iterdir()):
        raise ValueError("目录中已有同名输入或计算记录，请为配对选择新的任务目录。")


def _input(out_dir, point, payload):
    return _run._save(
        out_dir,
        "s1",
        _stem(point) + "-job.json",
        payload,
        "json",
        point["medium"] + " 固定几何单点复算输入",
    )


def prepared_inputs(project, plan):
    """Use the same serialization for plan files and read-only source verification."""
    return [(p, _run._json(p)) for p in _jobs(project, plan, 600)]


def write_alpb_inputs(project: dict, plan: dict, out_dir: Path) -> dict:
    """Write two reproducible jobs without probing or running an interpreter."""
    _check_output(out_dir)
    files = [_input(out_dir, p, payload) for p, payload in prepared_inputs(project, plan)]
    return {"files": files, "warnings": NOTES.copy()}


def _identity(point, payload, log):
    keys = (
        "method",
        "basis",
        "medium",
        "charge",
        "multiplicity",
        "geometry_sha256",
        "source_sha256",
        "accuracy",
        "max_iter",
        "electronic_temperature_k",
        "timeout_s",
        "threads",
    )
    info = {field: point[field] for field in keys}
    info.update(
        engine="xtb",
        system_id="s1",
        job_label=_stem(point),
        atom_count=len(point["elements"]),
        energy_unit="Eh",
        gradient_unit="Eh/bohr",
        force_unit="Eh/bohr",
        charge_unit="e",
        xyz=worker.xyz(point),
        xyz_sha256=point["geometry_sha256"],
        input_sha256=sha256(payload).hexdigest(),
    )
    if point["medium"] == "alpb":
        info.update(solvent=point["solvent"], convention=point["convention"])
    if log:
        info["output_sha256"] = sha256(log).hexdigest()
    return info


def _success(point, payload, log, data):
    if not 0 < len(data) <= 1024**2 or not 0 < len(log) <= 1024**2:
        raise ValueError
    raw = json.loads(data)
    if not isinstance(raw, dict) or data != _run._json(raw):
        raise ValueError
    config = worker.settings(point)
    lines = log.splitlines()
    if (
        _run._json(raw.pop("settings")) != _run._json(config)
        or lines[:3]
        != [
            json.dumps(raw["versions"]).encode(),
            f"input_sha256={sha256(payload).hexdigest()}".encode(),
            json.dumps(config).encode(),
        ]
        or not log.endswith(b"\n")
        or lines[-1] != f"raw_sha256={sha256(data).hexdigest()}".encode()
        or lines[-2] != f"GFN2-xTB energy (Eh) = {raw['energy_eh']:.16g}".encode()
        or raw.pop("scc_log_sha256") != sha256(b"\n".join(lines[3:-2]) + b"\n").hexdigest()
        or sum(line.startswith(b"input_sha256=") for line in lines) != 1
        or sum(line.startswith(b"GFN2-xTB energy") for line in lines) != 1
        or sum(line.startswith(b"{") for line in lines) != 2
    ):
        raise ValueError
    record = _xtb.point_result(payload, data, log, raw, geometry=worker.xyz(point))
    if not record.get("scf_steps"):
        raise ValueError
    record.update(_identity(point, payload, log))
    record["warnings"].extend(NOTES)
    label = "气相" if point["medium"] == "gas" else f"ALPB（{point['solvent']}，gsolv）"
    record["summary"] = label + " · " + record["summary"]
    return record


def _execute(exe, payload, deadline, *, cancelled=None):
    if exe is None:
        return b"", b"", None, "本地 tblite 环境不可用，未启动计算。"
    if time.monotonic() >= deadline:
        return b"", b"", None, "配对计算超过总时限，未启动本项。"
    with TemporaryDirectory(prefix="mw-alpb-") as scratch:
        work = Path(scratch)
        (work / "job.json").write_bytes(payload)
        try:
            options = {"cancelled": cancelled} if cancelled is not None else {}
            log, diag, failure = execute(ENGINE, exe, work, deadline, **options)
        except (RuntimeError, OSError, subprocess.SubprocessError):
            return b"", b"", None, "本地单点进程异常，请检查独立 tblite 环境。"
        if not failure and time.monotonic() > deadline:
            failure = "配对计算超过总时限，本项未采纳数值。"
        if failure:
            return log, diag, None, failure
        try:
            data = _run._worker_output(work)
        except (OSError, ValueError):
            return log, diag, None, "未取得有效原始计算记录。"
    return log, diag, data, ""


def run_xtb_alpb(project: dict, plan: dict, out_dir: Path, *, timeout: int = 600) -> dict:
    """Run independent single points in order, with one deadline and no medium fallback."""
    start = time.monotonic()
    _check_output(out_dir)
    points = _jobs(project, plan, timeout)
    deadline = start + timeout
    try:
        exe = executable("xtb")
    except (RuntimeError, OSError):
        exe = None
    files, results, warnings = [], [], []
    for point in points:
        payload = _run._json(point)
        stem = _stem(point)
        files.append(_input(out_dir, point, payload))
        if results and results[0]["status"] != "success":
            log, diag, data, failure = b"", b"", None, "气相单点未通过，未启动 ALPB 单点。"
        else:
            log, diag, data, failure = _execute(exe, payload, deadline)
        if log:
            files.append(_run._save(out_dir, "s1", stem + ".out", log, "log", stem + " 电子自洽记录"))
        if diag:
            files.append(_run._save(out_dir, "s1", stem + "-stderr.txt", diag, "txt", stem + " 诊断"))
        if not failure:
            try:
                record = _success(point, payload, log, data)
                if results and record["versions"] != results[0]["versions"]:
                    raise ValueError
            except _INVALID:
                failure = "原始记录、程序版本或自洽迭代未通过配对核验。"
        if failure:
            record = _identity(point, payload, log)
            record.update(
                status="failed", converged=False, values=[], warnings=[failure], summary=failure
            )
            warnings.append(stem + " · " + failure)
        else:
            files.append(
                _run._save(
                    out_dir, "s1", stem + "-raw.json", data, "json", stem + " 原始数值与介质参数"
                )
            )
        results.append(record)
        files.append(
            _run._save(
                out_dir, "s1", stem + "-result.json", _run._json(record), "json", stem + " 单点记录"
            )
        )
    if warnings:
        warnings.append("两次单点未全部通过，不能报告气相与 ALPB 的能量差。")
    return {"results": results, "files": files, "warnings": warnings}


def verify_xtb_alpb(
    project: dict,
    plan: dict,
    *,
    results: list[dict],
    jobs: list[str],
    logs: list[str],
    raw_outputs: list[str],
) -> None:
    """Replay an ordered, complete pair from the original text and saved numerical records."""
    try:
        if not all(
            isinstance(seq, list) and len(seq) == 2 for seq in (results, jobs, logs, raw_outputs)
        ):
            raise ValueError
        points = _jobs(project, plan, results[0]["timeout_s"])
        for point, saved, job, log, raw in zip(points, results, jobs, logs, raw_outputs, strict=True):
            payload = _run._json(point)
            if (
                not isinstance(saved, dict)
                or job != payload.decode()
                or not all(isinstance(s, str) and 0 < len(s) <= 1024**2 for s in (log, raw))
            ):
                raise ValueError
            checked = _success(point, payload, log.encode(), raw.encode())
            if json.dumps(saved, sort_keys=True, allow_nan=False) != json.dumps(
                checked, sort_keys=True, allow_nan=False
            ):
                raise ValueError
        if results[0]["versions"] != results[1]["versions"]:
            raise ValueError
    except _INVALID as exc:
        raise ValueError("气相与 ALPB 的原始坐标、介质参数、自洽记录或输出未通过复核。") from exc
