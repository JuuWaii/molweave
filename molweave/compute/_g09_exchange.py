"""Offline exchange of one ordered set of audited RDKit representatives. No subprocesses."""

import json
import math
import re
from hashlib import sha256

from . import _g09_print
from ._conformer import conformer_pbe0_input
from ._conformer_worker import Z

ROUTE = "#P SP PBE1PBE/6-31G(d,p) SCF=Tight Int=UltraFine NoSymm 5D"
_VIEW = b"""# VMD: load the adjacent trajectory only. Bonds are guesses. Frame indices start at 0.
set mw_xyz [file join [file dirname [info script]] representatives.xyz]
if {![file isfile $mw_xyz] || [file type $mw_xyz] ne "file"} {error "Missing representatives.xyz"}
set mw_id [mol new $mw_xyz type xyz waitfor all]
mol modcolor 0 $mw_id Element
mol modstyle 0 $mw_id CPK 0.28 0.12 24 18
molinfo $mw_id set frame 0
display resetview
unset mw_id mw_xyz
"""
PATH_VIEW = _VIEW.replace(b"representatives.xyz", b"path.xyz")
_INVALID = "请从同一条已校验的 RDKit 记录中按顺序选择 1–4 个不同的代表。"
_BAD = "原始代表、输入或 Gaussian 09 核验记录不一致。"
_EXCEPTIONS = (
    ValueError,
    TypeError,
    KeyError,
    AttributeError,
    ArithmeticError,
    IndexError,
    RecursionError,
)


def _check(ok, reason=_BAD):
    if not ok:
        raise _g09_print.Invalid(reason)


def _hash(raw):
    return sha256(raw).hexdigest()


def _canonical(obj):
    return json.dumps(obj, sort_keys=True, allow_nan=False, separators=(",", ":")).encode()


def single_point(xyz, title):
    """Fixed gas-phase route for internally serialized, verified XYZ only."""
    if not re.fullmatch(r"[A-Za-z0-9-]{1,72}", title):
        raise ValueError("单点任务的身份标记不符。")
    coords = xyz.split(b"\n", 2)[2]
    return f"{ROUTE}\n\n{title}\n\n0 1\n".encode("ascii") + coords + b"\n"


def protocol(numbers):
    """Fixed neutral singlet SP checks common to conformers and pathway inputs."""
    electrons = sum(numbers)
    heavy = sum(z != 1 for z in numbers)
    return {
        "charge": 0,
        "multiplicity": 1,
        "orientation": "Input",
        "unit": "Angstrom",
        "method": "RPBE1PBE",
        "basis": "6-31G(d,p)",
        "polarization": "5D",
        "symmetry": False,
        "basis_functions": 14 * heavy + 5 * (len(numbers) - heavy),
        "grid": "UltraFine",
        "scf": "Tight",
        "alpha": electrons // 2,
        "beta": electrons // 2,
        "atomic_numbers": numbers,
        "energy_unit": "Eh",
        "termination": "normal",
    }


def _prepare(project, plan, frames, batch_id):
    _check(type(batch_id) is str and re.fullmatch("[0-9a-f]{24}", batch_id), _INVALID)
    _check(type(frames) is list and 1 <= len(frames) <= 4, _INVALID)
    jobs, files, titles = [], {}, []
    for index, f in enumerate(frames, 1):
        # Share only the original graph, source and XYZ eligibility checks of 0.33.
        # Never use PySCF's settings, basis or results to construct a Gaussian job.
        data = json.loads(conformer_pbe0_input(project, plan, f))
        _check(data["position"] == index, _INVALID)
        title = f"MW034-{batch_id}-{index:02}-{data['xyz_sha256'][:20]}"
        titles.append(title)
        xyz = f["xyz"].encode("ascii")
        gjf = single_point(xyz, title)
        prefix = f"frames/{index:02}/"
        files[prefix + "geometry.xyz"] = xyz
        files[prefix + "single.gjf"] = gjf
        identity = {
            key: data[key]
            for key in (
                "position",
                "rank",
                "rdkit_id",
                "source_run_id",
                "source_digest",
                "xyz_sha256",
                "rdkit_version",
                "electrons",
            )
        }
        atoms = data["atoms"]
        _check(data["electrons"] == sum(Z[e] for e, _ in atoms))
        _check(data["heavy_atom_count"] == sum(e != "H" for e, _ in atoms))
        jobs.append(
            dict(
                identity,
                schema="molweave.conformer-g09.v1",
                batch_id=batch_id,
                title=title,
                route=ROUTE,
                gjf_sha256=_hash(gjf),
                **protocol([Z[e] for e, _ in atoms]),
            )
        )
    for key in ("source_run_id", "source_digest"):
        _check(len({j[key] for j in jobs}) == 1, _INVALID)
    for key in ("rank", "rdkit_id", "xyz_sha256"):
        _check(len({j[key] for j in jobs}) == len(frames), _INVALID)
    _check(len({f["xyz"].split("\n", 2)[2] for f in frames}) == len(frames), _INVALID)
    files["representatives.xyz"] = b"".join(f["xyz"].encode("ascii") for f in frames)
    files["view.tcl"] = _VIEW
    return {"route": ROUTE, "titles": titles, "files": files}, jobs


def gaussian_conformer_inputs(project, plan, frames, *, batch_id: str) -> dict:
    """Build the exact SP inputs and VMD trajectory. No preview ticket or project writes here."""
    return _prepare(project, plan, frames, batch_id)[0]


def _number(n):
    return type(n) is float and math.isfinite(n)


def _row(job, frame, data):
    """Reconcile only typed observations against the regenerated input, even on replay."""
    _check(type(data) is dict)
    index, digest = data["log_index"], data["log_sha256"]
    _check(type(index) is int and 1 <= index <= 4 and re.fullmatch("[0-9a-f]{64}", digest))
    revision = data["revision"]
    _check(re.fullmatch(_g09_print.REVISION, revision))
    points = data["orientation_angstrom"]
    lines = frame["xyz"].splitlines()[2:]
    _check(type(points) is list and len(points) == len(lines))
    error = 0.0
    for point, line in zip(points, lines, strict=True):
        _check(type(point) is list and len(point) == 3)
        for value, coord in zip(point, line.split()[1:], strict=True):
            _check(_number(value) and round(value, 6) == value)
            error = max(error, abs(value - float(coord)))
    _check(error <= 5.00001e-7, "Input orientation 的坐标与原代表不符，请核对顺序、方向和 Å 单位。")
    energy, cycles = data["energy_eh"], data["cycles"]
    trace = data["iterations"]
    _check(type(cycles) is int and 1 <= cycles <= 128 and type(trace) is list and len(trace) == cycles)
    for i, step in enumerate(trace, 1):
        _check(
            type(step) is list
            and len(step) == 4
            and type(step[0]) is int
            and step[0] == i
            and all(map(_number, step[1:]))
            and 0 <= step[2] <= step[3]
        )
    _, last, rms, peak = trace[-1]
    conv, archive, archive_rms = (data[k] for k in ("conv", "archive_energy_eh", "archive_rmsd"))
    _check(
        all(map(_number, (energy, conv, archive, archive_rms)))
        and -10000 < energy < 0
        and (cycles == 1 or abs(last - trace[-2][1]) <= 1.000002e-6)
        and abs(last - energy) <= 5.01e-9
        and abs(archive - energy) <= 5.1e-8
        and 0 <= rms <= 1e-8
        and rms <= peak <= 1e-6
        and 0 <= conv <= 1e-8
        and 0 <= archive_rms <= 1e-8
        and math.isclose(rms, archive_rms, rel_tol=0.006, abs_tol=1e-15)
        and math.isclose(rms, conv, rel_tol=0.055, abs_tol=1e-15),
        "SCF 迭代、收敛阈值或归档能量不一致。",
    )
    fields = dict(
        job,
        log_index=index,
        log_sha256=digest,
        revision=revision,
        orientation_angstrom=points,
        max_error_angstrom=error,
        energy_eh=energy,
        cycles=cycles,
        iterations=trace,
        iteration_columns=["cycle", "energy_eh", "rms_dp", "max_dp"],
        tight_rms=1e-8,
        tight_max=1e-6,
        tight_energy_eh=1e-6,
        max_cycles=128,
        conv=conv,
        archive_energy_eh=archive,
        archive_rmsd=archive_rms,
    )
    evidence = dict(fields, evidence_sha256=_hash(_canonical(fields)))
    return {
        "position": job["position"],
        "log_index": index,
        "log_sha256": digest,
        "gaussian_version": "Gaussian 09 Rev. " + revision,
        "energy_eh": energy,
        "cycles": cycles,
        "max_error_angstrom": error,
        "evidence": evidence,
    }


def _batch(rows):
    _check(sorted(row["log_index"] for row in rows) == list(range(1, len(rows) + 1)))
    _check(len({row["log_sha256"] for row in rows}) == len(rows))
    _check(
        len({row["gaussian_version"] for row in rows}) == 1, "同批日志的 Gaussian 09 修订版本不一致。"
    )
    return rows


def check_gaussian_conformers(project, plan, frames, logs, *, batch_id: str) -> list[dict]:
    """Parse a complete unordered batch. Never include filenames or arbitrary log text."""
    inputs, jobs = _prepare(project, plan, frames, batch_id)
    _check(
        type(logs) is list and len(logs) == len(jobs), "每个所选代表需要且仅需一份 Gaussian 09 日志。"
    )
    rows = {}
    for index, raw in enumerate(logs, 1):
        try:
            lines, title, revision = _g09_print.envelope(raw, ROUTE)
            _check(title in inputs["titles"], "题行不属于本批次，请核对代表选择次序及几何。")
            pos = inputs["titles"].index(title)
            _check(pos not in rows, "同一代表出现多份日志，请逐帧核对题行。")
            observations = _g09_print.parse(lines, jobs[pos], frames[pos], revision)
            rows[pos] = _row(
                jobs[pos],
                frames[pos],
                dict(
                    observations,
                    revision=revision,
                    log_index=index,
                    log_sha256=_hash(raw),
                ),
            )
        except _g09_print.Invalid as exc:
            raise ValueError(f"第 {index} 份日志未通过核验。{exc}") from None
        except _EXCEPTIONS:
            raise ValueError(
                f"第 {index} 份日志未通过核验。身份、几何或能量证据不完整或互相矛盾。"
            ) from None
    return _batch([rows[i] for i in range(len(jobs))])


def verify_gaussian_conformers(project, plan, frames, evidence, *, batch_id: str) -> list[dict]:
    """No raw logs required. Check selected fields, hashes and ordering, not authorship."""
    _, jobs = _prepare(project, plan, frames, batch_id)
    _check(type(evidence) is list and len(evidence) == len(jobs))
    rows = []
    try:
        for job, frame, item in zip(jobs, frames, evidence, strict=True):
            row = _row(job, frame, item)
            _check(_canonical(item) == _canonical(row["evidence"]))
            rows.append(row)
    except _EXCEPTIONS:
        raise ValueError(_BAD) from None
    return _batch(rows)
