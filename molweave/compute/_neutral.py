"""Prepare and replay neutral CP without sharing the lithium or water input contracts."""

import math
import re

from ..chemistry import neutral_cp as scheme
from . import _frontier, _li_basis, _run
from . import _neutral_worker as worker
from ._common import EH_KJ, value
from ._neutral_worker import digest, encode, require

QUANTITIES = (
    ("interaction", "未校正"),
    ("interaction_cp", "CP 校正后"),
    ("bsse", "校正量 CP − 未校正"),
)
NAMES = ("AB", "A 自身基组", "A + B 虚中心", "B 自身基组", "B + A 虚中心")
LIMITS = _li_basis.limits(None)
ERRORS = {
    "cancelled": "本次任务已取消。",
    "timeout": "本次任务达到时限，请检查体系规模和运行环境。",
    "scf": "至少一个 SCF 未收敛，请核实几何及片段电子态。",
    "engine": "请检查本机独立环境及 PySCF 2.15.0 版本。",
    "invalid": "本批未完整通过五个单点的输出与收敛核验，请检查独立计算环境。",
}


def prepare(p):
    """Do not trust the displayed plan, parsed atom arrays or the proposed partition."""
    require(p["selected_plan_id"] == scheme.PLAN and len(p["systems"]) == len(p["structures"]) == 3)
    for item in (p, *p["systems"], *p["structures"]):
        require(
            item.get("periodic", False) is False
            and item.get("cell", []) == []
            and encode(item.get("pbc", [False] * 3)) == encode([False] * 3)
            and not item.get("solvent_model")
        )
    for raw, st in zip(p["systems"], p["structures"], strict=True):
        require(raw["format"] == st["source"] == st["format"] == "xyz" and len(raw["text"]) <= 32768)
        require(len(st["atoms"]) <= 24 and not raw.get("solvent") and not st.get("solvent"))
        require(
            encode([raw[k] for k in ("charge", "multiplicity", "fragments")])
            == encode([st[k] for k in ("charge", "multiplicity", "fragments")])
        )
    plan = scheme.plan(p)
    require(encode(p["plans"]) == encode([plan]))
    structures = _run._structures(p, plan, "pyscf")
    atoms = [[e, pos] for e, pos in structures["s1"][0]]
    require(structures["s1"][0] == structures["s2"][0] + structures["s3"][0])
    sources = [digest(s["text"].encode()) for s in p["systems"]]
    return worker.job(atoms, plan["cp_fragments"], sources, p["id"])


def execute(data, rid, task, deadline):
    return _frontier.execute_field(
        data, rid, "pyscf-neutral-cp", LIMITS, task.stopped, deadline, progress=task.progress
    )


def replay(data, rid, files, *, error=None):
    require(re.fullmatch("[a-f0-9]{12}", rid))
    record = {
        "engine": "pyscf",
        "system_id": "s1",
        "method": data["method"],
        "basis": data["basis"],
        "reference": data["reference"],
        "grid_level": data["grid_level"],
        "threads": data["threads"],
        "input_sha256": digest(encode(data)),
        "cp_fragments": data["cp_fragments"],
        "geometry_sha256": data["geometry_sha256"],
        "source_sha256": data["source_sha256"],
        "reference_sha256": data["reference_sha256"],
        "medium": "gas",
        "warnings": scheme.LIMITS,
    }
    if error is not None:
        require(error in ERRORS and not files)
        return dict(
            record,
            status="failed",
            error=error,
            summary=ERRORS[error] + " 未给出能量或校正量。",
            values=[],
            steps=[],
        )
    require(files.keys() == LIMITS.keys() and all(0 < len(files[k]) <= n for k, n in LIMITS.items()))
    require(files["job.json"] == encode(data))
    versions, points = _li_basis.replay_points(data, rid, files, worker.points(data, rid))
    steps = [
        dict(point, label=point["key"], ghost_basis=bool(point["ghost"]), reference="RKS")
        for point in points
    ]
    energies = [s["energy_eh"] for s in steps]
    ab, a, ag, b, bg = energies
    raw = math.fsum((ab, -a, -b))
    cp = math.fsum((ab, -ag, -bg))
    values = [value(name + " 总能", e) for name, e in zip(NAMES, energies, strict=True)]
    for (key, label), v in zip(QUANTITIES, (raw, cp, cp - raw), strict=True):
        record[key + "_eh"] = v
        record[key + "_kj_mol"] = v * EH_KJ
        values.extend([value(label, v), value(label, v * EH_KJ, "kJ/mol")])
    return dict(
        record,
        status="success",
        summary=f"气相固定几何 5 次 SCF 均收敛。未校正 {raw * EH_KJ:+.6g}，CP 校正后 {cp * EH_KJ:+.6g} kJ/mol。",
        values=values,
        steps=steps,
        program_version=versions["pyscf"],
        versions=versions,
        energy_eh=ab,
        eh_to_kj_mol=EH_KJ,
        output_sha256=digest(files["output.log"]),
        receipt_sha256=digest(files["done.json"]),
    )
