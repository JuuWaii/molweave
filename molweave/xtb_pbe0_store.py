"""Private paired single-point records in A. No edits to either project's manifest."""

from __future__ import annotations

import json
import os
import re
from datetime import datetime
from itertools import islice
from pathlib import Path
from tempfile import TemporaryDirectory

from . import __version__, schema_versions, storage, xtb_pair
from .compute import _xtb_pbe0 as calc
from .compute._conformer_worker import digest, encode, require
from .sdf_group import fingerprint
from .storage import PBE0_DIRECTORY, PBE0_LIMIT, Conflict, safe_path

HEADER = "record.json"
NAMES = {side + "-" + f for side in "AB" for f in ("job.json", "result.json", "output.log")}
DAMAGED = "两点复核的登记或文件不完整，请检查 A 项目的原始记录和备份。"
_BAD = (
    OSError,
    TypeError,
    AttributeError,
    ValueError,
    LookupError,
    ArithmeticError,
    RecursionError,
    storage.Missing,
)


def _read(folder, name):
    limit = 8192 if name == HEADER else 256 * 1024
    with safe_path(folder, name).open("rb") as stream:
        raw = stream.read(limit + 1)
    require(0 < len(raw) <= limit)
    return raw


def _entry(folder, pid):
    key, checksum = folder.name.split("-")
    raw = _read(folder, HEADER)
    require(digest(raw) == checksum)
    row = json.loads(raw)
    require(
        raw == encode(row)
        and row.keys()
        == {
            "schema",
            "version",
            "batch_id",
            "recorded_at",
            "owner",
            "selection",
            "basis",
            "reason",
            "step",
            "sources",
            "files",
        }
    )
    q = xtb_pair.Pair.model_validate(row["selection"])
    require(
        row["schema"] == "molweave.xtb-pbe0-record.v1"
        and row["version"] in schema_versions(114)
        and row["owner"] == pid
        and row["batch_id"] == key
        and row["basis"] in calc.BASIS
        and row["reason"] in calc.REASONS
        and row["step"] in (None, "A", "B")
        and (row["reason"] != "success" or row["step"] == "B")
        and row["sources"].keys() == {"a", "b"}
        and q.other.run_id != q.run_id
        and row["selection"] == q.model_dump()
    )
    require(
        row["recorded_at"].endswith("+00:00")
        and datetime.fromisoformat(row["recorded_at"]).isoformat(timespec="milliseconds")
        == row["recorded_at"]
    )
    require(row["files"].keys() == (NAMES if row["reason"] == "success" else set()))
    require(
        all(re.fullmatch("[a-f0-9]{64}", h) for h in (*row["files"].values(), *row["sources"].values()))
    )
    return key, row


def catalog(store, pid):
    try:
        parent = store.project_dir(pid)
        if not os.path.lexists(parent / PBE0_DIRECTORY):
            return {}
        root = safe_path(parent, PBE0_DIRECTORY, regular=False)
        out = {}
        for path in islice(root.iterdir(), PBE0_LIMIT + 1):
            require(len(out) < PBE0_LIMIT and re.fullmatch("[a-f0-9]{12}-[a-f0-9]{64}", path.name))
            folder = safe_path(root, path.name, regular=False)
            key, row = _entry(folder, pid)
            require(key not in out)
            out[key] = (folder, row)
        return out
    except _BAD:
        raise Conflict(DAMAGED) from None


def revision(entries):
    return fingerprint(sorted(path.name for path, _ in entries.values()))


def history(store, pid, run_id):
    rows = []
    for _, row in catalog(store, pid).values():
        q = row["selection"]
        if q["run_id"] != run_id:
            continue
        reason = row["reason"]
        rows.append(
            {
                **{k: row[k] for k in ("batch_id", "basis", "recorded_at")},
                "status": "success" if reason == "success" else "failed",
                "message": message(reason, row["step"]),
                "other_run_id": q["other"]["run_id"],
                "temperature_k": q["temperature_k"],
                "pressure_kpa": q["pressure_kpa"],
                "sigma_a": q["symmetry_number"],
                "sigma_b": q["other"]["symmetry_number"],
            }
        )
    return sorted(rows, key=lambda r: r["recorded_at"], reverse=True)


def message(reason, step):
    prefix = f"单点 {step} · " if reason != "success" and step else ""
    return prefix + calc.REASONS[reason]


def publish(store, p, task, reason, files):
    """No partial output survives. Publish a verified directory in one rename."""
    try:
        require(files.keys() == (NAMES if reason == "success" else set()))
        row = {
            "schema": "molweave.xtb-pbe0-record.v1",
            "version": __version__,
            "owner": p["id"],
            "batch_id": task.id,
            "basis": task.basis,
            "reason": reason,
            "step": task.step,
            "recorded_at": storage.timestamp(),
            "selection": task.selection.model_dump(),
            "sources": task.sources,
            "files": {k: digest(v) for k, v in files.items()},
        }
        raw = encode(row)
        contents = {HEADER: raw, **files}
        require(sum(map(len, contents.values())) <= storage.PBE0_RESERVE)
        parent = store.project_dir(p["id"])
        with TemporaryDirectory(prefix=".pbe0-", dir=parent) as tmp:
            stage = Path(tmp) / (task.id + "-" + digest(raw))
            stage.mkdir(mode=0o700)
            for name, value in contents.items():
                with (stage / name).open("xb") as stream:
                    stream.write(value)
                    stream.flush()
                    os.fsync(stream.fileno())
                require(_read(stage, name) == value)
            _entry(stage, p["id"])
            (parent / PBE0_DIRECTORY).mkdir(mode=0o700, exist_ok=True)
            task.check(store, p)
            root = safe_path(parent, PBE0_DIRECTORY, regular=False)
            require(task.id not in catalog(store, p["id"]) and not os.path.lexists(root / stage.name))
            stage.rename(root / stage.name)
    except _BAD:
        raise Conflict("本次未能完整保存，请检查原件、本机目录与磁盘余量。") from None


def load(store, pid, q):
    try:
        folder, row = catalog(store, pid)[q.batch_id]
        require(row["selection"]["run_id"] == q.run_id and row["selection"]["plan_id"] == q.plan_id)
        if row["reason"] != "success":
            raise Conflict(message(row["reason"], row["step"]))
        require({x.name for x in islice(folder.iterdir(), len(NAMES) + 2)} == {HEADER, *NAMES})
        files = {k: _read(folder, k) for k in row["files"]}
        require(all(digest(raw) == row["files"][k] for k, raw in files.items()))
        return row, files
    except _BAD:
        raise Conflict(DAMAGED) from None
