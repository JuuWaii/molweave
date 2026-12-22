"""Offline plot checks. Marker patterns and process stand-ins are test data only."""

import csv
import json
import math
import subprocess
import sys
import xml.etree.ElementTree as ET
from copy import deepcopy
from pathlib import Path

import pytest
from PIL import Image

from molweave import visual
from molweave.visual import vmd


def structure():
    return visual.prepare_structure(
        {
            "id": "s1",
            "format": "smiles",
            "name": "[exit] <script>",
            "text": "O.O",
            "charge": 0,
            "multiplicity": 1,
        }
    )


def result(**fields):
    return {
        "engine": "gaussian",
        "system_id": "s1",
        "status": "success",
        "source": "import",
        "method": "test",
        "basis": "test",
        "warnings": [],
        "values": [],
        **fields,
    }


def artifacts(tmp_path, *results):
    out = visual.render_results(
        {"structures": [structure()]}, {"system_ids": ["s1"]}, list(results), tmp_path
    )
    json.dumps(out, allow_nan=False)
    assert {row["path"] for row in out["files"]} == {p.name for p in tmp_path.iterdir()}
    return out


def text_of_svg(path):
    doc = ET.parse(path)
    return " ".join(doc.getroot().itertext())


def test_views_and_offline_by_default(tmp_path, monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("unexpected subprocess")

    monkeypatch.setattr(subprocess, "Popen", forbidden)
    s = structure()
    original = deepcopy(s)
    out = visual.render_structure(s, tmp_path)
    assert original == s
    assert len(out["figures"]) == 2
    assert out["figures"][0]["rotation"] != out["figures"][1]["rotation"]
    assert {f["kind"] for f in out["files"]} >= {"png", "svg", "tcl", "xyz", "csv"}
    for fig in out["figures"]:
        assert "初猜" in fig["caption"]
        assert "O1–H2···O4" in fig["analysis"] and "1.9428" in fig["analysis"]
        with Image.open(tmp_path / fig["path"]) as img:
            assert img.format == "PNG" and img.size == (2880, 1680)
            assert img.info["dpi"][0] == pytest.approx(300, abs=0.01)
            assert min(lo for lo, _ in img.getextrema()) < 30
        title = text_of_svg((tmp_path / fig["path"]).with_suffix(".svg"))
        assert "Å" in title and "H-bond candidate" in title and "INITIAL GUESS" in title
        assert "<script>" not in title
    script = (tmp_path / "s1-view.tcl").read_text()
    assert "s1.xyz" in script and "autobonds off" in script and "$sel setbonds" in script
    assert "render Tachyon" not in script and "[exit]" not in script
    assert (tmp_path / "s1.xyz").read_text() == s["xyz"]


def test_cell_and_frame_export(tmp_path):
    s = visual.prepare_structure(
        {"id": "s1", "format": "xyz", "text": '1\nLattice="4 0 0 0 4 0 0 0 6" pbc="T T F"\nSi 1 2 3'}
    )
    out = visual.render_structure(s, tmp_path)
    assert "96.000 Å³" in out["figures"][0]["analysis"]
    assert (tmp_path / "s1-view.tcl").read_text().count("graphics $mw line") == 12
    assert 'pbc="T T F"' in (tmp_path / "s1.xyz").read_text()
    assert len(out["figures"]) == 2


def test_symlink_and_traversal(tmp_path):
    with pytest.raises(ValueError):
        visual.render_structure(dict(structure(), id="../s1"), tmp_path)
    target = tmp_path / "keep"
    target.write_text("keep")
    try:
        (tmp_path / "s1.xyz").symlink_to(target)
    except OSError:
        pytest.skip("local platform does not support symbolic links")
    with pytest.raises(ValueError):
        visual.render_structure(structure(), tmp_path)
    assert target.read_text() == "keep"


def test_numeric_replay(tmp_path):
    # Published cclib Gaussian 16 sample values, provenance and checksums in the module README.
    fixtures = json.loads(Path(__file__).with_name("spectra.json").read_text())
    r1 = result(**fixtures["raman"])
    r2 = result(**fixtures["td"])
    out = artifacts(tmp_path, r1, r2)
    assert len(out["figures"]) == 4
    analysis = " ".join(f["analysis"] for f in out["figures"])
    assert all(s in analysis for s in ("3396.53", "1740.06", "230.68", "0.19050 Eh"))
    assert all("外部导入" in f["caption"] for f in out["figures"])
    assert "Wavenumber" in text_of_svg(tmp_path / "s1-r1-ir.svg")
    assert "Raman activity" in text_of_svg(tmp_path / "s1-r1-raman.svg")
    with (tmp_path / "s1-r1-vibrations.csv").open(newline="") as fp:
        rows = list(csv.reader(fp))
    assert len(rows) == 55
    for index, row in enumerate(rows[1:]):
        assert list(map(float, row[1:])) == [
            r1[key][index] for key in ("frequencies", "ir_intensities", "raman_activities")
        ]


def test_interaction_energy_replay(tmp_path):
    # Measured fixed-geometry HF/STO-3G dimer values, from the local compute test evidence.
    r = result(
        engine="pyscf",
        method="HF",
        basis="STO-3G",
        source="pyscf",
        interaction_kj_mol=-20.85698006446845,
        interaction_cp_kj_mol=-5.976399284886453,
        bsse_kj_mol=14.880580779581996,
    )
    out = artifacts(tmp_path, r)
    assert len(out["figures"]) == 1
    assert "-5.9764" in out["figures"][0]["analysis"]
    assert "Counterpoise" in text_of_svg(tmp_path / "s1-r1-interaction.svg")


def test_failed_missing_and_mismatched_inputs(tmp_path):
    out = artifacts(
        tmp_path,
        result(status="failed", frequencies=[1]),
        result(status="partial", frequencies=[1]),
        result(system_id="s2", interaction_kj_mol=3.5),
        result(xyz="1\n\nH 0 0 0", frequencies=[float("nan")]),
        result(force_vectors_au=[[1, 2, 3]]),
        result(force_vectors_au=[[1, 2]]),
        result(scf_history_eh=[float("inf")]),
    )
    assert not out["figures"] and not out["files"] and out["warnings"]


def test_no_invented_intensities(tmp_path):
    r = result(frequencies=[-3, 25.0, 1500], ir_intensities=[0.1, 0.2])
    out = artifacts(tmp_path, r)
    assert out["warnings"] and len(out["figures"]) == 1
    fig = out["figures"][0]
    assert "无强度" in fig["caption"] and "负频率 1 个" in fig["analysis"]
    assert "NO INTENSITY DATA" in text_of_svg(tmp_path / "s1-r1-modes.svg")


def test_result_xyz_for_whole_structure(tmp_path):
    frame = structure()["xyz"]
    out = artifacts(tmp_path, result(xyz=frame))
    assert len(out["figures"]) == 2
    assert all("计算输出坐标" in f["caption"] for f in out["figures"])
    assert (tmp_path / "s1-r1-frame.xyz").read_text() == frame


def test_detached_comparison_images_keep_origin(tmp_path):
    """Synthetic values exercise the validated plotting copy, never a project calculation."""
    s = structure()
    project = {"structures": [s]}
    plan = {"id": "external-test", "system_ids": ["s1"], "method": "CCSD(T)", "basis": "STO-3G"}
    copy = result(
        comparison=True,
        association="comparison",
        parser_status="success",
        plan_id=plan["id"],
        normal_termination=True,
        method=plan["method"],
        basis=plan["basis"],
        xyz=s["xyz"],
        charge=0,
        multiplicity=1,
        atom_count=6,
        scf_method="RHF",
        values=[
            {"label": "SCF", "value": -1.0, "unit": "Eh"},
            {"label": "Alpha HOMO", "value": -0.4, "unit": "Eh"},
            {"label": "Alpha LUMO", "value": 0.1, "unit": "Eh"},
        ],
        frequencies=[1, 2, 3],
        ir_intensities=[0, 0, 1],
        raman_activities=[2, 1, 3],
    )
    for bad in (
        {"comparison": False},
        {"status": "partial"},
        {"association": "mismatch"},
        {"source": "pyscf"},
        {"parser_status": "failed"},
        {"normal_termination": False},
        {"charge": None},
        {"multiplicity": 3},
        {"values": []},
        {"basis": "unknown"},
        {"method": "B3LYP"},
        {"atom_count": 5},
        {"xyz": s["xyz"].replace("O", "S")},
        {"xyz": None},
    ):
        blocked = visual.render_results(project, plan, [copy | bad], tmp_path)
        assert not blocked["files"] and not blocked["figures"]
    out = visual.render_results(project, plan, [copy, result(frequencies=[4])], tmp_path)
    assert len(out["figures"]) == 6
    for row in out["files"] + out["figures"]:
        assert bool(row.get("comparison")) == row["path"].startswith("s1-r1-")
    expected = "外部对照·非所选方案 · CCSD(T)/STO-3G"
    for fig in out["figures"]:
        path = tmp_path / fig["path"]
        svg = text_of_svg(path.with_suffix(".svg"))
        with Image.open(path) as img:
            if fig.get("comparison"):
                assert img.info["Title"] == expected and expected in svg
                assert "EXTERNAL COMPARISON" in svg and "CCSD(T)/STO-3G" in fig["caption"]
                if path.name.endswith("-levels.png"):
                    assert "RHF" in fig["caption"] and "RHF" in svg
                assert img.size == (2880, 1824) and img.getpixel((10, 10)) == (21, 46, 66)
            else:
                assert "Title" not in img.info and "EXTERNAL COMPARISON" not in svg
                assert img.size == (2880, 1680)


def test_scf_and_forces_synthetic_layout(tmp_path):
    # Constructed scalar/vector arrays for arithmetic and label tests, not reference calculations.
    r = result(
        engine="cp2k",
        scf_history_eh=[-1, -1.25, -1.26],
        force_vectors_au=[[0, 0, 0], [3, -4, 0]] + [[0, 0, 0]] * 4,
    )
    out = artifacts(tmp_path, r)
    assert len(out["figures"]) == 2
    content = "".join(f["analysis"] for f in out["figures"])
    assert "序号 2" in content and "5 Eh/bohr" in content and "-0.01 Eh" in content
    with (tmp_path / "s1-r1-scf.csv").open(newline="") as fp:
        rows = list(csv.reader(fp))[1:]
    assert [float(row[-1]) for row in rows] == pytest.approx([0.26, 0.01, 0])
    assert "Eh bohr^-1" in text_of_svg(tmp_path / "s1-r1-forces.svg")


def test_no_near_zero_crash(tmp_path):
    out = artifacts(
        tmp_path,
        result(scf_history_eh=[0], force_vectors_au=[[0.0] * 3] * 6),
        result(frequencies=[1400], ir_intensities=[0]),
    )
    assert len(out["figures"]) == 3
    assert all(math.isfinite((tmp_path / f["path"]).stat().st_size) for f in out["figures"])


def test_vmd_rejects_missing_executable(tmp_path):
    with pytest.raises(RuntimeError, match="VMD"):
        visual.run_vmd(structure(), tmp_path, executable=Path("vmd"))


def test_vmd_explicit_execution_mock(tmp_path, monkeypatch):
    def fake_popen(command, *, cwd, env, shell, **kwargs):
        assert shell is False and command[0] == sys.executable
        assert "-dispdev" in command and command[-1] == "render.tcl"
        assert env["HOME"] == str(cwd) and "PRIVATE_EXAMPLE" not in env
        assert (cwd / "s1.xyz").read_text() == structure()["xyz"]
        assert "TachyonInternal frame.tga {}" in (cwd / "render.tcl").read_text()
        # Test-only validation pattern, never a molecular rendering.
        marker = Image.new("RGB", (128, 128), "white")
        marker.putpixel((3, 4), (1, 0, 0))
        marker.save(cwd / "frame.tga", format="TGA")

        class Child:
            def wait(self, timeout):
                return 0

        return Child()

    monkeypatch.setenv("PRIVATE_EXAMPLE", "test")
    monkeypatch.setattr(vmd.subprocess, "Popen", fake_popen)
    out = visual.run_vmd(structure(), tmp_path, executable=Path(sys.executable))
    assert len(out["figures"]) == 1
    assert list(tmp_path.iterdir()) == [tmp_path / "s1-vmd.png"]


def test_vmd_invalid_tga(tmp_path, monkeypatch):
    monkeypatch.setattr(
        vmd, "_execute", lambda exe, work, timeout: (work / "frame.tga").write_bytes(b"bad")
    )
    with pytest.raises(RuntimeError, match="解码"):
        visual.run_vmd(structure(), tmp_path, executable=Path(sys.executable))
    assert not list(tmp_path.iterdir())


def test_incomplete_cp2k_only_scf_diagnostic(tmp_path):
    r = result(
        engine="cp2k",
        status="partial",
        scf_history_eh=[-5, -5],
        scf_steps=2,
        scf_converged=True,
        normal_termination=True,
        force_vectors_au=[[1, 2, 3]] * 6,
    )
    out = artifacts(
        tmp_path,
        r,
        dict(r, scf_steps=3),
        dict(r, association="mismatch"),
        dict(r, normal_termination=False),
        dict(r, scf_converged=False),
    )
    assert len(out["figures"]) == 1
    assert "记录不完整" in out["figures"][0]["title"]
    assert "INCOMPLETE OUTPUT" in text_of_svg(tmp_path / "s1-r1-diagnostic-scf.svg")
    assert not any("forces" in f["path"] for f in out["files"])


def test_atomic_series_sign_and_numbering(tmp_path):
    r = result(
        mulliken_charges_e=[-0.5, 0.25, 0.25, -0.4, 0.2, 0.2],
        nmr=[
            {"atom": 1, "element": "O", "shielding_ppm": 2},
            {"atom": 4, "element": "O", "shielding_ppm": 3},
        ],
    )
    out = artifacts(tmp_path, r)
    assert len(out["figures"]) == 2
    assert "氧化态" in out["figures"][0]["analysis"]
    assert "化学位移" in out["figures"][1]["analysis"]
    assert "输出原子 4" in out["figures"][1]["analysis"]
    assert (tmp_path / "s1-r1-shielding.csv").read_text().splitlines()[-1] == "4,3"


def test_unpaired_atomic_series(tmp_path):
    out = artifacts(
        tmp_path,
        result(mulliken_charges_e=[0.3, -0.3], nmr=[{"atom": 2, "element": "C", "shielding_ppm": 12}]),
    )
    assert len(out["warnings"]) == 2 and not out["files"]
