"""Read original trajectory coordinates only. All energies/forces here are synthetic test data."""

import csv
import json
import math
import subprocess
from copy import deepcopy

import pytest

from molweave import chemistry, ensemble
from tests.ensemble.test_batch import FRAME, project, rename, synthetic
from tests.ensemble.test_relaxation import batch_record, bind_standard, digest, record, transform
from tests.ensemble.test_relaxation import project as relaxation_project


def select(p, text, indices):
    return ensemble.prepare_xtb_frames(p, text=text, source="trajectory", indices=indices)


def test_original_coordinates_and_diglyme_measures(monkeypatch):
    p = project()
    raw = chemistry.xtb_batch_example()
    indices = [3, 1, 2]
    old = ensemble.prepare_xtb_frames(p, text=raw)
    before = deepcopy((p, indices))
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **kw: pytest.fail("预览不可启动进程"))
    info = select(p, raw, indices)
    assert before == (p, indices)
    assert info["indices"] == indices and info["indices"] is not indices
    assert info["frame_count"] == info["available_count"] == 3
    assert info["atom_count"] == 24
    assert info["frames"] == [old["frames"][i - 1] for i in indices]
    assert [f.splitlines()[-1] for f in info["frames"]] == [
        "Li 0.0 0.0 0.35",
        "Li 0.0 0.0 0.0",
        "Li 0.25 0.0 0.0",
    ]
    args = {"system_id": "s1", "measurements": [{"atoms": [24, i]} for i in (2, 5, 8)]}
    plan = chemistry.batch_xtb_plan(p)
    source = ensemble.measure_trajectory(p, plan, text=raw, **args)
    selected = ensemble.measure_trajectory(p, plan, text="".join(info["frames"]), **args)
    for oxygen, orig, chosen in zip((2, 5, 8), source, selected, strict=True):
        assert chosen["label"] == orig["label"] == f"Li24–O{oxygen}"
        assert chosen["series"] == [orig["series"][j - 1] for j in indices]
        for xyz, measured in zip(info["frames"], chosen["series"], strict=True):
            lines = xyz.splitlines()
            assert measured == pytest.approx(
                math.dist(
                    list(map(float, lines[-1].split()[1:])),
                    list(map(float, lines[oxygen + 1].split()[1:])),
                ),
                abs=1e-12,
                rel=0,
            )


def test_torsion_wrap_and_undefined_remain_distinct_in_requested_order():
    def frame(a):
        y, z = (0, 0) if a is None else (math.cos(math.radians(a)), math.sin(math.radians(a)))
        return f"4\ngeometry\nC 0 1 0\nC 0 0 0\nC 2 0 0\nC 3 {y} {z}\n"

    p = project(custom=frame(0))
    raw = "".join(frame(a) for a in [None, -179, 179, 0])
    info = select(p, raw, [3, 2, 1, 4])
    (angle,) = ensemble.measure_trajectory(
        p,
        chemistry.batch_xtb_plan(p),
        system_id="s1",
        text="".join(info["frames"]),
        measurements=[{"atoms": [1, 2, 3, 4]}],
    )
    assert angle["series"] == pytest.approx([179, -179, None, 0])
    assert angle["valid_count"] == 3
    assert all(angle[k] is None for k in ("minimum", "maximum", "mean"))


def test_late_original_frames_bom_crlf_precision_no_alignment_or_title():
    p = project()
    first = rename(FRAME, "1 1")
    middle = rename(FRAME, "charge=+1 mult=1 [untrusted] $not_exported").replace(
        "2.64706715", "2.647067151234567D0"
    )
    translated = transform(FRAME)
    text = "\ufeff" + (first * 512 + middle + first * 1486 + translated).replace("\n", "\r\n")
    assert len(text) > 1_000_000
    info = select(p, text, [2000, 513, 1])
    assert info["available_count"] == 2000 and info["indices"] == [2000, 513, 1]
    moved, precise, original = info["frames"]
    assert moved.splitlines()[2:] == translated.splitlines()[2:]
    assert moved != original and float(precise.splitlines()[2].split()[1]) == 2.647067151234567
    assert "untrusted" not in json.dumps(info) and "$not_exported" not in json.dumps(info)
    assert all("charge=1 multiplicity=1" in s and "\r" not in s for s in info["frames"])
    with pytest.raises(ValueError, match="2000"):
        select(p, text + first, [1, 2])
    with pytest.raises(ValueError, match="16 MiB"):
        select(p, "字" * (16 * 1024**2 // 3 + 1), [1, 2])
    with pytest.raises(ValueError, match="100 万"):
        ensemble.prepare_xtb_frames(p, text=text)
    with pytest.raises(ValueError, match="普通 XYZ"):
        ensemble.prepare_xtb_frames(p, text=first * 2, indices=[2, 1])


@pytest.mark.parametrize(
    "bad",
    [
        None,
        [],
        [1],
        [2, 2],
        [1, 4],
        [True, 2],
        [1, 2.0],
        [1, "2"],
        [0, 2],
        [-1, 2],
        [1, 2001],
        (2, 1),
        "1 2",
        [[1], 2],
        {"indices": [1, 2]},
        list(range(1, 10)),
    ],
)
def test_requires_explicit_distinct_indices(bad):
    with pytest.raises(ValueError):
        select(project(), chemistry.xtb_batch_example(), bad)


@pytest.mark.parametrize(
    "bad",
    [
        rename(FRAME, title)
        for title in (
            "0 1",
            "total_charge=0",
            "charge=+1 multiplicity=3",
            "电荷：＋１，自旋多重度：３",
            "uhf=2",
            "spin=1",
            "charge=1 q=0",
            "open_shell",
            "charge=?",
            "units=cm",
            "a.u.",
            "Lattice=1",
            "nm",
            "pbc=F F F",
            "Frame 2 aligned to frame 1 (angstrom)",
            "triplet",
            "分数坐标",
            "\u202e",
        )
    ]
    + [
        FRAME.replace("C ", "O ", 1),
        FRAME.replace("Li ", "Na "),
        FRAME.replace("2.64706715", "nan"),
        FRAME.replace("2.64706715", "1e999"),
        FRAME.replace("2.64706715", "100001"),
        "\n".join([*FRAME.splitlines()[:-1], "Li " + " ".join(FRAME.splitlines()[2].split()[1:])])
        + "\n",
        "24\ntruncated\nLi 0 0 1\n",
    ],
)
def test_unselected_invalid_source_still_blocks_selection(bad):
    with pytest.raises(ValueError):
        select(project(), FRAME + bad + FRAME, [3, 1])


def test_xtb_position_and_atom_budget_apply_to_selected_frames_only():
    def chain(n):
        return f"{n}\nartificial\n" + "".join(f"C {1.5 * i} 0 0\n" for i in range(n))

    full = chain(256)
    p = project(custom=full)
    near = full.replace("C 1.5 0 0", "C 0.499999 0 0")
    raw = full + near + full * 10
    info = select(p, raw, [12, 1, 4, 10])
    assert info["frame_count"] * info["atom_count"] == 1024
    assert info["available_count"] == 12 and any("完全相同" in w for w in info["warnings"])
    with pytest.raises(ValueError, match="第 2 帧.*0.50"):
        select(p, raw, [12, 2])
    boundary = full.replace("C 1.5 0 0", "C 100000 0 0")
    assert select(p, full + boundary + full, [1, 3])["frame_count"] == 2
    with pytest.raises(ValueError, match="第 2 帧.*100000"):
        select(p, full + boundary + full, [2, 3])
    with pytest.raises(ValueError, match="1024"):
        select(p, raw, [12, 1, 4, 10, 11])
    with pytest.raises(ValueError, match="25 万"):
        select(p, full * 977, [1, 2])
    half = chain(128)
    assert select(project(custom=half), half * 9, [9, 1, 8, 2, 7, 3, 6, 4])["frame_count"] == 8


def test_recheck_original_geometry_and_closed_shell_project():
    raw = chemistry.xtb_batch_example()
    for key, bad in (
        ("charge", 0),
        ("multiplicity", 3),
        ("pbc", [False, True, False]),
        ("xyz", FRAME),
        ("role", "macromolecule"),
        ("original", "changed"),
    ):
        p = project()
        p["structures"][0][key] = bad
        with pytest.raises(ValueError):
            select(p, raw, [3, 1])
    for key in ("original", "xyz"):
        p = project()
        del p["structures"][0][key]
        with pytest.raises(ValueError):
            select(p, raw, [3, 1])
    for changes in ({"selected_plan_id": "rdkit-conformers"}, {"solvent": "水"}):
        with pytest.raises(ValueError):
            select(dict(project(), **changes), raw, [3, 1])


def comparison():
    # The synthetic records are for geometries A, B, C in that order.
    args = synthetic()
    a, b, c = args["frames"]
    raw = b + a * 511 + c + a * 1487
    indices = [2000, 1, 513]
    selected = select(args["project"], raw, indices)
    assert selected["frames"] == args["frames"]
    args.update(source="trajectory", indices=indices)
    return args, raw


def test_ordered_comparison_csv_graph_and_recovery(tmp_path):
    args, raw = comparison()
    args["results"].reverse()  # The worker record order cannot override frame_index.
    before = deepcopy(args)
    out = ensemble.compare_xtb(out_dir=tmp_path, **args)
    assert args == before
    (row,) = out["results"]
    assert row["complete"] and row["lowest_frame"] == 2
    assert "原始轨迹帧 1" in row["summary"]
    assert [r["source_index"] for r in row["frames"]] == [2000, 1, 513]
    assert row["frames"][1]["relative_kj_mol"] == 0
    assert (tmp_path / "s1-xtb-batch-lowest.xyz").read_bytes() == args["frames"][1].encode()
    with (tmp_path / "s1-xtb-batch.csv").open(encoding="utf-8", newline="") as f:
        table = list(csv.DictReader(f))
    svg = (tmp_path / "s1-xtb-batch.svg").read_text("utf-8")
    assert "SELECTION ORDER" in svg and "original trajectory frame" in svg
    for i, (item, index) in enumerate(zip(table, args["indices"], strict=True), 1):
        assert item["source"] == "trajectory"
        assert [int(item[k]) for k in ("frame_index", "source_index")] == [i, index]
        assert item["frame_sha256"] == digest(args["frames"][i - 1])
        assert float(item["relative_kj_mol"]) == row["frames"][i - 1]["relative_kj_mol"]
        assert f"{i} / T{index}" in svg
    assert "批内序号" in out["figures"][0]["caption"]
    text = "".join(args["frames"])
    row.update(
        run_id="ab0123456789",
        source_run_id="cd0123456789",
        source_sha256=digest(raw),
        available_count=2000,
        selected_measurements=[],
        indices=args["indices"],
        input_sha256=digest(text),
        source="xtb-batch",
        batch_source="trajectory",
        plan_id="xtb-gfn2",
        calculation_plan_id="xtb-gfn2",
    )
    p = args["project"]
    for i, original in enumerate(args["indices"], 1):
        recovered = ensemble.prepare_relaxation(p, source="batch", batch=row, text=text, frame_index=i)
        assert recovered["xyz"] == args["frames"][i - 1] and recovered["source_index"] == original
        assert f"原始轨迹帧 {original}" in "".join(recovered["warnings"])
    for change in (
        {"available_count": None},
        {"available_count": 1999},
        {"available_count": 2001},
        {"available_count": True},
        {"source_run_id": row["run_id"]},
        {"source_run_id": "wrong"},
        {"source_sha256": "not-a-digest"},
        {"origin_sha256": "not-a-digest"},
        {"indices": [2000, 513, 1]},
        {"indices": [2000, 1, 1]},
        {"batch_source": "xyz"},
    ):
        with pytest.raises(ValueError):
            ensemble.prepare_relaxation(
                p, source="batch", batch=dict(row, **change), text=text, frame_index=2
            )
    for bad in (False, 2.0, 513, 2001):
        damaged = deepcopy(row)
        damaged["frames"][0]["source_index"] = bad
        with pytest.raises(ValueError):
            ensemble.prepare_relaxation(p, source="batch", batch=damaged, text=text, frame_index=2)


@pytest.mark.parametrize("fault", ["missing", "duplicate", "frame", "index", "relabel", "failed"])
def test_incomplete_comparison_retains_indices_but_never_ranks(tmp_path, fault):
    args = synthetic()
    args.update(source="trajectory", indices=[2000, 1, 513])
    records = args["results"]
    if fault == "missing":
        records.pop()
    elif fault == "duplicate":
        records.append(deepcopy(records[0]))
    elif fault == "frame":
        records[1]["xyz"] = args["frames"][2]
    elif fault == "index":
        records[1]["source_index"] = True
    elif fault == "relabel":
        records[2]["batch_source"] = "distance"
    else:
        records[0].update(status="failed", converged=False)
    out = ensemble.compare_xtb(out_dir=tmp_path, **args)
    (result,) = out["results"]
    assert not result["complete"] and result["status"] == "failed"
    assert result["lowest_frame"] is result["spread_kj_mol"] is None
    assert not out["figures"] and len(out["files"]) == 1
    assert not (tmp_path / "s1-xtb-batch-lowest.xyz").exists()
    with (tmp_path / "s1-xtb-batch.csv").open(encoding="utf-8", newline="") as f:
        table = list(csv.DictReader(f))
    assert [int(r["source_index"]) for r in table] == args["indices"]
    assert all(not r["energy_rank"] and not r["relative_kj_mol"] for r in table)
    assert sum(r["status"] == "failed" and not r["energy_eh"] for r in table) == 1
    failed = next(r for r in table if r["status"] == "failed")
    label = f"批内第 {failed['frame_index']} 帧（原始轨迹帧 {failed['source_index']}）"
    assert label in "".join(result["warnings"])


def test_disallow_conflicting_source_parameters_or_indices(tmp_path):
    args = synthetic()
    args.update(source="trajectory", indices=[3, 1, 2])
    for change in (
        {"indices": [1, 1, 3]},
        {"indices": [1, 2]},
        {"indices": [1, 2, 2001]},
        {"indices": [0, 1, 2]},
        {"indices": [1, 2, 3.0]},
        {"scan": {}},
        {"plan": dict(args["plan"], batch_source="rdkit")},
        {"source": "xyz"},
        {"source": "distance"},
        {"source": "rdkit"},
    ):
        with pytest.raises(ValueError):
            ensemble.compare_xtb(out_dir=tmp_path, **dict(args, **change))
    assert not list(tmp_path.iterdir())


def test_refinement_rechecks_high_index_and_previous_batch(tmp_path):
    p = relaxation_project()
    xyz = ensemble.prepare_relaxation(p, source="structure")["xyz"]
    raw = transform(xyz) * 512 + xyz
    prepared = select(p, raw, [1, 513])
    args = batch_record(p, prepared, "trajectory")
    batch = args["batch"]
    batch.update(
        run_id="a123456789ab",
        source_run_id="c123456789ab",
        available_count=513,
        source_sha256=digest(raw),
        selected_measurements=[],
    )
    start = ensemble.prepare_relaxation(p, **args)
    assert start["xyz"] == xyz and start["source_index"] == 513
    (row,) = ensemble.summarize_relaxation(
        p, chemistry.relax_xtb_plan(p), tmp_path, xyz=xyz, result=record(xyz)
    )["results"]
    req = bind_standard(p, row, xyz, transform(xyz))
    p["results"].insert(0, batch)
    row.update(
        start_source="batch",
        source_run_id=batch["run_id"],
        frame_index=2,
        source_index=513,
        source_sha256=batch["input_sha256"],
    )
    assert ensemble.prepare_relaxation(p, **req)["xyz"] == req["text"]
    row["source_index"] = 2
    with pytest.raises(ValueError):
        ensemble.prepare_relaxation(p, **req)
    row["source_index"] = 513
    batch["frames"][0]["source_index"] = 2
    with pytest.raises(ValueError):
        ensemble.prepare_relaxation(p, **req)
