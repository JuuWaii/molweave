"""A, B and C lattice rows must never come from atom labels B and C in COORD."""

import json
import runpy
from pathlib import Path

import pytest

from molweave import chemistry, solid, visual
from molweave.solid import _grid_log, _grid_report, _process

output = runpy.run_path(str(Path(__file__).with_name("grid_fixture.py")))["output"]


def compound(kinds="Si C", d3=False):
    """Synthetic eight-site binary or multicomponent cell. No engine is used."""
    counts = " ".join([str(8 // len(kinds.split()))] * len(kinds.split()))
    text = f"""Grid parser test
1
4.36 0 0
0 4.36 0
0 0 4.36
{kinds}
{counts}
Direct
0 0 0
0 0.5 0.5
0.5 0 0.5
0.5 0.5 0
0.251 0.25 0.249
0.25 0.75 0.75
0.75 0.25 0.75
0.75 0.75 0.25
"""
    source = {
        "id": "s1",
        "name": "测试晶胞",
        "role": "bulk",
        "format": "poscar",
        "text": text,
        "charge": 0,
        "multiplicity": 1,
        "fragments": [],
    }
    p = {
        "systems": [source],
        "direction": "体相晶胞周期单点",
        "structures": [visual.prepare_structure(source)],
        "selected_plan_id": "cp2k-pbe-d3" if d3 else "cp2k-pbe",
    }
    p["plans"] = chemistry.propose_plans(p)
    plan = next(q for q in p["plans"] if q["id"] == p["selected_plan_id"])
    assert plan["ready"]
    return p, plan


@pytest.fixture
def worker(configured, monkeypatch, tmp_path):
    def fake(exe, data, work, deadline, *, cancelled):
        return output((work / "input.inp").read_bytes()), b"", ""

    monkeypatch.setattr(_process, "execute", fake)
    folder = tmp_path / "batch"
    folder.mkdir()
    return folder


def contents(folder):
    return {f.relative_to(folder).as_posix(): f.read_bytes() for f in folder.rglob("*") if f.is_file()}


@pytest.mark.parametrize("kinds", ["C", "Si C", "B N", "C B", "Si B C N"])
@pytest.mark.parametrize("d3", [False, True])
def test_multielement_cells_run_and_replay_on_each_axis(worker, kinds, d3):
    p, plan = compound(kinds, d3)
    summary = solid.run_grid(p, plan, worker, cancelled=lambda: False)
    assert summary["status"] == "success" and len(summary["comparisons"]) == 4
    assert solid.verify_grid(p, plan, worker) == summary
    files = contents(worker)
    assert solid.replay_grid(p, plan, files) == (summary, files)
    record = json.loads(files["grid.json"])
    assert record["elements"] == [atom["element"] for atom in p["structures"][0]["atoms"]]
    for point in record["points"]:
        assert len(point["force_vectors_eh_per_bohr"]) == 8


@pytest.mark.parametrize("kinds", ["Si C", "B N", "C B"])
def test_v019_local_stopped_batch_remains_a_failure(worker, monkeypatch, kinds):
    p, plan = compound(kinds)
    # Simulate the former parser refusing the valid first log and skipping b–d.
    with monkeypatch.context() as patch:
        patch.setattr(_grid_report, "check_point", lambda *args: (None, _grid_log.UNVERIFIED))
        old = solid.run_grid(p, plan, worker, cancelled=lambda: False)
    assert [point["status"] for point in old["points"]] == ["failed", "skipped", "skipped", "skipped"]
    assert not old["comparisons"]
    files = contents(worker)
    assert _grid_log.check_point(files["a/input.inp"], files["a/output.out"], b"", None)[0]
    assert solid.verify_grid(p, plan, worker) == old
    with pytest.raises(ValueError):
        solid.replay_grid(p, plan, files)
    # The old receipt still binds the original bytes.
    (worker / "a/output.out").write_bytes(files["a/output.out"] + b" ")
    with pytest.raises(ValueError):
        solid.verify_grid(p, plan, worker)


@pytest.mark.parametrize(
    "old,new",
    [
        (b"    &CELL\n", b""),
        (b"    &CELL\n", b"    &CELL\n    &CELL\n"),
        (b"    &END CELL", b"    &END CELL\n    &END CELL"),
        (b"    &END CELL", b"    &CELL"),
        (b"    &END CELL", b"      C 0 0 4.36\n    &END CELL"),
        (b"    &END CELL", b"      B 0 4.36 0\n    &END CELL"),
        (b"      B ", b"      C "),
        (b"      C ", b"      A "),
        (b"PERIODIC XYZ", b"PERIODIC XY"),
        (b"4.360000000000", b"4.460000000000"),
        (b"4.360000000000", b"NaN"),
        (b"4.360000000000", b"4.360000000000 0"),
        (b"  &SUBSYS", b"  &DFT"),
        (b"    &COORD", b"    &CELL\n    &END CELL\n    &COORD"),
    ],
)
def test_reject_bad_or_nonunique_cell_deck_with_both_b_and_c(old, new):
    deck = solid.grid_inputs(*compound("C B"))["a"]
    log = output(deck)
    assert _grid_log.check_point(deck, log, b"", None)[0]
    assert old in deck
    damaged = deck.replace(old, new, 1)
    assert not _grid_log.check_point(damaged, log, b"", None)[0]


@pytest.mark.parametrize(
    "old,new",
    [
        (b"Vector c [angstrom]", b"Vector b [angstrom]"),
        (b"Vector b [angstrom]", b"Vector b [bohr]"),
        (b"0.000 4.360 0.000", b"0.000 4.361 0.000"),
        (b"|c| = 4.360000", b"|c| = 4.360100"),
        (b"C 6 0.000000", b"B 5 0.000000"),
        (b"B 5 1.094360", b"C 6 1.094360"),
    ],
)
def test_reject_wrong_echoed_lattice_or_b_c_coordinates(old, new):
    deck = solid.grid_inputs(*compound("C B"))["a"]
    log = output(deck)
    assert old in log
    assert not _grid_log.check_point(deck, log.replace(old, new, 1), b"", None)[0]


@pytest.mark.parametrize("vector", [b"0 0 0", b"4.36 0 0", b"0 0 -4.36"])
def test_reject_degenerate_or_left_handed_cell_even_if_echo_matches(vector):
    deck = solid.grid_inputs(*compound("C B"))["a"]
    row = next(row for row in deck.splitlines() if row.startswith(b"      C "))
    invalid = deck.replace(row, b"      C " + vector, 1)
    assert not _grid_log.check_point(invalid, output(invalid), b"", None)[0]
