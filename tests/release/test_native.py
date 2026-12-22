"""Checks for the release test harness, using only disposable local fixtures."""

import hashlib
import importlib.util
import json
import os
import stat
from pathlib import Path
from zipfile import ZipFile, ZipInfo

import pytest


@pytest.fixture
def native():
    spec = importlib.util.spec_from_file_location(
        "release_native", Path(__file__).with_name("native.py")
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize(
    "system,machine,target",
    [
        ("win32", "AMD64", "windows-x64"),
        ("linux", "x86_64", "linux-x86_64"),
        ("linux", "aarch64", "linux-arm64"),
        ("darwin", "arm64", "macos-arm64"),
    ],
)
def test_targets(native, monkeypatch, system, machine, target):
    monkeypatch.setattr(native.sys, "platform", system)
    monkeypatch.setattr(native.platform, "machine", lambda: machine)
    assert native.native_target() == target


def test_clean_env(native, tmp_path, monkeypatch):
    for name in ("MOLWEAVE_HOME", "MOLWEAVE_AI_API_KEY", "GITHUB_TOKEN", "PYTHONPATH", "HTTPS_PROXY"):
        monkeypatch.setenv(name, "unrelated")
    env = native.environment(tmp_path)
    assert "unrelated" not in env.values()
    assert Path(env["MOLWEAVE_HOME"]).parent == tmp_path


def fixture_zip(tmp_path, name="start.sh"):
    path = tmp_path / "MolWeave-fixture-linux-arm64.zip"
    build = {"commit": "a" * 40, "target": "linux-arm64", "version": "fixture"}
    files = {"BUILD.json": json.dumps(build).encode(), name: b"fixture"}
    manifest = {key: hashlib.sha256(data).hexdigest() for key, data in files.items()}
    files["MANIFEST.json"] = json.dumps(manifest).encode()
    with ZipFile(path, "w") as archive:
        for key, data in files.items():
            info = ZipInfo("MolWeave/" + key)
            info.create_system = 3
            info.external_attr = (stat.S_IFREG | (0o755 if key == name else 0o644)) << 16
            archive.writestr(info, data)
    sha = hashlib.sha256(path.read_bytes()).hexdigest()
    path.with_suffix(".zip.sha256").write_text(f"{sha}  {path.name}\n", encoding="ascii")
    return path


def test_discovery_and_extraction(native, tmp_path):
    fixture_zip(tmp_path)
    root = tmp_path / "中文 目录"
    native.install(tmp_path, root, "linux-arm64", "a" * 40)
    launcher = root / "MolWeave/start.sh"
    assert launcher.read_bytes() == b"fixture"
    if os.name != "nt":
        assert launcher.stat().st_mode & stat.S_IXUSR


def test_reject_wrong_artifact(native, tmp_path):
    path = fixture_zip(tmp_path)
    root = tmp_path / "work"
    with pytest.raises(ValueError, match="native"):
        native.install(path, root, "windows-x64", None)
    with pytest.raises(ValueError, match="commit"):
        native.install(path, root, "linux-arm64", "b" * 40)
    path.write_bytes(b"changed")
    with pytest.raises(ValueError, match="SHA-256"):
        native.install(path, root, "linux-arm64", None)
    assert not root.exists()


@pytest.mark.parametrize("bad", ["../escape", "C:/escape", "runtime\\escape", "runtime//escape"])
def test_reject_invalid_entry(native, tmp_path, bad):
    path = fixture_zip(tmp_path, bad)
    with pytest.raises(ValueError, match="Invalid bundle entry"):
        native.install(path, tmp_path / "work", "linux-arm64", None)
    assert not any(tmp_path.rglob("escape"))


def test_explicit_interpreter_only(native, tmp_path, monkeypatch):
    monkeypatch.setenv("MOLWEAVE_XTB_PYTHON", "unrelated")
    assert "MOLWEAVE_XTB_PYTHON" not in native.environment(tmp_path)
    own = tmp_path / "independent env" / "python"
    assert native.environment(tmp_path, own)["MOLWEAVE_XTB_PYTHON"] == str(own)


def test_numerical_checks_reject_corruption(native):
    ref = json.loads(Path(__file__).with_name("glyme.json").read_bytes())
    rows = ref["charge_e_and_force_au"]
    sample = {
        "method": "GFN2-xTB",
        "atom_count": 24,
        "charge": 1,
        "multiplicity": 1,
        "energy_eh": ref["energy_eh"],
        "atomic_charges_e": [v[0] for v in rows],
        "force_vectors_au": [v[1:] for v in rows],
    }
    native.verify_glyme(sample)
    # Negating the force vectors or moving a charge preserves the total but changes the physics.
    for changes in (
        {"energy_eh": ref["energy_eh"] + 0.001},
        {"force_vectors_au": [[-x for x in v[1:]] for v in rows]},
        {"atomic_charges_e": list(reversed(sample["atomic_charges_e"]))},
        {"atomic_charges_e": [float("nan")] * 24},
        {"force_vectors_au": sample["force_vectors_au"][:-1]},
    ):
        with pytest.raises(AssertionError):
            native.verify_glyme({**sample, **changes})


def test_reap_isolated_process(native, tmp_path):
    # Exercise the timeout/failure path with an actual, idle child and no application code.
    import subprocess
    import sys

    proc = subprocess.Popen(
        [sys.executable, "-I", "-B", "-c", "import time; time.sleep(60)"],
        env=native.environment(tmp_path),
        cwd=tmp_path,
        start_new_session=os.name != "nt",
    )
    try:
        native.stop_tree(proc)
        assert proc.returncode is not None
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=10)
