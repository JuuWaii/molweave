"""Strict LAMMPS custom text framing, ID alignment and RDF-specific conversion.

The source is never executed or inferred from a filename. Validate every frame
before applying the user's contiguous selection, including any excluded step 0.
"""

import hashlib
import io
import re
from collections import Counter
from dataclasses import dataclass
from decimal import ROUND_HALF_EVEN, Context, Decimal, localcontext

from ..chemistry.context import Z
from . import rdf

_MAX_INT = 2**53 - 1  # all frame/atom identifiers round-trip as JSON numbers
_MAX_TYPE = 2**31 - 1
_MAX_TYPES = 64
_COORDINATES = ("x", "y", "z")
_SCALED = ("xs", "ys", "zs")
_FLOAT = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]{1,3})?")
_UNITS = ("metal", "real")
_BOX_TICK = Decimal("1e-8")
_OUTSIDE = Decimal("0.25")
_DEMO = (
    ("0.9375", "0.4375"),
    ("0.8125", "0.5625"),
    ("0.875", "0.3125"),
    ("0", "0.375"),
)
_DEMO_MAPPING = [{"type": 4, "symbol": "Ar"}, {"type": 9, "symbol": "Ne"}]


def _example():
    parts = ["ITEM: UNITS", "metal"]
    for i, (u, v) in enumerate(_DEMO):
        rows = ["4 0.25 11 0.0625 0.125", f"9 0.25 23 {u} 0.125", f"9 0.25 92 {v} 0.125"]
        offset = (i + 1) % 3
        parts.extend(
            [
                "ITEM: TIMESTEP",
                str(i * 100),
                "ITEM: NUMBER OF ATOMS",
                "3",
                "ITEM: BOX BOUNDS pp pp pp",
                "-4 4",
                "2 10",
                "-1 7",
                "ITEM: ATOMS type zs id xs ys",
                *rows[offset:],
                *rows[:offset],
            ]
        )
    return "\n".join(parts) + "\n"


EXAMPLE = _example()


def _integer(token, label, maximum, low=1):
    if len(token) <= 16 and token.isdecimal() and low <= (n := int(token)) <= maximum:
        return n
    raise ValueError(f"{label}须为 {low}–{maximum} 的整数。")


def _decimal(token, maximum=100_000):
    if len(token) <= 48 and _FLOAT.fullmatch(token):
        n = Decimal(token)
        if abs(n.as_tuple().exponent) <= 100 and abs(n) <= maximum:
            return n
    raise ValueError(f"须为有限十进制数（含 e/E 科学记数法），绝对值 ≤{maximum}。")


def _line(stream):
    line = stream.readline(257)
    if not line:
        raise ValueError("文件截断，请提供完整的 dump。")
    if len(line) > 256 or not line.strip():
        raise ValueError("不能有空行或超过 256 字符的行。")
    return line.split()


def _single(stream):
    fields = _line(stream)
    if len(fields) != 1:
        raise ValueError("步号、单位或原子数应各占一行。")
    return fields[0]


@dataclass(frozen=True)
class _Cell:
    bounds: tuple
    lengths: tuple
    sides: tuple
    printed: tuple

    @classmethod
    def read(cls, stream):
        if _line(stream) != ["ITEM:", "BOX", "BOUNDS", "pp", "pp", "pp"]:
            raise ValueError("仅支持 BOX BOUNDS pp pp pp 三向周期正交盒，不支持倾斜盒或非周期边。")
        printed = tuple(_line(stream) for _ in range(3))
        if any(len(pair) != 2 for pair in printed):
            raise ValueError("每个方向仅接受两个盒边界值，不支持倾斜量。")
        bounds = tuple(tuple(map(_decimal, pair)) for pair in printed)
        lengths = tuple(hi - lo for lo, hi in bounds)
        sides = tuple(length.quantize(_BOX_TICK) for length in lengths)
        if any(not 1 <= value <= 1000 for value in sides):
            raise ValueError("请核对盒上下界顺序，三个盒长均须在 1–1000 Å 之间。")
        return cls(bounds, lengths, sides, printed)


def _identity(tag, kind, row, records):
    atom_id = _integer(tag, f"原子行 {row} 的 id", _MAX_INT)
    if atom_id in records:
        raise ValueError(f"原子行 {row} 的 id 重复。")
    atom_type = _integer(kind, f"原子行 {row} 的 type", _MAX_TYPE)
    return atom_id, atom_type


def _positions(stream, n, cell, columns):
    """Convert using printed bounds before rounding. Check both lattices."""
    scaled = "xs" in columns
    indexes = [columns.index(c) for c in ("id", "type", *(_SCALED if scaled else _COORDINATES))]
    records, original, converted = {}, set(), set()
    periods = [int(v * rdf.SCALE) for v in cell.sides]
    rounded = outside = 0
    for row in range(1, n + 1):
        fields = _line(stream)
        if len(fields) != 5:
            raise ValueError(f"原子行 {row} 必须恰有 5 列。请检查截断、附加列或多余记录。")
        tag, kind, *xyz = (fields[j] for j in indexes)
        atom_id, atom_type = _identity(tag, kind, row, records)
        ticks, wrapped = [], []
        out = False
        for token, (lo, hi), length in zip(xyz, cell.bounds, cell.lengths, strict=True):
            try:
                value = _decimal(token)
            except ValueError as exc:
                raise ValueError(f"原子行 {row} 的坐标{exc}") from None
            coord = lo + value * length if scaled else value
            if abs(coord) > 100_000 or not lo - _OUTSIDE * length <= coord <= hi + _OUTSIDE * length:
                raise ValueError(
                    f"原子行 {row} 坐标偏出盒面超过边长的 1/4 或绝对值超过 100000 Å。请核对坐标列与单位。"
                )
            out |= not lo <= coord < hi
            # Decimal remainder follows the dividend, even for negative values.
            rem = (coord - lo) % length
            wrapped.append(rem + length if rem < 0 else rem)
            raw = coord * rdf.SCALE
            tick = int(raw.to_integral_value())
            rounded += raw != tick
            ticks.append(tick)
        original.add(tuple(wrapped))
        converted.add(tuple(v % side for v, side in zip(ticks, periods, strict=True)))
        if len(original) != row or len(converted) != row:
            raise ValueError(f"原子行 {row} 在原始或舍入后的周期盒内重合。请核对精度与坐标。")
        outside += out
        records[atom_id] = (atom_type, tuple(ticks))
    return records, rounded, outside


def _columns(stream):
    header = _line(stream)
    columns = header[2:]
    if (
        header[:2] != ["ITEM:", "ATOMS"]
        or len(columns) != 5
        or not any(set(columns) == {"id", "type", *coords} for coords in (_COORDINATES, _SCALED))
    ):
        raise ValueError(
            "ATOMS 须为 id type 和完整的 x y z 或 xs ys zs 五列，顺序可调，不可重复、混用或附加其他列。"
        )
    return columns


def _snapshot(symbols, frames):
    out = io.BytesIO()
    for frame in frames:
        out.write(f"{len(symbols)}\n\n".encode())
        for element, xyz in zip(symbols, frame, strict=True):
            out.write((" ".join([element, *map(rdf.tick_text, xyz)]) + "\n").encode("ascii"))
        if out.tell() > rdf.MAX_BYTES:
            raise rdf.SizeLimit("转换后的普通 XYZ 超过 8 MiB，请缩小所选帧范围。")
    return out.getvalue()


@dataclass(frozen=True)
class _Frames:
    source_sha256: str
    steps: tuple
    units: str | None
    headers: tuple
    cell: _Cell
    columns: list
    atoms: tuple  # (id, type) sorted by increasing id
    frames: tuple  # matching order, integer 10^-12 Å
    rounded: int
    outside: int


class Dump(_Frames):
    """RDF positions. Minimum image is applied only in the radial analysis."""

    min_atoms = 2
    check_budget = staticmethod(rdf.check_budget)
    read_columns = staticmethod(_columns)
    read_positions = staticmethod(_positions)

    @property
    def example(self):
        # Preserve the teaching label across reordered atom lines and changes
        # to whitespace, number formatting, column order or line endings.
        return (
            self.units == "metal"
            and self.steps == (0, 100, 200, 300)
            and self.atoms == ((11, 4), (23, 9), (92, 9))
            and len(self.frames) == len(_DEMO)
            and self.cell.bounds == ((-4, 4), (2, 10), (-1, 7))
            and all(
                frame
                == tuple(
                    (int((Decimal(x) * 8 - 4) * rdf.SCALE), 3 * rdf.SCALE, rdf.SCALE)
                    for x in ("0.0625", *pair)
                )
                for frame, pair in zip(self.frames, _DEMO, strict=True)
            )
        )

    def _details(self):
        counts = Counter(kind for _, kind in self.atoms)
        return {
            "frames": len(self.steps),
            "steps": list(self.steps),
            "stride": self.steps[1] - self.steps[0],
            "origin": [float(lo) for lo, _ in self.cell.bounds],
            "box": list(map(float, self.cell.sides)),
            "columns": self.columns,
            "scaled": "xs" in self.columns,
            "types": [{"type": k, "count": v} for k, v in sorted(counts.items())],
            "rounded_box": self.cell.sides != self.cell.lengths,
            "rounded_coordinates": self.rounded,
            "outside": self.outside,
        }

    def _notes(self):
        notes = [
            "请核对 dump 是否包含所需的全部原子。相同元素的不同类型合在一起统计。",
        ]
        if self.rounded or self.cell.sides != self.cell.lengths:
            notes.append(
                "若距离接近壳边界，请用高精度原始记录核对舍入前后计数，勿把微小差异解释为结构变化。"
            )
        if self.outside:
            notes.append("查看器中可能有原子出现在盒外。快照保留这些位置，统计时才取最小镜像。")
        return notes

    def summary(self):
        f, n = len(self.steps), len(self.atoms)
        return dict(
            self._details(),
            format="lammps",
            source_sha256=self.source_sha256,
            example=self.example,
            atoms=n,
            positions=f * n,
            pairs=f * n * (n - 1) // 2,
            units=self.units,
            allowed_elements=list(Z),
            notes=self._notes(),
        )

    def _symbols(self, mapping):
        kinds = sorted({kind for _, kind in self.atoms})
        if not isinstance(mapping, list) or len(mapping) != len(kinds):
            raise ValueError("请逐一指定每个 type 对应的元素。")
        by_type = {}
        for item, k in zip(mapping, kinds, strict=True):
            if (
                not isinstance(item, dict)
                or item.keys() != {"type", "symbol"}
                or type(item["type"]) is not int
                or item["type"] != k
                or not isinstance(item["symbol"], str)
                or item["symbol"] not in Z
            ):
                raise ValueError("请按 type 升序给出唯一映射，只能用规范元素符号。")
            by_type[k] = item["symbol"]
        if self.example and mapping != _DEMO_MAPPING:
            raise ValueError("手工示例的映射为 4 → Ar、9 → Ne。")
        return tuple(by_type[k] for _, k in self.atoms)

    def select(self, *, units, mapping, first, last, box, keep_snapshot=False):
        if (
            units not in _UNITS
            or self.units not in (None, units)
            or (self.example and units != "metal")
        ):
            raise ValueError("请明确核对 real 或 metal（Å），须与 dump 的单位声明一致。")
        if type(first) is not int or type(last) is not int or not 1 <= first < last <= len(self.steps):
            raise ValueError("请用从 1 起的原帧号选择连续至少两帧，包含首末帧。")
        if (
            not isinstance(box, list)
            or len(box) != 3
            or any(
                type(v) not in (Decimal, int, float) or Decimal(str(v)) != side
                for v, side in zip(box, self.cell.sides, strict=True)
            )
        ):
            raise ValueError("盒长与 dump 不一致，请重新读取。")
        symbols = self._symbols(mapping)
        frames = self.frames[first - 1 : last]
        xyz = _snapshot(symbols, frames) if keep_snapshot else None
        return rdf.Series(symbols, frames, self.source_sha256, xyz, teaching=self.example)

    def analyze(self, *, units, mapping, first, last, box, **options):
        series = self.select(
            units=units, mapping=mapping, first=first, last=last, box=box, keep_snapshot=True
        )
        xyz = series.snapshot
        view = rdf.analyze(series, box=box, **options)
        view.update(
            format="lammps",
            dump=dict(
                self._details(),
                first=first,
                last=last,
                mapping=mapping,
                units=units,
                xyz_sha256=hashlib.sha256(xyz).hexdigest(),
            ),
        )
        view["notes"] = self._notes() + view["notes"]
        return view, xyz

    def receipt(self):
        """Additional provenance for the explicitly authorized ZIP only."""
        return {
            "declared_units": self.units,
            "units_header_frames": list(self.headers),
            "bounds_as_printed": list(self.cell.printed),
            "lengths_before_rounding_angstrom": [str(v) for v in self.cell.lengths],
            "atoms_in_xyz_order": [
                {"row": i, "id": tag, "type": kind} for i, (tag, kind) in enumerate(self.atoms, 1)
            ],
        }


def _read(stream, digest, reader):
    # Share whole-file validation, but never feed a wrapped RDF position
    # into a displacement analysis or impose an RDF pair budget on it.
    steps, frames, headers = [], [], []
    units = cell = atoms = columns = None
    rounded = outside = 0
    while (header := stream.readline(257)) != "":
        f = len(steps) + 1
        try:
            if len(header) > 256:
                raise ValueError("标题行过长。")
            if header.split() == ["ITEM:", "UNITS"]:
                declared = _single(stream)
                if declared not in _UNITS or (f > 1 and (declared != units or len(headers) != f - 1)):
                    raise ValueError("ITEM: UNITS 须在文件开头或每帧前一致声明 real 或 metal。")
                headers.append(f)
                units = declared
                header = stream.readline(257)
            elif len(headers) > 1:
                raise ValueError("每帧的 ITEM: UNITS 声明不完整。")
            if len(header) > 256 or header.split() != ["ITEM:", "TIMESTEP"]:
                raise ValueError(
                    "缺少 ITEM: TIMESTEP，只支持标准 dump custom 文本，请核对截断或额外内容。"
                )
            step = _integer(_single(stream), "步号", _MAX_INT, 0)
            if steps and (step <= steps[-1] or (f > 2 and step - steps[-1] != steps[1] - steps[0])):
                raise ValueError("步号须严格递增且间隔相等。")
            if _line(stream) != ["ITEM:", "NUMBER", "OF", "ATOMS"]:
                raise ValueError("缺少原子数标题 ITEM: NUMBER OF ATOMS。")
            n = _integer(_single(stream), "原子数", rdf.MAX_ATOMS, reader.min_atoms)
            if f > 1 and n != len(atoms):
                raise ValueError("原子数与首帧不一致。")
            reader.check_budget(f, n)
            current = _Cell.read(stream)
            if f > 1 and current.bounds != cell.bounds:
                raise ValueError("原盒边界与首帧不一致，拒绝变盒或原点变化，不能先舍入掩盖变化。")
            order = reader.read_columns(stream)
            if f > 1 and order != columns:
                raise ValueError("ATOMS 的坐标表示与列序须在全文件一致。")
            if f == 1:
                cell, columns = current, order
            data, changes, out = reader.read_positions(stream, n, cell, order)
            if f == 1:
                atoms = tuple(sorted((tag, row[0]) for tag, row in data.items()))
                if len({kind for _, kind in atoms}) > _MAX_TYPES:
                    raise ValueError("最多接受 64 种 type。")
            elif any(tag not in data or data[tag][0] != kind for tag, kind in atoms):
                raise ValueError("id 集合或同一 id 的 type 与首帧不一致。")
            frames.append(tuple(data[tag][1] for tag, _ in atoms))
            rounded += changes
            outside += out
            steps.append(step)
        except rdf.SizeLimit:
            raise
        except ValueError as exc:
            raise ValueError(f"第 {f} 帧（dump）{exc}") from None
    if len(steps) < 2:
        raise ValueError("dump 至少需要两个完整帧。")
    return reader(
        digest,
        tuple(steps),
        units,
        tuple(headers),
        cell,
        columns,
        atoms,
        tuple(frames),
        rounded,
        outside,
    )


def _parse(text, reader):
    if not isinstance(text, str) or not text:
        raise ValueError("请提供 UTF-8 的 LAMMPS dump custom 文本。")
    if len(text) > rdf.MAX_BYTES:
        raise rdf.SizeLimit("dump 最多 8 MiB，请按完整帧分段。")
    try:
        raw = text.encode("utf-8")
    except UnicodeError:
        raise ValueError("dump 不是有效的 UTF-8 文本。") from None
    if len(raw) > rdf.MAX_BYTES:
        raise rdf.SizeLimit("dump 最多 8 MiB，请按完整帧分段。")
    text = text.removeprefix("\ufeff")
    if not text.isascii() or re.search(r"[^\x20-\x7e\r\n\t]|\r(?!\n)", text):
        raise ValueError("只收标准数字与 ITEM 标题，请移除注释、控制符，使用 LF 或 CRLF 换行。")
    # At most 100 decimal places per operand; 256 significant digits keep
    # lo + scaled * (hi - lo) exact before the specified round-to-even step.
    with localcontext(Context(prec=256, rounding=ROUND_HALF_EVEN)):
        return _read(io.StringIO(text, newline=None), hashlib.sha256(raw).hexdigest(), reader)


def parse(text):
    return _parse(text, Dump)
