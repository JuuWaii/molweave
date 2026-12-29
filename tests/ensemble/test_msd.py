"""Synthetic walks only. Compare every lag to direct summation over atom IDs."""

import math
from hashlib import sha256

import pytest

from molweave.ensemble import lammps_dump, msd, rdf

WALK = msd.EXAMPLES["walk"]
WRAPPED = msd.EXAMPLES["wrapped"]
BOX = ((-4, 4), (2, 18), (-1, 3))


def _frame(step, columns, rows):
    return "\n".join(
        [
            "ITEM: TIMESTEP",
            str(step),
            "ITEM: NUMBER OF ATOMS",
            str(len(rows)),
            "ITEM: BOX BOUNDS pp pp pp",
            *(f"{lo} {hi}" for lo, hi in BOX),
            "ITEM: ATOMS " + columns,
            *rows,
            "",
        ]
    )


def _analysis(text=WALK, **changes):
    source = msd.parse(text)
    params = {
        "units": "metal",
        "timestep": "0.002",
        "first": 1,
        "last": len(source.steps),
        "atom_type": None,
    }
    return msd.analyze(source, **(params | changes))


def test_walk_and_wrapped_demonstrate_rdf_distinction():
    v = _analysis()
    assert v["example"] and v["coordinates"] == "x+image"
    assert v["types"] == [{"type": 4, "count": 1}, {"type": 9, "count": 2}]
    assert v["origin"] == [-4, 2, -1] and v["box"] == [10] * 3 and v["pairs"] == 18
    first = v["rows"][1]
    assert first["window"] == pytest.approx({"x": 14 / 9, "y": 1 / 3, "z": 4 / 3, "total": 29 / 9})
    assert first["single"]["total"] == 2
    assert (first["frame"], first["step"], first["time_ps"], first["origins"], first["pairs"]) == (
        2,
        110,
        0.02,
        3,
        9,
    )
    selected = _analysis(atom_type=4)
    assert selected["rows"][1]["window"]["x"] == pytest.approx(14 / 3)
    assert selected["rows"][1]["single"]["x"] == 1
    assert selected["rows"][3]["single"]["total"] == 36  # not the nearest image, 16
    cut = _analysis(atom_type=4, first=2, last=3)
    assert cut["selected_frames"] == 2 and cut["pairs"] == 1
    assert cut["rows"][0]["step"] == 110 and cut["rows"][0]["time_ps"] == 0
    assert cut["rows"][1]["single"] == cut["rows"][1]["window"] == {"x": 4, "y": 0, "z": 0, "total": 4}
    radial = lammps_dump.parse(WRAPPED)
    assert radial.steps == (100, 110, 120, 130)
    with pytest.raises(TypeError, match="RDF"):
        msd.analyze(radial, units="metal", timestep="0.002", first=1, last=4, atom_type=4)
    with pytest.raises(ValueError, match="ix iy iz"):
        msd.parse(WRAPPED)
    with pytest.raises(ValueError, match="ix iy iz"):
        msd.parse(lammps_dump.EXAMPLE)
    with pytest.raises(ValueError, match="五列"):
        lammps_dump.parse(WALK)


def _unwrapped(t, tag):
    return (tag / 8 + t * t - 14 * t, 3 * t + tag / 4, -10 * t + t * tag / 8)


def _trajectory(kind):
    docs = []
    ids = (19, 45, 80)
    columns = {
        "xu": "type zu id xu yu",
        "xsu": "ysu zsu xsu type id",
        "x+image": "iz type x ix id y z iy",
        "xs+image": "ys xs iy ix type zs iz id",
    }[kind]
    for t in range(7):
        rows = []
        for tag in ids[t % 3 :] + ids[: t % 3]:
            fields = {"id": tag, "type": 8 if tag == 19 else 2}
            for axis, x, (lo, hi) in zip("xyz", _unwrapped(t, tag), BOX, strict=True):
                scaled = (x - lo) / (hi - lo)
                image = math.floor(scaled)
                fields[axis + "u"] = x
                fields[axis + "su"] = scaled
                fields[axis] = x - image * (hi - lo)
                fields[axis + "s"] = scaled - image
                fields["i" + axis] = image
            rows.append(" ".join(format(fields[k], ".17g") for k in columns.split()))
        docs.append("ITEM: UNITS\nreal\n" + _frame(37 + t * 17, columns, rows))
    return "\ufeff" + "".join(docs).replace("\n", "\r\n")


@pytest.mark.parametrize("kind", ["xu", "xsu", "x+image", "xs+image"])
def test_four_representations_nonzero_origin_negative_and_multiple_images(kind):
    text = _trajectory(kind)
    v = _analysis(text, units="real", timestep="2.5e-1", atom_type=2, first=2, last=7)
    assert not v["example"] and v["source_sha256"] == sha256(text.encode()).hexdigest()
    assert v["coordinates"] == kind and v["selected_atoms"] == 2 and v["pairs"] == 30
    assert v["timestep_ps"] == 0.00025 and v["frame_ps"] == 0.00425
    for lag, row in enumerate(v["rows"]):
        assert (
            row["lag"] == lag
            and row["delta_steps"] == 17 * lag
            and row["time_ps"] == pytest.approx(0.00425 * lag)
        )
        assert row["frame"] == 2 + lag and row["step"] == 37 + 17 * (1 + lag)
        assert row["origins"] == 6 - lag and row["pairs"] == 2 * (6 - lag)
        for key, origins in (("window", range(1, 7 - lag)), ("single", [1])):
            for j, axis in enumerate("xyz"):
                deltas = [
                    (_unwrapped(t + lag, tag)[j] - _unwrapped(t, tag)[j]) ** 2
                    for tag in (45, 80)
                    for t in origins
                ]
                assert row[key][axis] == pytest.approx(
                    math.fsum(deltas) / len(deltas), rel=1e-14, abs=0
                )
            assert row[key]["total"] == pytest.approx(sum(row[key][k] for k in "xyz"))
    assert v["rows"][-1]["single"] == v["rows"][-1]["window"]


def _direct(xs):
    return "".join(_frame(t * 4, "id type xu yu zu", [f"101 7 {x} 2 3"]) for t, x in enumerate(xs))


def test_large_offsets_subtract_before_float_and_round_only_after_unwrapping():
    v = _analysis(_direct(["3999999.000000000001", "3999999.000000000003", "3999999.0000000000065"]))
    assert v["units"] == "metal" and v["declared_units"] is None and v["rounded_components"] == 1
    assert v["rows"][1]["single"]["x"] == pytest.approx(4e-24, rel=1e-15, abs=0)
    assert v["rows"][2]["window"]["x"] == pytest.approx(25e-24, rel=1e-15, abs=0)
    assert _analysis(_direct([-4_000_000, 4_000_000]))["rows"][-1]["window"]["total"] == 64e12
    assert not any(_analysis(_direct([0, 0]))["rows"][1]["window"].values())
    src = "".join(
        _frame(t, "id type x ix y iy z iz", [f"5 1 {x} {i} 3 0 0 0"])
        for t, (x, i) in enumerate((("4.25", 0), ("-3.75", 1), ("-3.75", 5)))
    )
    ms = _analysis(src)
    assert ms["outside_positions"] == 1 and ms["rows"][1]["single"]["total"] == 0
    assert ms["rows"][2]["single"]["total"] == 32**2
    fine = src.replace("-4 4\n", "-4 4.000000000001\n")
    assert _analysis(fine)["rows"][2]["single"]["total"] == pytest.approx((32 + 5e-12) ** 2, rel=1e-15)


def test_units_and_equivalent_time_grids():
    a = _analysis()
    b = _analysis(WALK.replace("metal", "real"), units="real", timestep="2")
    assert a["rows"] == b["rows"]
    text = _direct(["-1.2350000000000001", "3.3e-2", "1.3"])
    assert _analysis(text, timestep="1e-9", units="real")["timestep_ps"] == 1e-12
    assert _analysis(text, timestep="1e6")["frame_ps"] == 4e6
    with pytest.raises(ValueError, match="单位|real"):
        _analysis(units="real")
    for dt in [
        None,
        1,
        0.002,
        True,
        "",
        " 1",
        "0",
        "-1",
        "1e-10",
        "1.00000000000000000001e6",
        "1e309",
        "1.2fs",
        "NaN",
        "0" * 32 + "1",
        "1_2",
    ]:
        with pytest.raises(ValueError, match="积分步"):
            _analysis(timestep=dt)
    for changes in (
        {"atom_type": 4.0},
        {"atom_type": 0},
        {"atom_type": True},
        {"atom_type": 7},
        {"last": None},
        {"first": 3, "last": 3},
        {"first": 0},
        {"first": True},
        {"last": 5},
        {"last": 4.0},
    ):
        with pytest.raises(ValueError):
            _analysis(**changes)


@pytest.mark.parametrize(
    ("old", "new", "needle"),
    [
        ("ITEM: UNITS\nmetal", "ITEM: UNITS\nlj", "UNITS"),
        ("ITEM: TIMESTEP\n110", "ITEM: UNITS\nreal\nITEM: TIMESTEP\n110", "UNITS"),
        ("110\n", "100\n", "步号"),
        ("120\n", "121\n", "步号"),
        ("130\n", "0\n", "步号"),
        ("120\n", "1.2e2\n", "步号"),
        ("pp pp pp", "pp pp ff", "正交盒"),
        ("pp pp pp", "xy xz yz pp pp pp", "正交盒"),
        ("pp pp pp", "abc origin pp pp pp", "正交盒"),
        ("-4 6\n", "-4 6.000000000000001\n", "盒边界"),
        ("-4 6\n", "-5 5\n", "原点"),
        ("id ix x iy y iz", "id ix x iy y x", "镜像"),
        ("id ix x iy y iz", "id ix xu iy y iz", "混用"),
        ("id ix x iy y iz", "id ix x iy y iz q", "附加"),
        ("9 7 92 0", "9 7 11 0", "重复"),
        ("9 7 92 0", "9 7 12 0", "集合"),
        ("9 7 92 0", "7 7 92 0", "type"),
        ("9 7 92 0", "0 7 92 0", "type"),
        ("9 7 92 0", "9 7 0 0", "id"),
        ("9 7 92 0", "9 7 92 .0", "镜像"),
        ("9 7 92 0", "9 7 92 -1000001", "镜像"),
        ("9 7 92 0", "9 nan 92 0", "有限"),
        ("9 7 92 0 1", "9 7 92 2 99", "偏出"),
        ("9 7 92 0 1", "9 7 92 0", "恰有"),
        ("9 7 92 0 1", "9 7 92 0 1 3", "恰有"),
    ],
)
def test_damaged_frame_is_never_skipped(old, new, needle):
    assert old in WALK
    with pytest.raises(ValueError, match=needle):
        _analysis(WALK.replace(old, new, 1), last=2)


def test_limits_structure_and_budget():
    text = _direct([0, 1])
    for bad in [
        text[:-11],
        text + "\n",
        text * 2,
        text + "ITEM: TIMESTEP\n",
        text.replace("xu", "x"),
        _direct([1]),
        _direct([0, "1e306"]),
        _direct([0, 4_000_001]),
        text.replace("-4 4", "-4 -3.0000000001"),
        text.replace("101 7", "9007199254740992 7"),
        text.replace("101 7", "101 2147483648"),
    ]:
        with pytest.raises(ValueError):
            msd.parse(bad)
    with pytest.raises(ValueError, match="64"):
        msd.parse(_frame(0, "id type xu yu zu", [f"{t} {t} 0 1 2" for t in range(1, 67)]))
    with pytest.raises(rdf.SizeLimit, match="2000"):
        msd.parse(_direct([0] * 2001))
    for f, n in ((2000, 100), (100, 2000)):
        msd.Trajectory.check_budget(f, n)
        with pytest.raises(rdf.SizeLimit):
            msd.Trajectory.check_budget(f, n + 1)
    series = msd.parse(
        "".join(
            _frame(
                t, "type id xu yu zu", [f"{1 if k != 11 else 2} {k} {t} {k} 1" for k in range(1, 12)]
            )
            for t in range(2000)
        )
    )
    with pytest.raises(rdf.SizeLimit, match="2000 万"):
        msd.analyze(series, units="real", timestep="2", first=1, last=2000, atom_type=None)
    cut = msd.analyze(series, units="real", timestep="2", first=1, last=2000, atom_type=1)
    assert cut["pairs"] == 19_990_000 and cut["rows"][-1]["single"]["total"] == 1999**2
    assert len(cut["rows"]) == 2000 and cut["rows"][0]["step"] == 0


@pytest.mark.parametrize(("frames", "particles"), [(121, 108), (81, 192)])
def test_normal_desktop_sizes_with_rigid_drift(frames, particles):
    text = "".join(
        _frame(
            t * 9,
            "zu id type yu xu",
            [f"{k % 3} {k} 7 {k % 5} {t + k / 8:.17g}" for k in reversed(range(1, particles + 1))],
        )
        for t in range(frames)
    )
    view = _analysis(text)
    assert view["pairs"] == frames * (frames - 1) * particles // 2
    assert view["positions"] == particles * frames
    for r in view["rows"]:
        assert r["window"]["total"] == r["single"]["total"] == r["lag"] ** 2
