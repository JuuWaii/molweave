"""Standalone -I worker. Only element names and sorted (sin θ / λ)² reach Gemmi."""

import json
import math
import re
import sys
from hashlib import sha256
from pathlib import Path

VERSION = "0.7.5"


def encode(data):
    return json.dumps(
        data, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode()


def _local_only(event, _):
    if event.startswith(("socket.", "subprocess.")) or event in ("os.system", "os.exec"):
        raise PermissionError


def main():
    sys.addaudithook(_local_only)
    raw = Path("job.json").read_bytes()
    job = json.loads(raw)
    elements, s2 = job["elements"], job["s2"]
    if (
        encode(job) != raw
        or job.keys() != {"elements", "s2", "input_sha256", "run_id"}
        or not re.fullmatch("[a-f0-9]{64}", job["input_sha256"])
        or not re.fullmatch("[a-f0-9]{12}", job["run_id"])
        or type(elements) is not list
        or not 1 <= len(elements) <= 16
        or len(elements) != len(set(elements))
        or any(not re.fullmatch("[A-Z][a-z]?", e) for e in elements)
        or type(s2) is not list
        or not 1 <= len(s2) <= 8192
        or sorted(set(s2)) != s2
        or any(type(v) is not float or not 0 < v <= 4 for v in s2)
    ):
        raise ValueError
    try:
        import gemmi
    except ImportError:
        sys.exit("IT92_VERSION")
    if gemmi.__version__ != VERSION:
        sys.exit("IT92_VERSION")
    coeffs = []
    for name in elements:
        atom = gemmi.Element(name)
        if atom.name != name or not atom.atomic_number or atom.it92 is None:
            sys.exit("IT92_ELEMENT")
        coeffs.append(atom.it92)
    # Default neutral-atom IT92 values, without IT92_normalize or anomalous terms.
    values = [[float(c.calculate_sf(x)) for c in coeffs] for x in s2]
    if any(not math.isfinite(f) or f <= 0 for row in values for f in row):
        raise ValueError
    sys.stdout.buffer.write(
        encode({"gemmi_version": VERSION, "job_sha256": sha256(raw).hexdigest(), "f0": values})
    )


if __name__ == "__main__":
    try:
        main()
    except (ArithmeticError, ValueError, KeyError, TypeError, OSError, RuntimeError, AttributeError):
        sys.exit("IT92_ERROR")
