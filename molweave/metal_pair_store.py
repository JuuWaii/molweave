"""Private evidence for vertical spin pairs. No project export or writable manifest entries."""

from __future__ import annotations

import json
import os
import re
from datetime import datetime
from itertools import islice
from pathlib import Path
from tempfile import TemporaryDirectory

from . import __version__, metal_spin, metal_spin_files, schema_versions, storage
from .compute import _metal_pair as calc
from .compute._metal_worker import SCHEMA, digest, encode, require
from .sdf_group import fingerprint
from .storage import METAL_DIRECTORY, METAL_LIMIT, Conflict, safe_path

DAMAGED = "两态计算的原件、登记或身份无法核对。请检查本机备份，勿采纳旧读数。"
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
HEADER = "record.json"
GEOMETRY = "geometry.xyz"
LIMITS = {**calc.LIMITS, HEADER: 8192, GEOMETRY: metal_spin.MAX_XYZ + 128}


def _origin(p):
    # Literature edits may legitimately change the project revision after a calculation.
    sources = sorted(
        (
            f
            for f in p["files"]
            if f["path"] in ("structures/s1/s1-original.xyz", "structures/s1/s1.xyz")
        ),
        key=lambda f: f["path"],
    )
    return fingerprint([p["id"], p["version"], "metal-dft", p["systems"], p["solvent"], sources])


def _read(folder, name):
    path = safe_path(folder, name)
    limit = LIMITS[name]
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
    require(0 < len(data) <= limit)
    return data


def _catalog(store, p):
    parent = store.project_dir(p["id"])
    if not os.path.lexists(parent / METAL_DIRECTORY):
        return {}
    root = safe_path(parent, METAL_DIRECTORY, regular=False)
    entries = {}
    for path in islice(root.iterdir(), METAL_LIMIT + 1):
        require(len(entries) < METAL_LIMIT and re.fullmatch(r"[0-9a-f]{12}-[0-9a-f]{64}", path.name))
        folder = safe_path(root, path.name, regular=False)
        key, checksum = path.name.split("-")
        raw = _read(folder, HEADER)
        require(key not in entries and digest(raw) == checksum)
        row = json.loads(raw)
        require(
            raw == encode(row)
            and row.keys()
            == {
                "schema",
                "version",
                "origin",
                "created_at",
                "run_id",
                "reason",
                "method",
                "selection",
                "source_sha256",
                "xyz_sha256",
                "files",
            }
        )
        require(
            row["schema"] == SCHEMA and row["version"] in schema_versions(108) and row["run_id"] == key
        )
        require(
            row["origin"] == _origin(p)
            and row["reason"] in calc.REASONS
            and row["method"] in ("pbe", "pbe0")
        )
        date = datetime.fromisoformat(row["created_at"])
        require(
            row["created_at"] == date.isoformat(timespec="milliseconds")
            and row["created_at"].endswith("+00:00")
        )
        metal_spin.Selection.model_validate(row["selection"])
        expected = {GEOMETRY, "job.json"}
        if row["reason"] == "success":
            expected.update(calc.LIMITS)
        require(row["files"].keys() == expected)
        require(
            all(
                re.fullmatch("[0-9a-f]{64}", h)
                for h in (row["source_sha256"], row["xyz_sha256"], *row["files"].values())
            )
        )
        entries[key] = (folder, row)
    return entries


def history(store, p, *, reserve=False):
    try:
        entries = _catalog(store, p)
        if reserve:
            storage.check_private_capacity(store.project_dir(p["id"]), p, extra_metal=1)
        rows = []
        for _, row in entries.values():
            reason = row["reason"]
            status = reason if reason in ("success", "cancelled", "timeout") else "failed"
            rows.append(
                {k: row[k] for k in ("run_id", "method", "created_at", "source_sha256")}
                | {"status": status, "message": calc.REASONS[reason]}
            )
        rows.sort(key=lambda r: r["created_at"], reverse=True)
        return rows, fingerprint(sorted(path.name for path, _ in entries.values()))
    except _BAD:
        raise Conflict(DAMAGED) from None


def publish(store, p, data, choice, reason, files, verify):
    """Publish with one rename after checking all input bytes again. Failed runs carry no energies."""
    try:
        parent = store.project_dir(p["id"])
        files = {
            **files,
            GEOMETRY: metal_spin_files._clean_xyz(p["systems"][0]["text"]),
            "job.json": encode(data),
        }
        require(
            files.keys()
            == ({GEOMETRY, *calc.LIMITS} if reason == "success" else {GEOMETRY, "job.json"})
        )
        row = {
            "schema": SCHEMA,
            "version": __version__,
            "origin": _origin(p),
            "created_at": storage.timestamp(),
            "selection": choice.model_dump(),
            "reason": reason,
            "files": {k: digest(v) for k, v in files.items()},
            **{k: data[k] for k in ("run_id", "method", "source_sha256", "xyz_sha256")},
        }
        files[HEADER] = encode(row)
        require(sum(map(len, files.values())) <= storage.METAL_RESERVE)
        with TemporaryDirectory(prefix=".pair-", dir=parent) as tmp:
            stage = Path(tmp) / "batch"
            stage.mkdir(mode=0o700)
            for name, raw in files.items():
                require(0 < len(raw) <= LIMITS[name])
                with (stage / name).open("xb") as stream:
                    stream.write(raw)
                    stream.flush()
                    os.fsync(stream.fileno())
                require(_read(stage, name) == raw)
            (parent / METAL_DIRECTORY).mkdir(mode=0o700, exist_ok=True)
            root = safe_path(parent, METAL_DIRECTORY, regular=False)
            target = root / (data["run_id"] + "-" + digest(files[HEADER]))
            verify()
            require(data["run_id"] not in _catalog(store, p) and not os.path.lexists(target))
            stage.rename(target)
    except _BAD:
        raise Conflict("两态记录未能完整保存，请核对目录、权限与磁盘余量。") from None


def load(store, p, key):
    try:
        folder, row = _catalog(store, p)[key]
        if row["reason"] != "success":
            raise Conflict(calc.REASONS[row["reason"]])
        names = {x.name for x in islice(folder.iterdir(), len(LIMITS) + 1)}
        require(names == LIMITS.keys())
        files = {k: _read(folder, k) for k in row["files"]}
        require(all(digest(raw) == row["files"][k] for k, raw in files.items()))
        require(files.pop(GEOMETRY) == metal_spin_files._clean_xyz(p["systems"][0]["text"]))
        return row, files
    except _BAD:
        raise Conflict(DAMAGED) from None
