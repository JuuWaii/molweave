"""Rebuild each rigid scan from the saved XYZ, both before execution and during offline replay."""

import json
import math
from hashlib import sha256

from . import _run, _xtb
from ._common import MAX_LOG


def distance_jobs(project, plan, structures, frames, scan):
    from molweave.ensemble import prepare_distance_frames

    if (
        plan.get("batch_source") != "distance"
        or not isinstance(scan, dict)
        or not isinstance(frames, list)
        or not 3 <= len(frames) <= 8
        or len(frames) != scan.get("count")
        or any(not isinstance(frame, str) or not 1 <= len(frame) <= 131072 for frame in frames)
    ):
        raise ValueError("距离采样需完整的距离方案、采样参数和 3–8 帧规范 XYZ。")
    expected = prepare_distance_frames(project, scan=scan)
    if frames != expected["frames"]:
        raise ValueError("输入帧与原始分片、指定锚距或刚性平移顺序不符，请重新预览。")

    # Put the original input and sampling choices under the worker's per-job digest.
    # Canonicalize parameter order so the caller can read JSON objects in any order.
    a, b = scan["anchor_a"], scan["anchor_b"]
    start, stop = float(scan["start_angstrom"]), float(scan["stop_angstrom"])
    settings = {
        "anchor_a": a,
        "anchor_b": b,
        "start_angstrom": start,
        "stop_angstrom": stop,
        "count": len(frames),
    }
    source = sha256(project["systems"][0]["text"].encode()).hexdigest()
    jobs = _xtb.frame_jobs(project, plan, structures, frames)
    for i, task in enumerate(jobs):
        coords = task["positions_angstrom"]
        distance = math.dist(coords[a - 1], coords[b - 1])
        target = start + (stop - start) * i / (len(frames) - 1)
        measured = expected["distances_angstrom"][i]
        if not (abs(distance - target) <= 1e-9 and abs(distance - measured) <= 1e-9):
            raise ValueError(f"第 {i + 1} 帧复算输入的实测距离与预览不符。")
        task.update(
            batch_source="distance", source_sha256=source, scan=settings, distance_angstrom=measured
        )
    return jobs


def _same_record(saved, checked):
    # A JSON round-trip must preserve all fields and types, including nested
    # booleans versus 0/1. Accept arbitrary JSON key ordering.
    return isinstance(saved, dict) and json.dumps(saved, sort_keys=True, allow_nan=False) == json.dumps(
        checked, sort_keys=True, allow_nan=False
    )


def verify_xtb_distance(
    project: dict,
    plan: dict,
    *,
    frames: list[str],
    scan: dict,
    results: list[dict],
    jobs: list[str],
    logs: list[str],
    raw_outputs: list[str],
) -> None:
    """Verify one complete, ordered batch without reading files or invoking an engine."""
    try:
        if not isinstance(project, dict) or not isinstance(plan, dict):
            raise TypeError
        structures = _run._structures(project, plan, "xtb")
        tasks = distance_jobs(project, plan, structures, frames, scan)
        if not all(
            isinstance(seq, list) and len(seq) == len(tasks)
            for seq in (results, jobs, logs, raw_outputs)
        ):
            raise ValueError
        for task, saved, job, log, raw in zip(tasks, results, jobs, logs, raw_outputs, strict=True):
            payload = _run._json(task)
            if (
                not isinstance(job, str)
                or job != payload.decode()
                or not isinstance(log, str)
                or not 0 < len(log) <= MAX_LOG
                or not isinstance(raw, str)
                or not 0 < len(raw) <= 1024**2
            ):
                raise ValueError
            output = log.encode()
            checked = _xtb.result(payload, raw.encode(), output)
            checked.update(_xtb.frame_record(task, payload, output))
            if not _same_record(saved, checked):
                raise ValueError
    except (ValueError, KeyError, IndexError, TypeError, ArithmeticError, RecursionError) as exc:
        raise ValueError("距离序列的来源、逐帧输入、日志或原始计算结果未通过复核。") from exc
