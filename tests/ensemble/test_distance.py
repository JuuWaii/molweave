"""Distance controls, real-coordinate invariants, provenance and opt-in local tblite checks."""

import csv
import json
import math
import os
from copy import deepcopy
from hashlib import sha256

import numpy as np
import pytest
from PIL import Image

from molweave import chemistry, compute, ensemble, visual
from molweave.examples import EXAMPLES

WATER = {"anchor_a": 1, "anchor_b": 4, "start_angstrom": 2.6, "stop_angstrom": 3.8, "count": 7}
ION = {"anchor_a": 2, "anchor_b": 24, "start_angstrom": 2.0, "stop_angstrom": 2.6, "count": 7}


def project(*, ion=False, text=None, fragments=None):
    if ion:
        p = deepcopy(next(e for e in EXAMPLES if e["name"] == "二甘醇二甲醚与锂离子"))
        p["systems"][0]["fragments"] = [list(range(1, 24)), [24]]
    else:
        p = chemistry.xtb_distance_example()
    s = p["systems"][0]
    s["id"] = "s1"
    if text is not None:
        s.update(text=text, name="有限模型")
        p.update(name="距离序列几何测试", direction="GFN2-xTB 固定几何气相单点")
    if fragments is not None:
        s["fragments"] = fragments
    p.update(selected_plan_id="xtb-gfn2", structures=[visual.prepare_structure(s)])
    p["plans"] = chemistry.propose_plans(p)
    return p


def digest(text):
    return sha256(text.encode()).hexdigest()


def coordinates(text):
    return np.array([line.split()[1:] for line in text.splitlines()[2:]], dtype=float)


def verify_rigid(p, scan, prepared):
    s = p["systems"][0]
    initial = coordinates(s["text"])
    fixed, moving = [np.asarray(f) - 1 for f in s["fragments"]]
    a, b = scan["anchor_a"] - 1, scan["anchor_b"] - 1
    direction = initial[b] - initial[a]
    d0 = math.dist(initial[a], initial[b])
    assert prepared["initial_distance_angstrom"] == pytest.approx(d0)
    requested = np.linspace(scan["start_angstrom"], scan["stop_angstrom"], scan["count"])
    for expected, frame, d in zip(
        requested, prepared["frames"], prepared["distances_angstrom"], strict=True
    ):
        assert [line.split()[0] for line in frame.splitlines()[2:]] == [
            a["element"] for a in p["structures"][0]["atoms"]
        ]
        coords = coordinates(frame)
        assert np.array_equal(coords[fixed], initial[fixed])
        assert np.allclose(
            coords[moving] - initial[moving], direction * (expected / d0 - 1), rtol=0, atol=1e-10
        )
        assert math.isclose(math.dist(coords[a], coords[b]), d, abs_tol=1e-12, rel_tol=0)
        assert abs(d - expected) < 1e-10
        for i in moving:
            for j in moving:
                assert abs(math.dist(coords[i], coords[j]) - math.dist(initial[i], initial[j])) < 1e-10


def test_interleaved_groups_oblique_direction_no_accumulation():
    # Rigid rotation of the two OHH groups, deliberately interleaved in the global XYZ order.
    s = chemistry.xtb_distance_example()["systems"][0]
    rows = s["text"].splitlines()
    for i, xyz in enumerate(coordinates(s["text"]), 2):
        x, y, z = xyz
        rows[i] = (
            f"{rows[i].split()[0]} {5 + 0.6 * x - 0.8 * y} {3 + 0.48 * x + 0.36 * y - 0.8 * z} {-8 + 0.64 * x + 0.48 * y + 0.6 * z}"
        )
    text = "\n".join(rows[i] for i in (0, 1, 2, 5, 3, 6, 4, 7)) + "\n"
    p = project(text=text, fragments=[[3, 1, 5], [6, 4, 2]])
    scan = dict(WATER, anchor_b=2, start_angstrom=2.6, stop_angstrom=2.67, count=8)
    before = deepcopy((p, scan))
    prepared = ensemble.prepare_distance_frames(p, scan=scan)
    assert before == (p, scan)
    assert prepared["indices"] == list(range(1, 9))
    assert prepared["frame_count"] == prepared["available_count"] == 8
    verify_rigid(p, scan, prepared)
    assert ensemble.prepare_distance_frames(json.loads(json.dumps(p)), scan=scan) == prepared


@pytest.mark.parametrize(
    "changes",
    [
        {"anchor_a": True},
        {"anchor_a": 1.0},
        {"anchor_a": 0},
        {"anchor_a": 4},
        {"anchor_b": 3},
        {"anchor_b": 7},
        {"anchor_b": 1},
        {"anchor_b": "4"},
        {"count": 2},
        {"count": 9},
        {"count": 3.0},
        {"count": True},
        {"start_angstrom": False},
        {"start_angstrom": 0.99},
        {"start_angstrom": math.nan},
        {"stop_angstrom": None},
        {"stop_angstrom": math.inf},
        {"stop_angstrom": 20.01},
        {"stop_angstrom": 2.5},
        {"stop_angstrom": 2.6},
        {"stop_angstrom": 2.659999},
        {"indices": [1, 2, 3]},
        {"units": "bohr"},
        {"fragments": [[1], [2]]},
        {"xyz": "alternate"},
    ],
)
def test_invalid_parameters(changes):
    with pytest.raises(ValueError):
        ensemble.prepare_distance_frames(project(), scan={**WATER, **changes})


def test_scan_cannot_take_coordinates_from_other_sources():
    p = project()
    for scan in [
        None,
        [WATER],
        {},
        *[{key: v for key, v in WATER.items() if key != field} for field in WATER],
    ]:
        with pytest.raises(ValueError):
            ensemble.prepare_distance_frames(p, scan=scan)
    with pytest.raises(ValueError):
        ensemble.prepare_xtb_frames(p, source="distance", text=p["systems"][0]["text"] * 3)
    for field, value in (
        ("charge", 1),
        ("multiplicity", 3),
        ("periodic", True),
        ("fragments", [[1], [2, 3, 4, 5, 6]]),
    ):
        bad = deepcopy(p)
        bad["structures"][0][field] = value
        with pytest.raises(ValueError):
            ensemble.prepare_distance_frames(bad, scan=WATER)
    bad = deepcopy(p)
    bad["structures"][0]["atoms"][4]["x"] += 1e-10
    with pytest.raises(ValueError):
        ensemble.prepare_distance_frames(bad, scan=WATER)
    bad = deepcopy(p)
    bad["structures"][0]["xyz"] = bad["structures"][0]["xyz"].replace("0.9572", "0.9571")
    with pytest.raises(ValueError):
        ensemble.prepare_distance_frames(bad, scan=WATER)
    for header in ("charge=1", "units=cm", "cell=1", "triplet", "pbc=F F F"):
        bad = deepcopy(p)
        bad["systems"][0]["text"] = bad["systems"][0]["text"].replace(
            p["systems"][0]["text"].splitlines()[1], header
        )
        with pytest.raises(ValueError):
            ensemble.prepare_distance_frames(bad, scan=WATER)


def test_cut_bond_and_non_anchor_clash_are_rejected():
    for groups in ([], [[1, 2, 3, 4, 5, 6]], [[1, 2], [3], [4, 5, 6]], [[1, 2], [3, 4, 5, 6]]):
        with pytest.raises(ValueError):
            ensemble.prepare_distance_frames(project(fragments=groups), scan=WATER)
    # O1 and O4 remain separated; H2 collides with O4 after translation.
    for d in (1.1, 1.9):
        with pytest.raises(ValueError, match="第 1 帧"):
            ensemble.prepare_distance_frames(project(), scan=dict(WATER, start_angstrom=d))


def test_total_position_budget():
    def chain(n):
        text = f"{n}\nshape only\n" + "\n".join(f"H {3 * (i % 2)} {i // 2} 0" for i in range(n))
        return project(text=text, fragments=[list(range(1, n + 1, 2)), list(range(2, n + 1, 2))])

    scan = dict(WATER, anchor_b=2, count=8)
    assert ensemble.prepare_distance_frames(chain(128), scan=scan)["atom_count"] == 128
    with pytest.raises(ValueError, match="1024"):
        ensemble.prepare_distance_frames(chain(130), scan=scan)


def comparison(p, scan, prepared, results, out):
    return ensemble.compare_xtb(
        p,
        chemistry.distance_xtb_plan(p),
        out,
        source="distance",
        scan=scan,
        frames=prepared["frames"],
        indices=prepared["indices"],
        results=results,
    )


def archived(row, prepared):
    return dict(
        row,
        source="xtb-batch",
        batch_source="distance",
        plan_id="xtb-gfn2",
        calculation_plan_id="xtb-gfn2",
        source_run_id=None,
        indices=prepared["indices"],
        input_sha256=digest("".join(prepared["frames"])),
    )


def records(prepared):
    """Synthetic values for provenance, missing frames and degenerate energy tests only."""
    forces = [[0.0, 0.0, 0.0] for _ in range(6)]
    forces[3] = [0.0003, 0.0004, 0.0]
    return [
        {
            "engine": "xtb",
            "system_id": "s1",
            "method": "GFN2-xTB",
            "basis": "内置参数化原子轨道",
            "status": "success",
            "converged": True,
            "charge": 0,
            "multiplicity": 1,
            "atom_count": 6,
            "frame_index": i,
            "xyz": xyz,
            "frame_sha256": digest(xyz),
            "xyz_sha256": digest(xyz),
            "medium": "gas",
            "electronic_temperature_k": 300,
            "versions": {"tblite": "0.8.0"},
            "force_vectors_au": forces,
            "gradient_eh_bohr": [[-x for x in f] for f in forces],
            "energy_eh": -10.0,
            "max_force_atom": 4,
            "max_force_eh_bohr": 0.0005,
            "rms_gradient_eh_bohr": 0.0005 / math.sqrt(18),
        }
        for i, xyz in enumerate(prepared["frames"], 1)
    ]


def test_failed_or_missing_frame_never_ranked(tmp_path):
    p = project()
    prepared = ensemble.prepare_distance_frames(p, scan=WATER)
    results = records(prepared)
    results[2].update(status="failed", converged=False)
    results.pop(4)
    data = comparison(p, WATER, prepared, results, tmp_path)
    (row,) = data["results"]
    assert not row["complete"] and not data["figures"]
    assert row["lowest_frame"] is row["spread_kj_mol"] is None
    assert [f["distance_angstrom"] for f in row["frames"]] == prepared["distances_angstrom"]
    assert row["success_count"] == 5 and all(f.get("energy_rank") is None for f in row["frames"])
    assert [x.name for x in tmp_path.iterdir()] == ["s1-xtb-batch.csv"]
    with (tmp_path / "s1-xtb-batch.csv").open(encoding="utf-8-sig", newline="") as f:
        table = list(csv.DictReader(f))
    assert all(not t["relative_kj_mol"] for t in table)
    assert not table[2]["energy_eh"] and not table[4]["max_force_eh_bohr"]
    assert [float(t["distance_angstrom"]) for t in table] == row["distances_angstrom"]
    with pytest.raises(ValueError):
        ensemble.prepare_relaxation(
            p,
            source="batch",
            batch=archived(row, prepared),
            frame_index=1,
            text="".join(prepared["frames"]),
        )


@pytest.mark.skipif(os.getenv("MOLWEAVE_TEST_XTB") != "1", reason="需明确启用本机 tblite 验收")
@pytest.mark.parametrize("ion", [False, True])
def test_real_distance_energy_force_and_replay(tmp_path, ion):
    p = project(ion=ion)
    scan = ION if ion else WATER
    prepared = ensemble.prepare_distance_frames(p, scan=scan)
    verify_rigid(p, scan, prepared)
    calc, analysis = tmp_path / "calc", tmp_path / "analysis"
    calc.mkdir()
    analysis.mkdir()
    plan = chemistry.distance_xtb_plan(p)
    frames = prepared["frames"]
    results = compute.run_xtb_batch(p, plan, calc, frames=frames, scan=scan)["results"]

    def files(suffix):
        return [(calc / f"s1-xtb-f{i:02d}{suffix}").read_bytes().decode() for i in prepared["indices"]]

    compute.verify_xtb_distance(
        p,
        plan,
        frames=frames,
        scan=scan,
        results=results,
        jobs=files("-job.json"),
        logs=files(".out"),
        raw_outputs=files("-raw.json"),
    )
    data = comparison(p, scan, prepared, results, analysis)
    (row,) = data["results"]
    assert row["complete"] and row["scan"] == scan
    assert row["source_sha256"] == digest(p["systems"][0]["text"])
    low = min(r["energy_eh"] for r in results)
    with (analysis / "s1-xtb-batch.csv").open(encoding="utf-8-sig", newline="") as handle:
        table = list(csv.DictReader(handle))
    for frame, record, t in zip(row["frames"], results, table, strict=True):
        assert frame["energy_eh"] == float(t["energy_eh"]) == record["energy_eh"]
        assert frame["distance_angstrom"] == float(t["distance_angstrom"])
        assert math.isclose(
            (record["energy_eh"] - low) * 2625.49963948, float(t["relative_kj_mol"]), abs_tol=1e-10
        )
        peak = max(np.linalg.norm(record["gradient_eh_bohr"], axis=1))
        assert math.isclose(peak, float(t["max_force_eh_bohr"]), rel_tol=1e-12)
    i = row["lowest_frame"]
    assert (analysis / "s1-xtb-batch-lowest.xyz").read_bytes() == frames[i - 1].encode()
    restored = ensemble.prepare_relaxation(
        p, source="batch", batch=archived(row, prepared), frame_index=i, text="".join(frames)
    )
    assert restored["xyz"] == frames[i - 1] and "解除" in restored["warnings"][0]
    svg = (analysis / "s1-xtb-batch.svg").read_text(encoding="utf-8")
    assert "Å" in svg and "kJ/mol" in svg and "Eh/bohr" in svg
    assert all(f">{d:.4f}</text>" in svg for d in row["distances_angstrom"])
    with Image.open(analysis / "s1-xtb-batch.png") as image:
        assert image.size == (2880, 1680)
        image.verify()


def test_comparison_refuses_relabeling_or_malformed_geometry_before_writing(tmp_path):
    p = project()
    prepared = ensemble.prepare_distance_frames(p, scan=WATER)
    frames = prepared["frames"]
    args = {
        "plan": chemistry.distance_xtb_plan(p),
        "scan": WATER,
        "source": "distance",
        "frames": frames,
        "results": records(prepared),
        "indices": prepared["indices"],
    }
    other = chemistry.batch_xtb_plan(p)
    changed = [frames[0].replace("0.9572", "0.9573"), *frames[1:]]
    for updates in (
        {"frames": changed},
        {"frames": frames[::-1]},
        {"frames": frames[:-1]},
        {"indices": prepared["indices"][::-1]},
        {"plan": other},
        {"scan": None},
        {"scan": dict(WATER, stop_angstrom=3.801)},
        {"source": "xyz"},
        {"source": "xyz", "plan": other},
    ):
        with pytest.raises(ValueError):
            ensemble.compare_xtb(p, out_dir=tmp_path, **{**args, **updates})
    assert not list(tmp_path.iterdir())


def test_validate_entire_distance_archive_before_recovering_one_frame(tmp_path):
    p = project()
    prepared = ensemble.prepare_distance_frames(p, scan=WATER)
    out = comparison(p, WATER, prepared, records(prepared), tmp_path)
    (row,) = out["results"]
    assert row["lowest_frame"] == 1 and row["spread_kj_mol"] == 0
    assert "端点" not in row["summary"]
    batch = archived(row, prepared)
    text = "".join(prepared["frames"])
    args = {"source": "batch", "text": text, "batch": batch, "frame_index": 3}
    assert ensemble.prepare_relaxation(p, **args)["xyz"] == prepared["frames"][2]
    for changes in (
        {"source_sha256": digest(text)},
        {"scan": dict(WATER, stop_angstrom=4)},
        {"scan": None},
        {"initial_distance_angstrom": 0},
        {"distances_angstrom": [0] * 7},
        {"source_run_id": "extraneous"},
        {"batch_source": "xyz"},
    ):
        with pytest.raises(ValueError):
            ensemble.prepare_relaxation(p, **dict(args, batch=dict(batch, **changes)))
    bad = deepcopy(args)
    bad["batch"]["frames"][5]["distance_angstrom"] += 0.01
    with pytest.raises(ValueError):
        ensemble.prepare_relaxation(p, **bad)
    # Modify a non-anchor in a different frame, including both saved hashes.
    bad = deepcopy(args)
    bad["text"] = text.replace("0.9572", "0.9573", 1)
    bad["batch"]["input_sha256"] = digest(bad["text"])
    bad["batch"]["frames"][0]["frame_sha256"] = digest(
        prepared["frames"][0].replace("0.9572", "0.9573")
    )
    with pytest.raises(ValueError):
        ensemble.prepare_relaxation(p, **bad)


def test_interior_sample_collision_and_lower_upper_bounds():
    p = project(text="2\ngeometry only\nH 0 0 0\nH 3 0 0\n", fragments=[[1], [2]])
    scan = dict(WATER, anchor_b=2, start_angstrom=1, stop_angstrom=20, count=3)
    assert ensemble.prepare_distance_frames(p, scan=scan)["distances_angstrom"] == [1, 10.5, 20]
    # The translating group passes through non-anchor H2 only at the middle sample.
    p = project(
        text="4\ngeometry only\nH 0 0 0\nH 4 0 0\nH 8 0 0\nH 8 1 0\n", fragments=[[1, 2], [3, 4]]
    )
    with pytest.raises(ValueError, match="第 2 帧"):
        ensemble.prepare_distance_frames(
            p, scan=dict(WATER, anchor_b=3, start_angstrom=2, stop_angstrom=6, count=3)
        )
