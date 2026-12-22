"""Run an unmodified extracted entry point with Python socket auditing during QA."""

import json
import runpy
import sys
from pathlib import Path


def check_socket(event, args):
    if event in {"socket.connect", "socket.bind", "socket.sendto", "socket.sendmsg"}:
        address = args[-1]
        if not isinstance(address, tuple):  # Local IPC or a connected socket.
            return
        host = address[0]
    elif event in {"socket.getaddrinfo", "socket.gethostbyname", "socket.gethostbyaddr"}:
        host = args[0]
    else:
        return
    if isinstance(host, bytes):
        host = host.decode("ascii", errors="replace")
    if host not in ("127.0.0.1", "::1"):
        # Record the attempt even if the application handles the exception.
        print("QA_NETWORK_DENIED", event, file=sys.stderr, flush=True)
        raise PermissionError("Offline check blocked a non-loopback address")


def deny_second_frame(event, args):
    """Inject a worker launch failure without creating or replacing any result."""
    if event == "subprocess.Popen":
        _, command, cwd, _ = args
        # CPython reports a Windows command line or an argv sequence on POSIX.
        if (
            cwd
            and "_xtb_worker.py" in str(command)
            and json.loads((Path(cwd) / "job.json").read_bytes()).get("frame_index") == 2
        ):
            print("QA_DENIED_FRAME_TWO", flush=True)
            raise PermissionError("QA denied this worker launch")
        if (
            cwd
            and "_alpb_worker.py" in str(command)
            and json.loads((Path(cwd) / "job.json").read_bytes()).get("medium") == "alpb"
        ):
            print("QA_DENIED_ALPB", flush=True)
            raise PermissionError("QA denied the solvent worker launch")


if __name__ == "__main__":
    if sys.argv[1:2] == ["--deny-second"]:
        del sys.argv[1]
        sys.addaudithook(deny_second_frame)
    sys.addaudithook(check_socket)
    print("QA_SOCKET_AUDIT_ACTIVE", flush=True)
    runpy.run_path("start.py", run_name="__main__")
