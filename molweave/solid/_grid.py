"""Serial CP2K batches with a shared deadline, disposable workdirs and offline replay."""

from __future__ import annotations

import json
import re
import subprocess
import time
from collections.abc import Callable
from contextlib import ExitStack
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory

from . import _process
from ._grid_replay import check_batch, check_external
from ._grid_report import evaluate, report
from ._grid_setup import POINTS, data_names, fingerprint_of, grid_inputs, installation
from ._kpoints import K_TIMEOUT, TARGETS, recipe
from ._log import MAX_LOG
from ._run import _GATE, _read
from ._volume import PERCENT, V_TIMEOUT, volume_recipe

_LIMIT = 256 * 1024
_LIMITS = {"output.out": MAX_LOG, "stderr.txt": _process._MAX_DIAG}
_TABLES = {"points.csv", "comparisons.csv", "force-deltas.csv"}
_POINT_FILES = {"input.inp", "output.out", "stderr.txt", "forces.csv"}


@dataclass(frozen=True)
class _Batch:
    document: str
    labels: tuple[str, ...]
    timeout: int
    sampling: bool

    @property
    def tables(self):
        return {"volume.svg", "points.csv"} if self is _VOLUME else _TABLES

    def prepare(self, project, plan):
        if self is _VOLUME:
            return volume_recipe(project, plan)
        if self.sampling:
            return recipe(project, plan)
        return grid_inputs(project, plan), {}

    def finish(self, plan, decks, records, hashes, timeout):
        if self is _VOLUME:
            from ._volume_report import volume_report

            return volume_report(plan, decks, records, hashes, timeout)
        return report(plan, decks, records, hashes, timeout, self.sampling)


_GRID = _Batch("grid.json", tuple(POINTS), 1200, False)
_KPOINTS = _Batch("kpoints.json", tuple(TARGETS), K_TIMEOUT, True)
_VOLUME = _Batch("volume.json", tuple(PERCENT), V_TIMEOUT, True)


def _directory(root):
    if not _process.safe_path(root) or not root.is_dir():
        raise ValueError("请使用本机绝对路径的独立无链接实验目录。")


def _contents(root, batch):
    """Read only the fixed allowlist, with no filenames taken from persisted data."""
    _directory(root)
    files = {}

    def read(file):
        limit = _LIMITS.get(file.name, _LIMIT)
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
        if item.name == batch.document or item.name in batch.tables:
            read(item)
        elif item.name in batch.labels:
            _directory(item)
            for file in item.iterdir():
                if file.name not in _POINT_FILES:
                    raise ValueError
                read(file)
        else:
            raise ValueError
    return files


def _timeout(seconds, batch):
    if type(seconds) is not int or not 1 <= seconds <= batch.timeout:
        if batch is _VOLUME:
            raise ValueError(f"体积扫描总时限须为 1 至 {V_TIMEOUT} 秒的整数。")
        raise ValueError(f"网格计算总时限须为 1 至 {batch.timeout} 秒的整数。")


def _execute(config, payload, d3, deadline, cancelled, *, point_seconds=300):
    exe, data, _ = config
    log, diag = b"", b""
    if cancelled():
        return log, diag, "cancelled"
    end = min(deadline, time.monotonic() + point_seconds)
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
    return _run(_GRID, project, plan, out_dir, timeout, cancelled, fingerprint)


def run_kpoints(
    project: dict,
    plan: dict,
    out_dir: Path,
    *,
    timeout: int = K_TIMEOUT,
    fingerprint: str,
    cancelled: Callable[[], bool],
) -> dict:
    """Only run the three regenerated meshes for an explicitly authorized installation."""
    if not isinstance(fingerprint, str) or not re.fullmatch("[0-9a-f]{64}", fingerprint):
        raise ValueError("k 点采样需先预览并核对本机程序和数据文件指纹。")
    return _run(_KPOINTS, project, plan, out_dir, timeout, cancelled, fingerprint)


def run_volume(
    project: dict,
    plan: dict,
    out_dir: Path,
    *,
    timeout: int = V_TIMEOUT,
    fingerprint: str,
    cancelled: Callable[[], bool],
) -> dict:
    """Run the seven regenerated volumes under one explicit host authorization."""
    if not isinstance(fingerprint, str) or not re.fullmatch("[0-9a-f]{64}", fingerprint):
        raise ValueError("体积扫描需先预览并核对本机程序和数据文件指纹。")
    return _run(_VOLUME, project, plan, out_dir, timeout, cancelled, fingerprint)


def _run(batch, project, plan, out_dir, timeout, cancelled, fingerprint):
    _timeout(timeout, batch)
    if not callable(cancelled):
        raise ValueError("需提供可用的任务取消检查。")  # noqa: TRY004 - public contract
    if not _GATE.acquire(blocking=False):
        raise RuntimeError("已有本地 CP2K 批次运行中，请稍后再试。")
    try:
        deadline = time.monotonic() + timeout
        _directory(out_dir)
        if any(out_dir.iterdir()):
            if batch is _VOLUME:
                raise ValueError("体积扫描需使用独立空目录。")
            raise ValueError("网格实验需使用独立空目录。")
        decks, levels = batch.prepare(project, plan)
        d3 = plan["id"] == "cp2k-pbe-d3"
        config = installation(d3)
        if fingerprint is not None and fingerprint != fingerprint_of(config[2]):
            raise ValueError("程序或数据文件已改变，请重新预览并确认。")
        records, history = [], []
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
                records.append(
                    evaluate(
                        point,
                        payload,
                        log,
                        diag,
                        outcome,
                        records,
                        sample=levels.get(point),
                        history=history,
                    )
                )
            summary, files = batch.finish(plan, decks, records, config[2], timeout)
            for name, content in files.items():
                write(name, content)
            if _verify(batch, project, plan, out_dir) != summary:
                raise ValueError("批次落盘后复核不一致。")
            rollback.pop_all()
            return summary
    except OSError as exc:
        raise RuntimeError("无法核对本机 CP2K 或保存实验原件，请检查权限和资源。") from exc
    finally:
        _GATE.release()


_REPLAY_ERRORS = (
    AttributeError,
    TypeError,
    ValueError,
    KeyError,
    IndexError,
    OSError,
    ArithmeticError,
    RecursionError,
)


def _rebuild(batch, project, plan, files, *, external):
    """Recreate every byte except the actual output streams and recorded installation hashes."""
    decks, levels = batch.prepare(project, plan)
    metadata = json.loads(files[batch.document].decode("utf-8"))
    hashes = metadata["engine_sha256"]
    if (
        not isinstance(hashes, dict)
        or set(hashes) != {"executable", *data_names(plan["id"] == "cp2k-pbe-d3")}
        or not all(re.fullmatch("[0-9a-f]{64}", v) for v in hashes.values())
    ):
        raise ValueError
    timeout = metadata["timeout_s"]
    _timeout(timeout, batch)
    if external:
        check_external(metadata, decks, files, sampling=batch.sampling, volume=batch is _VOLUME)

    records, rebuilt, history = [], {}, []
    for (point, deck), saved in zip(decks.items(), metadata["points"], strict=True):
        key = point + "/input.inp"
        if files[key] != deck:
            raise ValueError
        rebuilt[key] = deck
        log = files.get(point + "/output.out", b"")
        diag = files.get(point + "/stderr.txt", b"")
        if log:
            rebuilt[point + "/output.out"] = log
        if diag:
            rebuilt[point + "/stderr.txt"] = diag
        outcome = "exited" if external else saved["execution"]
        record = evaluate(
            point,
            deck,
            log,
            diag,
            outcome,
            records,
            preserve_cell_failure=not batch.sampling and not external and saved["status"] == "failed",
            sample=levels.get(point),
            history=history,
        )
        if external and record["status"] != "success":
            raise ValueError
        records.append(record)
    if external and not batch.sampling:
        check_batch(records, rebuilt)
    summary, derived = batch.finish(plan, decks, records, hashes, timeout)
    rebuilt.update(derived)
    # Exact serialization catches extra or repeated JSON keys, non-finite values,
    # type substitutions (true vs 1), altered decimal digits and every CSV field.
    if files != rebuilt:
        raise ValueError
    return summary, rebuilt


def verify_grid(project: dict, plan: dict, out_dir: Path) -> dict:
    """Offline local replay. Failed, skipped and cancelled batches remain inspectable."""
    return _verify(_GRID, project, plan, out_dir)


def verify_kpoints(project: dict, plan: dict, out_dir: Path) -> dict:
    """Replay local reciprocal-space records without consulting engine configuration."""
    return _verify(_KPOINTS, project, plan, out_dir)


def verify_volume(project: dict, plan: dict, out_dir: Path) -> dict:
    """Recover all seven statuses, rechecking every input, log, table and plot offline."""
    return _verify(_VOLUME, project, plan, out_dir)


def _verify(batch, project, plan, out_dir):
    try:
        return _rebuild(batch, project, plan, _contents(out_dir, batch), external=False)[0]
    except _REPLAY_ERRORS as exc:
        if batch is _VOLUME:
            raise ValueError("体积扫描原件不完整，或输入、日志、数值和图表不一致。") from exc
        raise ValueError("网格实验原件不完整，或输入、日志、逐点数据和差值表不一致。") from exc


def replay_grid(project: dict, plan: dict, files: dict[str, bytes]) -> tuple[dict, dict[str, bytes]]:
    """Check a complete external batch in memory. The caller verifies the ZIP and provenance."""
    return _replay(_GRID, project, plan, files)


def replay_kpoints(project: dict, plan: dict, files: dict[str, bytes]) -> tuple[dict, dict[str, bytes]]:
    """Recompute a complete external three-level experiment without executing any inputs."""
    return _replay(_KPOINTS, project, plan, files)


def replay_volume(project: dict, plan: dict, files: dict[str, bytes]) -> tuple[dict, dict[str, bytes]]:
    """Rebuild a complete seven-point result from its original inputs and logs."""
    return _replay(_VOLUME, project, plan, files)


def _replay(batch, project, plan, files):
    try:
        required = (
            batch.tables
            | {batch.document}
            | {f"{p}/{k}" for p in batch.labels for k in _POINT_FILES - {"stderr.txt"}}
        )
        allowed = required | {f"{p}/stderr.txt" for p in batch.labels}
        if type(files) is not dict or not len(required) <= len(files) <= len(allowed):
            raise ValueError
        snapshot = files.copy()
        for name, raw in snapshot.items():
            if type(name) is not str or type(raw) is not bytes or name not in allowed:
                raise ValueError
            if not 0 < len(raw) <= _LIMITS.get(name.rpartition("/")[2], _LIMIT):
                raise ValueError
        if not required <= snapshot.keys():
            raise ValueError
        return _rebuild(batch, project, plan, snapshot, external=True)
    except _REPLAY_ERRORS:
        if batch is _VOLUME:
            raise ValueError(
                "无法复核体积扫描。请核对晶胞、原子顺序与方案，使用七点均成功的完整原包。"
            ) from None
        if batch.sampling:
            raise ValueError(
                "无法复核 k 点采样。请核对晶胞、原子顺序和方案，使用三档均成功的完整原包。"
            ) from None
        raise ValueError(
            "无法复核外部网格结果。请核对晶胞、原子顺序与方案，并使用四点均成功的完整原包。"
        ) from None
