"""Opt-in, disposable GFN2-xTB environment for an already verified native ZIP."""

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from zipfile import ZipFile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "release"))
sys.path.insert(0, str(HERE.parents[1] / "packaging"))
import bundle
import native
import release


def install(root, bundles, commit):
    """Use the shipping assistant itself, including both independent consent steps."""
    build = native.install(bundles, root, native.native_target(), commit)
    app = root / "MolWeave"
    command = ["cmd.exe", "/d", "/c", "Setup-xTB.cmd"] if os.name == "nt" else ["sh", "setup-xtb.sh"]

    def call(action, answer="", expect=0):
        result = subprocess.run(
            [*command, "--" + action],
            cwd=app,
            env=native.environment(root),
            input=answer.encode("utf-8"),
            stdout=subprocess.PIPE,
            timeout=720,
            check=False,
        )
        text = result.stdout.decode("utf-8").strip()
        if result.returncode != expect:
            raise RuntimeError(f"Setup {action} exited {result.returncode}: {text}")
        return text

    assert json.loads(call("status")) == {"enabled": False, "installed": False, "external": False}
    call("install", "NO\n", expect=2)
    assert not (app / ".molweave-xtb").exists()
    print(call("install", "INSTALL\n\n"), flush=True)
    assert json.loads(call("status")) == {"installed": True, "enabled": False, "external": False}
    call("python", expect=1)
    call("enable", "ENABLE\n")
    exe = Path(call("python"))
    assert exe.is_file() and exe.is_relative_to(app / ".molweave-xtb")
    call("install", "INSTALL\n")
    assert Path(call("python")) == exe
    call("disable", "DISABLE\n")
    call("python", expect=1)
    call("enable", "ENABLE\n")
    assert Path(call("python")) == exe
    if not build["version"].startswith(("0.1.", "0.2.", "0.3.")):
        # Only touch this job's disposable prefix. The launcher must still work offline.
        prefix = exe.parent if os.name == "nt" else exe.parent.parent
        lib = "Lib" if os.name == "nt" else "lib/python3.11"
        binding = prefix / lib / "site-packages/tblite/interface.py"
        saved = binding.with_suffix(".bak")
        binding.rename(saved)
        try:
            assert not json.loads(call("status"))["enabled"]
            call("python", expect=1)
            with native.service(root, "damaged-setup") as client:
                assert not client.state["capabilities"]["xtb"]["available"]
        finally:
            saved.rename(binding)
        assert Path(call("python")) == exe
        print("PASS: offline launcher ignored a damaged binding and recovered", flush=True)
    with native.service(root, "confirmed-setup") as client:
        assert client.state["capabilities"]["xtb"]["available"]
    print(
        "PASS: installed from verified downloads, explicitly enabled, reused, disabled and restarted",
        flush=True,
    )
    return exe


# Staged only inside the disposable browser check, never in a portable ZIP.
# site_grid_fixture -> kpoint_fixture -> grid_fixture (via runpy).
BROWSER_FIXTURES = (
    "tests/solid/crystal-a-pbe.txt",
    "tests/solid/grid_fixture.py",
    "tests/solid/kpoint_fixture.py",
    "tests/solid/site_grid_fixture.py",
    "tests/core/sibling_fixture.py",
    "tests/core/reference_day_oracle.py",
    "tests/compute/xtb_thermo_fixture.py",
    "tests/compute/xtb_thermo_pair_fixture.py",
    "tests/compute/xtb_pbe0_fixture.py",
    "tests/solid/volume_fixture.py",
    "tests/compute/g09_synthetic.py",
    "tests/compute/li_basis_packet.py",
    "tests/compute/metal_fixture.py",
    "tests/compute/evidence/li-basis-water.json",
)


def check_browser_inputs(app, path, commit, target, fixtures):
    """Reject a stale checkout or mismatched source ZIP before executing browser scripts."""
    source = path.with_name(path.name.removesuffix(f"-{target}.zip") + "-source.zip")
    if not source.exists():
        # Standalone local portable checks remain possible. Linux CI builds both ZIPs.
        if os.environ.get("GITHUB_ACTIONS") == "true":
            raise ValueError("浏览器验收任务缺少本次构建的配套源码包")
        return
    bundle.check_digest(source)
    meta = bundle.verify(source)
    if meta["commit"] != commit or meta["target"] != "source":
        raise ValueError("浏览器测试的源码包与目标提交不一致")
    with ZipFile(source) as archive:
        manifest = json.loads(archive.read("MolWeave/MANIFEST.json"))
    native_files = json.loads((app / "MANIFEST.json").read_bytes())
    for name in manifest.keys() | native_files.keys():
        if bundle.selected(name) and manifest.get(name) != native_files.get(name):
            raise ValueError(f"源码包与实测包应用文件不同 {name}")
    expected = {
        name
        for name in manifest
        if name.startswith("web/tests/") and name.endswith((".cjs", "/offline_service.py"))
    }
    expected.update(set(BROWSER_FIXTURES) & manifest.keys())
    missing = expected - {f.relative_to(app).as_posix() for f in fixtures}
    if missing:
        raise ValueError(f"浏览器测试文件未备齐 {sorted(missing)}")
    for fixture in fixtures:
        name = fixture.relative_to(app).as_posix()
        if bundle.inputs.digest(fixture) != manifest.get(name):
            raise ValueError(f"浏览器测试脚本或数据与源码包不同 {name}")


def stage_browser_inputs(app, bundles, commit, target):
    """Stage and verify the companion sources before running even the first browser."""
    tests = app / "web/tests"
    tests.mkdir(parents=True)
    for name in BROWSER_FIXTURES:
        src = HERE.parents[1] / name
        if src.is_symlink() or not src.is_file():
            raise ValueError(f"无效的浏览器测试数据 {name}")
        (app / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, app / name)
    scripts = HERE.parents[1] / "web/tests"
    # workflows.cjs loads some modules only after multiple browser sessions.
    # Stage the entire suite and verify it against the matching source build.
    for script in [scripts / "offline_service.py", *sorted(scripts.glob("*.cjs"))]:
        if script.is_symlink() or not script.is_file():
            raise ValueError(f"无效的浏览器测试文件 {script.name}")
        shutil.copyfile(script, tests / script.name)
    check_browser_inputs(
        app, bundles, commit, target, [*(app / f for f in BROWSER_FIXTURES), *tests.iterdir()]
    )
    return tests


def site_grid_browser(target, flags):
    """Only the CI directory picker needs Playwright's locked headless shell."""
    if (
        target != "linux-x86_64"
        or flags != {"MW_WEB_SITE_GRID": "1"}
        or os.environ.get("GITHUB_ACTIONS") != "true"
        or "MW_CI_SITE_GRID_SHELL" not in os.environ
    ):
        return {}
    folder = Path(os.environ["MW_CI_SITE_GRID_SHELL"])
    if not folder.is_absolute() or not folder.is_dir():
        raise ValueError("目录上传测试需要已安装的 Chromium Headless Shell 绝对目录")
    return {"MW_CHROMIUM_BUNDLED": "1", "PLAYWRIGHT_BROWSERS_PATH": str(folder)}


def browser_checks(root, bundles, commit, interpreter):
    """Use the ZIP's application, assets, dependencies and interpreter in a fresh profile."""
    root.mkdir()
    target = native.native_target()
    native.install(bundles, root, target, commit)
    app = root / "MolWeave"
    tests = stage_browser_inputs(app, bundles, commit, target)
    env = {
        "HOME": str(root),
        "TMPDIR": str(root),
        "PATH": os.environ["PATH"],
        "NODE_PATH": str(HERE / "node_modules"),
        "MW_WEB_PYTHON": str(app / "runtime/bin/python3.11"),
        "MW_WEB_XTB_PYTHON": str(interpreter),
        "LANG": "C.UTF-8",
    }
    # Each optional branch returns early. Keep the default and every branch independent.
    for script, options, flags in (
        ("referrer.cjs", ["chromium"], {"MW_WEB_FIXTURE": "1"}),
        ("browser.cjs", [], {}),
        ("workflows.cjs", ["chromium"], {}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_ADVANCED": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_FREQUENCIES": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_ISOTOPES": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_INFRARED": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_G09_MODES": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_G09_OPT": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_G09_PAIR": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_G09_THERMO": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_IR_COMPARE": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_TOOL_FINDER": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_REFINEMENT": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_DISTANCE": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_ALPB": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_SOLVENTS": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_OPENALEX": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_TRAJECTORY": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_TRAJECTORY_BATCH": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_CSL": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_JOURNAL": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_IMPORT_REVIEW": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_WOS_IMPORT": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_DATES": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_LITHIUM": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_LI_COMPARISON": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_TERMS": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_NEIGHBORS": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_NEIGHBOR_STRUCTURE": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_CHECKLIST": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_QUESTIONS": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_SEARCH_GUIDE": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_SEARCH_RETURNS": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_MERGED_LIBRARY": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_EVIDENCE_MATRIX": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_PERIODIC_RDF": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_LAMMPS_DUMP": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_RDF_NEIGHBORS": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_FRONTIER": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_ESP": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_XRD": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_METHOD_READER": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_RESEARCH_DOC": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_RANK_PREVIEW": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_GEOMETRY": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_GRID": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_GRID_IMPORT": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_KPOINTS": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_VOLUME": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_TRACE": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_TRACE_REVIEW": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_CITING": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_JOURNALS": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_FAVORITES": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_SOURCE_RECOVERY": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_MOLFILE": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_SDF_GROUP": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_FRAME_PROJECT": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_FRAME_ENERGY": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_FRAME_GEOMETRY": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_PERIODIC_NEIGHBORS": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_FORCE_VIEW": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_TORSION": "1", "MW_WEB_TORSION_POINT": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_STORED": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_READING": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_CONFORMER": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_G09": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_DIFFERENCE": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_LAMMPS_MSD": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_G09_COMBINED": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_G09_INPUT": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_STUDY_ROUTES": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_REPORT_CHECK": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_MRC_HANDOFF": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_MRC_VIEW": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_SEARCH_SUMMARY": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_SCREENING_DECISIONS": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_SCREENING_LIBRARY": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_SCREENING_RECEIVE": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_LI_BASIS": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_LI_RECEIVE": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_LI_PAIR": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_PUBCHEM": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_ASSEMBLY": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_NEUTRAL_CP": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_FIRST_PROJECT": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_SURFACE_PLAN": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_BYLINE_REVIEW": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_CHEMICAL_HITS": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_SITE_ENERGY": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_SITE_RECEIVE": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_SITE_METHODS": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_DOI_FINDER": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_SITE_GRID": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_SITE_GRID_RUN": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_DOI_FILE": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_PREVIEW_LEAVE": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_SITE_GRID_COMPARE": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_COMPLETE_MODEL": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_FOCUS_SCREEN": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_SIBLING_ENERGY": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_SIBLING_AXIS": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_METAL_STATES": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_METAL_PAIR": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_METAL_COMPARE": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_JOURNAL_RETRY": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_REFERENCE_DAY": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_XTB_THERMO": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_XTB_PAIR": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_XTB_REFINEMENT": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_EUROPE_DOI": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_BIB_RETURN": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_BIB_FILES": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_PATH_SEED": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_PATH_NEB": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_PATH_CURVATURE": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_PATH_BUDGET": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_PATH_DESCENT": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_PATH_REPLAY": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_PATH_MINIMA": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_END_REPLAY": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_PATH_EXCHANGE": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_PATH_PBE0": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_PATH_G09": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_PATH_MATCH": "1"}),
        ("workflows.cjs", ["chromium"], {"MW_WEB_REFERENCE_UPDATES": "1"}),
    ):
        subprocess.run(
            ["node", tests / script, *options],
            env=env | flags | site_grid_browser(target, flags),
            cwd=app,
            check=True,
            timeout=360,
        )


def exercise(path, commit, ui):
    with tempfile.TemporaryDirectory(prefix="mw 安装 ") as tmp:
        interpreter = install(Path(tmp).resolve(), path, commit)
        subprocess.run(
            [
                sys.executable,
                "-I",
                "-B",
                Path(native.__file__),
                path,
                "--commit",
                commit,
                "--xtb-python",
                interpreter,
            ],
            check=True,
            timeout=600,
        )
        if ui:
            browser_checks(Path(tmp).resolve() / "ui", path, commit, interpreter)


def run(bundles, commit, *, ui=False, receipts=None):
    if not __debug__:
        raise RuntimeError("Native verification requires Python assertions")
    target = native.native_target()
    if bundles.is_dir():
        matches = list(bundles.glob(f"MolWeave-*-{target}.zip"))
        if len(matches) != 1:
            raise ValueError(f"Expected one {target} ZIP, found {len(matches)}")
        bundles = matches[0]
    digest = bundle.check_digest(bundles)
    exercise(bundles, commit, ui)
    if bundle.check_digest(bundles) != digest:
        raise ValueError("ZIP changed during native verification")
    if receipts is not None:
        receipts.mkdir(parents=True, exist_ok=True)
        with (receipts / f"{target}.json").open("xb") as out:
            out.write(release.receipt(commit, target, bundles.name, digest))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bundles", type=Path)
    parser.add_argument("--commit", required=True)
    parser.add_argument("--ui", action="store_true", help="Also run the packaged UI in headless Chrome")
    parser.add_argument("--receipt", type=Path, help="Write a native test receipt here after success")
    args = parser.parse_args()
    run(args.bundles, args.commit, ui=args.ui, receipts=args.receipt)
