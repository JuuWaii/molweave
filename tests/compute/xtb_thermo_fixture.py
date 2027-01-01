"""Build tiny, wholly synthetic archives through the ordinary recording path, offline."""

import json
import os
import sys
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from molweave import frequencies, relaxation, workflow
from molweave.compute import _freq_worker, _frequencies, _opt_worker, _optimize, _xtb
from molweave.models import FrequencyPreview, NewProject, PlanChoice, RelaxPreview
from molweave.storage import Store

PLAN = "xtb-gfn2"
WATER = "3\nPRIVATE-XYZ\nO 0 0 0\nH .957 0 0\nH -.24 .927 0\n"
STIFFNESS = {"water": 0.1, "negative": -0.013, "low": 0.00004}


def _events(engine, payload, stiffness, energy):
    job = json.loads(payload)
    digest = sha256(payload).hexdigest()
    versions = {"tblite": _xtb.VERSION, "python": "3.test", "numpy": "2.test"}
    n = len(job["numbers"])
    pairs = job["valence_electrons"] // 2
    state = {
        "atomic_charges_e": [0.0] * n,
        "orbital_occupations_e": [2.0] * pairs + [0.0] * (job["spatial_orbitals"] - pairs),
    }
    header = {"event": "start", "input_sha256": digest, "versions": versions}
    if engine == "xtb-relax":
        yield dict(**header, **_opt_worker.profile(job))
        yield {"event": "evaluate", "evaluation": 1}
        yield dict(
            **state,
            event="step",
            step=0,
            evaluations=1,
            energy_eh=energy,
            positions_angstrom=job["positions_angstrom"],
            gradient_eh_bohr=[[0.0] * 3] * n,
            max_force_eh_bohr=0.0,
            rms_gradient_eh_bohr=0.0,
        )
        yield {"event": "end", "reason": "converged", "evaluations": 1, "steps": 0}
        return
    assert engine == frequencies.ENGINE
    yield header
    for i, (idx, offset) in enumerate(_freq_worker.stencil(n), 1):
        yield {"event": "evaluate", "evaluation": i, "coordinate": idx, "offset_angstrom": offset}
        x = offset / _freq_worker.BOHR
        k = stiffness * (1 + idx / 20)
        gradient = [[0.0] * 3 for _ in range(n)]
        if idx >= 0:
            gradient[idx // 3][idx % 3] = k * x
        row = dict(
            **state,
            event="gradient",
            evaluation=i,
            converged=True,
            energy_eh=energy + k * x * x / 2,
            positions_angstrom=_frequencies._positions(job, idx, offset),
            gradient_eh_bohr=gradient,
            dipole_e_bohr=[x, 0.0, 0.0],
        )
        yield dict(**row, point_sha256=_freq_worker.point_digest(digest, row))
    yield {"event": "end", "reason": "completed", "evaluations": i}


def seed(
    store, kind="water", *, precision="tight", xyz=WATER, energy=-5.0, stiffness=None, repeat=False
):
    def synthetic(engine, _exe, folder, _deadline):
        events = _events(
            engine,
            (folder / "job.json").read_bytes(),
            STIFFNESS[kind] if stiffness is None else stiffness,
            energy,
        )
        return "".join(json.dumps(e, separators=(",", ":")) + "\n" for e in events).encode(), b"", ""

    data = NewProject(
        name=f"教学模拟 {kind}",
        direction="GFN2-xTB 气相几何松弛与振动频率",
        systems=[{"name": "合成夹具", "format": "xyz", "text": xyz, "charge": 0, "multiplicity": 1}],
    )
    project = workflow.create(store, data)
    workflow.select(store, project, PlanChoice(plan_id=PLAN))
    with (
        patch.object(_optimize, "execute", synthetic),
        patch.object(_frequencies, "execute", synthetic),
        patch.object(_optimize, "executable", return_value="unused"),
        patch.object(_frequencies, "executable", return_value="unused"),
    ):
        relax = RelaxPreview(plan_id=PLAN, source="structure", precision=precision)
        if not relaxation.run(store, project, relaxation.prepare(store, project, relax)):
            raise AssertionError("Synthetic relaxation was not archived")
        freq = FrequencyPreview(plan_id=PLAN, source_run_id=project["results"][-1]["run_id"])
        for _ in range(2 if repeat else 1):
            if not frequencies.run(store, project, frequencies.prepare(store, project, freq)):
                raise AssertionError("Synthetic spectrum was not archived")
    return {"id": project["id"], "plan_id": PLAN, "run_id": project["results"][-1]["run_id"]}


if __name__ == "__main__":
    archive = Store(os.environ["MOLWEAVE_HOME"])
    print(json.dumps({kind: seed(archive, kind) for kind in STIFFNESS}))
