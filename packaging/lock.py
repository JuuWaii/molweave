"""Maintainer-only. Refresh the pinned inputs from public upstreams with uv."""

import hashlib
import json
import os
import subprocess
import tomllib
from pathlib import Path
from urllib.request import ProxyHandler, build_opener

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
TEMP = ROOT / ".local/pack"
TAG = "20261215"
VERSION = "3.11.18"
BASE = f"https://github.com/astral-sh/python-build-standalone/releases/download/{TAG}"
TARGETS = {
    "windows-x64": ("x86_64-pc-windows-msvc", "x86_64-pc-windows-msvc"),
    "linux-x86_64": ("x86_64-unknown-linux-gnu", "x86_64-manylinux_2_28"),
    "linux-arm64": ("aarch64-unknown-linux-gnu", "aarch64-manylinux_2_28"),
    "macos-arm64": ("aarch64-apple-darwin", "aarch64-apple-darwin"),
}


def resolve(platform, version):
    out = TEMP / f"pylock.{platform}-{version.replace('.', '')}.toml"
    env = {key: os.environ[key] for key in ("PATH", "SYSTEMROOT") if key in os.environ}
    env.update(
        UV_CACHE_DIR=str(TEMP / "uv"), UV_KEYRING_PROVIDER="disabled", MACOSX_DEPLOYMENT_TARGET="11.0"
    )
    subprocess.run(
        [
            "uv",
            "--no-config",
            "--no-python-downloads",
            "pip",
            "compile",
            "requirements.txt",
            "--no-build",
            "--default-index",
            "https://pypi.org/simple",
            "--python-platform",
            platform,
            "--python-version",
            version,
            "--no-header",
            "--quiet",
            "--format",
            "pylock.toml",
            "-o",
            out,
            "--upgrade",
        ],
        check=True,
        cwd=ROOT,
        env=env,
    )
    for pkg in tomllib.loads(out.read_text("utf-8"))["packages"]:
        # uv returns both the original and corrected macOS RDKit build.
        wheels = pkg["wheels"]
        if len(wheels) > 1:
            wheels = [w for w in wheels if "/rdkit-2026.9.3-1-" in w["url"]]
        if len(wheels) != 1 or not wheels[0]["url"].startswith(
            "https://files.pythonhosted.org/packages/"
        ):
            raise ValueError(f"Review {pkg['name']} for {platform} {version}")
        yield wheels[0]


def main():
    TEMP.mkdir(parents=True, exist_ok=True)
    with build_opener(ProxyHandler({})).open(f"{BASE}/SHA256SUMS", timeout=60) as stream:
        sums = {line.split()[1]: line.split()[0] for line in stream.read().decode().splitlines()}
    files = {}
    targets = {}
    notices = f"pbs-{TAG}.tar.gz"
    files[notices] = {
        "url": f"https://codeload.github.com/astral-sh/python-build-standalone/tar.gz/refs/tags/{TAG}",
        "sha256": "05b0f102c23732e11ebeab2a65e5e16c378cd786eaf59c4337772ec15f023fb0",
    }
    for key, (triple, platform) in TARGETS.items():
        runtime = f"cpython-{VERSION}+{TAG}-{triple}-install_only_stripped.tar.gz"
        files[runtime] = {"url": BASE + "/" + runtime.replace("+", "%2B"), "sha256": sums[runtime]}
        target = targets[key] = {"runtime": runtime}
        for version in ("3.11", "3.12"):
            names = []
            for wheel in resolve(platform, VERSION if version == "3.11" else version):
                name = wheel["url"].split("/")[-1]
                files[name] = {"url": wheel["url"], "sha256": wheel["hashes"]["sha256"]}
                names.append(name)
            target[version] = sorted(names)
    data = {
        "requirements_sha256": hashlib.sha256(
            (ROOT / "requirements.txt").read_bytes().replace(b"\r\n", b"\n")
        ).hexdigest(),
        "notices": notices,
        "targets": targets,
        "files": files,
    }
    (HERE / "lock.json").write_text(json.dumps(data, sort_keys=True, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
