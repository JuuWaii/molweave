"""One isolated interpreter, two independent SCFs. No executable input or project access."""

from __future__ import annotations

import base64
import hashlib
import io
import json
import math
import re
import sys
from itertools import combinations
from pathlib import Path

SCHEMA = "molweave.aqua-fe-pair.v1"
Z = {"Fe": 26, "O": 8, "H": 1}
BOHR = 0.52917721092  # PySCF 2.15.0, Angstrom
# Fingerprints of the real spherical, contracted radial shells (not a basis library).
SHELLS = {
    "Fe": (31, "96ee2a7ace6ce89c00eabe771993ef335cf80041d427b8edc495efc5d97cfe3c"),
    "O": (14, "e97eb19a7e7634030eba3ea573cf28d34c6b9d2e19d08ad88691f5f476e11d1c"),
    "H": (5, "4a67edc5acb95eb2f8147223bd9ee00c8da23a87b639f6717d42adf8600fd692"),
}
AUX = {
    "Fe": (264, "b6e03006eaebf532dfacd7b923f26ea7bdeab059ed83213dbcfc1ded47b41ac1"),
    "O": (77, "8619b979820fef5f4296ddd26caa4272a34cbdf47b870f6f6b3a6557a62f5ccd"),
    "H": (18, "bef07845a0e2f09102e08598851b0fe0e93f18d76f6ab8790ad1388bbac8720b"),
}


def require(ok):
    if not ok:
        raise ValueError("两态原件、电子态、数值或收敛记录无法核对。")


def encode(data):
    return json.dumps(data, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("ascii")


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def waters(atoms):
    """Conservative scope checks on explicit coordinates. No nearest-neighbor assignment."""
    if len(atoms) != 19 or sorted(e for e, _ in atoms) != ["Fe"] + ["H"] * 12 + ["O"] * 6:
        raise ValueError("本机两态试算仅支持完整的单中心 FeH12O6。请保留六个水的全部氢。")
    xyz = {i: pos for i, (_, pos) in enumerate(atoms, 1)}
    require(
        all(
            len(v) == 3 and all(type(x) in (int, float) and abs(x) <= 1e5 for x in v)
            for v in xyz.values()
        )
    )
    fe = next(i for i, (e, _) in enumerate(atoms, 1) if e == "Fe")
    oxy = [i for i, (e, _) in enumerate(atoms, 1) if e == "O"]
    hyd = [i for i, (e, _) in enumerate(atoms, 1) if e == "H"]

    def dist(i, j):
        return math.dist(xyz[i], xyz[j])

    pairs = []
    for o in oxy:
        if not 1.70 <= dist(o, fe) <= 2.50:
            raise ValueError(f"Fe{fe}–O{o} 超出试算范围 1.70–2.50 Å。请回查模型与坐标单位。")
        hs = [h for h in hyd if 0.80 <= dist(o, h) <= 1.16]
        if len(hs) != 2:
            raise ValueError(f"O{o} 在 0.80–1.16 Å 未恰好对应两个 H。请核实水配体组成和位置。")
        a, b = hs
        u = [x - y for x, y in zip(xyz[a], xyz[o], strict=True)]
        v = [x - y for x, y in zip(xyz[b], xyz[o], strict=True)]
        cos = math.fsum(x * y for x, y in zip(u, v, strict=True)) / (dist(o, a) * dist(o, b))
        angle = math.degrees(math.acos(max(-1, min(1, cos))))
        if not 90 <= angle <= 120:
            raise ValueError(f"H{a}–O{o}–H{b} 不在 90° 至 120° 教学试算范围。请检查水配体。")
        pairs.append(
            {
                "oxygen": o,
                "hydrogens": hs,
                "fe_o": dist(o, fe),
                "oh": [dist(o, h) for h in hs],
                "angle": angle,
            }
        )
    if sorted(h for row in pairs for h in row["hydrogens"]) != hyd:
        raise ValueError("氢原子不能唯一分配到六个完整水。请检查共享氢、缺氢或多余原子。")
    limits = {("Fe", "H"): 1.75, ("H", "H"): 1.05, ("H", "O"): 1.35, ("O", "O"): 2.15}
    for i, j in combinations(xyz, 2):
        if any(
            i in [p["oxygen"], *p["hydrogens"]] and j in [p["oxygen"], *p["hydrogens"]] for p in pairs
        ):
            continue
        key = tuple(sorted([atoms[i - 1][0], atoms[j - 1][0]]))
        if dist(i, j) < limits.get(key, 0.35):
            raise ValueError(f"原子 {i} 和 {j} 存在额外短接触。请核对单位、配体朝向和质子位置。")
    return pairs


def settings(method):
    require(method in ("pbe0", "pbe"))
    return {
        "xc": "pbe0" if method == "pbe0" else "pbe,pbe",
        "basis": "def2-svp",
        "auxbasis": "def2-universal-jkfit",
        "pyscf": "2.15.0",
        "threads": 1,
        "memory_mb": 1152,
        "timeout_seconds": 1800,
        "grid_level": 2,
        "max_cycle": 90,
        "conv_tol": 1e-8,
        "init_guess": "atom",
    }


def job(atoms, method, source_sha256, xyz_sha256, run_id):
    require(all(re.fullmatch("[a-f0-9]{64}", h) for h in (source_sha256, xyz_sha256)))
    require(re.fullmatch("[a-f0-9]{12}", run_id))
    waters(atoms)
    return {
        "schema": SCHEMA,
        "run_id": run_id,
        "source_sha256": source_sha256,
        "xyz_sha256": xyz_sha256,
        "method": method,
        "settings": settings(method),
        "atoms": atoms,
        "charge": 2,
        "unit": "Angstrom",
        "symmetry": False,
        "cart": False,
        "ecp": False,
        "medium": "gas",
        "electrons": 84,
        "basis_functions": 175,
        "aux_functions": 942,
    }


def point(data, m):
    require(m in (1, 5))
    return {
        "input_sha256": digest(encode(data)),
        "multiplicity": m,
        "formalism": "RKS" if m == 1 else "UKS",
        "spin": m - 1,
        "n_alpha": (84 + m - 1) // 2,
        "n_beta": (84 - m + 1) // 2,
        "target_s2": 0 if m == 1 else 6,
        "shell_sha256": [SHELLS[e][1] for e, _ in data["atoms"]],
        "aux_sha256": [AUX[e][1] for e, _ in data["atoms"]],
    }


def _verify_centers(mol, atoms, functions, total):
    require(not mol.cart and not mol.ecp and not mol.symmetry and mol.nao_nr() == total)
    require(mol.atom_charges().tolist() == [Z[e] for e, _ in atoms])
    for i, ((e, pos), actual, offset) in enumerate(
        zip(atoms, mol.atom_coords(unit="Angstrom"), mol.aoslice_by_atom(), strict=True)
    ):
        require(mol.atom_symbol(i) == e and math.dist(pos, actual) < 1e-9)
        shells = [
            (
                int(mol.bas_angular(k)),
                [format(x, ".9g") for x in mol.bas_exp(k)],
                [format(x, ".9g") for x in mol.bas_ctr_coeff(k).flat],
            )
            for k in range(mol.nbas)
            if mol.bas_atom(k) == i
        ]
        require((offset[3] - offset[2], digest(repr(shells).encode("ascii"))) == functions[e])


def _pack(matrix):
    import numpy as np

    require(np.isrealobj(matrix) and np.isfinite(matrix).all())
    return base64.b64encode(np.asarray(matrix, dtype="<f8").tobytes()).decode("ascii")


def _solve(data, m):
    from pyscf import dft, gto, lib

    state = point(data, m)
    cfg = data["settings"]
    mol = gto.M(
        atom=data["atoms"],
        unit="Angstrom",
        charge=2,
        spin=m - 1,
        basis=cfg["basis"],
        symmetry=False,
        cart=False,
        verbose=0,
        parse_arg=False,
        max_memory=cfg["memory_mb"],
    )
    _verify_centers(mol, data["atoms"], SHELLS, 175)
    require(
        mol.nelec == (state["n_alpha"], state["n_beta"])
        and mol.nelectron == 84
        and mol.charge == 2
        and mol.spin == m - 1
    )
    scf = (dft.RKS(mol) if m == 1 else dft.UKS(mol)).density_fit(auxbasis=cfg["auxbasis"])
    scf.chkfile = None
    scf.xc = cfg["xc"]
    scf.init_guess = cfg["init_guess"]
    scf.grids.level = cfg["grid_level"]
    scf.conv_tol = cfg["conv_tol"]
    scf.max_cycle = cfg["max_cycle"]
    scf.stdout = io.StringIO()
    scf.verbose = 4
    trace = []

    def callback(env):
        trace.append(
            {
                "cycle": int(env["cycle"]) + 1,
                "energy_eh": float(env["e_tot"]),
                "previous_eh": float(env["last_hf_e"]),
                "gradient": float(env["norm_gorb"]),
                "ddm": float(env["norm_ddm"]),
            }
        )

    scf.callback = callback
    energy = float(scf.kernel())
    if not scf.converged:
        raise RuntimeError("SCF_NOT_CONVERGED")
    require(
        energy == scf.e_tot
        and scf.cycles == len(trace)
        and scf.chkfile is None
        and scf.conv_check
        and scf.with_df.auxbasis == cfg["auxbasis"]
        and scf.max_memory == scf.with_df.max_memory == 1152
        and lib.num_threads() == 1
        and scf.init_guess == "atom"
        and scf.grids.level == 2
        and not getattr(scf, "disp", None)
        and scf.xc == cfg["xc"]
        and scf.conv_tol == 1e-8
        and scf.max_cycle == 90
    )
    _verify_centers(scf.with_df.auxmol, data["atoms"], AUX, 942)
    coeffs = [scf.mo_coeff] if m == 1 else scf.mo_coeff
    occs = [scf.mo_occ] if m == 1 else scf.mo_occ
    s2 = float(scf.spin_square()[0])
    energies = {k: float(scf.scf_summary[k]) for k in ("e1", "coul", "exc")}
    energies["nuc"] = float(mol.energy_nuc())
    prefixes = (
        "method = ",
        "initial guess = ",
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
    log = "\n".join(l for l in scf.stdout.getvalue().splitlines() if l.startswith(prefixes)) + "\n"
    # Save the occupied subspaces and AO metric, not an executable checkpoint.
    state.update(
        converged=True,
        energy_eh=energy,
        s2=s2,
        components=energies,
        trace=trace,
        cycles=len(trace),
        grid_points=int(scf.grids.size),
        occupations=[v.tolist() for v in occs],
        occupied=[_pack(c[:, o > 0]) for c, o in zip(coeffs, occs, strict=True)],
        scf_log_sha256=digest(log.encode("ascii")),
    )
    return state, log, _pack(scf.get_ovlp())


def transcript(state, log):
    return (
        "M={} input={}\n".format(state["multiplicity"], state["input_sha256"])
        + log
        + "state_sha256="
        + digest(encode(state))
        + "\n"
    )


def main():
    raw = Path("job.json").read_bytes()
    data = json.loads(raw)
    require(
        raw
        == encode(job(*(data[k] for k in ("atoms", "method", "source_sha256", "xyz_sha256", "run_id"))))
    )
    import numpy as np
    import pyscf
    import scipy
    from pyscf import dft, lib

    if pyscf.__version__ != "2.15.0":
        raise RuntimeError("METAL_PYSCF_VERSION")
    lib.num_threads(1)
    versions = {
        "numpy": np.__version__,
        "scipy": scipy.__version__,
        "pyscf": pyscf.__version__,
        "libxc": dft.libxc.libxc_version(),
    }
    rows = []
    overlap = None
    for m in (1, 5):
        Path("progress").write_bytes(str(m).encode("ascii"))
        state, log, metric = _solve(data, m)
        require(overlap is None or metric == overlap)
        overlap = metric
        rows.append(state)
        sys.stdout.buffer.write(transcript(state, log).encode("ascii"))
    output = encode({"schema": SCHEMA, "versions": versions, "states": rows, "overlap": overlap})
    with Path("done.json").open("xb") as f:
        f.write(output)
    sys.stdout.buffer.write(("done_sha256=" + digest(output) + "\n").encode("ascii"))


if __name__ == "__main__":
    try:
        main()
    except (
        RuntimeError,
        ImportError,
        ArithmeticError,
        ValueError,
        TypeError,
        LookupError,
        OSError,
        AttributeError,
    ) as exc:
        if str(exc) in ("METAL_PYSCF_VERSION", "SCF_NOT_CONVERGED"):
            print(str(exc), file=sys.stderr)
        elif isinstance(exc, ImportError):
            print("METAL_INSTALL", file=sys.stderr)
        else:
            print("METAL_FAILED", file=sys.stderr)
        sys.exit(1)
