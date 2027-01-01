"""Construct an isolated, bounded CI-NEB calculation and replay its complete log."""

import json
import math
import re
import time
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

from . import path_geometry as geom
from .assistant._protocol import decode
from .compute import _neb, _process, _xtb
from .compute._common import EH_KJ, MAX_LOG
from .ensemble._measurements import _series

FAILURES = {
    "endpoint_a": "起点 A 的最大原子力 ≥ 0.002 eV/Å。请先做气相精细 GFN2-xTB 松弛并核实末态，再重新准备。",
    "endpoint_b": "终点 B 的最大原子力 ≥ 0.002 eV/Å。请先做气相精细 GFN2-xTB 松弛并核实末态，再重新准备。",
    "scc": "电荷自洽计算未收敛，请检查端点和旋向再试。",
    "electronic": "电子计算或占据核对失败，请检查电子态和构型。",
    "geometry": "路径优化中出现高风险几何，请检查对应关系、旋向和图像数。",
    "degenerate": "相邻图像过近、近共线或切线退化，请检查编号与旋向，避免等价端点。",
    "stalled": "优化步长已过小，请调整初值、旋向或图像数。",
}
INVALID = "未能完整复算各步坐标、能量和带力，结果不可用。请重新准备并检查本机环境。"


def build(seed):
    n, m = seed["atoms_count"], seed["images"]
    if not seed["ready"] or any(f["risks"] for f in seed["frames"]):
        raise ValueError("路径含高风险帧，请先检查原子对应、旋向和近接提示。")
    if not 4 <= n <= 12 or m not in (5, 7, 9):
        raise ValueError("本机能量路径限 4–12 个原子、5/7/9 帧，可继续使用原几何工具。")
    atoms = seed["a"]["atoms"]
    elements = [a["element"] for a in atoms]
    if any(e not in {"C", "H", "N", "O", "F"} for e in elements):
        raise ValueError("仅限 C、H、N、O、F 组成的普通气相中性闭壳层分子。")
    positions = [geom._points(f["atoms"]) for f in seed["frames"]]
    sites = list(zip(elements, positions[0].tolist(), strict=True))
    job = _xtb.settings({"systems": [{"charge": 0, "multiplicity": 1}]}, {"s1": (sites, 0, 1, [])})
    neighbors = geom._graph(elements, seed["bonds"])
    pairs, _ = geom.guards(elements, positions[0], positions[-1], neighbors, seed["radii_angstrom"])
    job.pop("positions_angstrom")
    job.update(
        task="ci-neb",
        config=_neb.config(m, n),
        accuracy=0.0001,
        path_angstrom=[p.tolist() for p in positions],
        neighbors=[sorted(v) for v in neighbors.values()],
        pairs=[list(row) for row in pairs],
    )
    try:
        probe = _neb.Band(job)
        # The seed sampler permits tiny displacements for geometric inspection;
        # optimization additionally needs resolvable neighbouring directions.
        _neb.forces(probe.x, probe.e, probe.true)
    except _neb.Stop as exc:
        raise ValueError(FAILURES[str(exc)]) from None
    return job


def encode_job(job):
    return json.dumps(job, allow_nan=False, sort_keys=True, separators=(",", ":")).encode()


class Failed(RuntimeError):
    """Displayable failure, never a worker-supplied string."""


def _require(ok):
    if not ok:
        raise Failed(INVALID)


def _array(values, shape):
    flat = (v for row in values for v in row) if len(shape) == 2 else values
    _require(all(type(v) is float for v in flat))
    arr = np.asarray(values)
    _require(
        arr.shape == shape and arr.dtype.kind == "f" and np.isfinite(arr).all() and abs(arr).max() < 1e8
    )
    return arr


def _accept(band, job, i, row):
    _require(
        set(row)
        == {
            "event",
            "step",
            "index",
            "positions_angstrom",
            "energy_eh",
            "gradient_eh_bohr",
            "atomic_charges_e",
            "orbital_occupations_e",
        }
    )
    _require(type(row["step"]) is int and row["step"] == band.step)
    _require(type(row["index"]) is int and row["index"] == i + 1)
    n = len(job["numbers"])
    x = _array(row["positions_angstrom"], (n, 3))
    charges = _array(row["atomic_charges_e"], (n,))
    occ = _array(row["orbital_occupations_e"], (job["spatial_orbitals"],))
    _require(abs(math.fsum(charges)) <= 1e-5 and np.all((occ >= -1e-8) & (occ <= 2 + 1e-8)))
    _require(abs(math.fsum(occ) - job["valence_electrons"]) <= 1e-5)
    energy = row["energy_eh"]
    _require(type(energy) is float and abs(energy) < 1e8)
    # Use the actual evaluated position after checking the proposed FIRE displacement.
    # This avoids accumulating SVD roundoff across different BLAS implementations.
    if band.step:
        _require(np.max(abs(x - band.x[i])) <= 1e-9)
        band.x[i] = x
    else:
        _require(np.array_equal(x, band.x[i]))
    band.point(i, energy, _array(row["gradient_eh_bohr"], (n, 3)))


def _frames(job, seed, band):
    angles = _series(band.x, seed["atoms"]) if seed["atoms"] else [None] * len(band.x)
    out = []
    for i, (x, energy, force) in enumerate(zip(band.x, band.e, band.true, strict=True)):
        inside = 0 < i < len(band.x) - 1
        out.append(
            {
                "index": i + 1,
                "atoms": geom._atoms(job["elements"], x),
                "dihedral_deg": angles[i],
                "energy_eh": float(energy),
                "relative_a_kj_mol": float((energy - band.e[0]) * EH_KJ),
                "relative_b_kj_mol": float((energy - band.e[-1]) * EH_KJ),
                "true_max_ev_angstrom": _neb.maximum(force),
                "band_max_ev_angstrom": _neb.maximum(band.band[i - 1]) if inside else None,
                "gradient_eh_bohr": band.g[i].tolist(),
                "true_force_ev_angstrom": force.tolist(),
                "tangent": band.units[i - 1].tolist() if inside else None,
                "band_force_ev_angstrom": band.band[i - 1].tolist() if inside else None,
            }
        )
    return out


def _outcome(band, frames, final):
    peak = final["peak_index"]
    peaks = [i + 1 for i in range(1, len(band.e) - 1) if band.e[i - 1] < band.e[i] > band.e[i + 1]]
    complete = band.reason == "converged"
    warnings = []
    if not complete:
        warnings.append("已达优化上限，带力或爬山图像真实力未收敛。只展示末次完整采样，不报势垒。")
    if len(peaks) > 1:
        warnings.append("存在多个内峰。只比较最高内点相对两端的能量，需另查各段与其他峰。")
    top = frames[peak - 1]
    resolved = (
        peak in peaks
        and top["relative_a_kj_mol"] > 0
        and top["relative_b_kj_mol"] > 0
        and np.sum(np.isclose(band.e, band.e[peak - 1], rtol=0, atol=1e-10)) == 1
    )
    if not resolved:
        warnings.append("未分辨出唯一高于两端的最高内峰，请核实路径、端点与图像密度。本次不报势垒。")
    return {
        "converged": complete,
        "reason": band.reason,
        "peaks": peaks,
        "warnings": warnings,
        "forward_kj_mol": top["relative_a_kj_mol"] if complete and resolved else None,
        "reverse_kj_mol": top["relative_b_kj_mol"] if complete and resolved else None,
    }


def _step(row, expected):
    _require(set(row) == {"event", *expected})
    for k, v in expected.items():
        _require(type(row[k]) is type(v))
        if k == "max_force_ev_angstrom":
            _require(math.isclose(v, row[k], rel_tol=1e-8, abs_tol=1e-9))
        else:
            _require(v == row[k])


def _replay(job, seed, raw, stop):
    data = encode_job(job)
    digest = sha256(data)
    _require(raw.count(b"\n") <= job["config"]["max_evaluations"] + job["config"]["max_steps"] + 3)
    lines = iter(raw.splitlines())

    def read(event):
        line = next(lines)
        _require(0 < len(line) < 32768)
        row = decode(line.decode())
        _require(row["event"] == event)
        if event != "end":
            digest.update(encode_job(row))
        return row

    start = read("start")
    versions = start["versions"]
    _require(
        set(start) == {"event", "input_sha256", "versions"}
        and start["input_sha256"] == sha256(data).hexdigest()
    )
    _require(set(versions) == {"python", "numpy", "tblite"} and versions["tblite"] == _xtb.VERSION)
    _require(all(re.fullmatch(r"\d{1,3}\.\d{1,3}\.\d{1,3}", v) for v in versions.values()))
    band = _neb.Band(job)
    m = len(band.x)
    for i in (0, m - 1):
        _accept(band, job, i, read("point"))
    initial = None
    trace = []
    while True:
        if stop():
            raise Failed("本次运行已取消或超时。")
        for i in range(1, m - 1):
            _accept(band, job, i, read("point"))
        if band.step:
            band.guard()  # Check the recorded geometry as well as the computed trial.
        step = band.resolve()
        _step(read("step"), step)
        trace.append(step)
        if band.step == 0:
            initial = _frames(job, seed, band)
        if band.reason:
            break
        band.advance()
    end = read("end")
    _require(
        next(lines, None) is None
        and end == {"event": "end", "reason": band.reason, "evidence_sha256": digest.hexdigest()}
    )
    frames = _frames(job, seed, band)
    result = _outcome(band, frames, step)
    result.update(
        config=job["config"],
        versions=versions,
        steps=band.step,
        evaluations=band.evaluations,
        initial=initial,
        frames=frames,
        peak_index=step["peak_index"],
        climb_index=step["climb_index"],
        max_force_ev_angstrom=step["max_force_ev_angstrom"],
        ci_start_step=band.switch_at,
        ordinary_max_ev_angstrom=band.ordinary_max,
        input_sha256=sha256(data).hexdigest(),
        log_sha256=sha256(raw).hexdigest(),
        eh_kj_mol=EH_KJ,
        limits=[
            "固定两端，所有内点按原子序号对应。离散图像编号不代表时间或等长距离。",
            "气相 GFN2-xTB 近似电子能。300 K 仅用于电子占据展宽，不含零点能、热力学校正或溶剂。",
            "端点力小不证明极小值。最高内点还需曲率与连接核对，不能据此确认过渡态、唯一机理、自由能或速率。",
        ],
    )
    return result, trace


def replay(job, seed, raw, stop):
    try:
        _require(isinstance(raw, bytes) and 0 < len(raw) <= MAX_LOG and raw.endswith(b"\n"))
        end = decode(raw[raw.rfind(b"\n", 0, -1) + 1 :].decode())
        if end["event"] == "end" and end["reason"] in FAILURES:
            message = FAILURES[end["reason"]]
            if end["reason"] in ("endpoint_a", "endpoint_b"):
                value = end["endpoint_force_ev_angstrom"]
                _require(type(value) is float and math.isfinite(value) and value >= _neb.ENDPOINT)
                message += f" 本次测得 {value:.7g} eV/Å。"
            raise Failed(message)
        return _replay(job, seed, raw, stop)
    except (
        StopIteration,
        KeyError,
        IndexError,
        TypeError,
        ValueError,
        RecursionError,
        _neb.Stop,
        np.linalg.LinAlgError,
        ArithmeticError,
    ):
        raise Failed(INVALID) from None


def run(job, seed, exe, progress, cancelled):
    deadline = time.monotonic() + job["config"]["timeout_s"]
    with TemporaryDirectory(prefix="mw-path-") as folder:
        work = Path(folder)
        data = encode_job(job)
        (work / "job.json").write_bytes(data)
        stdout = work / "stdout.txt"

        def observe():
            if cancelled():
                return True
            # Read only a bounded tail. This is progress, not accepted evidence.
            if stdout.is_file() and not stdout.is_symlink():
                with stdout.open("rb") as src:
                    src.seek(max(0, stdout.stat().st_size - 65536))
                    tail = src.read(65536)
                for line in reversed(tail.split(b"\n")[:-1]):
                    if line.startswith(b'{"event":"step",'):
                        row = decode(line.decode())
                        if (
                            row["phase"] in ("neb", "ci")
                            and type(row["step"]) is int
                            and 0 <= row["step"] <= _neb.STEPS
                            and type(row["evaluations"]) is int
                            and 0 <= row["evaluations"] <= job["config"]["max_evaluations"]
                            and type(row["max_force_ev_angstrom"]) is float
                            and 0 <= row["max_force_ev_angstrom"] < 1e12
                        ):
                            progress(
                                {
                                    k: row[k]
                                    for k in ("phase", "step", "evaluations", "max_force_ev_angstrom")
                                }
                            )
                        break
            return False

        raw, diag, failure = _process.execute("xtb-neb", exe, work, deadline, cancelled=observe)
        if failure:
            raise Failed(failure)
        _require(not diag and _process._capture(work / "job.json", len(data)) == data)
    progress({"phase": "audit"})
    result, trace = replay(job, seed, raw, lambda: cancelled() or time.monotonic() >= deadline)
    return result, trace, raw
