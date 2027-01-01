"""Narrow reader for the #P Gaussian 09 representative exchange, never a generic importer."""

import re

from ._gaussian import _ERRORS, _number

REVISION = r"(?:A\.0[12]|[B-E]\.01)"
_VERSION = rf"Gaussian 09:\s+([A-Z0-9]{{2,12}}-G09Rev({REVISION}))\s+\d{{1,2}}-[A-Za-z]{{3}}-\d{{4}}"
_END = r"Normal termination of Gaussian 09 at [A-Za-z]{3}\s+[A-Za-z]{3}\s+\d{1,2}\s+\d\d:\d\d:\d\d\s+\d{4}\."
_NUM = r"[+-]?\d{1,8}\.\d{0,16}(?:[DdEe][+-]?\d{1,3})?"
_BAD = re.compile(
    r"\b(?:nan|[+-]?inf(?:inity)?|failed|aborted|unstable|nonconvergence)\b|"
    r"not\s+converged|did not converge|(?<!-)--+[ \t]*link1|link1:\s*proceeding|"
    r"error\s+termination|convergence\s+failure|convergence criterion not met|"
    r"^[ \t]*(?:standard orientation:|z-matrix orientation:|optimization completed|"
    r"frequencies\s+--|excited state\s+\d|eump\d|counterpoise:|polarizable continuum model|"
    r"empiricaldispersion\s*=|scrf\s*=|e2\s*=|ccsd\(t\)\s*=|open shell scf:)",
    re.IGNORECASE | re.MULTILINE,
)
_DAMAGED = "请提供完整、未改动、单一正常结束的 Gaussian 09 标准输出。"
_METHOD = "仅接受交接包的固定 PBE1PBE/6-31G(d,p) 路由、5D、UltraFine 和 NoSymm。"
_GEOMETRY = "电荷、多重度、原子顺序或 Input orientation 的 Å 坐标与原代表不符。"
_SCF = "单一闭壳层 SCF 能量、轮次或 Tight 收敛记录不完整或有矛盾。"
_ARCHIVE = "日志末尾的 Gaussian 作业归档缺失，或与题行、输入、版本和电子能不符。"


class Invalid(ValueError):
    """Only caller-supplied fixed reasons are safe to display."""


def _require(test, reason=_DAMAGED):
    if not test:
        raise Invalid(reason)


def _unique(lines, prefix, reason=_DAMAGED):
    indices = [i for i, line in enumerate(lines) if line.startswith(prefix)]
    _require(len(indices) == 1, reason)
    return indices[0]


def _divider(line):
    return re.fullmatch("-{3,100}", line)


def _plain(line):
    return " ".join(line.split())


def _archive(lines):
    """Undo the 70-column archive continuation, keeping embedded spaces, no path retention."""
    starts = [i for i, line in enumerate(lines) if line.lstrip().startswith(("1\\1\\", "1|1|"))]
    _require(len(starts) == 1, _ARCHIVE)
    start = starts[0]
    parts = []
    for end in range(start, min(len(lines), start + 160)):
        line = lines[end]
        _require(len(line) <= 256, _ARCHIVE)
        parts.append(line.removeprefix(" "))
        if line.rstrip().endswith("@"):
            break
    packed = "".join(parts).strip()
    _require(packed.endswith("@"), _ARCHIVE)
    delim = packed[1]
    _require(delim in ("\\", "|"), _ARCHIVE)
    blocks = packed.split(delim * 2)
    _require(len(blocks) == 6 and blocks[-1] == "@", _ARCHIVE)
    header, route, title, geom, values, _ = blocks
    return start, end, (header.split(delim), route, title, geom.split(delim), values.split(delim))


def envelope(raw, route, *, path=False):
    _require(type(raw) is bytes and 1 <= len(raw) <= 2097152, "每份日志须为 1 字节至 2 MiB。")
    text = raw.removeprefix(b"\xef\xbb\xbf").replace(b"\r\n", b"\n").decode("ascii", "replace")
    _require(text.count("\n") <= 50000 and not re.search(r"[\x00-\x08\x0b\x0d-\x1f\x7f]", text))
    original = text.split("\n")
    _require(all(len(line) <= 8192 for line in original))
    lowered = text.lower()
    _require(
        not _BAD.search(text) and not any(bad in lowered for bad in _ERRORS),
        "日志含异常终止、未收敛、非有限值或不支持的任务。",
    )
    archive_start, archive_end, archive = _archive(original)
    lines = [line.strip() for line in original]
    while lines and not lines[-1]:
        lines.pop()
    # Archive continuation may start with #P or the job title; never treat it as a second job.
    lines[archive_start : archive_end + 1] = [""] * (archive_end - archive_start + 1)
    # Reject conflicting markers even with a different capitalisation or spacing.
    for marker in (
        r"Gaussian\s+\d+:",
        r"Charge\s*=",
        r"Input\s+orientation:",
        r"Standard\s+basis:",
        r"SCF\s+Done:",
        r"Normal\s+termination",
    ):
        header = re.compile(marker, re.IGNORECASE)
        _require(sum(1 for line in lines if header.match(line)) == 1)
    start = _unique(lines, "Entering Gaussian System")
    ver = _unique(lines, ("Gaussian 09:", "Gaussian 16:", "Gaussian 03:"))
    version = re.fullmatch(_VERSION, lines[ver])
    _require(version, "缺少明确的 Gaussian 09 修订版本。")
    r = _unique(lines, "#", _METHOD)
    if path:
        t = _unique(lines, "MW126-", "缺少或重复本次路径的 MW126 题行。")
    else:
        t = _unique(lines, "MW034-", "缺少或重复本批次的独立 MW034 题行。")
    end = _unique(lines, "Normal termination")
    _require(
        start < ver < r < t < archive_start < end == len(lines) - 1 and re.fullmatch(_END, lines[end])
    )
    _require(
        _divider(lines[r - 1]) and _divider(lines[r + 1]) and _plain(lines[r]).upper() == route.upper(),
        _METHOD,
    )
    _require(_divider(lines[t - 1]) and _divider(lines[t + 1]))
    _require(
        all(
            not line.startswith("%")
            or re.fullmatch(r"%(?:mem|nprocshared|nproc)=\d+[KMGT]?[BW]?", line, re.IGNORECASE)
            for line in lines
        ),
        _METHOD,
    )
    return (lines, t, archive_start, archive, version[1]), lines[t], version[2]


def _coordinates(lines, start, count):
    _require(
        _divider(lines[start + 1])
        and _plain(lines[start + 2]) == "Center Atomic Atomic Coordinates (Angstroms)"
        and _plain(lines[start + 3]) == "Number Number Type X Y Z"
        and _divider(lines[start + 4]),
        _GEOMETRY,
    )
    points = []
    for i in range(count):
        parts = lines[start + 5 + i].split()
        _require(
            len(parts) == 6
            and parts[0] == str(i + 1)
            and parts[1].isdigit()
            and parts[2] == "0"
            and all(re.fullmatch(r"-?\d{1,5}\.\d{6}", v) for v in parts[3:]),
            _GEOMETRY,
        )
        points.append((int(parts[1]), list(map(float, parts[3:]))))
    _require(_divider(lines[start + 5 + count]), _GEOMETRY)
    return points


def _geometry(lines, charge, orientation, job, atoms):
    _require(
        lines[charge - 1] == "Symbolic Z-matrix:"
        and re.fullmatch(r"Charge\s*=\s*0\s+Multiplicity\s*=\s*1", lines[charge]),
        _GEOMETRY,
    )
    for i, (e, xyz) in enumerate(atoms, 1):
        parts = lines[charge + i].split()
        _require(
            len(parts) == 4
            and parts[0] == e
            and all(abs(_number(a) - v) <= 5.00001e-6 for a, v in zip(parts[1:], xyz, strict=True)),
            _GEOMETRY,
        )
    _require(not lines[charge + len(atoms) + 1], _GEOMETRY)
    for line in lines:
        if line.startswith("NAtoms="):
            count = re.match(r"NAtoms=\s*(\d+)\b", line)
            _require(count and int(count[1]) == len(atoms), _GEOMETRY)
    points = _coordinates(lines, orientation, len(atoms))
    _require([z for z, _ in points] == job["atomic_numbers"], _GEOMETRY)
    return [xyz for _, xyz in points]


def _basis(lines, job):
    pos = _unique(lines, "Standard basis:", _METHOD)
    _require(
        re.fullmatch(r"Standard basis:\s+6-31G\(d,p\)\s+\(5D,\s*7F\)", lines[pos], re.IGNORECASE),
        _METHOD,
    )
    counts = [
        (
            i,
            re.fullmatch(
                r"(\d+) basis functions,\s+(\d+) primitive gaussians,\s+(\d+) cartesian basis functions",
                line,
            ),
        )
        for i, line in enumerate(lines)
        if "primitive gaussians" in line
    ]
    electron = [
        (i, re.fullmatch(r"(\d+) alpha electrons\s+(\d+) beta electrons", line))
        for i, line in enumerate(lines)
        if "alpha electrons" in line
    ]
    n = job["basis_functions"]
    heavy = sum(z != 1 for z in job["atomic_numbers"])
    _require(len(counts) == len(electron) == 1, _METHOD)
    (c, functions), (e, pairs) = counts[0], electron[0]
    _require(
        pos < c < e
        and functions
        and int(functions[1]) == n
        and int(functions[2]) >= n
        and int(functions[3]) == n + heavy
        and pairs
        and int(pairs[1]) == int(pairs[2]) == job["alpha"],
        _METHOD,
    )
    for line in lines:
        if re.match(r"(?:Int(?:egral)?(?: grid)?)\s*[=:]", line, re.IGNORECASE):
            _require(
                re.fullmatch(r"(?:Int(?:egral)?(?: grid)?)\s*[=:]\s*UltraFine", line, re.IGNORECASE),
                _METHOD,
            )
        if line.startswith("NBasis="):
            number = re.match(r"NBasis=\s*(\d+)\b", line)
            _require(number and int(number[1]) == n, _METHOD)
        if line.startswith("IExCor="):
            _require(
                "DFT=T" in line
                and re.search(r"\bScaHFX=\s*0\.2500+\b", line)
                and re.search(
                    r"(?:Ex\+Corr=(?:PBE1PBE|PBE0)|Ex=PBE1?\s+Corr=PBE)\b", line, re.IGNORECASE
                ),
                _METHOD,
            )
    return pos, e


def _iterations(lines, start, done):
    """Parse the verbose #P trace, not the rounded last iteration as the reported energy."""
    rms = re.fullmatch(
        r"Requested convergence on RMS density matrix=(\S+) within (\d+) cycles\.", lines[start]
    )
    _require(rms and _number(rms[1]) == 1e-8 and int(rms[2]) == 128, _SCF)
    for offset, label in ((1, "MAX density matrix"), (2, "energy")):
        tol = re.fullmatch(rf"Requested convergence on {label}=(\S+)\.", _plain(lines[start + offset]))
        _require(tol and _number(tol[1]) == 1e-6, _SCF)
    history = lines[start + 3 : done]
    cycles = [i for i, line in enumerate(history) if re.match(r"Cycle\s+\d+", line)]
    energies = [i for i, line in enumerate(history) if line.startswith("E=")]
    changes = [i for i, line in enumerate(history) if line.startswith("RMSDP=")]
    _require(1 <= len(cycles) == len(energies) == len(changes) <= 128, _SCF)
    trace = []
    for i, (begin, energy, change) in enumerate(zip(cycles, energies, changes, strict=True), 1):
        _require(begin < energy < change and (i == len(cycles) or change < cycles[i]), _SCF)
        _require(re.fullmatch(rf"Cycle\s+{i}\s+Pass\s+\d+\s+IDiag\s+\d+:", history[begin]), _SCF)
        e = re.match(rf"E=\s*({_NUM})(?:\s|$)", history[energy])
        dp = re.match(rf"RMSDP=\s*({_NUM})\s+MaxDP=\s*({_NUM})(?:\s|$)", history[change])
        _require(e and dp, _SCF)
        trace.append([i, _number(e[1]), _number(dp[1]), _number(dp[2])])
    return trace


def _scf(lines, start, done):
    trace = _iterations(lines, start, done)
    scf = re.fullmatch(
        rf"SCF Done:\s+E\(RPBE1PBE\)\s*=\s*({_NUM})\s+A\.U\.\s+after\s+(\d+)\s+cycles?", lines[done]
    )
    conv = re.fullmatch(
        rf"(?:NFock=\s*\d+\s+Conv|Convg)\s*=\s*({_NUM})\s+-V/T\s*=\s*({_NUM})", lines[done + 1]
    )
    _require(scf and int(scf[2]) == len(trace) and conv and _number(conv[2]) > 0, _SCF)
    return {
        "energy_eh": _number(scf[1]),
        "cycles": len(trace),
        "iterations": trace,
        "conv": _number(conv[1]),
    }


def _archive_energy(archive, job, atoms, version):
    header, route, title, geometry, values = archive
    _require(
        header[3:6] == ["SP", "RPBE1PBE", "6-31G(d,p)"]
        and _plain(route).upper() == job["route"].upper()
        and title == job["title"],
        _ARCHIVE,
    )
    _require(len(geometry) == len(atoms) + 1 and geometry[0] == "0,1", _ARCHIVE)
    for record, (e, xyz) in zip(geometry[1:], atoms, strict=True):
        parts = record.split(",")
        _require(
            parts[:-3] in ([e], [e, "0"])
            and all(abs(_number(a) - v) <= 5.00001e-7 for a, v in zip(parts[-3:], xyz, strict=True)),
            _ARCHIVE,
        )
    v = values[_unique(values, "Version=", _ARCHIVE)].split("=", 1)[1]
    # Some G09 D.01 archives abbreviate RevD.01 as RevD. The banner must be complete.
    _require(v in {version, version.split(".")[0]}, _ARCHIVE)
    states = [item for item in values if item.startswith("State=")]
    _require(
        not states or len(states) == 1 and re.fullmatch(r"State=1-[A-Za-z0-9'\"?]+", states[0]),
        _ARCHIVE,
    )
    _require(
        not any(item.startswith(("MP2=", "MP3=", "MP4", "PUHF=", "CCSD", "S2=")) for item in values),
        _ARCHIVE,
    )

    def value(key):
        return _number(values[_unique(values, key, _ARCHIVE)].split("=", 1)[1])

    return {"archive_energy_eh": value("HF="), "archive_rmsd": value("RMSD=")}


def parse(envelope, job, frame, revision):
    lines, t, archive_start, archive, version = envelope
    _require(version.endswith("Rev" + revision) and lines[t] == job["title"])
    charge = _unique(lines, "Charge =", _GEOMETRY)
    orientation = _unique(lines, "Input orientation:", _GEOMETRY)
    symmetry = _unique(lines, "Symmetry turned off by external request.", _METHOD)
    basis, counts = _basis(lines, job)
    start = _unique(lines, "Requested convergence on RMS density matrix", _SCF)
    done = _unique(lines, "SCF Done", _SCF)
    _require(t + 3 == charge < orientation < symmetry < basis < counts < start < done < archive_start)
    _require(sum(line.startswith("Requested convergence on") for line in lines) == 3, _SCF)
    atoms = [
        (e, list(map(float, xyz)))
        for e, *xyz in (line.split() for line in frame["xyz"].splitlines()[2:])
    ]
    points = _geometry(lines, charge, orientation, job, atoms)
    return dict(
        orientation_angstrom=points,
        **_archive_energy(archive, job, atoms, version),
        **_scf(lines, start, done),
    )
