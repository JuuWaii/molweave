"""Analytic rigid motions, a hand displaced dimer, limits and association checks."""

import csv
import json
import subprocess
from copy import deepcopy

import numpy as np
import pytest

from molweave.ensemble import _trajectory, analyze_trajectory
from molweave.ensemble._common import fit, xyz
from molweave.examples import EXAMPLES, TRAJECTORY
from molweave.visual import prepare_structure

FRAME = "3\nbase\nC 0 0 0\nO 2 0 0\nH 0 1 0\n"


def context(source=FRAME, sid="s1"):
    system = {"id": sid, "format": "xyz", "text": source, "role": "polymer"}
    plan = {"id": "ensemble-ff", "system_ids": [sid], "ready": False}
    p = {"selected_plan_id": plan["id"], "systems": [system], "structures": [prepare_structure(system)]}
    return p, plan


def table(path):
    return list(csv.DictReader(path.read_text().splitlines()))


def test_rigid_translation_rotation_and_reflection(tmp_path, monkeypatch):
    monkeypatch.setattr(subprocess, "run", lambda *a, **kw: pytest.fail("不应启动进程"))
    initial = np.array([[0.0, 0.0, 0.0], [2.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 2.5]])
    rotation = np.array([[0, 1, 0], [0, 0, 1], [1, 0, 0]])
    translation = np.array([8.3, 11, -72])
    moved = initial @ rotation + translation
    aligned, rmsd = fit(moved, initial)
    np.testing.assert_allclose(aligned, initial, atol=1e-12)
    assert rmsd < 1e-12
    _, mirrored = fit(initial * [-1, 1, 1], initial)
    assert mirrored > 0.5
    elements = ["C", "O", "H", "C"]
    first = xyz(elements, initial, "rotation")
    p, plan = context(first, "s2")
    before = deepcopy((p, plan))
    output = analyze_trajectory(
        p, plan, tmp_path, system_id="s2", text=first + xyz(elements, moved, "translation")
    )
    assert (p, plan) == before
    json.dumps(output, allow_nan=False)
    (result,) = output["results"]
    assert (result["status"], result["engine"], result["system_id"]) == ("success", "trajectory", "s2")
    assert not (tmp_path / "trajectory.xyz").exists()
    assert "trajectory.xyz" in (tmp_path / "s2-trajectory-view.tcl").read_text()
    assert {item["path"] for item in output["files"]} == {item.name for item in tmp_path.iterdir()}
    summary = table(tmp_path / "s2-trajectory.csv")
    assert [float(r["RMSD_to_frame_1_A"]) for r in summary] == pytest.approx([0, 0], abs=1e-12)
    reference_rg = np.sqrt(np.var(initial, axis=0).sum())
    assert [float(r["Rg_A"]) for r in summary] == pytest.approx([reference_rg] * 2)
    assert max(float(r["RMSF_A"]) for r in table(tmp_path / "s2-trajectory-rmsf.csv")) < 1e-12
    assert any("同元素" in w for w in output["warnings"])


def test_known_diatomic_distances_equal_weights(tmp_path):
    frames = [f"2\n\nC 0 0 0\nH {x} 0 0\n" for x in [1, 2, 3]]
    p, plan = context(frames[0])
    data = analyze_trajectory(p, plan, tmp_path, text="".join(frames))
    assert any("共线" in w for w in data["warnings"])
    rows = table(tmp_path / "s1-trajectory.csv")
    assert [float(r["RMSD_to_frame_1_A"]) for r in rows] == pytest.approx([0, 0.5, 1])
    assert [float(r["Rg_A"]) for r in rows] == pytest.approx([0.5, 1, 1.5])
    assert [r["nearest_to_mean"] for r in rows] == ["0", "1", "0"]
    for r in table(tmp_path / "s1-trajectory-rmsf.csv"):
        assert float(r["RMSF_A"]) == pytest.approx(np.sqrt(1 / 6))


def test_hand_displaced_water_example(tmp_path):
    s = {**EXAMPLES[0]["systems"][0], "id": "s1"}
    p, plan = context()
    p.update(systems=[s], structures=[prepare_structure(s)])
    output = analyze_trajectory(p, plan, tmp_path, text=TRAJECTORY["text"])
    assert output["figures"][0]["path"] == "s1-trajectory.png"
    assert "等权" in output["figures"][0]["caption"]
    rows = table(tmp_path / "s1-trajectory.csv")
    assert len(rows) == 4
    assert float(rows[-1]["RMSD_to_frame_1_A"]) == pytest.approx(0.15937345, abs=1e-6)
    assert (
        (tmp_path / "s1-trajectory-representative.xyz")
        .read_text()
        .splitlines()[1]
        .startswith("Frame 3 ")
    )
    for i, row in enumerate(rows):
        raw = TRAJECTORY["text"].splitlines()[i * 8 + 2 : (i + 1) * 8]
        points = np.array([line.split()[1:] for line in raw], dtype=float)
        # Pair-distance identity avoids reusing the production Rg algorithm.
        rg = np.sqrt(((points[:, None] - points) ** 2).sum() / 72)
        assert float(row["Rg_A"]) == pytest.approx(rg)


@pytest.mark.parametrize(
    "bad",
    [
        "",
        FRAME,
        "/no/path.xyz",
        "3\nmissing\n",
        "3\n\nC 0 0 0\nO 1 0 0\n",
        FRAME + "junk",
        FRAME + "H 1 2 3\n",
        FRAME.replace("3\n", "2\n"),
        FRAME.replace("O 2", "N 2"),
        FRAME.replace("O 2", "H 2").replace("H 0", "O 0"),
        FRAME.replace("O 2", "O 0"),
        FRAME.replace("H 0", "H 0 0"),
        FRAME.replace("H 0", "1 0"),
        *[
            FRAME.replace("2 0 0", f"{token} 0 0")
            for token in ("NaN", "Inf", "-Inf", "1e999", "1e-500", "100001", "1_1")
        ],
        *[
            FRAME.replace("base", title)
            for title in (
                "\0",
                'Lattice="1 0 0 0 1 0 0 0 1"',
                "pbc=T",
                "nm",
                "wrapped",
                "bohr",
                "fractional",
                "x" * 4200,
            )
        ],
    ],
)
def test_malformed_trajectory(tmp_path, bad):
    p, plan = context()
    text = FRAME + bad if bad != FRAME else FRAME
    with pytest.raises(ValueError):
        analyze_trajectory(p, plan, tmp_path, text=text)
    assert not any(tmp_path.iterdir())


def test_nonstandard_source_normalized_and_no_tcl_interpolation(tmp_path):
    p, plan = context()
    text = "\ufeff" + (FRAME * 2).replace("base", "备注 [exec fake] $a").replace(
        "2 0", "2D0 0"
    ).replace("\n", "\r\n")
    info = analyze_trajectory(p, plan, tmp_path, text=text)
    script = (tmp_path / "s1-trajectory-view.tcl").read_text()
    assert "s1-trajectory-aligned.xyz" in script and "exec fake" not in script
    assert all("exec fake" not in f.read_text("utf8") for f in tmp_path.iterdir() if f.suffix != ".png")
    assert any("VMD" in w for w in info["warnings"])


def test_role_plan_cell_and_identity(tmp_path):
    p, plan = context()
    source = p["structures"][0]
    for changes in (
        {"structures": []},
        {"structures": [source, source]},
        {"selected_plan_id": "other"},
        *(
            {"structures": [{**source, **st}]}
            for st in (
                {"pbc": [True, False, False]},
                {"periodic": True},
                {"cell": np.eye(3).tolist()},
                {"role": "macromolecule"},
                {"role": "surface"},
                {"role": "bulk"},
                {"atoms": []},
                {"atoms": [{**source["atoms"][0], "x": float("inf")}]},
            )
        ),
    ):
        with pytest.raises(ValueError):
            analyze_trajectory({**p, **changes}, plan, tmp_path, text=FRAME * 2)
    for sid in ("s1/../../x", "s9", "s2", None):
        with pytest.raises(ValueError):
            analyze_trajectory(p, plan, tmp_path, system_id=sid, text=FRAME * 2)
    with pytest.raises(ValueError):
        analyze_trajectory(p, {**plan, "system_ids": ["s2"]}, tmp_path, text=FRAME * 2)
    assert not any(tmp_path.iterdir())


def test_size_limits_and_exclusive_output(tmp_path):
    p, plan = context()
    for text in ("字" * (_trajectory.MAX_BYTES // 3 + 1), FRAME * (_trajectory.MAX_FRAMES + 1)):
        with pytest.raises(ValueError, match="MiB|2000"):
            analyze_trajectory(p, plan, tmp_path, text=text)
    large = "20000\n\n" + "".join(f"C {i} 2 3\n" for i in range(20000))
    with pytest.raises(ValueError, match="25 万"):
        _trajectory._read(large * 13, ["C"] * 20000)
    target = tmp_path / "s1-trajectory.csv"
    target.write_bytes(b"untouched")
    with pytest.raises(ValueError):
        analyze_trajectory(p, plan, tmp_path, text=FRAME * 2)
    assert target.read_bytes() == b"untouched"
