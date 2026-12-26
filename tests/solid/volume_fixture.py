"""Synthetic seven-point CP2K-like output for offline tests. No engine or physical data."""

import runpy
import sys
from pathlib import Path

_sample = runpy.run_path(str(Path(__file__).with_name("kpoint_fixture.py")))["output"]


def output(deck: bytes, *, energy=None) -> bytes:
    """Return one serial log. Override energy with an explicit Eh token for edge cases."""
    name = next(s.split()[1] for s in deck.splitlines() if s.strip().startswith(b"PROJECT "))
    key = name.rsplit(b"_v_", 1)[1] if b"_v_" in name else b"d"
    i = b"abcdefg".index(key)
    # Reuse the existing synthetic force/SCF and time-reversal pair tables.
    marker = b"mw_synthetic_a"
    raw = _sample(deck.replace(name, marker)).replace(marker, name)
    cell = deck.split(b"      PERIODIC XYZ\n", 1)[1].splitlines()[:3]
    (a, b, c), (d, e, f), (g, h, k) = [list(map(float, row.split()[1:])) for row in cell]
    volume = a * (e * k - f * h) - b * (d * k - f * g) + c * (d * h - e * g)
    echoed = f"CELL| Volume [angstrom^3]: {volume:.6f}\n".encode()
    raw = raw.replace(b"CELL| Vector a", echoed + b"CELL| Vector a")
    x = ((94 + 2 * i) / 100) ** (-2 / 3) - 1
    value = f"{-8 + 4 * x * x * (1 + 0.5 * x):.15f}" if energy is None else str(energy)
    return (
        raw.replace(b"-8.000001", value.encode("ascii"))
        .replace(b"00:00:00.000", f"00:00:{i:02d}.000".encode())
        .replace(b"00:00:00.500", f"00:00:{i:02d}.500".encode())
    )


if __name__ == "__main__":
    assert sys.argv[1:] == ["-i", "input.inp"]
    sys.stdout.buffer.write(output(Path("input.inp").read_bytes()))
