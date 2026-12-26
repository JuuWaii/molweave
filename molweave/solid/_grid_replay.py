"""Additional checks for complete external batches. Never access an engine or archive path."""

import re
from hashlib import sha256

from ._grid_log import _stamp
from ._grid_setup import fingerprint_of
from ._log import _real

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


def _text(stream):
    text = stream.decode("utf-8").replace("\r\n", "\n")
    if text.count("\n") > 250000 or _CONTROLS.search(text) or _NONFINITE.search(text):
        raise ValueError
    if any(len(row) > 16384 for row in text.split("\n")):
        raise ValueError


def check_external(metadata, decks, files):
    """Fail cheaply on incompatible receipts before reparsing any iteration or force table."""
    points = metadata["points"]
    if (
        metadata["format"] != "molweave-cp2k-grid-v1"
        or metadata["status"] != "success"
        or metadata["timeout_s"] != 1200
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
        _text(log)
        _text(diag)


def _signature(lines, record):
    """Compare echoed build, settings and host across points, without returning private fields."""
    signature = sha256()
    endpoints = {}
    echoes = set()
    pw_levels = []
    for raw in lines:
        line = " ".join(raw.split())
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


def check_batch(records, files):
    """The four isolated processes must be consistent with one serial, time-limited run."""
    first = last = signature = None
    for record in records:
        lines = files[record["id"] + "/output.out"].decode().splitlines()
        evidence = record["evidence_lines"]
        start = _stamp(lines[evidence["start"] - 1], "PROGRAM STARTED AT")
        end = _stamp(lines[evidence["end"] - 1], "PROGRAM ENDED AT")
        first = first or start
        current = _signature(lines, record)
        if (
            (signature is not None and current != signature)
            or (last is not None and start < last)
            or (end - start).total_seconds() > 300
            or (end - first).total_seconds() > 1200
            or not re.fullmatch(r"[0-9]+(?:\.[0-9]+){1,2}", record["version"])
        ):
            raise ValueError
        signature, last = current, end
