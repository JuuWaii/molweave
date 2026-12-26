"""Water job validation and common-basis density capture for both CP routes.

Loaded by path from the trusted worker directory under python -I. PySCF is
imported only inside the live capture path, never during archive verification.
"""

import base64
import json
import math
import re
from hashlib import sha256
from pathlib import Path

GRID = 65
MARGIN = 3.0
BOHR = 0.52917721092  # pyscf.lib.param.BOHR in PySCF 2.15.0
UNIT = "e/bohr^3"
MATRIX_FORMAT = "base64 IEEE754 binary64 little-endian C order square"
LEVELS = {"HF": ("STO-3G", "RHF", 7, 2), "PBE0": ("def2-SVP", "RKS", 24, 8)}
NUCLEAR_CHARGE = {"Li": 3, "H": 1, "C": 6, "O": 8}
AO_COUNT = {"HF": {"H": 1, "O": 5}, "PBE0": {"Li": 9, "H": 5, "C": 14, "O": 14}}


def require(ok):
    if not ok:
        raise ValueError("差分电子密度的体系、参考态、数值或来源不一致。")


def encode(data):
    return (json.dumps(data, sort_keys=True, allow_nan=False, separators=(",", ":")) + "\n").encode()


def settings(system_id, source):
    return {
        "system_id": system_id,
        "source_sha256": source,
        "grid": GRID,
        "margin_bohr": MARGIN,
        "reference": "neutral singlet water in full cluster basis",
        "unit": UNIT,
    }


def validate_job(job):
    atoms, groups = job["atoms"], job["fragments"]
    basis, _, _, limit = LEVELS[job["method"]]
    spec = job["density_difference"]
    require(re.fullmatch(r"s[1-9][0-9]{0,3}", spec["system_id"]))
    require(re.fullmatch("[a-f0-9]{64}", spec["source_sha256"]))
    expected = {
        "atoms": atoms,
        "charge": 0,
        "multiplicity": 1,
        "fragments": groups,
        "unit": "Angstrom",
        "method": job["method"],
        "basis": basis,
        "conv_tol": 1e-10,
        "max_cycle": 80,
        "cube_grid": 49,
        "density_difference": settings(spec["system_id"], spec["source_sha256"]),
    }
    if job["method"] == "PBE0":
        expected["grid_level"] = 3
    require(encode(job) == encode(expected))
    require(
        isinstance(groups, list)
        and 2 <= len(groups) <= limit
        and isinstance(atoms, list)
        and len(atoms) == 3 * len(groups)
        and all(isinstance(g, list) and len(g) == 3 and all(type(i) is int for i in g) for g in groups)
        and sorted(i for g in groups for i in g) == list(range(1, len(atoms) + 1))
    )
    for i, (el, xyz) in enumerate(atoms):
        require(el in ("H", "O") and isinstance(xyz, list) and len(xyz) == 3)
        require(all(type(x) in (float, int) and abs(x) < 1e5 for x in xyz))
        require(all(math.dist(xyz, other) >= 0.35 for _, other in atoms[:i]))
    for group in groups:
        sites = [atoms[i - 1] for i in group]
        require(sorted(e for e, _ in sites) == ["H", "H", "O"])
        oxygen = next(x for e, x in sites if e == "O")
        require(all(0.75 < math.dist(oxygen, x) < 1.2 for e, x in sites if e == "H"))


def steps(job):
    yield "system", list(range(1, len(job["atoms"]) + 1)), False
    for i, group in enumerate(job["fragments"], 1):
        yield f"fragment_{i}", group, False
        yield f"ghost_{i}", group, True


def state(job, active, ghost):
    """Count nuclei on real sites only and basis functions on all retained sites."""
    sites = list(enumerate((el for el, _ in job["atoms"]), 1))
    # Read the agreed reference state, including when Li is only a ghost center.
    # A water-only job has already passed the neutral singlet checks.
    charge = job["charge"]
    if "cp_fragments" in job and len(active) != len(sites):
        (fragment,) = [f for f in job["cp_fragments"] if f["atoms"] == active]
        charge = fragment["charge"]
        require(charge == int(any(i in active and el == "Li" for i, el in sites)))
    electrons = sum(NUCLEAR_CHARGE[el] for i, el in sites if i in active) - charge
    nao = sum(AO_COUNT[job["method"]][el] for i, el in sites if ghost or i in active)
    return charge, electrons, nao


def schema(job):
    return "molweave.li-cp-density.v1" if "cp_fragments" in job else "molweave.water-density.v1"


def geometry(job):
    coords = [[x / BOHR for x in pos] for _, pos in job["atoms"]]
    axes = list(zip(*coords))
    origin = [min(axis) - MARGIN for axis in axes]
    step = [(max(axis) - min(axis) + 2 * MARGIN) / (GRID - 1) for axis in axes]
    return coords, origin, step


def header(job, digest):
    coords, origin, step = geometry(job)
    lines = [
        "MolWeave density difference (e/bohr^3): AB - Li+ - remainder (full AB basis)"
        if "cp_fragments" in job
        else "MolWeave electron density difference (e/bohr^3): cluster - sum(water in full basis)",
        "X outer, Z inner. Input SHA256 " + digest,
        f"{len(coords):5d} " + " ".join(map(repr, origin)),
    ]
    for axis in range(3):
        row = [0.0] * 3
        row[axis] = step[axis]
        lines.append(f"{GRID:5d} " + " ".join(map(repr, row)))
    for (element, _), xyz in zip(job["atoms"], coords, strict=True):
        z = NUCLEAR_CHARGE[element]
        lines.append(f"{z:5d} {z}.0 " + " ".join(map(repr, xyz)))
    return ("\n".join(lines) + "\n").encode("ascii")


def summary(job, cube_hash, trace):
    _, origin, step = geometry(job)
    count = len(job["fragments"])
    return {
        "grid": GRID,
        "unit": UNIT,
        "margin_bohr": MARGIN,
        "bohr_angstrom": BOHR,
        "origin_bohr": origin,
        "step_bohr": step,
        "fragment_count": count,
        "basis_functions": sum(AO_COUNT[job["method"]][e] for e, _ in job["atoms"]),
        "trace_delta": trace,
        "cube_sha256": cube_hash,
    }


def trace(dm, overlap):
    import numpy as np

    return float(np.einsum("ij,ji->", dm, overlap))


def pack(matrix):
    return base64.b64encode(matrix.astype("<f8", copy=False).tobytes()).decode("ascii")


def check_matrices(dm, overlap, n, ne):
    import numpy as np

    for a in (dm, overlap):
        require(a.dtype == np.float64 and a.shape == (n, n) and np.isfinite(a).all())
        require(np.max(abs(a - a.T)) < 1e-9 and np.max(abs(a)) < 1e6)
    require(np.max(abs(np.diag(overlap) - 1)) < 1e-9)
    require(np.max(abs((dm @ overlap) @ dm - 2 * dm)) < 1e-6)
    integral = trace(dm, overlap)
    require(abs(integral - ne) < 1e-7)
    return integral


def _shells(mol):
    """Per-center real spherical s,p,d radial contractions in native AO order."""
    from pyscf import gto

    atoms = [[] for _ in range(mol.natm)]
    for i in range(mol.nbas):
        lval = mol.bas_angular(i)
        exp = mol.bas_exp(i)
        require(mol.bas_nctr(i) == 1 and lval in (0, 1, 2))
        coeff = mol.bas_ctr_coeff(i)[:, 0] * gto.gto_norm(lval, exp)
        atoms[mol.bas_atom(i)].append([lval, exp.tolist(), coeff.tolist()])
    by_element = {}
    for i, shells in enumerate(atoms):
        symbol = mol.atom_pure_symbol(i).removeprefix("GHOST-")
        require(by_element.setdefault(symbol, shells) == shells)
    return by_element


def _sample(mol, delta, job, digest):
    import numpy as np

    _, origin, step = geometry(job)
    field = np.empty(GRID**3, dtype=np.float64)
    for start in range(0, field.size, 4096):
        stop = min(start + 4096, field.size)
        index = np.column_stack(np.unravel_index(np.arange(start, stop), (GRID,) * 3))
        coords = origin + index * step
        ao = mol.eval_gto("GTOval_sph", coords)
        field[start:stop] = np.einsum("ij,ij->i", ao @ delta, ao)
    require(np.isfinite(field).all() and field.min() < 0 < field.max())
    # 17 significant digits for exact binary64 round trips. Do not cross Z rows.
    with Path("difference.cube").open("xb") as out:
        out.write(header(job, digest))
        for row in field.reshape(-1, GRID):
            out.writelines(
                (" ".join(f"{v:.16E}" for v in row[j : j + 6]) + "\n").encode("ascii")
                for j in range(0, GRID, 6)
            )
    return sha256(Path("difference.cube").read_bytes()).hexdigest()


class Capture:
    """Collect each already-computed SCF once. Only ghost steps enter the subtraction."""

    def __init__(self, job, payload, *, li_cp=False):
        if not li_cp:
            validate_job(job)
        else:
            # The isolated driver has already reconstructed and validated both fragments.
            require(job["plan_id"] == "li-cp-pbe0-svp" and len(job["cp_fragments"]) == 2)
        self.li_cp = li_cp
        self.job = job
        self.digest = sha256(payload).hexdigest()
        self.sequence = list(steps(job))
        self.records = []

    def observe(self, mol, mf, step, history):
        import numpy as np
        from pyscf import lib

        job = self.job
        label, active, ghost = self.sequence[len(self.records)]
        basis, reference, _, _ = LEVELS[job["method"]]
        charge, ne, n = state(job, active, ghost)
        if self.li_cp:
            require(step["charge"] == charge and step["multiplicity"] == 1 and step["grid_points"] > 0)
            require(
                mol.max_memory == mf.max_memory == 512
                and mf.conv_check
                and not callable(mf.check_convergence)
            )
        require(
            step["label"] == label
            and step["active"] == active
            and step["ghost_basis"] is ghost
            and lib.num_threads() == 1
            and lib.param.BOHR == BOHR
            and mf.converged
            and mol.basis == basis
            and not mol.cart
            and mol.charge == charge
            and mol.spin == 0
            and mol.nelectron == ne
            and mol.nao_nr() == n
            and type(mf).__name__ == reference
            and mf.max_cycle == 80
            and mf.conv_tol == 1e-10
            and 1 <= len(history) == mf.cycles <= 80
            and mf.chkfile is None
            and not getattr(mf, "disp", None)
            and getattr(mf, "with_df", None) is None
            and getattr(mf, "with_solvent", None) is None
            and (reference == "RHF" or (mf.xc == "PBE0" and mf.grids.level == 3))
            and np.isfinite(mf.mo_energy).all()
            and np.array_equal(mf.mo_occ, np.where(np.arange(n) < ne // 2, 2, 0))
        )
        sites = [
            (el, xyz, i in active)
            for i, (el, xyz) in enumerate(job["atoms"], 1)
            if ghost or i in active
        ]
        require(len(sites) == mol.natm)
        for i, (element, xyz, real) in enumerate(sites):
            require(mol.atom_pure_symbol(i) == (element if real else "GHOST-" + element))
            require(mol.atom_charge(i) == (NUCLEAR_CHARGE[element] if real else 0))
            require(math.dist(xyz, mol.atom_coord(i, unit="Angstrom")) < 1e-9)
        shells = _shells(mol)
        labels = [(i, orb, axis) for i, _, orb, axis in mol.ao_labels(fmt=False)]
        overlap = mf.get_ovlp()
        dm = mf.make_rdm1()
        integral = check_matrices(dm, overlap, n, ne)
        record = {
            "label": label,
            "charge": mol.charge,
            "spin": mol.spin,
            "electrons": ne,
            "trace_ds": integral,
            "trace_residual": integral - ne,
            "history_eh": history,
            "density": pack(dm),
        }
        if label == "system":
            self.mol = mol
            self.shells = shells
            self.labels = labels
            self.overlap = overlap
            self.delta = dm.copy()
        if self.li_cp and not ghost and label != "system":
            require(all(self.shells[e] == shell for e, shell in shells.items()))
        else:
            require(shells == self.shells)
        if ghost:
            require(labels == self.labels and np.array_equal(mol.atom_coords(), self.mol.atom_coords()))
            require(np.array_equal(overlap, self.overlap))
            self.delta -= dm
        else:
            record["overlap"] = pack(overlap)
        self.records.append(record)

    def finish(self, data):
        require(len(self.records) == len(self.sequence) and data["threads"] == 1)
        if self.li_cp:
            require(data["cube_fields"].keys() == {"density", "homo"})
        residual = trace(self.delta, self.overlap)
        require(abs(residual) < 1e-7)
        cube_hash = _sample(self.mol, self.delta, self.job, self.digest)
        info = summary(self.job, cube_hash, residual)
        evidence = {
            "schema": schema(self.job),
            "input_sha256": self.digest,
            "calculation": data,
            "grid": info,
            "matrix_format": MATRIX_FORMAT,
            "shells": self.shells,
            "matrices": self.records,
            "preview_sha256": {
                k: sha256(Path(k + ".cube").read_bytes()).hexdigest() for k in data["cube_fields"]
            },
        }
        raw = encode(evidence)
        with Path("difference.json").open("xb") as out:
            out.write(raw)
        info["evidence_sha256"] = sha256(raw).hexdigest()
        print("difference_evidence_sha256=" + info["evidence_sha256"], flush=True)
        return info
