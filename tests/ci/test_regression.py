"""Exercise the CI dispatcher with a tiny independent pytest tree, never the full suite."""

import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from molweave import schema_versions
from tests.ci import regression as ci


def test_balance_does_not_depend_on_pytest_collection_order():
    versions = schema_versions(19)
    expected = ci.matrix(versions)
    previous = ci.matrix(versions[:60])
    assert len(previous) == 3660 and set(previous) <= set(expected)
    v079 = ci.matrix(versions[:61])
    assert len(v079) == 3782 and set(v079) <= set(expected)
    v080 = ci.matrix(versions[:62])
    assert len(v080) == 3906 and set(v080) <= set(expected)
    v081 = ci.matrix(versions[:63])
    assert len(v081) == 4032 and set(v081) <= set(expected)
    v082 = ci.matrix(versions[:64])
    assert len(v082) == 4160 and set(v082) <= set(expected)
    v083 = ci.matrix(versions[:65])
    assert len(v083) == 4290 and set(v083) <= set(expected)
    v084 = ci.matrix(versions[:66])
    assert len(v084) == 4422 and set(v084) <= set(expected)
    v085 = ci.matrix(versions[:67])
    assert len(v085) == 4556 and set(v085) <= set(expected)
    v086 = ci.matrix(versions[:68])
    assert len(v086) == 4692 and set(v086) <= set(expected)
    v087 = ci.matrix(versions[:69])
    assert len(v087) == 4830 and set(v087) <= set(expected)
    v088 = ci.matrix(versions[:70])
    assert len(v088) == 4970 and set(v088) <= set(expected)
    v089 = ci.matrix(versions[:71])
    assert len(v089) == 5112 and set(v089) <= set(expected)
    v090 = ci.matrix(versions[:72])
    assert len(v090) == 5256 and set(v090) <= set(expected)
    v091 = ci.matrix(versions[:73])
    assert len(v091) == 5402 and set(v091) <= set(expected)
    v092 = ci.matrix(versions[:74])
    assert len(v092) == 5550 and set(v092) <= set(expected)
    v093 = ci.matrix(versions[:75])
    assert len(v093) == 5700 and set(v093) <= set(expected)
    v094 = ci.matrix(versions[:76])
    assert len(v094) == 5852 and set(v094) <= set(expected)
    v095 = ci.matrix(versions[:77])
    assert len(v095) == 6006 and set(v095) <= set(expected)
    v096 = ci.matrix(versions[:78])
    assert len(v096) == 6162 and set(v096) <= set(expected)
    v097 = ci.matrix(versions[:79])
    assert len(v097) == 6320 and set(v097) <= set(expected)
    v098 = ci.matrix(versions[:80])
    assert len(v098) == 6480 and set(v098) <= set(expected)
    v099 = ci.matrix(versions[:81])
    assert len(v099) == 6642 and set(v099) <= set(expected)
    v0100 = ci.matrix(versions[:82])
    assert len(v0100) == 6806 and set(v0100) <= set(expected)
    v0101 = ci.matrix(versions[:83])
    assert len(v0101) == 6972 and set(v0101) <= set(expected)
    v0102 = ci.matrix(versions[:84])
    assert len(v0102) == 7140 and set(v0102) <= set(expected)
    v0103 = ci.matrix(versions[:85])
    assert len(v0103) == 7310 and set(v0103) <= set(expected)
    v0104 = ci.matrix(versions[:86])
    assert len(v0104) == 7482 and set(v0104) <= set(expected)
    v0105 = ci.matrix(versions[:87])
    assert len(v0105) == 7656 and set(v0105) <= set(expected)
    v0106 = ci.matrix(versions[:88])
    assert len(v0106) == 7832 and set(v0106) <= set(expected)
    v0107 = ci.matrix(versions[:89])
    assert len(v0107) == 8010 and set(v0107) <= set(expected)
    v0108 = ci.matrix(versions[:90])
    assert len(v0108) == 8190 and set(v0108) <= set(expected)
    v0109 = ci.matrix(versions[:91])
    assert len(v0109) == 8372 and set(v0109) <= set(expected)
    v0110 = ci.matrix(versions[:92])
    assert len(v0110) == 8556 and set(v0110) <= set(expected)
    v0111 = ci.matrix(versions[:93])
    assert len(v0111) == 8742 and set(v0111) <= set(expected)
    v0112 = ci.matrix(versions[:94])
    assert len(v0112) == 8930 and set(v0112) <= set(expected)
    v0113 = ci.matrix(versions[:95])
    assert len(v0113) == 9120 and set(v0113) <= set(expected)
    v0114 = ci.matrix(versions[:96])
    assert len(v0114) == 9312 and set(v0114) <= set(expected)
    v0115 = ci.matrix(versions[:97])
    assert len(v0115) == 9506 and set(v0115) <= set(expected)
    v0116 = ci.matrix(versions[:98])
    assert len(v0116) == 9702 and set(v0116) <= set(expected)
    v0117 = ci.matrix(versions[:99])
    assert len(v0117) == 9900 and set(v0117) <= set(expected)
    v0118 = ci.matrix(versions[:100])
    assert len(v0118) == 10100 and set(v0118) <= set(expected)
    v0119 = ci.matrix(versions[:101])
    assert len(v0119) == 10302 and set(v0119) <= set(expected)
    v0120 = ci.matrix(versions[:102])
    assert len(v0120) == 10506 and set(v0120) <= set(expected)
    v0121 = ci.matrix(versions[:103])
    assert len(v0121) == 10712 and set(v0121) <= set(expected)
    v0122 = ci.matrix(versions[:104])
    assert len(v0122) == 10920 and set(v0122) <= set(expected)
    v0123 = ci.matrix(versions[:105])
    assert len(v0123) == 11130 and set(v0123) <= set(expected)
    v0124 = ci.matrix(versions[:106])
    assert len(v0124) == 11342 and set(v0124) <= set(expected)
    v0125 = ci.matrix(versions[:107])
    assert len(v0125) == 11556 and set(v0125) <= set(expected)
    v0126 = ci.matrix(versions[:108])
    assert len(v0126) == 11772 and set(v0126) <= set(expected)
    v0127 = ci.matrix(versions[:109])
    assert len(v0127) == 11990 and set(v0127) <= set(expected)
    v0128 = ci.matrix(versions[:110])
    assert len(v0128) == 12210 and set(v0128) <= set(expected)
    v0129 = ci.matrix(versions[:111])
    assert len(v0129) == 12432 and set(v0129) <= set(expected)
    v0130 = ci.matrix(versions[:112])
    assert len(v0130) == 12656 and set(v0130) <= set(expected)
    assert len(expected) == len(versions) * (len(versions) + 1)
    ordinary = ["a", "b", ci.GRID + "_boundary"]
    for lanes in (2, 3):
        groups = ci.partition([*ordinary, *reversed(expected)], expected, lanes)
        assert groups[0] == ordinary
        assert groups == ci.partition(expected + ordinary, expected, lanes)
        lengths = list(map(len, groups[1:]))
        assert max(lengths) - min(lengths) <= 1
        assert sorted(x for g in groups[1:] for x in g) == sorted(expected)
        for group in groups[1:]:
            assert {plan for plan in ci.PLANS if any(x.endswith(plan + "]") for x in group)} == set(
                ci.PLANS
            )


def test_gaps_duplicates_skips_and_wrong_lanes_are_fatal():
    a, b = grid = ci.matrix(["0.19.0"])
    inventory = ["test", a, b]
    for nodes in (
        ["test", b],
        [*inventory, a],
        [a, a, "test"],
        [a, b, "test", "test"],
        ["test", a, b.replace("d3", "other")],
        [a, b],
    ):
        with pytest.raises(ValueError):
            ci.partition(nodes, grid, 2)
    groups = ci.partition(inventory, grid, 2)
    good = [[("test", "skipped")], [(a, "passed")], [(b, "passed")]]
    assert ci.totals(inventory, groups, good) == (2, 1)
    for wrong in (
        good[:-1],
        good[::-1],
        good + [[]],
        good[:2] + [[]],
        good[:2] + [good[2] * 2],
        *(good[:2] + [[(b, s)]] for s in ("skipped", "failed", "unexpected")),
    ):
        with pytest.raises(ValueError):
            ci.totals(inventory, groups, wrong)


def test_process_limit_honors_cpu_and_quota(monkeypatch):
    monkeypatch.setattr(os, "cpu_count", lambda: 16)
    monkeypatch.setattr(os, "sched_getaffinity", lambda pid: range(8), raising=False)
    monkeypatch.setattr(Path, "read_text", lambda _: "max 100000")
    assert ci.capacity() == 4
    monkeypatch.setattr(Path, "read_text", lambda _: "200000 100000")
    assert ci.capacity() == 2
    monkeypatch.setattr(os, "sched_getaffinity", lambda pid: range(1))
    assert ci.capacity() == 1


def test_isolated_processes_and_last_line(tmp_path):
    path = tmp_path / "tests/core"
    path.mkdir(parents=True)
    (tmp_path / "pytest.ini").write_text("[pytest]\naddopts = -ra\n", encoding="utf-8")
    (path / "test_grid_import.py").write_text(
        """import pytest, os, tempfile
from pathlib import Path

@pytest.mark.parametrize("case", ["0.19.0-0.19.0-cp2k-pbe", "0.19.0-0.19.0-cp2k-pbe-d3"])
def test_external_roundtrip(case, tmp_path):
    assert Path.home().parent == Path(tempfile.gettempdir()).parent == tmp_path.parent.parent
    assert Path.home().parent.name in ("lane-1", "lane-2")
    with (Path.home() / "only-one-test").open("x"):
        pass

def test_ok():
    assert Path.home().parent.name == "lane-0"

@pytest.mark.skip(reason="explicit ordinary skip")
def test_optional():
    pass
""",
        encoding="utf-8",
    )
    result = subprocess.run(
        [
            sys.executable,
            "-B",
            "-c",
            """
import sys, pathlib
sys.path.insert(0, sys.argv[1])
import molweave
from tests.ci import regression as ci
ci.ROOT = pathlib.Path.cwd()
ci.capacity = lambda: 2
molweave.schema_versions = lambda start: ["0.19.0"]
ci.main()
""",
            str(ci.ROOT),
        ],
        cwd=tmp_path,
        env={**os.environ, "PYTEST_ADDOPTS": "", "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1"},
        check=False,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "explicit ordinary skip" in result.stdout
    assert re.fullmatch(r"3 passed, 1 skipped in \d+\.\d+s", result.stdout.splitlines()[-1])


def test_bad_worker_and_missing_receipt_fail(tmp_path):
    (tmp_path / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")
    (tmp_path / "test_failure.py").write_text("def test_failure(): assert False\n", encoding="utf-8")
    with pytest.raises(RuntimeError, match="exit 1"):
        ci.run([["test_failure.py::test_failure"]], tmp_path, tmp_path, 1)
    with pytest.raises(RuntimeError, match="missing receipt"):
        ci.finish(tmp_path / "lane-0", 0)
