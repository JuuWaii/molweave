"""Isolated single-point evaluation and offline replay of a checked rigid scan point."""

import json
import math
import re
import subprocess
import time
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from . import _process, _run, _xtb
from ._torsion import TARGETS, torsion_frames

_ERRORS = (ValueError, TypeError, KeyError, IndexError, ArithmeticError, AttributeError, RecursionError)
_INVALID = "扭转点的来源、目标、单点输入、SCC 日志或原始结果未通过复核。"


def _payload(project, plan, source, atoms, position):
    if type(position) is not int or not 1 <= position <= len(TARGETS):
        raise ValueError("扭转扫描的点号须为 1 至 12 的整数。")
    # Reject selection of a nominally good point from an infeasible scan.
    point = torsion_frames(project, plan, source, atoms)[position - 1]
    return point["input_json"].encode()


def _check(ok):
    if not ok:
        raise ValueError(_INVALID)


def _transcript(payload, log, result, position):
    """Allow buffered native output before or after the worker's final two lines."""
    energy = result["energy_eh"]
    lines = log.splitlines()
    _check(
        lines[:4]
        == [
            json.dumps(result["versions"]).encode(),
            f"torsion_point={position} input_sha256={sha256(payload).hexdigest()}".encode(),
            b"GFN2-xTB / gas / single point",
            f"atoms={result['atom_count']} charge=0 uhf=0 positions=bohr".encode(),
        ]
    )
    markers = [
        f"GFN2-xTB energy (Eh) = {energy:.16g}".encode(),
        f"torsion_result_sha256={result['raw_sha256']}".encode(),
    ]
    body = [row.strip() for row in lines[4:] if row.strip()]
    _check([line for line in body if line in markers] == markers)
    table = [line for line in body if line not in markers]
    cycles = result["scf_steps"]
    _check(
        len(table) == cycles + 5
        and table[0] == table[2] == table[-2] == b"-" * 60
        and table[1].split() == b"cycle total energy energy error density error".split()
        and re.fullmatch(rb"total:\s+\d+\.\d+\s+sec", table[-1])
    )
    previous = None
    for i, row in enumerate(table[3:-2], 1):
        index, current, delta, residual = row.split()
        value, change, density = map(float, (current, delta, residual))
        _check(
            index == str(i).encode()
            and density >= 0
            and math.isfinite(density)
            and math.isfinite(change)
        )
        if previous is not None:
            _check(math.isclose(value - previous, change, abs_tol=1.1e-11, rel_tol=1e-6))
        previous = value
    # Loose sanity bounds for a supposedly converged transcript, in addition
    # to the native convergence check made by tblite itself.
    _check(abs(previous - energy) < 1e-10 and abs(change) <= 1e-6 and density <= 1e-4)


def _verify(payload, position, files):
    _check(
        type(files) is dict
        and files.keys() == {"result.json", "output.log"}
        and all(type(raw) is bytes and 0 < len(raw) <= 256 * 1024 for raw in files.values())
    )
    raw, log = files["result.json"], files["output.log"]
    _check(
        log.endswith(b"\n")
        and log.isascii()
        and raw == (json.dumps(json.loads(raw), indent=2, allow_nan=False) + "\n").encode()
    )
    # Shared checks include the exact input hash, tblite version, convergence flag,
    # gradients, orbital occupations and molecular charge conservation.
    result = _xtb.result(payload, raw, log)
    _check(
        result["status"] == "success"
        and type(result["energy_eh"]) is float
        and -10000 < result["energy_eh"] < 0
        and all(
            abs(math.fsum(column)) < 1e-6 for column in zip(*result["gradient_eh_bohr"], strict=True)
        )
    )
    _transcript(payload, log, result, position)
    return {
        "status": "success",
        "energy_eh": result["energy_eh"],
        "xtb_version": result["versions"]["tblite"],
        "message": "GFN2-xTB 气相固定几何单点收敛。",
    }


def verify_torsion_point(project, plan, source, atoms, position, files) -> dict:
    """Reconstruct the exact input and check both original byte records, without tblite."""
    payload = _payload(project, plan, source, atoms, position)
    try:
        return _verify(payload, position, files)
    except _ERRORS:
        raise ValueError(_INVALID) from None


def run_torsion_point(
    project, plan, source, atoms, position, *, timeout=60, cancelled=None
) -> dict[str, bytes]:
    """One approved point. The host manages the shared deadline and saves earlier points."""
    if (
        type(timeout) is not int
        or not 1 <= timeout <= 60
        or (cancelled is not None and not callable(cancelled))
    ):
        raise ValueError("每个扭转点须给定 1–60 秒整数时限及有效取消检测。")
    deadline = time.monotonic() + timeout

    def stopped():
        flag = cancelled() if cancelled is not None else False
        if type(flag) is not bool:
            raise RuntimeError("取消状态无效，未采纳本点数值。")
        return flag

    def checkpoint():
        if stopped():
            raise RuntimeError("扭转扫描已取消，未采纳本点数值。")
        if time.monotonic() >= deadline:
            raise RuntimeError("扭转点计算超时，未采纳本点数值。")

    checkpoint()
    payload = _payload(project, plan, source, atoms, position)
    checkpoint()
    exe = _process.executable("xtb")
    try:
        with TemporaryDirectory(prefix="mw-torsion-") as temp:
            work = Path(temp)
            (work / "job.json").write_bytes(payload)
            log, _, failure = _process.execute("xtb", exe, work, deadline, cancelled=stopped)
            if failure:
                raise RuntimeError(failure)
            checkpoint()
            files = {"result.json": _run._worker_output(work), "output.log": log}
            _verify(payload, position, files)
    except (*_ERRORS, OSError, subprocess.SubprocessError):
        raise RuntimeError("扭转点未获得可复核的完整记录，未采纳本点数值。") from None
    checkpoint()
    return files
