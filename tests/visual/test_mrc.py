"""Independent unpacking of synthetic fields. Neither a PyMOL nor a PySCF run."""

import itertools
import math
import statistics
import struct

import numpy as np
import pytest

from molweave.visual import mrc

B = 0.529177210544
HEAD = """SYNTHETIC SECRET_DO_NOT_KEEP
OUTER LOOP: X, MIDDLE LOOP: Y, INNER LOOP: Z
2 -2.75 1.1 -3.125 1
3 0.375 0 0
4 0 0.150 0
5 0 0 0.55
8 8.0 -2.63 1.2 -2
3 3.0 -2.55 1.5 -1.125
"""
SHAPE = (3, 4, 5)
VALUES = [
    (100 * x + 10 * y + z - 123) / 117 for x, y, z in itertools.product(range(3), range(4), range(5))
]
RAW = (HEAD + " ".join(map(str, VALUES))).encode()


def f32(x):
    return struct.unpack("<f", struct.pack("<f", x))[0]


def test_mrc2014_header_raster_statistics_and_first_last_positions():
    result = mrc.convert(RAW, "difference")
    header = result.data[:1024]
    assert len(result.data) == 1024 + 4 * math.prod(SHAPE)
    assert struct.unpack_from("<10i", header) == (*SHAPE, 2, 0, 0, 0, *SHAPE)
    assert struct.unpack_from("<3f3i", header, 52) == (90, 90, 90, 1, 2, 3)
    assert struct.unpack_from("<2i", header, 88) == (1, 0)
    assert struct.unpack_from("<i", header, 108) == (20141,)
    assert header[208:216] == b"MAP DD\0\0"
    assert struct.unpack_from("<i", header, 220) == (1,)
    assert len(header[224:304]) == 80 and header[304:] == bytes(720)
    points = struct.unpack_from("<60f", result.data, 1024)
    starts = struct.unpack_from("<3f", header, 196)
    cell = struct.unpack_from("<3f", header, 40)
    errors = []
    for k, j, i in itertools.product(range(5), range(4), range(3)):
        assert points[(4 * k + j) * 3 + i] == f32(VALUES[(4 * i + j) * 5 + k])
        for a, (coord, origin, step) in enumerate(
            zip((i, j, k), (-2.75, 1.1, -3.125), (0.375, 0.15, 0.55), strict=True)
        ):
            assert cell[a] == f32(step * B * SHAPE[a])
            assert starts[a] == f32(origin * B)
            errors.append(abs(starts[a] + coord * cell[a] / SHAPE[a] - (origin + coord * step) * B))
    assert max(errors) < 2e-6
    assert result.view["max_position_error_angstrom"] == pytest.approx(max(errors), abs=1e-14)
    assert struct.unpack_from("<3f", header, 76) == (
        min(points),
        max(points),
        f32(statistics.mean(points)),
    )
    assert struct.unpack_from("<f", header, 216) == (f32(statistics.pstdev(points)),)
    assert result.view["minimum"]["index"] == [1, 1, 1]
    assert result.view["maximum"]["index"] == [3, 4, 5]
    assert result.view["levels"] == [0.001, -0.001]
    assert "color orange, mw_pos" in result.view["commands"]
    assert "color blue, mw_neg" in result.view["commands"]
    assert result.view["max_value_error"] == max(abs(x - f32(x)) for x in VALUES)
    assert b"SECRET" not in result.cube + result.data + result.xyz
    assert result.cube.splitlines()[2:] == RAW.splitlines()[2:]
    xyz = result.xyz.decode().splitlines()
    assert xyz[0] == "2" and [s.split()[0] for s in xyz[2:]] == ["O", "Li"]
    assert [float(x) for x in xyz[3].split()[1:]] == [-2.55 * B, 1.5 * B, -1.125 * B]
    assert mrc.convert(result.cube, "difference").data == result.data


@pytest.mark.parametrize("axis", [0, 1, 2])
def test_intersection_of_known_plane_is_not_shifted_by_half_a_step(axis):
    origin, step = (-2.75, 1.1, -3.125)[axis], (0.375, 0.15, 0.55)[axis]
    offset = 1.37
    field = [0.001 + (index[axis] - offset) / 1000 for index in np.ndindex(SHAPE)]
    result = mrc.convert((HEAD + " ".join(map(str, field))).encode(), "difference")
    A = np.frombuffer(result.data, offset=1024, dtype="<f4").reshape((5, 4, 3)).transpose(2, 1, 0)
    start = struct.unpack_from("<3f", result.data, 196)[axis]
    spacing = struct.unpack_from("<3f", result.data, 40)[axis] / SHAPE[axis]
    low, high = (A.take(i, axis).astype(float) for i in (1, 2))
    crossings = start + spacing * (1 + (0.001 - low) / (high - low))
    assert np.max(np.abs(crossings - (origin + offset * step) * B)) < 2e-6


def test_display_levels_do_not_scale_up_noise_or_treat_phase_as_density():
    raw = b"\xef\xbb\xbf" + HEAD.replace("\n", "\r\n").encode() + b"+1D-12 -2d-10 " * 30
    orbital = mrc.convert(raw, "orbital")
    assert orbital.view["levels"] == [] and "isosurface" not in orbital.view["commands"]
    assert "相位" in "".join(orbital.view["notes"])
    assert set(struct.unpack_from("<60f", orbital.data, 1024)) == {f32(1e-12), f32(-2e-10)}
    pos = mrc.convert(raw.replace(b"-2d-10", b"1d-2"), "density")
    assert pos.view["levels"] == [0.004]
    assert "mw_neg" not in pos.view["commands"]
    assert mrc.convert(RAW, "orbital").view["levels"] == [0.04, -0.04]
    with pytest.raises(ValueError, match="含负值"):
        mrc.convert(raw, "density")
    with pytest.raises(ValueError, match="请选择"):
        mrc.convert(RAW, "potential")
    with pytest.raises(ValueError, match="标记"):
        mrc.convert(orbital.cube, "difference")


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ("SYNTHETIC", "length units=Angstrom"),
        ("SYNTHETIC", "units: nm"),
        ("SYNTHETIC", "header\x1b"),
        ("-2.55 1.5 -1.125", "-2.630000001 1.2 -2"),
        ("-2.75", "-1e-39"),
        ("SYNTHETIC", "MolWeave Electrostatic potential Eh/e"),
        ("SYNTHETIC", "spin density"),
        ("OUTER LOOP: X", "OUTER LOOP: Z"),
        ("2 -2.75", "-2 -2.75"),
        ("2 -2.75", "0 -2.75"),
        ("-3.125 1", "-3.125 2"),
        ("-3.125 1", "-3.125 1 1"),
        ("3 0.375", "1 0.375"),
        ("3 0.375", "0 0.375"),
        ("3 0.375", "-3 0.375"),
        ("3 0.375", "3 -0.375"),
        ("3 0.375", "3 0"),
        ("3 0.375", "513 0.375"),
        ("3 0.375", "3.0 0.375"),
        ("3 0.375", "٣ 0.375"),
        ("4 0 0.150", "4 1e-15 0.150"),
        ("8 8.0", "0 8.0"),
        ("8 8.0", "119 8.0"),
        ("8 8.0", "8 8.0 nan"),
        ("-2.75", "-2000000"),
        ("-2.75", "1e-60"),
        ("-2.63", "-1e7"),
        ("-2.63", "inf"),
        ("0.375", "1e-11"),
        ("-2.75", "1000.111"),
        ("3 0.375 0 0\n4 0 0.150 0\n5 0 0 0.55", "200 0.375 0 0\n200 0 0.150 0\n200 0 0 0.55"),
    ],
)
def test_reject_ambiguous_or_unrepresentable_input(before, after):
    assert before in HEAD
    with pytest.raises(ValueError):
        mrc.convert(RAW.replace(before.encode(), after.encode()), "orbital")


def test_reject_wrong_counts_nonfinite_and_lost_precision():
    for token in (
        "",
        "NaN",
        "1e-1200",
        "1e-60",
        "1e-41",
        "1e309",
        "-inf",
        "1 2",
        "0\x00",
        "0\n#not data",
    ):
        with pytest.raises(ValueError):
            mrc.convert((HEAD + "1 " * 59 + token).encode(), "orbital")
    with pytest.raises(ValueError, match="单精度"):
        mrc.convert((HEAD + "1 " * 59 + "1.000000001").encode(), "orbital")
    for data in (b"", b"\xff" + RAW, RAW + b" " * 65537, RAW + b"\n" * 600000, RAW + RAW):
        with pytest.raises(ValueError):
            mrc.convert(data, "difference")
