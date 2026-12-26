"""Offline distance cutoffs on explicit, unaligned synthetic XYZ frames."""

import csv
import io
import json
import math
import random
import subprocess
from copy import deepcopy
from itertools import product

import pytest

from molweave import chemistry, ensemble
from molweave.ensemble import _trajectory
from tests.ensemble.test_trajectory import context


def oxygen(left, right, title="illustrative XYZ in angstrom"):
    # O2 is the center. H5 is closer than the candidate oxygens but is excluded.
    return f"5\n{title}\nO -{left} 0 0\nO 0 0 0\nO {right} 0 0\nO 0 10 0\nH 0 0 0.75\n"


FRAMES = [oxygen(2, 2.5), oxygen(2.5, 2), oxygen(3, 3), oxygen(1.5, 1.5)]


def arguments():
    project, plan = context(FRAMES[0])
    return {
        "project": project,
        "plan": plan,
        "system_id": "s1",
        "center": 2,
        "element": "O",
        "cutoffs": [1.5, 2, 2.5],
        "text": "".join(FRAMES),
    }


def table(files, name):
    return list(csv.DictReader(io.StringIO(files[name].decode("utf-8"))))


def test_same_element_exclusion_zeroes_identity_and_ties(monkeypatch):
    args = arguments()
    before = deepcopy(args)

    def forbidden(*a, **kw):
        pytest.fail("不得启动外部进程、对齐或以显示精度重写坐标")

    monkeypatch.setattr(subprocess, "Popen", forbidden)
    monkeypatch.setattr(_trajectory, "_stats", forbidden)
    info = ensemble.neighbor_statistics(**args)
    assert args == before and info["cutoffs"] is not args["cutoffs"]
    assert info["center_element"] == info["element"] == "O"
    assert info["candidate_count"] == 3 and info["atom_count"] == 5
    assert info["frame_count"] == 4
    assert [f["counts"] for f in info["frames"]] == [[0, 1, 2], [0, 1, 2], [0, 0, 0], [2, 2, 2]]
    assert [f["nearest_atom"] for f in info["frames"]] == [1, 3, 1, 1]
    assert [f["nearest_distance"] for f in info["frames"]] == [2, 2, 3, 1.5]
    assert [f["changed"] for f in info["frames"]] == [
        [False, False, False],
        [False, True, False],
        [False, True, True],
        [True, True, True],
    ]
    small, medium, large = info["summaries"]
    assert [s["changes"] for s in info["summaries"]] == [1, 3, 2]
    assert [s["same_count_changes"] for s in info["summaries"]] == [0, 1, 0]
    assert small["empty_frames"] == 3 and small["mean_count"] == 0.5
    assert medium == {
        "cutoff": 2.0,
        "mean_count": 1.0,
        "min_count": 0,
        "max_count": 2,
        "empty_frames": 1,
        "changes": 3,
        "same_count_changes": 1,
        "histogram": [
            {"count": 0, "frames": 1, "fraction": 0.25},
            {"count": 1, "frames": 2, "fraction": 0.5},
            {"count": 2, "frames": 1, "fraction": 0.25},
        ],
    }
    assert large["empty_frames"] == 1 and large["mean_count"] == 1.5
    assert [r["count"] for r in large["histogram"]] == [0, 2]
    saved = deepcopy(info)
    atoms = ensemble.neighbor_page(info, section="atoms", offset=0)
    assert atoms == {
        "section": "atoms",
        "offset": 0,
        "frame": None,
        "total": 3,
        "rows": [
            {"atom": 1, "occurrences": [1, 2, 3], "fractions": [0.25, 0.5, 0.75]},
            {"atom": 3, "occurrences": [1, 2, 3], "fractions": [0.25, 0.5, 0.75]},
            {"atom": 4, "occurrences": [0, 0, 0], "fractions": [0.0, 0.0, 0.0]},
        ],
    }
    frame = ensemble.neighbor_page(info, section="frame", frame=2, offset=0)
    assert frame["rows"] == [
        {"atom": 3, "distance": 2, "inside": [False, True, True]},
        {"atom": 1, "distance": 2.5, "inside": [False, False, True]},
        {"atom": 4, "distance": 10, "inside": [False, False, False]},
    ]
    assert [
        r["atom"] for r in ensemble.neighbor_page(info, section="frame", frame=3, offset=0)["rows"]
    ] == [1, 3, 4]
    atoms["rows"][0]["occurrences"][0] = 999
    frame["rows"][0]["inside"].clear()
    assert info == saved


def test_builtin_glyme_rounding_and_no_recommended_cutoff():
    text = chemistry.xtb_batch_example()
    p, plan = context("".join(text.splitlines(keepends=True)[:26]))
    stats = ensemble.neighbor_statistics(
        p, plan, system_id="s1", text=text, center=24, element="O", cutoffs=[2.1, 2.3, 2.5]
    )
    assert [row["counts"] for row in stats["frames"]] == [[2, 3, 3], [2, 2, 3], [0, 2, 3]]
    assert [row["nearest_atom"] for row in stats["frames"]] == [8, 2, 8]
    assert [summary["same_count_changes"] for summary in stats["summaries"]] == [1, 1, 0]
    page = ensemble.neighbor_page(stats, section="frame", frame=1, offset=0)
    rows = page["rows"]
    assert [r["atom"] for r in rows] == [8, 2, 5]
    assert {round(r["distance"], 3) for r in rows} == {2.1}
    assert rows[1]["distance"] < 2.1 < rows[2]["distance"]
    assert [r["inside"][0] for r in rows] == [True, True, False]
    assert rows[-1]["distance"] == pytest.approx(2.1000000018837026, rel=0, abs=1e-15)
    for n in (1, 2, 3):
        source = text.splitlines()[26 * (n - 1) + 2 : 26 * n]
        origin = [float(x) for x in source[-1].split()[1:]]
        for r in ensemble.neighbor_page(stats, section="frame", frame=n, offset=0)["rows"]:
            atom = [float(x) for x in source[r["atom"] - 1].split()[1:]]
            assert r["distance"] == math.dist(origin, atom)


def test_window_inclusivity_and_equal_count_without_identity_change():
    a = math.nextafter(2.0, -math.inf)
    b = math.nextafter(2.0, math.inf)
    text = oxygen(2, b) + oxygen(b, a) + oxygen(a, b) + oxygen(2, b)
    stats = ensemble.neighbor_statistics(**dict(arguments(), text=text, cutoffs=[a, 2, b]))
    assert [f["counts"] for f in stats["frames"]] == [[0, 1, 2], [1, 1, 2], [1, 1, 2], [0, 1, 2]]
    assert [s["changes"] for s in stats["summaries"]] == [3, 2, 0]
    assert [s["same_count_changes"] for s in stats["summaries"]] == [1, 2, 0]
    assert stats["frames"][1]["nearest_atom"] != stats["frames"][2]["nearest_atom"]
    assert not stats["frames"][2]["changed"][2]


def test_extreme_distances_and_bom_crlf_without_squared_underflow():
    text = "\ufeff2\r\nunits=Å\r\nC 0 0 0\r\nO 1D-250 0 0\r\n2\r\n\r\nC 100000 100000 100000\r\nO -100000 -100000 -100000\r\n"
    p, plan = context("2\n\nC 0 0 0\nO 1.2 0 0\n", sid="s2")
    stats = ensemble.neighbor_statistics(
        p, plan, system_id="s2", text=text, center=1, element="O", cutoffs=[5e-324, 1e-250, 1_000_000]
    )
    assert [f["counts"] for f in stats["frames"]] == [[0, 1, 1], [0, 0, 1]]
    assert [f["nearest_distance"] for f in stats["frames"]] == [1e-250, math.hypot(*([200000] * 3))]
    assert stats["summaries"][0]["histogram"] == [{"count": 0, "frames": 2, "fraction": 1.0}]
    assert stats["summaries"][2]["histogram"] == [{"count": 1, "frames": 2, "fraction": 1.0}]


def test_files_preserve_raw_precision_exclude_coordinates_and_reconstruct_statistics():
    args = arguments()
    secret = "private-xyz-token"
    args["text"] = args["text"].replace("illustrative XYZ in angstrom", f"={secret} / local-path")
    args["project"]["name"] = secret
    stats = ensemble.neighbor_statistics(**args)
    before = deepcopy(stats)
    files = ensemble.neighbor_files(stats)
    assert stats == before and files == ensemble.neighbor_files(stats)
    assert set(files) == {
        "frames.csv",
        "atoms.csv",
        "histogram.csv",
        "members.csv",
        "neighbors.json",
        "README.txt",
    }
    assert all(
        type(data) is bytes and secret not in data.decode() and "O 0 10 0" not in data.decode()
        for data in files.values()
    )
    assert secret not in repr(stats)
    assert "首帧" in files["README.txt"].decode()
    report = json.loads(files["neighbors.json"])
    assert report.pop("definitions")["distance_unit"] == "Å"
    assert report == {k: v for k, v in stats.items() if not k.startswith("_")}
    assert all(k not in report for k in ("text", "name", "atoms", "system_id", "path", "_details"))
    members = table(files, "members.csv")
    assert len(members) == 12
    assert [(int(m["frame"]), int(m["atom"])) for m in members] == [
        (i, j) for i in range(1, 5) for j in (1, 3, 4)
    ]
    hist = table(files, "histogram.csv")
    frames = table(files, "frames.csv")
    atoms = table(files, "atoms.csv")
    assert [int(row["atom"]) for row in atoms] == [1, 3, 4]
    for j, t in enumerate(report["cutoffs"], 1):
        assert sum(int(r["frames"]) for r in hist if int(r["cutoff_index"]) == j) == 4
        previous = None
        for row, source in zip(frames, report["frames"], strict=True):
            assert int(row["nearest_atom"]) == source["nearest_atom"]
            assert float(row["nearest_distance_angstrom"]) == source["nearest_distance"]
            selected = [m for m in members if m["frame"] == row["frame"]]
            hits = {m["atom"] for m in selected if float(m["distance_angstrom"]) <= t}
            assert hits == {m["atom"] for m in selected if int(m[f"inside_{j}"])}
            assert len(hits) == int(row[f"count_{j}"]) == source["counts"][j - 1]
            assert int(row[f"changed_{j}"]) == int(previous is not None and hits != previous)
            previous = hits
        for atom in atoms:
            total = sum(int(m[f"inside_{j}"]) for m in members if m["atom"] == atom["atom"])
            assert total == int(atom[f"occurrences_{j}"])
            assert total / 4 == float(atom[f"fraction_{j}"])
    stats["frames"][1]["counts"][1] = 999
    with pytest.raises(ValueError):
        ensemble.neighbor_files(stats)


@pytest.mark.parametrize("center", [None, 0, 6, -1, 1.2, 2.0, True, "2", [2]])
def test_invalid_center(center):
    with pytest.raises(ValueError):
        ensemble.neighbor_statistics(**dict(arguments(), center=center))


@pytest.mark.parametrize(
    "element", ["", None, "o", "O ", "oxygen", "Ｃ", "Xx", "Na", True, ["O"], "=cmd"]
)
def test_invalid_or_missing_element(element):
    with pytest.raises(ValueError):
        ensemble.neighbor_statistics(**dict(arguments(), element=element))


def test_center_cannot_be_its_only_candidate():
    with pytest.raises(ValueError, match="排除中心"):
        ensemble.neighbor_statistics(**dict(arguments(), center=5, element="H"))


@pytest.mark.parametrize(
    "cutoffs",
    [
        [],
        None,
        (1.0, 2.0),
        1.0,
        "2.1",
        ["1"],
        [True],
        [{}],
        [[1.0]],
        [None],
        [0],
        [-1],
        [-0.0],
        [math.nan],
        [math.inf],
        [-math.inf],
        [1, math.nan],
        [1_000_001],
        [10**402],
        [2, 2.0],
        [3, 2],
        [1, 1.0, 3],
        [1, 2, 3, 4],
    ],
)
def test_invalid_thresholds(cutoffs):
    with pytest.raises(ValueError):
        ensemble.neighbor_statistics(**dict(arguments(), cutoffs=cutoffs))


@pytest.mark.parametrize(
    "bad",
    [
        {"offset": True},
        {"offset": -1},
        {"offset": 3},
        {"offset": 1.0},
        {"offset": "0"},
        {"section": "frame"},
        {"section": "frame", "frame": 0},
        {"section": "frame", "frame": 5},
        {"section": "frame", "frame": False},
        {"section": "frame", "frame": 2.0},
        {"section": "frames", "frame": 1},
        {"section": "atoms", "frame": 1},
        {"section": None},
        {"section": []},
    ],
)
def test_invalid_page(bad):
    stats = ensemble.neighbor_statistics(**arguments())
    with pytest.raises(ValueError):
        ensemble.neighbor_page(stats, **({"section": "atoms", "offset": 0} | bad))


def test_public_preview_alone_does_not_grant_page_or_export():
    stats = ensemble.neighbor_statistics(**arguments())
    public = {k: v for k, v in stats.items() if not k.startswith("_")}
    with pytest.raises(ValueError):
        ensemble.neighbor_page(public, section="atoms", offset=0)
    with pytest.raises(ValueError):
        ensemble.neighbor_files(public)


@pytest.mark.parametrize(
    "key,value",
    [
        ("periodic", True),
        ("pbc", [False, True, False]),
        ("cell", [[0, 0, 1]]),
        ("role", "bulk"),
        ("role", "macromolecule"),
        ("role", "surface"),
        ("atoms", []),
    ],
)
def test_nonperiodic_prepared_structure_only(key, value):
    args = arguments()
    args["project"]["structures"][0][key] = value
    with pytest.raises(ValueError):
        ensemble.neighbor_statistics(**args)


def test_reject_wrong_system_plan_and_identity():
    args = arguments()
    with pytest.raises(ValueError):
        ensemble.neighbor_statistics(**dict(args, system_id="s2"))
    with pytest.raises(ValueError):
        ensemble.neighbor_statistics(**dict(args, plan={"id": "not-selected", "system_ids": ["s1"]}))
    args["project"]["structures"].append(deepcopy(args["project"]["structures"][0]))
    with pytest.raises(ValueError):
        ensemble.neighbor_statistics(**args)
    args = arguments()
    args["plan"]["id"] = args["project"]["selected_plan_id"] = "macro-ensemble"
    with pytest.raises(ValueError):
        ensemble.neighbor_statistics(**args)


@pytest.mark.parametrize(
    "bad",
    [
        "",
        None,
        FRAMES[0],
        FRAMES[0] + "\ud800",
        FRAMES[0] + FRAMES[1].replace("O 0 10 0", "H 0 10 0").replace("H 0 0 0.75", "O 0 0 0.75"),
        FRAMES[0] + FRAMES[1].replace("H 0 0 0.75", "H 0 0 0"),
        FRAMES[0] + FRAMES[1].replace("O 0 10 0", "O 0 1e999 0"),
        FRAMES[0] + FRAMES[1].replace("O 0 10 0", "O 0 1e-999 0"),
        FRAMES[0] + FRAMES[1].replace("O 0 10 0", "O 0 nan 0"),
        FRAMES[0] + FRAMES[1].replace("O 0 10 0", "O 0 1 1 extra"),
        FRAMES[0] + FRAMES[1].replace("O 0 10 0", "O 0 100001 0"),
        *[
            FRAMES[0] + oxygen(2, 3, s)
            for s in (
                "units=cm",
                "bohr",
                "pbc=T",
                "Lattice=1",
                "分数坐标",
                "ｎｍ",
                "Frame 2 aligned to frame 1 (angstrom)",
            )
        ],
    ],
)
def test_reject_invalid_full_trajectory(bad):
    with pytest.raises(ValueError):
        ensemble.neighbor_statistics(**dict(arguments(), text=bad))


def line_frame(n):
    return f"{n}\ntest in angstrom\nLi 0 0 0\n" + "".join(f"O {i} 0 0\n" for i in range(n - 1, 0, -1))


def test_pagination_order_not_truncated_and_no_zero_hit_loss():
    xyz = line_frame(104)
    p, plan = context(xyz)
    stats = ensemble.neighbor_statistics(
        p, plan, system_id="s1", text=xyz * 2, center=1, element="O", cutoffs=[1]
    )
    assert stats["candidate_count"] == 103
    assert stats["frames"][0]["nearest_atom"] == 104
    for mode, expected in (("frame", list(range(104, 1, -1))), ("atoms", list(range(2, 105)))):
        pages = [
            ensemble.neighbor_page(
                stats, section=mode, frame=1 if mode == "frame" else None, offset=start
            )
            for start in (0, 50, 100)
        ]
        assert [len(page["rows"]) for page in pages] == [50, 50, 3]
        assert [row["atom"] for page in pages for row in page["rows"]] == expected
        assert all(page["total"] == 103 for page in pages)
    assert ensemble.neighbor_page(stats, section="atoms", offset=102)["rows"] == [
        {"atom": 104, "occurrences": [2], "fractions": [1.0]}
    ]
    assert ensemble.neighbor_page(stats, section="frame", frame=2, offset=1)["rows"][0] == {
        "atom": 103,
        "distance": 2.0,
        "inside": [False],
    }
    files = ensemble.neighbor_files(stats)
    assert len(table(files, "members.csv")) == 206
    assert len(table(files, "atoms.csv")) == 103


def test_original_limits_and_late_frame_access():
    xyz = line_frame(125)
    last = xyz.replace("O 1 0 0", "O 0.75 0 0")
    p, plan = context(xyz)
    options = {"system_id": "s1", "center": 1, "element": "O", "cutoffs": [0.75, 1]}
    stats = ensemble.neighbor_statistics(p, plan, text=xyz * 1999 + last, **options)
    assert stats["atom_count"] * stats["frame_count"] == 250_000
    assert stats["summaries"][0]["empty_frames"] == 1999
    assert stats["frames"][-1]["changed"] == [True, False]
    assert ensemble.neighbor_page(stats, section="frame", frame=2000, offset=0)["rows"][0] == {
        "atom": 125,
        "distance": 0.75,
        "inside": [True, True],
    }
    assert ensemble.neighbor_page(stats, section="atoms", offset=123)["rows"][0]["occurrences"] == [
        1,
        2000,
    ]
    for bad in (FRAMES[0] * 2001, "字" * (16 * 1024**2 // 3 + 1)):
        with pytest.raises(ValueError, match="2000|16 MiB"):
            ensemble.neighbor_statistics(**dict(arguments(), text=bad))
    larger = line_frame(126)
    p, plan = context(larger)
    with pytest.raises(ValueError, match="25 万"):
        ensemble.neighbor_statistics(p, plan, text=larger * 1985, **options)


def test_nonaxial_integer_grid_against_squared_distance_reference():
    """Compare the complete candidate windows to an exact integer reference."""
    grid = [point for point in product(range(-7, 8), repeat=3) if any(point)]
    rng = random.Random(2026)
    frames, references = [], []
    limits = [3, 5, 7]
    for frame in range(12):
        offset = (3 * frame, -5 * frame, 9 * frame)
        points = rng.sample(grid, 101)
        coords = [(0, 0, 0), *points]
        frames.append(
            "102\ntest grid\n"
            + "".join(
                "O " + " ".join(str(a + b) for a, b in zip(point, offset, strict=True)) + "\n"
                for point in coords
            )
        )
        references.append({i: x * x + y * y + z * z for i, (x, y, z) in enumerate(points, 2)})
    p, plan = context(frames[0])
    stats = ensemble.neighbor_statistics(
        p, plan, system_id="s1", text="".join(frames), center=1, element="O", cutoffs=limits
    )
    previous = None
    totals = {i: [0, 0, 0] for i in range(2, 103)}
    for frame, expected in zip(stats["frames"], references, strict=True):
        inside = [{i for i, d2 in expected.items() if d2 <= c * c} for c in limits]
        assert frame["counts"] == [len(group) for group in inside]
        assert frame["changed"] == [
            previous is not None and group != previous[j] for j, group in enumerate(inside)
        ]
        previous = inside
        ordered = sorted(expected, key=lambda i: (expected[i], i))
        assert frame["nearest_atom"] == ordered[0]
        rows = []
        for offset in (0, 50, 100):
            rows.extend(
                ensemble.neighbor_page(stats, section="frame", frame=frame["frame"], offset=offset)[
                    "rows"
                ]
            )
        assert [r["atom"] for r in rows] == ordered
        for r in rows:
            atom = r["atom"]
            assert r["inside"] == [atom in group for group in inside]
            assert r["distance"] == pytest.approx(math.sqrt(expected[atom]), rel=1e-15)
            for j, group in enumerate(inside):
                totals[atom][j] += int(atom in group)
    for offset in (0, 50, 100):
        for r in ensemble.neighbor_page(stats, section="atoms", offset=offset)["rows"]:
            assert r["occurrences"] == totals[r["atom"]]
            assert r["fractions"] == [n / len(frames) for n in totals[r["atom"]]]
