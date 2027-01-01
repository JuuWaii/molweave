"""Offline fixtures for the link between native runs and the collected ZIPs."""

import json
import re
import runpy
import sys
from hashlib import sha256
from pathlib import Path

import pytest

from molweave import __version__

sys.path.insert(0, str(Path(__file__).resolve().parent))
import xtb


def fixture_zip(folder, target, body=b"fixture", *, version="0.4.0"):
    name = f"MolWeave-{version}-{'1' * 12}-{target}.zip"
    path = folder / name
    path.write_bytes(body)
    digest = sha256(body).hexdigest()
    path.with_suffix(".zip.sha256").write_bytes(f"{digest}  {name}\n".encode())
    return {"name": name, "target": target, "sha256": digest}


@pytest.mark.parametrize(
    "version",
    [
        "0.4.0",
        "0.100.0",
        "0.101.0",
        "0.102.0",
        "0.103.0",
        "0.104.0",
        "0.105.0",
        "0.106.0",
        "0.107.0",
        "0.108.0",
        "0.109.0",
        "0.110.0",
        "0.111.0",
        "0.112.0",
        "0.113.0",
        "0.114.0",
        "0.115.0",
        "0.116.0",
        "0.117.0",
        "0.118.0",
        "0.119.0",
        "0.120.0",
        "0.121.0",
        "0.122.0",
        "0.123.0",
        "0.124.0",
        "0.125.0",
        "0.126.0",
        "0.127.0",
        "0.128.0",
        "0.129.0",
        __version__,
    ],
)
def test_match_all_targets_and_reject_stale_receipts(tmp_path, monkeypatch, version):
    commit = "1" * 40
    folder = tmp_path / "原生 实测"
    assets = []
    exercised = []
    monkeypatch.setattr(xtb, "exercise", lambda *args: exercised.append(args))
    for target in xtb.bundle.TARGETS:
        row = fixture_zip(tmp_path, target, target.encode(), version=version)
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


def test_site_grid_shell_needs_the_explicit_linux_ci_step(tmp_path, monkeypatch):
    flags = {"MW_WEB_SITE_GRID": "1"}
    get = xtb.site_grid_browser
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.setenv("MW_CHROMIUM_BUNDLED", "1")
    monkeypatch.setenv("PLAYWRIGHT_BROWSERS_PATH", str(tmp_path))
    monkeypatch.delenv("MW_CI_SITE_GRID_SHELL", raising=False)
    assert get("linux-x86_64", flags) == {}
    for bad in ("", "relative", str(tmp_path / "missing")):
        monkeypatch.setenv("MW_CI_SITE_GRID_SHELL", bad)
        with pytest.raises(ValueError, match="绝对目录"):
            get("linux-x86_64", flags)
    monkeypatch.setenv("MW_CI_SITE_GRID_SHELL", str(tmp_path))
    for target in ("linux-arm64", "macos-arm64", "windows-x64"):
        assert get(target, flags) == {}
    for other in ({}, {"MW_WEB_SITE_GRID": "0"}, {**flags, "MW_WEB_SITE_GRID_RUN": "1"}):
        assert get("linux-x86_64", other) == {}
    monkeypatch.delenv("GITHUB_ACTIONS")
    assert get("linux-x86_64", flags) == {}


def test_only_site_grid_child_gets_shell_and_failure_stops_checks(tmp_path, monkeypatch):
    directory = tmp_path / "带 空格"
    directory.mkdir()
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.setenv("MW_CI_SITE_GRID_SHELL", str(directory))
    monkeypatch.setenv("MW_CHROMIUM_BUNDLED", "ambient")
    monkeypatch.setenv("PLAYWRIGHT_BROWSERS_PATH", "ambient")
    monkeypatch.setattr(xtb.native, "native_target", lambda: "linux-x86_64")
    monkeypatch.setattr(xtb.native, "install", lambda *args: None)
    monkeypatch.setattr(xtb, "stage_browser_inputs", lambda *args: tmp_path)
    calls = []

    def inspect(command, *, env, cwd, check, timeout):
        calls.append(env)
        assert check and timeout == 360
        if "MW_WEB_SITE_GRID" in env:
            assert command == ["node", tmp_path / "workflows.cjs", "chromium"]
            assert env["MW_CHROMIUM_BUNDLED"] == "1"
            assert env["PLAYWRIGHT_BROWSERS_PATH"] == str(directory)
            if stop:
                raise xtb.subprocess.CalledProcessError(1, command)
        else:
            assert "MW_CHROMIUM_BUNDLED" not in env and "PLAYWRIGHT_BROWSERS_PATH" not in env

    monkeypatch.setattr(xtb.subprocess, "run", inspect)
    stop = False
    xtb.browser_checks(tmp_path / "ok", tmp_path, "1" * 40, tmp_path / "python")
    assert len(calls) == 127 and [i for i, e in enumerate(calls, 1) if "MW_WEB_SITE_GRID" in e] == [95]
    calls.clear()
    stop = True
    with pytest.raises(xtb.subprocess.CalledProcessError):
        xtb.browser_checks(tmp_path / "fail", tmp_path, "1" * 40, tmp_path / "python")
    assert len(calls) == 95


def test_browser_checks_keep_each_packaged_workflow_independent(tmp_path, monkeypatch):
    calls = []
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.setattr(xtb.native, "native_target", lambda: "linux-x86_64")
    monkeypatch.setattr(xtb.native, "install", lambda *args: None)

    def capture(command, *, env, cwd, check, timeout):
        assert check and timeout == 360 and command[1].is_file()
        assert "MW_CHROMIUM_BUNDLED" not in env and "PLAYWRIGHT_BROWSERS_PATH" not in env
        assert (cwd / "web/tests/offline_service.py").is_file()
        assert (cwd / "tests/solid/grid_fixture.py").is_file()
        assert (cwd / "tests/solid/kpoint_fixture.py").is_file()
        assert (cwd / "tests/solid/site_grid_fixture.py").is_file()
        assert (cwd / "tests/core/sibling_fixture.py").is_file()
        assert (cwd / "tests/core/reference_day_oracle.py").is_file()
        assert (cwd / "tests/compute/xtb_thermo_fixture.py").is_file()
        assert (cwd / "tests/compute/xtb_thermo_pair_fixture.py").is_file()
        assert (cwd / "tests/compute/xtb_pbe0_fixture.py").is_file()
        assert (cwd / "tests/solid/volume_fixture.py").is_file()
        assert (cwd / "tests/compute/g09_synthetic.py").is_file()
        for name in ("li_basis_packet.py", "metal_fixture.py", "evidence/li-basis-water.json"):
            path = Path("tests/compute") / name
            assert (cwd / path).read_bytes() == (xtb.HERE.parents[1] / path).read_bytes()
        assert env["MW_WEB_XTB_PYTHON"] == str(tmp_path / "interpreter")
        flags = (
            "MW_WEB_FIXTURE",
            "MW_WEB_ADVANCED",
            "MW_WEB_FREQUENCIES",
            "MW_WEB_ISOTOPES",
            "MW_WEB_INFRARED",
            "MW_WEB_G09_MODES",
            "MW_WEB_G09_OPT",
            "MW_WEB_G09_PAIR",
            "MW_WEB_G09_THERMO",
            "MW_WEB_IR_COMPARE",
            "MW_WEB_TOOL_FINDER",
            "MW_WEB_REFINEMENT",
            "MW_WEB_DISTANCE",
            "MW_WEB_ALPB",
            "MW_WEB_SOLVENTS",
            "MW_WEB_OPENALEX",
            "MW_WEB_TRAJECTORY",
            "MW_WEB_TRAJECTORY_BATCH",
            "MW_WEB_CSL",
            "MW_WEB_JOURNAL",
            "MW_WEB_IMPORT_REVIEW",
            "MW_WEB_WOS_IMPORT",
            "MW_WEB_DATES",
            "MW_WEB_LITHIUM",
            "MW_WEB_LI_COMPARISON",
            "MW_WEB_TERMS",
            "MW_WEB_NEIGHBORS",
            "MW_WEB_NEIGHBOR_STRUCTURE",
            "MW_WEB_CHECKLIST",
            "MW_WEB_QUESTIONS",
            "MW_WEB_SEARCH_GUIDE",
            "MW_WEB_SEARCH_RETURNS",
            "MW_WEB_MERGED_LIBRARY",
            "MW_WEB_EVIDENCE_MATRIX",
            "MW_WEB_PERIODIC_RDF",
            "MW_WEB_LAMMPS_DUMP",
            "MW_WEB_RDF_NEIGHBORS",
            "MW_WEB_FRONTIER",
            "MW_WEB_ESP",
            "MW_WEB_XRD",
            "MW_WEB_METHOD_READER",
            "MW_WEB_RESEARCH_DOC",
            "MW_WEB_RANK_PREVIEW",
            "MW_WEB_GEOMETRY",
            "MW_WEB_GRID",
            "MW_WEB_GRID_IMPORT",
            "MW_WEB_KPOINTS",
            "MW_WEB_VOLUME",
            "MW_WEB_TRACE",
            "MW_WEB_TRACE_REVIEW",
            "MW_WEB_CITING",
            "MW_WEB_JOURNALS",
            "MW_WEB_FAVORITES",
            "MW_WEB_SOURCE_RECOVERY",
            "MW_WEB_MOLFILE",
            "MW_WEB_SDF_GROUP",
            "MW_WEB_FRAME_PROJECT",
            "MW_WEB_FRAME_ENERGY",
            "MW_WEB_FRAME_GEOMETRY",
            "MW_WEB_PERIODIC_NEIGHBORS",
            "MW_WEB_FORCE_VIEW",
            "MW_WEB_TORSION",
            "MW_WEB_TORSION_POINT",
            "MW_WEB_STORED",
            "MW_WEB_READING",
            "MW_WEB_CONFORMER",
            "MW_WEB_G09",
            "MW_WEB_DIFFERENCE",
            "MW_WEB_LAMMPS_MSD",
            "MW_WEB_G09_COMBINED",
            "MW_WEB_G09_INPUT",
            "MW_WEB_STUDY_ROUTES",
            "MW_WEB_REPORT_CHECK",
            "MW_WEB_MRC_HANDOFF",
            "MW_WEB_MRC_VIEW",
            "MW_WEB_SEARCH_SUMMARY",
            "MW_WEB_SCREENING_DECISIONS",
            "MW_WEB_SCREENING_LIBRARY",
            "MW_WEB_SCREENING_RECEIVE",
            "MW_WEB_LI_BASIS",
            "MW_WEB_LI_RECEIVE",
            "MW_WEB_LI_PAIR",
            "MW_WEB_PUBCHEM",
            "MW_WEB_ASSEMBLY",
            "MW_WEB_NEUTRAL_CP",
            "MW_WEB_FIRST_PROJECT",
            "MW_WEB_SURFACE_PLAN",
            "MW_WEB_BYLINE_REVIEW",
            "MW_WEB_CHEMICAL_HITS",
            "MW_WEB_SITE_ENERGY",
            "MW_WEB_SITE_RECEIVE",
            "MW_WEB_SITE_METHODS",
            "MW_WEB_DOI_FINDER",
            "MW_WEB_SITE_GRID",
            "MW_WEB_SITE_GRID_RUN",
            "MW_WEB_DOI_FILE",
            "MW_WEB_PREVIEW_LEAVE",
            "MW_WEB_SITE_GRID_COMPARE",
            "MW_WEB_COMPLETE_MODEL",
            "MW_WEB_FOCUS_SCREEN",
            "MW_WEB_SIBLING_ENERGY",
            "MW_WEB_SIBLING_AXIS",
            "MW_WEB_METAL_STATES",
            "MW_WEB_METAL_PAIR",
            "MW_WEB_METAL_COMPARE",
            "MW_WEB_JOURNAL_RETRY",
            "MW_WEB_REFERENCE_DAY",
            "MW_WEB_XTB_THERMO",
            "MW_WEB_XTB_PAIR",
            "MW_WEB_XTB_REFINEMENT",
            "MW_WEB_EUROPE_DOI",
            "MW_WEB_BIB_RETURN",
            "MW_WEB_BIB_FILES",
            "MW_WEB_PATH_SEED",
            "MW_WEB_PATH_NEB",
            "MW_WEB_PATH_CURVATURE",
            "MW_WEB_PATH_BUDGET",
            "MW_WEB_PATH_DESCENT",
            "MW_WEB_PATH_REPLAY",
            "MW_WEB_PATH_MINIMA",
            "MW_WEB_END_REPLAY",
            "MW_WEB_PATH_EXCHANGE",
            "MW_WEB_PATH_PBE0",
            "MW_WEB_PATH_G09",
            "MW_WEB_PATH_MATCH",
            "MW_WEB_REFERENCE_UPDATES",
        )
        calls.append((command[1].name, {key: env[key] for key in flags if key in env}))

    monkeypatch.setattr(xtb.subprocess, "run", capture)
    xtb.browser_checks(tmp_path / "临时 UI", tmp_path, "1" * 40, tmp_path / "interpreter")
    staged = tmp_path / "临时 UI/MolWeave/web/tests"
    # All literal data paths used by delayed branches must exist before the
    # first browser runs, even when the source checkout is not on sys.path.
    root = staged.parents[1]
    for name in xtb.BROWSER_FIXTURES:
        assert not xtb.bundle.selected(name) and xtb.bundle.developer_file(name)
        assert (root / name).read_bytes() == (xtb.HERE.parents[1] / name).read_bytes()
    for script in staged.iterdir():
        for name in re.findall(
            r"""["'](tests/(?:solid|compute|core)/[a-zA-Z0-9_./-]+\.(?:py|txt|json))["']""",
            script.read_text("utf-8"),
        ):
            assert name in xtb.BROWSER_FIXTURES, (script.name, name)
    # Load both runpy dependencies from the staged tree, not the checkout.
    fixture = runpy.run_path(str(root / "tests/solid/site_grid_fixture.py"))
    assert callable(fixture["output"]) and callable(fixture["returned"])
    scripts = {p.name for p in staged.glob("*.cjs")}
    assert scripts == {p.name for p in (xtb.HERE.parents[1] / "web/tests").glob("*.cjs")}
    # Conditional imports such as journals → Crossref and torsion → point
    # may otherwise break only after the lengthy native checks have passed.
    for script in staged.glob("*.cjs"):
        imports = re.findall(r"""require\(["']\./([^"']+\.cjs)["']\)""", script.read_text("utf-8"))
        assert set(imports) <= scripts, script.name
    assert {
        "isotopes.cjs",
        "infrared.cjs",
        "g09-modes.cjs",
        "g09-opt.cjs",
        "g09-pair.cjs",
        "g09-thermo.cjs",
        "ir-compare.cjs",
        "finder.cjs",
        "merged-library.cjs",
        "evidence-matrix.cjs",
        "periodic-rdf.cjs",
        "lammps-dump.cjs",
        "lammps-msd.cjs",
        "g09-combined.cjs",
        "g09-input.cjs",
        "study-routes.cjs",
        "report-check.cjs",
        "mrc-handoff.cjs",
        "mrc-view.cjs",
        "search-summary.cjs",
        "screening-decisions.cjs",
        "screening-library.cjs",
        "screening-receive.cjs",
        "li-receive.cjs",
        "li-pair.cjs",
        "pubchem.cjs",
        "assembly.cjs",
        "neutral-cp.cjs",
        "first-project.cjs",
        "surface-plan.cjs",
        "byline-review.cjs",
        "chemical-hits.cjs",
        "site-energy.cjs",
        "site-receive.cjs",
        "site-methods.cjs",
        "doi-finder.cjs",
        "site-grid.cjs",
        "site-grid-run.cjs",
        "doi-file.cjs",
        "preview-leave.cjs",
        "site-grid-compare.cjs",
        "complete-model.cjs",
        "focus-screen.cjs",
        "sibling-energy.cjs",
        "sibling-geometry.cjs",
        "metal-spin.cjs",
        "metal-pair.cjs",
        "metal-compare.cjs",
        "journal-retry.cjs",
        "reference-day.cjs",
        "xtb-thermo.cjs",
        "xtb-pair.cjs",
        "xtb-pbe0.cjs",
        "europe-doi.cjs",
        "bib-return.cjs",
        "bib-files.cjs",
        "path-seed.cjs",
        "path-neb.cjs",
        "path-curvature.cjs",
        "path-budget.cjs",
        "path-descent.cjs",
        "path-replay.cjs",
        "path-minima.cjs",
        "end-replay.cjs",
        "path-exchange.cjs",
        "path-pbe0.cjs",
        "path-g09.cjs",
        "path-match.cjs",
        "reference-updates.cjs",
        "project-comparison.cjs",
        "file-tools.cjs",
        "rdf-neighbors.cjs",
        "frontier.cjs",
        "esp.cjs",
        "xrd.cjs",
        "research-doc.cjs",
        "journal-crossref.cjs",
        "journal-favorites.cjs",
        "search-source.cjs",
        "molfile.cjs",
        "sdf-group.cjs",
        "torsion.cjs",
        "torsion-point.cjs",
    } <= scripts
    assert calls == [
        ("referrer.cjs", {"MW_WEB_FIXTURE": "1"}),
        ("browser.cjs", {}),
        ("workflows.cjs", {}),
        ("workflows.cjs", {"MW_WEB_ADVANCED": "1"}),
        ("workflows.cjs", {"MW_WEB_FREQUENCIES": "1"}),
        ("workflows.cjs", {"MW_WEB_ISOTOPES": "1"}),
        ("workflows.cjs", {"MW_WEB_INFRARED": "1"}),
        ("workflows.cjs", {"MW_WEB_G09_MODES": "1"}),
        ("workflows.cjs", {"MW_WEB_G09_OPT": "1"}),
        ("workflows.cjs", {"MW_WEB_G09_PAIR": "1"}),
        ("workflows.cjs", {"MW_WEB_G09_THERMO": "1"}),
        ("workflows.cjs", {"MW_WEB_IR_COMPARE": "1"}),
        ("workflows.cjs", {"MW_WEB_TOOL_FINDER": "1"}),
        ("workflows.cjs", {"MW_WEB_REFINEMENT": "1"}),
        ("workflows.cjs", {"MW_WEB_DISTANCE": "1"}),
        ("workflows.cjs", {"MW_WEB_ALPB": "1"}),
        ("workflows.cjs", {"MW_WEB_SOLVENTS": "1"}),
        ("workflows.cjs", {"MW_WEB_OPENALEX": "1"}),
        ("workflows.cjs", {"MW_WEB_TRAJECTORY": "1"}),
        ("workflows.cjs", {"MW_WEB_TRAJECTORY_BATCH": "1"}),
        ("workflows.cjs", {"MW_WEB_CSL": "1"}),
        ("workflows.cjs", {"MW_WEB_JOURNAL": "1"}),
        ("workflows.cjs", {"MW_WEB_IMPORT_REVIEW": "1"}),
        ("workflows.cjs", {"MW_WEB_WOS_IMPORT": "1"}),
        ("workflows.cjs", {"MW_WEB_DATES": "1"}),
        ("workflows.cjs", {"MW_WEB_LITHIUM": "1"}),
        ("workflows.cjs", {"MW_WEB_LI_COMPARISON": "1"}),
        ("workflows.cjs", {"MW_WEB_TERMS": "1"}),
        ("workflows.cjs", {"MW_WEB_NEIGHBORS": "1"}),
        ("workflows.cjs", {"MW_WEB_NEIGHBOR_STRUCTURE": "1"}),
        ("workflows.cjs", {"MW_WEB_CHECKLIST": "1"}),
        ("workflows.cjs", {"MW_WEB_QUESTIONS": "1"}),
        ("workflows.cjs", {"MW_WEB_SEARCH_GUIDE": "1"}),
        ("workflows.cjs", {"MW_WEB_SEARCH_RETURNS": "1"}),
        ("workflows.cjs", {"MW_WEB_MERGED_LIBRARY": "1"}),
        ("workflows.cjs", {"MW_WEB_EVIDENCE_MATRIX": "1"}),
        ("workflows.cjs", {"MW_WEB_PERIODIC_RDF": "1"}),
        ("workflows.cjs", {"MW_WEB_LAMMPS_DUMP": "1"}),
        ("workflows.cjs", {"MW_WEB_RDF_NEIGHBORS": "1"}),
        ("workflows.cjs", {"MW_WEB_FRONTIER": "1"}),
        ("workflows.cjs", {"MW_WEB_ESP": "1"}),
        ("workflows.cjs", {"MW_WEB_XRD": "1"}),
        ("workflows.cjs", {"MW_WEB_METHOD_READER": "1"}),
        ("workflows.cjs", {"MW_WEB_RESEARCH_DOC": "1"}),
        ("workflows.cjs", {"MW_WEB_RANK_PREVIEW": "1"}),
        ("workflows.cjs", {"MW_WEB_GEOMETRY": "1"}),
        ("workflows.cjs", {"MW_WEB_GRID": "1"}),
        ("workflows.cjs", {"MW_WEB_GRID_IMPORT": "1"}),
        ("workflows.cjs", {"MW_WEB_KPOINTS": "1"}),
        ("workflows.cjs", {"MW_WEB_VOLUME": "1"}),
        ("workflows.cjs", {"MW_WEB_TRACE": "1"}),
        ("workflows.cjs", {"MW_WEB_TRACE_REVIEW": "1"}),
        ("workflows.cjs", {"MW_WEB_CITING": "1"}),
        ("workflows.cjs", {"MW_WEB_JOURNALS": "1"}),
        ("workflows.cjs", {"MW_WEB_FAVORITES": "1"}),
        ("workflows.cjs", {"MW_WEB_SOURCE_RECOVERY": "1"}),
        ("workflows.cjs", {"MW_WEB_MOLFILE": "1"}),
        ("workflows.cjs", {"MW_WEB_SDF_GROUP": "1"}),
        ("workflows.cjs", {"MW_WEB_FRAME_PROJECT": "1"}),
        ("workflows.cjs", {"MW_WEB_FRAME_ENERGY": "1"}),
        ("workflows.cjs", {"MW_WEB_FRAME_GEOMETRY": "1"}),
        ("workflows.cjs", {"MW_WEB_PERIODIC_NEIGHBORS": "1"}),
        ("workflows.cjs", {"MW_WEB_FORCE_VIEW": "1"}),
        ("workflows.cjs", {"MW_WEB_TORSION": "1", "MW_WEB_TORSION_POINT": "1"}),
        ("workflows.cjs", {"MW_WEB_STORED": "1"}),
        ("workflows.cjs", {"MW_WEB_READING": "1"}),
        ("workflows.cjs", {"MW_WEB_CONFORMER": "1"}),
        ("workflows.cjs", {"MW_WEB_G09": "1"}),
        ("workflows.cjs", {"MW_WEB_DIFFERENCE": "1"}),
        ("workflows.cjs", {"MW_WEB_LAMMPS_MSD": "1"}),
        ("workflows.cjs", {"MW_WEB_G09_COMBINED": "1"}),
        ("workflows.cjs", {"MW_WEB_G09_INPUT": "1"}),
        ("workflows.cjs", {"MW_WEB_STUDY_ROUTES": "1"}),
        ("workflows.cjs", {"MW_WEB_REPORT_CHECK": "1"}),
        ("workflows.cjs", {"MW_WEB_MRC_HANDOFF": "1"}),
        ("workflows.cjs", {"MW_WEB_MRC_VIEW": "1"}),
        ("workflows.cjs", {"MW_WEB_SEARCH_SUMMARY": "1"}),
        ("workflows.cjs", {"MW_WEB_SCREENING_DECISIONS": "1"}),
        ("workflows.cjs", {"MW_WEB_SCREENING_LIBRARY": "1"}),
        ("workflows.cjs", {"MW_WEB_SCREENING_RECEIVE": "1"}),
        ("workflows.cjs", {"MW_WEB_LI_BASIS": "1"}),
        ("workflows.cjs", {"MW_WEB_LI_RECEIVE": "1"}),
        ("workflows.cjs", {"MW_WEB_LI_PAIR": "1"}),
        ("workflows.cjs", {"MW_WEB_PUBCHEM": "1"}),
        ("workflows.cjs", {"MW_WEB_ASSEMBLY": "1"}),
        ("workflows.cjs", {"MW_WEB_NEUTRAL_CP": "1"}),
        ("workflows.cjs", {"MW_WEB_FIRST_PROJECT": "1"}),
        ("workflows.cjs", {"MW_WEB_SURFACE_PLAN": "1"}),
        ("workflows.cjs", {"MW_WEB_BYLINE_REVIEW": "1"}),
        ("workflows.cjs", {"MW_WEB_CHEMICAL_HITS": "1"}),
        ("workflows.cjs", {"MW_WEB_SITE_ENERGY": "1"}),
        ("workflows.cjs", {"MW_WEB_SITE_RECEIVE": "1"}),
        ("workflows.cjs", {"MW_WEB_SITE_METHODS": "1"}),
        ("workflows.cjs", {"MW_WEB_DOI_FINDER": "1"}),
        ("workflows.cjs", {"MW_WEB_SITE_GRID": "1"}),
        ("workflows.cjs", {"MW_WEB_SITE_GRID_RUN": "1"}),
        ("workflows.cjs", {"MW_WEB_DOI_FILE": "1"}),
        ("workflows.cjs", {"MW_WEB_PREVIEW_LEAVE": "1"}),
        ("workflows.cjs", {"MW_WEB_SITE_GRID_COMPARE": "1"}),
        ("workflows.cjs", {"MW_WEB_COMPLETE_MODEL": "1"}),
        ("workflows.cjs", {"MW_WEB_FOCUS_SCREEN": "1"}),
        ("workflows.cjs", {"MW_WEB_SIBLING_ENERGY": "1"}),
        ("workflows.cjs", {"MW_WEB_SIBLING_AXIS": "1"}),
        ("workflows.cjs", {"MW_WEB_METAL_STATES": "1"}),
        ("workflows.cjs", {"MW_WEB_METAL_PAIR": "1"}),
        ("workflows.cjs", {"MW_WEB_METAL_COMPARE": "1"}),
        ("workflows.cjs", {"MW_WEB_JOURNAL_RETRY": "1"}),
        ("workflows.cjs", {"MW_WEB_REFERENCE_DAY": "1"}),
        ("workflows.cjs", {"MW_WEB_XTB_THERMO": "1"}),
        ("workflows.cjs", {"MW_WEB_XTB_PAIR": "1"}),
        ("workflows.cjs", {"MW_WEB_XTB_REFINEMENT": "1"}),
        ("workflows.cjs", {"MW_WEB_EUROPE_DOI": "1"}),
        ("workflows.cjs", {"MW_WEB_BIB_RETURN": "1"}),
        ("workflows.cjs", {"MW_WEB_BIB_FILES": "1"}),
        ("workflows.cjs", {"MW_WEB_PATH_SEED": "1"}),
        ("workflows.cjs", {"MW_WEB_PATH_NEB": "1"}),
        ("workflows.cjs", {"MW_WEB_PATH_CURVATURE": "1"}),
        ("workflows.cjs", {"MW_WEB_PATH_BUDGET": "1"}),
        ("workflows.cjs", {"MW_WEB_PATH_DESCENT": "1"}),
        ("workflows.cjs", {"MW_WEB_PATH_REPLAY": "1"}),
        ("workflows.cjs", {"MW_WEB_PATH_MINIMA": "1"}),
        ("workflows.cjs", {"MW_WEB_END_REPLAY": "1"}),
        ("workflows.cjs", {"MW_WEB_PATH_EXCHANGE": "1"}),
        ("workflows.cjs", {"MW_WEB_PATH_PBE0": "1"}),
        ("workflows.cjs", {"MW_WEB_PATH_G09": "1"}),
        ("workflows.cjs", {"MW_WEB_PATH_MATCH": "1"}),
        ("workflows.cjs", {"MW_WEB_REFERENCE_UPDATES": "1"}),
    ]


def test_ci_browser_requires_companion_source(tmp_path, monkeypatch):
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    target = tmp_path / "MolWeave-0.5.0-111111111111-linux-x86_64.zip"
    with pytest.raises(ValueError, match="配套源码包"):
        xtb.check_browser_inputs(tmp_path, target, "1" * 40, "linux-x86_64", [])


@pytest.mark.parametrize(
    "script_name",
    [
        *sorted("web/tests/" + p.name for p in (xtb.HERE.parents[1] / "web/tests").glob("*.cjs")),
        "web/tests/offline_service.py",
        *xtb.BROWSER_FIXTURES,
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
        with pytest.raises(ValueError, match="浏览器测试文件未备齐"):
            xtb.check_browser_inputs(app, target, commit, "linux-x86_64", [])
    else:
        with pytest.raises(ValueError):
            xtb.check_browser_inputs(app, target, commit, "linux-x86_64", [script])
