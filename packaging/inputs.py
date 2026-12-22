"""Acquire and check *only* the locked binary inputs. No package installation."""

import json
import re
import shutil
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from hashlib import file_digest, sha256
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, ProxyHandler, build_opener

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
WORK = ROOT / ".local/pack"
CACHE = WORK / "cache"
LOCK = json.loads((HERE / "lock.json").read_bytes())
TARGETS = tuple(LOCK["targets"])
SITES = (
    "https://files.pythonhosted.org/packages/",
    "https://github.com/astral-sh/python-build-standalone/releases/download/",
    "https://codeload.github.com/astral-sh/python-build-standalone/tar.gz/refs/tags/",
)
DOWNLOADS = SITES + (
    "https://release-assets.githubusercontent.com/",
    "https://objects.githubusercontent.com/",
)


class PublicRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not newurl.startswith(DOWNLOADS):
            raise ValueError("下载重定向超出已登记的公开地址")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def download_file(url, partial):
    opener = build_opener(ProxyHandler({}), PublicRedirect())
    for attempt in range(3):
        try:
            with opener.open(url, timeout=120) as stream, partial.open("wb") as out:
                if not stream.url.startswith(DOWNLOADS):
                    raise ValueError("下载来源不符")
                shutil.copyfileobj(stream, out)
            return
        except (TimeoutError, ConnectionError, URLError) as exc:
            if attempt == 2 or (
                isinstance(exc, HTTPError) and exc.code not in {408, 429, 500, 502, 503, 504}
            ):
                raise RuntimeError(f"下载失败，请核对网络或重试 {partial.name}") from None
            time.sleep(2**attempt)


def digest(path):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def check_requirements(content):
    if sha256(content.replace(b"\r\n", b"\n")).hexdigest() != LOCK["requirements_sha256"]:
        raise ValueError("requirements.txt 已变更，请先运行 packaging/lock.py 并复核下载来源")


def check_input(name, download=False):
    item = LOCK["files"][name]
    url, expected = item["url"], item["sha256"]
    if not re.fullmatch(r"[A-Za-z0-9+_.-]+\.(?:whl|tar\.gz)", name) or not url.startswith(SITES):
        raise ValueError(f"来源不在允许范围内 {name}")
    path = CACHE / name
    if not path.exists():
        if not download:
            raise FileNotFoundError(f"缺少 {name}，请先运行 fetch")
        CACHE.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=CACHE) as tmp:
            partial = Path(tmp) / name
            print(f"↓ {name}", flush=True)
            download_file(url, partial)
            if digest(partial) != expected:
                raise ValueError(f"下载 SHA-256 不符 {name}")
            partial.replace(path)
    if path.is_symlink() or digest(path) != expected:
        raise ValueError(f"缓存 SHA-256 不符，请核对后移除 {name}")
    return path


def needed(target):
    if target == "source":
        return []
    config = LOCK["targets"][target]
    return [LOCK["notices"], config["runtime"], *config["3.11"]]


def fetch(targets):
    check_requirements((ROOT / "requirements.txt").read_bytes())
    names = sorted({name for target in targets for name in needed(target)})
    with ThreadPoolExecutor(4) as pool:
        list(pool.map(lambda name: check_input(name, download=True), names))
    print(f"已核对 {len(names)} 份输入")


if __name__ == "__main__":
    fetch(TARGETS)
