"""Exercise actual subprocess isolation with a test-only Python stand-in, never a real engine."""

import errno
import json
import os
import subprocess
import sys
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace

import pytest

from molweave.solid import _process, _run, capabilities, run_calculation


def no_start(*_args, **_kwargs):
    pytest.fail("Unexpected subprocess")


@pytest.fixture
def playback(monkeypatch, configured):
    # Intercept just the executable for the tests. All other arguments, cwd, fds, env,
    # timeout and cleanup are exercised against a real local child process.
    popen = subprocess.Popen
    monkeypatch.setenv("TEST_PRIVATE_VALUE", "must not inherit")
    monkeypatch.setenv("CP2K_DATA_DIR", "must not inherit")

    def install(text, *, code=0, diag="", delay=0):
        seen = []
        script = f"""
import os, pathlib, sys, time
assert sys.argv[1:] == ['-i', 'input.inp']
assert os.environ['OMP_NUM_THREADS'] == '1' and os.environ['OPENBLAS_NUM_THREADS'] == '1'
assert 'TEST_PRIVATE_VALUE' not in os.environ
assert 'MOLWEAVE_CP2K_EXE' not in os.environ
assert pathlib.Path(os.environ['HOME']).resolve() == pathlib.Path.cwd()
assert pathlib.Path(os.environ['CP2K_DATA_DIR']).resolve() == pathlib.Path({str(configured)!r}).resolve()
pathlib.Path('scratch.wfn').write_bytes(b'not for export')
sys.stdout.buffer.write({text.encode()!r})
sys.stdout.flush()
sys.stderr.buffer.write({diag.encode()!r})
sys.stderr.flush()
time.sleep({delay})
sys.exit({code})
"""

        def child(args, **kwargs):
            if args[0].lower().endswith("taskkill.exe"):
                return popen(args, **kwargs)
            assert args == [str(Path(sys.executable).resolve()), "-i", "input.inp"]
            assert kwargs["shell"] is False and kwargs["stdin"] == subprocess.DEVNULL
            cwd = kwargs["cwd"]
            seen.append((cwd, (cwd / "input.inp").read_bytes()))
            return popen([sys.executable, "-I", "-B", "-c", script, *args[1:]], **kwargs)

        monkeypatch.setattr(subprocess, "Popen", child)
        return seen

    return install


def test_no_auto_launch(monkeypatch):
    monkeypatch.setattr(subprocess, "Popen", no_start)
    for exe in ("", "cp2k", "../cp2k", "//server/unsafe", "C:local", "cp2k --version"):
        monkeypatch.setenv("MOLWEAVE_CP2K_EXE", exe)
        cap = capabilities()["cp2k"]
        assert cap["available"] is False and "MOLWEAVE_CP2K_EXE" in cap["detail"]
    monkeypatch.setenv("MOLWEAVE_CP2K_EXE", str(Path(sys.executable).resolve()))
    assert capabilities()["cp2k"]["available"] is True
    for data in ("relative", "//server/data", sys.executable):
        monkeypatch.setenv("MOLWEAVE_CP2K_DATA", data)
        assert not capabilities()["cp2k"]["available"]


def test_missing_configuration(project):
    p, plan, out, decks = project()
    with pytest.raises(RuntimeError, match="MOLWEAVE_CP2K_EXE"):
        run_calculation(p, plan, out, inputs=decks)
    assert not list(out.iterdir())


def test_static_libraries(configured, project, monkeypatch):
    monkeypatch.setattr(subprocess, "Popen", no_start)
    (configured / "dftd3.dat").unlink()
    assert capabilities()["cp2k"]["available"]
    p, plan, out, decks = project(d3=True)
    with pytest.raises(RuntimeError, match="dftd3.dat"):
        run_calculation(p, plan, out, inputs=decks)
    (configured / "BASIS_MOLOPT").unlink()
    assert not capabilities()["cp2k"]["available"]


@pytest.mark.parametrize("d3", [False, True])
def test_real_subprocess_with_stub(d3, project, playback, modern):
    seen = playback(modern)
    p, plan, out, decks = project(d3=d3, systems=2)
    snapshot = deepcopy(p)
    batch = run_calculation(p, plan, out, inputs=decks[::-1])
    assert [r["system_id"] for r in batch["results"]] == ["s1", "s2"]
    assert not batch["warnings"] and p == snapshot
    assert len(seen) == len(decks)
    for r, (work, payload), deck in zip(batch["results"], seen, decks):
        assert r["status"] == "success" and r["energy_eh"] == -8.1
        assert r["method"] == plan["method"] and r["basis"] == plan["basis"]
        assert payload == deck.read_bytes() and b"&FORCES ON" in payload
        assert (b"dftd3.dat" in payload) == d3
        assert sha256(payload).hexdigest() == r["input_sha256"]
        assert not work.exists()
    assert len(batch["files"]) == 4 and {f["path"] for f in batch["files"]} == {
        f.name for f in out.iterdir()
    }
    for f in batch["files"]:
        content = (out / f["path"]).read_bytes()
        assert sha256(content).hexdigest() == f["sha256"]
        if f["kind"] == "log":
            assert content == modern.encode()
        else:
            assert json.loads(content) in batch["results"]


@pytest.mark.parametrize(
    "problem",
    [
        "append",
        "newline",
        "filename",
        "relative",
        "wrong_engine",
        "stale",
        "plan",
        "cell",
        "unselected",
        "missing",
        "duplicate",
        "unsafe_sid",
        "nonperiodic",
        "charge",
        "not_ready",
        "oversize",
        "empty",
    ],
)
def test_never_start_unverified_inputs(project, configured, monkeypatch, problem):
    monkeypatch.setattr(subprocess, "Popen", no_start)
    p, plan, out, inputs = project(systems=2)
    path = inputs[-1]
    engine = "cp2k"
    if problem == "append":
        path.write_bytes(path.read_bytes() + b"@INCLUDE outside\n")
    elif problem == "newline":
        path.write_bytes(path.read_bytes().replace(b"\n", b"\r\n"))
    elif problem == "filename":
        inputs[-1] = path.rename(path.with_name("another.inp"))
    elif problem == "relative":
        inputs[-1] = Path(path.name)
    elif problem == "wrong_engine":
        engine = "gaussian"
    elif problem == "stale":
        p["structures"][0]["atoms"][0]["x"] += 0.01
    elif problem == "plan":
        plan["method"] = "unknown"
    elif problem == "cell":
        p["structures"][0]["cell"][0][0] += 1
    elif problem == "unselected":
        p["selected_plan_id"] = None
    elif problem == "missing":
        inputs.pop()
    elif problem == "duplicate":
        inputs[-1] = inputs[0]
    elif problem == "unsafe_sid":
        plan["system_ids"][0] = "../s1"
    elif problem == "nonperiodic":
        p["structures"][0]["periodic"] = False
    elif problem == "charge":
        p["systems"][0]["charge"] = 1
    elif problem == "not_ready":
        plan["ready"] = False
    elif problem == "oversize":
        path.write_bytes(b"x" * 300000)
    elif problem == "empty":
        path.write_bytes(b"")
    with pytest.raises(ValueError):
        run_calculation(p, plan, out, inputs=inputs, engine=engine)
    assert not list(out.iterdir())


@pytest.mark.parametrize("kind", ["file", "parent", "hardlink", "output"])
def test_reject_links(project, configured, monkeypatch, tmp_path, kind):
    monkeypatch.setattr(subprocess, "Popen", no_start)
    p, plan, out, inputs = project()
    path = inputs[0]
    link = tmp_path / "link"
    try:
        if kind == "parent":
            link.symlink_to(path.parent, target_is_directory=True)
            inputs[0] = link / path.name
        elif kind == "output":
            link.symlink_to(out, target_is_directory=True)
            out = link
        elif kind == "hardlink":
            os.link(path, link)
        else:
            path.rename(link)
            path.symlink_to(link)
    except OSError as exc:
        pytest.skip(f"Link creation unavailable on this filesystem: {exc}")
    with pytest.raises(ValueError):
        run_calculation(p, plan, out, inputs=inputs)


@pytest.mark.parametrize(
    "mode",
    [
        "nonzero",
        "fatal_diag",
        "timeout",
        "malformed",
        "wrong_atoms",
        "limits",
        "not_converged",
        "truncated",
    ],
)
def test_failed_process_never_produces_success(project, playback, modern, mode, monkeypatch):
    p, plan, out, decks = project()
    kwargs = {}
    text = modern
    if mode == "nonzero":
        kwargs["code"] = 9
    elif mode == "fatal_diag":
        kwargs["diag"] = "[ABORT] abnormal exit"
    elif mode == "timeout":
        kwargs["delay"] = 20
    elif mode == "malformed":
        text = "no log"
    elif mode == "wrong_atoms":
        text = modern.replace("Atoms: 2", "Atoms: 3")
    elif mode == "limits":
        monkeypatch.setattr(_process, "MAX_LOG", 128)
    elif mode == "not_converged":
        text = modern.replace("run converged", "run NOT converged")
    else:
        text = modern.split("PROGRAM ENDED")[0]
    seen = playback(text, **kwargs)
    data = run_calculation(p, plan, out, inputs=decks, timeout=1 if mode == "timeout" else 30)
    result = data["results"][0]
    assert result["status"] != "success" and not result["values"]
    assert "force_vectors_au" not in result and "energy_eh" not in result
    assert data["warnings"] and len(seen) == 1 and not seen[0][0].exists()
    if mode == "timeout":
        assert "超时" in result["summary"]
    if mode == "limits":
        assert (out / (decks[0].stem + ".out")).stat().st_size == 128


@pytest.mark.parametrize("state", ["gone", "live", "remaining_group", "denied", "linux"])
def test_stop_only_absorbs_darwin_eperm_for_a_reaped_vanished_group(monkeypatch, state):
    calls = []

    def killpg(pid, signum):
        assert pid == 123
        if not signum:
            assert proc.returncode == 0
        calls.append(signum)
        if signum or state == "denied":
            raise PermissionError(errno.EPERM, "test")
        if state == "gone":
            raise ProcessLookupError

    def wait(timeout):
        assert timeout > 0
        if state == "live":
            raise subprocess.TimeoutExpired("stand-in", timeout)
        proc.returncode = 0
        return 0

    monkeypatch.setattr(_process, "os", SimpleNamespace(name="posix", killpg=killpg))
    monkeypatch.setattr(_process, "signal", SimpleNamespace(SIGKILL=9))
    monkeypatch.setattr(
        _process, "sys", SimpleNamespace(platform="linux" if state == "linux" else "darwin")
    )
    proc = SimpleNamespace(pid=123, returncode=None, wait=wait)
    if state == "gone":
        _process._stop(proc)
    else:
        with pytest.raises(PermissionError):
            _process._stop(proc)
    assert calls == ([9] if state in {"live", "linux"} else [9, 0])


def test_output_collision_preserves_existing_and_removes_created(project, playback, modern):
    p, plan, out, inputs = project()
    old = out / (inputs[0].stem + "-result.json")
    old.write_bytes(b"keep")
    playback(modern)
    with pytest.raises(ValueError):
        run_calculation(p, plan, out, inputs=inputs)
    assert old.read_bytes() == b"keep" and list(out.iterdir()) == [old]


def test_gate_and_timeout_early_rejection(project, configured, monkeypatch):
    monkeypatch.setattr(subprocess, "Popen", no_start)
    p, plan, out, inputs = project()
    for timeout in [True, 0, 1000000, 0.1]:
        with pytest.raises(ValueError):
            run_calculation(p, plan, out, inputs=inputs, timeout=timeout)
    with _run._GATE, pytest.raises(RuntimeError, match="批次"):
        run_calculation(p, plan, out, inputs=inputs)


def test_agreement_with_authorized_workbench_and_export(playback, tmp_path):
    """End-to-end replay of the eight-atom measurement through the local workflow."""
    from zipfile import ZipFile

    from molweave import models, report, storage, workflow
    from molweave.examples import EXAMPLES

    src = Path(__file__).with_name("crystal-b-pbe.txt").read_text(encoding="utf-8")
    seen = playback(src)
    store = storage.Store(tmp_path / "workspace")
    example = next(e for e in EXAMPLES if e["systems"][0]["format"] == "poscar" and "硅" in e["name"])
    p = workflow.create(
        store, models.NewProject(**{k: v for k, v in example.items() if k != "description"})
    )
    p = workflow.select(store, p, models.PlanChoice(plan_id="cp2k-pbe"))
    with pytest.raises(storage.Forbidden):
        workflow.run(store, p, models.StartJob(engine="cp2k", consent=False))
    with pytest.raises(storage.Conflict):
        workflow.run(store, p, models.StartJob(engine="cp2k", consent=True, plan_id="stale"))
    p = workflow.import_log(store, p, models.ImportLog(engine="cp2k", text=src, system_id="s1"))
    assert not seen and p["results"][0]["source"] == "import"
    assert workflow.run(store, p, models.StartJob(engine="cp2k", consent=True, plan_id="cp2k-pbe"))
    assert len(seen) == 1
    saved = store.load(p["id"])
    assert [r["source"] for r in saved["results"]] == ["import", "cp2k"]
    assert all(r["status"] == "success" for r in saved["results"])
    entry = next(item for item in saved["files"] if item["kind"] == "inp")
    assert seen[0][1] == store.file(saved, entry).read_bytes()
    key = report.make_archive(store, saved)
    with ZipFile(store.exports(p["id"]) / (key + ".zip")) as z:
        assert z.testzip() is None
        files = z.namelist()
        assert any(name.endswith(".out") and z.read(name) == src.encode() for name in files)
        assert any(name.endswith(".log") and z.read(name) == src.encode() for name in files)
        assert len([name for name in files if name.endswith(".csv")]) >= 4
        assert "Eh/bohr" in z.read("report.html").decode("utf-8")
        assert not any(name.endswith(".wfn") for name in files)
