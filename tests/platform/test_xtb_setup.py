"""Exercise the shipping opt-in assistant without any Internet or engine execution."""

import io
import json
import os
import sys
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace
from zipfile import ZipFile

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "packaging"), str(ROOT / "packaging/launch")]
import bundle
import xtb_setup as setup


@pytest.mark.parametrize(
    ("host", "abi", "bits", "build", "valid"),
    [
        ("", "win-amd64", 64, "windows-x64", True),
        ("AMD64", "win-amd64", 64, "windows-x64", True),
        ("x86_64", "win-amd64", 64, "windows-x64", True),
        ("ARM64", "win-amd64", 64, "windows-x64", False),
        ("", "win-arm64", 64, "windows-x64", False),
        ("AMD64", "win32", 32, "windows-x64", False),
        ("AMD64", "win-amd64", 32, "windows-x64", False),
        ("AMD64", "win-arm64", 64, "windows-x64", False),
        ("", "win-amd64", 64, "linux-x86_64", False),
    ],
)
def test_windows_interpreter_and_build_must_match(tmp_path, monkeypatch, host, abi, bits, build, valid):
    for key in ("PROCESSOR_ARCHITECTURE", "PROCESSOR_ARCHITEW6432"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setattr(setup, "ROOT", tmp_path)
    monkeypatch.setattr(setup, "sys", SimpleNamespace(platform="win32", maxsize=2 ** (bits - 1) - 1))
    monkeypatch.setattr(setup.platform, "machine", lambda: host)
    monkeypatch.setattr(setup.sysconfig, "get_platform", lambda: abi)
    (tmp_path / "BUILD.json").write_text(json.dumps({"target": build}))
    if valid:
        assert setup.target() == "windows-x64"
    else:
        with pytest.raises(ValueError):
            setup.target()


@pytest.fixture
def isolated(tmp_path, monkeypatch):
    root = tmp_path / "机理谱 测试"
    root.mkdir()
    store = root / ".molweave-xtb"
    lock = root / "XTB-LOCK.txt"
    for key, path in {
        "ROOT": root,
        "STORE": store,
        "STATE": store / "state.json",
        "LOCK": lock,
    }.items():
        monkeypatch.setattr(setup, key, path)
    monkeypatch.delenv(setup.ENV, raising=False)
    monkeypatch.setattr(setup, "target", lambda: "macos-arm64")
    monkeypatch.setattr(setup, "windows_profile_directory", lambda: root)
    lock.write_bytes((ROOT / "tests/ci/xtb-macos-arm64.txt").read_bytes())
    (root / "MANIFEST.json").write_text(json.dumps({lock.name: setup.digest(lock)}))

    def denied(*args, **kwargs):
        pytest.fail("unexpected network access or process")

    monkeypatch.setattr(setup, "build_opener", denied)
    monkeypatch.setattr(setup.subprocess, "run", denied)
    return root


def invoke(monkeypatch, command, *answers):
    monkeypatch.setattr(sys, "argv", ["xtb_setup.py", *([command] if command else [])])
    monkeypatch.setattr(sys, "stdin", io.StringIO("".join(a + "\n" for a in answers)))
    return setup.main()


@pytest.mark.parametrize("target", bundle.inputs.TARGETS)
def test_lock_and_helpers_follow_platform(target):
    items = {name: (data, executable) for name, data, executable in bundle.launchers(target)}
    lock = items["XTB-LOCK.txt"][0]
    assert items["xtb_setup.py"][0]
    records = list(setup.packages(lock, target))
    assert len(records) == {"windows-x64": 42, "linux-arm64": 45}.get(target, 4)
    assert any("tblite-0.8.0-" in url for url, _ in records)
    if target == "windows-x64":
        assert b"xtb_setup.py" in items["Setup-xTB.cmd"][0]
    else:
        assert items["setup-xtb.sh"][1]
    if target == "macos-arm64":
        assert items["Setup-xTB.command"] == items["setup-xtb.sh"]
    assert "xtb_setup.py" not in {name for name, _, _ in bundle.launchers("source")}


@pytest.mark.parametrize(
    ("command", "answers"),
    [
        ("", ()),
        ("--install", ()),
        ("--install", ("YES",)),
        ("--repair", ("INSTALL",)),
        ("--enable", ("DISABLE",)),
    ],
)
def test_not_confirmed_is_read_only(isolated, monkeypatch, command, answers):
    assert invoke(monkeypatch, command, *answers) == 2
    assert invoke(monkeypatch, "--status") == 0
    assert invoke(monkeypatch, "--python") == 1
    setup.activate()
    assert setup.ENV not in os.environ
    assert not setup.STORE.exists()


@pytest.mark.parametrize("mode", ["wrong-host", "insecure", "duplicate", "short-hash", "bad-target"])
def test_untrusted_lock_entries_rejected(mode):
    lock = (ROOT / "tests/ci/xtb-linux-x86_64.txt").read_bytes()
    bad = {
        "wrong-host": lock.replace(b"files.pythonhosted.org", b"files.pythonhosted.org.invalid"),
        "insecure": lock.replace(b"https://", b"http://"),
        "duplicate": lock + lock.splitlines()[1],
        "short-hash": lock.rstrip()[:-1],
        "bad-target": lock.replace(b"@WHEELS", b"@EXPLICIT"),
    }[mode]
    with pytest.raises(ValueError):
        list(setup.packages(bad, "linux-x86_64"))


def test_manifest_drift_stops_before_network(isolated, monkeypatch):
    setup.LOCK.write_bytes(setup.LOCK.read_bytes() + b"\n")
    with pytest.raises(ValueError, match="清单"):
        invoke(monkeypatch, "--install", "INSTALL")
    assert not setup.STORE.exists()


def fake_provision(prefix, work, system, locked):
    assert system == "macos-arm64" and len(locked) == 4
    exe = setup.python_path(prefix)
    exe.parent.mkdir(exist_ok=True)
    exe.write_bytes(b"test-only")
    exe.chmod(0o700)
    module = prefix / ("Lib" if os.name == "nt" else "lib/python3.11") / "site-packages/tblite"
    module.mkdir(parents=True)
    binary = "_libtblite.pyd" if os.name == "nt" else "_libtblite.so"
    for name in ("__init__.py", "interface.py", "library.py", binary):
        (module / name).write_bytes(b"fixture")


@pytest.mark.parametrize("damage", ["changed", "missing", "legacy"])
def test_offline_status_ignores_broken_binding_and_allows_recovery(isolated, monkeypatch, damage):
    monkeypatch.setattr(setup, "provision", fake_provision)
    assert invoke(monkeypatch, "--install", "INSTALL", "ENABLE") == 0
    state = setup.read_state()
    prefix = setup.STORE / state["active"]
    path = next(prefix.rglob("interface.py"))
    if damage == "legacy":
        receipt = prefix / "molweave-install.json"
        record = json.loads(receipt.read_bytes())
        del record["bindings"]
        receipt.write_text(json.dumps(record))
        assert invoke(monkeypatch, "--python") == 0
    if damage == "changed":
        path.write_bytes(b"corrupt")
    else:
        path.unlink()
    setup.activate()
    assert setup.ENV not in os.environ
    assert invoke(monkeypatch, "--python") == 1
    assert setup.read_state() == state
    path.write_bytes(b"fixture")
    assert invoke(monkeypatch, "--python") == 0


def test_repair_is_transactional_and_activation_is_separate(isolated, monkeypatch):
    monkeypatch.setattr(setup, "provision", fake_provision)
    assert invoke(monkeypatch, "--install", "INSTALL", "") == 0
    assert set(setup.read_state()) == {"latest"}
    setup.activate()
    assert setup.ENV not in os.environ
    assert invoke(monkeypatch, "--enable", "ENABLE") == 0
    state = setup.STATE.read_bytes()
    before = setup.installed(setup.read_state(), "active")
    assert before.is_file()
    assert invoke(monkeypatch, "--install", "INSTALL") == 0
    assert setup.STATE.read_bytes() == state
    monkeypatch.setenv(setup.ENV, "external")
    setup.activate()
    assert os.environ[setup.ENV] == "external"
    monkeypatch.delenv(setup.ENV)
    setup.activate()
    assert os.environ.pop(setup.ENV) == str(before)

    def fail(prefix, work, *args):
        (prefix / "partial").write_bytes(b"unfinished")
        raise ValueError("simulated failure")

    monkeypatch.setattr(setup, "provision", fail)
    with pytest.raises(ValueError, match="simulated"):
        invoke(monkeypatch, "--repair", "REPAIR")
    assert before.read_bytes() == b"test-only" and state == setup.STATE.read_bytes()
    assert len(list(setup.STORE.glob("env-*"))) == 1
    monkeypatch.setattr(setup, "provision", fake_provision)
    assert invoke(monkeypatch, "--repair", "REPAIR", "") == 0
    assert setup.installed(setup.read_state(), "active") == before
    assert setup.installed(setup.read_state(), "latest") != before
    assert invoke(monkeypatch, "--disable", "DISABLE") == 0
    assert before.is_file() and "active" not in setup.read_state()


def test_never_execute_untrusted_state(isolated, monkeypatch):
    setup.STORE.mkdir()
    setup.STATE.write_text('{"active":"../../fake"}')
    setup.activate()
    assert setup.ENV not in os.environ
    with pytest.raises(ValueError):
        invoke(monkeypatch, "--enable", "ENABLE")


def test_do_not_follow_redirects_or_trust_partial_bytes(isolated, monkeypatch):
    with pytest.raises(ValueError):
        setup.DirectOnly().redirect_request(None, None, 302, "", {}, "https://other.invalid")
    url = setup.PYPI + "sample.whl"
    response = io.BytesIO(b"corrupt")
    response.url = url
    monkeypatch.setattr(
        setup, "build_opener", lambda *a: SimpleNamespace(open=lambda *a, **kw: response)
    )
    with pytest.raises(ValueError, match="SHA-256"):
        setup.fetch(url, sha256(b"correct").hexdigest(), isolated / "bad.whl")


@pytest.mark.parametrize(
    "name", ["../escape.py", "/abs", "pkg/bad.pth", "pkg.data/x", "C:/abs", "pkg\\evil.py"]
)
def test_wheel_layout_is_strict(isolated, name):
    wheel = isolated / "wheel.zip"
    with ZipFile(wheel, "w") as z:
        z.writestr(name, b"test")
    with pytest.raises(ValueError, match="wheel"):
        setup.unpack_wheel(wheel, isolated / "site")


def test_environment_drops_online_settings_and_keys(isolated, monkeypatch):
    for key in ("CONDA_PREFIX", "PYTHONPATH", "HTTPS_PROXY", "MOLWEAVE_TEST_KEY", "PIP_INDEX_URL"):
        monkeypatch.setenv(key, "unused")
        assert key not in setup.clean_env(isolated)
    assert setup.clean_env(isolated)["HOME"] == str(isolated)


@pytest.mark.parametrize(
    ("target", "failure"),
    [
        ("windows-x64", "fetch"),
        ("windows-x64", "bad-link"),
        ("windows-x64", "bad-meta"),
        ("linux-arm64", "bad-meta"),
    ],
)
def test_mamba_tool_is_locked_and_explicit_packages_are_rechecked(
    isolated, monkeypatch, target, failure
):
    import tarfile

    subdir, member, checksum = setup.MAMBA[target]
    assert len(checksum) == 64
    work = isolated / "暂存 测试"
    work.mkdir()
    prefix = isolated / "新环境"
    package = work / subdir / "test.conda"
    package.parent.mkdir()
    package.write_bytes(b"fixture")
    expected = setup.digest(package)

    def fake_fetch(url, digest, path):
        assert url == f"https://conda.anaconda.org/conda-forge/{subdir}/micromamba-2.10.0-1.tar.bz2"
        assert digest == checksum
        with tarfile.open(path, "w:bz2") as out:
            info = tarfile.TarInfo(member)
            info.size = 4
            out.addfile(info, io.BytesIO(b"test"))
        return path

    def fake_mamba(command, **kwargs):
        assert {
            "--no-rc",
            "--offline",
            "--skip-run-link-scripts",
            "--no-shortcuts",
            "--always-copy",
        } <= set(command)
        assert command[0].parent == work and kwargs["env"]["HOME"] == str(work)
        lock = command[command.index("--file") + 1].read_text().splitlines()
        if target == "windows-x64":
            cache = Path(kwargs["env"]["CONDA_PKGS_DIRS"])
            assert cache == work / "p" and setup.digest(cache / package.name) == expected
            assert lock == ["@EXPLICIT", setup.CONDA + subdir + "/test.conda#" + expected]
            if "--dry-run" in command:
                assert "--json" in command
                link = {"fn": "test.conda", "sha256": "bad" if failure == "bad-link" else expected}
                actions = {"LINK": [link], "FETCH": [link] if failure == "fetch" else []}
                return SimpleNamespace(
                    stdout=json.dumps({"success": True, "actions": actions}).encode()
                )
            assert failure == "bad-meta"
        else:
            assert "CONDA_PKGS_DIRS" not in kwargs["env"]
            assert lock == ["@EXPLICIT", package.as_uri() + "#" + expected]
        meta = prefix / "conda-meta"
        meta.mkdir(parents=True)
        (meta / "test.json").write_text(json.dumps({"fn": "test.conda", "sha256": "bad"}))

    monkeypatch.setattr(setup, "fetch", fake_fetch)
    monkeypatch.setattr(setup.subprocess, "run", fake_mamba)
    with pytest.raises(ValueError, match="conda" if failure == "bad-meta" else "离线"):
        setup.install_conda(target, prefix, work, [(package, expected)])
    assert prefix.exists() is (failure == "bad-meta")


def test_untrusted_windows_tool_digest_fails_before_extraction(isolated, monkeypatch):
    def corrupt(opener_url, **kwargs):
        stream = io.BytesIO(b"wrong binary")
        stream.url = opener_url
        return stream

    monkeypatch.setattr(setup, "build_opener", lambda *a: SimpleNamespace(open=corrupt))
    with pytest.raises(ValueError, match="SHA-256"):
        setup.install_conda("windows-x64", isolated / "env", isolated, [])
    assert not (isolated / "micromamba.exe").exists()


def test_no_symlink_into_existing_directory(isolated):
    target = isolated / "other"
    target.mkdir()
    try:
        setup.STORE.symlink_to(target, target_is_directory=True)
    except OSError:
        pytest.skip("OS does not permit creating symlinks")
    with pytest.raises(ValueError, match="链接"):
        setup.read_state()
    assert not list(target.iterdir())


def test_short_windows_scratch_preserves_unicode_prefix_and_cleans_failure(isolated, monkeypatch):
    scratch = isolated.parent / "mw 安装 临时"
    scratch.mkdir()
    local = isolated.parent / "Local"
    temporary = local / "Temp"
    temporary.mkdir(parents=True)
    monkeypatch.setattr(setup, "windows_local_app_data", lambda: local)
    monkeypatch.setattr(setup.tempfile, "tempdir", str(scratch))
    monkeypatch.setattr(setup, "target", lambda: "windows-x64")
    setup.LOCK.write_bytes((ROOT / "tests/ci/xtb-windows-x64.txt").read_bytes())
    (isolated / "MANIFEST.json").write_text(json.dumps({setup.LOCK.name: setup.digest(setup.LOCK)}))

    def fail(prefix, work, system, locked):
        assert prefix.parent == setup.STORE and "机理谱 测试" in str(prefix)
        assert work.parent == temporary.resolve() and str(work).isascii()
        assert not work.is_relative_to(setup.STORE)
        (work / "test.conda").write_bytes(b"fixture")
        raise ValueError("simulated")

    monkeypatch.setattr(setup, "provision", fail)
    with pytest.raises(ValueError, match="simulated"):
        setup.install()
    assert not list(scratch.iterdir()) and not list(setup.STORE.iterdir())
    assert not list(temporary.iterdir())


def test_windows_unicode_user_needs_ascii_work_dir_before_any_download(isolated, monkeypatch):
    monkeypatch.setattr(setup.tempfile, "tempdir", str(isolated))
    monkeypatch.setattr(setup, "windows_local_app_data", lambda: isolated)
    monkeypatch.setattr(setup, "target", lambda: "windows-x64")
    setup.LOCK.write_bytes((ROOT / "tests/ci/xtb-windows-x64.txt").read_bytes())
    (isolated / "MANIFEST.json").write_text(json.dumps({setup.LOCK.name: setup.digest(setup.LOCK)}))
    setup.STORE.mkdir()
    keep = setup.STORE / "env-existing"
    keep.mkdir()
    with pytest.raises(ValueError, match="短 ASCII"):
        setup.install()
    assert list(setup.STORE.iterdir()) == [keep]


def test_windows_private_ascii_fallback_is_cleaned_on_success(isolated, monkeypatch):
    monkeypatch.setattr(setup.tempfile, "tempdir", str(isolated))
    store = isolated.parent / "MW"
    store.mkdir()
    monkeypatch.setattr(setup, "STORE", store)
    monkeypatch.setattr(setup, "windows_local_app_data", lambda: pytest.fail("unnecessary query"))
    with setup.scratch_directory("windows-x64") as folder:
        assert Path(folder).parent == store.resolve() and str(folder).isascii()
        (Path(folder) / "cache.conda").touch()
    assert not list(store.iterdir())


def test_windows_known_folder_wide_api_releases_buffer(monkeypatch):
    import ctypes

    result = ctypes.create_unicode_buffer("C:\\Users\\测试\\AppData\\Local")
    freed = []

    def query(key, flags, token, output):
        assert flags == 0 and token is None
        ctypes.cast(output, ctypes.POINTER(ctypes.c_void_p))[0] = ctypes.addressof(result)
        return query.status

    def free(pointer):
        freed.append(pointer.value)

    def library(name, winmode):
        assert winmode == 0x800
        return SimpleNamespace(SHGetKnownFolderPath=query, CoTaskMemFree=free)

    monkeypatch.setattr(ctypes, "WinDLL", library, raising=False)
    query.status = 0
    assert setup.windows_local_app_data() == Path(result.value)
    query.status = -1
    with pytest.raises(OSError):
        setup.windows_local_app_data()
    assert freed == [ctypes.addressof(result)] * 2


@pytest.mark.parametrize("failure", ["open", "profile", "close", "none"])
def test_windows_process_profile_query_closes_only_its_token(monkeypatch, failure):
    import ctypes

    closed = []

    def current():
        return -1

    def acquire(process, access, output):
        assert process == -1 and access == 0x0008
        if failure == "open":
            return 0
        ctypes.cast(output, ctypes.POINTER(ctypes.c_void_p))[0] = 0x123456789
        return 1

    def query(token, buffer, size):
        assert token.value == 0x123456789
        assert ctypes.cast(size, ctypes.POINTER(ctypes.c_uint32))[0] == len(buffer)
        if failure == "profile":
            return 0
        buffer.value = "C:\\\\Users\\\\example"
        return 1

    def close(token):
        closed.append(token.value)
        return failure != "close"

    def library(name, winmode, use_last_error):
        assert winmode == 0x800 and use_last_error
        return {
            "kernel32": SimpleNamespace(GetCurrentProcess=current, CloseHandle=close),
            "advapi32": SimpleNamespace(OpenProcessToken=acquire),
            "userenv": SimpleNamespace(GetUserProfileDirectoryW=query),
        }[name]

    monkeypatch.setattr(ctypes, "WinDLL", library, raising=False)
    monkeypatch.setattr(ctypes, "get_last_error", lambda: 5, raising=False)
    monkeypatch.setattr(ctypes, "WinError", lambda code: OSError(code, "fixture"), raising=False)
    if failure == "none":
        assert setup.windows_profile_directory() == Path("C:\\\\Users\\\\example")
    else:
        with pytest.raises(OSError):
            setup.windows_profile_directory()
    assert closed == ([] if failure == "open" else [0x123456789])


@pytest.mark.parametrize("leaf", ["AppData/Local/Temp", "AppData/Local", "."])
def test_windows_profile_survives_redirected_home_and_temp(isolated, monkeypatch, leaf):
    profile = isolated.parent / "profile"
    directory = profile / leaf
    directory.mkdir(parents=True)
    for key in ("HOME", "USERPROFILE", "TEMP", "TMP", "TMPDIR"):
        monkeypatch.setenv(key, str(isolated))
    monkeypatch.setattr(setup, "windows_profile_directory", lambda: profile)
    monkeypatch.setattr(setup, "windows_local_app_data", lambda: pytest.fail("unexpected fallback"))
    monkeypatch.setattr(setup.tempfile, "gettempdir", lambda: pytest.fail("unsafe global fallback"))
    with setup.scratch_directory("windows-x64") as folder:
        assert Path(folder).parent == directory and str(folder).isascii()
    assert not list(directory.iterdir())


def test_windows_failed_selection_prints_only_anonymous_diagnostics(isolated, monkeypatch, capsys):
    def fail():
        error = OSError("private detail " + str(isolated))
        error.winerror = 5
        raise error

    monkeypatch.setattr(setup, "windows_profile_directory", fail)
    monkeypatch.setattr(setup, "windows_local_app_data", fail)
    setup.STORE.mkdir()
    with pytest.raises(ValueError, match="ASCII"), setup.scratch_directory("windows-x64"):
        pytest.fail("expected rejection")
    log = capsys.readouterr().err
    assert "source=profile phase=query" in log and "winerror=5" in log
    assert "source=installation phase=path" in log and "ascii=False" in log
    assert "private detail" not in log and str(isolated) not in log and "机理谱" not in log


def test_windows_ignores_redirected_root_and_never_enters_shared_temp(isolated, monkeypatch):
    profile = isolated.parent / "profile"
    local = profile / "AppData/Local"
    local.mkdir(parents=True)
    shared = isolated.parent / "shared"
    shared.mkdir()
    try:
        (local / "Temp").symlink_to(shared, target_is_directory=True)
    except OSError:
        pytest.skip("OS does not permit creating symlinks")
    monkeypatch.setattr(setup, "windows_profile_directory", lambda: profile)
    with setup.scratch_directory("windows-x64") as folder:
        assert Path(folder).parent == local
    assert not list(shared.iterdir())
