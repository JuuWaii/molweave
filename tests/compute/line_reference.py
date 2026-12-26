"""Optional independent PySCF reference for the tracked, public CP matrix fixtures.

Run explicitly in the single-threaded PySCF 2.15.0 environment. No MolWeave
imports, SCF, executable discovery, user input or updates to archived files.
"""

import base64
import json
from hashlib import sha256
from pathlib import Path

CASES = {
    "water-difference/hf-sto3g-2": [(2, 4), (1, 2)],
    "water-difference/pbe0-svp-2": [(2, 4), (3, 6)],
    "water-difference/pbe0-svp-3": [(6, 9)],
    "li-cp-pbe0-svp": [(2, 1), (2, 4)],
}


def main():
    import numpy as np
    import pyscf
    from pyscf import dft, gto, lib

    if pyscf.__version__ != "2.15.0" or lib.num_threads() != 1:
        raise RuntimeError("Use PySCF 2.15.0 with one thread.")
    references = {}
    for name, pairs in CASES.items():
        folder = Path(__file__).parent / "evidence" / name
        job = json.loads((folder / "s1-pyscf-job.json").read_bytes())
        raw = (folder / "s1-pyscf-difference.json").read_bytes().replace(b"\r\n", b"\n")
        evidence = json.loads(raw)
        result = json.loads((folder / "s1-pyscf-result.json").read_bytes())
        digest = sha256(raw).hexdigest()
        if digest != result["density_difference"]["evidence_sha256"]:
            raise ValueError("Inconsistent fixture")
        coords = np.asarray([xyz for _, xyz in job["atoms"]])
        lines = []
        for a, b in pairs:
            points = np.linspace(coords[a - 1], coords[b - 1], 201) / lib.param.BOHR
            densities = []
            for step, row in zip(result["steps"], evidence["matrices"], strict=True):
                if step["label"] != "system" and not step["ghost_basis"]:
                    continue
                atoms = [
                    (element if i in step["active"] else "ghost-" + element, xyz)
                    for i, (element, xyz) in enumerate(job["atoms"], 1)
                ]
                mol = gto.M(
                    atom=atoms,
                    charge=row["charge"],
                    spin=row["spin"],
                    basis=job["basis"],
                    unit="Angstrom",
                    verbose=0,
                    parse_arg=False,
                )
                data = base64.b64decode(row["density"], validate=True)
                dm = np.frombuffer(data, dtype="<f8").reshape(mol.nao, mol.nao)
                ao = dft.numint.eval_ao(mol, points)
                densities.append(dft.numint.eval_rho(mol, ao, dm))
            if len(densities) != 1 + len(job["fragments"]):
                raise ValueError("Missing full-basis reference")
            delta = densities[0] - np.sum(densities[1:], axis=0)
            lines.append({"pair": [a, b], "values": delta.tolist()})
        references[name] = {"evidence_sha256": digest, "lines": lines}
    print(json.dumps(references, allow_nan=False, separators=(",", ":")))


if __name__ == "__main__":
    main()
