"""Keep opted-in large PySCF suites in this checkout from racing the same wall-clock budget."""

import os
import time
from contextlib import ExitStack, contextmanager
from pathlib import Path

import pytest

from molweave.instance import BUSY, HomeUnavailable, exclusive_home


@contextmanager
def _large_suite_slot(directory):
    # Use the existing OS mutex on a directory, without creating a lock file.
    # Retry only acquisition, never a calculation or a failed test.
    with ExitStack() as stack:
        while True:
            try:
                stack.enter_context(exclusive_home(directory))
                break
            except HomeUnavailable as exc:
                if str(exc) != BUSY:
                    raise
                time.sleep(0.5)
        yield


@pytest.fixture(scope="session", autouse=True)
def serialize_large_pyscf(request):
    if os.getenv("MOLWEAVE_TEST_PYSCF") != "1" or os.getenv("MOLWEAVE_TEST_PYSCF_LARGE") != "1":
        yield
        return
    reporter = request.config.pluginmanager.getplugin("terminalreporter")
    if reporter:
        reporter.write_line("申请本工作树独占的大例测试时段。若另有大例套件，先排队再开始计时。")
    with _large_suite_slot(Path(__file__).resolve().parent):
        yield
