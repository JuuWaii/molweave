"""Additional checks for complete external batches. Never access an engine or archive path."""

import re
from hashlib import sha256

from ._grid_log import _stamp
from ._grid_setup import fingerprint_of
from ._kpoints import K_FORMAT, K_TIMEOUT, check_sampling
from ._log import _real
from ._volume import V_FORMAT, V_TIMEOUT

# Text passed to the parsers must have unambiguous physical lines. In particular,
# str.splitlines() and splitting the normalized stream on LF must agree.
_CONTROLS = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f\u2028-\u202e\u2066-\u2069]")
_NONFINITE = re.compile(r"(?<!\S)[+-]?(?:nan|inf(?:inity)?)(?!\S)", re.IGNORECASE)
_FIXED = (
    "CP2K| ",
    "GLOBAL| ",
    "CELL| ",
    "BRILLOUIN| ",
    "DFT| ",
    "FUNCTIONAL| ",
    "vdW POTENTIAL| ",
    "SCF PARAMETERS ",
    "Number of electrons:",
    "Number of occupied orbitals:",
    "Number of molecular orbitals:",
)
_FILES = {
    "CP2K| Input file name ": "input.inp",
    "GLOBAL| Basis set file name ": "BASIS_MOLOPT",
    "GLOBAL| Potential file name ": "GTH_POTENTIALS",
}
_K_CONTROLS = (
    "BRILLOUIN| K-point scheme ",
    "BRILLOUIN| K-Point point group symmetrization ",
    "BRILLOUIN| Accuracy in Symmetry determination ",
    "BRILLOUIN| Wavefunction type ",
    "BRILLOUIN| Number Weight X Y Z",
)


def _text(stream):
    text = stream.decode("utf-8").replace("\r\n", "\n")
    if text.count("\n") > 250000 or _CONTROLS.search(text) or _NONFINITE.search(text):
        raise ValueError
    if any(len(row) > 16384 for row in text.split("\n")):
        raise ValueError


def check_external(metadata, decks, files, *, sampling=False, volume=False):
    """Fail cheaply on incompatible receipts before reparsing any iteration or force table."""
    points = metadata["points"]
    if (
        metadata["format"]
        != (V_FORMAT if volume else K_FORMAT if sampling else "molweave-cp2k-grid-v1")
        or metadata["status"] != "success"
        or metadata["timeout_s"] != (V_TIMEOUT if volume else K_TIMEOUT if sampling else 1200)
        or metadata["point_timeout_s"] != 300
        or metadata["fingerprint"] != fingerprint_of(metadata["engine_sha256"])
        or not isinstance(points, list)
        or len(points) != len(decks)
    ):
        raise ValueError
    for (key, deck), saved in zip(decks.items(), points, strict=True):
        log = files[key + "/output.out"]
        diag = files.get(key + "/stderr.txt", b"")
        if (
            saved["id"] != key
            or saved["status"] != "success"
            or saved["execution"] != "exited"
            or files[key + "/input.inp"] != deck
            or saved["output_sha256"] != sha256(log).hexdigest()
            or saved["stderr_sha256"] != (sha256(diag).hexdigest() if diag else None)
        ):
            raise ValueError
        if not sampling:  # k-point streams are checked on both local and external paths.
            _text(log)
            _text(diag)


def _signature(lines, record, *, sampling, volume=None):
    """Compare echoed build, settings and host across points, without returning private fields."""
    signature = sha256()
    endpoints = {}
    echoes = set()
    pw_levels = []
    seen_volume = False
    for raw in lines:
        line = " ".join(raw.split())
        if volume is not None and line.startswith("CELL| Vector "):
            # The three vectors and their lengths were checked against this
            # point's own deck. All other settings, including k, stay fixed.
            if not line.startswith(tuple(f"CELL| Vector {a} [angstrom]:" for a in "abc")):
                raise ValueError
            continue
        if volume is not None and line.startswith("CELL| Volume"):
            value = line.removeprefix("CELL| Volume [angstrom^3]:").strip()
            if seen_volume or abs(_real(value) - volume) > 5.01e-7:
                raise ValueError
            seen_volume = True
            signature.update(b"CELL| Volume\n")
            continue
        if sampling and line.startswith("BRILLOUIN| ") and not line.startswith(_K_CONTROLS):
            # The per-deck mesh and weighted list vary. Keep comparing the fixed controls.
            continue
        if line.startswith(_FIXED) and not line.startswith("GLOBAL| Project name "):
            signature.update((line + "\n").encode())
            for key, expected in _FILES.items():
                if line.startswith(key):
                    if key in echoes or line[len(key) :] != expected:
                        raise ValueError
                    echoes.add(key)
        elif line.startswith("QS| Multi grid cutoff "):
            top = line.removeprefix("QS| Multi grid cutoff [a.u.]: 1) grid level ")
            if _real(top) * 2 != record["cutoff_ry"]:
                raise ValueError
        elif line.startswith("PW_GRID| Cutoff "):
            pw_levels.append(_real(line.removeprefix("PW_GRID| Cutoff [a.u.] ")))
        elif line.lstrip("* ").startswith("PROGRAM "):
            tag = line.lstrip("* ").split(" ", 3)
            if len(tag) == 4 and tag[2] in {"ON", "BY", "IN"}:
                key = (tag[1], tag[2])
                if key in endpoints:
                    raise ValueError
                endpoints[key] = tag[3]
    if pw_levels and pw_levels[0] * 2 != record["cutoff_ry"]:
        raise ValueError
    for label in ("ON", "BY", "IN"):
        start = endpoints.get(("STARTED", label))
        end = endpoints.get(("STOPPED" if label == "IN" else "RAN", label))
        if start != end:
            raise ValueError
        # Each process gets a fresh working directory. Compare only host and user.
        if start and label != "IN":
            signature.update((label + " " + start + "\n").encode())
    return signature.digest()


def _sequence(record, lines, history, *, sampling, volume=None):
    """Compare serial process times and stable metadata without persisting host information."""
    evidence = record["evidence_lines"]
    start = _stamp(lines[evidence["start"] - 1], "PROGRAM STARTED AT")
    end = _stamp(lines[evidence["end"] - 1], "PROGRAM ENDED AT")
    signature = _signature(lines, record, sampling=sampling, volume=volume)
    limit = V_TIMEOUT if volume is not None else K_TIMEOUT if sampling else 1200
    if (
        (history and (signature != history[0][2] or start < history[-1][1]))
        or (end - start).total_seconds() > 300
        or (history and (end - history[0][0]).total_seconds() > limit)
        or not re.fullmatch(r"[0-9]+(?:\.[0-9]+){1,2}", record["version"])
    ):
        raise ValueError
    history.append((start, end, signature))


def check_batch(records, files):
    """The four isolated processes must be consistent with one serial, time-limited run."""
    history = []
    for record in records:
        lines = files[record["id"] + "/output.out"].decode().splitlines()
        _sequence(record, lines, history, sampling=False)


def check_sample(data, payload, log, diag, sample, history):
    """Fail before running a denser mesh if the previous log is contradictory."""
    _text(log)
    _text(diag)
    lines = log.decode().splitlines()
    check_sampling(lines, payload, sample)
    volume = sample.get("volume_a3")
    _sequence({**data, "cutoff_ry": 500}, lines, history, sampling=volume is None, volume=volume)
