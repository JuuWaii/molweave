"""Equal-frame pair distributions for an explicitly supplied 3D Cartesian box.

Distance comparisons use integer ticks and rational shell edges. No wrapping,
units or identity information is inferred from a project or an XYZ comment.
"""

import hashlib
import io
import math
import re
import unicodedata
from bisect import bisect_right
from collections import Counter
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from ..chemistry.context import Z

MAX_BYTES = 8 * 1024**2
MAX_FRAMES, MAX_ATOMS = 2000, 2048
MAX_POSITIONS, MAX_PAIRS = 200_000, 12_500_000
SCALE = 10**12
_NUMBER = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[dDeE][+-]?[0-9]{1,3})?")
_METADATA = re.compile(
    r"(?i)(?:lattice|properties|pbc|(?<![a-z])(?:periodic\s*[:=]|box|(?:unit)?cell|l[xyz]\s*=|[abc]\s*=\s*[+-]?\d)|"
    r"(?<![a-z])(?:scaled|fractional|direct|npt|nph|variable[-_ ]?(?:volume|box)|vacuum|non[- ]?periodic|triclinic|"
    r"slab|atomic\s+units?|bohrs?|a\.?u\.?|nano(?:met(?:re|er)s?)?|picomet(?:re|er)s?|nm|pm|2d)(?![a-z])|"
    r"分数坐标|纳米|皮米|玻尔|晶格|晶胞|盒|变胞|变体积|真空|非周期|二维)"
)
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\u2028\u2029\ufeff]")
_EXAMPLE_X = (("7.5", "3.5"), ("6.5", "4.5"), ("7", "2.5"), ("8", "3"))
EXAMPLE = "".join(
    f"3\nMolWeave teaching sample {i} (Angstrom)\nAr 0.5 0 0\nNe {x} 0 0\nNe {y} 0 0\n"
    for i, (x, y) in enumerate(_EXAMPLE_X, 1)
)


def _ticks(number, places, low, high):
    """Return an exact multiple of 10^-12 Å, including in exponent notation."""
    if type(number) not in (Decimal, int, float):
        raise ValueError
    value = number if isinstance(number, Decimal) else Decimal(str(number))
    if not value.is_finite() or not low <= value <= high or abs(value.as_tuple().exponent) > 100:
        raise ValueError
    numerator, denominator = value.as_integer_ratio()
    ticks, rest = divmod(numerator * 10**places, denominator)
    if rest:
        raise ValueError
    return ticks * 10 ** (12 - places)


def tick_text(tick):
    if not tick:
        return "0"
    sign = "-" if tick < 0 else ""
    whole, frac = divmod(abs(tick), SCALE)
    return f"{sign}{whole}.{frac:012d}".rstrip("0").rstrip(".")


def _coordinate(token):
    if len(token) > 48 or not _NUMBER.fullmatch(token):
        raise ValueError
    return _ticks(Decimal(token.lower().replace("d", "e")), 12, -100000, 100000)


@dataclass(frozen=True)
class Series:
    symbols: tuple[str, ...]
    frames: tuple[tuple[tuple[int, int, int], ...], ...]
    source_sha256: str
    snapshot: bytes | None
    # An independent importer identifies its own teaching sample before slicing.
    teaching: bool | None = None

    @property
    def example(self):
        if self.teaching is not None:
            return self.teaching
        # Identical teaching input remains labelled after removing comments or changing notation.
        return (
            self.symbols == ("Ar", "Ne", "Ne")
            and len(self.frames) == len(_EXAMPLE_X)
            and all(
                frame == tuple((_coordinate(v), 0, 0) for v in ("0.5", *pair))
                for frame, pair in zip(self.frames, _EXAMPLE_X, strict=True)
            )
        )

    def summary(self):
        f, n = len(self.frames), len(self.symbols)
        return {
            "source_sha256": self.source_sha256,
            "frames": f,
            "atoms": n,
            "positions": f * n,
            "pairs": f * n * (n - 1) // 2,
            "elements": [{"symbol": s, "count": c} for s, c in Counter(self.symbols).items()],
            "example": self.example,
        }


def _check_comment(comment, frame):
    normalized = unicodedata.normalize("NFKC", comment)
    words = normalized.replace(",", " ").split()
    if (
        len(comment) > 2048
        or _METADATA.search(normalized)
        or any(unicodedata.category(c) == "Cf" for c in comment)
        or (len(words) in (3, 6, 9) and all(_NUMBER.fullmatch(w) for w in words))
        or (len(words) == 4 and words[0] in Z and all(_NUMBER.fullmatch(w) for w in words[1:]))
    ):
        raise ValueError(
            f"第 {frame} 帧注释疑含晶胞、单位、扩展字段、坐标或异常文字。"
            "请先核对原始采样。只收恒定轴向正交盒、三向周期的普通 Å XYZ，注释可留空。"
        )


class SizeLimit(ValueError):
    """Submitted XYZ exceeds the decoded UTF-8 budget."""


def check_budget(f, n):
    if f > MAX_FRAMES or f * n > MAX_POSITIONS or f * n * (n - 1) // 2 > MAX_PAIRS:
        raise ValueError("超过 2000 帧、20 万个原子位置或 1250 万对检查预算，请按完整帧分段。")


def parse(text, *, keep_snapshot=False):
    """Read every frame of strict ordinary XYZ; never skip an invalid row."""
    if not isinstance(text, str) or not text:
        raise ValueError("请提供普通多帧 XYZ 文本。")
    if len(text) > MAX_BYTES:
        raise SizeLimit("XYZ 最多 8 MiB，请按完整帧拆分。")
    try:
        raw = text.encode("utf-8")
    except UnicodeError:
        raise ValueError("XYZ 不是有效的 UTF-8 文本。") from None
    if len(raw) > MAX_BYTES:
        raise SizeLimit("XYZ 最多 8 MiB，请按完整帧拆分。")
    digest = hashlib.sha256(raw).hexdigest()
    text = text.removeprefix("\ufeff")
    if _CONTROL.search(text) or re.search(r"\r(?!\n)", text):
        raise ValueError("请移除控制字符，使用 LF 或 CRLF 换行。")
    stream = io.StringIO(text, newline=None)
    snapshot = io.BytesIO() if keep_snapshot else None
    frames, symbols = [], []
    while header := stream.readline(65):
        f = len(frames) + 1
        if len(header) > 64 or not header.isascii() or not re.fullmatch("[0-9]{1,6}", header.strip()):
            raise ValueError(f"第 {f} 帧须以原子数开头，帧间及末尾不要多加空行。")
        n = int(header)
        if not 2 <= n <= MAX_ATOMS or (f > 1 and n != len(symbols)):
            raise ValueError(f"第 {f} 帧原子数须为 2–2048，所有帧须相等。")
        check_budget(f, n)
        _check_comment(stream.readline(2050).removesuffix("\n"), f)
        if snapshot is not None:
            snapshot.write(f"{n}\n\n".encode("ascii"))
        positions = []
        for i in range(n):
            row = stream.readline(257)
            fields = row.split()
            if len(row) > 256 or not row.isascii() or len(fields) != 4 or fields[0] not in Z:
                raise ValueError(
                    f"第 {f} 帧原子 {i + 1} 须为规范元素符号和三列 Å 坐标，请核对注释行与截断。"
                )
            if f == 1:
                symbols.append(fields[0])
            elif fields[0] != symbols[i]:
                raise ValueError(f"第 {f} 帧原子 {i + 1} 的元素或顺序与首帧不符。")
            try:
                positions.append(tuple(_coordinate(v) for v in fields[1:]))
            except (ValueError, InvalidOperation):
                raise ValueError(
                    f"第 {f} 帧原子 {i + 1} 坐标无效。请用有限十进制，绝对值 ≤100000 Å，"
                    "小数最多 12 位（去尾零）。"
                ) from None
            if snapshot is not None:
                # Only validated tokens, never comments. Do not expand exponents
                # or introduce a final newline that could break the 8 MiB limit.
                numbers = [v.lower().replace("d", "e") for v in fields[1:]]
                ending = "\n" if row.endswith("\n") else ""
                snapshot.write((" ".join([fields[0], *numbers]) + ending).encode("ascii"))
        if len(set(positions)) != n:
            raise ValueError(f"第 {f} 帧存在重合原子，请检查原始数据。")
        frames.append(tuple(positions))
    if len(frames) < 2:
        raise ValueError("至少需要两帧，每帧须有原子数、注释行和完整坐标。")
    return Series(
        tuple(symbols), tuple(frames), digest, snapshot.getvalue() if snapshot is not None else None
    )


def parameters(box, radius, bins):
    if not isinstance(box, list) or len(box) != 3:
        raise ValueError("请按 x、y、z 填写三个固定盒边长。")
    try:
        sides = tuple(_ticks(v, 8, 1, 1000) for v in box)
        limit = _ticks(radius, 8, Decimal("0.01"), 500)
    except (ValueError, InvalidOperation):
        raise ValueError("边长须为 1–1000 Å，半径须为 0.01–500 Å，最多 8 位小数。") from None
    if 2 * limit > min(sides):
        raise ValueError("半径不能超过最短边的一半，以保证球壳体积完整。")
    if type(bins) is not int or not 1 <= bins <= 500:
        raise ValueError("请指定 1–500 个等宽分箱，须为整数。")
    return sides, limit


def _histogram(counts, frame, number, a, b, sides, edges):
    lx, ly, lz = sides
    points = [(x % lx, y % ly, z % lz) for x, y, z in frame]
    if len(set(points)) != len(points):
        raise ValueError(f"第 {number} 帧在给定周期盒内有重合原子，请核对边长、单位和坐标。")

    hx, hy, hz = lx // 2, ly // 2, lz // 2
    same = a == b
    targets = [points[j] for j in b]
    for k, index in enumerate(a):
        x, y, z = points[index]
        for u, v, w in targets[k + 1 :] if same else targets:
            dx, dy, dz = abs(u - x), abs(v - y), abs(w - z)
            if dx > hx:
                dx = lx - dx
            if dy > hy:
                dy = ly - dy
            if dz > hz:
                dz = lz - dz
            squared = dx * dx + dy * dy + dz * dz
            if squared < edges[-1]:
                counts[bisect_right(edges, squared)] += 2 if same else 1


def _rows(counts, frames, na, effective, volume, radius, bins):
    # Difference of cubes expanded to avoid cancellation in thin outer shells.
    unit = (4 * math.pi / 3) * (radius / (bins * SCALE)) ** 3
    rows, cumulative = [], 0
    for i, count in enumerate(counts):
        cumulative += count
        shell = unit * (3 * i * (i + 1) + 1)
        rows.append(
            {
                "index": i + 1,
                "lo": radius * i / (bins * SCALE),
                "hi": radius * (i + 1) / (bins * SCALE),
                "mid": radius * (2 * i + 1) / (2 * bins * SCALE),
                "shell_volume": shell,
                "count": count,
                "cumulative": cumulative,
                "g": count * volume / (frames * na * effective * shell),
                "n": cumulative / (frames * na),
            }
        )
    return rows


def selection(series, *, box, radius, bins, center, neighbor, source_type):
    sides, limit = parameters(box, radius, bins)
    if source_type not in ("md", "test", "example") or series.example != (source_type == "example"):
        raise ValueError("请核对采样来源。内置手工示例须明确标为示例，不能用作 MD 轨迹。")
    if not all(isinstance(e, str) and e in series.symbols for e in (center, neighbor)):
        raise ValueError("中心和近邻请各选本轨迹实际存在的一种元素。")
    a = [i for i, s in enumerate(series.symbols) if s == center]
    b = a if center == neighbor else [i for i, s in enumerate(series.symbols) if s == neighbor]
    if center == neighbor and len(b) < 2:
        raise ValueError("同元素统计需要至少两个该元素原子，自身不计入。")
    return sides, limit, a, b


def squared_edges(limit, bins):
    # For integer D², D² < q iff D² < ceil(q). Keep non-terminating
    # rational bin edges exact without computing either sqrt(D²) or an epsilon.
    return [((limit * k) ** 2 + bins**2 - 1) // bins**2 for k in range(1, bins + 1)]


def analyze(series, *, box, radius, bins, center, neighbor, source_type):
    sides, limit, a, b = selection(
        series,
        box=box,
        radius=radius,
        bins=bins,
        center=center,
        neighbor=neighbor,
        source_type=source_type,
    )
    na, nb = len(a), len(b)
    effective = nb - int(center == neighbor)
    edges = squared_edges(limit, bins)
    f = len(series.frames)
    volume = math.prod(sides) / SCALE**3
    combined, blocks = [0] * bins, []
    for start, end in ((0, f // 2), (f // 2, f)):
        counts = [0] * bins
        for i in range(start, end):
            _histogram(counts, series.frames[i], i + 1, a, b, sides, edges)
        combined = [x + y for x, y in zip(combined, counts, strict=True)]
        blocks.append(
            {
                "first": start + 1,
                "last": end,
                "frames": end - start,
                "rows": _rows(counts, end - start, na, effective, volume, limit, bins),
            }
        )
    notes = [
        "仅适用三维、等权、恒定轴向正交盒。按行序认原子，无法发现同元素互换，盒与采样需本人核对。"
        if series.teaching is None
        else "请核对固定三维正交盒和等权采样。id 对齐无法验证采样是否来自同一模拟，等步号间隔也不保证实际时间间隔相同。",
        "逐轴取最小镜像。按 XYZ 十进制坐标分箱 [下沿, 上沿)，外沿不计。无拓扑，分子内原子对也计入。",
        "H 按方向计，同元素排除自身、每对计两次。g 按每个中心可选目标数和球壳体积归一。",
        "N(<r) 是每个中心的累计平均数。均匀体相是假设，短轨迹或非平衡不能据此判定体相、成键、价态或配位。",
        "前后两段分别归一，仅供对照采样差异，不能当作误差条或收敛证明。",
    ]
    if source_type != "md":
        notes.insert(0, "手工教学或测试构型，不代表平衡采样、真实模拟或实验测量。")
    return dict(
        series.summary(),
        box=[v / SCALE for v in sides],
        radius=limit / SCALE,
        center=center,
        neighbor=neighbor,
        source_type=source_type,
        bins=bins,
        volume=volume,
        bin_width=limit / (SCALE * bins),
        n_a=na,
        n_b=nb,
        effective_b=effective,
        rows=_rows(combined, f, na, effective, volume, limit, bins),
        blocks=blocks,
        notes=notes,
    )
