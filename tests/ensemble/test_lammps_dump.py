"""Synthetic dump text only. No simulation, I/O, data downloads or engines."""

from decimal import Decimal, localcontext
from hashlib import sha256
from itertools import permutations, product
from random import Random

import pytest

from molweave.ensemble import lammps_dump as dump
from molweave.ensemble import rdf

ROWS = ("37 9 7 0 0", "2 4 0 0 0", "100 9 3 0 0")
BOX = "0 8\n0 8\n0 8"
COLS = "id type x y z"
MAPPING = [{"type": 4, "symbol": "Ar"}, {"type": 9, "symbol": "Ne"}]
SETTINGS = {"center": "Ar", "neighbor": "Ne", "box": [8, 8, 8], "radius": 4, "bins": 4}


def frame(step, rows=ROWS, *, columns=COLS, box=BOX):
    return (
        f"ITEM: TIMESTEP\n{step}\nITEM: NUMBER OF ATOMS\n{len(rows)}\n"
        f"ITEM: BOX BOUNDS pp pp pp\n{box}\nITEM: ATOMS {columns}\n" + "\n".join(rows) + "\n"
    )


def analyze(d, **overrides):
    opts = dict(
        SETTINGS,
        first=1,
        last=len(d.frames),
        mapping=MAPPING,
        units="metal",
        source_type="example" if d.example else "test",
    )
    opts.update(overrides)
    return d.analyze(**opts)


def test_demonstration_all_and_nonzero_replayed_as_ordinary_xyz():
    d = dump.parse(dump.EXAMPLE)
    s = d.summary()
    assert s["source_sha256"] == sha256(dump.EXAMPLE.encode()).hexdigest()
    assert s["steps"] == [0, 100, 200, 300] and s["stride"] == 100
    assert s["example"] and s["units"] == "metal" and s["scaled"]
    assert s["columns"] == ["type", "zs", "id", "xs", "ys"]
    assert s["types"] == [{"type": 4, "count": 1}, {"type": 9, "count": 2}]
    assert s["origin"] == [-4, 2, -1] and s["box"] == [8, 8, 8]
    assert not s["rounded_box"] and not s["outside"] and not s["rounded_coordinates"]
    assert d.atoms == ((11, 4), (23, 9), (92, 9))
    for start, counts in [(1, [1, 2, 3, 1]), (2, [1, 1, 3, 0])]:
        v, xyz = analyze(d, first=start)
        assert v["example"] and v["source_type"] == "example"
        assert v["frames"] == 5 - start and v["dump"]["first"] == start
        assert [r["count"] for r in v["rows"]] == counts
        assert v["dump"]["xyz_sha256"] == sha256(xyz).hexdigest()
        assert v["rows"][-1]["n"] == sum(counts) / (5 - start)
        replay = rdf.analyze(rdf.parse(xyz.decode()), **SETTINGS, source_type="test")
        assert v["rows"] == replay["rows"] and v["blocks"] == replay["blocks"]
    with pytest.raises(ValueError, match="示例"):
        analyze(d, first=2, source_type="md")
    with pytest.raises(ValueError, match="示例"):
        analyze(d, mapping=[{"type": 4, "symbol": "O"}, MAPPING[1]])
    changed = dump.parse(dump.EXAMPLE.removeprefix("ITEM: UNITS\nmetal\n"))
    assert not changed.example and changed.units is None


def test_all_header_permutations_and_variable_row_order():
    for scaled in (False, True):
        coords = ("xs", "ys", "zs") if scaled else ("x", "y", "z")
        cols = ("id", "type", *coords)
        source = ("37 9 .875 0 0", "2 4 0 0 0", "100 9 .375 0 0") if scaled else ROWS
        for order in permutations(range(5)):
            heading = "  ".join(cols[i] for i in order)
            rows = ["\t".join(row.split()[i] for i in order) for row in source]
            text = frame(10, rows, columns=heading) + frame(20, rows[::-1], columns=heading)
            text = "\ufeff" + text.replace("\n", "\r\n").rstrip()
            d = dump.parse(text)
            assert d.source_sha256 == sha256(text.encode()).hexdigest()
            assert d.units is None and not d.example and d.steps == (10, 20)
            v, xyz = analyze(d, units="real")
            assert xyz == b"3\n\nAr 0 0 0\nNe 7 0 0\nNe 3 0 0\n" * 2
            assert [r["count"] for r in v["rows"]] == [0, 2, 0, 2]


def test_17_digits_and_scale_before_rounding():
    # The upper boundary and scaled position are printed at binary64 precision.
    # Using the 8-place length prematurely shifts x by almost 2e-9 A here.
    bounds = "-1.5 6.5000000039999994\n0 7.9999999999999991\n0 8.0000000000000018"
    points = ["2 4 .5 0 0", "37 9 1.0001 0 0", "100 9 -0.00001 0.3 0"]
    text = "".join(frame(i, points, columns="id type xs ys zs", box=bounds) for i in (0, 1))
    with localcontext() as ctx:
        ctx.prec = 5
        d = dump.parse(text)
    assert d.summary()["rounded_box"] and d.rounded == 8
    assert d.outside == 4 and d.receipt()["bounds_as_printed"][0] == bounds.splitlines()[0].split()
    assert d.receipt()["lengths_before_rounding_angstrom"][0] == "8.0000000039999994"
    v, xyz = analyze(d)
    assert xyz == b"3\n\nAr 2.500000002 0 0\nNe 6.500800004 0 0\nNe -1.50008 2.4 0\n" * 2
    assert v["box"] == [8, 8, 8]
    assert v["rows"] == rdf.analyze(rdf.parse(xyz.decode()), **SETTINGS, source_type="test")["rows"]


def test_exact_decimal_ties_shift_critical_shell_no_bin_epsilon():
    points = ["2 4 -0.0000000000005 0 0", "37 9 .9999999999995 0 0", "100 9 3.9999999999995 0 0"]
    d = dump.parse(frame(0, points) + frame(1, points))
    v, xyz = analyze(d)
    assert d.rounded == 6 and d.outside == 2
    assert xyz == b"3\n\nAr 0 0 0\nNe 1 0 0\nNe 4 0 0\n" * 2
    assert [row["count"] for row in v["rows"]] == [0, 2, 0, 0]
    # Rounding to even on both sides of 8.
    for side, expected in [("8.000000005", 8), ("8.000000015", 8.00000002)]:
        one = frame(1, box=f"0 {side}\n0 8\n0 8")
        d = dump.parse(one + one.replace("\n1\n", "\n2\n"))
        assert d.summary()["box"][0] == expected


def test_independent_cartesian_image_enumeration_and_many_to_one_types():
    # Coordinates are integer hundredths. Check all 27 images in 3D using
    # exact squares, independently of the main minimum-image implementation.
    rng = Random(6700)
    lengths = (800, 1200, 1000)
    lower = (-700, 1234, 0)
    ids = [4, 11, 15, 16, 80, 91, 204, 8192, 10000]
    kinds = [10, 3, 9] * 3
    mapping = [{"type": 3, "symbol": "Li"}, {"type": 9, "symbol": "O"}, {"type": 10, "symbol": "O"}]
    text = "ITEM: UNITS\nreal\n"
    points = []
    for step in range(7, 58, 5):
        frame_positions = [
            tuple(rng.randrange(lo, lo + side) for lo, side in zip(lower, lengths, strict=True))
            for _ in ids
        ]
        points.append(frame_positions)
        lines = [
            f"{atom} {kind} {x / 100:.17g} {y / 100:.17g} {z / 100:.17g}"
            for atom, kind, (x, y, z) in zip(ids, kinds, frame_positions, strict=True)
        ]
        rng.shuffle(lines)
        text += frame(step, lines, box="-7 1\n12.34 24.34\n0 10")
    d = dump.parse(text)
    assert d.steps[0] == 7 and d.steps[-1] == 57
    for target in ("Li", "O"):
        v, snapshot = analyze(
            d,
            mapping=mapping,
            first=2,
            last=9,
            box=[8, 12, 10],
            bins=11,
            center=target,
            neighbor="O",
            units="real",
            source_type="md",
        )
        assert v["elements"] == [{"symbol": "O", "count": 6}, {"symbol": "Li", "count": 3}]
        assert v["n_a"] == (3 if target == "Li" else 6)
        assert v["effective_b"] == (6 if target == "Li" else 5)
        assert rdf.parse(snapshot.decode()).frames == d.frames[1:9]
        counts = [0] * 11
        for frame_positions in points[1:9]:
            for i, a in enumerate(frame_positions):
                if (kinds[i] == 3) != (target == "Li"):
                    continue
                for j, b in enumerate(frame_positions):
                    if i == j or kinds[j] == 3:
                        continue
                    dsq = min(
                        sum((a[k] - b[k] + shift[k] * lengths[k]) ** 2 for k in range(3))
                        for shift in product((-1, 0, 1), repeat=3)
                    )
                    if dsq < 400**2:
                        place = next(n for n in range(11) if dsq * 121 < (400 * (n + 1)) ** 2)
                        counts[place] += 1
        assert [row["count"] for row in v["rows"]] == counts
        assert v["rows"][-1]["n"] == sum(counts) / (8 * v["n_a"])


@pytest.mark.parametrize("units", ["real", "metal"])
def test_repeated_consistent_units_and_box_spellings(units):
    prefix = "ITEM: UNITS\n" + units + "\n"
    d = dump.parse(prefix + frame(0) + prefix + frame(5, box="0 8.0\n0.0 8e0\n-0 8.000"))
    assert d.units == units and d.headers == (1, 2)
    assert analyze(d, units=units)[0]["dump"]["units"] == units
    with pytest.raises(ValueError, match="单位"):
        analyze(d, units="metal" if units == "real" else "real")


@pytest.mark.parametrize(
    "bad",
    [
        "",
        None,
        3,
        "\n",
        "3\n\nAr 1 0 0\n",
        "ITEM: TIME\n0.0\n",
        "ITEM: UNITS\nlj\n",
        "\x00",
        "\ud800",
        "\ufeff\ufeff",
        "ITEM: TIMESTEP\r1",
        "\t" * 300,
        "\u2028",
        "# secret\n",
        frame(1),
        frame(1) + frame(2) + "\n",
        frame(1) + frame(2)[:-5],
        frame(1) + frame(2) + frame(3) + frame(7),
        frame(0) * 2,
        frame(10) + frame(5),
        frame(-1) + frame(0),
        frame("1.0") + frame(2),
        frame("1e0") + frame(2),
        frame(2**53 - 1) + frame(2**53),
        "ITEM: UNITS\nlj\n" + frame(1) + frame(2),
        frame(1) + "ITEM: UNITS\nreal\n" + frame(2),
        "ITEM: UNITS\nreal\n" + frame(1) + "ITEM: UNITS\nmetal\n" + frame(2),
        "ITEM: UNITS\nreal\n" + frame(1) + "ITEM: UNITS\nreal\n" + frame(2) + frame(3),
        frame(1) + frame(2, ROWS[:2]),
        frame(1) + frame(2, ROWS + ("12 1 3 2 0",)),
        frame(1) + frame(2, box="0 8.000000000000001\n0 8\n0 8"),
        frame(1) + frame(2, box="1 9\n0 8\n0 8"),
        frame(1) + frame(2, columns="id type xs ys zs"),
        frame(1) + frame(2, columns="type id x y z"),
        frame(1) + frame(2) + ROWS[0],
    ],
    ids=lambda x: None if not isinstance(x, str) else "invalid_dump",
)
def test_no_partial_frames_or_guesses(bad):
    with pytest.raises(ValueError):
        dump.parse(bad)


@pytest.mark.parametrize(
    "old,new",
    [
        ("pp pp pp", "pp pp ff"),
        ("pp pp pp", "pp pp pp xy xz yz"),
        ("pp pp pp", "abc origin pp pp pp"),
        ("pp pp pp", "pp pp PP"),
        ("0 8", "0 8 0"),
        ("0 8", "8 0"),
        ("0 8", "0 0.99"),
        ("0 8", "0 1001"),
        ("0 8", "-100001 -99993"),
        ("0 8", "0 NaN"),
        ("ITEM: NUMBER OF ATOMS", "ITEM: NUMBER OF ATOMS 1"),
        ("id type x y z", "id type xu yu zu"),
        ("id type x y z", "type type x y z"),
        ("id type x y z", "id type x y zs"),
        ("id type x y z", "element type x y z"),
        ("id type x y z", "id type x y z ix"),
        ("id type x y z", "id type x y z vx vy vz"),
        ("37 9 7 0 0", "37 9 7 0"),
        ("37 9 7 0 0", "37 9 7 0 0 1"),
        ("37 9", "2 9"),
        ("37 9", "0 9"),
        ("37 9", "-1 9"),
        ("37 9", "37 0"),
        ("37 9", "37 -9"),
        ("37 9", "37.0 9"),
        ("37 9", "37 1.0"),
        ("37 9", "37 2147483648"),
        ("37 9", "9007199254740992 9"),
        ("9 7 0 0", "9 8 0 0"),
        ("9 7 0 0", "9 1e-15 0 0"),
        ("9 7 0 0", "9 11 0 0"),
        ("9 7 0 0", "9 -2.000001 0 0"),
        ("9 7 0 0", "9 Inf 0 0"),
        ("9 7 0 0", "9 nan 0 0"),
        ("9 7 0 0", "9 1E999 0 0"),
        ("9 7 0 0", "9 1e-999 0 0"),
        ("9 7 0 0", "9 1.0_2 0 0"),
        ("9 7 0 0", "9 0x2 0 0"),
        ("9 7 0 0", "9 =123 0 0"),
        ("9 7 0 0", "9 " + "0" * 49 + " 0 0"),
    ],
)
def test_rejects_bad_column_id_box_number_and_wrapped_overlap(old, new):
    with pytest.raises(ValueError):
        dump.parse((frame(1) + frame(2)).replace(old, new))


@pytest.mark.parametrize("replacement", ["37 10", "39 9"])
def test_changed_identity_or_type_even_on_excluded_step(replacement):
    with pytest.raises(ValueError, match="第 2 帧.*type"):
        dump.parse(frame(0).replace("37 9", replacement) + frame(10) + frame(20))


def test_unrounded_periodic_collision_is_not_hidden_by_rounding_box():
    text = frame(1, ("8 4 0 0 0", "5 9 8.000000002 0 0"), box="0 8.000000002\n0 8\n0 8")
    with pytest.raises(ValueError, match="重合"):
        dump.parse(text * 2)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"first": True},
        {"first": 0},
        {"first": "1"},
        {"first": 1.0},
        {"last": 3},
        {"last": 1},
        {"units": None},
        {"units": "lj"},
        {"units": []},
        {"units": "REAL"},
        {"source_type": "example"},
        {"box": [8, 9, 8]},
        {"box": ["8", 8, 8]},
        {"box": [8, 8, True]},
        {"box": [8] * 4},
        {"box": [Decimal("8.00000000000000001"), 8, 8]},
        {"bins": False},
        {"radius": 4.00000001},
        {"mapping": None},
        {"mapping": [MAPPING[0]]},
        {"mapping": MAPPING[::-1]},
        {"mapping": [MAPPING[0], MAPPING[0]]},
        {"mapping": [MAPPING[0], dict(MAPPING[1], type=True)]},
        {"mapping": [MAPPING[0], dict(MAPPING[1], type=9.0)]},
        {"mapping": [MAPPING[0], dict(MAPPING[1], symbol="NE")]},
        {"mapping": [MAPPING[0], dict(MAPPING[1], symbol="9")]},
        {"mapping": [MAPPING[0], dict(MAPPING[1], symbol=["Ne"])]},
        {"mapping": [MAPPING[0], dict(MAPPING[1], id=1)]},
        {"center": "H"},
    ],
)
def test_selection_is_strict(kwargs):
    d = dump.parse(frame(0) + frame(5))
    with pytest.raises(ValueError):
        analyze(d, **kwargs)


def test_limits_checked_before_selection(monkeypatch):
    with pytest.raises(rdf.SizeLimit):
        dump.parse("a" * (8 * 1024**2 + 1))
    with pytest.raises(ValueError, match="64"):
        dump.parse(frame(1, [f"{i} {i} {i / 10} 0 0" for i in range(1, 66)]))
    with pytest.raises(ValueError, match="2048"):
        dump.parse(frame(0).replace("\n3\n", "\n2049\n"))
    many = "".join(frame(i) for i in range(2001))
    with pytest.raises(ValueError, match="2000"):
        dump.parse(many)
    d = dump.parse(frame(1) + frame(2))
    monkeypatch.setattr(rdf, "MAX_BYTES", 3)
    with pytest.raises(rdf.SizeLimit, match="XYZ"):
        analyze(d)
    monkeypatch.setattr(rdf, "MAX_BYTES", 10000)
    monkeypatch.setattr(rdf, "MAX_PAIRS", 5)
    with pytest.raises(ValueError, match="1250"):
        dump.parse(frame(1) + frame(2))
    monkeypatch.setattr(rdf, "MAX_PAIRS", 6)
    monkeypatch.setattr(rdf, "MAX_POSITIONS", 5)
    with pytest.raises(ValueError, match="20 万"):
        dump.parse(frame(1) + frame(2))


def test_plain_xyz_demo_as_external_dump_requires_explicit_units_and_mapping():
    # This happens to match the older XYZ geometry. It is still a user file
    # with its own ids, types, step range and no declared units.
    source = "".join(
        frame(k, ["2 4 .5 0 0", f"37 9 {x} 0 0", f"100 9 {y} 0 0"])
        for k, (x, y) in enumerate([(7.5, 3.5), (6.5, 4.5), (7, 2.5), (8, 3)])
    )
    d = dump.parse(source)
    assert d.units is None and not d.example
    v, snapshot = analyze(d, source_type="test")
    assert not v["example"] and v["source_type"] == "test"
    assert rdf.parse(snapshot.decode()).example
    assert [row["count"] for row in v["rows"]] == [1, 2, 3, 1]
