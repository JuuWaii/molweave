"""Small constructed grids for data order, sign and unit checks."""

import csv

import pytest

from molweave import visual

GRID = """unit test
synthetic, not a computed example
1 0 0 -1
2 .25 0 0
2 0 .25 0
2 0 0 .5
8 0 0 0 0
1 -2 3 -4 5 -6 7 -8"""


def test_cube_order_and_extreme_slice(tmp_path):
    info = visual.render_cube(GRID, tmp_path, quantity="orbital")
    assert "第 2 层" in info["figures"][0]["analysis"]
    assert "z = -0.5 bohr" in info["figures"][0]["analysis"]
    with (tmp_path / "s1-cube.csv").open(newline="") as fp:
        rows = list(csv.reader(fp))
    assert [float(row[-1]) for row in rows[1:]] == [-2, -4, -6, -8]
    assert [float(v) for v in rows[3][2:5]] == [0.25, 0, -0.5]


def test_single_dataset_id_and_explicit_selection(tmp_path):
    grid = GRID.replace("1 0 0 -1", "-1 0 0 -1").replace("1 -2", "1 4\n1 -2")
    info = visual.render_cube(grid, tmp_path, quantity="orbital", slice_index=1)
    assert "[1, 7]" in info["figures"][0]["analysis"]


@pytest.mark.parametrize(
    "text,kind,index",
    [
        (GRID, "density", 1),
        (GRID, "unknown", 1),
        (GRID, "orbital", 0),
        (GRID.replace("2 .25", "-2 .25"), "orbital", 1),
        (GRID.replace("2 .25", "20000 .25"), "orbital", 1),
        (GRID.replace("2 .25 0 0", "2 .25 .1 0"), "orbital", 1),
        (GRID.replace("7 -8", "7 NaN"), "orbital", 1),
        (GRID + " 3", "orbital", 1),
        (GRID[:-3], "orbital", 1),
    ],
)
def test_invalid_cube_has_no_output(text, kind, index, tmp_path):
    with pytest.raises(ValueError):
        visual.render_cube(text, tmp_path, quantity=kind, slice_index=index)
    assert not list(tmp_path.iterdir())
