"""Geometric invariants, including ambiguous mappings and real signed half turns."""

import math
from itertools import combinations

import numpy as np
import pytest

from molweave import path_geometry as geom
from molweave.assembly_geometry import _rotation

A, B = geom.EXAMPLE
ATOM_IDS = [4, 1, 3, 5]


def points(frame):
    return np.array([[a[k] for k in "xyz"] for a in frame["atoms"]])


def text(elements, coordinates):
    return f"{len(elements)}\nExample\n" + "".join(
        f"{e} {x} {y} {z}\n" for e, (x, y, z) in zip(elements, coordinates, strict=True)
    )


def distance(matrix, i, j):
    return math.dist(matrix[i - 1], matrix[j - 1])


def test_formic_acid_endpoints_and_cartesian_collapse():
    v = geom.inspect(A, B)
    assert v["atoms_count"] == 5 and v["electrons"] == 24 and v["formula"] == "CH2O2"
    assert v["bonds"] == [[1, 2], [1, 3], [1, 4], [3, 5]]
    assert [(x["axis"], x["moving"]) for x in v["axes"]] == [([1, 3], [3, 5]), ([3, 1], [1, 2, 4])]
    assert not v["blockers"]
    for n in (5, 7, 9):
        path = geom.seed(v, "linear", n, ATOM_IDS, None)
        frames = path["frames"]
        assert not path["ready"] and path["moving"] == [] and path["turn_deg"] is None
        assert len(frames) == n
        assert not frames[0]["risks"] and not frames[-1]["risks"]
        midpoint = frames[n // 2]
        assert "3–5" in midpoint["risks"][0] and "坍缩" in midpoint["risks"][0]
        assert distance(points(midpoint), 3, 5) == pytest.approx(0.541043, abs=1e-6)
        p, q = points(frames[0]), points(frames[-1])
        for frame in frames:
            f = frame["t"]
            np.testing.assert_allclose(points(frame), p * (1 - f) + q * f, atol=1e-14)
    unmeasured = geom.seed(v, "linear", 7, [], None)
    assert not unmeasured["ready"] and all(x["dihedral_deg"] is None for x in unmeasured["frames"])


def check_arc(view, ids, turn, n=7):
    result = geom.seed(view, "arc", n, ids, "positive" if turn > 0 else "negative")
    assert result["turn_deg"] == pytest.approx(turn, abs=1e-7)
    assert result["ready"], [x["risks"] for x in result["frames"]]
    a, b = points(view["a"]), points(view["b"])
    fit = view["alignment"]
    r = np.array(fit["rotation"])
    assert fit["determinant"] == pytest.approx(1)
    np.testing.assert_allclose(r.T @ r, np.eye(3), atol=1e-12)
    frames = result["frames"]
    assert len(frames) == n and frames[0]["atoms"] == view["a"]["atoms"]
    np.testing.assert_allclose(points(frames[-1]), b @ r + fit["translation"], atol=3e-11)
    assert fit["raw_rmsd"] == pytest.approx(np.sqrt(((a - b) ** 2).sum() / len(a)))
    assert fit["aligned_rmsd"] == pytest.approx(np.sqrt(((a - points(frames[-1])) ** 2).sum() / len(a)))
    for index, frame in enumerate(frames):
        t = index / (n - 1)
        assert frame["index"] == index + 1 and frame["t"] == t
        assert math.remainder(
            frame["dihedral_deg"] - frames[0]["dihedral_deg"] - t * turn, 360
        ) == pytest.approx(0, abs=1e-7)
        p = points(frame)
        for i, j in view["bonds"]:
            assert distance(p, i, j) == pytest.approx(
                (1 - t) * distance(a, i, j) + t * distance(b, i, j), abs=1e-8
            )
        for name in ("closest", "closest_nonbonded"):
            options = [
                (distance(p, i, j), i, j)
                for i, j in combinations(range(1, len(a) + 1), 2)
                if name == "closest" or [i, j] not in view["bonds"]
            ]
            d, i, j = min(options)
            assert frame[name] == {"distance": d, "i": i, "j": j}
    return frames


def test_half_turn_choice_and_reverse_preserve_both_geometries_and_intermediate_lengths():
    for a, b in ((A, B), (B, A)):
        v = geom.inspect(a, b)
        for n in (5, 7, 9):
            positive = check_arc(v, ATOM_IDS, 180, n)
            negative = check_arc(v, ATOM_IDS, -180, n)
            assert points(positive[n // 2])[4, 2] == pytest.approx(
                -points(negative[n // 2])[4, 2], abs=1e-9
            )
            assert abs(points(negative[n // 2])[4, 2]) > 0.7
    check_arc(geom.inspect(A, B), ATOM_IDS[::-1], 180)


def ethane(angle):
    rows = [[0, 0, 0], [0, 0, 1.54]]
    for offset, z in ((0, -0.36), (angle, 1.90)):
        for n in range(3):
            phi = math.radians(offset + 120 * n)
            rows.append([1.02 * math.cos(phi), 1.02 * math.sin(phi), z])
    return np.array(rows)


def test_rigid_coordinate_change_arbitrary_axis_and_group_rotates_as_a_unit():
    a, b = ethane(21), ethane(66)
    elems = "CCHHHHHH"
    r = _rotation(np.ones(3) / math.sqrt(3), math.sin(2.3), math.cos(2.3))
    v = geom.inspect(text(elems, a @ r + [5, -3, 1]), text(elems, b @ r.T + [-2000, 3812, 4001]))
    assert v["alignment"]["raw_rmsd"] > 5000 and v["alignment"]["aligned_rmsd"] < 0.5
    assert v["axes"][0]["moving"] == [2, 6, 7, 8]
    frames = check_arc(v, [3, 1, 2, 6], 45)
    long = check_arc(v, [3, 1, 2, 6], -315, 9)
    for f in frames + long:
        for group in ([1, 3, 4, 5], [2, 6, 7, 8]):
            for i, j in combinations(group, 2):
                assert distance(points(f), i, j) == pytest.approx(distance(a, i, j), abs=1e-9)
    out = geom.seed(v, "linear", 7, [], None)
    assert out["ready"] and not any(x["risks"] for x in out["frames"])
    same = geom.inspect(text(elems, a), text(elems, a @ r + 1))
    assert "等价" in "".join(same["blockers"])


def test_mirror_same_element_swap_different_connectivity_and_linear_degeneracy():
    e = "CCHHHHHH"
    a = ethane(30)
    for b, reason in (
        (a * [1, -1, 1], "镜像"),
        (a[[0, 1, 3, 2, 4, 5, 6, 7]], "取向"),
        (a[[0, 1, 5, 3, 4, 2, 6, 7]], "近邻不同"),
    ):
        v = geom.inspect(text(e, a), text(e, b))
        assert reason in "".join(v["blockers"]) and not v["axes"]
        assert v["alignment"]["determinant"] == pytest.approx(1)
        with pytest.raises(ValueError):
            geom.seed(v, "linear", 5, [], None)
    line = "4\n\nH 0 0 0\nC 1.05 0 0\nC 2.27 0 0\nH 3.32 0 0\n"
    assert "共线" in "".join(geom.inspect(line, line.replace("3.32", "3.33"))["blockers"])


def test_no_ring_cut_no_multiple_bond_no_axis_without_measurable_angle():
    c = []
    for n in range(3):
        u = math.radians(120 * n)
        c.extend(
            [[r * math.cos(u), r * math.sin(u), z] for r, z in ((0.87, 0), (1.46, 0.9), (1.46, -0.9))]
        )
    ring = text("CHH" * 3, c)
    v = geom.inspect(ring, text("CHH" * 3, np.array(c) * 1.007))
    assert not v["axes"] and not v["blockers"]
    with pytest.raises(ValueError, match="转轴"):
        geom.seed(v, "arc", 7, [2, 1, 4, 5], "positive")
    ethene = "6\n\nC 0 0 0\nC 1.34 0 0\nH -.5 .94 0\nH -.5 -.94 0\nH 1.84 .94 0\nH 1.84 -.94 0\n"
    assert not geom.inspect(ethene, ethene.replace("1.34", "1.35"))["axes"]
    v = geom.inspect(A, text("COOHH", points(geom.inspect(A, B)["a"]) * 1.001))
    with pytest.raises(ValueError, match="二面角相同"):
        geom.seed(v, "arc", 5, ATOM_IDS, "positive")


def test_unknown_unsupported_and_malformed_xyz():
    for header in (
        "charge=1",
        "multiplicity=3",
        "Lattice=2",
        "units=bohr",
        "Properties=x",
        "q=-1",
        "periodic",
        "spin=1",
    ):
        with pytest.raises(ValueError):
            geom.inspect(A.replace(A.splitlines()[1], header), B)
    for raw in (
        A + B,
        A.replace("C ", "B "),
        A.replace("O ", "S "),
        A.replace("O 1.", "O NaN 1."),
        A.replace("\n5", "\n4") + "\nH 1 2 3",
        A.replace(A.splitlines()[3], A.splitlines()[4]),
        text("OCOHH", points(geom.inspect(A, B)["a"])[[1, 0, 2, 3, 4]]),
        "33\n\n" + "C 0 0 0\n" * 33,
    ):
        with pytest.raises(ValueError):
            geom.inspect(A, raw)
    assert geom.inspect("\ufeff" + A.replace("\n", "\r\n"), B)["a"] == geom.inspect(A, B)["a"]


def test_invalid_numbering_and_options_never_silently_choose_an_axis():
    v = geom.inspect(A, B)
    for args in (
        ("linear", 6, [], None),
        ("linear", 7, [], "positive"),
        ("arc", 9, ATOM_IDS, None),
        ("arc", 9, [], "negative"),
        ("arc", 5, [1, 3, 3, 5], "positive"),
        ("linear", 5, [1, 2, 3, 4], None),
        ("arc", 9, [0, 1, 3, 5], "positive"),
        ("linear", 7, [False, 1, 3, 5], None),
        ("arc", 5, [2, 1, 3, 6], "negative"),
    ):
        with pytest.raises(ValueError):
            geom.seed(v, *args)


def test_equivalent_rotation_of_three_hydrogens_is_flagged_not_remapped():
    a = ethane(30)
    b = a[[0, 1, 2, 3, 4, 6, 7, 5]]
    v = geom.inspect(text("CCHHHHHH", a), text("CCHHHHHH", b))
    assert "同编号不重合" in "".join(v["warnings"])
    np.testing.assert_array_equal(points(v["b"]), b)


def test_nonbonded_segment_crossing_and_stretched_bond_are_not_silent():
    # End distances alone would miss this crossing between adjacent images.
    initial = np.array([[0.0, 0.0, 0.0], [2.0, 0.01, 0.0], [0.0, 1.0, 0.0]])
    later = np.array([[0.0, 0.0, 0.0], [-2.0, 0.01, 0.0], [0.0, 1.3, 0.0]])
    pairs = [(0, 1, 1, 2.4, None), (0, 2, 1, 2.4, (1.0, 1.0))]
    _, contact, risks, _ = geom._check(later, initial, pairs, 0.5, {}, {})
    assert contact["distance"] > 2 and len(risks) == 2
    assert "上一帧" in risks[0] and "拉伸" in risks[1]
    # Very short nonbonded H...H, still well outside the covalent cutoff.
    later[1] = [1.08, 0.0, 0.0]
    pairs[0] = (0, 1, 0.62, 2.4, None)
    assert "非邻接过近" in geom._check(later, None, pairs, 0.5, {}, {})[2][0]
    later[1] = [0.3, 0.1, 0.0]
    assert "非邻接过近" in geom._check(later, None, pairs, 0.5, {}, {})[2][0]


def test_changing_coordinate_origin_preserves_arc_results_and_stale_solvent_annotation_is_rejected():
    v = geom.inspect(A, B)
    for header in ("Solvent=water", "GBSA", "片段分片", "aqueous"):
        with pytest.raises(ValueError, match="气相"):
            geom.inspect(A, B.replace(B.splitlines()[1], header))
    translate = np.array([315.0, -401.0, 922.0])
    shifted = geom.inspect(
        text("COOHH", points(v["a"]) + translate), text("COOHH", points(v["b"]) - translate)
    )
    for original, new in zip(
        check_arc(v, ATOM_IDS, -180), check_arc(shifted, ATOM_IDS, -180), strict=True
    ):
        np.testing.assert_allclose(points(new) - translate, points(original), atol=1e-10)


def test_maximum_size_explicit_hydrogens_and_internal_bridge():
    # An open zigzag chain with ten tetrahedral carbons and full explicit hydrogens.
    u = math.sqrt(2 / 3)
    w = math.sqrt(1 / 3)
    carbon = []
    hydrogen = []
    for n in range(10):
        center = 1.53 * np.array([u * n, (n % 2) * w, 0.0])
        carbon.append(center)
        sign = (-1) ** n
        for z in (u, -u):
            hydrogen.append(center + 1.09 * np.array([0.0, -sign * w, z]))
        if n in (0, 9):
            hydrogen.append(center + 1.09 * np.array([-sign * u, sign * w, 0.0]))
    a = np.array(carbon + hydrogen)
    b = a.copy()
    axis = (a[5] - a[4]) / 1.53
    turn = 0.32
    rotation = _rotation(axis, math.sin(turn), math.cos(turn))
    group = [*range(5, 10), *range(21, 32)]
    b[group] = (a[group] - a[4]) @ rotation.T + a[4]
    elements = "C" * 10 + "H" * 22
    v = geom.inspect(text(elements, a), text(elements, b))
    assert not v["blockers"] and len(v["bonds"]) == 31
    chosen = next(q for q in v["axes"] if q["axis"] == [5, 6])
    assert chosen["moving"] == [i + 1 for i in group]
    frames = check_arc(v, [4, 5, 6, 7], math.degrees(turn), 9)
    for frame in frames:
        assert frame["kl_angstrom"] == pytest.approx(1.53)
