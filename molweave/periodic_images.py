"""Finite, complete sphere queries on a row lattice, relative to the input positions."""

from __future__ import annotations

import itertools
import math

MAX_ATOMS = 2000
MAX_IMAGES = 4096
MAX_TRIALS = 300_000
MAX_SHIFT = 1_000_000
MAX_CONDITION = 10_000
MAX_RADIUS = 50


class Unsupported(ValueError):
    """Safe, fixed diagnostics about a query outside the supported range."""


def _dot(u, v):
    return u[0] * v[0] + u[1] * v[1] + u[2] * v[2]


def _cross(u, v):
    x, y, z = u
    a, b, c = v
    return y * c - z * b, z * a - x * c, x * b - y * a


def _plus(r, k, v):
    return r[0] + k * v[0], r[1] + k * v[1], r[2] + k * v[2]


def _scaled(cell, positions):
    # Every parsed binary64 component is a dyadic rational. Use one shared
    # power of two so even a very large lattice translation cancels exactly.
    if len(cell) != 3 or not 1 <= len(positions) <= MAX_ATOMS:
        raise Unsupported("周期近邻每次只核对一个完整三维晶胞，限 1–2000 个输入原子。")
    scale = 1 << 64
    for row in (*cell, *positions):
        if len(row) != 3 or any(
            type(x) not in (int, float) or not math.isfinite(x) or abs(x) > 100_000 for x in row
        ):
            raise Unsupported("请核对晶胞和原子坐标。每一分量须为绝对值不超过 10 万 Å 的有限数。")
        scale = max(scale, *(x.as_integer_ratio()[1] for x in row))
    if scale > 1 << 256:
        raise Unsupported("晶胞或坐标分量过小，超出本工具可复核的数值范围。请核实单位与精度。")
    return (
        scale,
        [tuple(int(x * scale) for x in row) for row in cell],
        [tuple(int(x * scale) for x in row) for row in positions],
    )


def _dual(cell, scale):
    # Column i of A^-1 equals normals[i] / determinant, including left-handed A.
    a, b, c = cell
    normals = [_cross(b, c), _cross(c, a), _cross(a, b)]
    det = _dot(a, normals[0])
    if det < 0:
        det = -det
        normals = [tuple(-x for x in row) for row in normals]
    norm = max(sum(map(abs, row)) for row in cell)
    adj_norm = max(sum(map(abs, row)) for row in zip(*normals, strict=True))
    if det * 100_000 < scale**3 or norm * adj_norm > MAX_CONDITION * det:
        raise Unsupported("晶胞过小、接近退化或过于倾斜。请核对晶格向量与单位，或采用等价的良态晶胞。")
    return normals, det


def _offset(point, normals, det):
    offset = tuple(_dot(point, v) // det for v in normals)
    if max(map(abs, offset)) > MAX_SHIFT:
        raise Unsupported("原子超出支持的晶格平移范围，请核对坐标并先将原子移回晶胞。")
    return offset


def _interval(component, span, det):
    # |D · normal| <= radius * |normal|. Floor on the upper bound and
    # integer ceil on the lower one cover all possible shifts on this axis.
    return range(-((component + span) // det), (span - component) // det + 1)


def _boxes(elements, positions, center, element, normals, det, radius):
    spans = [math.isqrt(radius**2 * _dot(v, v)) for v in normals]
    spent = 0
    for atom, (symbol, xyz) in enumerate(zip(elements, positions, strict=True), 1):
        if element is not None and symbol != element:
            continue
        d = _plus(xyz, -1, positions[center - 1])
        ranges = [_interval(_dot(d, v), s, det) for v, s in zip(normals, spans, strict=True)]
        if not all(ranges):
            continue
        if any(max(abs(axis.start), abs(axis.stop - 1)) > MAX_SHIFT for axis in ranges):
            raise Unsupported("所需晶格平移过大，请将原子移回晶胞或缩小最大半径。")
        spent += math.prod(map(len, ranges))
        if spent > MAX_TRIALS:
            raise Unsupported("候选格点超过 30 万。请缩小半径、筛选元素或采用等价的良态晶胞。")
        yield atom, symbol, d, ranges


def _inside(cell, d, ranges, bound):
    a, b, c = cell
    hr, kr, lr = ranges
    for h in hr:
        dh = _plus(d, h, a)
        for k in kr:
            dk = _plus(dh, k, b)
            for l in lr:
                delta = _plus(dk, l, c)
                if _dot(delta, delta) <= bound:
                    yield h, k, l, delta


def _statistics(images, center, radius):
    members = [row for row in images if row["distance"] <= radius]
    return {
        "cutoff": radius,
        "count": len(members),
        "atom_count": len({row["atom"] for row in members}),
        "self_count": sum(row["atom"] == center for row in members),
        "shifted_count": sum(any(row["shift"]) for row in members),
    }


def enumerate_images(cell, positions, elements, center, element, cutoffs):
    """Return every image within the largest radius, including nonzero self-images."""
    if type(center) is not int or not 1 <= center <= len(positions):
        raise Unsupported("中心须是当前体系中从 1 开始的原子编号。")
    if element is not None and element not in elements:
        raise Unsupported("请使用当前体系中实际存在的元素符号，或选择所有元素。")
    if (
        not 1 <= len(cutoffs) <= 3
        or any(type(r) not in (float, int) or not 0 < r <= MAX_RADIUS for r in cutoffs)
        or any(x >= y for x, y in itertools.pairwise(cutoffs))
    ):
        raise Unsupported("请按严格递增顺序给 1–3 个正半径，单位 Å，最大 50 Å。")

    scale, vectors, xyz = _scaled(cell, positions)
    normals, det = _dual(vectors, scale)
    offsets = [_offset(point, normals, det) for point in xyz]
    # Draw the cell containing the center. Do not wrap any atom for the query.
    corner = tuple(-x for x in xyz[center - 1])
    for k, vector in zip(offsets[center - 1], vectors, strict=True):
        corner = _plus(corner, k, vector)

    radius = cutoffs[-1]
    # Only the bounding box and cheap prefilter are padded. This encloses the
    # rounding of three vector components and hypot. Final inclusion is exact
    # <= on the unformatted binary64 distance also written to JSON and CSV.
    guard = math.ceil((radius + 8 * math.ulp(radius)) * scale)
    boxes = _boxes(elements, xyz, center, element, normals, det, guard)
    images = []
    for atom, symbol, d, ranges in boxes:
        for h, k, l, delta in _inside(vectors, d, ranges, guard**2):
            if atom == center and h == k == l == 0:
                continue
            vector = [x / scale for x in delta]
            distance = math.hypot(*vector)
            if distance > radius:
                continue
            if distance == 0:
                raise Unsupported("存在周期等价的重合位置，请核对占位和重复原子。")
            if len(images) == MAX_IMAGES:
                raise Unsupported("半径内超过 4096 个镜像，请缩小最大半径或筛选近邻元素。")
            images.append(
                {
                    "atom": atom,
                    "element": symbol,
                    "shift": [h, k, l],
                    "delta": vector,
                    "distance": distance,
                }
            )
    images.sort(key=lambda row: (row["distance"], row["atom"], row["shift"]))
    for i, row in enumerate(images, 1):
        row["id"] = i
    warnings = [
        "三维全周期，使用输入晶胞，沿三个晶格方向均复制。薄板含真空层时也可能计入跨真空镜像。",
        "按未舍入距离 ≤ 半径累计，排除中心原位，保留非零自身像。同一原子可有多个镜像。",
        "只描述输入几何，不能由距离或计数判断成键、配位化学或能量。下载含本体系全部原子坐标。",
    ]
    if any(any(v) for v in offsets):
        warnings.append("输入含胞外或上边界坐标。平移相对原位置，非零平移不一定在图示晶胞之外。")
    if images and images[0]["distance"] < 0.35:
        warnings.append("有镜像距中心不足 0.35 Å，请复核近接触、重复占位和单位。")
    return {
        "center": center,
        "element": element,
        "cutoffs": list(cutoffs),
        "cell": cell,
        "origin": [x / scale for x in corner],
        "shells": [_statistics(images, center, r) for r in cutoffs],
        "images": images,
        "warnings": warnings,
    }
