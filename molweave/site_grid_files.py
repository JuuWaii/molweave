"""Transport of eight human-run CP2K jobs. All reads in memory, fixed ASCII member names."""

from __future__ import annotations

import base64
import binascii
import io
import stat
import struct
import zipfile
import zlib
from hashlib import sha256

from . import __version__
from ._report_zip import Invalid, _block, require
from .review_archive import build_commit, review_zip
from .site_energy_export import _csv
from .solid._grid_setup import data_names
from .storage import encode

MAX_RAW = 12 * 1024**2
MAX_LOG = 2 * 1024**2
MAX_DECK = 65536
_END = struct.Struct("<4s4H2IH")
_HEADER = struct.Struct("<4s5H3I2H")
_BAD = (
    "请只打包 8 个指定目录的 deck.inp 和 run.out，文件齐全且不重复。"
    "使用普通无密码 ZIP，不附带上级目录、输入说明、隐藏文件或其他计算。"
)
_LIMIT = "ZIP 与 16 件原件总量各限 12 MiB，单份输入 64 KiB、日志 2 MiB。请勿截短或删改日志。"


class TooLarge(ValueError):
    pass


def _limit(value, maximum):
    if value > maximum:
        raise TooLarge(_LIMIT)
    require(value > 0)


def _extra(raw):
    # Accept common timestamps and ownership metadata from zip(1) and NTFS.
    # Never interpret alternative names, compression/encryption directives or Zip64.
    seen = set()
    while raw:
        kind, n = struct.unpack_from("<HH", raw)
        require(
            kind in (0x5455, 0x7875, 0x000A, 0x5855, 0x7855) and kind not in seen and n + 4 <= len(raw)
        )
        seen.add(kind)
        raw = raw[n + 4 :]


def _directory(raw):
    # Cap central-directory size and actual entry count before ZipFile parses it.
    require(len(raw) >= _END.size)
    sig, disk, start, here, total, length, offset, comment = _END.unpack_from(raw, len(raw) - _END.size)
    require(sig == b"PK\x05\x06" and not (disk or start or comment) and 16 <= here == total <= 24)
    require(46 * total <= length <= 16384 and offset + length + _END.size == len(raw))
    require(raw[-42:-38] != b"PK\x06\x07")
    pos = offset
    for _ in range(total):
        require(raw[pos : pos + 4] == b"PK\x01\x02")
        name, extra, note, volume = struct.unpack_from("<4H", raw, pos + 28)
        require(1 <= name <= 32 and extra <= 512 and note == volume == 0)
        pos += 46 + name + extra
    require(pos == offset + length)
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        entries = archive.infolist()
        require(archive.start_dir == offset and len(entries) == total)
    return offset, sorted(entries, key=lambda i: i.header_offset)


def _entry(raw, start, info, end):
    name = info.filename.encode("ascii")
    require(
        info.orig_filename == info.filename
        and info.header_offset == start
        and info.extract_version <= 20
        and info.create_system in (0, 3)
        and not (info.flag_bits & ~0x80E or info.external_attr & 0x400)
        and stat.S_IFMT(info.external_attr >> 16)
        in (0, stat.S_IFDIR if info.is_dir() else stat.S_IFREG)
        and info.compress_type in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)
    )
    _extra(info.extra)
    sig, version, flags, codec, _, _, crc, size, expanded, n, x = _HEADER.unpack_from(raw, start)
    start += _HEADER.size
    require(
        sig == b"PK\x03\x04"
        and flags == info.flag_bits
        and codec == info.compress_type
        and version == info.extract_version
        and x <= 512
        and len(name) == n
        and raw[start : start + n] == name
    )
    _extra(raw[start + n : start + n + x])
    start += n + x
    after = start + info.compress_size
    require(after <= end)
    sizes = (info.CRC, info.compress_size, info.file_size)
    if flags & 8:
        require((crc, size, expanded) in ((0, 0, 0), sizes))
        if raw[after : after + 4] == b"PK\x07\x08":
            after += 4
        require(struct.unpack_from("<3I", raw, after) == sizes)
        after += 12
    else:
        require((crc, size, expanded) == sizes)
    require(after <= end)
    if codec == zipfile.ZIP_STORED:
        require(info.file_size == info.compress_size)
        data = raw[start : start + info.file_size]
        require(zlib.crc32(data) == info.CRC)
    else:
        out = io.BytesIO()
        _block(memoryview(raw), start, info, out)
        data = out.getvalue()
    return data, after


def _unpack(raw, limits):
    end, entries = _directory(raw)
    dirs = {k.split("/")[0] + "/" for k in limits}
    parts, seen, offset = {}, set(), 0
    _limit(sum(info.file_size for info in entries), MAX_RAW)
    for info in entries:
        path = info.orig_filename
        require(path not in seen and (path in limits or path in dirs))
        seen.add(path)
        if path in limits:
            _limit(info.file_size, limits[path])
        else:
            require(info.file_size == 0)
        data, offset = _entry(raw, offset, info, end)
        if path in limits:
            parts[path] = data
    require(offset == end and parts.keys() == limits.keys())
    return parts


def _decode(text, limit):
    _limit(len(text), 4 * ((limit + 2) // 3))
    raw = base64.b64decode(text, validate=True)
    _limit(len(raw), limit)
    require(base64.b64encode(raw).decode("ascii") == text)
    return raw


def read(upload, decks):
    """No extraction, working directory, upload filenames or user paths."""
    limits = {p: MAX_DECK for p in decks}
    limits.update({p.replace("deck.inp", "run.out"): MAX_LOG for p in decks})
    try:
        if upload.archive is not None and upload.files is None:
            raw = _decode(upload.archive, MAX_RAW)
            return _unpack(raw, limits), sha256(raw).hexdigest()
        require(
            upload.archive is None and upload.files is not None and upload.files.keys() == limits.keys()
        )
        entries = {name: _decode(upload.files[name], limit) for name, limit in limits.items()}
        _limit(sum(map(len, entries.values())), MAX_RAW)
        return entries, None
    except TooLarge:
        raise
    except (
        ValueError,
        TypeError,
        IndexError,
        KeyError,
        struct.error,
        zipfile.BadZipFile,
        RuntimeError,
        OverflowError,
        OSError,
        zlib.error,
        binascii.Error,
    ):
        raise Invalid(_BAD) from None


def _context(data):
    source = data["source"]
    a, b = source["records"]
    return f"""机理谱 MolWeave {__version__} · 位点 A/B 网格对照
同批次 {source["run_id"]}，A = {a["system_id"]}，B = {b["system_id"]}。批次核对值 {data["batch_sha256"]}
CP2K {source["version"]} · {source["method"]} · {source["basis"]} · RKS，电荷 0，多重度 1。
ENERGY_FORCE，三维周期 XYZ，GPW，Monkhorst-Pack {source["k_mesh"]}。
EPS_SCF 1.0E-7，MAX_SCF 120，标准对角化。固定原下标和几何，未做弛豫。
a = 500/60、b = 750/60、c = 500/85、d = 750/85。顺序为 CUTOFF / REL_CUTOFF（Ry）。
目录 7 + 网格字母 + 体系号。7 代表 EPS_SCF 的指数绝对值。A/B 顺序决定差值方向。
"""


def inputs(data, decks):
    source = data["source"]
    needed = "、".join(data_names(source["plan_id"] == "cp2k-pbe-d3"))
    folders = "、".join(p["folder"] for p in data["points"])
    guide = (
        _context(data)
        + f"""
这是含晶胞和坐标的八份独立输入。没有复算结果。分享前核对结构与来源授权。
1. 在新建空目录中解压。核对 SHA256SUMS、points.csv 及 batch.json。文件夹为
{folders}
2. 在执行机确认 CP2K 2025.1 与同一份 {needed} 可用。八点使用相同程序、
   数据目录、进程数与线程设置。所需程序和数据不随本包提供。较高网格可能更慢、更占内存。
3. 在上述每个目录内各运行一次（无需机理谱），不要改输入，不要沿用旧重启文件或追加日志。
   {data["command"]}
   若可执行程序名不同，仅替换 cp2k 为本机对应版本的程序名。用户自行检查退出码、标准错误、
   收敛和正常结束。失败请在干净目录重做该点，保留完整原输出。基准 a 同样需要重算。
4. 交回上述八个目录各一对 deck.inp 和 run.out。请勿把日志中的本机信息公开。
   从根目录用系统压缩工具打成全新 ZIP。装有 zip 的终端可在此目录运行
   zip returned.zip 7*/deck.inp 7*/run.out
   只收这 16 件文件，根目录下直接是八个目录。不含其他附件。{_LIMIT}
5. 回到原项目的结果图谱，选原运行 A、B，打开网格对照，重新预览后选择回传 ZIP，
   明确允许本机核对。无需再次下载，也不会将外部结果写入项目。
"""
        + "\n".join(data["warnings"])
        + "\n"
    )
    files = {
        **decks,
        "README.txt": guide.encode(),
        "batch.json": encode(data),
        "points.csv": _csv(
            "grid role system_id CUTOFF_Ry REL_CUTOFF_Ry input output input_sha256",
            (
                [
                    p["key"],
                    p["role"],
                    p["system_id"],
                    p["cutoff_ry"],
                    p["rel_cutoff_ry"],
                    p["folder"] + "/deck.inp",
                    p["folder"] + "/run.out",
                    p["input_sha256"],
                ]
                for p in data["points"]
            ),
        ),
    }
    return review_zip(
        files, "site-grid-inputs", commit=build_commit(), batch_sha256=data["batch_sha256"]
    )


def review(data):
    local = data.get("local")
    if local:
        origin = (
            f"本机受控运行 {local['id']}，完成 8 点。安装摘要 {local['installation_sha256']}。\n"
            "本机各空目录使用 cp2k -i input.inp，记录标准输出和标准错误。\n"
            "review.json 中 local.command 为本机命令，顶层 command 仅为同一方案的外部运行示例。\n"
            "保留原机项目及独立位点网格目录以便复核。此表不附坐标、输入、日志和本机路径。"
        )
    else:
        origin = (
            "外部回传，逐点从日志核对。请把原项目、输入包和八对原件分开留存。本包不附原子坐标和原日志。"
        )
    guide = (
        _context(data)
        + f"""
{origin}
整胞 Δ = E(B) − E(A)，按日志 FORCE_EVAL 打印十进制 Eh 相减。正值只表示 B 数值较高。
1 Eh = {data["source"]["kj_mol_per_eh"]} kJ/mol，此处按每摩尔整胞计。未扣基底或客体。
points.csv 含每点电子能、最大力、行号（1 基）和文件摘要。对照原文件复查，不要用截图读数相减。
differences.csv 是四档 Δ 及各自减{"本机复算" if local else "回传"} a 的变化。changes.csv 是终点 Δ 减起点 Δ。
a→b、c→d 只改 CUTOFF，a→c、b→d 只改 REL_CUTOFF，a→d 两者都改。
original→a 比较相同参数下两次 Δ，须先核对重现性。不要将各边变化不加区分地相加。
表格软件可能舍入。完整十进制见 review.json 的 energy_printed 与 exact_eh。按 SHA256SUMS 校验。
receipt_sha256 是移除自身后，按键排序、无多余空格、非 ASCII 不转义的 UTF-8 JSON 的 SHA-256。
forces_sha256 为每行三个按 Decimal 字符串表示的力分量，以单个空格分隔，行间 LF，无末行 LF。
"""
        + "\n".join(data["warnings"])
        + "\n"
    )
    files = {
        "README.txt": guide.encode(),
        "review.json": encode(data),
        "points.csv": _csv(
            "grid role system_id folder CUTOFF_Ry REL_CUTOFF_Ry energy_Eh SCF_steps max_force_Eh_bohr max_atoms_1based energy_line forces_line input_sha256 output_sha256",
            (
                [
                    p["key"],
                    p["role"],
                    p["system_id"],
                    p["folder"],
                    p["cutoff_ry"],
                    p["rel_cutoff_ry"],
                    p["energy_printed"],
                    p["scf_steps"],
                    p["max_force"],
                    " ".join(map(str, p["max_atoms"])),
                    p["evidence_lines"]["energy"],
                    p["evidence_lines"]["forces"],
                    p["input_sha256"],
                    p["output_sha256"],
                ]
                for p in data["points"]
            ),
        ),
        "differences.csv": _csv(
            "grid CUTOFF_Ry REL_CUTOFF_Ry delta_Eh_per_cell delta_kJ_per_mol_cells vs_a_Eh vs_a_kJ_per_mol_cells",
            (
                [
                    r["key"],
                    r["cutoff_ry"],
                    r["rel_cutoff_ry"],
                    r["delta"]["exact_eh"],
                    r["delta"]["kj_mol"],
                    r["vs_base"]["exact_eh"],
                    r["vs_base"]["kj_mol"],
                ]
                for r in data["rows"]
            ),
        ),
        "changes.csv": _csv(
            "from_grid to_grid change_Eh_per_cell change_kJ_per_mol_cells control",
            (
                [c["from"], c["to"], c["change"]["exact_eh"], c["change"]["kj_mol"], c["label"]]
                for c in data["changes"]
            ),
        ),
    }
    return review_zip(
        files,
        "site-grid-local" if local else "site-grid-review",
        commit=build_commit(),
        batch_sha256=data["batch_sha256"],
        receipt_sha256=data["receipt_sha256"],
    )
