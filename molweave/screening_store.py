"""Private screening choices outside every project. No titles, queries, identifiers or notes."""

from __future__ import annotations

import os
import stat
import tempfile
import threading
from contextlib import suppress
from hashlib import sha256
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, model_validator

from .assistant._protocol import decode
from .models import Payload
from .storage import Conflict, encode, uid

MAX_BATCHES = 64
MAX_RECORDS = 12_000
MAX_BYTES = 4 * 1024**2
BAD = "本机筛读文件或目录不安全、已损坏或版本不受支持。已保留原件，仍可查看公开汇总。"
STALE = "筛读决定已变化，请重新打开本机筛读，核对后再操作。"
_FULL = "每个项目最多保存 64 批、共 12,000 条决定。请先单独下载备份，再清空不用的批次。"
# The launcher locks the data home across processes. Also serialize the final
# compare-and-replace for simultaneous windows or app instances in one process.
_COMMIT = threading.Lock()
Digest = Annotated[str, Field(pattern="^[a-f0-9]{64}$")]


def fingerprint(value):
    return sha256(encode(value)).hexdigest()


class Decision(Payload):
    status: Literal["unread", "review", "keep", "exclude"]
    reason: Literal["", "method", "system", "metadata", "fulltext", "goal", "other"]

    @model_validator(mode="after")
    def validate_pair(self):
        if (self.status == "exclude" and not self.reason) or (self.status == "unread" and self.reason):
            raise ValueError
        return self


class Batch(Payload):
    receipts: Digest
    decisions: dict[Digest, Decision] = Field(min_length=1, max_length=4200)

    @model_validator(mode="after")
    def sparse(self):
        if any(v.status == "unread" for v in self.decisions.values()):
            raise ValueError
        return self


class Index(Payload):
    schema_version: int = Field(ge=1, le=1)
    owner: Digest
    generation: str = Field(pattern="^[0-9a-f]{32}$")
    batches: dict[Digest, Batch] = Field(max_length=MAX_BATCHES)
    sha256: Digest

    def check(self, owner):
        if (
            self.owner != owner
            or fingerprint(self.model_dump(exclude={"sha256"})) != self.sha256
            or sum(len(b.decisions) for b in self.batches.values()) > MAX_RECORDS
        ):
            raise ValueError
        return self

    def edited(self, scope, receipts, decisions):
        batches = self.batches.copy()
        if decisions:
            batches[scope] = Batch(receipts=receipts, decisions=decisions)
        else:
            batches.pop(scope, None)
        if len(batches) > MAX_BATCHES or sum(len(b.decisions) for b in batches.values()) > MAX_RECORDS:
            raise Conflict(_FULL)
        # Keep a fresh generation even after the last removal. An old window
        # must not become writable just because the list happens to be empty again.
        return _index(self.owner, uid(), batches)


def _index(owner, generation, batches):
    body = {
        "schema_version": 1,
        "owner": owner,
        "generation": generation,
        "batches": {k: v.model_dump() for k, v in batches.items()},
    }
    return Index(**body, sha256=fingerprint(body))


def _ordinary(info):
    return (
        stat.S_ISREG(info.st_mode)
        and info.st_nlink == 1
        and 0 < info.st_size <= MAX_BYTES
        and not getattr(info, "st_file_attributes", 0) & 0x400
    )


class PrivateFile:
    def __init__(self, root, identity, pid):
        self.owner = fingerprint(["molweave.screening.owner.v1", pid])
        self.path = root / f"screening-{self.owner}.json"
        self.identity = identity
        self.check_home()

    def check_home(self):
        root = self.path.parent
        try:
            info = root.lstat()
            if (
                not stat.S_ISDIR(info.st_mode)
                or getattr(info, "st_file_attributes", 0) & 0x400
                or not os.path.samestat(self.identity, info)
                or root.resolve(strict=True) != root
            ):
                raise ValueError
        except (ValueError, RuntimeError, OSError):
            raise RuntimeError(BAD) from None

    def read(self):
        self.check_home()
        try:
            try:
                before = self.path.lstat()
            except FileNotFoundError:
                return _index(self.owner, "0" * 32, {})
            flags = getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
            if not _ordinary(before):
                raise ValueError
            with open(self.path, "rb", opener=lambda p, f: os.open(p, f | flags)) as stream:
                info = os.fstat(stream.fileno())
                if not _ordinary(info) or not os.path.samestat(before, info):
                    raise ValueError
                raw = stream.read(MAX_BYTES + 1)
            if len(raw) != info.st_size:
                raise ValueError
            index = Index.model_validate(decode(raw.decode("utf-8"))).check(self.owner)
            if index.generation == "0" * 32 or encode(index.model_dump()) != raw:
                raise ValueError
            return index
        except (OSError, ValueError, TypeError, OverflowError, RecursionError):
            raise RuntimeError(BAD) from None

    def verify(self, previous):
        if self.read().sha256 != previous.sha256:
            raise Conflict(STALE)

    def replace(self, updated, authorize):
        """Authorize against the live project and revision inside the publication lock."""
        raw = encode(updated.check(self.owner).model_dump())
        if len(raw) > MAX_BYTES:
            raise Conflict(_FULL)
        self.check_home()
        temp = info = None
        try:
            with tempfile.NamedTemporaryFile(
                dir=self.path.parent, prefix=".screening-", suffix=".tmp", delete=False
            ) as stream:
                temp = Path(stream.name)
                info = os.fstat(stream.fileno())
                stream.write(raw)
                stream.flush()
                os.fsync(stream.fileno())
            with _COMMIT:
                authorize()
                self.check_home()
                current = temp.lstat()
                if (
                    not _ordinary(current)
                    or not os.path.samestat(info, current)
                    or current.st_size != len(raw)
                ):
                    raise RuntimeError(BAD)
                with temp.open("rb") as check:
                    if (
                        not os.path.samestat(info, os.fstat(check.fileno()))
                        or check.read(len(raw) + 1) != raw
                    ):
                        raise RuntimeError(BAD)
                os.replace(temp, self.path)
                temp = None
        except OSError:
            raise RuntimeError("无法保存本机筛读，请检查数据目录权限与可用空间。") from None
        finally:
            if temp is not None:
                with suppress(OSError, RuntimeError):
                    self.check_home()
                    if info is not None and os.path.samestat(info, temp.lstat()):
                        temp.unlink(missing_ok=True)
