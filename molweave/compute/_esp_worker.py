"""Restricted gas-phase charge density and molecular electrostatic potential.

Standalone worker (-I). Only the application-provided restricted SCF, without
reusing any previous run, contributes to either scalar field.
"""

import sys
from pathlib import Path

if __package__:
    from . import _frontier_worker as base
else:
    from importlib.util import module_from_spec, spec_from_file_location

    spec = spec_from_file_location("_frontier_worker", Path(__file__).with_name("_frontier_worker.py"))
    base = module_from_spec(spec)
    spec.loader.exec_module(base)

SIZE, BOHR = base.SIZE, base.BOHR
digest, encode, xyz = base.digest, base.encode, base.xyz
MARGIN = 5.5
ISO = 0.001
LIMIT = 0.05
FIELDS = {"density.cube": "Electron density e/bohr^3", "potential.cube": "Electrostatic potential Eh/e"}


def require(ok):
    if not ok:
        raise ValueError("静电势、电子密度或同格点条件无法核对。")


def job(plan_id, atoms, source_sha256, origin_sha256, groups):
    data = base.job(plan_id, atoms, source_sha256, origin_sha256, groups)
    del data["amplitude_unit"]
    data.update(
        schema="molweave.esp.v1",
        task="esp",
        margin_bohr=MARGIN,
        isovalue=ISO,
        color_limit=LIMIT,
        density_unit="e/bohr^3",
        potential_unit="Eh/e",
    )
    _, data["origin_bohr"], data["step_bohr"] = grid(data)
    return data


def grid(data):
    centers = [[v / BOHR for v in pos] for _, pos in data["atoms"]]
    axes = list(zip(*centers, strict=True))
    origin = [min(a) - MARGIN for a in axes]
    step = [(max(a) - min(a) + 2 * MARGIN) / (SIZE - 1) for a in axes]
    # A nucleus excludes at most one offset: separation 0.008, span 0.192
    # and minimum x step 11/48 bohr. 25 offsets for at most 24 nuclei.
    for k in range(25):
        x = origin[0] + (k + 1) // 2 * (0.008 if k % 2 else -0.008)
        if all(abs(x + round((v - x) / step[0]) * step[0] - v) > 0.003 for v in axes[0]):
            return centers, [x, *origin[1:]], step
    raise ValueError("无法避开核坐标，请核对结构。")


def header(data, name, binding):
    return base.cube_header(data, *grid(data), "MolWeave " + FIELDS[name], "SCF SHA256 " + binding)


def probe_indices(density):
    """Probe the box, core and points closest in density to the requested isovalue."""
    import numpy as np

    rho = density.ravel()
    probes = set(range(0, SIZE**3, SIZE**2 * 3)) | {SIZE**3 - 1, int(rho.argmax())}
    probes.update(map(int, np.argsort(abs(rho - ISO), kind="stable")[:12]))
    return sorted(probes)


def _sample(data, mol, dm, raw):
    import numpy as np
    from pyscf import df, gto

    centers, origin, step = grid(data)
    require(np.max(abs(mol.atom_coords() - centers)) < 1e-9)
    rho, electronic, potential = np.empty((3, SIZE**3))
    # Bound the three-index tensor at 4 million doubles per chunk.
    chunk = min(600, 4_000_000 // dm.size)
    require(chunk >= 32)
    points = origin + np.indices((SIZE,) * 3).reshape(3, -1).T * step
    for start in range(0, len(points), chunk):
        block = slice(start, start + chunk)
        coords = points[block]
        ao = mol.eval_gto("GTOval_sph", coords)
        rho[block] = np.einsum("pi,pi->p", ao @ dm, ao)
        # PySCF cubegen.mep convention. No density quadrature or nuclear cutoff.
        fake = gto.fakemol_for_charges(coords)
        integrals = df.incore.aux_e2(mol, fake, intor="int3c2e")
        electronic[block] = np.einsum("ijp,ij->p", integrals, dm)
        del integrals
        nuclear = np.zeros(len(coords))
        for z, center in zip(mol.atom_charges(), centers, strict=True):
            r = np.linalg.norm(coords - center, axis=1)
            require(np.all(r > 0.003))
            nuclear += z / r
        potential[block] = nuclear - electronic[block]
    require(all(np.isfinite(a).all() for a in (rho, electronic, potential)))
    # A second integral path measures the electronic term at selected points.
    checks = []
    for index in probe_indices(rho):
        with mol.with_rinv_origin(points[index]):
            value = float(np.einsum("ij,ij->", dm, mol.intor("int1e_rinv")))
        require(abs(value - electronic[index]) < 1e-8)
        checks.append([index, value])
    term = electronic.astype("<f8", copy=False).tobytes()
    with Path("electronic.bin").open("xb") as stream:
        stream.write(term)
    raw.update(
        python=".".join(map(str, sys.version_info[:3])),
        electronic_sha256=digest(term),
        rinv_checks=checks,
    )
    binding = digest(encode(raw))
    hashes = {}
    for name, field in zip(FIELDS, (rho, potential), strict=True):
        content = base.scalar_cube(header(data, name, binding), field)
        with Path(name).open("xb") as stream:
            stream.write(content)
        hashes[name] = digest(content)
    return hashes


def main():
    import numpy as np

    data, mol, c, raw, transcript = base.solve(job, "ESP_PYSCF_VERSION")
    dm = (c * raw["occupations"]) @ c.T
    require(np.isfinite(dm).all())
    hashes = _sample(data, mol, dm, raw)
    base.save(raw, hashes, transcript)


if __name__ == "__main__":
    main()
