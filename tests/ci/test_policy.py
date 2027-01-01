"""Offline regression checks for public workflow trust boundaries and locks."""

import json
import re
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
WORKFLOW = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
LOCK = json.loads((ROOT / "packaging/lock.json").read_bytes())
RUNNERS = {
    "linux-x86_64": "ubuntu-24.04",
    "linux-arm64": "ubuntu-24.04-arm",
    "windows-x64": "windows-2025",
    "macos-arm64": "macos-26",
}


def test_python_suite_budget_only():
    assert re.findall(r"(?m)^    timeout-minutes: (\d+)$", WORKFLOW) == ["180", "20", "65", "15"]
    assert "run: python -B tests/ci/regression.py\n" in WORKFLOW
    assert (
        "node --test web/tests/*.test.mjs tests/literature/method_clues.test.mjs tests/compute/ir_compare.test.mjs tests/core/task_finder.test.mjs\n"
        in WORKFLOW
    )


def test_public_read_only_workflow():
    assert "branches: [main]" in WORKFLOW and "  pull_request:" in WORKFLOW
    assert "  workflow_dispatch:" in WORKFLOW and "  contents: read" in WORKFLOW
    for pattern in (
        "pull_request_target",
        "workflow_run:",
        "schedule:",
        "self-hosted",
        "secrets.",
        ": write",
        "gh release",
        "git push",
        "run-id:",
    ):
        assert pattern not in WORKFLOW
    uses = re.findall(r"uses: (\S+)", WORKFLOW)
    assert uses and all(
        re.fullmatch(
            r"actions/(?:setup-python|checkout|setup-node|upload-artifact|download-artifact)@[a-f0-9]{40}",
            spec,
        )
        for spec in uses
    )
    assert WORKFLOW.count("persist-credentials: false") == WORKFLOW.count("uses: actions/checkout@")
    assert WORKFLOW.count("github.event_name == 'workflow_dispatch' && inputs.xtb") == 2
    assert 'packaging/release.py --commit "$ACCEPTED" --collect' in WORKFLOW
    assert 'tests/release/native.py dist/bundles --commit "$GITHUB_SHA"' in WORKFLOW
    assert 'tests/ci/xtb.py dist/bundles --commit "$GITHUB_SHA"' in WORKFLOW
    xtb, collect = WORKFLOW.split("\n  xtb:\n")[1].split("\n  collect:\n")
    assert "matrix: *platforms" in xtb and "--receipt dist/tested" in xtb
    assert "matrix.target == 'linux-x86_64' && '--ui'" in xtb
    assert "name: tested-${{ github.sha }}-${{ matrix.target }}" in xtb
    assert "path: dist/tested/${{ matrix.target }}.json" in xtb
    assert "needs: [native, xtb]" in collect
    assert "pattern: tested-${{ github.sha }}-*" in collect
    assert "--collect dist/bundles --tested dist/tested" in collect


def test_only_xtb_linux_x64_installs_locked_directory_picker_browser():
    xtb = WORKFLOW.split("\n  xtb:\n")[1].split("\n  collect:\n")[0]
    setup, checks = xtb.split("      - name: Verify installer,")
    commands = (
        "if: matrix.target == 'linux-x86_64'",
        "id: site_grid_browser",
        "env:",
        "  PLAYWRIGHT_BROWSERS_PATH: ${{ runner.temp }}/molweave-site-grid",
        "run: |",
        "  npm ci --prefix tests/ci --ignore-scripts --omit=optional --no-audit --no-fund",
        "  tests/ci/node_modules/.bin/playwright install chromium --only-shell",
        '  echo "browsers=$PLAYWRIGHT_BROWSERS_PATH" >> "$GITHUB_OUTPUT"',
    )
    assert "\n        ".join(commands) + "\n" in setup
    assert WORKFLOW.count("playwright install") == 1
    assert "MW_CI_SITE_GRID_SHELL: ${{ steps.site_grid_browser.outputs.browsers }}" in checks
    assert "continue-on-error" not in xtb and "MW_CHROMIUM_BUNDLED" not in WORKFLOW


def test_dispatch_platforms_share_a_single_axis_and_fixed_runners():
    assert re.findall(
        r"^  (\w+):", WORKFLOW.split("on:\n", 1)[1].split("\npermissions:", 1)[0], re.MULTILINE
    ) == ["push", "pull_request", "workflow_dispatch"]
    assert re.findall(r"^      (\w+):", WORKFLOW.split("\npermissions:", 1)[0], re.MULTILINE) == [
        "commit",
        "xtb",
        "local_macos",
    ]
    assert re.search(
        r"^      local_macos:\n        description: [^\n]+\n        type: boolean\n        default: false\n",
        WORKFLOW,
        re.MULTILINE,
    )
    assert WORKFLOW.count("inputs.local_macos") == 2
    native, later = WORKFLOW.split("\n  native:\n")[1].split("\n  xtb:\n")
    xtb, collect = later.split("\n  collect:\n")
    matrix, runner = native.split("      matrix: &platforms\n")[1].split(
        "    runs-on: &native_runner >-\n"
    )
    # include would run after exclude and could restore macOS. Pin the actual
    # axis, guard, aliases and runner lookup without a runtime YAML dependency.
    rows = [s.strip() for s in matrix.splitlines() if not s.strip().startswith("#")]
    assert rows == [
        "target: [" + ", ".join(RUNNERS) + "]",
        "exclude:",
        "- target: ${{ github.event_name == 'workflow_dispatch' && inputs.local_macos && 'macos-arm64' || 'none' }}",
    ]
    expression = " ".join(runner.split("\n    timeout-minutes:", 1)[0].split())
    lookup = re.fullmatch(r"\$\{\{ fromJSON\('([^']+)'\)\[matrix\.target\] \}\}", expression)
    assert lookup and json.loads(lookup[1]) == RUNNERS
    assert set(RUNNERS) == set(LOCK["targets"]) and "none" not in RUNNERS
    assert "      matrix: *platforms\n    runs-on: *native_runner\n" in xtb
    assert "    needs: native\n    if: github.event_name == 'workflow_dispatch' && inputs.xtb\n" in xtb
    assert (
        "    if: github.event_name == 'workflow_dispatch' && inputs.xtb && !inputs.local_macos\n"
        in collect
    )
    assert WORKFLOW.count("--collect ") == 1 and WORKFLOW.count("name: MolWeave-${{ github.sha }}") == 1
    assert "name: MolWeave-${{ github.sha }}" in collect
    assert (
        "if: matrix.target == 'linux-x86_64'\n        run: python -IB packaging/bundle.py build --target source"
        in native
    )
    assert "name: checked-${{ github.sha }}-${{ matrix.target }}" in native


@pytest.mark.parametrize("version", ["3.11", "3.12"])
def test_test_lock_covers_application(version):
    lock = HERE / f"test-{version.replace('.', '')}.txt"
    rows = [s for s in lock.read_text().splitlines() if not s.startswith("#")]
    assert all(re.fullmatch(r"[a-z0-9-]+==[\d.]+ --hash=sha256:[a-f0-9]{64}", line) for line in rows)
    for wheel in LOCK["targets"]["linux-x86_64"][version]:
        assert any(LOCK["files"][wheel]["sha256"] in line for line in rows), wheel


@pytest.mark.parametrize("target", LOCK["targets"])
def test_exact_engine_inputs(target):
    assert target in RUNNERS
    rows = (HERE / f"xtb-{target}.txt").read_text().splitlines()
    if target in {"windows-x64", "linux-arm64"}:
        assert rows[0] == "@EXPLICIT"
        platform = "win-64" if target == "windows-x64" else "linux-aarch64"
        for line in rows[1:]:
            assert re.fullmatch(
                rf"https://conda\.anaconda\.org/conda-forge/(?:{platform}|noarch)/[\w.+-]+\.(?:conda|tar\.bz2)#[a-f0-9]{{64}}",
                line,
            )
        for package in ("tblite-0.8.0-", "tblite-python-0.8.0-", "python-3.11."):
            assert any("/" + package in line for line in rows)
    else:
        assert rows[0] == "@WHEELS" and len(rows) == 5
        assert any("/tblite-0.8.0-cp311-" in row for row in rows)
        assert all(
            re.fullmatch(
                r"https://files\.pythonhosted\.org/packages/[a-f0-9/]+/[a-zA-Z0-9._+-]+\.whl#[a-f0-9]{64}",
                s,
            )
            for s in rows[1:]
        )
