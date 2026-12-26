"""Synthetic, serial CP2K-like sampling logs for offline tests only."""

import itertools
import math
import runpy
import sys
from pathlib import Path

_grid_output = runpy.run_path(str(Path(__file__).with_name("grid_fixture.py")))["output"]


def output(deck: bytes) -> bytes:
    """Use the synthetic nonmonotone a/b/c energies and opposite forces from grid_fixture."""
    raw = _grid_output(deck)
    scheme = next(line for line in deck.splitlines() if b"SCHEME MONKHORST-PACK" in line)
    mesh = list(map(int, scheme.split()[-3:]))
    header = "BRILLOUIN| K-Point grid " + " ".join(map(str, mesh))
    rows = [header, "BRILLOUIN| Number Weight X Y Z"]
    # Test both odd and even grids. Print one representative per time-reversal pair.
    for index in itertools.product(*(range(n) for n in mesh)):
        inverse = tuple(n - i - 1 for n, i in zip(mesh, index, strict=True))
        if index > inverse:
            continue
        weight = (1 if index == inverse else 2) / math.prod(mesh)
        xyz = " ".join(f"{(i + 0.5) / n - 0.5:.5f}" for i, n in zip(index, mesh, strict=True))
        rows.append(f"BRILLOUIN| {len(rows) - 1} {weight:.5f} {xyz}")
    lines = [row.strip() for row in deck.decode().splitlines()]
    elements = [
        row.split()[0] for row in lines[lines.index("UNIT angstrom") + 1 : lines.index("&END COORD")]
    ]
    counts = {e: int(lines[lines.index("&KIND " + e) + 2].split("-q")[-1]) for e in set(elements)}
    electrons = sum(counts[e] for e in elements)
    rows[1:1] = [
        "BRILLOUIN| K-Point point group symmetrization OFF",
        "BRILLOUIN| Wavefunction type COMPLEX",
        f"BRILLOUIN| List of Kpoints [B Vector Units] {len(rows) - 2}",
    ]
    raw = raw.replace(header.encode(), "\n".join(rows).encode())
    scf = b"SCF WAVEFUNCTION OPTIMIZATION"
    info = f"Number of electrons: {electrons}\nNumber of occupied orbitals: {electrons // 2}\n"
    return raw.replace(scf, info.encode() + scf)


if __name__ == "__main__":
    assert sys.argv[1:] == ["-i", "input.inp"]
    sys.stdout.buffer.write(output(Path("input.inp").read_bytes()))
