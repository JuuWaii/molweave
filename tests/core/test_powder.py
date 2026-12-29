"""Small explicit crystal models and an independent reciprocal-space reference."""

import math
from itertools import product

import numpy as np
import pytest

from molweave import powder
from molweave.examples import SILICON
from molweave.visual.formats import atom, read_poscar

WAVE = 1.540598
SALT = """Cubic rocksalt, illustrative
5.64
1 0 0
0 1 0
0 0 1
Na Cl
4 4
Direct
0 0 0
0 .5 .5
.5 0 .5
.5 .5 0
.5 .5 .5
.5 0 0
0 .5 0
0 0 .5
"""


def _calculate(text=SILICON, low=10, high=90):
    model = read_poscar(text)
    return powder.geometry(model.cell, model.atoms, WAVE, low, high)


def _reflection(data, *hkl):
    return next(r for r in data["reflections"] if r["hkl"] == list(hkl))


@pytest.mark.parametrize("a", [5.43, 5.431109])
def test_diamond_geometry(a):
    # Second lattice parameter follows the nominal value from SRM 640g.
    # Analytic angles here, not measurements of the standard.
    data = _calculate(SILICON.replace("5.43", str(a)))
    assert (data["reflection_count"], data["peak_count"], data["cancelled_count"]) == (484, 21, 386)
    assert len({tuple(r["hkl"]) for r in data["reflections"]}) == 484
    for row in data["reflections"]:
        hkl = row["hkl"]
        d = a / math.hypot(*hkl)
        assert row["d"] == pytest.approx(d, abs=1e-14)
        assert row["s2"] == pytest.approx(0.25 / d**2, abs=1e-14)
        assert row["two_theta"] == pytest.approx(math.degrees(2 * math.asin(WAVE / (2 * d))), abs=1e-12)
        same_parity = len({v % 2 for v in hkl}) == 1
        allowed = same_parity and (hkl[0] % 2 or sum(hkl) % 4 == 0)
        assert row["cancelled"] is (not allowed)
        assert row["f0"] is row["f"] is row["f2"] is None
    assert all(p["relative"] is p["sum_f2"] is None for p in data["peaks"])
    for hkl, target in [((1, 1, 1), [4, -4]), ((-1, -1, -1), [4, 4]), ((2, 2, 0), [8, 0])]:
        assert _reflection(data, *hkl)["phase"][0] == pytest.approx(target, abs=2e-14)
    for hkl, n in [((1, 1, 1), 8), ((2, 0, 0), 6), ((2, 2, 0), 12), ((2, 2, 2), 8)]:
        row = _reflection(data, *hkl)
        peak = data["peaks"][row["peak_index"] - 1]
        assert peak["multiplicity"] == n
        assert peak["status"] == ("cancelled" if row["cancelled"] else "candidate")


def test_equal_angle_inequivalent_reflections_and_weight_once():
    data = _calculate(SALT, 0, 140)
    first = _reflection(data, 1, 1, 1)
    second = _reflection(data, 2, 0, 0)
    assert data["elements"] == ["Na", "Cl"]
    assert not first["cancelled"] and first["phase"] == [[4, 0], [-4, 0]]
    assert _reflection(data, 2, 2, 2)["phase"] == second["phase"] == [[4, 0], [4, 0]]
    assert _reflection(data, 5, 1, 1)["peak_index"] == _reflection(data, 3, 3, 3)["peak_index"]
    # Deliberately synthetic unequal factors. Similar scattering may make a
    # reflection very weak, but that is not per-species cancellation.
    powder.weight(data, {r["s2"]: [8.0, 8.001] for r in data["reflections"]})
    peak = data["peaks"][first["peak_index"] - 1]
    assert peak["status"] == "weak" and 0 < peak["relative"] < 0.01
    assert peak["sum_f2"] == pytest.approx(8 * (4 * 0.001) ** 2)
    assert data["peaks"][second["peak_index"] - 1]["sum_f2"] == pytest.approx(6 * (4 * 16.001) ** 2)
    assert max(p["relative"] for p in data["peaks"]) == 100


@pytest.mark.parametrize("hand", [1, -1])
def test_skew_unwrapped_complete_against_independent_box(hand):
    # In this basis short reciprocal vectors can have very large h,k.
    cell = np.array([[3.0, 0.0, 0.0], [25.0, 2.0, 0.0], [0.3, 0.5, 3.0 * hand]])
    coords = np.array([[0.0, 0.0, 0.0], [1.125, 0.625, 1.25], [1.625, 1.0, 1.375]])
    atoms = [atom(symbol, pos) for symbol, pos in zip(("Si", "O", "Si"), coords.tolist(), strict=True)]
    data = powder.geometry(cell.tolist(), atoms, WAVE, 7, 85)
    box = np.array(list(product(range(-5, 6), range(-32, 33), range(-6, 7))))
    g = box @ np.linalg.inv(cell).T
    args = WAVE * np.linalg.norm(g, axis=1) / 2
    indexes = np.flatnonzero((args >= np.sin(np.radians(3.5))) & (args <= np.sin(np.radians(42.5))))
    rows = {tuple(r["hkl"]): r for r in data["reflections"]}
    assert set(rows) == {tuple(box[i]) for i in indexes}
    assert max(abs(k) for _, k, _ in rows) >= 16
    for i in indexes:
        row = rows[tuple(box[i])]
        waves = np.exp(2j * np.pi * (coords @ g[i]))
        assert row["two_theta"] == pytest.approx(np.degrees(2 * np.arcsin(args[i])), abs=2e-12)
        for (re, im), z in zip(row["phase"], [waves[0] + waves[2], waves[1]], strict=True):
            assert complex(re, im) == pytest.approx(z, abs=2e-13)
    for a in atoms:
        a["x"] += 30000
    assert powder.geometry(cell.tolist(), atoms, WAVE, 7, 85)["reflections"] == data["reflections"]


def test_closed_edges_no_origin_empty_and_all_cancelled():
    peaks = _calculate()["peaks"]
    low = peaks[0]["two_theta"]
    high = peaks[1]["two_theta"]
    assert _calculate(low=low, high=high)["peak_count"] == 2
    assert not _calculate(low=math.nextafter(low, high), high=math.nextafter(high, low))["peaks"]
    empty = _calculate(low=0, high=1)
    assert not empty["reflections"] and empty["warnings"]
    with pytest.raises(powder.Unsupported):
        powder.weight(empty, {})
    only = _calculate(low=32, high=34)
    assert only["reflection_count"] == only["cancelled_count"] == 6
    powder.weight(only, {r["s2"]: [9.0] for r in only["reflections"]})
    assert only["peaks"][0]["relative"] is None and only["warnings"]


def test_group_from_first_only_and_cancellation_tolerance():
    rows = [
        {"two_theta": x, "d": 1.0, "cancelled": i == 0}
        for i, x in enumerate((1, 1 + 0.9e-7, 1 + 1.8e-7))
    ]
    a, b = powder._groups(rows)
    assert (a["multiplicity"], a["cancelled_count"], a["status"], b["multiplicity"]) == (
        2,
        1,
        "candidate",
        1,
    )
    for offset, cancelled in [(1e-10, True), (1e-6, False)]:
        data = powder.geometry(
            np.diag([3.0] * 3).tolist(),
            [atom("Li", [0, 0, 0]), atom("Li", [1.5 + offset, 0, 0])],
            WAVE,
            0,
            45,
        )
        assert _reflection(data, 1, 0, 0)["cancelled"] is cancelled
        assert not _reflection(data, 0, 0, 1)["cancelled"]


@pytest.mark.parametrize(
    "cell,atoms,wavelength,why",
    [
        (np.diag([4, 4, 20]), [[0, 0, 0]], WAVE, "真空"),
        (np.diag([4, 4, 4]), [[0, 0, 0], [4, 0, 0]], WAVE, "重复占位"),
        (np.diag([4, 4, 0.3]), [[0, 0, 0]], WAVE, "0.35"),
        (np.diag([1, 1, 1e-8]), [[0, 0, 0]], WAVE, "退化"),
        (np.diag([7, 7, 7]), [[0, 0, 0]], 0.5, "8192"),
        (np.diag([4, 4, 4]), list(product([0, 0.8, 1.6, 2.4, 3.2], repeat=3)), 0.75, "50 万"),
        (np.diag([10, 10, 10]), [[0, 0, 0], [5, 5, 5]], 0.5, "30 万"),
        (np.diag([4, 4, 4]), [[0, 0, 0]] * 257, WAVE, "256"),
        (np.diag([4, 4, 4]), [[0, 0, 0]], float("nan"), "波长"),
    ],
)
def test_geometry_rejects_without_truncating(cell, atoms, wavelength, why):
    with pytest.raises(powder.Unsupported, match=why):
        powder.geometry(cell.tolist(), [atom("Si", pos) for pos in atoms], wavelength, 0, 165)


def test_replay_uses_only_hash_checked_last_bits_for_transcendentals():
    from copy import deepcopy

    data = _calculate()
    prior = deepcopy(data)
    row = _reflection(prior, 1, 1, 1)
    row["phase"][0][0] = math.nextafter(row["phase"][0][0], 0.0)
    powder.replay_geometry(data, prior)
    assert data == prior
    row["phase"][0][0] += 1e-5
    with pytest.raises(ValueError):
        powder.replay_geometry(_calculate(), prior)
    invalid = deepcopy(data)
    _reflection(invalid, 1, 1, 1)["two_theta"] += 1e-5
    with pytest.raises(ValueError):
        powder.replay_geometry(_calculate(), invalid)


def test_small_angle_span_still_readable():
    from molweave.xrd_export import _ticks

    a = 28.4
    b = math.nextafter(a, 29)
    assert [float(t[1]) for t in _ticks(a, b)] == [a, b]
    assert [t[1] for t in _ticks(10, 90)] == [str(i) for i in range(10, 91, 10)]
