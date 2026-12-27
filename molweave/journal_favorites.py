"""Explicit, local-only ISSN shortcuts. A lookup result never becomes a project record."""

from __future__ import annotations

import hashlib
import os
import secrets
import stat
import tempfile
import threading
import time
from collections import Counter, OrderedDict
from datetime import date
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, field_validator, model_validator

from . import __version__, schema_versions
from .assistant._protocol import decode
from .cnjournals import catalog
from .cnjournals._catalog import journal_key, title_matches
from .literature import journals
from .literature.journal import journal_code
from .models import Payload, PlanChoice
from .storage import Conflict, encode

FILE = "journal-favorites.json"
LIMIT = 24
TTL = 600
_MAX_BYTES = 64 * 1024
# The launcher already takes an exclusive process lock on the entire data home.
# This short in-process lock covers only local file operations, never network I/O.
_FILE_LOCK = threading.Lock()
_BAD = "本机常用期刊文件不可读、已损坏或版本不受支持。已保留原件，仍可单独查刊。"
_STALE = "常用期刊或项目已变化，请刷新常用列表后重新选择。"
_EXPIRED = "查刊结果已失效、已保存或不属于当前选择，请重新查刊后再存常用。"
_Token = Annotated[str, Field(pattern="^[a-zA-Z0-9_-]{32}$")]
_Code = Annotated[str, Field(pattern="^[0-9]{4}-[0-9]{3}[0-9X]$")]


class ListFavorites(PlanChoice):
    """Read the shared list in the current project context."""


class Remove(ListFavorites):
    revision: _Token
    issn: _Code

    @field_validator("issn")
    @classmethod
    def valid_code(cls, value):
        return journal_code(value)


class Add(Remove):
    result_id: _Token
    row_id: str = Field(pattern=r"^(?:CR-[1-8]|S[1-9][0-9]{0,17}|[0-9]{4}-[0-9]{3}[0-9X])$")


class _Item(Payload):
    issn: _Code
    display_name: str = Field(min_length=1, max_length=200)
    source: Literal["local", "crossref", "openalex"]
    editions: list[Literal["print", "electronic"]] = Field(max_length=2)
    saved_on: str = Field(pattern=r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")
    version: str

    @model_validator(mode="after")
    def check(self):
        if (
            self.issn != journal_code(self.issn)
            or self.display_name != journals._plain(self.display_name, 200)
            or self.editions not in ([], ["print"], ["electronic"], ["print", "electronic"])
            or (self.editions and self.source != "crossref")
            or date.fromisoformat(self.saved_on).isoformat() != self.saved_on
            or self.version not in schema_versions(42)
        ):
            raise ValueError
        return self


class _Document(Payload):
    schema_version: int = Field(ge=1, le=1)
    generation: _Token
    items: list[_Item] = Field(max_length=LIMIT)
    sha256: str = Field(pattern="^[a-f0-9]{64}$")

    def checked(self):
        body = self.model_dump(exclude={"sha256"})
        if len({item.issn for item in self.items}) != len(self.items) or (
            self.sha256 != hashlib.sha256(encode(body)).hexdigest()
        ):
            raise ValueError
        return body


def _regular(info):
    return (
        stat.S_ISREG(info.st_mode)
        and info.st_nlink == 1
        and not (getattr(info, "st_file_attributes", 0) or 0) & 0x400
        and 0 < info.st_size <= _MAX_BYTES
    )


def _read(path):
    """Absence means an empty list. All other read or format errors block replacement."""
    try:
        try:
            before = path.lstat()
        except FileNotFoundError:
            return {"generation": "", "items": []}
        if not _regular(before):
            raise ValueError
        extra = getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
        with open(path, "rb", opener=lambda p, flags: os.open(p, flags | extra)) as stream:
            actual = os.fstat(stream.fileno())
            if not _regular(actual) or not os.path.samestat(before, actual):
                raise ValueError
            raw = stream.read(_MAX_BYTES + 1)
        if len(raw) != actual.st_size:
            raise ValueError
        return _Document.model_validate(decode(raw.decode("utf-8"))).checked()
    except (OSError, ValueError, TypeError, RecursionError, OverflowError):
        raise RuntimeError(_BAD) from None


def _write(path, previous, items):
    body = {"schema_version": 1, "generation": secrets.token_urlsafe(24), "items": items}
    document = _Document(**body, sha256=hashlib.sha256(encode(body)).hexdigest())
    checked = document.checked()
    raw = encode(document.model_dump())
    if len(raw) > _MAX_BYTES:
        raise RuntimeError("常用期刊文件过大，未写入。")
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(
            dir=path.parent, prefix=".journals-", suffix=".tmp", delete=False
        ) as stream:
            tmp = Path(stream.name)
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        # Do not replace an externally changed or newly damaged file.
        if _read(path) != previous:
            raise Conflict(_STALE)
        os.replace(tmp, path)
    except OSError:
        raise RuntimeError("本机常用期刊未能写入，请检查数据目录权限和可用空间。") from None
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)
    return checked


def _reason(source, row, directory):
    title = row["display_name"]
    if journals._plain(title, 200) != title:
        return "刊名缺失或含不适合保存的内容。"
    matches = [entry for entry in directory if set(row["issns"]).intersection(entry["issns"])]
    titles = [entry for entry in directory if title_matches(entry, title)]
    if source == "local":
        if not (
            len(matches) == 1
            and row["id"] == matches[0]["issn"]
            and title == matches[0]["name"]
            and row["issns"] == matches[0]["issns"]
        ):
            return "本机目录与此条记录不一致，请重新核对。"
    elif len(matches) > 1:
        return "同条记录的刊号对应本机目录中的多本期刊，请分刊核对。"
    elif matches != titles:
        return "刊名与刊号在本机目录中不一致，请先核对原刊和版本。"
    return ""


def _options(result):
    source, rows = result["source"], result["rows"]
    counts = Counter(code for row in rows for code in row["issns"])
    directory = catalog()
    available = {}
    options = []
    for row in rows:
        issue = _reason(source, row, directory)
        for code in row["issns"]:
            reason = issue
            if counts[code] != 1 or journals.hidden_collision(code) in row["warnings"]:
                reason = "本页不同记录共用这一刊号，请另按刊号核对。"
            if not reason:
                available[(row["id"], code)] = {
                    "issn": code,
                    "display_name": row["display_name"],
                    "source": source,
                    "editions": list(row.get("issn_types", {}).get(code, ())),
                }
            options.append({"row_id": row["id"], "issn": code, "reason": reason})
    return available, options


def _check_duplicate(items, candidate):
    for item in items:
        if item["issn"] != candidate["issn"]:
            continue
        a, b = item["display_name"], candidate["display_name"]
        alias = any(
            item["issn"] in entry["issns"] and title_matches(entry, a) and title_matches(entry, b)
            for entry in catalog()
        )
        if journal_key(a) != journal_key(b) and not alias:
            raise Conflict("该 ISSN 的已存刊名与本次不同。请核对是否同刊，未覆盖常用项。")
        if item["editions"] and candidate["editions"] and item["editions"] != candidate["editions"]:
            raise Conflict("同一 ISSN 的版本标记与原有记录不同，请核对印刷版和网络版。未覆盖。")
        raise Conflict("该 ISSN 已在常用期刊中，保留原有快照。")
    if len(items) >= LIMIT:
        raise Conflict(f"本机最多保留 {LIMIT} 个常用刊号，请先移除不再使用的条目。")


def _context(project):
    return project["id"], project["selected_plan_id"], project["updated_at"]


class Favorites:
    """Short-lived result handles and a separate, explicit, revision-checked local list."""

    def __init__(self, root):
        self.path = root / FILE
        self.session = secrets.token_bytes(32)
        self._offers = OrderedDict()
        self._lock = threading.Lock()

    def invalidate(self, pid):
        with self._lock:
            self._offers.pop(pid, None)

    def offer(self, project, result):
        available, options = _options(result)
        key = secrets.token_urlsafe(24)
        with self._lock:
            now = time.monotonic()
            self._offers.pop(project["id"], None)
            while self._offers and (
                len(self._offers) >= 32 or next(iter(self._offers.values()))[0] <= now
            ):
                self._offers.popitem(last=False)
            # Retain only the explicit eligible choices. Do not keep the query or raw response.
            self._offers[project["id"]] = (now + TTL, key, _context(project), available)
        return {**result, "favorites": {"result_id": key, "expires_in": TTL, "options": options}}

    def _view(self, project, body):
        stamp = self.session + encode([_context(project), body])
        return {
            "revision": hashlib.sha256(stamp).hexdigest()[:32],
            "limit": LIMIT,
            "items": body["items"],
        }

    def handle(self, project, req):
        with _FILE_LOCK, self._lock:
            old = _read(self.path)
            view = self._view(project, old)
            if not isinstance(req, Remove):
                return view
            if req.revision != view["revision"]:
                raise Conflict(_STALE)
            items = old["items"]
            if isinstance(req, Add):
                offer = self._offers.get(project["id"])
                ref = req.row_id, req.issn
                if not (
                    offer
                    and offer[0] > time.monotonic()
                    and offer[1] == req.result_id
                    and offer[2] == _context(project)
                    and ref in offer[3]
                ):
                    raise Conflict(_EXPIRED)
                item = dict(offer[3][ref], saved_on=date.today().isoformat(), version=__version__)
                _check_duplicate(items, item)
                saved = _write(self.path, old, [item, *items])
                del offer[3][ref]
            else:
                kept = [item for item in items if item["issn"] != req.issn]
                if len(kept) == len(items):
                    raise Conflict(_STALE)
                saved = _write(self.path, old, kept)
            return self._view(project, saved)
