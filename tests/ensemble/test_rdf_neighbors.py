"""Constructed periodic point sets, independent image enumeration and exact boundaries."""

import itertools
import math
from random import Random

import pytest

from molweave.ensemble import lammps_dump, rdf, rdf_neighbors

PARAMS = {
    "box": [8] * 3,
    "center": "Ar",
    "neighbor": "Ne",
    "radius": 4,
    "bins": 4,
    "source_type": "test",
}


def _analyze(series, **updates):
    options = PARAMS | updates
    view = rdf.analyze(series, **options)
    selected = rdf.selection(series, **options)
    totals = tuple(row["cumulative"] for row in view["rows"])

    def at(frame, shell, **kw):
        return rdf_neighbors.resolve(series, selected, totals, frame=frame, shell=shell, **kw)

    return view, at


@pytest.mark.parametrize(("a", "b"), [("Ar", "Ne"), ("Ne", "Ar"), ("Ar", "Ar"), ("Ne", "Ne")])
def test_all_centers_sum_to_each_shell_and_match_independent_images(a, b):
    # Source numbers given in tenths. Enumerate actual translated replicas,
    # including images outside the first layer. No modulo or MIC helper here.
    rng = Random(1480)
    symbols = ["Ar", "Ne", "Ne", "Ar", "Ar", "Ne", "Ar"]
    sides = (71, 89, 104)
    frames = [
        [tuple(rng.randrange(-side, 2 * side) for side in sides) for _ in symbols] for _ in range(5)
    ]
    offsets = tuple(itertools.product(range(-3, 4), repeat=3))
    source = "".join(
        f"{len(symbols)}\n\n"
        + "".join(
            f"{el} {x / 10} {y / 10} {z / 10}\n" for el, (x, y, z) in zip(symbols, frame, strict=True)
        )
        for frame in frames
    )
    view, at = _analyze(
        rdf.parse(source), box=[s / 10 for s in sides], radius=3.5, bins=9, center=a, neighbor=b
    )
    centers = [i for i, e in enumerate(symbols) if e == a]
    for f, frame in enumerate(frames, 1):
        for i in centers:
            detail = at(f, 9, center_row=i + 1)
            want = []
            for j, element in enumerate(symbols):
                if element != b or i == j:
                    continue
                images = []
                for shift in offsets:
                    delta = tuple(frame[j][k] - frame[i][k] + shift[k] * sides[k] for k in range(3))
                    d2 = sum(x * x for x in delta)
                    images.append((d2, sum(abs(x) for x in shift), shift, delta))
                d2, _, shift, delta = min(images)
                want.append((d2, j + 1, list(shift), [x / 10 for x in delta]))
            assert [m["row"] for m in detail["members"]] == [row for _, row, *_ in sorted(want)]
            for (d2, row, shift, delta), m in zip(sorted(want), detail["members"], strict=True):
                assert m["delta"] == delta and m["shift"] == shift
                assert m["distance"] == pytest.approx(math.sqrt(d2) / 10)
                assert m["symbol"] == b and m["id"] is None
            for k in range(1, 10):
                d = at(f, k, center_row=i + 1)
                below = sum(81 * d2 < (35 * k) ** 2 for d2, *_ in want)
                shell = sum((35 * (k - 1)) ** 2 <= 81 * d2 < (35 * k) ** 2 for d2, *_ in want)
                assert (d["cumulative"], d["count"]) == (below, shell)
                assert d["mean"] == view["rows"][k - 1]["n"]
    for row in view["rows"]:
        readings = [r for i in centers for r in at(2, row["index"], center_row=i + 1)["frames"]]
        assert sum(r["count"] for r in readings) == row["count"]
        assert sum(r["cumulative"] for r in readings) == row["cumulative"]
        assert row["n"] == row["cumulative"] / len(readings)


def test_outer_upper_tie_3_axes_far_unwrapped_same_species_directed():
    # Three exact ties, positive and negative. Half-box choices reverse with i,j.
    data = "4\n\nAr -20 0 100\nAr 8 -12 104\nAr -19 0 100\nAr -21 0 100\n"
    _, at = _analyze(rdf.parse(data * 2), neighbor="Ar")
    a = at(1, 2)
    assert [m["row"] for m in a["members"]] == [3, 4, 2]
    assert [m["local_row"] for m in a["members"]] == [2, 3, None]
    assert a["count"] == a["cumulative"] == 2
    b = at(1, 2, center_row=2)
    for d, other, sign in ((a, 2, 1), (b, 1, -1)):
        m = next(m for m in d["members"] if m["row"] == other)
        assert m["half"] == [True] * 3
        assert m["delta"] == [4 * sign, -4 * sign, 4 * sign]
        assert m["shift"] == [-3 * sign, sign, 0]
        assert m["region"] == "outside" and m["local_row"] is None
    assert at(2, 1)["cumulative"] == 0


def test_exact_rational_boundaries_no_sqrt_or_decimal_rounding_in_assignment():
    rows = "6\n\nAr 0 0 0\nNe 0.333333333333 0 0\nNe 0.333333333334 0 0\nNe 0.666666666666 0 0\nNe 0.666666666667 0 0\nNe 1 0 0\n"
    _, at = _analyze(rdf.parse(rows * 2), radius=1, bins=3)
    assert [m["region"] for m in at(2, 2)["members"]] == [
        "inner",
        "shell",
        "shell",
        "outside",
        "outside",
    ]
    assert at(2, 3)["cumulative"] == 4
    edge = (
        "5\n\nAr 0 0 0\nNe 500 0 0\nNe 499.999999999999 0 0\nNe 0 400 -300\nNe 500.000000000001 0 0\n"
    )
    _, at = _analyze(rdf.parse(edge * 2), box=[1000] * 3, radius=500, bins=500)
    d = at(1, 500)
    assert d["count"] == d["cumulative"] == 2
    assert [(m["row"], m["region"]) for m in d["members"]] == [
        (3, "shell"),
        (5, "shell"),
        (2, "outside"),
        (4, "outside"),
    ]
    assert [m["half"][0] for m in d["members"]] == [False, False, True, False]
    assert [m["shift"][0] for m in d["members"]] == [0, -1, 0, 0]


def test_dump_selection_source_numbers_steps_and_precise_xyz_equivalence():
    dump = lammps_dump.parse(lammps_dump.EXAMPLE)
    mapping = [{"type": 4, "symbol": "Ar"}, {"type": 9, "symbol": "Ne"}]
    series = dump.select(
        units="metal", mapping=mapping, first=2, last=3, box=[8] * 3, keep_snapshot=True
    )
    _, selected = _analyze(series, source_type="example")
    _, ordinary = _analyze(rdf.parse(series.snapshot.decode()))
    for n in (2, 3):
        d = selected(n, 3, first=2, dump=dump)
        assert d["step"] == (n - 1) * 100 and d["frame"] == n and d["center_id"] == 11
        assert d["centers"] == [{"row": 1, "id": 11}]
        assert [r["frame"] for r in d["frames"]] == [2, 3]
        assert [r["step"] for r in d["frames"]] == [100, 200]
        assert [m["id"] for m in d["members"]] == [23, 92]
        assert [dict(m, id=None) for m in d["members"]] == ordinary(n - 1, 3)["members"]
        assert d["mean"] == 1.5
    for n in (0, 1, 4, True):
        with pytest.raises(ValueError):
            selected(n, 3, first=2, dump=dump)


def test_multiple_targets_near_limit_and_large_unwrapped_original():
    source = "3\n\nAr -100000 0 0\nNe 99999.75 0 0\nNe -99999.999999999999 0 0\n"
    _, at = _analyze(rdf.parse(source * 2), box=[1, 1, 1], radius=0.5, bins=500)
    a, b = at(1, 500)["members"]
    assert a["distance"] == 1e-12 and b["shift"] == [-200000, 0, 0] and b["delta"] == [-0.25, 0, 0]
