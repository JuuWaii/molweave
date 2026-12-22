"""Explicit online setup for the source edition only."""

import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import venv
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path


def download(directory, name, item):
    if (
        not item["url"].startswith("https://files.pythonhosted.org/packages/")
        or not item["url"].endswith("/" + name)
        or not name.endswith(".whl")
        or Path(name).name != name
    ):
        raise ValueError("无效下载来源")
    print(name, flush=True)
    path = Path(directory) / name
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(item["url"], timeout=120) as stream, path.open("wb") as out:
        if not stream.url.startswith("https://files.pythonhosted.org/packages/"):
            raise ValueError("下载来源变更")
        shutil.copyfileobj(stream, out)
    with path.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != item["sha256"]:
            raise ValueError(f"SHA-256 不符 {name}")
    return path


def main():
    base = Path(__file__).resolve().parent
    os.chdir(base)
    machine = {"amd64": "x86_64", "aarch64": "arm64"}.get(
        platform.machine().lower(), platform.machine().lower()
    )
    key = {"win32": "windows", "darwin": "macos"}.get(sys.platform, sys.platform) + "-" + machine
    if key == "windows-x86_64":
        key = "windows-x64"
    lock = json.loads(Path("lock.json").read_bytes())
    version = f"{sys.version_info.major}.{sys.version_info.minor}"
    target = lock["targets"].get(key, {})
    if (
        platform.python_implementation() != "CPython"
        or version not in ("3.11", "3.12")
        or version not in target
        or sys.maxsize <= 2**32
    ):
        raise SystemExit("需要 CPython 3.11/3.12 x64 或 arm64，支持范围见 START-HERE.txt。")
    env = base / ".venv"
    if env.exists():
        raise SystemExit("已存在 .venv，请直接启动，或解压至新目录重试安装。")
    print("将从 files.pythonhosted.org 下载固定版本依赖，仅在当前目录创建 .venv。")
    print("仅下载安装文件，不发送项目数据。")
    if input("继续安装请输入 YES 并回车 > ").strip() != "YES":
        raise SystemExit("已取消安装。")
    env.mkdir()
    try:
        # Match python -m venv. Copying a relocatable Unix binary loses the stdlib prefix.
        venv.EnvBuilder(with_pip=True, symlinks=os.name != "nt").create(env)
        python = env / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        with tempfile.TemporaryDirectory(dir=base) as tmp:
            with ThreadPoolExecutor(4) as pool:
                wheels = list(pool.map(lambda n: download(tmp, n, lock["files"][n]), target[version]))
            subprocess.run(
                [
                    python,
                    "-I",
                    "-m",
                    "pip",
                    "--isolated",
                    "--disable-pip-version-check",
                    "install",
                    "--no-index",
                    "--no-cache-dir",
                    "--no-deps",
                    *wheels,
                ],
                env={**os.environ, "PIP_CONFIG_FILE": os.devnull},
                check=True,
            )
        subprocess.run([python, "-I", "-B", "-X", "utf8", "start.py", "--check"], check=True)
    except BaseException:
        shutil.rmtree(env)
        raise
    print("已安装。请运行 Start-MolWeave.cmd 或 sh start.sh。")


if __name__ == "__main__":
    try:
        main()
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        raise SystemExit(
            f"安装未完成，请检查 venv、ensurepip 和网络，或改用对应平台便携版。\n{exc}"
        ) from None
