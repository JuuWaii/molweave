"""Start a single-user, local MolWeave server."""

import argparse
import socket
import webbrowser

import uvicorn

from . import __version__
from .attribution import CREDIT, SOURCE, TERMS
from .instance import HomeUnavailable, exclusive_home


def main():
    parser = argparse.ArgumentParser(
        prog="molweave",
        description="机理谱 MolWeave 本地工作台",
        epilog=f"{CREDIT} · {SOURCE} · {TERMS} 引用本软件请查看 CITATION.cff 或工作台的引用入口。",
    )
    parser.add_argument("--version", action="version", version=__version__)
    parser.add_argument("--port", type=int, default=8765, help="回环端口，0 为自动选择")
    options = parser.add_mutually_exclusive_group()
    options.add_argument("--open", "--open-browser", action="store_true", help="在默认浏览器打开")
    options.add_argument("--no-browser", action="store_true", help="仅启动本地服务（默认）")
    args = parser.parse_args()
    if not 0 <= args.port <= 65535:
        parser.error("端口须为 0 至 65535")
    try:
        with exclusive_home() as root:
            serve(parser, args, root)
    except HomeUnavailable as exc:
        parser.exit(2, f"MolWeave · {exc}\n")


def serve(parser, args, root):
    from .server import create_app

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        try:
            listener.bind(("127.0.0.1", args.port))
            listener.listen(64)
        except OSError:
            parser.error("无法绑定本机端口，请用 --port 0 自动选择空闲端口")
        port = listener.getsockname()[1]
        config = uvicorn.Config(
            create_app(root),
            host="127.0.0.1",
            port=port,
            proxy_headers=False,
            access_log=False,
            server_header=False,
            ws="none",
            limit_concurrency=48,
        )
        url = f"http://127.0.0.1:{port}/"
        print(f"MolWeave {__version__}  {url}  (Ctrl+C to stop)", flush=True)
        print(
            f"{CREDIT}  {SOURCE}  (noncommercial, see LICENSE and NOTICE)  Cite: CITATION.cff",
            flush=True,
        )
        if args.open:
            webbrowser.open(url)
        try:
            uvicorn.Server(config).run(sockets=[listener])
        except KeyboardInterrupt:
            # Uvicorn propagates Ctrl+C again after completing its shutdown hooks.
            return


if __name__ == "__main__":
    main()
