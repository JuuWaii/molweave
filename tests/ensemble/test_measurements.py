"""Nonperiodic internal coordinates, signed torsions and explicit frame gaps."""

import csv
import json
import math
from copy import deepcopy
from xml.etree import ElementTree

import numpy as np
import pytest
from PIL import Image
from rdkit import Chem
from rdkit.Chem import rdMolTransforms

from molweave.ensemble import _trajectory, analyze_trajectory, measure_trajectory
from molweave.examples import TRAJECTORY, WATER_DIMER
from tests.ensemble.test_trajectory import context

BASE = [(0, 1, 0), (0, 0, 0), (2, 0, 0), (3, 0, 1)]
STEM = "s1-trajectory-measurements"
THREE = [[1, 2], [1, 2, 3], [1, 2, 3, 4]]


def frame(points):
    return "4\nXYZ\n" + "".join(
        f"{el} {x} {y} {z}\n" for el, (x, y, z) in zip("CONH", points, strict=True)
    )


def request(*groups):
    return [{"atoms": atoms} for atoms in groups]


def read(text, groups=THREE):
    p, plan = context(frame(BASE))
    rows = measure_trajectory(p, plan, system_id="s1", text=text, measurements=request(*groups))
    json.dumps(rows, allow_nan=False)
    return rows


def test_optional_selection_preserves_old_result_and_files(tmp_path):
    p, plan = context(WATER_DIMER)
    previous = {}
    for name, options in [("old", {}), ("empty", {"measurements": []})]:
        folder = tmp_path / name
        folder.mkdir()
        data = analyze_trajectory(p, plan, folder, text=TRAJECTORY["text"], **options)
        assert "frame_count" not in data["results"][0] and "measurements" not in data["results"][0]
        previous[name] = data, {f.name: f.read_bytes() for f in folder.iterdir()}
    assert previous["old"] == previous["empty"]
    before, files = previous["old"]
    selected = request([1, 4], [2, 1, 3], [3, 1, 4, 5])
    original = deepcopy((p, plan, selected))
    out = analyze_trajectory(p, plan, tmp_path, text=TRAJECTORY["text"], measurements=selected)
    assert original == (p, plan, selected)
    assert len(out["files"]) == len(files) + 3 and len(out["figures"]) == 2
    for path, content in files.items():
        assert (tmp_path / path).read_bytes() == content
    (result,) = out["results"]
    assert result["frame_count"] == 4 and result["values"] == before["results"][0]["values"]
    distance, angle, torsion = result["measurements"]
    assert distance == {
        "atoms": [1, 4],
        "elements": ["O", "O"],
        "kind": "distance",
        "label": "O1–O4",
        "unit": "Å",
        "series": [2.9, 2.98, 3.1, 3.22],
        "valid_count": 4,
        "undefined_count": 0,
        "minimum": 2.9,
        "maximum": 3.22,
        "mean": 3.05,
    }
    assert angle["label"] == "H2–O1–H3" and angle["kind"] == "angle"
    assert angle["series"] == pytest.approx([104.4572081772] * 4)
    assert torsion["kind"] == "dihedral" and torsion["series"] == [0.0] * 4
    assert all(torsion[k] is None for k in ("minimum", "mean", "maximum"))
    assert torsion["unit"] == angle["unit"] == "°"
    selected[0]["atoms"].reverse()
    assert distance["atoms"] == [1, 4]


def test_signed_orientation_matches_rdkit_and_proper_rotations():
    rng = np.random.default_rng(55)
    points = rng.normal(size=(64, 4, 3))
    rotation = np.array([[0.6, -0.8, 0.0], [0.8, 0.6, 0.0], [0.0, 0.0, 1.0]])
    translated = points @ rotation + [75.2, -28.0, 2.5]
    reflected = points * [1.0, 1.0, -1.0]
    text = "".join(map(frame, np.concatenate([points, translated, reflected])))
    rows = read(text)
    reversed_rows = read(text, [atoms[::-1] for atoms in THREE])
    ref = []
    conf = Chem.Conformer(4)
    for coords in points:
        for i, pos in enumerate(coords):
            conf.SetAtomPosition(i, pos.tolist())
        ref.append(
            [
                rdMolTransforms.GetBondLength(conf, 0, 1),
                rdMolTransforms.GetAngleDeg(conf, 0, 1, 2),
                rdMolTransforms.GetDihedralDeg(conf, 0, 1, 2, 3),
            ]
        )
    for row, opposite, expected in zip(rows, reversed_rows, np.array(ref).T, strict=True):
        assert row["atoms"] == opposite["atoms"][::-1]
        series = np.array(row["series"]).reshape(3, -1)
        np.testing.assert_allclose(series[0], expected, rtol=0, atol=1e-10)
        np.testing.assert_allclose(series[1], expected, rtol=0, atol=1e-10)
        sign = -1 if row["kind"] == "dihedral" else 1
        np.testing.assert_allclose(series[2], sign * expected, rtol=0, atol=1e-10)
        np.testing.assert_allclose(row["series"], opposite["series"], rtol=0, atol=1e-10)


def test_degenerate_arms_and_collinearity_do_not_hide_angular_endpoints():
    text = "".join(
        frame([a, *BASE[1:]])
        for a in [
            (1, 0, 0),
            (-1, 0, 0),
            (0, 1, 0),
            (0, -1, 0),
            (0, 1e-8, 0),
            (0, 1.01e-8, 0),
            (1, 1e-8, 0),
            (100, 1e-7, 0),
            (100, 2e-6, 0),
        ]
    )
    distance, angle, torsion = read(text)
    assert distance["series"][4] == 1e-8 and distance["valid_count"] == 9
    assert angle["series"][:6] == [0, 180, 90, 90, None, 90]
    assert angle["minimum"] == 0 and angle["maximum"] == 180 and angle["undefined_count"] == 1
    assert angle["mean"] == pytest.approx(sum(x for x in angle["series"] if x is not None) / 8)
    assert torsion["series"] == [None, None, 90, -90, None, 90, None, None, 90]
    assert torsion["undefined_count"] == 5 and torsion["valid_count"] == 4
    close = frame([BASE[0], BASE[1], (1e-9, 0, 0), BASE[3]])
    far = frame([*BASE[:3], (3, 0, 0)])
    opposite = frame([*BASE[:3], (3, -1, 0)])
    *_, torsion = read(close + far + opposite)
    assert torsion["series"] == [None, None, 180]
    _, angle, torsion = read(close * 2)
    for row in (angle, torsion):
        assert row["series"] == [None, None] and all(
            row[k] is None for k in ("minimum", "maximum", "mean")
        )


def test_wrap_and_undefined_frames_break_curve_and_leave_blanks(tmp_path):
    angles = [135, 179, -179, -90, None, 0, None]
    text = ""
    for v in angles:
        y, z = (0, 0) if v is None else (math.cos(math.radians(v)), math.sin(math.radians(v)))
        text += frame([*BASE[:3], (3, y, z)])
    p, plan = context(frame(BASE))
    data = analyze_trajectory(p, plan, tmp_path, text=text, measurements=request(THREE[-1]))
    json.dumps(data, allow_nan=False)
    (row,) = data["results"][0]["measurements"]
    assert row["series"] == pytest.approx(angles)
    assert row["valid_count"] == 5 and row["undefined_count"] == 2
    assert any("共线" in w for w in data["warnings"])
    assert "右手" in data["figures"][-1]["caption"]
    with (tmp_path / (STEM + ".csv")).open(encoding="utf-8", newline="") as f:
        table = list(csv.DictReader(f))
    assert list(table[0]) == [
        "frame",
        "measurement",
        "kind",
        "atoms",
        "elements",
        "value",
        "unit",
        "defined",
    ]
    assert len(table) == len(angles)
    for i, (item, v) in enumerate(zip(table, angles, strict=True), 1):
        assert item["frame"] == str(i) and item["measurement"] == "1"
        assert item["kind"] == "dihedral" and item["unit"] == "°"
        assert item["atoms"] == "1 2 3 4" and item["elements"] == "C O N H"
        assert item["defined"] == str(int(v is not None))
        if v is None:
            assert item["value"] == ""
        else:
            assert float(item["value"]) == pytest.approx(v)
    svg = ElementTree.parse(tmp_path / (STEM + ".svg"))
    pts = [(c.get("cx"), c.get("cy")) for c in svg.findall("{*}circle")]
    assert len(pts) == 5
    lines = [((l.get("x1"), l.get("y1")), (l.get("x2"), l.get("y2"))) for l in svg.findall("{*}line")]
    assert [(a, b) for a, b in lines if a in pts and b in pts] == [(pts[0], pts[1]), (pts[2], pts[3])]


def test_nearly_opposite_arms_retain_sign_and_angle_only_can_be_undefined(tmp_path):
    text = "".join(frame([*BASE[:3], (3, -1, z)]) for z in [1e-9, -1e-9])
    torsion = read(text)[-1]
    first, second = torsion["series"]
    assert 179.999 < first < 180 and second == pytest.approx(-first)
    p, plan = context(frame(BASE))
    tiny = frame([(0, 1e-12, 0), *BASE[1:]])
    data = analyze_trajectory(p, plan, tmp_path, text=tiny * 2, measurements=request(THREE[1]))
    (row,) = data["results"][0]["measurements"]
    assert row["valid_count"] == 0 and row["series"] == [None, None]
    assert any("夹角未定义" in w for w in data["warnings"])
    assert "均未定义" in data["figures"][-1]["analysis"]
    assert "Undefined in every frame" in (tmp_path / (STEM + ".svg")).read_text("utf-8")


def test_six_requests_csv_order_second_page_and_pure_recheck(tmp_path, monkeypatch):
    p, plan = context(WATER_DIMER, "s2")
    groups = [[4, 1], [2, 1, 3], [3, 1, 4, 5], [1, 2, 4], [3, 1, 4, 6], [1, 2, 4, 5]]
    args = {"system_id": "s2", "text": TRAJECTORY["text"], "measurements": request(*groups)}
    data = analyze_trajectory(p, plan, tmp_path, **args)
    json.dumps(data, allow_nan=False)
    assert len(data["figures"]) == 3 and len(data["files"]) == 12
    assert {f["path"] for f in data["files"]} == {f.name for f in tmp_path.iterdir()}
    for stem in ("s2-trajectory-measurements", "s2-trajectory-measurements-2"):
        with Image.open(tmp_path / (stem + ".png")) as im:
            assert im.size == (2880, 1680)
            im.verify()
        svg = (tmp_path / (stem + ".svg")).read_text(encoding="utf-8")
        if stem.endswith("-2"):
            assert "Undefined in every frame" in svg
            assert "O1–H2–O4–H5" in svg
    rows = data["results"][0]["measurements"]
    assert rows[-1]["valid_count"] == 0 and rows[-1]["series"] == [None] * 4
    assert rows[3]["series"] == rows[4]["series"] == [180.0] * 4
    with (tmp_path / "s2-trajectory-measurements.csv").open(encoding="utf-8", newline="") as f:
        table = list(csv.DictReader(f))
    assert len(table) == 24
    for i, item in enumerate(table):
        frame_index, slot = divmod(i, 6)
        assert int(item["frame"]) == frame_index + 1 and int(item["measurement"]) == slot + 1
        assert list(map(int, item["atoms"].split())) == groups[slot]
        x = rows[slot]["series"][frame_index]
        assert item["value"] == ("" if x is None else str(x))

    def unexpected(*args, **kwargs):
        pytest.fail("复核不得对齐、出图或写文件")

    monkeypatch.setattr(_trajectory, "_stats", unexpected)
    monkeypatch.setattr(_trajectory, "Output", unexpected)
    assert measure_trajectory(p, plan, **args) == rows
    text = args["text"].replace("O 2.900000", "O 2.800000", 1)
    reread = measure_trajectory(p, plan, **dict(args, text=text))
    assert reread[0]["series"][0] == 2.8
    for changes in [
        {"text": text.replace("H 0.957200", "C 0.957200", 1)},
        {"system_id": "s1"},
        {"text": text.replace("O 2.800000", "O 0.000000", 1)},
        {"measurements": None},
        {"measurements": request([1, 7])},
    ]:
        with pytest.raises(ValueError):
            measure_trajectory(p, plan, **dict(args, **changes))


@pytest.mark.parametrize(
    "bad",
    [
        {},
        "",
        False,
        (),
        [None],
        [1, 2],
        [{"atoms": [1, 2], "kind": "distance"}],
        [{"path": "../data.xyz"}],
        request([]),
        request([1]),
        request([1, 2, 3, 4, 5]),
        request([1, 1]),
        request([3, 2, 3, 1]),
        request([1, 2], [2, 1]),
        request([3, 1, 2], [3, 1, 2]),
        request([1, 2, 3], [3, 2, 1]),
        request([1, 2, 3, 4], [4, 3, 2, 1]),
        request((1, 2)),
        request("1 2"),
        request(None),
        request([1, 2], [1, 3], [1, 4], [2, 3], [2, 4], [3, 4], [1, 2, 3]),
        *(request([1, idx]) for idx in [True, False, 2.0, "2", None, {}, [], 0, -1, 5, 10**30]),
    ],
)
def test_invalid_measurement_does_not_write_files(tmp_path, bad):
    p, plan = context(frame(BASE))
    with pytest.raises(ValueError):
        analyze_trajectory(p, plan, tmp_path, text=frame(BASE) * 2, measurements=bad)
    assert not list(tmp_path.iterdir())


def test_measures_all_frames_without_downsampling():
    groups = [*THREE, [1, 3], [1, 3, 2], [1, 3, 2, 4]]
    text = frame(BASE) * 1999 + frame([*BASE[:3], (3, 0, -1)])
    rows = read(text, groups)
    assert len(rows) == 6
    assert all(len(row["series"]) == row["valid_count"] == 2000 for row in rows)
    assert rows[2]["series"][-2:] == [90.0, -90.0]
    with pytest.raises(ValueError, match="2000"):
        read(text + frame(BASE), groups)
