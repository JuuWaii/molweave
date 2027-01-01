"""Read one unordered set of three MW126 standard outputs, never execute them."""

from __future__ import annotations

import re
from hashlib import sha256

from . import _g09_exchange as exchange
from . import _g09_print as printed
from ._conformer_worker import Z

MAX_LOG = 2 * 1024**2
_INVALID = "请只选本次交接的三份完整 Gaussian 09 单作业标准输出。"
_SYNTHETIC = b"SYNTHETIC TEST ONLY"
_ENERGY = r"-\d{1,5}\.\d{8,16}"
_CONFLICT = "检测到额外作业、混用题行或与单点控制冲突的记录。"


def _check(test, message=_INVALID):
    if not test:
        raise printed.Invalid(message)


def _one_log(lines, job, cycles):
    """Additional exclusions for the single-path format, including extra partial jobs."""
    # Check the whole output against the parsed SCF block. A second fragment
    # can otherwise sit before the first threshold or after SCF Done.
    tags = (
        (r"Entering\s+Gaussian\s+System", 1),
        (r"MW\d{3}-", 1),
        (r"Symbolic\s+Z-matrix:", 1),
        (r"Symmetry\s+turned\s+off\s+by\s+external\s+request\.", 1),
        (r"\d+\s+basis\s+functions,\s+\d+\s+primitive\s+gaussians", 1),
        (r"\d+\s+alpha\s+electrons", 1),
        (r"Requested\s+convergence\s+on\b", 3),
        (r"Cycle\s+\d+\s+Pass\b", cycles),
        (r"RMSDP\s*=", cycles),
        (r"(?:NFock\s*=|Convg\s*=)", 1),
    )
    for tag, count in tags:
        pattern = re.compile(tag, re.IGNORECASE)
        _check(sum(bool(pattern.match(line)) for line in lines) == count, _CONFLICT)
    for line in lines:
        _check(
            not re.match(
                r"(?:--+\s*Link|Symmetry\s+turned\s+on|External\s+calculation)", line, re.IGNORECASE
            ),
            _CONFLICT,
        )
        for key, number in (("NBasis", job["basis_functions"]), ("NAtoms", len(job["atomic_numbers"]))):
            if re.match(rf"{key}\s*=", line, re.IGNORECASE):
                _check(re.match(rf"{key}=\s*{number}(?:\s|$)", line), "原子数或基函数数目有冲突。")
    done = next(i for i, line in enumerate(lines) if line.startswith("SCF Done:"))
    # Keep the decimal digits of this printout. Export no arbitrary log lines.
    energy = lines[done].split("=", 1)[1].split()[0].replace("D", "E").replace("d", "E")
    _check(re.fullmatch(_ENERGY, energy), "SCF Done 能量须以足够精度的负十进制 Eh 打印。")
    return energy, done + 1


def _point(raw, jobs, seen):
    _check(type(raw) is bytes and 0 < len(raw) <= MAX_LOG, "每份日志须为 1 字节至 2 MiB。")
    try:
        raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise printed.Invalid("请用原始 ASCII 或 UTF-8 文本，保留标准输出的列与换行。") from None
    envelope, title, revision = printed.envelope(raw, exchange.ROUTE, path=True)
    _check(title in jobs, "MW126 题行不属于这份原包。请核对原包与导出输入。")
    _check(title not in seen, "重复的 MW126 题行。A、峰帧、B 各需一份日志。")
    job, frame = jobs[title]
    observation = printed.parse(envelope, job, frame, revision)
    digits, line = _one_log(envelope[0], job, observation["cycles"])
    # Reuse the strict trace, coordinate and archive reconciliation for representatives.
    # Its position field is the canonical role, never the client's file order.
    observations = dict(
        observation, revision=revision, log_sha256=sha256(raw).hexdigest(), log_index=job["position"]
    )
    checked = exchange._row(job, frame, observations)
    _check(float(digits) == checked["energy_eh"])
    marker = _SYNTHETIC in raw.upper() or "SYNTHETIC" in envelope[3][0]
    data = dict(
        observations,
        max_error_angstrom=checked["max_error_angstrom"],
        energy_printed_eh=digits,
        scf_line=line,
        title_line=envelope[1] + 1,
        orientation_line=envelope[0].index("Input orientation:") + 1,
        archive_line=envelope[2] + 1,
    )
    return title, data, envelope[4], marker


def _jobs(inputs, electrons):
    jobs = {}
    numbers = None
    for i, (frame, xyz, title, gjf) in enumerate(inputs, 1):
        geometry = xyz.decode("ascii")
        current = [Z[line.split()[0]] for line in geometry.splitlines()[2:]]
        _check(
            4 <= len(current) <= 32
            and sum(current) == electrons
            and electrons % 2 == 0
            and (numbers is None or current == numbers)
            and frame["frame"] == i - 1
        )
        numbers = current
        job = dict(
            position=i,
            title=title,
            route=exchange.ROUTE,
            xyz_sha256=sha256(xyz).hexdigest(),
            gjf_sha256=sha256(gjf).hexdigest(),
            **exchange.protocol(numbers),
        )
        jobs[title] = job, {"xyz": geometry}
    _check(len(jobs) == len({job["xyz_sha256"] for job, _ in jobs.values()}) == 3)
    return jobs


def read(inputs, logs, electrons):
    """Match only trusted, regenerated jobs. All error strings are fixed by this module."""
    _check(len(logs) == 3)
    jobs = _jobs(inputs, electrons)
    seen = {}
    version = synthetic = None
    for index, raw in enumerate(logs, 1):
        try:
            title, data, banner, marker = _point(raw, jobs, seen)
            _check(version in (None, banner), "三份日志的 Gaussian 09 版本标识或修订号不同。")
            _check(synthetic in (None, marker), "不能混合格式测试数据和其他记录。")
            version, synthetic = banner, marker
            seen[title] = dict(data, log_index=index)
        except printed.Invalid as exc:
            why = str(exc).replace("原代表", "原构型")
            raise printed.Invalid(f"第 {index} 份日志未通过核对。{why}") from None
        except exchange._EXCEPTIONS:
            raise printed.Invalid(f"第 {index} 份日志缺少有效的题行、几何、迭代或归档记录。") from None
    rows = [dict(job, **seen[title]) for title, (job, _) in jobs.items()]
    _check(len({r["log_sha256"] for r in rows}) == 3)
    return rows, synthetic


def replay(inputs, records, electrons):
    """Audit saved measurements only. No claim to have reread the original log.

    Rebuild the writer's row in its original order. No user-controlled labels,
    input fields or warnings are copied. The caller compares all member hashes.
    """
    jobs = _jobs(inputs, electrons)
    rows = []
    observations = (
        "orientation_angstrom",
        "archive_energy_eh",
        "archive_rmsd",
        "energy_eh",
        "cycles",
        "iterations",
        "conv",
        "revision",
        "log_sha256",
    )
    for (job, frame), saved in zip(jobs.values(), records, strict=True):
        data = {k: saved[k] for k in observations}
        data["log_index"] = job["position"]  # deliberately absent from the receipt
        checked = exchange._row(job, frame, data)
        _check(all(abs(value) <= 1e20 for step in data["iterations"] for value in step[1:]))
        digits = saved["energy_printed_eh"]
        _check(re.fullmatch(_ENERGY, digits) and float(digits) == checked["energy_eh"])
        title, orientation, done, archive = lines = [
            saved[k + "_line"] for k in ("title", "orientation", "scf", "archive")
        ]
        n = len(job["atomic_numbers"])
        _check(all(type(i) is int and 1 <= i <= 50000 for i in lines))
        # Banner + route + title, symbolic and Input tables, basis and electron
        # counts, three thresholds, one full trace per cycle, Conv and archive.
        _check(
            title >= 6
            and orientation >= title + n + 5
            and done >= orientation + n + 13 + 3 * data["cycles"]
            and done + 2 <= archive <= 49999
        )
        rows.append(
            dict(
                job,
                **data,
                max_error_angstrom=checked["max_error_angstrom"],
                energy_printed_eh=digits,
                scf_line=done,
                title_line=title,
                orientation_line=orientation,
                archive_line=archive,
            )
        )
    _check(len({r["revision"] for r in rows}) == 1 and len({r["log_sha256"] for r in rows}) == 3)
    return rows
