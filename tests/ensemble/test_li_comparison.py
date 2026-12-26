"""Synthetic Li+(H2O) geometries and invented scalar records for offline contract tests."""

import csv
import io
import json
import math
import subprocess
from copy import deepcopy
from hashlib import sha256

import pytest

from molweave import ensemble


def digest(text):
    return sha256(text.encode()).hexdigest()


def reseal(record):
    xtb = "frame_index" in record
    title = "MolWeave GFN2-xTB Angstrom charge=1 multiplicity=1" if xtb else "MolWeave Angstrom"
    lines = [str(len(record["atoms"])), title]
    for symbol, position in record["atoms"]:
        lines.append(symbol + " " + " ".join(map(str, position)))
    record["frame_sha256" if xtb else "geometry_sha256"] = digest("\n".join(lines) + "\n")


def sample(order=(3, 1, 2)):
    batch = {
        "project_id": "a" * 32,
        "version": "0.10.0",
        "run_id": "b" * 12,
        "source_run_id": "c" * 12,
        "charge": 1,
        "multiplicity": 1,
        "frames": [],
    }
    points = []
    for index, source in enumerate(order, 1):
        atoms = [
            ["Li", [2.0 + index * 0.06, 0.0, 0.0]],
            ["O", [0.0, 0.0, 0.0]],
            ["H", [-0.586, 0.757, 0.0]],
            ["H", [-0.586, -0.757, 0.0]],
        ]
        frame = {
            "frame_index": index,
            "source_index": source,
            "energy_eh": -5.0 - index * 0.002,
            "atoms": atoms,
            "tblite": "0.8.0",
        }
        point = {
            "project_id": digest(f"project-{index}")[:32],
            "run_id": digest(f"run-{index}")[:12],
            "source_index": source,
            "charge": 1,
            "multiplicity": 1,
            "version": "0.13.0",
            "energy_eh": -80.0 + index * 0.005,
            "atoms": deepcopy(atoms),
            "source_sha256": digest(f"source-{index}"),
            "pyscf": "2.15.0",
        }
        for method, record in [("xtb", frame), ("dft", point)]:
            for name in ("input", "output", "raw"):
                record[f"{name}_sha256"] = digest(f"{method}-{index}-{name}")
            reseal(record)
        batch["frames"].append(frame)
        points.append(point)
    return batch, points


def test_order_and_independent_zeroes_round_trip_without_project_data(monkeypatch):
    def deny(*args, **kw):
        pytest.fail("核对和导出不能启动模拟器或外部进程")

    monkeypatch.setattr(subprocess, "Popen", deny)
    b, p = sample()
    selected = [p[1], p[2], p[0]]
    saved = deepcopy((b, selected))
    result = ensemble.compare_li_frames(b, selected)
    files = ensemble.li_comparison_files(result)
    assert (b, selected) == saved
    assert result == ensemble.compare_li_frames(b, p)
    assert result["matched_count"] == result["frame_count"] == 3
    assert result["xtb_zero_source_index"] == 2
    assert result["pbe0_zero_source_index"] == 3
    assert any("最低点不同" in w for w in result["warnings"])
    assert result["kj_mol_per_eh"] == 2625.49964
    assert result["xtb"]["source_run_id"] == b["source_run_id"]
    assert result["pbe0"]["conv_tol"] == 1e-10 and result["pbe0"]["reference"] == "RKS"
    assert set(files) == {"comparison.csv", "comparison.json", "README.txt"}
    assert all(type(data) is bytes for data in files.values())
    assert json.loads(files["comparison.json"]) == result
    assert ensemble.li_comparison_files(json.loads(json.dumps(result, sort_keys=True))) == files
    assert "结合自由能" in files["README.txt"].decode()
    assert not any(
        f'"{key}"' in files["comparison.json"].decode()
        for key in ("name", "atoms", "xyz", "path", "notes", "text", "log", "projects", "evidence")
    )
    reader = csv.DictReader(io.StringIO(files["comparison.csv"].decode()))
    for row, item, frame, point in zip(result["rows"], reader, b["frames"], p, strict=True):
        assert row["source_index"] == int(item["source_index"]) == point["source_index"]
        assert row["frame_index"] == int(item["frame_index"]) == frame["frame_index"]
        assert row["max_delta_angstrom"] == 0
        assert row["project_id"] == item["pbe0_project_id"] == point["project_id"]
        assert item["xtb_run_id"] == b["run_id"]
        assert row["run_id"] == item["pbe0_run_id"] == point["run_id"]
        for method, ref, base in [("xtb", frame, b["frames"][2]), ("pbe0", point, p[0])]:
            total, relative = f"{method}_energy_eh", f"{method}_relative_kj_mol"
            assert row[total] == float(item[total]) == ref["energy_eh"]
            assert (
                row[relative]
                == float(item[relative])
                == (ref["energy_eh"] - base["energy_eh"]) * 2625.49964
            )
            assert int(item[f"{method}_zero_source_index"]) == base["source_index"]
            for key in (k for k in ref if k.endswith("_sha256")):
                assert item[f"{method}_{key}"] == row[f"{method}_{key}"] == ref[key]


def test_subset_ignores_unselected_lowest_and_batch_number():
    b, p = sample()
    b["frames"][1]["energy_eh"] = -6.0
    p[1]["energy_eh"] = -81.0
    b["frames"][0]["energy_eh"] = -5.00001
    p[0]["energy_eh"] = -79.0
    result = ensemble.compare_li_frames(b, [p[2], p[0]])
    assert result["matched_count"] == 2 and result["frame_count"] == 3
    assert any("2/3" in w for w in result["warnings"])
    assert result["xtb_zero_source_index"] == result["pbe0_zero_source_index"] == 2
    assert [(r["source_index"], r["frame_index"]) for r in result["rows"]] == [(3, 1), (2, 3)]
    assert result["rows"][1]["xtb_relative_kj_mol"] == result["rows"][1]["pbe0_relative_kj_mol"] == 0
    data = ensemble.li_comparison_files(result)
    assert all(p[1]["project_id"].encode() not in file for file in data.values())


def test_ties_and_near_degeneracy_warn_without_ranking():
    b, p = sample((2000, 513, 1, 3, 2, 512, 1919, 7))
    for f in b["frames"]:
        f["energy_eh"] = -5.0
    p[0]["energy_eh"] = p[1]["energy_eh"] + 0.0001
    result = ensemble.compare_li_frames(b, p[::-1])
    assert result["matched_count"] == 8 and result["xtb_zero_source_index"] == 2000
    assert result["pbe0_zero_source_index"] == 513
    assert sum("简并" in w for w in result["warnings"]) == 2
    assert all(row["xtb_relative_kj_mol"] == 0 and "rank" not in row for row in result["rows"])


def test_component_tolerance_is_absolute_and_finite():
    b, p = sample((2, 2000))
    p[0]["atoms"][0][1][1] = 5.01e-9
    p[0]["atoms"][0][1][2] = -5.01e-9
    reseal(p[0])
    result = ensemble.compare_li_frames(b, p)
    assert result["rows"][0]["max_delta_angstrom"] == result["coordinate_tolerance_angstrom"] == 5.01e-9
    assert any("尾数" in w for w in result["warnings"])
    p[0]["atoms"][0][1][1] = math.nextafter(5.01e-9, math.inf)
    reseal(p[0])
    with pytest.raises(ValueError, match="原始帧"):
        ensemble.compare_li_frames(b, p)
    # A large coordinate origin must not increase the allowed difference.
    for group in (b["frames"], p):
        for row in group:
            for _, pos in row["atoms"]:
                pos[0] += 90000.0
            reseal(row)
    p[0]["atoms"][0][1][1] = 0.0
    p[0]["atoms"][0][1][0] += 1e-8
    reseal(p[0])
    with pytest.raises(ValueError, match="原始帧"):
        ensemble.compare_li_frames(b, p)


@pytest.mark.parametrize(
    "change", ["wrong-source", "translated", "rotated", "relaxed", "swap-H", "swap-Li"]
)
def test_no_reassignment_alignment_or_relaxation(change):
    b, p = sample()
    atoms = p[0]["atoms"]
    if change == "wrong-source":
        p[0]["source_index"] = 1  # batch 1 was original 3, not original 1
    if change == "translated":
        for _, pos in atoms:
            pos[0] += 1.0
    if change == "rotated":
        for _, pos in atoms:
            pos[0], pos[1] = -pos[1], pos[0]
    if change == "relaxed":
        atoms[0][1][0] += 0.001
    if change == "swap-H":
        atoms[2], atoms[3] = atoms[3], atoms[2]
    if change == "swap-Li":
        atoms[0], atoms[1] = atoms[1], atoms[0]
    reseal(p[0])
    with pytest.raises(ValueError):
        ensemble.compare_li_frames(b, p)


@pytest.mark.parametrize("shift", [0.0, 1e-9, 5.0])
def test_reject_duplicate_or_ambiguous_geometry_anywhere_in_batch(shift):
    b, p = sample()
    unselected = b["frames"][2]
    unselected["atoms"] = deepcopy(p[0]["atoms"])
    for _, pos in unselected["atoms"]:
        pos[0] += shift
    reseal(unselected)
    with pytest.raises(ValueError, match="构型"):
        ensemble.compare_li_frames(b, p[:2])


@pytest.mark.parametrize(
    "field,bad",
    [
        ("source_index", True),
        ("source_index", 1.0),
        ("source_index", 0),
        ("source_index", 2001),
        ("source_index", 4),
        ("source_index", [3]),
        ("multiplicity", 3),
        ("charge", True),
        ("multiplicity", 1.0),
        ("energy_eh", True),
        ("energy_eh", math.nan),
        ("energy_eh", math.inf),
        ("energy_eh", "-80"),
        ("run_id", "b" * 12),
        ("run_id", "c" * 12),
        ("project_id", "a" * 32),
        ("version", "=A1"),
        ("pyscf", "2.14.0"),
        ("input_sha256", "../job"),
        ("raw_sha256", "ABC"),
        ("output_sha256", None),
        ("geometry_sha256", "0" * 64),
        ("source_sha256", "1" * 65),
        ("status", "failed"),
        ("medium", "water"),
        ("name", "do not export this"),
    ],
)
def test_invalid_selected_point(field, bad):
    b, p = sample()
    p[0][field] = bad
    with pytest.raises(ValueError):
        ensemble.compare_li_frames(b, p)


@pytest.mark.parametrize(
    "field,bad",
    [
        ("source_index", 0),
        ("source_index", 1),
        ("source_index", True),
        ("source_index", 2001),
        ("frame_index", True),
        ("frame_index", 2),
        ("frame_index", 3.0),
        ("energy_eh", -math.inf),
        ("frame_sha256", "a" * 64),
        ("input_sha256", "a" * 32),
        ("tblite", "0.7.0"),
        ("status", "failed"),
        ("summary", "private"),
    ],
)
def test_invalid_unselected_xtb_record(field, bad):
    b, p = sample()
    b["frames"][2][field] = bad
    with pytest.raises(ValueError):
        ensemble.compare_li_frames(b, p[:2])


@pytest.mark.parametrize(
    "field,bad",
    [
        ("version", "0.10,other"),
        ("run_id", "c" * 12),
        ("project_id", "A" * 32),
        ("source_run_id", None),
        ("charge", 0),
        ("multiplicity", True),
        ("partial", True),
        ("status", "failed"),
        ("fragments", [[1], [2, 3, 4]]),
        ("frames", "xyz"),
    ],
)
def test_invalid_batch(field, bad):
    b, p = sample()
    b[field] = bad
    with pytest.raises(ValueError):
        ensemble.compare_li_frames(b, p)


def test_invalid_counts_and_duplicate_selections():
    b, p = sample()
    for bad in (None, [], p[:1], p + [p[0]], p[:2] + [p[0]], tuple(p)):
        with pytest.raises(ValueError):
            ensemble.compare_li_frames(b, bad)
    for key in ("project_id", "run_id", "source_index"):
        bad = deepcopy(p)
        bad[0][key] = bad[1][key]
        with pytest.raises(ValueError):
            ensemble.compare_li_frames(b, bad)
    for bad in (None, {}, dict(b, frames=b["frames"][:1]), dict(b, frames=b["frames"] * 3)):
        with pytest.raises(ValueError):
            ensemble.compare_li_frames(bad, p)


@pytest.mark.parametrize(
    "bad",
    [
        None,
        "Na",
        ["Li"],
        ["Na", [1, 1, 1]],
        ["Li", [1.0, 0.0, True]],
        ["Li", [1.0, 0.0, math.nan]],
        ["Li", [1.0, math.inf, 0.0]],
        ["Li", [1e5, 0.0, 0.0]],
        ["Li", [1.0, 0.0]],
        ["Li", [0.0, 0.0, 0.0]],
        ["Li", [1.0, 0.0, "0."]],
    ],
)
def test_invalid_atom_or_coordinate(bad):
    b, p = sample()
    p[0]["atoms"][0] = bad
    with pytest.raises(ValueError):
        ensemble.compare_li_frames(b, p)


@pytest.mark.parametrize(
    "fault", ["two_li", "no_li", "no_o", "odd", "electrons", "size", "li_close", "dissociated"]
)
def test_li_state_and_contact_boundary(fault):
    b, p = sample()
    for row in [*b["frames"], *p]:
        a = row["atoms"]
        if fault == "two_li":
            a[2][0] = "Li"
        if fault == "no_li":
            a[0][0] = "H"
        if fault == "no_o":
            a[1][0] = "C"
        if fault == "odd":
            a.pop()
        if fault in ("electrons", "size"):
            a.extend([["O", [5.0 + i, 1.0, 1.0]] for i in range(10 if fault == "electrons" else 21)])
        if fault == "li_close":
            a[0][1][0] -= 0.9
        if fault == "dissociated":
            a[0][1][0] += 1.5
        reseal(row)
    with pytest.raises(ValueError):
        ensemble.compare_li_frames(b, p)


def test_export_rejects_extra_private_fields_and_altered_summary():
    b, p = sample()
    result = ensemble.compare_li_frames(b, p)
    for path, altered in [
        (("xtb_zero_source_index",), 1),
        (("pbe0", "reference"), "UHF"),
        (("pbe0", "grid_level"), 2),
        (("charge",), True),
        (("pbe0", "density_fitting"), 0),
        (("rows", 0, "pbe0_relative_kj_mol"), -1),
        (("rows", 0, "max_delta_angstrom"), math.nan),
        (("rows", 0, "raw_log"), "private"),
        (("rows", 0, "source_index"), True),
        (("rows", 0, "version"), "+cmd"),
        (("warnings", 0), "private"),
        (("projects",), [{"name": "private"}]),
        (("preview_id",), "private"),
    ]:
        bad = deepcopy(result)
        branch = bad
        for key in path[:-1]:
            branch = branch[key]
        branch[path[-1]] = altered
        with pytest.raises(ValueError):
            ensemble.li_comparison_files(bad)
    for bad in (None, {}, {"rows": [1, 2]}, dict(result, rows=result["rows"][::-1])):
        with pytest.raises(ValueError):
            ensemble.li_comparison_files(bad)
