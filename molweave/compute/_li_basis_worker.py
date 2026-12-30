"""Run ten independent, ordered RKS calculations in one isolated PySCF process."""

import io
import json
import math
import re
import sys
from pathlib import Path

if __package__:
    from . import _frontier_worker as base
else:
    from importlib.util import module_from_spec, spec_from_file_location

    spec = spec_from_file_location("base", Path(__file__).with_name("_frontier_worker.py"))
    base = module_from_spec(spec)
    spec.loader.exec_module(base)

encode, digest = base.encode, base.digest
BASES = ("def2-SVP", "def2-TZVP")
KEYS = ("AB", "A", "B", "A_ghost_B", "B_ghost_A")
# Real spherical functions and hashes of PySCF 2.15.0 radial contractions, including f.
# Never select a basis from a user's path, the environment or the old solution.
SHELLS = {
    "def2-SVP": {
        "H": (5, "4a67edc5acb95eb2f8147223bd9ee00c8da23a87b639f6717d42adf8600fd692"),
        "C": (14, "2791ce653dae7c9db7cd3d0c4c02d3218e5bf6bdcfb031d077fe25530b00caa5"),
        "Li": (9, "5325508694a319197481d14453dc5b0b07acbd823232a1a8402d3c850fa502d0"),
        "O": (14, "e97eb19a7e7634030eba3ea573cf28d34c6b9d2e19d08ad88691f5f476e11d1c"),
    },
    "def2-TZVP": {
        "H": (6, "805de4cfd63398b1ed0f4e4bf726690b7c3c5304db154f736ffa533e3b60a32c"),
        "C": (31, "696fdccd48bc2fdd2912366e39028571eca785a8f78b01455676cebe5d3d4c58"),
        "Li": (14, "1060480ac9faf51eb584ef0a3978c79b86c28e9ba25f040c0469920293fc4fcb"),
        "O": (31, "34c1af7d94b641d4609a60985938d4aa2dbc5e2e3d85bc4fca5119fa337d3a1d"),
    },
}


def require(ok):
    if not ok:
        raise ValueError("换基组复算的结构、分片、基组或计算记录无法核对。")


def job(atoms, source_sha256, origin_sha256):
    require(re.fullmatch("[a-f0-9]{64}", origin_sha256))
    geometry = digest(base.xyz(atoms))
    parent = base._worker.li_cp_job(atoms, source_sha256, geometry)
    payload = (json.dumps(parent, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode()
    return {
        "schema": "molweave.li-basis.v1",
        "task": "pyscf-li-basis",
        "plan_id": base._worker.LI_CP_ID,
        "system_id": "s1",
        "origin_sha256": origin_sha256,
        "source_sha256": source_sha256,
        "geometry_sha256": geometry,
        "parent_input_sha256": digest(payload),
        "atoms": atoms,
        "atom_count": len(atoms),
        "electrons": base._worker.li_counts(atoms)[0],
        "cp_fragments": parent["cp_fragments"],
        "charge": 1,
        "multiplicity": 1,
        "method": "PBE0",
        "reference": "RKS",
        "basis": " / ".join(BASES),
        "bases": list(BASES),
        "medium": "gas",
        "unit": "Angstrom",
        "pyscf_version": "2.15.0",
        "scf_count": 10,
        "grid_level": 3,
        "conv_tol": 1e-10,
        "max_cycle": 80,
        "threads": 1,
        "max_memory_mb": 1024,
        "density_fitting": False,
        "timeout_seconds": 5400,
    }


def points(data, rid):
    """Source indices are 1-based. Preserve their order even in the ghost calculations."""
    a, b = (f["atoms"] for f in data["cp_fragments"])
    whole = list(range(1, len(data["atoms"]) + 1))
    roles = [(whole, []), (a, []), (b, []), (a, b), (b, a)]
    binding = digest(encode(data))
    for basis in BASES:
        for key, (active, ghost) in zip(KEYS, roles, strict=True):
            centers = whole if ghost else active
            elements = [data["atoms"][i - 1][0] for i in centers]
            charge = int(active != b)
            yield {
                "input_sha256": binding,
                "run_id": rid,
                "basis": basis,
                "key": key,
                "active": active,
                "ghost": ghost,
                "charge": charge,
                "multiplicity": 1,
                "electrons": sum(base.Z[data["atoms"][i - 1][0]] for i in active) - charge,
                "basis_functions": sum(SHELLS[basis][e][0] for e in elements),
                "shell_sha256": [SHELLS[basis][e][1] for e in elements],
            }


def _shell_hash(mol, index):
    shells = [
        (
            int(mol.bas_angular(k)),
            [format(x, ".9g") for x in mol.bas_exp(k)],
            [format(x, ".9g") for x in mol.bas_ctr_coeff(k).flat],
        )
        for k in range(mol.nbas)
        if mol.bas_atom(k) == index
    ]
    return digest(repr(shells).encode("ascii"))


def _solve(data, point, versions):
    import numpy as np
    from pyscf import dft, gto, lib

    atoms = []
    charges = []
    for i, (element, pos) in enumerate(data["atoms"], 1):
        if i in point["active"]:
            atoms.append((element, pos))
            charges.append(base.Z[element])
        elif i in point["ghost"]:
            atoms.append(("ghost-" + element, pos))
            charges.append(0)
    mol = gto.M(
        atom=atoms,
        basis=point["basis"],
        unit="Angstrom",
        charge=point["charge"],
        spin=0,
        max_memory=data["max_memory_mb"],
        verbose=0,
        parse_arg=False,
    )
    n = point["basis_functions"]
    require(
        mol.natm == len(atoms)
        and not mol.cart
        and not mol.ecp
        and mol.nelectron == point["electrons"]
        and mol.spin == 0
        and mol.nao_nr() == n
        and mol.atom_charges().tolist() == charges
    )
    require(
        all(
            mol.atom_symbol(i).lower() == label.lower()
            and math.dist(pos, actual) < 1e-9
            and _shell_hash(mol, i) == point["shell_sha256"][i]
            for i, ((label, pos), actual) in enumerate(
                zip(atoms, mol.atom_coords(unit="Angstrom"), strict=True)
            )
        )
    )
    solver = dft.rks.RKS(mol)
    solver.xc = data["method"]
    solver.grids.level = data["grid_level"]
    solver.stdout = io.StringIO()
    solver.verbose = 4
    solver.chkfile = None
    solver.conv_tol = data["conv_tol"]
    solver.max_cycle = data["max_cycle"]
    history = []
    solver.callback = lambda env: history.append(float(env["e_tot"]))
    energy = float(solver.kernel())
    if not solver.converged or not math.isfinite(energy):
        raise RuntimeError("SCF_NOT_CONVERGED")
    require(
        lib.num_threads() == 1
        and solver.max_memory == data["max_memory_mb"]
        and solver.xc == "PBE0"
        and solver.grids.level == 3
        and solver.direct_scf
        and not getattr(solver, "with_df", None)
        and not getattr(solver, "disp", None)
        and 1 <= solver.cycles == len(history) <= 80
    )
    require(np.array_equal(solver.mo_occ, np.where(np.arange(n) < mol.nelectron // 2, 2, 0)))
    trace = base._water.check_matrices(solver.make_rdm1(), solver.get_ovlp(), n, mol.nelectron)
    log = base.scf_transcript(solver)
    record = dict(
        point,
        versions=versions,
        energy_eh=energy,
        cycles=len(history),
        scf_history_eh=history,
        scf_log_sha256=digest(log),
        converged=True,
        grid_points=int(solver.grids.size),
        trace_ds=trace,
    )
    return record, log


def heading(point):
    return f"{point['basis']} {point['key']} point_sha256={digest(encode(point))}\n".encode()


def main():
    raw = Path("job.json").read_bytes()
    data = json.loads(raw)
    require(raw == encode(job(data["atoms"], data["source_sha256"], data["origin_sha256"])))
    require(Path("geometry.xyz").read_bytes() == base.xyz(data["atoms"]))
    rid = Path("run.txt").read_bytes().decode("ascii")
    require(re.fullmatch("[a-f0-9]{12}", rid))

    solve_points(data, points(data, rid), "LI_BASIS_PYSCF_VERSION")


def solve_points(data, ordered_points, version_error):
    """Shared restricted five-point CP kernel. The caller supplies all validated center sets."""
    import numpy as np
    import pyscf
    import scipy
    from pyscf import dft, lib

    if pyscf.__version__ != data["pyscf_version"]:
        raise RuntimeError(version_error)
    if lib.num_threads() != 1:
        lib.num_threads(1)
    versions = {
        "pyscf": pyscf.__version__,
        "numpy": np.__version__,
        "scipy": scipy.__version__,
        "libxc": dft.libxc.libxc_version(),
    }
    records = []
    for point in ordered_points:
        with Path("progress").open("ab") as marker:
            marker.write(b".")
        sys.stdout.buffer.write(heading(point))
        record, log = _solve(data, point, versions)
        records.append(record)
        sys.stdout.buffer.write(log + b"result_sha256=" + digest(encode(record)).encode() + b"\n")
    result = encode({"schema": data["schema"], "points": records})
    with Path("done.json").open("xb") as file:
        file.write(result)
    sys.stdout.buffer.write(b"done_sha256=" + digest(result).encode() + b"\n")


if __name__ == "__main__":
    main()
