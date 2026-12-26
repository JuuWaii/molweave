"""Synthetic Gaussian-like test records only. No external calculation or measured data."""

import textwrap


def synthetic_log(gjf, *, energy=-158.123456789, revision="D.01", cycles=9):
    """Construct a labelled test record using one preview's GJF str or bytes."""
    lines = (gjf.decode("ascii") if isinstance(gjf, bytes) else gjf).strip().splitlines()
    route, _, title, _, charge, *coords = lines
    atoms = [line.split() for line in coords]
    z = {"C": 6, "N": 7, "O": 8, "F": 9, "H": 1}
    pairs = sum(z[e] for e, *_ in atoms) // 2
    heavy = sum(e != "H" for e, *_ in atoms)
    basis = 14 * heavy + 5 * (len(atoms) - heavy)
    ver = "ES64L-G09Rev" + revision
    symbolic = [f"{e} " + " ".join(f"{float(v):.5f}" for v in xyz) for e, *xyz in atoms]
    orientation = [
        f"{i:6d}{z[e]:11d}{0:12d}  " + "".join(f"{float(v):12.6f}" for v in xyz)
        for i, (e, *xyz) in enumerate(atoms, 1)
    ]
    history = []
    for i in range(1, cycles + 1):
        shift = 0.0 if i == cycles else 1e-9 * 10 ** min(cycles - i - 1, 7)
        err = "3.12D-09 MaxDP=4.23D-08" if i == cycles else "4.23D-03 MaxDP=7.56D-02"
        history += [
            f"Cycle {i:3d}  Pass 1  IDiag  1:",
            f"E= {energy + shift:.12f}",
            f"RMSDP={err} DE=-1.02D-12 OVMax=1.00D-07",
        ]
    packed = "\\".join([charge.replace(" ", ","), *[",".join([e, "0", *xyz]) for e, *xyz in atoms]])
    archive = "\\\\".join(
        [
            r"1\1\SYNTHETIC\SP\RPBE1PBE\6-31G(d,p)\TEST\TEST\01-Jan-2026\0",
            route,
            title,
            packed,
            f"Version={ver}\\State=1-A\\HF={energy:.7f}\\RMSD=3.12e-09",
            "@",
        ]
    )
    return (
        " "
        + "\n ".join(
            [
                "Entering Gaussian System, Link 0=TEST",
                "SYNTHETIC TEST ONLY - NO GAUSSIAN CALCULATION",
                f"Gaussian 09:  {ver} 24-Apr-2013",
                "-" * len(route),
                route,
                "-" * len(route),
                "1/38=1/1;",
                "-" * len(title),
                title,
                "-" * len(title),
                "Symbolic Z-matrix:",
                "Charge =  0 Multiplicity = 1",
                *symbolic,
                "",
                "Input orientation:",
                "-" * 69,
                "Center     Atomic      Atomic             Coordinates (Angstroms)",
                "Number     Number       Type             X           Y           Z",
                "-" * 69,
                *orientation,
                "-" * 69,
                "Symmetry turned off by external request.",
                "Standard basis: 6-31G(d,p) (5D, 7F)",
                f"{basis} basis functions,   {2 * basis} primitive gaussians,   {basis + heavy} cartesian basis functions",
                f"{pairs} alpha electrons       {pairs} beta electrons",
                "IExCor=  406 DFT=T Ex+Corr=PBE1PBE ExCW=0 ScaHFX=  0.250000",
                "Requested convergence on RMS density matrix=1.00D-08 within 128 cycles.",
                "Requested convergence on MAX density matrix=1.00D-06.",
                "Requested convergence on             energy=1.00D-06.",
                *history,
                f"SCF Done:  E(RPBE1PBE) =  {energy:.9f}     A.U. after {cycles:4d} cycles",
                f"NFock= {cycles}  Conv=0.31D-08     -V/T= 2.0005",
                *textwrap.wrap(archive, width=70, drop_whitespace=False, break_on_hyphens=False),
                "Normal termination of Gaussian 09 at Thu Jan  1 12:00:00 2026.",
            ]
        )
        + "\n"
    ).encode("ascii")
