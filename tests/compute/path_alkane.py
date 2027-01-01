"""Build project-authored light alkane coordinates. No external database or random seeds.

Run python -B -m tests.compute.path_alkane --relax-butane with an explicitly
configured MOLWEAVE_XTB_PYTHON to reproduce the two teaching endpoints.
"""

import argparse
import math
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

from molweave import __version__, chemistry, compute, ensemble, visual


def _unit(v):
    return v / np.linalg.norm(v)


def _text(elements, positions, label):
    return f"{len(elements)}\n{label} (angstrom)\n" + "".join(
        e + " " + " ".join(format(x, ".17g") for x in row) + "\n"
        for e, row in zip(elements, positions, strict=True)
    )


def starting_pair(carbons=4):
    """Planar zigzag, staggered methyls, then +120 degrees about C2 -> C3."""
    if carbons not in (4, 6, 8, 10):
        raise ValueError("Only the teaching and boundary cases are defined")
    angle = math.radians(34)
    carbon = (
        np.array([[i * math.cos(angle), (i % 2) * math.sin(angle), 0.0] for i in range(carbons)]) * 1.53
    )
    positions = list(carbon)
    owners = list(range(carbons))
    for i, c in enumerate(carbon):
        if i in (0, carbons - 1):
            step = 1 if i == 0 else -1
            z = _unit(carbon[i + step] - c)
            v = c - carbon[i + 2 * step]
            x = _unit(v - z * (v @ z))
            y = np.cross(z, x)
            dirs = [
                (math.sqrt(8) * (math.cos(t) * x + math.sin(t) * y) - z) / 3
                for t in (0.0, 2 * math.pi / 3, 4 * math.pi / 3)
            ]
        else:
            x = _unit(2 * c - carbon[i - 1] - carbon[i + 1])
            y = _unit(np.cross(carbon[i - 1] - c, carbon[i + 1] - c))
            dirs = [x / math.sqrt(3) + sign * math.sqrt(2 / 3) * y for sign in (1, -1)]
        positions.extend(c + 1.09 * v for v in dirs)
        owners.extend([i] * len(dirs))
    a = np.array(positions)
    b = a.copy()
    moving = np.array(owners) >= 2
    axis = _unit(a[2] - a[1])
    rows = a[moving] - a[1]
    b[moving] = (
        a[1] - rows / 2 + math.sqrt(3) / 2 * np.cross(axis, rows) + 1.5 * np.outer(rows @ axis, axis)
    )
    elements = "C" * carbons + "H" * (2 * carbons + 2)
    return tuple(_text(elements, x, "Initial alkane") for x in (a, b))


def relax(text, label):
    """Run the actual isolated tight relaxation and verify its raw evidence."""
    name = "正构烷烃"
    s = {
        "id": "s1",
        "name": name,
        "format": "xyz",
        "role": "primary",
        "charge": 0,
        "multiplicity": 1,
        "fragments": [],
        "text": text,
    }
    p = {
        "name": name,
        "direction": "气相 GFN2-xTB 构象松弛",
        "description": "",
        "solvent": "",
        "systems": [s],
        "version": __version__,
        "selected_plan_id": "xtb-gfn2",
        "structures": [visual.prepare_structure(s)],
    }
    p["plans"] = chemistry.propose_plans(p)
    xyz = ensemble.prepare_relaxation(p, source="structure")["xyz"]
    plan = chemistry.relax_xtb_plan(p, precision="tight")
    with TemporaryDirectory(prefix="mw-alkane-") as tmp:
        out = Path(tmp)
        r = compute.run_xtb_relaxation(
            p, plan, out, xyz=xyz, max_steps=240, max_evaluations=481, timeout=600, precision="tight"
        )["results"][0]
        if not r["geometry_converged"]:
            raise RuntimeError(r["summary"])
        compute.verify_xtb_relaxation(
            p,
            plan,
            xyz=xyz,
            result=r,
            job=(out / "s1-xtb-relax-job.json").read_text(encoding="utf-8"),
            log=(out / "s1-xtb-relax.out").read_text(encoding="utf-8"),
        )
    last = r["trajectory"][-1]
    print(
        label,
        r["versions"],
        r["summary"],
        last["max_force_eh_bohr"],
        r["input_sha256"],
        r["output_sha256"],
        file=sys.stderr,
    )
    lines = last["xyz"].splitlines()
    lines[1] = label + " (angstrom)"
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--relax-butane", action="store_true", required=True)
    cli.parse_args()
    for letter, text in zip(("A", "B"), starting_pair(), strict=True):
        print(relax(text, "n-Butane " + letter), end="")
