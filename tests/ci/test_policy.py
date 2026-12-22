"""Offline regression checks for public workflow trust boundaries and locks."""

import json
import re
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
WORKFLOW = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
LOCK = json.loads((ROOT / "packaging/lock.json").read_bytes())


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


@pytest.mark.parametrize("version", ["3.11", "3.12"])
def test_test_lock_covers_application(version):
    lock = HERE / f"test-{version.replace('.', '')}.txt"
    rows = [s for s in lock.read_text().splitlines() if not s.startswith("#")]
    assert all(re.fullmatch(r"[a-z0-9-]+==[\d.]+ --hash=sha256:[a-f0-9]{64}", line) for line in rows)
    for wheel in LOCK["targets"]["linux-x86_64"][version]:
        assert any(LOCK["files"][wheel]["sha256"] in line for line in rows), wheel


@pytest.mark.parametrize("target", LOCK["targets"])
def test_exact_engine_inputs(target):
    assert f"target: {target}" in WORKFLOW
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
