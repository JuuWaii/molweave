"""Bounded reader for MolWeave's native CP2K grid ZIP. Never extract or open attachments."""

from __future__ import annotations

import io
import json
import math
import re
import struct
import zlib
from datetime import datetime
from zipfile import ZIP_DEFLATED, BadZipFile, ZipFile

from . import grid_files, schema_versions, solid
from . import volume as volume_scan
from .grid_files import MAX_SIZE, MEMBER, digest
from .storage import Conflict, encode

END = struct.Struct("<4s4H2IH")
VERSIONS = schema_versions(19)
KPOINT_VERSIONS = schema_versions(27)
VOLUME_VERSIONS = schema_versions(36)
HEX = r"[0-9a-f]{64}"
ATTACHMENTS = frozenset(
    (
        "LICENSE",
        "NOTICE",
        "README.md",
        "SHA256SUMS",
        "comparison.svg",
        "manifest.json",
        "summary.json",
        "software/ATTRIBUTION.txt",
        "software/CITATION.cff",
        "software/MolWeave.ris",
        "software/MolWeave.enw",
        "software/MolWeave.bib",
    )
)
INVALID = "无法核对结果包的文件、格式或校验值。请使用执行端直接下载的完整 ZIP，不要改写或重新打包。"
NATIVE = (
    "只接受 MolWeave 0.19.0、0.20.0、0.21.0、0.22.0、0.23.0、0.24.0、0.25.0、0.26.0、0.27.0、0.28.0、0.29.0、0.30.0、0.31.0、0.32.0、0.33.0、0.34.0、0.35.0、0.36.0、0.37.0、0.38.0、0.39.0、0.40.0、0.41.0、0.42.0、0.43.0、0.44.0、0.45.0、0.46.0、0.47.0、0.48.0、0.49.0、0.50.0、0.51.0、0.52.0、0.53.0、0.54.0、0.55.0、0.56.0、0.57.0、0.58.0、0.59.0、0.60.0、0.61.0、0.62.0、0.63.0、0.64.0、0.65.0、0.66.0、0.67.0、0.68.0、0.69.0、0.70.0、0.71.0、0.72.0、0.73.0、0.74.0、0.75.0、0.76.0、0.77.0、0.78.0、0.79.0、0.80.0、0.81.0、0.82.0 或 0.83.0 本机运行成功的四点结果 ZIP。"
    "输入包、诊断包和外部复核包不能导入。"
)
DIFFERENT = "原包与当前晶胞、原子顺序或计算输入不一致。请用执行端相同结构和方案新建项目后再核验。"
KPOINT_NATIVE = "只接受 MolWeave 0.27.0、0.28.0、0.29.0、0.30.0、0.31.0、0.32.0、0.33.0、0.34.0、0.35.0、0.36.0、0.37.0、0.38.0、0.39.0、0.40.0、0.41.0、0.42.0、0.43.0、0.44.0、0.45.0、0.46.0、0.47.0、0.48.0、0.49.0、0.50.0、0.51.0、0.52.0、0.53.0、0.54.0、0.55.0、0.56.0、0.57.0、0.58.0、0.59.0、0.60.0、0.61.0、0.62.0、0.63.0、0.64.0、0.65.0、0.66.0、0.67.0、0.68.0、0.69.0、0.70.0、0.71.0、0.72.0、0.73.0、0.74.0、0.75.0、0.76.0、0.77.0、0.78.0、0.79.0、0.80.0、0.81.0、0.82.0 或 0.83.0 本机运行成功的三档 k 点结果 ZIP。请勿使用输入、诊断或派生包。"
VOLUME_NATIVE = "只接受本机执行后直接下载的七点体积扫描完整成功原包（0.36.0 起）。输入包、网格实验、诊断和外部复核包均不能导入。"
MISMATCH = "各档输入、原始日志或重算结果不一致。请在执行端复核成功后重新下载结果 ZIP。"
BAD = (
    ValueError,
    TypeError,
    KeyError,
    IndexError,
    AttributeError,
    ArithmeticError,
    RecursionError,
    struct.error,
    BadZipFile,
    zlib.error,
    NotImplementedError,
    OSError,
)


def versions(source):
    if source.get("experiment") == "volume":
        return VOLUME_VERSIONS
    return KPOINT_VERSIONS if source.get("experiment") == "kpoints" else VERSIONS


def _check(test):
    if not test:
        raise ValueError


def _entries(raw, member):
    # Bound the central directory *before* handing it to ZipFile. Native exports
    # have no ZIP64 locator, comments, prepended stubs, trailers or split volumes.
    scanning = member is grid_files.VOLUME_MEMBER
    size_limit = volume_scan.LIMIT if scanning else MAX_SIZE
    count_limit = 43 if scanning else 32
    _check(END.size <= len(raw) <= size_limit)
    sig, disk, first, total, count, size, offset, comment = END.unpack_from(raw, len(raw) - END.size)
    _check(sig == b"PK\x05\x06" and disk == first == comment == 0 and total == count)
    _check(1 <= count <= count_limit and 0 < size <= 4096 and offset + size + END.size == len(raw))
    _check(raw[-42:-38] != b"PK\x06\x07")
    with ZipFile(io.BytesIO(raw)) as archive:
        entries = archive.infolist()
        _check(len(entries) == count and archive.start_dir == offset)
    attachments = ATTACHMENTS - {"comparison.svg"} | {"report.html"} if scanning else ATTACHMENTS
    remaining = size_limit
    position = 0
    names = set()
    for info in entries:
        name = info.orig_filename
        _check(name == info.filename and name not in names and name.isascii())
        _check(name in attachments or member.fullmatch(name))
        names.add(name)
        _check(
            info.create_system in (0, 3)
            and info.create_version == info.extract_version == 20
            and info.external_attr == 0o600 << 16
            and info.compress_type == ZIP_DEFLATED
            and not (
                info.extra
                or info.comment
                or info.flag_bits
                or info.internal_attr
                or info.volume
                or info.reserved
            )
            and info.date_time == (1980, 1, 1, 0, 0, 0)
        )
        limit = {"output.out": 10 * 1024**2, "stderr.txt": 1024**2}.get(name.split("/")[-1], 256 * 1024)
        _check(0 < info.file_size <= min(remaining, limit) and 0 < info.compress_size <= size_limit)
        remaining -= info.file_size
        header = info.FileHeader()
        _check(info.header_offset == position and raw.startswith(header, position))
        position += len(header) + info.compress_size
        _check(position <= offset)
    _check(position == offset)
    return entries


def _unpack(raw, member=MEMBER):
    files = {}
    stream = memoryview(raw)
    for info in _entries(raw, member):
        # zipfile.read returns a prefix when an advertised size is too short.
        # Require one complete deflate stream, exact real size, and exact CRC.
        start = info.header_offset + len(info.FileHeader())
        codec = zlib.decompressobj(-zlib.MAX_WBITS)
        payload = codec.decompress(stream[start : start + info.compress_size], info.file_size + 1)
        _check(codec.eof and not codec.unused_data and not codec.unconsumed_tail)
        _check(len(payload) == info.file_size and zlib.crc32(payload) == info.CRC)
        files[info.filename] = payload
    checks = files.pop("SHA256SUMS")
    _check(checks == grid_files.checksums(files))
    files["SHA256SUMS"] = checks
    return files


def _time(value):
    return bool(
        re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}\.[0-9]{3}\+00:00", value)
        and datetime.fromisoformat(value).isoformat(timespec="milliseconds") == value
    )


def _origin(meta, scientific, archive_sha, allowed):
    run = meta["run"]
    _check(
        run["version"] in allowed and allowed.index(run["version"]) <= allowed.index(meta["version"])
    )
    _check(re.fullmatch(r"[0-9a-f]{32}", run["run_id"]) and _time(run["created_at"]))
    _check(
        re.fullmatch(HEX, run["engine_fingerprint"])
        and run["engine_fingerprint"] == scientific["fingerprint"]
    )
    _check(set(run) == {"version", "run_id", "created_at", "engine_fingerprint"})
    version = scientific["points"][0]["version"]
    _check(re.fullmatch(r"[0-9]+(?:\.[0-9]+)*", version) and len(version) <= 24)
    _check(re.fullmatch(HEX, archive_sha) and re.fullmatch(HEX, meta["source"]["source_sha256"]))
    return {
        "kind": "external",
        "archive_sha256": archive_sha,
        "archive_version": meta["version"],
        "run_version": run["version"],
        "run_id": run["run_id"],
        "created_at": run["created_at"],
        "cp2k_version": version,
        "source_sha256": meta["source"]["source_sha256"],
    }


def result_view(summary, source, run_id, created_at):
    if source.get("experiment") in ("kpoints", "volume"):
        return {**source, **summary, "run_id": run_id, "created_at": created_at}
    return {
        **summary,
        "run_id": run_id,
        "created_at": created_at,
        **{
            k: source[k]
            for k in (
                "plan_id",
                "method",
                "basis",
                "atom_count",
                "k_mesh",
                "volume_a3",
                "source_sha256",
            )
        },
    }


def _match_source(meta, source, decks, files):
    original = meta["source"]
    if original.get("plan_id") != source["plan_id"] or original.get("d3") is not source["d3"]:
        raise Conflict("PBE / PBE-D3 方案不一致。请在同方案的独立项目中打开原始结果包。")
    # POSCAR/CIF comments and whitespace are not part of CP2K's physical inputs.
    # Keep both file hashes. Every byte of the canonical decks must still match.
    volume = original["volume_a3"]
    expected = {**source, "source_sha256": original["source_sha256"], "volume_a3": volume}
    if (
        type(volume) is not float
        or not math.isclose(volume, source["volume_a3"], rel_tol=1e-14)
        or not all(files.get(k + "/input.inp") == deck for k, deck in decks.items())
        or encode(expected) != encode(original)
    ):
        raise Conflict(DIFFERENT)
    return expected


def _match_attachments(files, original, data, summary, meta):
    run = meta["run"]
    view = result_view(summary, original, run["run_id"], run["created_at"])
    expected = grid_files.members(original, data, view, run, version=meta["version"])
    # Windows source checkouts may have CRLF in these three verbatim text files.
    for name in ("LICENSE", "NOTICE", "software/CITATION.cff"):
        _check(files[name].replace(b"\r\n", b"\n") == expected[name].replace(b"\r\n", b"\n"))
        expected[name] = files[name]
    # Checksums have already been checked against the incoming bytes.
    expected["SHA256SUMS"] = files["SHA256SUMS"]
    if expected["summary.json"] != files["summary.json"]:
        raise Conflict(MISMATCH)
    _check(files == expected)


def _replay(project, plan, source, science):
    scope = source.get("experiment", "grid")
    if scope == "volume":
        replay = solid.replay_volume
    else:
        replay = solid.replay_kpoints if scope == "kpoints" else solid.replay_grid
    summary, data = replay(project, plan, science)
    _check(data == science and summary["status"] == "success")
    report = json.loads(data[scope + ".json"])
    if scope == "volume":
        volume_scan.validate(source, summary, report, data)
    return summary, data, report


def verify(project, plan, source, decks, raw):
    """Return only trusted structured values, rebuilt tables, and verified text evidence."""
    try:
        member = grid_files.member_pattern(source)
        scope = source.get("experiment", "grid")
        files = _unpack(raw, member)
        meta = json.loads(files["manifest.json"])
        if (
            meta.get("kind") != "cp2k-" + scope + "-results"
            or meta.get("status") != "success"
            or meta.get("version") not in versions(source)
            or meta.get("schema_version") != 1
        ):
            raise Conflict({"volume": VOLUME_NATIVE, "kpoints": KPOINT_NATIVE, "grid": NATIVE}[scope])
        original = _match_source(meta, source, decks, files)
        science = {k: v for k, v in files.items() if member.fullmatch(k)}
        try:
            summary, data, report = _replay(project, plan, source, science)
        except BAD as exc:
            raise Conflict(MISMATCH) from exc
        origin = _origin(
            meta,
            report,
            digest(raw),
            versions(source),
        )
        _match_attachments(files, original, data, summary, meta)
        return summary, data, origin, meta["run"]["engine_fingerprint"]
    except BAD as exc:
        raise Conflict(INVALID) from exc


def verify_saved(project, plan, data, origin, fingerprint, *, source):
    """Re-derive physics from persisted raw text; no uploaded ZIP or graphics are stored."""
    summary, _, report = _replay(project, plan, source, data)
    meta = {
        "version": origin["archive_version"],
        "source": {"source_sha256": origin["source_sha256"]},
        "run": {
            "version": origin["run_version"],
            "run_id": origin["run_id"],
            "created_at": origin["created_at"],
            "engine_fingerprint": fingerprint,
        },
    }
    _check(meta["version"] in versions(source))
    _check(
        origin
        == _origin(
            meta,
            report,
            origin["archive_sha256"],
            versions(source),
        )
    )
    return summary
