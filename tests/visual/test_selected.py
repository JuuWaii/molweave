"""Selected-frame provenance, real RDKit and archived xTB. External workers are opt-in."""

from __future__ import annotations

import csv
import json
import math
import os
import sys
from copy import deepcopy
from hashlib import sha256
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

from molweave import ensemble, visual
from molweave.visual import pymol_render, vmd
from tests.compute.test_tight import replay
from tests.ensemble.test_conformers import setup_project

EXE = Path(sys.executable)
LOCAL = {"geometry.xyz", "view.tcl", "measurements.csv", "geometry-a.png", "geometry-b.png"}


def _base(xyz):
    # Only the digest and count are derived from the real frame. IDs and time are fixtures.
    return {
        "source_run_id": "012345abc678",
        "recorded_at": "2026-12-26T11:00:00.000+00:00",
        "system_id": "s1",
        "atom_count": int(xyz.splitlines()[0]),
        "charge": 0,
        "multiplicity": 1,
        "xyz_sha256": sha256(xyz.encode()).hexdigest(),
        "partial": False,
        "rank": None,
        "rdkit_id": None,
        "representative_count": None,
        "relative_kcal_mol": None,
        "precision": None,
        "step": None,
        "max_force_eh_bohr": None,
    }


@pytest.fixture(scope="module")
def butane(tmp_path_factory):
    d = tmp_path_factory.mktemp("butane")
    p, plan = setup_project("CCCC")
    (row,) = ensemble.run_calculation(p, plan, d, engine="rdkit", inputs=[])["results"]
    assert row["status"] == "success"
    lines = (d / "s1-conformers.xyz").read_bytes().decode().splitlines(keepends=True)
    records = list(csv.DictReader((d / "s1-conformers.csv").read_text().splitlines()))
    n = int(lines[0]) + 2
    assert n == 16 and len(records) >= 2
    reps = []
    for i, r in enumerate(records):
        xyz = "".join(lines[i * n : (i + 1) * n])
        assert xyz.splitlines()[2:] != p["structures"][0]["xyz"].splitlines()[2:]
        g = _base(xyz)
        g.update(
            source="rdkit",
            plan_id=plan["id"],
            method=row["method"],
            basis=row["basis"],
            energy=float(r["MMFF94s_kcal_mol"]),
            energy_unit="kcal/mol",
            relative_kcal_mol=float(r["relative_kcal_mol"]),
            rdkit_id=int(r["rdkit_id"]),
            rank=i + 1,
            representative_count=len(records),
            label=f"RDKit 代表构象 #{i + 1}",
        )
        reps.append((xyz, g, float(r["dihedral_1-2-3-4_deg"])))
    return reps


def _check(out, folder, g, xyz, additional=()):
    assert set(out) == {"files", "figures", "analysis", "warnings"}
    assert (
        {f["path"] for f in out["files"]}
        == LOCAL | set(additional)
        == {f.name for f in folder.iterdir()}
    )
    assert {f["path"] for f in out["figures"]} == {p.name for p in folder.glob("*.png")}
    assert all(f["system_id"] == "s1" for f in out["figures"] + out["files"])
    assert (folder / "geometry.xyz").read_bytes() == xyz.encode()
    script = (folder / "view.tcl").read_text(encoding="ascii")
    assert "geometry.xyz" in script and "setbonds" in script and xyz.encode().hex() in script
    assert "s1.xyz" not in script and "exec " not in script and ".cube" not in script
    assert (
        g["source_run_id"] in out["analysis"] and "Å" in out["analysis"] and "自由能" in out["analysis"]
    )
    for f in out["figures"]:
        assert f["analysis"] == out["analysis"] and g["source_run_id"] in f["caption"]
        with Image.open(folder / f["path"]) as img:
            assert (
                img.width >= 2100
                and img.height >= 1440
                and img.info["dpi"][0] == pytest.approx(300, abs=0.01)
            )
            assert img.info["XYZ SHA256"] == g["xyz_sha256"]
            assert img.info["Title"] == f["title"] and img.info["Description"] == f["analysis"]
            img.verify()
    text = json.dumps(out, ensure_ascii=False, allow_nan=False)
    for denied in ("初猜", "输入几何", "输入坐标", "HOMO", "density", ".cube", "PRIVATE"):
        assert denied not in text and denied not in script
    return list(csv.DictReader((folder / "measurements.csv").read_text().splitlines()))


def test_butane_distinguishes_representatives_and_signed_torsions(tmp_path, butane, monkeypatch):
    def unexpected(*args):
        pytest.fail("local selection launched a renderer")

    monkeypatch.setattr(pymol_render, "_execute", unexpected)
    monkeypatch.setattr(vmd, "_execute", unexpected)
    for xyz, g, phi in butane:
        folder = tmp_path / str(g["rank"])
        folder.mkdir()
        before = deepcopy(g)
        out = visual.render_geometry(xyz, folder, geometry=g)
        assert g == before
        rows = _check(out, folder, g, xyz)
        angles = [row for row in rows if row["measurement"] == "dihedral"]
        (angle,) = angles
        assert [angle[k] for k in "ijkl"] == ["1", "2", "3", "4"]
        assert float(angle["value"]) == pytest.approx(phi, abs=1e-6)
        assert angle["unit"] == "degree"
        span = next(
            r for r in rows if r["i"] == "1" and r["j"] == "4" and r["measurement"] == "distance"
        )
        points = [list(map(float, line.split()[1:])) for line in xyz.splitlines()[2:]]
        assert float(span["value"]) == math.dist(points[0], points[3])
        assert f"{phi:+.2f}°" in out["analysis"] and "C1-C2-C3-C4" in out["analysis"]
        assert f"{g['relative_kcal_mol']:.6f} kcal/mol" in out["analysis"]
        assert all(g["label"] in f["title"] and "投影" in f["caption"] for f in out["figures"])
    assert (tmp_path / "1/geometry-a.png").read_bytes() != (tmp_path / "2/geometry-a.png").read_bytes()


def test_matching_script_rejects_other_xyz_even_with_identical_elements(tmp_path, butane):
    tk = pytest.importorskip("tkinter")
    xyz, g, _ = butane[1]
    folder = tmp_path / "two views [A]"
    folder.mkdir()
    out = visual.render_geometry(xyz, folder, geometry=g | {"partial": True})
    assert "部分成功" in out["analysis"]
    # Tcl only. The VMD calls are stubs, not evidence of Tachyon rendering.
    tcl = tk.Tcl()
    tcl.eval("""
        proc mol {op args} {if {$op eq "new"} {set ::loaded [lindex $args 0]; return 0}}
        proc atomselect {args} {return sel}
        proc sel {op args} {if {$op eq "num"} {return 14}}
        proc color {args} {}
        proc display {args} {}
        proc axes {args} {}
    """)
    script = str(folder / "view.tcl")
    tcl.call("source", script)
    assert Path(str(tcl.getvar("loaded"))).resolve() == (folder / "geometry.xyz").resolve()
    (folder / "geometry.xyz").write_bytes(butane[0][0].encode())
    tcl.eval("unset loaded")
    with pytest.raises(tk.TclError, match="does not match"):
        tcl.call("source", script)
    assert tcl.eval("info exists loaded") != "1"


@pytest.mark.parametrize("precision", ["standard", "tight"])
def test_relaxed_endpoint_from_verified_archive(tmp_path, monkeypatch, precision):
    source = tmp_path / "archive"
    source.mkdir()
    raw = replay(source, monkeypatch, precision=precision)
    assert raw["geometry_converged"] and raw["electronic_converged"]
    last = raw["trajectory"][-1]
    xyz = last["xyz"]
    assert xyz != raw["trajectory"][0]["xyz"]
    g = _base(xyz)
    label = "精细" if precision == "tight" else "标准"
    g.update(
        source="xtb-relax",
        plan_id="xtb-gfn2",
        precision=precision,
        step=last["step"],
        energy=last["energy_eh"],
        energy_unit="Eh",
        charge=raw["charge"],
        method=raw["method"],
        basis=raw["basis"],
        max_force_eh_bohr=last["max_force_eh_bohr"],
        label=f"GFN2-xTB {label}松弛末帧 · 第 {last['step']} 步",
    )
    folder = tmp_path / "frame"
    folder.mkdir()
    for changes in (
        {"rank": 1},
        {"step": -1},
        {"step": 121 if precision == "standard" else 241},
        {"step": False},
        {"precision": "unknown"},
        {"partial": True},
        {"max_force_eh_bohr": math.nan},
        {"max_force_eh_bohr": math.nextafter(raw["force_threshold_eh_bohr"], math.inf)},
        {"charge": g["charge"] + 2},
        {"energy_unit": "kcal/mol"},
        {"method": "MMFF94s"},
    ):
        with pytest.raises(ValueError):
            visual.render_geometry(xyz, folder, geometry=g | changes)
        assert not list(folder.iterdir())
    out = visual.render_geometry(xyz, folder, geometry=g)
    rows = _check(out, folder, g, xyz)
    assert (
        g["label"] in out["analysis"] and "Eh/bohr" in out["analysis"] and "极小值" in out["analysis"]
    )
    assert f"{g['energy']:.10f} Eh" in out["analysis"]
    assert rows and not any(r["measurement"] == "dihedral" for r in rows)


@pytest.mark.parametrize(
    "patch",
    [
        {"source": "xyz"},
        {"plan_id": "xtb-gfn2"},
        {"system_id": "s2"},
        {"rank": True},
        {"rank": 0},
        {"rank": 2},
        {"source_run_id": "../../abc123"},
        {"source_run_id": "A" * 12},
        {"atom_count": 15},
        {"charge": 2},
        {"multiplicity": 3},
        {"energy": math.inf},
        {"energy": True},
        {"relative_kcal_mol": 1.0},
        {"basis": "unknown"},
        {"xyz_sha256": "0" * 64},
        {"precision": "tight"},
        {"method": "GFN2-xTB"},
        {"partial": 1},
        {"rdkit_id": -1},
        {"fields": {"density": "PRIVATE.cube"}},
        {"path": "PRIVATE"},
        {"script": "PRIVATE"},
    ],
)
def test_reject_inconsistent_provenance_before_worker(tmp_path, monkeypatch, butane, patch):
    xyz, g, _ = butane[0]
    monkeypatch.setattr(pymol_render, "_execute", lambda *_: pytest.fail("unexpected launch"))
    with pytest.raises(ValueError):
        visual.render_geometry(xyz, tmp_path, geometry=g | patch, renderer="pymol", executable=EXE)
    assert not list(tmp_path.iterdir())


def test_invalid_xyz_even_with_updated_digest(tmp_path, butane):
    xyz, g, _ = butane[0]
    lines = xyz.splitlines()
    for bad in (
        xyz + xyz,
        xyz.strip().rsplit("\n", 1)[0],
        xyz.replace(lines[1], "[exec PRIVATE]"),
        xyz.replace(lines[1], 'Lattice="1 0 0 0 1 0 0 0 1"'),
        xyz.replace(lines[3], lines[2]),
        xyz.replace(lines[3], "C nan 0 0"),
        xyz.replace(lines[3], "C 1e5000 0 0"),
        xyz.replace(lines[3], "C 1 2 3 4"),
        xyz.replace(lines[2], "C 0 0 0; exec PRIVATE"),
    ):
        with pytest.raises(ValueError):
            visual.render_geometry(
                bad, tmp_path, geometry=g | {"xyz_sha256": sha256(bad.encode()).hexdigest()}
            )
        assert not list(tmp_path.iterdir())


def test_no_overwrite_or_silent_fallback(tmp_path, butane):
    xyz, g, _ = butane[0]
    for kwargs in (
        {"renderer": "script"},
        {"renderer": "pymol"},
        {"renderer": "vmd", "executable": Path("relative")},
        {"renderer": "pymol", "executable": tmp_path / "missing"},
        {"timeout": True},
        {"timeout": 121},
    ):
        with pytest.raises((ValueError, RuntimeError)):
            visual.render_geometry(xyz, tmp_path, geometry=g, **kwargs)
        assert not list(tmp_path.iterdir())
    target = tmp_path / "geometry.xyz"
    target.write_bytes(b"previous")
    with pytest.raises(ValueError):
        visual.render_geometry(xyz, tmp_path, geometry=g)
    assert target.read_bytes() == b"previous" and len(list(tmp_path.iterdir())) == 1


def _pattern():
    # A simple test pattern for inspecting the worker boundary, not a scientific figure.
    image = Image.new("RGB", (2400, 1800), "white")
    ImageDraw.Draw(image).ellipse((900, 400, 1500, 1000), fill="navy")
    return image


def test_pymol_preserves_precision_from_an_inherited_tight_frame(monkeypatch, tmp_path):
    # Synthetic metadata, not a result of the RDKit or xTB solver.
    xyz = "2\nMolWeave GFN2-xTB Angstrom charge=0 multiplicity=1\nH 0.10000000000001234 0 0\nH 0.8774444444444444 0 0\n"
    g = _base(xyz)
    g.update(
        source="xtb-relax",
        plan_id="rdkit-conformers",
        precision="tight",
        step=0,
        method="GFN2-xTB",
        basis="内置参数化原子轨道",
        energy=-1.0,
        energy_unit="Eh",
        max_force_eh_bohr=1e-5,
        label="PRIVATE",
    )

    def render(exe, work, timeout):
        assert exe == EXE and timeout == 19
        assert sorted(p.name for p in work.iterdir()) == ["job.json"]
        job = json.loads((work / "job.json").read_bytes())
        assert "PRIVATE" not in str(job) and g["source_run_id"] not in str(job)
        assert job["atoms"] == [
            ["H", [0.10000000000001234, 0.0, 0.0]],
            ["H", [0.8774444444444444, 0.0, 0.0]],
        ]
        assert not job["fields"] and not job["cell"] and set(job["views"]) == {"structure"}
        for i in range(2):
            _pattern().save(work / f"structure-{i}.png")
        return "3.2.0"

    monkeypatch.setattr(pymol_render, "_execute", render)
    out = visual.render_geometry(
        xyz, tmp_path, geometry=g, renderer="pymol", executable=EXE, timeout=19
    )
    _check(out, tmp_path, g, xyz, ["pymol-a.png", "pymol-b.png"])
    assert "精细松弛末帧 · 第 0 步" in out["analysis"] and "MMFF" not in out["analysis"]
    assert out["figures"][0]["path"] == "pymol-a.png"


def test_vmd_uses_matching_frame_and_isolated_directory(tmp_path, monkeypatch, butane):
    xyz, g, _ = butane[1]

    def render(exe, work, timeout):
        assert exe == EXE and timeout == 120
        assert {p.name for p in work.iterdir()} == {"geometry.xyz", "render.tcl", "empty.tcl"}
        assert (work / "geometry.xyz").read_bytes() == xyz.encode()
        script = (work / "render.tcl").read_text(encoding="ascii")
        assert "TachyonInternal frame.tga" in script and "geometry.xyz" in script
        assert xyz.encode().hex() in script and ".cube" not in script
        _pattern().save(work / "frame.tga")

    monkeypatch.setattr(vmd, "_execute", render)
    out = visual.render_geometry(xyz, tmp_path, geometry=g, renderer="vmd", executable=EXE)
    _check(out, tmp_path, g, xyz, ["vmd.png"])
    assert out["figures"][0]["path"] == "vmd.png"


@pytest.mark.parametrize("renderer", ["pymol", "vmd"])
def test_external_failure_does_not_publish_local_substitutes(tmp_path, monkeypatch, butane, renderer):
    xyz, g, _ = butane[0]

    def incomplete(exe, work, timeout):
        if renderer == "pymol":
            _pattern().save(work / "structure-0.png")
            return "3.2.0"
        raise RuntimeError("VMD 超时")

    monkeypatch.setattr(pymol_render if renderer == "pymol" else vmd, "_execute", incomplete)
    with pytest.raises(RuntimeError, match="缺失|超时"):
        visual.render_geometry(xyz, tmp_path, geometry=g, renderer=renderer, executable=EXE)
    assert not list(tmp_path.iterdir())


@pytest.mark.skipif(os.getenv("MOLWEAVE_TEST_PYMOL") != "1", reason="需单独授权本机 PyMOL")
def test_optional_local_pymol(tmp_path, butane):
    xyz, g, _ = butane[1]
    exe = Path(os.environ["MOLWEAVE_PYMOL_PYTHON"])
    out = visual.render_geometry(xyz, tmp_path, geometry=g, renderer="pymol", executable=exe)
    _check(out, tmp_path, g, xyz, ["pymol-a.png", "pymol-b.png"])
    assert "PyMOL" in out["figures"][0]["title"]
