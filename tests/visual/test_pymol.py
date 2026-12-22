"""No engine is installed or launched. Constructed arrays are numerical fixtures only."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageDraw

from molweave import visual
from molweave.visual import pymol_render as render

EXE = Path(sys.executable)


def sample():
    return visual.prepare_structure(
        {
            "id": "s1",
            "format": "xyz",
            "name": "[exec BAD]",
            "text": "1\nBAD\nHe 0 0 0",
            "charge": 0,
            "multiplicity": 1,
        }
    )


def fixture(path, kind, *, edge=False):
    # Regular grid with a few marker voxels. No atomistic calculation is represented here.
    title = "Orbital" if kind == "orbital" else "Electron density"
    header = f"""{title} synthetic test only
PySCF Version: test marker
1 -3 -3 -3
49 0.125 0 0
49 0 0.125 0
49 0 0 0.125
2 0 0 0 0
"""
    grid = np.zeros((49, 49, 49))
    grid[24, 24, 24] = 0.3
    if edge:
        grid[0, 4, 7] = 0.01
    if kind == "orbital":
        grid[24, 12, 24] = -0.2
    lines = [" ".join(map(str, row)) for row in grid.reshape(-1, 49)]
    path.write_text(header + "\n".join(lines) + "\n", encoding="ascii")
    return path


def test_both_fields_and_geometry_without_forwarding_input(tmp_path, monkeypatch):
    fields = {
        "density": fixture(tmp_path / "s1-pyscf-density.cube", "density", edge=True),
        "orbital": fixture(tmp_path / "s1-pyscf-homo.cube", "orbital"),
    }
    out = tmp_path / "out"
    out.mkdir()

    def fake(exe, work, timeout):
        assert exe == EXE and timeout == 120
        job = (work / "job.json").read_text()
        assert "BAD" not in job and ".cube" not in job
        assert json.loads(job)["atoms"] == [["He", [0, 0, 0]]]
        a = np.load(work / "density.npy", allow_pickle=False)
        assert a.shape == (49, 49, 49) and a[0, 4, 7] == 0.01
        # A software test pattern, never returned outside this temporary test.
        im = Image.new("RGB", (2400, 1800), "white")
        ImageDraw.Draw(im).rectangle((500, 500, 900, 900), fill="black")
        for kind, views in json.loads(job)["views"].items():
            for i, _ in enumerate(views):
                im.save(work / f"{kind}-{i}.png")
        return "3.2.0a"

    monkeypatch.setattr(render, "_execute", fake)
    result = visual.run_pymol(sample(), out, executable=EXE, fields=fields)
    record = json.loads((out / "s1-pymol.json").read_text())
    assert record["fields"]["orbital"]["levels"] == [0.04, -0.04]
    assert record["fields"]["density"]["levels"] == [0.004]
    assert record["fields"]["density"]["abs_peak"]["nearest_atom"] == "He1"
    assert len(result["figures"]) == 5
    assert {f["path"] for f in result["files"]} == {p.name for p in out.iterdir()}
    notes = " ".join(f["caption"] for f in result["figures"])
    assert "e/bohr³" in notes and "bohr^(-3/2)" in notes and "相位" in notes
    assert any("截断" in w for w in result["warnings"])


def test_worker_command_is_fixed(tmp_path, monkeypatch):
    def popen(args, *, cwd, shell, env, **options):
        assert args[:3] == [str(EXE), "-I", "-B"] and len(args) == 4
        assert Path(args[-1]).name == "_pymol_worker.py" and Path(args[-1]).is_absolute()
        assert shell is False and env["HOME"] == str(cwd)
        assert "PRIVATE_EXAMPLE" not in env and "PYTHONPATH" not in env
        (cwd / "state.json").write_text('{"stage":"import"}')

        class Child:
            def wait(self, timeout):
                return 1

        return Child()

    monkeypatch.setattr(render.subprocess, "Popen", popen)
    monkeypatch.setenv("PRIVATE_EXAMPLE", "secret")
    with pytest.raises(RuntimeError, match="不能加载 PyMOL"):
        visual.run_pymol(sample(), tmp_path, executable=EXE)
    assert not list(tmp_path.iterdir())


def test_timeout(tmp_path, monkeypatch):
    stopped = []

    class Child:
        pid = 99999

        def wait(self, timeout):
            if not stopped:
                raise subprocess.TimeoutExpired("test", timeout)
            return -1

        def kill(self):
            stopped.append(True)

    monkeypatch.setattr(render.subprocess, "Popen", lambda *a, **kw: Child())
    if os.name != "nt":
        monkeypatch.setattr(render.os, "killpg", lambda pid, sig: stopped.append(pid))
    with pytest.raises(RuntimeError, match="超过 2 秒"):
        visual.run_pymol(sample(), tmp_path, executable=EXE, timeout=2)
    assert stopped and not list(tmp_path.iterdir())


def test_invalid_job_never_launches(tmp_path, monkeypatch):
    monkeypatch.setattr(render, "_execute", lambda *args: pytest.fail("unexpected process"))
    for fields in (
        {"other": EXE},
        {"orbital": Path("input.cube")},
        {"density": str(EXE)},
        {"orbital": EXE, "density": tmp_path / "s1-pyscf-density.cube"},
    ):
        with pytest.raises(ValueError):
            visual.run_pymol(sample(), tmp_path, executable=EXE, fields=fields)
    with pytest.raises(RuntimeError):
        visual.run_pymol(sample(), tmp_path, executable=Path("python"))
    with pytest.raises(ValueError):
        visual.run_pymol(sample(), tmp_path, executable=EXE, timeout=True)
    s = sample()
    s["atoms"][0]["element"] = "He;BAD"
    with pytest.raises(ValueError):
        visual.run_pymol(s, tmp_path, executable=EXE)


def test_grid_provenance_and_geometry(tmp_path, monkeypatch):
    monkeypatch.setattr(render, "_execute", lambda *args: pytest.fail("unexpected process"))
    file = fixture(tmp_path / "s1-pyscf-density.cube", "density")
    s = sample()
    s["atoms"][0]["x"] = 0.001
    with pytest.raises(ValueError, match="坐标"):
        visual.run_pymol(s, tmp_path, executable=EXE, fields={"density": file})
    file.write_text(file.read_text().replace("PySCF Version:", "imported"), encoding="ascii")
    with pytest.raises(ValueError, match="来源"):
        visual.run_pymol(sample(), tmp_path, executable=EXE, fields={"density": file})


def test_single_phase_and_blank_result(tmp_path, monkeypatch):
    file = fixture(tmp_path / "s1-pyscf-homo.cube", "orbital")
    file.write_text(file.read_text().replace("-0.2", "-0.001"), encoding="ascii")

    def blank(exe, work, timeout):
        assert json.loads((work / "job.json").read_text())["fields"]["orbital"]["levels"] == [0.04]
        Image.new("RGB", (2400, 1800), "white").save(work / "structure-0.png")
        return "3.2.0a"

    monkeypatch.setattr(render, "_execute", blank)
    with pytest.raises(RuntimeError, match="空白"):
        visual.run_pymol(sample(), tmp_path, executable=EXE, fields={"orbital": file})
