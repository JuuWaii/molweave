"""One isolated, closed-shell PBE0 calculation. No command, path or method from the client."""

import io
import json
import math
import re
import sys
from hashlib import sha256
from pathlib import Path

SETTINGS = {
    "schema": "molweave.conformer-pbe0.v1",
    "plan_id": "rdkit-conformers",
    "system_id": "s1",
    "task": "conformer-pbe0",
    "pyscf_version": "2.15.0",
    "method": "PBE0",
    "basis": "def2-SVP",
    "reference": "RKS",
    "medium": "gas",
    "charge": 0,
    "multiplicity": 1,
    "unit": "Angstrom",
    "grid_level": 3,
    "conv_tol": 1e-10,
    "max_cycle": 80,
    "threads": 1,
    "max_seconds": 300,
    "max_memory_mb": 512,
    "density_fitting": False,
    "dispersion": False,
}
Z = {"H": 1, "C": 6, "N": 7, "O": 8, "F": 9}
VALENCE = {"H": 1, "C": 4, "N": 3, "O": 2, "F": 1}
# Covalent radii in Å for a coarse geometry check against the source bond graph.
RADII = {"H": 0.31, "C": 0.76, "N": 0.71, "O": 0.66, "F": 0.57}
IDENTITY = {
    "position",
    "rank",
    "rdkit_id",
    "source_run_id",
    "source_digest",
    "xyz_sha256",
    "xyz_title",
    "source_smiles_sha256",
    "rdkit_version",
    "source_status",
}


def encode(value):
    return (json.dumps(value, sort_keys=True, indent=2, allow_nan=False) + "\n").encode()


def require(ok):
    if not ok:
        raise ValueError("INVALID_CONFORMER_JOB")


def digest(data):
    return sha256(data).hexdigest()


def _geometry(atoms, bonds):
    """Verify the full, integer bond graph, including explicit hydrogens."""
    n = len(atoms)
    require(type(bonds) is list and n - 1 <= len(bonds) <= 2 * n)
    graph = [set() for _ in atoms]
    valences = [0] * n
    for bond in bonds:
        require(type(bond) is list and len(bond) == 3 and all(type(i) is int for i in bond))
        i, j, order = bond
        require(1 <= i < j <= n and 1 <= order <= 3 and j - 1 not in graph[i - 1])
        graph[i - 1].add(j - 1)
        graph[j - 1].add(i - 1)
        valences[i - 1] += order
        valences[j - 1] += order
    require(valences == [VALENCE[e] for e, _ in atoms] and bonds == sorted(bonds))
    seen = set()
    todo = {0}
    while todo:
        i = todo.pop()
        seen.add(i)
        todo.update(graph[i] - seen)
    require(len(seen) == n)
    for i, (e, xyz) in enumerate(atoms):
        for j, (other, position) in enumerate(atoms[:i]):
            distance = math.dist(position, xyz)
            radius = RADII[e] + RADII[other]
            if j in graph[i]:
                require(0.70 * radius <= distance <= 1.22 * radius)
            else:
                require(distance >= max(1.0, 1.15 * radius))


def job(atoms, bonds, identity):
    """Construct the only permissible raw job, in both parent and isolated worker."""
    require(type(atoms) is list and 2 <= len(atoms) <= 24)
    require(all(type(site) is list and len(site) == 2 for site in atoms))
    for element, xyz in atoms:
        require(type(element) is str and element in Z)
        require(type(xyz) is list and len(xyz) == 3)
        require(all(type(x) is float and abs(x) < 1e5 and x == round(x, 10) for x in xyz))
    elements = [e for e, _ in atoms]
    heavy = len(atoms) - elements.count("H")
    ne = sum(Z[e] for e in elements)
    require("C" in elements and "H" in elements and heavy <= 12 and ne <= 80 and ne % 2 == 0)
    _geometry(atoms, bonds)
    require(identity.keys() == IDENTITY and identity["source_status"] in ("success", "partial"))
    for key, low, high in (("position", 1, 4), ("rank", 1, 24), ("rdkit_id", 0, 23)):
        require(type(identity[key]) is int and low <= identity[key] <= high)
    require(re.fullmatch("[0-9a-f]{12}", identity["source_run_id"]))
    require(re.fullmatch("[0-9a-f]{64}", identity["source_digest"]))
    require(re.fullmatch("[0-9a-f]{64}", identity["source_smiles_sha256"]))
    require(re.fullmatch(r"20[0-9]{2}\.(?:0?[1-9]|1[012])\.[0-9]{1,3}", identity["rdkit_version"]))
    require(tuple(map(int, identity["rdkit_version"].split("."))) >= (2024, 9, 1))
    title = identity["xyz_title"]
    require(
        re.fullmatch(
            rf"Representative {identity['rank']} MMFF94s relative (?:0|[1-9][0-9]{{0,8}})\.[0-9]{{8}} kcal/mol",
            title,
        )
    )
    lines = [str(len(atoms)), title]
    lines.extend(f"{e} {x:.10f} {y:.10f} {z:.10f}" for e, (x, y, z) in atoms)
    require(digest(("\n".join(lines) + "\n").encode()) == identity["xyz_sha256"])
    return dict(
        SETTINGS,
        **identity,
        atoms=atoms,
        bonds=bonds,
        atom_count=len(atoms),
        heavy_atom_count=heavy,
        electrons=ne,
        basis_functions=heavy * 14 + (len(atoms) - heavy) * 5,
    )


def validate(payload):
    data = json.loads(payload)
    require(type(data) is dict and IDENTITY | {"atoms", "bonds"} <= data.keys())
    expected = job(data["atoms"], data["bonds"], {k: data[k] for k in IDENTITY})
    require(payload == encode(expected))
    return expected


# A distinct input grammar for already reviewed xTB frequency centres. Do
# not round them to the precision of the RDKit XYZ interchange format.
PAIR_KEYS = {"batch_id", "side", "source_run_id", "source_sha256", "geometry_sha256", "pair_sha256"}


def pair_settings(basis):
    require(basis in ("def2-SVP", "def2-TZVP"))
    return _settings(basis)


def _settings(basis):
    return {
        k: v
        for k, v in dict(SETTINGS, basis=basis).items()
        if k not in ("schema", "plan_id", "system_id", "task")
    }


def pair_job(atoms, basis, identity):
    settings = pair_settings(basis)
    require(identity.keys() == PAIR_KEYS and identity["side"] in ("A", "B"))
    for key in ("batch_id", "source_run_id"):
        require(re.fullmatch("[0-9a-f]{12}", identity[key]))
    for key in ("source_sha256", "geometry_sha256", "pair_sha256"):
        require(re.fullmatch("[0-9a-f]{64}", identity[key]))
    require(type(atoms) is list and 2 <= len(atoms) <= 12)
    hydrogen, heavy = (5, 14) if basis == "def2-SVP" else (6, 31)
    ne = nao = 0
    for index, (element, xyz) in enumerate(atoms):
        require(element in Z and type(xyz) is list and len(xyz) == 3)
        require(all(type(x) is float and abs(x) < 1e5 for x in xyz))
        require(all(math.dist(xyz, other) >= 0.5 for _, other in atoms[:index]))
        ne += Z[element]
        nao += hydrogen if element == "H" else heavy
    require(ne % 2 == 0 and ne <= 60 and nao <= 240)
    return dict(
        settings,
        **identity,
        schema="molweave.xtb-pbe0.v1",
        atoms=atoms,
        atom_count=len(atoms),
        electrons=ne,
        basis_functions=nao,
    )


def validate_pair(payload):
    data = json.loads(payload)
    expected = pair_job(data["atoms"], data["basis"], {k: data[k] for k in PAIR_KEYS})
    require(payload == encode(expected))
    return expected


# This third grammar has no project, route, command or configurable basis.
PATH_SETTINGS = dict(_settings("6-31G(d,p)"), cart=False, symmetry=False)
PATH_LIMITS = (12, 60, 144)


def path_size(elements):
    require(all(type(e) is str and e in Z for e in elements))
    # 6-31G(d,p), spherical: H = 2s + 1p, C/N/O/F = 3s + 2p + 1d.
    return len(elements), sum(Z[e] for e in elements), sum(5 if e == "H" else 14 for e in elements)


def path_job(atoms, role, source_sha256, xyz_sha256):
    require(role in ("A", "peak", "B"))
    for key in (source_sha256, xyz_sha256):
        require(type(key) is str and re.fullmatch("[0-9a-f]{64}", key))
    require(type(atoms) is list and 4 <= len(atoms) <= PATH_LIMITS[0])
    require(all(type(site) is list and len(site) == 2 for site in atoms))
    n, ne, nao = path_size([e for e, _ in atoms])
    require(ne % 2 == 0 and ne <= PATH_LIMITS[1] and nao <= PATH_LIMITS[2])
    for index, (_, xyz) in enumerate(atoms):
        require(type(xyz) is list and len(xyz) == 3)
        require(all(type(x) is float and abs(x) < 1e5 for x in xyz))
        require(all(math.dist(xyz, other) >= 0.5 for _, other in atoms[:index]))
    return dict(
        PATH_SETTINGS,
        schema="molweave.path-pbe0.v1",
        role=role,
        source_sha256=source_sha256,
        xyz_sha256=xyz_sha256,
        atoms=atoms,
        atom_count=n,
        electrons=ne,
        basis_functions=nao,
    )


def validate_path(payload):
    data = json.loads(payload)
    expected = path_job(data["atoms"], data["role"], data["source_sha256"], data["xyz_sha256"])
    require(payload == encode(expected))
    return expected


def metadata(data, payload, versions):
    return {
        **{k: v for k, v in data.items() if k not in ("atoms", "bonds", "xyz_title")},
        "input_sha256": digest(payload),
        "versions": versions,
    }


def _solver(data, mol, mf, lib):
    require(lib.num_threads() == 1 and mol.natm == data["atom_count"])
    require(mol.charge == mol.spin == 0 and mol.nelectron == data["electrons"])
    require(mol.nao_nr() == data["basis_functions"] and not mol.cart and mol.basis == data["basis"])
    if data["schema"] == "molweave.path-pbe0.v1":
        require(not mol.symmetry and mol.unit == "Angstrom" and mol.nelec == (mol.nelectron // 2,) * 2)
    require(mol.max_memory == mf.max_memory == 512 and type(mf).__name__ == "RKS")
    require(mf.grids.level == 3 and mf.xc == "PBE0" and mf.direct_scf and mf.chkfile is None)
    require(
        mf.conv_tol == 1e-10
        and mf.max_cycle == 80
        and mf.conv_check
        and not callable(mf.check_convergence)
    )
    require(not any(getattr(mf, k, None) for k in ("disp", "with_df", "with_solvent")))
    for i, (e, xyz) in enumerate(data["atoms"]):
        require(mol.atom_pure_symbol(i) == e and mol.atom_charge(i) == Z[e])
        require(math.dist(xyz, mol.atom_coord(i, unit="Angstrom")) < 1e-9)


def main():
    payload = Path("job.json").read_bytes()
    if sys.argv[1:] == ["path-pbe0"]:
        data = validate_path(payload)
    elif sys.argv[1:] == ["xtb-pbe0"]:
        data = validate_pair(payload)
    else:
        data = validate(payload)
    import numpy as np
    import pyscf
    import scipy
    from pyscf import dft, gto, lib

    if pyscf.__version__ != SETTINGS["pyscf_version"]:
        raise RuntimeError("CONFORMER_PYSCF_VERSION")
    if lib.num_threads() != 1:
        lib.num_threads(1)
    versions = {
        "numpy": np.__version__,
        "scipy": scipy.__version__,
        "libxc": dft.libxc.libxc_version(),
        "pyscf": pyscf.__version__,
    }
    meta = metadata(data, payload, versions)
    buffer = io.StringIO()
    mol = gto.M(
        atom=data["atoms"],
        basis=data["basis"],
        unit="Angstrom",
        charge=0,
        spin=0,
        max_memory=512,
        verbose=0,
        parse_arg=False,
    )
    mf = dft.RKS(mol)
    mf.xc = "PBE0"
    mf.grids.level = 3
    mf.verbose = 4
    mf.stdout = buffer
    mf.chkfile = None
    mf.conv_tol = 1e-10
    mf.max_cycle = 80
    history = []
    mf.callback = lambda env: history.append(float(env["e_tot"]))
    _solver(data, mol, mf, lib)
    energy = float(mf.kernel())
    if not mf.converged or not math.isfinite(energy):
        raise RuntimeError("SCF_NOT_CONVERGED")
    _solver(data, mol, mf, lib)
    require(1 <= len(history) == mf.cycles <= 80 and mf.grids.size > 0)
    require(
        np.isfinite(mf.mo_energy).all()
        and np.array_equal(mf.mo_occ, np.where(np.arange(mol.nao) < mol.nelectron // 2, 2, 0))
    )
    dm, overlap = mf.make_rdm1(), mf.get_ovlp()
    require(dm.dtype == overlap.dtype == np.float64 and np.isfinite([dm, overlap]).all())
    require(np.max(abs(dm - dm.T)) < 1e-9 and np.max(abs(dm @ overlap @ dm - 2 * dm)) < 1e-6)
    trace = float(np.einsum("ij,ji", dm, overlap))
    require(abs(trace - mol.nelectron) < 1e-7)
    # Export native settings and SCF numbers only. Never archive diagnostic paths.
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
    records = [line for line in buffer.getvalue().splitlines() if line.startswith(prefixes)]
    native = ("\n".join(records) + "\n").encode("ascii")
    summary = {
        "status": "success",
        "energy_eh": energy,
        "cycles": len(history),
        "converged": True,
        "grid_points": int(mf.grids.size),
        "trace_ds": trace,
    }
    result = encode(dict(meta, **summary, scf_history_eh=history, scf_log_sha256=digest(native)))
    with Path("done.json").open("xb") as stream:
        stream.write(result)
    sys.stdout.buffer.write(
        json.dumps(meta, sort_keys=True).encode()
        + b"\n"
        + native
        + json.dumps(summary, sort_keys=True).encode()
        + b"\nresult_sha256="
        + digest(result).encode()
        + b"\n"
    )


if __name__ == "__main__":
    main()
