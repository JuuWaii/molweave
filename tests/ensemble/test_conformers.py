"""Real offline RDKit calculations plus explicit fault injection for rejected samples."""

import csv
import io
import json
import subprocess
from copy import deepcopy

import numpy as np
import pytest
from PIL import Image
from rdkit import Chem
from rdkit.Chem import rdForceFieldHelpers as ff
from rdkit.Chem import rdMolTransforms

from molweave.ensemble import _conformers, _sample, analyze_trajectory, rdkit_ready, run_calculation
from molweave.visual import prepare_structure


def system(text="CCCC", **changes):
    return dict(
        {
            "id": "s1",
            "role": "primary",
            "text": text,
            "format": "smiles",
            "charge": 0,
            "multiplicity": 1,
            "fragments": [],
        },
        **changes,
    )


def setup_project(text="CCCC"):
    s = system(text)
    plan = {
        "id": "rdkit-conformers",
        "ready": True,
        "system_ids": ["s1"],
        "engines": ["rdkit"],
        "method": "ETKDGv3 + MMFF94s",
        "basis": "分子力场，无轨道基组",
    }
    p = {"systems": [s], "structures": [prepare_structure(s)], "selected_plan_id": plan["id"]}
    return p, plan


@pytest.mark.parametrize(
    "text",
    [
        "",
        "O",
        "C.O",
        "C.C",
        "[CH3]",
        "C[Na]",
        "[Na+].[O-]C",
        "[Cu]",
        "[13CH4]",
        "[CH4:3]",
        "C*",
        "C>O",
        "C~O",
        "C|foo",
        "CC arbitrary",
        "C1CC",
        "C(C)(F)(N)(Cl)O",
        "CC(O)C(=O)O",
        "CC=CC",
        "C/C=CC",
        "C[C@](O)(C)C",
        "CC=C=CC",
        "C" * 14,
        "C" * 41,
        "C" * 513,
    ],
)
def test_unsupported_smiles(text):
    assert not rdkit_ready(system(text))


@pytest.mark.parametrize(
    "changes",
    [
        {"multiplicity": None},
        {"multiplicity": 2},
        {"multiplicity": True},
        {"charge": None},
        {"charge": 1},
        {"charge": False},
        {"format": "xyz"},
        {"fragments": [[1], [2]]},
        {"role": "macromolecule"},
        {"role": "surface"},
        {"role": "ts"},
        {"text": None},
    ],
)
def test_ineligible_state(changes):
    assert not rdkit_ready(system(**changes))


def test_preflight_never_samples(monkeypatch):
    monkeypatch.setattr(_sample.rdDistGeom, "EmbedMultipleConfs", lambda *a: pytest.fail("采样"))
    monkeypatch.setattr(subprocess, "run", lambda *a, **kw: pytest.fail("进程"))
    for text in ("CCCC", "CCO", "C/C=C/C", "C[C@H](O)C(=O)O", "C1CCCCC1", "c1ccccc1"):
        s = system(text)
        before = deepcopy(s)
        assert rdkit_ready(s)
        assert s == before
    monkeypatch.setattr(ff, "MMFFGetMoleculeProperties", lambda *a, **kw: None)
    assert not rdkit_ready(system())


def test_butane_rotation_and_energies_recomputed_from_sdf(tmp_path):
    p, plan = setup_project()
    before = deepcopy((p, plan))
    out = run_calculation(p, plan, tmp_path, engine="rdkit", inputs=[])
    assert (p, plan) == before
    json.dumps(out, allow_nan=False)
    (result,) = out["results"]
    assert result["status"] == "success" and result["engine"] == "rdkit"
    assert "旁式" in result["summary"] and "反式" in result["summary"]
    assert result["parameters"]["seed"] == 1729
    assert {f["path"] for f in out["files"]} == {item.name for item in tmp_path.iterdir()}
    assert {f["kind"] for f in out["files"]} == {"csv", "png", "svg", "tcl", "xyz", "sdf"}
    with Image.open(tmp_path / out["figures"][0]["path"]) as image:
        assert image.size == (2880, 1680)
    script = (tmp_path / "s1-conformers-view.tcl").read_text()
    assert "s1-conformers.xyz" in script and "setbonds" in script
    rows = list(csv.DictReader((tmp_path / "s1-conformers.csv").read_text().splitlines()))
    raw = list(csv.DictReader((tmp_path / "s1-conformers-audit.csv").read_text().splitlines()))
    assert len(raw) == 24 and all(r["mmff_code"] == "0" for r in raw)
    assert sum(r["duplicate"] == "True" for r in raw) == 21
    sdf = io.BytesIO((tmp_path / "s1-conformers.sdf").read_bytes())
    mols = list(Chem.ForwardSDMolSupplier(sdf, removeHs=False))
    assert len(mols) == len(rows) == 3
    torsions = []
    for mol, row in zip(mols, rows, strict=True):
        assert Chem.MolToSmiles(Chem.RemoveHs(mol)) == "CCCC"
        theta = rdMolTransforms.GetDihedralDeg(mol.GetConformer(), 0, 1, 2, 3)
        torsions.append(theta)
        assert abs(theta) == pytest.approx(abs(float(row["dihedral_1-2-3-4_deg"])), abs=0.02)
        props = ff.MMFFGetMoleculeProperties(mol, mmffVariant="MMFF94s")
        energy = ff.MMFFGetMoleculeForceField(mol, props).CalcEnergy()
        assert energy == pytest.approx(float(row["MMFF94s_kcal_mol"]), abs=1e-3)
    assert abs(torsions[0]) == pytest.approx(180, abs=1)
    assert sorted(torsions[1:]) == pytest.approx([-65, 65], abs=2)
    assert [float(r["relative_kcal_mol"]) for r in rows] == pytest.approx([0, 0.782, 0.782], abs=0.01)
    assert (
        (tmp_path / "s1-conformers.xyz")
        .read_bytes()
        .startswith((tmp_path / "s1-conformers-lowest.xyz").read_bytes())
    )
    replica = tmp_path / "副本 run"
    replica.mkdir()
    run_calculation(p, plan, replica, inputs=[])
    assert (tmp_path / "s1-conformers.csv").read_bytes() == (replica / "s1-conformers.csv").read_bytes()
    analyzed = tmp_path / "reimport"
    analyzed.mkdir()
    replay = analyze_trajectory(p, plan, analyzed, text=(tmp_path / "s1-conformers.xyz").read_text())
    assert replay["results"][0]["values"][0]["value"] == 3
    frames = list(csv.DictReader((analyzed / "s1-trajectory.csv").read_text().splitlines()))
    assert float(frames[0]["Rg_A"]) > max(float(frame["Rg_A"]) for frame in frames[1:])


@pytest.mark.parametrize("smiles", ["C[C@@H](O)C(=O)O", "C/C=C/C", "C/C=C\\C", "c1ccccc1"])
def test_stereochemistry_sdf_roundtrip(tmp_path, smiles):
    p, plan = setup_project(smiles)
    info = run_calculation(p, plan, tmp_path, inputs=[])
    assert info["results"][0]["status"] == "success"
    sdf = io.BytesIO((tmp_path / "s1-conformers.sdf").read_bytes())
    mols = list(Chem.ForwardSDMolSupplier(sdf))
    assert mols
    for mol in mols:
        Chem.RemoveStereochemistry(mol)
        Chem.AssignStereochemistryFrom3D(mol)
        assert Chem.MolToSmiles(mol) == Chem.MolToSmiles(Chem.MolFromSmiles(smiles))


def test_reject_mismatches_before_any_worker(tmp_path, monkeypatch):
    p, plan = setup_project()
    monkeypatch.setattr(_conformers, "_worker", lambda *a: pytest.fail("不应启动工作进程"))
    st = p["structures"][0]
    bad_atom = {**st["atoms"][0], "x": float("nan")}
    for changes in (
        {"engines": ["gaussian"]},
        {"ready": False},
        {"id": "fake"},
        {"method": "HF"},
        {"basis": "STO-3G"},
        {"system_ids": ["s2"]},
    ):
        with pytest.raises(ValueError):
            run_calculation(p, {**plan, **changes}, tmp_path, inputs=[])
    for changes in (
        {"systems": p["systems"] * 2},
        {"selected_plan_id": None},
        {"solvent": "water"},
        {"structures": []},
        {"systems": [system("CC=CC")]},
        *(
            {"structures": [{**st, **edit}]}
            for edit in (
                {"atoms": st["atoms"][1:]},
                {"atoms": [bad_atom, *st["atoms"][1:]]},
                {"bonds": []},
                {"periodic": True},
                {"charge": 1},
                {"multiplicity": None},
            )
        ),
    ):
        with pytest.raises(ValueError):
            run_calculation({**p, **changes}, plan, tmp_path, inputs=[])
    for kw in (
        {"inputs": [tmp_path]},
        {"engine": "other"},
        {"timeout": 0},
        {"timeout": True},
        {"timeout": 301},
    ):
        with pytest.raises(ValueError):
            run_calculation(p, plan, tmp_path, **{"inputs": [], **kw})
    assert not any(tmp_path.iterdir())


def test_native_failure_paths(monkeypatch, tmp_path):
    p, plan = setup_project()
    monkeypatch.setenv("MW_TEST_PRIVATE", "do-not-pass")

    def timeout(args, **kw):
        assert kw["timeout"] == 4 and kw["shell"] is False and kw["input"] == b"CCCC"
        assert "MW_TEST_PRIVATE" not in kw["env"]
        assert "CCCC" not in args and "-I" in args
        raise subprocess.TimeoutExpired(args, 4)

    monkeypatch.setattr(subprocess, "run", timeout)
    with pytest.raises(RuntimeError, match="超时"):
        run_calculation(p, plan, tmp_path, inputs=[], timeout=4)
    monkeypatch.setattr(_sample.rdDistGeom, "EmbedMultipleConfs", lambda *a: [])
    with pytest.raises(RuntimeError, match="未生成"):
        _sample.sample("CCCC")
    assert not any(tmp_path.iterdir())


def test_partially_converged_and_failed(monkeypatch, tmp_path):
    p, plan = setup_project()
    optimizer = ff.MMFFOptimizeMoleculeConfs

    def damaged(mol, **kw):
        rows = list(optimizer(mol, **kw))
        rows[0:3] = [(1, -1000.0), (-1, -2000.0), (0, float("nan"))]
        return rows

    monkeypatch.setattr(ff, "MMFFOptimizeMoleculeConfs", damaged)
    samples = _sample.sample("CCCC")
    monkeypatch.setattr(_conformers, "_worker", lambda *args: samples)
    result = run_calculation(p, plan, tmp_path, inputs=[])["results"][0]
    assert result["status"] == "partial"
    json.dumps(result, allow_nan=False)
    raw = list(csv.DictReader((tmp_path / "s1-conformers-audit.csv").read_text().splitlines()))
    assert [r["status"] for r in raw[:3]] == [
        "unconverged",
        "force_field_failed",
        "nonfinite_or_out_of_range",
    ]
    assert all(r["relative_kcal_mol"] == "" for r in raw[:3])
    assert min(float(r["MMFF94s_kcal_mol"]) for r in raw[3:]) > -10
    samples[:] = samples[:3]
    with pytest.raises(RuntimeError, match="收敛"):
        run_calculation(p, plan, tmp_path, inputs=[])


def test_flipped_stereocenter_rejected(monkeypatch):
    original = ff.MMFFOptimizeMoleculeConfs

    def flip(mol, **kw):
        rows = original(mol, **kw)
        for conf in mol.GetConformers():
            conf.SetPositions(conf.GetPositions() * np.array([-1, 1, 1]))
        return rows

    monkeypatch.setattr(ff, "MMFFOptimizeMoleculeConfs", flip)
    rows = _sample.sample("C[C@H](O)F")
    assert all(r["status"] == "stereo_mismatch" for r in rows)


def test_wrong_prepared_stereoisomer_rejected(tmp_path, monkeypatch):
    p, plan = setup_project("C[C@H](O)C(=O)O")
    p["systems"][0]["text"] = "C[C@@H](O)C(=O)O"
    monkeypatch.setattr(_conformers, "_worker", lambda *a: pytest.fail("不应启动工作进程"))
    with pytest.raises(ValueError, match="立体化学"):
        run_calculation(p, plan, tmp_path, inputs=[])


def test_single_representative_has_no_energy_gap(tmp_path):
    p, plan = setup_project("C")
    output = run_calculation(p, plan, tmp_path, inputs=[])
    result = output["results"][0]
    assert "仅一个代表" in result["summary"]
    assert not any("跨度" in item["label"] for item in result["values"])
    assert len((tmp_path / "s1-conformers.csv").read_text().splitlines()) == 2
