"""Bounded, read-only reader for the *writer's* ZIP dialect. No extraction."""

import hashlib
import io
import json
import math
import re
import stat
import struct
import zipfile
import zlib

from .storage import RESERVED

MIB = 1024**2
MAX_UPLOAD = 256 * MIB
MAX_TOTAL = 512 * MIB
MAX_FILES = 8192
_END = struct.Struct("<4s4H2LH")
_PATH = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9._+-]{0,99}")
_BAD = "ZIP 目录、压缩数据或条目边界异常。请索取未经修改的原始 ZIP。"
_LIMIT = "报告超限。ZIP 至多 256 MiB，展开合计至多 512 MiB、8192 项。请分项目导出。"
_DATA = "ZIP 内的 JSON 结构、编码或数值异常。请重新导出原包。"


class Invalid(ValueError):
    """Only fixed, non-sensitive messages reach the user."""


class Limit(Invalid):
    pass


def require(condition, problem=_BAD):
    if not condition:
        raise Invalid(problem)


def digest(value):
    return hashlib.sha256(value).hexdigest()


def _unique(items):
    result = dict(items)
    require(len(result) == len(items), _DATA)
    return result


def _real(token):
    value = float(token)
    require(math.isfinite(value), _DATA)
    return value


_DEPTH = "报告中的 JSON 层级过深，无法安全核对。请重新导出。"


def _validate_tree(value, depth=0):
    # Keep hostile nesting out of later pretty-printing, string joins and comparisons.
    if depth > 64:
        raise Limit(_DEPTH)
    if isinstance(value, dict):
        for k, item in value.items():
            require(len(k) <= 1024, _DATA)
            _validate_tree(item, depth + 1)
    elif isinstance(value, list):
        for item in value:
            _validate_tree(item, depth + 1)
    elif isinstance(value, str):
        value.encode("utf-8", errors="strict")


def _directory(raw):
    size = len(raw)
    require(size >= _END.size)
    if size > MAX_UPLOAD:
        raise Limit(_LIMIT)
    mark, disk, start, here, count, length, offset, comment = _END.unpack_from(raw, size - _END.size)
    require(mark == b"PK\x05\x06" and not (disk or start or comment) and here == count > 0)
    if count > MAX_FILES:
        raise Limit(_LIMIT)
    require(46 * count <= length <= 286 * count and offset + length + _END.size == size)
    # Disallow Zip64 interpretation and validate the count before ZipFile allocates entries.
    require(raw[size - 42 : size - 38] != b"PK\x06\x07")
    pos = offset
    for _ in range(count):
        require(raw[pos : pos + 4] == b"PK\x01\x02" and pos + 46 <= size - _END.size)
        name, extra, note, volume = struct.unpack_from("<4H", raw, pos + 28)
        require(0 < name <= 240 and not (extra or note or volume))
        pos += 46 + name
    require(pos == size - _END.size)
    return offset, count


def _paths(entries):
    files, dirs = set(), {}
    for info in entries:
        name = info.orig_filename
        parts = name.split("/")
        require(
            name == info.filename
            and len(parts) <= 12
            and all(_PATH.fullmatch(p) and not p.endswith(".") and not RESERVED.match(p) for p in parts)
            and name.lower() not in files
            and name.lower() not in dirs,
            "ZIP 含有重复、含混或不安全的条目名。请使用原包。",
        )
        files.add(name.lower())
        for i in range(1, len(parts)):
            folder = "/".join(parts[:i])
            key = folder.lower()
            require(key not in files and dirs.setdefault(key, folder) == folder)


def _block(raw, start, info, output=None):
    """Require a complete, single raw DEFLATE stream, even after advertised EOF."""
    z = zlib.decompressobj(-zlib.MAX_WBITS)
    sha = hashlib.sha256()
    length = crc = 0
    end = start + info.compress_size
    while start < end:
        next_pos = min(end, start + 65536)
        chunk = bytes(raw[start:next_pos])
        start = next_pos
        while chunk:
            data = z.decompress(chunk, min(info.file_size - length + 1, 262144))
            length += len(data)
            require(length <= info.file_size and not z.unused_data)
            sha.update(data)
            crc = zlib.crc32(data, crc)
            if output is not None:
                output.write(data)
            chunk = z.unconsumed_tail
    require(
        z.eof and crc == info.CRC and length == info.file_size,
        "压缩条目缺失、截断或 CRC 不符。请重新取得原始 ZIP。",
    )
    return sha.hexdigest()


class Archive:
    def __init__(self, source: io.BytesIO, raw: memoryview):
        self.raw = raw
        offset, count = _directory(raw)
        with zipfile.ZipFile(source) as z:
            entries = z.infolist()
            require(z.start_dir == offset and len(entries) == count)
        _paths(entries)
        self.total = sum(i.file_size for i in entries)
        if self.total > MAX_TOTAL:
            raise Limit(_LIMIT)
        self.entries = {}
        self.hashes = {}
        pos = 0
        for info in entries:
            require(
                info.create_system in (0, 3)
                and info.create_version == info.extract_version == 20
                and not (
                    info.flag_bits or info.reserved or info.internal_attr or info.external_attr & 0xFFFF
                )
                and stat.S_IFMT(info.external_attr >> 16) in (0, stat.S_IFREG)
                and info.compress_type == zipfile.ZIP_DEFLATED
                and info.header_offset == pos
            )
            header = info.FileHeader()
            require(raw[pos : pos + len(header)] == header)
            pos += len(header)
            self.entries[info.filename] = (pos, info)
            pos += info.compress_size
            require(pos <= offset)
        require(pos == offset)
        self.check_layout()
        for name, (start, info) in self.entries.items():
            self.hashes[name] = _block(raw, start, info)
        expected = "".join(f"{self.hashes[k]}  {k}\n" for k in sorted(self.hashes) if k != "SHA256SUMS")
        require(
            self.hashes["SHA256SUMS"] == digest(expected.encode()),
            "SHA256SUMS 与包内文件、顺序或摘要不符。请勿沿用该包。",
        )
        self.json_budget = 3_000_000

    def check_layout(self):
        # Subtypes must establish the exact permitted member set and consent
        # before the first compressed byte is read, even for checksum validation.
        require(
            {
                "manifest.json",
                "SHA256SUMS",
                "metadata/project.json",
                "metadata/evidence.json",
                "report.md",
                "report.html",
            }
            <= self.entries.keys()
            and self.entries.keys().isdisjoint({"screening.json", "screening.csv"}),
            "这不是机理谱的常规完整报告。请从「文献与导出」取得完整报告 ZIP，单项下载包不适用。",
        )

    def size(self, name):
        return self.entries[name][1].file_size

    def read(self, name, limit=8 * MIB):
        require(name in self.entries, "清单缺少相应文件。请重新导出原包。")
        start, info = self.entries[name]
        if info.file_size > limit:
            raise Limit("报告中的索引或文档过大，无法安全核对。请减少记录后重新导出。")
        out = io.BytesIO()
        _block(self.raw, start, info, out)
        return out.getvalue()

    def json(self, name, limit=32 * MIB):
        data = self.read(name, limit)
        self.json_budget -= sum(data.count(c) for c in (b",", b"[", b"{", b":"))
        if self.json_budget < 0:
            raise Limit("报告中的索引过于复杂，无法安全核对。请减少记录后重新导出。")
        try:
            value = json.loads(
                data.decode("utf-8"),
                object_pairs_hook=_unique,
                parse_float=_real,
                parse_constant=_real,
            )
        except RecursionError:
            # Decoder recursion limits vary by interpreter. Classify deep inputs
            # the same way as a tree rejected by the explicit depth check below.
            raise Limit(_DEPTH) from None
        _validate_tree(value)
        return value
