"""Equal-weight time origins from ID-aligned, explicitly unwrapped positions."""

import math
import re
from collections import Counter
from decimal import Context, Decimal, localcontext

import numpy as np

from . import lammps_dump as dump
from . import rdf

MAX_PAIRS = 20_000_000
_MAX_COORD = 4_000_000  # 2 * max * 10^12 ticks fits in int64
_MAX_IMAGE = 1_000_000
_IMAGES = ("ix", "iy", "iz")
_KINDS = {
    "xu": ("xu", "yu", "zu"),
    "xsu": ("xsu", "ysu", "zsu"),
    "x+image": (*dump._COORDINATES, *_IMAGES),
    "xs+image": (*dump._SCALED, *_IMAGES),
}


def _example(images):
    """A hand-constructed walk, including both a boundary crossing and drift."""
    parts = ["ITEM: UNITS", "metal"]
    for i, x in enumerate(("5.5", "-3.5", "-1.5", "1.5")):
        rows = [
            ("4", "0", "11", str(int(i > 0)), x, "0", "3", "0"),
            ("9", "1", "23", "0", "-1", "0", str(4 + i), "0"),
            ("9", str(2 * i + 1), "92", "0", "1", "0", "8", "0"),
        ]
        columns = ("type", "z", "id", "ix", "x", "iy", "y", "iz")
        indices = range(8) if images else (0, 1, 2, 4, 6)
        offset = (i + 1) % 3
        parts.extend(
            [
                "ITEM: TIMESTEP",
                str(100 + 10 * i),
                "ITEM: NUMBER OF ATOMS",
                "3",
                "ITEM: BOX BOUNDS pp pp pp",
                "-4 6",
                "2 12",
                "-1 9",
                "ITEM: ATOMS " + " ".join(columns[j] for j in indices),
                *(" ".join(row[j] for j in indices) for row in rows[offset:] + rows[:offset]),
            ]
        )
    return "\n".join(parts) + "\n"


EXAMPLES = {"walk": _example(True), "wrapped": _example(False)}


def _budget(f, n):
    if f > rdf.MAX_FRAMES or f * n > rdf.MAX_POSITIONS:
        raise rdf.SizeLimit("超过 2000 帧或 20 万个原子位置，请按完整帧分段。")


def _kind(columns):
    for key, coords in _KINDS.items():
        if len(columns) == len(coords) + 2 and set(columns) == {"id", "type", *coords}:
            return key
    if any(c in columns for c in ("x", "xs")) and not set(_IMAGES).issubset(columns):
        raise ValueError(
            "仅有折回坐标或缺少完整的 ix iy iz 镜像计数。累计位移不能用最小镜像猜测，请重新输出 xu yu zu 或补全三向镜像列。"
        )
    raise ValueError(
        "ATOMS 需 id type 加 xu yu zu、xsu ysu zsu、x y z ix iy iz 或 xs ys zs ix iy iz。不能重复、混用或附加其他列。"
    )


def _columns(stream):
    header = dump._line(stream)
    if header[:2] != ["ITEM:", "ATOMS"]:
        raise ValueError("缺少 ITEM: ATOMS 标题。")
    _kind(header[2:])
    return header[2:]


def _image(token):
    if re.fullmatch(r"[+-]?[0-9]{1,7}", token) and abs(int(token)) <= _MAX_IMAGE:
        return int(token)
    raise ValueError("ix iy iz 必须是绝对值 ≤1000000 的镜像整数。")


def _positions(stream, n, cell, columns):
    kind = _kind(columns)
    scaled = kind in ("xsu", "xs+image")
    indices = [columns.index(c) for c in ("id", "type", *_KINDS[kind])]
    records = {}
    rounded = outside = 0
    for row in range(1, n + 1):
        fields = dump._line(stream)
        if len(fields) != len(indices):
            raise ValueError(f"原子行 {row} 应恰有 {len(indices)} 列。请核对截断或额外列。")
        tag, code, *values = (fields[i] for i in indices)
        atom_id, atom_type = dump._identity(tag, code, row, records)
        ticks = []
        out = False
        try:
            for j, ((lo, hi), length) in enumerate(zip(cell.bounds, cell.lengths, strict=True)):
                value = dump._decimal(values[j], _MAX_COORD)
                x = lo + length * value if scaled else value
                if len(values) == 6:
                    # Neighbor-list updates need not coincide with output. Use
                    # x as printed, never wrap again before adding its image.
                    if not lo - length * dump._OUTSIDE <= x <= hi + length * dump._OUTSIDE:
                        raise ValueError("折回坐标偏出盒面超过边长的 1/4，请核对坐标列。")
                    out |= not lo <= x < hi
                    x += _image(values[j + 3]) * length
                if abs(x) > _MAX_COORD:
                    raise ValueError(f"展开坐标须在 ±{_MAX_COORD} Å 以内。")
                raw = x * rdf.SCALE
                tick = int(raw.to_integral_value())
                rounded += raw != tick
                ticks.append(tick)
        except ValueError as exc:
            raise ValueError(f"原子行 {row} 的坐标或镜像有误。{exc}") from None
        records[atom_id] = (atom_type, tuple(ticks))
        outside += out
    return records, rounded, outside


class Trajectory(dump._Frames):
    """Integer ticks of the unwrapped trajectory. Group membership is fixed."""

    min_atoms = 1
    check_budget = staticmethod(_budget)
    read_columns = staticmethod(_columns)
    read_positions = staticmethod(_positions)

    @property
    def example(self):
        return (
            self.steps == (100, 110, 120, 130)
            and self.atoms == ((11, 4), (23, 9), (92, 9))
            and self.cell.bounds == ((-4, 6), (2, 12), (-1, 9))
            and all(
                frame
                == (
                    (x2 * rdf.SCALE // 2, 3 * rdf.SCALE, 0),
                    (-rdf.SCALE, (4 + i) * rdf.SCALE, rdf.SCALE),
                    (rdf.SCALE, 8 * rdf.SCALE, (2 * i + 1) * rdf.SCALE),
                )
                for i, (frame, x2) in enumerate(zip(self.frames, (11, 13, 17, 23), strict=True))
            )
        )

    def summary(self):
        counts = Counter(kind for _, kind in self.atoms)
        notes = [
            "请核对类型、采样连续性和积分步时长。仅凭步号无法排除镜像计数清零、溢出、变步长或拼接。"
        ]
        if self.example:
            notes.insert(0, "手工构造的跨界教学例，非模拟或实验。可试填 0.002 ps（real 对应 2 fs）。")
        if self.outside:
            notes.append(
                f"{self.outside} 个折回位置触及上界或略在盒外，按打印值加镜像平移，未再次折回。"
            )
        if self.rounded:
            notes.append(
                f"展开后有 {self.rounded} 个坐标分量按 10⁻¹² Å 舍入（中点取偶）。请用原始输出精度判断微小位移。"
            )
        return {
            "source_sha256": self.source_sha256,
            "example": self.example,
            "frames": len(self.steps),
            "atoms": len(self.atoms),
            "positions": len(self.atoms) * len(self.steps),
            "types": [{"type": t, "count": n} for t, n in sorted(counts.items())],
            "steps": list(self.steps),
            "stride": self.steps[1] - self.steps[0],
            "units": self.units,
            "box": list(map(float, self.cell.lengths)),
            "origin": [float(lo) for lo, _ in self.cell.bounds],
            "columns": self.columns,
            "coordinates": _kind(self.columns),
            "notes": notes,
            "max_pairs": MAX_PAIRS,
            "rounded_components": self.rounded,
            "outside_positions": self.outside,
        }


def parse(text):
    source = dump._parse(text, Trajectory)
    if not all(1 <= length <= 1000 for length in source.cell.lengths):
        raise ValueError("均方位移要求原始三个盒长均在 1–1000 Å 之间。")
    return source


def _timestep(value, units):
    if (
        isinstance(value, str)
        and len(value) <= 32
        and re.fullmatch(r"(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?0*[0-9]{1,2})?", value)
    ):
        dt = Decimal(value)
        if Decimal("1e-9") <= dt <= 1_000_000:
            return dt / (1000 if units == "real" else 1)
    raise ValueError(
        "请明确填写每个积分步的时长（1e-9 至 1e6，real 为 fs，metal 为 ps），不要填相邻帧间隔。"
    )


def _components(means):
    x, y, z = map(float, means)
    return {"x": x, "y": y, "z": z, "total": math.fsum((x, y, z))}


def _rows(positions, steps, first, stride, frame_ps):
    # Subtract aligned positions in exact integer ticks before conversion to Å.
    # The largest work buffer is linear in the number of selected positions.
    xyz = np.ascontiguousarray(positions.transpose(2, 0, 1))
    _, f, n = xyz.shape
    rows = []
    for lag in range(f):
        origins = f - lag
        if lag:
            squares = (xyz[:, lag:] - xyz[:, :origins]) / rdf.SCALE
            np.square(squares, out=squares)
            window = _components(squares.mean(axis=(1, 2)))
            single = _components(squares[:, 0].mean(axis=1))
        else:
            window = single = _components((0, 0, 0))
        rows.append(
            {
                "lag": lag,
                "delta_steps": lag * stride,
                "time_ps": float(lag * frame_ps),
                "frame": first + lag,
                "step": steps[first - 1 + lag],
                "origins": origins,
                "pairs": origins * n,
                "window": window,
                "single": single,
            }
        )
    return rows


def analyze(source: Trajectory, *, units, timestep, first, last, atom_type):
    if not isinstance(source, Trajectory):
        raise TypeError("须重新读取含展开坐标或三向镜像的原始 dump，不能直接使用 RDF 位置。")
    if units not in dump._UNITS or source.units not in (None, units):
        raise ValueError("请核对 real 或 metal（Å），与 ITEM: UNITS 的声明保持一致。")
    if type(first) is not int or type(last) is not int or not 1 <= first < last <= len(source.steps):
        raise ValueError("按原帧号连续选择至少两帧（从 1 开始，含首末帧）。")
    if atom_type is not None and type(atom_type) is not int:
        raise ValueError("请选全部原子或文件列出的一个整数 type。")
    selected = [i for i, (_, t) in enumerate(source.atoms) if atom_type is None or t == atom_type]
    if not selected:
        raise ValueError("所选 type 不在本文件，请核对原子类型。")
    f, n = last - first + 1, len(selected)
    pairs = n * f * (f - 1) // 2
    if pairs > MAX_PAIRS:
        raise rdf.SizeLimit(
            f"本段有 {pairs} 个非零滞后样本对，超过 2000 万。请缩小帧范围或选择单个类型。"
        )
    v = source.summary()
    with localcontext(Context(prec=64)):
        dt = _timestep(timestep, units)
        frame_ps = dt * v["stride"]
        positions = np.asarray(source.frames[first - 1 : last], dtype=np.int64)[:, selected, :]
        rows = _rows(positions, source.steps, first, v["stride"], frame_ps)
    v.update(
        units=units,
        declared_units=source.units,
        timestep=timestep,
        timestep_ps=float(dt),
        frame_ps=float(frame_ps),
        first=first,
        last=last,
        atom_type=atom_type,
        selected_atoms=n,
        selected_frames=f,
        pairs=pairs,
        rows=rows,
    )
    return v
