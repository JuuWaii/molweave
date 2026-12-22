"""Opt-in, disposable GFN2-xTB environment for an already verified native ZIP."""

import argparse
import hashlib
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path
from urllib.request import ProxyHandler, build_opener

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "release"))
import native

# conda-forge/micromamba 2.10.0, build 1. Pin the archive and extract one regular file.
MAMBA = {
    "linux-arm64": (
        "linux-aarch64",
        "bin/micromamba",
        "e36cb66243374ea21d98a635e5ed697f270e0b0d4007972512bab2a10bad2174",
    ),
    "windows-x64": (
        "win-64",
        "Library/bin/micromamba.exe",
        "5f16d17c6f363188752199f35792427e5cd3fb273490858213468969091064c9",
    ),
}


def micromamba(root, target):
    platform, member, expected = MAMBA[target]
    url = f"https://conda.anaconda.org/conda-forge/{platform}/micromamba-2.10.0-1.tar.bz2"
    package = root / "mamba.tar.bz2"
    with build_opener(ProxyHandler({})).open(url, timeout=120) as response:
        data = response.read(16 * 1024 * 1024)
    if hashlib.sha256(data).hexdigest() != expected:
        raise ValueError("Unexpected micromamba archive")
    package.write_bytes(data)
    exe = root / Path(member).name
    with tarfile.open(package) as archive:
        entry = archive.getmember(member)
        if not entry.isfile():
            raise ValueError("Expected regular micromamba executable")
        exe.write_bytes(archive.extractfile(entry).read())
    exe.chmod(0o700)
    return exe


def install(root, target):
    prefix = root / "xtb"
    exe = prefix / ("python.exe" if target == "windows-x64" else "bin/python")
    lock = HERE / f"xtb-{target}.txt"
    env = {
        k: v
        for k, v in os.environ.items()
        if k.upper()
        in {"PATH", "SYSTEMROOT", "WINDIR", "COMSPEC", "PATHEXT", "SYSTEMDRIVE", "PROGRAMDATA"}
    }
    env.update(HOME=str(root), USERPROFILE=str(root), TEMP=str(root), TMP=str(root), TMPDIR=str(root))

    def run(*args):
        subprocess.run(args, check=True, cwd=root, env=env, timeout=600)

    if target in MAMBA:
        run(
            micromamba(root, target),
            "--no-rc",
            "-r",
            root / "mamba",
            "create",
            "-y",
            "--prefix",
            prefix,
            "--file",
            lock,
        )
    else:
        run(sys.executable, "-I", "-m", "venv", prefix)
        run(
            exe,
            "-I",
            "-m",
            "pip",
            "--isolated",
            "--disable-pip-version-check",
            "install",
            "--no-cache-dir",
            "--only-binary=:all:",
            "--require-hashes",
            "--index-url",
            "https://pypi.org/simple",
            "-r",
            lock,
        )
    run(
        exe,
        "-I",
        "-B",
        "-c",
        "from importlib.metadata import version; import sys; "
        "print(sys.version, version('tblite')); "
        "assert sys.version_info[:2]==(3,11) and version('tblite')=='0.8.0'",
    )
    return exe


def browser_checks(root, bundles, commit, interpreter):
    """Use the ZIP's application, assets, dependencies and interpreter in a fresh profile."""
    root.mkdir()
    native.install(bundles, root, native.native_target(), commit)
    app = root / "MolWeave"
    tests = app / "web/tests"
    tests.mkdir(parents=True)
    env = {
        "HOME": str(root),
        "TMPDIR": str(root),
        "PATH": os.environ["PATH"],
        "NODE_PATH": str(HERE / "node_modules"),
        "MW_WEB_PYTHON": str(app / "runtime/bin/python3.11"),
        "MW_WEB_XTB_PYTHON": str(interpreter),
        "LANG": "C.UTF-8",
    }
    fixture = Path("tests/solid/crystal-a-pbe.txt")
    (app / fixture.parent).mkdir(parents=True)
    shutil.copyfile(HERE.parents[1] / fixture, app / fixture)
    shutil.copyfile(HERE.parents[1] / "web/tests/offline_service.py", tests / "offline_service.py")
    for script, options in (("referrer.cjs", ["chromium"]), ("browser.cjs", [])):
        env["MW_WEB_FIXTURE"] = "1" if script == "referrer.cjs" else "0"
        shutil.copyfile(HERE.parents[1] / "web/tests" / script, tests / script)
        subprocess.run(["node", tests / script, *options], env=env, cwd=app, check=True, timeout=360)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bundles", type=Path)
    parser.add_argument("--commit", required=True)
    parser.add_argument("--ui", action="store_true", help="Also run the packaged UI in headless Chrome")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="mw-") as tmp:
        interpreter = install(Path(tmp).resolve(), native.native_target())
        subprocess.run(
            [
                sys.executable,
                "-I",
                "-B",
                Path(native.__file__),
                args.bundles,
                "--commit",
                args.commit,
                "--xtb-python",
                interpreter,
            ],
            check=True,
            timeout=600,
        )
        if args.ui:
            browser_checks(Path(tmp).resolve() / "ui", args.bundles, args.commit, interpreter)
