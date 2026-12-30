"""Invented, offline ENERGY_FORCE text for site-grid tests. No external programs."""

import io
import re
import runpy
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

_sampling = runpy.run_path(str(Path(__file__).with_name("kpoint_fixture.py")))["output"]

# The two original math fixtures differ. Do not reuse a project output in place of a repeat.
ENERGIES = {
    "a": ("-8.001234567890001", "-8.000234567890000"),
    "b": ("-8.003234567890001", "-8.002034567890000"),
    "c": ("-8.001134567890001", "-8.000234567890000"),
    "d": ("-8.006134567890001", "-8.005134567890001"),
}


def output(folder, deck):
    group, sid = folder[1], folder[2:]
    name = re.search(rb"PROJECT (\w+)", deck)[1]
    marker = name + group.encode("ascii")
    text = _sampling(deck.replace(name, marker)).replace(marker, name).decode()
    energy = ENERGIES[group][sid != "s1"]
    old = re.search(r"Total energy: (\S+)", text)[1]
    text = text.replace(old, energy)
    nocc = int(re.search(r"Number of occupied orbitals: (\d+)", text)[1])
    text = text.replace(
        "CP2K| Input file name input.inp",
        """CP2K| Input file name deck.inp
GLOBAL| Basis set file name BASIS_MOLOPT
GLOBAL| Potential file name GTH_POTENTIALS""",
    )
    # Invent counts from the test deck, with independent atomic and cell totals.
    functions = 0
    for element, count, name, charge in re.findall(
        r"Atomic kind: (\w+) Number of atoms: (\d+)\nOrbital Basis Set (\S+-q(\d+))\n", text
    ):
        size = int(charge) + (4 if int(charge) > 1 else 0)
        functions += int(count) * size
        text = text.replace(
            f"Atomic kind: {element} Number of atoms: {count}\nOrbital Basis Set {name}\n",
            f"Atomic kind: {element} Number of atoms: {count}\nOrbital Basis Set {name}\n"
            f"Number of Cartesian basis functions: {size}\nNumber of spherical basis functions: {size}\n",
        )
    text = text.replace(
        "- Atoms: ",
        f"- Cartesian basis functions: {functions}\n- Spherical basis functions: {functions}\n- Atoms: ",
    )
    text = text.replace(
        "SCF WAVEFUNCTION OPTIMIZATION",
        f"""Number of molecular orbitals: {nocc}
Number of orbital functions: {functions}
Number of independent orbital functions: {functions}
SCF WAVEFUNCTION OPTIMIZATION""",
    )
    cutoff = int(re.search(rb" CUTOFF (\d+)", deck)[1])
    grids = [cutoff / (2 * 3**n) for n in range(4)]
    table = ["QS| Multi grid cutoff [a.u.]: 1) grid level " + f"{grids[0]:.1f}"]
    table += [f"QS| {i}) grid level {g:.1f}" for i, g in enumerate(grids[1:], 2)]
    table += ["QS| Grid level progression factor: 3.0"]
    table += [
        "QS| Density plane wave grid type NON-SPHERICAL FULLSPACE",
        "DFT| XC density smoothing NONE",
        "DFT| XC derivatives PW",
        "DFT| Self-interaction correction (SIC) NO",
    ]
    for i, g in enumerate(grids, 1):
        table += [f"PW_GRID| Information for grid number {i}", f"PW_GRID| Cutoff [a.u.] {g:.1f}"]
        n = 20 * (5 - i) + int(cutoff == 750)
        table += [
            f"PW_GRID| Bounds {axis} {-(n // 2)} {(n - 1) // 2} Points: {n}" for axis in (1, 2, 3)
        ]
    text = text.replace("ATOMIC KIND INFORMATION", "\n".join(table + ["ATOMIC KIND INFORMATION"]))
    if b"TYPE DFTD3" in deck:
        text = text.replace(
            "vdW POTENTIAL| DFT-D3 (Version 3.1)",
            """vdW POTENTIAL| DFT-D3 (Version 3.1)
vdW POTENTIAL| Zero Damping
vdW POTENTIAL| Cutoff Radius [Bohr]: 20.00
vdW POTENTIAL| s6 Scaling Factor: 1.0000
vdW POTENTIAL| sr6 Scaling Factor: 1.2170
vdW POTENTIAL| s8 Scaling Factor: 0.7220
vdW POTENTIAL| Cutoff for CN calculation: 0.1000E-05""",
        )
    return text.encode()


def returned(inputs: bytes, fault: str = "") -> bytes:
    """Build a handback containing only the eight input/output pairs."""
    with ZipFile(io.BytesIO(inputs)) as z:
        files = {name: z.read(name) for name in z.namelist() if name.endswith("/deck.inp")}
    assert len(files) == 8
    for path, deck in list(files.items()):
        folder = path.split("/")[0]
        files[f"{folder}/run.out"] = output(folder, deck)
    if fault == "swap":
        x, y = sorted(k for k in files if k.endswith("/run.out"))[:2]
        files[x], files[y] = files[y], files[x]
    else:
        assert not fault
    out = io.BytesIO()
    with ZipFile(out, "w", ZIP_DEFLATED) as z:
        for name, data in files.items():
            z.writestr(name, data)
    return out.getvalue()
