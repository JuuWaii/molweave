"""Exercise the CLI as competing processes with ephemeral ports and private homes."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
from contextlib import contextmanager
from http.client import HTTPConnection
from pathlib import Path

import pytest

from molweave.instance import HomeUnavailable, exclusive_home

ROOT = Path(__file__).resolve().parents[2]
COMMAND = [sys.executable, "-B", "-X", "utf8", "-m", "molweave", "--port", "0", "--no-browser"]


def config(home):
    return {
        "cwd": ROOT,
        "env": dict(os.environ, MOLWEAVE_HOME=str(home), PYTHONIOENCODING="utf-8"),
        "stdin": subprocess.DEVNULL,
        "stderr": subprocess.STDOUT,
    }


@contextmanager
def server(home, output):
    with output.open("wb") as log:
        child = subprocess.Popen(COMMAND, stdout=log, **config(home))
        try:
            until = time.monotonic() + 40
            while time.monotonic() < until:
                data = output.read_bytes()
                match = re.search(rb"http://127\.0\.0\.1:(\d+)/", data)
                if match and b"Application startup complete" in data:
                    yield child, int(match.group(1))
                    return
                if child.poll() is not None:
                    break
                time.sleep(0.05)
            pytest.fail("Startup failed: " + output.read_text("utf8")[-600:])
        finally:
            if child.poll() is None:
                child.kill()
            child.wait(timeout=10)


def request(port, path, body=None, token=""):
    conn = HTTPConnection("127.0.0.1", port, timeout=15)
    try:
        if body is not None:
            headers = {"Content-Type": "application/json", "X-MolWeave-Token": token}
            conn.request("POST", path, json.dumps(body).encode(), headers)
        else:
            conn.request("GET", path)
        r = conn.getresponse()
        assert r.status == 200
        return json.loads(r.read())
    finally:
        conn.close()


def refused(home):
    other = subprocess.run(COMMAND, stdout=subprocess.PIPE, timeout=20, check=False, **config(home))
    assert other.returncode == 2
    report = other.stdout.decode("utf-8")
    assert "此数据目录已有" in report and "http://" not in report and "Traceback" not in report


def test_parallel_roots_second_launch_and_restart_after_crash(tmp_path):
    home = tmp_path / "本地 数据"
    sibling = tmp_path / "peer"
    with server(home, tmp_path / "first.txt") as (first, port):
        token = request(port, "/api/bootstrap")["token"]
        p = request(port, "/api/projects", {"name": "S", "direction": "吸附机理"}, token)
        path = "/api/projects/" + p["id"]
        refused(home)
        with server(sibling, tmp_path / "sibling.txt") as (_, other):
            assert port != other and not request(other, "/api/bootstrap")["projects"]
            assert request(port, path) == p
            first.kill()
            first.wait(timeout=10)
            with server(home, tmp_path / "restart.txt") as (_, reopened):
                assert request(reopened, path) == p
                refused(home)


def test_links_are_never_lock_files_and_alias_roots_collide(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    marker = tmp_path / "unrelated"
    marker.write_text("intact", encoding="utf8")
    alias = tmp_path / "alias"
    try:
        (home / ".molweave.lock").hardlink_to(marker)
        (home / "molweave.lock").symlink_to(marker)
        alias.symlink_to(home, target_is_directory=True)
    except OSError:
        pytest.skip("Creating links requires permission on this platform")
    before = set(home.iterdir())
    with exclusive_home(home):
        refused(alias)
    with exclusive_home(alias):
        refused(home)
    assert set(home.iterdir()) == before and marker.read_text("utf8") == "intact"


def test_lock_errors_do_not_start_the_service(tmp_path):
    target = tmp_path / "file"
    target.write_text("data", encoding="utf8")
    with pytest.raises(HomeUnavailable), exclusive_home(target):
        pytest.fail("Unexpected lock on file")
    assert target.read_text("utf8") == "data"
    with pytest.raises(RuntimeError), exclusive_home(tmp_path):
        raise RuntimeError("simulated service startup failure")
    with exclusive_home(tmp_path) as root:
        assert root == tmp_path.resolve()


def test_portable_check_does_not_contend_with_running_service(tmp_path):
    # Test the real isolated launcher and its digest checks without building a runtime.
    bundle = tmp_path / "app"
    bundle.mkdir()
    shutil.copyfile(ROOT / "packaging/launch/start.py", bundle / "start.py")
    shutil.copytree(
        ROOT / "molweave", bundle / "molweave", ignore=shutil.ignore_patterns("__pycache__")
    )
    for name in ("LICENSE", "NOTICE", "CITATION.cff", "README.md"):
        shutil.copyfile(ROOT / name, bundle / name)
    (bundle / "web").mkdir()
    shutil.copyfile(ROOT / "web/index.html", bundle / "web/index.html")
    # The real --check reads shipped JS to verify the UI and backend agree.
    # Stage the same asset tree before hashing, without bundling web tests.
    shutil.copytree(ROOT / "web/assets", bundle / "web/assets")
    manifest = {
        p.relative_to(bundle).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in bundle.rglob("*")
        if p.is_file()
    }
    (bundle / "MANIFEST.json").write_text(json.dumps(manifest), encoding="utf8")
    root = tmp_path / "projects"
    with exclusive_home(root):
        command = [sys.executable, "-IB", "-X", "utf8", str(bundle / "start.py"), "--check"]
        check = subprocess.run(command, check=False, stdout=subprocess.PIPE, timeout=40, **config(root))
        assert check.returncode == 0, check.stdout.decode("utf-8", errors="replace")[-2000:]
        assert b"SHA-256 OK" in check.stdout and b"No server" in check.stdout
        assert not list(root.iterdir())
