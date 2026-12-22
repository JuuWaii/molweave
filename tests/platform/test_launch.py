"""Exercise the shared portable launcher without opening a personal browser."""

import importlib.util
import runpy
import sys
import webbrowser
from pathlib import Path

import pytest


@pytest.fixture
def launcher(monkeypatch):
    path = Path(__file__).resolve().parents[2] / "packaging/launch/start.py"
    monkeypatch.setattr(sys, "path", list(sys.path))
    spec = importlib.util.spec_from_file_location("mw_launch", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    for name in ("DISPLAY", "WAYLAND_DISPLAY", "SSH_CONNECTION"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(sys, "argv", ["start.py"])
    return module


@pytest.mark.parametrize(
    ("platform", "env", "opens"),
    [
        ("win32", {}, True),
        ("darwin", {}, True),
        ("linux", {"DISPLAY": ":0"}, True),
        ("linux", {"WAYLAND_DISPLAY": "wayland-0"}, True),
        ("linux", {}, False),
        ("darwin", {"SSH_CONNECTION": "test"}, False),
    ],
)
def test_one_click(launcher, monkeypatch, capsys, platform, env, opens):
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setattr(sys, "platform", platform)
    called = []
    monkeypatch.setattr(runpy, "run_module", lambda name, **kw: called.append((name, sys.argv[1:])))
    launcher.launch()
    assert called == [("molweave", ["--port", "0"] + (["--open"] if opens else []))]
    assert "Ctrl+C" in capsys.readouterr().out


@pytest.mark.parametrize(
    "args",
    [
        ["--no-browser"],
        ["--port", "9001"],
        ["--open-browser", "--port", "0"],
        ["--version"],
        ["--port", "0", "--no-browser"],
        ["--help"],
    ],
)
def test_explicit_args_pass_through(launcher, monkeypatch, args):
    sys.argv.extend(args)
    seen = []
    monkeypatch.setattr(runpy, "run_module", lambda *a, **kw: seen.append(sys.argv[1:]))
    launcher.launch()
    assert seen == [args]


def test_check_does_not_start_server(launcher, monkeypatch):
    sys.argv.append("--check")
    calls = []
    monkeypatch.setattr(launcher, "check", lambda: calls.append("check"))
    monkeypatch.setattr(launcher, "verify_files", lambda: calls.append("files"))
    monkeypatch.setattr(runpy, "run_module", lambda *a, **kw: pytest.fail("server started"))
    launcher.launch()
    assert calls == ["files", "check"]


def test_frequency_math_checks_lapack_result_and_vectors(launcher, monkeypatch):
    import numpy as np

    launcher.check_frequency_math(np)
    monkeypatch.setattr(np.linalg, "eigh", lambda matrix: (np.array([1.0, 3.0]), np.eye(2)))
    with pytest.raises(RuntimeError, match="线性代数"):
        launcher.check_frequency_math(np)


def test_bound_address_is_browser_target(launcher, monkeypatch, capsys, tmp_path):
    import uvicorn

    import molweave.server

    monkeypatch.setenv("MOLWEAVE_HOME", str(tmp_path))
    monkeypatch.setattr(molweave.server, "create_app", lambda home: None)
    monkeypatch.setenv("DISPLAY", ":0")
    opened = []
    listeners = []
    monkeypatch.setattr(webbrowser, "open", lambda url: opened.append(url) or False)

    def inspect_listener(self, sockets):
        listeners.append(sockets[0].getsockname())

    monkeypatch.setattr(uvicorn.Server, "run", inspect_listener)
    launcher.launch()
    [(host, port)] = listeners
    assert host == "127.0.0.1" and port > 0
    assert opened == [f"http://{host}:{port}/"]
    output = capsys.readouterr().out
    assert opened[0] in output and "Ctrl+C" in output
