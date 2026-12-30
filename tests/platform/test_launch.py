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


def test_local_previews_need_no_network_or_engine(launcher, monkeypatch, tmp_path):
    import socket
    import subprocess

    def forbidden(*args, **kwargs):
        pytest.fail("Offline startup check attempted a network connection or external process")

    monkeypatch.setenv("MOLWEAVE_HOME", str(tmp_path / "用户 数据"))
    monkeypatch.setattr(socket, "getaddrinfo", forbidden)
    monkeypatch.setattr(socket.socket, "connect", forbidden)
    monkeypatch.setattr(subprocess, "Popen", forbidden)
    launcher.check_local_previews()
    launcher.check_text_planning()
    launcher.check_distance_and_journal()
    launcher.check_solvent_preview()
    launcher.check_software_citation()
    launcher.check_csl()
    launcher.check_reference_trace()
    launcher.check_citing()
    launcher.check_stored()
    launcher.check_reading()
    launcher.check_conformer()
    launcher.check_gaussian_exchange()
    assert not list(tmp_path.iterdir())


def test_check_gaussian_exchange_rejects_drift(launcher, monkeypatch):
    from molweave.compute import _g09_exchange

    monkeypatch.setattr(_g09_exchange, "ROUTE", _g09_exchange.ROUTE.replace("5D", "6D"))
    with pytest.raises(RuntimeError, match="Gaussian 09"):
        launcher.check_gaussian_exchange()


def test_gaussian_thermo_check_rejects_missing_conflict(launcher, monkeypatch):
    from molweave import g09_thermo

    monkeypatch.setitem(g09_thermo._EXAMPLES, "conflict", g09_thermo._EXAMPLES["lesson"])
    with pytest.raises(RuntimeError, match="重复零点能"):
        launcher.check_gaussian_exchange()


def test_gaussian_input_check_rejects_missing_checkpoint_guard(launcher, monkeypatch):
    from molweave import g09_input

    monkeypatch.setitem(g09_input._EXAMPLES, "checkpoint", g09_input._EXAMPLES["water"])
    with pytest.raises(RuntimeError, match="未拒绝只读检查点"):
        launcher.check_gaussian_exchange()


def test_gaussian_combined_check_rejects_missing_conflict(launcher, monkeypatch):
    from molweave import g09_combined

    monkeypatch.setitem(g09_combined._EXAMPLES, "conflict", g09_combined._EXAMPLES["matched"])
    with pytest.raises(RuntimeError, match="构型冲突"):
        launcher.check_gaussian_exchange()


def test_gaussian_pair_check_rejects_swapped_other_structure(launcher, monkeypatch):
    from molweave import g09_pair

    monkeypatch.setitem(g09_pair._EXAMPLES, "different", g09_pair._EXAMPLES["rotated"])
    with pytest.raises(RuntimeError, match="优化末步与独立频率"):
        launcher.check_gaussian_exchange()


def test_conformer_check_rejects_method_drift(launcher, monkeypatch):
    from molweave.compute import _conformer_worker

    monkeypatch.setitem(_conformer_worker.SETTINGS, "method", "PBE")
    with pytest.raises(RuntimeError, match="构象复算"):
        launcher.check_conformer()


def test_reading_check_rejects_ai_for_imported_titles(launcher, monkeypatch):
    from molweave.literature import reading

    screen = reading.screen_titles

    def promoted(*args):
        result = screen(*args)
        result["rows"][0]["ai_eligible"] = True
        return result

    monkeypatch.setattr(reading, "screen_titles", promoted)
    with pytest.raises(RuntimeError, match="题名初筛"):
        launcher.check_reading()


def test_stored_check_rejects_automatic_promotion(launcher, monkeypatch):
    from molweave import curation

    original = curation.stored_view

    def promoted(ref):
        view = original(ref)
        view["options"][0]["usable"] = True
        return view

    monkeypatch.setattr(curation, "stored_view", promoted)
    with pytest.raises(RuntimeError, match="已存题录"):
        launcher.check_stored()


def test_citing_check_rejects_a_preview_with_wrong_sort(launcher, monkeypatch):
    from molweave.literature import citing

    original = citing.preview_citing

    def change(**kwargs):
        result = original(**kwargs)
        result["queries"][1]["params"]["sort"] = "invalid"
        return result

    monkeypatch.setattr(citing, "preview_citing", change)
    with pytest.raises(RuntimeError, match="被引"):
        launcher.check_citing()


def test_trace_preview_must_have_a_fixed_destination(launcher, monkeypatch):
    from molweave.literature import trace

    original = trace.preview_trace

    def modified(doi):
        view = original(doi)
        view["query"]["url"] = "https://example.invalid/"
        return view

    monkeypatch.setattr(trace, "preview_trace", modified)
    with pytest.raises(RuntimeError, match="追溯"):
        launcher.check_reference_trace()


@pytest.mark.parametrize(
    "changed",
    [
        {"id": "xtb-gfn2"},
        {"engines": ["xtb"]},
        {"convention": "reference"},
        {"solvent": "water"},
        {"solvent_zh": "水"},
    ],
)
def test_paired_example_must_keep_its_solvent_and_engine(launcher, monkeypatch, changed):
    from molweave import chemistry

    original = chemistry.alpb_xtb_plan
    monkeypatch.setattr(chemistry, "alpb_xtb_plan", lambda project: original(project) | changed)
    with pytest.raises(RuntimeError, match="ALPB"):
        launcher.check_solvent_preview()


@pytest.mark.parametrize("name", ["CITATION.cff", "MolWeave.ris", "MolWeave.enw", "MolWeave.bib"])
def test_citation_files_must_match_running_software(launcher, monkeypatch, name):
    from molweave import __version__, attribution

    files = attribution.software_files()
    # The version in the note may still be current while the actual record is stale.
    files[name] = files[name].replace(__version__.encode(), b"0.0.0-stale", 1)
    monkeypatch.setattr(attribution, "software_files", lambda: files)
    with pytest.raises(RuntimeError, match="软件引用"):
        launcher.check_software_citation()


@pytest.mark.parametrize("error", ["frame", "distance", "issn", "provider", "linking", "article_type"])
def test_reject_inconsistent_distance_and_journal_previews(launcher, monkeypatch, error):
    from molweave import ensemble, literature

    prepare = ensemble.prepare_distance_frames
    search = literature.preview_search

    def frames(*args, **kwargs):
        preview = prepare(*args, **kwargs)
        if error == "frame":
            preview["frames"] = preview["frames"][:-1]
        elif error == "distance":
            preview["distances_angstrom"] = [2.6, 2.8, 3.2]
        return preview

    def journal(*args, **kwargs):
        view = search(*args, **kwargs)
        if error == "issn":
            view.pop("journal_issn")
        elif error == "provider":
            view["queries"][-1].pop("journal_issn")
        elif error in ("linking", "article_type"):
            target = view["queries"][-1]["params"]
            old, new = (
                ("source.issn:", "source.issn_l:")
                if error == "linking"
                else ("article|review", "article")
            )
            target["filter"] = target["filter"].replace(old, new)
        return view

    monkeypatch.setattr(ensemble, "prepare_distance_frames", frames)
    monkeypatch.setattr(literature, "preview_search", journal)
    with pytest.raises(RuntimeError, match="自检失败"):
        launcher.check_distance_and_journal()


@pytest.mark.parametrize("error", ["precision", "page", "offset"])
def test_local_previews_detect_mixed_versions(launcher, monkeypatch, error):
    from molweave import chemistry, literature

    if error == "precision":
        old_plan = chemistry.relax_xtb_plan
        monkeypatch.setattr(chemistry, "relax_xtb_plan", lambda p, **options: old_plan(p))
    else:
        preview = {"page": 1 if error == "page" else 2, "queries": [{"params": {}}]}
        if error == "page":
            preview["queries"][0]["params"]["offset"] = 2
        monkeypatch.setattr(literature, "preview_search", lambda *args, **kwargs: preview)
    with pytest.raises(RuntimeError, match="自检失败"):
        launcher.check_local_previews()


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


def test_msd_self_check_catches_numerical_drift_and_lost_image_guard(launcher, monkeypatch):
    from molweave.ensemble import msd

    launcher.check_lammps_msd()
    with monkeypatch.context() as m:
        m.setitem(msd.EXAMPLES, "walk", msd.EXAMPLES["walk"].replace("11 1 1.5", "11 0 1.5"))
        with pytest.raises(RuntimeError, match="时间原点"):
            launcher.check_lammps_msd()
    monkeypatch.setitem(msd.EXAMPLES, "wrapped", msd.EXAMPLES["walk"])
    with pytest.raises(RuntimeError, match="镜像"):
        launcher.check_lammps_msd()
