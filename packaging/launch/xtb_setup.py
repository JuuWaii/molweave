"""Opt-in local installer for an immutable, hash-locked tblite environment.

No import-time downloads, package discovery or execution. Never called from HTTP.
"""

import argparse
import hashlib
import json
import os
import platform
import re
import shutil
import stat
import subprocess
import sys
import sysconfig
import tarfile
import tempfile
import time
import venv
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path, PurePosixPath, PureWindowsPath
from urllib.error import URLError
from urllib.request import HTTPRedirectHandler, ProxyHandler, build_opener
from zipfile import BadZipFile, ZipFile

ROOT = Path(__file__).resolve().parent
STORE = ROOT / ".molweave-xtb"
LOCK = ROOT / "XTB-LOCK.txt"
STATE = STORE / "state.json"
ENV = "MOLWEAVE_XTB_PYTHON"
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
CONDA = "https://conda.anaconda.org/conda-forge/"
PYPI = "https://files.pythonhosted.org/packages/"
PROBE = """
import os, sys
from importlib.metadata import version
from pathlib import Path
if sys.version_info[:2] != (3, 11) or Path(sys.prefix) != Path(sys.argv[1]):
    raise RuntimeError("Unexpected interpreter")
if sys.platform == "win32":
    dlls = os.add_dll_directory(str(Path(sys.prefix)/"Library"/"bin"))
from tblite.interface import Calculator
if version("tblite") != "0.8.0":
    raise RuntimeError("Unexpected tblite version")
"""


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def target():
    platforms = {
        ("linux", "x86_64"): "linux-x86_64",
        ("linux", "aarch64"): "linux-arm64",
        ("linux", "arm64"): "linux-arm64",
        ("darwin", "arm64"): "macos-arm64",
        ("win32", "amd64"): "windows-x64",
        ("win32", "x86_64"): "windows-x64",
    }
    machine = platform.machine().lower()
    if sys.platform == "win32":
        # CPython 3.11 reads PROCESSOR_* for machine(). A clean launcher can
        # omit both variables. Independently require the interpreter's actual ABI.
        if sys.maxsize <= 2**32 or sysconfig.get_platform() != "win-amd64":
            raise ValueError("Windows 便携包需要 x64 Python。")
        machine = machine or "amd64"
    value = platforms.get((sys.platform, machine))
    if not value or json.loads((ROOT / "BUILD.json").read_bytes())["target"] != value:
        raise ValueError("请使用与本机架构相符的便携包。")
    if value == "macos-arm64" and int(platform.mac_ver()[0].split(".")[0]) < 15:
        raise ValueError("此版 tblite 需 macOS 15 或更高版本，可另行配置自备环境。")
    return value


def packages(data, system):
    lines = data.decode("ascii").splitlines()
    conda = system in MAMBA
    if len(lines) < 2 or lines[0] != ("@EXPLICIT" if conda else "@WHEELS"):
        raise ValueError("依赖清单类型不符。")
    if conda:
        subdir = MAMBA[system][0]
        pattern = re.escape(CONDA) + rf"(?:{subdir}|noarch)/[A-Za-z0-9_+.-]+\.(?:conda|tar\.bz2)"
    else:
        pattern = re.escape(PYPI) + r"[0-9a-f]{2}/[0-9a-f]{2}/[0-9a-f]{60}/[A-Za-z0-9_+.-]+\.whl"
    seen = set()
    for row in lines[1:]:
        url, _, checksum = row.partition("#")
        name = url.rsplit("/", 1)[-1]
        if (
            not re.fullmatch(pattern, url)
            or not re.fullmatch(r"[0-9a-f]{64}", checksum)
            or name.casefold() in seen
        ):
            raise ValueError("下载地址或 SHA-256 格式异常。")
        seen.add(name.casefold())
        yield url, checksum


class DirectOnly(HTTPRedirectHandler):
    def redirect_request(self, *args):
        raise ValueError("不接受下载重定向。")


def fetch(url, checksum, path):
    path.parent.mkdir(parents=True, exist_ok=True)
    opener = build_opener(ProxyHandler({}), DirectOnly())
    for retry in range(3):
        try:
            with opener.open(url, timeout=90) as src, path.open("wb") as out:
                if src.url != url:
                    raise ValueError("下载目标异常。")
                while chunk := src.read(1024 * 1024):
                    if out.tell() + len(chunk) > 128 * 1024 * 1024:
                        raise ValueError("下载大小超出限制。")
                    out.write(chunk)
            if digest(path) != checksum:
                raise ValueError(f"SHA-256 不符，已停止安装 {path.name}")
            return path
        except (URLError, TimeoutError, ConnectionError) as exc:
            if retry == 2:
                raise RuntimeError(f"无法下载 {path.name}，请检查网络和系统证书后重试。") from exc
            time.sleep(1 + retry)


def clean_env(work):
    keys = {"PATH", "SYSTEMROOT", "WINDIR", "COMSPEC", "PATHEXT", "SYSTEMDRIVE", "PROGRAMDATA"}
    env = {k: v for k, v in os.environ.items() if k.upper() in keys}
    for key in (
        "HOME",
        "USERPROFILE",
        "APPDATA",
        "LOCALAPPDATA",
        "TEMP",
        "TMP",
        "TMPDIR",
        "XDG_CACHE_HOME",
    ):
        env[key] = str(work)
    env.update(OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1")
    return env


def install_conda(system, prefix, work, archives):
    subdir, member, checksum = MAMBA[system]
    url = f"{CONDA}{subdir}/micromamba-2.10.0-1.tar.bz2"
    archive = fetch(url, checksum, work / "tool.tar.bz2")
    tool = work / Path(member).name
    with tarfile.open(archive) as tar:
        entry = tar.getmember(member)
        if not entry.isfile():
            raise ValueError("安装工具格式错误。")
        tool.write_bytes(tar.extractfile(entry).read())
    tool.chmod(0o700)
    env = clean_env(work)
    lock = work / "explicit.txt"
    if system == "windows-x64":
        # micromamba 2.10 expands every URL into its cache path. A file URI
        # repeats the entire staging path, including percent-encoded Unicode.
        # Seed its supported flat archive cache and preserve the locked upstream
        # URLs as identities. Require a zero-download plan before linking.
        cache = work / "p"
        cache.mkdir()
        env["CONDA_PKGS_DIRS"] = str(cache)
        entries = []
        for path, checksum in archives:
            url = CONDA + path.parent.name + "/" + path.name
            entries.append(f"{url}#{checksum}\n")
            path.rename(cache / path.name)
    else:
        entries = [f"{p.as_uri()}#{h}\n" for p, h in archives]
    lock.write_bytes(("@EXPLICIT\n" + "".join(entries)).encode("ascii"))
    command = [
        tool,
        "--no-rc",
        "-r",
        work / "mamba",
        "create",
        "--offline",
        "--no-pyc",
        "--skip-run-link-scripts",
        "--no-shortcuts",
        "--always-copy",
        "-y",
        "--prefix",
        prefix,
        "--file",
        lock,
    ]
    options = {"cwd": work, "env": env, "stdin": subprocess.DEVNULL, "timeout": 600}
    if system == "windows-x64":
        plan = subprocess.run(
            [*command, "--dry-run", "--json"], stdout=subprocess.PIPE, check=True, **options
        )
        report = json.loads(plan.stdout)
        actions = report.get("actions", {})
        links = actions.get("LINK", [])
        if (
            report.get("success") is not True
            or actions.get("FETCH")
            or len(links) != len(archives)
            or {r["fn"]: r["sha256"] for r in links} != {p.name: h for p, h in archives}
        ):
            raise ValueError("离线依赖缓存不完整，已停止安装。")
    subprocess.run(command, stdout=subprocess.DEVNULL, check=True, **options)
    records = [json.loads(p.read_bytes()) for p in (prefix / "conda-meta").glob("*.json")]
    if {r["fn"]: r["sha256"] for r in records} != {p.name: h for p, h in archives}:
        raise ValueError("已安装的 conda 依赖清单不符。")


def unpack_wheel(path, site):
    # The four reviewed wheels need no .data relocation, scripts or .pth hooks.
    with ZipFile(path) as archive:
        for entry in archive.infolist():
            name = entry.filename
            p = PurePosixPath(name)
            if (
                not name
                or p.is_absolute()
                or ".." in p.parts
                or "\\" in name
                or ":" in name
                or PureWindowsPath(name).is_reserved()
                or stat.S_ISLNK(entry.external_attr >> 16)
                or name.endswith((".pth", ".pyc"))
                or ".data/" in name
            ):
                raise ValueError("wheel 布局未经审查。")
            if not entry.is_dir():
                dest = site / p
                dest.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(entry) as src, dest.open("xb") as out:
                    shutil.copyfileobj(src, out)


def python_path(prefix):
    # Keep the final symlink: resolving it would skip the private venv.
    return prefix / ("python.exe" if os.name == "nt" else "bin/python")


def binding_hashes(prefix):
    """Check the locked Python binding without importing it or launching a process."""
    lib = "Lib" if os.name == "nt" else "lib/python3.11"
    module = prefix / lib / "site-packages/tblite"
    binaries = list(module.glob("_libtblite*.pyd" if os.name == "nt" else "_libtblite*.so"))
    files = [module / name for name in ("__init__.py", "interface.py", "library.py")]
    files.extend(binaries)
    if len(binaries) != 1 or any(not p.is_file() or p.resolve() != p for p in files):
        raise ValueError("tblite 文件不完整，请运行 Setup-xTB 修复环境。")
    return {p.name: digest(p) for p in files}


def provision(prefix, work, system, locked):
    def get(item):
        url, checksum = item
        directory, name = url.split("/")[-2:]
        return fetch(url, checksum, work / directory / name), checksum

    with ThreadPoolExecutor(4) as pool:
        archives = list(pool.map(get, locked))
    print(f"已验证 {len(archives)} 个依赖的 SHA-256，正在创建独立环境。", flush=True)
    if system in MAMBA:
        install_conda(system, prefix, work, archives)
    else:
        venv.EnvBuilder(symlinks=True, with_pip=False).create(prefix)
        for path, _ in archives:
            unpack_wheel(path, prefix / "lib/python3.11/site-packages")
    subprocess.run(
        [python_path(prefix), "-IB", "-c", PROBE, prefix],
        cwd=work,
        env=clean_env(work),
        stdin=subprocess.DEVNULL,
        check=True,
        timeout=60,
    )


def local_directory(path):
    # In particular, do not follow a substituted junction on Windows.
    return path.is_dir() and path.resolve() == path


def read_state():
    if not STORE.exists() and not STORE.is_symlink():
        return {}
    if not local_directory(STORE) or STATE.is_symlink():
        raise ValueError("安装目录或状态文件为链接，请改用本地全新解压目录。")
    if not STATE.exists():
        return {}
    if not STATE.is_file() or STATE.stat().st_size > 1024:
        raise ValueError("安装状态异常，请使用新的解压目录。")
    state = json.loads(STATE.read_bytes())
    if not isinstance(state, dict) or any(
        k not in {"latest", "active"}
        or not isinstance(v, str)
        or not re.fullmatch(r"env-[a-z0-9_]{8}", v)
        for k, v in state.items()
    ):
        raise ValueError("已安装环境的状态异常，请使用新的解压目录。")
    return state


def save_state(state):
    with tempfile.TemporaryDirectory(dir=STORE) as tmp:
        new = Path(tmp) / "state.json"
        new.write_bytes(json.dumps(state).encode("ascii"))
        new.replace(STATE)


def installed(state, key):
    if key not in state:
        return None
    prefix = STORE / state[key]
    receipt = prefix / "molweave-install.json"
    exe = python_path(prefix)
    if (
        not local_directory(prefix)
        or not exe.is_file()
        or not exe.resolve().is_relative_to(prefix)
        and exe.resolve() != (ROOT / "runtime/bin/python3.11")
        or not os.access(exe, os.X_OK)
        or not receipt.is_file()
        or receipt.is_symlink()
        or receipt.stat().st_size > 65536
    ):
        return None
    try:
        record = json.loads(receipt.read_bytes())
        expected = {"prefix": str(prefix), "lock": digest(LOCK), "python": digest(exe)}
        bindings = binding_hashes(prefix)
        # v0.3 receipts have no binding hashes. Still require the files to be present.
        if record != expected and record != {**expected, "bindings": bindings}:
            return None
    except (ValueError, OSError, RuntimeError):
        return None
    return exe


def activate():
    """Called only by the portable launcher. Never execute an interpreter here."""
    if ENV in os.environ:
        return
    try:
        state = read_state()
        exe = installed(state, "active")
        if exe:
            os.environ[ENV] = str(exe)
        elif "active" in state:
            print("xTB 未启用，请运行 Setup-xTB 修复环境。", file=sys.stderr)
    except (ValueError, OSError, RuntimeError):
        print("已忽略异常的 xTB 配置。", file=sys.stderr)


def windows_profile_directory():
    """Read only the current process profile, independently of USERPROFILE."""
    import ctypes

    kernel = ctypes.WinDLL("kernel32", winmode=0x800, use_last_error=True)
    process = kernel.GetCurrentProcess
    process.argtypes = ()
    process.restype = ctypes.c_void_p
    close = kernel.CloseHandle
    close.argtypes = (ctypes.c_void_p,)
    close.restype = ctypes.c_int32
    acquire = ctypes.WinDLL("advapi32", winmode=0x800, use_last_error=True).OpenProcessToken
    acquire.argtypes = (ctypes.c_void_p, ctypes.c_uint32, ctypes.POINTER(ctypes.c_void_p))
    acquire.restype = ctypes.c_int32
    query = ctypes.WinDLL("userenv", winmode=0x800, use_last_error=True).GetUserProfileDirectoryW
    query.argtypes = (ctypes.c_void_p, ctypes.c_wchar_p, ctypes.POINTER(ctypes.c_uint32))
    query.restype = ctypes.c_int32
    token = ctypes.c_void_p()
    if not acquire(process(), 0x0008, ctypes.byref(token)):  # TOKEN_QUERY
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        buffer = ctypes.create_unicode_buffer(32768)
        size = ctypes.c_uint32(len(buffer))
        if not query(token, buffer, ctypes.byref(size)):
            raise ctypes.WinError(ctypes.get_last_error())
        return Path(buffer.value)
    finally:
        # GetCurrentProcess returns a pseudo handle. Only close the opened token.
        if not close(token):
            raise ctypes.WinError(ctypes.get_last_error())


def windows_local_app_data():
    # Fallback for redirected user folders. Do not request folder creation.
    import ctypes
    from uuid import UUID

    guid = UUID("F1B32785-6FBA-4FCF-9D55-7B8E7F157091")  # FOLDERID_LocalAppData
    key = (ctypes.c_ubyte * 16).from_buffer_copy(guid.bytes_le)
    pointer = ctypes.c_void_p()
    get = ctypes.WinDLL("shell32", winmode=0x800).SHGetKnownFolderPath
    get.argtypes = (ctypes.c_void_p, ctypes.c_uint32, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p))
    get.restype = ctypes.c_int32
    free = ctypes.WinDLL("ole32", winmode=0x800).CoTaskMemFree
    free.argtypes = (ctypes.c_void_p,)
    free.restype = None
    try:
        if get(ctypes.byref(key), 0, None, ctypes.byref(pointer)) or not pointer.value:
            raise OSError("无法获取本机用户临时目录。")
        return Path(ctypes.wstring_at(pointer))
    finally:
        free(pointer)


def scratch_diagnostic(source, phase, path=None, error=None):
    # No paths, user names, exception text, environment values or Windows handles.
    length = len(str(path)) if path is not None else "-"
    ascii_only = str(path).isascii() if path is not None else "-"
    code = getattr(error, "winerror", None)
    return f"xTB source={source} phase={phase} chars={length} ascii={ascii_only} winerror={code}"


def windows_scratch_roots(diagnostics):
    # TEMP and USERPROFILE may both be overridden by the launcher. Never
    # fall back to a shared machine-wide temp directory.
    try:
        profile = windows_profile_directory()
    except OSError as error:
        diagnostics.append(scratch_diagnostic("profile", "query", error=error))
    else:
        local = profile / "AppData" / "Local"
        yield "profile-temp", local / "Temp"
        yield "profile-local", local
        yield "profile", profile
    yield "installation", STORE
    try:
        local = windows_local_app_data()
    except OSError as error:
        diagnostics.append(scratch_diagnostic("known-folder", "query", error=error))
    else:
        yield "known-temp", local / "Temp"
        yield "known-local", local


@contextmanager
def scratch_directory(system):
    if system != "windows-x64":
        with tempfile.TemporaryDirectory(prefix="m", dir=STORE) as folder:
            yield folder
        return
    # 2.10 passes a narrow filename to libarchive. Check the physical path:
    # micromamba canonicalizes cache locations and can expand 8.3 aliases.
    diagnostics = []
    for source, candidate in windows_scratch_roots(diagnostics):
        try:
            root = candidate.resolve(strict=True)
        except (OSError, RuntimeError) as error:
            diagnostics.append(scratch_diagnostic(source, "resolve", candidate, error))
            continue
        # Reject drive roots, redirected junctions, UNC and comma-separated
        # cache paths. The longest locked member takes another 184 characters.
        if (
            not root.is_dir()
            or root != candidate
            or root == root.parent
            or not str(root).isascii()
            or "," in str(root)
            or os.name == "nt"
            and (root.anchor.startswith("\\\\") or len(str(root)) > 60)
        ):
            diagnostics.append(scratch_diagnostic(source, "path", root))
            continue
        try:
            temp = tempfile.TemporaryDirectory(prefix="m", dir=root)
        except OSError as error:
            diagnostics.append(scratch_diagnostic(source, "create", root, error))
            continue
        try:
            with temp as folder:
                yield folder
        except Exception as error:
            print(scratch_diagnostic(source, "provision", root, error), file=sys.stderr)
            raise
        return
    print("\n".join(diagnostics), file=sys.stderr)
    raise ValueError(
        "找不到可写的短 ASCII 暂存目录。请将便携包完整解压到本机短英文路径"
        "（如 C:\\MW），再运行 Setup-xTB。原环境保持不变。"
    )


def install():
    system = target()
    data = LOCK.read_bytes()
    manifest = json.loads((ROOT / "MANIFEST.json").read_bytes())
    if hashlib.sha256(data).hexdigest() != manifest[LOCK.name]:
        raise ValueError("安装清单与便携包不一致，请重新解压可信 ZIP。")
    locked = list(packages(data, system))
    STORE.mkdir(mode=0o700, exist_ok=True)
    if not local_directory(STORE):
        raise ValueError("请使用本地安装目录。")
    # Conda prefixes and venv paths are not relocatable. Build at the final
    # unique path, then publish only the small state file after a successful probe.
    prefix = Path(tempfile.mkdtemp(prefix="env-", dir=STORE))
    try:
        with scratch_directory(system) as tmp:
            provision(prefix, Path(tmp).resolve(), system, locked)
        if digest(LOCK) != manifest[LOCK.name]:
            raise ValueError("安装期间清单发生更改。")
        record = {"prefix": str(prefix), "lock": digest(LOCK), "python": digest(python_path(prefix))}
        record["bindings"] = binding_hashes(prefix)
        (prefix / "molweave-install.json").write_bytes(json.dumps(record).encode("ascii"))
        return prefix.name
    except BaseException:
        shutil.rmtree(prefix, ignore_errors=True)
        raise


def prompt(message):
    try:
        return input(message).strip()
    except EOFError:
        return ""


def main():
    parser = argparse.ArgumentParser(description="可选 GFN2-xTB 环境管理。默认不联网。")
    group = parser.add_mutually_exclusive_group()
    for key in ("install", "enable", "disable", "repair", "status", "python"):
        group.add_argument("--" + key, dest="action", action="store_const", const=key.upper())
    args = parser.parse_args()
    state = read_state()
    current = installed(state, "latest")
    active = current if state.get("active") == state.get("latest") else installed(state, "active")
    if args.action == "STATUS":
        print(
            json.dumps(
                {"installed": bool(current), "enabled": bool(active), "external": ENV in os.environ}
            )
        )
        return 0
    if args.action == "PYTHON":
        if active:
            print(active)
            return 0
        return 1
    print("MolWeave 机理谱 · MolWeave contributors · https://github.com/JuuWaii/molweave")
    print("可选环境 tblite 0.8.0", "已启用" if active else ("已安装" if current else "未启用"))
    if ENV in os.environ:
        print(f"启动时优先使用外部设置 {ENV}，本助手不会更改它。")
    print("INSTALL 安装或复用，ENABLE 启用，DISABLE 停用，REPAIR 新建环境并保留旧环境。")
    print(
        "安装或修复会从",
        "conda-forge（含 micromamba）"
        if os.name == "nt"
        or sys.platform == "linux"
        and platform.machine().lower() in {"aarch64", "arm64"}
        else "PyPI 文件站",
        "下载锁定依赖，核验 SHA-256 并运行导入自检。",
    )
    print("不会发送分子、调用计算或修改系统 Python。下载内容适用上游许可，见 THIRD_PARTY.md。")
    action = prompt(f"输入 {args.action or '上述英文指令'} 确认，回车取消 > ")
    if (
        not action
        or (args.action and action != args.action)
        or action not in {"INSTALL", "ENABLE", "DISABLE", "REPAIR"}
    ):
        print("已取消。")
        return 2
    if action == "DISABLE":
        if "active" in state:
            del state["active"]
            save_state(state)
        print("已停用助手环境，重启工作台后生效。")
        return 0
    if action == "REPAIR" or (action == "INSTALL" and not current):
        state["latest"] = install()
        save_state(state)
        current = installed(state, "latest")
    if not current:
        raise ValueError("没有已验证的环境，请先安装或修复。")
    if active == current:
        print("已启用，未重复安装。")
        return 0
    if action != "ENABLE" and prompt("安装完成。另输入 ENABLE 启用，回车仅保留安装 > ") != "ENABLE":
        print("启用设置未改变。")
        return 0
    state["active"] = state["latest"]
    save_state(state)
    print("已启用，请重新启动同目录工作台。每次计算仍需单独确认。")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("操作已中止。", file=sys.stderr)
        sys.exit(2)
    except (
        OSError,
        ValueError,
        KeyError,
        TypeError,
        RuntimeError,
        subprocess.SubprocessError,
        tarfile.TarError,
        BadZipFile,
    ) as error:
        print("操作失败，原程序保留。请检查磁盘、网络、路径和权限后重试。", file=sys.stderr)
        print(
            str(error) if isinstance(error, (ValueError, RuntimeError)) else type(error).__name__,
            file=sys.stderr,
        )
        sys.exit(1)
