"""Local CTAB previews. Only an explicitly confirmed clean group can create a project."""

from __future__ import annotations

import base64
import hashlib
import json
import math
import os
import secrets
import subprocess
import sys
import tempfile
import threading
import time
from collections import OrderedDict
from pathlib import Path
from typing import Annotated, Literal

from fastapi import Request, Response
from pydantic import Field, field_validator
from starlette.concurrency import run_in_threadpool

from . import __version__, molfile, sdf_group
from .assistant._protocol import decode
from .attribution import SOURCE
from .models import Payload
from .storage import Conflict, Forbidden, public_project
from .visual.formats import read_xyz
from .visual.prepare import _formula

PREVIEW, SELECT, GROUP, PROJECT = ROUTES = tuple(
    f"/api/molfile/{name}" for name in ("preview", "select", "group", "project")
)
MAX_REQUEST = 5_600_000  # Standard base64 for 4 MiB plus bounded selection metadata.
INVALID = "请只提交一个完整的 MOL 或 SDF 文件及本次所选条目，不要附加文件名、路径或其他信息。"
LIMIT = "MOL 或 SDF 原文件上限为 4 MiB，请按完整记录分批导入。"
_CHANGED = "文件、预览或所选记录不一致，或已超过 10 分钟。请重新预览并选择。"
_UNAVAILABLE = "本机结构核对未完成，请检查安装与可用内存，或拆分文件后重试。"
_TTL = 600
_TIMEOUT = 15
_WORKER = Path(__file__).resolve().with_name("_molfile_worker.py")
_SHA = Annotated[str, Field(pattern="^[0-9a-f]{64}$")]
_Position = Annotated[int, Field(ge=1, le=molfile.MAX_RECORDS)]
_Note = Annotated[str, Field(min_length=1, max_length=512, pattern=r"^[^\p{C}<>]+$")]


class _File(Payload):
    kind: Literal["mol", "sdf"]
    data_base64: str = Field(min_length=1, repr=False)


class _Selection(_File):
    preview_id: str = Field(pattern="^[a-zA-Z0-9_-]{32}$")
    file_sha256: _SHA
    position: _Position
    record_sha256: _SHA
    xyz_sha256: _SHA


class _GroupFile(_File):
    kind: Literal["sdf"]
    file_sha256: _SHA
    positions: list[_Position] = Field(min_length=2, max_length=molfile.MAX_RECORDS)

    @field_validator("positions")
    @classmethod
    def distinct(cls, positions):
        if len(set(positions)) != len(positions):
            raise ValueError
        return positions


class _Group(_GroupFile):
    preview_id: str = Field(pattern="^[a-zA-Z0-9_-]{32}$")


class _Create(_GroupFile):
    group_id: str = Field(pattern="^[a-zA-Z0-9_-]{32}$")
    xyz_sha256: _SHA
    name: str = Field(min_length=1, max_length=128)
    direction: str = Field(min_length=1, max_length=1200)
    charge: int = Field(ge=-999, le=999)
    multiplicity: int = Field(ge=1, le=999)
    confirmed: bool

    @field_validator("name", "direction")
    @classmethod
    def nonempty(cls, value):
        if not value.strip():
            raise ValueError
        return value.strip()


class _Row(Payload):
    position: _Position
    record_sha256: _SHA


class _Rejected(_Row):
    valid: Literal[False]
    error: _Note


class _Structure(_Row):
    valid: Literal[True]
    version: Literal["V2000", "V3000"]
    atom_count: int = Field(ge=1, le=molfile.MAX_ATOMS)
    bond_count: int = Field(ge=0, le=molfile.MAX_BONDS)
    fragment_count: int = Field(ge=1, le=molfile.MAX_ATOMS)
    hydrogen_count: int = Field(ge=0, le=molfile.MAX_ATOMS)
    formula: str = Field(pattern=r"^(?:[A-Z][a-z]?[0-9]*)+$", max_length=1024)
    formal_charge: int = Field(ge=-15 * molfile.MAX_ATOMS, le=15 * molfile.MAX_ATOMS)
    xyz_sha256: _SHA
    warnings: list[_Note] = Field(max_length=32)


class _Preview(Payload):
    records: list[_Structure | _Rejected] = Field(min_length=1, max_length=molfile.MAX_RECORDS)
    valid_count: int = Field(ge=0, le=molfile.MAX_RECORDS)


class _Result(Payload):
    record: _Structure
    xyz: str = Field(min_length=1, max_length=262144)


def _parse(data: bytes, kind: str, position: int):
    """Only a fixed reader receives the original bytes, on its private stdin."""
    env = {k: os.environ[k] for k in ("SYSTEMROOT", "SYSTEMDRIVE", "WINDIR") if k in os.environ}
    for thread in (
        "OMP_NUM_THREADS",
        "OPENBLAS_NUM_THREADS",
        "MKL_NUM_THREADS",
        "VECLIB_MAXIMUM_THREADS",
    ):
        env[thread] = "1"
    try:
        with tempfile.TemporaryDirectory(prefix="mw-ctab-") as folder:
            env.update(dict.fromkeys(("HOME", "USERPROFILE", "TMP", "TEMP", "TMPDIR"), folder))
            proc = subprocess.run(
                [sys.executable, "-I", "-B", str(_WORKER), kind, str(position)],
                cwd=folder,
                env=env,
                shell=False,
                check=False,
                input=data,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                timeout=_TIMEOUT,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            )
        if proc.returncode or not 0 < len(proc.stdout) <= 1024**2:
            raise RuntimeError(_UNAVAILABLE)
        result = decode(proc.stdout.decode("utf-8"))
        if not isinstance(result, dict):
            raise TypeError
        return result
    except subprocess.TimeoutExpired:
        raise RuntimeError("本机结构核对超过 15 秒，已停止。请减少记录数或检查键表。") from None
    except (OSError, TypeError, ValueError, RecursionError, OverflowError):
        raise RuntimeError(_UNAVAILABLE) from None


def _read(body, route):
    try:
        if not 0 < len(body) <= MAX_REQUEST:
            raise ValueError
        model = {PREVIEW: _File, SELECT: _Selection, GROUP: _Group, PROJECT: _Create}[route]
        req = model.model_validate(decode(body.decode("utf-8")))
        raw = base64.b64decode(req.data_base64, validate=True)
        if not raw or base64.b64encode(raw).decode("ascii") != req.data_base64:
            raise ValueError
    except (ValueError, TypeError, RecursionError, OverflowError):
        if route in (GROUP, PROJECT):
            raise ValueError(
                "请按顺序选择同一 SDF 内 2–100 个不同有效条号。建项时需填写名称、研究方向、整数总电荷和多重度。"
            ) from None
        raise ValueError(INVALID) from None
    return req, raw


def _digest(data):
    return hashlib.sha256(data).hexdigest()


def _seal(row):
    return _digest(row.model_dump_json().encode()) if row.valid else None


def _result(data, info, records, position, *, identity=None):
    # Cross-check raw record boundaries in the parent before trusting any native result.
    if identity is None:
        parsed = _parse(data, info["kind"], position)
    else:
        envelope = {"sdf": data.decode("ascii"), "identity": identity}
        parsed = _parse(json.dumps(envelope).encode(), "pubchem", position)
    try:
        for key, expected in info.items():
            value = parsed.pop(key)
            if type(value) is not type(expected) or value != expected:
                raise ValueError
        if position:
            selection = _Result.model_validate(parsed)
            row = selection.record
            xyz = selection.xyz
            lines = xyz.split("\n")
            elements = [a["element"] for a in read_xyz(xyz).atoms]
            if (
                row.position != position
                or row.record_sha256 != _digest(records[position - 1][0])
                or row.xyz_sha256 != _digest(xyz.encode("ascii"))
                or lines[:2] != [str(row.atom_count), "MolWeave XYZ (Angstrom)"]
                or lines[-1]
                or len(lines) != row.atom_count + 3
                or any(not line.isprintable() for line in lines)
                or len(elements) != row.atom_count
                or elements.count("H") != row.hydrogen_count
                or _formula(elements) != row.formula
            ):
                raise ValueError
            return selection
        preview = _Preview.model_validate(parsed)
        if preview.valid_count != sum(r.valid for r in preview.records):
            raise ValueError
        for i, (row, (raw, complete)) in enumerate(zip(preview.records, records, strict=True), 1):
            if type(row.valid) is not bool or row.position != i or row.record_sha256 != _digest(raw):
                raise ValueError
            if row.valid and (
                not complete
                or row.fragment_count > row.atom_count
                or row.hydrogen_count > row.atom_count
                or row.bond_count > math.comb(row.atom_count, 2)
                or row.bond_count < row.atom_count - row.fragment_count
            ):
                raise ValueError
        return preview
    except (ValueError, KeyError, TypeError, OverflowError):
        raise RuntimeError(_UNAVAILABLE) from None


class _Reviews:
    """A bounded set of file and row fingerprints, scoped to this server instance."""

    def __init__(self):
        self.reviews = OrderedDict()
        self.groups = OrderedDict()
        self.busy = threading.Lock()

    def _group(self, req, data, info, records, key, entry):
        for token in list(self.groups):
            if self.groups[token][1] == req.preview_id:
                del self.groups[token]
        for i in req.positions:
            if i > len(records) or entry[2][i - 1] is None:
                raise ValueError(f"原第 {i} 条：没有通过文件预览，请选择有效的三维结构。")
        view = _result(data, info, records, 0)
        if tuple(_seal(r) for r in view.records) != entry[2] or time.monotonic() >= entry[0]:
            raise Conflict(_CHANGED)
        selection = sdf_group.assemble(info, records, view.records, req.positions)
        if time.monotonic() >= entry[0]:
            raise Conflict(_CHANGED)
        token = secrets.token_urlsafe(24)
        if len(self.groups) >= 32:
            self.groups.popitem(last=False)
        self.groups[token] = (
            time.monotonic() + _TTL,
            req.preview_id,
            key,
            req.positions,
            sdf_group.fingerprint(selection["receipt"]),
        )
        return {**selection, "group_id": token, "expires_in": _TTL}

    def _create(self, store, req, data, info, records, key):
        from .sdf_origin import create_project

        pending = self.groups.get(req.group_id)
        if not req.confirmed:
            raise Forbidden("请先核对构型顺序、原子编号、氢、立体化学和电子态，再确认独立建项。")
        if (
            not pending
            or pending[0] <= time.monotonic()
            or pending[2] != key
            or req.file_sha256 != info["file_sha256"]
            or pending[3] != req.positions
        ):
            raise Conflict(_CHANGED)
        view = _result(data, info, records, 0)
        selection = sdf_group.assemble(info, records, view.records, req.positions)
        receipt = selection["receipt"]
        if (
            pending[4] != sdf_group.fingerprint(receipt)
            or req.xyz_sha256 != receipt["xyz_sha256"]
            or pending[0] <= time.monotonic()
        ):
            raise Conflict(_CHANGED)
        project = create_project(store, req, selection)
        del self.groups[req.group_id]
        return public_project(project)

    def process(self, body, route, store):
        req, data = _read(body, route)
        if len(data) > molfile.MAX_BYTES:
            return None
        info, records = molfile._split(data, req.kind)
        # Retain reader identity and digests only. File and record data remain transient.
        key = (req.kind, info["file_sha256"], info["method"], info["rdkit_version"])
        if route == PROJECT:
            return self._create(store, req, data, info, records, key)
        if route == PREVIEW:
            view = _result(data, info, records, 0)
            ticket = secrets.token_urlsafe(24)
            now = time.monotonic()
            while self.reviews and (
                len(self.reviews) >= 32 or next(iter(self.reviews.values()))[0] <= now
            ):
                self.reviews.popitem(last=False)
            self.reviews[ticket] = (now + _TTL, key, tuple(_seal(r) for r in view.records))
            return {**info, **view.model_dump(), "preview_id": ticket, "expires_in": _TTL}

        entry = self.reviews.get(req.preview_id)
        if (
            not entry
            or entry[0] <= time.monotonic()
            or entry[1] != key
            or req.file_sha256 != info["file_sha256"]
        ):
            raise Conflict(_CHANGED)
        if route == GROUP:
            return self._group(req, data, info, records, key, entry)
        if req.position > len(records) or req.record_sha256 != _digest(records[req.position - 1][0]):
            raise Conflict(_CHANGED)
        expected = entry[2][req.position - 1]
        if expected is None:
            raise ValueError("所选记录未通过检查，请选择可用的三维结构。")
        result = _result(data, info, records, req.position)
        if (
            entry[0] <= time.monotonic()
            or expected != _seal(result.record)
            or req.xyz_sha256 != result.record.xyz_sha256
        ):
            raise Conflict(_CHANGED)
        return {
            "xyz": result.xyz,
            "receipt": {
                **info,
                "record": result.record.model_dump(),
                "software": "MolWeave",
                "version": __version__,
                "source": SOURCE,
                "units": "angstrom",
            },
        }


def register(app, error, store):
    reviews = _Reviews()

    @app.get("/api/sdf-example")
    def example():
        return Response(
            sdf_group.example(),
            media_type="chemical/x-mdl-sdfile",
            headers={"Content-Disposition": 'attachment; filename="MolWeave-ethanol.sdf"'},
        )

    async def read(request: Request):
        if not reviews.busy.acquire(blocking=False):
            raise Conflict("本机正在核对结构，请稍后重试。")
        try:
            body = await request.body()
            if len(body) > MAX_REQUEST:
                return error(413, LIMIT)
            result = await run_in_threadpool(reviews.process, body, request.url.path, store)
            return error(413, LIMIT) if result is None else result
        finally:
            reviews.busy.release()

    for route in ROUTES:
        app.post(route)(read)
