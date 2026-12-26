"""Test queueing without launching a scientific engine or changing its limits."""

import subprocess
import sys
from pathlib import Path

import pytest

from molweave.instance import HomeUnavailable, exclusive_home
from tests.conftest import _large_suite_slot


def test_two_large_suites_share_one_slot(tmp_path):
    code = """
from pathlib import Path
import sys
from tests.conftest import _large_suite_slot
print('request', flush=True)
with _large_suite_slot(Path(sys.argv[1])):
    print('entered', flush=True)
"""
    with exclusive_home(tmp_path):
        child = subprocess.Popen(
            [sys.executable, "-c", code, str(tmp_path)],
            cwd=Path(__file__).resolve().parents[2],
            stdout=subprocess.PIPE,
            text=True,
        )
        try:
            assert child.stdout.readline().strip() == "request"
            with pytest.raises(subprocess.TimeoutExpired):
                child.wait(timeout=0.2)
        except BaseException:
            child.kill()
            child.wait(timeout=5)
            raise
    with child:
        output, _ = child.communicate(timeout=10)
        assert child.returncode == 0 and output.strip() == "entered"
    assert not list(tmp_path.iterdir())


def test_slot_does_not_swallow_or_retry_failures(tmp_path):
    with pytest.raises(HomeUnavailable, match="测试失败"), _large_suite_slot(tmp_path):
        raise HomeUnavailable("测试失败")
    with _large_suite_slot(tmp_path):
        assert not list(tmp_path.iterdir())
