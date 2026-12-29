"""Run the unchanged Python suite in bounded, isolated pytest processes on CI.

First collect all node IDs without a selector. Compare the CP2K family to an
independent triangular product, then reconcile every executed test with that
inventory. Ordinary `python -B -m pytest -q` never loads these hooks.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
GRID = "tests/core/test_grid_import.py::test_external_roundtrip"
PLANS = ("cp2k-pbe", "cp2k-pbe-d3")


def matrix(versions):
    return [
        f"{GRID}[{archive}-{run}-{plan}]"
        for plan in PLANS
        for i, archive in enumerate(versions)
        for run in versions[: i + 1]
    ]


def same(actual, expected, where):
    left, right = Counter(actual), Counter(expected)
    if left != right or len(left) != len(actual) or not actual:
        missing = list(right - left)[:3]
        extra = list(left - right)[:3]
        duplicates = [node for node, n in left.items() if n > 1][:3]
        raise ValueError(
            f"{where}: inconsistent test inventory; missing={missing}, extra={extra}, "
            f"duplicates={duplicates}, count={len(actual)}"
        )


def partition(collected, expected, lanes):
    """Keep non-grid tests together; deal each plan round-robin, independent of collection order."""
    if lanes not in (2, 3):
        raise ValueError("Expected two or three grid lanes")
    grid = [x for x in collected if x.startswith(GRID + "[")]
    same(grid, expected, GRID)
    assigned = set(grid)
    rest = [x for x in collected if x not in assigned]
    groups = [rest, *(expected[i::lanes] for i in range(lanes))]
    if any(not group for group in groups):
        raise ValueError("Empty test lane")
    same([node for group in groups for node in group], collected, "partition")
    return groups


class Audit:
    """Observe collection and actual outcomes through pytest's own event hooks."""

    def __init__(self, selection):
        self.selection = selection
        self.collected = []
        self.selected = []
        self.results = []

    def pytest_itemcollected(self, item):
        self.collected.append(item.nodeid)

    def pytest_collection_modifyitems(self, items, config):
        if self.selection is not None:
            keep = set(self.selection)
            deferred = [item for item in items if item.nodeid not in keep]
            items[:] = [item for item in items if item.nodeid in keep]
            config.hook.pytest_deselected(items=deferred)

    def pytest_collection_finish(self, session):
        self.selected = [item.nodeid for item in session.items]

    def pytest_collectreport(self, report):
        if report.skipped:
            raise ValueError(f"Unaccounted collection skip: {report.nodeid}")

    def pytest_runtest_logreport(self, report):
        if report.when == "call" or not report.passed:
            status = "unexpected" if hasattr(report, "wasxfail") else report.outcome
            self.results.append((report.nodeid, status))


def worker(folder):
    import pytest

    selection = json.loads((folder / "expected.json").read_text(encoding="utf-8"))
    audit = Audit(selection)
    args = ["-q", "--basetemp", str(folder / "data"), "-o", f"cache_dir={folder / 'cache'}"]
    if selection is None:
        args.append("--collect-only")
    elif all(x.startswith(GRID + "[") for x in selection):
        # One module fixture per shard. Delete only successful tmp_path data
        # after teardown, not its session-scoped archives or failing cases.
        args.extend(["-o", "tmp_path_retention_policy=failed", GRID])
    code = pytest.main(args, plugins=[audit])
    if code:
        return int(code)
    same(audit.selected, audit.collected if selection is None else selection, folder.name)
    receipt = audit.selected if selection is None else audit.results
    (folder / "receipt.json").write_text(json.dumps(receipt), encoding="utf-8")
    return 0


def totals(collected, groups, receipts):
    same([node for g in groups for node in g], collected, "coverage")
    passed = skipped = 0
    for index, (expected, results) in enumerate(zip(groups, receipts, strict=True)):
        same([node for node, _ in results], expected, f"lane {index}")
        for node, outcome in results:
            if outcome == "passed":
                passed += 1
            elif outcome == "skipped" and not node.startswith(GRID + "["):
                skipped += 1
            else:
                raise ValueError(f"Unexpected pytest outcome: {node} {outcome}")
    return passed, skipped


def capacity():
    # Ubuntu limits may be smaller than the host's reported processor count.
    count = os.cpu_count() or 1
    if hasattr(os, "sched_getaffinity"):
        count = min(count, len(os.sched_getaffinity(0)))
    try:
        quota, period = Path("/sys/fs/cgroup/cpu.max").read_text().split()
        if quota != "max":
            count = min(count, max(1, int(quota) // int(period)))
    except (OSError, ValueError, ZeroDivisionError):
        pass
    return max(1, min(count, 4))


def launch(folder, selection, root):
    folder.mkdir()
    home, temp = folder / "home", folder / "tmp"
    home.mkdir()
    temp.mkdir()
    (folder / "expected.json").write_text(json.dumps(selection), encoding="utf-8")
    env = dict(os.environ, HOME=str(home), USERPROFILE=str(home), XDG_CACHE_HOME=str(home / ".cache"))
    env.pop("MOLWEAVE_HOME", None)
    env.update(TMPDIR=str(temp), TEMP=str(temp), TMP=str(temp))
    env.update(OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1", MKL_NUM_THREADS="1")
    with (folder / "pytest.log").open("wb") as log:
        return subprocess.Popen(
            [sys.executable, "-B", str(Path(__file__).resolve()), "--worker", str(folder)],
            env=env,
            cwd=root,
            stdout=log,
            stderr=subprocess.STDOUT,
        )


def finish(folder, code):
    log = (folder / "pytest.log").read_text(encoding="utf-8", errors="replace")
    receipt = folder / "receipt.json"
    if code or not receipt.is_file():
        print(log[-64000:], file=sys.stderr, flush=True)
        raise RuntimeError(f"{folder.name}: pytest failed or missing receipt (exit {code})")
    for line in log.splitlines():
        if line.startswith("SKIPPED "):
            print(line, flush=True)
    return json.loads(receipt.read_text(encoding="utf-8"))


def run(groups, folder, root, limit):
    active = {}
    results = [None] * len(groups)
    next_index = 0
    mark = time.monotonic()
    try:
        while active or next_index < len(groups):
            while next_index < len(groups) and len(active) < limit:
                path = folder / f"lane-{next_index}"
                active[next_index] = (path, launch(path, groups[next_index], root))
                next_index += 1
            for index, (path, proc) in list(active.items()):
                if (code := proc.poll()) is not None:
                    del active[index]
                    results[index] = finish(path, code)
                    print(f"{path.name}: {len(results[index])} outcomes received", flush=True)
            if active:
                if time.monotonic() - mark >= 60:
                    print("Running lanes:", sorted(active), flush=True)
                    mark = time.monotonic()
                time.sleep(0.15)
    finally:
        for _, proc in active.values():
            if proc.poll() is None:
                proc.terminate()
        for _, proc in active.values():
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
    return results


def main():
    if os.environ.get("PYTEST_ADDOPTS"):
        raise ValueError("CI requires an unfiltered pytest invocation")
    from molweave import schema_versions

    start = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="mw-ci-") as tmp:
        folder = Path(tmp).resolve()
        inventory = folder / "inventory"
        collected = finish(inventory, launch(inventory, None, ROOT).wait())
        expected = matrix(schema_versions(19))
        workers = capacity()
        groups = partition(collected, expected, max(2, workers - 1))
        print(
            f"Collected {len(collected)}, CP2K round trips {len(expected)}, "
            f"concurrency {workers}, lane sizes {list(map(len, groups))}",
            flush=True,
        )
        receipts = run(groups, folder, ROOT, workers)
        passed, skipped = totals(collected, groups, receipts)
    print(f"{passed} passed, {skipped} skipped in {time.monotonic() - start:.2f}s")


if __name__ == "__main__":
    sys.path.insert(0, str(Path.cwd()))
    if len(sys.argv) == 3 and sys.argv[1] == "--worker":
        sys.exit(worker(Path(sys.argv[2])))
    if len(sys.argv) != 1:
        sys.exit("Usage: python -B tests/ci/regression.py")
    main()
