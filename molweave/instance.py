"""One local server per real data directory. Never create, read or truncate a lock file."""

from __future__ import annotations

import os
from contextlib import ExitStack, contextmanager
from pathlib import Path


class HomeUnavailable(Exception):
    """Startup failed before the service could write or open the browser."""


BUSY = "此数据目录已有机理谱工作台运行。请使用原窗口的本机地址，或先按 Ctrl+C 停止原服务。"


def data_home(home=None):
    return (
        Path(home or os.environ.get("MOLWEAVE_HOME") or Path.home() / ".molweave")
        .expanduser()
        .resolve()
    )


def _windows(root, stack):
    import ctypes
    from ctypes import wintypes
    from hashlib import sha256

    # A kernel mutex covers other sessions as well as other launchers. File IDs
    # collapse aliases on local NTFS. Use the canonical path on filesystems
    # where a nonzero file ID is unavailable.
    stat = root.stat()
    identity = (
        f"{stat.st_dev:x}-{stat.st_ino:x}"
        if stat.st_ino
        else sha256(os.fsencode(os.path.normcase(str(root)))).hexdigest()
    )
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    create = kernel.CreateMutexW
    create.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
    create.restype = wintypes.HANDLE
    wait = kernel.WaitForSingleObject
    wait.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    wait.restype = wintypes.DWORD
    for fn in (kernel.ReleaseMutex, kernel.CloseHandle):
        fn.argtypes = [wintypes.HANDLE]
        fn.restype = wintypes.BOOL
    handle = create(None, False, "Global\\MolWeave-Home-" + identity)
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())
    stack.callback(kernel.CloseHandle, handle)
    status = wait(handle, 0)
    if status == 258:  # WAIT_TIMEOUT
        raise HomeUnavailable(BUSY)
    if status not in (0, 128):  # WAIT_OBJECT_0, WAIT_ABANDONED after a crash
        raise ctypes.WinError(ctypes.get_last_error())
    stack.callback(kernel.ReleaseMutex, handle)


def _posix(root, stack):
    import fcntl

    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    stack.callback(os.close, fd)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError as exc:
        raise HomeUnavailable(BUSY) from exc


@contextmanager
def exclusive_home(home=None):
    with ExitStack() as cleanup:
        try:
            root = data_home(home)
            root.mkdir(mode=0o700, parents=True, exist_ok=True)
            if os.name == "nt":
                _windows(root, cleanup)
            else:
                _posix(root, cleanup)
        except (OSError, RuntimeError) as exc:
            raise HomeUnavailable("无法锁定数据目录。请检查本机目录、权限和文件系统。") from exc
        yield root
