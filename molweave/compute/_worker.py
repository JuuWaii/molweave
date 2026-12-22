"""Isolated PySCF worker. The parent supplies a validated, path-free JSON job."""

import json
import math
from pathlib import Path


def _fields(mol, mf, single, size):
    """Sample the converged whole-system field, never a fragment or a ghost job."""
    import numpy
    from pyscf.tools import cubegen

    options = {"nx": size, "ny": size, "nz": size, "margin": 3.0}
    dm = mf.make_rdm1()
    if not single:
        dm = dm[0] + dm[1]
    density = cubegen.density(mol, "density.cube", dm, **options)
    fields = {}
    if numpy.isfinite(density).all() and density.min() >= 0 and density.max() > 0:
        fields["density"] = {"unit": "e/bohr³", "shape": list(density.shape)}
    if single and numpy.any(mf.mo_occ > 0):
        indices = numpy.flatnonzero(mf.mo_occ > 0)
        index = int(indices[numpy.argmax(mf.mo_energy[indices])])
        homo = cubegen.orbital(mol, "homo.cube", mf.mo_coeff[:, index], **options)
        if numpy.isfinite(homo).all() and numpy.any(homo):
            fields["homo"] = {"unit": "bohr^(-3/2)", "shape": list(homo.shape), "orbital": index + 1}
    return fields


def main():
    import numpy
    import pyscf
    import scipy
    from pyscf import dft, gto, lib, scf

    if lib.num_threads() != 1:
        lib.num_threads(1)
    job = json.loads(Path("job.json").read_text(encoding="utf-8"))
    level = (job["method"], job["basis"])
    if level not in (("HF", "STO-3G"), ("PBE0", "def2-SVP")):
        raise ValueError("Unsupported level")
    data = {
        "versions": {
            "pyscf": pyscf.__version__,
            "numpy": numpy.__version__,
            "scipy": scipy.__version__,
        },
        "threads": lib.num_threads(),
        "steps": [],
    }
    if job["method"] == "PBE0":
        data["versions"]["libxc"] = dft.libxc.libxc_version()
        data["grid_level"] = job["grid_level"]
        data["xc"] = "PBE0"
    print(json.dumps(data), flush=True)

    def point(label, active, ghost, charge, mult):
        sites = []
        for i, (element, xyz) in enumerate(job["atoms"], start=1):
            if i in active:
                sites.append((element, xyz))
            elif ghost:
                sites.append(("ghost-" + element, xyz))
        print(
            f"\n{label} {job['basis']} active={active} ghost={ghost} charge={charge} mult={mult}",
            flush=True,
        )
        mol = gto.M(
            atom=sites,
            basis=job["basis"],
            charge=charge,
            spin=mult - 1,
            unit="Angstrom",
            verbose=3,
            max_memory=512,
            parse_arg=False,
        )
        if job["method"] == "PBE0":
            mf = dft.RKS(mol) if mult == 1 else dft.UKS(mol)
            mf.xc = "PBE0"
            mf.grids.level = job["grid_level"]
            reference = "RKS" if mult == 1 else "UKS"
        else:
            mf = scf.RHF(mol) if mult == 1 else scf.UHF(mol)
            reference = "RHF" if mult == 1 else "UHF"
        mf.verbose = 4
        mf.conv_tol = job["conv_tol"]
        mf.max_cycle = job["max_cycle"]
        mf.chkfile = None
        history = []
        if label == "system":
            mf.callback = lambda env: history.append(float(env["e_tot"]))
        energy = float(mf.kernel())
        if not math.isfinite(energy) or not mf.converged:
            raise RuntimeError("SCF_NOT_CONVERGED")
        step = {
            "label": label,
            "energy_eh": energy,
            "converged": True,
            "active": active,
            "ghost_basis": ghost,
            "basis_functions": mol.nao_nr(),
            "electrons": mol.nelectron,
            "reference": reference,
        }
        if mult != 1:
            step["s2"] = float(mf.spin_square()[0])
        if label == "system":
            if history:
                data["scf_history_eh"] = history
            if job.get("cube_grid") == 49:
                try:
                    data["cube_fields"] = _fields(mol, mf, mult == 1, 49)
                except (OSError, RuntimeError, ValueError, ImportError) as exc:
                    print(f"Cube export failed: {type(exc).__name__}", flush=True)
                    data["cube_fields"] = {}
            if mult == 1:
                occupied = mf.mo_energy[mf.mo_occ > 0]
                empty = mf.mo_energy[mf.mo_occ == 0]
                if len(occupied) and len(empty):
                    step["homo_eh"] = float(max(occupied))
                    step["lumo_eh"] = float(min(empty))
        data["steps"].append(step)
        print(json.dumps(step, allow_nan=False), flush=True)

    point("system", list(range(1, len(job["atoms"]) + 1)), False, job["charge"], job["multiplicity"])
    for i, group in enumerate(job["fragments"], 1):
        point(f"fragment_{i}", group, False, 0, 1)
        point(f"ghost_{i}", group, True, 0, 1)
    Path("done.json").write_text(json.dumps(data, indent=2, allow_nan=False) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
