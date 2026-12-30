"""An isolated, five-point neutral A | B job. No grid files or implicit fragment states."""

import json
import math
import re
from pathlib import Path

if __package__:
    from . import _li_basis_worker as kernel
else:
    from importlib.util import module_from_spec, spec_from_file_location

    spec = spec_from_file_location("kernel", Path(__file__).with_name("_li_basis_worker.py"))
    kernel = module_from_spec(spec)
    spec.loader.exec_module(kernel)

encode, digest = kernel.encode, kernel.digest
BASIS = "def2-SVP"
LABELS = ("system", "fragment_1", "ghost_1", "fragment_2", "ghost_2")


def require(ok):
    if not ok:
        raise ValueError("双中性片段输入、坐标或电子态核对失败。")


def job(atoms, fragments, sources, project_id):
    """Rebuild the one permitted job on both sides of the process boundary."""
    require(re.fullmatch("[a-f0-9]{32}", project_id))
    require(
        type(atoms) is list
        and 6 <= len(atoms) <= 24
        and type(fragments) is list
        and len(fragments) == 2
    )
    require(
        type(sources) is list
        and len(sources) == 3
        and all(re.fullmatch("[a-f0-9]{64}", s) for s in sources)
    )
    for e, pos in atoms:
        require(e in ("H", "O", "C") and type(pos) is list and len(pos) == 3)
        require(all(type(x) is float and abs(x) <= 10000 for x in pos))
    n = len(fragments[0]["atoms"])
    require(3 <= n <= len(atoms) - 3)
    for label, part, ids in zip(
        "AB", fragments, (list(range(1, n + 1)), list(range(n + 1, len(atoms) + 1))), strict=True
    ):
        elements = [atoms[i - 1][0] for i in ids]
        electrons = sum(kernel.base.Z[e] for e in elements)
        require("H" in elements and electrons % 2 == 0)
        require(
            encode(part)
            == encode(
                {"label": label, "atoms": ids, "charge": 0, "multiplicity": 1, "electrons": electrons}
            )
        )
    require(any(a[0] == "O" for a in atoms))
    require(sorted(a[0] for a in atoms[:n]) != sorted(a[0] for a in atoms[n:]))
    require(all(math.dist(a[1], b[1]) >= 0.5 for i, a in enumerate(atoms) for b in atoms[:i]))
    return {
        "schema": "molweave.neutral-cp.v1",
        "task": "pyscf-neutral-cp",
        "plan_id": "neutral-cp-pbe0-svp",
        "system_id": "s1",
        "project_id": project_id,
        "source_sha256": sources[0],
        "reference_sha256": sources[1:],
        "geometry_sha256": digest(kernel.base.xyz(atoms)),
        "atoms": atoms,
        "atom_count": len(atoms),
        "cp_fragments": fragments,
        "electrons": sum(f["electrons"] for f in fragments),
        "charge": 0,
        "multiplicity": 1,
        "medium": "gas",
        "unit": "Angstrom",
        "method": "PBE0",
        "reference": "RKS",
        "basis": BASIS,
        "pyscf_version": "2.15.0",
        "grid_level": 3,
        "conv_tol": 1e-10,
        "max_cycle": 80,
        "threads": 1,
        "max_memory_mb": 512,
        "density_fitting": False,
        "timeout_seconds": 600,
        "scf_count": 5,
    }


def points(data, rid):
    a, b = (f["atoms"] for f in data["cp_fragments"])
    whole = a + b
    binding = digest(encode(data))
    for key, (active, ghost) in zip(
        LABELS, ((whole, []), (a, []), (a, b), (b, []), (b, a)), strict=True
    ):
        centers = whole if ghost else active
        shells = [kernel.SHELLS[BASIS][data["atoms"][i - 1][0]] for i in centers]
        yield {
            "input_sha256": binding,
            "run_id": rid,
            "basis": BASIS,
            "key": key,
            "active": active,
            "ghost": ghost,
            "charge": 0,
            "multiplicity": 1,
            "electrons": sum(kernel.base.Z[data["atoms"][i - 1][0]] for i in active),
            "basis_functions": sum(s[0] for s in shells),
            "shell_sha256": [s[1] for s in shells],
        }


def main():
    raw = Path("job.json").read_bytes()
    data = json.loads(raw)
    expected = job(
        data["atoms"],
        data["cp_fragments"],
        [data["source_sha256"], *data["reference_sha256"]],
        data["project_id"],
    )
    require(raw == encode(expected))
    require(Path("geometry.xyz").read_bytes() == kernel.base.xyz(data["atoms"]))
    rid = Path("run.txt").read_bytes().decode("ascii")
    require(re.fullmatch("[a-f0-9]{12}", rid))
    kernel.solve_points(data, points(data, rid), "NEUTRAL_CP_PYSCF_VERSION")


if __name__ == "__main__":
    main()
