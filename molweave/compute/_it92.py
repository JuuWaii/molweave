"""Optional, single-use external form factors. Never import Gemmi in the service."""

import json
import os
import struct
import time
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from ..storage import Conflict
from ..visual.formats import NUMBERS
from . import _process
from ._it92_worker import VERSION, encode

ENV = "MOLWEAVE_GEMMI_PYTHON"
TIMEOUT = 15
MAX_OUTPUT = 3 * 1024**2


def target():
    try:
        exe = _process.configured_executable(os.environ.get(ENV, ""))
        if exe:
            st = exe.stat()
            return (str(exe), st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns)
    except (OSError, ValueError):
        pass
    return None


def capability(elements, path):
    if any(NUMBERS[e] > 98 for e in elements):
        return False, "该晶胞含无中性 IT92 参数的元素，仅可使用几何结果。"
    if not path:
        return (
            False,
            f"几何计算可直接使用。计算结构因子需管理员设置 {ENV}，指向安装 Gemmi {VERSION} 的本机独立 Python。",
        )
    return (
        True,
        f"已配置本机 Python。仅在确认后启动一次并核对 Gemmi {VERSION}，只求中性原子 IT92 形状因子。",
    )


def request(data, run_id):
    values = sorted({r["s2"] for r in data["reflections"]})
    return {
        "elements": data["elements"],
        "s2": values,
        "input_sha256": data["input_sha256"],
        "run_id": run_id,
    }


def calculate(job, expected):
    if not expected or target() != expected:
        raise Conflict("本机 Gemmi 配置已变更，请重新预览。")
    deadline = time.monotonic() + TIMEOUT
    try:
        with TemporaryDirectory(prefix="mw-it92-") as dirname:
            path = Path(dirname)
            (path / "job.json").write_bytes(encode(job))
            output, _, error = _process.execute("gemmi-it92", Path(expected[0]), path, deadline)
            if error:
                raise Conflict(error)
            if time.monotonic() >= deadline:
                raise Conflict("本机 Gemmi 已超时。可缩小角度窗口再试。")
            return output
    except (RuntimeError, OSError):
        raise Conflict("Gemmi 未完成。请核对独立 Python、目录权限和安装。") from None


def verify(job, raw):
    """Check the exact worker payload, preserving the original single-precision factors."""
    if not 0 < len(raw) <= MAX_OUTPUT:
        raise ValueError
    record = json.loads(raw)
    values = record["f0"]
    if type(values) is not list or raw != encode(
        {"gemmi_version": VERSION, "job_sha256": sha256(encode(job)).hexdigest(), "f0": values}
    ):
        raise ValueError
    result = {}
    for q, row in zip(job["s2"], values, strict=True):
        if type(row) is not list:
            raise ValueError
        for element, f in zip(job["elements"], row, strict=True):
            if (
                type(f) is not float
                or not 0 < f <= NUMBERS[element] + 0.1
                or struct.unpack("<f", struct.pack("<f", f))[0] != f
            ):
                raise ValueError
        result[q] = row
    return result
