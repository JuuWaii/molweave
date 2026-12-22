"""Small, unoptimized examples for verifying plan and file semantics only."""

from __future__ import annotations

import pytest

from molweave.chemistry import propose_plans, write_gaussian_inputs, write_periodic_inputs
from molweave.visual import prepare_structure

DIMER = """6
test dimer, deliberately interleaved atoms
O 0 0 0
O 2.9 0 0
H 0.9572 0 0
H 3.486 0 0.757
H -0.239 0.927 0
H 3.486 0 -0.757"""
NH3 = """4
planar ammonia, inversion TS guess
N 0 0 0
H 1.015 0 0
H -0.5075 0.879 0
H -0.5075 -0.879 0"""
SI = """silicon
1
5.43 0 0
0 5.43 0
0 0 5.43
Si
8
Direct
0 0 0
0 .5 .5
.5 0 .5
.5 .5 0
.25 .25 .25
.25 .75 .75
.75 .25 .75
.75 .75 .25"""


def system(text, fmt="xyz", role="primary", **extra):
    return {
        "name": "测试",
        "format": fmt,
        "role": role,
        "text": text,
        "fragments": [],
        "charge": 0,
        "multiplicity": 1,
        **extra,
    }


@pytest.fixture
def build():
    def project(direction, *systems, solvent=""):
        data = systems or [system("O", "smiles")]
        systems = [dict(s, id=f"s{i}") for i, s in enumerate(data, 1)]
        structures = [prepare_structure(s) for s in systems if s["format"] != "description"]
        return {
            "systems": systems,
            "structures": structures,
            "direction": direction,
            "solvent": solvent,
        }

    return project


@pytest.fixture
def water(build):
    return build(
        "水二聚体氢键结合能与频率", system(DIMER, role="complex", fragments=[[1, 3, 5], [2, 4, 6]])
    )


@pytest.fixture
def silicon(build):
    return build("晶体硅周期电子结构", system(SI, "poscar", "bulk"))


@pytest.fixture
def ammonia():
    return NH3


@pytest.fixture
def make_system():
    return system


@pytest.fixture
def render(tmp_path):
    def run(project, key=0):
        plans = propose_plans(project)
        p = plans[key] if isinstance(key, int) else next(x for x in plans if x["id"] == key)
        writer = write_periodic_inputs if "cp2k" in p["engines"] else write_gaussian_inputs
        folder = tmp_path / str(len(list(tmp_path.iterdir())))
        folder.mkdir()
        info = writer(dict(project, selected_plan_id=p["id"]), p, folder)
        files = {f["path"]: (folder / f["path"]).read_text(encoding="utf-8") for f in info["files"]}
        return p, files, info

    return run
