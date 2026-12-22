"""Local single-point calculations. The host checks consent before each call."""

from __future__ import annotations

import json
import re
import subprocess
import threading
import time
from contextlib import ExitStack
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from ._log import _FATAL, _UNCONVERGED, parse_cp2k_log
from ._process import configuration, execute, safe_path

_GATE = threading.BoundedSemaphore(1)
_MAX_DECK = 256 * 1024


def _read(path):
    try:
        if (
            not safe_path(path)
            or path.suffix != ".inp"
            or not path.is_file()
            or path.stat().st_nlink != 1
            or not 0 < path.stat().st_size <= _MAX_DECK
        ):
            raise ValueError("输入须为本机无链接的非空 .inp 常规文件绝对路径。")
        with path.open("rb") as fp:
            return fp.read(_MAX_DECK + 1)
    except OSError as exc:
        raise ValueError("找不到或无法读取本方案的 CP2K 输入文件。") from exc


def _decks(project, plan, inputs):
    from molweave.chemistry import write_periodic_inputs

    if (
        not isinstance(project, dict)
        or not isinstance(plan, dict)
        or plan.get("id") not in ("cp2k-pbe", "cp2k-pbe-d3")
        or project.get("selected_plan_id") != plan["id"]
        or plan.get("ready") is not True
        or "cp2k" not in plan.get("engines", [])
    ):
        raise ValueError("请先选择可执行的 CP2K 周期方案。")
    ids = plan.get("system_ids")
    if (
        not isinstance(ids, list)
        or not 1 <= len(ids) <= 8
        or any(sid != f"s{n}" for n, sid in enumerate(ids, 1))
        or not isinstance(inputs, list)
        or len(inputs) != len(ids)
    ):
        raise ValueError("需提供当前方案生成的完整 CP2K 输入列表。")
    atoms = {}
    for s in project.get("structures", []):
        if (
            s.get("periodic") is not True
            or s.get("id") not in ids
            or s["id"] in atoms
            or not isinstance(s.get("atoms"), list)
            or not 1 <= len(s["atoms"]) <= 512
        ):
            raise ValueError("本机 CP2K 每项需要一个含 1 至 512 个原子的周期结构。")
        atoms[s["id"]] = len(s["atoms"])
    if set(atoms) != set(ids):
        raise ValueError("周期结构缺失，请先核对晶胞和体系编号。")

    # The public writer re-evaluates the recipe against the current project and safety checks.
    # Never pass a supplied path or its bytes to the subprocess.
    jobs = {}
    with TemporaryDirectory(prefix="mw-check-") as tmp:
        info = write_periodic_inputs(project, plan, Path(tmp))
        for f in info["files"]:
            if f["kind"] != "inp":
                continue
            sid, name = f["system_id"], f["path"]
            if sid not in atoms or sid in jobs or name != f"{sid}-{plan['id']}.inp":
                raise ValueError("生成的 CP2K 文件与方案、体系编号不对应。")
            payload = _read(Path(tmp).absolute() / name)
            if (
                not re.fullmatch(rb"[a-zA-Z0-9_+. &\r\n\t-]+", payload)
                or payload.count(b"RUN_TYPE ENERGY_FORCE") != 1
            ):
                raise ValueError("仅支持不含外部引用的单次 CP2K ENERGY_FORCE 输入。")
            jobs[sid] = (name, payload, atoms[sid])
    expected = {name: payload for name, payload, _ in jobs.values()}
    if (
        set(jobs) != set(ids)
        or {p.name for p in inputs if isinstance(p, Path)} != expected.keys()
        or any(_read(p) != expected[p.name] for p in inputs)
    ):
        raise ValueError("CP2K 输入与当前方案逐字核对失败，请重新生成整套文件。")
    return jobs


def _result(sid, plan, count, log, diag, failure):
    try:
        parsed = parse_cp2k_log(log.decode("utf-8", "replace"), system_id=sid)
    except ValueError:
        parsed = {"engine": "cp2k", "system_id": sid, "values": [], "warnings": []}
        failure = failure or "未获得可解析的 CP2K 输出。"
    if diag:
        parsed["warnings"].append("程序另有标准错误输出，请核对诊断文件。")
        if any(
            _FATAL.search(s.strip()) or _UNCONVERGED.search(s)
            for s in diag.decode("utf-8", "replace").splitlines()
        ):
            failure = failure or "诊断输出报告异常终止或 SCF 未收敛。"
    if (
        parsed.get("run_type", "ENERGY_FORCE") != "ENERGY_FORCE"
        or parsed.get("atom_count", count) != count
        or parsed.get("charge", 0) != 0
        or parsed.get("multiplicity", 1) != 1
    ):
        failure = failure or "输出任务类型、原子数、电荷或多重度与生成输入不符。"
    if failure:
        parsed.update(status="failed", values=[], summary=failure, normal_termination=False)
        parsed["warnings"].insert(0, failure)
        for key in ("energy_eh", "max_force_au", "force_vectors_au", "scf_history_eh"):
            parsed.pop(key, None)
    elif parsed["status"] == "success" and "force_vectors_au" not in parsed:
        warning = "周期方案缺少完整的原子力，无法核实 ENERGY_FORCE。"
        parsed.update(status="partial", summary=warning)
        parsed["warnings"].append(warning)
    # Only local runs have this provenance. Imports never inherit a selected recipe.
    parsed.update(
        method=plan["method"],
        basis=plan["basis"],
        method_source="generated_input",
        output_sha256=sha256(log).hexdigest(),
        atom_count_input=count,
    )
    return parsed


def run_calculation(
    project: dict,
    plan: dict,
    out_dir: Path,
    *,
    engine: str = "cp2k",
    inputs: list[Path],
    timeout: int = 300,
) -> dict:
    """Entry point after a per-run authorization by the workbench. Batch deadline in seconds."""
    if engine != "cp2k":
        raise ValueError("周期计算仅支持 CP2K。")
    if type(timeout) is not int or not 1 <= timeout <= 86400:
        raise ValueError("超时须为 1 至 86400 秒的整数。")
    if not _GATE.acquire(blocking=False):
        raise RuntimeError("已有本地 CP2K 批次运行中，请稍后再试。")
    rollback = ExitStack()
    results, files, warnings = [], [], []

    def save(sid, name, content, kind, label):
        dest = out_dir / name
        with dest.open("xb") as fp:
            rollback.callback(dest.unlink, missing_ok=True)
            fp.write(content)
        files.append(
            {
                "path": name,
                "label": f"{sid} CP2K {label}",
                "system_id": sid,
                "kind": kind,
                "sha256": sha256(content).hexdigest(),
            }
        )

    try:
        deadline = time.monotonic() + timeout
        if not isinstance(out_dir, Path) or not out_dir.is_dir() or not safe_path(out_dir.absolute()):
            raise ValueError("需提供已创建、无链接的本机输出目录。")
        jobs = _decks(project, plan, inputs)
        exe, data = configuration(d3=plan["id"] == "cp2k-pbe-d3")
        for sid, (name, payload, count) in jobs.items():
            stem = Path(name).stem
            with TemporaryDirectory(prefix="mw-cp2k-") as tmp:
                work = Path(tmp).resolve()
                (work / "input.inp").write_bytes(payload)
                log, diag, failure = execute(exe, data, work, deadline)
            result = _result(sid, plan, count, log, diag, failure)
            result.update(input_sha256=sha256(payload).hexdigest(), job_label=stem)
            if log:
                save(sid, stem + ".out", log, "log", "程序输出")
            if diag:
                save(sid, stem + "-stderr.txt", diag, "txt", "标准错误输出")
            content = json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
            save(sid, stem + "-result.json", content.encode(), "json", "解析结果")
            if result["status"] != "success":
                warnings.append(f"{sid} {result['summary']}")
            results.append(result)
        rollback.pop_all()
        return {"results": results, "files": files, "warnings": warnings}
    except FileExistsError as exc:
        raise ValueError("输出文件已存在，请使用独立空目录。") from exc
    except (OSError, subprocess.SubprocessError) as exc:
        raise RuntimeError("CP2K 工作目录、进程或文件操作失败，请检查权限与资源。") from exc
    finally:
        try:
            rollback.close()
        finally:
            _GATE.release()
