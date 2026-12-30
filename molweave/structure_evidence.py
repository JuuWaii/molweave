"""Read back canonical coordinates, original source (when present) and atom order."""

import csv
import io
import re
from hashlib import sha256

from ._report_zip import Archive
from .storage import Conflict


def _require(ok):
    if not ok:
        raise Conflict("输入结构或对应文件无法核对，请重新打开项目并检查原件。")


def verify_files(store, project, st, original, xyz, *, require_project_url=False):
    """No archive, attachment or file name is supplied by the caller."""
    sid = st["id"]
    base = f"structures/{sid}/{sid}"
    table = io.StringIO(newline="")
    writer = csv.writer(table)
    writer.writerow(["index", "element", "x_A", "y_A", "z_A", "pdb_serial"])
    for i, atom in enumerate(st["atoms"], 1):
        writer.writerow([i, atom["element"], atom["x"], atom["y"], atom["z"], atom.get("serial", "")])
    files = []
    for suffix, expected in (
        ("-original." + st["format"], original),
        (".sdf", st["sdf"].encode() if st.get("sdf") else None),
        (".xyz", xyz),
        ("-atoms.csv", table.getvalue().encode()),
    ):
        if expected is None:
            continue
        (f,) = (entry for entry in project["files"] if entry["path"] == base + suffix)
        _require(
            (not require_project_url or f["url"] == f"/api/projects/{project['id']}/files/{f['id']}")
            and f["scope"] == "structure"
            and f["system_id"] == sid
            and f["kind"] == suffix.rsplit(".", 1)[1]
            and re.fullmatch("[0-9a-f]{32}", f["id"])
            and f.get("run_id") is None
            and f["size"] == len(expected)
            and f["sha256"] == sha256(expected).hexdigest()
        )
        if isinstance(store, Archive):
            # The public inventory has scope and logical path, never private storage keys.
            _require(store.read(f["path"], len(expected)) == expected)
            group = f["scope"]
        else:
            # Store.file checks regular files, containment, byte count and SHA-256.
            store.file(project, f)
            group = f["bundle"]
        files.append((group, f["id"], f["sha256"]))
    _require(len({row[0] for row in files}) == 1 and len({row[1] for row in files}) == len(files))
    return files
