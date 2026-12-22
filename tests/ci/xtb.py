"""Opt-in, disposable GFN2-xTB environment for an already verified native ZIP."""

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "release"))
import native


def install(root, bundles, commit):
    """Use the shipping assistant itself, including both independent consent steps."""
    native.install(bundles, root, native.native_target(), commit)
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
    with native.service(root, "confirmed-setup") as client:
        assert client.state["capabilities"]["xtb"]["available"]
    print(
        "PASS: installed from verified downloads, explicitly enabled, reused, disabled and restarted",
        flush=True,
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
    for script, options in (
        ("referrer.cjs", ["chromium"]),
        ("browser.cjs", []),
        ("workflows.cjs", ["chromium"]),
    ):
        env["MW_WEB_FIXTURE"] = "1" if script == "referrer.cjs" else "0"
        shutil.copyfile(HERE.parents[1] / "web/tests" / script, tests / script)
        subprocess.run(["node", tests / script, *options], env=env, cwd=app, check=True, timeout=360)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bundles", type=Path)
    parser.add_argument("--commit", required=True)
    parser.add_argument("--ui", action="store_true", help="Also run the packaged UI in headless Chrome")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="mw 安装 ") as tmp:
        interpreter = install(Path(tmp).resolve(), args.bundles, args.commit)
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
