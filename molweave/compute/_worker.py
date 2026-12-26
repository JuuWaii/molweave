"""Isolated PySCF worker. The parent supplies a validated, path-free JSON job."""

import json
import math
import re
import sys
from hashlib import sha256
from pathlib import Path

LI_ID = "li-pbe0-svp"
LI_SETTINGS = {
    "plan_id": LI_ID,
    "task": "pyscf-sp",
    "method": "PBE0",
    "basis": "def2-SVP",
    "reference": "RKS",
    "medium": "gas",
    "charge": 1,
    "multiplicity": 1,
    "fragments": [],
    "unit": "Angstrom",
    "conv_tol": 1e-10,
    "max_cycle": 80,
    "grid_level": 3,
    "cube_grid": 49,
    "threads": 1,
    "max_memory_mb": 512,
    "density_fitting": False,
}
# Nuclear charge and spherical def2-SVP basis size for the four supported elements.
LI_ELEMENTS = {"Li": (3, 9), "H": (1, 5), "C": (6, 14), "O": (8, 14)}
_DISTANCES = {
    # Sorted symbols -> shortest contact and optional connectivity cutoff, in Å.
    ("Li", "O"): (1.50, 3.00),
    ("C", "Li"): (1.60, None),
    ("H", "Li"): (1.20, None),
    ("H", "H"): (0.70, None),
    ("H", "O"): (0.70, 1.25),
    ("C", "H"): (0.80, 1.30),
    ("C", "O"): (1.00, 1.80),
    ("C", "C"): (1.10, 1.90),
    ("O", "O"): (1.05, 1.70),
}


def li_counts(atoms):
    return (sum(LI_ELEMENTS[e][0] for e, _ in atoms) - 1, sum(LI_ELEMENTS[e][1] for e, _ in atoms))


def validate_li(job):
    """Also run inside the isolated interpreter before creating any PySCF molecule."""
    if (
        not isinstance(job, dict)
        or set(job) != LI_SETTINGS.keys() | {"atoms", "geometry_sha256", "source_sha256"}
        or any(type(job[k]) is not type(v) or job[k] != v for k, v in LI_SETTINGS.items())
        or not all(
            isinstance(job[k], str) and re.fullmatch("[0-9a-f]{64}", job[k])
            for k in ("source_sha256", "geometry_sha256")
        )
    ):
        raise ValueError("INVALID_LI_JOB")
    atoms = job["atoms"]
    if (
        not isinstance(atoms, list)
        or not 2 <= len(atoms) <= 24
        or any(not isinstance(site, list) or len(site) != 2 for site in atoms)
        or any(
            not isinstance(e, str)
            or e not in LI_ELEMENTS
            or not isinstance(pos, list)
            or len(pos) != 3
            or any(type(x) not in (float, int) or not -1e5 < x < 1e5 for x in pos)
            for e, pos in atoms
        )
    ):
        raise ValueError("INVALID_LI_COORDINATES")
    lines = [str(len(atoms)), "MolWeave Angstrom", *(e + " " + " ".join(map(str, p)) for e, p in atoms)]
    electrons, _ = li_counts(atoms)
    elements = [e for e, _ in atoms]
    if (
        elements.count("Li") != 1
        or "O" not in elements
        or not 2 <= electrons <= 80
        or electrons % 2
        or sha256(("\n".join(lines) + "\n").encode()).hexdigest() != job["geometry_sha256"]
    ):
        raise ValueError("INVALID_LI_STATE")
    neighbors = [set() for _ in atoms]
    for i, (a, xyz) in enumerate(atoms):
        for j, (b, other) in enumerate(atoms[:i]):
            shortest, cutoff = _DISTANCES[tuple(sorted((a, b)))]
            distance = math.dist(xyz, other)
            if distance < shortest:
                raise ValueError("INVALID_LI_CONTACT")
            if cutoff is not None and distance <= cutoff:
                neighbors[i].add(j)
                neighbors[j].add(i)
    visited = set()
    todo = {elements.index("Li")}
    while todo:
        index = todo.pop()
        visited.add(index)
        todo.update(neighbors[index] - visited)
    if len(visited) != len(atoms) or any(
        e == "O" and not any(elements[j] in ("C", "H") for j in neighbors[i])
        for i, e in enumerate(elements)
    ):
        raise ValueError("INVALID_LI_GEOMETRY")


class _Transcript:
    """Hash the native PySCF log while streaming diagnostics, including on timeouts."""

    def __init__(self):
        self.digest = sha256()

    def write(self, text):
        self.digest.update(text.encode())
        return sys.stdout.write(text)

    def flush(self):
        sys.stdout.flush()


def _check_rks(job, mol, mf):
    """Confirm the actual molecule and solver, independently of the requested labels."""
    from pyscf import lib

    ne, nao = li_counts(job["atoms"])
    if (
        mol.natm != len(job["atoms"])
        or mol.nelectron != ne
        or mol.nao_nr() != nao
        or mol.charge != 1
        or mol.spin != 0
        or mol.cart
        or mol.basis != "def2-SVP"
        or mol.max_memory != 512
        or mf.max_memory != 512
        or any(
            mol.atom_pure_symbol(i) != el or not math.dist(xyz, point) <= 1e-9
            for i, ((el, xyz), point) in enumerate(
                zip(job["atoms"], mol.atom_coords(unit="Angstrom"), strict=True)
            )
        )
        or type(mf).__name__ != "RKS"
        or mf.xc != "PBE0"
        or mf.grids.level != 3
        or mf.conv_tol != 1e-10
        or mf.max_cycle != 80
        or not mf.conv_check
        or callable(mf.check_convergence)
        or lib.num_threads() != 1
        or getattr(mf, "with_df", None) is not None
        or getattr(mf, "with_solvent", None) is not None
        or getattr(mf, "disp", None)
        or mf.chkfile is not None
    ):
        raise ValueError("UNEXPECTED_LI_SOLVER")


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


def _lithium_job(job):
    if "plan_id" in job:
        validate_li(job)
        return True
    # A stripped plan ID must not route a lithium atom through the legacy solver.
    if any(e not in {"H", "B", "C", "N", "O", "F", "Si", "P", "S", "Cl"} for e, _ in job["atoms"]):
        raise ValueError("UNSUPPORTED_LEGACY_ELEMENT")
    return False


def _water_capture(job, payload):
    # Isolated mode intentionally excludes both the workdir and PYTHONPATH.
    # Load only this fixed sibling of the trusted entry point.
    from importlib.util import module_from_spec, spec_from_file_location

    spec = spec_from_file_location("_water", Path(__file__).with_name("_water.py"))
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.Capture(job, payload)


def main():
    payload = Path("job.json").read_bytes()
    job = json.loads(payload)
    lithium = _lithium_job(job)
    water = _water_capture(job, payload) if "density_difference" in job else None
    if lithium or water:
        sys.stdout.reconfigure(encoding="utf-8", newline="\n")
    import numpy
    import pyscf
    import scipy
    from pyscf import dft, gto, lib, scf

    if water and pyscf.__version__ != "2.15.0":
        raise RuntimeError("WATER_PYSCF_VERSION_MISMATCH")
    if lib.num_threads() != 1:
        lib.num_threads(1)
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
    if lithium:
        data.update(
            input_sha256=sha256(payload).hexdigest(),
            geometry_sha256=job["geometry_sha256"],
            source_sha256=job["source_sha256"],
            atom_count=len(job["atoms"]),
            charge=1,
            multiplicity=1,
            conv_tol=1e-10,
            max_cycle=80,
            density_fitting=False,
        )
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
        if label == "system" or water:
            mf.callback = lambda env: history.append(float(env["e_tot"]))
        if lithium:
            _check_rks(job, mol, mf)
            mf.stdout = _Transcript()
            energy = float(mf.kernel())
            _check_rks(job, mol, mf)
            data.update(
                scf_log_sha256=mf.stdout.digest.hexdigest(),
                scf_steps=len(history),
                grid_points=int(mf.grids.size),
            )
        else:
            energy = float(mf.kernel())
        if not math.isfinite(energy) or not mf.converged:
            raise RuntimeError("SCF_NOT_CONVERGED")
        if lithium:
            integral = float(numpy.einsum("ij,ji", mf.make_rdm1(), mf.get_ovlp()))
            if (
                not abs(integral - mol.nelectron) < 1e-6
                or not 1 <= len(history) == mf.cycles <= 80
                or mf.grids.size < 1
                or not numpy.isfinite(mf.mo_energy).all()
                or not numpy.array_equal(
                    mf.mo_occ, numpy.where(numpy.arange(mol.nao_nr()) < mol.nelectron // 2, 2, 0)
                )
            ):
                raise ValueError("INVALID_LI_DENSITY")
            data["electron_integral"] = integral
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
                    if lithium:
                        for kind, field in data["cube_fields"].items():
                            field["sha256"] = sha256(Path(kind + ".cube").read_bytes()).hexdigest()
                except (OSError, RuntimeError, ValueError, ImportError) as exc:
                    print(
                        f"Cube export failed: {type(exc).__name__}",
                        file=sys.stderr if lithium or water else sys.stdout,
                        flush=True,
                    )
                    data["cube_fields"] = {}
            if mult == 1:
                occupied = mf.mo_energy[mf.mo_occ > 0]
                empty = mf.mo_energy[mf.mo_occ == 0]
                if len(occupied) and len(empty):
                    step["homo_eh"] = float(max(occupied))
                    step["lumo_eh"] = float(min(empty))
        if water:
            water.observe(mol, mf, step, history)
        data["steps"].append(step)
        print(json.dumps(step, allow_nan=False), flush=True)

    point("system", list(range(1, len(job["atoms"]) + 1)), False, job["charge"], job["multiplicity"])
    for i, group in enumerate(job["fragments"], 1):
        point(f"fragment_{i}", group, False, 0, 1)
        point(f"ghost_{i}", group, True, 0, 1)
    if water:
        data["density_difference"] = water.finish(data)
    encoded = json.dumps(data, indent=2, allow_nan=False) + "\n"
    if lithium:
        raw = encoded.encode()
        with Path("done.json").open("xb") as stream:
            stream.write(raw)
        print(f"raw_sha256={sha256(raw).hexdigest()}", flush=True)
    else:
        Path("done.json").write_text(encoded, encoding="utf-8")


if __name__ == "__main__":
    main()
