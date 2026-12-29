"""Self-authored, nonphysical point configurations. No MD engine or data files."""

import math
from decimal import Decimal
from itertools import product
from random import Random

import pytest

from molweave.ensemble import rdf

TWO = "2\nstep\nAr 0 0 0\nNe 1 0 0\n"


def run(text=TWO * 2, **options):
    params = {
        "box": [8, 8, 8],
        "radius": 4,
        "bins": 4,
        "center": "Ar",
        "neighbor": "Ne",
        "source_type": "test",
    }
    return rdf.analyze(rdf.parse(text), **(params | options))


def column(result, name="count"):
    return [r[name] for r in result["rows"]]


def test_teaching_counts_edge_and_volume():
    view = run(rdf.EXAMPLE, source_type="example")
    assert view["example"]
    assert column(view) == [1, 2, 3, 1]  # internal edge moves right; 4 Å does not count
    assert column(view, "n") == [0.25, 0.75, 1.5, 1.75]
    assert column(view["blocks"][0]) == [0, 1, 1, 1]
    assert column(view["blocks"][1]) == [1, 1, 2, 0]
    assert view["elements"] == [{"symbol": "Ar", "count": 1}, {"symbol": "Ne", "count": 2}]
    assert view["n_a"] == 1 and view["n_b"] == view["effective_b"] == 2
    assert view["pairs"] == view["positions"] == 12
    assert column(view, "g")[0] == pytest.approx(48 / math.pi)
    assert sum(column(view, "shell_volume")) == pytest.approx(4 * math.pi * 4**3 / 3)
    reverse = run(rdf.EXAMPLE, source_type="example", center="Ne", neighbor="Ar")
    assert column(reverse, "g") == column(view, "g")
    assert column(reverse, "n") == [v / 2 for v in column(view, "n")]
    same = run(rdf.EXAMPLE, source_type="example", center="Ne")
    assert column(same) == [0, 0, 2, 4]
    assert same["n_a"] == same["n_b"] == 2 and same["effective_b"] == 1
    assert column(same, "n")[-1] == 0.75
    assert column(same, "g")[-1] == pytest.approx(4 * 512 / (8 * 4 * math.pi * (64 - 27) / 3))


def _reference(points, symbols, a, b, box, radius, bins):
    """Independent all directed pairs × explicit 27 images, units of 0.01 Å."""
    histogram = [0] * bins
    shifts = list(product(*[(-l, 0, l) for l in box]))
    for frame in points:
        for i, first in enumerate(frame):
            for j, second in enumerate(frame):
                if i == j or symbols[i] != a or symbols[j] != b:
                    continue
                d2 = min(
                    sum((first[k] - second[k] + shift[k]) ** 2 for k in range(3)) for shift in shifts
                )
                for n in range(1, bins + 1):
                    if d2 * bins**2 < (radius * n) ** 2:
                        histogram[n - 1] += 1
                        break
    return histogram


@pytest.mark.parametrize(("a", "b"), [("Li", "O"), ("O", "Li"), ("O", "O"), ("Li", "Li")])
def test_all_pairs_against_independent_images_and_skewed_populations(a, b):
    rand = Random(956)
    symbols = ["Li", "O", "F", "O", "Li", "O", "O", "Li", "F", "O", "O"]
    box = (705, 1191, 828)
    radius, bins = 349, 29
    frames = [[[rand.randrange(x) for x in box] for _ in symbols] for _ in range(7)]
    params = {
        "center": a,
        "neighbor": b,
        "box": [x / 100 for x in box],
        "bins": bins,
        "radius": radius / 100,
        "source_type": "md",
    }

    def text(translate):
        rows = []
        for index, frame in enumerate(frames):
            rows.extend([str(len(symbols)), f"frame {index}"])
            for name, point in zip(symbols, frame, strict=True):
                coord = [
                    x + (rand.randrange(-7000, 7000) * length if translate else 0)
                    for x, length in zip(point, box, strict=True)
                ]
                rows.append(name + " " + " ".join(f"{x / 100:.2f}" for x in coord))
        return "\n".join(rows)

    expected = run(text(False), **params)
    translated = run(text(True), **params)
    assert expected["rows"] == translated["rows"] and expected["blocks"] == translated["blocks"]
    assert [(p["first"], p["last"]) for p in expected["blocks"]] == [(1, 3), (4, 7)]
    na, nb = symbols.count(a), symbols.count(b) - int(a == b)
    for result, part in zip(
        (expected, *expected["blocks"]), (frames, frames[:3], frames[3:]), strict=True
    ):
        counts = _reference(part, symbols, a, b, box, radius, bins)
        assert column(result) == counts
        for k, row in enumerate(result["rows"], 1):
            lo, hi = (k - 1) * radius / bins, k * radius / bins
            assert row["mid"] == pytest.approx((hi + lo) / 200)
            sphere = 4 * math.pi * (hi**3 - lo**3) / 3
            assert row["g"] == pytest.approx(
                counts[k - 1] * math.prod(box) / (len(part) * na * nb * sphere)
            )
            assert row["n"] == pytest.approx(sum(counts[:k]) / (len(part) * na))
            assert row["cumulative"] == sum(counts[:k])


def test_rational_edges_high_precision_before_wrapping_and_exact_diagonal():
    # The two displacements around 1/3 Å would coincide if first read as
    # binary doubles at 99999 Å. Each coordinate has at most 12 decimals.
    frames = "".join(
        f"2\n\nAr 99999 0 0\nNe 99999.{x} 0 0\n"
        for x in ("333333333333", "333333333334", "666666666666", "666666666667", "999999999999")
    )
    assert column(run(frames, radius=1, bins=3)) == [1, 2, 2]
    samples = "".join(
        f"2\n\nAr 0 0 0\nNe {x} {y} 0\n"
        for x, y in [
            ("0.3", "0.4"),
            ("0.3", "0.399999999999"),
            ("0.6", "0.8"),
            ("0.6", "0.799999999999"),
        ]
    )
    assert column(run(samples, box=[2, 3, 4], radius=1, bins=2)) == [1, 2]
    # Very short but positive, and the smallest allowed side plus 1e-8 Å.
    assert (
        column(
            run(("2\n\nAr 0 0 0\nNe 1d-12 0 0\n") * 2, box=[1.00000001, 2, 3], radius=0.01, bins=500)
        )[0]
        == 2
    )
    high = run(radius=0.01, box=[1000] * 3, bins=500)
    assert high["bin_width"] == 0.00002
    assert all(r["n"] == r["g"] == r["count"] == 0 for r in high["rows"])
    assert column(run(radius=4, bins=1)) == [2]


@pytest.mark.parametrize(
    "tag",
    [
        'Lattice="8 0 0 0 8 0 0 0 8"',
        'pbc="T T T"',
        "properties=species:S:1:pos:R:3",
        "ＰＲＯＰＥＲＴＩＥＳ",
        "8 8 8",
        "8,8,8,90,90,90",
        "BoxLength=9",
        "cell: 4 5 6",
        "a=6.2 b=4.2 c=8.0",
        "NPT",
        "atomic units",
        "variablebox",
        "periodic=false",
        "periodic: F F F",
        "晶格 8, 8, 8",
        "xyZ nm",
        "atomic units (a.u.)",
        "bohr",
        "分数坐标",
        "Slab",
        "non-periodic",
        "triclinic",
        "Ar 0 0 0",
        "Latt\u200bice",
        "a" * 2049,
    ],
)
def test_disallow_cell_and_format_claims_in_any_comment(tag):
    with pytest.raises(ValueError, match="第 2 帧"):
        rdf.parse(TWO + TWO.replace("step", tag))


@pytest.mark.parametrize(
    "bad",
    [
        "",
        TWO,
        None,
        TWO * 2 + "\n",
        TWO + "2\n",
        TWO + TWO.replace("2\n", "3\n"),
        TWO + TWO.replace("Ne", "Co"),
        TWO + TWO.replace("Ar", "ar"),
        TWO.replace("Ar", "X") * 2,
        TWO.replace("Ar", "11") * 2,
        TWO.replace("0 0 0", "0 0 0 3") * 2,
        TWO.replace("step", "\x00") * 2,
        TWO.replace("step", "\ud800") * 2,
        TWO.replace("step", "\u2028") * 2,
        TWO.replace("step", "a\rb") * 2,
        TWO.replace("Ne 1", "Ne 0") * 2,
        "2049\n",
        "1\n",
        "2\n\nAr 0 0 0\nNe 1 0 0" + " " * 256 + "\n" + TWO,
    ],
)
def test_incomplete_or_wrong_order(bad):
    with pytest.raises(ValueError):
        rdf.parse(bad)


@pytest.mark.parametrize(
    "bad",
    [
        "nan",
        "1,3",
        "NaN",
        "−.4",
        "1E9999",
        "-inf",
        "0x01",
        "1e-13",
        "1.0.2",
        "1e2E4",
        "100000.000000000001",
        "-100001",
        ".",
        "2.4e-",
        "1" * 49,
        "@sum(B2)",
    ],
)
def test_no_clipping_or_interpreting_coordinates(bad):
    with pytest.raises(ValueError, match="原子 2"):
        rdf.parse(TWO.replace("Ne 1", "Ne " + bad) * 2)


@pytest.mark.parametrize(
    "args",
    [
        {"box": [8, 8]},
        {"box": [8, 9, 10, 11]},
        {"box": [True, 8, 8]},
        {"box": ["7", 7, 7]},
        {"box": [0.99, 10, 10]},
        {"box": [1001, 10, 10]},
        {"box": [10, 10, math.inf]},
        {"box": [8, 8, 7.99999999]},
        {"box": [8, 8, Decimal("8.000000001")]},
        {"radius": 0.009},
        {"radius": True},
        {"radius": math.nan},
        {"radius": 4.00000001},
        {"radius": Decimal("4.0000000000001")},
        {"bins": 0},
        {"bins": 501},
        {"bins": True},
        {"bins": "4"},
        {"bins": 4.0},
        {"center": "Xe"},
        {"center": ["Ar"]},
        {"neighbor": "NE"},
        {"neighbor": "Ar"},
        {"source_type": "x"},
        {"source_type": "example"},
    ],
)
def test_parameter_domain(args):
    with pytest.raises(ValueError):
        run(**args)


def test_work_limits_and_non_selected_collisions():
    other = "4\n\nAr 0 0 0\nNe 1 0 0\nLi 2 3 4\nF -14 3 4\n"
    with pytest.raises(ValueError, match="重合"):
        run(other * 2)
    assert rdf.parse(TWO * 2000).summary()["frames"] == 2000
    with pytest.raises(ValueError, match="预算"):
        rdf.parse(TWO * 2001)
    with pytest.raises(ValueError, match="8 MiB"):
        rdf.parse("测" * (rdf.MAX_BYTES // 3 + 1))
    frame = "2048\n\n" + "".join(f"Ar {i} 0 0\n" for i in range(2048))
    assert rdf.parse(frame * 5).summary()["positions"] == 10240
    with pytest.raises(ValueError, match="预算"):
        rdf.parse(frame * 6)
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(rdf, "MAX_POSITIONS", 3)
        with pytest.raises(ValueError, match="预算"):
            rdf.parse(TWO * 2)


def test_snapshot_keeps_precision_and_demo_marker_but_no_comment():
    copied = "\ufeff" + rdf.EXAMPLE.replace("Ne 7.5", "Ne 75D-1").rstrip().replace("\n", "\r\n")
    series = rdf.parse(copied, keep_snapshot=True)
    assert series.example and b"teaching" not in series.snapshot
    assert series.snapshot.endswith(b"Ne 3 0 0")
    clean = rdf.parse(series.snapshot.decode())
    assert (
        clean.example and clean.frames == series.frames and clean.source_sha256 != series.source_sha256
    )
    with pytest.raises(ValueError, match="示例"):
        run(series.snapshot.decode(), source_type="md")
