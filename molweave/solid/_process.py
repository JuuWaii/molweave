"""Static administrator settings and a bounded, local CP2K command line."""

from __future__ import annotations

import errno
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

from ._log import MAX_LOG

_MAX_DIAG = 1024**2
_MAX_SCRATCH = 512 * 1024**2


def _local(path: Path) -> bool:
    if not path.is_absolute() or ".." in path.parts or str(path).startswith(("//", "\\\\")):
        return False
    if os.name == "nt":
        import ctypes

        if any(":" in part for part in path.parts[1:]) or path.is_reserved():
            return False
        # Also exclude mapped network drives.
        return ctypes.windll.kernel32.GetDriveTypeW(path.anchor) in (2, 3, 6)
    return True


def safe_path(path) -> bool:
    """Check existing application directories and inputs. Reject links and NT junctions."""
    if not isinstance(path, Path) or not _local(path):
        return False
    for p in (*reversed(path.parents), path):
        if (
            sys.platform == "darwin"
            and str(p) in ("/var", "/tmp")
            and p.resolve() == Path("/private") / p.name
        ):
            continue
        if p.is_symlink() or getattr(p.lstat(), "st_file_attributes", 0) & 0x400:
            return False
    return True


def _setting(key):
    path = Path(os.environ.get(key, ""))
    try:
        # Administrator-provided package-manager aliases may point to the installed binary.
        if _local(path):
            target = path.resolve(strict=True)
            if _local(target):
                return target
    except (OSError, RuntimeError, ValueError):
        pass
    raise RuntimeError(f"请管理员设置 {key} 为有效的本机绝对路径。")


def configuration(*, d3=False):
    exe = _setting("MOLWEAVE_CP2K_EXE")
    if (
        not exe.is_file()
        or not os.access(exe, os.X_OK)
        or (os.name == "nt" and exe.suffix.lower() != ".exe")
    ):
        raise RuntimeError("MOLWEAVE_CP2K_EXE 需指向可直接执行的 CP2K 命令行程序。")
    data = None
    if os.environ.get("MOLWEAVE_CP2K_DATA"):
        data = _setting("MOLWEAVE_CP2K_DATA")
        for filename in ("BASIS_MOLOPT", "GTH_POTENTIALS", *(("dftd3.dat",) if d3 else ())):
            p = data / filename
            if not p.is_file() or not os.access(p, os.R_OK):
                raise RuntimeError(f"MOLWEAVE_CP2K_DATA 缺少可读的 {filename}。")
    return exe, data


def capabilities() -> dict:
    try:
        _, data = configuration()
    except RuntimeError as exc:
        return {"cp2k": {"available": False, "detail": str(exc)}}
    detail = "已配置本机 CP2K，未启动探测，运行需逐次授权。"
    if data is None:
        detail += "将使用程序内置数据目录，也可指定 MOLWEAVE_CP2K_DATA。"
    elif not (data / "dftd3.dat").is_file():
        detail += "缺少 dftd3.dat，暂不可运行 D3。"
    return {"cp2k": {"available": True, "detail": detail}}


def _environment(exe, data, work):
    # Do not forward credentials, MPI launch parameters or dynamic-loader overrides.
    env = {k: os.environ[k] for k in ("SYSTEMROOT", "WINDIR", "SYSTEMDRIVE") if k in os.environ}
    search = [str(exe.parent)]
    if os.name == "nt":
        search.append(str(Path(env["SYSTEMROOT"]) / "System32"))
    else:
        search.append(os.defpath)
    env["PATH"] = os.pathsep.join(search)
    for key in ("HOME", "USERPROFILE", "TMPDIR", "TEMP", "TMP"):
        env[key] = str(work)
    for key in (
        "OMP_NUM_THREADS",
        "OMP_THREAD_LIMIT",
        "MKL_NUM_THREADS",
        "OPENBLAS_NUM_THREADS",
        "VECLIB_MAXIMUM_THREADS",
        "BLIS_NUM_THREADS",
    ):
        env[key] = "1"
    env.update(LC_ALL="C", OMP_STACKSIZE="64M")
    if data:
        env["CP2K_DATA_DIR"] = str(data)
    return env


def _linux_limits(pid):
    # Avoid preexec_fn in the threaded web service. Never raise a tighter existing limit.
    if sys.platform.startswith("linux"):
        import resource

        for key, limit in ((resource.RLIMIT_FSIZE, _MAX_SCRATCH), (resource.RLIMIT_AS, 8 * 1024**3)):
            try:
                soft, hard = resource.prlimit(pid, key)
                if soft == resource.RLIM_INFINITY or soft > limit:
                    resource.prlimit(pid, key, (limit, hard))
            except ProcessLookupError:
                return


def _stop(process):
    if os.name == "nt":
        if process.poll() is None:
            killer = Path(os.environ["SYSTEMROOT"]) / "System32" / "taskkill.exe"
            try:
                subprocess.run(
                    [str(killer), "/PID", str(process.pid), "/T", "/F"],
                    check=False,
                    shell=False,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=5,
                )
            except (OSError, subprocess.TimeoutExpired):
                pass
            if process.poll() is None:
                process.kill()
    else:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        except PermissionError as exc:
            # Darwin can return EPERM when the last group member exited between
            # poll() and killpg(). Reap it and require the group to be gone.
            if sys.platform != "darwin" or exc.errno != errno.EPERM or process.returncode is not None:
                raise
            try:
                process.wait(timeout=0.1)
            except subprocess.TimeoutExpired:
                raise exc from None
            try:
                os.killpg(process.pid, 0)
            except ProcessLookupError:
                return
            raise
    process.wait(timeout=5)


def _quota(work, out, err):
    if os.fstat(out.fileno()).st_size > MAX_LOG or os.fstat(err.fileno()).st_size > _MAX_DIAG:
        return "CP2K 输出超限，日志可能截断。"
    size = 0
    with os.scandir(work) as entries:
        for i, entry in enumerate(entries):
            try:
                size += entry.stat(follow_symlinks=False).st_size
            except FileNotFoundError:
                continue  # CP2K replaces restart files while running.
            if i >= 256 or size > _MAX_SCRATCH:
                return "CP2K 临时文件超出本机预算，已停止。"
    return ""


def execute(exe: Path, data: Path | None, work: Path, deadline: float, *, cancelled=None):
    """Run the canonical input once. Capture bytes from our own handles, never engine-supplied paths."""
    if cancelled is not None and cancelled():
        return b"", b"", "已取消本批 CP2K 计算。"
    if time.monotonic() >= deadline:
        return b"", b"", "批次超时，本项未启动。"
    with (work / "stdout").open("x+b") as out, (work / "stderr").open("x+b") as err:
        try:
            process = subprocess.Popen(
                [str(exe), "-i", "input.inp"],
                cwd=work,
                env=_environment(exe, data, work),
                shell=False,
                stdin=subprocess.DEVNULL,
                stdout=out,
                stderr=err,
                start_new_session=os.name != "nt",
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            )
        except OSError as exc:
            raise RuntimeError("无法启动 CP2K，请检查程序、依赖库与执行权限。") from exc
        failure = ""
        try:
            _linux_limits(process.pid)
            while process.poll() is None:
                if cancelled is not None and cancelled():
                    failure = "已取消本批 CP2K 计算。"
                    break
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    failure = "CP2K 运行超时，已中止。"
                    break
                failure = _quota(work, out, err)
                if failure:
                    break
                time.sleep(min(0.05, remaining))
        finally:
            if process.returncode is None or os.name != "nt":
                _stop(process)
        failure = failure or _quota(work, out, err)
        if process.returncode and not failure:
            failure = f"CP2K 异常退出（代码 {process.returncode}），请检查数据目录及诊断。"
        out.seek(0)
        err.seek(0)
        return out.read(MAX_LOG), err.read(_MAX_DIAG), failure
