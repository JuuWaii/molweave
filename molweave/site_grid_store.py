"""Private, atomically published CP2K site evidence. Never add to ordinary reports."""

from __future__ import annotations

import os
import re
import stat
from datetime import datetime
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from . import site_grid_files as limits
from . import storage
from .assistant._protocol import decode
from .sdf_group import fingerprint
from .solid._grid_setup import data_names, fingerprint_of
from .solid._process import safe_path

DIRECTORY = storage.SITE_DIRECTORY
LIMIT = storage.SITE_LIMIT
RESERVE = storage.SITE_RESERVE
MAX_DIAG = 256 * 1024
HEADER = "record.json"
NAMES = {"input.inp": limits.MAX_DECK, "run.out": limits.MAX_LOG, "stderr.txt": MAX_DIAG}
DAMAGED = "本机网格批次登记或原件缺失、损坏或与所选 A、B 不符。请核对原项目及其 site-grid-local 目录的完整备份。"
FULL = "本项目本机网格批次已满或余量不足。可复核历史，或使用外部输入包。"
MESSAGES = {
    "success": "八个点已核对并保存。打开时将重新核对原件。",
    "cancelled": "已取消本批计算。",
    "timeout": "单点或整批已超时。",
    "quota": "临时文件或输出超出预算。",
    "process": "CP2K 未能正常运行，请检查本机安装和数据。",
    "changed": "程序、数据文件、输入或原项目发生变化。",
    "invalid": "日志、原子力、网格或轨道与本点不符，请核对 CP2K 2025.1 和数据文件。",
    "scf": "未能确认本点 SCF 收敛，请先核对原始模型。",
    "busy": "其他 CP2K 计算正在占用本机，请稍后再试。",
}
_BAD = (OSError, ValueError, KeyError, AttributeError, TypeError, OverflowError, RecursionError)
_HASH = re.compile("[0-9a-f]{64}")
_KEYS = {
    "schema",
    "id",
    "created_at",
    "batch_sha256",
    "plan_id",
    "systems",
    "reason",
    "completed",
    "installation",
    "files",
    "proof",
}


def _require(condition):
    if not condition:
        raise ValueError(DAMAGED)


def _base(store, pid, *, create=False):
    parent = store.project_dir(pid)
    root = parent / DIRECTORY
    if create:
        root.mkdir(mode=0o700, exist_ok=True)
    if not os.path.lexists(root):
        return None
    _require(root.is_dir() and safe_path(root))
    return root


def _read(root, name, limit):
    path = storage.safe_path(root, name)
    expected = path.lstat()
    _require(stat.S_ISREG(expected.st_mode) and 0 <= expected.st_size <= limit)
    with path.open("rb") as stream:
        actual = os.fstat(stream.fileno())
        _require(os.path.samestat(expected, actual) and actual.st_nlink == 1)
        data = stream.read(limit + 1)
        _require(len(data) == expected.st_size and os.path.samestat(actual, path.lstat()))
    return data


def _folders(systems):
    return [f"7{key}{sid}" for key in "abcd" for sid in systems]


def _validate(row):
    _require(type(row) is dict and row.keys() == _KEYS and row["schema"] == "site-grid-local-v1")
    _require(re.fullmatch("[a-f0-9]{12}", row["id"]) and _HASH.fullmatch(row["batch_sha256"]))
    _require(row["plan_id"] in ("cp2k-pbe", "cp2k-pbe-d3"))
    created = row["created_at"]
    _require(re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d\d\d\+00:00", created))
    _require(datetime.fromisoformat(created).isoformat(timespec="milliseconds") == created)
    systems = row["systems"]
    _require(
        type(systems) is list
        and len(systems) == len(set(systems)) == 2
        and all(re.fullmatch("s[1-8]", s) for s in systems)
    )
    _require(row["reason"] in MESSAGES and type(row["completed"]) is int and 0 <= row["completed"] <= 8)
    inst = row["installation"]
    _require(inst.keys() == {"executable", *data_names(row["plan_id"] == "cp2k-pbe-d3")})
    _require(all(_HASH.fullmatch(v) for v in inst.values()))
    files = row["files"]
    if row["reason"] == "success":
        _require(row["completed"] == 8 and _HASH.fullmatch(row["proof"]))
        _require(files.keys() == {f"{folder}/{name}" for folder in _folders(systems) for name in NAMES})
        _require(all(_HASH.fullmatch(v) for v in files.values()))
    else:
        _require(files == {} and row["proof"] is None)


def info(row, *, receipt=False):
    reason = row["reason"]
    count = row["completed"]
    point = None if count == 8 else _folders(row["systems"])[count]
    state = reason if reason in ("success", "cancelled") else "failed"
    message = MESSAGES[reason]
    if state != "success":
        message = (f"{point} · " if point else "") + message + " 无完整比较。"
    summary = {
        "id": row["id"],
        "created_at": row["created_at"],
        "status": state,
        "completed": count,
        "failed_point": point,
        "message": message,
        "batch_sha256": row["batch_sha256"],
    }
    if receipt:
        summary["installation_sha256"] = fingerprint_of(row["installation"])
    return summary


def _catalog(root):
    if root is None:
        return {}
    entries = {}
    for path in root.iterdir():
        match = re.fullmatch(r"([a-f0-9]{12})-([a-f0-9]{64})", path.name)
        _require(match and len(entries) < LIMIT and match[1] not in entries)
        _require(path.is_dir() and safe_path(path))
        raw = _read(path, HEADER, 16384)
        _require(sha256(raw).hexdigest() == match[2])
        row = decode(raw.decode("utf-8"))
        _validate(row)
        _require(row["id"] == match[1] and raw == storage.encode(row))
        entries[row["id"]] = (path, row)
    return entries


def registrations(store, pid):
    """Only the selected project's bounded, hash-checked index. No paths or point reads."""
    try:
        return {key: row for key, (_, row) in _catalog(_base(store, pid)).items()}
    except _BAD:
        raise storage.Conflict(DAMAGED) from None


def _capacity(p, entries):
    return storage.site_capacity(p, len(entries) + 1)


def history(store, p, view):
    try:
        entries = _catalog(_base(store, p["id"]))
        rows = [info(row) for _, row in entries.values() if row["batch_sha256"] == view["batch_sha256"]]
        rows.sort(key=lambda r: r["created_at"], reverse=True)
        return (
            rows,
            _capacity(p, entries),
            fingerprint(sorted(path.name for path, _ in entries.values())),
        )
    except _BAD:
        raise storage.Conflict(DAMAGED) from None


def record(view, run_id, installation, reason, count):
    return {
        "schema": "site-grid-local-v1",
        "id": run_id,
        "created_at": storage.timestamp(),
        "batch_sha256": view["batch_sha256"],
        "plan_id": view["source"]["plan_id"],
        "systems": [r["system_id"] for r in view["source"]["records"]],
        "installation": installation,
        "completed": count,
        "reason": reason,
        "files": {},
        "proof": None,
    }


def publish(store, p, row, materials):
    """The only publication point is a same-volume rename after a complete write."""
    try:
        parent = store.project_dir(p["id"])
        root = _base(store, p["id"], create=True)
        entries = _catalog(root)
        if not _capacity(p, entries) or row["id"] in entries:
            raise storage.Conflict(FULL)
        _validate(row)
        raw = storage.encode(row)
        _require(len(raw) <= 16384 and materials.keys() == row["files"].keys())
        _require(sum(map(len, materials.values())) + len(raw) <= RESERVE)
        target = root / (row["id"] + "-" + sha256(raw).hexdigest())
        with TemporaryDirectory(prefix=".site-", dir=parent) as temporary:
            stage = Path(temporary) / "batch"
            stage.mkdir(mode=0o700)
            for name, data in materials.items():
                _require(sha256(data).hexdigest() == row["files"][name])
                path = stage / name
                path.parent.mkdir(mode=0o700, exist_ok=True)
                with path.open("xb") as f:
                    f.write(data)
                    f.flush()
                    os.fsync(f.fileno())
            with (stage / HEADER).open("xb") as f:
                f.write(raw)
                f.flush()
                os.fsync(f.fileno())
            _require(_base(store, p["id"]) == root and not os.path.lexists(target))
            stage.rename(target)
    except _BAD:
        raise storage.Conflict("本机网格批次未能完整保存，请检查项目权限、容量与原件。") from None


def _members(path, expected):
    seen = set()
    for item in path.iterdir():
        _require(item.name in expected)
        seen.add(item.name)
    _require(seen == set(expected))


def load(store, p, view, run_id, *, hashes_only=False):
    """Use the current point list to name all 24 files, never follow a stored path."""
    try:
        path, row = _catalog(_base(store, p["id"]))[run_id]
        _require(row["reason"] == "success" and row["batch_sha256"] == view["batch_sha256"])
        _require(row["plan_id"] == view["source"]["plan_id"])
        _require(row["systems"] == [r["system_id"] for r in view["source"]["records"]])
        folders = [point["folder"] for point in view["points"]]
        _members(path, {HEADER, *folders})
        materials = {}
        total = 0
        for folder in folders:
            sub = storage.safe_path(path, folder, regular=False)
            _require(sub.is_dir())
            _members(sub, NAMES)
            for name, limit in NAMES.items():
                relative = folder + "/" + name
                data = _read(path, relative, limit)
                _require(sha256(data).hexdigest() == row["files"][relative])
                if name != "stderr.txt":
                    total += len(data)
                    _require(total <= limits.MAX_RAW)
                if not hashes_only:
                    materials[relative] = data
        return row, materials
    except _BAD:
        raise storage.Conflict(DAMAGED) from None
