"""Four serial CP2K evaluations with a shared deadline, disposable workdirs and offline replay."""

from __future__ import annotations

import json
import re
import subprocess
import time
from collections.abc import Callable
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory

from . import _process
from ._grid_report import evaluate, report
from ._grid_setup import POINTS, data_names, fingerprint_of, grid_inputs, installation
from ._log import MAX_LOG
from ._run import _GATE, _read

_LIMIT = 256 * 1024
_ROOT_FILES = {"points.csv", "grid.json", "comparisons.csv", "force-deltas.csv"}
_POINT_FILES = {"input.inp", "output.out", "stderr.txt", "forces.csv"}


def _directory(root):
    if not _process.safe_path(root) or not root.is_dir():
        raise ValueError("请使用本机绝对路径的独立无链接实验目录。")


def _contents(root):
    """Read only the fixed allowlist, with no filenames taken from persisted data."""
    _directory(root)
    files = {}

    def read(file):
        limit = {"output.out": MAX_LOG, "stderr.txt": _process._MAX_DIAG}.get(file.name, _LIMIT)
        if (
            not _process.safe_path(file)
            or not file.is_file()
            or file.stat().st_nlink != 1
            or not 0 < file.stat().st_size <= limit
        ):
            raise ValueError
        with file.open("rb") as f:
            data = f.read(limit + 1)
        if len(data) > limit or not data:
            raise ValueError
        files[file.relative_to(root).as_posix()] = data

    for item in root.iterdir():
        if item.name in _ROOT_FILES:
            read(item)
        elif item.name in POINTS:
            _directory(item)
            for file in item.iterdir():
                if file.name not in _POINT_FILES:
                    raise ValueError
                read(file)
        else:
            raise ValueError
    return files


def _timeout(seconds):
    if type(seconds) is not int or not 1 <= seconds <= 1200:
        raise ValueError("网格计算总时限须为 1 至 1200 秒的整数。")


def _execute(config, payload, d3, deadline, cancelled):
    exe, data, _ = config
    log, diag = b"", b""
    if cancelled():
        return log, diag, "cancelled"
    end = min(deadline, time.monotonic() + 300)
    if time.monotonic() >= end:
        return log, diag, "timeout"
    try:
        with TemporaryDirectory(prefix="mw-grid-") as tmp:
            work = Path(tmp).resolve()
            input_file = work / "input.inp"
            with input_file.open("xb") as f:
                f.write(payload)
            log, diag, failure = _process.execute(exe, data, work, end, cancelled=cancelled)
            if cancelled() or "取消" in failure:
                return log, diag, "cancelled"
            if time.monotonic() >= end or "超时" in failure:
                return log, diag, "timeout"
            if failure:
                return log, diag, "quota" if "超限" in failure or "预算" in failure else "process"
            if _read(input_file) != payload:
                return log, diag, "changed"
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError):
        return log, diag, "process"
    # Rehash after each point, including the last. A changed executable or library
    # invalidates the batch even if all the reported settings still look correct.
    try:
        if installation(d3) != config:
            return log, diag, "changed"
    except (RuntimeError, OSError, ValueError):
        return log, diag, "changed"
    if cancelled():
        return log, diag, "cancelled"
    if time.monotonic() >= deadline:
        return log, diag, "timeout"
    return log, diag, "exited"


def run_grid(
    project: dict,
    plan: dict,
    out_dir: Path,
    *,
    timeout: int = 1200,
    cancelled: Callable[[], bool],
    fingerprint: str | None = None,
) -> dict:
    """Host authorizes this exact batch first. No supplied decks, arguments or shell."""
    _timeout(timeout)
    if not callable(cancelled):
        raise ValueError("需提供可用的任务取消检查。")  # noqa: TRY004 - public contract
    if not _GATE.acquire(blocking=False):
        raise RuntimeError("已有本地 CP2K 批次运行中，请稍后再试。")
    try:
        deadline = time.monotonic() + timeout
        _directory(out_dir)
        if any(out_dir.iterdir()):
            raise ValueError("网格实验需使用独立空目录。")
        decks = grid_inputs(project, plan)
        d3 = plan["id"] == "cp2k-pbe-d3"
        config = installation(d3)
        if fingerprint is not None and fingerprint != fingerprint_of(config[2]):
            raise ValueError("程序或数据文件已改变，请重新预览并确认。")
        records = []
        with ExitStack() as rollback:

            def write(name, data):
                path = out_dir / name
                _directory(path.parent)
                with path.open("xb") as f:
                    rollback.callback(path.unlink, missing_ok=True)
                    f.write(data)

            for point, payload in decks.items():
                folder = out_dir / point
                folder.mkdir()
                rollback.callback(folder.rmdir)
                write(point + "/input.inp", payload)
            for point, payload in decks.items():
                if records and records[-1]["status"] != "success":
                    log, diag, outcome = b"", b"", "skipped"
                else:
                    log, diag, outcome = _execute(config, payload, d3, deadline, cancelled)
                if log:
                    write(point + "/output.out", log)
                if diag:
                    write(point + "/stderr.txt", diag)
                records.append(evaluate(point, payload, log, diag, outcome, records))
            summary, files = report(plan, decks, records, config[2], timeout)
            for name, content in files.items():
                write(name, content)
            if verify_grid(project, plan, out_dir) != summary:
                raise ValueError("批次落盘后复核不一致。")
            rollback.pop_all()
            return summary
    except OSError as exc:
        raise RuntimeError("无法核对本机 CP2K 或保存实验原件，请检查权限和资源。") from exc
    finally:
        _GATE.release()


def verify_grid(project: dict, plan: dict, out_dir: Path) -> dict:
    """Without launching or probing CP2K, regenerate every input and recompute every table."""
    try:
        decks = grid_inputs(project, plan)
        files = _contents(out_dir)
        metadata = json.loads(files["grid.json"])
        hashes = metadata["engine_sha256"]
        if set(hashes) != {"executable", *data_names(plan["id"] == "cp2k-pbe-d3")} or not all(
            re.fullmatch("[0-9a-f]{64}", v) for v in hashes.values()
        ):
            raise ValueError
        timeout = metadata["timeout_s"]
        _timeout(timeout)
        records = []
        for (point, deck), saved in zip(decks.items(), metadata["points"], strict=True):
            if files.pop(point + "/input.inp") != deck:
                raise ValueError
            log = files.pop(point + "/output.out", b"")
            diag = files.pop(point + "/stderr.txt", b"")
            records.append(evaluate(point, deck, log, diag, saved["execution"], records))
        summary, derived = report(plan, decks, records, hashes, timeout)
        if files != derived:
            raise ValueError
        return summary
    except (
        AttributeError,
        TypeError,
        ValueError,
        KeyError,
        IndexError,
        OSError,
        ArithmeticError,
        RecursionError,
    ) as exc:
        raise ValueError("网格实验原件不完整，或输入、日志、逐点数据和差值表不一致。") from exc
