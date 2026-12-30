"""Ordered atom measurements on verified, independent gas-phase geometries."""

from __future__ import annotations

from decimal import Decimal, localcontext
from typing import Literal

import numpy as np
from pydantic import Field, model_validator

from .ensemble import _measurements as frame
from .models import Payload

LENGTHS = {"height": 4, **{kind: n for n, kind in frame.KINDS.items()}}
NAMES = {"height": "有向高度 h", "angle": "夹角", "dihedral": "二面角", "distance": "距离"}
DEFINITIONS = {
    "height": (
        "Signed height · 顺序 X、A、B、C。h = (X−A)·[(B−A)×(C−A)] / ‖(B−A)×(C−A)‖。"
        "按 A→B、A→C 的右手法向定正，交换 B、C 反号。"
        "三角形最短边或最短高 ≤ 10⁻⁸ Å，或最小角正弦 ≤ 10⁻⁸ 时不定向。"
    ),
    "distance": "Distance · 两点的三维直线距离。",
    "angle": "Angle · ∠ABC 以 B 为顶点，范围 0° 至 180°。任一臂长 ≤ 10⁻⁸ Å 时无定义。",
    "dihedral": (
        "Dihedral · 以 B→C 为轴，从 BA 的垂直投影按右手方向转至 CD 的垂直投影。"
        "范围 (−180°, 180°]，两端在角度上相邻。轴或任一投影长 ≤ 10⁻⁸ Å，"
        "或投影与原边之比 ≤ 10⁻⁸ 时无定义。"
    ),
}


class Metric(Payload):
    kind: Literal["distance", "angle", "dihedral", "height"]
    atoms: list[int] = Field(min_length=2, max_length=4)

    @model_validator(mode="after")
    def ordered_indices(self):
        if (
            len(self.atoms) != LENGTHS[self.kind]
            or len(set(self.atoms)) != len(self.atoms)
            or min(self.atoms) < 1
        ):
            raise ValueError
        return self


def _height(x, a, b, c):
    # Use the round-tripping decimal representations of the parsed XYZ. Guard
    # narrow triangles independently of which vertex is first in the selection.
    def delta(p, q):
        return tuple(Decimal(str(u)) - Decimal(str(v)) for u, v in zip(p, q, strict=True))

    def length(v):
        return sum(t * t for t in v).sqrt()

    with localcontext() as ctx:
        ctx.prec = 64
        u, v = delta(b, a), delta(c, a)
        small, medium, large = sorted(map(length, (u, v, delta(c, b))))
        floor = Decimal(str(frame.MIN_LENGTH))
        if small <= floor:
            return None, "平面原子重合或间隔过短。"
        normal = (u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0])
        area2 = length(normal)
        if area2 <= large * max(floor, medium * Decimal(str(frame.MIN_SINE))):
            return None, "平面原子共线或近共线，法向不可靠。"
        triple = sum(t * n for t, n in zip(delta(x, a), normal, strict=True))
        h = float(triple / area2)
        if triple and not h:
            return None, "高度小于数值表示范围。"
        return h if h else 0.0, ""


def measure(metric, elements, models):
    """Keep the original order, including every point with no defined abscissa."""
    kind = metric.kind
    groups = frame.selections([{"atoms": metric.atoms}], len(elements))
    frames = np.asarray([m["coordinates"] for m in models], dtype=float)
    if frames.shape != (len(models), len(elements), 3) or not np.isfinite(frames).all():
        raise ValueError("模型坐标不全或存在非有限数值。")
    if kind == "height":
        x, *plane = (f"{elements[i - 1]}{i}" for i in metric.atoms)
        label = f"{x} → ({', '.join(plane)})"
        unit = "Å"
        readings = [_height(*(xyz[i - 1] for i in metric.atoms)) for xyz in frames]
    else:
        (row,) = frame.measure(frames, groups, elements)
        label, unit = row["label"], row["unit"]
        reason = "角边重合或过短。" if kind == "angle" else "中轴过短或原子共线、近共线。"
        readings = [(v, reason if v is None else "") for v in row["series"]]
    return {
        "metric": metric.model_dump(),
        "label": f"{NAMES[kind]} · {label}",
        "unit": unit,
        "elements": list(elements),
        "values": [
            {"index": m["index"], "value": v, "reason": reason, "original_sha256": m["original_sha256"]}
            for m, (v, reason) in zip(models, readings, strict=True)
        ],
    }
