"""Single-use MOL/SDF reader. Stdin holds bytes, never a path or a command."""

from __future__ import annotations

import json
import os
import sys
import threading
import time
from pathlib import Path

_MEMORY = 1024**3
_MAX_OUTPUT = 1024**2


def _windows_peak():
    import ctypes
    from ctypes import wintypes

    class Counters(ctypes.Structure):
        # PROCESS_MEMORY_COUNTERS starts with two DWORDs and eight SIZE_Ts.
        _fields_ = [
            ("size", wintypes.DWORD),
            ("faults", wintypes.DWORD),
            ("peak", ctypes.c_size_t),
            ("rest", ctypes.c_size_t * 7),
        ]

    kernel = ctypes.WinDLL("kernel32")
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    read = kernel.K32GetProcessMemoryInfo
    read.argtypes = [wintypes.HANDLE, ctypes.POINTER(Counters), wintypes.DWORD]
    handle = kernel.GetCurrentProcess()
    info = Counters(ctypes.sizeof(Counters))

    def peak():
        if not read(handle, ctypes.byref(info), info.size):
            os._exit(2)
        return info.peak

    return peak


def _limits():
    if os.name == "nt":
        peak = _windows_peak()
    else:
        import resource

        def cap(which, value):
            soft, hard = resource.getrlimit(which)
            if soft == resource.RLIM_INFINITY or soft > value:
                resource.setrlimit(which, (value, hard))

        cap(resource.RLIMIT_CORE, 0)
        cap(resource.RLIMIT_CPU, 12)
        if sys.platform.startswith("linux"):
            cap(resource.RLIMIT_AS, _MEMORY)
            return

        # macOS has no usable address-space rlimit. ru_maxrss is in bytes there.
        def peak():
            return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss

    def watch():
        while peak() < _MEMORY:
            time.sleep(0.05)
        os._exit(2)

    threading.Thread(target=watch, daemon=True).start()


def _deny_side_effects(event, args):
    if event.startswith(("socket.", "subprocess.", "os.exec", "os.spawn", "os.system")):
        raise PermissionError
    if event == "open" and args[2] & (os.O_CREAT | os.O_WRONLY | os.O_RDWR | os.O_TRUNC):
        raise PermissionError


def main():
    _limits()
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from molweave import molfile

    sys.addaudithook(_deny_side_effects)
    kind, index = sys.argv[1:]
    position = int(index)
    data = sys.stdin.buffer.read(molfile.MAX_BYTES + 1)
    identity = None
    if kind == "pubchem":
        # Fixed envelope supplied by our parent. No path or user command.
        envelope = json.loads(data)
        kind, data, identity = "sdf", envelope["sdf"].encode("ascii"), envelope["identity"]
    try:
        result = (
            molfile.select_molfile(data, kind, position, identity=identity)
            if position
            else molfile.preview_molfile(data, kind)
        )
    except ValueError:
        # File limits were checked by the parent. Never copy exception text.
        return 3
    raw = json.dumps(result, ensure_ascii=False, allow_nan=False).encode()
    if len(raw) > _MAX_OUTPUT:
        return 2
    sys.stdout.buffer.write(raw)
    return 0


if __name__ == "__main__":
    sys.exit(main())
