"""Single-frame positions and changes on synthetic, nonperiodic trajectories only."""

import json
import math
import subprocess
from copy import deepcopy
from dataclasses import replace

import pytest

from molweave import chemistry, ensemble
from molweave.ensemble import _trajectory
from tests.ensemble.test_neighbors import arguments, line_frame
from tests.ensemble.test_trajectory import context


def request(args=None, *, frame=2, cutoff_index=1, focus_atom=None):
    args = arguments() if args is None else args
    return {
        **{key: args[key] for key in ("project", "plan", "system_id", "text")},
        "stats": ensemble.neighbor_statistics(**args),
        "frame": frame,
        "cutoff_index": cutoff_index,
        "focus_atom": focus_atom,
    }


def geometry(raw, base, center, element, cutoffs, *, sid="s1"):
    p, q = context(base, sid=sid)
    return {
        "project": p,
        "plan": q,
        "system_id": sid,
        "text": raw,
        "center": center,
        "element": element,
        "cutoffs": cutoffs,
    }


def test_demo_exact_members_zero_first_and_changed_identity(monkeypatch):
    raw = chemistry.xtb_batch_example()
    base = "".join(raw.splitlines(keepends=True)[:26])
    args = request(geometry(raw, base, 24, "O", [2.1, 2.3, 2.5]), focus_atom=5)
    before = deepcopy(args)
    old_files = ensemble.neighbor_files(args["stats"])

    def forbidden(*a, **kw):
        pytest.fail("查看原帧不可对齐坐标、使用显示精度或启动外部进程")

    monkeypatch.setattr(_trajectory, "_stats", forbidden)
    monkeypatch.setattr(subprocess, "Popen", forbidden)
    first = ensemble.neighbor_structure(**dict(args, frame=1, focus_atom=None))
    assert first["focus_atom"] is None
    assert all(
        first[k] is None for k in ("previous_frame", "previous_count", "entered", "left", "retained")
    )
    assert first["count"] == 2 and first["center_element"] == "Li"
    assert first["center_xyz"] == [0.0, 0.0, 0.0]
    assert all(r["previous_distance"] is None for r in first["atoms"])
    assert [(r["atom"], r["status"]) for r in first["atoms"]] == [
        (8, "initial"),
        (2, "initial"),
        (5, "outside"),
    ]
    assert {round(a["distance"], 3) for a in first["atoms"]} == {2.1}
    assert first["atoms"][1]["distance"] < 2.1 < first["atoms"][2]["distance"]

    view = ensemble.neighbor_structure(**args)
    assert view["count"] == view["previous_count"] == 2
    assert view["entered"] == view["left"] == view["retained"] == 1
    assert (view["cutoff_index"], view["cutoff"], view["focus_atom"]) == (1, 2.1, 5)
    assert view["center_xyz"] == [0.25, 0, 0]
    assert view["candidate_count"] == 3 and view["omitted"] == 0
    assert [(a["atom"], a["status"]) for a in view["atoms"]] == [
        (2, "retained"),
        (5, "entered"),
        (8, "left"),
    ]
    for atom in view["atoms"]:
        assert atom["previous_distance"] == next(
            a["distance"] for a in first["atoms"] if a["atom"] == atom["atom"]
        )
        assert atom["distance"] == math.dist(view["center_xyz"], atom["xyz"])
    third = ensemble.neighbor_structure(**dict(args, frame=3))
    assert third["count"] == 0 and third["previous_count"] == third["left"] == 2
    assert third["entered"] == third["retained"] == 0
    assert third["center_xyz"] == [0, 0, 0.35]
    assert [a["status"] for a in third["atoms"]] == ["outside", "left", "left"]
    second_cut = ensemble.neighbor_structure(**dict(args, frame=3, cutoff_index=2))
    assert second_cut["count"] == second_cut["previous_count"] == 2
    assert [(a["atom"], a["status"]) for a in second_cut["atoms"]] == [
        (8, "entered"),
        (5, "retained"),
        (2, "left"),
    ]
    assert ensemble.neighbor_structure(**args) == view
    assert args == before and ensemble.neighbor_files(args["stats"]) == old_files
    for data in old_files.values():
        assert b"center_xyz" not in data and b'"xyz"' not in data and b"1.27840057" not in data


def test_absolute_unaligned_current_coordinates_and_no_private_source_text():
    base = "4\nreference\nLi 0 0 0\nO 1 0 0\nO 0 2 0\nH 0 0 1\n"
    title = "never_export_this =private() /hidden/file.xyz"
    prev = f"4\n{title}\nLi 10 1 9\nO 11 1 9\nO 10 4 9\nH 10 1 10\n"
    current = "4\nunits=Angstrom\nLi -12.25 30 4\nO -12.25 33 4\nO -1.125D1 30 4.000000000012345\nH 56.789012 1 10\n"
    args = request(
        geometry("\ufeff" + (prev + current).replace("\n", "\r\n"), base, 1, "O", [2], sid="s2"),
        focus_atom=2,
    )
    args["project"]["name"] = title
    v = ensemble.neighbor_structure(**args)
    assert v["frame"] == 2 and v["previous_frame"] == 1
    assert v["center_xyz"] == [-12.25, 30.0, 4.0]
    assert v["atoms"] == [
        {
            "atom": 3,
            "xyz": [-11.25, 30.0, 4.000000000012345],
            "distance": 1.0,
            "previous_distance": 3.0,
            "status": "entered",
        },
        {
            "atom": 2,
            "xyz": [-12.25, 33.0, 4.0],
            "distance": 3.0,
            "previous_distance": 1.0,
            "status": "left",
        },
    ]
    assert set(v) == {
        "frame",
        "previous_frame",
        "cutoff_index",
        "cutoff",
        "focus_atom",
        "center_element",
        "center_xyz",
        "candidate_count",
        "count",
        "previous_count",
        "entered",
        "left",
        "retained",
        "limit",
        "omitted",
        "atoms",
        "warnings",
    }
    serialized = json.dumps(v, allow_nan=False, ensure_ascii=False)
    assert all(
        token not in serialized
        for token in ("hidden", "never_export", "private", "56.789012", "previous_xyz", "s2")
    )
    assert "56.789012" not in repr(args["stats"]) and "never_export" not in repr(args["stats"])
    v["atoms"][0]["xyz"][0] = 1e4
    v["warnings"].clear()
    assert (
        json.dumps(ensemble.neighbor_structure(**args), allow_nan=False, ensure_ascii=False)
        == serialized
    )


def test_same_element_center_equal_distances_and_empty_frames():
    args = request(frame=3, cutoff_index=2, focus_atom=4)
    v = ensemble.neighbor_structure(**args)
    assert v["center_element"] == "O" and v["candidate_count"] == 3
    assert [a["atom"] for a in v["atoms"]] == [1, 3, 4]
    assert v["atoms"][0]["distance"] == v["atoms"][1]["distance"] == 3.0
    assert v["count"] == 0 and v["left"] == 1
    assert v["focus_atom"] == 4 and v["atoms"][-1]["status"] == "outside"
    v = ensemble.neighbor_structure(**dict(args, frame=4, cutoff_index=1))
    assert v["previous_count"] == 0 and v["count"] == v["entered"] == 2
    assert v["atoms"][0]["distance"] == v["cutoff"] == 1.5
    v = ensemble.neighbor_structure(**dict(args, frame=2, cutoff_index=1))
    assert v["previous_count"] == v["count"] == v["entered"] == v["left"] == v["retained"] == 0
    assert all(a["status"] == "outside" for a in v["atoms"])


def dense():
    # 96 ordered candidates. The nearest stays inside, 29 enter and 30 leave.
    def frame(ds):
        return "97\ngrid\nLi 0 0 0\n" + "".join(f"O {d} 0 0\n" for d in ds)

    now = list(range(1, 97))
    earlier = [120 + d if 2 <= d <= 30 else 60 - d if 61 <= d <= 90 else d for d in now]
    return request(
        geometry(frame(earlier) + frame(now), frame(now), 1, "O", [60, 62, 97]), focus_atom=97
    )


def test_dense_priority_totals_nearest_distant_focus_and_final_display_order():
    args = dense()
    v = ensemble.neighbor_structure(**args)
    assert v["candidate_count"] == 96
    assert v["limit"] == len(v["atoms"]) == v["omitted"] == 48
    assert (v["count"], v["previous_count"], v["retained"], v["entered"], v["left"]) == (
        60,
        61,
        31,
        29,
        30,
    )
    assert [r["atom"] for r in v["atoms"]] == [*range(2, 32), *range(62, 79), 97]
    assert v["atoms"][0]["status"] == "retained"
    assert v["atoms"][-1]["status"] == "outside"
    assert sum(r["status"] == "left" for r in v["atoms"]) == 17
    for focus in (None, 2):
        w = ensemble.neighbor_structure(**dict(args, focus_atom=focus))
        assert [r["atom"] for r in w["atoms"]] == [*range(2, 32), *range(62, 80)]
    # With no changes, inside candidates take the remaining slots by distance.
    w = ensemble.neighbor_structure(**dict(args, frame=1, cutoff_index=3))
    assert w["count"] == 67 and w["atoms"][-1]["atom"] == 97
    assert w["atoms"][:2] == [
        {
            "atom": 2,
            "xyz": [1.0, 0.0, 0.0],
            "distance": 1.0,
            "previous_distance": None,
            "status": "initial",
        },
        {
            "atom": 62,
            "xyz": [-1.0, 0.0, 0.0],
            "distance": 1.0,
            "previous_distance": None,
            "status": "initial",
        },
    ]
    assert "完整" in "".join(w["warnings"])


def test_stationary_dense_outside_fill_and_far_focus_are_bounded():
    xyz = line_frame(127)
    args = request(geometry(xyz * 2, xyz, 1, "O", [2]), focus_atom=2)
    v = ensemble.neighbor_structure(**args)
    assert v["omitted"] == 78 and v["retained"] == v["count"] == 2
    assert [r["atom"] for r in v["atoms"]] == [*range(127, 80, -1), 2]
    assert all(r["status"] == "outside" for r in v["atoms"][2:])
    assert {r["xyz"][0] for r in v["atoms"]} == set(range(1, 48)) | {126}
    assert len(json.dumps(v)) < 20000


@pytest.mark.parametrize(
    "key,value",
    [
        ("frame", None),
        ("frame", False),
        ("frame", True),
        ("frame", 1.0),
        ("frame", "2"),
        ("frame", -1),
        ("frame", 0),
        ("frame", 5),
        ("cutoff_index", 0),
        ("cutoff_index", True),
        ("cutoff_index", 1.0),
        ("cutoff_index", 4),
        ("cutoff_index", None),
        ("cutoff_index", "2"),
        ("focus_atom", 2),
        ("focus_atom", 5),
        ("focus_atom", 6),
        ("focus_atom", 0),
        ("focus_atom", True),
        ("focus_atom", 3.0),
        ("focus_atom", [1]),
        ("stats", {}),
        ("stats", None),
        ("stats", []),
        ("system_id", "s2"),
        ("text", ""),
        ("text", "\ud800"),
    ],
)
def test_strict_options_require_original_stats(key, value):
    with pytest.raises(ValueError):
        ensemble.neighbor_structure(**dict(request(), **{key: value}))


@pytest.mark.parametrize(
    "field,value",
    [
        ("center", 1),
        ("center", 2.0),
        ("center_element", "Li"),
        ("element", "H"),
        ("cutoffs", [1.5, 2, 9]),
        ("candidate_count", 2),
        ("atom_count", 6),
        ("frame_count", 5),
        ("warnings", ["private text"]),
    ],
)
def test_reject_altered_selection_and_metadata(field, value):
    req = request()
    req["stats"][field] = value
    with pytest.raises(ValueError):
        ensemble.neighbor_structure(**req)


@pytest.mark.parametrize(
    "fault",
    [
        "earlier",
        "current",
        "later",
        "flags",
        "summary",
        "candidates",
        "first-distance",
        "second-distance",
        "occurrences",
        "digest",
    ],
)
def test_bad_counts_or_distances_even_when_unchanged_view(fault):
    req = request(frame=2)
    stats = req["stats"]
    saved = stats["_details"]
    if fault in ("earlier", "current", "later"):
        stats["frames"][{"earlier": 0, "current": 1, "later": 2}[fault]]["counts"][0] += 1
    elif fault == "flags":
        stats["frames"][0]["changed"][0] = 0  # equal to False in Python, different data type
    elif fault == "summary":
        stats["summaries"][2]["mean_count"] = math.nan
    elif fault == "candidates":
        stats["_details"] = replace(saved, candidates=saved.candidates[::-1])
    elif fault in ("first-distance", "second-distance"):
        d = list(saved.distances)
        j = 0 if fault == "first-distance" else 1
        d[j] = (math.nextafter(d[j][0], math.inf), *d[j][1:])
        stats["_details"] = replace(saved, distances=tuple(d))
    elif fault == "occurrences":
        stats["_details"] = replace(saved, occurrences=())
    else:
        stats["_details"] = replace(saved, source_digest="0" * 64)
    with pytest.raises(ValueError):
        ensemble.neighbor_structure(**req)


def test_source_binding_rejects_equal_distances_from_another_original():
    req = request()
    shifted = req["text"].replace(" 0\n", " 10\n")
    other = request(dict(arguments(), text=shifted))
    assert req["stats"]["frames"] == other["stats"]["frames"]
    assert req["stats"]["summaries"] == other["stats"]["summaries"]
    for raw in (
        shifted,  # same oxygen distances, different absolute positions
        req["text"].replace("H 0 0 0.75", "H 0 0 0.875", 1),  # a non-candidate
        req["text"].replace("illustrative XYZ in angstrom", "modified title", 1),
        req["text"].replace("illustrative XYZ in angstrom", "Frame 1 aligned to frame 1 (angstrom)"),
        req["text"].replace("illustrative XYZ in angstrom", "pbc=T"),
        req["text"].replace("O 0 10 0", "C 0 10 0", 1),
        req["text"].replace("O 0 10 0", "O 0 nan 0", 1),
    ):
        with pytest.raises(ValueError):
            ensemble.neighbor_structure(**dict(req, text=raw))
    with pytest.raises(ValueError):
        ensemble.neighbor_structure(**dict(req, project=dict(req["project"], id="b" * 32)))
    changed = deepcopy(req)
    changed["project"]["selected_plan_id"] = changed["plan"]["id"] = "new-plan"
    with pytest.raises(ValueError):
        ensemble.neighbor_structure(**changed)
    changed = deepcopy(req)
    changed["project"]["structures"][0]["pbc"] = [False, False, True]
    with pytest.raises(ValueError):
        ensemble.neighbor_structure(**changed)
    changed = deepcopy(req)
    changed["system_id"] = "s2"
    changed["plan"]["system_ids"].append("s2")
    for key in ("systems", "structures"):
        items = changed["project"][key]
        items.append(dict(items[0], id="s2"))
    with pytest.raises(ValueError):
        ensemble.neighbor_structure(**changed)


def test_inclusive_boundary_and_underflow_safe_distances():
    tiny = "2\noriginal\nO 0 0 0\nO 1e-250 0 0\n"
    near = f"2\noriginal\nO 0 0 0\nO {math.nextafter(2.0, math.inf)} 0 0\n"
    exact = "2\noriginal\nO 0 0 0\nO 2 0 0\n"
    args = request(geometry(tiny + near + exact, exact, 1, "O", [1e-250, 2]))
    middle = ensemble.neighbor_structure(**args)
    (atom,) = middle["atoms"]
    assert atom["previous_distance"] == 1e-250 and atom["status"] == "left"
    final = ensemble.neighbor_structure(**dict(args, frame=3, cutoff_index=2))
    (atom,) = final["atoms"]
    assert atom["distance"] == final["cutoff"] == 2.0
    assert atom["previous_distance"] > 2.0 and atom["status"] == "entered"


def test_last_frame_replays_with_the_actual_previous_not_last_viewed_frame():
    xyz = line_frame(53)
    prev = xyz.replace("O 1 0 0", "O 1.125 0 0")
    final = xyz.replace("O 1 0 0", "O 0.875 0 0")
    args = request(geometry(xyz * 1998 + prev + final, xyz, 1, "O", [1]), frame=2000)
    last = ensemble.neighbor_structure(**args)
    first = ensemble.neighbor_structure(**dict(args, frame=1))
    assert last == ensemble.neighbor_structure(**args)
    assert first["previous_count"] is None and first["count"] == 1
    assert last["previous_frame"] == 1999 and last["previous_count"] == 0
    assert last["count"] == last["entered"] == 1
    assert last["atoms"][0] == {
        "atom": 53,
        "status": "entered",
        "distance": 0.875,
        "previous_distance": 1.125,
        "xyz": [0.875, 0.0, 0.0],
    }


def test_zero_neighbors_preserves_nearest_outside_even_when_more_than_48_leave():
    def line(ds):
        return "62\nsynthetic\nLi 0 0 0\n" + "".join(f"O {d} 0 0\n" for d in ds)

    prev = line([101, *range(1, 61)])
    now = line(range(61, 122))
    req = request(geometry(prev + now, prev, 1, "O", [60]), focus_atom=62)
    view = ensemble.neighbor_structure(**req)
    assert view["count"] == 0 and view["previous_count"] == view["left"] == 60
    assert [a["atom"] for a in view["atoms"]] == [*range(2, 49), 62]
    assert view["atoms"][0]["status"] == "outside"
    assert view["atoms"][-1]["status"] == "left"
    assert view["atoms"][-1]["xyz"] == [121.0, 0.0, 0.0]
    assert view["atoms"][-1]["previous_distance"] == 60


def test_dense_boundary_ties_use_smallest_atom_until_focus_is_requested():
    xyz = line_frame(50).replace("O 49 0 0", "O -48 0 0")
    req = request(geometry(xyz * 2, xyz, 1, "O", [48]), frame=1)
    view = ensemble.neighbor_structure(**req)
    assert view["count"] == 49 and view["omitted"] == 1
    assert view["atoms"][-1]["atom"] == 2
    focused = ensemble.neighbor_structure(**dict(req, focus_atom=3))
    assert focused["atoms"][-1]["atom"] == 3
    assert all(a["status"] == "initial" for a in focused["atoms"])
    xyz = line_frame(49)
    exact = ensemble.neighbor_structure(**request(geometry(xyz * 2, xyz, 1, "O", [48])))
    assert exact["count"] == exact["retained"] == len(exact["atoms"]) == 48
    assert exact["omitted"] == 0
