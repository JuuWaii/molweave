"""Invented SCF logs, field samples and energies. No solver, network or measured data."""

from __future__ import annotations

import json
import sys
from hashlib import sha256
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from molweave import complete_model, workflow
from molweave.compute import _run, _water
from molweave.compute._common import ELEMENTS
from molweave.models import NewProject, Selection
from molweave.storage import Store, encode, uid

VERSIONS = {"pyscf": "2.15.0", "numpy": "2.4.6", "scipy": "1.17.1", "libxc": "7.1.2"}
PLAN = "pbe0-svp"


def child(store, parent, dx, *, select=True, order=(0, 1, 2), charge=0, mult=1):
    coords = ["O 0 0 0", f"H {dx} 0 0", "H -0.24 0.92 0"]
    text = "3\nSynthetic water model only\n" + "\n".join(coords[i] for i in order) + "\n"
    return from_xyz(store, parent, text, select=select, charge=charge, mult=mult)


def from_xyz(store, parent, text, *, select=True, charge=0, mult=1):
    request = complete_model.Query(
        plan_id=parent["selected_plan_id"],
        updated_at=parent["updated_at"],
        system_id="s1",
        source="text",
        format="xyz",
        text=text,
        charge=charge,
        multiplicity=mult,
    )
    project, _ = complete_model.prepare(parent, request)
    workflow.save_new(store, project)
    if select:
        workflow.select(store, project, Selection(plan_id=PLAN))
    return project


def cube(atoms, version):
    axes = list(zip(*([q / _water.BOHR for q in xyz] for _, xyz in atoms), strict=True))
    lines = [
        "Electron density (synthetic fixture)",
        f"PySCF Version: {version}  Date: synthetic",
        f"{len(atoms)} " + " ".join(f"{min(a) - 3:.6f}" for a in axes),
    ]
    for i, a in enumerate(axes):
        delta = [0.0] * 3
        delta[i] = (max(a) - min(a) + 6) / 48
        lines.append("49 " + " ".join(f"{q:.6f}" for q in delta))
    for symbol, xyz in atoms:
        lines.append(f"{ELEMENTS.index(symbol)} 0 " + " ".join(f"{q / _water.BOHR:.6f}" for q in xyz))
    return ("\n".join(lines) + "\n" + ("0.1 0 0 0 0 0 0\n" * (49**3 // 7))).encode()


def point(store, p, energy, *, versions=None):
    plan = workflow.selected(p)
    [(sid, stem, job)] = _run._open_jobs(p, plan, _run._structures(p, plan, "pyscf"))
    params = json.loads(job)
    atoms = params["atoms"]
    active = list(range(1, len(atoms) + 1))
    assert all(el in {"H", "N", "O"} for el, _ in atoms)
    header = {
        "versions": versions or VERSIONS,
        "threads": 1,
        "steps": [],
        "grid_level": 3,
        "xc": "PBE0",
    }
    step = {
        "label": "system",
        "energy_eh": energy,
        "active": active,
        "ghost_basis": False,
        "basis_functions": sum(5 if el == "H" else 14 for el, _ in atoms),
        "electrons": sum(ELEMENTS.index(el) for el, _ in atoms),
        "reference": "RKS",
        "converged": True,
        "homo_eh": -0.3,
        "lumo_eh": 0.2,
    }
    log = (
        json.dumps(header) + f"\n\nsystem def2-SVP active={active} ghost=False charge=0 mult=1\n"
        "Synthetic teaching fixture\nmethod = RKS\nSCF conv_tol = 1e-10\nSCF max_cycles = 80\ndirect_scf = True\n"
        f"XC library pyscf.dft.libxc version {header['versions']['libxc']}\nXC functionals = PBE0\n"
        f"init E= {energy}\ncycle= 1 E= {energy} delta_E= 0 |g|= 0 |ddm|= 0\n"
        f"HOMO = -0.3 LUMO = 0.2\nExtra cycle E= {energy} delta_E= 0 |g|= 0 |ddm|= 0\n"
        f"converged SCF energy = {energy}\n" + json.dumps(step) + "\n"
    ).encode()
    raw = dict(
        header,
        steps=[step],
        scf_history_eh=[energy],
        cube_fields={"density": {"unit": "e/bohr³", "shape": [49] * 3}},
    )
    result = _run._open_result(sid, params, raw)
    result.update(
        input_sha256=sha256(job).hexdigest(), output_sha256=sha256(log).hexdigest(), job_label=stem
    )

    def write(out):
        files = []
        for suffix, kind, blob in [
            ("-job.json", "json", job),
            (".out", "log", log),
            ("-density.cube", "cube", cube(atoms, header["versions"]["pyscf"])),
            ("-result.json", "json", encode(result) + b"\n"),
        ]:
            (out / (stem + suffix)).write_bytes(blob)
            files.append({"path": stem + suffix, "kind": kind, "system_id": sid, "label": "合成测试"})
        return {"files": files}

    rid = uid()[:12]
    with store.transaction(p) as bundle:
        bundle.collect(f"results/{rid}/output", "result", write, run_id=rid)
        workflow.record_results(p, plan, bundle, [result], rid, "pyscf")
    return rid


def seed(root):
    store = Store(root)
    parent = workflow.create(store, NewProject(name="合成水模型", direction="气相基态单点能"))
    children = []
    for i, energies in enumerate([[-75.001, -75.0010000000001], [-75.003], [-74.997], [], []]):
        p = child(store, parent, 0.93 + i / 100, select=i != 3)
        for energy in energies:
            point(store, p, energy)
        children.append(p["id"])
    return {"parent": parent["id"], "children": children}


def geometry_seed(root):
    """Uneven signed heights, two superposed points and a deliberately collinear plane."""
    store = Store(root)
    parent = workflow.create(store, NewProject(name="合成四原子模型", direction="气相基态单点能"))
    children = []
    for x, z, energy in [
        (0, 0.3, -55.01),
        (0, -0.2, -55.014),
        (0, 0, -55.005),
        (0.1, 0.3, -55.01),
        (-0.1, 0.3, -55.02),
        (0, 0.6, -55.011),
    ]:
        plane = "H 1 0 0\nH -0.5 0.9 0\nH -0.5 -0.9 0" if z != 0.6 else "H 1 0 0\nH 0 0 0\nH -1 0 0"
        text = f"4\nSynthetic geometry test only\nN {x} 0 {z}\n{plane}\n"
        p = from_xyz(store, parent, text)
        point(store, p, energy)
        children.append(p["id"])
    return {"parent": parent["id"], "children": children}


if __name__ == "__main__":
    print(json.dumps(seed(sys.argv[1])))
