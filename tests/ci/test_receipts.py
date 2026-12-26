"""Offline fixtures for the link between native runs and the collected ZIPs."""

import json
import sys
from hashlib import sha256
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import xtb


def fixture_zip(folder, target, body=b"fixture"):
    name = f"MolWeave-0.4.0-{'1' * 12}-{target}.zip"
    path = folder / name
    path.write_bytes(body)
    digest = sha256(body).hexdigest()
    path.with_suffix(".zip.sha256").write_bytes(f"{digest}  {name}\n".encode())
    return {"name": name, "target": target, "sha256": digest}


def test_match_all_targets_and_reject_stale_receipts(tmp_path, monkeypatch):
    commit = "1" * 40
    folder = tmp_path / "原生 实测"
    assets = []
    exercised = []
    monkeypatch.setattr(xtb, "exercise", lambda *args: exercised.append(args))
    for target in xtb.bundle.TARGETS:
        row = fixture_zip(tmp_path, target, target.encode())
        assets.append(row)
        if target == "source":
            continue
        monkeypatch.setattr(xtb.native, "native_target", lambda t=target: t)
        ui = target == "linux-x86_64"
        xtb.run(tmp_path, commit, ui=ui, receipts=folder)
        assert exercised[-1] == (tmp_path / row["name"], commit, ui)
        doc = folder / f"{target}.json"
        assert json.loads(doc.read_bytes()) == {**row, "commit": commit}
    assert len(exercised) == 4
    xtb.release.check_tested(folder, commit, assets)
    doc = folder / "windows-x64.json"
    original = doc.read_bytes()
    for key in ("commit", "target", "name", "sha256"):
        doc.write_bytes(xtb.bundle.encoded({**json.loads(original), key: "stale"}))
        with pytest.raises(ValueError, match="windows-x64"):
            xtb.release.check_tested(folder, commit, assets)
    doc.unlink()
    with pytest.raises(ValueError, match="不齐"):
        xtb.release.check_tested(folder, commit, assets)
    doc.write_bytes(original)
    (folder / "extra").touch()
    with pytest.raises(ValueError, match="混入"):
        xtb.release.check_tested(folder, commit, assets)


@pytest.mark.parametrize("failure", ["failed", "changed", "ambiguous", "sidecar"])
def test_dont_issue_receipts_on_failure(tmp_path, monkeypatch, failure):
    target = "linux-x86_64"
    monkeypatch.setattr(xtb.native, "native_target", lambda: target)
    row = fixture_zip(tmp_path, target)
    folder = tmp_path / "tested"

    def exercise(*args):
        if failure == "failed":
            raise RuntimeError("simulated test failure")
        assert failure == "changed"
        fixture_zip(tmp_path, target, b"replaced with a new sidecar too")

    monkeypatch.setattr(xtb, "exercise", exercise)
    if failure == "ambiguous":
        (tmp_path / f"MolWeave-other-{target}.zip").touch()
    if failure == "sidecar":
        (tmp_path / row["name"]).write_bytes(b"corrupted")
    with pytest.raises((RuntimeError, ValueError)):
        xtb.run(tmp_path, "1" * 40, receipts=folder)
    assert not folder.exists()


def test_browser_checks_keep_each_packaged_workflow_independent(tmp_path, monkeypatch):
    calls = []
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.setattr(xtb.native, "native_target", lambda: "linux-x86_64")
    monkeypatch.setattr(xtb.native, "install", lambda *args: None)

    def capture(command, *, env, cwd, check, timeout):
        assert check and timeout > 0 and command[1].is_file()
        assert (cwd / "web/tests/advanced.cjs").is_file()
        assert (cwd / "web/tests/frequencies.cjs").is_file()
        assert (cwd / "web/tests/refinement.cjs").is_file()
        assert (cwd / "web/tests/distance.cjs").is_file()
        assert (cwd / "web/tests/alpb.cjs").is_file()
        assert (cwd / "web/tests/openalex.cjs").is_file()
        assert (cwd / "web/tests/trajectory.cjs").is_file()
        assert (cwd / "web/tests/trajectory-batch.cjs").is_file()
        assert (cwd / "web/tests/csl.cjs").is_file()
        assert (cwd / "web/tests/journal.cjs").is_file()
        assert (cwd / "web/tests/import-review.cjs").is_file()
        assert (cwd / "web/tests/domestic-dates.cjs").is_file()
        assert (cwd / "web/tests/lithium.cjs").is_file()
        assert (cwd / "web/tests/li-cp.cjs").is_file()
        assert (cwd / "web/tests/li-comparison.cjs").is_file()
        assert (cwd / "web/tests/terms.cjs").is_file()
        assert (cwd / "web/tests/neighbors.cjs").is_file()
        assert (cwd / "web/tests/neighbor-structure.cjs").is_file()
        assert (cwd / "web/tests/checklist.cjs").is_file()
        assert (cwd / "web/tests/questions.cjs").is_file()
        assert (cwd / "web/tests/geometry-view.cjs").is_file()
        assert (cwd / "web/tests/grid.cjs").is_file()
        assert (cwd / "web/tests/grid-import.cjs").is_file()
        assert (cwd / "web/tests/kpoints.cjs").is_file()
        assert (cwd / "web/tests/volume.cjs").is_file()
        assert (cwd / "web/tests/trace.cjs").is_file()
        assert (cwd / "web/tests/trace-review.cjs").is_file()
        assert (cwd / "web/tests/citing.cjs").is_file()
        assert (cwd / "web/tests/journals.cjs").is_file()
        assert (cwd / "web/tests/stored.cjs").is_file()
        assert (cwd / "web/tests/reading.cjs").is_file()
        assert (cwd / "web/tests/conformer-pbe0.cjs").is_file()
        assert (cwd / "web/tests/conformer-g09.cjs").is_file()
        assert (cwd / "web/tests/difference.cjs").is_file()
        assert (cwd / "web/tests/difference-line.cjs").is_file()
        assert (cwd / "tests/solid/grid_fixture.py").is_file()
        assert (cwd / "tests/solid/kpoint_fixture.py").is_file()
        assert (cwd / "tests/solid/volume_fixture.py").is_file()
        assert (cwd / "tests/compute/g09_synthetic.py").is_file()
        assert env["MW_WEB_XTB_PYTHON"] == str(tmp_path / "interpreter")
        flags = (
            "MW_WEB_FIXTURE",
            "MW_WEB_ADVANCED",
            "MW_WEB_FREQUENCIES",
            "MW_WEB_REFINEMENT",
            "MW_WEB_DISTANCE",
            "MW_WEB_ALPB",
            "MW_WEB_OPENALEX",
            "MW_WEB_TRAJECTORY",
            "MW_WEB_TRAJECTORY_BATCH",
            "MW_WEB_CSL",
            "MW_WEB_JOURNAL",
            "MW_WEB_IMPORT_REVIEW",
            "MW_WEB_DATES",
            "MW_WEB_LITHIUM",
            "MW_WEB_LI_COMPARISON",
            "MW_WEB_TERMS",
            "MW_WEB_NEIGHBORS",
            "MW_WEB_NEIGHBOR_STRUCTURE",
            "MW_WEB_CHECKLIST",
            "MW_WEB_QUESTIONS",
            "MW_WEB_GEOMETRY",
            "MW_WEB_GRID",
            "MW_WEB_GRID_IMPORT",
            "MW_WEB_KPOINTS",
            "MW_WEB_VOLUME",
            "MW_WEB_TRACE",
            "MW_WEB_TRACE_REVIEW",
            "MW_WEB_CITING",
            "MW_WEB_JOURNALS",
            "MW_WEB_STORED",
            "MW_WEB_READING",
            "MW_WEB_CONFORMER",
            "MW_WEB_G09",
            "MW_WEB_DIFFERENCE",
        )
        calls.append((command[1].name, {key: env[key] for key in flags if key in env}))

    monkeypatch.setattr(xtb.subprocess, "run", capture)
    xtb.browser_checks(tmp_path / "临时 UI", tmp_path, "1" * 40, tmp_path / "interpreter")
    assert calls == [
        ("referrer.cjs", {"MW_WEB_FIXTURE": "1"}),
        ("browser.cjs", {}),
        ("workflows.cjs", {}),
        ("workflows.cjs", {"MW_WEB_ADVANCED": "1"}),
        ("workflows.cjs", {"MW_WEB_FREQUENCIES": "1"}),
        ("workflows.cjs", {"MW_WEB_REFINEMENT": "1"}),
        ("workflows.cjs", {"MW_WEB_DISTANCE": "1"}),
        ("workflows.cjs", {"MW_WEB_ALPB": "1"}),
        ("workflows.cjs", {"MW_WEB_OPENALEX": "1"}),
        ("workflows.cjs", {"MW_WEB_TRAJECTORY": "1"}),
        ("workflows.cjs", {"MW_WEB_TRAJECTORY_BATCH": "1"}),
        ("workflows.cjs", {"MW_WEB_CSL": "1"}),
        ("workflows.cjs", {"MW_WEB_JOURNAL": "1"}),
        ("workflows.cjs", {"MW_WEB_IMPORT_REVIEW": "1"}),
        ("workflows.cjs", {"MW_WEB_DATES": "1"}),
        ("workflows.cjs", {"MW_WEB_LITHIUM": "1"}),
        ("workflows.cjs", {"MW_WEB_LI_COMPARISON": "1"}),
        ("workflows.cjs", {"MW_WEB_TERMS": "1"}),
        ("workflows.cjs", {"MW_WEB_NEIGHBORS": "1"}),
        ("workflows.cjs", {"MW_WEB_NEIGHBOR_STRUCTURE": "1"}),
        ("workflows.cjs", {"MW_WEB_CHECKLIST": "1"}),
        ("workflows.cjs", {"MW_WEB_QUESTIONS": "1"}),
        ("workflows.cjs", {"MW_WEB_GEOMETRY": "1"}),
        ("workflows.cjs", {"MW_WEB_GRID": "1"}),
        ("workflows.cjs", {"MW_WEB_GRID_IMPORT": "1"}),
        ("workflows.cjs", {"MW_WEB_KPOINTS": "1"}),
        ("workflows.cjs", {"MW_WEB_VOLUME": "1"}),
        ("workflows.cjs", {"MW_WEB_TRACE": "1"}),
        ("workflows.cjs", {"MW_WEB_TRACE_REVIEW": "1"}),
        ("workflows.cjs", {"MW_WEB_CITING": "1"}),
        ("workflows.cjs", {"MW_WEB_JOURNALS": "1"}),
        ("workflows.cjs", {"MW_WEB_STORED": "1"}),
        ("workflows.cjs", {"MW_WEB_READING": "1"}),
        ("workflows.cjs", {"MW_WEB_CONFORMER": "1"}),
        ("workflows.cjs", {"MW_WEB_G09": "1"}),
        ("workflows.cjs", {"MW_WEB_DIFFERENCE": "1"}),
    ]


def test_ci_browser_requires_companion_source(tmp_path, monkeypatch):
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    target = tmp_path / "MolWeave-0.5.0-111111111111-linux-x86_64.zip"
    with pytest.raises(ValueError, match="配套源码包"):
        xtb.check_browser_inputs(tmp_path, target, "1" * 40, "linux-x86_64", [])


@pytest.mark.parametrize(
    "script_name",
    [
        "web/tests/advanced.cjs",
        "web/tests/distance.cjs",
        "web/tests/alpb.cjs",
        "web/tests/openalex.cjs",
        "web/tests/trajectory.cjs",
        "web/tests/trajectory-batch.cjs",
        "web/tests/csl.cjs",
        "web/tests/journal.cjs",
        "web/tests/import-review.cjs",
        "web/tests/domestic-dates.cjs",
        "web/tests/lithium.cjs",
        "web/tests/li-cp.cjs",
        "web/tests/li-comparison.cjs",
        "web/tests/terms.cjs",
        "web/tests/neighbors.cjs",
        "web/tests/neighbor-structure.cjs",
        "web/tests/checklist.cjs",
        "web/tests/questions.cjs",
        "web/tests/geometry-view.cjs",
        "web/tests/grid.cjs",
        "web/tests/grid-import.cjs",
        "web/tests/kpoints.cjs",
        "web/tests/volume.cjs",
        "web/tests/trace.cjs",
        "web/tests/trace-review.cjs",
        "web/tests/citing.cjs",
        "web/tests/journals.cjs",
        "web/tests/stored.cjs",
        "web/tests/reading.cjs",
        "web/tests/conformer-pbe0.cjs",
        "web/tests/conformer-g09.cjs",
        "web/tests/difference.cjs",
        "web/tests/difference-line.cjs",
        "tests/solid/grid_fixture.py",
        "tests/solid/kpoint_fixture.py",
        "tests/solid/volume_fixture.py",
        "tests/compute/g09_synthetic.py",
    ],
)
@pytest.mark.parametrize(
    "change", ["none", "commit", "application", "citation", "script", "missing", "sidecar"]
)
def test_browser_rejects_mixed_snapshots(tmp_path, monkeypatch, change, script_name):
    from zipfile import ZipFile

    app = tmp_path / "MolWeave"
    script = app / script_name
    script.parent.mkdir(parents=True)
    script.write_bytes(b"published test fixture")
    native = {"web/assets/app.js": sha256(b"app").hexdigest()}
    if change == "citation":
        native["CITATION.cff"] = sha256(b"citation").hexdigest()
    (app / "MANIFEST.json").write_bytes(xtb.bundle.encoded(native))
    manifest = {**native, script_name: xtb.bundle.inputs.digest(script)}
    commit = "1" * 40
    source = tmp_path / "MolWeave-0.5.0-111111111111-source.zip"
    target = tmp_path / "MolWeave-0.5.0-111111111111-linux-x86_64.zip"
    if change == "application":
        manifest["web/assets/app.js"] = sha256(b"new app").hexdigest()
    if change == "citation":
        del manifest["CITATION.cff"]
    if change == "script":
        script.write_bytes(b"later checkout")
    if change == "missing":
        del manifest[script_name]
    with ZipFile(source, "x") as archive:
        archive.writestr("MolWeave/MANIFEST.json", xtb.bundle.encoded(manifest))
    digest = "0" * 64 if change == "sidecar" else xtb.bundle.inputs.digest(source)
    source.with_suffix(".zip.sha256").write_bytes(f"{digest}  {source.name}\n".encode())
    meta = {"commit": "2" * 40 if change == "commit" else commit, "target": "source"}
    monkeypatch.setattr(xtb.bundle, "verify", lambda path: meta)
    if change == "none":
        xtb.check_browser_inputs(app, target, commit, "linux-x86_64", [script])
    else:
        with pytest.raises(ValueError):
            xtb.check_browser_inputs(app, target, commit, "linux-x86_64", [script])
