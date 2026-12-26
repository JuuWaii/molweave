"""Synthetic CP2K-like text for local tests only. No chemistry or engine is run."""

import math
import sys
from pathlib import Path


def output(deck: bytes) -> bytes:
    lines = [line.strip() for line in deck.decode("ascii").splitlines()]

    def arg(key):
        return next(line[len(key) + 1 :] for line in lines if line.startswith(key + " "))

    name = arg("PROJECT")
    point = name[-1]
    # The worker runs the four isolated processes serially.
    start_second = "abcd".index(point) * 0.5
    d3 = "TYPE DFTD3" in lines
    energy = {"a": "-8.000001", "b": "-8.000003", "c": "-8.000000", "d": "-8.000004"}[point]
    force = {"a": (3, 4, 0), "b": (-3, -4, 0), "c": (4, 3, 0), "d": (0, 0, 0)}[point]
    atoms = [
        line.split() for line in lines[lines.index("UNIT angstrom") + 1 : lines.index("&END COORD")]
    ]
    kinds = [line.split()[1] for line in lines if line.startswith("&KIND ")]
    numbers = "X H He Li Be B C N O F Ne Na Mg Al Si P S Cl Ar K Ca".split()  # noqa: SIM905
    numbers += " Sc Ti V Cr Mn Fe Co Ni Cu Zn Ga Ge As Se Br".split()  # noqa: SIM905
    rows = [
        "SYNTHETIC TEST ONLY",
        f"** PROGRAM STARTED AT 2000-01-01 00:00:{start_second:06.3f}",
        "CP2K| version string: CP2K version 2025.1",
        "CP2K| Input file name input.inp",
        f"GLOBAL| Project name {name}",
        "GLOBAL| Run type ENERGY_FORCE",
    ]
    for axis in "abc":
        xyz = list(map(float, arg(axis.upper()).split()))
        vector = " ".join(f"{x:.3f}" for x in xyz)
        rows.append(f"CELL| Vector {axis} [angstrom]: {vector} |{axis}| = {math.hypot(*xyz):.6f}")
    rows += [
        "CELL| Periodicity XYZ",
        "BRILLOUIN| K-point scheme Monkhorst-Pack",
        "BRILLOUIN| K-Point grid " + arg("SCHEME MONKHORST-PACK"),
        "DFT| Spin restricted Kohn-Sham (RKS) calculation RKS",
        "DFT| Multiplicity 1",
        "DFT| Number of spin states 1",
        "DFT| Charge 0",
        "FUNCTIONAL| PBE:",
        "vdW POTENTIAL| DFT-D3 (Version 3.1)" if d3 else "",
        "QS| Method: GPW",
        "QS| Number of grid levels: 4",
        f"QS| Density cutoff [a.u.]: {int(arg('CUTOFF')) / 2:.1f}",
        f"QS| Relative density cutoff [a.u.]: {int(arg('REL_CUTOFF')) / 2:.1f}",
        "ATOMIC KIND INFORMATION",
    ]
    for idx, k in enumerate(kinds, 1):
        start = lines.index("&KIND " + k)
        rows += [
            f"{idx}. Atomic kind: {k} Number of atoms: {sum(a[0] == k for a in atoms)}",
            "Orbital Basis Set " + lines[start + 1].split()[1],
            "GTH Potential information for " + lines[start + 2].split()[1],
        ]
    rows += [
        f"- Atoms: {len(atoms)}",
        "MODULE QUICKSTEP: ATOMIC COORDINATES IN ANGSTROM",
        "Atom Kind Element X Y Z Z(eff) Mass",
    ]
    for i, (el, *xyz) in enumerate(atoms, 1):
        coord = " ".join(f"{float(x):.6f}" for x in xyz)
        q = lines[lines.index("&KIND " + el) + 2].split("-q")[-1]
        rows.append(f"{i} {kinds.index(el) + 1} {el} {numbers.index(el)} {coord} {q}.0000 28.0855")
    rows += [
        "",
        "SCF PARAMETERS Density guess: ATOMIC",
        "max_scf: 120",
        "eps_scf: 1.00E-07",
        "SCF WAVEFUNCTION OPTIMIZATION",
        "Step Update method Time Convergence Total energy Change",
        "1 P_Mix/Diag. 0.40E+00 0.1 1.234 -8.5 -8.5",
        f"2 DIIS/Diag. 0.11E-09 0.2 0.00000008 {energy} 0.5",
        "*** SCF run converged in 2 steps ***",
        f"Total energy: {energy}",
        f"ENERGY| Total FORCE_EVAL ( QS ) energy [hartree] {energy}",
        "FORCES| Atomic forces [hartree/bohr]",
        "FORCES| Atom x y z |f|",
    ]
    for i in range(len(atoms)):
        scale = (1 if i == 0 else -1 if i == 1 else 0) * 1e-9 if len(atoms) > 1 else 0
        xyz = [component * scale for component in force]
        vector = " ".join(f"{v:.8E}" for v in [*xyz, math.hypot(*xyz)])
        rows.append(f"FORCES| {i + 1} {vector}")
    rows += [
        "FORCES| Sum 0.00000000E+00 0.00000000E+00 0.00000000E+00",
        "FORCES| Total atomic force 0.00000000E+00",
        "The number of warnings for this run is : 0",
        f"** PROGRAM ENDED AT 2000-01-01 00:00:{start_second + 0.5:06.3f}",
        "",
    ]
    return "\n".join(rows).encode("ascii")


if __name__ == "__main__":
    assert sys.argv[1:] == ["-i", "input.inp"]
    sys.stdout.buffer.write(output(Path("input.inp").read_bytes()))
