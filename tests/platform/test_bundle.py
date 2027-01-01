"""Offline packaging tests. No downloads, git writes or simulation programs."""

import copy
import hashlib
import io
import json
import re
import subprocess
import sys
from pathlib import Path
from zipfile import ZipFile

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "packaging"))
import bundle


@pytest.fixture
def app():
    files = dict.fromkeys(bundle.REQUIRED, b"# fixture")
    files["molweave/__init__.py"] = b'__version__ = "0.0.0-test"'
    citation = (ROOT / "CITATION.cff").read_bytes()
    files["CITATION.cff"] = re.sub(rb'(?m)^version: "[^"]+"', b'version: "0.0.0-test"', citation)
    files["LICENSE"] = files["NOTICE"] = f"{bundle.LICENSE_ID} {bundle.PROJECT_URL}".encode()
    files.update(dict.fromkeys(bundle.ROOT_READMES, files["NOTICE"]))
    files["requirements.txt"] = (ROOT / "requirements.txt").read_bytes()
    files["web/index.html"] = b'<script src="/assets/app.js"></script>'
    files[bundle.CATALOG] = (ROOT / bundle.CATALOG).read_bytes()
    return files


@pytest.mark.parametrize("target", bundle.inputs.TARGETS)
def test_pins(target):
    data = bundle.inputs.LOCK
    config = data["targets"][target]
    assert config["runtime"].startswith("cpython-3.11.")
    for name in (*bundle.inputs.needed(target), *config["3.12"]):
        item = data["files"][name]
        assert re.fullmatch("[a-f0-9]{64}", item["sha256"])
        assert item["url"].startswith(bundle.inputs.SITES)
        assert not re.search(r"(?i)pyscf|gaussian|pymol|vmd|cp2k|gemmi|pytest|ruff", name)
    for ver in ["3.11", "3.12"]:
        wheels = config[ver]
        assert all(w.endswith(".whl") for w in wheels)
        assert any(w.startswith("rdkit-") and "cp" + ver.replace(".", "") in w for w in wheels)
        assert {w.split("-")[0] for w in wheels} >= {
            "fastapi",
            "uvicorn",
            "numpy",
            "pillow",
            "pydantic_core",
        }


def test_corrupt_download_never_used(monkeypatch, tmp_path):
    monkeypatch.setattr(bundle.inputs, "CACHE", tmp_path)
    name = bundle.inputs.needed("windows-x64")[1]
    with pytest.raises(FileNotFoundError):
        bundle.inputs.check_input(name)
    (tmp_path / name).write_bytes(b"incomplete")
    with pytest.raises(ValueError, match="SHA-256"):
        bundle.inputs.check_input(name)


@pytest.mark.parametrize(
    "path",
    [
        "molweave/.env",
        "web/assets/.key",
        "molweave/literature/project.json",
        "web/assets/secret.pem",
        ".local/pack/cache/python.exe",
        "projects/user.py",
        "molweave/projects/__init__.py",
        "molweave/compute/g09.exe",
        "molweave/visual/pymol.exe",
        "molweave/solid/cp2k.psmp",
        "molweave/solid/cp2k.exe",
        "molweave/solid/cp2k",
        "web/node_modules/anything.js",
        "web/assets/project.json",
        "molweave/literature/rankings.csv",
        "molweave/visual/results.log",
    ],
)
def test_exclude_private_and_external_files(path):
    assert not bundle.selected(path)


@pytest.mark.parametrize(
    "path", ["../key", "a/../b", "/tmp/key", "C:/key", "b\\evil", "a//b", "NUL", "x:ads", "A. "]
)
def test_cross_platform_paths(path):
    with pytest.raises(ValueError):
        bundle.safe(path)


def test_reproducible_and_offline(app, tmp_path):
    a = tmp_path / "first.zip"
    b = tmp_path / "second.zip"
    for path in (a, b):
        bundle.write_zip(path, app, "source", "TEST")
        assert bundle.verify(path)["target"] == "source"
    assert bundle.inputs.digest(a) == bundle.inputs.digest(b)
    with ZipFile(a) as archive:
        assert archive.getinfo("MolWeave/start.sh").external_attr >> 16 & 0o111
        assert b"\r\n" in archive.read("MolWeave/Start-MolWeave.cmd")
        manifest = json.loads(archive.read("MolWeave/MANIFEST.json"))
        assert "molweave/solid/__init__.py" in manifest
        assert "install-online.sh" in manifest
        assert archive.read("MolWeave/CITATION.cff") == app["CITATION.cff"]
        assert manifest["web/index.html"] == hashlib.sha256(app["web/index.html"]).hexdigest()
        assert not any(n.startswith("runtime/") for n in manifest)
        archive.extractall(tmp_path)
    # Exercise the explicit refusal path. No PyPI access, virtual environment or app data.
    folder = tmp_path / "MolWeave"
    result = subprocess.run(
        [sys.executable, "-IB", "-X", "utf8", "install.py"],
        input=b"NO\n",
        cwd=folder,
        check=False,
        capture_output=True,
    )
    assert result.returncode != 0 and not (folder / ".venv").exists()


def test_foreign_zip_member_fails(app, tmp_path):
    path = tmp_path / "malformed.zip"
    bundle.write_zip(path, app, "source", "TEST")
    with ZipFile(path, "a") as archive:
        archive.writestr("MolWeave/../../invalid", b"x")
    with pytest.raises(ValueError, match="路径"):
        bundle.verify(path)


def test_bad_manifest_fails(app, tmp_path):
    path = tmp_path / "clean.zip"
    altered = tmp_path / "bad.zip"
    bundle.write_zip(path, app, "source", "TEST")
    with ZipFile(path) as original, ZipFile(altered, "w") as out:
        for info in original.infolist():
            data = original.read(info)
            out.writestr(info, b"# changed" if info.filename.endswith("/server.py") else data)
    with pytest.raises(ValueError, match="SHA-256"):
        bundle.verify(altered)


def test_wrong_citation_version_rejected_even_with_updated_manifest(app, tmp_path):
    path = tmp_path / "clean.zip"
    altered = tmp_path / "stale.zip"
    bundle.write_zip(path, app, "source", "TEST")
    old = app["CITATION.cff"].replace(b"0.0.0-test", b"0.7.0")
    with ZipFile(path) as original, ZipFile(altered, "w") as out:
        for info in original.infolist():
            data = original.read(info)
            if info.filename == "MolWeave/CITATION.cff":
                data = old
            if info.filename == "MolWeave/MANIFEST.json":
                manifest = json.loads(data)
                manifest["CITATION.cff"] = hashlib.sha256(old).hexdigest()
                data = bundle.encoded(manifest)
            out.writestr(info, data)
    with pytest.raises(ValueError, match="CITATION.cff"):
        bundle.verify(altered)


def test_ai_guide_in_preview_and_manual(monkeypatch):
    def list_docs(*args):
        assert args[0] == "ls-files"
        return b"\0".join(
            name.encode() for name in bundle.ROOT_READMES + bundle.GUIDE_IMAGES if name in args
        )

    monkeypatch.setattr(bundle, "git", list_docs)
    _, app = bundle.snapshot(preview=True)
    assert b"](README_AI.md)" in app["README.md"]
    for name in (*bundle.ROOT_READMES, *bundle.GUIDE_IMAGES):
        assert app[name] == (ROOT / name).read_bytes()


@pytest.mark.parametrize(
    ("entrance", "manual", "existing"),
    [("README.md", "MANUAL.md", 101), ("README_AI.md", "AI_MANUAL.md", 75)],
)
def test_original_chapter_bookmarks_link_to_the_same_manual_section(entrance, manual, existing):
    home = (ROOT / entrance).read_text(encoding="utf-8")
    chapters = bundle.guide_anchors((ROOT / manual).read_text(encoding="utf-8"))
    # The 0.89 home pages' other headings are native headings on the short pages.
    aliases = re.findall(r'<a name="([^"]+)"></a>\[[^]]+\]\(([^)]+)\)', home)
    assert len({anchor for anchor, _ in aliases}) == len(aliases) >= existing
    for anchor, target in aliases:
        assert anchor in chapters and target == f"{manual}#{anchor}"


def test_current_guides_resolve_with_only_portable_files():
    # Source archives also contain developer docs. Do not rely on them from
    # either user guide (including the guides in included subdirectories).
    required = set(bundle.REQUIRED)
    assert "contract.md" not in required
    data = io.BytesIO()
    with ZipFile(data, "w") as archive:
        for name in required:
            if Path(name).name in bundle.ROOT_READMES:
                assert bundle.selected(name)
                archive.writestr("MolWeave/" + name, (ROOT / name).read_bytes())
    with ZipFile(data) as archive:
        for target in bundle.inputs.TARGETS:
            files = required | {n for n, _, _ in bundle.launchers(target)}
            bundle.check_readme_links(archive, files)


def test_readme_links_use_this_zip_only(app, tmp_path):
    app["README.md"] += (
        b"\n## Here\n\n [guide](README_AI.md) [heading](#here) [upstream](https://example.invalid/)"
    )
    app["README_AI.md"] += b" [license](LICENSE) [manual](README.md)"
    app["molweave/compute/README.md"] = b"[notice](../../NOTICE) [data](../../tests/data%20set.py#x)"
    source = tmp_path / "with-docs.zip"
    bundle.write_zip(source, app, "source", "TEST", development={"tests/data set.py": b"# fixture"})
    assert bundle.verify(source)["target"] == "source"
    # The same path on disk or in another build cannot satisfy this ZIP's links.
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests/data set.py").write_bytes(b"# fixture")
    other = tmp_path / "missing-doc-target.zip"
    bundle.write_zip(other, app, "source", "TEST")
    with pytest.raises(ValueError, match="molweave/compute/README.md"):
        bundle.verify(other)
    app["README_AI.md"] += b" [missing](missing.md)"
    broken = tmp_path / "missing-guide-target.zip"
    bundle.write_zip(broken, app, "source", "TEST", development={"tests/data set.py": b"# fixture"})
    with pytest.raises(ValueError, match="README_AI.md"):
        bundle.verify(broken)


def test_archive_checks_local_heading_targets_instead_of_only_files(app, tmp_path):
    app["MANUAL.md"] += " \n## [从 XYZ 开始](README.md)\n```sh\n# Missing\n```\n".encode()
    app["README.md"] += ' [go](MANUAL.md#从-xyz-开始) <a name="old"></a>'.encode()
    app["AI_MANUAL.md"] += b" [old bookmark](README.md#old)"
    good = tmp_path / "guide.zip"
    bundle.write_zip(good, app, "source", "TEST")
    bundle.verify(good)
    app["AI_MANUAL.md"] += b" [typo](MANUAL.md#missing)"
    bad = tmp_path / "typo.zip"
    bundle.write_zip(bad, app, "source", "TEST")
    with pytest.raises(ValueError, match=r"章节 AI_MANUAL.md.*MANUAL.md#missing"):
        bundle.verify(bad)


def test_frontend_and_dependency_drift(app):
    for name, data in [
        ("web/index.html", b'<script src="https://cdn.example.invalid/app.js"></script>'),
        ("web/index.html", b'<link href="/assets/missing.css">'),
        ("web/assets/app.js", b'import { view } from "./missing.js"'),
        ("web/assets/app.js", b'import("https://cdn.example.invalid/code.js")'),
        ("web/assets/style.css", b'@import "https://cdn.example.invalid/font.css"'),
        ("requirements.txt", b"rdkit>=2024\n"),
        ("molweave/private.py", b"# -----BEGIN PRIVATE KEY-----"),
    ]:
        with pytest.raises(ValueError):
            bundle.validate_app({**app, name: data})
    del app["molweave/solid/__init__.py"]
    with pytest.raises(ValueError, match="solid"):
        bundle.validate_app(app)


@pytest.mark.parametrize(
    ("target", "path"),
    [
        ("linux-x86_64", "runtime/test.so"),
        ("linux-arm64", "runtime/bin/python3.11"),
        ("windows-x64", "runtime/python.exe"),
        ("windows-x64", "runtime/libs/test.pyd"),
        ("macos-arm64", "runtime/lib/test.dylib"),
    ],
)
def test_foreign_binary(target, path):
    with pytest.raises(ValueError):
        bundle.native(target, path, b"not a native binary")


def test_real_launchers():
    for target in bundle.inputs.TARGETS:
        files = {name: blob for name, blob, _ in bundle.launchers(target)}
        assert "start.py" in files
        assert "install.py" not in files
        for name, data in files.items():
            if name.endswith((".cmd", ".sh", ".command")):
                main = "xtb_setup.py" if name.lower().startswith("setup-xtb") else "start.py"
                assert f"-I -B -X utf8 {main}".encode() in data
                assert b"pip " not in data
                assert b"http" not in data


def test_current_frontend_is_local():
    paths = [
        ROOT / "web/index.html",
        ROOT / bundle.METHOD_READER,
        ROOT / bundle.IR_COMPARE,
        ROOT / bundle.TASK_FINDER,
        ROOT / bundle.STUDY_ROUTES,
        *(ROOT / "web/assets").rglob("*"),
    ]
    app = {p.relative_to(ROOT).as_posix(): p.read_bytes() for p in paths if p.is_file()}
    bundle.check_frontend(app)


def test_method_reader_has_one_local_mount_and_no_module_dependencies():
    assert bundle.selected(bundle.METHOD_READER)
    assert not bundle.selected("molweave/literature/other.mjs")
    assert bundle.developer_file("tests/literature/method_clues.test.mjs")
    app = {"web/assets/method-reader.js": b"import('/assets/method-clues.mjs')"}
    with pytest.raises(ValueError):
        bundle.check_frontend(app)
    app[bundle.METHOD_READER] = b"import('/assets/method-reader.js')"
    with pytest.raises(ValueError):
        bundle.check_frontend(app)


def test_task_finder_uses_a_local_only_module_and_scoped_guide_asset():
    assert bundle.selected(bundle.TASK_FINDER)
    assert not bundle.selected("molweave/other.mjs")
    assert all(bundle.selected(image) for image in bundle.GUIDE_IMAGES)
    assert not bundle.selected("docs/private.png")
    assert bundle.developer_file("tests/core/task_finder.test.mjs")
    app = {"web/assets/finder.js": b"import('/assets/task-finder.mjs')"}
    with pytest.raises(ValueError):
        bundle.check_frontend(app)
    app[bundle.TASK_FINDER] = (ROOT / bundle.TASK_FINDER).read_bytes()
    bundle.check_frontend(app)
    app[bundle.TASK_FINDER] += b"\nimport('/assets/finder.js')"
    with pytest.raises(ValueError):
        bundle.check_frontend(app)


def test_study_routes_require_both_local_assets():
    assert bundle.selected(bundle.STUDY_ROUTES)
    assert bundle.selected("web/assets/study-routes.js")
    app = {"web/assets/study-routes.js": b"import('/assets/study-routes.mjs')"}
    with pytest.raises(ValueError, match="study-routes"):
        bundle.check_frontend(app)
    app[bundle.STUDY_ROUTES] = (ROOT / bundle.STUDY_ROUTES).read_bytes()
    bundle.check_frontend(app)
    app[bundle.STUDY_ROUTES] += b"\nimport('/assets/task-finder.mjs')"
    with pytest.raises(ValueError, match="独立浏览器模块"):
        bundle.check_frontend(app)


def test_ir_curve_is_a_literal_local_module_with_no_dependencies():
    assert bundle.selected(bundle.IR_COMPARE)
    assert not bundle.selected("molweave/compute/private.mjs")
    assert bundle.developer_file("tests/compute/ir_compare.test.mjs")
    app = {"web/assets/ir-compare.js": b"import('/assets/ir-compare.mjs')"}
    with pytest.raises(ValueError):
        bundle.check_frontend(app)
    app[bundle.IR_COMPARE] = (ROOT / bundle.IR_COMPARE).read_bytes()
    bundle.check_frontend(app)
    app[bundle.IR_COMPARE] += b"\nimport('/assets/ir-compare.js')"
    with pytest.raises(ValueError):
        bundle.check_frontend(app)


def test_reject_unexpected_files_even_with_matching_manifest(app, tmp_path):
    path = tmp_path / "clean.zip"
    altered = tmp_path / "altered.zip"
    bundle.write_zip(path, app, "source", "TEST")
    with ZipFile(path) as original, ZipFile(altered, "w") as out:
        for info in original.infolist():
            data = original.read(info)
            if info.filename.endswith("/MANIFEST.json"):
                manifest = json.loads(data)
                manifest["private.env"] = hashlib.sha256(b"test").hexdigest()
                data = bundle.encoded(manifest)
            out.writestr(info, data)
        info = copy.copy(original.getinfo("MolWeave/BUILD.json"))
        info.filename = "MolWeave/private.env"
        out.writestr(info, b"test")
    with pytest.raises(ValueError, match="意外文件"):
        bundle.verify(altered)


def test_release_reads_committed_files_only(monkeypatch, tmp_path):
    here = tmp_path / "packaging"
    here.mkdir()
    (here / "launch").mkdir()
    (here / "bundle.py").write_bytes(b"original")
    (here / "lock.json").write_bytes(b"{}")
    monkeypatch.setattr(bundle.inputs, "HERE", here)
    monkeypatch.setattr(bundle.inputs, "ROOT", tmp_path)
    blobs = {"builder": b"original", "lock": b"{}", "app": b"committed"}
    (tmp_path / "web").mkdir()
    (tmp_path / "web/index.html").write_bytes(b"local change")

    def read_only_git(*args):
        if args == ("rev-parse", "--verify", "HEAD"):
            return b"fixture"
        if args == ("ls-tree", "-r", "-z", "fixture"):
            return (
                b"100644 blob builder\tpackaging/bundle.py\x00"
                b"100644 blob lock\tpackaging/lock.json\x00"
                b"100644 blob app\tweb/index.html\x00"
                b"100644 blob excluded\t.env\x00"
                b"100644 blob excluded\tmolweave/solid/cp2k.exe\x00"
            )
        assert args[:2] == ("cat-file", "blob")
        return blobs[args[-1]]

    monkeypatch.setattr(bundle, "git", read_only_git)
    assert bundle.snapshot() == ("fixture", {"web/index.html": b"committed"})
    (here / "bundle.py").write_bytes(b"modified")
    with pytest.raises(ValueError, match="HEAD"):
        bundle.snapshot()


@pytest.mark.parametrize(
    "name",
    [
        "molweave/ensemble/__init__.py",
        "molweave/ensemble/_sample.py",
        "molweave/ensemble/_trajectory.py",
        "molweave/ensemble/_measurements.py",
        "molweave/ensemble/_measurement_plots.py",
        "molweave/measurements.py",
        "molweave/trajectory_batch.py",
        "web/assets/geometry-series.js",
        "web/assets/trajectory.js",
        "web/assets/trajectory-batch.js",
        "web/assets/csl.js",
        "web/assets/journal.js",
        "web/assets/import-review.js",
        "web/assets/domestic-dates.js",
        "web/assets/lithium.js",
        "web/assets/li-cp.js",
        "web/assets/li-basis.js",
        "web/assets/li-receive.js",
        "web/assets/li-pair.js",
        "web/assets/li-comparison.js",
        "web/assets/terms.js",
        "web/assets/neighbors.js",
        "web/assets/neighbor-view.js",
        "web/assets/neighbor-figure.js",
        "web/assets/neighbor-structure.js",
        "web/assets/checklist.js",
        "web/assets/questions.js",
        "web/assets/surface-plan.js",
        "web/assets/byline-review.js",
        "web/assets/chemical-hits.js",
        "web/assets/site-energy.js",
        "web/assets/site-receive.js",
        "web/assets/site-methods.js",
        "web/assets/site-grid.js",
        "web/assets/site-grid-run.js",
        "web/assets/doi-finder.js",
        "web/assets/doi-file.js",
        "web/assets/preview-leave.js",
        "web/assets/site-grid-compare.js",
        "web/assets/complete-model.js",
        "web/assets/focus-screen.js",
        "web/assets/sibling-energy.js",
        "web/assets/sibling-geometry.js",
        "web/assets/metal-spin.js",
        "web/assets/metal-pair.js",
        "web/assets/metal-compare.js",
        "web/assets/journal-retry.js",
        "web/assets/doi-compare.js",
        "web/assets/bib-return.js",
        "web/assets/bib-files.js",
        "web/assets/path-seed.js",
        "web/assets/path-neb.js",
        "web/assets/path-curvature.js",
        "web/assets/path-descent.js",
        "web/assets/path-replay.js",
        "web/assets/end-replay.js",
        "web/assets/path-exchange.js",
        "web/assets/path-pbe0.js",
        "web/assets/path-pbe0-view.js",
        "web/assets/path-pbe0-data.js",
        "web/assets/path-energy.js",
        "web/assets/path-g09.js",
        "web/assets/path-g09-data.js",
        "web/assets/path-g09-view.js",
        "web/assets/path-match.js",
        "web/assets/reference-updates.js",
        "web/assets/path-match-data.js",
        "web/assets/path-match-view.js",
        "web/assets/path-minima.js",
        "web/assets/path-budget.js",
        "web/assets/path-seed-view.js",
        "web/assets/path-neb-view.js",
        "web/assets/path-curvature-view.js",
        "web/assets/path-descent-view.js",
        "web/assets/path-replay-view.js",
        "web/assets/path-minima-view.js",
        "web/assets/reference-day.js",
        "web/assets/search-guide.js",
        "web/assets/search-returns.js",
        "web/assets/geometry-view.js",
        "web/assets/grid.js",
        "web/assets/kpoints.js",
        "web/assets/volume.js",
        "web/assets/releases.js",
        "web/assets/grid-import.js",
        "web/assets/trace.js",
        "web/assets/trace-compare.js",
        "web/assets/difference.js",
        "web/assets/difference-line.js",
        "web/assets/difference-line-plot.js",
        "web/assets/difference-plot.js",
        "molweave/difference.py",
        "molweave/difference_line.py",
        "molweave/difference_plot.py",
        "molweave/compute/_worker.py",
        "molweave/compute/_water.py",
        "molweave/compute/_difference.py",
        "molweave/compute/_esp.py",
        "molweave/compute/_li_basis.py",
        "molweave/compute/_frontier.py",
        "molweave/compute/_esp_worker.py",
        "molweave/compute/_li_basis_worker.py",
        "molweave/compute/_frontier_worker.py",
        "molweave/frontier.py",
        "molweave/esp_export.py",
        "molweave/powder.py",
        "molweave/xrd.py",
        "molweave/xrd_records.py",
        "molweave/xrd_export.py",
        "molweave/compute/_it92.py",
        "molweave/compute/_it92_worker.py",
        "web/assets/xrd.js",
        "web/assets/xrd-view.js",
        "web/assets/xrd-plot.js",
        "molweave/method_reader.py",
        "molweave/literature/method_clues.mjs",
        "web/assets/method-reader.js",
        "molweave/frontier_export.py",
        "molweave/li_basis_export.py",
        "molweave/li_basis_pair.py",
        "molweave/li_basis_receive.py",
        "molweave/li_basis_review.py",
        "molweave/li_pair_review.py",
        "molweave/frontier_records.py",
        "web/assets/esp.js",
        "web/assets/pyscf-task.js",
        "web/assets/frontier.js",
        "web/assets/esp-plot.js",
        "web/assets/frontier-plot.js",
        "web/assets/esp-view.js",
        "web/assets/frontier-view.js",
        "molweave/research_doc.py",
        "molweave/ranking_impact.py",
        "molweave/literature/rank_changes.py",
        "web/assets/rank-preview.js",
        "molweave/research_sources.py",
        "molweave/research_runs.py",
        "molweave/research_ooxml.py",
        "web/assets/research-doc.js",
        "web/assets/trace-files.js",
        "web/assets/trace-review.js",
        "molweave/reference_trace.py",
        "molweave/reference_updates.py",
        "molweave/literature/updates.py",
        "molweave/literature/trace.py",
        "web/assets/citing.js",
        "web/assets/journals.js",
        "web/assets/journal-crossref.js",
        "web/assets/journal-favorites.js",
        "web/assets/molfile.js",
        "web/assets/pubchem.js",
        "web/assets/assembly.js",
        "web/assets/neutral-cp.js",
        "web/assets/sdf-group.js",
        "web/assets/frame-project.js",
        "web/assets/frame-energy.js",
        "web/assets/frame-geometry.js",
        "web/assets/force-map.js",
        "web/assets/force-view.js",
        "web/assets/periodic-map.js",
        "web/assets/periodic-neighbors.js",
        "web/assets/sdf-origin.js",
        "web/assets/stored.js",
        "web/assets/reading.js",
        "web/assets/conformer-pbe0.js",
        "web/assets/conformer-job.js",
        "web/assets/torsion.js",
        "web/assets/torsion-view.js",
        "web/assets/torsion-point.js",
        "web/assets/conformer-g09.js",
        "web/assets/conformer-source.js",
        "molweave/gaussian_exchange.py",
        "molweave/gaussian_report.py",
        "molweave/gaussian_records.py",
        "molweave/compute/_g09_exchange.py",
        "molweave/compute/_g09_print.py",
        "molweave/conformer_source.py",
        "molweave/conformer_pbe0.py",
        "molweave/conformer_records.py",
        "molweave/conformer_report.py",
        "molweave/torsion.py",
        "molweave/torsion_records.py",
        "molweave/torsion_report.py",
        "molweave/torsion_point.py",
        "molweave/torsion_followup.py",
        "molweave/compute/_torsion.py",
        "molweave/compute/_torsion_point.py",
        "molweave/compute/_conformer.py",
        "molweave/compute/_conformer_worker.py",
        "molweave/reading.py",
        "molweave/assistant/reading.py",
        "molweave/literature/reading.py",
        "molweave/literature/stored.py",
        "molweave/curation/stored.py",
        "molweave/citing_works.py",
        "molweave/journal_lookup.py",
        "molweave/import_review.py",
        "molweave/citing_report.py",
        "molweave/literature/citing.py",
        "molweave/literature/journals.py",
        "molweave/literature/crossref_journals.py",
        "molweave/journal_favorites.py",
        "molweave/molfile.py",
        "molweave/sdf_group.py",
        "molweave/frame_project.py",
        "molweave/frame_energies.py",
        "molweave/frame_geometry.py",
        "molweave/frame_geometry_export.py",
        "molweave/periodic_images.py",
        "molweave/force_records.py",
        "molweave/forces.py",
        "molweave/site_energy.py",
        "molweave/site_energy_export.py",
        "molweave/site_receive.py",
        "molweave/site_report.py",
        "molweave/site_methods.py",
        "molweave/site_grid.py",
        "molweave/site_grid_files.py",
        "molweave/site_grid_local.py",
        "molweave/site_grid_compare.py",
        "molweave/complete_model.py",
        "molweave/focus_screen.py",
        "molweave/sibling_energy.py",
        "molweave/sibling_geometry.py",
        "molweave/metal_spin.py",
        "molweave/metal_pair.py",
        "molweave/metal_compare.py",
        "molweave/journal_retry.py",
        "molweave/literature/_europe_doi.py",
        "molweave/bib_return.py",
        "molweave/bib_files.py",
        "molweave/path_arc.py",
        "molweave/path_geometry.py",
        "molweave/path_report.py",
        "molweave/path_seed.py",
        "molweave/path_neb.py",
        "molweave/path_curvature.py",
        "molweave/path_descent.py",
        "molweave/path_minima.py",
        "molweave/path_replay.py",
        "molweave/end_replay.py",
        "molweave/path_exchange.py",
        "molweave/path_pbe0.py",
        "molweave/path_pbe0_runner.py",
        "molweave/path_pbe0_report.py",
        "molweave/compute/_g09_path.py",
        "molweave/path_g09.py",
        "molweave/path_g09_report.py",
        "molweave/_path_upload.py",
        "molweave/path_match.py",
        "molweave/path_match_audit.py",
        "molweave/path_match_report.py",
        "molweave/path_neb_report.py",
        "molweave/path_curvature_report.py",
        "molweave/path_descent_report.py",
        "molweave/path_minima_report.py",
        "molweave/path_replay_figure.py",
        "molweave/end_replay_figure.py",
        "molweave/path_neb_runner.py",
        "molweave/path_curvature_runner.py",
        "molweave/path_descent_runner.py",
        "molweave/path_minima_runner.py",
        "molweave/path_replay_audit.py",
        "molweave/end_replay_audit.py",
        "molweave/bibliography/delivery.py",
        "molweave/bibliography/handoff.py",
        "molweave/reference_day.py",
        "molweave/metal_compare_files.py",
        "molweave/metal_compare_plot.py",
        "molweave/metal_pair_api.py",
        "molweave/metal_pair_store.py",
        "molweave/compute/_metal_pair.py",
        "molweave/compute/_metal_worker.py",
        "molweave/metal_spin_api.py",
        "molweave/metal_spin_files.py",
        "molweave/metal_spin_plot.py",
        "molweave/sibling_geometry_plot.py",
        "molweave/sibling_energy_files.py",
        "molweave/site_grid_compare_files.py",
        "molweave/site_grid_store.py",
        "molweave/solid/_site_grid.py",
        "molweave/doi_finder.py",
        "molweave/literature/doi_finder.py",
        "molweave/literature/doi_file.py",
        "molweave/force_export.py",
        "molweave/structure_evidence.py",
        "molweave/periodic_neighbors.py",
        "molweave/periodic_export.py",
        "molweave/review_archive.py",
        "molweave/compute/_frame_point.py",
        "molweave/frame_origin.py",
        "molweave/trajectory_source.py",
        "molweave/sdf_origin.py",
        "molweave/molfile_import.py",
        "molweave/pubchem.py",
        "molweave/assembly.py",
        "molweave/assembly_geometry.py",
        "molweave/chemistry/neutral_cp.py",
        "molweave/compute/_neutral.py",
        "molweave/compute/_neutral_worker.py",
        "molweave/neutral_cp.py",
        "molweave/neutral_report.py",
        "molweave/pubchem_data.py",
        "molweave/pubchem_http.py",
        "molweave/_molfile_worker.py",
        "molweave/grid.py",
        "molweave/grid_import.py",
        "molweave/grid_files.py",
        "molweave/solid/_grid.py",
        "molweave/solid/_kpoints.py",
        "molweave/solid/_volume.py",
        "molweave/solid/_volume_fit.py",
        "molweave/solid/_volume_report.py",
        "molweave/solid/_volume_plot.py",
        "molweave/volume.py",
        "molweave/volume_report.py",
        "molweave/solid/_grid_setup.py",
        "molweave/solid/_grid_log.py",
        "molweave/solid/_grid_report.py",
        "molweave/solid/_grid_replay.py",
        "molweave/checklist.py",
        "molweave/questions.py",
        "molweave/geometry.py",
        "molweave/geometry_source.py",
        "molweave/geometry_views.py",
        "molweave/visual/selected.py",
        "molweave/question_report.py",
        "molweave/literature/plan_terms.py",
        "molweave/search_returns.py",
        "molweave/chemistry/questions.py",
        "molweave/chemistry/surface.py",
        "molweave/literature/checklist.py",
        "molweave/literature/checklist_export.py",
        "molweave/neighbors.py",
        "molweave/ensemble/_neighbors.py",
        "molweave/ensemble/_neighbor_structure.py",
        "molweave/term_helper.py",
        "molweave/literature/terms.py",
        "molweave/literature/_terms_data.py",
        "molweave/li_comparison.py",
        "molweave/ensemble/_li_comparison.py",
        "molweave/lithium.py",
        "molweave/chemistry/lithium.py",
        "molweave/chemistry/li_cp.py",
        "molweave/compute/_li_pbe0.py",
        "molweave/cnjournals/_dates.py",
        "molweave/literature/csl.py",
        "molweave/bibliography/_csl.py",
        "molweave/bibliography/_gb_journal.py",
        "molweave/bibliography/_wos.py",
        "molweave/bibliography/_review.py",
        "molweave/ensemble/README.md",
        "molweave/rendering.py",
        "molweave/visual/pymol_render.py",
        "molweave/visual/_pymol_worker.py",
        "molweave/visual/README.md",
        "molweave/literature/catalog.json",
        "molweave/literature/README.md",
        "molweave/literature/review.py",
        "molweave/literature/rankings.py",
        "molweave/literature/_openalex.py",
        "molweave/retrieval.py",
        "web/assets/openalex.js",
        "web/README.md",
        "README.md",
        "README_AI.md",
        "MANUAL.md",
        "AI_MANUAL.md",
        "docs/first-project.png",
        "docs/workbench.png",
    ],
)
def test_shipping_incomplete_module_fails(app, name):
    assert bundle.selected(name)
    del app[name]
    with pytest.raises(ValueError, match=name):
        bundle.validate_app(app)


@pytest.mark.parametrize(
    "evidence", [[], [{}], [{"title": "Incomplete", "doi": "missing", "support": []}]]
)
def test_missing_evidence_fails(app, evidence):
    app[bundle.CATALOG] = bundle.encoded(evidence)
    with pytest.raises(ValueError, match="离线文献"):
        bundle.validate_app(app)


def test_runtime_excludes_unused_clients_and_unlicensed_fonts():
    prefix = "runtime/Lib/site-packages/"
    assert bundle.blocked_runtime(prefix + "rdkit/Chem/PyMol.py")
    assert bundle.blocked_runtime(prefix + "rdkit-stubs/Chem/PyMol.pyi")
    for path in ["pymol.exe", "PyMol", "pymol/__init__.py", "pymol.pyd", "pymol.py"]:
        assert bundle.blocked_runtime(prefix + path)


@pytest.mark.parametrize(
    "name",
    [
        "LICENSE",
        "NOTICE",
        "CITATION.cff",
        "molweave/assistant/_transport.py",
        "molweave/assistant/_protocol.py",
        "molweave/chemistry/tight_binding.py",
        "molweave/compute/_xtb.py",
        "molweave/compute/_distance.py",
        "molweave/compute/_xtb_worker.py",
        "molweave/compute/requirements-xtb.txt",
        "molweave/literature/query.py",
        "molweave/literature/byline.py",
        "molweave/literature/matching.py",
        "molweave/cnjournals/__init__.py",
        "molweave/bibliography/README.md",
    ],
)
def test_v02_modules_and_attribution_required(app, name):
    assert bundle.selected(name)
    del app[name]
    with pytest.raises(ValueError, match=name):
        bundle.validate_app(app)


def test_attribution_applies_to_every_archive(app):
    for name in ("LICENSE", "NOTICE", *bundle.ROOT_READMES):
        for invalid in (b"MIT", bundle.PROJECT_URL.encode(), bundle.LICENSE_ID.encode()):
            with pytest.raises(ValueError, match="NOTICE"):
                bundle.validate_app({**app, name: invalid})
    for target in bundle.TARGETS:
        launch = {name: data for name, data, _ in bundle.launchers(target)}
        for token in [
            "LICENSE",
            "NOTICE",
            "CITATION.cff",
            bundle.LICENSE_ID,
            bundle.PROJECT_URL,
            "MolWeave 机理谱 · MolWeave contributors",
            "Copyright (c) 2026 MolWeave contributors",
        ]:
            assert token.encode() in launch["START-HERE.txt"]
        assert "THIRD_PARTY.md" in launch
        assert {n for n in launch if n.startswith("licenses/")} == {
            f"licenses/LICENSE.{name}.txt"
            for name in ("boost", "RingDecomposerLib", "chemdraw", "coordgenlibs", "maeparser", "inchi")
        }


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ("cff-version: 1.2.0", "cff-version: 1.0.0"),
        ("0.0.0-test", "0.7.0"),
        ("MolWeave contributors", "Another author"),
        ("MolWeave 机理谱", "Unknown"),
        ("type: software", "type: dataset"),
        ("非商业免费，商用须事先另获书面许可", ""),
        ("Commercial use requires prior written permission.", ""),
        ("repository-code: ", "repository-code: https://example.invalid/\nextra: "),
        ("url: ", "url: file:///tmp/example\nextra: "),
        ("/blob/main/LICENSE", "/blob/main/README.md"),
        ("authors:", 'version: "1.0.0"\nauthors:'),
        ("authors:", 'doi: "unverified"\nauthors:'),
    ],
)
def test_citation_metadata_cannot_drift(app, before, after):
    raw = app["CITATION.cff"]
    app["CITATION.cff"] = raw.replace(before.encode(), after.encode(), 1)
    assert app["CITATION.cff"] != raw
    with pytest.raises(ValueError, match="CITATION.cff"):
        bundle.validate_app(app)


def test_repository_citation_matches_running_version():
    from molweave import __version__

    bundle.check_citation((ROOT / "CITATION.cff").read_bytes(), __version__)
    assert not bundle.selected("projects/CITATION.cff")
    assert not bundle.selected("molweave/CITATION.cff")


def test_citation_cannot_match_only_a_commented_or_duplicate_version(app):
    name = "molweave/__init__.py"
    original = app[name]
    for extra in (b"# ", b'__version__ = "0.7.0"\n'):
        with pytest.raises(ValueError, match="唯一版本号"):
            bundle.validate_app({**app, name: extra + original})


@pytest.mark.parametrize("module", ["cnjournals", "bibliography"])
def test_resources_require_review(module):
    base = f"molweave/{module}/"
    for suffix in ("json", "csv", "tsv", "txt", "md"):
        assert bundle.selected(base + "data/catalog." + suffix)
    assert not bundle.selected(base + "data/.env")
    assert not bundle.selected(base + "data/cookie.sqlite")
    with pytest.raises(ValueError, match="cookie"):
        bundle.check_resources([base + "data/cookie.sqlite"])


def test_curation_does_not_package_personal_bibliographies():
    for name in ("library.bib", "data/export.json", "records.csv", "authors.sqlite"):
        path = "molweave/curation/" + name
        assert not bundle.selected(path)
        with pytest.raises(ValueError, match=name):
            bundle.check_resources([path])


@pytest.mark.parametrize(
    "path",
    [
        "molweave/literature/response.json",
        "molweave/compute/atomic-masses.csv",
        "molweave/ensemble/mode.xyz",
        "molweave/chemistry/vibration-reference.json",
        "tests/compute/evidence/xtb-frequencies/extra.xyz",
        "tests/compute/evidence/xtb-frequencies/project.json",
        "tests/compute/evidence/xtb-tight/alternate-job.json",
        "tests/compute/evidence/xtb-tight/experiment.out",
        "tests/compute/evidence/xtb-gfn2/distance/private.json",
        "tests/compute/evidence/xtb-gfn2/distance/s1-xtb-f04.out",
        "tests/compute/evidence/xtb-alpb/s1-xtb-water-job.json",
        "tests/compute/evidence/xtb-alpb/user.out",
        "tests/compute/evidence/water-difference/pbe0-svp-3/user.out",
        "tests/compute/evidence/li-cp-pbe0-svp/user.json",
        "tests/compute/evidence/conformer-pbe0/03-frame.xyz",
        "tests/compute/evidence/conformer-pbe0/unknown.out",
        "tests/compute/evidence/xtb-torsion/user.json",
        "tests/compute/evidence/xtb-torsion/private.out",
    ],
)
def test_new_scientific_data_require_review(path):
    assert not bundle.selected(path)
    with pytest.raises(ValueError, match=path):
        bundle.check_resources([path])


@pytest.mark.parametrize(
    "name",
    [
        "rdkit/Data/Fonts/Amadeus.ttf",
        "rdkit/Chem/Draw/FreeSans.ttf",
        "rdkit/Contrib/demo.py",
        "rdkit.libs/cairo-2-12345678.dll",
        "rdkit/Chem/Draw/rdMolDraw2D.so",
        "rdkit/Data/RDTests.sqlt",
        "numpy.libs/msvcp140-12345678.dll",
        "vcruntime140.dll",
        "tblite/__init__.py",
    ],
)
def test_exclude_unneeded_binary_and_data(name):
    assert bundle.blocked_runtime("runtime/Lib/site-packages/" + name)


def test_rdkit_installed_record_describes_retained_files(tmp_path):
    import csv
    from base64 import urlsafe_b64encode

    name = "rdkit-2026.9.3-cp311-cp311-macosx_11_0_arm64.whl"
    record = "rdkit-2026.9.3.dist-info/RECORD"
    payload = {
        "rdkit/Data/Fonts/Telex-Regular.ttf",
        "rdkit/Data/Fonts/telex_font_license.txt",
        "rdkit/license.txt",
        "rdkit/.dylibs/libRDKitGraphMol.1.dylib",
        "rdkit/Chem/rdchem.so",
        "rdkit-2026.9.3.dist-info/licenses/LICENSE.md",
    }
    with ZipFile(tmp_path / name, "w") as archive:
        for entry in payload | {record, "rdkit/Data/Fonts/Amadeus.ttf", "rdkit/Contrib/sample.py"}:
            archive.writestr(entry, b"fixture")
    with ZipFile(tmp_path / name) as archive:
        files = dict(bundle.wheels.components(archive, name, False))
    assert set(files) == payload | {record}
    rows = list(csv.reader(files[record].decode().splitlines()))
    assert rows.pop() == [record, "", ""]
    assert {row[0] for row in rows} == payload
    for path, digest, size in rows:
        assert size == str(len(files[path]))
        assert digest == "sha256=" + urlsafe_b64encode(
            hashlib.sha256(files[path]).digest()
        ).decode().rstrip("=")


def test_fail_closed_on_unreviewed_windows_aliases():
    with pytest.raises(ValueError, match="Windows"):
        bundle.wheels.system_runtime("module.pyd", bundle.wheels.ALIASES["rdkit"] + b"\0", "rdkit")


def test_download_redirects_cannot_leave_public_sources():
    handler = bundle.inputs.PublicRedirect()
    for url in (
        "http://files.pythonhosted.org/packages/x",
        "https://example.invalid/x",
        "https://release-assets.githubusercontent.com.example.invalid/x",
    ):
        with pytest.raises(ValueError, match="重定向"):
            handler.redirect_request(None, None, 302, "", {}, url)


def test_three_digit_minor_survives_collection_discovery_and_install(monkeypatch, tmp_path, app):
    import release

    from molweave import __version__
    from tests.release import native

    sha = "1234567890" * 4
    for key in ("molweave/__init__.py", "CITATION.cff"):
        app[key] = (ROOT / key).read_bytes()
    monkeypatch.setattr(bundle, "TARGETS", ("source",))
    monkeypatch.setattr(bundle, "snapshot", lambda **kw: (sha, app))
    name = f"MolWeave-{__version__}-{sha[:12]}-source.zip"
    path = tmp_path / name
    bundle.write_zip(path, app, "source", sha)
    digest = bundle.inputs.digest(path)
    path.with_suffix(".zip.sha256").write_text(f"{digest}  {name}\n", encoding="ascii")
    report = release.collect(tmp_path, sha)
    assert report["assets"][0]["name"] == name
    assert report["version"] == __version__
    dest = tmp_path / "独立复核"
    build = native.install(tmp_path, dest, "source", sha)
    assert build["version"] == __version__
    assert native.release_series(build["version"]) > native.release_series("0.100.0")
    assert (dest / "MolWeave/CITATION.cff").read_bytes() == app["CITATION.cff"]


def test_collection_checks_exact_accepted_app_and_sha(monkeypatch, tmp_path, app):
    import release

    sha = "1" * 40
    monkeypatch.setattr(bundle, "TARGETS", ("source",))
    monkeypatch.setattr(bundle, "snapshot", lambda **kw: (sha, app))
    version = bundle.validate_app(app)
    path = tmp_path / f"MolWeave-{version}-{sha[:12]}-source.zip"
    bundle.write_zip(path, app, "source", sha)
    digest = bundle.inputs.digest(path)
    line = f"{digest}  {path.name}\n"
    sidecar = path.with_suffix(".zip.sha256")
    sidecar.write_text("wrong")
    with pytest.raises(ValueError, match="ZIP 校验"):
        release.collect(tmp_path, sha)
    sidecar.write_text(line)
    for bad in ("PREVIEW", sha[:12], "2" * 40, sha + "\n"):
        with pytest.raises(ValueError, match="SHA"):
            release.collect(tmp_path, bad)
    doc = app["README.md"]
    app["README.md"] = doc + b" changed"
    with pytest.raises(ValueError, match="应用文件"):
        release.collect(tmp_path, sha)
    app["README.md"] = doc
    # A valid record alone cannot substitute for the bytes in the accepted commit.
    citation = app["CITATION.cff"]
    app["CITATION.cff"] = citation.rstrip(b"\r\n")
    with pytest.raises(ValueError, match="应用文件"):
        release.collect(tmp_path, sha)
    app["CITATION.cff"] = citation
    with pytest.raises(ValueError, match="原生实测记录"):
        release.collect(tmp_path, sha, tested=tmp_path / "absent")
    assert not (tmp_path / "SHA256SUMS").exists() and not (tmp_path / "RELEASE.json").exists()
    report = release.collect(tmp_path, sha)
    assert report["commit"] == sha and report["assets"][0]["sha256"] == digest
    assert report["license"] == bundle.LICENSE_ID and report["source"] == bundle.PROJECT_URL
    for name in ("LICENSE", "NOTICE", "CITATION.cff"):
        assert (tmp_path / name).read_bytes() == app[name]
    assert (tmp_path / "SHA256SUMS").read_text() == line
    assert json.loads((tmp_path / "RELEASE.json").read_bytes()) == report
    with pytest.raises(ValueError, match="不得混入"):
        release.collect(tmp_path, sha)


@pytest.mark.parametrize(
    "path",
    [
        "molweave/assistant/_results.py",
        "molweave/batches.py",
        "molweave/distance.py",
        "molweave/solvation.py",
        "molweave/media.py",
        "molweave/project_indexes.py",
        "molweave/evidence_compare.py",
        "molweave/literature/comparison.py",
        "molweave/merged_library.py",
        "molweave/literature/merged.py",
        "molweave/isotopes.py",
        "molweave/infrared.py",
        "molweave/xtb_thermo.py",
        "molweave/xtb_pair.py",
        "molweave/xtb_pair_index.py",
        "molweave/xtb_pair_export.py",
        "molweave/compute/_rrho_pair.py",
        "molweave/compute/_xtb_pbe0.py",
        "molweave/xtb_pbe0.py",
        "molweave/xtb_pbe0_api.py",
        "molweave/xtb_pbe0_store.py",
        "molweave/xtb_pbe0_export.py",
        "molweave/infrared_export.py",
        "molweave/xtb_thermo_export.py",
        "molweave/compute/_infrared.py",
        "molweave/compute/ir_compare.mjs",
        "molweave/task_finder.mjs",
        "molweave/study_routes.mjs",
        "docs/finder.png",
        "molweave/g09_vibrations.py",
        "molweave/g09_optimization.py",
        "molweave/g09_pair.py",
        "molweave/g09_review.py",
        "molweave/g09_combined.py",
        "molweave/g09_input.py",
        "molweave/g09_combined_export.py",
        "molweave/compute/_g09_combined.py",
        "molweave/compute/_g09_input.py",
        "molweave/g09_thermo.py",
        "molweave/g09_thermo_export.py",
        "molweave/compute/_g09_thermo.py",
        "molweave/compute/_g09_thermo_table.py",
        "molweave/compute/_g09_thermo_balance.py",
        "molweave/compute/_g09_rrho.py",
        "molweave/compute/_rrho.py",
        "molweave/g09_pair_export.py",
        "molweave/compute/_g09_pair.py",
        "molweave/compute/_g09_alignment.py",
        "molweave/g09_opt_export.py",
        "molweave/compute/_g09_optimization.py",
        "molweave/periodic_rdf.py",
        "molweave/lammps_msd.py",
        "molweave/msd_export.py",
        "molweave/ensemble/msd.py",
        "molweave/ensemble/lammps_dump.py",
        "molweave/ensemble/rdf_neighbors.py",
        "molweave/rdf_neighbor_export.py",
        "molweave/rdf_export.py",
        "molweave/ensemble/rdf.py",
        "molweave/g09_vibration_export.py",
        "molweave/compute/_g09_vibrations.py",
        "molweave/compute/_g09_vibration_table.py",
        "molweave/isotope_export.py",
        "molweave/media_export.py",
        "molweave/media_records.py",
        "molweave/chemistry/batch.py",
        "molweave/library.py",
        "molweave/relaxation.py",
        "molweave/frequencies.py",
        "molweave/chemistry/frequencies.py",
        "molweave/chemistry/relaxation.py",
        "molweave/chemistry/distance.py",
        "molweave/chemistry/alpb.py",
        "molweave/compute/_alpb.py",
        "molweave/compute/_alpb_worker.py",
        "molweave/compute/_media.py",
        "molweave/compute/_opt_worker.py",
        "molweave/compute/_neb.py",
        "molweave/compute/_curvature.py",
        "molweave/compute/_minimum_modes.py",
        "molweave/compute/_neb_worker.py",
        "molweave/compute/_path_checks.py",
        "molweave/compute/_path_budget.py",
        "molweave/compute/_freq_worker.py",
        "molweave/compute/_frequencies.py",
        "molweave/compute/_harmonic.py",
        "molweave/compute/_optimize.py",
        "molweave/curation/__init__.py",
        "molweave/curation/README.md",
        "molweave/curation/_fields.py",
        "molweave/curation/requirements.txt",
        "molweave/ensemble/_batch.py",
        "molweave/ensemble/_alpb.py",
        "molweave/ensemble/_alpb_plots.py",
        "molweave/ensemble/_distance.py",
        "molweave/ensemble/_relax_plots.py",
        "molweave/ensemble/_frequency_plots.py",
        "molweave/ensemble/_frequency_data.py",
        "molweave/ensemble/_frequencies.py",
        "molweave/ensemble/_relaxation.py",
        "molweave/ensemble/_comparison.py",
        "molweave/literature/doi.py",
        "molweave/literature/doaj.py",
        "molweave/literature/journal.py",
        "molweave/literature/software.py",
        "molweave/cnjournals/_crossref.py",
        "web/assets/batch.js",
        "web/assets/alpb.js",
        "web/assets/evidence-matrix.js",
        "web/assets/lammps-msd.js",
        "web/assets/lammps-msd-view.js",
        "web/assets/periodic-rdf.js",
        "web/assets/lammps-dump.js",
        "web/assets/rdf-neighbors.js",
        "web/assets/rdf-view.js",
        "web/assets/matrix-view.js",
        "web/assets/merged-library.js",
        "web/assets/merged-view.js",
        "web/assets/isotopes.js",
        "web/assets/infrared.js",
        "web/assets/xtb-thermo.js",
        "web/assets/xtb-pair.js",
        "web/assets/xtb-pbe0.js",
        "web/assets/xtb-thermo-view.js",
        "web/assets/xtb-pair-view.js",
        "web/assets/xtb-pbe0-view.js",
        "web/assets/infrared-view.js",
        "web/assets/ir-compare.js",
        "web/assets/ir-compare-view.js",
        "web/assets/finder.js",
        "web/assets/study-routes.js",
        "web/assets/report-check.js",
        "web/assets/mrc-handoff.js",
        "web/assets/mrc-view.js",
        "web/assets/search-summary.js",
        "web/assets/screening-decisions.js",
        "web/assets/screening-library.js",
        "web/assets/screening-receive.js",
        "web/assets/mrc-field.js",
        "web/assets/mrc-plots.js",
        "web/assets/mrc-mesh.js",
        "web/assets/mrc-worker.js",
        "molweave/mrc_handoff.py",
        "molweave/visual/mrc.py",
        "molweave/report_check.py",
        "molweave/screening_library.py",
        "molweave/screening_receive.py",
        "molweave/_report_zip.py",
        "web/assets/g09-vibrations.js",
        "web/assets/g09-opt.js",
        "web/assets/g09-pair.js",
        "web/assets/g09-pair-view.js",
        "web/assets/g09-combined.js",
        "web/assets/g09-input.js",
        "web/assets/g09-combined-view.js",
        "web/assets/g09-input-view.js",
        "web/assets/g09-thermo.js",
        "web/assets/g09-thermo-view.js",
        "web/assets/g09-opt-view.js",
        "web/assets/g09-modes-view.js",
        "web/assets/isotope-view.js",
        "web/assets/solvents.js",
        "web/assets/solvent-view.js",
        "web/assets/citation.js",
        "web/assets/catalog.js",
        "web/assets/frequency.js",
        "web/assets/issn.js",
        "web/assets/curation.js",
        "web/assets/distance.js",
        "web/assets/library.js",
        "web/assets/precision.js",
        "web/assets/relax.js",
        "web/assets/search-pages.js",
        "web/assets/search-source.js",
        "web/assets/switch.js",
        "web/assets/vibrations.js",
        "web/assets/result-ai.js",
    ],
)
def test_workflow_paths_mandatory(app, path):
    del app[path]
    with pytest.raises(ValueError, match=path):
        bundle.validate_app(app)


def test_source_checks_are_separate_from_the_portable_application(app, tmp_path):
    dev = {
        "tests/release/xtb_batch.py": b"# test",
        "tests/release/xtb_distance.py": b"# test",
        "tests/release/xtb_alpb.py": b"# test",
        "tests/release/software_citation.py": b"# test",
        "tests/release/test_alpb_release.py": b"# test",
        "tests/release/test_distance_release.py": b"# test",
        "tests/release/xtb_relax.py": b"# test",
        "tests/release/curation.py": b"# test",
        "tests/release/recompute.py": b"# test",
        "tests/release/xtb_frequencies.py": b"# test",
        "tests/release/xtb_refine.py": b"# test",
        "tests/release/project_guards.py": b"# test",
        "tests/ci/xtb-linux-arm64.txt": b"@EXPLICIT",
        "web/tests/workflows.cjs": b"// test",
        "web/tests/advanced.cjs": b"// test",
        "web/tests/frequencies.cjs": b"// test",
        "web/tests/refinement.cjs": b"// test",
        "web/tests/distance.cjs": b"// test",
        "web/tests/alpb.cjs": b"// test",
        "web/tests/difference-line.cjs": b"// test",
        "web/tests/difference-line.test.mjs": b"// test",
        "tests/compute/evidence/line-reference.json": b"{}",
        "tests/compute/line_reference.py": b"# test",
        "tests/core/test_density_line.py": b"# test",
        "tests/compute/evidence/xtb-gfn2/batch/test.out": b"fixture",
        **{
            f"tests/compute/evidence/xtb-gfn2/distance/s1-xtb-f{frame}{suffix}": b"fixture"
            for frame in ("01", "02", "03")
            for suffix in ("-job.json", "-raw.json", ".out")
        },
        "tests/compute/evidence/xtb-relax/s1-xtb-relax.out": b"fixture",
        "tests/compute/evidence/xtb-relax/s1-xtb-relax-job.json": b"{}",
        "tests/compute/evidence/xtb-tight/s1-xtb-relax-job.json": b"{}",
        "tests/compute/evidence/xtb-tight/s1-xtb-relax.out": b"fixture",
        "tests/compute/evidence/xtb-frequencies/geometry.xyz": b"fixture",
        "tests/compute/evidence/xtb-frequencies/s1-xtb-frequencies-job.json": b"{}",
        "tests/compute/evidence/xtb-frequencies/s1-xtb-frequencies.out": b"fixture",
        "tests/compute/evidence/xtb-frequencies/co2-infrared.out": b"fixture",
        "tests/compute/evidence/xtb-frequencies/s1-xtb-relax.out": b"fixture",
        "packaging/launch/xtb_setup.py": b"# test",
        "tests/release/README.md": b"test",
    }
    for sample in ("butane", "branched", "heptane"):
        name = f"tests/compute/evidence/xtb-torsion/{sample}.json"
        dev[name] = (ROOT / name).read_bytes()
    for file in ["source.json"] + [
        f"{i:02d}-{suffix}"
        for i in (1, 2)
        for suffix in ("frame.xyz", "input.json", "result.json", "output.out")
    ]:
        name = "tests/compute/evidence/conformer-pbe0/" + file
        dev[name] = (ROOT / name).read_bytes()
    for suffix in ("-job.json", ".out", "-difference.json", "-result.json"):
        name = f"tests/compute/evidence/li-cp-pbe0-svp/s1-pyscf{suffix}"
        dev[name] = (ROOT / name).read_bytes()
    for case in ("hf-sto3g-2", "pbe0-svp-2", "pbe0-svp-3"):
        for suffix in ("-job.json", ".out", "-difference.json", "-result.json"):
            name = f"tests/compute/evidence/water-difference/{case}/s1-pyscf{suffix}"
            dev[name] = (ROOT / name).read_bytes()
    for medium in ("gas", "alpb"):
        for suffix in ("-job.json", "-raw.json", ".out"):
            name = f"tests/compute/evidence/xtb-alpb/s1-xtb-{medium}{suffix}"
            dev[name] = (ROOT / name).read_bytes()
    assert all(bundle.developer_file(n) and not bundle.selected(n) for n in dev)
    bundle.check_resources(dev)
    for name in [
        "tests/private.key",
        "web/tests/node_modules/pkg/index.cjs",
        "tests/home.json",
        "tests/compute/evidence/xtb-frequencies/private.xyz",
        "tests/compute/evidence/xtb-tight/personal.json",
        "tests/compute/evidence/xtb-tight/private.out",
        "tests/compute/evidence/xtb-gfn2/distance/s2-xtb-f01-job.json",
        "tests/compute/evidence/xtb-alpb/private.json",
        "tests/compute/evidence/water-difference/hf-sto3g-2/private.json",
        "tests/compute/evidence/li-cp-pbe0-svp/private.out",
        "tests/compute/evidence/conformer-pbe0/project.json",
        "tests/compute/evidence/xtb-frequencies/project.json",
        "tests/.local/credentials.py",
        "packaging/.env",
        "projects/data.py",
    ]:
        assert not bundle.developer_file(name)
    source = tmp_path / "source.zip"
    bundle.write_zip(source, app, "source", "TEST", development=dev)
    with ZipFile(source) as archive:
        for name, data in dev.items():
            assert archive.read("MolWeave/" + name) == data
    assert bundle.verify(source)["target"] == "source"
