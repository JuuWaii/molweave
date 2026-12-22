"""Check one exact Git snapshot and collect a manual release. Does not publish."""

import argparse
import json
import re
import sys
from hashlib import sha256
from pathlib import Path
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bundle


def check_commit(expected, actual):
    if not re.fullmatch(r"[0-9a-f]{40}", expected) or expected != actual:
        raise ValueError("所选 Git 提交和已验收的完整 SHA 不一致")


def receipt(commit, target, name, digest):
    """Canonical bytes shared by the native test and the final cross-platform check."""
    return bundle.encoded({"commit": commit, "target": target, "name": name, "sha256": digest})


def check_tested(directory, commit, assets):
    expected = {
        directory / (row["target"] + ".json"): receipt(
            commit, row["target"], row["name"], row["sha256"]
        )
        for row in assets
        if row["target"] != "source"
    }
    if not directory.is_dir() or directory.is_symlink() or set(directory.iterdir()) != set(expected):
        raise ValueError("原生实测记录不齐或混入其他文件")
    for path, data in expected.items():
        if path.is_symlink() or not path.is_file() or path.read_bytes() != data:
            raise ValueError(f"原生实测记录与提交、平台或 ZIP 校验值不符 {path.name}")


def collect(folder, commit, *, tested=None):
    development = {}
    actual, app = bundle.snapshot(development=development)
    check_commit(commit, actual)
    version = bundle.validate_app(app)
    paths = {t: folder / f"MolWeave-{version}-{commit[:12]}-{t}.zip" for t in bundle.TARGETS}
    files = set(paths.values()) | {p.with_suffix(".zip.sha256") for p in paths.values()}
    if set(folder.iterdir()) != files or any(p.is_symlink() or not p.is_file() for p in files):
        raise ValueError("请提供同一提交的五个 ZIP 和五份校验文件，不得混入其他文件")
    application = {name: sha256(data).hexdigest() for name, data in app.items()}
    rows = []
    for target, path in paths.items():
        digest = bundle.check_digest(path)
        meta = bundle.verify(path)
        check_commit(commit, meta["commit"])
        if meta["target"] != target or meta["version"] != version:
            raise ValueError(f"ZIP 目标或版本不符 {path.name}")
        with ZipFile(path) as archive:
            manifest = json.loads(archive.read("MolWeave/MANIFEST.json"))
            if {n: v for n, v in manifest.items() if bundle.selected(n)} != application:
                raise ValueError(f"ZIP 应用文件与已验收提交不一致 {path.name}")
            if target == "source" and {
                n: v for n, v in manifest.items() if bundle.developer_file(n)
            } != {n: sha256(data).hexdigest() for n, data in development.items()}:
                raise ValueError("源码测试或构建工具与验收提交不一致")
        rows.append(
            {"target": target, "name": path.name, "bytes": path.stat().st_size, "sha256": digest}
        )
    if tested is not None:
        check_tested(tested, commit, rows)
    report = {
        "version": version,
        "commit": commit,
        "license": bundle.LICENSE_ID,
        "source": bundle.PROJECT_URL,
        "assets": rows,
    }
    data = "".join(f"{r['sha256']}  {r['name']}\n" for r in rows)
    for name in ("LICENSE", "NOTICE"):
        (folder / name).write_bytes(app[name])
    (folder / "RELEASE.json").write_bytes(bundle.encoded(report))
    (folder / "SHA256SUMS").write_bytes(data.encode("ascii"))
    print(data, end="")
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--commit", required=True, help="Accepted 40-character SHA of this checkout")
    parser.add_argument("--collect", type=Path, help="Dedicated empty-of-other-files bundle directory")
    parser.add_argument("--tested", type=Path, help="Require matching native test receipts")
    args = parser.parse_args()
    if args.tested and not args.collect:
        parser.error("--tested requires --collect")
    if args.collect:
        collect(args.collect, args.commit, tested=args.tested)
    else:
        check_commit(args.commit, bundle.git("rev-parse", "--verify", "HEAD").decode().strip())
