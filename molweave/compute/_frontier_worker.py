"""One restricted SCF, with all signed orbitals sampled on a common Cartesian grid.

The configured Python runs this file under -I. Only adjacent shipped modules
are used for the common basis helpers and lithium preflight.
"""

import io
import math
import re
import sys
from hashlib import sha256
from pathlib import Path

if __package__:
    from . import _water, _worker
else:
    from importlib.util import module_from_spec, spec_from_file_location

    def _load(name):
        spec = spec_from_file_location(name, Path(__file__).with_name(name + ".py"))
        module = module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    _water = _load("_water")
    _worker = _load("_worker")

BOHR = _water.BOHR
encode = _water.encode
SIZE = 49
MARGIN = 4.0
Z = {"H": 1, "Li": 3, "C": 6, "N": 7, "O": 8, "F": 9}
SETTINGS = {
    "schema": "molweave.frontier.v1",
    "task": "frontier",
    "system_id": "s1",
    "medium": "gas",
    "multiplicity": 1,
    "unit": "Angstrom",
    "pyscf_version": "2.15.0",
    "conv_tol": 1e-10,
    "max_cycle": 80,
    "max_memory_mb": 512,
    "threads": 1,
    "timeout_seconds": 300,
    "bohr_angstrom": BOHR,
    "size": SIZE,
    "margin_bohr": MARGIN,
    "amplitude_unit": "bohr^(-3/2)",
}
PLANS = ("hf-sto3g", "pbe0-svp", "li-pbe0-svp")


def require(ok):
    if not ok:
        raise ValueError("前线轨道的输入、闭壳层电子态、收敛记录或场数据无法核对。")


def digest(data):
    return sha256(data).hexdigest()


def xyz(atoms):
    lines = [str(len(atoms)), "MolWeave Angstrom"]
    lines.extend(e + " " + " ".join(map(str, pos)) for e, pos in atoms)
    return ("\n".join(lines) + "\n").encode("ascii")


def job(plan_id, atoms, source_sha256, origin_sha256, groups):
    """Construct the sole allowed job in the service and again in the worker."""
    require(plan_id in PLANS and type(atoms) is list and type(groups) is list)
    require(all(re.fullmatch("[a-f0-9]{64}", x) for x in (source_sha256, origin_sha256)))
    hf, lithium = plan_id == PLANS[0], plan_id == PLANS[2]
    require(2 <= len(atoms) <= (12 if hf else 24))
    for i, (e, pos) in enumerate(atoms):
        require(e in Z and (lithium or e != "Li") and type(pos) is list and len(pos) == 3)
        require(all(type(x) in (int, float) and abs(x) < 1e5 for x in pos))
        require(all(0.35 <= math.dist(pos, p) <= 20 for _, p in atoms[:i]))
    geometry_sha256 = digest(xyz(atoms))
    if lithium:
        require(not groups)
        _worker.validate_li(
            dict(
                _worker.LI_SETTINGS,
                atoms=atoms,
                source_sha256=source_sha256,
                geometry_sha256=geometry_sha256,
            )
        )
    elif groups:
        require(2 <= len(groups) <= 8 and all(type(g) is list and len(g) == 3 for g in groups))
        order = [i for group in groups for i in group]
        require(all(type(i) is int for i in order) and sorted(order) == list(range(1, len(atoms) + 1)))
        for group in groups:
            sites = [atoms[i - 1] for i in group]
            require(sorted(e for e, _ in sites) == ["H", "H", "O"])
            oxygen = next(p for e, p in sites if e == "O")
            require(all(0.75 < math.dist(oxygen, p) < 1.2 for e, p in sites if e == "H"))
    charge = int(lithium)
    ne = sum(Z[e] for e, _ in atoms) - charge
    nao = sum((1 if e == "H" else 5) if hf else {"H": 5, "Li": 9}.get(e, 14) for e, _ in atoms)
    require(2 <= ne <= 80 and ne % 2 == 0 and ne // 2 < nao)
    return dict(
        SETTINGS,
        plan_id=plan_id,
        atoms=atoms,
        charge=charge,
        atom_count=len(atoms),
        source_sha256=source_sha256,
        geometry_sha256=geometry_sha256,
        origin_sha256=origin_sha256,
        input_groups=groups,
        electrons=ne,
        basis_functions=nao,
        method="HF" if hf else "PBE0",
        basis="STO-3G" if hf else "def2-SVP",
        reference="RHF" if hf else "RKS",
        grid_level=None if hf else 3,
    )


def grid(data):
    centers = [[v / BOHR for v in pos] for _, pos in data["atoms"]]
    axes = list(zip(*centers, strict=True))
    origin = [min(a) - MARGIN for a in axes]
    step = [(max(a) - min(a) + 2 * MARGIN) / (SIZE - 1) for a in axes]
    return centers, origin, step


def indices(data):
    homo = data["electrons"] // 2
    return [
        (i, label, name + ".cube")
        for i, label, name in (
            (homo - 1, "HOMO-1", "homo-minus-1"),
            (homo, "HOMO", "homo"),
            (homo + 1, "LUMO", "lumo"),
            (homo + 2, "LUMO+1", "lumo-plus-1"),
        )
        if 1 <= i <= data["basis_functions"]
    ]


def header(data, index, label, binding):
    centers, origin, step = grid(data)
    return cube_header(
        data,
        centers,
        origin,
        step,
        f"MolWeave MO {index} {label} signed amplitude bohr^(-3/2)",
        "X outer, Z inner. SCF SHA256 " + binding,
    )


def cube_header(data, centers, origin, step, title, comment):
    lines = [title, comment, f"{len(centers):5d} " + " ".join(map(repr, origin))]
    for axis in range(3):
        vector = [0.0] * 3
        vector[axis] = step[axis]
        lines.append(f"{SIZE:5d} " + " ".join(map(repr, vector)))
    for (e, _), pos in zip(data["atoms"], centers, strict=True):
        lines.append(f"{Z[e]:5d} {Z[e]}.0 " + " ".join(map(repr, pos)))
    return ("\n".join(lines) + "\n").encode("ascii")


def cube(data, index, label, binding, values):
    # Positive atom count: each file contains just one signed scalar field.
    return scalar_cube(header(data, index, label, binding), values)


def scalar_cube(preamble, values):
    out = io.BytesIO(preamble)
    out.seek(0, 2)
    for row in values.reshape(-1, SIZE).tolist():
        out.writelines(
            (" ".join(f"{v:.16E}" for v in row[j : j + 6]) + "\n").encode("ascii")
            for j in range(0, SIZE, 6)
        )
    return out.getvalue()


def _sample(data, mol, coefficients, binding):
    import numpy as np

    _, origin, step = grid(data)
    pick = indices(data)
    columns = coefficients[:, [i - 1 for i, _, _ in pick]]
    values = np.empty((SIZE**3, len(pick)), dtype=float)
    for start in range(0, len(values), 4096):
        stop = min(start + 4096, len(values))
        idx = np.column_stack(np.unravel_index(np.arange(start, stop), (SIZE,) * 3))
        points = origin + idx * step
        values[start:stop] = mol.eval_gto("GTOval_sph", points) @ columns
    require(np.isfinite(values).all())
    hashes = {}
    for k, (i, label, name) in enumerate(pick):
        content = cube(data, i, label, binding, values[:, k])
        with Path(name).open("xb") as stream:
            stream.write(content)
        hashes[name] = digest(content)
    return hashes


def _settings(mol, solver, data, lib):
    require(lib.num_threads() == 1 and lib.param.BOHR == BOHR)
    require(mol.nelectron == data["electrons"] and mol.charge == data["charge"] and mol.spin == 0)
    require(mol.nao_nr() == data["basis_functions"] and not mol.cart and mol.basis == data["basis"])
    require(mol.natm == len(data["atoms"]))
    for i, (e, pos) in enumerate(data["atoms"]):
        require(mol.atom_pure_symbol(i) == e and mol.atom_charge(i) == Z[e])
        require(math.dist(pos, mol.atom_coord(i, unit="Angstrom")) < 1e-9)
    require(type(solver).__name__ == data["reference"] and solver.chkfile is None)
    require(solver.conv_tol == 1e-10 and solver.max_cycle == 80 and solver.conv_check)
    require(not callable(solver.check_convergence) and solver.direct_scf)
    require(mol.max_memory == solver.max_memory == 512)
    require(not any(getattr(solver, k, None) for k in ("disp", "with_df", "with_solvent")))
    if data["method"] == "PBE0":
        require(solver.xc == "PBE0" and solver.grids.level == 3)


def scf_transcript(solver):
    # Only native, path-free settings, iteration lines and energies enter the archive.
    prefixes = (
        "method = ",
        "SCF conv_tol = ",
        "SCF max_cycles = ",
        "direct_scf = ",
        "XC library ",
        "XC functionals = ",
        "init E=",
        "cycle=",
        "Extra cycle",
        "converged SCF energy",
    )
    lines = [line for line in solver.stdout.getvalue().splitlines() if line.startswith(prefixes)]
    return ("\n".join(lines) + "\n").encode("ascii")


def solve(make_job, version_error):
    import json

    payload = Path("job.json").read_bytes()
    data = json.loads(payload)
    require(
        encode(
            make_job(
                *(
                    data[k]
                    for k in ("plan_id", "atoms", "source_sha256", "origin_sha256", "input_groups")
                )
            )
        )
        == payload
    )
    run_id = Path("run.txt").read_bytes().decode("ascii")
    require(re.fullmatch("[a-f0-9]{12}", run_id))

    import numpy as np
    import pyscf
    import scipy
    from pyscf import dft, gto, lib, scf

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
    mol = gto.M(
        atom=data["atoms"],
        basis=data["basis"],
        unit="Angstrom",
        charge=data["charge"],
        spin=0,
        max_memory=512,
        verbose=0,
        parse_arg=False,
    )

    # Observe the exact last diagonalization (including PySCF's extra check).
    # Do not rebuild a different Fock matrix or change the eigenvectors.
    class Observe:
        def eig(self, h, s, *args, **kwargs):
            self._final_fock = h.copy()
            return super().eig(h, s, *args, **kwargs)

    class RHF(Observe, scf.hf.RHF):
        pass

    class RKS(Observe, dft.rks.RKS):
        pass

    is_dft = data["method"] == "PBE0"
    if is_dft:
        solver = RKS(mol)
        solver.xc = "PBE0"
        solver.grids.level = 3
    else:
        solver = RHF(mol)
    solver.stdout = io.StringIO()
    solver.verbose = 4
    solver.chkfile = None
    solver.conv_tol = data["conv_tol"]
    solver.max_cycle = data["max_cycle"]
    history = []
    solver.callback = lambda env: history.append(float(env["e_tot"]))

    _settings(mol, solver, data, lib)
    total = float(solver.kernel())
    if not solver.converged or not math.isfinite(total):
        raise RuntimeError("SCF_NOT_CONVERGED")
    _settings(mol, solver, data, lib)
    require(1 <= len(history) == solver.cycles <= 80)
    n = data["basis_functions"]
    coefficients = solver.mo_coeff
    final_fock = solver._final_fock
    energies = solver.mo_energy
    occ = solver.mo_occ
    require(np.array_equal(occ, np.where(np.arange(n) < data["electrons"] // 2, 2, 0)))
    require(coefficients.shape == (n, n) and energies.shape == (n,) and final_fock.shape == (n, n))
    for matrix in (coefficients, energies, final_fock):
        require(matrix.dtype == np.float64 and np.isfinite(matrix).all())
    overlap = solver.get_ovlp()
    trace = _water.check_matrices(solver.make_rdm1(), overlap, n, data["electrons"])
    require(np.max(abs(final_fock @ coefficients - (overlap @ coefficients) * energies)) < 1e-7)
    transcript = scf_transcript(solver)
    raw = {
        "schema": data["schema"],
        "input_sha256": digest(payload),
        "run_id": run_id,
        "versions": versions,
        "converged": True,
        "energy_eh": total,
        "cycles": len(history),
        "scf_history_eh": history,
        "scf_log_sha256": digest(transcript),
        "grid_points": int(solver.grids.size) if is_dft else None,
        "trace_ds": trace,
        "occupations": occ.tolist(),
        "orbital_eh": energies.tolist(),
        "shells": _water._shells(mol),
        "coefficients": _water.pack(coefficients),
        "fock": _water.pack(final_fock),
    }
    return data, mol, coefficients, raw, transcript


def save(raw, hashes, transcript):
    result = encode(dict(raw, cubes=hashes))
    with Path("done.json").open("xb") as file:
        file.write(result)
    sys.stdout.buffer.write(transcript + b"result_sha256=" + digest(result).encode("ascii") + b"\n")


def main():
    data, mol, coefficients, raw, transcript = solve(job, "FRONTIER_PYSCF_VERSION")
    save(raw, _sample(data, mol, coefficients, digest(encode(raw))), transcript)


if __name__ == "__main__":
    main()
