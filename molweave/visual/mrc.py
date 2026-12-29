"""Single-volume MRC2014, preserving the sample frame of an explicit X/Y/Z CUBE.

https://www.ccpem.ac.uk/mrc-format/mrc2014/  table and notes 3, 4, 6, 9–11
No rendering process, filesystem, coordinate fitting, resampling or density scaling.
"""

from __future__ import annotations

import re
import struct
from dataclasses import dataclass
from hashlib import sha256

import numpy as np

from .cube import read_grid
from .formats import TABLE
from .pymol_render import BOHR

MAX_FILE = 16 * 1024**2
POSITION_LIMIT = 2e-6
STEP_FRACTION = 1e-4
# Fixed, display-only contour suggestions, never interpolated from user text.
_FIELDS = {
    "density": ("总电子密度", "e/bohr³", "electron density (e/bohr^3)", (0.004,)),
    "orbital": ("轨道振幅", "bohr^(-3/2)", "orbital amplitude (bohr^-3/2)", (0.04, -0.04)),
    "difference": ("差分电子密度", "e/bohr³", "density difference (e/bohr^3)", (0.001, -0.001)),
}
_UNITS = re.compile(
    r"angstrom|ångstr[oö]m|[ÅÅ]|埃|(?:units?|length|spacing|coordinates?)\s*[:=(]?\s*(?:nm|pm|ang\b|a\b|nanomet|picomet)",
    re.IGNORECASE,
)
_XYZ = re.compile(r"\b(outer|middle|inner)\s+loop\s*[:=]?\s*([xyz])\b", re.IGNORECASE)
_POSITION_ERROR = "MRC 单精度无法充分保留原点或采样间距。请核对单位、坐标范围及间距后重导。"
_FIELD_ERROR = "标量转单精度将溢出、下溢或损失有效差异。请保留原 CUBE，核对数值与单位。"


@dataclass
class Map:
    data: bytes
    xyz: bytes
    cube: bytes
    view: dict
    geometry: dict


def _parse(data, quantity):
    if not data or len(data) > MAX_FILE:
        raise ValueError("请选择单份非空 CUBE，文件不超过 16 MiB。")
    try:
        text = data.decode("utf-8-sig").replace("\r\n", "\n").replace("\r", "\n")
    except UnicodeDecodeError as exc:
        raise ValueError("请选择 UTF-8 或 ASCII 的单标量场 CUBE 文本。") from exc
    lines = text.split("\n", 2)
    if len(lines) != 3 or any(
        len(c) > 4096 or re.search(r"[\x00-\x08\x0b-\x1f\x7f-\x9f\u2028\u2029]", c) for c in lines[:2]
    ):
        raise ValueError("前两行须为简短的 CUBE 注释，不能有二进制内容。")
    # Free text may invalidate a declared convention, but can never set one.
    comment = "\n".join(lines[:2])
    if _UNITS.search(comment):
        raise ValueError("注释提示长度单位可能并非 bohr。请取得明确使用 bohr 的原始网格。")
    first = lines[0].strip().lower()
    if re.search(
        r"\b(?:electrostatic potential|spin density|mep|esp)\b|静电势|自旋密度", comment, re.IGNORECASE
    ):
        raise ValueError(
            "注释提示可能是电势或自旋场。此工具仅支持总电子密度、差分电子密度和实轨道振幅。"
        )
    if first.startswith(
        (
            "molweave density difference",
            "molweave electron density difference",
            "molweave | density difference",
        )
    ):
        declared = "difference"
    elif first.startswith(
        ("molweave mo ", "molweave | orbital amplitude", "orbital value in real space")
    ):
        declared = "orbital"
    elif first.startswith(
        ("molweave electron density ", "molweave | electron density", "electron density in real space")
    ):
        declared = "density"
    else:
        declared = None
    if declared and declared != quantity:
        raise ValueError("文件标记与所选物理量不一致。请查明原计算输出的定义后再选。")
    order = {"outer": "x", "middle": "y", "inner": "z"}
    if any(order[k.lower()] != axis.lower() for k, axis in _XYZ.findall(comment)) or any(
        order[k] != axis
        for axis, k in re.findall(r"\b([xyz])\s+(outer|middle|inner)\b", comment.lower())
    ):
        raise ValueError("轴顺序不符。仅支持 X 最慢、Y 居中、Z 最快的 CUBE。")
    body = lines[2]
    # The exported CUBE retains validated numeric lines only. Do not permit controls,
    # Unicode separators/digits, arbitrary suffixes or injected extra comment lines.
    if re.search(r"[^0-9eEdD+.\- \t\n]", body):
        raise ValueError("CUBE 前两行后只接受数值和空白，请核对是否夹有注释或其他格式。")
    if body.count("\n") > 599998 or any(len(line) > 65536 for line in body.split("\n")):
        raise ValueError("CUBE 限 60 万行，每个数值行最多 65536 个字符。")
    origin, step, grid, atoms = read_grid("\n\n" + body, volume=True)
    return body, np.array(origin), np.array(step), grid, atoms


def _geometry(origin, step, shape):
    # Compare *all* samples against the stored float32 ORIGIN and CELLA/M.
    # Use double precision to read back these header words. A reader may round
    # again, so also guard against coincident coordinates at display precision.
    start = origin * BOHR
    spacing = step * BOHR
    cell = spacing * shape
    o = start.astype("<f4").astype(float)
    c = cell.astype("<f4").astype(float)
    recovered_step = c / shape
    error = []
    for axis, n in enumerate(shape):
        i = np.arange(n)
        nominal = start[axis] + i * spacing[axis]
        recovered = o[axis] + i * recovered_step[axis]
        dev = float(np.max(np.abs(nominal - recovered)))
        if (
            (origin[axis] != 0 and abs(o[axis]) < np.finfo(np.float32).tiny)
            or dev > min(POSITION_LIMIT, spacing[axis] * STEP_FRACTION)
            or not np.all(np.diff(recovered.astype("<f4")) > 0)
        ):
            raise ValueError(_POSITION_ERROR)
        error.append(dev)
    return {
        "origin_bohr": origin.tolist(),
        "step_bohr": step.tolist(),
        "origin_angstrom": start.tolist(),
        "step_angstrom": spacing.tolist(),
        "cell_angstrom": cell.tolist(),
        "last_angstrom": (start + (np.array(shape) - 1) * spacing).tolist(),
        "stored_origin_angstrom": o.tolist(),
        "stored_cell_angstrom": c.tolist(),
        "recovered_step_angstrom": recovered_step.tolist(),
        "max_position_error_angstrom": max(error),
    }


def _values(grid):
    with np.errstate(over="ignore", under="ignore"):
        stored = grid.astype("<f4")
    if not np.isfinite(stored).all():
        raise ValueError(_FIELD_ERROR)
    limit = np.finfo(np.float32)
    delta = np.abs(stored - grid)
    if (
        np.any((grid != 0) & (np.abs(stored) < limit.tiny))
        or np.any(delta > np.abs(grid) * (limit.eps / 2))
        or (grid.min() != grid.max() and stored.min() == stored.max())
    ):
        raise ValueError(_FIELD_ERROR)
    return stored, float(delta.max())


def _volume(stored, geom, label):
    """The header is 256 little-endian words; no extended header or symmetry records."""
    shape = stored.shape
    header = bytearray(1024)
    # NX/NY/NZ, MODE, zero starts, MX/MY/MZ.
    struct.pack_into("<4i", header, 0, *shape, 2)
    struct.pack_into("<3i", header, 28, *shape)
    struct.pack_into("<6f", header, 40, *geom["stored_cell_angstrom"], 90, 90, 90)
    struct.pack_into("<3i", header, 64, 1, 2, 3)
    # Use the actual float32 samples with double precision accumulation.
    struct.pack_into("<3fi", header, 76, stored.min(), stored.max(), stored.mean(dtype=np.float64), 1)
    struct.pack_into("<i", header, 108, 20141)
    struct.pack_into("<3f", header, 196, *geom["stored_origin_angstrom"])
    header[208:216] = b"MAP DD\x00\x00"
    struct.pack_into("<fi", header, 216, stored.std(dtype=np.float64), 1)
    header[224:304] = ("MolWeave | " + label + " | XYZ samples in angstrom").encode("ascii").ljust(80)
    # NumPy indices are (x,y,z) in the source order. Fortran traversal makes X fastest.
    return bytes(header) + stored.tobytes(order="F")


def _site(index, grid, stored, geom):
    ijk = np.unravel_index(index, grid.shape)
    xyz = np.array(geom["origin_angstrom"]) + np.asarray(ijk) * geom["step_angstrom"]
    return {
        "index": [int(i) + 1 for i in ijk],
        "position_angstrom": xyz.tolist(),
        "value": float(grid[ijk]),
        "stored": float(stored[ijk]),
    }


def _xyz(atoms):
    lines = [str(len(atoms)), "MolWeave | CUBE atom order | angstrom | no bonds"]
    distinct = set()
    for number, _, *position in atoms:
        xyz = np.array(position) * BOHR
        displayed = xyz.astype("<f4")
        if (
            np.max(np.abs(xyz)) > 1e5
            or np.any(np.abs(displayed - xyz) > POSITION_LIMIT)
            or np.any((np.array(position) != 0) & (np.abs(displayed) < np.finfo(np.float32).tiny))
        ):
            raise ValueError("原子坐标超出支持范围，或单精度显示会明显偏移。请核对原文件和单位。")
        if tuple(displayed) in distinct:
            raise ValueError("原子位置重合或在单精度显示时无法区分。请核对原始坐标与单位。")
        distinct.add(tuple(displayed))
        coords = " ".join(np.format_float_positional(x, trim="-") for x in xyz)
        lines.append(f"{TABLE.GetElementSymbol(number)} {coords}")
    return ("\n".join(lines) + "\n").encode("ascii")


def _commands(levels, lithium):
    lines = ["set normalize_ccp4_maps, 0", "load field.mrc, mw_map", "load structure.xyz, mw_atoms"]
    if lithium:
        lines.append("unbond (mw_atoms and elem Li), mw_atoms")
    lines.extend(
        ["hide everything, mw_atoms", "show spheres, mw_atoms", "set sphere_scale, 0.25, mw_atoms"]
    )
    for level in levels:
        name, color = ("mw_pos", "orange") if level > 0 else ("mw_neg", "blue")
        lines += [
            f"isosurface {name}, mw_map, {level}",
            f"color {color}, {name}",
            f"set transparency, 0.35, {name}",
        ]
    lines.append("zoom mw_atoms, 4")
    return "\n".join(lines)


def convert(data: bytes, quantity: str) -> Map:
    if quantity not in _FIELDS:
        raise ValueError("请选择总电子密度、差分电子密度或实轨道振幅。")
    label, unit, descriptor, thresholds = _FIELDS[quantity]
    body, origin, step, grid, atoms = _parse(data, quantity)
    if quantity == "density" and grid.min() < 0:
        raise ValueError("网格含负值，不能按总电子密度处理。请核对差分密度、轨道振幅或其他物理量。")
    geometry = _geometry(origin, step, grid.shape)
    stored, error = _values(grid)
    binary = _volume(stored, geometry, descriptor)
    # Read back in section/row/column order as a viewer would. Check against
    # the CUBE values before handing the binary map to either consumer.
    values = np.frombuffer(binary, dtype="<f4", offset=1024).reshape(grid.shape[::-1])
    if not np.array_equal(values.transpose(2, 1, 0), stored):
        raise ValueError("无法核对 MRC 样点顺序与原始网格。请保留原件并重新预览。")
    xyz = _xyz(atoms)
    cube = (f"MolWeave | {descriptor}\nX outer, Z inner; bohr\n" + body).encode("ascii")
    lo, hi = float(stored.min()), float(stored.max())
    levels = [t for t in thresholds if lo < float(np.float32(t)) < hi]
    lithium = any(a[0] == 3 for a in atoms)
    notes = [
        {
            "density": "总电子密度非负。等值面只表示一个相同的密度读数，不能直接给出原子电荷。",
            "orbital": "轨道正负表示振幅相位，整体符号可翻转。它不表示电子增减或电荷正负。",
            "difference": "差分正、负表示相对参考态的局部密度增加、减少。请核对参考态和片段定义，不能据此直接判定成键或净电荷转移。",
        }[quantity],
        "橙正、蓝负。显示阈值仅为示意。先 set normalize_ccp4_maps, 0 再读 MRC，保持原标量单位。",
        "CUBE 的坐标与网格用 bohr，XYZ 与 MRC 空间用 Å。单元长度为 N 倍步长，首末样点间为 N−1 倍。",
        "保留原网格，不插值或半格平移。等值面仍受采样间距、盒边界和查看器插值影响。",
    ]
    if len(levels) < len(thresholds):
        notes.append(
            "仅为量程内的示意阈值提供等值面命令。没有穿过该值时请先核对范围，勿将空图解释为缺少电子。"
        )
    if lithium:
        notes.append("XYZ 没有键。命令移除 Li 自动连接，不推测 Li–O 键或配位。")
    if any(
        any(
            x < o or x > o + h * (n - 1)
            for x, o, h, n in zip(a[2:], origin, step, grid.shape, strict=True)
        )
        for a in atoms
    ):
        notes.append("部分原子在采样盒外。请核对原始空间范围，不能从盒外空白推断场值。")
    return Map(
        binary,
        xyz,
        cube,
        {
            "quantity": quantity,
            "label": label,
            "unit": unit,
            "atom_count": len(atoms),
            "has_lithium": lithium,
            "shape": list(grid.shape),
            "points": grid.size,
            **{
                k: geometry[k]
                for k in (
                    "origin_angstrom",
                    "step_angstrom",
                    "cell_angstrom",
                    "last_angstrom",
                    "max_position_error_angstrom",
                )
            },
            "max_value_error": error,
            "minimum": _site(grid.argmin(), grid, stored, geometry),
            "maximum": _site(grid.argmax(), grid, stored, geometry),
            "levels": levels,
            "commands": _commands(levels, lithium),
            "notes": notes,
            "mrc_sha256": sha256(binary).hexdigest(),
        },
        geometry,
    )
