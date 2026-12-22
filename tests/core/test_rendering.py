from pathlib import Path

import pytest

from molweave import rendering, visual
from molweave.examples import EXAMPLES
from molweave.storage import Conflict


def test_field_provenance_and_last_success(monkeypatch):
    class Files:
        def file(self, project, f):
            return Path(f["path"])

    def artifact(rid, path, sid="s1"):
        return {
            "kind": "cube",
            "scope": "result",
            "quantity": "density",
            "run_id": rid,
            "system_id": sid,
            "path": f"results/{rid}/{path}",
        }

    def result(rid, status="success", plan="pbe0-svp"):
        return {
            "system_id": "s1",
            "source": "pyscf",
            "engine": "pyscf",
            "status": status,
            "plan_id": plan,
            "run_id": rid,
            "cube_fields": {"density": {}},
        }

    name = "output/s1-pyscf-density.cube"
    project = {
        "selected_plan_id": "pbe0-svp",
        "results": [result("one"), result("two"), result("failed", "failed")],
        "files": [
            artifact("one", name),
            artifact("two", name),
            artifact("two", name, "s2"),
            artifact("failed", name),
            artifact("upload", "cube/s1.cube"),
        ],
    }
    fields, source = rendering.grids(Files(), project, "s1")
    assert fields == {"density": Path("results/two/" + name)} and source == "two"
    assert rendering.grids(Files(), project, "s2") == ({}, None)
    project["files"].append(artifact("two", "cube/s1.cube"))
    with pytest.raises(Conflict):
        rendering.grids(Files(), project, "s1")
    project["selected_plan_id"] = "unrelated"
    assert rendering.grids(Files(), project, "s1") == ({}, None)
    monkeypatch.setenv("MOLWEAVE_PYMOL_PYTHON", "../untrusted.exe")
    assert not rendering.capabilities()["pymol"]["available"]


def test_output_vmd_script_references_only_matching_generated_xyz(tmp_path):
    st = visual.prepare_structure(dict(EXAMPLES[6]["systems"][0], id="s1"))
    project = {"structures": [st]}
    result = {
        "engine": "gaussian",
        "status": "success",
        "system_id": "s1",
        "xyz": st["xyz"],
        "values": [],
    }
    info = rendering.result_plots(project, {"id": "unit", "system_ids": ["s1"]}, [result], tmp_path)
    scripts = [tmp_path / f["path"] for f in info["files"] if f["kind"] == "tcl"]
    assert len(scripts) == 1 and "s1-r1-frame.xyz" in scripts[0].read_text()
    assert (tmp_path / "s1-r1-frame.xyz").exists()
