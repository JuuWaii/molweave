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


def collect(folder, commit):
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
    args = parser.parse_args()
    if args.collect:
        collect(args.collect, args.commit)
    else:
        check_commit(args.commit, bundle.git("rev-parse", "--verify", "HEAD").decode().strip())
